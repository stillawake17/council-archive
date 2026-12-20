"""Local council archive: incremental page-level search, meeting checks and paper downloads."""
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import urljoin, urlparse, parse_qsl, urlencode, urlunparse, unquote
import csv, hashlib, json, os, re, shutil, sqlite3, time
from datetime import datetime, timezone, timedelta, date
from pypdf import PdfReader

# Downloads: seconds between papers, and how a refusing website (HTTP 403/429) is handled.
PAUSE = .5
REFUSAL_WAIT = 60     # wait this long, then try the refused paper once more
REFUSAL_LIMIT = 3     # after this many refusals in a row, leave the rest for a later check
UPCOMING_DAYS = 56    # normal checks look this far ahead: papers are published about a week before a meeting
RETRY_LIMIT = 6       # automatic attempts per paper before it is left for you to retry by hand
FULL_LISTS_FROM = '2026-11-11T00:00:00+00:00'   # release that began reading agenda items' full document lists
ITEM_TITLE = re.compile(r', item \d')            # how ModernGov titles a paper listed under an agenda item
AGENDA_PACK = re.compile(r'/documents/g\d+/', re.I)   # ModernGov's generated agenda packs, routinely swapped after a meeting
POSTPONED = 'Postponed: the council website was refusing downloads. It will be tried again at a later check.'


def bot_check(response):
    """True when a refusal is the website's bot protection asking for a browser check (for example Azure WAF or Cloudflare)."""
    try:text=response.body()[:4000].lower()
    except Exception:return False
    return any(mark in text for mark in (b'azure waf',b'js challenge',b'just a moment',b'cf-chl',b'captcha'))


CLOSED = 'The website closed the connection without replying, which usually means it blocks automated tools'
BOT_CHECK = "the website's bot protection asked for a browser check, which this app does not attempt"
BLOCKED_ADVICE = ('This website appears to block automated tools, so the app cannot read it. Check that the address opens in your '
                  'own browser. If it does, you can still save papers by hand and search them: put each PDF in '
                  'data/raw_documents/<committee>/<meeting date>/ inside the archive folder, then use Tools > Upkeep > Add saved PDFs to search.')


def plain_error(error):
    """A browser or network error in words a reader can act on."""
    text=str(error).splitlines()[0] if str(error) else type(error).__name__
    if any(k in text for k in ('ERR_EMPTY_RESPONSE','ERR_CONNECTION_RESET','ERR_CONNECTION_CLOSED','ERR_HTTP2_PROTOCOL_ERROR','socket hang up')):return CLOSED
    if 'ERR_NAME_NOT_RESOLVED' in text:return 'The website address was not found. Check it for typing mistakes'
    if 'ERR_INTERNET_DISCONNECTED' in text or 'ERR_NETWORK_CHANGED' in text:return 'This computer does not seem to be connected to the internet'
    if 'ERR_CONNECTION_REFUSED' in text or 'ERR_CONNECTION_TIMED_OUT' in text or 'Timeout' in text:return 'The website did not respond: the request timed out'
    return text


def blocked(failures):
    """True when every failure so far is the website turning automated tools away."""
    return bool(failures) and all(CLOSED in f or BOT_CHECK in f or 'HTTP 403' in f for f in failures)


def synced_folder(path):
    """True inside a cloud-synced folder. Sync tools can corrupt a database that is rewritten while they copy it."""
    path = Path(path)
    for key in ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial'):
        home = os.environ.get(key)
        if home and path.is_relative_to(Path(home).resolve()): return True
    return any(mark in part.lower() for part in path.parts for mark in ('onedrive', 'dropbox', 'google drive', 'icloud'))


def local_store():
    """A folder on this computer that is not synced, for live databases."""
    return Path(os.environ.get('COUNCIL_ARCHIVE_LOCAL') or os.environ.get('LOCALAPPDATA') or Path.home()/'.local'/'share')/'CouncilArchive'


def copy_database(source, target):
    """A consistent copy of an SQLite database, safe while it is in use; verified before it replaces the target."""
    tmp = target.with_name(target.name+'.part'); tmp.unlink(missing_ok=True)
    a = sqlite3.connect(source, timeout=30); b = sqlite3.connect(tmp)
    try:
        a.backup(b)
        if b.execute('PRAGMA quick_check').fetchone()[0] != 'ok': raise RuntimeError('The copy failed its integrity check.')
    finally:
        b.close(); a.close()
    tmp.replace(target)


def canonical(url):
    p = urlparse(url)
    query = sorted(parse_qsl(p.query))
    if p.path.lower().endswith('iedecisiondetails.aspx'):
        # A notice has one address however it is written: the register uses ID=3530, alerts and links Id=3530&LLL=0.
        ident = next((v for k, v in query if k.lower() == 'id' and v.isdigit()), None)
        if ident: query = [('ID', ident)]
    return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path, '', urlencode(query), ''))


def is_pdf(path):
    with path.open('rb') as f: return f.read(5)==b'%PDF-'


def clean_filename(text):
    return re.sub(r'\s+', '_', re.sub(r'[^\w\s.-]', '', str(text)).strip())[:180]


def now():
    return datetime.now(timezone.utc).isoformat()


# A paper found on a meeting page, joined to its saved copy (if any) and search record (if indexed).
PAPERS = '''SELECT o.url, o.meeting_url, o.title, o.committee, o.meeting, o.first_seen, o.previous_check,
    dl.url IS NOT NULL AS downloaded,
    (SELECT r.missing_since FROM removals r WHERE r.url=o.url AND r.meeting_url=o.meeting_url AND r.returned='') AS removed,
    COALESCE((SELECT d.id FROM docs d WHERE d.path=dl.path),(SELECT d.id FROM docs d WHERE d.url=o.url LIMIT 1)) AS doc_id
    FROM observations o LEFT JOIN downloads dl ON dl.url=o.url'''


