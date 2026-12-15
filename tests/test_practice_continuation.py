import copy,hashlib,json,secrets,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import test_cdnc_main_integration as fixture
from test_platform_api import Client
from backend import platform_api as api,cdnc_bank,practice_exports as exports,practice_progress as progress,staged_exports as staged,entitlement_ledger as ledger,practice_schools as schools,practice_wallet_quote as quotes,member_entitlements as wallets
from backend.arena import Arena

def wide_bundle(db,root):
    raw=copy.deepcopy(cdnc_bank.info(db,cdnc_bank.candidate_ids(db,5)[0])['rawQuestion']);questions=[]
    for band,level in enumerate(('+1','+2','+3','+3+')):
        for topic in range(1,6):
            for repeat in range(4):
                n=10000*(band+1)+100*topic+repeat*2
                q=copy.deepcopy(raw);q.update(question_id=f'qa-cont-{band}-{topic}-{repeat}',sub_topic_code=f'CD01_0{topic}',level=level,thinking_tag='trick'if level=='+3+'else None,question_type='FILL',web_practice_mode='auto_gradable',stem_markdown=f'QA phân bổ: Tính {n} + 1.',solution_markdown=f'**Định hướng tư duy:** Cộng thêm một đơn vị.\n\n**Điểm mấu chốt:** Giữ đủ các chữ số.\n\n**Bài giải chi tiết:** {n} + 1 = {n+1}.\n\n**Đáp số: {n+1}.**',answer_groups=[{'group_id':'A','label':'Đáp số','match_mode':'ordered','group_weight_ratio':1,'inputs':[{'input_id':'a','input_type':'number','label':'Đáp số','expected_value':n+1,'suffix_unit':'','default_value':None}]}])
                if level=='+3+':q['level']='+3'
                q['image_file']=None;q.pop('solution_image_file',None)
                questions.append(q)
    root.mkdir(exist_ok=True);files=[];topics=[]
    for i in range(1,6):
        code=f'CD01_0{i}';values=[q for q in questions if q['sub_topic_code']==code];index={'samples':[{'original_id':q['question_id'],'family_id':q['question_id'],'branch_id':'only','active_core':True}for q in values]}
        for name,value in [(code+'.json',values),(code+'-index.json',index)]:
            data=json.dumps(value,ensure_ascii=False).encode();(root/name).write_bytes(data);files.append({'path':name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
        topics.append({'code':code,'title':'QA dạng '+str(i),'question_file':code+'.json','index_file':code+'-index.json','question_count':16})
    (root/'manifest.json').write_text(json.dumps({'schemaVersion':1,'authorization':'user_authorized_import','independentTeacherReview':'pending','batchId':'qa-continuation-only','files':files,'topics':topics}),encoding='utf-8')
    return cdnc_bank.import_bundle(db,root)

@unittest.skipUnless((Path(api.__file__).parent/'school-exam-data/catalogue-all.json').exists(), 'Private school papers require release QA.')
class ContinuationTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  fixture.CDNCMainIntegration.setUpClass();cls.base=fixture.CDNCMainIntegration.path
  from backend import school_catalogue
  with api.connect(cls.base,True)as db:wide_bundle(db,fixture.CDNCMainIntegration.root/'wide');school_catalogue.initialize(db)
 @classmethod
 def tearDownClass(cls):fixture.CDNCMainIntegration.tearDownClass()
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'test.sqlite3'
  with closing(sqlite3.connect(self.base))as a,closing(sqlite3.connect(self.path))as b:a.backup(b)
  self.server=SimpleNamespace(database_path=self.path,review_upgrades=False,native_python_backend=True,arena=Arena());self.client,self.session=self.student()
 def student(self):
  c=Client(self.server)
  with patch.object(api,'ITERATIONS',1000):c.call('auth/register',{'login':'continue-'+secrets.token_hex(5),'password':'qa-continuation-password','name':'Con QA','birthYear':api.academic()[0]-10})
  with api.connect(self.path,True)as db:
   s=dict(api.read_session(c,db))
   for kind in('question_advanced','question_thinking'):ledger.grant(db,s['student_id'],kind,'qa-continuation',100,api.stamp())
  return c,s
 def body(self,count=3,kind='question_advanced',topic='group:CD01',**extra):return {'kind':kind,'count':count,'topic':topic,'requestKey':secrets.token_hex(12),**extra}
 def export(self,body=None,c=None,submit=True):
  c=c or self.client;e=c.call('practice-exports',body or self.body())['exam']
  if submit:c.call('exams/'+e['id']+'/submit',{})
  return e
 def seq(self,e):return[(q['dictionaryTypeCode'],q['practiceLevel'])for q in e['questions']]
 def state(self):
  with api.connect(self.path)as db:return[tuple(r)for r in db.execute('SELECT *FROM practice_topic_progress_v1 ORDER BY student_id,grade,kind,group_key')]
 def test_three_then_two_then_next_level_survives_new_client(self):
  one=self.export();self.assertEqual(self.seq(one),[(f'CD01_0{i}','+1')for i in(1,2,3)])
  reloaded=Client(self.server);reloaded.headers.update(self.client.headers);reloaded.csrf=self.client.csrf
  two=self.export(self.body(2),reloaded);self.assertEqual(self.seq(two),[(f'CD01_0{i}','+1')for i in(4,5)])
  three=self.export(self.body(2));self.assertEqual(self.seq(three),[(f'CD01_0{i}','+2')for i in(1,2)])
 def test_whole_round_wraps_without_repeating_any_core(self):
  seq=[];ids=[]
  for count in(3,2,5,3,2,5):
   e=self.export(self.body(count));seq+=self.seq(e);ids +=[q['contentKey']for q in e['questions']]
  self.assertEqual(seq,[(f'CD01_0{i}',level)for level in('+1','+2')for i in range(1,6)]*2);self.assertEqual(len(ids),len(set(ids)))
 def test_other_student_thinking_and_group_are_independent(self):
  self.export();other,_=self.student();self.assertEqual(self.seq(self.export(self.body(2),other)),[('CD01_01','+1'),('CD01_02','+1')])
  self.assertEqual(self.seq(self.export(self.body(2,kind='question_thinking'))),[('CD01_01','+3'),('CD01_02','+3')]);self.assertEqual(self.seq(self.export(self.body(1))),[('CD01_04','+1')])
 def test_followup_stays_in_type_without_consuming_broad_rotation(self):
  self.export();follow=self.export(self.body(1,topic='native:CD01_02'));self.assertEqual(self.seq(follow),[('CD01_02','+1')]);self.assertEqual(self.seq(self.export(self.body(2))),[('CD01_04','+1'),('CD01_05','+1')])
 def test_quote_failed_export_and_retry_do_not_advance_twice(self):
  state=self.state();q=self.client.call('practice-wallet-quote',{'target':'practice-exports','criteria':{'kind':'question_advanced','count':3,'topic':'group:CD01'}});self.assertEqual(state,self.state())
  with self.assertRaises(api.APIError):self.export(self.body(100))
  self.assertEqual(state,self.state());body=self.body();first=self.export(body);after=self.state();again=self.export(body);self.assertEqual(first['id'],again['id']);self.assertEqual(after,self.state());self.assertEqual(self.seq(self.export(self.body(2))),[('CD01_04','+1'),('CD01_05','+1')])
 def test_failed_cursor_commit_rolls_back_paper_and_wallet(self):
  with api.connect(self.path,True)as db:
   before=wallets.snapshot(db,self.session['student_id'])['balances']['question_advanced']['remaining'];papers=db.execute('SELECT count(*)FROM exams').fetchone()[0];db.execute("CREATE TRIGGER fail_cursor BEFORE INSERT ON practice_topic_progress_v1 BEGIN SELECT RAISE(ABORT,'QA commit failure');END")
  with self.assertRaises(sqlite3.IntegrityError):self.export()
  with api.connect(self.path)as db:
   self.assertEqual(wallets.snapshot(db,self.session['student_id'])['balances']['question_advanced']['remaining'],before);self.assertEqual(db.execute('SELECT count(*)FROM exams').fetchone()[0],papers)
  self.assertEqual(self.state(),[])
 def test_backfill_from_existing_committed_history_without_reset(self):
  self.export()
  with api.connect(self.path,True)as db:db.execute('DELETE FROM practice_topic_progress_v1')
  self.assertEqual(self.seq(self.export(self.body(2))),[('CD01_04','+1'),('CD01_05','+1')])
 def test_stale_preparation_is_rejected_without_consuming_a_second_round(self):
  a=self.body();b=self.body(2);self.client.headers['X-CSRF-Token']=self.client.csrf
  owner,prepared=staged.prepare(self.client,a);self.assertEqual(self.state(),[]);self.export(b);after=self.state()
  with self.assertRaises(staged.PreparationChanged):staged.commit(self.client,a,owner,prepared)
  self.assertEqual(after,self.state());owner,prepared=staged.prepare(self.client,a);eid=staged.commit(self.client,a,owner,prepared)
  with api.connect(self.path,True)as db:api.submit(db,api.owned_attempt(db,self.session,eid));view=api.exam_view(db,api.owned_attempt(db,self.session,eid))
  self.assertEqual(self.seq(view),[(f'CD01_0{i}','+1')for i in(3,4,5)])
 def test_all_topics_advances_each_group_and_does_not_steal_its_next_type(self):
  a=self.export(self.body(1,topic=''));b=self.export(self.body(1,topic=''));self.assertNotEqual(a['questions'][0]['dictionaryTypeCode'].split('_')[0],b['questions'][0]['dictionaryTypeCode'].split('_')[0]);self.assertEqual(self.seq(self.export(self.body(1))),[('CD01_02','+1')])
 def test_all_school_lists_have_exact_nine_and_outside_api_calls_do_not_debit(self):
  before=self.client.call('member-entitlements')['balances']
  for data in(self.client.call('practice-catalogue'),self.client.call('school-exams'),self.client.call('school-exams/bank-status')):
   self.assertEqual([s['name']for s in data['schools']],[s[3]for s in schools.SCHOOLS]);self.assertEqual(len(data['schools']),9)
  for name in('amsterdam','ha-noi-amsterdam','AMS','chu-van-an','tran-dai-nghia'):
   for route,body in [('school-exams/start',{'kind':'official','school':name,'year':2023,'requestKey':secrets.token_hex(12)}),('school-exams/bank-start',{'school':name,'requestKey':secrets.token_hex(12)}),('practice-wallet-quote',{'target':'school-exams/bank-start','criteria':{'school':name}})]:
    with self.subTest(route=route,school=name),self.assertRaises(api.APIError):self.client.call(route,body)
  self.assertEqual(self.client.call('member-entitlements')['balances'],before)
 def test_ntt_official_alias_preserves_retry_and_no_wallet_debit(self):
  from backend import school_catalogue
  with api.connect(self.path)as db:p=next(p for p in school_catalogue.load(db)if p['kind']=='official'and p['school']=='ntt'and school_catalogue.source_completeness(p)['exportableSource'])
  before=self.client.call('member-entitlements')['balances'];key=secrets.token_hex(12);a=self.client.call('school-exams/start',{'kind':'official','school':'ntt','year':p['year'],'requestKey':key})['exam'];b=self.client.call('school-exams/start',{'kind':'official','school':'nguyen-tat-thanh','year':p['year'],'requestKey':key})['exam'];self.assertEqual(a['attemptId'],b['attemptId']);self.assertIn('Nguyễn Tất Thành',a['title']);self.assertEqual(before,self.client.call('member-entitlements')['balances'])
 def test_old_amsterdam_paper_can_resume_but_no_new_one_can_be_created(self):
  from backend import school_catalogue
  with api.connect(self.path)as db:p=next(p for p in school_catalogue.load(db)if p['kind']=='official'and p['school']=='amsterdam'and school_catalogue.source_completeness(p)['exportableSource'])
  body={'kind':'official','school':'amsterdam','year':p['year'],'requestKey':secrets.token_hex(12)}
  with patch.object(schools,'require',return_value=('AMS','amsterdam','ha-noi-amsterdam','Amsterdam QA cũ')):old=self.client.call('school-exams/start',body)['exam']
  self.assertEqual(self.client.call('school-exams/attempts/'+old['attemptId'])['exam']['attemptId'],old['attemptId']);self.assertEqual(self.client.call('school-exams/start',body)['exam']['attemptId'],old['attemptId'])
  with self.assertRaises(api.APIError):self.client.call('school-exams/start',{**body,'requestKey':secrets.token_hex(12)})

class SchoolScopeTests(unittest.TestCase):
 def test_exact_nine_names_and_ntt_aliases(self):
  options=schools.project([{'id':'amsterdam','name':'AMS'},{'id':'ntt','name':'NTT','years':[2025],'availability':{'2025':True}}]);self.assertEqual([s['name']for s in options],['Archimedes','Cầu Giấy','Chuyên Ngoại Ngữ','Lương Thế Vinh','Marie Curie','Nam Từ Liêm','Ngôi Sao','Nguyễn Tất Thành','Thanh Xuân']);self.assertEqual(len(options),9);self.assertEqual(schools.require('ntt'),schools.require('nguyen-tat-thanh'));self.assertEqual(options[7]['years'],[2025]);self.assertEqual(options[7]['bankId'],'nguyen-tat-thanh')
 def test_out_of_scope_aliases_denied_and_archive_configuration_retained(self):
  from backend import cdnc_school
  for name in('AMS','amsterdam','ha-noi-amsterdam','chu-van-an','nksp','tran-dai-nghia'):
   with self.assertRaises(api.APIError):schools.require(name)
  self.assertEqual(len(cdnc_school.configuration()[0]['blueprints']),10);self.assertEqual(cdnc_school.resolve_school('ntt'),'NTT')

class TrialScopeTests(unittest.TestCase):
 def setUp(self):
  import test_signup_trial
  self.f=test_signup_trial.SignupTrialTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.child()
 def test_trial_ntt_alias_uses_exact_approved_bank(self):
  from backend import signup_trials
  ids=self.f.seeds('exam_school',10,school='ntt')
  with api.connect(self.f.path)as db:self.assertEqual(set(signup_trials.pool(db,self.f.sid,5,'exam_school','nguyen-tat-thanh')),set(ids))
  self.f.create('exam_school',10,school='nguyen-tat-thanh')
  with api.connect(self.f.path)as db:self.assertEqual(signup_trials.snapshot(db,self.f.sid)['balances']['exam_school']['remaining'],0)
 def test_trial_cannot_export_removed_school_even_with_approved_source(self):
  from backend import signup_trials
  self.f.seeds('exam_school',10,school='amsterdam')
  with api.connect(self.f.path)as db:self.assertEqual(signup_trials.pool(db,self.f.sid,5,'exam_school','amsterdam'),[])
  with self.assertRaises(api.APIError):self.f.create('exam_school',10,school='amsterdam')
  with api.connect(self.f.path)as db:self.assertEqual(signup_trials.snapshot(db,self.f.sid)['balances']['exam_school']['remaining'],1)
