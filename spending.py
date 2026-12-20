"""Payments the council has published: spending over £500 and purchase cards, from files the user adds.

Reads the council's monthly .csv files, its purchase card .xlsx files, and the .csv saved from the user's own spending
dashboard. A payment that is already held is not added again, so files can overlap or be added twice."""
import csv
import io
import re
import sqlite3
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from html import unescape
from urllib.parse import urljoin, urlsplit

LIMIT = 250_000_000
# Council pages that list every file, by council website.
PAGES = {'bristol.gov.uk': ('https://www.bristol.gov.uk/council/council-spending-and-performance/spending-over-500',
                            'https://www.bristol.gov.uk/council/council-spending-and-performance/council-purchase-card-transactions')}
COLUMNS = dict(
    day=('pay date', 'payment date', 'transaction date', 'date paid', 'date'),
    amount=('amount', 'amount £', 'gross amount including vat', 'gross amount', 'net amount'),
    supplier=('supplier as published', 'name', 'supplier name', 'supplier details beneficiary', 'supplier', 'beneficiary'),
    kind=('description 1', 'expense type', 'nature of expenditure'),
    service=('description 2', 'service', 'cost centre name'),
    project=('description 3', 'project', 'merchant category'),
    tx=('transaction number', 'transaction', 'transaction no'),
    file=('source file',))


def path(a): return a.dbpath.with_name('spending.sqlite3')


@contextmanager
def connect(a):
    db = sqlite3.connect(path(a), timeout=60); db.row_factory = sqlite3.Row
    db.execute('''CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, card INTEGER, day TEXT, pence INTEGER, supplier TEXT, kind TEXT,
        service TEXT, project TEXT, tx TEXT, file TEXT, mark TEXT UNIQUE)''')
    db.execute('CREATE INDEX IF NOT EXISTS payment_supplier ON payments(supplier)')
    db.execute('CREATE TABLE IF NOT EXISTS files(url TEXT PRIMARY KEY, name TEXT, read TEXT)')
    try:
        with db: yield db
    finally: db.close()


# ---------- reading files ----------
def _head(text): return ' '.join(re.sub(r'[^a-z0-9£ ]', ' ', str(text).lower()).split())


def _columns(row):
    names = [_head(x) for x in row]; found = {}
    for field, options in COLUMNS.items():
        for o in options:
            if o in names: found[field] = names.index(o); break
    return found if {'day', 'amount', 'supplier'} <= found.keys() else None


def pence(text):
    t = str(text).strip(); minus = t.startswith('(') or '-' in t; m = re.search(r'\d[\d,]*(?:\.\d+)?', t)
    if not m: return None
    value = round(float(m[0].replace(',', '')) * 100); return -value if minus else value


def day(text):
    t = str(text).strip()
    if re.fullmatch(r'\d{5}(?:\.\d+)?', t): return (date(1899, 12, 30) + timedelta(days=int(float(t)))).isoformat()      # a spreadsheet's own date number
    for layout in ('%d/%m/%Y', '%Y-%m-%d', '%d-%b-%Y', '%d-%b-%y', '%d/%m/%y', '%d-%m-%Y', '%d %B %Y'):
        try: return datetime.strptime(t.split(' 00:')[0], layout).date().isoformat()
        except ValueError: pass
    return ''


def _sheets(body):
    """Rows of each sheet of an .xlsx file. Only plain cell values are read."""
    n = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'; z = zipfile.ZipFile(io.BytesIO(body))
    if sum(i.file_size for i in z.infolist()) > LIMIT: raise ValueError('That spreadsheet is too large.')
    shared = [''.join(t.text or '' for t in s.iter(n + 't')) for s in ET.fromstring(z.read('xl/sharedStrings.xml'))] if 'xl/sharedStrings.xml' in z.namelist() else []
    for name in sorted(x for x in z.namelist() if re.fullmatch(r'xl/worksheets/sheet\d+\.xml', x)):
        rows = []
        for r in ET.fromstring(z.read(name)).iter(n + 'row'):
            cells = {}
            for c in r:
                at = 0
                for ch in re.match(r'[A-Z]*', c.get('r') or 'A')[0]: at = at * 26 + ord(ch) - 64
                v = c.findtext(n + 'v'); cells[at - 1] = shared[int(v)] if c.get('t') == 's' and v else v if v is not None else ''.join(t.text or '' for t in c.iter(n + 't'))
            rows.append([cells.get(i) or '' for i in range(max(cells, default=-1) + 1)])
        yield rows


