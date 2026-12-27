"""A report on one topic, always with the same sections in the same order.

Nothing here is written by the app beyond headings, counts and dates: every passage is copied from a council document and
numbered to its source. An empty section says so, so that two reports can be compared and gaps are visible."""
import html
import re
from datetime import date, datetime

import inspection
import spending

SECTIONS = [('glance', 'At a glance'), ('background', 'Background'), ('current', 'Current situation'), ('timeline', 'Timeline'), ('heard', 'Who heard about it'),
            ('decided', 'Who decided, and who gave the authority'), ('origin', 'Where the decisions came from'), ('money', 'Money mentioned in the papers'),
            ('contracts', 'Contracts and tenders'), ('payments', 'Payments'), ('organisations', 'Organisations'), ('people', 'People'), ('gaps', 'What this report cannot show'), ('sources', 'Sources')]
LANES = 14
_LATE = re.compile(r"""\b(?:(?:funding|grant|bid|bidding|application|submission|statutory|government|procurement|contract)\W+(?:\w+\W+){0,3}deadline|deadline\W+(?:\w+\W+){0,4}(?:bid|bids|grant|funding|application|submission|contract)
    |time[- ]critical|retrospective\s(?:approval|decision|payment|waiver)|urgent\sdecision|clawback|risk\sof\slosing\s(?:\w+\s){0,3}(?:funding|grant|money)|los(?:e|s\sof)\s(?:the\s)?(?:grant|funding)|(?:funding|grant)\W+(?:\w+\W+){0,4}must\sbe\s(?:spent|committed|accepted)\sby
    |already\s(?:been\s)?(?:procured|awarded|commenced|started|submitted|signed|appointed|begun|incurred|spent))\b""", re.I | re.X)
_SPEND = re.compile(r'\b(?:cost|budget|contract|award|grant|spen[dt]|fund|capital|borrow|approv|revenue|loan|saving|value of|allocat|invest|fee|price)', re.I)
_MONEY = re.compile(r'£\s?\d[\d,]*(?:\.\d+)?\s?(?:bn|billion|m|million|k|thousand)?\b', re.I)
_ENDS = r'(?:Ltd|Limited|LLP|plc|PLC|CIC|Trust|Association|Partnership|Foundation|University|College|Homes|Society|Charity|Federation)'


def terms(query):
    """Other names for the topic are separated by commas."""
    out = []
    for t in re.split(r'[,;]', query[:300]):
        t = ' '.join(re.sub(r'["“”]', ' ', t).split())
        if t and t.casefold() not in [x.casefold() for x in out]: out.append(t)
    if not out: raise ValueError('Enter a topic.')
    if any(len(re.sub(r'\W', '', t)) < 3 for t in out): raise ValueError('Use at least three letters for each name.')
    return out[:8]


def _pattern(names):
    return re.compile('|'.join(r'(?<!\w)' + r'\W*'.join(re.escape(w) for w in re.findall(r"\w+", n)) + r'(?!\w)' for n in names), re.I)


def _flat(t): return ' '.join((t or '').replace('\uf0b7', '•').split())
def _title(t): return re.sub(r'\s+,', ',', re.sub(r'\s*PDF\s+[\d.]+\s*[KMG]B\s*$', '', t or 'Council paper')).strip(' ,')


def _sentences(text):
    flat = re.sub(r'\n\s*(?=(?:\d{1,2}[.)]|[•\uf0b7–-])\s)', '. ', text or ''); flat = _flat(flat)
    return [s.strip(' .•') for s in re.split(r'(?<=[.;!?])\s+(?=[A-Z0-9£•])', flat) if s.strip(' .•')]


def _readable(s): return 40 <= len(s) <= 600 and len(re.findall(r'[a-z]{3,}', s)) >= 6 and sum(c.isalpha() or c == ' ' for c in s) / len(s) > .72


def _clip(s, n=600): return s if len(s) <= n else s[:n].rsplit(' ', 1)[0] + ' …'


# ---------- collecting ----------
class Sources:
    def __init__(self): self.list = []; self.index = {}

    def add(self, key, **facts):
        if key not in self.index: self.list.append(facts); self.index[key] = len(self.list)
        return self.index[key]


def _papers(a, names, start, end):
    from planning import meeting_date
    hit = _pattern(names); match = ' OR '.join(dict.fromkeys('"' + x + '"' for n in names for x in (n.replace('"', ''), ''.join(re.findall(r'\w+', n))))); docs = {}      # finds both "Bottle Yard" and "Bottleyard"
    with a.connect() as db:
        for r in db.execute('SELECT p.page,p.body,d.* FROM pages p JOIN docs d ON d.id=p.doc_id WHERE pages MATCH ?', (match,)):
            e = docs.get(r['id'])
            if not e: e = docs[r['id']] = dict(id=r['id'], title=_title(r['title']), committee=r['committee'] or '', meeting=r['meeting'] or '', url=r['url'] or '', count=r['page_count'] or 1, day=meeting_date(r['meeting'] or ''), pages={})
            if hit.search(r['body'] or ''): e['pages'][int(r['page'])] = r['body']
    out = []
    for e in docs.values():
        if start and e['day'] < start or end and e['day'] > end: continue      # undated papers are kept only when no dates are chosen
        t = e['title'].lower(); e['hits'] = sum(len(hit.findall(b)) for b in e['pages'].values()); named = bool(hit.search(e['title']))
        if not e['hits'] and not named: continue
        e['kind'] = 'minutes' if re.search(r'minutes|printed (?:draft )?decisions', t) else 'forum' if re.search(r'public forum|questions|petitions|statements', t) else 'list' if re.search(r'reports? pack|frontsheet|work programme|forward plan', t) or e['committee'] == 'Forward plans' else 'paper'
        e['main'] = e['kind'] == 'paper' and (named or e['hits'] >= 5 and len(e['pages']) * 4 >= e['count']); out.append(e)
    return sorted(out, key=lambda e: (e['day'] or '0', e['id'])), hit


# One numbered section of the minutes can hold several items, each with a title line and "The Committee considered ..."
_ITEM = re.compile(r'(?:(?<=[.;:)])|\n)[^\S\n]*\n\s*(?=[A-Z][^\n]{4,140}\n(?:[^\S\n]*[A-Za-z(][^\n]{0,90}\n)?\s*(?:The (?:Commission|Committee|Sub-Committee|Board|Cabinet|Council)|Members|Councillors)\s+(?:considered|received|discussed|noted|welcomed)\b)')
_RESOLVED = re.compile(r'\b(?:RESOLVED|Resolved|REOLVED|RESOVLED|RESLOVED)\b')


def _blocks(heading, part):
    """[(heading, words)] for the items inside one section."""
    cuts = [0] + [m.end() for m in _ITEM.finditer(part) if m.start() > len(heading) + 200] + [len(part)]
    return [(heading if not n else _flat(part[a:b].strip().split('\n')[0]), part[a:b]) for n, (a, b) in enumerate(zip(cuts, cuts[1:]))]


_PROCEDURE = re.compile(r'public (?:be|are|is) excluded|exclu(?:de|sion of) the (?:press and )?public|standing orders? (?:be|is|are) suspended|correct record', re.I)


