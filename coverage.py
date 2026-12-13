"""Collection coverage: which meetings' papers are due, and whether the archive has them.

For each meeting in a window (by default the last 60 days and the next 8 weeks) this brings together:
  - the last time the app read the meeting page successfully, and any failed attempt since;
  - the council's email alerts about the meeting's reports, and whether any arrived after the last read;
  - papers saved, whether downloaded by the app or filed by hand through the inbox;
  - your own note that you checked the meeting page yourself.

A meeting needs collection when its papers are due (the publication deadline has passed) and nothing shows the
archive is up to date: it has not been read or filed since the deadline, or an alert has arrived since."""
from datetime import date, datetime, timedelta, timezone
import json, re
from html import unescape


REASONS = ('checked', 'cancelled', 'postponed')
CANCELLED = re.compile(r',\s*(CANCELLED|POSTPONED)\s*$', re.I)


def initialise(a):
    with a.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS coverage_marks(meeting_url TEXT PRIMARY KEY, marked TEXT)')
        cols = [r[1] for r in db.execute('PRAGMA table_info(coverage_marks)')]
        if 'reason' not in cols:
            db.execute("ALTER TABLE coverage_marks ADD COLUMN reason TEXT DEFAULT 'checked'")
            db.execute("ALTER TABLE coverage_marks ADD COLUMN source TEXT DEFAULT 'you'")


def mark(a, meeting_url, reason='checked', source='you', when=None):
    """'checked': you looked at the meeting page yourself and the archive has everything on it.
    'cancelled' or 'postponed': the meeting did not go ahead, so no papers are expected.
    'clear' removes the note. source is 'you' or 'page' (read from the meeting page's own heading)."""
    from archive import now
    initialise(a)
    with a.connect() as db:
        if reason == 'clear': db.execute('DELETE FROM coverage_marks WHERE meeting_url=?', (meeting_url,)); return
        if reason not in REASONS: raise ValueError('Unknown reason.')
        if source == 'page':
            old = db.execute('SELECT reason, source FROM coverage_marks WHERE meeting_url=?', (meeting_url,)).fetchone()
            if old and old['source'] == 'you': return              # your own note is never overwritten by a page reading
        db.execute('INSERT OR REPLACE INTO coverage_marks(meeting_url, marked, reason, source) VALUES(?,?,?,?)',
                   (meeting_url, when or now(), reason, source))


def cancelled(html):
    """'cancelled' or 'postponed' if a ModernGov meeting page's heading says so ('…6.00 pm, CANCELLED'), else ''."""
    m = re.search(r'(?is)<h2[^>]*class="mgSubTitleTxt"[^>]*>(.*?)</h2>', html)
    if not m: return ''
    heading = ' '.join(unescape(re.sub(r'<[^>]+>', ' ', m.group(1))).split())
    found = CANCELLED.search(heading)
    return found.group(1).lower() if found else ''


def _norm(s): return ' '.join((s or '').lower().replace('&', 'and').split())


def hand_filed(a):
    """{(committee, meeting date): newest file time} for papers filed by hand under raw_documents/<committee>/<date>/."""
    from planning import meeting_date
    found = {}
    with a.connect() as db:
        rows = db.execute("SELECT path,committee,meeting FROM docs WHERE path NOT LIKE '%/web_downloads/%' AND committee<>''").fetchall()
    for r in rows:
        day = meeting_date(r['meeting'])
        if not day: continue
        try: stamp = datetime.fromtimestamp((a.root / r['path']).stat().st_mtime, timezone.utc).isoformat()
        except OSError: continue
        key = (_norm(r['committee']), day)
        n, newest = found.get(key, (0, ''))
        found[key] = (n + 1, max(newest, stamp))
    return found


