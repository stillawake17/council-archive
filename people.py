"""People: where senior council officers have worked, and what the archive holds about an organisation they join later.

The records are the user's own, kept in one file on this computer because a career can cross several councils. Every post
needs a source. The app suggests officers from names printed beside a senior job title in papers, but only the user adds
anyone. Nothing here looks people up online, and only job titles, employers, dates and sources are kept.

Dealings with a later employer are found by name in decisions, contracts and papers. They show what happened while the
officer was in post. They do not show that the officer influenced it."""
import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, timedelta
from urllib.parse import urlparse

QUIET_DAYS = 120        # a current officer not named at all for this long is a sign to look into
UNTITLED_DAYS = 180     # nor shown in their post for this long; titles are printed less often than names
RULES = 5             # raise this when names_in changes, so papers already read are read again
GAP_DAYS = 550          # a longer gap than this between mentions starts a new period
PAPERS = 60             # papers listed for one employer and council
PAPERS_ELSEWHERE = 20   # the same, for councils where the person has no recorded post
scanning = threading.Lock()


class Store:
    """The user's records of people, shared by every council in the app."""
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT, also TEXT DEFAULT '', note TEXT DEFAULT '', created TEXT);
            CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY, person INTEGER, council TEXT DEFAULT '', organisation TEXT, also TEXT DEFAULT '',
                title TEXT DEFAULT '', started TEXT DEFAULT '', ended TEXT DEFAULT '', source TEXT, source_url TEXT DEFAULT '',
                confirmed INTEGER DEFAULT 0, seen_from TEXT DEFAULT '', seen_to TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS ignored(council TEXT, name TEXT, PRIMARY KEY(council,name));
            CREATE TABLE IF NOT EXISTS namesakes(person INTEGER, council TEXT, PRIMARY KEY(person,council));
            CREATE TABLE IF NOT EXISTS marks(post INTEGER, ref TEXT, mark TEXT, PRIMARY KEY(post,ref));
            ''')
            import councillors
            councillors.initialise(db)
            import whodecided
            whodecided.initialise(db); import inspection; inspection.initialise(db)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30); db.row_factory = sqlite3.Row
        try:
            with db: yield db
        finally: db.close()

    def all(self):
        with self.connect() as db:
            posts = {}
            for r in db.execute('SELECT * FROM posts'): posts.setdefault(r['person'], []).append(dict(r))
            people = [dict(r, posts=posts.get(r['id'], [])) for r in db.execute('SELECT * FROM people ORDER BY name COLLATE NOCASE')]
        for p in people: p['posts'].sort(key=lambda x: (low(x['started']) or x['seen_from'] or low(x['ended']) or '9999', x['id']), reverse=True)
        return people

    def one(self, ident):
        p = next((p for p in self.all() if p['id'] == int(ident)), None)
        if not p: raise ValueError('That person is no longer in your list.')
        return p


# ---------- dates the user may only half know ----------
def part_date(text):
    """'2019', '2019-06' or '2019-06-30'. The user may type 06/2019 or 30/06/2019."""
    t = str(text or '').strip()
    if not t: return ''
    m = re.fullmatch(r'(?:(?:(\d{1,2})[/.])?(\d{1,2})[/.])?(\d{4})', t)
    if m: t = '-'.join(x.zfill(2) for x in (m[3], m[2], m[1]) if x)
    try:
        if not re.fullmatch(r'\d{4}(-\d\d){0,2}', t): raise ValueError
        date.fromisoformat(low(t))
    except ValueError: raise ValueError('Give dates as a year, month/year or day/month/year, for example 2019, 06/2019 or 30/06/2019.') from None
    return t


def low(d):
    """The earliest day a part date could mean."""
    return d + '-01-01'[len(d) - 4:] if d else ''


def high(d):
    """The latest day a part date could mean."""
    if not d or len(d) == 10: return d
    if len(d) == 4: return d + '-12-31'
    y, m = int(d[:4]), int(d[5:])
    return (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).isoformat()


# ---------- changes the user makes ----------
def _text(data, name, limit=500): return ' '.join(str(data.get(name) or '').split())[:limit]


def change(store, data, archives):
    """One change to the records. Returns the person's id, or None."""
    from archive import now
    what = data.get('what')
    def add_posts(db, n, council, titles):
        for t in titles:
            d = t['doc']; job, org = employer(t['title'], archives[council].profile['name']); where = ', '.join(x for x in (d['title'], ' '.join((d['committee'] + ' ' + d['meeting']).split()), f"page {d['page']}") if x)
            db.execute('INSERT INTO posts(person,council,organisation,title,source,source_url,confirmed,seen_from,seen_to) VALUES(?,?,?,?,?,?,0,?,?)',
                       (n, '' if org else council, org or archives[council].profile['name'], job, where, f"/pdf/{council}/{d['id']}#page={d['page']}", t['first'], t['last']))
    if what == 'accept':
        # Titles are either plain names for one council, or {council, title} when several councils were looked at together.
        wanted = data.get('titles'); found = []
        pairs = None if not isinstance(wanted, list) else {(t['council'], t['title']) if isinstance(t, dict) else (data.get('council'), t) for t in wanted}
        for council in dict.fromkeys([data.get('council')] if not pairs else [c for c, t in sorted(pairs)]):
            a = archives.get(council); s = next((s for s in suggestions(store, a, council, everyone=True) if s['name'] == data.get('name')), None) if a else None
            if not s: raise ValueError('That name is no longer among the suggestions.')
            found.append((council, [t for t in s['titles'] if pairs is None or (council, t['title']) in pairs]))
        with store.connect() as db:
            n = db.execute('INSERT INTO people(name,created) VALUES(?,?)', (_text(data, 'name', 120), now())).lastrowid
            for council, titles in found: add_posts(db, n, council, titles)
        return n
    if what == 'join':      # the user has checked that a name at another council is the person they follow
        person = store.one(data.get('person') or 0); council = str(data.get('where') or '')
        titles = elsewhere(archives[council], person) if council in archives else []
        if not titles: raise ValueError('That is no longer in the papers.')
        with store.connect() as db: add_posts(db, person['id'], council, titles)
        return person['id']
    with store.connect() as db:
        exists = lambda table, n: db.execute(f'SELECT * FROM {table} WHERE id=?', (int(n or 0),)).fetchone()
        if what == 'person':
            name = _text(data, 'name', 120)
            if not name: raise ValueError('Enter a name.')
            row = (name, _text(data, 'also', 300), str(data.get('note') or '').strip()[:4000])
            if data.get('id'):
                db.execute('UPDATE people SET name=?,also=?,note=? WHERE id=?', (*row, int(data['id']))); return int(data['id'])
            return db.execute('INSERT INTO people(name,also,note,created) VALUES(?,?,?,?)', (*row, now())).lastrowid
        if what == 'post':
            if not exists('people', data.get('person')): raise ValueError('That person is no longer in your list.')
            council = _text(data, 'where'); council = council if council in archives else ''
            organisation = archives[council].profile['name'] if council else _text(data, 'organisation', 200)
            if not organisation: raise ValueError('Enter the organisation.')
            started, ended = part_date(data.get('started')), part_date(data.get('ended'))
            if started and ended and low(started) > high(ended): raise ValueError('The end date must follow the start date.')
            source = _text(data, 'source', 1000)
            if not source: raise ValueError('Add a source: a web address, or the document where you saw it.')
            old = exists('posts', data.get('id'))
            row = dict(council=council, organisation=organisation, also=_text(data, 'also', 300), title=_text(data, 'title', 200), started=started, ended=ended, source=source,
                       source_url=source if urlparse(source).scheme in ('http', 'https') else old['source_url'] if old and old['source'] == source else '', confirmed=int(bool(data.get('confirmed'))))
            if old: db.execute('UPDATE posts SET ' + ','.join(f'{k}=?' for k in row) + ' WHERE id=?', (*row.values(), old['id']))
            else: db.execute(f"INSERT INTO posts(person,{','.join(row)}) VALUES(?{',?' * len(row)})", (int(data['person']), *row.values()))
            return int(data['person'])
        if what == 'deletepost':
            p = exists('posts', data.get('id'))
            if p:
                db.execute('DELETE FROM posts WHERE id=?', (p['id'],)); db.execute('DELETE FROM marks WHERE post=?', (p['id'],))
            return p['person'] if p else None
        if what == 'deleteperson':
            n = int(data.get('id') or 0)
            db.execute('DELETE FROM marks WHERE post IN (SELECT id FROM posts WHERE person=?)', (n,))
            db.execute('DELETE FROM posts WHERE person=?', (n,)); db.execute('DELETE FROM namesakes WHERE person=?', (n,)); db.execute('DELETE FROM people WHERE id=?', (n,)); return None
        if what == 'alias':     # a suggested name is another spelling of someone already listed
            p = exists('people', data.get('person')); name = _text(data, 'name', 120)
            if not p or not name: raise ValueError('Choose who this is.')
            db.execute('UPDATE people SET also=? WHERE id=?', (', '.join(x for x in (p['also'], name) if x), p['id'])); return p['id']
        if what == 'namesake':  # someone else with the same name
            db.execute('INSERT OR IGNORE INTO namesakes VALUES(?,?)', (int(data['person']), _text(data, 'where'))); return int(data['person'])
        if what == 'ignore':
            for c in data.get('councils') or [_text(data, 'council')]: db.execute('INSERT OR IGNORE INTO ignored VALUES(?,?)', (str(c), _text(data, 'name')))
            return None
        if what == 'mark':
            mark = data.get('mark') or ''; key = (int(data['post']), _text(data, 'ref', 800))
            if mark not in ('relevant', 'unrelated', ''): raise ValueError('Unknown mark.')
            db.execute('DELETE FROM marks WHERE post=? AND ref=?', key)
            if mark: db.execute('INSERT INTO marks VALUES(?,?,?)', (*key, mark))
            return None
    raise ValueError('Unknown change.')


# ---------- names beside senior job titles in papers ----------
_WORD = r"[A-Z][a-zà-ÿ]+(?:['’-][A-Z]?[a-zà-ÿ]+)*"
_NAME = rf"{_WORD}(?: [A-Z]\.?)?(?: (?:Mc|Mac|O['’]|[Dd]e |[Ll]e |van )?{_WORD}){{1,2}}"
_SENIOR = (r"(?:(?:Interim|Acting|Deputy|Assistant|Joint|Corporate|Executive|Strategic|Service) )*(?:Director|Chief Executive(?: Officer)?|Chief Finance Officer|"
           r"Chief Operating Officer|Monitoring Officer|City Solicitor|Head of)\b")
_FOUND = re.compile(rf"({_NAME})[ \t]*(?:[,:(–-]|\n|\s[Jj]ob [Tt]itle:)\s*({_SENIOR})([^\n.;()]{{0,80}})(\n[^\n.;()]{{0,60}})?")
# 'Executive Director lead: Someone Else' on the next line is the start of another entry, not the title of the person above.
_NEXT_ENTRY = re.compile(rf"\s*(?:(?:[Ll]ead|LEAD|[Ss]ponsor|[Ss]ign)\b|[^\n:]{{0,60}}:\s*(?P<who>{_NAME}))")
# People introduced as members, not officers.
_MEMBER = re.compile(r'(?:\b(?:Cllr|Councillor|Mayor)\.?|\b(?:Chair|Vice[- ]Chair|Cabinet [Mm]ember|Ward [Mm]ember|Committee [Mm]embers?)(?: [Ll]ead)?:)\s*$')
_NOT_NAMES = set('''team director directors executive chief officer officers committee council councils councillor cllr review service services city head report
 reports author lead owner risk project board manager partner support statutory paid strategic interim acting deputy assistant finance legal equality equalities
 inclusion policy public health adult adults children childrens people place growth regeneration resources housing education transport property corporate
 democratic digital commissioning communities community management area group mayor member members chair present attendance apologies agenda item page date
 approved approval signed sign off section business change human environment economy development planning strategy governance internal audit external road centre
 bristol the and for with from all other contact name title role responsible senior presenting consultation cabinet scrutiny commission directorate department
 dear yours sincerely january february march april june july august september october november december monday tuesday wednesday thursday friday saturday
 sunday thornton england county borough district national local authority programme delivery operations customer waste energy culture
 reference routine severance payments communication communications technology dispute resolution schools forum update independent verbal clinical quality social care mayors transformation portfolio industrial agency pensions trust
 that mr mrs ms miss dr sponsor capital investment post designation mass vaccination financial deficit shareholder liaison minimum maximum'''.split())
_ELSEWHERE = re.compile(r'\b(NHS|Trust|Ltd|Limited|LLP|plc|CIC|University|College|Police|Constabulary|Charity|Association|Foundation|Hospital|Academy|Combined Authority|Ofsted|CCG|ICB|NBT|UHBW|AWP|BNSSG|Sirona|Savills|Centre|Architects|Clinical|Institute|Chamber|Holdings|Farm|Federation)\b')
_STOP = re.compile(r'(Date|Page|Email|Tel|Report|Reports|Contact|Cllr|Councillor|Name|Job|Ward|Apologies|Also|Committee|Proposal|Purpose|Director)\b')
_RANKS = {'executive', 'deputy', 'assistant', 'strategic'}
_SMALL = {'of', 'and', 'for', 'the', 'to', 'in'}
_PLAIN = {'interim', 'acting', 'of', 'for', 'and', 'the', 'service', 'services', 'officer'}
_OPEN_END = re.compile(r'(\b(?:of|and|for)|[&,:–-])\s*$')


def _title(start, rest, more):
    """The job title as printed, without whatever sentence follows it."""
    if more and (_OPEN_END.search(rest) or start.endswith('Head of') and not rest.strip()): rest += ' ' + more.strip()
    out = []
    for w in re.sub(r'\s[–—-]\s', ' - ', rest.replace('&', ' and ')).split():
        if _STOP.match(w) or re.search(r'\d|@', w) or w[0].islower() and w not in _SMALL: break
        out.append(w)
    text = re.sub(r'\s+([,:])', r'\1', ' '.join([start, *out]))
    while text != 'Head of':
        shorter = re.sub(r'(?:[\s,:–—-]+|\s(?:of|and|for|the|to|in))$', '', text)
        if shorter == text: break
        text = shorter
    return 'Head of' if text == 'Head' else text


def title_key(title):
    """'Director: Finance', 'Finance Director' and 'Interim Director of Finance' are the same post."""
    words = re.findall(r'[a-z0-9]+', title.lower().replace("'", '').replace('’', ''))
    return frozenset(w.rstrip('s') for w in words if w not in _PLAIN)


def same_post(a, b):
    """Whether two title keys are one post. 'Chief Executive' and 'Chief Executive and Head of Paid Service' are; a deputy is not."""
    top = {'chief', 'executive'}; lower = {'deputy', 'assistant', 'director', 'finance', 'internal'}
    small, big = sorted((a, b), key=len)
    if len(small) >= 3 and small <= big and not (big - small) & _RANKS: return True     # one is printed with extra words
    return bool(a) and (a == b or top <= a and top <= b and not (a | b) & lower)


def _tidy(title, first_names, own=''):
    """Cut a printed title where the next person in a list begins, and drop the council's own name. Another council's name is kept."""
    title = re.split(r",\s+[A-Z][\w'’-]+ [A-Z][\w'’-]+ [-–] |,?\s*(?:and\s+)?(?:Executive |Service |Strategic )?Directors\b", title)[0] or title
    words = title.split()
    for i in range(2, len(words) - 1):
        if words[i] in first_names and re.match(r'[A-Z]', words[i + 1]): words = words[:i]; break
    if words[-1] in first_names and len(words) > 2: words = words[:-1]
    place = set(_place(own).split())
    def council(m):
        named = m['named'] or ''
        return '' if not own or m['bcc'] or place <= set(named.casefold().split()) or not words[0] else ', ' + named
    t = re.sub(r"[,:–-]?\s*(?:at )?(?:(?P<bcc>BCC)\b|(?P<named>(?:[A-Z][\w']+ )+Council)\b).*$", council, ' '.join(words))
    t = re.sub(r'[\s,/]*(?:(?:and|/) (?:Section|Deputy)\b.*|/ ?Deputy.*|\bS)$', '', t)
    return _title(t, '', '') or title


_ORG = re.compile(_ELSEWHERE.pattern[:-3] + r'|Council|Company|Group|Partnership|Network|Homes|Artists|Society|Bristol|[A-Z]{2,}[a-z]?)\b')
_BARE = re.compile(r"(?:(?:Interim|Acting|Managing|Deputy|Joint|Operations|Programme|Regional|Artistic|Creative|Executive|Company|Founding|Development) )*"
                   r"(?:Director|Chief Executive(?: Officer)?|CEO)(?: and [A-Z][\w-]+)?")
# Words naming a part of a council, so that 'Executive Director, Growth and Regeneration' is read as one post, not an employer.
_DEPT = (_NOT_NAMES | set('''integrated enabling economic cultural neighbourhoods neighbourhood highways procurement commercial workforce hr ict it send hra
 safeguarding climate sustainability resilience estates assets infrastructure revenues benefits libraries parks leisure tourism skills employment
 learning family families early years adult adults health wellbeing prevention performance insight data analytics customers contracts major projects
 city planning development partnership partnerships homes accessible travellers private asc harbour authority master electoral registration'''.split())) - {'bristol', 'trust', 'england', 'national', 'thornton'}
_ROLE = re.compile(r'\b(?:Chair|Co-Chair|Officer|Lead|Member|Verbal|Manager)\b')


def employer(title, own=''):
    """(job, organisation) for a title printed with someone's employer, as in 'Director, Quay Trust'. The organisation is '' for council posts."""
    parts = [x.strip() for x in title.split(', ')]; mine = set(own.casefold().split()) | {'the', 'city', 'council'}
    for i in range(1, len(parts)):
        words = [w for w in re.findall(r"[\w'’]+", parts[i]) if w.lower() not in _SMALL]
        if not words or _ROLE.search(parts[i]) or all(w.casefold() in _DEPT or w.casefold() in mine for w in words): continue
        if _ORG.search(parts[i]) or i == 1 and _BARE.fullmatch(parts[0]):
            return ', '.join(parts[:i]), re.split(r'\s[–-]\s', ', '.join(parts[i:]))[0].strip()
    return title, ''


def names_in(text):
    """[(name, title)] for people printed beside a senior job title."""
    out = []; at = 0
    while m := _FOUND.search(text, at):
        at = m.end(1)       # a rejected name must not hide the entry that follows it
        name = ' '.join(m[1].replace('’', "'").split()); words = re.split(r'[ -]', name.lower())
        if any(w.strip('.').replace("'", '') in _NOT_NAMES for w in words) or _MEMBER.search(text[max(0, m.start() - 24):m.start()]): continue
        after = _NEXT_ENTRY.match(text, m.end(2)) if '\n' in text[m.end(1):m.start(2)] else None
        if after and (not after['who'] or not any(w in _NOT_NAMES for w in re.split(r'[ -]', after['who'].lower()))): continue
        title = _title(m[2], m[3], m[4])
        if title == 'Head of' or 'Sign' in title: continue
        if m[4] and _ELSEWHERE.search(m[4]) and not _ELSEWHERE.search(title):     # the employer printed on the line below
            org = re.split(r'\s(?:Date|Page|Email|Tel|Report|Contact)\b|\s(?!(?:of|and|for|the)\b)[a-z]|\d|@', m[4].strip())[0].strip(' ,:–-')
            if _ELSEWHERE.search(org): title += ', ' + org
        out.append((name, title)); at = m.end()
    return out


_COUNCILLOR = 'Councillor'    # stored in place of a job title
_CLLR = re.compile(rf"\b(?:Cllrs?|Councillors?)\.? ({_NAME})")


def councillors_in(text):
    out = set()
    for m in _CLLR.finditer(text):
        words = ' '.join(m[1].replace('’', "'").split()).split()
        while len(words) > 2 and words[-1].lower() in _NOT_NAMES: words.pop()       # 'Cllr Jo Bloggs Chair'
        if not any(w.lower() in _NOT_NAMES for w in words): out.add(' '.join(words))
    return out


def initialise(a):
    with a.connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS officer_mentions(doc_id INTEGER, page INTEGER, name TEXT, title TEXT);
        CREATE INDEX IF NOT EXISTS officer_doc ON officer_mentions(doc_id);
        CREATE TABLE IF NOT EXISTS officer_scan(doc_id INTEGER PRIMARY KEY, mark TEXT);
        CREATE TABLE IF NOT EXISTS member_parties(doc_id INTEGER, page INTEGER, name TEXT, party TEXT);
        CREATE INDEX IF NOT EXISTS member_party_doc ON member_parties(doc_id);
        ''')


