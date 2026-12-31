import copy,json,secrets,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import test_cdnc_main_integration as fixture
from test_platform_api import Client
from backend import platform_api as api,question_feedback as feedback,practice_exports,entitlement_ledger,member_entitlements,practice_history,practice_topics
from backend.arena import Arena
from backend.staff_api import create_first_admin

class FeedbackTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  fixture.CDNCMainIntegration.setUpClass();cls.base=fixture.CDNCMainIntegration.path
 @classmethod
 def tearDownClass(cls):fixture.CDNCMainIntegration.tearDownClass()
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'test.sqlite3'
  with closing(sqlite3.connect(self.base))as a,closing(sqlite3.connect(self.path))as b:a.backup(b)
  self.server=SimpleNamespace(database_path=self.path,review_upgrades=False,native_python_backend=True,arena=Arena())
  with patch.object(api,'ITERATIONS',1000):
   self.client=Client(self.server);self.client.call('auth/register',{'login':'feedback-'+secrets.token_hex(5),'password':'test-parent-password','name':'Con QA','birthYear':api.academic()[0]-10});self.admin={'id':create_first_admin(self.path,'admin-'+secrets.token_hex(4),'Admin QA','test-admin-password'),'role':'admin'}
  with api.connect(self.path,True)as db:
   self.session=dict(api.read_session(self.client,db));entitlement_ledger.grant(db,self.session['student_id'],'question_advanced','qa-feedback',20,api.stamp())
 def exam(self,kind='question_advanced',submit=True):
  body={'kind':kind,'count':1,'topic':'native:CD04_02'if kind!='sgk'else'','requestKey':secrets.token_hex(12)}
  if kind=='sgk':
   with api.connect(self.path)as db:ids=[r[0]for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published'")]
   with patch.object(practice_exports,'pool',return_value=ids):e=self.client.call('practice-exports',body)['exam']
  else:e=self.client.call('practice-exports',body)['exam']
  if submit:
   with api.connect(self.path,True)as db:api.submit(db,api.owned_attempt(db,self.session,e['id']))
  return {'provider':'main','attemptId':e['id'],'position':1}
 def report(self,ref):return self.client.call('question-feedback/reports',{'reference':ref,'reason':'Đáp án hoặc lời giải cần kiểm tra.'})['report']['id']
 def decision(self,identity,action='accepted',scope='variant',message='Đã kiểm tra và xác nhận câu cần sửa.'):
  with api.connect(self.path,True)as db:return feedback.staff(db,self.admin,'POST','/api/staff/question-reports/'+str(identity)+'/decision',{'action':action,'scope':scope,'message':message},'')
 def balance(self):
  with api.connect(self.path)as db:return member_entitlements.snapshot(db,self.session['student_id'])['balances']['question_advanced']['remaining']
 def test_accept_not_credit_until_claim_and_retry_is_once(self):
  ref=self.exam();report=self.report(ref);before=self.balance();self.decision(report);self.assertEqual(self.balance(),before)
  notices=self.client.call('question-feedback/notices')['items'];self.assertEqual(len(notices),1);self.assertTrue(notices[0]['can_claim'])
  route='question-feedback/notices/'+str(notices[0]['id'])+'/claim'
  self.client.call(route,{});self.client.call(route,{});self.assertEqual(self.balance(),before+1)
  self.assertEqual(self.report(ref),report)
 def test_reject_requires_message_and_no_credit(self):
  report=self.report(self.exam());before=self.balance()
  with self.assertRaises(api.APIError):self.decision(report,'rejected',message='')
  self.decision(report,'rejected',message='Đáp án đúng vì cần giữ nguyên đơn vị.');n=self.client.call('question-feedback/notices')['items'][0]
  self.assertFalse(n['can_claim']);self.assertIn('giữ nguyên đơn vị',n['message']);self.assertEqual(self.balance(),before)
 def test_free_report_resolved_without_refund(self):
  ref=self.exam('sgk');report=self.report(ref);self.decision(report);n=self.client.call('question-feedback/notices')['items'][0];self.assertFalse(n['can_claim'])
  with self.assertRaises(api.APIError):self.client.call('question-feedback/notices/'+str(n['id'])+'/claim',{})
 def test_public_sgk_key_resolves_exact_version_without_refund(self):
  from backend import sgk_free_bank,question_access
  meta={'id':'sgk-feedback-qa','revision':1,'grade':5,'stem':'Tính 5 + 5.','options':['10','11','12','13'],'answer':'10','responseMode':'choice','topicTitle':'Phép cộng','sourceLevel':0,'reviewStatus':'pending','summary':'5 + 5 = 10.','choiceRationales':{}}
  with api.connect(self.path,True)as db:
   vid=db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published'AND v.id NOT IN(SELECT version_id FROM cdnc_question_versions_v1)LIMIT 1").fetchone()[0];data=api.packed(meta)
   db.execute("INSERT INTO sgk_free_batches VALUES('qa-feedback','qa-feedback-sha','test','pending',1,?)",(api.stamp(),));db.execute("INSERT INTO sgk_free_questions VALUES(?,'qa-feedback',?,5,'qa-topic',0,'ready',?,?,NULL)",(meta['id'],vid,sgk_free_bank.content_pin(question_access.version(db,vid),data,None),data))
   value=feedback.resolve(db,self.session,{'provider':'sgk','questionKey':meta['id'],'revision':1});self.assertEqual(value['versionId'],vid);self.assertIsNone(value['walletKind']);self.assertEqual(value['question']['answer'],'10')
   with self.assertRaises(api.APIError):feedback.resolve(db,self.session,{'provider':'sgk','questionKey':meta['id'],'revision':2})
  report=self.report({'provider':'sgk','questionKey':meta['id'],'revision':1});self.decision(report)
  with api.connect(self.path)as db:self.assertFalse(sgk_free_bank.allowed(db,vid,purpose='self-study'))
 def test_unsubmitted_foreign_and_fake_references_rejected(self):
  ref=self.exam(submit=False)
  with self.assertRaises(api.APIError):self.report(ref)
  other=Client(self.server)
  with patch.object(api,'ITERATIONS',1000):other.call('auth/register',{'login':'other-'+secrets.token_hex(5),'password':'test-parent-password','name':'Con khác','birthYear':api.academic()[0]-10})
  with self.assertRaises(api.APIError):other.call('question-feedback/reports',{'reference':ref,'reason':'Không phải bài của mình.'})
  with self.assertRaises(api.APIError):self.report({'provider':'main','attemptId':'99999999','position':1})
 def test_core_withdrawal_keeps_owned_snapshot_and_excludes_future(self):
  ref=self.exam();report=self.report(ref)
  with api.connect(self.path)as db:before=api.exam_view(db,api.owned_attempt(db,self.session,ref['attemptId']))['questions']
  self.decision(report,scope='core')
  with api.connect(self.path)as db:
   after=api.exam_view(db,api.owned_attempt(db,self.session,ref['attemptId']))['questions'];r=db.execute('SELECT core_id FROM question_reports_v1 WHERE id=?',(report,)).fetchone();blocked={x[0]for x in db.execute('SELECT id FROM question_versions WHERE question_id=?',(r[0],))}
   self.assertFalse(blocked&set(practice_exports.pool(db,5,'question_advanced')))
  self.assertEqual([q['text']for q in before],[q['text']for q in after]);self.assertEqual([q['answer']for q in before],[q['answer']for q in after])
 def test_admin_only_and_conflicting_decision_rejected(self):
  report=self.report(self.exam())
  with api.connect(self.path,True)as db,self.assertRaises(api.APIError):feedback.staff(db,{'id':self.admin['id'],'role':'teacher'},'GET','/api/staff/question-reports',{},'')
  self.decision(report)
  with self.assertRaises(api.APIError):self.decision(report,'rejected')
 def test_notices_scoped_and_claim_transaction_rollback(self):
  report=self.report(self.exam());self.decision(report);notice=self.client.call('question-feedback/notices')['items'][0];before=self.balance()
  with api.connect(self.path,True)as db:
   db.execute("CREATE TRIGGER fail_claim BEFORE UPDATE OF claimed_at ON question_feedback_notices_v1 BEGIN SELECT RAISE(ABORT,'QA commit failure');END")
  with self.assertRaises(sqlite3.IntegrityError):self.client.call('question-feedback/notices/'+str(notice['id'])+'/claim',{})
  self.assertEqual(self.balance(),before)
  with api.connect(self.path)as db:self.assertIsNone(db.execute('SELECT claimed_at FROM question_feedback_notices_v1 WHERE id=?',(notice['id'],)).fetchone()[0]);self.assertEqual(feedback.notices(db,999999)['items'],[])
 def test_history_metadata_only_and_cursor(self):
  for _ in range(105):self.exam('sgk')
  with api.connect(self.path)as db:
   one=practice_history.page(db,self.session,'completed');two=practice_history.page(db,self.session,'completed',one['nextCursor'])
  self.assertEqual(len(one['items']),12);self.assertEqual(len(two['items']),12);self.assertFalse({r['id']for r in one['items']}&{r['id']for r in two['items']});self.assertNotIn('questions',one['items'][0])
  rows=one['items']+two['items'];cursor=two['nextCursor']
  with api.connect(self.path)as db:
   while cursor:
    value=practice_history.page(db,self.session,'completed',cursor);rows+=value['items'];cursor=value['nextCursor']
  self.assertEqual(len(rows),105);self.assertEqual(len({r['id']for r in rows}),105)
 def test_thinking_refund_goes_only_to_thinking_wallet(self):
  with api.connect(self.path,True)as db:
   entitlement_ledger.grant(db,self.session['student_id'],'question_thinking','qa-thinking',5,api.stamp());ids=practice_exports.pool(db,5,'question_advanced',topic='native:CD04_02')
  with patch.object(practice_exports,'pool',return_value=ids):ref=self.exam('question_thinking')
  report=self.report(ref);before=self.balance();self.decision(report);n=self.client.call('question-feedback/notices')['items'][0]
  self.assertEqual(n['wallet_kind'],'question_thinking');self.client.call('question-feedback/notices/'+str(n['id'])+'/claim',{})
  with api.connect(self.path)as db:self.assertEqual(member_entitlements.snapshot(db,self.session['student_id'])['balances']['question_thinking']['remaining'],5)
  self.assertEqual(self.balance(),before)
 def test_revoked_unused_allowance_does_not_erase_the_actual_debit(self):
  report=self.report(self.exam());self.decision(report);n=self.client.call('question-feedback/notices')['items'][0]
  with api.connect(self.path,True)as db:
   g=db.execute("SELECT id,quantity FROM entitlement_grants_v1 WHERE student_id=?AND source_key='qa-feedback'",(self.session['student_id'],)).fetchone();db.execute('INSERT INTO entitlement_revocations_v4(grant_id,event_key,quantity,created_at)VALUES(?,?,?,?)',(g[0],'qa-cancel',g[1]-1,api.stamp()))
  before=self.balance()
  self.client.call('question-feedback/notices/'+str(n['id'])+'/claim',{})
  self.assertEqual(self.balance(),before+1)
 def test_variant_scope_does_not_withdraw_other_core_and_retry_is_safe(self):
  from backend import cdnc_variants,cdnc_bank
  report=self.report(self.exam())
  with api.connect(self.path,True)as db:
   core=db.execute('SELECT version_id FROM question_reports_v1 WHERE id=?',(report,)).fetchone()[0];child=cdnc_variants.append(db,core,{'id':'qa-sibling','type':'FILL','level':'+1','status':'ready','review_note':'Giữ nguyên tất cả dữ kiện và đáp số của câu gốc.'})
  self.decision(report);self.decision(report)
  with api.connect(self.path)as db:
   r=db.execute('SELECT version_id,core_id FROM question_reports_v1 WHERE id=?',(report,)).fetchone();versions,cores=feedback.exclusions(db)
   self.assertIn(r[0],versions);self.assertNotIn(r[1],cores);self.assertTrue(practice_exports.pool(db,5,'question_advanced',topic='native:CD04_02'));self.assertEqual(db.execute('SELECT count(*)FROM question_feedback_notices_v1').fetchone()[0],1)
   self.assertIn(child,{m['versionId']for m in cdnc_bank.candidate_metadata(db,5,all_variants=True)});self.assertNotIn(core,{m['versionId']for m in cdnc_bank.candidate_metadata(db,5,all_variants=True)})
 def test_two_learners_receive_separate_claims_for_same_bad_question(self):
  ref=self.exam();report=self.report(ref)
  with api.connect(self.path)as db:vid=db.execute('SELECT version_id FROM question_reports_v1 WHERE id=?',(report,)).fetchone()[0]
  other=Client(self.server)
  with patch.object(api,'ITERATIONS',1000):other.call('auth/register',{'login':'second-'+secrets.token_hex(5),'password':'test-parent-password','name':'Con khác','birthYear':api.academic()[0]-10})
  with api.connect(self.path,True)as db:
   session=dict(api.read_session(other,db));entitlement_ledger.grant(db,session['student_id'],'question_advanced','second-wallet',2,api.stamp())
  with patch.object(practice_exports,'pool',return_value=[vid]):e=other.call('practice-exports',{'kind':'question_advanced','count':1,'topic':'native:CD04_02','requestKey':secrets.token_hex(12)})['exam']
  with api.connect(self.path,True)as db:api.submit(db,api.owned_attempt(db,session,e['id']))
  other.call('question-feedback/reports',{'reference':{'provider':'main','attemptId':e['id'],'position':1},'reason':'Cùng câu hỏi cần kiểm tra.'});self.decision(report)
  a=self.client.call('question-feedback/notices')['items'];b=other.call('question-feedback/notices')['items'];self.assertEqual(len(a),1);self.assertEqual(len(b),1);self.assertNotEqual(a[0]['id'],b[0]['id'])
  with self.assertRaises(api.APIError):other.call('question-feedback/notices/'+str(a[0]['id'])+'/claim',{})
  other.call('question-feedback/notices/'+str(b[0]['id'])+'/claim',{})
  with api.connect(self.path)as db:self.assertEqual(member_entitlements.snapshot(db,session['student_id'])['balances']['question_advanced']['remaining'],2)
 def trial_claim(self,expired=False):
  from test_family_referrals_v4 import FamilyClient
  from backend.website_legal import VERSION
  from backend import signup_trials,question_access
  from datetime import timedelta
  c=FamilyClient(self.server);email=secrets.token_hex(8)+'@example.test'
  with patch.object(api,'ITERATIONS',1000):f=c.call('register',{'email':email,'password':'test-parent-password','requestKey':secrets.token_hex(16),'legalConsent':{'accepted':True,'version':VERSION,'name':'Ba mẹ QA','contact':email,'role':'parent'}})
  child=c.call('children/add',{'name':'Con ưu đãi','grade':5,'requestKey':secrets.token_hex(16)})['addedChildId']
  with api.connect(self.path,True)as db:
   db.execute('UPDATE family_signup_trials_v1 SET allowances_json=?,policy_version=?WHERE family_id=?',(api.packed({'question_advanced':5,'question_thinking':3,'exam_general':1,'exam_school':1}),'family-signup-vip-plus-20261213-v1',f['family']['id']))
   session=dict(db.execute('SELECT s.id student_id,s.account_id,a.birth_year FROM students s JOIN accounts a ON a.id=s.account_id WHERE s.id=?',(child,)).fetchone());vid=practice_exports.pool(db,5,'question_advanced')[0]
   db.execute("INSERT INTO signup_trial_bank_v1(version_id,grade,kind,school_slug,content_sha256,approved)VALUES(?,5,'question_advanced','',?,1)",(vid,question_access.digest(question_access.version(db,vid))))
   e=practice_exports.create(db,session,{'kind':'question_advanced','count':1,'requestKey':secrets.token_hex(12)})['exam'];api.submit(db,api.owned_attempt(db,session,e['id']));report=feedback.create(db,session,{'reference':{'provider':'main','attemptId':e['id'],'position':1},'reason':'Kiểm tra câu trong ví ưu đãi.'})['report']['id']
   self.assertEqual(signup_trials.snapshot(db,child)['balances']['question_advanced']['remaining'],4)
  self.decision(report)
  with api.connect(self.path,True)as db:
   n=feedback.notices(db,child)['items'][0]
   self.assertNotIn(vid,signup_trials.pool(db,child,5,'question_advanced'))
   if expired:db.execute('UPDATE family_signup_trials_v1 SET starts_at=?,ends_at=?WHERE family_id=?',(api.stamp(api.now()-timedelta(days=8)),api.stamp(api.now()-timedelta(days=1)),f['family']['id']))
   feedback.claim(db,session,n['id']);feedback.claim(db,session,n['id'])
   if expired:
    self.assertIsNone(signup_trials.snapshot(db,child));self.assertEqual(member_entitlements.snapshot(db,child)['balances']['question_advanced']['remaining'],1)
   else:
    self.assertEqual(signup_trials.snapshot(db,child)['balances']['question_advanced']['remaining'],5);self.assertEqual(db.execute('SELECT count(*)FROM entitlement_grants_v1 WHERE student_id=?',(child,)).fetchone()[0],0)
 def test_trial_claim_restores_only_original_allowance(self):self.trial_claim()
 def test_expired_trial_claim_grants_one_question_without_restarting_trial(self):self.trial_claim(expired=True)

class BreadthSelectionTests(unittest.TestCase):
 def test_five_types_two_levels_and_repeat_without_duplicate(self):
  db=sqlite3.connect(':memory:');self.addCleanup(db.close)
  db.executescript('CREATE TABLE topics(id INTEGER,client_key TEXT);CREATE TABLE questions(id INTEGER,topic_id INTEGER);CREATE TABLE question_versions(id INTEGER,question_id INTEGER);CREATE TABLE member_bank_levels_v1(version_id INTEGER,practice_level TEXT);')
  meta={};vid=0
  for topic in range(1,6):
   db.execute('INSERT INTO topics VALUES(?,?)',(topic,'CD01_0'+str(topic)))
   for level in ['+1','+2']:
    for repeat in range(3):
     vid+=1;db.execute('INSERT INTO questions VALUES(?,?)',(vid,topic));db.execute('INSERT INTO question_versions VALUES(?,?)',(vid,vid));db.execute('INSERT INTO member_bank_levels_v1 VALUES(?,?)',(vid,level));meta[vid]=(topic,level)
  with patch('backend.learning_identity.keys_many',return_value={v:{str(v)}for v in meta}):selected=practice_topics.choose(db,list(meta),20)
  expected=[(i,l)for l in ['+1','+2']for i in range(1,6)]*2
  self.assertEqual([meta[v]for v in selected],expected);self.assertEqual(len(set(selected)),20)
 def test_explicit_namespace_avoids_historical_code_collision(self):
  self.assertFalse(practice_topics.matches(5,'CD01_04','CD01_04'));self.assertTrue(practice_topics.matches(5,'native:CD01_04','CD01_04'));self.assertTrue(practice_topics.matches(5,'group:CD01','CD01_04'));self.assertIn('nguyên tố',practice_topics.normalize(5,'native:CD01_04')[2].lower());self.assertIsNone(practice_topics.normalize(1,'group:CD01'))
  self.assertTrue(practice_topics.matches(2,'native:L2_CD01_D01','L2_CD01_D01'));self.assertIsNone(practice_topics.normalize(1,'native:L2_CD01_D01'))
