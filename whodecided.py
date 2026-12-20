"""Who decided? A random sample of officer notices and committee items, sorted by who took the decision.

The app suggests a category from the council's own words and shows those words. Only the user's answer counts towards the
results, and the app reports how often its suggestion was right. Estimates cover the two lists that were sampled: published
officer notices, and items in committee forward plans. Decisions in neither list are not counted."""
import json
import random
import re
from datetime import date, timedelta

CATEGORIES = [
    ('committee', 'Councillors decided'),
    ('committee_officer', 'Councillors first, then an officer'),
    ('officer_councillor', 'An officer, after consulting a councillor'),
    ('officer', 'An officer, no councillor mentioned'),
    ('information', 'No decision: for information only'),
    ('not_taken', 'Not dealt with at that meeting'),
    ('unclear', 'Cannot tell from the papers')]
KINDS = ('officer', 'committee')
NO_DECISION = ('Abandoned', 'Item Deferred', 'Withdrawn')


def initialise(db):
    """In the user's own file, because these answers are typed by hand."""
    db.executescript('''
    CREATE TABLE IF NOT EXISTS decided_samples(id INTEGER PRIMARY KEY, council TEXT, drawn TEXT, date_from TEXT, date_to TEXT, seed INTEGER, officer_total INTEGER, committee_total INTEGER);
    CREATE TABLE IF NOT EXISTS decided_items(sample INTEGER, place INTEGER, kind TEXT, ref TEXT, title TEXT, PRIMARY KEY(sample,place));
    CREATE TABLE IF NOT EXISTS decided_answers(sample INTEGER, place INTEGER, category TEXT, suggested TEXT, note TEXT DEFAULT '', answered TEXT, PRIMARY KEY(sample,place));
    ''')


# ---------- reading the council's words ----------
_BODY = r'(?:policy committee|committee|sub-committee|cabinet(?! member)|full council)'
_ACT = r'(?:approv|authori[sz]|delegat|agreed|resolv|decided|endors|permission|decision (?:taken|made|of|at|approved))'
_LATER = re.compile(r'\b(?:will|to|would|may|shall) (?:then )?(?:be (?:report|present|submit|tak|brought|refer|consider)\w*|(?:go|return|come back|report back) to)|seek(?:ing)? (?:approval|authority)|not (?:require|need)\w*|\bfuture (?:committee|cabinet)', re.I)
_COUNCILLOR = r'(?:chair(?:person|man|woman)?\b|councillor|cllr|cabinet member|lead member|(?<!staff )(?<!team )\bmembers?\b(?= for| with responsib)|deputy mayor|\bthe mayor\b|group leaders?|party leads?|ward member)'
_CONSULTED = re.compile(rf"consult\w*[^.;]{{0,140}}{_COUNCILLOR}|{_COUNCILLOR}[^.;]{{0,80}}(?:was|were|been|is|are) consulted|(?:agree\w*|discuss\w*|briefed) (?:with|by)[^.;]{{0,60}}{_COUNCILLOR}", re.I)
_STAFF = r'(?:director|head of|chief exec|officer|city solicitor|s151)'
_GIVES = re.compile(rf'(?:authori[sz]\w*|delegat\w*|empower\w*)[^.;]{{0,200}}{_STAFF}|{_STAFF}[^.;]{{0,120}}(?:is|be|are) (?:authori[sz]ed|given delegated)', re.I)
_VERB = r'(?:approv|agree|authori[sz]|adopt|delegat|endors|allocat|award|accept|reject|refus|recommend|refer\b|establish|appoint|support|select|commission|implement|grant|declar|dispos|progress|proceed|confirm|set up|temporarily pause|pause|conclude|increase|reduc|publish|creat|extend|transfer|enter into)'
_ACTS = re.compile(rf'(?:^|[:;.•\-–\uf0b7\uf0a7)]|\d|\bto\b|\band\b|\bthat\b|\b(?:is|are|be)\b(?= (?:approv|agreed|adopt|endors))|committee(?-i:(?: for(?: (?:[A-Z]\w*|and|&|the),?)+)?)|unanimously|also)\W*(?:(?:unanimously|also|formally|the committee|it|then)\W+)*{_VERB}', re.I | re.M)
_NOTES = re.compile(r'\bnot(?:e|ed|es|ing)\b|receiv(?:e|ed) the report|for information', re.I)
_FOOTER = re.compile(r'^\s*(?:policycommittees@\S+|Public Document Pack|Page \d+|\d{1,3})\s*$', re.M | re.I)


