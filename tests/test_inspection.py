import sys,tempfile,unittest
from datetime import date
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import inspection,people

class Inspection(unittest.TestCase):
    def setUp(self):self.t=tempfile.TemporaryDirectory(ignore_cleanup_errors=True);self.s=people.Store(Path(self.t.name)/'p.sqlite3')
    def tearDown(self):self.t.cleanup()
    def save(self,**k):return inspection.change(self.s,'a',dict(what='save',title='Roof works',year='2026/27',ask='the invoices',**k))
    def test_financial_years(self):
        self.assertEqual([inspection.year_of(d) for d in ('2026-03-31','2026-04-01','2027-01-05','2099-05-01')],['2025/26','2026/27','2026/27','2099/00'])
        for bad in ('2026','2026/28',''):
            with self.assertRaises(ValueError):inspection.window(bad)
    def test_the_legal_deadline(self):
        w=inspection.window('2026/27',date(2026,12,20));self.assertEqual((w['opens'],w['closes'],w['state'],w['known']),('2027-07-01','2027-08-11','ahead',False))
        self.assertEqual(inspection.window('2026/27',date(2027,5,1))['state'],'due');self.assertEqual(inspection.window('2025/26',date(2026,12,20))['state'],'closed')
        self.assertEqual(inspection.window('2028/29',date(2026,12,20))['opens'],'2029-06-01')      # the later rule ends with 2027/28
    def test_the_councils_own_dates_win(self):
        inspection.change(self.s,'a',dict(what='dates',year='2026/27',opens='2027-06-02',closes='2027-07-13'));w=inspection.show(self.s,'a',date(2027,6,10))['years']
        y=[x for x in w if x['year']=='2026/27'][0];self.assertEqual((y['state'],y['closes']),('open','2027-07-13'))
        with self.assertRaises(ValueError):inspection.change(self.s,'a',dict(what='dates',year='2026/27',opens='2027-06-02'))
    def test_items_are_kept_by_council_and_not_repeated(self):
        first=self.save();self.assertTrue(first['added']);self.assertFalse(self.save()['added']);self.assertEqual(inspection.show(self.s,'b')['items'],[])
        self.save(id=first['id'],status='received',answer='Two invoices');self.assertEqual(inspection.show(self.s,'a')['items'][0]['answer'],'Two invoices')
        with self.assertRaises(ValueError):inspection.change(self.s,'b',dict(what='save',title='x',year='2026/27',id=first['id']))
        with self.assertRaises(ValueError):self.save(status='lost')
        inspection.change(self.s,'a',dict(what='delete',id=first['id']));self.assertEqual(inspection.show(self.s,'a')['items'],[])
    def test_the_request_lists_what_is_still_to_ask_for(self):
        self.save(why='My private reason',supplier='Acme Roofing',amount='£1,200.50',day='2026-11-05',source='Transaction 101');inspection.change(self.s,'a',dict(what='save',title='Already sent',year='2026/27',status='asked'))
        t=inspection.letter(self.s,'a','Anytown Council','2026/27')
        self.assertIn('1. Roof works (Acme Roofing; £1,200.50; 5 November 2026; Transaction 101)',t);self.assertIn('section 26',t);self.assertNotIn('Already sent',t);self.assertNotIn('private reason',t)
        with self.assertRaises(ValueError):inspection.letter(self.s,'a','Anytown Council','2025/26')
    def test_the_day_sets_the_year(self):
        inspection.change(self.s,'a',dict(what='save',title='x',day='2026-02-01'));self.assertEqual(inspection.show(self.s,'a')['items'][0]['year'],'2025/26')

if __name__=='__main__':unittest.main()
