import base64,json,sys,tempfile,unittest
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from archive import Archive
import browser_save,decisions,plans,todo

HOME='https://council.example.gov.uk/'
LIST=HOME+'mgDelegatedDecisions.aspx?RP=0&K=0&DS=1'
INDEX=HOME+'mgPlansHome.aspx?bcr=1'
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

def committee(name,*plan_rows):
    return f'''<h1 class="mgMainTitleTxt">Browse forward plans</h1><h2 class="mgSubTitleTxt">{name}, 2026</h2><ul  class="mgNonBulletTableList"  >{''.join(
      f'<li  class="mgTableEvenRow" ><a  href="mgListPlanItems.aspx?PlanId={n}&amp;RP=656" >{t}</a> {m}&nbsp;2026</li>' for n,t,m in plan_rows)}</ul>'''
def entry(n,title,due='25 Jan 2027',status='',restriction='Open&nbsp;  - ',published='01&#47;10&#47;2026',maker='Harbour Committee',word='Decision due'):
    return f'''<tr><td  class="mgItemNumberCell" ><p>1.</p></td><td ><p><a  class="mgPlanItemTitle"   href="mgIssueHistoryHome.aspx?IId={n}&amp;PlanId=473&amp;RPID=9"  title="x">{title}</a>  <span  class="mgExcitingHighlight" >New&#33;</span></p>
      <p class="mgClosePara" ><span   class="mgMainTxt"  >Decision maker:&nbsp;</span>
      {maker}</p><p class="mgClosePara" ><span   class="mgMainTxt"  >{word}:&nbsp;&nbsp;</span>
{due}</p><p class="mgClosePara" ><span  class="mgMainTxt"  >Lead officer:&nbsp;</span> A Officer</p>{f'<p class="mgClosePara" ><span  class="mgMainTxt"  >Decision status:&nbsp;</span><span  class="mgPlanItemInForce" >{status}</span></p>' if status else ''}
      <p><span  class="mgMainTxt"  >Notice of proposed decision first published: </span> {published}</p><p><span  class="mgMainTxt"  >Anticipated restriction: </span>{restriction}</p></td></tr>'''
def plan(n,title,*rows,ward='0',maker='Harbour Committee'):
    return f'''<h1  class="mgMainTitleTxt" >Forward plan</h1><h2 class="mgSubTitleTxt">{title}&nbsp;
(30&#47;11&#47;2026 to 01&#47;01&#47;2028, {maker})
</h2><ul class="mgActionList"><li><a  href="mgListPlans.aspx?RP=656&amp;RD=0" > View plan history</a></li><li><a  href="documents/l{n}/Printed plan {title}.pdf?T=4" title="x">Printed plan
      <span  class="mgFileSize" > PDF 204 KB</span> </a></li></ul><div class="mgContent"><form><input type="hidden" name="hPlanId"  value="{n}" />
      <select id="WardId" name="WardId" ><option  value="0"  {'selected="selected"' if ward=='0' else ''}  >(any)</option><option  value="A"  {'selected="selected"' if ward=='A' else ''}>All wards</option></select>
      <select id="DeptId" name="DeptId" ><option  value="0"  selected="selected"  >(any)</option></select><select id="ShowItems" name="ShowItems" ><option  value="All"  >All items</option></select></form>
      <table class="mgItemTable"  id="mgTable1"><tr><th scope="col">No.</th><th scope="col">Item</th></tr>{''.join(rows)}</table></div>'''

class PlanTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.a=archive(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def items(self,window='coming',**k):return plans.listing(self.a,window,today=TODAY,**k)['items']
    def numbers(self,window='coming',**k):return [x['number'] for x in self.items(window,**k)]
    def read(self,day,n,*rows,title=None,**k):return plans.record_plan(self.a,plan(n,title or f'Update - Harbour - {n} October 2026',*rows,**k),at(day))

    def test_forthcoming_list(self):
        got=plans.parse_list(page(row(58675,'Library strategy'),row(57905,'Dog control','Before 21/01/2028')),HOME)
        self.assertEqual(got[0],dict(number=58675,title='Library strategy',published='2026-12-17',urgent='',status='',due_text='15/01/2027',due='2027-01-15'))
        self.assertEqual((got[1]['due'],got[1]['due_text']),('2028-01-21','Before 21/01/2028'))
        for bad in(page(row(1,'A'),status='2'),page()):
            with self.assertRaises(ValueError):plans.record_list(self.a,bad,at(1))
        self.assertEqual(self.items('all'),[])
    def test_forthcoming_list_never_counts_items_as_gone(self):
        plans.record_list(self.a,page(row(1,'A'),row(2,'B')),at(1))
        r=plans.record_list(self.a,page(row(1,'A','12/03/2027')),at(8));self.assertEqual(r['changed'],['A'])
        self.assertEqual(self.numbers(),[2,1]);self.assertEqual(self.items('dropped'),[]);self.assertEqual(plans.listing(self.a)['last_read'],'')
    def test_plan_pages_are_read(self):
        home=plans.parse_home('<a  href="mgListPlans.aspx?RPId=656&amp;RD=0" >Harbour Committee</a><a href="x.aspx">Other</a>',HOME)
        self.assertEqual(home,[(HOME+'mgListPlans.aspx?RPId=656&RD=0','Harbour Committee')])
        self.assertEqual(plans.parse_committee(committee('Harbour Committee',(473,'Update','November')),HOME),('Harbour Committee',[dict(id=473,title='Update',period='November 2026')]))
        p=plans.parse_plan(plan(473,'Update - Harbour - 30 October 2026',entry(7,'Moorings',status='Recommendations Approved',restriction='Fully exempt&nbsp;  - <a  href="mgReasonsRestricted.aspx?OID=7&amp;OT=I">view reasons</a>',word='Decision'),entry(8,'Cranes','Before 21 Jan 2028')),HOME)
        self.assertEqual((p['id'],p['title'],p['committee'],p['whole']),(473,'Update - Harbour - 30 October 2026','Harbour Committee',True));self.assertIn('/documents/l473/',p['pdf'])
        self.assertEqual(p['items'][0],dict(number=7,title='Moorings',maker='Harbour Committee',due_text='25/01/2027',due='2027-01-25',officer='A Officer',status='Recommendations Approved',published='2026-10-01',restriction='Fully exempt'))
        self.assertEqual((p['items'][1]['due_text'],p['items'][1]['due'],p['items'][1]['restriction']),('Before 21/01/2028','2028-01-21','Open'))
        with self.assertRaisesRegex(ValueError,'did not look like'):plans.record_plan(self.a,'<h1>Access denied</h1>',at(1))
    def test_latest_plan_is_read_before_older_ones_and_again_later(self):
        for name,ids in(('Harbour Committee',(473,468,463)),('Audit',(470,450))):plans.record_committee(self.a,committee(name,*[(n,f'P{n}','May') for n in ids]),at(1))
        when=datetime(2026,12,1,9,tzinfo=timezone.utc);ids=lambda **k:[r['id'] for r in plans.plans_to_read(self.a,when=k.pop('when',when),**k)]
        self.assertEqual(ids(),[473,470,468,463,450]);self.assertEqual(ids(committee='Audit'),[470,450])
        with self.a.connect() as db:db.execute('UPDATE plan_docs SET read=?',(at(1),))
        self.assertEqual(ids(),[]);self.assertEqual(ids(when=when+timedelta(hours=2)),[473,470])
    def test_changes_within_a_live_plan(self):
        self.read(1,473,entry(7,'Moorings'),entry(8,'Cranes'))
        self.assertEqual(self.read(2,473,entry(7,'Moorings'),entry(8,'Cranes'))[1:],([],[],[]))
        p,added,removed,changed=self.read(3,473,entry(7,'Moorings','22 Mar 2027'),entry(9,'Late one'))
        self.assertEqual((added,removed,changed),(['Late one'],['Cranes'],['Moorings']))
        by={x['number']:x for x in self.items('all')}
        self.assertEqual([(c['field'],c['before'],c['after']) for c in by[7]['changes']],[('due date','25/01/2027','22/03/2027')])
        self.assertEqual((by[9]['plans'][0]['previous_check'],by[7]['plans'][0]['previous_check'],by[8]['plans'][0]['missing_since'],by[8]['state']),(at(2),'',at(3),'dropped'))
        self.assertEqual(self.read(4,473,entry(7,'Moorings','22 Mar 2027'),ward='A')[1:],([],[],[]))   # filtered: nothing taken as removed
    def test_dropped_decided_and_still_to_come(self):
        self.read(1,473,entry(7,'Moorings'),entry(1,'Agreed','30 Nov 2026',status='Recommendations Approved'))
        # Reading an older plan afterwards must not overwrite what the newer one said.
        self.read(2,468,entry(7,'Moorings','30 Nov 2026'),entry(5,'Quietly lost','30 Nov 2026'),entry(6,'Settled','30 Sep 2026',status='Information Only'))
        self.read(2,400,entry(50,'Other committee',maker='Audit'),maker='Audit')
        self.assertEqual((self.numbers(),self.numbers('dropped'),self.numbers('past')),([50,7],[5],[1,6]))
        m=next(x for x in self.items() if x['number']==7);self.assertEqual((m['due'],m['changes'],[p['due_text'] for p in m['plans']]),('2027-01-25',[],['25/01/2027','30/11/2026']))
        self.assertEqual((m['notice_days'],m['new']),(116,False))
        self.assertEqual((self.numbers(committee='Audit'),self.numbers('all',private=True)),([50],[]))
    def test_button_reads_plans_and_saves_the_printed_copy(self):
        r=browser_save.look(self.a,INDEX,'<a href="mgListPlans.aspx?RPId=656&amp;RD=0">Harbour Committee</a>')
        self.assertEqual((r['kind'],r['scope'],len(r['committees'])),('forwardplans','home',1))
        browser_save.forward_plans(self.a,r['committees'][0]['url'],committee('Harbour Committee',*[(n,f'Plan {n}','May') for n in range(1,25)]))
        nxt=browser_save.plans_next(self.a);self.assertEqual((len(nxt['plans']),nxt['remaining'],nxt['plans'][0]['title']),(20,4,'Plan 24'))
        url=nxt['plans'][0]['url'];html=plan(24,'Update - Harbour - 30 October 2026',entry(7,'Moorings'))
        got=browser_save.forward_plans(self.a,url,html);self.assertEqual((got['scope'],len(got['todo'])),('plan',1))
        pdf=base64.b64encode(b'%PDF-1.4 x').decode();s=browser_save.save_paper(self.a,'',got['todo'][0]['url'],got['todo'][0]['title'],pdf,plan_url=url)
        self.assertTrue((self.a.root/s['path']).is_file());self.assertEqual(browser_save.forward_plans(self.a,url,html)['todo'],[])
        with self.a.connect() as db:self.assertEqual(tuple(db.execute('SELECT title,committee,meeting FROM downloads').fetchone()),('Update - Harbour - 30 October 2026','Forward plans','30 October 2026'))
        with self.assertRaisesRegex(ValueError,'not linked'):browser_save.save_paper(self.a,'',HOME+'other.pdf','x',pdf,plan_url=url)
    def test_item_page(self):
        plans.record_list(self.a,page(row(7,'Harbour strategy')),at(1));url=HOME+'mgIssueHistoryHome.aspx?IId=7&Opt=0'
        doc='<ul><li><a href="documents/s1/Report.pdf">Report</a></li></ul>'
        got,result=plans.record_item(self.a,url,item(),at(2));self.assertEqual(result,'new')
        self.assertEqual((got['maker'],got['key_decision'],got['documents']),('Harbour Committee','No',[]))
        self.assertEqual(json.loads(got['other']),{'Summary':'To agree the moorings plan','Decision type':'Non-key','Decision status':'For Determination','Type of Report':'For Information','Decision due':'Before 21 Jan 2028 by Harbour Committee'})
        self.assertEqual(plans.parse_item(item().replace('Non-key','Key'),url)['key_decision'],'Yes');self.assertEqual(self.numbers(query='moorings'),[7])
        self.assertEqual(plans.record_item(self.a,url,item(),at(3))[1],'same')
        r=browser_save.look(self.a,url,item(docs=doc));self.assertEqual((r['kind'],r['result'],len(r['todo'])),('plan','changed',1))
        s=browser_save.save_paper(self.a,'',r['todo'][0]['url'],'Report',base64.b64encode(b'%PDF-1.4 x').decode(),plan_url=url);self.assertTrue((self.a.root/s['path']).is_file())
        with self.a.connect() as db:self.assertEqual(tuple(db.execute('SELECT committee,meeting FROM downloads').fetchone()),('Forward plans','due 2027-01-15 item 7'))
    def test_alert_entries_and_notices_join_by_number(self):
        with self.a.connect() as db:
            db.execute("INSERT INTO alert_items(message_id,received,kind,title,who,published,url) VALUES('m',?,'Published plan item','Old item','','2026-12-01',?)",(at(1),HOME+'mgIHH.aspx?IId=5&LLL=0'))
        self.assertEqual(self.numbers('alerts'),[5]);self.read(3,473,entry(5,'Old item'));self.assertEqual((self.numbers(),self.items()[0]['alerted']),([5],at(1)))
        notice='<a href="mgIssueHistoryHome.aspx?IId=5&amp;Opt=0">Find out more</a><h2 class="mgSubTitleTxt">Old item</h2><div class="mgContent"><p><span class="mgLabel">Decision Maker: </span>Director</p><p><span class="mgLabel">Date of decision: </span>10/12/2026</p></div>'
        browser_save.look(self.a,HOME+'ieDecisionDetails.aspx?ID=900',notice)
        self.assertEqual([d['number'] for d in self.items()[0]['decisions']],[900]);self.assertEqual(decisions.listing(self.a)['decisions'][0]['plan']['number'],5)
    def test_filters(self):
        self.read(1,473,entry(1,'Parks licence'),entry(2,'Budget',restriction='Part exempt - '))
        self.assertEqual((self.numbers(query='parks'),self.numbers(watch=['budget'],watched=True),self.numbers(private=True)),([1],[2],[2]))
    def test_todo_asks_only_once_started(self):
        self.assertEqual((todo.summary(self.a)['plans']['due'],todo.summary(self.a)['plans']['last_read']),(False,''))
        ago=lambda n:(datetime.now(timezone.utc)-timedelta(days=n)).isoformat();home='<a href="mgListPlans.aspx?RPId=656">Harbour</a>'
        plans.record_home(self.a,home,ago(8));self.assertTrue(todo.summary(self.a)['plans']['due'])
        plans.record_home(self.a,home,ago(0));self.assertFalse(todo.summary(self.a)['plans']['due'])
    def test_version_2_1_0_records_are_corrected(self):
        with self.a.connect() as db:
            db.execute("INSERT INTO plan_items(number,title,status,first_seen,previous_check,listed,missing_since) VALUES(3,'Wrongly gone','For Determination',?,?,?,?)",(at(1),at(1),at(1),at(2)));db.execute('INSERT INTO plan_checks VALUES(?,1)',(at(2),))
            for c in('restriction','officer','plan'):db.execute('ALTER TABLE plan_items DROP COLUMN '+c)
        plans.initialise(self.a);self.assertEqual((self.numbers(),self.items()[0]['status'],plans.listing(self.a)['last_read']),([3],'',''))

if __name__=='__main__':unittest.main()
