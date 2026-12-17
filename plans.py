"""Forthcoming decisions: what a ModernGov council says it plans to decide, and when.

The list (mgDelegatedDecisions.aspx, status "Forthcoming decisions") gives each item's title, when notice of it
was published, its status and when the decision is due. Each item has its own page (mgIssueHistoryHome.aspx?IId=n).
The council's email alerts also name forward plan items, by the same number. Decision notices carry an
issue number too, so the few made directly from an item here can be linked to it without guessing from titles.

Everything is read from pages the user opened in their own browser, through the Chrome button. A read of the list
only counts as a check, and items are only counted as gone, if the page was showing the whole list."""
import hashlib, html as entities, json, re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse, parse_qsl

ITEM_LIMIT = 20      # item pages read per click, as for decision notices
REREAD_DAYS = 14     # an item still on the list is read again after this long, to catch added documents and edits
CHECK_DAYS = 7       # suggest reading the list again after this many days
COMMITTEE = 'Forthcoming decisions'
LIST = 'mgDelegatedDecisions.aspx?RP=0&K=0&DM=0&HD=0&DS=1&Next=true&H=0&META=mgforthcomingdecisions&V=0&bcr=1'
LISTED = ('title', 'published', 'urgent', 'status', 'due_text')     # what the list itself shows
NAMES = dict(title='title', published='notice date', urgent='urgent', status='status', due_text='due date',
             maker='decision maker', key_decision='key decision', other='details', documents='documents')