def tidy(text): return re.sub(r'\n\s*\n+', '\n', _FOOTER.sub('', re.sub(r'[ \t]+', ' ', text or ''))).strip()


def sentence(text, start, end):
    """The sentence around a match, so the reader sees the words that led to the suggestion."""
    a = max(text.rfind('. ', 0, start), text.rfind('\n', 0, start), text.rfind(';', 0, start)) + 1
    ends = [i for i in (text.find('. ', end), text.find('\n', end)) if i >= 0]
    return ' '.join(text[max(a, start - 400):min([*ends, len(text), end + 400]) + 1].split())


def officer(row):
    """(category, why, words) for an officer's notice."""
    text = re.sub(r'[ \t]+', ' ', '\n'.join(row[k] or '' for k in ('title', 'purpose', 'decision', 'alternatives')).replace('\r', ''))
    flat = re.sub(r'\n(?=[a-z])', ' ', text)
    if not (row['purpose'] or row['decision']): return 'unclear', 'The text of this notice has not been read yet.', ''
    for m in re.finditer(rf'\b{_BODY}\b', flat, re.I):
        words = sentence(flat, m.start(), m.end())
        # 'in consultation with the Chair of the Housing Committee' is about the chair, not a committee decision.
        rest = re.sub(rf'(?:chair|vice.chair|leader|members?)\w*(?: of| for)?(?: the)? [^.;,]{{0,70}}?{_BODY}', ' ', words, flags=re.I)
        if re.search(rf'\b{_BODY}\b', rest, re.I) and re.search(_ACT, rest, re.I) and not _LATER.search(rest):
            return 'committee_officer', 'The notice refers to an earlier decision by councillors.', words
    m = _CONSULTED.search(flat)
    if m: return 'officer_councillor', 'The notice says a councillor was consulted.', sentence(flat, m.start(), m.end())
    return 'officer', 'The notice mentions no decision by councillors and no councillor being consulted.', ''


_STANDING = ('finance', 'performance', 'risk')


def _words(t): return [w[:-1] if len(w) > 4 and w.endswith('s') else w for w in re.sub(r'[^a-z0-9 ]', ' ', t.lower().replace('&', ' and ')).split() if w not in ('the', 'a', 'of', 'and', 'for', 'to')]


def headings(text):
    """Numbered item headings. Numbered points in a discussion have a full stop after the number, or run on as a sentence."""
    out = []
    for m in re.finditer(r'^[ \t]*(\d{1,3})[ \t]{1,3}([A-Z][^\n]{2,})\n?([^\n]*)', text, re.M):
        if not re.match(r'(?:January|February|March|April|May|June|July|August|September|October|November|December)\b', m[2]): out.append(m)
    return out


def _run(heads):
    """The longest run of headings counting up by one, which leaves out numbered lists of speakers."""
    best = []
    for i, m in enumerate(heads):
        if not m[1].startswith('0') and (not best or m not in best):
            run = [m]
            for n in heads[i + 1:]:
                if int(n[1]) == int(run[-1][1]) + 1 and not n[1].startswith('0') and _titled(n): run.append(n)
            if len(run) > len(best): best = run
    return best


def _titled(m): return not re.search(r'[.;:]\s*$', m[2])


def section(text, title):
    """The numbered part of the minutes about this item, found by its heading."""
    heads = _run(headings(text)); want = set(_words(title)); scored = []
    if not want: return ''
    for i, m in enumerate(heads):
        score = 0
        for label in (m[2], m[2] + ' ' + m[3]):
            got = set(_words(label)); common = len(want & got); score = max(score, common / max(len(want), len(got), 1), .9 * common / min(len(want), len(got)) if common >= 2 and got else 0)
        scored.append((score, i))
    best = max(scored, key=lambda x: (x[0], -x[1]), default=(0, 0))
    if best[0] < .6:      # regular reports are renamed from one meeting to the next: accept the only one of its kind
        kind = next((w for w in _STANDING if w in want), None); same = [i for i, m in enumerate(heads) if kind and kind in _words(m[2])]
        if len(same) != 1: return ''
        best = (.6, same[0])
    m = heads[best[1]]; end = heads[best[1] + 1].start() if best[1] + 1 < len(heads) else len(text)
    closing = re.search(r'\n\s*(?:The )?meeting (?:ended|closed|finished)|\n\s*(?-i:CHAIR)\b', text[m.start():end], re.I)
    return tidy(text[m.start():m.start() + closing.start() if closing else end])