def _resolution(block):
    """What was resolved, leaving out votes about procedure, such as excluding the public."""
    import whodecided as w
    at = [m.start() for m in _RESOLVED.finditer(block)]; parts = [block[a:b] for a, b in zip(at, at[1:] + [len(block)])]
    keep = [x for x in parts if not _PROCEDURE.search(_flat(x)[:400])]
    return w.tidy(''.join(keep)) if keep else '' if at else w.tidy(w.outcome(block))


def _category(title, words, block=''):
    """The kind of outcome. A resolution that only notes a report is not a decision."""
    import whodecided as w
    words = _settled(words)[:1800]; flat = _flat(words); opening = re.split(r'(?<=[a-z])\.\s', flat)[0][:500]
    acts = re.search(r'(?:^|RESOLVED\W+(?:\([^)]*\)\W*)?(?:That )?|\d[.)]\s*|[•;:-]\s*|\band )(?:To )?(?:approv|agree|authori[sz]|endors|adopt|recommend|refer|request|accept|delegat)', flat, re.I)
    if not acts and (re.search(r'\b(?:to note|notes?|noted)\b', opening[:160], re.I) or re.search(r'\bbe noted\b', opening, re.I)): return 'information'
    return w.committee(dict(title=title, status=''), words if _RESOLVED.search(words) else block or 'RESOLVED: ' + words)[0]


def _settled(words):
    """The part that was agreed, without a note about recommendations that were not."""
    return re.split(r'It was noted that the report included|\bNote\s*:|\b(?:A )?decision on recommendation', words, maxsplit=1)[0] or words


def _minutes(a, papers, hit):
    """(items, remarks): what each meeting's own minutes and decision sheets decided on the topic, and what they record being said."""
    import whodecided as w
    best = {}
    for p in papers:
        t = re.sub(r'[\W_]+', ' ', p['title'].lower()).strip()
        if p['kind'] == 'minutes' and t.startswith('printed'):
            k = (p['committee'], p['day'], 'minutes' in t)
            if k not in best or 'draft' in best[k]['title'].lower(): best[k] = p
    ids = {p['id']: p for p in best.values()}; sheets = {}; out = []; said = []
    if not ids: return out, said
    with a.connect() as db:
        for r in db.execute("SELECT doc_id,page,body FROM pages WHERE pages MATCH 'title:(printed OR minutes)'"):
            if int(r['doc_id']) in ids: sheets.setdefault(int(r['doc_id']), []).append((int(r['page']), r['body'] or ''))
    for i, p in ids.items():
        pages = sorted(sheets.get(i, [])); text = '\n'.join(b for _, b in pages)
        def page_at(spot):
            at = 0; page = 1
            for number, b in pages:
                if at <= spot: page = number
                at += len(b) + 1
            return page
        subjects = list(re.finditer(r'\(a\)\s*Subject\s*:\s*(.+?)(?=\(agenda item|\n\s*\(b\)|\n\s*\n)', text, re.S))
        if subjects:      # a decision sheet
            for n, m in enumerate(subjects):
                part = text[m.start():subjects[n + 1].start() if n + 1 < len(subjects) else len(text)]; label = _flat(m[1]); words = re.split(r'Decision taken\s*:?', part, maxsplit=1)[-1]
                if not (hit.search(label) or hit.search(words)): continue
                out.append(dict(paper=p, page=page_at(m.start()), heading=label, words=w.tidy(words), category=_category(label, words), sheet=True))
            continue
        heads = w._run(w.headings(text))
        for n, m in enumerate(heads):
            part = text[m.start():heads[n + 1].start() if n + 1 < len(heads) else len(text)]; label = _flat(m[2])
            if re.search(r'public forum|minutes of|declaration|apolog|announcement|chair.s business|welcome', label, re.I): continue
            for title, block in _blocks(label, part):
                if not hit.search(block): continue
                words = _resolution(block); closing = re.search(r'\n\s*(?:The )?meeting (?:ended|closed|finished)|\n\s*(?-i:CHAIR)\b', words, re.I); words = words[:closing.start()] if closing else words; page = page_at(m.start() + part.index(block))
                if words and (hit.search(title) or len(hit.findall(block)) >= 3 or hit.search(words[:1500])): out.append(dict(paper=p, page=page, heading=title, words=words, category=_category(title, words, block), sheet=False))
                for s in _sentences(block[:len(block) - len(words)] if words else block):
                    if hit.search(s) and _readable(s) and s not in [x['words'] for x in said]: said.append(dict(paper=p, page=page, heading=title, words=s))
    full = {(m['paper']['committee'], m['paper']['day']) for m in out if not m['sheet']}
    out = [m for m in out if not m['sheet'] or (m['paper']['committee'], m['paper']['day']) not in full]
    dated = {_flat(m['heading']).lower() for m in out if m['paper']['day']}; out = [m for m in out if m['paper']['day'] or _flat(m['heading']).lower() not in dated]
    return sorted(out, key=lambda x: x['paper']['day']), sorted([s for s in said if s['paper']['day'] or not dated], key=lambda x: x['paper']['day'])


def _covers(a, papers):
    """The cover sheet printed at the start of committee reports."""
    ids = {p['id']: p for p in papers if p['kind'] == 'paper' and (p['main'] or p['hits'] >= 3)}; out = []; seen = set()
    if not ids: return out
    with a.connect() as db: rows = [dict(r) for r in db.execute("SELECT doc_id,page,body FROM pages WHERE pages MATCH 'body:(\"proposal origin\" OR \"purpose of report\")'") if int(r['doc_id']) in ids]
    for r in sorted(rows, key=lambda r: int(r['page'])):
        p = ids[int(r['doc_id'])]; b = r['body'] or ''
        if p['id'] in seen: continue
        field = lambda q: (lambda m: _flat(m[1]) if m else '')(re.search(q, b, re.I))
        purpose = re.search(r'purpose of (?:the )?report\s*:(.*?)(?=\n\s*(?:evidence base|background|context|cabinet member|committee member|officer recommend|recommendation|that (?:the )?committee)\b|\Z)', b, re.I | re.S) or re.search(r'\bpurpose\s*:(?!\s*[^\n]*\breport\s*\n)(.*?)(?=\n\s*(?:evidence base|background|context|cabinet member|recommendation)\b|\Z)', b, re.I | re.S)
        origin = re.sub(r'\W*Staﬀ', ' Staff', field(r'proposal origin\W{0,4}([^\n]{2,60})')); origin = re.split(r'\b(?:Decision maker|Decision forum|Purpose)\b', origin)[0].strip()
        seen.add(p['id']); out.append(dict(paper=p, page=int(r['page']), purpose=_clip(_flat(purpose[1]), 900) if purpose else '', origin=origin, title=field(r'\btitle\s*:\s*([^\n]+)') or p['title'],
            officer=re.split(r'\bJob title', field(r'(?:officer presenting the report|author)\s*:\s*([^\n]+)'))[0].strip(), job=field(r'job title\s*:\s*([^\n]+)'), director=field(r'director lead\s*:\s*([^\n]+)'),
            lead=field(r'(?:committee chair|cabinet lead)\s*:\s*([^\n]+)'), key=field(r'key decision or for information\W*([^\n]+)') or field(r'key or non-key decision\W*([^\n]+)')))
    return sorted(out, key=lambda c: c['paper']['day'])


