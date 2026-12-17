"""Forthcoming decisions: what a ModernGov council says it plans to decide, and when.

The source is the council's forward plans. mgPlansHome.aspx links to each committee's page (mgListPlans.aspx), which
lists the plans it has published in a year; each plan (mgListPlanItems.aspx?PlanId=n) lists its items and has a printed
PDF copy. A plan's page stays live after it is published: outcomes are filled in and items can be added. Each item has
its own page (mgIssueHistoryHome.aspx?IId=n). The council's email alerts name items by the same number.

The council's "forthcoming decisions" list (mgDelegatedDecisions.aspx) is read too, but only for what it adds. It shows
items from recently updated plans, not everything planned, so an item missing from it means nothing.

Everything is read from pages the user opened in their own browser, through the Chrome button."""
import hashlib, html as entities, json, re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse, parse_qsl

ITEM_LIMIT = 20      # plans or item pages read per click, as for decision notices
REREAD_DAYS = 14     # an item still on the list is read again after this long, to catch added documents and edits
CHECK_DAYS = 7       # suggest reading the plans again after this many days
RECENT_DAYS = 30
COMMITTEE = 'Forward plans'
HOME = 'mgPlansHome.aspx?bcr=1'
LISTED = ('title', 'published', 'urgent', 'status', 'due_text')     # what the list itself shows
UNDECIDED = ('', 'for determination')
NAMES = dict(title='title', published='notice date', urgent='urgent', status='status', due_text='due date',
             maker='decision maker', restriction='restriction', officer='lead officer', key_decision='key decision', other='details', documents='documents')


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
        CREATE TABLE IF NOT EXISTS plan_docs(id INTEGER PRIMARY KEY, url TEXT, committee TEXT DEFAULT '', title TEXT DEFAULT '',
            period TEXT DEFAULT '', pdf TEXT DEFAULT '', first_seen TEXT, read TEXT DEFAULT '', fingerprint TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS plan_entries(plan INTEGER, number INTEGER, due_text TEXT DEFAULT '', first_seen TEXT,
            previous_check TEXT DEFAULT '', missing_since TEXT DEFAULT '', PRIMARY KEY(plan, number));
        ''')
        if 'plan' not in [c[1] for c in db.execute('PRAGMA table_info(plan_items)')]:
            for c in ("restriction TEXT DEFAULT ''", "officer TEXT DEFAULT ''", 'plan INTEGER DEFAULT 0'): db.execute('ALTER TABLE plan_items ADD COLUMN ' + c)
            # Version 2.1.0 took the forthcoming list for the whole list, so what it noted as gone or newly appeared was unsound.
            db.execute("UPDATE plan_items SET missing_since='', previous_check=''")
            db.execute("UPDATE plan_items SET status='' WHERE lower(status)='for determination'")
            db.execute('DELETE FROM plan_checks')


# ---- Reading the council's pages ----

def number(url):
    """The item number in an item page's address (mgIssueHistoryHome or the alerts' short form mgIHH), or None."""
    p = urlparse(url)
    if p.path.lower().rsplit('/', 1)[-1] not in ('mgissuehistoryhome.aspx', 'mgihh.aspx'): return None
    v = {k.lower(): v for k, v in parse_qsl(p.query)}.get('iid', '')
    return int(v) if v.isdigit() else None


def item_url(home, n): return urljoin(home, f'mgIssueHistoryHome.aspx?IId={n}&Opt=0')
def is_list(url): return urlparse(url).path.lower().endswith('/mgdelegateddecisions.aspx')


def index_kind(url):
    """'home' (every committee), 'committee' (its plans for a year), 'plan' (one plan's items), or None."""
    return {'mgplanshome.aspx': 'home', 'mglistplans.aspx': 'committee', 'mglistplanitems.aspx': 'plan'}.get(urlparse(url).path.lower().rsplit('/', 1)[-1])


def plan_number(url):
    v = {k.lower(): v for k, v in parse_qsl(urlparse(url).query)}.get('planid', '')
    return int(v) if v.isdigit() and index_kind(url) == 'plan' else None


def plan_url(home, n): return urljoin(home, f'mgListPlanItems.aspx?PlanId={n}')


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
    v = m and re.search(r'(?is)\bvalue\s*=\s*"([^"]*)"', m.group())
    return entities.unescape(v.group(1)).strip() if v else ''


def _links(html, home):
    """[(address, text, what follows it inside its list entry)] for every link on the page."""
    from decisions import text
    for href, label, rest in re.findall(r'(?is)<a\b[^>]*\bhref\s*=\s*"([^"]*)"[^>]*>(.*?)</a>((?:(?!<a\b|</li>).)*)', html):
        yield urljoin(home, entities.unescape(href)), text(label), text(rest)


def parse_home(html, home):
    """[(address of a committee's plans, committee)]"""
    return list({u: (u, t) for u, t, _ in _links(html, home) if index_kind(u) == 'committee' and t}.values())


def parse_committee(html, home):
    """(committee, [plans]) from a committee's page of plans."""
    from decisions import text
    head = re.search(r'(?is)<h2[^>]*class="[^"]*mgSubTitleTxt[^"]*"[^>]*>(.*?)</h2>', html)
    committee = re.sub(r',\s*\d{4}\s*$', '', text(head.group(1))) if head else ''
    plans = {plan_number(u): dict(id=plan_number(u), title=t, period=rest) for u, t, rest in _links(html, home) if plan_number(u) and t}
    return committee, list(plans.values())


def parse_plan(html, home):
    """One plan: its number, title, committee, printed copy and items. 'whole' is False if the page is filtered."""
    from decisions import text, uk_date
    from archive import canonical
    n = _field(html, 'hPlanId')
    head = re.search(r'(?is)<h2[^>]*class="[^"]*mgSubTitleTxt[^"]*"[^>]*>(.*?)</h2>', html)
    name = ' '.join(text(head.group(1)).split()) if head else ''
    m = re.match(r'(.*?)\s*\((\d\d/\d\d/\d{4}) to (\d\d/\d\d/\d{4}),\s*(.+)\)$', name)
    out = dict(id=int(n) if n.isdigit() else None, title=m.group(1) if m else name, committee=m.group(4) if m else '', items=[], pdf='')
    out['pdf'] = next((canonical(u) for u, t, _ in _links(html, home) if '.pdf' in u.lower() and 'printed plan' in (t + u).lower()), '')
    out['whole'] = _chosen(html, 'WardId') in ('0', '', None) and _chosen(html, 'DeptId') in ('0', '', None) and _chosen(html, 'ShowItems') in ('All', '', None)
    table = re.search(r'(?is)<table\b[^>]*mgItemTable.*?</table>', html)
    for row in re.split(r'(?i)<td\b[^>]*mgItemNumberCell', table.group())[1:] if table else []:
        link = next(((number(u), t) for u, t, _ in _links(row, home) if number(u)), None)
        if not link: continue
        facts = {}
        for label, value in re.findall(r'(?is)<span[^>]*class="[^"]*mgMainTxt[^"]*"[^>]*>(.*?)</span>(.*?)</p>', row):
            facts[' '.join(text(label).rstrip(': ').split()).lower()] = ' '.join(text(value).split())
        due = facts.get('decision due') or facts.get('decision', '')
        day = re.search(r'\d{1,2} [A-Za-z]{3,9} \d{4}', due)
        if day:
            try: day = datetime.strptime(' '.join([day.group().split()[0], day.group().split()[1][:3], day.group().split()[2]]), '%d %b %Y').strftime('%d/%m/%Y')
            except ValueError: day = None
        due_text = re.sub(r'\d{1,2} [A-Za-z]{3,9} \d{4}', day, due) if day else due     # written as the forthcoming list writes it
        published = facts.get('notice of proposed decision first published', '')
        out['items'].append(dict(number=link[0], title=link[1], maker=facts.get('decision maker', ''), due_text=due_text, due=uk_date(due_text),
                                 officer=facts.get('lead officer', ''), status='' if facts.get('decision status', '').lower() in UNDECIDED else facts['decision status'], published=uk_date(published) or published,
                                 restriction=re.sub(r'\s*-\s*(view reasons)?\s*$', '', facts.get('anticipated restriction', ''))))
    return out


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
        if item['status'].lower() in UNDECIDED: item['status'] = ''     # plans leave it blank; the list says "For Determination"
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


def record_list(a, html, checked):
    """Record the council's "forthcoming decisions" list. It shows only some of what is planned, so nothing is counted as gone."""
    if _chosen(html, 'DecStatus') != '1':
        raise ValueError('This page is not set to show forthcoming decisions, so nothing was recorded. Set Decision status to Forthcoming decisions, or open the forward plans from the app.')
    home = a.profile['meetings_url']; items = parse_list(html, home)
    if not items:
        raise ValueError('No forthcoming decisions were found on this page, so nothing was recorded. If it has Summary and Details tabs, choose Summary.')
    _keep(a, 'list', checked, html); from_alerts(a)
    new = []; changed = []
    with a.connect() as db:
        for i in items:
            old = db.execute('SELECT * FROM plan_items WHERE number=?', (i['number'],)).fetchone()
            if not old:
                db.execute('INSERT INTO plan_items(number,url,first_seen) VALUES(?,?,?)', (i['number'], item_url(home, i['number']), checked)); new.append(i['title'])
            elif (old['listed'] or old['plan']) and _changes(db, i['number'], old, i, LISTED, checked): changed.append(i['title'])
            db.execute('UPDATE plan_items SET title=?,published=?,urgent=?,status=?,due=?,due_text=?,listed=? WHERE number=?',
                       (i['title'], i['published'], i['urgent'], i['status'], i['due'], i['due_text'], checked, i['number']))
    return dict(listed=len(items), new=new, changed=changed)


def _keep(a, folder, checked, html):
    folder = a.work / 'plan_pages' / folder; folder.mkdir(parents=True, exist_ok=True)
    (folder / (checked.replace(':', '-') + '.html')).write_text(html, encoding='utf-8')


def record_home(a, html, checked):
    """The page linking to every committee's plans. Reading it counts as the regular check."""
    found = parse_home(html, a.profile['meetings_url'])
    if not found: raise ValueError('No committees were found on this forward plans page, so nothing was recorded.')
    with a.connect() as db: db.execute('INSERT INTO plan_checks VALUES(?,?)', (checked, len(found)))
    return [dict(url=u, title=t) for u, t in found]


def record_committee(a, html, checked):
    """A committee's page of plans. Returns (committee, number of plans not seen before)."""
    home = a.profile['meetings_url']; committee, found = parse_committee(html, home)
    if not committee: raise ValueError('This page did not look like a list of forward plans, so nothing was recorded.')
    new = 0
    with a.connect() as db:
        for p in found:
            new += db.execute('INSERT OR IGNORE INTO plan_docs(id,url,first_seen) VALUES(?,?,?)', (p['id'], plan_url(home, p['id']), checked)).rowcount
            db.execute('UPDATE plan_docs SET committee=?,title=?,period=? WHERE id=?', (committee, p['title'], p['period'], p['id']))
    return committee, new


def record_plan(a, html, checked):
    """One plan and its items, as they stand now. Returns (plan, titles added to it since it was last read, titles removed, titles changed)."""
    home = a.profile['meetings_url']; p = parse_plan(html, home)
    if not p['id'] or not p['title']: raise ValueError('This page did not look like a forward plan, so nothing was recorded.')
    from_alerts(a)
    added = []; removed = []; changed = []; fp = hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest()
    with a.connect() as db:
        db.execute('INSERT OR IGNORE INTO plan_docs(id,url,first_seen) VALUES(?,?,?)', (p['id'], plan_url(home, p['id']), checked))
        doc = db.execute('SELECT * FROM plan_docs WHERE id=?', (p['id'],)).fetchone(); before = doc['read']
        for i in p['items']:
            n = i['number']; old = db.execute('SELECT * FROM plan_items WHERE number=?', (n,)).fetchone()
            if not old: db.execute('INSERT INTO plan_items(number,url,first_seen) VALUES(?,?,?)', (n, item_url(home, n), checked))
            # An older plan may show older details, so it never overwrites what a newer one said.
            if not old or p['id'] >= old['plan']:
                if old and (old['plan'] or old['listed']):
                    # The list does not give these details, so they are only compared between plans.
                    fields = ['title', 'published', 'due_text', 'status'] + (['maker', 'restriction', 'officer'] if old['plan'] else [])
                    if _changes(db, n, old, i, fields, checked): changed.append(i['title'])
                db.execute('UPDATE plan_items SET title=?,maker=?,published=?,status=?,due=?,due_text=?,restriction=?,officer=?,plan=? WHERE number=?',
                           (i['title'], i['maker'], i['published'], i['status'], i['due'], i['due_text'], i['restriction'], i['officer'], p['id'], n))
            if db.execute('INSERT OR IGNORE INTO plan_entries(plan,number,first_seen,previous_check) VALUES(?,?,?,?)', (p['id'], n, checked, before if p['whole'] else '')).rowcount and before and p['whole']:
                added.append(i['title'])
            db.execute("UPDATE plan_entries SET due_text=?,missing_since='' WHERE plan=? AND number=?", (i['due_text'], p['id'], n))
        if p['whole'] and p['items']:
            present = {i['number'] for i in p['items']}
            for r in db.execute("SELECT e.number,i.title FROM plan_entries e JOIN plan_items i ON i.number=e.number WHERE e.plan=? AND e.missing_since=''", (p['id'],)).fetchall():
                if r['number'] in present: continue
                db.execute('UPDATE plan_entries SET missing_since=? WHERE plan=? AND number=?', (checked, p['id'], r['number'])); removed.append(r['title'])
        if p['whole']:
            db.execute("UPDATE plan_docs SET title=?,committee=COALESCE(NULLIF(?,''),committee),pdf=?,read=?,fingerprint=? WHERE id=?",
                       (p['title'], p['committee'], p['pdf'], checked, fp, p['id']))
        else: db.execute("UPDATE plan_docs SET title=?,pdf=? WHERE id=?", (p['title'], p['pdf'], p['id']))
    if doc['fingerprint'] != fp: _keep(a, f"plan-{p['id']}", checked, html)
    return p, added, removed, changed


def plans_to_read(a, committee='', when=None):
    """Plans to read next: each committee's latest, then older ones never read, newest first. The latest is read
    again each time, because the council keeps its page up to date, but not twice within the hour."""
    hour = ((when or datetime.now(timezone.utc)) - timedelta(hours=1)).isoformat()
    with a.connect() as db: rows = [dict(r) for r in db.execute('SELECT id,url,title,committee,read FROM plan_docs ORDER BY id DESC')]
    if committee: rows = [r for r in rows if r['committee'] == committee]
    latest = {}
    for r in rows: latest.setdefault(r['committee'], r['id'])
    first = [r for r in rows if r['id'] == latest[r['committee']] and r['read'] < hour]
    return first + [r for r in rows if r['id'] != latest[r['committee']] and not r['read']]


def printed(a, n):
    """The printed copy of a plan, labelled for the archive and Search, or None."""
    with a.connect() as db: r = db.execute('SELECT * FROM plan_docs WHERE id=?', (n,)).fetchone()
    if not r or not r['pdf']: return None
    day = re.search(r'\d{1,2} [A-Za-z]+ \d{4}', r['title'])
    return dict(url=r['pdf'], title=r['title'], committee=COMMITTEE, meeting=day.group() if day else r['period'])


def to_read(a, watch=(), when=None):
    """Items on the list whose own pages should be read: never read, changed on the list since, or not read for a while.
    Those mentioning a watch-word come first, then the soonest due."""
    old = ((when or datetime.now(timezone.utc)) - timedelta(days=REREAD_DAYS)).isoformat()
    with a.connect() as db:
        rows = [dict(r) for r in db.execute("SELECT number,url,title,due FROM plan_items WHERE listed<>'' AND (due='' OR due>=?) "
                                            "AND (read='' OR read<? OR changed>read)", ((when or datetime.now(timezone.utc)).date().isoformat(), old))]
    words = [w.lower() for w in watch]
    rows.sort(key=lambda r: (not any(w in r['title'].lower() for w in words), r['due'] or '9999', r['number']))
    return rows


def record_item(a, url, html, checked):
    """Save an item's own page. Returns (the item, 'new', 'changed' or 'same')."""
    n = number(url); home = a.profile['meetings_url']; i = parse_item(html, url)
    if not n or not i['recognised']: raise ValueError('This page did not look like a forthcoming decision, so nothing was recorded.')
    from_alerts(a)
    data = dict(key_decision=i['key_decision'], other=json.dumps(i['other'], ensure_ascii=False),
                documents=json.dumps(i['documents'], ensure_ascii=False))
    fp = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    with a.connect() as db:
        db.execute('INSERT OR IGNORE INTO plan_items(number,url,title,first_seen) VALUES(?,?,?,?)', (n, item_url(home, n), i['title'], checked))
        old = db.execute('SELECT * FROM plan_items WHERE number=?', (n,)).fetchone()
        result = 'new' if not old['fingerprint'] else 'changed' if old['fingerprint'] != fp else 'same'
        if result != 'same':
            _keep(a, str(n), checked, html)
            if result == 'changed': _changes(db, n, old, data, data, checked)
        db.execute("UPDATE plan_items SET key_decision=?,other=?,documents=?,fingerprint=?,read=?,maker=COALESCE(NULLIF(maker,''),?) WHERE number=?",
                   (*data.values(), fp, checked, i['maker'], n))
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

WINDOWS = ('coming', 'recent', 'past', 'dropped', 'alerts', 'all')


def listing(a, window='coming', query='', watch=(), watched=False, limit=1000, committee='', private=False, today=None):
    """Forthcoming decisions with the evidence for each, and any officer decision notice made from them."""
    from decisions import days_between
    if window not in WINDOWS: raise ValueError('Choose which items to show.')
    from_alerts(a)
    today = (today or date.today()).isoformat()
    since = (datetime.now(timezone.utc) - timedelta(days=RECENT_DAYS)).isoformat()
    with a.connect() as db:
        rows = [dict(r) for r in db.execute('SELECT * FROM plan_items')]
        moves = {}; made = {}; entries = {}; latest = {}
        for c in db.execute('SELECT * FROM plan_changes ORDER BY detected'): moves.setdefault(c['number'], []).append(dict(c))
        for d in db.execute('SELECT number,title,url,published,issue FROM decisions WHERE issue IS NOT NULL ORDER BY number'):
            made.setdefault(d['issue'], []).append(dict(d))
        docs = {r['id']: dict(r) for r in db.execute('SELECT id,url,title,committee,read FROM plan_docs ORDER BY id DESC')}
        for e in db.execute('SELECT * FROM plan_entries ORDER BY plan DESC'): entries.setdefault(e['number'], []).append(dict(e))
        last = db.execute('SELECT max(checked) FROM plan_checks').fetchone()[0] or ''
    for p in docs.values():
        if p['read']: latest.setdefault(p['committee'], p['id'])
    def state(r):
        seen = entries.get(r['number'], [])
        if not seen and not r['listed']: return 'alerts'
        open_ = r['status'].lower() in UNDECIDED
        held = [e for e in seen if not e['missing_since'] and docs[e['plan']]['read']]
        # Left out of the committee's latest plan, or taken off a plan, without the council showing an outcome.
        newest = {latest.get(docs[e['plan']]['committee']) for e in seen} - {None}
        if open_ and newest and not any(e['plan'] in newest for e in held) and r['listed'] < min(docs[n]['read'] for n in newest): return 'dropped'
        return 'past' if (r['due'] and r['due'] < today) or not open_ else 'coming'
    for r in rows: r['state'] = state(r)
    counts = {s: sum(r['state'] == s for r in rows) for s in ('coming', 'past', 'dropped', 'alerts')}
    committees = sorted({r['maker'] for r in rows if r['maker'] and r['state'] != 'alerts'})
    words = [' '.join((x or y).casefold().split()) for x, y in re.findall(r'"([^"]+)"|(\S+)', query[:1000])]
    out = []
    for r in rows:
        if window == 'recent':
            if r['state'] == 'alerts' or not (r['changed'] >= since or r['published'] >= since[:10]): continue
        elif window != 'all' and r['state'] != window: continue
        if committee and r['maker'] != committee: continue
        if private and 'exempt' not in r['restriction'].lower(): continue
        r['other'] = json.loads(r['other'])
        body = ' '.join([str(r['number']), r['title'], r['maker'], r['officer'], *r['other'].values()]).casefold()
        if not all(w in body for w in words): continue
        r['watch'] = [t for t in watch if t.casefold() in body]
        if watched and not r['watch']: continue
        r['documents'] = json.loads(r['documents'])
        r['changes'] = moves.get(r['number'], []); r['decisions'] = made.get(r['number'], [])
        r['new'] = r['published'] >= since[:10]
        r['notice_days'] = days_between(r['published'], r['due']) if re.match(r'\d', r['due_text']) else None
        r['plans'] = [dict(title=docs[e['plan']]['title'], url=docs[e['plan']]['url'], due_text=e['due_text'], first_seen=e['first_seen'],
                           previous_check=e['previous_check'], missing_since=e['missing_since']) for e in entries.get(r['number'], [])]
        r.pop('fingerprint'); out.append(r)
    if window == 'coming': out.sort(key=lambda r: (r['due'] or '9999', r['maker'], r['title']))
    elif window in ('past', 'dropped'): out.sort(key=lambda r: (r['due'], r['number']), reverse=True)
    else: out.sort(key=lambda r: (r['published'] or r['first_seen'][:10], r['number']), reverse=True)
    shown = out[:limit]
    lookup = a.lookup([d['url'] for r in shown for d in r['documents']])
    for r in shown: r['documents'] = [dict(d, doc_id=lookup.get(d['url'])) for d in r['documents']]
    return dict(items=shown, total=len(out), last_read=last, counts=counts, committees=committees, page=urljoin(a.profile['meetings_url'], HOME),
                plans=sum(bool(p['read']) for p in docs.values()), unread=sum(not p['read'] for p in docs.values()), mentions=sum(bool(r['watch']) for r in out))


def annotate(a, notices):
    """For decision notices: the forthcoming item each came from, if its issue number is one this archive knows.
    No match proves nothing: Bristol's notices usually get a new issue number of their own."""
    with a.connect() as db:
        items = {r['number']: dict(r) for r in db.execute('SELECT number,url,published,due_text FROM plan_items')}
    for r in notices: r['plan'] = items.get(r.get('issue'))


def counts(a, since):
    """For the To do page. 'due' stays false until the plans have been read once, so nobody is nagged to start."""
    with a.connect() as db:
        last = db.execute('SELECT max(checked) FROM plan_checks').fetchone()[0] or ''
        one = lambda where, *args: db.execute('SELECT count(*) FROM plan_items WHERE ' + where, args).fetchone()[0]
        out = dict(last_read=last, new=one('plan>0 AND published>=? AND first_seen>=?', since[:10], since), changed=one('changed>=?', since))
    out['due'] = bool(last) and (datetime.now(timezone.utc) - datetime.fromisoformat(last)).days >= CHECK_DAYS
    return out
