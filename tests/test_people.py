"""Offline checks for the People section. Every name, employer and paper here is invented."""
import json,sys,tempfile,threading,unittest,urllib.error,urllib.request
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import people as p
from archive import Archive

TODAY=date(2026,12,19)
class PeopleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();root=Path(self.tmp.name);self.archives={}
        for k,n in(('harbour','Harbour City Council'),('moor','Moor Council')):
            (root/k).mkdir();a=self.archives[k]=Archive(root/k);a.profile=dict(a.profile,name=n)
        self.a=self.archives['harbour'];self.store=p.Store(root/'people.sqlite3');self.n=0
    def tearDown(self):self.tmp.cleanup()
    def paper(self,meeting,*pages,title='Report',key='harbour',ident=None):
        self.n+=1
        with self.archives[key].connect() as db:
            i=db.execute('INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?)',(ident,f'{self.n}.pdf',title,'Audit Committee',meeting,'',str(self.n),len(pages),'')).lastrowid
            db.executemany('INSERT INTO pages VALUES(?,?,?,?)',[(i,n,title,t) for n,t in enumerate(pages,1)])
        return i
    def decision(self,url,day,maker,text):
        with self.a.connect() as db:db.execute('INSERT INTO decisions(url,number,title,decided,maker,decision,first_seen) VALUES(?,?,?,?,?,?,?)',(url,1,'Crane works',day,maker,text,'x'))
    def do(self,what,**k):return p.change(self.store,dict(k,what=what),self.archives)
    def person(self,name='Rowan Ashdown',**k):return self.do('person',name=name,**k)
    def suggested(self,**k):return {s['name']:s for s in p.suggestions(self.store,self.a,'harbour',today=TODAY,**k)}

    def test_names_beside_senior_titles(self):
        for text,want in(('Executive Director lead: Rowan Ashdown: Executive Director for Growth','Executive Director for Growth'),('Officer Presenting Report: Rowan Ashdown, Director of Finance','Director of Finance'),
                         ('Rowan Ashdown – Service Director – Legal Services','Service Director - Legal Services'),('Rowan Ashdown (Director: Finance)','Director: Finance'),
                         ('Rowan Ashdown, Head of\nHousing Options','Head of Housing Options'),('Rowan Ashdown, Director of Finance Date: 4 May','Director of Finance')):
            self.assertEqual(p.names_in(text),[('Rowan Ashdown',want)],text)
        for text in('Legal Services, Director of Finance','Cllr Rowan Ashdown, Director of Finance','Rowan Ashdown, Head of','Executive Directors, Director of Place','Rowan Ashdown, Planning Officer'):
            self.assertEqual(p.names_in(text),[],text)
    def test_the_next_entry_is_not_the_title_of_the_name_above(self):
        self.assertEqual(p.names_in('Officer presenting the report: Kit Marlow Job title: Head of City Cranes\n \nCommittee Chair: Robin Vale \n \nExecutive Director lead: Rowan Ashdown: Executive Director for Growth & Quays'),
            [('Kit Marlow','Head of City Cranes'),('Rowan Ashdown','Executive Director for Growth and Quays')])
        self.assertEqual(p.names_in('Robin Vale\nHead of Service: Rowan Ashdown'),[]);self.assertEqual(p.names_in('Committee Chair: Robin Vale, Director of Finance'),[])
        self.assertEqual(p.names_in('Rowan Ashdown\nExecutive Director: Children and Education'),[('Rowan Ashdown','Executive Director: Children and Education')])
    def test_councillors_are_not_officers(self):
        for d in('5 May 2026','9 Jun 2026'):self.paper(d,'Robin Vale, Director of Finance','Rowan Ashdown, Director of Place')
        self.assertEqual(set(self.suggested()),{'Robin Vale','Rowan Ashdown'})
        for d in('1 Jul 2026','2 Jul 2026','3 Jul 2026'):self.paper(d,'Councillor Robin Vale Chair','Cllr Robin Vale spoke')
        self.paper('3 Jul 2026','Cllr Rowan Ashdown');self.assertEqual(set(self.suggested()),{'Rowan Ashdown'})     # one slip does not hide an officer
    def test_papers_are_read_again_when_the_rules_change(self):
        for d in('5 May 2026','9 Jun 2026'):self.paper(d,'Rowan Ashdown, Director of Finance')
        self.suggested()
        with self.a.connect() as db:db.execute("UPDATE officer_mentions SET name='Wrong Person'");db.execute("UPDATE officer_scan SET mark='1|'||mark")
        self.assertEqual(set(self.suggested()),{'Rowan Ashdown'})
    def test_lists_of_people_are_not_run_together(self):
        self.assertEqual(p._tidy('Director of Finance, Kit Marlow - Head of Audit',{'Kit'}),'Director of Finance')
        self.assertEqual(p._tidy('Chief Executive, Executive Directors and Directors',set()),'Chief Executive')
        self.assertEqual(p._tidy('Director of Finance, Harbour City Council',set()),'Director of Finance')
        self.assertEqual(p._tidy('Director of Finance, Harbour City Council',set(),'Harbour City Council'),'Director of Finance')
        self.assertEqual(p._tidy('Strategic Director at Moor County Council',set(),'Harbour City Council'),'Strategic Director, Moor County Council')     # another council is an employer
    def test_employers_printed_beside_titles(self):
        self.assertEqual(p.names_in('Rowan Ashdown, Director, Quay Trust'),[('Rowan Ashdown','Director, Quay Trust')])
        self.assertEqual(p.names_in('Rowan Ashdown, Director\nQuay Trust'),[('Rowan Ashdown','Director, Quay Trust')])
        for title,want in(('Director, Quay Trust',('Director','Quay Trust')),('Chief Executive, Feeding Harbour',('Chief Executive','Feeding Harbour')),('Director, QXR',('Director','QXR')),
                          ('Corporate Director, Adult and Health Services, Moor County Council',('Corporate Director, Adult and Health Services','Moor County Council')),('Head of Land, Crane Homes',('Head of Land','Crane Homes')),
                          ('Executive Director, Growth and Regeneration',None),('Service Director, Planning',None),('Head of Commissioning, Partnership and Performance',None),
                          ('Head of Private Housing, Accessible Homes and Travellers',None),('Head of Inclusion, Harbour City',None),('Director of Finance',None)):
            self.assertEqual(p.employer(title,'Harbour City Council'),want or (title,''),title)
        for d in('5 May 2026','9 Jun 2026'):self.paper(d,'Kit Marlow, Director, Quay Trust','Rowan Ashdown, Director of Finance')
        s=self.suggested();self.assertEqual((s['Kit Marlow']['titles'][0]['job'],s['Kit Marlow']['titles'][0]['organisation'],s['Rowan Ashdown']['titles'][0]['organisation']),('Director','Quay Trust',''))
        self.assertEqual(set(self.suggested(council_only=True)),{'Rowan Ashdown'})
        x=self.store.one(self.do('accept',council='harbour',name='Kit Marlow',titles=['Director, Quay Trust']))['posts'][0]
        self.assertEqual((x['council'],x['organisation'],x['title']),('','Quay Trust','Director'))
    def test_same_post(self):
        k=p.title_key;self.assertEqual(k('Director: Finance'),k('Interim Director of Finance'))
        self.assertTrue(p.same_post(k('Chief Executive'),k('Chief Executive and Head of Paid Service')))
        self.assertTrue(p.same_post(k('Director: Property, Assets and Quays'),k('Director of Property, Assets and Quays, Growth Directorate')))
        self.assertFalse(p.same_post(k('Director of Housing and Quays'),k('Executive Director of Housing and Quays')))
        for other in('Deputy Chief Executive','Executive Director of Resources','Director of Place'):self.assertFalse(p.same_post(k('Chief Executive'),k(other)),other)
    def test_suggestions_need_two_papers_and_can_be_followed_or_refused(self):
        self.paper('5 May 2026 2.00 pm','Rowan Ashdown, Director of Finance');self.assertEqual(self.suggested(),{})
        self.paper('9 Jun 2026 2.00 pm','x','Rowan Ashdown, Director of Finance');self.paper('9 Jun 2026 2.00 pm','Kit Marlow, Head of Audit');self.paper('9 Jun 2026 2.00 pm','Kit Marlow, Head of Audit')
        s=self.suggested();self.assertEqual(list(s),['Rowan Ashdown']);t=s['Rowan Ashdown']['titles'][0];self.assertEqual((t['first'],t['last'],t['docs'],t['doc']['page']),('2026-05-05','2026-06-09',2,2))
        self.assertEqual(set(self.suggested(heads=True)),{'Rowan Ashdown','Kit Marlow'})
        i=self.do('accept',council='harbour',name='Rowan Ashdown',titles=['Director of Finance']);x=self.store.one(i)['posts'][0]
        self.assertEqual(x['confirmed'],0)     # nothing is confirmed until the user has checked it
        self.assertEqual((x['title'],x['organisation'],x['seen_from'],x['seen_to'],x['source_url']),('Director of Finance','Harbour City Council','2026-05-05','2026-06-09','/pdf/harbour/2#page=2'));self.assertIn('page 2',x['source'])
        self.do('ignore',council='harbour',name='Kit Marlow');self.assertEqual(self.suggested(heads=True),{})
    def test_another_spelling_joins_a_person(self):
        i=self.person()
        for d in('5 May 2026','9 Jun 2026'):self.paper(d,'Rowan J Ashdown, Director of Finance')
        self.assertIn('Rowan J Ashdown',self.suggested());self.do('alias',council='harbour',person=i,name='Rowan J Ashdown')
        self.assertEqual(self.suggested(),{});self.assertEqual(self.store.one(i)['also'],'Rowan J Ashdown')
    def test_paper_dates_keep_up_and_join_spellings(self):
        for d in('5 May 2026','9 Jun 2026'):self.paper(d,'Rowan Ashdown, Director of Finance')
        i=self.do('accept',council='harbour',name='Rowan Ashdown')
        for d in('3 Aug 2026','1 Dec 2026'):self.paper(d,'R Ashdown','Ronnie Ashdown, Director of Finance')
        s,=p.signs(self.store,self.a,'harbour',TODAY);self.assertEqual(s['notes'][-1]['kind'],'spelling')
        self.do('alias',council='harbour',person=i,name='Ronnie Ashdown');p.refresh(self.store,self.archives);x=self.store.one(i)['posts'][0];self.assertEqual((x['seen_from'],x['seen_to']),('2026-05-05','2026-12-01'))
        self.assertEqual(p.signs(self.store,self.a,'harbour',TODAY),[])
    def test_a_changed_or_removed_paper_is_read_again(self):
        ids=[self.paper(d,'Rowan Ashdown, Director of Finance') for d in('5 May 2026','9 Jun 2026')];self.assertIn('Rowan Ashdown',self.suggested())
        with self.a.connect() as db:db.execute('DELETE FROM docs WHERE id=?',(ids[1],));db.execute('DELETE FROM pages WHERE doc_id=?',(ids[1],))
        self.assertEqual(self.suggested(),{})
        self.paper('7 Jul 2026','Kit Marlow, Director of Place',ident=ids[1]);self.paper('8 Jul 2026','Kit Marlow, Director of Place');self.assertEqual(list(self.suggested()),['Kit Marlow'])
    def test_posts_need_a_source_and_real_dates(self):
        i=self.person();ok=dict(person=i,organisation='Dock Ltd',source='https://news.example/1')
        for bad in(dict(source=''),dict(organisation=''),dict(started='13/2020'),dict(started='last year'),dict(started='2021',ended='2020')):
            with self.assertRaises(ValueError):self.do('post',**{**ok,**bad})
        self.do('post',**ok,started='6/2020',ended='30/09/2021');x=self.store.one(i)['posts'][0]
        self.assertEqual((x['started'],x['ended'],x['source_url'],x['confirmed']),('2020-06','2021-09-30','https://news.example/1',0))
        self.do('post',**{**ok,'source':'javascript:alert(1)'},id=x['id'],confirmed=True);x=self.store.one(i)['posts'][0];self.assertEqual((x['source_url'],x['confirmed']),('',1))
        self.do('deleteperson',id=i);self.assertEqual(self.store.all(),[])
    def test_part_dates(self):
        self.assertEqual([p.low('2020'),p.high('2020'),p.low('2020-02'),p.high('2020-02'),p.high('2020-12'),p.high('')],['2020-01-01','2020-12-31','2020-02-01','2020-02-29','2020-12-31',''])
    def test_dealings_with_a_later_employer(self):
        i=self.person();self.do('post',person=i,where='harbour',title='Director of Place',started='2019',ended='2022',source='Minutes')
        self.do('post',person=i,organisation='Dock & Quay Ltd',started='2023',source='https://news.example/1')
        self.decision('u1','2021-03-01','Director: Place','Award to Dock and Quay Limited.');self.decision('u2','2021-04-01','Director: Finance','Pay Dock & Quay. Rowan Ashdown advised.')
        self.decision('u3','2018-04-01','Director: Place','Dock and Quay');self.decision('u4','2024-04-01','Director: Place','Dock and Quay');self.decision('u5','2021-05-01','Director: Place','Dockyard and Quayside')
        self.decision('u6','','Director: Place','Dock and Quay');self.paper('5 May 2021','nothing','Rowan Ashdown met Dock & Quay Ltd','Dock and Quay');self.paper('5 May 2021','Dock and Quay',key='moor')
        facts=dict(title='Cranes',about='',suppliers=[dict(name='DOCK & QUAY LIMITED')],signed='2021-06-01',kind='Award')
        with self.a.connect() as db:db.execute('INSERT INTO contract_notices(id,process,published,facts) VALUES(?,?,?,?)',('1-2021','x','2021-06-09',json.dumps(facts)))
        e,=p.dealings(self.store,self.archives,i)['employers'];h={x['ref']:x for x in e['hits']}
        self.assertEqual(e['names'],['dock and quay']);self.assertNotIn('u5',h);self.assertEqual({k:h[k]['when'] for k in('u1','u2','u3','u4','u6','1-2021')},{'u1':'during','u2':'during','u3':'before','u4':'after','u6':'undated','1-2021':'during'})
        self.assertEqual((h['u1']['held'],h['u1']['named'],h['u2']['held'],h['u2']['named'],h['u3']['held']),('Director of Place',False,'',True,''))
        paper,other=[x for x in e['hits'] if x['kind']=='paper'];self.assertEqual((paper['named'],paper['url'],paper['council'],paper['when']),(True,'/pdf/harbour/1#page=2','harbour','during'))
        self.assertEqual((other['council'],other['when'],other['posts'],e['hits'][-1]),('moor','elsewhere',[],other))     # no recorded post at Moor, so kept apart
        self.do('mark',post=e['post']['id'],ref='u1',mark='unrelated');e,=p.dealings(self.store,self.archives,i)['employers'];self.assertEqual(e['hits'][-1]['ref'],'u1')
    def test_undated_posts_claim_only_what_papers_show(self):
        for d in('5 May 2021','9 Jun 2021'):self.paper(d,'Rowan Ashdown, Director of Place')
        i=self.do('accept',council='harbour',name='Rowan Ashdown');self.do('post',person=i,organisation='Dock Company',started='06/2023',source='s')
        for n,d in enumerate(('2021-05-20','2021-12-01','2020-01-01','2023-07-01')):self.decision(f'u{n}',d,'Director: Place','The dock')
        e,=p.dealings(self.store,self.archives,i)['employers'];self.assertEqual({h['ref']:h['when'] for h in e['hits']},{'u0':'during','u1':'unknown','u2':'unknown','u3':'after'})
    def test_signs_of_a_move(self):
        for d in('5 May 2026','9 Jun 2026'):self.paper(d,'Rowan Ashdown, Director of Finance')
        i=self.do('accept',council='harbour',name='Rowan Ashdown');self.assertEqual(p.signs(self.store,self.a,'harbour',TODAY),[])
        for d in('3 Nov 2026','1 Dec 2026'):self.paper(d,'Kit Marlow, Interim Director: Finance')
        s,=p.signs(self.store,self.a,'harbour',TODAY);self.assertEqual([(n['kind'],n.get('name')) for n in s['notes']],[('quiet',None),('other','Kit Marlow')]);self.assertEqual((s['last'],s['notes'][1]['last']),('2026-06-09','2026-12-01'))
        x=self.store.one(i)['posts'][0];self.do('post',id=x['id'],person=i,where='harbour',title=x['title'],ended='07/2026',source=x['source'])
        self.assertEqual(p.signs(self.store,self.a,'harbour',TODAY),[]);x=self.store.one(i)['posts'][0];self.assertEqual((x['ended'],x['source_url'],x['seen_to']),('2026-07','/pdf/harbour/2#page=1','2026-06-09'))
    def test_a_new_title_is_a_sign(self):
        for d in('5 May 2026','9 Jun 2026'):self.paper(d,'Rowan Ashdown, Director of Finance')
        self.do('accept',council='harbour',name='Rowan Ashdown')
        for d in('3 Nov 2026','1 Dec 2026'):self.paper(d,'Rowan Ashdown, Executive Director: Resources')
        s,=p.signs(self.store,self.a,'harbour',TODAY);self.assertEqual([(n['kind'],n['title']) for n in s['notes']],[('title','Executive Director: Resources')])

    def test_moves_between_councils(self):
        for d in('5 May 2026','9 Jun 2026'):self.paper(d,'Rowan Ashdown, Director of Finance')
        i=self.do('accept',council='harbour',name='Rowan Ashdown')
        self.paper('1 Sep 2026','Rowan Ashdown, Director of Finance, Harbour City Council',key='moor');away=lambda:[s for s in p.signs_everywhere(self.store,self.archives,TODAY)['signs'] if s['council']=='moor']
        self.assertEqual(away(),[])     # quoted in their Harbour job, so not a move
        self.paper('1 Dec 2026','x','Rowan Ashdown, Chief Executive',key='moor');s,=away();n,=s['notes'];self.assertEqual((n['kind'],n['title'],n['docs'],n['last'],n['doc']['page'],n['same']),('elsewhere','Chief Executive',1,'2026-12-01',2,False))
        self.do('namesake',person=i,where='moor');self.assertEqual(away(),[])
        with self.store.connect() as db:db.execute('DELETE FROM namesakes')
        self.do('join',person=i,where='moor');x=next(x for x in self.store.one(i)['posts'] if x['council']=='moor');self.assertEqual((x['title'],x['organisation'],x['confirmed'],x['source_url']),('Chief Executive','Moor Council',0,'/pdf/moor/2#page=2'))
        self.assertFalse([n for s in away() for n in s['notes'] if n['kind']=='elsewhere'])
    def test_a_namesake_can_be_followed_separately(self):
        for k in('harbour','moor'):
            for d in('5 May 2026','9 Jun 2026'):self.paper(d,'Rowan Ashdown, Director of Finance',key=k)
        i=self.do('accept',council='harbour',name='Rowan Ashdown');moor=lambda:[s['name'] for s in p.suggestions(self.store,self.archives['moor'],'moor',today=TODAY)]
        self.assertEqual(moor(),[]);self.do('namesake',person=i,where='moor');self.assertEqual(moor(),['Rowan Ashdown'])
    def test_suggestions_from_every_council(self):
        for k,ds in(('harbour',('5 May 2026','9 Jun 2026','7 Jul 2026')),('moor',('5 May 2024','9 Jun 2024'))):
            for d in ds:self.paper(d,'Rowan Ashdown, Director of Finance' if k=='harbour' else 'Rowan Ashdown, Director of Place',key=k)
        s,=p.suggestions_everywhere(self.store,self.archives,today=TODAY);self.assertEqual((s['main'],s['councils'],s['docs'],[(t['council_name'],t['title']) for t in s['titles']]),('harbour',['harbour','moor'],5,[('Harbour City Council','Director of Finance'),('Moor Council','Director of Place')]))
        i=self.do('accept',council='harbour',name='Rowan Ashdown',titles=[dict(council=t['council'],title=t['title']) for t in s['titles']]);self.assertEqual([x['organisation'] for x in self.store.one(i)['posts']],['Harbour City Council','Moor Council'])