def scan(a):
    """Read papers that are new or have changed (or been OCRed) since the last scan. A first scan takes well under a minute."""
    from councillors import parties_in
    with scanning:
        with a.connect() as db:
            done = {r['doc_id']: r['mark'] for r in db.execute('SELECT * FROM officer_scan')}
            marks = {r['id']: f"{RULES}|{r['stamp']}|{r['warning']}" for r in db.execute('SELECT id,stamp,warning FROM docs')}
            fresh = {i for i, m in marks.items() if done.get(i) != m}; stale = fresh | (done.keys() - marks.keys())
            if not stale: return
            rows = db.execute('''SELECT doc_id,page,body FROM pages WHERE pages MATCH 'body:(director OR "chief executive" OR "head of" OR "monitoring officer" OR "city solicitor" OR "chief finance officer" OR "chief operating officer" OR cllr OR cllrs OR councillor OR councillors)' ''') if fresh else ()
            found = set(); members = {}; parties = set()
            for r in rows:
                i = int(r['doc_id'])
                if i not in fresh: continue
                found.update((i, int(r['page']), n, t) for n, t in names_in(r['body']))
                parties.update((i, int(r['page']), n, party) for n, party in parties_in(r['body']))
                for n in councillors_in(r['body']): members.setdefault((i, n), int(r['page']))
            found.update((i, page, n, _COUNCILLOR) for (i, n), page in members.items())
        with a.connect() as db:
            db.executemany('DELETE FROM officer_mentions WHERE doc_id=?', [(i,) for i in stale if i in done])
            db.executemany('DELETE FROM member_parties WHERE doc_id=?', [(i,) for i in stale if i in done])
            db.executemany('INSERT INTO member_parties VALUES(?,?,?,?)', sorted(parties))
            db.executemany('DELETE FROM officer_scan WHERE doc_id=?', [(i,) for i in stale if i in done])
            db.executemany('INSERT INTO officer_mentions VALUES(?,?,?,?)', sorted(found))
            db.executemany('INSERT INTO officer_scan VALUES(?,?)', [(i, marks[i]) for i in fresh])


