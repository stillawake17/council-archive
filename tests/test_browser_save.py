"""Offline checks for papers saved from a meeting page open in the user's own browser (the Chrome button)."""
import base64,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import browser_save, coverage
from archive import Archive

SITE='https://democracy.council.test/'
PROFILE=dict(id='test',name='Test Council',system='moderngov',meetings_url=SITE+'ieDocHome.aspx?bcr=1')
KNOWN=SITE+'ieListDocuments.aspx?CId=677&MId=12523&Ver=4'
OPENED=SITE+'ieListDocuments.aspx?CId=677&MId=12523'          # the same meeting, as Chrome shows it
PDF=b'%PDF-1.4\n%test\n'

def page(heading='Finance Sub-Committee - Wednesday, 9th December, 2026 2.00 pm',extra=''):
    return f'''<html><body><h1>Agenda and minutes</h1><h2 class="mgSubTitleTxt">{heading}</h2>
    <a href="documents/s1/Budget report.pdf">Budget report PDF 120 KB</a>
    <a href="mgAi.aspx?ID=5">View the full list of documents for item 5.</a>
    <a href="https://elsewhere.test/other.pdf">Other site</a>{extra}</body></html>'''

ITEM='<html><body><a href="documents/s2/Appendix A.pdf">Appendix A PDF 40 KB</a><a href="documents/s1/Budget report.pdf">Budget report</a></body></html>'

def archive(tmp,catalog=True):
    a=Archive(tmp,PROFILE)
    if catalog:a.write_json('meeting_catalog.json',dict(created='',issues=[],meetings=[
        dict(url=KNOWN,committee='Finance Sub-Committee',label='9 Dec 2026 2.00 pm',date='2026-12-09')]))
    return a

class BrowserSaveTests(unittest.TestCase):
    def test_heading(self):
        self.assertEqual(browser_save.heading(page()),('Finance Sub-Committee','9 Dec 2026 2.00 pm','2026-12-09'))
        self.assertEqual(browser_save.heading(page('Planning Committee B - Wednesday, 25th November, 2026 6.00 pm, CANCELLED'))[1],'25 Nov 2026 6.00 pm')
        self.assertIsNone(browser_save.heading('<h2 class="mgSubTitleTxt">Something else</h2>'))

    def test_council_for(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp)
            self.assertEqual(browser_save.council_for(OPENED,{'test':a}),'test')
            self.assertIsNone(browser_save.council_for('https://other.test/ieListDocuments.aspx?MId=1',{'test':a}))

    def test_look_matches_known_meeting_and_lists_item_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=browser_save.look(archive(tmp),OPENED,page())
            self.assertEqual(r['meeting']['url'],KNOWN)
            self.assertEqual(r['item_pages'],[SITE+'mgAi.aspx?ID=5'])

    def test_unknown_meeting_read_from_heading(self):
        with tempfile.TemporaryDirectory() as tmp:
            m=browser_save.look(archive(tmp,catalog=False),OPENED,page())['meeting']
            self.assertEqual((m['committee'],m['label'],m['date']),('Finance Sub-Committee','9 Dec 2026 2.00 pm','2026-12-09'))

    def test_not_a_meeting_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):browser_save.look(archive(tmp),SITE+'mgCommitteeDetails.aspx?ID=1',page())

    def test_record_then_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp)
            r=browser_save.record(a,OPENED,page(),{SITE+'mgAi.aspx?ID=5':ITEM})
            urls=[p['url'] for p in r['todo']]
            self.assertEqual(urls,[SITE+'documents/s1/Budget%20report.pdf',SITE+'documents/s2/Appendix%20A.pdf'] if '%20' in urls[0] else
                             [SITE+'documents/s1/Budget report.pdf',SITE+'documents/s2/Appendix A.pdf'])
            self.assertEqual((r['listed'],r['already'],r['first']),(2,0,True))
            checks,counts=a.meeting_stats()
            self.assertIn(KNOWN,checks)                                  # the visit counts as a read of the page
            s=browser_save.save_paper(a,KNOWN,urls[0],'Budget report',base64.b64encode(PDF).decode())
            self.assertFalse(s['existing']);self.assertTrue((a.root/s['path']).read_bytes().startswith(b'%PDF-'))
            again=browser_save.save_paper(a,KNOWN,urls[0],'Budget report',base64.b64encode(PDF).decode())
            self.assertTrue(again['existing'])
            r=browser_save.record(a,OPENED,page(),{SITE+'mgAi.aspx?ID=5':ITEM})
            self.assertEqual((len(r['todo']),r['already'],r['first']),(1,1,False))

    def test_save_refuses_non_pdf_and_unlisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp);r=browser_save.record(a,OPENED,page(),{})
            with self.assertRaises(ValueError):browser_save.save_paper(a,KNOWN,r['todo'][0]['url'],'x',base64.b64encode(b'<html>').decode())
            with self.assertRaises(ValueError):browser_save.save_paper(a,KNOWN,SITE+'documents/s9/secret.pdf','x',base64.b64encode(PDF).decode())

    def test_cancelled_page_marked(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp)
            r=browser_save.record(a,OPENED,page('Finance Sub-Committee - Wednesday, 9th December, 2026 2.00 pm, CANCELLED'),{})
            self.assertEqual(r['cancelled'],'cancelled')
            with a.connect() as db:
                self.assertEqual(db.execute('SELECT reason,source FROM coverage_marks WHERE meeting_url=?',(KNOWN,)).fetchone()[:],('cancelled','page'))

    def test_incomplete_read_does_not_flag_removals(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp)
            browser_save.record(a,OPENED,page(),{SITE+'mgAi.aspx?ID=5':ITEM})
            r=browser_save.record(a,OPENED,page(),{},failed=1)          # item list not read this time
            self.assertEqual(r['removed'],0)

