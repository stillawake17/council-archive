"""Offline checks for councillors and their parties. Every name here is invented; the list layout follows the real one."""
import sys,tempfile,unittest,urllib.error
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import councillors as c,people
from archive import Archive

HEAD='Council,"Ward Name","Councillor Name","Next Election","Party Name","Electoral Commission Party Code"\n'
TODAY=date(2024,12,1)
LISTS={2021:[('Robin Vale','Labour Party','2024-05-02'),('Kit Marlow','Liberal Democrats','2024-05-02'),('Christopher Pike','Conservative and Unionist','2024-05-02')],
       2022:[('Robin Vale','Labour Party','2024-05-02'),('Kit Marlow','Independent / Other','2024-05-02'),('Christopher Pike','Conservative and Unionist','2024-05-02')],
       2023:[('Robin Vale','Green Party (E&W)','2024-05-02'),('Kit Marlow','Liberal Democrats','2024-05-02'),('Christopher Pike','Conservative and Unionist','2024-05-02')],
       2024:[('Robin Vale','Green Party (E&W)','2028-05-04'),('Kit Marlow','Labour Party','2028-05-04')]}
def body(year):
    rows=LISTS.get(year,[]);return(HEAD+''.join(f'Harbour,"Quay Ward","{n}",{e},"{p}",PP1\n' for n,p,e in rows)+'Harbourshire,Far,"Someone Else",2025-05-01,"Labour Party",PP53\nHarbour,"Empty Ward",Vacant,2024-05-02,Vacant,\n').encode()

class CouncillorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);(root/'a').mkdir();self.a=Archive(root/'a');self.a.profile=dict(self.a.profile,name='Harbour City Council')
        self.store=people.Store(root/'people.sqlite3');self.profiles=dict(harbour=dict(name='Harbour City Council'));self.n=0;self.asked=[]
    def tearDown(self):self.tmp.cleanup()
    def get(self,year):self.asked.append(year);return body(year)
    def read(self):return c.read(self.store,self.profiles,self.get,TODAY,pause=0)
    def show(self,**k):return {r['name']:r for r in c.listing(self.store,self.a,'harbour',**k)['councillors']}
    def paper(self,meeting,text):
        self.n+=1
        with self.a.connect() as db:
            i=db.execute('INSERT INTO docs VALUES(NULL,?,?,?,?,?,?,?,?)',(f'{self.n}.pdf','Minutes','Cabinet',meeting,'',str(self.n)+':1',1,'')).lastrowid;db.execute('INSERT INTO pages VALUES(?,1,?,?)',(i,'Minutes',text))
    def add(self,**k):c.change(self.store,dict(dict(what='member',council='harbour',source='Minutes'),**k))

    def test_council_names(self):
        for a,b in(('Bristol City Council','Bristol'),('London Borough of Hounslow','Hounslow'),('Gloucestershire County Council','Gloucestershire'),('Isle of Wight Council','Isle of Wight'),('Stratford-on-Avon District Council','Stratford-on-Avon')):self.assertEqual(c.place(a),c.place(b))
        self.assertNotEqual(c.place('Gloucestershire County Council'),c.place('Gloucester'));self.assertNotEqual(c.place('South Gloucestershire'),c.place('Gloucestershire'))
    def test_only_this_councils_rows_are_kept_and_years_are_asked_for_once(self):
        self.assertEqual(self.read()['problems'],[]);self.assertEqual(self.asked,list(range(2016,2025)));self.read();self.assertEqual(len(self.asked),9)
        self.assertEqual(set(self.show(former=True)),{'Robin Vale','Kit Marlow','Christopher Pike'});self.assertEqual(set(self.show()),{'Robin Vale','Kit Marlow'})
        self.assertEqual(c.years(date(2025,5,20))[-1],2024)     # the new list is not out until after the elections
        self.profiles['shire']=dict(name='Harbourshire County Council');self.read();self.assertEqual(len(self.asked),18)
        with self.store.connect() as db:self.assertEqual({r[0] for r in db.execute("SELECT name FROM member_entries WHERE council='shire'")},{'Someone Else'})
    def test_a_failed_or_changed_list_is_reported_and_asked_for_again(self):
        def get(y):
            if y==2022:raise urllib.error.HTTPError('u',503,'x',{},None)
            return b'Name,Party\nA,B\n' if y==2023 else body(y)
        r=c.read(self.store,self.profiles,get,TODAY,pause=0);self.assertEqual(len(r['problems']),2);self.assertIn('503',r['problems'][0]);self.assertIn('layout',r['problems'][1]);self.assertEqual(c.missing(self.store,'harbour',TODAY),[2022,2023])
    def test_a_change_is_dated_only_between_lists(self):
        self.read();h=self.show()['Robin Vale'];self.assertTrue(h['moved']);self.assertEqual((h['party'],h['unsteady'],h['years']),('Green',False,[2021,2024]))
        self.assertEqual([(s['party'],s['after'][:4],s['first'][:4],s['midterm'],s['exact']) for s in h['history']],[('Labour','','2021',None,''),('Green','2022','2023',True,'')])
        k=self.show()['Kit Marlow'];self.assertTrue(k['unsteady']);self.assertEqual([(s['party'],s['midterm']) for s in k['history']],[('Liberal Democrat',None),('Independent or other',True),('Liberal Democrat',True),('Labour',False)])
        self.assertEqual(set(self.show(changed=True,former=True)),{'Robin Vale','Kit Marlow'});self.assertEqual(set(self.show(party='Green')),{'Robin Vale'})
    def test_a_date_the_user_adds_replaces_the_guess(self):
        self.read();self.add(name='Robin Vale',party='Green',day='14/11/2022');h=self.show()['Robin Vale'];self.assertEqual([(s['party'],s['exact'],s['last'][:4]) for s in h['history']],[('Labour','','2022'),('Green','2022-11-14','2024')])
        hist=c._records(self.store,'harbour')[0];hist=next(r['history'] for r in hist if r['name']=='Robin Vale')
        self.assertEqual([c.at(hist,d,'2024-05-15',True) for d in('2022-11-13','2022-11-14','2024-11-01','2020-01-01')],[('Labour',True),('Green',True),('Green when last listed, May 2024',False),('',False)])
        c.change(self.store,dict(what='memberdelete',id=h['changes'][0]['id']));self.assertEqual(self.show()['Robin Vale']['history'][1]['exact'],'')
        for bad in(dict(party=''),dict(day=''),dict(source=''),dict(day='soon')):
            with self.assertRaises(ValueError):self.add(**dict(dict(name='Robin Vale',party='Green',day='2022'),**bad))
    def test_joining_and_leaving(self):
        self.read();self.add(name='Wren Holt',ward='Dock',party='Reform UK',day='10/2024');self.add(name='Robin Vale',party=c.LEFT,day='01/09/2024')
        now=self.show();self.assertEqual(set(now),{'Kit Marlow','Wren Holt'});self.assertEqual((now['Wren Holt']['ward'],now['Wren Holt']['party']),('Dock','Reform UK'))
        gone=self.show(former=True)['Robin Vale'];self.assertEqual((gone['party'],gone['current']),('Green',False))
        h=next(r['history'] for r in c._records(self.store,'harbour')[0] if r['name']=='Robin Vale');self.assertEqual([c.at(h,d,'2024-05-15',False)[0] for d in('2024-08-01','2024-10-01')],['Green',''])
    def test_party_in_the_months_after_a_councillor_was_last_listed(self):
        self.read();h=next(r['history'] for r in c._records(self.store,'harbour')[0] if r['name']=='Christopher Pike')
        self.assertEqual([c.at(h,d,'2024-05-15',False) for d in('2023-01-10','2024-01-29','2024-05-02','2024-11-01')],[('Conservative',True),('Conservative when last listed, May 2023',False),('',False),('',False)])
    def test_party_at_the_time_in_search_results(self):
        self.read();self.add(name='Robin Vale',party='Green',day='11/2022')
        for d in('6 Jul 2021','15 Nov 2022','6 Dec 2022','2 Jul 2024'):self.paper(d,'Councillor Robin Vale spoke about cranes')
        self.paper('15 Nov 2023','Cllr Kit Marlow and cranes');r=self.a.search('cranes',sort='oldest',body=True)['results'];c.annotate(self.store,'harbour',r,self.a)
        self.assertEqual([[(x['party'],x['sure']) for x in d['councillors']] for d in r],[[('Labour',True)],[('changed from Labour to Green around this time',False)],[('Green',True)],[('changed from Liberal Democrat to Labour between May 2023 and May 2024',False)],[('Green when last listed, May 2024',False)]])
        self.assertNotIn('body',self.a.search('cranes')['results'][0])
    def test_party_printed_in_papers(self):
        self.assertEqual(c.parties_in('Cllr Robin Vale (Green), Councillor Kit Marlow, Lib Dem; Cllr Wren Holt (KCP)'),{('Robin Vale','Green'),('Kit Marlow','Liberal Democrat'),('Wren Holt','Knowle Community Party')})
        self.assertEqual(c.parties_in('Cllr Robin Vale, Green Spaces lead. Cllr Kit Marlow (Chair)'),set())
        self.read()
        for d in('7 Jan 2020','4 Feb 2020'):self.paper(d,'Cllr Chris Pike (Con)')
        self.paper('3 Mar 2020','Cllr Chris Pike spoke');p=self.show(former=True)['Christopher Pike'];self.assertEqual((p['also'],p['papers'],[(t['party'],t['docs'],t['first']) for t in p['printed']]),(['Chris Pike'],3,[('Conservative',2,'2020-01-07')]))
    def test_known_councillors_are_not_suggested_as_officers(self):
        for d in('7 Jan 2024','4 Feb 2024'):self.paper(d,'Robin Vale, Director of Place')
        names=lambda:[s['name'] for s in people.suggestions(self.store,self.a,'harbour')];self.assertEqual(names(),['Robin Vale']);self.read();self.assertEqual(names(),[])
        for n in range(8):self.paper(f'{n+1} Mar 2024','Robin Vale, Director of Place')
        self.assertEqual(names(),['Robin Vale'])     # an officer who shares a councillor's name

if __name__=='__main__':unittest.main()