def outcome(part):
    """What the committee resolved: the words from RESOLVED on, or the closing sentences if that word is missing."""
    found = re.search(r'\b(?:RESOLVED|Resolved|REOLVED|RESOVLED|RESLOVED)\b', part)
    if found: return part[found.start():][:4000]
    lists = [m for m in re.finditer(r'(?:^|\n)[^\n]*\bcommittee\b[^\n]{0,90}[:;,]?\s*\n\s*(?:\W*\d*[.)]?\s*)?(?:approved|authori[sz]ed|noted|agreed|endorsed)\b', part, re.I)]
    if lists: return part[lists[-1].start():][:4000].strip()
    closing = re.search(r'(?:conclusion of (?:the|this) (?:discussion|debate)|moved the (?:report )?recommendations?)', part, re.I)
    if closing: return part[closing.start():][:4000]
    said = [m for m in re.finditer(r'(?:^|\. |\n)[^.\n]*\bcommittee\b[^.\n]{0,80}\b(?:noted|approved|agreed|endorsed|confirmed|authori[sz]ed)\b', part, re.I)]
    if said: return part[said[-1].start():][:2000].strip()
    points = [m for m in re.finditer(r'(?:^|\n)\s*(?:\d+|[a-z]|\W)?[.)]?\s*(?:Approved|Authori[sz]ed|Noted|Endorsed)\b', part)]
    return part[points[0].start():][:4000].strip() if points else ''


def committee(item, part, held=True):
    """(category, why, words) for an item a committee dealt with."""
    words = outcome(part); status = item['status'] or ''
    if not words:
        if status == 'Information Only': return 'information', 'No outcome was found in the minutes. The council lists this as “Information Only”.', part[-1500:]
        listed = f' The council lists it as “{status}”.' if status else ' The council gives no outcome.'
        if not held: return 'unclear', 'The archive has no minutes for this meeting.' + listed, ''
        if not part: return ('unclear' if status else 'not_taken'), 'No heading in the minutes matches this item. It may have been renamed, moved to another date or dropped.' + listed, ''
        return 'unclear', 'The minutes do not state a clear outcome.' + listed, part[-1500:]
    body = re.sub(r'^(?:RE\w*VED|Resolved)\W*', '', words); body = re.sub(r'\([^()]{0,120}\b(?:vote|favour|for|against|abst\w*|unanimous\w*)\b[^()]{0,120}\)', ' ', body, flags=re.I)
    flat = re.sub(r'\n(?=\s*[a-z])', ' ', body)
    flat = re.sub(r'(?:moved|seconded) (?:by|the report recommendations?)[^.\n]*', ' ', flat, flags=re.I)
    if _GIVES.search(flat): m = _GIVES.search(flat); return 'committee_officer', 'The committee gave an officer authority to act.', words
    acts = [m for m in _ACTS.finditer(flat)]
    if acts: return 'committee', 'The committee approved or agreed something, and the resolution gives no authority to an officer.', words
    if _NOTES.search(flat): return 'information', 'The committee only noted the report.', words
    if status == 'Information Only': return 'information', 'The council lists it as “Information Only”.', words
    return 'unclear', 'The minutes do not make the outcome clear.', words


# ---------- the two lists ----------
def _has(db, table): return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone())


def first_day(a):
    """When policy committees first appear in the forward plans; otherwise two years ago."""
    with a.connect() as db:
        r = db.execute("SELECT min(due) FROM plan_items WHERE due<>'' AND maker LIKE '%Policy Committee%'").fetchone() if _has(db, 'plan_items') else None
    return r[0] if r and r[0] else (date.today() - timedelta(days=730)).isoformat()


def population(a, start, end):
    with a.connect() as db:
        notices = {str(r['number']): dict(r) for r in db.execute('SELECT * FROM decisions WHERE decided BETWEEN ? AND ?', (start, end))} if _has(db, 'decisions') else {}
        unread = db.execute("SELECT count(*) FROM decisions WHERE decided='' OR decided IS NULL").fetchone()[0] if _has(db, 'decisions') else 0
        items = {str(r['number']): dict(r) for r in db.execute("SELECT * FROM plan_items WHERE due BETWEEN ? AND ? AND (maker LIKE '%Committee%' OR maker LIKE '%Cabinet%' OR maker LIKE '%Council%')", (start, end)) if r['status'] not in NO_DECISION} if _has(db, 'plan_items') else {}
    return notices, items, unread


