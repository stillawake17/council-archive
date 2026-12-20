"""Offline checks for searching every council at once. All names and papers are invented."""
import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import across
from archive import Archive

class AcrossTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.archives={};self.profiles={}
        for k,n,system in(('harbour','Harbour City Council','moderngov'),('moor','Moor Council','cmis'),('dale','Dale Council','moderngov')):
            (Path(self.tmp.name)/k).mkdir();a=self.archives[k]=Archive(Path(self.tmp.name)/k);a.profile=dict(a.profile,name=n,system=system);self.profiles[k]=dict(id=k,name=n,system=system)
    def tearDown(self):self.tmp.cleanup()
    def paper(self,key,title,meeting,text):
        with self.archives[key].connect() as db:
            i=db.execute('INSERT INTO docs VALUES(NULL,?,?,?,?,?,?,?,?)',(title+'.pdf',title,'Cabinet',meeting,'','1:1',1,'')).lastrowid;db.execute('INSERT INTO pages VALUES(?,?,?,?)',(i,1,title,text))
    def titles(self,*args,**k):return [r['title'] for r in across.papers(self.profiles,self.archives,*args,**k)['results']]
    def test_papers_from_each_council_are_labelled_and_counted(self):
        for n in range(3):self.paper('harbour',f'H{n}',f'{n+1} May 2026','dredging the dock')
        self.paper('moor','M0','2 Jun 2026','dredging');self.paper('moor','M1','','dredging')
        r=across.papers(self.profiles,self.archives,'dredging');self.assertEqual(r['total'],5);self.assertEqual({x['council_name'] for x in r['results'][:2]},{'Harbour City Council','Moor Council'})     # best of each in turn
        self.assertEqual([(c['name'],c['held'],c['total']) for c in r['councils']],[('Harbour City Council',3,3),('Moor Council',2,2),('Dale Council',0,0)])
        self.assertEqual(self.titles('dredging',sort='newest'),['M0','H2','H1','H0','M1']);self.assertEqual(self.titles('dredging',sort='oldest'),['H0','H1','H2','M0','M1'])
        self.assertEqual(self.titles('dredging',sort='newest',date_from='2026-05-02',date_to='2026-05-31'),['H2','H1'])
    def test_pages_do_not_repeat_or_lose_papers(self):
        for n in range(40):self.paper('harbour',f'H{n}','1 May 2026','dock')
        for n in range(25):self.paper('moor',f'M{n}','1 May 2026','dock')
        for sort in('relevance','newest'):
            seen=self.titles('dock',sort=sort)+self.titles('dock',30,sort=sort)+self.titles('dock',60,sort=sort);self.assertEqual((len(seen),len(set(seen))),(65,65),sort)
    def test_a_wrong_date_is_reported_and_a_missing_archive_is_named(self):
        with self.assertRaises(ValueError):across.papers(self.profiles,self.archives,'x',date_from='2026-06-01',date_to='2026-05-01')
        self.paper('harbour','H','1 May 2026','dock');del self.archives['moor'];r=across.papers(self.profiles,self.archives,'dock');self.assertEqual(r['total'],1);self.assertIn('not available',r['councils'][1]['problem'])
    def test_decisions_and_contracts(self):
        for k,day in(('harbour','2026-05-01'),('dale','2026-06-01')):
            with self.archives[k].connect() as db:
                db.execute("INSERT INTO decisions(url,number,title,published,decision,first_seen,key_decision,decided,listed_date,maker,status,call_in,purpose,alternatives) VALUES(?,1,'Dock works',?,'dock','x','','','','','','','','')",('https://x.example/'+k,day))
        import decisions
        r=across.decisions(self.profiles,self.archives,'dock',1);self.assertEqual((r['total'],[x['council'] for x in r['decisions']],[c['id'] for c in r['councils']]),(2,['dale'],['harbour','dale']))     # newest first; no register on other systems
        self.assertEqual(across.contracts(self.profiles,self.archives,'dock',5)['total'],0);self.assertEqual(across.plans(self.profiles,self.archives,'dock',5)['items'],[])

if __name__=='__main__':unittest.main()
