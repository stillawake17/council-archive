"""Offline checks for reading ModernGov 'New Items of Interest' email alerts. The sample follows the layout of real
Bristol alerts, with the subscriber's details replaced."""
import json,sys,tempfile,unittest
from email.message import EmailMessage
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import alerts,late
from archive import Archive

SITE='https://Democracy.Bristol.gov.uk/'
ITEMS=[('Thursday, 3rd December, 2026, 2.00 pm - Report published: Barton House, Homes and Housing Delivery Policy Committee.','mgAi.aspx?id=47535&LLL=0'),
       ('Thursday, 3rd December, 2026, 2.36 pm - Supplemental report published: South Bristol Liveable Neighbourhood, Transport &amp; Connectivity Policy Committee.','mgAi.aspx?id=46313&LLL=0'),
       ('Monday, 7th December, 2026, 9.05 am - Report published: Ward budgets, Area Committee 5: Lockleaze, Hillfields, Eastville, and Frome Vale.','mgAi.aspx?id=47600&LLL=0'),
       ('Thursday, 3rd December, 2026 - Published decision: South Bristol Cemetery Expansion – Award of Contract, Executive Director: Growth and Regeneration.','ieDecisionDetails.aspx?Id=3561&LLL=0'),
       ('Thursday, 3rd December, 2026, 12.12 pm - Published decision: Trading With Schools Cyber Attack – Technology Recovery Support, Director: Education, Inclusion and Skills.','ieDecisionDetails.aspx?Id=3559&LLL=0'),
       ('Thursday, 3rd December, 2026, 1.00 pm - Report published: Something elsewhere, Cabinet.','https://democracy.example.gov.uk/mgAi.aspx?id=1')]

def sample(items=ITEMS,date='Thu, 03 Dec 2026 21:06:10 +0000',msgid='<alert-1@moderngov.co.uk>'):
    def url(u):return u if u.startswith('http') else SITE+u
    plain='Dear Subscriber,\n\nThe following new published items may be of interest to you\n\n'+''.join(
        '______________________________________________________________________\n\n'+t.replace('&amp;','&')+'\n\nThis item matches your subscribed Ward "(All Wards)"\n\n You can view this item using the link:\n'+url(u)+'\n\n' for t,u in items)
    html='<html><body><p>Dear Subscriber,</p><hr/>'+''.join(f"<p> {t}</p><p><a href='{url(u).replace('&','&amp;')}'>View this item on the web site</a></p><hr/>" for t,u in items)+'</body></html>'
    m=EmailMessage();m['Subject']='New Items of Interest from Bristol City Council';m['From']='Bristol City Council <Bristol@moderngov.co.uk>'
    m['To']='subscriber@example.org';m['Date']=date;m['Message-ID']=msgid
    m.set_content(plain);m.add_alternative(html,subtype='html')
    return m.as_bytes()

def archive(tmp):
    p=dict(id='bristol',name='Bristol City Council',system='moderngov',meetings_url='https://democracy.bristol.gov.uk/ieDocHome.aspx?bcr=1')
    a=Archive(tmp,p);m='https://democracy.bristol.gov.uk/ieListDocuments.aspx?MId='
    a.write_json('meeting_catalog.json',dict(created='',issues=[],meetings=[
        dict(url=m+'1',committee='Homes and Housing Delivery Policy Committee',label='11 Dec 2026 10.00 am',date='2026-12-11'),
        dict(url=m+'2',committee='Homes and Housing Delivery Policy Committee',label='12 Feb 2027 10.00 am',date='2027-02-12'),
        dict(url=m+'3',committee='Transport & Connectivity Policy Committee',label='3 Dec 2026 4.30 pm',date='2026-12-03'),
        dict(url=m+'4',committee='Area Committee 5: Lockleaze, Hillfields, Eastville, and Frome Vale',label='10 Dec 2026 6.00 pm',date='2026-12-10')]))
    return a,m