class ServerTests(unittest.TestCase):
    def test_routes_and_daily_copy(self):
        import app
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp);(tmp/'a').mkdir();a=Archive(tmp/'a');a.profile=dict(a.profile,name='Harbour City Council')
            old=(app.HOME,app.PEOPLE,dict(app.profiles),dict(app.archives));app.HOME=tmp;app.PEOPLE=tmp/'people.sqlite3';app.profiles.clear();app.archives.clear()
            app.profiles['harbour']=dict(id='harbour',name='Harbour City Council');app.archives['harbour']=a
            server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler);base=f'http://127.0.0.1:{server.server_port}';threading.Thread(target=server.serve_forever,daemon=True).start()
            def call(path,body=None,token=app.TOKEN):
                r=urllib.request.Request(base+path,json.dumps(body).encode() if body else None,{'X-Archive-Token':token})
                with urllib.request.urlopen(r) as f:return json.loads(f.read())
            try:
                with self.assertRaises(urllib.error.HTTPError) as e:call('/api/people',dict(council='harbour',what='person',name='Kit Marlow'),'wrong')
                e.exception.close()
                i=call('/api/people',dict(council='harbour',what='person',name='Kit Marlow'))['person'];d=call('/api/people?council=harbour')
                self.assertEqual((d['people'][0]['id'],d['councils'][0]['name']),(i,'Harbour City Council'));self.assertEqual(len(list((tmp/'people-backups').glob('*.sqlite3'))),1)
                self.assertEqual(call('/api/people/suggested?council=harbour')['total'],0);self.assertEqual(call('/api/people/signs?council=harbour')['signs'],[]);self.assertEqual(call(f'/api/people/dealings?council=harbour&person={i}')['employers'],[])
            finally:
                server.shutdown();server.server_close();app.HOME,app.PEOPLE=old[:2];app.profiles.clear();app.profiles.update(old[2]);app.archives.clear();app.archives.update(old[3])

if __name__=='__main__':unittest.main()