def _paper(title): return re.sub(r'\s*PDF\s+[\d.]+\s*[KMG]B\s*$', '', title or 'Council paper').replace(' ,', ',').strip(' ,')


def _latest_run(days):
    """First and last day of the latest unbroken run, so one stray early mention does not stretch the period."""
    days = sorted(days)
    if not days: return '', ''
    first = days[-1]
    for d in reversed(days):
        if (date.fromisoformat(first) - date.fromisoformat(d)).days > GAP_DAYS: break
        first = d
    return first, days[-1]


def _wording(names):
    """The commonest printed form of a title, or a fuller one if that is also common, as line ends cut titles short."""
    best = max(names, key=lambda n: (names[n], len(n)))
    for n in sorted(names, key=lambda n: (-names[n], n)):
        if title_key(best) < title_key(n) and names[n] >= names[best] / 5: best = n
    return best


def _mentions(a):
    """{name: {title key: dict(title, docs, first, last, doc)}}, dated by each paper's meeting."""
    from planning import meeting_date
    out = {}; days = {}; tidy = {}
    with a.connect() as db:
        rows = db.execute('SELECT m.page,m.name,m.title,d.id,d.title AS paper,d.committee,d.meeting FROM officer_mentions m JOIN docs d ON d.id=m.doc_id').fetchall()
    members = {}
    for r in rows:
        if r['title'] == _COUNCILLOR: members[r['name']] = members.get(r['name'], 0) + 1
    rows = [r for r in rows if r['title'] != _COUNCILLOR]; first_names = {r['name'].split()[0] for r in rows}
    for r in rows:
        if r['meeting'] not in days: days[r['meeting']] = meeting_date(r['meeting'] or '')
        if r['title'] not in tidy: tidy[r['title']] = _tidy(r['title'], first_names, a.profile.get('name', ''))
        day = days[r['meeting']]; title = tidy[r['title']]
        t = out.setdefault(r['name'], {}).setdefault(title_key(title), dict(names={}, docs=set(), days=set(), doc=None, at=''))
        t['names'][title] = t['names'].get(title, 0) + 1; t['docs'].add(r['id'])
        if t['doc'] is None or day > t['at']: t['at'] = day; t['doc'] = dict(id=r['id'], page=r['page'], title=_paper(r['paper']), committee=r['committee'] or '', meeting=r['meeting'] or '')
        if day: t['days'].add(day)
    # Lists and headings can put a job title after a councillor's name. Anyone called a councillor in more papers is not an officer here.
    for name in [n for n, ts in out.items() if members.get(n, 0) > len(set().union(*(t['docs'] for t in ts.values())))]: del out[name]
    for titles in out.values():
        for k in sorted(titles, key=len):       # a bare 'Director', or a title cut off by a line end, joins the fullest version of it
            fuller = [j for j in titles if k < j and (len(k) == 1 or not (j - k) & _RANKS)]
            if not fuller: continue
            big = titles[max(fuller, key=lambda j: len(titles[j]['docs']))]; small = titles.pop(k); big['docs'] |= small['docs']
            if len(k) > 1:
                big['days'] |= small['days']
                if len(k) >= 3:     # show the wording most papers use, not the longest
                    for n, c in small['names'].items(): big['names'][n] = big['names'].get(n, 0) + c
                if small['at'] > big['at']: big.update(at=small['at'], doc=small['doc'])
        for t in titles.values():
            t['title'] = _wording(t['names']); t['first'], t['last'] = _latest_run(t['days'])
    return out


