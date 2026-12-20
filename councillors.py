"""Councillors and their parties, with changes of party dated as closely as the sources allow.

Open Council Data UK publishes a list of every UK councillor each year, from shortly after the May elections. The app
downloads those lists when asked and keeps only the councils in this archive. A yearly list shows that a party changed
between two Mays, never the day, so that is all the app says unless the user adds a date and a source. What papers print
beside a councillor's name is shown separately: it is evidence, not a record of membership."""
import csv
import io
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import date

SITE = 'https://opencouncildata.co.uk/'
FIRST = 2016
reading = threading.Lock()
COLUMNS = ['Council', 'Ward Name', 'Councillor Name', 'Next Election', 'Party Name']
LEFT = 'Left the council'
_SHORT = {'labour party': 'Labour', 'labour and co-operative party': 'Labour', 'green party (e&w)': 'Green', 'conservative and unionist': 'Conservative', 'liberal democrats': 'Liberal Democrat',
          'independent / other': 'Independent or other', 'uk independence party (ukip)': 'UKIP'}


def initialise(db):
    """Tables in the user's own people file, shared by every council."""
    db.executescript('''
    CREATE TABLE IF NOT EXISTS member_lists(council TEXT, year INTEGER, read TEXT, found INTEGER, PRIMARY KEY(council,year));
    CREATE TABLE IF NOT EXISTS member_entries(council TEXT, year INTEGER, name TEXT, ward TEXT, party TEXT, next TEXT);
    CREATE INDEX IF NOT EXISTS member_entry ON member_entries(council,name);
    CREATE TABLE IF NOT EXISTS member_changes(id INTEGER PRIMARY KEY, council TEXT, name TEXT, ward TEXT DEFAULT '', party TEXT, day TEXT, source TEXT, source_url TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS member_names(council TEXT, name TEXT, also TEXT, PRIMARY KEY(council,name));
    ''')


def short(party): return _SHORT.get(' '.join(party.lower().split()), ' '.join(party.split()))


def place(name):
    """'Bristol City Council', 'City of Bristol' and 'Bristol' are one council; 'Gloucestershire' and 'Gloucester' are not."""
    text = name.lower().replace('&', ' and ').replace('-', ' ')
    return ' '.join(re.sub(r"\b(city|county|borough|district|metropolitan|council|london|royal|of|the)\b|[^a-z' ]", ' ', text).split())


# ---------- the yearly lists ----------
def years(today=None):
    today = today or date.today()
    return list(range(FIRST, today.year + (today.month >= 6)))


def fetch(year):
    req = urllib.request.Request(f'{SITE}csv2.php?y={year}', headers={'User-Agent': 'Council-Archive', 'Accept': 'text/csv'})
    with urllib.request.urlopen(req, timeout=60) as r:
        if not r.geturl().startswith(SITE): raise ValueError('The councillor list moved to another website, so it was not read.')
        body = r.read(20_000_001)
    if len(body) > 20_000_000: raise ValueError('The councillor list was larger than expected, so it was not read.')
    return body


def parse(body):
    try: text = body.decode('utf-8-sig')
    except UnicodeDecodeError: text = body.decode('cp1252')
    rows = csv.DictReader(io.StringIO(text))
    if not set(COLUMNS) <= set(rows.fieldnames or []): raise ValueError('The councillor list is not in the layout the app expects. Nothing was changed.')
    return [{k: ' '.join((r[k] or '').split()) for k in COLUMNS} for r in rows]


def missing(store, council, today=None):
    with store.connect() as db: have = {r[0] for r in db.execute('SELECT year FROM member_lists WHERE council=?', (council,))}
    return [y for y in years(today) if y not in have]


def read(store, profiles, get=fetch, today=None, pause=1):
    """Download each yearly list still needed by any council. Years already read are not asked for again."""
    from archive import now
    if not reading.acquire(blocking=False): raise ValueError('The lists are already being downloaded.')
    try: return _read(store, profiles, get, today, pause, now)
    finally: reading.release()


