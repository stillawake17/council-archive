from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, quote, unquote
from pathlib import Path
import argparse, json, os, secrets, sys, threading, webbrowser, shutil, re, time
from datetime import datetime, date, timedelta

# Installed (packaged) copies cannot write beside the program, and carry their own browser.
FROZEN=getattr(sys,'frozen',False)
if FROZEN:os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH','0')
from archive import Archive, local_store, UPCOMING_DAYS
from readers import PRESETS
from exports import pdf_name, zip_name, clean, disposition, source, bundle, meeting_bundle

TOKEN=secrets.token_urlsafe(32)
BASE=Path(getattr(sys,'_MEIPASS','') or Path(__file__).parent).resolve()   # program files: templates, version

def documents_folder():
    """The user's real Documents folder, which Windows may have moved into OneDrive."""
    try:
        import ctypes
        buffer=ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None,5,None,0,buffer)==0 and buffer.value:return Path(buffer.value)
    except Exception:pass
    return Path.home()/'Documents'

# Run from source, everything stays in the app folder. Installed, settings and archives live in the user's own folders.
HOME=Path(os.environ.get('COUNCIL_ARCHIVE_HOME') or (local_store() if FROZEN else BASE))
ARCHIVES=documents_folder()/'Council Archive' if FROZEN else BASE/'archives'
VERSION=(BASE/'VERSION').read_text(encoding='utf-8').strip() if (BASE/'VERSION').exists() else 'development'
settings=HOME/'councils-local.json'
MAIL=HOME/'mail-local.json'   # mail address and app password for council email alerts; stays on this computer
PEOPLE=HOME/'people.sqlite3'   # the user's own record of officers' careers, shared by every council; stays on this computer
BUTTON=HOME/'chrome-button'   # the Chrome button, copied here with this computer's key so it needs no setting up
profiles={}; archives={}
state={'running':False,'council':'','messages':[]}
lock=threading.Lock()
stop_requested=threading.Event()
AUTO_HOURS=(0,3,6,12,24)
LABELS={'alerts':'Reading council email alerts','inbox':'Filing papers you downloaded','check':'Checking for new papers','fetch':'Downloading papers','rescan':'Refreshing the full meeting list',
        'index':'Adding saved PDFs to search','ocr':'Reading scanned pages','sitecheck':'Checking website connection',
        'decisions':'Checking officer decisions','decisionsall':'Fetching all past officer decisions',
        'decisionsload':'Loading saved officer decision pages'}

# Find a Tender is a separate website and a full read takes hours, so it runs beside the other jobs, not in their queue.
tenders={'running':False,'text':'','progress':{}}
spendstate={'running':False,'council':'','text':''}
tenders_stop=threading.Event()

def read_contracts(days,auto=False):
    """Caller holds the lock and has checked no read is running."""
    import contracts
    tenders_stop.clear();tenders.update(running=True,text='',progress={},auto=auto,started=time.time())
    def show(info):
        with lock:tenders['progress']=dict(info)
    def run():
        try:text={'stopped':'Stopped. What was read is saved; reading again carries on from there.'}.get(contracts.read(list(archives.values()),log,show,tenders_stop.is_set,days,auto),'')
        except Exception as e:text=str(e);log('Find a Tender: '+text)
        with lock:tenders.update(running=False,text=text)
    threading.Thread(target=run,daemon=True).start()

def read_spending(key):
    """Collect the council's published payment files in the background."""
    import spending
    with lock:
        if spendstate['running']:raise ValueError('The spending files are already being read.')
        spendstate.update(running=True,council=key,text='Looking for the files…')
    def show(i,n,label):
        with lock:spendstate['text']=f'Reading file {i+1} of {n}: {label}'
    def run():
        try:
            r=spending.collect(archives[key],spending.pages(profiles[key]),show);text=f"Read {r['read']} new files and added {r['added']:,} payment lines. The council lists {r['listed']} files."
            if r['failed']:text+=f" {len(r['failed'])} could not be read: "+', '.join(x['name'] for x in r['failed'][:6])+'. Try again later.'
        except Exception as e:text=str(e)
        with lock:spendstate.update(running=False,text=text)
    threading.Thread(target=run,daemon=True).start()

def progress(info):
    with lock:state['progress']=dict(info)


def people_store():
    import people
    HOME.mkdir(parents=True,exist_ok=True);return people.Store(PEOPLE)

def keep_people():
    """These records are typed by hand and cannot be downloaded again, so keep a copy from the start of each day they change."""
    if not PEOPLE.exists():return
    folder=HOME/'people-backups';folder.mkdir(exist_ok=True);target=folder/f'people-{date.today().isoformat()}.sqlite3'
    if target.exists():return
    shutil.copyfile(PEOPLE,target)
    for old in sorted(folder.glob('people-*.sqlite3'))[:-10]:old.unlink()


def name_councillors(result,key=''):
    """Say which councillors each search result names, with their party on the day of the meeting. Search still works if this fails."""
    import councillors
    try:
        store=people_store()
        for council in {r.get('council',key) for r in result['results']}:
            councillors.annotate(store,council,[r for r in result['results'] if r.get('council',key)==council],archives[council])
    except Exception as e:print('Councillors could not be added to the search results:',e)
    for r in result['results']:r.pop('body',None)
    return result