def initialise(a):
    with a.connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS plan_items(number INTEGER PRIMARY KEY, url TEXT, title TEXT DEFAULT '',
            published TEXT DEFAULT '', urgent TEXT DEFAULT '', status TEXT DEFAULT '', due TEXT DEFAULT '', due_text TEXT DEFAULT '',
            maker TEXT DEFAULT '', key_decision TEXT DEFAULT '', other TEXT DEFAULT '{}', documents TEXT DEFAULT '[]',
            first_seen TEXT, previous_check TEXT DEFAULT '', listed TEXT DEFAULT '', missing_since TEXT DEFAULT '',
            alerted TEXT DEFAULT '', read TEXT DEFAULT '', fingerprint TEXT DEFAULT '', changed TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS plan_checks(checked TEXT, listed INTEGER);
        CREATE TABLE IF NOT EXISTS plan_changes(number INTEGER, detected TEXT, field TEXT, before TEXT, after TEXT);
        ''')


# ---- Reading the council's pages ----

def number(url):
    """The item number in an item page's address (mgIssueHistoryHome or the alerts' short form mgIHH), or None."""
    p = urlparse(url)
    if p.path.lower().rsplit('/', 1)[-1] not in ('mgissuehistoryhome.aspx', 'mgihh.aspx'): return None
    v = {k.lower(): v for k, v in parse_qsl(p.query)}.get('iid', '')
    return int(v) if v.isdigit() else None


def item_url(home, n): return urljoin(home, f'mgIssueHistoryHome.aspx?IId={n}&Opt=0')
def is_list(url): return urlparse(url).path.lower().endswith('/mgdelegateddecisions.aspx')
def is_plan_index(url): return urlparse(url).path.lower().rsplit('/', 1)[-1] in ('mgplanshome.aspx', 'mglistplans.aspx', 'mglistplanitems.aspx')


def _chosen(html, name):
    """The value of the option the page has selected in a drop-down ('' if it has none, None if there is no such list)."""
    m = re.search(r'(?is)<select\b[^>]*\bname\s*=\s*["\']%s["\'].*?</select>' % name, html)
    if not m: return None
    for tag in re.findall(r'(?is)<option\b[^>]*>', m.group()):
        if re.search(r'(?i)\sselected\b', tag):
            v = re.search(r'(?i)\bvalue\s*=\s*["\']?([^"\'\s>]*)', tag); return v.group(1) if v else ''
    return ''


def _field(html, name):
    m = re.search(r'(?is)<input\b[^>]*\bname\s*=\s*["\']%s["\'][^>]*>' % name, html)
    if not m: return None, ''
    v = re.search(r'(?is)\bvalue\s*=\s*"([^"]*)"', m.group())
    return m.group(), entities.unescape(v.group(1)).strip() if v else ''


def showing(html, today=None):
    """What the page is set to show: 'all' forthcoming decisions, 'some' of them (filtered), or 'other' decisions."""
    if _chosen(html, 'DecStatus') != '1': return 'other'
    tag, _ = _field(html, 'KeyDec')
    if tag and re.search(r'(?i)\schecked\b', tag): return 'some'
    if _field(html, 'TitleContains')[1] or _chosen(html, 'DecMaker') not in ('0', None): return 'some'
    from decisions import uk_date
    days = [uk_date(d) for d in re.findall(r'\d{1,2}/\d{1,2}/\d{4}', _field(html, 'DateRange')[1])]
    if len(days) == 2 and not days[0] <= (today or date.today()).isoformat() <= days[1]: return 'some'
    return 'all'


def parse_list(html, home):
    """The items in the order listed, as dicts. Columns are found by their headings."""
    from decisions import text, uk_date
    table = re.search(r'(?is)<table\b[^>]*mgTabTable.*?</table>', html)
    if not table: return []
    heads = [text(h).lower() for h in re.findall(r'(?is)<th\b[^>]*>(.*?)</th>', table.group())]
    col = lambda word: next((i for i, h in enumerate(heads) if word in h), None)
    where = dict(published=col('published'), urgent=col('urgent'), status=col('status'), due_text=col('due'))
    found = {}
    for row in re.findall(r'(?is)<tr\b.*?</tr>', table.group()):
        cells = re.findall(r'(?is)<td\b[^>]*>(.*?)</td>', row)
        link = re.search(r'(?is)<a\b[^>]*href\s*=\s*"([^"]*)"[^>]*>(.*?)</a>', cells[0]) if cells else None
        n = number(urljoin(home, entities.unescape(link.group(1)))) if link else None
        if not n: continue
        item = dict(number=n, title=text(link.group(2)))
        for k, i in where.items(): item[k] = text(cells[i]) if i is not None and i < len(cells) else ''
        item['published'] = uk_date(item['published']) or item['published']
        item['due'] = uk_date(item['due_text'])
        found.setdefault(n, item)
    return list(found.values())


def parse_item(html, base):
    """An item's own page: every labelled detail it gives, and the documents it links to."""
    from decisions import text
    from readers import parse_links, Reader
    from archive import canonical
    m = re.search(r'(?is)<div[^>]*class="[^"]*\bmgContent\b[^"]*"[^>]*>', html)
    body = html[m.start():] if m else ''
    end = re.search(r'(?is)<div[^>]*class="[^"]*\bmgFooter\b|<input[^>]*\bhidIsExtLinkNewWindow\b', body)   # what follows is the site's own menu
    if end: body = body[:end.start()]
    title = re.search(r'(?is)<h2[^>]*class="[^"]*mgSubTitleTxt[^"]*"[^>]*>(.*?)</h2>', html)
    out = dict(title=text(title.group(1)) if title else '', maker='', key_decision='', other={}, documents=[])
    about = re.search(r'(?is)(</h3>\s*)?<div[^>]*class="[^"]*\bmgWordPara\b[^"]*"[^>]*>(.*?)</div>', body)
    if about and not about.group(1) and text(about.group(2)): out['other']['Summary'] = text(about.group(2))
    for label, value in re.findall(r'(?is)<span[^>]*class="[^"]*mgLabel[^"]*"[^>]*>(.*?)</span>(.*?)</(?:p|li|div)>', body):
        name, value = ' '.join(text(label).rstrip(': ').split()), text(value).rstrip('; ')
        if name and value: out['other'][name] = value
    for head, value in re.findall(r'(?is)<h3[^>]*>(.*?)</h3>\s*<div[^>]*class="[^"]*mgWordPara[^"]*"[^>]*>(.*?)</div>', body):
        name, value = text(head).rstrip(': ').strip(), text(value)
        if name and value: out['other'][name] = value
    low = {k.lower(): v for k, v in out['other'].items()}
    out['maker'] = low.get('decision maker', '')
    if not out['maker']:
        by = re.search(r'(?i)^.*\d{4}\s+by\s+(.+)', low.get('decision due', ''))
        out['maker'] = by.group(1).strip() if by else ''
    kind = low.get('is key decision?', low.get('decision type', ''))
    out['key_decision'] = 'No' if re.match(r'(?i)no\b|non', kind) else 'Yes' if re.match(r'(?i)(yes|key)\b', kind) else ''
    reader = Reader('moderngov'); docs = {}
    for u, t in parse_links(body, base):
        if reader.document(u): docs.setdefault(canonical(u), t or 'Document')
    out['documents'] = [dict(url=u, title=t) for u, t in docs.items()]
    out['recognised'] = bool(body and out['title'] and out['other'])
    return out


# ---- Recording what was seen ----

def _changes(db, n, before, after, fields, checked):
    moved = [(n, checked, NAMES[k], str(before[k] or ''), str(after[k] or '')) for k in fields if (before[k] or '') != (after[k] or '')]
    db.executemany('INSERT INTO plan_changes VALUES(?,?,?,?,?)', moved)
    if moved: db.execute('UPDATE plan_items SET changed=? WHERE number=?', (checked, n))
    return [m[2] for m in moved]


def record_list(a, html, checked, today=None):
    """Record the list as the user sees it. Only a page showing the whole list is a check others are compared with."""
    what = showing(html, today)
    if what == 'other':
        raise ValueError('This page is not set to show forthcoming decisions, so nothing was recorded. Open it from Decisions › Forthcoming in the app.')
    home = a.profile['meetings_url']; items = parse_list(html, home)
    if not items:
        raise ValueError('No forthcoming decisions were found on this page, so nothing was recorded. If it has Summary and Details tabs, choose Summary.')
    folder = a.work / 'plan_pages' / 'list'; folder.mkdir(parents=True, exist_ok=True)
    (folder / (checked.replace(':', '-') + '.html')).write_text(html, encoding='utf-8')
    from_alerts(a)
    new = []; changed = []; gone = []
    with a.connect() as db:
        last = db.execute('SELECT max(checked) FROM plan_checks').fetchone()[0] or ''
        for i in items:
            old = db.execute('SELECT * FROM plan_items WHERE number=?', (i['number'],)).fetchone()
            if not old:
                db.execute('INSERT INTO plan_items(number,url,first_seen,previous_check) VALUES(?,?,?,?)',
                           (i['number'], item_url(home, i['number']), checked, last if what == 'all' else ''))
                new.append(i['title'])
            elif old['listed'] and _changes(db, i['number'], old, i, LISTED, checked): changed.append(i['title'])
            db.execute("UPDATE plan_items SET title=?,published=?,urgent=?,status=?,due=?,due_text=?,listed=?,missing_since='' WHERE number=?",
                       (i['title'], i['published'], i['urgent'], i['status'], i['due'], i['due_text'], checked, i['number']))
        if what == 'all':
            for r in db.execute("SELECT number,title FROM plan_items WHERE listed<>'' AND listed<? AND missing_since=''", (checked,)).fetchall():
                db.execute('UPDATE plan_items SET missing_since=? WHERE number=?', (checked, r['number'])); gone.append(r['title'])
            db.execute('INSERT INTO plan_checks VALUES(?,?)', (checked, len(items)))
    return dict(listed=len(items), new=new if last else [], first=not last, changed=changed, gone=gone, complete=what == 'all')


def to_read(a, watch=(), when=None):
    """Items on the list whose own pages should be read: never read, changed on the list since, or not read for a while.
    Those mentioning a watch-word come first, then the soonest due."""
    old = ((when or datetime.now(timezone.utc)) - timedelta(days=REREAD_DAYS)).isoformat()
    with a.connect() as db:
        rows = [dict(r) for r in db.execute("SELECT number,url,title,due FROM plan_items WHERE listed<>'' AND missing_since='' "
                                            "AND (read='' OR read<? OR changed>read)", (old,))]
    words = [w.lower() for w in watch]
    rows.sort(key=lambda r: (not any(w in r['title'].lower() for w in words), r['due'] or '9999', r['number']))
    return rows


def record_item(a, url, html, checked):
    """Save an item's own page. Returns (the item, 'new', 'changed' or 'same')."""
    n = number(url); home = a.profile['meetings_url']; i = parse_item(html, url)
    if not n or not i['recognised']: raise ValueError('This page did not look like a forthcoming decision, so nothing was recorded.')
    from_alerts(a)
    data = dict(maker=i['maker'], key_decision=i['key_decision'], other=json.dumps(i['other'], ensure_ascii=False),
                documents=json.dumps(i['documents'], ensure_ascii=False))
    fp = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    with a.connect() as db:
        db.execute('INSERT OR IGNORE INTO plan_items(number,url,title,first_seen) VALUES(?,?,?,?)', (n, item_url(home, n), i['title'], checked))
        old = db.execute('SELECT * FROM plan_items WHERE number=?', (n,)).fetchone()
        result = 'new' if not old['fingerprint'] else 'changed' if old['fingerprint'] != fp else 'same'
        if result != 'same':
            folder = a.work / 'plan_pages' / str(n); folder.mkdir(parents=True, exist_ok=True)
            (folder / (checked.replace(':', '-') + '.html')).write_text(html, encoding='utf-8')
            if result == 'changed': _changes(db, n, old, data, data, checked)
        db.execute('UPDATE plan_items SET maker=?,key_decision=?,other=?,documents=?,fingerprint=?,read=? WHERE number=?',
                   (*data.values(), fp, checked, n))
        row = dict(db.execute('SELECT * FROM plan_items WHERE number=?', (n,)).fetchone(), documents=i['documents'])
    return row, result


def paper(r):
    """How a PDF attached to an item is labelled in the archive and in Search."""
    return dict(committee=COMMITTEE, meeting=' '.join(x for x in ['due ' + r['due'] if r['due'] else '', f"item {r['number']}"] if x))


def from_alerts(a):
    """Forward plan items named in the council's email alerts, with the time each was published."""
    with a.connect() as db:
        rows = db.execute("SELECT title,url,published,received FROM alert_items WHERE url LIKE '%mgihh.aspx%' ORDER BY received").fetchall()
        known = {r[0]: r[1] for r in db.execute('SELECT number,alerted FROM plan_items')}
        for r in rows:
            n = number(r['url'])
            if not n or known.get(n): continue
            if n not in known:
                db.execute('INSERT INTO plan_items(number,url,title,published,first_seen) VALUES(?,?,?,?,?)',
                           (n, item_url(a.profile['meetings_url'], n), r['title'], r['published'] or '', r['received']))
            db.execute('UPDATE plan_items SET alerted=? WHERE number=?', (r['received'], n)); known[n] = r['received']


# ---- What the page shows ----

WINDOWS = ('listed', 'recent', 'gone', 'alerts', 'all')


def listing(a, window='listed', query='', watch=(), watched=False, limit=1000):
    """Forthcoming decisions with the evidence for each, and any officer decision notice made from them."""
    if window not in WINDOWS: raise ValueError('Choose which items to show.')
    from_alerts(a)
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    with a.connect() as db:
        rows = [dict(r) for r in db.execute('SELECT * FROM plan_items')]
        moves = {}
        for c in db.execute('SELECT * FROM plan_changes ORDER BY detected'): moves.setdefault(c['number'], []).append(dict(c))
        made = {}
        for d in db.execute('SELECT number,title,url,published,issue FROM decisions WHERE issue IS NOT NULL ORDER BY number'):
            made.setdefault(d['issue'], []).append(dict(d))
        last = db.execute('SELECT max(checked) FROM plan_checks').fetchone()[0] or ''
    state = lambda r: 'gone' if r['missing_since'] else 'listed' if r['listed'] else 'alerts' if r['alerted'] else 'seen'
    counts = {s: sum(state(r) == s for r in rows) for s in ('listed', 'gone', 'alerts')}
    words = [' '.join((x or y).casefold().split()) for x, y in re.findall(r'"([^"]+)"|(\S+)', query[:1000])]
    lookup = a.lookup([d['url'] for r in rows for d in json.loads(r['documents'])])
    out = []
    for r in rows:
        r['state'] = state(r)
        if window == 'recent':
            if not (r['changed'] >= since or r['missing_since'] >= since or (r['previous_check'] and r['first_seen'] >= since)): continue
        elif window != 'all' and r['state'] != window: continue
        r['other'] = json.loads(r['other'])
        body = ' '.join([str(r['number']), r['title'], r['maker'], *r['other'].values()]).casefold()
        if not all(w in body for w in words): continue
        r['watch'] = [t for t in watch if t.casefold() in body]
        if watched and not r['watch']: continue
        r['documents'] = [dict(d, doc_id=lookup.get(d['url'])) for d in json.loads(r['documents'])]
        r['changes'] = moves.get(r['number'], []); r['decisions'] = made.get(r['number'], [])
        r.pop('fingerprint'); out.append(r)
    if window == 'listed': out.sort(key=lambda r: (r['due'] or '9999', r['title']))
    else: out.sort(key=lambda r: (r['published'] or r['first_seen'][:10], r['number']), reverse=True)
    return dict(items=out[:limit], total=len(out), last_read=last, counts=counts, page=urljoin(a.profile['meetings_url'], LIST),
                unread=len(to_read(a)), mentions=sum(bool(r['watch']) for r in out))


def annotate(a, notices):
    """For decision notices: the forthcoming item each came from, if its issue number is one this archive knows.
    No match proves nothing: Bristol's notices usually get a new issue number of their own."""
    with a.connect() as db:
        items = {r['number']: dict(r) for r in db.execute('SELECT number,url,published,due_text FROM plan_items')}
    for r in notices: r['plan'] = items.get(r.get('issue'))


def counts(a, since):
    """For the To do page. 'due' stays false until the list has been read once, so nobody is nagged to start."""
    with a.connect() as db:
        last = db.execute('SELECT max(checked) FROM plan_checks').fetchone()[0] or ''
        one = lambda where: db.execute('SELECT count(*) FROM plan_items WHERE ' + where, (since,)).fetchone()[0]
        out = dict(last_read=last, new=one("listed<>'' AND previous_check<>'' AND first_seen>=?"), changed=one('changed>=?'), gone=one('missing_since>=?'))
    out['unread'] = len(to_read(a)) if last else 0
    out['due'] = bool(last) and (out['unread'] > 0 or (datetime.now(timezone.utc) - datetime.fromisoformat(last)).days >= CHECK_DAYS)
    return out
