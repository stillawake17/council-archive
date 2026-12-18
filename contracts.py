"""Contracts: tender, award and contract notices from Find a Tender, the government's procurement site.

Find a Tender publishes every notice as open data (Open Government Licence) through a documented feed:
https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages. The feed cannot be narrowed to one council, so it is
read a day at a time and only notices where one of the user's councils is the buyer are kept. One read serves every
council in the app. The site allows roughly 28 pages every three minutes and says how long to wait; the reader does.

A procurement usually has several notices (early notice, tender, award, change), tied together by one process number."""
import json
import re
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

SITE = 'https://www.find-tender.service.gov.uk'
FEED = SITE + '/api/1.0/ocdsReleasePackages'
DAYS = 365
AUTO_DAYS = 60          # an automatic check never goes back further than this
PAGES_A_DAY = 6         # measured: 450 to 630 notices on a working day, 100 to a page
SECONDS_A_PAGE = 6.5    # measured, with the waits the site asks for
MB_A_PAGE = 1.0

# What each notice is, and where it puts the contract: plan, tender, award, change, end (contract over), cancel, other.
KINDS = dict(UK1=('Pipeline notice', 'plan'), UK2=('Early market engagement notice', 'plan'), UK3=('Planned procurement notice', 'plan'),
             UK4=('Tender notice', 'tender'), UK5=('Direct award transparency notice', 'award'), UK6=('Contract award notice', 'award'),
             UK7=('Contract details notice', 'award'), UK9=('Contract performance notice', 'change'), UK10=('Contract change notice', 'change'),
             UK11=('Contract termination notice', 'end'), UK12=('Procurement termination notice', 'cancel'), UK13=('Dynamic market intention notice', 'plan'),
             UK14=('Dynamic market notice', 'other'), UK15=('Dynamic market change notice', 'other'), UK16=('Dynamic market closure notice', 'other'),
             UK17=('Payments compliance notice', 'other'))
FAILED = ('unsuccessful', 'cancelled', 'withdrawn')
STATES = ('open', 'closed', 'planned', 'awarded', 'ended', 'other')


