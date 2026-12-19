"""Offline checks for the To do page and the page's own layout."""
import re,sys,tempfile,unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import coverage,decisions,todo
from archive import Archive

M='https://council.test/ieListDocuments.aspx?MId='
D='https://council.test/ieDecisionDetails.aspx?ID='
NOW=datetime.now(timezone.utc)
def ago(days):return (NOW-timedelta(days=days)).isoformat()

def archive(tmp):
    a=Archive(tmp);soon=(NOW+timedelta(days=1)).date().isoformat()
    a.write_json('meeting_catalog.json',dict(created='',issues=[],meetings=[dict(url=M+'1',committee='Cabinet',label=soon,date=soon)]))
    return a

class TodoTests(unittest.TestCase):
    def test_new_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=todo.summary(Archive(tmp))
            self.assertEqual((d['known'],d['meetings'],d['next'],d['inbox'],d['news']['total']),(False,0,None,0,0))
            self.assertTrue(d['decisions']['due']);self.assertEqual(d['decisions']['last_read'],'')
    def test_meeting_leaves_the_list_once_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp);d=todo.summary(a)
            self.assertEqual((d['known'],d['meetings'],d['next']['committee']),(True,1,'Cabinet'))
            coverage.mark(a,M+'1');self.assertEqual(todo.summary(a)['meetings'],0)
    def test_register_due_after_a_few_days_or_when_notices_are_unread(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp);decisions.initialise(a)
            due=lambda:todo.summary(a)['decisions']
            with a.connect() as db:db.execute('INSERT INTO decision_lists VALUES(?,?,?,?)',(ago(1),'2026-01-01','2026-12-31',0))
            self.assertFalse(due()['due'])
            with a.connect() as db:db.execute("INSERT INTO decisions(url,number,title,first_seen) VALUES(?,1,'A',?)",(D+'1',ago(1)))
            self.assertTrue(due()['due']);self.assertEqual((due()['unread'],due()['new']),(1,1))
            with a.connect() as db:db.execute('UPDATE decisions SET missing_since=?',(ago(0),))   # gone, so not waiting to be read
            self.assertEqual((due()['due'],due()['unread'],due()['gone'],due()['gone_new']),(False,0,1,1))
            with a.connect() as db:db.execute('UPDATE decision_lists SET checked=?',(ago(4),))
            self.assertTrue(due()['due'])
    def test_no_register_on_other_systems(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp);a.profile=dict(a.profile,system='cmis');self.assertIsNone(todo.summary(a)['decisions'])
    def test_inbox_files_are_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=archive(tmp);(a.inbox/'Report.pdf').write_bytes(b'%PDF-1.4');self.assertEqual(todo.summary(a)['inbox'],1)

class PageTests(unittest.TestCase):
    page=(ROOT/'templates/index.html').read_text(encoding='utf-8')
    def test_every_control_the_script_uses_exists_once(self):
        ids=re.findall(r'\bid="([\w-]+)"',self.page)
        self.assertEqual(len(ids),len(set(ids)))
        self.assertEqual(set(re.findall(r"\$\('([\w-]+)'\)",self.page))-set(ids),set())
    def test_every_option_has_something_to_show(self):
        table=self.page[self.page.index('const SECTIONS='):];table=table[:table.index('};')]
        places={v+'/'+t for v,body in re.findall(r"^  (\w+):\['[^']+',\[(.*)\]\]",table,re.M) for t in re.findall(r"\['(\w+)',",body)}
        shown={p for x in re.findall(r'data-pane="([^"]+)"',self.page) for p in x.split()}
        self.assertEqual(len(places),28);self.assertEqual(places,shown)
        self.assertLessEqual(set(re.findall(r'data-go="([^"]+)"',self.page)),places)

if __name__=='__main__':unittest.main()
