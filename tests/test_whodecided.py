"""Offline checks for the Who decided? sample. The wording follows real notices and minutes; every name and scheme is invented."""
import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import decisions,people,plans,whodecided as w
from archive import Archive

MINUTES='''Harbour City Council
5 March 2025 at 2.00 pm
1 Welcome and Introductions
The Chair welcomed everyone.
2 Public Forum
Number Name Subject
01 A Resident Cranes
02 B Resident Cranes
3 Crane Repair Programme
The Committee considered a report. Points raised:
1. The cranes are old.
4. A member asked about cost.
The Committee RESOLVED: (unanimous vote in favour)
1. To approve the crane repair programme.
2. To authorise the Executive Director Growth, in consultation with the
Chair of the Quay Policy Committee, to award the contract.
4 Period 8 Finance outturn report
The Committee for Quay noted the Performance progress report.
5 Quay Strategy
The Committee RESOLVED: To note the consultation and approve the Quay Strategy.
6 Dredging
At the conclusion of the discussion, the Chair moved the report recommendations.
Meeting ended at 16:43
CHAIR ______'''

def notice(**k):return dict(dict(title='T',purpose='P',decision='D',alternatives=''),**k)
def item(**k):return dict(dict(title='T',status=''),**k)

class ReadingTests(unittest.TestCase):
    def officer(self,text):return w.officer(notice(decision=text))[0]
    def test_officer_notices(self):
        for text,want in(
            ('At its meeting of 7 November 2023 Cabinet authorised the Executive Director to agree the terms.','committee_officer'),
            ('Key decision approved by Quay and Docks Committee 9th May 2025 giving delegated authority to the Executive Director to take the decision.','committee_officer'),
            ('This was agreed by Full Council in February 2026.','committee_officer'),
            ('To transfer the budget, as per a decision taken in consultation with the Chair of the Quay Committee.','officer_councillor'),
            ('The Cabinet Member for Docks has been consulted.','officer_councillor'),
            ('To award the contract to the highest scoring bidder.','officer'),
            ('Once terms are agreed the decision will be brought to the Policy Committee for approval.','officer'),
            ('Officers consulted staff members and residents.','officer')):self.assertEqual(self.officer(text),want,text)
        self.assertEqual(w.officer(notice(purpose='',decision=''))[0],'unclear')
        self.assertIn('Cabinet authorised',w.officer(notice(decision='First part. Cabinet authorised the Director to act. Last part.'))[2])
    def test_the_item_is_found_in_the_minutes(self):
        part=w.section(MINUTES,'Crane Repair Programme');self.assertTrue(part.startswith('3 Crane'));self.assertIn('award the contract',part);self.assertNotIn('Period 8',part)
        self.assertTrue(w.section(MINUTES,'Finance report update').startswith('4 Period 8'));self.assertEqual(w.section(MINUTES,'Library Opening Hours'),'')
        self.assertNotIn('CHAIR',w.section(MINUTES,'Dredging'))
    def test_committee_outcomes(self):
        say=lambda title,status='':w.committee(item(title=title,status=status),w.section(MINUTES,title))[0]
        self.assertEqual([say(t) for t in('Crane Repair Programme','Finance report update','Quay Strategy','Dredging','Library Opening Hours')],['committee_officer','information','committee','unclear','not_taken'])
        self.assertEqual(say('Library Opening Hours','Recommendations Approved'),'unclear')      # the council says approved, but nothing shows what
        self.assertEqual(w.committee(item(status='Recommendations Approved'),'',False)[0],'unclear')
        for text,want in(('RESOLVED: 1. That the revised policy is approved by the Committee.','committee'),('RESOLVED: To note the report.','information'),('RESOLVED: To note performance, including measures to be implemented by services.','information'),('The Committee for Docks:\n1. Approved the fares.\n2. Authorised the Executive Director to decide objections.','committee_officer'),
                         ('REOLVED; That the Committee:\n1.Noted the assurance report.','information')):self.assertEqual(w.committee(item(),text)[0],want,text)

class SampleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);(root/'a').mkdir();self.a=Archive(root/'a');decisions.initialise(self.a);plans.initialise(self.a);self.store=people.Store(root/'people.sqlite3')
        with self.a.connect() as db:
            for n in range(1,81):db.execute("INSERT INTO decisions(url,number,title,decided,published,decision,key_decision) VALUES(?,?,?,'2025-03-01','2025-03-05',?,'No')",(f'u{n}',n,f'Notice {n}','To award the contract.' if n%2 else 'Cabinet authorised this.'))
            db.execute("INSERT INTO decisions(url,number,title) VALUES('u99',99,'Unread')")
            for n,(t,s,due) in enumerate([('Crane Repair Programme','','2025-03-05'),('Quay Strategy','','2025-03-05'),('Dropped','Abandoned','2025-03-05'),('To come','','2999-01-01'),('Later','','2025-06-01')],1):db.execute("INSERT INTO plan_items(number,url,title,status,due,maker) VALUES(?,?,?,?,?,'Quay Policy Committee')",(n,f'i{n}',t,s,due))
            for title,text in(('Printed draft minutes PDF 1 KB','3 Crane Repair Programme\nRESOLVED: To note it.'),('Printed decisions made / minutes PDF 2 KB',MINUTES)):
                i=db.execute("INSERT INTO docs VALUES(NULL,?,?,'Quay Policy Committee','5 Mar 2025 2.00 pm','','1:1',1,'')",(title+'.pdf',title)).lastrowid;db.execute('INSERT INTO pages VALUES(?,1,?,?)',(i,title,text))
    def tearDown(self):self.tmp.cleanup()
    def show(self):return w.show(self.store,self.a,'harbour')
    def answer(self,r,category,s,**k):w.change(self.store,self.a,'harbour',dict(dict(what='answer',sample=s,place=r['place'],category=category,suggested=r['suggested']),**k))
    def test_drawing(self):
        d=self.show();self.assertIsNone(d['sample']);self.assertEqual((d['start'],d['available']),('2025-03-05',dict(officer=0,committee=3,unread=1)))
        with self.assertRaises(ValueError):w.change(self.store,self.a,'harbour',dict(what='draw',start='01/01/2030'))
        w.draw(self.store,self.a,'harbour','01/01/2025','',seed=5);d=self.show();self.assertEqual((d['sample']['officer_total'],d['sample']['committee_total'],len(d['items'])),(80,3,53))
        self.assertNotIn('Dropped',[r['title'] for r in d['items']]);self.assertNotIn('To come',[r['title'] for r in d['items']])
        w.draw(self.store,self.a,'harbour','01/01/2025','',seed=5);self.assertEqual([r['ref'] for r in self.show()['items']],[r['ref'] for r in d['items']])     # the number printed beside a sample draws it again
        self.assertIsNone(w.show(self.store,self.a,'other')['sample'])
    def test_approved_minutes_are_used_and_linked(self):
        w.draw(self.store,self.a,'harbour','2025','',seed=1);r={r['title']:r for r in self.show()['items']};c=r['Crane Repair Programme'];self.assertEqual((c['suggested'],c['doc']['page']),('committee_officer',1));self.assertIn('award the contract',c['words'])
        self.assertEqual((r['Later']['suggested'],r['Later']['doc']),('unclear',None));self.assertIn('no minutes',r['Later']['why'])
    def test_only_the_users_answers_count(self):
        s=w.draw(self.store,self.a,'harbour','2025','',seed=1);items=self.show()['items'];self.assertEqual(self.show()['results']['answered'],0)
        officers=[r for r in items if r['kind']=='officer']
        for r in officers[:20]:self.answer(r,'officer',s)
        x=self.show()['results'];k=x['kinds']['officer'];same=sum(r['suggested']=='officer' for r in officers[:20]);self.assertEqual((x['answered'],x['agreed'],k['counts']['officer']['n']),(20,same,20));self.assertGreaterEqual(k['counts']['officer']['low'],60);self.assertEqual(k['counts']['officer']['high'],80)
        self.answer(officers[0],'committee_officer',s,note=' seen ',suggested='changed');r=next(r for r in self.show()['items'] if r['place']==officers[0]['place']);self.assertEqual((r['answer'],r['note'],r['was_suggested']),('committee_officer','seen',officers[0]['suggested']))
        for bad in(dict(category='mayor'),dict(place=999),dict(sample=77)):
            with self.assertRaises(ValueError):w.change(self.store,self.a,'harbour',dict(dict(what='answer',sample=s,place=1,category='officer'),**bad))
        self.answer(officers[0],'',s);self.assertEqual(self.show()['results']['answered'],19)
        w.draw(self.store,self.a,'harbour','2025','');self.assertEqual(self.show()['results']['answered'],0)
        with self.store.connect() as db:self.assertEqual(db.execute('SELECT count(*) FROM decided_answers WHERE sample=?',(s,)).fetchone()[0],19)     # earlier work is kept
    def test_ranges(self):
        self.assertEqual(w.interval(0,0),(0,1));lo,hi=w.interval(25,50);self.assertAlmostEqual(lo,.366,2);self.assertAlmostEqual(hi,.634,2);self.assertEqual(w.interval(0,50)[0],0);self.assertGreater(w.interval(0,50)[1],.05)

if __name__=='__main__':unittest.main()
