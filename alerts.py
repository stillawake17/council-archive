"""Council email alerts as evidence: ModernGov's "New Items of Interest" emails.

A council's ModernGov site can email subscribers a daily list of newly published items. Each line gives the time the
council's system says the item was published, what it is (a report, a supplement, an officer decision), its title,
the committee or decision maker, and a link. The app reads these emails from your own mailbox, so it does not need
the council website at all.

  - Officer decisions in an alert are added to the Decisions page (as notices listed but not yet read).
  - Committee reports are matched to the committee's next meeting and give the Late and removed page an independent publication
    time from the council itself.

Mail is read with IMAP (for Gmail, with an app password you create yourself). The password is kept only on this
computer, encrypted with your Windows account where possible. Saved .eml files in an archive's data/alert_emails
folder are read too, for any other mail service."""
from datetime import datetime, timezone, timedelta
from email import message_from_bytes, policy
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from urllib.parse import urlparse
import base64, hashlib, imaplib, json, re

SUBJECT = 'New Items of Interest'
LINE = re.compile(r'^(?P<when>[A-Z][a-z]+day, .+?\d{4}(?:, [\d.]+ ?[ap]m)?) - (?P<kind>[A-Za-z ]+?): (?P<rest>.+?)\.?$')
LINK = re.compile(r'https?://[^\s"\'<>]+?(?:mgAi\.aspx\?id=\d+|ieDecisionDetails\.aspx\?Id=\d+|mgIHH\.aspx\?IId=\d+)[^\s"\'<>]*', re.I)
REPORT_KINDS = ('report published', 'supplemental report published', 'agenda published', 'minutes published', 'draft minutes published')


# ---- Keeping the password on this computer only ----

def _dpapi(data, protect):
    """Windows' per-user encryption (DPAPI). Returns None where it is unavailable."""
    try:
        import ctypes
        from ctypes import wintypes
        class Blob(ctypes.Structure):
            _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]
        buf = ctypes.create_string_buffer(data, len(data))
        src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))); out = Blob()
        fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
        if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)): return None
        result = ctypes.string_at(out.pbData, out.cbData); ctypes.windll.kernel32.LocalFree(out.pbData)
        return result
    except Exception:
        return None


def save_settings(path, address, password=None):
    """Store the mail address and (if given) the app password. The password is never sent back to the page."""
    old = load_settings(path)
    settings = dict(address=address.strip(), host='imap.gmail.com')
    if password is None: settings['secret'] = old.get('secret', ''); settings['protected'] = old.get('protected', False)
    elif password:
        raw = password.replace(' ', '').encode('utf-8'); sealed = _dpapi(raw, True)
        settings['secret'] = base64.b64encode(sealed or raw).decode(); settings['protected'] = bool(sealed)
    else: settings['secret'] = ''; settings['protected'] = False
    settings['last_read'] = old.get('last_read', '')
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp'); tmp.write_text(json.dumps(settings), encoding='utf-8'); tmp.replace(path)
    return public(settings)