def _names(person): return [n for n in [person['name'], *re.split(r'\s*[,;]\s*', person['also'])] if n]


def suggestions(store, a, council, query='', heads=False, recent=False, everyone=False, today=None, council_only=False):
    """People named beside a senior title in at least two papers, whom the user has neither added nor turned down."""
    scan(a); words = query.casefold().split(); since = ((today or date.today()) - timedelta(days=730)).isoformat()
    with store.connect() as db: other = {r['person'] for r in db.execute('SELECT person FROM namesakes WHERE council=?', (council,))}
    have = {n.casefold() for p in store.all() if p['id'] not in other for n in _names(p)}
    with store.connect() as db: have |= {r['name'].casefold() for r in db.execute('SELECT name FROM ignored WHERE council=?', (council,))}
    import councillors
    out = []; known = councillors.names(store, council)
    for name, titles in _mentions(a).items():
        if name.casefold() in have: continue
        if name.casefold() in known and len(set().union(*(t['docs'] for t in titles.values()))) < 10: continue     # an officer can share a councillor's name
        rows = sorted((dict(title=t['title'], job=employer(t['title'], a.profile.get('name', ''))[0], organisation=employer(t['title'], a.profile.get('name', ''))[1], docs=len(t['docs']), first=t['first'], last=t['last'], doc=t['doc'], head=bool(re.search(r'\bHead\b(?! of Paid)', t['title']))) for t in titles.values() if len(t['docs']) >= 2),
                      key=lambda t: (t['last'], t['docs']), reverse=True)
        if not rows: continue
        s = dict(name=name, titles=rows, docs=len(set().union(*(t['docs'] for t in titles.values()))), last=max(t['last'] for t in rows), senior=any(not t['head'] for t in rows))
        if not everyone and (not heads and not s['senior'] or recent and s['last'] < since or council_only and all(t['organisation'] for t in rows)): continue
        body = ' '.join([name, *(t['title'] for t in rows)]).casefold()
        if all(w in body for w in words): out.append(s)
    return sorted(out, key=lambda s: (-s['docs'], s['name']))