def parse(body, name):
    """Payment rows from one file. The heading row may come after a title."""
    if body[:4] == b'PK\x03\x04': tables = list(_sheets(body))
    else:
        try: text = body.decode('utf-8-sig')
        except UnicodeDecodeError: text = body.decode('cp1252', errors='replace')
        tables = [list(csv.reader(io.StringIO(text)))]
    out = []; skipped = 0; known = False
    for rows in tables:
        start = next(((i, c) for i, r in enumerate(rows[:15]) if (c := _columns(r))), None)
        if not start: continue
        known = True; at, cols = start; card = 'merchant category' in [_head(x) for x in rows[at]]
        for r in rows[at + 1:]:
            get = lambda f: ' '.join(str(r[cols[f]]).replace('\xa0', ' ').split()) if f in cols and cols[f] < len(r) else ''
            amount, when, supplier = pence(get('amount')), day(get('day')), get('supplier')
            if amount is None or not when or not supplier:
                skipped += any(str(x).strip() for x in r); continue      # totals and notes at the end of a file
            out.append(dict(card=int(card), day=when, pence=amount, supplier=supplier, kind=get('kind'), service=get('service'), project=get('project'), tx=get('tx'), file=get('file') or name))
    if not known: raise ValueError('This file does not look like council spending. It needs columns for the date, the amount and the supplier.')
    return out, skipped


def plain(name):
    """A supplier's name without capitals, punctuation or company endings, for matching."""
    t = ' '.join(re.sub(r'[^a-z0-9 ]', ' ', name.lower().replace('&', ' and ').replace("'", '').replace('’', '')).split())
    return re.sub(r'(?: (?:ltd|limited|plc|llp|cic|inc|uk))+$', '', t)


def add(a, body, name):
    rows, skipped = parse(body, name); seen = {}; marks = []
    for r in rows:
        key = (r['card'], r['day'], r['pence'], re.sub(r'[^a-z0-9]', '', r['supplier'].lower()), re.sub(r'\D', '', r['tx']), r['service'] if r['card'] else '')
        n = seen[(r['file'], key)] = seen.get((r['file'], key), 0) + 1; marks.append(repr((*key, n)))
    with connect(a) as db:
        before = db.execute('SELECT count(*) FROM payments').fetchone()[0]
        db.executemany('INSERT OR IGNORE INTO payments(card,day,pence,supplier,kind,service,project,tx,file,mark) VALUES(?,?,?,?,?,?,?,?,?,?)',
                       ([r['card'], r['day'], r['pence'], r['supplier'], r['kind'], r['service'], r['project'], r['tx'], r['file'], m] for r, m in zip(rows, marks)))
        added = db.execute('SELECT count(*) FROM payments').fetchone()[0] - before
    return dict(name=name, rows=len(rows), added=added, repeated=len(rows) - added, skipped=skipped)


def summary(a):
    if not path(a).exists(): return []
    with connect(a) as db: return [dict(r) for r in db.execute('SELECT card,count(*) n,count(DISTINCT file) files,min(day) first,max(day) last FROM payments GROUP BY card ORDER BY card')]


# ---------- collecting the council's own files ----------
def pages(profile):
    """The council's spending pages, if the app knows them."""
    host = urlsplit(profile.get('meetings_url') or '').hostname or ''
    return next((p for site, p in PAGES.items() if host == site or host.endswith('.' + site)), ())


def _fetch(url, site):
    if urlsplit(url).scheme != 'https' or urlsplit(url).hostname != site: raise ValueError('That file is on another website.')
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Council-Archive'}), timeout=60) as r:
        if urlsplit(r.geturl()).hostname != site: raise ValueError('That file has moved to another website.')
        body = r.read(60_000_001)
    if len(body) > 60_000_000: raise ValueError('That file is too large.')
    return body


