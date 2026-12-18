"""Offline checks for contract notices. The fixtures follow Find a Tender's real layout with invented names."""
import email.message,io,json,sys,tempfile,unittest,urllib.error
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import contracts as c,todo
from archive import Archive

WHEN=datetime(2026,12,18,12,tzinfo=timezone.utc)
def archive(tmp,name='Harbour City Council'):
    Path(tmp).mkdir(exist_ok=True);a=Archive(tmp);a.profile=dict(a.profile,name=name);return a
def notice(n,process,tag,day,code='',where='tender',buyer='Harbour City Council',**tender):
    r=dict(id=f'{n:06d}-2026',ocid='ocds-'+process,tag=tag.split('+'),date=day+'T10:00:00Z',
        parties=[dict(name=buyer,id='GB-1',roles=['buyer'],contactPoint=dict(name='A Person',email='a@example.test')),dict(name='Other Council',roles=['procuringEntity'])],
        buyer=dict(id='GB-1',name=buyer),tender=dict(id='DN1',title='Crane repairs',description='Repair of cranes',**tender))
    if code:
        doc=[dict(id=r['id'],documentType='notice',noticeType=code,url='x')]
        if where=='tender':r['tender']['documents']=doc
        else:r[where]=[dict(id='1',documents=doc)]
    return r
def award(n,process,day,value=None,signed='2026-12-01',suppliers=('Dock Ltd',),status='active',**tender):
    r=notice(n,process,'award+contract',day,**tender)
    r['awards']=[dict(id=str(i),status=status,suppliers=[dict(name=s)]) for i,s in enumerate(suppliers)]
    r['contracts']=[] if status!='active' else [dict(id=str(i),awardID=str(i),status='active',value=value,dateSigned=signed+'T00:00:00Z',period=dict(startDate='2026-12-02T00:00:00Z',endDate='2029-12-02T23:59:59Z'),
        documents=[dict(id=r['id'],documentType='contractNotice',noticeType='UK7')]) for i,s in enumerate(suppliers)]
    return r
GBP=lambda **k:dict(k,currency='GBP')

class ContractTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.a=archive(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def add(self,*r):return c.record(self.a,r,'2026-12-18T00:00:00+00:00')
    def show(self,window='all',**k):return c.listing(self.a,window,when=WHEN,**k)['contracts']

    def test_buyer_names(self):
        for n,k in(('BRISTOL CITY COUNCIL','Bristol City Council'),('Bristol City Council - Housing','Bristol City Council'),('London Borough of Lambeth','Lambeth Council'),('West of England Combined Authority','West of England Combined Authority')):
            self.assertTrue(c.is_council(n,k),n)
        for n,k in(('Gloucestershire County Council','Gloucester City Council'),('South Gloucestershire Council','Gloucestershire County Council'),('Bristol Waste Company','Bristol City Council'),
                   ('NHS BRISTOL, NORTH SOMERSET AND SOUTH GLOUCESTERSHIRE INTEGRATED CARE BOARD','Bristol City Council'),('University of Birmingham','Birmingham City Council'),('','Bristol City Council'),('Durham City Council','Durham County Council')):
            self.assertFalse(c.is_council(n,k),n)
    def test_only_this_councils_notices_are_kept_without_contacts(self):
        self.assertEqual(self.add(notice(1,'a','tender','2026-12-10','UK4'),notice(2,'b','tender','2026-12-10','UK4',buyer='Other Council')),['Crane repairs'])
        self.assertEqual(self.add(notice(1,'a','tender','2026-12-10','UK4')),[])     # reading a day again adds nothing
        with self.a.connect() as db:raw=db.execute('SELECT raw FROM contract_notices').fetchone()[0]
        self.assertNotIn('example.test',raw);self.assertNotIn('A Person',raw)
    def test_notices_join_into_one_contract(self):
        self.add(notice(1,'a','planning','2026-06-01','UK2'),
                 notice(2,'a','tender','2026-09-01','UK4',value=GBP(amount=100000,amountGross=120000),tenderPeriod=dict(endDate='2026-10-01T12:00:00Z'),procurementMethod='open',procurementMethodDetails='Open procedure'))
        p,=self.show();self.assertEqual((p['state'],p['basis'],p['value']),('closed','estimate',dict(net=100000,gross=120000)))
        self.add(award(3,'a','2026-12-12',GBP(amountGross=90000)))
        p,=self.show('awarded');self.assertEqual((p['value'],p['basis'],p['suppliers'][0]['name'],p['lag'],p['method'],p['ends']),(dict(gross=90000),'contract','Dock Ltd',11,'Open procedure','2029-12-02'))
        self.assertEqual([n['kind'] for n in p['notices']],['Contract details notice','Tender notice','Early market engagement notice']);self.assertTrue(p['new'])
    def test_open_closed_planned_and_ended(self):
        soon=dict(tenderPeriod=dict(endDate='2026-12-20T12:00:00Z'));later=dict(tenderPeriod=dict(endDate='2027-01-20T12:00:00Z'))
        self.add(notice(1,'later','tender','2026-12-01','UK4',**later),notice(2,'soon','tender','2026-12-01','UK4',**soon),notice(3,'plan','planning','2026-12-01'),
                 notice(4,'stop','tender','2026-11-01','UK4',**later),notice(5,'stop','tenderCancellation','2026-12-02','UK12'),award(6,'none','2026-12-01',status='unsuccessful'))
        self.assertEqual([p['process'] for p in self.show('open')],['ocds-soon','ocds-later']);self.assertEqual([p['process'] for p in self.show('planned')],['ocds-plan'])
        self.assertEqual({p['process'] for p in self.show(state='ended')},{'ocds-stop','ocds-none'})
    def test_values_are_never_invented(self):
        self.add(award(1,'a','2026-12-01',GBP(amount=0)),award(2,'b','2026-12-02',GBP(amount=500000),suppliers=('One Ltd','Two Ltd')))
        by={p['process']:p for p in self.show()}
        self.assertIsNone(by['ocds-a']['value']);self.assertIsNone(by['ocds-b']['value'])    # two winners: no total, each shown
        self.assertEqual([s['value']['net'] for s in by['ocds-b']['suppliers']],[500000,500000])
    def test_direct_awards_and_changes(self):
        self.add(award(1,'a','2026-12-01',procurementMethod='direct',procurementMethodDetails='Below threshold - without competition'),
                 award(2,'b','2026-12-01',procurementMethod='limited',procurementMethodDetails='Below threshold - limited competition'),
                 award(3,'c','2026-12-01',procurementMethod='limited',procurementMethodDetails='Award procedure without prior publication of a call for competition'))
        self.assertEqual({p['process'] for p in self.show(direct=True)},{'ocds-a','ocds-c'})
        r=award(4,'b','2026-12-09',GBP(amount=20));r['tag']=['awardUpdate','contractUpdate'];r['contracts'][0]['documents']=[];r['contracts'][0]['amendments']=[dict(description='Extended by a year')];self.add(r)
        p=next(p for p in self.show() if p['process']=='ocds-b');self.assertEqual((p['changed'],p['changes'][0]['text'],p['method']),(True,'Extended by a year','Below threshold - limited competition'))
    def test_finding(self):
        self.add(award(1,'a','2026-12-01',suppliers=('Dock Ltd',)),award(2,'b','2026-12-01',suppliers=('Quay plc',)))
        self.assertEqual([p['process'] for p in self.show(query='quay crane')],['ocds-b']);self.assertEqual([p['process'] for p in self.show(watch=['dock'],watched=True)],['ocds-a'])
        with self.assertRaises(ValueError):self.show('nonsense')

class ReadingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.a=archive(self.tmp.name+'/a');self.b=archive(self.tmp.name+'/b','Other Council');self.urls=[]
    def tearDown(self):self.tmp.cleanup()
    def get(self,url):
        self.urls.append(url);day=url.split('updatedFrom=')[1][:10]
        if 'cursor' in url:return dict(releases=[notice(int(day[5:7]+day[8:])+5000,'b'+day,'tender',day,'UK4',buyer='Other Council')],links={})
        return dict(releases=[notice(int(day[5:7]+day[8:]),'a'+day,'tender',day,'UK4')],links=dict(next=url+'&cursor=x'))
    def run_read(self,stop=lambda:False,**k):return c.read([self.a,self.b],lambda m:None,lambda i:None,stop,get=self.get,**k)
    def test_one_read_serves_every_council_and_is_not_repeated(self):
        self.assertEqual(self.run_read(days=3),'finished');self.assertEqual(len(self.urls),6)
        self.assertEqual(self.urls[0].split('updatedFrom=')[1][:10],date.today().isoformat())
        with self.b.connect() as db:self.assertEqual(db.execute('SELECT count(*) FROM contract_days').fetchone()[0],3)
        self.assertEqual((len(c.listing(self.a)['contracts']),len(c.listing(self.b)['contracts'])),(3,3))
        self.urls.clear();self.run_read(days=3);self.assertEqual(len([u for u in self.urls if (date.today()-timedelta(days=2)).isoformat() in u]),0)
    def test_stopping_keeps_finished_days(self):
        self.assertEqual(self.run_read(stop=lambda:len(self.urls)>=3,days=5),'stopped')
        with self.a.connect() as db:self.assertEqual(db.execute('SELECT count(*) FROM contract_days').fetchone()[0],1)
    def test_days_still_to_read(self):
        today=date(2026,12,18);when=datetime(2026,12,18,20,tzinfo=timezone.utc);days=lambda **k:c.missing_days(self.a,k.pop('days',4),today=today,when=when,**k)
        self.assertEqual(days(auto=True),[]);self.assertEqual(len(days()),4)
        with self.a.connect() as db:db.executemany('INSERT INTO contract_days VALUES(?,?)',[('2026-12-18','2026-12-18T09:00:00+00:00'),('2026-12-17','2026-12-17T09:00:00+00:00'),('2026-12-16','2026-12-18T09:00:00+00:00')])
        self.assertEqual(days(),['2026-12-18','2026-12-17','2026-12-15'])      # days read before they ended are read again
        self.assertEqual(days(auto=True),['2026-12-18','2026-12-17'])           # the daily check never starts a long read
    def test_only_the_sites_own_next_page_is_followed(self):
        with self.assertRaisesRegex(ValueError,'unexpected next page'):
            c.read([self.a],lambda m:None,lambda i:None,lambda:False,days=1,get=lambda u:dict(releases=[],links=dict(next='https://elsewhere.test/')))
    def test_waits_when_asked(self):
        waits=[];answers=[429,500,200]
        def open_(req,timeout):
            code=answers.pop(0);h=email.message.Message()
            if code==429:h['Retry-After']='120'
            if code!=200:raise urllib.error.HTTPError(req.full_url,code,'',h,io.BytesIO())
            return io.BytesIO(b'{"releases":[]}')
        self.assertEqual(c.fetch(c.FEED,lambda:False,open_=open_,pause=lambda s,stop:waits.append(s)),dict(releases=[]));self.assertEqual(waits,[121,10])
        answers[:]=[403]
        with self.assertRaisesRegex(ValueError,'refused'):c.fetch(c.FEED,lambda:False,open_=open_)
    def test_todo_counts_this_weeks_notices(self):
        self.assertIsNone(todo.summary(self.a)['contracts']);self.run_read(days=2);self.assertEqual(todo.summary(self.a)['contracts']['tenders'],2)

if __name__=='__main__':unittest.main()