def suggestions_everywhere(store, archives, query='', heads=False, recent=False, today=None, council_only=False):
    """Suggestions from every council, one entry a name. The same name at two councils may be two people, so each title says where."""
    out = {}
    for council, a in list(archives.items()):
        for s in suggestions(store, a, council, query, heads, recent, today=today, council_only=council_only):
            e = out.setdefault(s['name'], dict(name=s['name'], titles=[], docs=0, last='', councils=[], most=0))
            e['titles'] += [dict(t, council=council, council_name=a.profile['name']) for t in s['titles']]; e['councils'].append(council)
            if s['docs'] > e['most']: e['most'] = s['docs']; e['main'] = council
            e['docs'] += s['docs']; e['last'] = max(e['last'], s['last'])
    return sorted(out.values(), key=lambda s: (-s['docs'], s['name']))


def refresh(store, archives):
    """Bring 'named in papers' dates up to date for the posts people are recorded in, as new papers arrive."""
    people = store.all(); changes = []
    for council in {x['council'] for p in people for x in p['posts'] if x['council'] in archives}:
        scan(archives[council]); found = _mentions(archives[council])
        for p in people:
            titles = [t for n in _names(p) for t in found.get(n, {}).items()]
            for x in (x for x in p['posts'] if x['council'] == council):
                seen = [t for k, t in titles if t['last'] and same_post(k, title_key(x['title']))]
                if not seen: continue
                first = min([t['first'] for t in seen] + [x['seen_from'] or '9999']); last = max([t['last'] for t in seen] + [x['seen_to']])
                if (first, last) != (x['seen_from'], x['seen_to']): changes.append((first, last, x['id']))
    if changes:
        with store.connect() as db: db.executemany('UPDATE posts SET seen_from=?,seen_to=? WHERE id=?', changes)


