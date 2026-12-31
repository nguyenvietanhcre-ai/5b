import copy,json,secrets,unittest
from datetime import datetime,timedelta
from unittest.mock import patch
from backend import platform_api as api,signup_trials as trials,signup_trial_pool as fixed,practice_exports as exports,question_access,learning_identity,learning_update
from backend.website_legal import VERSION
import test_cdnc_main_integration as native_fixture
from test_family_referrals_v4 import FamilyClient

class FixedSignupPoolTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  native_fixture.CDNCMainIntegration.setUpClass();cls.fixture=native_fixture.CDNCMainIntegration
  cls.path=cls.fixture.path;cls.server=cls.fixture.server
 @classmethod
 def tearDownClass(cls):cls.fixture.tearDownClass()
 def setUp(self):
  p=patch.object(api,'ITERATIONS',1000);p.start();self.addCleanup(p.stop)
  with api.connect(self.path)as db:
   self.vid=db.execute("SELECT version_id FROM cdnc_question_versions_v1 WHERE source_question_id='qa-native-1'").fetchone()[0]
   q={'versionId':self.vid,'sourceId':'qa-native-1','pin':question_access.digest(question_access.version(db,self.vid)),'identities':sorted(learning_identity.keys(db,self.vid))}
  self.spec={'scope':'5:question_advanced:group:CD04','grade':5,'kind':'question_advanced','topic':'group:CD04','questions':[q]}
  self.manifest={'version':2,'policy':trials.POLICY,'sets':[self.spec]}
  p=patch.object(fixed,'manifest',return_value=self.manifest);p.start();self.addCleanup(p.stop)
  with api.connect(self.path,True)as db:fixed.install(db)
 def family(self):
  client=FamilyClient(self.server);email=secrets.token_hex(10)+'@example.test'
  f=client.call('register',{'email':email,'password':'Qa-Only-12345!','requestKey':secrets.token_hex(16),'legalConsent':{'accepted':True,'version':VERSION,'name':'QA parent','contact':email,'role':'parent'}})
  child=client.call('children/add',{'name':'QA child','grade':5,'requestKey':secrets.token_hex(16)})['addedChildId'];client.call('select',{'childId':child})
  with api.connect(self.path)as db:session=dict(db.execute('SELECT s.id student_id,s.account_id,a.birth_year FROM students s JOIN accounts a ON a.id=s.account_id WHERE s.id=?',(child,)).fetchone())
  return client,f['family']['id'],session
 def issue(self,session,**more):
  body={'kind':'question_advanced','count':1,'requestKey':secrets.token_hex(16),**more}
  with api.connect(self.path,True)as db:return exports.create(db,session,body,defer_view=True)['examId']
 def test_new_caps_seven_days_and_only_first_child(self):
  client,fid,s=self.family();client.call('parent/unlock',{'password':'Qa-Only-12345!'});second=client.call('children/add',{'name':'QA second','age':9,'requestKey':secrets.token_hex(16)})['addedChildId']
  with api.connect(self.path)as db:
   row=trials.current(db,s['student_id']);snap=trials.snapshot(db,s['student_id'])
   self.assertEqual({k:v['remaining']for k,v in snap['balances'].items()},{'question_advanced':3,'question_thinking':1,'exam_general':1,'exam_school':1})
   self.assertEqual(datetime.fromisoformat(row['ends_at'].replace('Z','+00:00'))-datetime.fromisoformat(row['starts_at'].replace('Z','+00:00')),timedelta(days=7))
   self.assertIsNone(trials.current(db,second));self.assertEqual(db.execute('SELECT count(*)FROM entitlement_grants_v1 WHERE student_id=?',(s['student_id'],)).fetchone()[0],0)
 def test_many_families_receive_same_fixed_source_with_atomic_retry(self):
  _,_,a=self.family();_,_,b=self.family();key=secrets.token_hex(16)
  first=self.issue(a,requestKey=key);self.assertEqual(self.issue(a,requestKey=key),first);second=self.issue(b)
  with api.connect(self.path)as db:
   for eid in (first,second):self.assertEqual([r[0]for r in db.execute('SELECT question_version_id FROM exam_items WHERE exam_id=?ORDER BY position',(eid,))],[self.vid])
   self.assertEqual(trials.snapshot(db,a['student_id'])['balances']['question_advanced']['remaining'],2)
 def test_pin_change_or_missing_scope_never_falls_back(self):
  _,_,s=self.family();changed=copy.deepcopy(self.manifest);changed['sets'][0]['questions'][0]['pin']='0'*64
  with patch.object(fixed,'manifest',return_value=changed),patch.object(exports,'pool',side_effect=AssertionError('Paid fallback')):
   with self.assertRaises(api.APIError)as error:self.issue(s)
   self.assertEqual(error.exception.status,409)
  with api.connect(self.path)as db:
   self.assertEqual(trials.snapshot(db,s['student_id'])['balances']['question_advanced']['remaining'],3)
   self.assertEqual(fixed.pool(db,4,'question_advanced'),[])
 def test_overspend_never_creates_an_attempt(self):
  client,fid,s=self.family()
  with self.assertRaises(api.APIError)as error:self.issue(s,count=4)
  self.assertEqual(error.exception.status,402)
  with api.connect(self.path)as db:self.assertEqual(db.execute('SELECT count(*)FROM signup_trial_issues_v1 WHERE family_id=?',(fid,)).fetchone()[0],0)
 def test_paid_pool_and_legacy_access_exclude_the_reserved_source(self):
  with api.connect(self.path)as db:
   self.assertNotIn(self.vid,exports.pool(db,5,'question_advanced'))
   self.assertNotIn(self.vid,learning_identity.fresh_versions(db,-1,[self.vid]))
   self.assertEqual(learning_identity.fresh_versions(db,-1,[self.vid],allow_signup_trial=True),[self.vid])
 def test_payment_in_family_stops_trial_for_current_and_batch_membership(self):
  client,fid,s=self.family()
  with api.connect(self.path,True)as db:
   db.execute("INSERT INTO family_cart_orders(family_id,reference,amount,status,created_at,quote_hash,cart_revision,purchaser_json,checkout_snapshot_json,paid_at)VALUES(?,?,1,'paid',?, ?,1,'{}','{}',?)",(fid,'QA-'+secrets.token_hex(10),api.stamp(),'a'*64,api.stamp()))
   self.assertIsNone(trials.current(db,s['student_id']));self.assertIsNone(trials.snapshot(db,s['student_id']))
   self.assertEqual(learning_update.memberships(db,[s])[s['account_id']],'VIP+')
   self.assertEqual(learning_update.membership(db,s),'VIP+')
   self.assertIsNotNone(trials.benefit_snapshot(db,s['student_id']))
   row=db.execute('SELECT allowances_json FROM family_signup_trials_v1 WHERE family_id=?',(fid,)).fetchone();self.assertEqual(json.loads(row[0]),trials.ALLOWANCES)
  client.call('parent/unlock',{'password':'Qa-Only-12345!'})
  child=next(c for c in client.call('parent/overview')['overview']if c['id']==s['student_id'])
  self.assertEqual(child['membership'],'VIP+');self.assertIsNone(child['signupTrial']);self.assertIsNotNone(child['signupBenefit'])
 def test_install_is_idempotent_and_does_not_change_wallets(self):
  _,fid,s=self.family()
  with api.connect(self.path,True)as db:
   before=api.packed(trials.snapshot(db,s['student_id']));self.assertEqual(fixed.install(db),0)
   self.assertEqual(api.packed(trials.snapshot(db,s['student_id'])),before)
 def test_legacy_offer_remains_at_its_original_caps(self):
  _,fid,s=self.family()
  with api.connect(self.path,True)as db:
   old={'question_advanced':5,'question_thinking':3,'exam_general':1,'exam_school':1}
   db.execute('UPDATE family_signup_trials_v1 SET allowances_json=?,policy_version=?WHERE family_id=?',(api.packed(old),'family-signup-vip-plus-20261213-v1',fid))
   trials.register(db,fid)
   self.assertEqual({k:v['remaining']for k,v in trials.snapshot(db,s['student_id'])['balances'].items()},old)
 def test_preflight_counts_trial_sources_without_filtering_them_as_paid(self):
  from backend import practice_export_check
  client,_,s=self.family();client.headers.update({'X-CSRF-Token':client.csrf,'X-Family-Context':client.context})
  result,status=practice_export_check.request(client,{'target':'practice-exports','criteria':{'kind':'question_advanced','count':1,'topic':'group:CD04'}})
  self.assertEqual(status,200);self.assertTrue(result['ready']);self.assertEqual(result['quote']['balance'],3)
  with api.connect(self.path)as db:self.assertEqual(trials.snapshot(db,s['student_id'])['balances']['question_advanced']['remaining'],3)
 def test_writer_rejects_stale_paid_selection_containing_reserved_source(self):
  from backend import practice_preparation,staged_exports
  client,sid=self.fixture().student()
  with api.connect(self.path,True)as db:
   session=api.read_session(client,db)
   selection={'grade':5,'revision':practice_preparation.revision(db),'trialPoolRevision':fixed.revision(),'history':staged_exports.history_revision(db,sid),'versions':[self.vid],'availableCount':1,'items':[(self.vid,'[]')],'progress':None}
   with self.assertRaises(staged_exports.PreparationChanged):exports.create(db,session,{'kind':'question_advanced','count':1,'requestKey':secrets.token_hex(16)},selection=selection)
   self.assertEqual(db.execute('SELECT coalesce(sum(quantity),0)FROM entitlement_spends_v1 WHERE student_id=?',(sid,)).fetchone()[0],0)
 def test_cached_filter_invalidates_when_a_new_canonical_alias_is_added(self):
  with api.connect(self.path)as db:
   other=db.execute("SELECT version_id FROM cdnc_question_versions_v1 WHERE source_question_id='qa-native-essay-2'").fetchone()[0]
   old={r['source_key']:dict(r)for r in db.execute('SELECT * FROM learning_question_tags WHERE source_key IN(?,?)',('version:'+str(self.vid),'version:'+str(other)))}
  def restore():
   with api.connect(self.path,True)as db:
    for vid in (self.vid,other):
     key='version:'+str(vid)
     if key in old:db.execute('UPDATE learning_question_tags SET canonical_key=?WHERE source_key=?',(old[key]['canonical_key'],key))
     else:db.execute('DELETE FROM learning_question_tags WHERE source_key=?',(key,))
  self.addCleanup(restore)
  with api.connect(self.path)as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN');self.assertEqual(fixed.exclude_reserved(db,[other]),[other])
  with api.connect(self.path,True)as db:
   for vid in (self.vid,other):db.execute('INSERT INTO learning_question_tags(source_key,canonical_key,updated_at)VALUES(?,?,?)ON CONFLICT(source_key)DO UPDATE SET canonical_key=excluded.canonical_key',('version:'+str(vid),'qa-reserved-alias',api.stamp()))
  with api.connect(self.path)as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN');self.assertEqual(fixed.exclude_reserved(db,[other]),[])