def _read(store, profiles, get, today, pause, now):
    wanted = {}; problems = []
    for council in profiles:
        for y in missing(store, council, today): wanted.setdefault(y, []).append(council)
    for n, year in enumerate(sorted(wanted)):
        if n and pause: time.sleep(pause)
        try: rows = parse(get(year))
        except urllib.error.HTTPError as e:
            e.close(); problems.append(f'{year}: the website answered {e.code}'); continue
        except (OSError, ValueError) as e: problems.append(f'{year}: {e}'); continue
        with store.connect() as db:
            for council in wanted[year]:
                here = place(profiles[council]['name'])
                found = [r for r in rows if place(r['Council']) == here and r['Councillor Name'] and 'vacan' not in (r['Councillor Name'] + r['Party Name']).lower()]
                db.execute('DELETE FROM member_entries WHERE council=? AND year=?', (council, year))
                db.executemany('INSERT INTO member_entries VALUES(?,?,?,?,?,?)', [(council, year, r['Councillor Name'], r['Ward Name'], r['Party Name'], r['Next Election']) for r in found])
                db.execute('INSERT OR REPLACE INTO member_lists VALUES(?,?,?,?)', (council, year, now(), len(found)))
    return dict(read=len(wanted) - len(problems), problems=problems)


# ---------- party history ----------
def _seen(year): return f'{year}-05-15'      # the lists are from shortly after the May elections


def spans(entries, changes):
    """Runs of one party, in order. 'exact' is a day the user gave; otherwise the change lies between two lists.

    entries: {year: row}. changes: the user's dated entries."""
    from people import low
    seen = [(_seen(y), short(e['party']), None, e) for y, e in entries.items()] + [(low(c['day']), c['party'], c, None) for c in changes]
    out = []
    for day, party, change, entry in sorted(seen, key=lambda x: (x[0], x[2] is not None, x[2]['id'] if x[2] else 0)):
        if out and out[-1]['party'] == party:
            s = out[-1]; s['last'] = day; s['entry'] = entry or s['entry']
            if change: s['changes'].append(change)
            continue
        s = dict(party=party, first=day, last=day, exact=change['day'] if change else '', after='', midterm=None, entry=entry, changes=[change] if change else [])
        if out:
            before = out[-1]; s['after'] = before['last']; old = before['entry']
            # An election due after this list means the change came during a term. No council elections were held in May 2020.
            if entry and old: s['midterm'] = old['next'] > day or day[:4] == old['next'][:4] == '2020'
        out.append(s)
    return out


def at(history, day, newest, listed):
    """(party, sure) on one day. listed: the person is in the newest list, so their last party probably still stands."""
    from people import high
    if not day or not history: return '', False
    if day < history[0]['first']: return '', False
    for n, s in enumerate(history):
        if n and s['exact'] and s['party'] != LEFT and s['first'] <= day < high(s['exact']):      # only the month or year of the change is known
            return f"changed from {history[n - 1]['party']} to {s['party']} around this time", False
        if day < s['first']:      # after the earlier party was last seen, before this one was
            earlier = history[n - 1]['party']
            if earlier == LEFT: return '', False
            return (earlier, True) if s['exact'] else (f"changed from {earlier} to {s['party']} between May {s['after'][:4]} and May {s['first'][:4]}", False)
        if day <= s['last']: return ('', False) if s['party'] == LEFT else (s['party'], True)
    last = history[-1]; entry = last['entry']
    if last['party'] == LEFT: return '', False
    if not entry or _seen(entry['year']) < last['last']: return (last['party'], True) if listed else ('', False)     # the user's own entry is the latest word
    # Missing from the following list: they left by then, or at the election that was due.
    if not listed and day >= min(_seen(entry['year'] + 1), entry['next'] or '9999'): return '', False
    return f"{last['party']} when last listed, May {entry['year']}", False


# ---------- names and parties in papers ----------
_PRINTED = (('Labour', r'Labour(?: (?:and|&) Co-operative)?(?: Party)?|Lab'), ('Green', r'Greens?(?: Party)?'), ('Conservative', r'Conservatives?(?: Party)?|Con'), ('Liberal Democrat', r'Liberal Democrats?|Lib\.? ?Dems?|LD'),
            ('Knowle Community Party', r'Knowle Community Party|KCP'), ('Reform UK', r'Reform(?: UK)?'), ('UKIP', r'UKIP|UK Independence Party'), ('Independent', r'Independent|Ind'))
_PARTY = None