def superseded(person, post):
    """Whether a post with no end date was followed by a newer one at the same council."""
    begin = lambda p: low(p['started']) or p['seen_from']
    return any(p['id'] != post['id'] and p['council'] == post['council'] and begin(p) > begin(post) and (p['seen_to'] or begin(p)) > (post['seen_to'] or begin(post)) for p in person['posts'])


# ---------- signs of a move ----------
def _phrase(name): return '"' + ' '.join(name.replace('"', ' ').split()) + '"'


def _days(a, b): return (date.fromisoformat(b) - date.fromisoformat(a)).days


def signs(store, a, council, today=None):
    """For people recorded as still in post here: not shown lately, someone else in the post, or a new title."""
    from planning import meeting_date
    refresh(store, {council: a}); today = (today or date.today()).isoformat(); found = _mentions(a); out = []
    with a.connect() as db:
        dated = {r['id']: meeting_date(r['meeting'] or '') for r in db.execute('SELECT id,meeting FROM docs')}
        newest = max((d for d in dated.values() if d and d <= today), default='')
        for p in store.all():
            current = [x for x in p['posts'] if x['council'] == council and not x['ended'] and not superseded(p, x)]
            if not current: continue
            mine = {n.casefold() for n in _names(p)}; notes = []
            rows = db.execute('SELECT DISTINCT doc_id FROM pages WHERE pages MATCH ?', (' OR '.join(_phrase(n) for n in _names(p)),))
            last = max((d for r in rows if (d := dated.get(int(r['doc_id']), '')) and d <= today), default='')
            shown = max(x['seen_to'] for x in current)
            if last and newest and _days(last, newest) >= QUIET_DAYS: notes.append(dict(kind='quiet', last=last, newest=newest))
            elif shown and newest and _days(shown, newest) >= UNTITLED_DAYS: notes.append(dict(kind='untitled', last=shown, newest=newest))
            for post in current:
                key = title_key(post['title'])
                if len(key) < 2: continue
                others = [dict(name=n, title=t['title'], first=t['first'], last=t['last'], doc=t['doc']) for n, ts in found.items() if n.casefold() not in mine
                          for k, t in ts.items() if same_post(k, key) and len(t['docs']) >= 2 and post['seen_to'] < t['last'] <= today]
                # Only the latest name matters: earlier ones are usually predecessors quoted in later papers.
                if others:
                    o = max(others, key=lambda o: o['last']); words = p['name'].lower().split()
                    notes.append(dict(o, kind='spelling' if o['name'].lower().split()[-1] == words[-1] and o['name'][0].lower() == words[0][0] else 'other'))
            held = {title_key(x['title']) for x in p['posts'] if x['council'] == council}; latest = max([shown] + [low(x['started']) for x in current])
            for k, t in ((k, t) for n, ts in found.items() if n.casefold() in mine for k, t in ts.items()):
                if len(t['docs']) >= 2 and latest < t['last'] <= today and not any(k <= h or h <= k or same_post(k, h) for h in held):
                    notes.append(dict(kind='title', title=t['title'], first=t['first'], last=t['last'], doc=t['doc']))
            if notes: out.append(dict(person=p['id'], name=p['name'], title=', '.join(x['title'] for x in current if x['title']), last=last, notes=notes))
    return out