def _notices(a, hit, start, end):
    import whodecided as w
    out = []
    with a.connect() as db:
        if not w._has(db, 'decisions'): return out
        for r in db.execute('SELECT * FROM decisions'):
            r = dict(r); text = ' '.join(r[k] or '' for k in ('title', 'purpose', 'decision', 'alternatives')); d = r['decided'] or r['listed_date'] or ''
            if not hit.search(text) or start and d < start or end and d > end: continue
            category, _, words = w.officer(r); out.append(dict(r, day=d, category=category, words=words, main=bool(hit.search(r['title'] + ' ' + (r['decision'] or '')))))
    return sorted(out, key=lambda r: r['day'])


def _plans(a, hit, start, end):
    import whodecided as w
    with a.connect() as db:
        return sorted((dict(r) for r in db.execute('SELECT * FROM plan_items') if hit.search(r['title'] or '') and (not start or r['due'] >= start) and (not end or r['due'] <= end)), key=lambda r: r['due']) if w._has(db, 'plan_items') else []


def _contracts(a, names, start, end):
    import contracts, whodecided as w
    with a.connect() as db:
        if not w._has(db, 'contract_notices'): return []
    found = {}
    for n in names:
        for c in contracts.listing(a, 'all', '"' + n + '"')['contracts']: found[c['process']] = c
    return sorted((c for c in found.values() if (not start or c['published'][:10] >= start) and (not end or c['published'][:10] <= end)), key=lambda c: c['published'])


def _worth(m): return 2 * bool(_SPEND.search(m['words'])) - (len(m['figures']) > 3) - bool(re.search(r'\bTable \d|\| ', m['words']))


def _money_lines(papers, notices, hit):
    seen = set(); out = []; dropped = 0
    def look(text, day, ref, main):
        s = _sentences(text)
        for i, x in enumerate(s):
            if not _MONEY.search(x) or not _readable(x) or not (hit.search(x) or i and hit.search(s[i - 1]) and main): continue
            k = re.sub(r'\W', '', x.lower())[:160]
            figures = [f for f in dict.fromkeys(_flat(m) for m in _MONEY.findall(x)) if re.search(r'[1-9]', f)][:6]
            if k in seen or not figures or re.search(r'KEY (?:OR NON-KEY )?DECISION', x): continue
            seen.add(k); out.append(dict(day=day, words=x, figures=figures, ref=ref, main=main))
    for n in notices: look('\n'.join(n[k] or '' for k in ('purpose', 'decision')), n['day'], ('notice', n), n['main'])
    for p in papers:
        if p['kind'] in ('paper', 'minutes'):
            before = len(out)
            for page, b in p['pages'].items(): look(b, p['day'], ('paper', p, page), p['main'])
            found = out[before:]; out[before:] = sorted(found, key=lambda m: -_worth(m))[:5]; dropped += max(0, len(found) - 5)      # one long appendix must not crowd out the rest
    return out, dropped


def _organisations(a, papers, notices, contracts, hit, council):
    """Named within a few lines of the topic: names with a company ending, and names the council has paid."""
    paid = spending.suppliers(a); own = spending.plain(council); found = {}
    def see(name, where):
        k = spending.plain(name)
        if len(k) < 5 or k == own or k.startswith('bristol city council') or k in ('west of england', 'city council'): return
        e = found.setdefault(k, dict(name=name, where=set())); e['where'].add(where)
    texts = [(b, p['id']) for p in papers if p['kind'] in ('paper', 'minutes') for b in p['pages'].values()] + [('\n'.join(n[k] or '' for k in ('title', 'purpose', 'decision')), 'n%s' % n['number']) for n in notices]
    for body, where in texts:
        lines = body if str(where).startswith('n') else '\n'.join(body[max(0, m.start() - 500):m.start() + 500] for m in list(hit.finditer(body))[:12]); flat = _flat(body); spots = [m.start() for m in hit.finditer(flat)]
        near = flat if str(where).startswith('n') else ' … '.join(flat[max(0, s - 500):s + 500] for s in spots[:12])
        for m in re.finditer(rf"\b((?:[A-Z][\w&'’.-]*[ \t]+(?:(?:and|of|the|for|&)[ \t]+){{0,2}}){{1,6}}{_ENDS})\b", lines):
            see(re.sub(r'^(?:The|And|With|To|For|From|By|That|Award|Contract|Officers?)\s+', '', _flat(m[1])), where)
        words = re.findall(r"[A-Za-z0-9&'’.-]+", near)
        for i, x in enumerate(words):
            if not x[:1].isupper(): continue
            for n in (5, 4, 3, 2):
                g = words[i:i + n]
                if len(g) == n and g[-1][:1].isupper() and (e := paid.get(spending.plain(' '.join(g)))) and e['invoiced'] and len(spending.plain(e['name'])) > 8: see(e['name'], where); break
    for c in contracts:
        for s in c['suppliers']:
            if s['name']: see(s['name'], 'c' + c['process'])
    weak = re.compile(r'(?:%s)$' % '|'.join('trust association partnership foundation university college homes society charity federation'.split()))
    common = set('a the of and for in community benefit big housing hospital total homes new local sleeping seeker christian temporary accommodation savings delivery resources digital strategic council school schools health care social city bristol business plans public private partnership trust association society college university charity foundation'.split())
    for k in [k for k in found if weak.search(k) and k not in paid and set(k.split()) <= common]: del found[k]
    for k in [k for k in found if any(k != o and k.endswith(' ' + o) for o in found)]: del found[k]      # two names run together in a list
    rows = [dict(name=e['name'], times=len(e['where']), winner=any(str(w).startswith('c') for w in e['where']), notice=any(str(w).startswith('n') for w in e['where']), paid=paid.get(k)) for k, e in found.items()]
    return sorted(rows, key=lambda r: (-r['winner'], -r['notice'], -r['times'], r['name'].lower()))


def _people(store, a, council, papers, covers, notices):
    import councillors, people
    officers = {}; members = {}
    def see(name, title, where):
        name = _flat(name)
        if re.fullmatch(people._NAME, name): e = officers.setdefault(name, dict(name=name, titles={}, where=set())); e['where'].add(where); e['titles'][title] = e['titles'].get(title, 0) + 1
    for c in covers:
        see(c['officer'], c['job'] or 'Presented or wrote the report', c['paper']['id'])
        if m := re.match(rf'({people._NAME})\s*[:,–-]\s*(.+)', c['director']): see(m[1], _clip(m[2], 80), c['paper']['id'])
    records, lists = councillors._records(store, council); names = {n: r for r in records for n in (r['name'], *r['also'])}; newest = councillors._seen(lists[-1]) if lists else ''
    for p in papers:
        if p['kind'] == 'list': continue
        for b in p['pages'].values():
            for n, t in people.names_in(b): see(n, t, p['id'])
            for n in people.councillors_in(b):
                r = names.get(n); party = councillors.at(r['history'], p['day'], newest, r['current'])[0] if r else ''
                e = members.setdefault(r['name'] if r else n, dict(name=r['name'] if r else n, parties=[], where=set())); e['where'].add(p['id'])
                if party and party not in e['parties']: e['parties'].append(party)
    for n in [n for n in officers if n in members and len(members[n]['where']) >= len(officers[n]['where'])]: del officers[n]
    tidy = lambda rows: sorted(rows, key=lambda e: (-len(e['where']), e['name']))
    return [dict(name=e['name'], title=max(e['titles'], key=e['titles'].get), times=len(e['where'])) for e in tidy(officers.values())], [dict(name=e['name'], party=' / '.join(e['parties']), times=len(e['where'])) for e in tidy(members.values())]


