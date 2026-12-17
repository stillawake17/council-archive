"""Papers and officer decisions saved from a page the user has open in their own browser, via the Chrome button.

The button reads the page and its agenda items' full document lists in the user's own browser, at the user's
request. This module does the rest exactly as a check would: it records what the page listed and when (timing
evidence), notes a cancellation, and files each PDF the browser sends against the paper it came from."""
from urllib.parse import urlparse, parse_qsl, unquote
from datetime import date
from html import unescape
import base64, hashlib, re

MONTHS = 'january february march april may june july august september october november december'.split()
HEADING = re.compile(r'(?is)<h2[^>]*class="mgSubTitleTxt"[^>]*>(.*?)</h2>')
WHEN = re.compile(r'^(.*?)\s+-\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday),\s*(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+),?\s+(\d{4})\s*(.*?)\s*(?:,\s*(?:cancelled|postponed))?\s*$', re.I)


def council_for(url, archives):
    """The archive whose committee website this page is on."""
    host = (urlparse(url).hostname or '').lower()
    for key, a in archives.items():
        if host and (urlparse(a.profile.get('meetings_url', '')).hostname or '').lower() == host: return key
    return None


def _meeting_id(url):
    p = urlparse(url)
    q = {k.lower(): v for k, v in parse_qsl(p.query)}
    return (p.hostname or '').lower(), p.path.lower().rsplit('/', 1)[-1], q.get('mid') or q.get('meetingid') or ''


def heading(html):
    """(committee, label, ISO date) from a ModernGov meeting page heading such as
    'Planning Committee B - Wednesday, 25th November, 2026 6.00 pm', or None."""
    m = HEADING.search(html)
    if not m: return None
    text = ' '.join(unescape(re.sub(r'<[^>]+>', ' ', m.group(1))).split())
    w = WHEN.match(text)
    if not w or w.group(3).lower() not in MONTHS: return None
    month = MONTHS.index(w.group(3).lower()) + 1
    try: day = date(int(w.group(4)), month, int(w.group(2)))
    except ValueError: return None
    label = f'{day.day} {w.group(3)[:3].title()} {day.year}' + (' ' + w.group(5) if w.group(5) else '')
    return w.group(1).strip(), label, day.isoformat()


def meeting(a, url, html):
    """The archive's record of this meeting page: its known address, committee and date."""
    from readers import Reader
    from archive import canonical
    reader = Reader(a.profile['system'])
    if not reader.meeting(url): raise ValueError('This is not a meeting page. Open a meeting (the page listing its agenda and papers), then click the button.')
    if not reader.recognised(url, html): raise ValueError('This page did not look like a meeting page, so nothing was recorded.')
    ident = _meeting_id(url)
    for m in a.meeting_rows().values():
        if ident[2] and _meeting_id(m['url']) == ident: return dict(url=m['url'], committee=m['committee'] or '', label=m['label'] or '', date=m.get('date') or '')
    found = heading(html)
    if not found: raise ValueError('The app does not know this meeting yet and could not read its committee and date. Check the committee in the app first.')
    return dict(url=canonical(url), committee=found[0], label=found[1], date=found[2])


NOTICE_LIMIT = 20   # notices read per click on the register page: about the pace of someone reading through it
RANGE = re.compile(r'(\d{1,2})/(\d{1,2})/(\d{4})-(\d{1,2})/(\d{1,2})/(\d{4})')


def kind(url):
    import decisions
    if decisions.is_decision(url): return 'notice'
    if 'mglistofficerdecisions.aspx' in url.lower(): return 'register'
    import plans
    if plans.is_list(url): return 'plans'
    if plans.number(url): return 'plan'
    if plans.index_kind(url): return 'forwardplans'
    return 'meeting'


def look(a, url, html, watch=()):
    """First step. A meeting page: which meeting, and which agenda items' own pages the browser should read too.
    A decision notice: recorded now. The decisions register: recorded now, with the next notices to read."""
    from readers import Reader, parse_links
    from archive import canonical
    k = kind(url)
    if k == 'notice': return dict(notice(a, url, html), kind='notice')
    if k == 'register': return dict(decision_list(a, url, html, watch), kind='register')
    if k == 'plan': return dict(plan_item(a, url, html), kind='plan')
    if k == 'plans': return dict(plan_list(a, url, html, watch), kind='plans')
    if k == 'forwardplans': return dict(forward_plans(a, url, html), kind='forwardplans')
    m = meeting(a, url, html)
    reader = Reader(a.profile['system'])
    items = list(dict.fromkeys(canonical(u) for u, t in parse_links(html, url) if reader.more_documents(u, t)))
    return dict(meeting=m, item_pages=items, kind='meeting')


def _moderngov(a):
    import decisions
    if a.profile.get('system') != 'moderngov': raise ValueError(decisions.NOT_MODERNGOV)