def save():
    HOME.mkdir(parents=True,exist_ok=True)
    tmp=settings.with_suffix('.tmp');tmp.write_text(json.dumps(profiles,indent=2),encoding='utf-8');tmp.replace(settings)

def slug(text):
    """'Lambeth Council' -> 'lambeth-council'; keeps identifiers valid however they are typed."""
    return re.sub(r'[^a-z0-9]+','-',str(text).lower()).strip('-')[:50]

def add_profile(data):
    preset=data.get('preset','')
    p=dict(PRESETS[preset]) if preset in PRESETS else {k:str(data.get(k,'')).strip() for k in ['id','name','system','meetings_url']}
    p['id']=slug(p['id'] or p['name'])
    if not re.fullmatch(r'[a-z][a-z0-9_-]{1,49}',p['id']): raise ValueError('Use a short identifier made of letters, such as leeds or north-somerset.')
    if p['id'] in profiles: raise ValueError('This council is already configured.')
    if not p['name'] or p['system'] not in ('cmis','moderngov'): raise ValueError('Enter a name and supported website system.')
    url=urlparse(p['meetings_url'])
    if url.scheme not in ('http','https') or not url.hostname or url.username or url.password: raise ValueError('Enter a valid council committee website address.')
    p['root']=str(Path(data.get('root') or ARCHIVES/p['id']).expanduser().resolve())
    root=Path(p['root'])
    for other in profiles.values():
        existing=Path(other['root']).resolve()
        if root==existing or root.is_relative_to(existing):
            raise ValueError(f"That folder is inside {other['name']}'s archive ({existing}). Choose a folder next to it instead, for example {existing.parent/p['id']}, or leave the box blank.")
        if existing.is_relative_to(root):
            raise ValueError(f"That folder contains {other['name']}'s archive. Choose a separate folder for {p['name']}, or leave the box blank.")
    marker=root/'data'/'archive_web'/'council-profile.json'
    if marker.exists():
        owner=json.loads(marker.read_text())
        if owner['id']!=p['id']: raise ValueError('That archive belongs to another council.')
    elif (root/'data'/'archive_web'/'search.sqlite3').exists() and p['id']!='bristol':
        raise ValueError('This appears to be an existing Bristol archive. Choose an empty folder for this council.')
    elif (root/'data'/'raw_documents').exists() and p['id']!='bristol' and any((root/'data'/'raw_documents').iterdir()):
        raise ValueError('For a new council, choose an empty folder; you can copy its PDFs into data/raw_documents afterwards.')
    (root/'data'/'raw_documents').mkdir(parents=True,exist_ok=True)
    a=Archive(root,p)
    marker.write_text(json.dumps(p,indent=2),encoding='utf-8')
    profiles[p['id']]=p;archives[p['id']]=a;save()
    return p

def log(message):
    line=datetime.now().astimezone().isoformat(timespec='seconds')+'  '+message
    with lock:
        state['messages'].append(line);state['messages']=state['messages'][-200:]
        key=state['council']
    if key in archives:
        with (archives[key].work/'activity.log').open('a',encoding='utf-8') as f:f.write(line+'\n')

def strings(value,limit,name):
    if not isinstance(value,list) or len(value)>limit or any(not isinstance(x,str) for x in value):
        raise ValueError(f'Invalid {name} list.')
    return value

def valid_date(value):
    if value:date.fromisoformat(value)
    return value or ''

def scope_text(data):
    committees=data.get('committees') or []
    who='all committees' if not committees else (committees[0] if len(committees)==1 else f'{len(committees)} committees')
    if data.get('from_problems'):return 'unavailable papers, tried again' if data.get('download',True) and not data.get('meetings') else 'unavailable meeting pages, checked again'
    if data.get('urls'):return f"{len(data['urls'])} chosen paper(s)"
    if data.get('meetings'):return f"{len(data['meetings'])} chosen meeting(s)"
    when=' from '+data['date_from'] if data.get('date_from') else ''
    when+=' to '+data['date_to'] if data.get('date_to') else ''
    return who+(when or ', all dates')