def _place(name):
    """The part of a council's name that tells it from others: 'Bristol' for Bristol City Council."""
    return re.sub(r'\b(City|County|Borough|District|Metropolitan|Council|London|Royal|of|the)\b', '', name, flags=re.I).strip().casefold()


def elsewhere(a, person):
    """Senior titles printed beside this person's name at a council where they have no recorded post.

    Titles that name an organisation they are already recorded at are left out: officers are quoted in each other's papers."""
    from planning import meeting_date
    scan(a); names = {n.casefold() for n in _names(person)}; homes = [h for h in (_place(p['organisation']) for p in person['posts']) if len(h) > 2]; out = {}
    with a.connect() as db:
        first = {r[0].split()[0] for r in db.execute('SELECT DISTINCT name FROM officer_mentions WHERE title<>?', (_COUNCILLOR,))}
        rows = [r for n in names for r in db.execute('SELECT m.page,m.title,d.id,d.title AS paper,d.committee,d.meeting FROM officer_mentions m JOIN docs d ON d.id=m.doc_id WHERE m.name=? COLLATE NOCASE', (n,))]
    member = {r['id'] for r in rows if r['title'] == _COUNCILLOR}; rows = [r for r in rows if r['title'] != _COUNCILLOR]
    if len(member) > len({r['id'] for r in rows}): return []
    for r in rows:
        if any(h in r['title'].casefold() for h in homes): continue
        title = _tidy(r['title'], first, a.profile.get('name', '')); day = meeting_date(r['meeting'] or '')
        t = out.setdefault(title_key(title), dict(title=title, docs=set(), days=set(), doc=None, at='')); t['docs'].add(r['id'])
        if day: t['days'].add(day)
        if t['doc'] is None or day > t['at']: t['at'] = day; t['doc'] = dict(id=r['id'], page=r['page'], title=_paper(r['paper']), committee=r['committee'] or '', meeting=r['meeting'] or '')
    held = {title_key(p['title']) for p in person['posts']}; result = []
    for k, t in out.items():
        first_day, last = _latest_run(t['days'])
        result.append(dict(title=t['title'], docs=len(t['docs']), first=first_day, last=last, doc=t['doc'], same=any(same_post(k, h) for h in held)))
    return sorted(result, key=lambda t: (t['last'], t['docs']), reverse=True)


def signs_everywhere(store, archives, today=None):
    """Signs of a move from every council: in each person's own posts, and their name turning up at another council."""
    out = []; covered = []
    with store.connect() as db: other = {(r['person'], r['council']) for r in db.execute('SELECT * FROM namesakes')}
    for council, a in list(archives.items()):
        name = a.profile['name']; out += [dict(s, council=council, council_name=name) for s in signs(store, a, council, today)]
        with a.connect() as db: covered.append(dict(id=council, name=name, papers=db.execute('SELECT count(*) FROM docs').fetchone()[0]))
        for p in store.all():
            if not p['posts'] or any(x['council'] == council for x in p['posts']) or (p['id'], council) in other: continue
            titles = elsewhere(a, p)
            if titles: out.append(dict(person=p['id'], name=p['name'], title='', last='', council=council, council_name=name, notes=[dict(t, kind='elsewhere') for t in titles[:3]]))
    return dict(signs=sorted(out, key=lambda s: (s['name'].casefold(), s['council_name'])), councils=covered)


# ---------- dealings with a later employer ----------
_SUFFIX = r'(?: (?:limited|ltd|plc|llp|lp|inc|cic|uk|company|co))+$'


def _plain(t): return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', str(t or '').lower().replace('&', ' and ').replace("'", '').replace('’', '')).split())


def employer_names(post):
    """The employer's name and the other names the user gave, without Ltd and the like."""
    return list(dict.fromkeys(n for n in (re.sub(_SUFFIX, '', _plain(x)) for x in [post['organisation'], *re.split(r'\s*[,;]\s*', post['also'])]) if len(n) >= 3))


def _in_post(person, council, day, later):
    """(when, posts held) for a day: during, before, after, or unknown where the records do not settle it.

    Dates the user gave count first. Without them, a post is only taken as held between the first and last papers that
    name the person in it, and never past the start of the later job."""
    if not day: return 'undated', []
    posts = [p for p in person['posts'] if p['council'] == council]; held = []
    for p in posts:
        start = low(p['started']) or p['seen_from']; end = high(p['ended']) or min([d for d in (p['seen_to'], low(later['started'])) if d], default='')
        open_ended = not p['ended'] and not p['seen_to'] and superseded(person, p)
        if start and start <= day and (not end or day <= end) and not open_ended: held.append(p)
    if held: return 'during', held
    if all(p['ended'] and day > high(p['ended']) for p in posts) or later['started'] and day >= low(later['started']): return 'after', []
    if all(p['started'] and day < low(p['started']) for p in posts): return 'before', []
    return 'unknown', []