def decision_list(a, url, html, watch=()):
    """The officer decisions register as the user sees it: record the notices it lists, now, and choose the next
    unread notices for the browser to read. If the page shows its date range, notices that should be in that
    range but are missing are noted, as a check would."""
    import decisions
    from archive import now
    from problems import resolve
    _moderngov(a)
    if not decisions.register(html): raise ValueError('This page did not look like the officer decisions register, so nothing was recorded.')
    host = urlparse(a.profile['meetings_url']).hostname
    found = [x for x in decisions.parse_list(html, url) if urlparse(x[0]).hostname == host]
    checked = now(); missing = 0
    q = {k.lower(): v for k, v in parse_qsl(urlparse(url).query)}
    span = RANGE.search(unquote(q.get('dr', '')))
    if span:
        d = [int(x) for x in span.groups()]
        try: start, end = date(d[2], d[1], d[0]).isoformat(), date(d[5], d[4], d[3]).isoformat()
        except ValueError: span = None
    if span: new, missing = decisions.record_list(a, found, checked, start, end, html)
    else:
        new = []
        with a.connect() as db:
            for u, title, shown in found:
                if db.execute('INSERT OR IGNORE INTO decisions(url,number,title,listed_date,first_seen) VALUES(?,?,?,?,?)',
                              (u, decisions.number(u), title, shown, checked)).rowcount: new.append(u)
        folder = a.work / 'decision_pages' / 'register'; folder.mkdir(parents=True, exist_ok=True)
        (folder / (checked.replace(':', '-') + '.html')).write_text(html, encoding='utf-8')
    gone = []
    if missing:
        with a.connect() as db:
            gone = [dict(r, read=bool(r['read'])) for r in
                    db.execute('SELECT number,title,url,read FROM decisions WHERE missing_since=? ORDER BY number', (checked,))]
    resolve(a, url)
    nxt = decisions.next_unread(a, NOTICE_LIMIT, watch)
    return dict(listed=len(found), new=len(new), missing=missing, gone=gone,
                notices=[dict(url=r['url'], title=r['title'] or f"Decision {r['number']}") for r in nxt['notices']],
                remaining=nxt['remaining'])


def notice(a, url, html):
    """One officer decision notice, read now as a check would read it. Returns its attachments not yet saved."""
    import decisions
    from archive import canonical, now
    from problems import resolve
    _moderngov(a)
    url = canonical(url)
    n = decisions.parse_notice(html, url)
    if not n['recognised']: raise ValueError('This page did not look like an officer decision notice, so nothing was recorded.')
    result = decisions.record_notice(a, url, n, html, now())
    resolve(a, url)
    saved = a.lookup_saved({d['url']: 1 for d in n['documents']})
    todo = [dict(url=d['url'], title=d['title'] or n['title']) for d in n['documents'] if d['url'] not in saved]
    return dict(notice=dict(url=url, title=n['title'], decided=n['decided'], published=n['published']),
                result=result, todo=todo, already=len(n['documents']) - len(todo))


def plan_list(a, url, html, watch=()):
    """The forthcoming decisions list: recorded now, with the next items whose own pages the browser should read."""
    import plans
    from archive import now
    from problems import resolve
    _moderngov(a)
    r = plans.record_list(a, html, now()); resolve(a, url)
    rows = plans.to_read(a, watch)
    return dict(r, items=[dict(url=x['url'], title=x['title']) for x in rows[:plans.ITEM_LIMIT]], remaining=max(0, len(rows) - plans.ITEM_LIMIT))


def forward_plans(a, url, html):
    """A forward plans page. The page of all committees: which committees' pages the browser should read. One committee's
    page: recorded now. One plan: recorded now, with its printed copy if that is not yet saved."""
    import plans
    from archive import now
    from problems import resolve
    _moderngov(a); scope = plans.index_kind(url)
    if scope == 'home': out = dict(committees=plans.record_home(a, html, now()))
    elif scope == 'committee':
        committee, new = plans.record_committee(a, html, now()); out = dict(committee=committee, new=new)
    else:
        p, added, removed, changed = plans.record_plan(a, html, now())
        pdf = plans.printed(a, p['id']); saved = pdf and a.lookup_saved({pdf['url']: 1})
        out = dict(plan=p['title'], listed=len(p['items']), whole=p['whole'], added=added, removed=removed, changed=changed,
                   todo=[dict(url=pdf['url'], title=pdf['title'])] if pdf and not saved else [])
    resolve(a, url)
    return dict(out, scope=scope)


def plans_next(a, committee=''):
    """The next plans for the browser to read."""
    import plans
    rows = plans.plans_to_read(a, committee)
    return dict(plans=[dict(url=r['url'], title=r['title']) for r in rows[:plans.ITEM_LIMIT]], remaining=max(0, len(rows) - plans.ITEM_LIMIT))