def work(action,key,data=None,auto=False):
    data=data or {}
    try:
        log('Starting: '+LABELS.get(action,action)+' for '+profiles[key]['name']+('' if not auto else ' (automatic check)'))
        a=archives[key]
        if action=='index':a.index(log,only=data.get('only') or None)
        elif action=='ocr':
            import ocr
            ocr.run(a,log,progress,stop_requested.is_set)
        elif action=='sitecheck':a.site_check(log)
        elif action=='inbox':
            r=a.file_inbox(data['files'],data['committee'],data.get('meeting_url',''),data.get('meeting',''),data.get('date',''))
            log(f"Filed {len(r['moved'])} paper(s) under {data['committee']}"+(f", {r['matched']} matched to papers listed on the meeting page" if data.get('meeting_url') else '')+f". Folder: {r['folder']}")
            if r.get('pages'):log(f"Kept {r['pages']} saved meeting page(s) with the papers."+(f" The page says the meeting was {r['cancelled']}." if r.get('cancelled') else ''))
            if r['skipped']:log(f"Left in the inbox (not a readable PDF, or already moved): {', '.join(r['skipped'])}")
            if r['moved']:a.index(log,only=r['moved'])
            where=data.get('meeting') or data.get('date') or 'date unknown'
            text=(f"Added {len(r['moved'])} paper{'s' if len(r['moved'])!=1 else ''} to {data['committee']}, {where}" if r['moved'] else 'No papers were added')
            if r['moved'] and data.get('meeting_url'):
                text+=((f"; {'it did not match' if len(r['moved'])==1 else 'none matched'} a paper listed on the meeting page, so {'it is' if len(r['moved'])==1 else 'they are'} searchable but not linked to the meeting") if not r['matched'] else
                       f"; {r['matched']} matched {'a paper' if r['matched']==1 else 'papers'} listed on the meeting page")
            text+='.'
            if r.get('pages'):text+=f" Kept {r['pages']} saved meeting page{'s' if r['pages']!=1 else ''}."+(f" It says the meeting was {r['cancelled'].lower()}." if r.get('cancelled') else '')
            if r['skipped']:text+=f" Left in the inbox (not a readable PDF): {', '.join(r['skipped'])}."
            with lock:state['inbox_result']=dict(council=key,text=text,ok=bool(r['moved'] or r.get('pages')),at=time.time())
        elif action=='alerts':
            import alerts
            alerts.run(list(archives.values()),MAIL,log,full=bool(data.get('full')))
        elif action=='rescan':a.rescan(log)
        elif action in ('decisions','decisionsall'):
            import decisions
            decisions.check(a,log,progress,stop_requested.is_set,full=action=='decisionsall',auto=auto)
        elif action=='decisionsload':
            import decisions
            decisions.load_saved(a,log,progress,stop_requested.is_set)
        else:
            if data.get('from_problems'):
                # The list can be far longer than the page could send, so the server picks the addresses.
                from problems import retry_targets
                if action=='fetch':data['urls']=retry_targets(a)
                else:data['meetings']=retry_targets(a,pages=True,limit=3000)
                if not (data['urls'] or data['meetings']):raise ValueError('Nothing to try again.')
            a.collect(log,progress,stop_requested.is_set,committees=data.get('committees') or [],
                date_from=data.get('date_from',''),date_to=data.get('date_to',''),meetings=data.get('meetings') or [],
                urls=data.get('urls') or [],download=bool(data.get('download',action=='fetch')),
                refresh=bool(data.get('refresh',True)),recheck=bool(data.get('recheck',False)),auto=auto,scope=scope_text(data))
            import decisions
            if auto and action=='check' and profiles[key].get('auto_decisions',True) and a.profile.get('system')=='moderngov' and decisions.tracked(a) and not stop_requested.is_set():
                # Automatic checks also cover officer decisions, once this archive has started tracking them.
                decisions.check(a,log,progress,stop_requested.is_set,auto=True,download=bool(data.get('download',True)))
    except Exception as e:
        log('Stopped: '+str(e))
        if action=='inbox':
            with lock:state['inbox_result']=dict(council=key,text='Could not add the papers: '+str(e),ok=False,at=time.time())
    finally:
        with lock:state['running']=False

def start(action,key,data,auto=False):
    """Caller holds the lock and has checked nothing is running."""
    stop_requested.clear()
    state.update(running=True,council=key,messages=[],action=action,progress={},started=time.time(),auto=auto)
    threading.Thread(target=work,args=(action,key,data,auto),daemon=True).start()

def validate_job(action,data):
    if action=='inbox':
        data['files']=strings(data.get('files') or [],2000,'file')
        if not data['files']:raise ValueError('Choose at least one PDF from the inbox.')
        if not str(data.get('committee','')).strip():raise ValueError('Choose a committee.')
        data['date']=valid_date(data.get('date'))
    if action in ('check','fetch'):
        data['committees']=strings(data.get('committees') or [],500,'committee')
        data['meetings']=strings(data.get('meetings') or [],3000,'meeting')
        data['urls']=strings(data.get('urls') or [],2000,'paper')
        data['date_from']=valid_date(data.get('date_from'));data['date_to']=valid_date(data.get('date_to'))
        if data['date_from'] and data['date_to'] and data['date_from']>data['date_to']:raise ValueError('The end date must follow the start date.')
        data['from_problems']=bool(data.get('from_problems'))
        if action=='fetch' and not (data['urls'] or data['meetings'] or data['committees'] or data['date_from'] or data['date_to'] or data['from_problems']):
            raise ValueError('Choose papers, meetings or committees to download.')
    return data