def draw(store, a, council, start='', end='', size=50, seed=None):
    from archive import now
    from people import part_date, low
    start = low(part_date(start)) if start else first_day(a); end = low(part_date(end)) if end else date.today().isoformat()
    if start > end: raise ValueError('The first date is after the last date.')
    end = min(end, date.today().isoformat())      # an item still to come has not been decided
    notices, items, _ = population(a, start, end)
    if not notices or not items: raise ValueError('A sample needs both officer notices and forward plan items for these dates. Read the register and the forward plans first.')
    seed = random.randrange(1, 10 ** 6) if seed is None else int(seed); pick = random.Random(seed)
    chosen = [('officer', r, notices[r]['title']) for r in pick.sample(sorted(notices), min(size, len(notices)))] + [('committee', r, items[r]['title']) for r in pick.sample(sorted(items), min(size, len(items)))]
    pick.shuffle(chosen)
    with store.connect() as db:
        i = db.execute('INSERT INTO decided_samples(council,drawn,date_from,date_to,seed,officer_total,committee_total) VALUES(?,?,?,?,?,?,?)', (council, now(), start, end, seed, len(notices), len(items))).lastrowid
        db.executemany('INSERT INTO decided_items VALUES(?,?,?,?,?)', [(i, n, *c) for n, c in enumerate(chosen, 1)])
    return i


def _place(name): return ' '.join(re.sub(r'\W+', ' ', (name or '').lower().replace('&', ' ')).replace(' and ', ' ').split())


def minutes(a, items):
    """{item number: (doc id, first page of the section, section text)} from each meeting's own minutes."""
    from planning import meeting_date
    want = {(_place(i['maker']), i['due']) for i in items}; docs = {}; days = {}
    if not want: return {}
    with a.connect() as db:
        for r in db.execute("SELECT id,title,committee,meeting FROM docs WHERE title LIKE '%minutes%'"):
            if not re.match(r'\s*printed\b.*\bminutes', r['title'], re.I): continue
            day = days.setdefault(r['meeting'], meeting_date(r['meeting'] or '')); key = (_place(r['committee']), day)
            if key in want and (key not in docs or 'draft' in docs[key][1].lower()): docs[key] = (r['id'], r['title'])
        ids = {d[0] for d in docs.values()}; pages = {}
        if ids:
            for r in db.execute("SELECT doc_id,page,body FROM pages WHERE pages MATCH 'title:minutes'"):
                if int(r['doc_id']) in ids: pages.setdefault(int(r['doc_id']), []).append((int(r['page']), r['body'] or ''))
    out = {}
    for i in items:
        d = docs.get((_place(i['maker']), i['due']))
        if not d: continue
        sheets = sorted(pages.get(d[0], [])); part = section('\n'.join(b for _, b in sheets), i['title'])
        head = ' '.join(part.split('\n')[0].split())[:40]; page = next((n for n, b in sheets if head and head in ' '.join(b.split())), 1)
        out[str(i['number'])] = (d[0], page, part, [' '.join(m[0].split('\n')[0].split()) for m in _run(headings('\n'.join(b for _, b in sheets)))] if not part else [])
    return out


def describe(a, rows):
    """Facts, suggestion and source words for each sampled item."""
    with a.connect() as db:
        get = lambda table, kind: {str(r['number']): dict(r) for r in db.execute(f"SELECT * FROM {table} WHERE number IN ({','.join('?' * len(x))})", x)} if (x := [int(r['ref']) for r in rows if r['kind'] == kind]) and _has(db, table) else {}
        notices, items = get('decisions', 'officer'), get('plan_items', 'committee')
    found = minutes(a, list(items.values())); out = []
    for r in rows:
        x = (notices if r['kind'] == 'officer' else items).get(r['ref'])
        if not x: out.append(dict(r, url='', who='', day='', suggested='unclear', why='This record is no longer in the archive.', words='', text='', doc=None, facts={})); continue
        if r['kind'] == 'officer':
            category, why, words = officer(x); text = '\n\n'.join(f'{label}: {tidy(x[k])}' for label, k in (('Purpose', 'purpose'), ('Decision', 'decision'), ('Other options', 'alternatives')) if x[k])
            gap = (date.fromisoformat(x['published'][:10]) - date.fromisoformat(x['decided'])).days if x['published'] and x['decided'] else None
            facts = dict(key=x['key_decision'], gap=gap, attached=len(json.loads(x['documents'] or '[]')), status=x['status']); doc = None; day = x['decided']; who = x['maker']
        else:
            d = found.get(r['ref']); text = d[2] if d else ''; heads = d[3] if d else []; category, why, words = committee(x, text, bool(d)); doc = dict(id=d[0], page=d[1]) if d else None
            facts = dict(restriction=x['restriction'], status=x['status'], officer=x['officer']); day = x['due']; who = x['maker']
            if heads: text = 'Items in these minutes:\n' + '\n'.join(heads)
        out.append(dict(r, url=x['url'], who=who, day=day, suggested=category, why=why, words=words, text=text[:12000], doc=doc, facts=facts))
    return out


