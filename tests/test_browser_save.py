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