def auto_checker():
    """While the app is open, run the default check (all committees, upcoming and last 30 days) on schedule."""
    attempted={}
    while True:
        time.sleep(60)
        # Once a day, copy each live database back into its archive folder so the sync service backs it up.
        for key,a in list(archives.items()):
            with lock:busy=state['running']
            if busy:break
            try:
                if a.backup():print('Backup copy of the search database saved for '+profiles[key]['name'],flush=True)
            except Exception as e:print('Database backup failed for '+profiles[key]['name']+': '+str(e),flush=True)
        # Council email alerts: read every 6 hours while the app is open, once mail details are saved.
        try:
            import alerts
            mail=alerts.load_settings(MAIL)
            last=datetime.fromisoformat(mail['last_read']).timestamp() if mail.get('last_read') else 0
            if mail.get('secret') and time.time()-max(last,attempted.get('alerts',0))>6*3600 and archives:
                with lock:
                    if not state['running']:
                        attempted['alerts']=time.time();start('alerts',next(iter(archives)),{},auto=True);continue
        except Exception as e:print('Could not start reading council email alerts: '+str(e),flush=True)
        # Contract notices: once a day while the app is open, after the user has read them for the first time.
        try:
            import contracts
            ready=[a for key,a in list(archives.items()) if profiles[key].get('auto_contracts',True) and contracts.missing_days(a,auto=True)]
            if ready and time.time()-attempted.get('contracts',0)>24*3600:
                with lock:
                    if not tenders['running']:attempted['contracts']=time.time();read_contracts(contracts.AUTO_DAYS,auto=True)
        except Exception as e:print('Could not start reading contract notices: '+str(e),flush=True)
        for key,p in list(profiles.items()):
            hours=p.get('auto_check_hours',0)
            if not hours or key not in archives:continue
            last=archives[key].latest_check()
            last_time=datetime.fromisoformat(last['started']).timestamp() if last else 0
            last_time=max(last_time,attempted.get(key,0))
            if time.time()-last_time<hours*3600:continue
            with lock:
                if state['running']:break
                attempted[key]=time.time()
                start('check',key,dict(committees=[],date_from=(date.today()-timedelta(days=30)).isoformat(),
                    date_to=(date.today()+timedelta(days=UPCOMING_DAYS)).isoformat(),
                    download=p.get('auto_download',True)),auto=True)
            break

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def respond(self,obj,status=200):
        content=json.dumps(obj).encode();self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(content)))
        self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(content)
    def valid_host(self):
        return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}')
    def do_GET(self):
        if not self.valid_host():return self.respond({'error':'Invalid host'},403)
        p=urlparse(self.path);q=parse_qs(p.query)
        one=lambda name,default='':q.get(name,[default])[0]
        try:
            if p.path=='/':
                body=(BASE/'templates/index.html').read_text(encoding='utf-8').replace('__TOKEN__',TOKEN).encode()
                self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Cache-Control','no-store')
                self.end_headers();self.wfile.write(body);return
            if p.path=='/api/councils':return self.respond({'profiles':list(profiles.values()),'presets':list(PRESETS.values()),'version':VERSION,'default_root':str(ARCHIVES)})
            key=one('council')
            if p.path.startswith('/pdf/'):
                parts=p.path.split('/')
                if len(parts) not in (4,5):raise ValueError('Invalid PDF address.')
                key,ident=parts[2:4]
            a=archives.get(key)
            if not a:raise ValueError('Choose or add a council first.')
            if p.path=='/api/status':
                with lock:result=dict(running=state['running'],job_council=state['council'],messages=list(state['messages']),action=state.get('action',''),label=LABELS.get(state.get('action',''),''),auto=state.get('auto',False),progress=dict(state.get('progress',{})),started=state.get('started'),stop_requested=stop_requested.is_set(),inbox_result=dict(state.get('inbox_result') or {}),browser_seq=state.get('browser_seq',0))
                result.update(a.stats());result['root']=str(a.root);result['name']=profiles[key]['name'];result.update(a.storage())
                result.update(latest_check=a.latest_check(),latest_attempt=a.latest_attempt(),new_unsaved=a.news_count(),
                    auto_check_hours=profiles[key].get('auto_check_hours',0),auto_download=profiles[key].get('auto_download',True),
                    watch=profiles[key].get('watch',[]),system=a.profile.get('system',''),auto_decisions=profiles[key].get('auto_decisions',True))
                self.respond(result)
            elif one('everywhere')=='1' and p.path in ('/api/search','/api/decisions','/api/plans','/api/contracts'):
                import across
                if p.path=='/api/search':self.respond(name_councillors(across.papers(profiles,archives,one('q'),max(0,int(one('offset','0'))),one('issues')=='1',one('date_from'),one('date_to'),one('sort','relevance'))))
                else:self.respond(getattr(across,p.path[5:])(profiles,archives,one('q'),max(1,min(1000,int(one('limit','200'))))))
            elif p.path=='/api/search':self.respond(name_councillors(a.search(one('q'),q.get('committee',[]),max(0,int(one('offset','0'))),one('issues')=='1',one('date_from'),one('date_to'),one('sort','relevance'),body=True),key))
            elif p.path=='/api/committees':self.respond(a.committees())
            elif p.path=='/api/meetings':self.respond(a.meetings(q.get('committee',[]),valid_date(one('date_from')),valid_date(one('date_to'))))
            elif p.path=='/api/papers':self.respond(a.papers(meeting_urls=q.get('meeting',[])[:500]))
            elif p.path=='/api/news':self.respond(a.news(one('window','latest'),q.get('committee',[]),one('unsaved')=='1',one('baseline')=='1',
                profiles[key].get('watch',[]),one('watched')=='1'))
            elif p.path=='/api/late':
                from late import report
                self.respond(report(a,q.get('committee',[]),valid_date(one('date_from')),valid_date(one('date_to'))))
            elif p.path=='/api/decisions':
                import decisions
                self.respond(decisions.listing(a,one('window','all'),one('q'),profiles[key].get('watch',[]),one('watched')=='1',
                    one('key')=='1',one('slow')=='1',one('lag')=='1',one('gone')=='1',max(1,min(1000,int(one('limit','1000'))))))
            elif p.path=='/api/plans':
                import plans
                if a.profile.get('system')!='moderngov':raise ValueError('Forthcoming decisions can only be read from ModernGov websites.')
                self.respond(plans.listing(a,one('window','coming'),one('q'),profiles[key].get('watch',[]),one('watched')=='1',max(1,min(1000,int(one('limit','1000')))),
                    one('maker'),one('private')=='1'))
            elif p.path=='/api/contracts':
                import contracts
                out=contracts.listing(a,one('window','all'),one('q'),profiles[key].get('watch',[]),one('watched')=='1',one('direct')=='1',one('state'),max(1,min(5000,int(one('limit','1000')))))
                with lock:out.update(reading=dict(tenders,progress=dict(tenders['progress'])),auto=profiles[key].get('auto_contracts',True))
                for name,days in (('month',30),('quarter',91),('year',contracts.DAYS)):
                    left=contracts.missing_days(a,days);out[name]=dict(zip(('minutes','mb'),contracts.estimate(left)),days=len(left))
                self.respond(out)
            elif p.path=='/api/inspection':
                import inspection
                if one('letter'):self.respond({'text':inspection.letter(people_store(),key,profiles[key]['name'],one('letter'))})
                else:self.respond(inspection.show(people_store(),key))
            elif p.path=='/api/payments':
                import spending
                self.respond(spending.search(a,one('q'),one('from'),one('to'),max(1,min(5000,int(one('limit','200'))))))
            elif p.path=='/api/spending':
                import spending
                with lock:job=dict(spendstate) if spendstate['council'] in ('',key) else dict(running=False,text='')
                self.respond(dict(held=spending.summary(a),pages=list(spending.pages(profiles[key])),job=job))
            elif p.path=='/api/report':
                import reports
                saving=one('save')=='1';d=reports.gather(people_store(),a,key,profiles[key]['name'],one('q'),one('from'),one('to'));page=reports.render(d,local=not saving).encode()
                self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(page)));self.send_header('Cache-Control','no-store')
                self.send_header('X-Report-Found','1' if d['found'] else '0');self.send_header('X-Report-Suggest',quote(json.dumps(d['suggest'])))
                self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'")
                if saving:self.send_header('Content-Disposition',disposition(clean(reports.terms(one('q'))[0])[:80]+' report '+date.today().isoformat()+'.html',True))
                self.end_headers();self.wfile.write(page)
            elif p.path=='/api/who':
                import whodecided
                self.respond(whodecided.show(people_store(),a,key))
            elif p.path.startswith('/api/people'):
                import people
                store=people_store()
                if p.path=='/api/people':people.refresh(store,archives);self.respond(dict(people=store.all(),councils=[dict(id=k,name=v['name']) for k,v in profiles.items()]))
                elif p.path=='/api/people/suggested':
                    if one('everywhere')=='1':found=people.suggestions_everywhere(store,archives,one('q'),one('heads')=='1',one('recent')=='1',council_only=one('mine')=='1')
                    else:found=people.suggestions(store,a,key,one('q'),one('heads')=='1',one('recent')=='1',council_only=one('mine')=='1')
                    self.respond(dict(suggestions=found[:200],total=len(found),people=[dict(id=x['id'],name=x['name']) for x in store.all()]))
                elif p.path=='/api/people/councillors':
                    import councillors
                    self.respond(councillors.listing(store,a,key,one('q'),one('party'),one('former')=='1',one('changed')=='1'))
                elif p.path=='/api/people/signs':self.respond(people.signs_everywhere(store,archives))
                elif p.path=='/api/people/dealings':self.respond(people.dealings(store,archives,int(one('person','0'))))
                else:self.respond({'error':'Not found'},404)
            elif p.path=='/api/contractsprogress':
                with lock:self.respond(dict(tenders,progress=dict(tenders['progress'])))
            elif p.path=='/api/removals':self.respond(a.removals())
            elif p.path=='/api/inbox':self.respond(dict(folder=str(a.inbox),files=a.inbox_files()))
            elif p.path=='/api/alerts':
                import alerts
                self.respond(dict(alerts.public(alerts.load_settings(MAIL)),**alerts.summary(a)))
            elif p.path=='/api/todo':
                import todo
                self.respond(todo.summary(a,profiles[key].get('watch',[])))
            elif p.path=='/api/coverage':
                import coverage
                self.respond(coverage.report(a,int(one('back','60')),int(one('ahead','56'))))
            elif p.path=='/api/runs':self.respond(a.runs())
            elif p.path=='/api/ocr':
                import ocr
                self.respond(ocr.details(a))
            elif p.path=='/api/problems':
                from problems import summary
                self.respond(summary(a,max(1,min(1000,int(one('limit','200'))))))
            elif p.path=='/api/problems.txt':
                from problems import report
                body=report(a,profiles[key]['name'],datetime.now().strftime('%d %b %Y %H:%M')).encode('utf-8')
                self.send_response(200);self.send_header('Content-Type','text/plain; charset=utf-8')
                self.send_header('Content-Disposition',disposition(f"{key}-unavailable-papers-{date.today().isoformat()}.txt",one('download')=='1'))
                self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            elif p.path=='/api/replacements':
                f=a.work/'replacements.jsonl'
                self.respond([json.loads(x) for x in f.read_text().splitlines()][-500:][::-1] if f.exists() else [])
            elif p.path.startswith('/pdf/'):
                with a.connect() as db:row=db.execute('SELECT * FROM docs WHERE id=?',(int(ident),)).fetchone()
                if not row:return self.respond({'error':'Document not found'},404)
                file=source(a,row);name=pdf_name(row)
                if len(parts)==4:
                    target='/pdf/'+quote(key,safe='')+'/'+str(row['id'])+'/'+quote(name,safe='')
                    if p.query:target+='?'+p.query
                    self.send_response(302);self.send_header('Location',target);self.end_headers();return
                self.send_response(200);self.send_header('Content-Type','application/pdf');self.send_header('Content-Disposition',disposition(name,one('download')=='1'));self.send_header('Content-Length',str(file.stat().st_size));self.end_headers()
                with file.open('rb') as f:shutil.copyfileobj(f,self.wfile)
            else:self.respond({'error':'Not found'},404)
        except (BrokenPipeError,ConnectionResetError):pass
        except Exception as e:self.respond({'error':str(e)},400)
    def do_POST(self):
        if not self.valid_host():return self.respond({'error':'Invalid host'},403)
        try:
            length=int(self.headers.get('Content-Length','0'))
            action=self.path.removeprefix('/api/')
            if action.startswith('browser/'):
                # The Chrome button: its own key, and room for a large PDF.
                if not secrets.compare_digest(self.headers.get('X-Button-Key',''),browser_key()):
                    return self.respond({'error':'The Chrome button does not match this copy of the app. Open Tools › Set-up in the app and follow “Chrome button” to load it again.'},403)
                if length>400_000_000:raise ValueError('That file is too large.')
                return self.respond(browser_step(action.removeprefix('browser/'),json.loads(self.rfile.read(length) or b'{}')))
            if action=='spending/file':
                # One spreadsheet, sent as it is.
                if self.headers.get('X-Archive-Token')!=TOKEN:return self.respond({'error':'Refresh the page before trying again.'},403)
                if length>60_000_000:raise ValueError('That file is too large.')
                import spending
                a=archives.get(self.headers.get('X-Council',''))
                if not a:raise ValueError('Choose a council first.')
                return self.respond(spending.add(a,self.rfile.read(length),unquote(self.headers.get('X-File-Name','file'))[:200]))
            if length>2_000_000:raise ValueError('Request too large.')
            body=self.rfile.read(length)
            # ZIP downloads are posted as a form so the browser saves the file itself, however large.
            form=action in ('export','meetingzip') and self.headers.get('Content-Type','').startswith('application/x-www-form-urlencoded')
            if form:
                fields=parse_qs(body.decode())
                token=fields.get('token',[''])[0]
                data=dict(council=fields.get('council',[''])[0],name=fields.get('name',[''])[0],meeting=fields.get('meeting',[''])[0],ids=[int(x) for x in fields.get('ids',[''])[0].split(',') if x.isdigit()])
            else:
                token=self.headers.get('X-Archive-Token');data=json.loads(body or '{}')
            if token!=TOKEN:return self.respond({'error':'Refresh the page before trying again.'},403)
            if action=='exportcheck':
                from exports import files
                a=archives.get(data.get('council',''))
                if not a:raise ValueError('Choose a council first.')
                chosen=files(a,data.get('ids'))
                return self.respond(dict(files=len(chosen),bytes=sum(f.stat().st_size for f,n in chosen)))
            if action=='export':
                a=archives.get(data.get('council',''))
                if not a:raise ValueError('Choose a council first.')
                tmp,size=bundle(a,data.get('ids'))
                name=clean(data.get('name')) or profiles.get(data['council'],{}).get('name','Council')+' papers '+date.today().isoformat()
                name=zip_name(name)
                with tmp:
                    self.send_response(200)
                    self.send_header('Content-Type','application/zip')
                    self.send_header('Content-Disposition',disposition(name,True))
                    self.send_header('Content-Length',str(size));self.end_headers()
                    shutil.copyfileobj(tmp,self.wfile)
                return
            if action=='meetingcheck':
                a=archives.get(data.get('council',''))
                if not a:raise ValueError('Choose a council first.')
                papers=a.papers(meeting_urls=[str(data.get('meeting',''))])
                if not papers:raise ValueError('No papers are recorded for this meeting. Check the meeting for papers first.')
                return self.respond(dict(papers=len(papers),saved=sum(bool(p['doc_id']) for p in papers)))
            if action=='meetingzip':
                a=archives.get(data.get('council',''))
                if not a:raise ValueError('Choose a council first.')
                tmp,size,info=meeting_bundle(a,data.get('meeting',''))
                name=' '.join(x for x in [info['committee'],info['date'] or info['meeting']] if x) or 'Meeting papers'
                name=zip_name(name)
                with tmp:
                    self.send_response(200)
                    self.send_header('Content-Type','application/zip')
                    self.send_header('Content-Disposition',disposition(name,True))
                    self.send_header('Content-Length',str(size));self.end_headers()
                    shutil.copyfileobj(tmp,self.wfile)
                return
            if action=='spending/collect':
                import spending
                key=data.get('council','')
                if key not in archives:raise ValueError('Choose a council first.')
                if not spending.pages(profiles[key]):raise ValueError('The app does not know where this council lists its spending. Add its files yourself.')
                read_spending(key);return self.respond({'ok':True})
            if action=='inspection':
                import inspection
                council=data.get('council','')
                if council not in archives:raise ValueError('Choose a council first.')
                store=people_store();keep_people()
                return self.respond(inspection.change(store,council,data))
            if action=='who':
                import whodecided
                council=data.get('council','')
                if council not in archives:raise ValueError('Choose a council first.')
                store=people_store();keep_people()
                return self.respond({'sample':whodecided.change(store,archives[council],council,data)})
            if action=='people':
                import people
                store=people_store();keep_people()
                if str(data.get('what') or '').startswith('member'):
                    import councillors
                    return self.respond(councillors.read(store,dict(profiles)) if data['what']=='memberlists' else {'done':councillors.change(store,data) is None})
                return self.respond({'person':people.change(store,data,archives)})
            if action=='lookup':
                a=archives.get(data.get('council',''))
                if not a:raise ValueError('Choose a council first.')
                return self.respond(a.lookup(strings(data.get('urls') or [],5000,'paper')))
            with lock:
                if action=='stop':
                    if not state['running'] or data.get('council')!=state['council'] or state.get('action') not in ('ocr','check','fetch','decisions','decisionsall','decisionsload'):
                        return self.respond({'error':'Nothing that can be stopped is running for this council.'},409)
                    stop_requested.set()
                    return self.respond({'stopping':True})
                if action=='contractsread':
                    if tenders['running']:return self.respond({'error':'Find a Tender is already being read.'},409)
                    if data.get('council','') not in archives:raise ValueError('Choose a council first.')
                    days=int(data.get('days',30))
                    if not 1<=days<=365:raise ValueError('Choose how far back to read.')
                    read_contracts(days);return self.respond({'started':True})
                if action=='contractsstop':
                    tenders_stop.set();return self.respond({'stopping':True})
                if action=='settings':
                    key=data.get('council','')
                    if key not in profiles:raise ValueError('Choose a council first.')
                    if 'auto_check_hours' in data:
                        hours=int(data.get('auto_check_hours',0))
                        if hours not in AUTO_HOURS:raise ValueError('Choose a supported check interval.')
                        profiles[key].update(auto_check_hours=hours,auto_download=bool(data.get('auto_download',True)))
                    if 'auto_contracts' in data:profiles[key]['auto_contracts']=bool(data['auto_contracts'])
                    if 'auto_decisions' in data:profiles[key]['auto_decisions']=bool(data['auto_decisions'])
                    save()
                    return self.respond(profiles[key])
                if action=='watch':
                    key=data.get('council','')
                    if key not in profiles:raise ValueError('Choose a council first.')
                    terms=list(dict.fromkeys(' '.join(t.split())[:100] for t in strings(data.get('terms') or [],200,'watch-word') if t.strip()))[:50]
                    profiles[key]['watch']=terms;save()
                    return self.respond({'watch':terms})
                if action=='add':
                    if state['running']:return self.respond({'error':'Wait for the current task to finish.'},409)
                    return self.respond(add_profile(data))
                if action=='coveragemark':
                    import coverage
                    a=archives.get(data.get('council',''))
                    if not a:raise ValueError('Choose a council first.')
                    url=str(data.get('meeting',''))
                    if url not in a.meeting_rows():raise ValueError('That meeting is not in the meeting list.')
                    reason=str(data.get('reason','checked'))
                    if reason not in coverage.REASONS+('clear',):raise ValueError('Unknown reason.')
                    coverage.mark(a,url,reason);return self.respond({'marked':True})
                if action=='alertsettings':
                    import alerts
                    address=str(data.get('address','')).strip()
                    if address and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',address):raise ValueError('Enter a valid email address.')
                    pw=data.get('password');pw=None if pw is None else str(pw)
                    return self.respond(alerts.save_settings(MAIL,address,pw))
                if action=='opendecisions':
                    # Opens notice pages in the user's own browser, for them to read and save; the app fetches nothing.
                    import decisions
                    key=data.get('council','')
                    if key not in archives:raise ValueError('Choose a council first.')
                    r=decisions.next_unread(archives[key],int(data.get('count',10)),profiles[key].get('watch',[]))
                    for n in r['notices']:
                        webbrowser.open_new_tab(n['url']);time.sleep(.4)
                    return self.respond(r)
                if action=='openbutton':
                    install_button(self.server.server_port);os.startfile(str(BUTTON))
                    return self.respond({'folder':str(BUTTON)})
                if action=='openinbox':
                    a=archives.get(data.get('council',''))
                    if not a:raise ValueError('Choose a council first.')
                    os.startfile(str(a.inbox))
                    return self.respond({'opened':True})
                if action not in LABELS:raise ValueError('Unknown action.')
                if state['running']:return self.respond({'error':'Wait for the current task to finish, or stop it.'},409)
                key=data.get('council','')
                if key not in archives:raise ValueError('Choose a council first.')
                start(action,key,validate_job(action,data))
            self.respond({'started':True})
        except Exception as e:self.respond({'error':str(e)},400)