def parties_in(text):
    """{(name, party)} where a paper prints a party in brackets, or after a comma, beside a councillor's name."""
    global _PARTY
    from people import _NAME
    if _PARTY is None:
        any_party = '|'.join(p for _, p in _PRINTED)
        _PARTY = re.compile(rf"\b(?:Cllrs?|Councillors?)\.? ({_NAME})\s*(?:\(\s*({any_party})\s*\)|,\s*({any_party})(?=\s*(?:[,;.)\n]|$)))")
    out = set()
    for m in _PARTY.finditer(text):
        printed = m[2] or m[3]
        out.add((' '.join(m[1].replace('’', "'").split()), next(name for name, p in _PRINTED if re.fullmatch(p, printed))))
    return out


def _mentions(a):
    """What papers call people: {name: papers} and {name: {party: dict(docs, first, last, doc)}}."""
    from people import scan, _COUNCILLOR, _paper
    from planning import meeting_date
    scan(a); out = {}; days = {}
    with a.connect() as db:
        called = {r[0]: r[1] for r in db.execute('SELECT name,count(DISTINCT doc_id) FROM officer_mentions WHERE title=? GROUP BY name', (_COUNCILLOR,))}
        rows = db.execute('SELECT m.page,m.name,m.party,d.id,d.title,d.committee,d.meeting FROM member_parties m JOIN docs d ON d.id=m.doc_id').fetchall()
    for r in rows:
        day = days.setdefault(r['meeting'], meeting_date(r['meeting'] or ''))
        t = out.setdefault(r['name'], {}).setdefault(r['party'], dict(party=r['party'], docs=set(), first='', last='', doc=None)); t['docs'].add(r['id'])
        if t['doc'] is None or day > t['last']: t['doc'] = dict(id=r['id'], page=r['page'], title=_paper(r['title']))
        if day: t['first'] = min(t['first'] or day, day); t['last'] = max(t['last'], day)
    return called, out


def also_called(names, called):
    """Short forms papers use: 'Chris Davies' for Christopher Davies, only where one councillor fits."""
    known = {n.casefold() for n in names}; out = {}
    for n, papers in called.items():
        w = n.split()
        if n.casefold() in known or papers < 3 or len(w) != 2: continue
        fits = [k for k in names if k.split()[-1].casefold() == w[-1].casefold() and k[:3].casefold() == w[0][:3].casefold()]
        if len(fits) == 1: out.setdefault(fits[0], []).append(n)
    return out


# ---------- the list for one council ----------
def _records(store, council):
    with store.connect() as db:
        lists = [r[0] for r in db.execute('SELECT year FROM member_lists WHERE council=? AND found>0 ORDER BY year', (council,))]
        people = {}
        for r in db.execute('SELECT * FROM member_entries WHERE council=? ORDER BY year', (council,)): people.setdefault(r['name'], (dict(), []))[0][r['year']] = dict(r)
        for r in db.execute('SELECT * FROM member_changes WHERE council=? ORDER BY day,id', (council,)): people.setdefault(r['name'], (dict(), []))[1].append(dict(r))
        also = {r['name']: [x for x in re.split(r'\s*[,;]\s*', r['also']) if x] for r in db.execute('SELECT * FROM member_names WHERE council=?', (council,))}
    out = []
    for name, (entries, changes) in people.items():
        history = spans(entries, changes); last = history[-1]
        listed = last['party'] != LEFT and (bool(lists) and lists[-1] in entries or bool(changes) and last['last'] > (_seen(lists[-1]) if lists else ''))
        wards = [c['ward'] for c in changes if c['ward']]
        out.append(dict(name=name, also=also.get(name, []), entries=entries, changes=changes, history=history, current=listed, party=last['party'] if last['party'] != LEFT or len(history) < 2 else history[-2]['party'],
                        ward=entries[max(entries)]['ward'] if entries else wards[-1] if wards else ''))
    return out, lists


def names(store, council):
    """Everyone known as a councillor here, so they are not suggested as officers."""
    records, _ = _records(store, council); return {n.casefold() for r in records for n in (r['name'], *r['also'])}