def initialise(a):
    with a.connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS contract_notices(id TEXT PRIMARY KEY, process TEXT, published TEXT, kind TEXT, stage TEXT,
            title TEXT, facts TEXT, raw TEXT, first_seen TEXT);
        CREATE INDEX IF NOT EXISTS contract_process ON contract_notices(process);
        CREATE TABLE IF NOT EXISTS contract_days(day TEXT PRIMARY KEY, read TEXT);
        ''')


# ---------- whose notice is it ----------
def _plain(name): return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', name.lower().replace('&', ' and ').replace("'", '')).split())


def _place(name):
    """'London Borough of Lambeth' and 'Lambeth Council' -> 'lambeth'."""
    name = re.sub(r'\b(london|royal|metropolitan) borough\b', ' ', _plain(name))
    return ' '.join(w for w in name.split() if w not in ('the', 'of', 'city', 'council', 'county', 'borough', 'district', 'metropolitan', 'combined', 'authority'))


def is_council(name, council):
    """Whether a buyer's name on a notice is this council. Buyers type their own names and have several ID numbers."""
    n, c = _plain(name), _plain(council)
    if not c or not n: return False
    if n == c or n.startswith(c + ' '): return True
    return bool(re.search(r'\b(council|borough|authority)\b', n)) and _place(n) == _place(c) != '' and (' county ' in f' {n} ') == (' county ' in f' {c} ')


def buyers(r):
    named = [p.get('name') or '' for p in r.get('parties') or [] if 'buyer' in (p.get('roles') or [])]
    return list(dict.fromkeys(x for x in named + [(r.get('buyer') or {}).get('name') or ''] if x))


# ---------- reading one notice ----------
def _documents(o):
    if isinstance(o, dict):
        if o.get('documentType'): yield o
        for v in o.values(): yield from _documents(v)
    elif isinstance(o, list):
        for v in o: yield from _documents(v)


def _kind(r):
    code = next((d['noticeType'] for d in _documents(r) if d.get('id') == r['id'] and d.get('noticeType')), '')
    code = re.sub(r'\D*(\d+).*', r'UK\1', code) if code else ''
    if code in KINDS: return KINDS[code]
    tags = set(r.get('tag') or [])     # notices under the rules before February 2025 carry no UK number
    if tags & {'awardUpdate', 'contractUpdate', 'contractAmendment'}: return 'Contract change notice', 'change'
    if tags & {'contractTermination'}: return 'Contract termination notice', 'end'
    if tags & {'award', 'contract'}: return 'Contract award notice', 'award'
    if tags & {'tenderCancellation'}: return 'Procurement cancelled', 'cancel'
    if tags & {'tender', 'tenderUpdate', 'tenderAmendment'}: return 'Tender notice', 'tender'
    if tags & {'planning', 'planningUpdate'}: return 'Early notice', 'plan'
    return 'Notice', 'other'


def _money(v):
    """{'net','gross'} in pounds, or None. The site gives a figure before VAT, with VAT, or both."""
    if not v or v.get('currency', 'GBP') != 'GBP': return None
    out = {k: v[f] for k, f in (('net', 'amount'), ('gross', 'amountGross')) if isinstance(v.get(f), (int, float)) and v[f] > 0}
    return out or None


def facts(r):
    """The details shown for one notice."""
    t = r.get('tender') or {}; awards = r.get('awards') or []; made = r.get('contracts') or []; lots = t.get('lots') or []
    clean = lambda s: re.sub(r'[ \t]+', ' ', str(s or '')).strip()
    kind, stage = _kind(r)
    statuses = [x.get('status') for x in awards]
    if stage == 'award' and statuses and all(s in FAILED for s in statuses): kind, stage = kind + ': no contract awarded', 'cancel'
    if stage in ('tender', 'plan') and t.get('status') in FAILED: stage = 'cancel'
    by_award = {x.get('id'): x for x in awards}; suppliers = []
    for c in made or awards:
        w = by_award.get(c.get('awardID'), c) if made else c
        if (w.get('status') or '') in FAILED: continue
        names = [clean(s.get('name')) for s in w.get('suppliers') or [] if s.get('name')]
        suppliers.append(dict(name=', '.join(names), value=_money(c.get('value')) or _money(w.get('value'))))
    values = [s['value'] for s in suppliers if s['value']]
    if len(values) == 1: value, basis = values[0], 'contract' if made else 'award'
    elif values: value, basis = None, ''          # several winners: a total could count one framework ceiling many times
    else: value, basis = _money(t.get('value')), 'estimate'
    periods = [p for p in [c.get('period') for c in made] + [w.get('contractPeriod') for w in awards] + [l.get('contractPeriod') for l in lots] if p]
    ends = [p.get('endDate') for p in periods if p.get('endDate')]; starts = [p.get('startDate') for p in periods if p.get('startDate')]
    extents = [p.get('maxExtentDate') for p in periods if p.get('maxExtentDate')]
    signed = [c.get('dateSigned') for c in made if c.get('dateSigned')]
    bids = [s.get('value') for s in (r.get('bids') or {}).get('statistics') or [] if s.get('measure') == 'bids' and isinstance(s.get('value'), int)]
    method = clean(t.get('procurementMethodDetails'))
    changes = [clean(' '.join(x for x in (m.get('description'), m.get('rationale')) if x)) for c in made for m in c.get('amendments') or []]
    stones = (r.get('planning') or {}).get('milestones') or []
    links = [d['url'] for d in _documents(r) if d.get('documentType') == 'biddingDocuments' and re.match(r'https?://', d.get('url') or '')]
    links += re.findall(r'https?://[^\s<>"]+', t.get('submissionMethodDetails') or '')
    return dict(kind=kind, stage=stage, title=clean(t.get('title')) or 'Untitled', reference=clean(t.get('id')),
                about=clean(t.get('description') or next((l.get('description') for l in lots if l.get('description')), '')),
                buyers=buyers(r), suppliers=[s for s in suppliers if s['name'] or s['value']], value=value, basis=basis if value else '',
                closes=(t.get('tenderPeriod') or {}).get('endDate') or '', starts=min(starts)[:10] if starts else '', ends=max(ends)[:10] if ends else '',
                extent=max(extents)[:10] if extents else '', signed=max(signed)[:10] if signed else '',
                method=method, direct=t.get('procurementMethod') == 'direct' or bool(re.search(r'without (competition|prior publication)', method, re.I)),
                reason=clean(t.get('procurementMethodRationale')), bids=bids[0] if len(bids) == 1 else None,
                framework=bool((t.get('techniques') or {}).get('hasFrameworkAgreement')),
                engagement=next((m.get('dueDate') for m in stones if m.get('type') == 'engagement' and m.get('dueDate')), ''),
                expected=((t.get('communication') or {}).get('futureNoticeDate') or '')[:10], changes=[c for c in changes if c],
                documents=links[0] if links else '')


def _without_contacts(o):
    """The stored copy leaves out named contacts, emails and phone numbers: they are on the notice itself if needed."""
    if isinstance(o, dict): return {k: _without_contacts(v) for k, v in o.items() if k != 'contactPoint'}
    return [_without_contacts(v) for v in o] if isinstance(o, list) else o


def record(a, releases, when):
    """Keep the notices where this council is the buyer. Returns the titles of those not seen before."""
    council = a.profile.get('name', ''); new = []
    mine = [r for r in releases if r.get('id') and r.get('ocid') and any(is_council(n, council) for n in buyers(r))]
    if not mine: return new
    with a.connect() as db:
        for r in mine:
            f = facts(r)
            if db.execute('INSERT OR IGNORE INTO contract_notices(id,first_seen) VALUES(?,?)', (r['id'], when)).rowcount: new.append(f['title'])
            db.execute('UPDATE contract_notices SET process=?,published=?,kind=?,stage=?,title=?,facts=?,raw=? WHERE id=?',
                       (r['ocid'], r.get('date') or '', f['kind'], f['stage'], f['title'], json.dumps(f), json.dumps(_without_contacts(r)), r['id']))
    return new


# ---------- reading the feed ----------
class Stopped(Exception): pass


def _pause(seconds, stop):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if stop(): raise Stopped()
        time.sleep(min(.5, max(0, end - time.monotonic())))


def fetch(url, stop, waiting=lambda s: None, open_=urllib.request.urlopen, pause=_pause):
    """One page of the feed, waiting as long as the site asks when it says to slow down."""
    faults = 0
    while True:
        if stop(): raise Stopped()
        try:
            with open_(urllib.request.Request(url, headers={'User-Agent': 'Council-Archive', 'Accept': 'application/json'}), timeout=90) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                after = e.headers.get('Retry-After') or ''
                seconds = min(900, int(after) if after.isdigit() else 120); waiting(seconds); pause(seconds + 1, stop); waiting(0); continue
            if e.code < 500: raise ValueError(f'Find a Tender refused the request (error {e.code}).')
            fault = f'error {e.code}'
        except (OSError, ValueError) as e: fault = str(getattr(e, 'reason', e))
        faults += 1
        if faults > 3: raise ValueError(f'Find a Tender could not be read ({fault}). What was read so far is saved; try again later.')
        pause(10 * faults, stop)


def missing_days(a, days=DAYS, today=None, when=None, auto=False):
    """Days still to read, newest first. A day counts as read once it was read after it had ended."""
    today = today or date.today(); when = when or datetime.now(timezone.utc)
    with a.connect() as db: read = {r['day']: r['read'] for r in db.execute('SELECT * FROM contract_days')}
    if auto:
        if not read: return []
        days = min(AUTO_DAYS, (today - date.fromisoformat(min(read))).days + 1)
    recent = (when - timedelta(hours=1)).isoformat(); out = []
    for n in range(days):
        d = today - timedelta(days=n); done = read.get(d.isoformat(), '')
        over = (datetime(d.year, d.month, d.day, tzinfo=timezone.utc) + timedelta(hours=30)).isoformat()
        if done and (done >= over or done >= recent): continue
        out.append(d.isoformat())
    return out


def estimate(days):
    """(minutes, megabytes) to read these days. Very little is published at weekends."""
    pages = sum(PAGES_A_DAY if date.fromisoformat(d).weekday() < 5 else 1 for d in days)
    quick = min(pages, 25)      # the site lets a short read through without a wait
    return max(1, round((quick * 1.5 + (pages - quick) * SECONDS_A_PAGE) / 60)), round(pages * MB_A_PAGE)


def read(archives, log, progress, stop, days=DAYS, auto=False, get=None):
    """Read every day that any of these councils still needs, newest first. Each day is saved as it is finished."""
    from archive import now
    get = get or (lambda url: fetch(url, stop, lambda s: progress(dict(info, waiting=s))))
    need = {id(a): set(missing_days(a, days, auto=auto)) for a in archives}
    todo = sorted(set().union(*need.values()) if need else [], reverse=True)
    info = dict(done=0, total=len(todo), day='', found=0, waiting=0); found = {id(a): [] for a in archives}; progress(info)
    try:
        for n, day in enumerate(todo):
            info.update(done=n, day=day); progress(info)
            url = f'{FEED}?limit=100&updatedFrom={day}T00:00:00&updatedTo={day}T23:59:59'; releases = []; began = now(); seen = set()
            while url:
                if stop(): raise Stopped()
                if not url.startswith(FEED + '?') or url in seen: raise ValueError('Find a Tender gave an unexpected next page, so reading stopped.')
                seen.add(url); page = get(url)
                if not isinstance(page.get('releases'), list): raise ValueError('Find a Tender sent something other than notices, so reading stopped.')
                releases += page['releases']; url = (page.get('links') or {}).get('next')
            for a in archives:
                if day not in need[id(a)]: continue
                new = record(a, releases, began); found[id(a)] += new
                with a.connect() as db: db.execute('INSERT OR REPLACE INTO contract_days VALUES(?,?)', (day, began))
            info.update(done=n + 1, found=sum(len(x) for x in found.values()))
        progress(info); ended = 'finished'
    except Stopped: ended = 'stopped'
    for a in archives:
        if found[id(a)]: log(f"Find a Tender: {len(found[id(a)])} new contract notice(s) for {a.profile.get('name', 'this council')}.")
    log(f"Find a Tender: {ended} after {info['done']} of {info['total']} day(s).")
    return ended


# ---------- showing ----------
def _process(rows, when):
    """One contract from its notices, newest last. Later notices win, but a detail they leave out is kept."""
    notes = [dict(json.loads(r['facts']), id=r['id'], published=r['published'], first_seen=r['first_seen'], url=f"{SITE}/Notice/{r['id']}") for r in rows]
    out = dict(direct=False)
    for n in notes:
        for k, v in n.items():
            if k in ('changes', 'kind', 'stage'): continue
            if k == 'direct' and not n['method']: continue
            if v not in ('', None, []) or k not in out: out[k] = v
        if n['suppliers'] and not n['value']: out['value'] = None; out['basis'] = ''      # several winners replace the estimate
    main = [n['stage'] for n in notes if n['stage'] != 'other']; last = main[-1] if main else 'other'
    if last == 'cancel': state = 'ended'
    elif {'award', 'change', 'end'} & set(main): state = 'awarded'
    elif 'tender' in main:
        latest = [n for n in notes if n['stage'] == 'tender'][-1]
        closes = latest['closes'] or (datetime.fromisoformat(latest['published'].replace('Z', '+00:00')) + timedelta(days=90)).isoformat()
        state = 'open' if datetime.fromisoformat(closes.replace('Z', '+00:00')) >= when else 'closed'
    else: state = 'planned' if main else 'other'
    award = next((n for n in notes if n['stage'] == 'award' and n['signed']), None); lag = None
    if award: lag = (date.fromisoformat(award['published'][:10]) - date.fromisoformat(award['signed'])).days
    out.update(process=rows[0]['process'], state=state, terminated=last == 'end', lag=lag, changes=[dict(published=n['published'], text=t) for n in notes for t in n['changes']],
               notices=[dict(id=n['id'], url=n['url'], kind=n['kind'], published=n['published']) for n in notes][::-1],
               published=notes[-1]['published'], changed=any(n['stage'] == 'change' for n in notes))
    return out


def listing(a, window='all', query='', watch=(), watched=False, direct=False, state='', limit=1000, when=None):
    """Contracts for one tab: open, awarded, planned or all."""
    if window not in ('open', 'awarded', 'planned', 'all') or state not in ('',) + STATES: raise ValueError('Choose which contracts to show.')
    when = when or datetime.now(timezone.utc); groups = {}
    with a.connect() as db:
        for r in db.execute('SELECT id,process,published,facts,first_seen FROM contract_notices ORDER BY published,id'): groups.setdefault(r['process'], []).append(r)
        span = db.execute('SELECT min(day),max(day),max(read),count(*) FROM contract_days').fetchone()
    every = [_process(rows, when) for rows in groups.values()]
    counts = {s: sum(p['state'] == s for p in every) for s in STATES}
    words = [' '.join((x or y).casefold().split()) for x, y in re.findall(r'"([^"]+)"|(\S+)', query[:1000])]
    fresh = (when - timedelta(days=7)).isoformat(); out = []
    for p in every:
        if window != 'all' and p['state'] != window or state and p['state'] != state or direct and not p['direct']: continue
        body = ' '.join([p['title'], p['about'], p['reference'], p['method'], *(s['name'] for s in p['suppliers']), *(c['text'] for c in p['changes']), *(n['id'] for n in p['notices'])]).casefold()
        if not all(w in body for w in words): continue
        p['watch'] = [t for t in watch if t.casefold() in body]
        if watched and not p['watch']: continue
        p['new'] = p['published'] >= fresh; out.append(p)
    out.sort(key=lambda p: p['published'], reverse=True)
    if window == 'open': out.sort(key=lambda p: p['closes'] or '9999')
    return dict(contracts=out[:limit], total=len(out), counts=counts, mentions=sum(bool(p['watch']) for p in out),
                first_day=span[0] or '', last_day=span[1] or '', last_read=span[2] or '', days=span[3])


def counts(a, since):
    """For the To do page, or None until the notices have been read once."""
    with a.connect() as db:
        if not db.execute('SELECT 1 FROM contract_days LIMIT 1').fetchone(): return None
        n = {r['stage']: r['n'] for r in db.execute('SELECT stage,count(*) n FROM contract_notices WHERE published>=? GROUP BY stage', (since,))}
    return dict(new=sum(n.values()), tenders=n.get('tender', 0), awards=n.get('award', 0), changes=n.get('change', 0) + n.get('end', 0))