def browser_key():
    path=HOME/'browser-key.txt'
    if not path.exists():path.write_text(secrets.token_urlsafe(32),encoding='utf-8')
    return path.read_text(encoding='utf-8').strip()

def install_button(port):
    """Copy the Chrome button beside the settings, with this app's address and key, ready for Load unpacked."""
    source=BASE/'chrome-extension'
    if not source.is_dir():return
    BUTTON.mkdir(parents=True,exist_ok=True)
    for f in source.iterdir():
        if f.is_file():shutil.copyfile(f,BUTTON/f.name)
    (BUTTON/'config.json').write_text(json.dumps(dict(app=f'http://127.0.0.1:{port}',key=browser_key())),encoding='utf-8')

def browser_step(step,data):
    """Requests from the Chrome button. It sends what the user's own browser read from a meeting page."""
    import browser_save
    if step=='hello':
        key=browser_save.council_for(str(data.get('url','')),archives)
        return dict(app='Council Archive',version=VERSION,council=profiles[key]['name'] if key else '')
    if step in ('look','record'):
        url=str(data.get('url',''));html=str(data.get('html',''))
        key=browser_save.council_for(url,archives)
        if not key:raise ValueError('This website is not one of the councils in your archive. Add the council in the app first.')
        a=archives[key]
        if step=='look':
            r=browser_save.look(a,url,html,profiles[key].get('watch',[]))
            if r['kind']=='register':log(f"Chrome button: officer decisions register: {r['listed']} notice(s) listed, {r['new']} new; reading {len(r['notices'])}.")
            if r['kind']=='plans':log(f"Chrome button: forthcoming decisions: {r['listed']} item(s) listed, {len(r['new'])} new, {len(r['changed'])} changed; reading {len(r['items'])}.")
            return dict(r,council=profiles[key]['name'])
        items={str(k):str(v) for k,v in (data.get('items') or {}).items()}
        r=browser_save.record(a,url,html,items,int(data.get('failed') or 0))
        log(f"Chrome button: {r['meeting']['committee']} · {r['meeting']['label']}: {r['listed']} paper(s) listed, {len(r['todo'])} to save"+(f", page says {r['cancelled']}" if r['cancelled'] else '')+'.')
        return dict(r,council=profiles[key]['name'])
    if step=='notice':
        url=str(data.get('url',''));key=browser_save.council_for(url,archives)
        if not key:raise ValueError('Unknown council.')
        return browser_save.notice(archives[key],url,str(data.get('html','')))
    if step in ('forwardplans','plansnext'):
        url=str(data.get('url',''));key=browser_save.council_for(url,archives)
        if not key:raise ValueError('Unknown council.')
        if step=='plansnext':return browser_save.plans_next(archives[key],str(data.get('committee','')))
        r=browser_save.forward_plans(archives[key],url,str(data.get('html','')))
        if r['scope']=='plan':log(f"Chrome button: {r['plan']}: {r['listed']} item(s), {len(r['added'])} added, {len(r['removed'])} removed, {len(r['changed'])} changed.")
        return r
    if step=='planitem':
        url=str(data.get('url',''));key=browser_save.council_for(url,archives)
        if not key:raise ValueError('Unknown council.')
        return browser_save.plan_item(archives[key],url,str(data.get('html','')))
    if step=='paper':
        where=str(data.get('plan_url') or data.get('notice_url') or data.get('meeting_url',''))
        key=browser_save.council_for(where,archives)
        if not key:raise ValueError('Unknown council.')
        return browser_save.save_paper(archives[key],str(data.get('meeting_url','')),str(data['url']),str(data.get('title','')),str(data.get('data','')),str(data.get('notice_url','')),str(data.get('plan_url','')))
    if step=='done':
        with lock:state['browser_seq']=state.get('browser_seq',0)+1   # tells open app pages to refresh what they show
        key=browser_save.council_for(str(data.get('meeting_url') or data.get('url','')),archives)
        paths=[str(p) for p in data.get('paths') or []]
        if not key:raise ValueError('Unknown council.')
        log(f"Chrome button: saved {len(paths)} paper(s) for {profiles[key]['name']}.")
        if not paths:return dict(indexing=False)
        with lock:
            if state['running']:return dict(indexing=False,later=True)
            start('index',key,dict(only=paths))
        return dict(indexing=True)
    raise ValueError('Unknown request.')

