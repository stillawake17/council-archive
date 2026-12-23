"""What to do next: the jobs waiting for the user, and what the archive found in the last week, for the To do page."""
from datetime import date, datetime, timedelta, timezone

REGISTER_DAYS = 1   # suggest reading the decisions register again after this many days
RECENT_DAYS = 7


def summary(a, watch=(), today=None):
    """Counts for the To do page. Each job disappears from the page when its count is zero."""
    import contracts
    import coverage
    import late
    today = today or date.today()
    since = (datetime.now(timezone.utc) - timedelta(days=RECENT_DAYS)).isoformat()
    cover = coverage.report(a, today=today)
    needs = [m for m in cover['meetings'] if m['status'] == 'needs']
    news = a.news('7d', watch=watch)
    papers = [p for m in late.report(a, date_from=(today - timedelta(days=60)).isoformat())['meetings'] for p in m['papers']
              if p['first_seen'] and p['first_seen'] >= since]
    removed = [r for r in a.removals() if r['missing_since'] >= since and not r['routine'] and not r['returned']]
    return dict(
        meetings=len(needs), next=needs[0] if needs else None, known=bool(a.meeting_rows()), listed=(a.catalog() or {}).get('created', ''),
        inbox=len(a.inbox_files()), decisions=_decisions(a, since), plans=_plans(a, since), contracts=contracts.counts(a, since),
        news=dict(total=news['total'], mentions=news['mentions'], unsaved=sum(not p['saved'] and not p.get('removed') for p in news['papers'])),
        late=sum(p['status'] == 'late' for p in papers), unclear=sum(p['status'] != 'late' for p in papers), removed=len(removed))


def _plans(a, since):
    """The forthcoming decisions list, or None if this council's website has no such list."""
    import plans
    return plans.counts(a, since) if a.profile.get('system') == 'moderngov' else None


def _decisions(a, since):
    """The officer decisions register: when it was last read, and what is unread, new or gone. None if there is no register."""
    import decisions
    if a.profile.get('system') != 'moderngov': return None
    decisions.initialise(a)
    with a.connect() as db:
        read = db.execute('SELECT max(checked) FROM decision_lists').fetchone()[0] or ''
        one = lambda where, *args: db.execute('SELECT count(*) FROM decisions WHERE ' + where, args).fetchone()[0]
        out = dict(last_read=read, unread=one("COALESCE(read,'')='' AND missing_since=''"), gone=one("missing_since<>''"),
                   gone_new=one('missing_since>=?', since), new=one('first_seen>=?', since), changed=one('changed>=?', since))
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(read)).days if read else None
    out['due'] = age is None or age >= REGISTER_DAYS or out['unread'] > 0
    return out