# ---------- results ----------
def interval(hits, n):
    """Wilson 95% range, which stays sensible for small samples and for 0 or 100%."""
    if not n: return 0, 1
    z = 1.96; p = hits / n; mid = p + z * z / (2 * n); spread = z * ((p * (1 - p) + z * z / (4 * n)) / n) ** .5; k = 1 + z * z / n
    return max(0, (mid - spread) / k), min(1, (mid + spread) / k)


def results(sample, rows):
    done = [r for r in rows if r['answer']]; out = dict(answered=len(done), of=len(rows), agreed=sum(r['answer'] == r['was_suggested'] for r in done), kinds={})
    for kind in KINDS:
        mine = [r for r in done if r['kind'] == kind]; n = len(mine); total = sample[kind + '_total']; counts = {}
        for c, _ in CATEGORIES:
            hits = sum(r['answer'] == c for r in mine); lo, hi = interval(hits, n); counts[c] = dict(n=hits, low=max(hits, round(lo * total)), high=min(total, round(hi * total)))
        out['kinds'][kind] = dict(answered=n, of=sum(r['kind'] == kind for r in rows), total=total, agreed=sum(r['answer'] == r['was_suggested'] for r in mine), counts=counts)
    out['checks'] = [dict(suggested=c, n=len(x), agreed=sum(r['answer'] == c for r in x)) for c, _ in CATEGORIES if (x := [r for r in done if r['was_suggested'] == c])]
    return out


def show(store, a, council):
    with store.connect() as db:
        s = db.execute('SELECT * FROM decided_samples WHERE council=? ORDER BY id DESC LIMIT 1', (council,)).fetchone()
        rows = [dict(r) for r in db.execute('SELECT i.place,i.kind,i.ref,i.title,coalesce(n.category,\'\') AS answer,coalesce(n.suggested,\'\') AS was_suggested,coalesce(n.note,\'\') AS note FROM decided_items i LEFT JOIN decided_answers n ON n.sample=i.sample AND n.place=i.place WHERE i.sample=? ORDER BY i.place', (s['id'],))] if s else []
    start = s['date_from'] if s else first_day(a); end = s['date_to'] if s else date.today().isoformat(); notices, items, unread = population(a, start, end)
    answer = dict(sample=dict(s) if s else None, categories=CATEGORIES, start=start, end=end, available=dict(officer=len(notices), committee=len(items), unread=unread))
    if s: answer.update(items=describe(a, rows), results=results(dict(s), rows))
    return answer


def change(store, a, council, data):
    from archive import now
    if data.get('what') == 'draw': return draw(store, a, council, data.get('start'), data.get('end'))
    if data.get('what') != 'answer': raise ValueError('Unknown change.')
    place = int(data.get('place') or 0); sample = int(data.get('sample') or 0); category = str(data.get('category') or '')
    with store.connect() as db:
        if not db.execute('SELECT 1 FROM decided_items i JOIN decided_samples s ON s.id=i.sample WHERE s.council=? AND s.id=? AND i.place=?', (council, sample, place)).fetchone(): raise ValueError('That decision is not in this sample.')
        if not category: db.execute('DELETE FROM decided_answers WHERE sample=? AND place=?', (sample, place)); return sample
        if category not in dict(CATEGORIES): raise ValueError('Choose one of the answers.')
        old = db.execute('SELECT suggested FROM decided_answers WHERE sample=? AND place=?', (sample, place)).fetchone()
        suggested = old['suggested'] if old else str(data.get('suggested') or '')      # what the app said when the question was first answered
        db.execute('INSERT OR REPLACE INTO decided_answers VALUES(?,?,?,?,?,?)', (sample, place, category, suggested, str(data.get('note') or '').strip()[:2000], now()))
    return sample