class Server(ThreadingHTTPServer):
    allow_reuse_address=False   # on Windows, address reuse would let a second copy share the port unnoticed

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root');parser.add_argument('--port',type=int,default=8765);parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args()
    # Bind first: a second launcher must not rewrite configuration while another runs.
    try:server=Server(('127.0.0.1',args.port),Handler)
    except OSError:
        # Already running: show the existing window's page instead of failing.
        print('Council Archive is already running. Opening it in your browser.')
        if not args.no_browser:webbrowser.open(f'http://127.0.0.1:{args.port}')
        time.sleep(3);return
    if settings.exists():
        profiles.update(json.loads(settings.read_text(encoding='utf-8')))
        for key,p in profiles.items():archives[key]=Archive(p['root'],p)
    if not profiles:
        old=HOME/'settings.json'
        root=args.root or (json.loads(old.read_text())['root'] if old.exists() else '')
        if root:add_profile({'preset':'bristol','root':root})
    threading.Thread(target=auto_checker,daemon=True).start()
    try:install_button(server.server_port)
    except OSError:pass
    url=f'http://127.0.0.1:{server.server_port}'
    print(f'Council Archive {VERSION}: {url}\nKeep this window open while you use the archive. Close it to stop.')
    if not args.no_browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--ocr-worker':
        # The packaged program runs each OCR page in a separate copy of itself.
        import ocr_worker
        ocr_worker.main(sys.argv[2:])
    else:main()