def listing(store, a, council, query='', party='', former=False, changed=False):
    records, lists = _records(store, council); called, printed = _mentions(a) if records else ({}, {}); spoken = also_called([r['name'] for r in records], called)
    words = query.casefold().split(); out = []; counts = {}; newest = _seen(lists[-1]) if lists else ''
    for r in records:
        if r['current']: counts[r['party']] = counts.get(r['party'], 0) + 1
    for r in records:
        h = r['history']; own = [r['name'], *r['also'], *spoken.get(r['name'], [])]; moved = len([s for s in h if s['party'] != LEFT]) > 1
        if not (former or r['current']) or party and party != r['party'] or changed and not moved: continue
        if not all(w in ' '.join([*own, r['ward'], *(s['party'] for s in h)]).casefold() for w in words): continue
        papers = {}
        for n in own:
            for p, t in printed.get(n, {}).items():
                e = papers.get(p)
                if not e: papers[p] = dict(t, docs=set(t['docs'])); continue
                e['docs'] |= t['docs']; e['first'] = min(x for x in (e['first'], t['first'], '9999') if x)
                if t['last'] > e['last']: e.update(last=t['last'], doc=t['doc'])
        kinds = [s['party'] for s in h if s['party'] != LEFT]; listed = sorted(r['entries'])
        out.append(dict(name=r['name'], also=own[1:], own=r['also'], ward=r['ward'], party=r['party'], current=r['current'], moved=moved,
                        unsteady=len(kinds) > len(set(kinds)),        # back and forth: often a slip in the lists, or two people with one name
                        gaps=[y for y in lists if listed and listed[0] < y < listed[-1] and y not in r['entries']],
                        history=[dict(party=s['party'], first=s['first'], last=s['last'], exact=s['exact'], after=s['after'], midterm=s['midterm']) for s in h],
                        changes=r['changes'], years=[listed[0], listed[-1]] if listed else [], papers=sum(called.get(n, 0) for n in own),
                        printed=sorted((dict(t, docs=len(t['docs'])) for t in papers.values() if len(t['docs']) >= 2), key=lambda t: t['first'])))
    out.sort(key=lambda r: (r['name'].split()[-1].casefold(), r['name'].casefold()))
    return dict(councillors=out, total=len(out), counts=sorted(counts.items(), key=lambda x: (-x[1], x[0])), parties=sorted({r['party'] for r in records if former or r['current']}),
                lists=lists, missing=missing(store, council), site=SITE, log=f"{SITE}changes.php?y={lists[-1] if lists else date.today().year}", newest=newest)


def annotate(store, council, results, a):
    """Add to each search result the known councillors named on that page, with their party on the day of the meeting."""
    from planning import meeting_date
    records, lists = _records(store, council)
    if not records: return
    called = {}
    with a.connect() as db: called = {r[0]: r[1] for r in db.execute("SELECT name,count(DISTINCT doc_id) FROM officer_mentions WHERE title='Councillor' GROUP BY name")}
    spoken = also_called([r['name'] for r in records], called); newest = _seen(lists[-1]) if lists else ''
    for x in results:
        body = ' '.join((x.get('body') or '').replace('’', "'").split()); day = meeting_date(x['meeting'] or ''); x['councillors'] = []
        for r in records:
            if not any(re.search(rf'(?<!\w){re.escape(n)}(?!\w)', body) for n in (r['name'], *r['also'], *spoken.get(r['name'], []))): continue
            year = int(day[:4]) - (day[5:] < '05-15') if day else 0; listed = sorted(r['entries'])
            if year in lists and listed and listed[0] < year < listed[-1] and year not in listed: continue     # between two spells on the council
            party, sure = at(r['history'], day, newest, r['current'])
            if party: x['councillors'].append(dict(name=r['name'], party=party, sure=sure))


# ---------- changes the user makes ----------
def change(store, data):
    from people import part_date, _text
    from urllib.parse import urlparse
    what = data.get('what'); council = _text(data, 'council'); name = _text(data, 'name', 120)
    with store.connect() as db:
        if what == 'memberdelete': db.execute('DELETE FROM member_changes WHERE id=?', (int(data.get('id') or 0),)); return
        if not name: raise ValueError('Enter a name.')
        if what == 'memberalso': db.execute('INSERT OR REPLACE INTO member_names VALUES(?,?,?)', (council, name, _text(data, 'also', 300))); return
        if what == 'member':
            party, day, source = short(_text(data, 'party', 120)), part_date(data.get('day')), _text(data, 'source', 1000)
            if not party: raise ValueError('Enter a party, or choose Left the council.')
            if not day: raise ValueError('Enter the date, or as much of it as you know.')
            if not source: raise ValueError('Add a source: a web address, or the document where you saw it.')
            db.execute('INSERT INTO member_changes(council,name,ward,party,day,source,source_url) VALUES(?,?,?,?,?,?,?)',
                       (council, name, _text(data, 'ward', 200), party, day, source, source if urlparse(source).scheme in ('http', 'https') else '')); return
    raise ValueError('Unknown change.')
