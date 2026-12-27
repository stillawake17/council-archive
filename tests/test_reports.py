import io,json,sys,tempfile,unittest,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import reports,spending,people
from archive import Archive

CSV='''Company,Body Name,Name,amount ,Pay Date,Transaction Number,Description 1,Description 2,Description 3
Anytown Council,x,Acme Roofing Ltd,"£1,200.50",05/11/2026,101,Repairs,Parks,Millpond Hall roof
Anytown Council,x,Acme Roofing Ltd,"£1,200.50",05/11/2026,101,Repairs,Parks,Millpond Hall roof
Anytown Council,x,Other Supplies Limited,-£40.00,06/11/2026,102,Stationery,Offices,General
,,,"£2,361.00",,,,,
'''
COVER='''Committee Report
KEY DECISION OR FOR INFORMATION: Key decision over £500k
COMMITTEE: Parks Committee
DATE: 3 March 2025
TITLE: The future of Millpond Hall
Officer presenting the report: Robin Sample Job title: Head of Parks
Proposal origin: BCC Staff
Purpose of Report:
To review how Millpond Hall is run and consider proposals for its future use by residents.
Evidence Base
1. Millpond Hall costs the council £250,000 a year to run and needs a new roof before winter. The grant funding deadline for Millpond Hall is 30 March 2025 and officers advise acting now.
'''
MINUTES='''7 Parks Performance

The Committee considered a report on performance across all parks and open spaces, and asked several questions about staffing, about mowing and about the reporting of litter in the summer months of the year.
RESOLVED: To note the report.

Use of Community
Buildings

The Committee considered a report about community buildings. A member said Millpond Hall was well used by local groups and schools in the area.
RESOLVED: That under section 100A the public be excluded from the meeting.
RESOLVED (5 for, 3 against): 1. To approve the closure of one wing.
8 The future of Millpond Hall

The Committee considered a report about Millpond Hall.
RESOLVED (6 for, 2 against): 1. To authorise the Executive Director, in consultation with the Chair, to seek a buyer for Millpond Hall.
9 Work Programme

Noted.
'''
SHEET='''(a) Subject: Millpond Hall opening hours
(agenda item 5)
(b) Ward: Citywide
(d) Decision taken
The Committee RESOLVED:
To approve shorter opening hours.
Note:
The report included a second recommendation: That the Committee authorises the Executive Director to change them again. A decision on recommendation 2 was not reached.
'''