def load_settings(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def password(settings):
    if not settings.get('secret'): return ''
    raw = base64.b64decode(settings['secret'])
    if settings.get('protected'):
        raw = _dpapi(raw, False)
        if raw is None: raise RuntimeError('The saved app password could not be unlocked on this Windows account. Enter it again.')
    return raw.decode('utf-8')


def public(settings):
    return dict(address=settings.get('address', ''), has_password=bool(settings.get('secret')), last_read=settings.get('last_read', ''))


def mark_read(path, when):
    s = load_settings(path); s['last_read'] = when
    path.write_text(json.dumps(s), encoding='utf-8')


# ---- Reading the emails ----

def text_of(msg):
    """The plain text of an alert, falling back to its HTML."""
    plain = msg.get_body(preferencelist=('plain',))
    if plain: return plain.get_content()
    html = msg.get_body(preferencelist=('html',))
    if not html: return ''
    body = re.sub(r'(?i)<a [^>]*href=[\'"]([^\'"]+)[\'"][^>]*>.*?</a>', r' \1 ', html.get_content())
    body = re.sub(r'(?i)<(br|/p|hr)[^>]*>', '\n', body)
    return unescape(re.sub(r'<[^>]+>', '', body))


def published_at(when):
    """'Thursday, 3rd December, 2026, 2.36 pm' -> ('2026-12-03', '14:36') ; time may be absent."""
    from planning import meeting_date
    day = meeting_date(when.replace(',', ' '))
    m = re.search(r'(\d{1,2})\.(\d{2}) ?([ap])m', when)
    clock = ''
    if m:
        h = int(m.group(1)) % 12 + (12 if m.group(3) == 'p' else 0); clock = f'{h:02d}:{m.group(2)}'
    return day, clock


def parse(raw):
    """One alert email -> dict(message_id, received, items=[...]). Items keep the council's own wording."""
    msg = message_from_bytes(raw, policy=policy.default)
    if SUBJECT.lower() not in str(msg.get('Subject', '')).lower(): return None
    received = parsedate_to_datetime(msg['Date']).astimezone(timezone.utc).isoformat() if msg.get('Date') else ''
    message_id = str(msg.get('Message-ID') or hashlib.sha256(raw).hexdigest()).strip()
    items = []
    blocks = re.split(r'\n\s*_{10,}\s*\n|\n-{10,}\n', text_of(msg))
    for block in blocks:
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        head = next((l for l in lines if LINE.match(l)), None)
        link = LINK.search(block)
        if not head or not link: continue
        m = LINE.match(head)
        day, clock = published_at(m.group('when'))
        items.append(dict(when=m.group('when'), published=day, clock=clock, kind=m.group('kind').strip(),
                          rest=unescape(m.group('rest')).strip(), url=link.group(0).replace('&amp;', '&')))
    return dict(message_id=message_id, received=received, items=items)


ROLE = re.compile(r'(?:Executive |Service |Strategic |Assistant |Deputy |Interim |Acting )*(?:Director|Head of|Chief|Cabinet Member|Leader|Mayor|Monitoring Officer|Section 151|Lead Member|Portfolio Holder)\b')


def split_who(rest, names, maker=False):
    """'Barton House, Homes and Housing Delivery Policy Committee' -> (title, committee). Committee names can contain
    commas, so the longest ending that is a known name wins; otherwise the text after the last comma is taken."""
    def norm(x): return ' '.join(x.lower().replace('&', 'and').split())
    known = {norm(n): n for n in names if n}
    cuts = [m.start() for m in re.finditer(', ', rest)]
    for cut in cuts:                                   # earliest cut = longest ending
        if norm(rest[cut + 2:]) in known: return rest[:cut].strip(), known[norm(rest[cut + 2:])]
    if maker:                                          # decision makers' job titles can contain commas too
        for cut in cuts:
            if ROLE.match(rest[cut + 2:]): return rest[:cut].strip(), rest[cut + 2:].strip()
    if cuts: return rest[:cuts[-1]].strip(), rest[cuts[-1] + 2:].strip()
    return rest.strip(), ''


# ---- Recording them in an archive ----

def initialise(a):
    with a.connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS alert_items(message_id TEXT, received TEXT, kind TEXT, title TEXT, who TEXT,
            published TEXT, clock TEXT, when_text TEXT, url TEXT, meeting_url TEXT DEFAULT '',
            PRIMARY KEY(message_id, url));
        CREATE INDEX IF NOT EXISTS alert_items_meeting ON alert_items(meeting_url);
        ''')
        if 'alerted' not in [r[1] for r in db.execute('PRAGMA table_info(decisions)')]:
            db.execute("ALTER TABLE decisions ADD COLUMN alerted TEXT DEFAULT ''")
        # Notices known only from an alert take its publication date, so they sort among the others.
        if db.execute("SELECT name FROM sqlite_master WHERE name='alert_items'").fetchone():
            db.execute("""UPDATE decisions SET published=(SELECT min(i.published) FROM alert_items i WHERE i.url=decisions.url AND i.published<>'')
                          WHERE published='' AND listed_date='' AND alerted<>''""")


def belongs(a, url):
    return (urlparse(url).hostname or '').lower() == (urlparse(a.profile['meetings_url']).hostname or '').lower()


def meeting_for(a, committee, day, rows=None):
    """The committee's first meeting on or after the publication day, within 10 weeks (papers come before a meeting)."""
    def norm(s): return ' '.join((s or '').lower().replace('&', 'and').split())
    if not day: return ''
    limit = (datetime.fromisoformat(day) + timedelta(days=70)).date().isoformat()
    rows = rows if rows is not None else a.meeting_rows().values()
    options = sorted((r['date'], r['url']) for r in rows if norm(r['committee']) == norm(committee) and r['date'] and day <= r['date'] <= limit)
    return options[0][1] if options else ''


def record(a, alert):
    """Add one parsed alert to an archive. Returns counts. Items for other councils' websites are left alone."""
    from archive import canonical
    initialise(a)
    rows = list(a.meeting_rows().values())
    committees = {r['committee'] for r in rows if r['committee']}
    with a.connect() as db:
        makers = {r[0] for r in db.execute("SELECT DISTINCT maker FROM decisions WHERE maker<>''")}
    counts = dict(items=0, decisions=0, reports=0, matched=0)
    for it in alert['items']:
        if not belongs(a, it['url']): continue
        url = canonical(it['url']); low = url.lower()
        plan = 'mgihh.aspx' in low                     # a forward plan entry: no committee or meeting yet
        # Committee decisions share the officer decisions' link; ModernGov words them "Decision published" and names a committee.
        title, who = split_who(it['rest'], set() if plan else committees | makers, maker=it['kind'].lower() == 'published decision')
        committee_decision = 'iedecisiondetails.aspx' in low and (it['kind'].lower() == 'decision published' or who in committees)
        decision = 'iedecisiondetails.aspx' in low and not committee_decision
        if plan: title, who = it['rest'].strip(), ''
        meeting = '' if (decision or plan or committee_decision) else meeting_for(a, who, it['published'], rows)
        with a.connect() as db:
            cur = db.execute('INSERT OR IGNORE INTO alert_items VALUES(?,?,?,?,?,?,?,?,?,?)',
                             (alert['message_id'], alert['received'], it['kind'], title, who, it['published'], it['clock'], it['when'], url, meeting))
            if not cur.rowcount: continue
            counts['items'] += 1
            if decision:
                number = int(re.search(r'id=(\d+)', url, re.I).group(1))
                db.execute("INSERT OR IGNORE INTO decisions(url,number,title,listed_date,published,first_seen,alerted) VALUES(?,?,?,?,?,?,?)",
                           (url, number, title, '', it['published'] or '', alert['received'], alert['received']))
                db.execute("UPDATE decisions SET alerted=? WHERE url=? AND (alerted='' OR alerted>?)", (alert['received'], url, alert['received']))
                # The alert gives the council's publication date; keep it until the notice itself is read.
                db.execute("UPDATE decisions SET published=? WHERE url=? AND published='' AND ?<>''", (it['published'] or '', url, it['published'] or ''))
                counts['decisions'] += 1
            elif not (plan or committee_decision):
                counts['reports'] += 1; counts['matched'] += bool(meeting)
    return counts


def read_folder(a):
    """Alert emails saved as .eml files in data/alert_emails (for mail services other than Gmail)."""
    folder = a.root / 'data' / 'alert_emails'; folder.mkdir(parents=True, exist_ok=True)
    return [p.read_bytes() for p in sorted(folder.rglob('*.eml'))]


def all_mail(conn):
    """Gmail's All Mail folder (its name depends on the account's language), so archived alerts are found too."""
    typ, folders = conn.list()
    for line in folders or []:
        text = line.decode('utf-8', 'replace')
        if '\\All' in text:
            return text.rsplit(' "/" ', 1)[-1].strip()
    return 'INBOX'


def fetch(settings, since=None, log=print):
    """Raw alert emails from the mailbox, newest last."""
    conn = imaplib.IMAP4_SSL(settings.get('host') or 'imap.gmail.com', 993, timeout=60)
    try:
        try: conn.login(settings['address'], password(settings))
        except imaplib.IMAP4.error:
            raise RuntimeError('The mail service refused the sign-in. For Gmail, use an app password (not your normal password), and check the address.') from None
        conn.select(all_mail(conn), readonly=True)
        query = ['FROM', '"moderngov.co.uk"', 'SUBJECT', f'"{SUBJECT}"']
        if since: query += ['SINCE', since.strftime('%d-%b-%Y')]
        typ, data = conn.search(None, *query)
        ids = data[0].split() if data and data[0] else []
        log(f'{len(ids)} alert email(s) found in the mailbox.')
        for i, n in enumerate(ids, 1):
            typ, parts = conn.fetch(n, '(RFC822)')
            yield parts[0][1]
            if i % 25 == 0: log(f'Read {i} of {len(ids)} alert emails…')
    finally:
        try: conn.logout()
        except Exception: pass


def run(archives, settings_path, log, full=False):
    """Read alerts into every archive whose website they link to."""
    from archive import now
    settings = load_settings(settings_path)
    raws = []
    if settings.get('address') and settings.get('secret'):
        since = None
        if settings.get('last_read') and not full:
            since = datetime.fromisoformat(settings['last_read']) - timedelta(days=3)   # overlap: already-seen ones are skipped
        raws += list(fetch(settings, since, log))
    for a in archives:
        raws += read_folder(a)
    if not raws:
        log('No alert emails to read. Enter your mail details under Tools > Set-up > Council email alerts, or save alert emails as .eml files into data/alert_emails.')
        return {}
    totals = {}
    for raw in raws:
        alert = parse(raw)
        if not alert: continue
        save_copy(archives, raw, alert)
        for a in archives:
            c = record(a, alert)
            t = totals.setdefault(a.profile['name'], dict(items=0, decisions=0, reports=0, matched=0))
            for k in t: t[k] += c[k]
    for name, t in totals.items():
        if t['items']:
            log(f"{name}: {t['items']} new alert item(s): {t['decisions']} officer decision(s), {t['reports']} report(s)"
                + (f", {t['matched']} matched to a meeting" if t['reports'] else '') + '.')
    if not any(t['items'] for t in totals.values()): log('No new alert items since the last read.')
    if settings.get('address') and settings.get('secret'): mark_read(settings_path, now())
    return totals


def save_copy(archives, raw, alert):
    """Keep each alert email as evidence, in the archive whose website it mentions."""
    for a in archives:
        if any(belongs(a, it['url']) for it in alert['items']):
            folder = a.work / 'alert_emails'; folder.mkdir(parents=True, exist_ok=True)
            name = hashlib.sha256(alert['message_id'].encode()).hexdigest()[:20] + '.eml'
            if not (folder / name).exists(): (folder / name).write_bytes(raw)


def for_meeting(a, meeting_url):
    initialise(a)
    with a.connect() as db:
        return [dict(r) for r in db.execute('SELECT * FROM alert_items WHERE meeting_url=? ORDER BY published,clock', (meeting_url,))]


def summary(a):
    initialise(a)
    with a.connect() as db:
        r = db.execute("SELECT count(DISTINCT message_id), count(*), (SELECT count(*) FROM decisions WHERE alerted<>''), max(received) FROM alert_items").fetchone()
    return dict(emails=r[0] or 0, items=r[1] or 0, decisions=r[2] or 0, latest=r[3] or '')