def plan_item(a, url, html):
    """One forthcoming decision's own page. Returns its documents not yet saved."""
    import plans
    from archive import now
    from problems import resolve
    _moderngov(a)
    row, result = plans.record_item(a, url, html, now()); resolve(a, row['url'])
    saved = a.lookup_saved({d['url']: 1 for d in row['documents']})
    todo = [dict(url=d['url'], title=d['title'] or row['title']) for d in row['documents'] if d['url'] not in saved]
    return dict(item=dict(url=row['url'], title=row['title'], due=row['due_text']), result=result, todo=todo, already=len(row['documents']) - len(todo))


def record(a, url, html, items, failed=0):
    """Second step: record what the page and its items listed, now, and return the papers not yet saved."""
    from readers import Reader, parse_links
    from archive import canonical, now
    from problems import resolve
    import coverage
    m = meeting(a, url, html)
    reader = Reader(a.profile['system'])
    host = urlparse(a.profile['meetings_url']).hostname
    mine = lambda u: urlparse(u).hostname == host
    found = list(dict.fromkeys((canonical(u), t) for u, t in parse_links(html, url) if mine(u) and reader.document(u)))
    known = {u for u, _ in found}; item_pages = set()
    for page_url, page_html in (items or {}).items():
        for u, t in parse_links(page_html, page_url):
            u = canonical(u)
            if mine(u) and reader.document(u) and u not in known:
                found.append((u, t)); known.add(u); item_pages.add(u)
    off = coverage.cancelled(html)
    if off: coverage.mark(a, m['url'], off, 'page')
    added, first = a.record_observation(m['url'], m['committee'], m['label'], found, html, now(), item_pages, complete=not failed)
    resolve(a, m['url'])
    saved = a.lookup_saved({u: 1 for u, _ in found})
    todo = [dict(url=u, title=t or 'Council paper') for u, t in found if u not in saved]
    return dict(meeting=m, listed=len(found), new=0 if first else added, first=first, removed=a.removed,
                cancelled=off, todo=todo, already=len(found) - len(todo))


def save_paper(a, meeting_url, url, title, data, notice_url='', plan_url=''):
    """File one PDF the browser fetched from the council website, as a check's download would.
    notice_url, plan_url: the PDF is attached to this officer decision notice, or to this forthcoming decision or
    forward plan, rather than listed on a meeting page."""
    from archive import canonical, clean_filename, now
    from problems import resolve
    body = base64.b64decode(data or '', validate=True)
    if not body.startswith(b'%PDF-'): raise ValueError('The council website did not send a PDF for ' + (title or url) + '.')
    url = canonical(url)
    with a.connect() as db:
        if plan_url:
            import plans, json
            copy = plans.printed(a, plans.plan_number(plan_url)) if plans.plan_number(plan_url) else None
            r = db.execute('SELECT number,title,due,documents FROM plan_items WHERE number=?', (plans.number(plan_url),)).fetchone()
            doc = next((d for d in json.loads(r['documents']) if d['url'] == url), None) if r else None
            listed = copy if copy and copy['url'] == url else doc and dict(title=doc['title'] or r['title'], **plans.paper(dict(r)))
        elif notice_url:
            import decisions, json
            r = db.execute('SELECT url,number,title,decided,listed_date,documents FROM decisions WHERE url=?', (canonical(notice_url),)).fetchone()
            doc = next((d for d in json.loads(r['documents'] or '[]') if d['url'] == url), None) if r else None
            listed = doc and dict(title=doc['title'] or r['title'], **{k: v for k, v in decisions.paper(dict(r)).items() if k != 'meeting_url'})
        else:
            listed = db.execute('SELECT title,committee,meeting FROM observations WHERE url=? AND meeting_url=?', (url, meeting_url)).fetchone()
        known = db.execute('SELECT path FROM downloads WHERE url=?', (url,)).fetchone()
    if not listed: raise ValueError('That paper is not linked from this ' + ('item.' if plan_url else 'notice.' if notice_url else 'meeting page.'))
    if known and (a.root / known['path']).is_file():
        return dict(path=known['path'], existing=True)
    out = a.root / 'data' / 'raw_documents' / 'web_downloads'; out.mkdir(parents=True, exist_ok=True)
    fn = clean_filename(title or listed['title'] or 'Council paper')
    if not fn.lower().endswith('.pdf'): fn += '.pdf'
    room = max(20, min(100, 240 - len(str(out)) - 26))
    target = out / (hashlib.sha256(url.encode()).hexdigest()[:20] + '_' + fn[:-4][:room] + '.pdf')
    temp = target.with_suffix('.part'); temp.write_bytes(body); temp.replace(target)
    rel = target.relative_to(a.root).as_posix()
    with a.connect() as db:
        db.execute('INSERT OR REPLACE INTO downloads VALUES(?,?,?,?,?,?)',
                   (url, rel, title or listed['title'], listed['committee'], listed['meeting'], now()))
    resolve(a, url)
    return dict(path=rel, existing=False)