class ParseTests(unittest.TestCase):
    def test_parse(self):
        a=alerts.parse(sample())
        self.assertEqual(a['received'],'2026-12-03T21:06:10+00:00');self.assertEqual(len(a['items']),6)
        first=a['items'][0]
        self.assertEqual((first['published'],first['clock'],first['kind']),('2026-12-03','14:00','Report published'))
        self.assertEqual(first['url'],SITE+'mgAi.aspx?id=47535&LLL=0')
        self.assertEqual(a['items'][3]['clock'],'')                       # some lines carry no time
        self.assertIsNone(alerts.parse(sample().replace(b'New Items of Interest',b'Your weekly newsletter')))
    def test_html_only_alert(self):
        m=EmailMessage();m['Subject']='New Items of Interest from Bristol City Council';m['Date']='Thu, 03 Dec 2026 21:06:10 +0000'
        m.set_content("<p> Thursday, 3rd December, 2026, 2.00 pm - Report published: Barton House, Homes and Housing Delivery Policy Committee.</p><p><a href='"+SITE+"mgAi.aspx?id=47535&amp;LLL=0'>View</a></p><hr/>",subtype='html')
        self.assertEqual(alerts.parse(m.as_bytes())['items'][0]['url'],SITE+'mgAi.aspx?id=47535&LLL=0')
    def test_split_who(self):
        names={'Area Committee 5: Lockleaze, Hillfields, Eastville, and Frome Vale','Transport & Connectivity Policy Committee'}
        self.assertEqual(alerts.split_who('Ward budgets, Area Committee 5: Lockleaze, Hillfields, Eastville, and Frome Vale',names),
                         ('Ward budgets','Area Committee 5: Lockleaze, Hillfields, Eastville, and Frome Vale'))
        self.assertEqual(alerts.split_who('Liveable Neighbourhood, Transport and Connectivity Policy Committee',names),
                         ('Liveable Neighbourhood','Transport & Connectivity Policy Committee'))
        self.assertEqual(alerts.split_who('Leases, offices, Cabinet',set()),('Leases, offices','Cabinet'))
        self.assertEqual(alerts.split_who('Cyber Attack – Recovery Support, Director: Education, Inclusion and Skills',set(),maker=True),
                         ('Cyber Attack – Recovery Support','Director: Education, Inclusion and Skills'))
        self.assertEqual(alerts.split_who('Leases, offices, Executive Director: Growth and Regeneration',set(),maker=True),
                         ('Leases, offices','Executive Director: Growth and Regeneration'))

class RecordTests(unittest.TestCase):
    def test_record_decisions_reports_and_late(self):
        with tempfile.TemporaryDirectory() as tmp:
            a,m=archive(tmp)
            c=alerts.record(a,alerts.parse(sample()))
            self.assertEqual((c['items'],c['decisions'],c['reports'],c['matched']),(5,2,3,3))   # the other council's item is skipped
            self.assertEqual(alerts.record(a,alerts.parse(sample()))['items'],0)                # the same email again adds nothing
            with a.connect() as db:
                d={r['number']:dict(r) for r in db.execute('SELECT * FROM decisions')}
                items={r['title']:dict(r) for r in db.execute('SELECT * FROM alert_items')}
            self.assertEqual(d[3561]['title'],'South Bristol Cemetery Expansion – Award of Contract')
            self.assertEqual(d[3559]['title'],'Trading With Schools Cyber Attack – Technology Recovery Support')
            self.assertEqual((d[3561]['read'],d[3561]['alerted']),('','2026-12-03T21:06:10+00:00'))
            self.assertEqual(items['Barton House']['meeting_url'],m+'1')                      # the committee's next meeting
            self.assertEqual(items['Ward budgets']['who'],'Area Committee 5: Lockleaze, Hillfields, Eastville, and Frome Vale')
            r=late.report(a)
            by={p['title']:(p['status'],mt['date'],mt['deadline']) for mt in r['meetings'] for p in mt['papers']}
            self.assertNotIn('Barton House',by)                     # published on the deadline day for 11 Dec: on time
            self.assertEqual(by['South Bristol Liveable Neighbourhood'][0],'late')   # supplement published on the meeting day
            self.assertEqual(by['Ward budgets'][0],'late')          # 7 Dec for a 10 Dec meeting: after the 2 Dec deadline
    def test_same_day_supplement_is_late(self):
        with tempfile.TemporaryDirectory() as tmp:
            a,m=archive(tmp)
            alerts.record(a,alerts.parse(sample([ITEMS[1]])))
            with a.connect() as db:row=dict(db.execute('SELECT * FROM alert_items').fetchone())
            self.assertEqual(row['meeting_url'],m+'3')
            self.assertEqual(late.report(a)['late'],1)
    def test_run_reads_saved_eml_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            a,m=archive(tmp);folder=Path(tmp)/'data'/'alert_emails';folder.mkdir(parents=True,exist_ok=True)
            (folder/'one.eml').write_bytes(sample())
            log=[];t=alerts.run([a],Path(tmp)/'mail.json',log.append)
            self.assertEqual(t['Bristol City Council']['decisions'],2)
            self.assertTrue(any((a.work/'alert_emails').glob('*.eml')))           # kept as evidence
            self.assertEqual(alerts.summary(a)['decisions'],2)