class Archive:
    def __init__(self, root, profile=None):
        self.root = Path(root).expanduser().resolve()
        from readers import PRESETS
        self.profile = dict(profile or PRESETS["bristol"])
        if not self.root.is_dir():
            raise ValueError('The toolkit folder does not exist.')
        self.work = self.root / 'data' / 'archive_web'
        self.work.mkdir(parents=True, exist_ok=True)
        self.dbpath = self.work / 'search.sqlite3'
        self.backup_path = self.work / 'search-backup.sqlite3'
        if synced_folder(self.root): self.relocate()
        self._news_cache = (None, None)
        with self.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, path TEXT UNIQUE, title TEXT,
                committee TEXT, meeting TEXT, url TEXT, stamp TEXT, page_count INTEGER, warning TEXT);
            CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5(doc_id UNINDEXED, page UNINDEXED, title, body);
            CREATE TABLE IF NOT EXISTS meeting_checks(url TEXT PRIMARY KEY, checked TEXT);
            CREATE TABLE IF NOT EXISTS observations(url TEXT, meeting_url TEXT, title TEXT,
                committee TEXT, meeting TEXT, first_seen TEXT, previous_check TEXT,
                PRIMARY KEY(url, meeting_url));
            CREATE TABLE IF NOT EXISTS downloads(url TEXT PRIMARY KEY, path TEXT, title TEXT,
                committee TEXT, meeting TEXT, downloaded TEXT);
            CREATE TABLE IF NOT EXISTS check_runs(id INTEGER PRIMARY KEY, started TEXT, finished TEXT,
                kind TEXT, scope TEXT, auto INTEGER DEFAULT 0, meetings INTEGER DEFAULT 0, added INTEGER DEFAULT 0,
                baseline INTEGER DEFAULT 0, downloaded INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, note TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS removals(url TEXT, meeting_url TEXT, last_listed TEXT, missing_since TEXT,
                returned TEXT DEFAULT '', PRIMARY KEY(url, meeting_url));
            CREATE INDEX IF NOT EXISTS observations_meeting ON observations(meeting_url);
            CREATE INDEX IF NOT EXISTS observations_seen ON observations(first_seen);
            CREATE INDEX IF NOT EXISTS docs_url ON docs(url);
            ''')

        from problems import initialise
        initialise(self)
        import ocr
        ocr.initialise(self)
        import decisions
        decisions.initialise(self)
        import alerts
        alerts.initialise(self)
        decisions.merge_duplicates(self)
        import plans
        plans.initialise(self)
        import contracts
        contracts.initialise(self)
        import people
        people.initialise(self)
        import coverage
        coverage.initialise(self)
        self.repair_names()
        self.reader_changes()

    def reader_changes(self):
        """When the app learned to read agenda items' full document lists, papers that had been hidden turned up
        all at once. They were uncovered, not newly published, so they must not carry an 'appeared between' window.
        self.full_lists is the time from which every check of this archive reads those lists."""
        path=self.work/'reader_changes.json'
        if path.exists():
            self.full_lists=json.loads(path.read_text(encoding='utf-8'))['full_lists'];return
        self.full_lists=now()
        with self.connect() as db:
            rows=[dict(r) for r in db.execute("SELECT * FROM observations WHERE first_seen>=? AND previous_check<>''",(FULL_LISTS_FROM,))
                  if ITEM_TITLE.search(r['title'] or '')]
            if rows:
                # Keep a record of what was changed, then clear the misleading window.
                with (self.work/'reader_changes.jsonl').open('a',encoding='utf-8') as f:
                    for r in rows:f.write(json.dumps(dict(r,change='previous_check cleared: uncovered by reading full item lists, not newly published'))+'\n')
                db.executemany("UPDATE observations SET previous_check='' WHERE url=? AND meeting_url=?",[(r['url'],r['meeting_url']) for r in rows])
        self.write_json('reader_changes.json',dict(full_lists=self.full_lists))

    def relocate(self):
        """Keep the live database on this computer, outside the synced archive folder.
        A daily copy (search-backup.sqlite3) stays in the archive folder so the sync service backs it up."""
        inplace = self.dbpath
        key = hashlib.sha256(str(self.root).lower().encode()).hexdigest()[:10]
        local = local_store()/f"{self.profile['id']}-{key}"/'search.sqlite3'
        moved = False
        try:
            local.parent.mkdir(parents=True, exist_ok=True)
            if not local.exists():
                # First run here: take the database from the archive folder, or restore the backup on a new computer.
                source = inplace if inplace.exists() else self.backup_path if self.backup_path.exists() else None
                if source:
                    if shutil.disk_usage(local.parent).free < source.stat().st_size*1.2:
                        raise RuntimeError('Not enough free disk space.')
                    print(f"{self.profile['name']}: copying the search database to {local.parent} (one-off; may take a minute)…", flush=True)
                    copy_database(source, local)
                    moved = source == inplace
            (local.parent/'archive-folder.txt').write_text(str(self.root), encoding='utf-8')
        except Exception as e:
            print(f"{self.profile['name']}: the search database stays in the archive folder ({e})", flush=True)
            return
        self.dbpath = local
        try:
            if inplace.exists():
                # The copy that was just taken becomes the first backup; any other stray copy is set aside, not deleted.
                inplace.replace(self.backup_path if moved else self.work/'search-superseded.sqlite3')
                if moved: os.utime(self.backup_path)
            for suffix in ('-wal', '-shm'): Path(str(inplace)+suffix).unlink(missing_ok=True)
        except OSError: pass

    def backup(self, max_age_hours=24):
        """Copy the live database into the archive folder if it has changed since the last copy. True if copied."""
        if self.dbpath.parent == self.work: return False
        changed = max((p.stat().st_mtime for p in (self.dbpath, Path(str(self.dbpath)+'-wal')) if p.exists()), default=0)
        have = self.backup_path.stat().st_mtime if self.backup_path.exists() else 0
        if changed <= have or time.time()-have < max_age_hours*3600: return False
        copy_database(self.dbpath, self.backup_path)
        return True

    def storage(self):
        local = self.dbpath.parent != self.work
        saved = self.backup_path.stat().st_mtime if local and self.backup_path.exists() else 0
        return dict(database=str(self.dbpath) if local else '',
                    backup=datetime.fromtimestamp(saved, timezone.utc).isoformat() if saved else '')

    def repair_names(self):
        """Older versions could save long-titled papers without '.pdf', which kept them out of search."""
        with self.connect() as db:
            for r in db.execute("SELECT url,path FROM downloads WHERE lower(path) NOT LIKE '%.pdf'").fetchall():
                old=self.root/r['path'];new=old.with_name(old.name+'.pdf')
                if old.is_file() and not new.exists() and is_pdf(old):old.replace(new)
                if new.is_file():db.execute('UPDATE downloads SET path=? WHERE url=?',(new.relative_to(self.root).as_posix(),r['url']))

    def unindexed(self):
        """Saved papers that are not yet in search."""
        with self.connect() as db:
            paths=[r['path'] for r in db.execute('SELECT path FROM downloads dl WHERE NOT EXISTS(SELECT 1 FROM docs d WHERE d.path=dl.path)')]
        return [p for p in paths if p.lower().endswith('.pdf') and (self.root/p).is_file()]

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.dbpath, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL')
        try:
            with db: yield db
        finally:
            db.close()

    def metadata(self):
        candidates = {}
        md = self.root / 'data' / 'metadata'
        for name in [self.profile['id']+'_document_links.csv', 'download_manifest.csv', 'documents_metadata.csv', 'documents_metadata_normalised.csv']:
            path = md / name
            if not path.exists():
                continue
            with path.open(encoding='utf-8-sig', newline='') as f:
                for r in csv.DictReader(f):
                    title = r.get('document_title') or r.get('title') or ''
                    fn = r.get('filename') or re.split(r'[/\\]', r.get('local_file',''))[-1]
                    if not fn and title:
                        fn = clean_filename(title)
                        if not fn.lower().endswith('.pdf'): fn += '.pdf'
                    if fn:
                        candidates.setdefault(fn, []).append(dict(title=title, committee=r.get('committee',''),
                            meeting=r.get('meeting_date') or r.get('meeting_date_text',''), url=r.get('document_url','')))
        result = {}
        for fn, records in candidates.items():
            urls = {canonical(r['url']) for r in records if r['url']}
            if len(urls) <= 1:
                result[fn] = records[-1]
            else:
                result[fn] = dict(title=fn, committee='', meeting='', url='', ambiguous=True)
        with self.connect() as db:
            for r in db.execute('SELECT * FROM downloads'):
                result[r['path']] = dict(r)
        return result

    def index(self, log, only=None):
        """Add PDFs to search. With `only` (archive-relative paths), index just those files."""
        meta = self.metadata()
        if only is not None:
            files = sorted(self.root/p for p in only if (self.root/p).is_file())
        else:
            files = sorted(p for folder in ['raw_documents','raw_constitutions']
                           for p in (self.root/'data'/folder).rglob('*') if p.is_file() and p.suffix.lower()=='.pdf')
        changed = errors = 0
        seen = set()
        for i,p in enumerate(files, 1):
            if not p.resolve().is_relative_to(self.root): continue
            rel = p.relative_to(self.root).as_posix()
            seen.add(rel)
            m = meta.get(rel, meta.get(p.name, {}))
            if not m.get('committee'): m = {**m, **folder_meta(rel)}
            st = p.stat()
            stamp = f'{st.st_mtime_ns}:{st.st_size}:' + json.dumps(m, sort_keys=True)
            with self.connect() as db:
                old = db.execute('SELECT * FROM docs WHERE path=?', (rel,)).fetchone()
                if old and old['stamp'] == stamp:
                    if i % 20 == 0: log(f'Checked {i:,} of {len(files):,} PDFs; unchanged files skipped.')
                    continue
            warning = 'Metadata ambiguous: several source URLs share this old filename.' if m.get('ambiguous') else ''
            title = m.get('title') or p.stem.replace('_',' ')
            import ocr
            ocr_cache=ocr.cached(self,rel,f'{st.st_mtime_ns}:{st.st_size}')
            texts = []
            log(f'Reading PDF {i:,} of {len(files):,}: {p.name}')
            try:
                reader = PdfReader(str(p))
                for num, page in enumerate(reader.pages,1):
                    if num == 1 or num % 10 == 0:
                        log(f'{p.name}: reading page {num:,} of {len(reader.pages):,}')
                    texts.append((num, (page.extract_text() or '').encode('utf-8', errors='replace').decode('utf-8')))
                texts=[(n,t if t.strip() else ocr_cache.get(n,{}).get('body','')) for n,t in texts]
                empty = sum(not t.strip() for _,t in texts)
                if empty:
                    warning += f' {empty} page(s) have no searchable text; these may be blank, images or scans.'
            except Exception as e:
                errors += 1
                warning += f' Could not read PDF: {e}'
            with self.connect() as db:
                if old:
                    ident = old['id']
                    db.execute('DELETE FROM pages WHERE doc_id=?',(ident,))
                    db.execute('DELETE FROM docs WHERE id=?',(ident,))
                else: ident = None
                cur = db.execute('INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?)',
                    (ident,rel,title,m.get('committee',''),m.get('meeting',''),m.get('url',''),stamp,len(texts),warning.strip()))
                ident = cur.lastrowid
                db.executemany('INSERT INTO pages VALUES(?,?,?,?)',
                    [(ident,n,title,t) for n,t in texts] or [(ident,1,title,'')])
            changed += 1
            if i % 20 == 0: log(f'Indexed {i:,} of {len(files):,} PDFs…')
        if only is None:
            with self.connect() as db:
                for row in db.execute('SELECT id,path FROM docs').fetchall():
                    if row['path'] not in seen:
                        db.execute('DELETE FROM pages WHERE doc_id=?',(row['id'],))
                        db.execute('DELETE FROM docs WHERE id=?',(row['id'],))
        log(f'Search updated: {len(seen):,} PDFs checked, {changed:,} added or refreshed, {errors} unreadable.')

    def stats(self):
        with self.connect() as db:
            return dict(documents=db.execute('SELECT count(*) FROM docs').fetchone()[0],
                        warnings=db.execute("SELECT count(*) FROM docs WHERE warning<>''").fetchone()[0],
                        committees=[r[0] for r in db.execute("SELECT DISTINCT committee FROM docs WHERE committee<>'' ORDER BY committee")])

    def search(self, query='', committees=(), offset=0, issues=False, date_from='', date_to='', sort='relevance', limit=30, body=False):
        from planning import meeting_date
        for value in (date_from,date_to):
            if value:date.fromisoformat(value)
        if date_from and date_to and date_from>date_to:raise ValueError('The end date must follow the start date.')
        if isinstance(committees,str):committees=[committees] if committees else []
        committees=[c for c in committees if c]
        args=[]; where=[]
        if date_from or date_to:where.append("meeting_date(d.meeting)<>''")
        if date_from:where.append('meeting_date(d.meeting)>=?');args.append(date_from)
        if date_to:where.append('meeting_date(d.meeting)<=?');args.append(date_to)
        if committees: where.append('d.committee IN ('+','.join('?'*len(committees))+')'); args.extend(committees)
        if issues: where.append("d.warning<>''")
        if query.strip():
            # Quoted phrases and plain words; no raw SQL or FTS expressions.
            tokens=re.findall(r'"([^"]+)"|(\S+)', query[:1000])
            match=' AND '.join('"'+(a or b).replace('"','""')+'"' for a,b in tokens)
            where.insert(0,'pages MATCH ?'); args.insert(0,match)
            source='pages JOIN docs d ON d.id=pages.doc_id'
            fields="d.*, pages.page, snippet(pages,3,'','', ' … ',40) AS extract"+(', pages.body AS body' if body else '')
            order='bm25(pages)'
        else:
            source='docs d'; fields="d.*, 1 AS page, '' AS extract"; order='d.title COLLATE NOCASE'
        if sort=='newest':order="meeting_date(d.meeting) DESC, "+order
        elif sort=='oldest':order="meeting_date(d.meeting)='', meeting_date(d.meeting) ASC, "+order
        clause=(' WHERE '+' AND '.join(where)) if where else ''
        with self.connect() as db:
            db.create_function('meeting_date',1,meeting_date,deterministic=True)
            total=db.execute('SELECT count(*) FROM '+source+clause,args).fetchone()[0]
            rows=db.execute(f'SELECT {fields} FROM {source}{clause} ORDER BY {order} LIMIT ? OFFSET ?',args+[limit,offset]).fetchall()
        results=[dict(r) for r in rows]
        import ocr
        for r in results:
            fp=(r['stamp'] or '').split(':',2);fp=':'.join(fp[:2])
            record=ocr.cached(self,r['path'],fp).get(int(r['page']))
            r['ocr']=bool(record and record['status']=='done')
        return dict(total=total, results=results)

    # ---- Meetings, committees and papers known to the archive ----

    def catalog(self):
        path=self.work/'meeting_catalog.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None

    def write_json(self,name,data):
        path=self.work/name
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8');tmp.replace(path)

    def meeting_rows(self):
        """Meetings from the latest meeting list plus any meeting page checked before."""
        from planning import meeting_date
        rows={r['url']:dict(r) for r in (self.catalog() or {}).get('meetings',[])}
        with self.connect() as db:
            for r in db.execute('SELECT meeting_url,committee,meeting FROM observations GROUP BY meeting_url'):
                rows.setdefault(r['meeting_url'],dict(url=r['meeting_url'],committee=r['committee'],label=r['meeting'],date=meeting_date(r['meeting'])))
        return rows

    def meeting_stats(self):
        with self.connect() as db:
            checks={r['url']:r['checked'] for r in db.execute('SELECT url,checked FROM meeting_checks')}
            counts={r['meeting_url']:dict(r) for r in db.execute('''SELECT o.meeting_url, count(*) AS papers,
                sum(dl.url IS NOT NULL OR EXISTS(SELECT 1 FROM docs d WHERE d.url=o.url)) AS saved,
                max(o.first_seen) AS latest_seen
                FROM observations o LEFT JOIN downloads dl ON dl.url=o.url GROUP BY o.meeting_url''')}
        return checks,counts

    def committees(self):
        today=date.today().isoformat()
        checks,counts=self.meeting_stats()
        result={}
        for r in self.meeting_rows().values():
            name=r['committee'] or ''
            c=result.setdefault(name,dict(name=name,meetings=0,upcoming=0,latest='',papers=0,saved=0,last_checked=''))
            c['meetings']+=1
            if r['date'] and r['date']>=today:c['upcoming']+=1
            if r['date'] and r['date']<=today and r['date']>c['latest']:c['latest']=r['date']
            n=counts.get(r['url'],{})
            c['papers']+=n.get('papers',0);c['saved']+=n.get('saved',0) or 0
            c['last_checked']=max(c['last_checked'],checks.get(r['url'],''))
        return sorted(result.values(),key=lambda c:(not c['name'],c['name'].lower()))

    def meetings(self, committees=(), date_from='', date_to=''):
        checks,counts=self.meeting_stats()
        rows,unknown=self.select_meetings(committees,date_from,date_to)
        for r in rows:
            n=counts.get(r['url'],{})
            r.update(papers=n.get('papers',0),saved=n.get('saved',0) or 0,latest_seen=n.get('latest_seen',''),last_checked=checks.get(r['url'],''))
        return dict(meetings=rows,unknown_dates=unknown)

    def select_meetings(self, committees=(), date_from='', date_to='', urls=()):
        """Meetings matching committee and date choices, newest first. Undated meetings are excluded by date filters."""
        rows=self.meeting_rows()
        if urls:
            return [dict(rows.get(u) or dict(url=u,committee='',label='',date='')) for u in dict.fromkeys(urls)],0
        committees=set(c for c in committees if c is not None)
        chosen=[];unknown=0
        for r in rows.values():
            if committees and (r['committee'] or '') not in committees:continue
            if date_from or date_to:
                if not r['date']:unknown+=1;continue
                if date_from and r['date']<date_from:continue
                if date_to and r['date']>date_to:continue
            chosen.append(dict(r))
        chosen.sort(key=lambda r:(r['date'] or '',r['committee'] or ''),reverse=True)
        return chosen,unknown

    def papers(self, meeting_urls=(), urls=()):
        where=[];args=[]
        if meeting_urls:where.append('o.meeting_url IN ('+','.join('?'*len(meeting_urls))+')');args+=list(meeting_urls)
        if urls:where.append('o.url IN ('+','.join('?'*len(urls))+')');args+=list(urls)
        with self.connect() as db:
            rows=[dict(r) for r in db.execute(PAPERS+(' WHERE '+' AND '.join(where) if where else '')+' ORDER BY o.rowid',args)]
        return rows

    def lookup(self, urls):
        with self.connect() as db:
            return {u:(db.execute('SELECT d.id FROM downloads dl JOIN docs d ON d.path=dl.path WHERE dl.url=?',(u,)).fetchone()
                       or db.execute('SELECT id FROM docs WHERE url=?',(u,)).fetchone() or [None])[0] for u in urls}

    def runs(self, limit=20):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM check_runs ORDER BY id DESC LIMIT ?',(limit,))]

    def latest_attempt(self):
        """The most recent check, including one that could not read any meeting page."""
        with self.connect() as db:
            r=db.execute("SELECT * FROM check_runs WHERE kind='check' AND finished IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
        return dict(r) if r else None

    def latest_check(self):
        with self.connect() as db:
            r=db.execute("SELECT * FROM check_runs WHERE kind IN ('check','fetch') AND meetings>0 ORDER BY id DESC LIMIT 1").fetchone()
        return dict(r) if r else None

    def watch_matches(self, doc_ids, terms):
        """Which of these saved papers mention each watch-word, and the first page where they do."""
        hits={};ids=list(dict.fromkeys(doc_ids))
        with self.connect() as db:
            for term in terms:
                match='"'+term.replace('"','""')+'"'
                try:
                    for i in range(0,len(ids),900):
                        part=ids[i:i+900]
                        for r in db.execute('SELECT doc_id,min(CAST(page AS INTEGER)) AS page FROM pages WHERE pages MATCH ? AND doc_id IN ('
                                +','.join('?'*len(part))+') GROUP BY doc_id',[match]+part).fetchall():
                            hits.setdefault(r['doc_id'],[]).append(dict(term=term,page=r['page']))
                except sqlite3.OperationalError:continue   # nothing searchable in this term, such as punctuation only
        return hits

    def news(self, window='latest', committees=(), unsaved=False, baseline=False, watch=(), watched=False):
        """Papers first seen recently. Links present at the first check of an older meeting are baseline, not news.
        watch: words or phrases to flag, searched inside saved papers and in every paper's title."""
        from planning import meeting_date
        run=self.latest_check()
        if window=='latest':
            if not run:return dict(papers=[],hidden=0,since='',until='',run=None)
            since,until=run['started'],run['finished'] or now()
        else:
            days={'7d':7,'30d':30,'90d':90}.get(window)
            if not days:raise ValueError('Choose a time window.')
            since,until=(datetime.now(timezone.utc)-timedelta(days=days)).isoformat(),now()
        where=['o.first_seen>=?','o.first_seen<=?'];args=[since,until]
        committees=[c for c in committees if c]
        if committees:where.append('o.committee IN ('+','.join('?'*len(committees))+')');args+=committees
        with self.connect() as db:
            rows=[dict(r) for r in db.execute(PAPERS+' WHERE '+' AND '.join(where)+' ORDER BY o.first_seen DESC LIMIT 20000',args)]
        papers=[];hidden=0
        for r in rows:
            r['saved']=bool(r['downloaded'] or r['doc_id'])
            if unsaved and r['saved']:continue
            r['is_new']=is_news(r,meeting_date)
            if not r['is_new'] and not baseline:hidden+=1;continue
            papers.append(r)
        mentions=0
        if watch:
            hits=self.watch_matches([r['doc_id'] for r in papers if r['doc_id']],watch)
            for r in papers:
                found=list(hits.get(r['doc_id'],[]));title=(r['title'] or '').lower()
                found+=[dict(term=t,page=0) for t in watch if t.lower() in title and all(h['term']!=t for h in found)]
                r['watch']=found
            mentions=sum(bool(r['watch']) for r in papers)
            if watched:papers=[r for r in papers if r['watch']]
        return dict(papers=papers[:2000],total=len(papers),hidden=hidden,since=since,until=until,run=run,mentions=mentions)

    def news_count(self):
        """New papers from the latest check that are not yet in the archive (cached per check)."""
        run=self.latest_check()
        key=run and (run['id'],run['finished'])
        if key and self._news_cache[0]==key:return self._news_cache[1]
        count=len(self.news('latest',unsaved=True)['papers']) if run else 0
        if key and run['finished']:self._news_cache=(key,count)
        return count

    def observations(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM observations ORDER BY first_seen DESC LIMIT 500')]

    def last_listed(self, meeting_url, urls):
        """From the saved check history: the last check at which each of these links was on the meeting page."""
        last={};path=self.work/'page_checks.jsonl';needle=json.dumps(meeting_url)[1:-1]
        if not path.exists():return last
        with path.open(encoding='utf-8') as f:
            for line in f:
                if needle not in line:continue
                try:r=json.loads(line)
                except ValueError:continue
                if r.get('meeting_url')!=meeting_url:continue
                present={u for u,_ in r.get('document_links',[])}
                for u in urls:
                    if u in present:last[u]=max(last.get(u,''),r['checked'])
        return last

    def removals(self):
        """Papers that were on a meeting page and later were not, newest first."""
        with self.connect() as db:
            rows=[dict(r) for r in db.execute("""SELECT r.url,r.meeting_url,r.last_listed,r.missing_since,r.returned,
                o.title,o.committee,o.meeting,o.first_seen,dl.url IS NOT NULL AS downloaded,
                COALESCE((SELECT d.id FROM docs d WHERE d.path=dl.path),(SELECT d.id FROM docs d WHERE d.url=r.url LIMIT 1)) AS doc_id
                FROM removals r JOIN observations o ON o.url=r.url AND o.meeting_url=r.meeting_url
                LEFT JOIN downloads dl ON dl.url=r.url ORDER BY r.missing_since DESC LIMIT 2000""")]
        for r in rows:
            r['routine']=bool(AGENDA_PACK.search(r['url']));r['removed']='' if r['returned'] else r['missing_since']
        return rows

    def record_observation(self, meeting_url, committee, meeting, found, html, checked, item_pages=(), complete=True):
        """Archive the page, then record links. Returns (links first seen now, whether this was the first check).
        item_pages: links found only on agenda items' own pages. If the previous check predates reading those
        pages, such a link may have been there all along, so no 'appeared between' window is recorded for it.
        complete: every page for this meeting was read, so a known link that is absent has really gone from the
        page. self.removed then holds how many links were newly found missing."""
        folder=self.work/'page_snapshots'/hashlib.sha256(meeting_url.encode()).hexdigest()[:20]
        folder.mkdir(parents=True,exist_ok=True)
        snapshot=folder/(checked.replace(':','-')+'.html')
        snapshot.write_text(html,encoding='utf-8')
        added=0
        with self.connect() as db:
            old=db.execute('SELECT checked FROM meeting_checks WHERE url=?',(meeting_url,)).fetchone()
            before=old['checked'] if old else ''
            for url,title in found:
                cur=db.execute('INSERT OR IGNORE INTO observations VALUES(?,?,?,?,?,?,?)',
                    (url,meeting_url,title,committee,meeting,checked,'' if url in item_pages and before<self.full_lists else before))
                added+=cur.rowcount
            self.removed=0
            if old and complete:
                present={u for u,_ in found}
                missing={r['url'] for r in db.execute("SELECT url FROM removals WHERE meeting_url=? AND returned=''",(meeting_url,))}
                gone=[r for r in db.execute('SELECT url,first_seen FROM observations WHERE meeting_url=?',(meeting_url,)).fetchall()
                      if r['url'] not in present and r['url'] not in missing]
                if gone:
                    listed=self.last_listed(meeting_url,[r['url'] for r in gone])
                    db.executemany('INSERT OR REPLACE INTO removals VALUES(?,?,?,?,?)',
                        [(r['url'],meeting_url,listed.get(r['url'],r['first_seen']),checked,'') for r in gone])
                    self.removed=len(gone)
                for u in missing&present:
                    db.execute('UPDATE removals SET returned=? WHERE url=? AND meeting_url=?',(checked,u,meeting_url))
            db.execute('INSERT OR REPLACE INTO meeting_checks VALUES(?,?)',(meeting_url,checked))
        with (self.work/'page_checks.jsonl').open('a',encoding='utf-8') as f:
            f.write(json.dumps(dict(meeting_url=meeting_url,checked=checked,
                snapshot=str(snapshot.relative_to(self.root)),sha256=hashlib.sha256(html.encode()).hexdigest(),
                document_links=found))+'\n')
        return added,not old

    # ---- Website work: one browser session per job ----

    @contextmanager
    def browser(self, timeout=60000, delay=.25):
        from playwright.sync_api import sync_playwright
        from readers import Reader, parse_links
        from problems import resolve
        reader=Reader(self.profile['system'])
        home=self.profile['meetings_url'];host=urlparse(home).hostname
        def allowed(url):
            p=urlparse(url)
            return p.scheme in ('https','http') and p.hostname==host
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True)
            try:
                page=browser.new_page()
                def go(url):
                    try:return page.goto(url,wait_until='domcontentloaded',timeout=timeout)
                    except Exception as e:raise RuntimeError(plain_error(e)) from None
                def links(url):
                    if not allowed(url): raise ValueError('Council link points outside configured committee site.')
                    response=go(url)
                    if response and response.status in (403,429):
                        # Sites can briefly refuse a burst of requests: pause, then try once more.
                        time.sleep(30); response=go(url)
                    html=page.content()
                    if response and response.status>=400:
                        challenge=any(mark in html.lower() for mark in ('azure waf','js challenge','just a moment','cf-chl'))
                        raise RuntimeError(f'HTTP {response.status}'+(': '+BOT_CHECK if challenge else ''))
                    time.sleep(delay)
                    if not reader.meeting(page.url):resolve(self,url)
                    return [(canonical(u),t) for u,t in parse_links(html,page.url)+reader.extra_links(html,page.url) if allowed(u)]
                yield page,links,allowed
            finally:
                browser.close()

    def site_check(self, log):
        from readers import Reader
        with self.browser(timeout=30000) as (page,links,allowed):
            return Reader(self.profile['system']).check(self.profile['meetings_url'],links,log)

    def refresh_meetings(self, log, links, failures, committees=(), full=False):
        """Update the meeting list. Quick mode reads each committee's current listing page only."""
        from readers import Reader
        from planning import meeting_date
        reader=Reader(self.profile['system'])
        catalog=self.catalog() or dict(meetings=[],issues=[])
        known={r['committee'] for r in catalog['meetings']}
        chosen=set(committees)
        skip=(lambda name:name in known and name not in chosen) if chosen else None
        log('Refreshing the meeting list'+(' (all years; this can take a while)' if full else ' from current committee pages')+'…')
        try:
            found=reader.discover(self.profile['meetings_url'],links,log,failures,skip=skip,pagination=full)
        except RuntimeError as e:
            failures.append(BLOCKED_ADVICE if blocked(failures) else str(e));found={}
        if full:
            with self.connect() as db:
                for row in db.execute('SELECT meeting_url,committee,meeting FROM observations'):
                    found.setdefault(row['meeting_url'],(row['committee'],row['meeting']))
            old=self.root/'data'/'metadata'/(self.profile['id']+'_meetings.csv')
            if old.exists():
                with old.open(encoding='utf-8-sig',newline='') as f:
                    for r in csv.DictReader(f):
                        u=canonical(r.get('meeting_documents_url',''))
                        if u:found.setdefault(u,(r.get('committee',''),r.get('meeting_date_text','')))
        rows={r['url']:r for r in catalog['meetings']}
        added=0
        for u,(c,d) in found.items():
            if u not in rows:added+=1
            if u not in rows or c:rows[u]=dict(url=u,committee=c or rows.get(u,{}).get('committee',''),label=d,date=meeting_date(d))
        catalog=dict(created=now(),meetings=list(rows.values()),issues=list(failures) if full else catalog.get('issues',[]),
            coverage='Only discovered meeting pages are included. Unlinked years, separate decision registers and inaccessible pages may be missing.')
        self.write_json('meeting_catalog.json',catalog)
        log(f'Meeting list updated: {len(rows):,} meetings known, {added} newly listed.')
        return added

    def rescan(self, log, progress=None, should_stop=None):
        from problems import IssueList
        failures=IssueList(self)
        # Reads every year of every committee, so go gently on the council's site.
        with self.browser(delay=1.0) as (page,links,allowed):
            self.refresh_meetings(log,links,failures,full=True)
        for issue in failures:log('Coverage issue: '+issue)

    def collect(self, log, progress=None, should_stop=None, committees=(), date_from='', date_to='',
                meetings=(), urls=(), download=True, refresh=True, recheck=False, auto=False, scope=''):
        """Check meeting pages for papers and optionally download any not yet in the archive.

        urls: download these known papers without reading meeting pages.
        meetings: read these meeting pages. Otherwise choose meetings by committee and date."""
        from readers import Reader
        from problems import IssueList, resolve
        progress=progress or (lambda info:None);should_stop=should_stop or (lambda:False)
        reader=Reader(self.profile['system'])
        failures=IssueList(self)
        kind='fetch' if urls else 'check'
        summary=dict(meetings=0,added=0,baseline=0,downloaded=0,failed=0,postponed=0,removed=0,note='')
        with self.connect() as db:
            run=db.execute('INSERT INTO check_runs(started,kind,scope,auto) VALUES(?,?,?,?)',(now(),kind,scope,int(auto))).lastrowid
        stopped=turned_away=False
        try:
            with self.browser() as (page,links,allowed):
                docs={}
                if urls:
                    for p in self.papers(urls=[u for u in urls if allowed(u)]):
                        docs.setdefault(p['url'],dict(title=p['title'],committee=p['committee'],meeting=p['meeting'],meeting_url=p['meeting_url']))
                    missing=len(set(urls)-set(docs))
                    if missing:failures.append(f'{missing} selected link(s) were not recognised. Check their meetings first.')
                else:
                    if refresh and not meetings:self.refresh_meetings(log,links,failures,committees)
                    chosen,unknown=self.select_meetings(committees,date_from,date_to,meetings)
                    chosen=[m for m in chosen if allowed(m['url']) and reader.meeting(m['url'])]
                    if unknown:log(f'{unknown} meeting(s) have unreadable dates and were left out of the date range.')
                    if not chosen:raise ValueError('No meetings match these choices. Widen the dates or choose other committees.')
                    log(f'Checking {len(chosen)} meeting page(s) for papers…')
                    refused_pages=0
                    for i,m in enumerate(chosen,1):
                        if should_stop():stopped=True;break
                        if refused_pages>=REFUSAL_LIMIT and not summary['meetings']:
                            # Every page so far was refused: waiting on the rest would take hours and prove nothing.
                            summary['note']=f'The council website refused the first {refused_pages} meeting pages, so the check stopped. Try again later.'
                            log(summary['note']+' If the website opens normally in your own browser, it may be blocking automated tools.')
                            turned_away=True;break
                        progress(dict(phase='Checking meeting pages',total=len(chosen),completed=i-1,current=f"{m['committee']} · {m['label']}"))
                        failures.context=dict(committee=m['committee'],meeting=m['label'],meeting_url=m['url'])
                        try:
                            listed=links(m['url'])
                            found=[(u,t) for u,t in listed if reader.document(u)]
                            html=page.content()
                            if not reader.recognised(page.url,html):
                                raise RuntimeError('Meeting page was not recognised; no publication observation recorded.')
                            # Papers beyond the first few for an agenda item are only on the item's own page.
                            item_pages=set();complete=True
                            for u,t in dict.fromkeys(x for x in listed if reader.more_documents(*x)):
                                try:
                                    known={x for x,_ in found}
                                    more=[(x,tt) for x,tt in links(u) if reader.document(x) and x not in known]
                                    found+=more;item_pages.update(x for x,_ in more)
                                except Exception as e:
                                    complete=False;failures.append(f'{u}: {e}')
                            resolve(self,m['url'])
                            import coverage
                            off=coverage.cancelled(html)
                            if off:
                                coverage.mark(self,m['url'],off,'page')
                                log(f"The meeting page says this meeting was {off}: {m['committee']} · {m['label']}")
                            added,first=self.record_observation(m['url'],m['committee'],m['label'],found,html,now(),item_pages,complete)
                            if self.removed:
                                summary['removed']+=self.removed
                                log(f"{self.removed} paper(s) no longer on the meeting page: {m['committee']} · {m['label']}")
                            summary['meetings']+=1
                            if first:summary['baseline']+=added
                            else:
                                summary['added']+=added
                                if added:log(f"{added} new paper(s) since the previous check: {m['committee']} · {m['label']}")
                            for u,t in found:
                                docs.setdefault(u,dict(title=t or 'Council paper',committee=m['committee'],meeting=m['label'],meeting_url=m['url']))
                        except Exception as e:
                            failures.append(f"{m['url']}: {e}")
                            refused_pages=refused_pages+1 if blocked([str(e)]) else 0
                    progress(dict(phase='Checking meeting pages',total=len(chosen),completed=summary['meetings']))
                paths=[];refused=False
                if download and docs and not stopped:
                    saved=self.lookup_saved(docs)
                    todo={u:m for u,m in docs.items() if recheck or u not in saved}
                    if todo:
                        log(f'Downloading {len(todo)} paper(s) not yet in your archive…')
                        counts,paths,stopped=self.download(page,todo,recheck,log,failures,progress,should_stop)
                        summary['downloaded']=counts['new']+counts['changed'];summary['failed']=counts['failed']
                        summary['postponed']=counts['postponed'];refused=counts['refused']
                    else:log('Every paper found is already in your archive.')
                if download and not urls and not stopped and not turned_away:
                    # Papers refused or timed out at earlier checks get another go, without being asked.
                    again={} if refused else self.retry_queue(skip=docs)
                    if again:
                        log(f'Trying again: {len(again)} paper(s) that could not be downloaded at earlier checks…')
                        counts,more,stopped=self.download(page,again,False,log,failures,progress,should_stop)
                        summary['downloaded']+=counts['new']+counts['changed'];summary['failed']+=counts['failed']
                        summary['postponed']+=counts['postponed'];refused=counts['refused'];paths+=more
                    if refused or again:self.retry_pause(refused)
                if paths:
                    progress({});self.index(log,only=paths)
                pending=[] if stopped else self.unindexed()
                if pending:
                    log(f'Adding {len(pending)} saved paper(s) that were missing from search…')
                    progress({});self.index(log,only=pending)
        except Exception as e:
            summary['note']=str(e);raise
        finally:
            if stopped:summary['note']='Stopped early; completed work saved.'
            with self.connect() as db:
                db.execute('UPDATE check_runs SET finished=?,meetings=?,added=?,baseline=?,downloaded=?,failed=?,note=? WHERE id=?',
                    (now(),summary['meetings'],summary['added'],summary['baseline'],summary['downloaded'],len(failures),summary['note'],run))
        for failure in failures:log('Needs attention: '+failure)
        parts=[]
        if summary['meetings']:parts.append(f"checked {summary['meetings']} meeting page(s)")
        if kind=='check':parts.append(f"{summary['added']} new paper(s) since previous checks"+(f", {summary['baseline']} seen for the first time on newly checked meetings" if summary['baseline'] else ''))
        if summary['removed']:parts.append(f"{summary['removed']} paper(s) no longer on their meeting page (see Papers › Late and removed)")
        parts.append(f"{summary['downloaded']} downloaded")
        if summary['postponed']:parts.append(f"{summary['postponed']} postponed because the website was refusing downloads (they will be tried again at a later check)")
        if failures:parts.append(f'{len(failures)} problem(s) – see Tools › Problems')
        log(('Stopped: ' if stopped else 'Finished: ')+'; '.join(parts)+'.')
        return summary

    # ---- Papers downloaded by hand ----

    @property
    def inbox(self):
        """Where to save PDFs downloaded in your own browser, before filing them under a meeting."""
        folder=self.root/'data'/'inbox';folder.mkdir(parents=True,exist_ok=True)
        return folder

    def inbox_files(self):
        return [dict(name=p.name,size=p.stat().st_size) for p in sorted(self.inbox.iterdir(),key=lambda p:p.name.lower())
                if p.is_file() and p.suffix.lower() in ('.pdf','.html','.htm')]

    def file_inbox(self, names, committee, meeting_url='', meeting='', held=''):
        """Move chosen inbox PDFs to raw_documents/<committee>/<meeting date>/. A file whose name matches a paper
        the app has seen on that meeting page is linked to it, so the meeting shows it as saved."""
        from problems import resolve
        committee=' '.join(str(committee).split())
        safe=re.sub(r'[<>:"/\\|?*\x00-\x1f]','',committee).strip(' .')[:80]
        if not safe:raise ValueError('Choose a committee.')
        if held:date.fromisoformat(held)
        folder=self.root/'data'/'raw_documents'/safe/(held or 'date unknown');folder.mkdir(parents=True,exist_ok=True)
        known={}
        if meeting_url:
            for p in self.papers(meeting_urls=[meeting_url]):
                known.setdefault(unquote(urlparse(p['url']).path.rsplit('/',1)[-1]).lower(),p)
        moved=[];matched=0;skipped=[];pages=0;off=''
        for name in dict.fromkeys(names):
            source=self.inbox/Path(name).name
            if source.parent==self.inbox and source.is_file() and source.suffix.lower() in ('.html','.htm'):
                # A meeting page saved from the browser: kept with the papers as a record, and read for a cancellation.
                import coverage
                html=source.read_text(encoding='utf-8',errors='replace');off=off or coverage.cancelled(html)
                target=folder/source.name;n=1
                while target.exists():target=folder/f'{source.stem} ({n}){source.suffix}';n+=1
                source.replace(target);pages+=1
                if off and meeting_url:coverage.mark(self,meeting_url,off,'page')
                continue
            if source.parent!=self.inbox or not source.is_file() or source.suffix.lower()!='.pdf' or not is_pdf(source):
                skipped.append(name);continue
            target=folder/source.name;n=1
            while target.exists():target=folder/f'{source.stem} ({n}){source.suffix}';n+=1
            source.replace(target);rel=target.relative_to(self.root).as_posix();moved.append(rel)
            paper=known.get(source.name.lower())
            with self.connect() as db:
                if paper and not db.execute('SELECT 1 FROM downloads WHERE url=?',(paper['url'],)).fetchone():
                    db.execute('INSERT INTO downloads VALUES(?,?,?,?,?,?)',(paper['url'],rel,paper['title'],paper['committee'],paper['meeting'],now()))
                    matched+=1;linked=paper['url']
                else:linked=''
            if linked:resolve(self,linked)
        return dict(moved=moved,matched=matched,skipped=skipped,folder=str(folder),pages=pages,cancelled=off)

    def lookup_saved(self, docs):
        saved=set()
        with self.connect() as db:
            for u in docs:
                row=db.execute('SELECT path FROM downloads WHERE url=?',(u,)).fetchone()
                if row and (self.root/row['path']).is_file():saved.add(u)
        return saved

    def retry_queue(self, skip=()):
        """Papers not yet saved whose earlier download failed for a reason that may pass: refused, timed out, postponed."""
        from problems import items, resolve, RETRYABLE
        state=self.work/'retry_state.json'
        if state.exists() and json.loads(state.read_text(encoding='utf-8')).get('next','')>now():return {}
        rows=[r for r in items(self) if r['kind']!='Meeting page' and r['category'] in RETRYABLE
              and r.get('attempts',0)<RETRY_LIMIT and r['url'] not in skip]
        rows.sort(key=lambda r:r.get('attempts',0))
        if not rows:return {}
        docs={}
        for p in self.papers(urls=[r['url'] for r in rows[:300]]):
            docs.setdefault(p['url'],dict(title=p['title'] or 'Council paper',committee=p['committee'],meeting=p['meeting'],meeting_url=p['meeting_url']))
        for u in self.lookup_saved(docs):
            resolve(self,u);del docs[u]
        return docs

    def retry_pause(self, refused):
        """If the website is still refusing, leave the retry list alone for a while: 6 hours, then 12, 24, 48."""
        state=self.work/'retry_state.json'
        if not refused:
            state.unlink(missing_ok=True);return
        hours=min(48,2*(json.loads(state.read_text(encoding='utf-8')).get('hours',3) if state.exists() else 3))
        self.write_json('retry_state.json',dict(hours=hours,next=(datetime.now(timezone.utc)+timedelta(hours=hours)).isoformat()))

    def download(self, page, discovered, recheck, log, failures, progress, should_stop):
        from problems import resolve, add_message
        counts=dict(new=0,existing=0,changed=0,failed=0,postponed=0)
        paths=[];stopped=False;pause=PAUSE;refusals=0
        out=self.root/'data'/'raw_documents'/'web_downloads'; out.mkdir(parents=True,exist_ok=True)
        # Only trust old filename associations when a title maps to one distinct URL.
        legacy={}
        old=self.root/'data'/'metadata'/(self.profile['id']+'_document_links.csv')
        if old.exists():
            with old.open(encoding='utf-8-sig',newline='') as f:
                for r in csv.DictReader(f):
                    fn=clean_filename(r.get('document_title',''))
                    if not fn.lower().endswith('.pdf'): fn+='.pdf'
                    legacy.setdefault(fn,set()).add(canonical(r.get('document_url','')))
        for u,m in discovered.items():
            fn=clean_filename(m['title'])
            if not fn.lower().endswith('.pdf'): fn+='.pdf'
            legacy.setdefault(fn,set()).add(u)
        for i,(url,m) in enumerate(discovered.items(),1):
            if should_stop():stopped=True;break
            progress(dict(phase='Downloading papers',total=len(discovered),completed=i-1,current=m['title']))
            failures.context=m
            try:
                with self.connect() as db: known=db.execute('SELECT path FROM downloads WHERE url=?',(url,)).fetchone()
                if known and (self.root/known['path']).is_file() and not recheck: counts['existing']+=1; continue
                fn=clean_filename(m['title'])
                if not fn.lower().endswith('.pdf'): fn+='.pdf'
                oldfile=self.root/'data'/'raw_documents'/fn
                if not recheck and legacy.get(fn)=={url} and oldfile.exists() and is_pdf(oldfile):
                    target=oldfile; counts['existing']+=1
                elif refusals>=REFUSAL_LIMIT:
                    # The website keeps refusing: stop asking, and leave the rest for a later check.
                    counts['postponed']+=1;add_message(self,url+': '+POSTPONED,m,count=False)
                    continue
                else:
                    # Keep the full path within Windows' 260-character limit.
                    room=max(20,min(100,240-len(str(out))-26))
                    target=out/(hashlib.sha256(url.encode()).hexdigest()[:20]+'_'+fn[:-4][:room]+'.pdf')
                    response=page.request.get(url,timeout=60000)
                    challenged=response.status in (403,429) and bot_check(response)
                    if challenged:
                        # Waiting cannot help here, and the app does not attempt the website's browser check.
                        refusals+=1
                    elif response.status in (403,429):
                        # Usually a sign of too many requests: slow down, wait, and try this paper once more.
                        log(f'The council website refused a download. Waiting {REFUSAL_WAIT} seconds before trying again…')
                        pause=min(pause*2,4)
                        for _ in range(REFUSAL_WAIT):
                            if should_stop():break
                            time.sleep(1)
                        response=page.request.get(url,timeout=60000)
                        refusals=refusals+1 if response.status in (403,429) else 0
                    elif response.ok:refusals=0
                    if response.status in (403,429) and refusals==REFUSAL_LIMIT:
                        log('The council website is still refusing downloads. The remaining papers will be tried again at a later check.')
                    if challenged: raise RuntimeError(f'HTTP {response.status}: {BOT_CHECK}')
                    if not response.ok: raise RuntimeError(f'HTTP {response.status}')
                    body=response.body()
                    if not body: raise RuntimeError('Empty response from council document link')
                    if not body.startswith(b'%PDF-'): raise RuntimeError('Response was not a PDF')
                    if known and (self.root/known['path']).is_file():
                        target=self.root/known['path']
                    oldhash=hashlib.sha256(target.read_bytes()).hexdigest() if target.exists() else ''
                    newhash=hashlib.sha256(body).hexdigest()
                    if oldhash==newhash:
                        counts['existing']+=1
                    else:
                        if oldhash:
                            versions=self.work/'versions'; versions.mkdir(exist_ok=True)
                            saved=versions/(oldhash+'.pdf')
                            if not saved.exists(): saved.write_bytes(target.read_bytes())
                            with (self.work/'replacements.jsonl').open('a',encoding='utf-8') as f:
                                f.write(json.dumps(dict(url=url,detected=now(),
                                    old_sha256=oldhash,new_sha256=newhash,old_copy=str(saved.relative_to(self.root))))+'\n')
                        temp=target.with_suffix('.part'); temp.write_bytes(body); temp.replace(target)
                        if oldhash:
                            counts['changed']+=1
                            log('Replaced PDF detected; old copy preserved: '+m['title'])
                        else: counts['new']+=1
                    time.sleep(pause)
                resolve(self,url)
                rel=target.relative_to(self.root).as_posix();paths.append(rel)
                with self.connect() as db:
                    db.execute('INSERT OR REPLACE INTO downloads VALUES(?,?,?,?,?,?)',
                        (url,rel,m['title'],m['committee'],m['meeting'],datetime.now().isoformat()))
                if i%10==0: log(f'Downloads: {counts["new"]} new, {counts["existing"]} already saved.')
            except Exception as e:
                counts['failed']+=1; failures.append(f'{url}: {plain_error(e)}')
        progress(dict(phase='Downloading papers',total=len(discovered),completed=len(discovered)))
        log(f'Downloads: {counts["new"]} new, {counts["existing"]} already saved, {counts["changed"]} replaced, {counts["failed"]} failed'
            +(f', {counts["postponed"]} postponed' if counts['postponed'] else '')+'.')
        counts['refused']=refusals>=REFUSAL_LIMIT
        return counts,paths,stopped


def folder_meta(rel):
    """Committee and meeting date for PDFs saved by hand, from their folders:
    raw_documents/<Committee>/<meeting date>/paper.pdf, or raw_documents/<Committee>/<date> paper.pdf."""
    from planning import meeting_date
    parts = Path(rel).parts
    if 'raw_documents' not in parts: return {}
    sub = parts[parts.index('raw_documents')+1:-1]
    if not sub or sub[0] == 'web_downloads': return {}
    result = dict(committee=sub[0])
    for text in list(sub[1:2]) + [Path(rel).stem.replace('_', ' ')]:
        if meeting_date(text): result['meeting'] = text; break
    return result


def is_news(paper, meeting_date):
    """Added since an earlier check, or first seen on a meeting that was recent or upcoming at the time."""
    if paper['previous_check']:return True
    held=meeting_date(paper['meeting'])
    if not held:return False
    seen=paper['first_seen'][:10]
    return held>=(date.fromisoformat(seen)-timedelta(days=30)).isoformat()
