import json,sys,tempfile,unittest
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from archive import Archive
import browser_save,decisions,plans,todo

HOME='https://council.example.gov.uk/'
LIST=HOME+'mgDelegatedDecisions.aspx?RP=0&K=0&DS=1'
TODAY=date(2026,12,17)
at=lambda n:f'2026-12-{n:02d}T09:00:00+00:00'

def archive(tmp):return Archive(tmp,dict(id='t',name='Test Council',system='moderngov',meetings_url=HOME+'mgListCommittees.aspx?bcr=1'))
def row(n,title,due='15/01/2027',published='17/12/2026',status='For&nbsp;Determination'):
    e=lambda s:s.replace('/','&#47;')
    return f'<tr><td><a  href="mgIssueHistoryHome.aspx?IId={n}&amp;Opt=0"  title="Link&#32;to&#32;{title}">{title}</a></td><td>{e(published)}</td><td  class="mgMainTxt" ></td><td>{status}</td><td>{e(due)}</td></tr></tr>'
def page(*rows,status='1',maker='0',contains='',key='',span='04&#47;12&#47;2026&#32;-&#32;18&#47;12&#47;2026'):
    opt=lambda v,label,chosen:f'<option {"selected=\'selected\'" if v==chosen else ""}  value="{v}">{label}</option>'
    return f'''<div class="mgContent"><form><input type="text" id="DateRange" name="DateRange" size="27" value="{span}" />
      <select id="DecMaker" name="DecMaker">{opt('0','Any',maker)}{opt('656C','Harbour Committee',maker)}</select>
      <select size="1" id="DecStatus" name="DecStatus">{opt('0','Any',status)}{opt('1','Forthcoming decisions',status)}{opt('2','Published',status)}</select>
      <input type="text" name="TitleContains" id="TitleContains"  style='width:350px'  value="{contains}" /><input type="checkbox" name="KeyDec" id="KeyDec" value="1" {key} /></form>
      <table class="mgTabTable tablesorter"><thead class='mgFilterHeaderRow'><tr><th abbr='Title' scope='col'>Title<!--Pending Key Decisions--></th>
      <th abbr='Published'>Notice published<!--Date Made/Published--></th><th class='filter-select' abbr="Urgent">Urgent&#63;</th><th abbr='Applies'>Status<!--Date Decision Applies--></th><th abbr='Due'>Decision due</th></tr></thead>
      <tbody>{''.join(rows)}</tbody></table></div>'''
def item(title='Harbour strategy',docs=''):
    # Laid out as Bristol's pages are: no footer block, and the site's side menu follows the item.
    return f'''<div class="mgHeader"><h1  class="mgMainTitleTxt" >Issue details</h1></div><div class="mgSubTitle" ><h2 class="mgSubTitleTxt">{title}</h2></div>
      <div class="mgContent" ><div class='mgTabArea'><div class="mgTabs" ><ul><li><a href="mgIssueHistoryChronology.aspx?IId=7&amp;Opt=2">Issue History</a></li></ul></div></div>
      <div class="mgDetailsBlock"><div class="mgWordPara"><p class="MsoNormal">To agree the&nbsp;moorings
      plan<br /></p></div><div class="mgFieldGroup"><p><span  class="mgLabel" >Decision type: </span>Non-key</p>
      <p><span  class="mgLabel" >Decision status: </span><span >For Determination</span></p><p><span  class="mgLabel" >Type of Report: </span>For Information&#59;</p>
      <p><span  class="mgLabel" >Decision due: </span>Before 21 Jan 2028 by Harbour Committee </p></div>{docs}</div></div>
      <p>&nbsp;</p><input type="hidden" value="false" id="hidIsExtLinkNewWindow"/><div class="side"><p><span class="mgLabel">Not this: </span>x</p><a href="guide.pdf">Not this</a></div>'''

class PlanTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.a=archive(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def read(self,day,*rows,**k):return plans.record_list(self.a,page(*rows,**k),at(day),TODAY)
    def items(self,window='listed',**k):return plans.listing(self.a,window,**k)['items']

    def test_list_is_read_by_its_headings(self):
        got=plans.parse_list(page(row(58675,'Library strategy'),row(57905,'Dog control','Before 21/01/2028')),HOME)
        self.assertEqual(got[0],dict(number=58675,title='Library strategy',published='2026-12-17',urgent='',status='For Determination',due_text='15/01/2027',due='2027-01-15'))
        self.assertEqual((got[1]['due'],got[1]['due_text']),('2028-01-21','Before 21/01/2028'))
    def test_what_the_page_shows(self):
        for k,want in [({},'all'),(dict(status='2'),'other'),(dict(maker='656C'),'some'),(dict(contains='park'),'some'),(dict(key='checked'),'some'),(dict(span='18/12/2026 - 01/01/2027'),'some')]:
            self.assertEqual(plans.showing(page(row(1,'A'),**k),TODAY),want,k)
        with self.assertRaisesRegex(ValueError,'not set to show'):self.read(1,row(1,'A'),status='2')
        with self.assertRaisesRegex(ValueError,'No forthcoming'):self.read(1)
        self.assertEqual(self.items('all'),[])
    def test_new_changed_gone_and_back(self):
        first=self.read(1,row(1,'A'),row(2,'B'))
        self.assertEqual((first['first'],first['new'],first['listed']),(True,[],2))
        r=self.read(8,row(1,'A','12/03/2027'),row(3,'C'))
        self.assertEqual((r['new'],r['changed'],r['gone']),(['C'],['A'],['B']))
        a,c=sorted(self.items(),key=lambda x:x['number'])
        self.assertEqual([(x['field'],x['before'],x['after']) for x in a['changes']],[('due date','15/01/2027','12/03/2027')])
        self.assertEqual((a['previous_check'],c['previous_check'],c['first_seen']),('',at(1),at(8)))
        self.assertEqual([(x['number'],x['missing_since']) for x in self.items('gone')],[(2,at(8))])
        self.read(9,row(1,'A','12/03/2027'),row(2,'B'),row(3,'C'));self.assertEqual(self.items('gone'),[])
    def test_filtered_page_is_not_a_check(self):
        self.read(1,row(1,'A'),row(2,'B'))
        r=self.read(2,row(1,'A'),row(4,'D'),contains='a')
        self.assertEqual((r['complete'],r['gone']),(False,[]));self.assertEqual(len(self.items()),3)
        self.assertEqual(next(x for x in self.items() if x['number']==4)['previous_check'],'')
        self.assertEqual(plans.listing(self.a)['last_read'],at(1))
    def test_item_page(self):
        self.read(1,row(7,'Harbour strategy'));url=HOME+'mgIssueHistoryHome.aspx?IId=7&Opt=0'
        doc='<ul><li><a href="documents/s1/Report.pdf">Report</a></li></ul>'
        got,result=plans.record_item(self.a,url,item(),at(2));self.assertEqual(result,'new')
        self.assertEqual((got['maker'],got['key_decision'],got['documents']),('Harbour Committee','No',[]))
        self.assertEqual(json.loads(got['other']),{'Summary':'To agree the moorings plan','Decision type':'Non-key','Decision status':'For Determination','Type of Report':'For Information','Decision due':'Before 21 Jan 2028 by Harbour Committee'})
        self.assertEqual(plans.parse_item(item().replace('Non-key','Key'),url)['key_decision'],'Yes')
        self.assertEqual([x['number'] for x in self.items(query='moorings')],[7])
        self.assertEqual(plans.record_item(self.a,url,item(),at(3))[1],'same')
        r=browser_save.look(self.a,url,item(docs=doc));self.assertEqual((r['kind'],r['result'],len(r['todo'])),('plan','changed',1))
        import base64
        s=browser_save.save_paper(self.a,'',r['todo'][0]['url'],'Report',base64.b64encode(b'%PDF-1.4 x').decode(),plan_url=url)
        self.assertTrue((self.a.root/s['path']).is_file())
        with self.a.connect() as db:self.assertEqual(tuple(db.execute('SELECT committee,meeting FROM downloads').fetchone()),('Forthcoming decisions','due 2027-01-15 item 7'))
        with self.assertRaisesRegex(ValueError,'not linked'):browser_save.save_paper(self.a,'',HOME+'other.pdf','x',base64.b64encode(b'%PDF-').decode(),plan_url=url)
        with self.assertRaisesRegex(ValueError,'did not look like'):plans.record_item(self.a,url,'<h1>Access denied</h1>',at(4))
    def test_reading_order_and_button_routes(self):
        rows=[row(n,f'Item {n}',f'{n:02d}/02/2027') for n in range(1,24)]+[row(99,'Ashton Court','01/12/2027')]
        span=f'{date.today()-timedelta(days=2):%d/%m/%Y} - {date.today()+timedelta(days=9):%d/%m/%Y}'
        r=browser_save.look(self.a,LIST,page(*rows,span=span),('ashton court',))
        self.assertEqual((r['kind'],len(r['items']),r['remaining'],r['items'][0]['title'],r['items'][1]['title']),('plans',20,4,'Ashton Court','Item 1'))
        with self.assertRaisesRegex(ValueError,'Forthcoming'):browser_save.look(self.a,HOME+'mgPlansHome.aspx?bcr=1','<html></html>')
    def test_alert_entries_and_notices_join_by_number(self):
        with self.a.connect() as db:
            db.execute("INSERT INTO alert_items(message_id,received,kind,title,who,published,url) VALUES('m',?,'Published plan item','Old item','','2026-12-01',?)",(at(1),HOME+'mgIHH.aspx?IId=5&LLL=0'))
        self.assertEqual([x['title'] for x in self.items('alerts')],['Old item'])
        r=self.read(3,row(5,'Old item'));self.assertEqual(r['new'],[]);self.assertEqual(self.items()[0]['alerted'],at(1))
        notice='<a href="mgIssueHistoryHome.aspx?IId=5&amp;Opt=0">Find out more</a><h2 class="mgSubTitleTxt">Old item</h2><div class="mgContent"><p><span class="mgLabel">Decision Maker: </span>Director</p><p><span class="mgLabel">Date of decision: </span>10/12/2026</p></div>'
        browser_save.look(self.a,HOME+'ieDecisionDetails.aspx?ID=900',notice)
        self.assertEqual([d['number'] for d in self.items()[0]['decisions']],[900])
        self.assertEqual(decisions.listing(self.a)['decisions'][0]['plan']['number'],5)
    def test_search_and_watch_words(self):
        self.read(1,row(1,'Parks licence'),row(2,'Budget'))
        self.assertEqual([x['number'] for x in self.items(query='parks')],[1]);self.assertEqual([x['number'] for x in self.items(watch=['budget'],watched=True)],[2])
    def test_todo_asks_only_once_started(self):
        self.assertFalse(todo.summary(self.a)['plans']['due'])
        now=datetime.now(timezone.utc);plans.record_list(self.a,page(row(1,'A')),(now-timedelta(days=8)).isoformat(),TODAY)
        self.assertTrue(todo.summary(self.a)['plans']['due'])
        plans.record_list(self.a,page(row(1,'A'),row(2,'B')),now.isoformat(),TODAY)
        with self.a.connect() as db:db.execute('UPDATE plan_items SET read=?',(now.isoformat(),))
        d=todo.summary(self.a)['plans'];self.assertEqual((d['due'],d['new'],d['unread']),(False,1,0))

if __name__=='__main__':unittest.main()