def report(a, back=60, ahead=56, today=None):
    from late import deadline
    initialise(a)
    today = today or date.today()
    start, end = (today - timedelta(days=back)).isoformat(), (today + timedelta(days=ahead)).isoformat()
    checks, counts = a.meeting_stats()
    filed = hand_filed(a)
    with a.connect() as db:
        marks = {r[0]: dict(r) for r in db.execute('SELECT meeting_url, marked, reason, source FROM coverage_marks')}
        failures = {}
        for r in db.execute('SELECT payload FROM source_problems'):
            p = json.loads(r[0])
            if p.get('kind') == 'Meeting page': failures[p['url']] = p['last_failed']
        alerts = {}
        for r in db.execute("SELECT meeting_url, received, title FROM alert_items WHERE meeting_url<>''"):
            alerts.setdefault(r[0], []).append((r[1], r[2]))
    from archive import canonical
    meetings = []
    for m in a.meeting_rows().values():
        if not m['date'] or not (start <= m['date'] <= end): continue
        url = m['url']; due = deadline(m['date'])
        read = checks.get(url, ''); n = counts.get(url, {})
        hand = filed.get((_norm(m['committee']), m['date']), (0, ''))
        failed = failures.get(canonical(url), '')
        note = marks.get(url) or {}
        mine = note.get('marked', '') if note.get('reason') == 'checked' else ''
        latest = max(read, hand[1], mine)                      # the last time the archive was brought up to date
        news = sorted(t for t, _ in alerts.get(url, []) if t > latest)
        papers_due = today.isoformat() > due
        if note.get('reason') in ('cancelled', 'postponed'):
            status = 'cancelled'
            why = ('Marked ' + note['reason'] + ' by you' if note.get('source') == 'you' else
                   'The meeting page said ' + note['reason'].upper()) + ' on ' + note['marked'][:10] + '. No papers are expected.'
        elif not papers_due: status, why = 'not_due', f'Papers are due by {due}.'
        elif news: status, why = 'needs', f'{len(news)} email alert(s) about new reports since the archive was last brought up to date.'
        elif latest and latest[:10] > due:
            status, why = 'done', 'Read or filed after the deadline, with no alerts since.'
            if not n.get('papers') and not hand[0]: why += ' No papers are recorded for it: if the meeting was cancelled, mark it Cancelled.'
        elif not latest: status, why = 'needs', 'Never read or filed.'
        else: status, why = 'needs', 'Last read or filed before the papers were due.'
        if status == 'needs' and failed and failed > read: why += ' The council website refused the app at the last attempt.'
        meetings.append(dict(url=url, committee=m['committee'] or '', label=m['label'], date=m['date'], deadline=due,
                             status=status, why=why, read=read, failed=failed if failed > read else '', marked=mine,
                             reason=note.get('reason', ''),
                             alerts=len(alerts.get(url, [])), new_alerts=len(news), papers=n.get('papers', 0),
                             saved=(n.get('saved', 0) or 0) + hand[0], filed=hand[0]))
    # Soonest meeting first among those needing collection: they matter most.
    order = {'needs': 0, 'not_due': 1, 'done': 2, 'cancelled': 3}
    meetings.sort(key=lambda m: (order[m['status']], m['date'] if m['status'] in ('needs', 'not_due') else '', m['committee']))
    committees = {}
    for m in meetings:
        c = committees.setdefault(m['committee'], dict(name=m['committee'], meetings=0, needs=0, done=0, not_due=0, cancelled=0, read='', failed=''))
        c['meetings'] += 1; c[m['status']] += 1
        c['read'] = max(c['read'], m['read']); c['failed'] = max(c['failed'], m['failed'])
    with a.connect() as db:
        unread = db.execute("SELECT count(*), sum(alerted<>'') FROM decisions WHERE read=''").fetchone()
    return dict(meetings=meetings, committees=sorted(committees.values(), key=lambda c: (-c['needs'], c['name'].lower())),
                window=dict(start=start, end=end), counts={k: sum(m['status'] == k for m in meetings) for k in order},
                decisions_unread=unread[0] or 0, decisions_unread_alerted=unread[1] or 0)