def book(rows):
    """A small .xlsx with a title row above the headings."""
    cell=lambda c,r,v:f'<c r="{c}{r}" t="inlineStr"><is><t>{v}</t></is></c>'
    body=''.join(f'<row r="{i}">'+''.join(cell('ABCDEFGH'[j],i,v) for j,v in enumerate(r))+'</row>' for i,r in enumerate(rows,1))
    f=io.BytesIO()
    with zipfile.ZipFile(f,'w') as z:z.writestr('xl/worksheets/sheet1.xml',f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{body}</sheetData></worksheet>')
    return f.getvalue()
CARD=book([['Purchase Card Spend'],['Transaction Date','Cost Centre Name','Cardholder Directorate','Supplier Details (Beneficiary) ','Nature of Expenditure','Gross Amount Including VAT','Merchant Category','Expenditure group (SERCOP)'],
    ['02/07/2025','Millpond Hall','Growth','Corner Shop','Equipment','19.309999999999999','5999 - Shops','Supplies'],['02/07/2025','Millpond Hall','Growth','Corner Shop','Equipment','19.309999999999999','5999 - Shops','Supplies']])

class Reports(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(ignore_cleanup_errors=True);root=Path(self.t.name);self.a=Archive(root);self.store=people.Store(root/'p.sqlite3')
    def tearDown(self):self.t.cleanup()
    def paper(self,n,title,committee,meeting,*pages):
        with self.a.connect() as db:
            db.execute('INSERT INTO docs(id,path,title,committee,meeting,url,page_count) VALUES(?,?,?,?,?,?,?)',(n,f'{n}.pdf',title,committee,meeting,f'https://example.org/{n}',len(pages)))
            for i,b in enumerate(pages,1):db.execute('INSERT INTO pages VALUES(?,?,?,?)',(n,i,title,b))
    def fill(self):
        self.paper(1,'The future of Millpond Hall PDF 200 KB','Parks Committee','3 Mar 2025 2.00 pm',COVER)
        self.paper(2,'Printed decisions made / minutes PDF 90 KB','Parks Committee','3 Mar 2025 2.00 pm',MINUTES)
        self.paper(3,'Printed decisions PDF 90 KB','Parks Committee','7 Apr 2025 2.00 pm',SHEET)
        self.paper(4,'Public forum statements','Full Council','1 May 2024 2.00 pm','A resident asked <b>why</b> Millpond Hall was closed at weekends during the summer.')
    def make(self,q='Millpond Hall',**k):return reports.make(self.store,self.a,'anytown','Anytown Council',q,today='2026-12-20',**k)
    def test_files_are_read_once_and_totals_left_out(self):
        r=spending.add(self.a,CSV.encode('cp1252'),'nov.csv');self.assertEqual((r['added'],r['skipped']),(3,1))
        again=spending.add(self.a,CSV.encode(),'nov revised.csv');self.assertEqual((again['added'],again['repeated']),(0,3))
        c=spending.add(self.a,CARD,'card.xlsx');self.assertEqual(c['added'],2)
        self.assertEqual([(s['card'],s['n'],s['files']) for s in spending.summary(self.a)],[(0,3,1),(1,2,1)])
        found=spending.matching(self.a,reports._pattern(['millpond hall']));self.assertEqual(sum(p['pence'] for p in found),2*120050+2*1931)
        self.assertEqual(spending.suppliers(self.a)['other supplies']['pence'],-4000)
    def test_searching_payments(self):
        spending.add(self.a,CSV.encode(),'nov.csv');r=spending.search(self.a,'acme "millpond hall"');self.assertEqual((r['total'],r['pence']),(2,240100));self.assertEqual(spending.search(self.a,'102')['total'],1);self.assertEqual(spending.search(self.a,'100%')['total'],0)
        self.assertEqual(spending.search(self.a,'acme',start='2026-12-01')['total'],0)
    def test_a_file_that_is_not_spending_is_refused(self):
        with self.assertRaises(ValueError):spending.add(self.a,b'a,b\n1,2\n','x.csv')
    def test_the_dashboard_download_matches_the_council_file(self):
        spending.add(self.a,CSV.encode(),'nov.csv')
        mine='\ufeffSupplier,Supplier as published,Amount (£),Payment date,Transaction,Expense type,Service,Project,Flagged as,Source file,Source row\r\nOther Supplies Ltd,Other Supplies Limited,-40.00,06/11/2026,102,Stationery,Offices,General,,nov.csv,4\r\n'
        self.assertEqual(spending.add(self.a,mine.encode(),'mine.csv')['added'],0)
    def test_collecting_reads_each_file_once_and_stays_on_the_site(self):
        page='<a href="/files/documents/1-nov">November</a><a href="/about">About</a>';asked=[]
        def fetch(url,site):asked.append(url);return page.encode() if url.endswith('/list') else CSV.encode()
        go=lambda:spending.collect(self.a,['https://www.example.org/list'],fetch=fetch,pause=0)
        self.assertEqual(go()['added'],3);self.assertEqual(go()['read'],0);self.assertEqual(asked.count('https://www.example.org/files/documents/1-nov'),1)
        with self.assertRaises(ValueError):spending._fetch('https://elsewhere.example/x','www.example.org')
        self.assertEqual(spending.pages({'meetings_url':'https://notbristol.gov.uk/'}),());self.assertEqual(len(spending.pages({'meetings_url':'https://democracy.bristol.gov.uk/x'})),2)
    def test_every_report_has_the_same_sections(self):
        import re
        empty=self.make('Nowhere Lane');self.fill();spending.add(self.a,CSV.encode(),'nov.csv');full=self.make()
        heads=lambda h:re.findall(r'<h2>([^<]+)</h2>',h)
        self.assertEqual(heads(empty),heads(full));self.assertEqual(len(heads(full)),len(reports.SECTIONS));self.assertIn('No committee outcome',empty);self.assertIn('payments have not been checked',empty)
    def test_outcomes_come_from_the_right_item(self):
        self.fill();items=reports.gather(self.store,self.a,'anytown','Anytown Council','Millpond Hall')['minutes']
        self.assertEqual([(m['heading'],m['category']) for m in items],[('The future of Millpond Hall','committee_officer'),('Millpond Hall opening hours','committee')])
    def test_what_was_said_in_passing_is_not_a_decision(self):
        self.fill();d=reports.gather(self.store,self.a,'anytown','Anytown Council','Millpond Hall')
        self.assertTrue(any('well used by local groups' in s['words'] for s in d['said']))
    def test_noting_is_not_deciding_and_procedure_is_skipped(self):
        self.assertEqual(reports._category('x','RESOLVED: To note the report and the approved budget.'),'information')
        self.assertEqual(reports._category('x','RESOLVED – That the actions underway be noted.'),'information')
        self.assertEqual(reports._category('x','RESOLVED: 1. To note the report. 2. To approve the plan.'),'committee')
        self.assertIn('approve the closure',reports._resolution(MINUTES.split('Use of Community')[1].split('8 The')[0]))
    def test_cover_sheet_money_and_origin(self):
        self.fill();d=reports.gather(self.store,self.a,'anytown','Anytown Council','Millpond Hall');c=d['covers'][0]
        self.assertEqual((c['origin'],c['officer'],c['job']),('BCC Staff','Robin Sample','Head of Parks'));self.assertTrue(c['purpose'].startswith('To review how'));self.assertIn('£250,000',d['money'][0]['figures'])
        self.assertIn('grant funding deadline',reports.render(d).split('id="origin"')[1].split('</section>')[0])
    def test_council_text_cannot_add_markup(self):
        self.fill();self.assertNotIn('<b>why</b>',self.make());self.assertNotIn('<script',self.make('Hall <script>x</script>'))
    def test_links_to_the_users_copies_are_left_out_of_a_saved_report(self):
        self.fill();self.assertIn('/pdf/anytown/',self.make());self.assertNotIn('/pdf/',self.make(local=False));self.assertNotIn('data-ask',self.make(local=False))
    def test_a_name_written_as_one_word_is_found(self):
        self.paper(9,'Budget','Cabinet','1 Feb 2025','The Millpondhall roof was repaired.');self.assertEqual(len(reports._papers(self.a,['Millpond Hall'],'','')[0]),1)
    def test_nothing_found_says_so_and_suggests_spellings(self):
        for i in range(3):self.paper(20+i,'Repairs','Cabinet','1 Feb 2025','Millpond Hall roof maintenance was agreed.')
        d=reports.gather(self.store,self.a,'anytown','Anytown Council','Milpond Hall maintance');self.assertFalse(d['found']);self.assertEqual(d['suggest'],['Millpond Hall maintenance'])
        page=reports.render(d);self.assertIn('Nothing in this archive matches',page);self.assertIn('Millpond Hall maintenance',page)
        self.assertNotIn('Nothing in this archive',self.make('Millpond Hall'));self.assertEqual(reports.gather(self.store,self.a,'anytown','Anytown Council','Qqzz Thing')['suggest'],[])
    def test_dates_and_names(self):
        self.fill();self.assertIn('Full Council',self.make());self.assertNotIn('Full Council',self.make(start='2025-01-01'))
        self.assertEqual(reports.terms('Bottle Yard, TBY2, bottle yard'),['Bottle Yard','TBY2'])
        for bad in ('',' , ','ab'):
            with self.assertRaises(ValueError):reports.terms(bad)
        with self.assertRaises(ValueError):self.make(start='2026-01-01',end='2025-01-01')

if __name__=='__main__':unittest.main()