def collect(a, addresses, show=lambda *x: None, stop=lambda: False, fetch=_fetch, pause=1.0):
    """Read every file listed on the council's pages that has not been read before."""
    wanted = {}
    for page in addresses:
        site = urlsplit(page).hostname; text = fetch(page, site).decode('utf-8', 'replace')
        for href, label in re.findall(r'<a\b[^>]*href="([^"]*/files/documents/[^"]+)"[^>]*>(.*?)</a>', text, re.S):
            wanted.setdefault(urljoin(page, unescape(href)), (site, ' '.join(unescape(re.sub('<[^>]+>', ' ', label)).split())))
    if not wanted: raise ValueError('No spending files were found on the council’s pages. They may have changed.')
    with connect(a) as db: had = {r['url'] for r in db.execute('SELECT url FROM files')}
    todo = [(u, *v) for u, v in wanted.items() if u not in had]; added = 0; failed = []
    for i, (url, site, label) in enumerate(todo):
        if stop(): return dict(listed=len(wanted), read=i - len(failed), added=added, failed=failed, stopped=True)
        show(i, len(todo), label)
        try:
            name = url.rstrip('/').rsplit('/', 1)[-1]; added += add(a, fetch(url, site), name)['added']
            with connect(a) as db: db.execute('INSERT OR REPLACE INTO files VALUES(?,?,?)', (url, name, datetime.now().isoformat(timespec='seconds')))
        except Exception as e: failed.append(dict(name=label, url=url, why=str(e)))
        time.sleep(pause)
    return dict(listed=len(wanted), read=len(todo) - len(failed), added=added, failed=failed, stopped=False)


# ---------- looking things up ----------
_TEXT = "supplier||' | '||project||' | '||service||' | '||kind"


def matching(a, pattern, names=()):
    """Payments whose own wording contains the topic."""
    if not path(a).exists(): return []
    with connect(a) as db:
        db.create_function('hit', 1, lambda t: bool(pattern.search(t)), deterministic=True)
        near = [max(re.findall(r'\w+', n), key=len) for n in names]      # a quick first pass, before the exact one
        return [dict(r) for r in db.execute(f"SELECT * FROM (SELECT *,{_TEXT} AS words FROM payments WHERE {' OR '.join(['(' + _TEXT + ') LIKE ?'] * len(near)) or 1}) WHERE hit(words) ORDER BY day", [f'%{x}%' for x in near])]


def search(a, query='', start='', end='', limit=200):
    """Payments that contain every word, newest first, with the total for all of them."""
    if not path(a).exists(): return dict(rows=[], total=0, pence=0)
    where, args = ['1'], []
    for x, y in re.findall(r'"([^"]+)"|(\S+)', query[:300]):
        where.append('(' + _TEXT + "||' | '||tx) LIKE ? ESCAPE '!'"); args.append('%' + re.sub(r'([!%_])', r'!\1', x or y) + '%')
    for sign, d in (('>=', start), ('<=', end)):
        if d: where.append(f'day{sign}?'); args.append(date.fromisoformat(d).isoformat())
    with connect(a) as db:
        n, p = db.execute(f"SELECT count(*),sum(pence) FROM payments WHERE {' AND '.join(where)}", args).fetchone()
        return dict(total=n, pence=p or 0, rows=[dict(r) for r in db.execute(f"SELECT id,card,day,pence,supplier,kind,service,project,tx,file FROM payments WHERE {' AND '.join(where)} ORDER BY day DESC,abs(pence) DESC LIMIT ?", args + [limit])])


def suppliers(a):
    """{plain name: dict(name, pence, n, first, last)} over every payment held."""
    if not path(a).exists(): return {}
    out = {}
    with connect(a) as db:
        for r in db.execute('SELECT supplier,sum(pence) p,count(*) n,min(day) f,max(day) l,min(card) c FROM payments GROUP BY supplier'):
            e = out.setdefault(plain(r['supplier']), dict(name=r['supplier'], pence=0, n=0, first=r['f'], last=r['l'], most=0, invoiced=False)); e['invoiced'] |= not r['c']
            e['pence'] += r['p']; e['n'] += r['n']; e['first'] = min(e['first'], r['f']); e['last'] = max(e['last'], r['l'])
            if r['n'] > e['most']: e['most'], e['name'] = r['n'], r['supplier']
    return out