def gather(store, a, council, name, query, start='', end='', today=None):
    from people import part_date, low, high
    today = today or date.today().isoformat(); names = terms(query); start = low(part_date(start)) if start else ''; end = high(part_date(end)) if end else ''
    if start and end and start > end: raise ValueError('The first date is after the last date.')
    papers, hit = _papers(a, names, start, end); notices = _notices(a, hit, start, end); plans = _plans(a, hit, start, end); contracts = _contracts(a, names, start, end)
    covers = _covers(a, papers); minutes, said = _minutes(a, papers, hit); payments = [p for p in spending.matching(a, hit, names) if (not start or p['day'] >= start) and (not end or p['day'] <= end)]
    officers, members = _people(store, a, council, papers, covers, notices)
    money, dropped = _money_lines(papers, notices, hit)
    found = bool(papers or notices or plans or contracts or payments)
    return dict(council=council, name=name, names=names, start=start, end=end, today=today, found=found, suggest=[] if found else spelling(a, names), papers=papers, hit=hit, notices=notices, plans=plans, contracts=contracts, covers=covers, minutes=minutes, said=said, payments=payments,
                money=money, dropped=dropped, organisations=_organisations(a, papers, notices, contracts, hit, name), officers=officers, members=members, spending=spending.summary(a))


def spelling(a, names):
    """Topics spelled as the papers spell them, for a topic that found nothing: 'bridge maintance' gives 'bridge maintenance'.

    A word is replaced when the papers use a close spelling of it at least ten times as often."""
    import difflib
    out = []
    with a.connect() as db:
        db.execute('CREATE VIRTUAL TABLE IF NOT EXISTS temp.report_words USING fts5vocab(main, pages, row)')
        count = lambda w: (db.execute('SELECT doc FROM temp.report_words WHERE term=?', (w,)).fetchone() or (0,))[0]
        for name in names:
            shown = re.findall(r"\w+", name); words = [w.casefold() for w in shown]; better = []
            for w, look in zip(words, shown):
                have = count(w); near = []
                if len(w) >= 4:
                    rows = db.execute('SELECT term,doc FROM temp.report_words WHERE term>=? AND term<? AND doc>=?', (w[0], chr(ord(w[0]) + 1), max(10 * have, 3))).fetchall()
                    near = sorted((r for r in rows if abs(len(r[0]) - len(w)) <= 3 and difflib.SequenceMatcher(None, w, r[0]).ratio() >= 0.8), key=lambda r: (-difflib.SequenceMatcher(None, w, r[0]).ratio(), -r[1]))
                better.append(look if not near else near[0][0].capitalize() if look[0].isupper() else near[0][0])
            if [b.casefold() for b in better] != words: out.append(' '.join(better))
    return list(dict.fromkeys(out))[:5]


# ---------- writing it out ----------
E = html.escape
MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()
def uk(d): return f'{int(d[8:10])} {MONTHS[int(d[5:7]) - 1]} {d[:4]}' if re.match(r'\d{4}-\d\d-\d\d', d or '') else 'no date'
def day(d): return f'<span class="nowrap">{uk(d)}</span>'
def add(title, supplier='', amount='', when='', source='', url='', ask=''):
    """A button the app turns on, to put this on the list of things to inspect."""
    facts = dict(title=title, supplier=supplier, amount=amount, day=when, source=source, url=url, ask=ask); return '<button type="button" class="add" ' + ' '.join(f'data-{k}="{E(str(v), quote=True)}"' for k, v in facts.items()) + '>Ask to inspect</button>'
def pounds(p): return ('-' if p < 0 else '') + f'£{abs(p) / 100:,.0f}'
def many(n, word, words=''): return f'{n:,} {word if n == 1 else words or word + "s"}'
def none(text): return f'<p class="none">{E(text)}</p>'
def quote(words, ref, label=''): return f'<blockquote>{f"<b>{E(label)}</b> " if label else ""}{E(words)} {ref}</blockquote>'
def table(head, rows, cls=''): return f'<table class="{cls}"><thead><tr>{"".join(f"<th>{E(h)}</th>" for h in head)}</tr></thead><tbody>{"".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)}</tbody></table>'
CATEGORY = dict(committee='Councillors decided', committee_officer='Councillors gave an officer authority', officer_councillor='An officer, after consulting a councillor', officer='An officer; no councillor mentioned',
                information='Noted only', unclear='Outcome not clear')
NOTICE = dict(CATEGORY, committee_officer='An officer, on an earlier decision by councillors', unclear='Notice not read yet')


def lanes(d):
    """{lane: [(day, kind, label)]}. One row for each committee, then one for each officer post that issued a notice."""
    rows = {}; decided = {(m['paper']['committee'], m['paper']['day']): m for m in d['minutes'] if m['category'] in ('committee', 'committee_officer')}; meetings = {}
    for p in d['papers']:
        if not p['day'] or p['kind'] == 'list' and p['committee'] == 'Forward plans' or re.search(r'officer decision', p['committee'], re.I) or not p['committee']: continue
        m = meetings.setdefault((p['committee'], p['day']), dict(level=0, titles=[])); level = 3 if p['main'] else 2 if p['kind'] == 'forum' else 1; m['level'] = max(m['level'], level); m['titles'].append(p['title'])
    for m in d['minutes']:
        if m['paper']['day'] and m['paper']['committee']: meetings.setdefault((m['paper']['committee'], m['paper']['day']), dict(level=3, titles=[]))['level'] = 3
    for (c, day), m in meetings.items():
        k = 'decided' if (c, day) in decided else {3: 'report', 2: 'forum', 1: 'mention'}[m['level']]
        rows.setdefault(c, []).append((day, k, decided[(c, day)]['heading'] if k == 'decided' else next(iter(m['titles']), '')))
    weight = lambda marks: (sum(k in ('decided', 'report') for _, k, _ in marks), len(marks)); order = sorted(rows, key=lambda c: weight(rows[c]), reverse=True); out = [(c, sorted(rows[c])) for c in order[:LANES]]
    if order[LANES:]: out.append((many(len(order) - LANES, 'other meeting body', 'other meeting bodies'), sorted(x for c in order[LANES:] for x in rows[c])))
    posts = {}
    for n in d['notices']:
        if n['day']: posts.setdefault('Notices: ' + (n['maker'] or 'maker not stated'), []).append((n['day'], 'notice', n['title']))
    return out + sorted(posts.items())