if __name__=='__main__':unittest.main()

# ---- Officer decisions ----
DPAGES=Path(__file__).resolve().parent/'pages'/'decisions'
BRISTOL='https://democracy.bristol.gov.uk/'
BPROFILE=dict(id='bristol',name='Bristol City Council',system='moderngov',meetings_url=BRISTOL+'ieDocHome.aspx?bcr=1')
REGISTER=BRISTOL+'mgListOfficerDecisions.aspx?FULL=1&BAM=0&K=0&DM=0&Next=true&DR=01%2f09%2f2026-26%2f11%2f2026'
def dpage(name):return (DPAGES/name).read_text(encoding='utf-8')

class DecisionButtonTests(unittest.TestCase):
    def test_kind(self):
        self.assertEqual(browser_save.kind(BRISTOL+'ieDecisionDetails.aspx?Id=3530&LLL=0'),'notice')
        self.assertEqual(browser_save.kind(REGISTER),'register')
        self.assertEqual(browser_save.kind(OPENED),'meeting')

    def test_notice_recorded_and_attachment_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Archive(tmp,BPROFILE)
            r=browser_save.look(a,BRISTOL+'ieDecisionDetails.aspx?Id=3522&LLL=0',dpage('bristol-decision-3522.html'))
            self.assertEqual((r['kind'],r['result'],r['notice']['url']),('notice','new',BRISTOL+'ieDecisionDetails.aspx?ID=3522'))
            self.assertEqual(len(r['todo']),1)
            s=browser_save.save_paper(a,'',r['todo'][0]['url'],r['todo'][0]['title'],base64.b64encode(PDF).decode(),notice_url=r['notice']['url'])
            self.assertFalse(s['existing'])
            with a.connect() as db:
                row=db.execute('SELECT committee,meeting FROM downloads WHERE url=?',(r['todo'][0]['url'],)).fetchone()
                self.assertEqual(row['committee'],'Officer decisions');self.assertIn('decision 3522',row['meeting'])
            again=browser_save.notice(a,BRISTOL+'ieDecisionDetails.aspx?ID=3522',dpage('bristol-decision-3522.html'))
            self.assertEqual((again['result'],again['todo'],again['already']),('same',[],1))
            with self.assertRaises(ValueError):   # a PDF the notice does not link to
                browser_save.save_paper(a,'',BRISTOL+'documents/s1/other.pdf','x',base64.b64encode(PDF).decode(),notice_url=r['notice']['url'])

    def test_register_lists_and_offers_unread(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Archive(tmp,BPROFILE)
            r=browser_save.look(a,REGISTER,dpage('bristol-officer-decisions.html'))
            self.assertEqual(r['kind'],'register');self.assertEqual(r['listed'],13);self.assertEqual(r['new'],13)
            self.assertEqual(len(r['notices']),13);self.assertEqual(r['remaining'],0)
            browser_save.notice(a,BRISTOL+'ieDecisionDetails.aspx?ID=3528',dpage('bristol-decision-3528.html'))
            with a.connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM decision_lists").fetchone()[0],1)   # date range read from the address
                self.assertTrue(db.execute("SELECT read FROM decisions WHERE number=3528").fetchone()[0])

    def test_register_names_notices_no_longer_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Archive(tmp,BPROFILE);url=BRISTOL+'ieDecisionDetails.aspx?ID=1'
            first=browser_save.look(a,REGISTER,dpage('bristol-officer-decisions.html'));self.assertEqual(first['gone'],[])
            with a.connect() as db:
                day=db.execute('SELECT max(listed_date) FROM decisions').fetchone()[0]
                db.execute("INSERT INTO decisions(url,number,title,published,first_seen) VALUES(?,1,'Withdrawn notice',?,'x')",(url,day))
            r=browser_save.look(a,REGISTER,dpage('bristol-officer-decisions.html'))
            self.assertEqual((r['missing'],r['gone']),(1,[dict(number=1,title='Withdrawn notice',url=url,read=False)]))
            again=browser_save.look(a,REGISTER,dpage('bristol-officer-decisions.html'))   # only newly missing notices are named
            self.assertEqual((again['missing'],again['gone']),(0,[]))

    def test_register_without_range_records_without_flagging_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Archive(tmp,BPROFILE)
            r=browser_save.look(a,BRISTOL+'mgListOfficerDecisions.aspx',dpage('bristol-officer-decisions.html'))
            self.assertEqual((r['listed'],r['missing']),(13,0))

    def test_notice_page_rejected_on_register_address(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):browser_save.look(Archive(tmp,BPROFILE),REGISTER,dpage('bristol-decision-3528.html'))