def dealings(store, archives, ident):
    """What every archive holds about each organisation outside these councils that the person has worked for.

    Councils where the person has no recorded post are searched too, and kept apart as 'elsewhere'."""
    from planning import meeting_date
    refresh(store, archives); person = store.one(ident); out = []; names = [_plain(n) for n in _names(person)]
    here = [c for c in dict.fromkeys(p['council'] for p in person['posts']) if c in archives]
    with store.connect() as db: marks = {(r['post'], r['ref']): r['mark'] for r in db.execute('SELECT * FROM marks')}
    for post in [p for p in person['posts'] if not p['council']]:
        firm = employer_names(post); hits = []; total = {}
        says = lambda text: any(re.search(rf'\b{re.escape(n)}\b', text) for n in firm)

        def add(council, kind, ref, title, url, day, text='', maker='', detail=''):
            when, held = _in_post(person, council, day, post) if council in here else ('elsewhere', []); key = title_key(maker); plain = _plain(text)
            hits.append(dict(kind=kind, council=council, ref=ref, title=title, url=url, date=day, when=when, detail=detail, mark=marks.get((post['id'], ref), ''),
                             named=any(re.search(rf'\b{re.escape(n)}\b', plain) for n in names), held=next((h['title'] for h in held if same_post(title_key(h['title']), key)), ''),
                             posts=list(dict.fromkeys(h['title'] for h in held if h['title']))))

        for council in [*here, *(c for c in archives if c not in here)] if firm else []:
            with archives[council].connect() as db:
                for r in db.execute('SELECT * FROM decisions'):
                    text = ' '.join(str(r[k] or '') for k in ('title', 'purpose', 'decision', 'alternatives', 'other'))
                    if says(_plain(text)): add(council, 'decision', r['url'], r['title'] or f"Decision {r['number']}", r['url'], r['decided'] or r['published'] or '', text, r['maker'] or '', 'Decided by ' + r['maker'] if r['maker'] else 'Decision maker not given')
                for r in db.execute('SELECT id,published,facts FROM contract_notices'):
                    f = json.loads(r['facts']); suppliers = ', '.join(s['name'] for s in f['suppliers']); won = says(_plain(suppliers))
                    if won or says(_plain(f['title'] + ' ' + f['about'])):
                        add(council, 'contract', r['id'], f['title'], f"https://www.find-tender.service.gov.uk/Notice/{r['id']}", f['signed'] or r['published'][:10],
                            detail=f['kind'] + (', supplier ' + suppliers if won else ', mentioned in the description'))
                for r in db.execute('SELECT number,title,url,due,officer,other FROM plan_items'):
                    if says(_plain((r['title'] or '') + ' ' + (r['other'] or ''))):
                        add(council, 'plan', r['url'], r['title'], r['url'], r['due'] or '', r['officer'] or '', detail='Forward plan item' + (', lead officer ' + r['officer'] if r['officer'] else ''))
                wanted = ' OR '.join(_phrase(v) for v in dict.fromkeys(v for n in firm for v in (n, ' '.join(w for w in n.split() if w != 'and') or n)))
                docs = {}
                for r in db.execute('SELECT d.id,d.title,d.committee,d.meeting,pages.page,pages.body FROM pages JOIN docs d ON d.id=pages.doc_id WHERE pages MATCH ?', (f'body:({wanted})',)):
                    e = docs.setdefault(r['id'], dict(id=r['id'], title=r['title'], committee=r['committee'] or '', meeting=r['meeting'] or '', pages=[], named=0)); e['pages'].append(int(r['page']))
                    if not e['named'] and any(n in _plain(r['body']) for n in names): e['named'] = int(r['page'])
            total[council] = len(docs)
            # Papers that also name the person on the same page come first, then those from their time in post, then the newest.
            for e in docs.values(): e['day'] = meeting_date(e['meeting']); e['during'] = council in here and _in_post(person, council, e['day'], post)[0] == 'during'
            for e in sorted(docs.values(), key=lambda e: (bool(e['named']), e['during'], e['day']), reverse=True)[:PAPERS if council in here else PAPERS_ELSEWHERE]:
                n = len(e['pages']); page = e['named'] or min(e['pages'])
                add(council, 'paper', f"{council}:{e['title']}:{e['meeting']}"[:700], _paper(e['title']), f"/pdf/{council}/{e['id']}#page={page}", e['day'], person['name'] if e['named'] else '',
                    detail=f"{e['committee'] or 'Committee unknown'}, mentioned on {n} page{'' if n == 1 else 's'}")
        order = dict(during=0, unknown=1, undated=1, before=2, after=3, elsewhere=4)
        hits.sort(key=lambda h: h['date'], reverse=True)
        hits.sort(key=lambda h: (h['mark'] == 'unrelated', order[h['when']], not (h['named'] or h['held']), h['kind'] == 'paper'))
        out.append(dict(post=post, names=firm, hits=hits, papers=total))
    councils = []
    for c, a in archives.items():
        with a.connect() as db: councils.append(dict(id=c, name=a.profile['name'], papers=db.execute('SELECT count(*) FROM docs').fetchone()[0], here=c in here))
    return dict(person=dict(id=person['id'], name=person['name']), councils=councils, employers=out)