def chart(rows):
    """One strip for each committee or officer post. Shape carries the meaning as well as colour, so it survives printing."""
    days = [date.fromisoformat(x[0]) for _, marks in rows for x in marks]
    if not days: return none('No dated meetings or officer notices mention this topic.')
    first, last = min(days), max(days); y0, y1 = first.year, last.year
    if y1 - y0 > 1: lo, hi = date(y0, 1, 1), date(y1 + 1, 1, 1)
    else: lo = first.replace(day=1); hi = date(last.year + last.month // 12, last.month % 12 + 1, 1)
    left, width, step, top = 390, 1060, 26, 24; span = (hi - lo).days or 1; x = lambda v: left + 10 + (width - left - 24) * (v - lo).days / span; height = top + step * len(rows) + 8; out = []
    ticks = [date(y, 1, 1) for y in range(y0 if lo == date(y0, 1, 1) else y0 + 1, y1 + 1)] if y1 - y0 > 1 else [v for v in (date(lo.year + (lo.month - 1 + i) // 12, (lo.month - 1 + i) % 12 + 1, 1) for i in range(0, 25, 3 if span > 370 else 2 if span > 190 else 1)) if v < hi]
    gap = max(1, len(ticks) // 14 + 1)
    for i, t in enumerate(ticks):
        out.append(f'<line x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{top - 4}" y2="{height - 6}" stroke="#e6e2dc"/>')
        if i % gap == 0: out.append(f'<text x="{x(t):.1f}" y="13" font-size="11.5" fill="#69645e">{t.year if y1 - y0 > 1 else f"{MONTHS[t.month - 1]} {t.year}"}</text>')
    rank = dict(mention=0, forum=1, report=2, notice=2, decided=3)
    for i, (name, marks) in enumerate(rows):
        y = top + step * i + step / 2; label = name if len(name) <= 60 else name[:58].rsplit(' ', 1)[0] + ' …'
        out.append(f'<line x1="{left}" x2="{width - 8}" y1="{y + step / 2:.1f}" y2="{y + step / 2:.1f}" stroke="#f0ede8"/><text x="{left - 8}" y="{y + 4:.1f}" font-size="12.5" text-anchor="end" fill="#33302d">{E(label)}<title>{E(name)}</title></text>')
        for day, kind, title in sorted(marks, key=lambda m: rank[m[1]]):
            px = x(date.fromisoformat(day)); out.append(f'<g>{_mark(kind, px, y)}<title>{E(uk(day) + ": " + KIND[kind] + ". " + _clip(title, 120))}</title></g>')
    key = ''.join(f'<span><svg width="18" height="18" aria-hidden="true">{_mark(k, 9, 9)}</svg> {E(KIND[k])}</span>' for k in ('decided', 'report', 'forum', 'mention', 'notice') if any(m[1] == k for _, marks in rows for m in marks))
    return f'<div class="key">{key}</div><div class="scroll"><svg viewBox="0 0 {width} {height}" role="img" aria-label="When each committee or officer post dealt with the topic. The same information is in the table below." class="lanes">{"".join(out)}</svg></div>'


KIND = dict(decided='Councillors made a decision', report='A report was mainly about it', forum='Raised by the public or a councillor', mention='Mentioned in passing', notice='Officer decision notice')
def _mark(kind, x, y):
    if kind == 'decided': return f'<path d="M{x:.1f} {y - 7:.1f}l7 7-7 7-7-7z" fill="#2a78d6" stroke="#fff" stroke-width="1.5"/>'
    if kind == 'report': return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#2a78d6" stroke="#fff" stroke-width="1.5"/>'
    if kind == 'forum': return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#fff" stroke="#2a78d6" stroke-width="2"/>'
    if kind == 'notice': return f'<path d="M{x:.1f} {y - 7:.1f}l7 12h-14z" fill="#c2571a" stroke="#fff" stroke-width="1.5"/>'
    return f'<rect x="{x - 1.25:.2f}" y="{y - 6:.1f}" width="2.5" height="12" fill="#8d867d"/>'


def _supplier(e, topic, local):
    last = e['lines'][-1]; year = inspection.year_of(last['day']); now = [p for p in e['lines'] if inspection.year_of(p['day']) == year]; hidden = e['name'].upper().startswith('REDACTED')
    name = 'Name withheld by the council' if hidden else e['name']
    ask = f"all invoices in {year} for these payments, the purchase orders, the contract or order they were made under, and the record of who approved them"
    return E(name) + (' (purchase card)' if e['card'] else '') + '<br>' + add(f'{topic}: payments to {name}', name, f"{pounds(sum(p['pence'] for p in now))} in {many(len(now), 'payment line')} in {year}", last['day'], 'Transactions ' + ', '.join(dict.fromkeys(p['tx'] for p in now if p['tx'])) if any(p['tx'] for p in now) else 'Purchase card file', '', ask)


def render(d, local=True):
    src = Sources(); today = d['today']; title = d['names'][0]
    def ref(n): return f'<a class="ref" href="#s{n}">[{n}]</a>'
    def paper(p, page=None):
        return ref(src.add(('p', p['id'], page), text=f"{p['title']}. {p['committee'] or 'No committee'}, {uk(p['day'])}" + (f', page {page}' if page else ''), url=p['url'], copy=f"/pdf/{d['council']}/{p['id']}" + (f'#page={page}' if page else '')))
    def notice(n): return ref(src.add(('n', n['number']), text=f"Officer decision notice {n['number']}: {n['title']}. {uk(n['day'])}", url=n['url']))
    def plan(i): return ref(src.add(('i', i['number']), text=f"Forward plan item: {i['title']}. {i['maker']}, due {uk(i['due'])}", url=i['url']))
    def contract(c): return ref(src.add(('c', c['process']), text=f"Find a Tender notice: {c['title']}. Published {uk(c['published'][:10])}", url=c['notices'][0]['url']))
    papers, notices, covers, minutes = d['papers'], d['notices'], d['covers'], d['minutes']; dated = [p for p in papers if p['day']]; held = [p for p in dated if p['day'] <= today]
    meetings = {(p['committee'], p['day']) for p in dated if p['committee'] and p['kind'] != 'list'}; decisions = [m for m in minutes if m['category'] in ('committee', 'committee_officer')]; body = {}

    tiles = [(len(papers), 'council paper'), (len(meetings), 'meeting'), (len(decisions), 'committee decision'), (len(notices), 'officer notice'), (len(d['contracts']), 'contract or tender', 'contracts or tenders'), (len(d['payments']), 'matching payment')]
    body['glance'] = '<div class="tiles">' + ''.join(f'<div><b>{t[0]:,}</b><span>{E(t[1] if t[0] == 1 else t[2] if len(t) > 2 else t[1] + "s")}</span></div>' for t in tiles) + '</div>'
    if dated: body['glance'] += f'<p>First mentioned in this archive on {uk(dated[0]["day"])}, at {E(dated[0]["committee"] or "an unnamed meeting")} {paper(dated[0], next(iter(dated[0]["pages"]), None))}. ' + (f'Last mentioned on {uk(held[-1]["day"])}, at {E(held[-1]["committee"] or "an unnamed meeting")} {paper(held[-1], next(iter(held[-1]["pages"]), None))}.' if held else '') + '</p>'

    # Background: the earliest explanations. Current situation: the latest ones.
    purposes = [c for c in covers if c['purpose']]; main = [c for c in purposes if c['paper']['main']] or purposes; text = ''
    for c in main[:2]: text += quote(c['purpose'], paper(c['paper'], c['page']), f"{uk(c['paper']['day'])}, {c['paper']['committee']}.")
    if not text:
        for p in [p for p in papers if p['main']] or [p for p in papers if p['kind'] == 'paper']:
            found = next(((s, n) for n, b in p['pages'].items() for s in _sentences(b) if d['hit'].search(s) and _readable(s)), None)
            if found: text += quote(found[0], paper(p, found[1]), f"{uk(p['day'])}, {p['committee']}.")
            if text.count('<blockquote') == 3: break
    early = next((n for n in notices if n['main'] and n['purpose']), None)
    if early and text.count('<blockquote') < 3: text += quote(_clip(_flat(early['purpose']), 700), notice(early), f"{uk(early['day'])}, officer notice.")
    body['background'] = (f'<p class="lead">The earliest explanations in the archive, in the council’s words.</p>{text}') if text else none('No paper in this archive explains the background in a readable passage.')

    text = ''; recent = [c for c in main[2:] if c['paper']['day'] <= today]
    if recent: text += quote(recent[-1]['purpose'], paper(recent[-1]['paper'], recent[-1]['page']), f"Latest report, {uk(recent[-1]['paper']['day'])}, {recent[-1]['paper']['committee']}.")
    if minutes: m = minutes[-1]; text += quote(_clip(_flat(m['words']), 900), paper(m['paper'], m['page']), f"Latest committee outcome, {uk(m['paper']['day'])}, {m['paper']['committee']}: {m['heading']}.")
    last = next((n for n in reversed(notices) if n['main'] and n['decision']), None)
    if last: text += quote(_clip(_flat(last['decision']), 700), notice(last), f"Latest officer notice, {uk(last['day'])}.")
    if not text and held:
        for p in reversed(held):
            found = next(((s, n) for n, b in p['pages'].items() for s in _sentences(b) if d['hit'].search(s) and _readable(s)), None)
            if found: text += quote(found[0], paper(p, found[1]), f"Latest mention, {uk(p['day'])}, {p['committee']}."); break
    coming = [i for i in d['plans'] if i['due'] >= today]
    text += '<h3>Still to come</h3>' + (('<ul>' + ''.join(f"<li>{uk(i['due'])}: {E(i['title'])}, {E(i['maker'] or 'decision maker not stated')} {plan(i)}</li>" for i in coming) + '</ul>') if coming else none('Nothing with this name is listed in the forward plans you hold.'))
    body['current'] = text

    # Timeline
    events = []
    for c in covers:
        if c['paper']['main']: events.append((c['paper']['day'], 'Report', f"{E(c['title'])}, to {E(c['paper']['committee'])} {paper(c['paper'], c['page'])}"))
    reported = {c['paper']['id'] for c in covers}
    for p in papers:
        if p['main'] and p['id'] not in reported and d['hit'].search(p['title']): events.append((p['day'], 'Paper', f"{E(p['title'])}, {E(p['committee'])} {paper(p)}"))
    for m in minutes: events.append((m['paper']['day'], 'Committee', f"<b>{E(CATEGORY[m['category']])}</b>: {E(m['heading'])}, {E(m['paper']['committee'])} {paper(m['paper'], m['page'])}"))
    for n in notices: events.append((n['day'], 'Officer notice', f"{E(n['title'])}, {E(n['maker'] or 'maker not stated')}" + (f", published {uk(n['published'][:10])}" if n['published'] and n['published'][:10] != n['day'] else '') + f' {notice(n)}'))
    for i in d['plans']:
        if i['published']: events.append((i['published'][:10], 'Forward plan', f"{E(i['title'])} first listed for {uk(i['due'])}, {E(i['maker'])} {plan(i)}"))
    for c in d['contracts']:
        for n in c['notices']: events.append((n['published'][:10], 'Contract notice', f"{E(n['kind'])}: {E(c['title'])} {contract(c)}"))
    if dated: events.append((dated[0]['day'], 'First mention', f"{E(dated[0]['title'])}, {E(dated[0]['committee'])} {paper(dated[0], next(iter(dated[0]['pages']), None))}"))
    if d['payments']: events.append((d['payments'][0]['day'], 'First payment', f"{pounds(d['payments'][0]['pence'])} to {E(d['payments'][0]['supplier'])}")); events.append((d['payments'][-1]['day'], 'Latest payment', f"{pounds(d['payments'][-1]['pence'])} to {E(d['payments'][-1]['supplier'])}"))
    events = sorted({e for e in events if e[0]}); passing = len(meetings) - len({(m['paper']['committee'], m['paper']['day']) for m in minutes} | {(p['committee'], p['day']) for p in papers if p['main']})
    body['timeline'] = (table(['Date', 'What', 'Details'], [(f'<span class="nowrap">{uk(a)}</span>', E(b), c) for a, b, c in events], 'timeline') if events else none('No dated events found.')) + (f'<p class="note">{many(passing, "further meeting")} only mentioned it in passing or in public questions. The chart below shows them.</p>' if passing > 0 else '')

    rows = lanes(d); count = lambda marks, k: sum(m[1] == k for m in marks)
    said = d['said'][-12:]; remarks = '<h3>What the minutes record being said</h3>' + (''.join(quote(_clip(s['words'], 500), paper(s['paper'], s['page']), f"{uk(s['paper']['day'])}, {s['paper']['committee']}, {s['heading']}.") for s in said) or none('The minutes you hold record nothing said about this topic.')) + (f'<p class="note">The latest 12 of {len(d["said"])}.</p>' if len(d['said']) > 12 else '')
    body['heard'] = chart(rows) + (('<details open><summary>The same information as a table</summary>' + table(['Committee or officer post', 'First', 'Last', 'Decisions', 'Main reports', 'Public or councillor questions', 'Mentions', 'Officer notices'],
        [(E(n), day(m[0][0]), day(m[-1][0]), *(str(count(m, k) or '') for k in ('decided', 'report', 'forum', 'mention', 'notice'))) for n, m in rows], 'numbers') + '</details>') if rows else '') + '<p class="note">Being on a meeting’s papers does not show that councillors discussed it.</p>' + remarks

    text = '<h3>Committee outcomes</h3>'
    text += ''.join(f"<div class='item'><h4>{uk(m['paper']['day'])}, {E(m['paper']['committee'])}: {E(m['heading'])}</h4><p class='tag'>{E(CATEGORY[m['category']])}</p>{quote(_clip(_flat(m['words']), 1400), paper(m['paper'], m['page']))}</div>" for m in minutes) or none('No committee outcome on this topic was found in the minutes you hold.')
    text += '<h3>Officer decision notices</h3>'
    for n in notices:
        facts = [('Decided by', n['maker'] or 'Not stated'), ('Authority', NOTICE[n['category']]), ('Key decision', n['key_decision'] or 'Not stated'), ('Published', uk((n['published'] or '')[:10]))]
        text += f"<div class='item'><h4>{uk(n['day'])}: {E(n['title'])}</h4><dl>{''.join(f'<dt>{E(k)}</dt><dd>{E(v)}</dd>' for k, v in facts)}</dl>{quote(_clip(_flat(n['decision']), 700), notice(n), 'Decision.') if n['decision'] else ''}{quote(n['words'], notice(n), 'Who gave the authority.') if n['words'] else ''}{add(n['title'], '', '', n['day'], 'Officer decision notice ' + str(n['number']), n['url'], 'the signed contract or order, any procurement waiver, the tender evaluation, and all invoices paid under this decision') if local and n['day'] else ''}</div>"
    body['decided'] = text + ('' if notices else none('No officer decision notice mentions this topic.'))

    text = ''; origins = [c for c in covers if c['origin']]
    text += '<h3>Stated origin of each report</h3>' + (table(['Meeting', 'Report', 'Proposal origin', 'Presented by', 'Type'], [(f"{uk(c['paper']['day'])}, {E(c['paper']['committee'])}", f"{E(c['title'])} {paper(c['paper'], c['page'])}", E(c['origin']), E(c['officer']), E(c['key'])) for c in origins]) if origins else none('No report on this topic prints a “Proposal origin”.'))
    signs = []; used = set()
    for p in papers:
        if p['main']:
            for n, b in p['pages'].items():
                for s in _sentences(b):
                    k = re.sub(r'\W', '', s.lower())[:120]
                    if _LATE.search(s) and _readable(s) and k not in used: used.add(k); signs.append((p, n, s))
    first = min((m['paper']['day'] for m in decisions), default=''); ahead = [c for c in d['contracts'] if first and c['notices'][-1]['published'][:10] < first]; before = [n for n in notices if n['main'] and n['category'] == 'officer' and first and 0 < (date.fromisoformat(first) - date.fromisoformat(n['day'])).days <= 365]
    text += '<h3>Signs that options may have narrowed early</h3><p class="note">These are prompts to read the paper. Deadlines and earlier steps are often routine, and none of this shows intent.</p>'
    items = [f"A contract notice was published on {uk(c['notices'][-1]['published'][:10])}, before the first committee decision found here ({uk(first)}): {E(c['title'])} {contract(c)}" for c in ahead] + [f"An officer notice was dated {uk(n['day'])}, before the first committee decision found here ({uk(first)}): {E(n['title'])} {notice(n)}" for n in before]
    items = [f"{uk(m['paper']['day'])}, {E(m['paper']['committee'])} was asked to note a decision that had already been taken: “{E(_clip(_flat(m['words']), 300))}” {paper(m['paper'], m['page'])}" for m in minutes if re.search(r'\bnot(?:e|es|ed|ing)\b[^.]{0,60}\bdecision[^.]{0,40}\b(?:taken|made)\b', _flat(m['words'])[:500], re.I)] + items
    items += [f"{uk(p['day'])}: “{E(_clip(s, 420))}” {paper(p, n)}" for p, n, s in signs[:12]]
    body['origin'] = text + (('<ul>' + ''.join(f'<li>{i}</li>' for i in items) + '</ul>') if items else none('None found.')) + (f'<p class="note">{many(len(signs) - 12, "more passage")} not shown.</p>' if len(signs) > 12 else '')

    money = sorted(d['money'], key=lambda m: (m['ref'][0] != 'notice', not m['main'], -_worth(m), m['day'])); shown = sorted(money[:30], key=lambda m: m['day']); unseen = len(money) - len(shown) + d['dropped']
    body['money'] = (table(['Date', 'Figures', 'Passage'], [(f'<span class="nowrap">{uk(m["day"])}</span>', '<br>'.join(E(f) for f in m['figures']), E(_clip(m['words'], 460)) + ' ' + (notice(m['ref'][1]) if m['ref'][0] == 'notice' else paper(m['ref'][1], m['ref'][2]))) for m in shown], 'money') + '<p class="note">The figures are as printed. The same money can appear in several papers, so they must not be added up.' + (f' {many(unseen, "more passage")} not shown.' if unseen else '') + '</p>') if money else none('No figure is printed beside this topic in a readable sentence. Tables are not read.')

    body['contracts'] = table(['Contract', 'Stage', 'Supplier', 'Value', 'Method'], [(f"{E(c['title'])} {contract(c)}" + ('<br>' + add(c['title'], '; '.join(s['name'] for s in c['suppliers'] if s['name']), '', c['published'][:10], 'Find a Tender notice ' + c['notices'][0]['id'], c['notices'][0]['url'], 'the signed contract, any changes to it, and all invoices paid under it') if local else ''), E(dict(open='Open for bids', closed='Closed, no award notice yet', awarded='Awarded', planned='Planned', ended='Ended').get(c['state'], c['state'])), E('; '.join(s['name'] for s in c['suppliers'] if s['name']) or 'Not stated'), E(f"£{c['value']:,.0f} ({c['basis']})" if isinstance(c['value'], (int, float)) and c['value'] else 'Not stated'), E(c['method'] or 'Not stated')) for c in d['contracts']]) if d['contracts'] else none('No Find a Tender notice in this archive names this topic.')

    pays = d['payments']; text = ''
    if not d['spending']: text = none('No spending files have been added to this archive, so payments have not been checked.')
    else:
        covered = '; '.join(f"{many(s['files'], 'purchase card file' if s['card'] else 'file') + ('' if s['card'] else ' of spending over £500')}, with payments dated {uk(s['first'])} to {uk(s['last'])}" for s in d['spending']); text = f'<p class="lead">Payments whose own description names the topic. Files held: {E(covered)}. Any month without a file is missing.</p>'
        if pays:
            by = {}
            for p in pays: e = by.setdefault((spending.plain(p['supplier']), p['card']), dict(name=p['supplier'], card=p['card'], pence=0, n=0, first=p['day'], last=p['day'], what=set(), lines=[])); e['lines'].append(p); e['pence'] += p['pence']; e['n'] += 1; e['last'] = p['day']; e['what'].add(' / '.join(x for x in (p['service'], p['project'], p['kind']) if x))
            order = sorted(by.values(), key=lambda e: -e['pence']); text += table(['Supplier', 'Total', 'Payment lines', 'First', 'Last', 'Described as'], [(_supplier(e, title, local) if local else E('Name withheld by the council' if e['name'].upper().startswith('REDACTED') else e['name']) + (' (purchase card)' if e['card'] else ''), pounds(e['pence']), f"{e['n']:,}", uk(e['first']), uk(e['last']), E(_clip('; '.join(sorted(e['what'])[:3]), 180))) for e in order[:40]], 'numbers') + f"<p><b>Total: {pounds(sum(p['pence'] for p in pays))}</b> in {many(len(pays), 'payment line')} to {many(len({k for k, _ in by}), 'supplier')}.{f' The table shows the largest 40.' if len(order) > 40 else ''}</p>"
        else: text += none('No payment description names this topic. The council may describe it another way, so also check the organisations below.')
    body['payments'] = text

    orgs = d['organisations'][:30]
    body['organisations'] = (table(['Organisation', 'Papers or notices', 'Named in an officer notice', 'Won a contract listed here', 'All payments to them, for any purpose'], [(E(o['name']), str(o['times']), 'Yes' if o['notice'] else '', 'Yes' if o['winner'] else '', f"{pounds(o['paid']['pence'])}, {uk(o['paid']['first'])} to {uk(o['paid']['last'])}" if o['paid'] else '') for o in orgs], 'numbers') + '<p class="note">These names are printed near the topic, which does not show what part they played. The payments column covers everything the council paid them in the files held, not only this topic.' + (f" {many(len(d['organisations']) - 30, 'more name')} not shown." if len(d['organisations']) > 30 else '') + '</p>') if orgs else none('No organisation was recognised near this topic.')

    text = '<h3>Officers</h3>' + (table(['Name', 'Post', 'Papers'], [(E(o['name']), E(o['title']), str(o['times'])) for o in d['officers'][:20]], 'numbers') if d['officers'] else none('No senior officer is named on these pages.'))
    text += '<h3>Councillors</h3>' + (table(['Name', 'Party at the time', 'Papers'], [(E(m['name']), E(m['party'] or 'Not known'), str(m['times'])) for m in d['members'][:30]], 'numbers') if d['members'] else none('No councillor is named on these pages.'))
    body['people'] = text + '<p class="note">People named on the same pages as the topic. Being named does not show what they knew, said or decided.</p>'

    gaps = ['It finds the words you typed, not every way of describing the subject. Add other names, separated by commas, if you know them.', 'It covers only what is in this archive. Papers you have not downloaded, exempt papers and private briefings are missing.', 'Passages are chosen by rules and copied from the papers. No summary has been written for you, so read the source before you quote it.']
    undated = sum(not p['day'] for p in papers)
    if undated and not d['start'] and not d['end']: gaps.append(f"{many(undated, 'matching paper')} without a meeting date {'is' if undated == 1 else 'are'} counted above but left out of the timeline and chart.")
    unseen = {(p['committee'], p['day']) for p in papers if p['main'] and p['day'] <= today} - {(m['paper']['committee'], m['paper']['day']) for m in minutes}
    if unseen: gaps.append(f"{many(len(unseen), 'meeting')} had a report mainly about this, but no outcome was found in the minutes held: " + '; '.join(f'{uk(b)}, {a or "committee not stated"}' for a, b in sorted(unseen, key=lambda x: x[1])[:12]) + ('; and others' if len(unseen) > 12 else '') + '.')
    body['gaps'] = '<ul>' + ''.join(f'<li>{E(g)}</li>' for g in gaps) + '</ul>'
    link = lambda u, t: f' <a href="{E(u, quote=True)}" target="_blank" rel="noopener">{t}</a>' if re.match(r'https?://|/pdf/', u or '') else ''
    body['sources'] = ('<ol class="sources">' + ''.join(f'<li id="s{i}">{E(s["text"])}.{link(s.get("url"), "Council website")}{link(s.get("copy"), "Your copy") if local else ""}</li>' for i, s in enumerate(src.list, 1)) + '</ol>') if src.list else none('No sources.')

    period = f"{uk(d['start']) if d['start'] else 'the earliest paper held'} to {uk(d['end']) if d['end'] else uk(today)}"
    contents = ''.join(f'<a href="#{k}">{E(t)}</a>' for k, t in SECTIONS); sections = ''.join(f'<section id="{k}"><h2>{i}. {E(t)}</h2>{body[k]}</section>' for i, (k, t) in enumerate(SECTIONS, 1))
    return f'''<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{E(title)}: {E(d["name"])}</title><style>{CSS}</style></head><body><main>
<header><p class="kicker">{E(d["name"])} · Topic report</p><h1>{E(title)}</h1><p>{f"Also searched for: {E(', '.join(d['names'][1:]))}. " if d["names"][1:] else ""}Covers {E(period)}. Made on {uk(today)} with Council Archive.</p></header>{nothing(d)}<nav>{contents}</nav>{sections}</main></body></html>'''


CSS = '''*{box-sizing:border-box}.add{display:none;margin:4px 0;padding:3px 10px;border:1px solid #cfc8be;border-radius:5px;background:#fff;color:#33302d;font:inherit;font-size:13px;cursor:pointer}.live .add{display:inline-block}@media print{.live .add{display:none}}body{margin:0;background:#fff;color:#33302d;font:15.5px/1.55 "Segoe UI",system-ui,sans-serif}main{max-width:1060px;margin:0 auto;padding:28px 24px 60px}
h1,h2,h3{font-family:Georgia,"Times New Roman",serif;font-weight:500;line-height:1.25}h1{font-size:34px;margin:0}h2{font-size:23px;margin:38px 0 10px;padding-top:14px;border-top:2px solid #33302d}h3{font-size:18px;margin:22px 0 6px}h4{font-size:15.5px;margin:0 0 4px}
.kicker,.note,.lead,header p{color:#69645e}.kicker{margin:0 0 4px}.note{font-size:14px}a{color:#286f93}nav{display:flex;flex-wrap:wrap;gap:4px 18px;margin-top:16px;font-size:14px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}.tiles div{background:#edf6fb;border-radius:5px;padding:12px 14px}.tiles b{display:block;font-size:26px;font-weight:600}.tiles span{color:#4d4843;font-size:14px}
blockquote{margin:10px 0;padding:6px 14px;border-left:3px solid #cfc8be;max-width:80ch}.ref{text-decoration:none;font-size:13px;white-space:nowrap}.none{color:#69645e;font-style:italic}
table{border-collapse:collapse;width:100%;font-size:14px;margin:8px 0}th,td{text-align:left;vertical-align:top;padding:7px 12px 7px 0;border-bottom:1px solid #e6e2dc;overflow-wrap:break-word}th{color:#69645e;font-size:13px;font-weight:600}.nowrap{white-space:nowrap}
.warn{background:#fcedcf;border-left:4px solid #c2571a;padding:10px 14px;margin:18px 0}.item{border-bottom:1px solid #e6e2dc;padding:12px 0}.tag{display:inline-block;margin:2px 0;padding:1px 9px;border:1px solid #cfc8be;border-radius:4px;font-size:13.5px}dl{display:grid;grid-template-columns:max-content 1fr;gap:2px 14px;margin:6px 0;font-size:14px}dt{color:#69645e}dd{margin:0}
.key{display:flex;flex-wrap:wrap;gap:4px 20px;font-size:13.5px;color:#4d4843}.key span{display:inline-flex;align-items:center;gap:5px}.scroll{overflow-x:auto}.lanes{display:block;width:100%;min-width:760px;font-family:"Segoe UI",system-ui,sans-serif}.sources{font-size:14px;padding-left:30px}.sources li{margin:4px 0}.sources li:target{background:#fcedcf}summary{cursor:pointer;color:#286f93;margin-top:8px}
@media print{main{max-width:none;padding:0}nav{display:none}.item,blockquote,tr,.lanes{break-inside:avoid}h2,h3,h4{break-after:avoid}.lanes{min-width:0}a{color:inherit}body{font-size:11pt}}'''


def nothing(d):
    """A plain warning at the top of a report that found nothing, with close spellings from the papers."""
    if d['found']: return ''
    said = ' or '.join(f'“{E(t)}”' for t in d['names'])
    tip = f" Did you mean {' or '.join(f'“{E(t)}”' for t in d['suggest'])}?" if d['suggest'] else ' Check the spelling, try other words the council might use, or separate several names with commas.'
    return f'<p class="warn"><b>Nothing in this archive matches {said}{" in these dates" if d["start"] or d["end"] else ""}.</b> Each name is searched as an exact phrase.{tip}</p>'


def make(store, a, council, name, query, start='', end='', local=True, today=None): return render(gather(store, a, council, name, query, start, end, today), local)