class OtherItemTests(unittest.TestCase):
    def test_committee_decisions_and_plan_items_are_not_officer_decisions(self):
        items=[('Thursday, 12th November, 2026, 7.12 pm - Decision published: Bristol Waste Performance, Environment and Sustainability Policy Committee.','ieDecisionDetails.aspx?Id=3505&LLL=0'),
               ('Tuesday, 17th November, 2026, 10.59 am - Published plan item: Gas Supply Contract Renewal.','mgIHH.aspx?IId=57800&LLL=0'),
               ('Thursday, 12th November, 2026 - Published decision: Planning Committee reform – Constitutional Amendments, Director: Legal and Democratic Services (MO & SIRO).','ieDecisionDetails.aspx?Id=3498&LLL=0')]
        with tempfile.TemporaryDirectory() as tmp:
            a,m=archive(tmp)
            c=alerts.record(a,alerts.parse(sample(items,msgid='<alert-2@moderngov.co.uk>')))
            self.assertEqual((c['items'],c['decisions'],c['reports']),(3,1,0))
            with a.connect() as db:
                self.assertEqual([r[0] for r in db.execute('SELECT number FROM decisions')],[3498])
                plan=dict(db.execute("SELECT * FROM alert_items WHERE url LIKE '%mgihh%'").fetchone())
            self.assertEqual((plan['title'],plan['who'],plan['meeting_url']),('Gas Supply Contract Renewal','',''))
            self.assertEqual(late.report(a)['late'],0)

class OneNoticeOneRowTests(unittest.TestCase):
    def test_register_and_alert_addresses_are_the_same_notice(self):
        import decisions
        from archive import canonical
        self.assertEqual(canonical(SITE+'ieDecisionDetails.aspx?Id=3561&LLL=0'),canonical('https://democracy.bristol.gov.uk/ieDecisionDetails.aspx?ID=3561'))
        with tempfile.TemporaryDirectory() as tmp:
            a,m=archive(tmp)
            with a.connect() as db:   # as an earlier version left it: the register's copy, read, and the alert's copy
                db.execute("INSERT INTO decisions(url,number,title,listed_date,maker,read,first_seen) VALUES(?,?,?,?,?,?,?)",
                           ('https://democracy.bristol.gov.uk/ieDecisionDetails.aspx?ID=3561',3561,'Cemetery','2026-12-03','Executive Director','2026-12-05','2026-12-05'))
                db.execute("INSERT INTO decision_text VALUES(?,?,?)",('https://democracy.bristol.gov.uk/ieDecisionDetails.aspx?ID=3561','Cemetery','text'))
                db.execute("INSERT INTO decisions(url,number,title,listed_date,first_seen,alerted) VALUES(?,?,?,?,?,?)",
                           ('https://democracy.bristol.gov.uk/ieDecisionDetails.aspx?Id=3561&LLL=0',3561,'Cemetery','', '2026-12-03T21:06','2026-12-03T21:06'))
            self.assertEqual(decisions.merge_duplicates(a),1)
            with a.connect() as db:rows=[dict(r) for r in db.execute('SELECT * FROM decisions')]
            self.assertEqual(len(rows),1);r=rows[0]
            self.assertEqual((r['url'],r['maker'],r['alerted'],r['first_seen']),('https://democracy.bristol.gov.uk/ieDecisionDetails.aspx?ID=3561','Executive Director','2026-12-03T21:06','2026-12-03T21:06'))
            self.assertEqual(decisions.merge_duplicates(a),0)
            alerts.record(a,alerts.parse(sample()))          # a later alert adds no second copy, and dates the alert-only notice
            with a.connect() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM decisions WHERE number=3561').fetchone()[0],1)
                self.assertEqual(db.execute('SELECT published FROM decisions WHERE number=3559').fetchone()[0],'2026-12-03')

class SettingsTests(unittest.TestCase):
    def test_password_kept_privately(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'mail.json'
            shown=alerts.save_settings(path,'me@example.org','abcd efgh ijkl mnop')
            self.assertEqual(shown,dict(address='me@example.org',has_password=True,last_read=''))
            self.assertNotIn('abcdefgh',path.read_text())
            self.assertEqual(alerts.password(alerts.load_settings(path)),'abcdefghijklmnop')
            alerts.save_settings(path,'me@example.org')                        # address changed only: password kept
            self.assertEqual(alerts.password(alerts.load_settings(path)),'abcdefghijklmnop')

if __name__=='__main__':unittest.main()
