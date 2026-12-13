"""Offline checks for the collection coverage report."""
import sys,tempfile,unittest
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import coverage
from archive import Archive
from problems import IssueList

M='https://council.test/ieListDocuments.aspx?MId='
TODAY=date(2026,12,13)

def archive(tmp):
    a=Archive(tmp)
    a.write_json('meeting_catalog.json',dict(created='',issues=[],meetings=[
        dict(url=M+'1',committee='Cabinet',label='14 Dec 2026 2.00 pm',date='2026-12-14'),          # due 4 Dec
        dict(url=M+'2',committee='Audit Committee',label='15 Dec 2026 10.00 am',date='2026-12-15'),   # due 7 Dec
        dict(url=M+'3',committee='Cabinet',label='25 Jan 2027 2.00 pm',date='2027-01-25'),           # not due yet
        dict(url=M+'4',committee='Licensing',label='10 Dec 2026 10.00 am',date='2026-12-10'),
        dict(url=M+'5',committee='Cabinet',label='1 Jun 2026 2.00 pm',date='2026-06-01')]))           # outside the window
    return a

def status(a):return {m['url'][-1]:m for m in coverage.report(a,today=TODAY)['meetings']}

class CoverageTests(unittest.TestCase):
    def test_statuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp)
            a.record_observation(M+'1','Cabinet','14 Dec 2026',[('https://council.test/a.pdf','A')],'<html></html>','2026-12-05T10:00:00+00:00')
            a.record_observation(M+'2','Audit Committee','15 Dec 2026',[('https://council.test/b.pdf','B')],'<html></html>','2026-12-01T10:00:00+00:00')
            s=status(a)
            self.assertEqual(set(s),{'1','2','3','4'})
            self.assertEqual(s['1']['status'],'done')                 # read after its 4 Dec deadline
            self.assertEqual(s['2']['status'],'needs')                # read only before its deadline
            self.assertIn('before the papers were due',s['2']['why'])
            self.assertEqual(s['3']['status'],'not_due')
            self.assertEqual((s['4']['status'],s['4']['why']),('needs','Never read or filed.'))
            r=coverage.report(a,today=TODAY)
            self.assertEqual([m['url'][-1] for m in r['meetings']][:2],['4','2'])   # soonest meeting first
            self.assertEqual(r['counts'],dict(needs=2,not_due=1,done=1,cancelled=0))
            cab=next(c for c in r['committees'] if c['name']=='Cabinet');self.assertEqual((cab['done'],cab['not_due']),(1,1))
    def test_alert_after_read_and_refusal(self):
        import alerts
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp)
            a.record_observation(M+'1','Cabinet','14 Dec 2026',[],'<html></html>','2026-12-05T10:00:00+00:00')
            with a.connect() as db:db.execute("INSERT INTO alert_items VALUES('m1','2026-12-09T21:06:00+00:00','Supplemental report published','Late extra','Cabinet','2026-12-09','14:00','x','https://council.test/mgAi.aspx?id=9',?)",(M+'1',))
            f=IssueList(a);f.append(M+'1: HTTP 403')
            s=status(a)['1']
            self.assertEqual(s['status'],'needs');self.assertIn('1 email alert',s['why']);self.assertIn('refused',s['why'])
            coverage.mark(a,M+'1')                                    # you checked it yourself afterwards
            self.assertEqual(status(a)['1']['status'],'done')
    def test_papers_filed_by_hand_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp);folder=Path(tmp)/'data'/'raw_documents'/'Audit Committee'/'2026-12-15';folder.mkdir(parents=True)
            (folder/'Report.pdf').write_bytes(b'%PDF-1.4 x')
            a.index(lambda m:None,only=['data/raw_documents/Audit Committee/2026-12-15/Report.pdf'])
            s=status(a)['2']
            self.assertEqual((s['status'],s['filed'],s['saved']),('done',1,1))

HEADING='<h2 class="mgSubTitleTxt"><a href="mgCommitteeDetails.aspx?ID=141" title="Link to Planning Committee B">Planning Committee B - Wednesday, 25th November, 2026 6.00 pm, CANCELLED</a></h2>'

class CancelledTests(unittest.TestCase):
    def test_reading_the_heading(self):
        self.assertEqual(coverage.cancelled('<html>'+HEADING+'<p>No documents are available for this meeting</p></html>'),'cancelled')
        self.assertEqual(coverage.cancelled(HEADING.replace('CANCELLED','POSTPONED')),'postponed')
        self.assertEqual(coverage.cancelled(HEADING.replace(', CANCELLED','')),'')
        self.assertEqual(coverage.cancelled('<h2 class="mgSubTitleTxt">Review of cancelled contracts, Cabinet</h2>'),'')
    def test_marking_by_you_and_by_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp)
            coverage.mark(a,M+'4','cancelled')
            s=status(a)['4'];self.assertEqual(s['status'],'cancelled');self.assertIn('by you',s['why'])
            r=coverage.report(a,today=TODAY);self.assertEqual(r['counts']['cancelled'],1);self.assertEqual(r['counts']['needs'],2)
            coverage.mark(a,M+'4','checked','page')                   # a page reading never overrides your note
            self.assertEqual(status(a)['4']['status'],'cancelled')
            coverage.mark(a,M+'4','clear');self.assertEqual(status(a)['4']['status'],'needs')
            coverage.mark(a,M+'4','cancelled','page');self.assertIn('meeting page said CANCELLED',status(a)['4']['why'])
    def test_saved_meeting_page_in_the_inbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp)
            (a.inbox/'ModernGov - bristol.gov.uk.html').write_text('<html>'+HEADING+'</html>',encoding='utf-8')
            self.assertEqual([f['name'] for f in a.inbox_files()],['ModernGov - bristol.gov.uk.html'])
            r=a.file_inbox(['ModernGov - bristol.gov.uk.html'],'Licensing',M+'4','10 Dec 2026','2026-12-10')
            self.assertEqual((r['pages'],r['cancelled'],r['moved']),(1,'cancelled',[]))
            self.assertTrue((Path(tmp)/'data/raw_documents/Licensing/2026-12-10/ModernGov - bristol.gov.uk.html').is_file())
            self.assertEqual(status(a)['4']['status'],'cancelled')

if __name__=='__main__':unittest.main()
