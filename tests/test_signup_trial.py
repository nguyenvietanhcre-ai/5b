import secrets,tempfile,unittest,json
from pathlib import Path
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from backend import platform_api as api,family_accounts as family,signup_trials as trials,practice_exports as exports,member_entitlements as wallet,premium_content as premium
from backend.database import initialize
from backend.arena import Arena
from backend.website_legal import VERSION
from backend.learning_update import membership
from backend.question_access import digest,version
from test_family_referrals_v4 import FamilyClient

class SignupTrialTests(unittest.TestCase):
 def setUp(self):
  root=Path('/qa/test-databases')if Path('/qa').exists()else Path(__file__).resolve().parents[1]/'work/test-databases'
  root.mkdir(parents=True,exist_ok=True)
  self.tmp=tempfile.TemporaryDirectory(dir=root);self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'trial.sqlite3'
  initialize(self.path);api.seed_catalog(self.path)
  self.server=SimpleNamespace(database_path=self.path,arena=Arena(),review_upgrades=False,native_python_backend=True)
  p=patch.object(api,'ITERATIONS',1000);p.start();self.addCleanup(p.stop)
  self.client=FamilyClient(self.server);self.password='test-parent-password'
  self.registration={'email':secrets.token_hex(10)+'@example.test','password':self.password,'requestKey':secrets.token_hex(16),'legalConsent':{'accepted':True,'version':VERSION,'name':'Ba mẹ QA','contact':'qa@example.test','role':'parent'}}
  result=self.client.call('register',self.registration);self.fid=result['family']['id']
  # Preserve the original v1 contract alongside the separate v2 tests.
  with api.connect(self.path,True)as db:db.execute('UPDATE family_signup_trials_v1 SET allowances_json=?,policy_version=?WHERE family_id=?',(api.packed({'question_advanced':5,'question_thinking':3,'exam_general':1,'exam_school':1}),'family-signup-vip-plus-20261213-v1',self.fid))
 def child(self):
  self.body={'name':'Con QA','grade':5,'requestKey':secrets.token_hex(16)}
  result=self.client.call('children/add',self.body);self.sid=result['addedChildId']
  with api.connect(self.path)as db:self.session=dict(db.execute('SELECT s.id student_id,s.account_id,a.birth_year FROM students s JOIN accounts a ON a.id=s.account_id WHERE s.id=?',(self.sid,)).fetchone())
  return result
 def seeds(self,kind,n=10,school=''):
  with api.connect(self.path,True)as db:
   ids=[r[0]for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' AND v.id NOT IN(SELECT version_id FROM signup_trial_bank_v1) LIMIT ?",(n,))]
   self.assertEqual(len(ids),n)
   for vid in ids:db.execute('INSERT INTO signup_trial_bank_v1(version_id,grade,kind,school_slug,content_sha256,approved)VALUES(?,5,?,?,?,1)',(vid,kind,school,digest(version(db,vid))))
  return ids
 def create(self,kind,count,key=None,**more):
  with api.connect(self.path,True)as db:return exports.create(db,self.session,{'kind':kind,'count':count,'requestKey':key or secrets.token_hex(12),**more},defer_view=True)
 def test_minimal_first_child_once_password_only_and_pin_retired(self):
  result=self.child();self.assertFalse(result['children'][0]['pinRequired']);self.assertTrue(result['parentPasswordSet'])
  self.assertEqual(self.client.call('children/add',self.body)['addedChildId'],self.sid)
  self.client.call('select',{'childId':self.sid})
  for action in ('parent/pin/setup','parent/pin','child/pin'):
   with self.assertRaises(api.APIError)as e:self.client.call(action,{'pin':'654321'})
   self.assertEqual(e.exception.status,410)
  with self.assertRaises(api.APIError):self.client.call('parent/unlock',{'pin':'654321'})
  unlocked=self.client.call('parent/unlock',{'password':self.password});self.assertEqual(unlocked['scope'],'parent_full')
  self.client.call('children/add',{'name':'Em QA','age':8,'requestKey':secrets.token_hex(12)})
  with api.connect(self.path)as db:
   self.assertEqual(db.execute('SELECT count(*)FROM family_signup_trials_v1').fetchone()[0],1)
   self.assertEqual(db.execute('SELECT student_id FROM family_signup_trials_v1').fetchone()[0],self.sid)
 def test_exact_7_days_caps_no_normal_grants_and_expiry(self):
  self.child()
  with api.connect(self.path,True)as db:
   data=wallet.snapshot(db,self.sid);self.assertEqual({k:v['remaining']for k,v in data['signupTrial']['balances'].items()},{'question_advanced':5,'question_thinking':3,'exam_general':1,'exam_school':1})
   self.assertEqual(membership(db,self.session),'VIP+')
   self.assertEqual(db.execute('SELECT count(*)FROM entitlement_grants_v1 WHERE student_id=?',(self.sid,)).fetchone()[0],0)
   start=api.now();trials.register(db,self.fid)
   db.execute('UPDATE family_signup_trials_v1 SET starts_at=?,ends_at=?',(api.stamp(start-timedelta(days=8)),api.stamp(start-timedelta(days=1))))
   self.assertEqual(membership(db,self.session),'Free');self.assertIsNone(trials.snapshot(db,self.sid))
   self.assertEqual(wallet.snapshot(db,self.sid)['balances']['question_advanced']['remaining'],0)
 def test_empty_bank_no_paid_fallback_no_debit(self):
  self.child()
  with patch.object(exports,'pool',side_effect=AssertionError('normal bank forbidden')):
   with self.assertRaises(api.APIError)as e:self.create('question_advanced',5)
  self.assertEqual(e.exception.status,409)
  with api.connect(self.path)as db:
   self.assertEqual(trials.snapshot(db,self.sid)['balances']['question_advanced']['remaining'],5)
   self.assertEqual(db.execute('SELECT count(*)FROM signup_trial_issues_v1').fetchone()[0],0)
 def test_trial_issue_retry_tamper_and_exhaustion_atomic(self):
  self.child();ids=self.seeds('question_advanced',5);key=secrets.token_hex(12)
  with patch.object(exports,'pool',side_effect=AssertionError('normal bank forbidden')):
   eid=self.create('question_advanced',5,key)['examId'];self.assertEqual(self.create('question_advanced',5,key)['examId'],eid)
   with self.assertRaises(api.APIError):self.create('question_advanced',4,key)
   with self.assertRaises(api.APIError)as e:self.create('question_advanced',1)
   self.assertEqual(e.exception.status,402)
  with api.connect(self.path)as db:
   self.assertEqual({r[0]for r in db.execute('SELECT question_version_id FROM exam_items WHERE exam_id=?',(eid,))},set(ids))
   viewed=api.exam_view(db,api.owned_attempt(db,self.session,eid));self.assertEqual(len(viewed['questions']),5);self.assertTrue(viewed['aiEligible'])
   self.assertEqual(db.execute('SELECT count(*)FROM signup_trial_issues_v1').fetchone()[0],1)
   self.assertEqual(db.execute('SELECT count(*)FROM entitlement_spends_v1').fetchone()[0],0)
 def test_pinned_bank_changed_content_and_wrong_grade_are_excluded(self):
  self.child();self.seeds('question_thinking',3)
  with api.connect(self.path,True)as db:
   db.execute("UPDATE signup_trial_bank_v1 SET content_sha256='bad'")
   self.assertEqual(trials.pool(db,self.sid,5,'question_thinking'),[])
   self.assertEqual(trials.pool(db,self.sid,4,'question_thinking'),[])
 def test_paid_upgrade_uses_regular_wallet_not_trial(self):
  self.child()
  with api.connect(self.path,True)as db:
   db.execute('UPDATE accounts SET vip_plus_expires_at=?WHERE id=?',(api.stamp(api.now()+timedelta(days=30)),self.session['account_id']))
   self.assertIsNone(trials.current(db,self.sid));self.assertIsNone(wallet.snapshot(db,self.sid)['signupTrial'])
   self.assertEqual(wallet.snapshot(db,self.sid)['balances']['question_advanced']['remaining'],100)
 def test_google_only_challenge_requires_5bmath_password(self):
  self.child()
  with api.connect(self.path,True)as db:db.execute("UPDATE family_accounts SET password_hash='google-only:fixture'WHERE id=?",(self.fid,))
  with self.assertRaises(api.APIError)as e:self.client.call('parent/unlock',{'password':self.password})
  self.assertEqual(e.exception.code,'family_password_setup_required')
 def test_legacy_pin_elevation_cannot_read_parent_data(self):
  self.child();self.client.call('parent/unlock',{'password':self.password})
  with api.connect(self.path,True)as db:db.execute('UPDATE family_devices SET parent_password_verified=0')
  result=self.client.call('state');self.assertNotEqual(result['scope'],'parent_full');self.assertNotIn('email',result['family'])
  with self.assertRaises(api.APIError):self.client.call('parent/overview')
 def test_general_school_and_thinking_have_independent_caps(self):
  for kind,count,school in [('exam_general',10,''),('exam_school',10,'cau-giay'),('question_thinking',3,'')]:
   with self.subTest(kind=kind):
    if not hasattr(self,'sid'):self.child()
    self.seeds(kind,count,school)
    # Complete only this isolated fixture's previous attempt between exports.
    with api.connect(self.path,True)as db:
     for attempt in db.execute("SELECT * FROM exam_attempts WHERE student_id=?AND status='in_progress'",(self.sid,)).fetchall():api.submit(db,api.owned_attempt(db,self.session,attempt['exam_id']))
    body={'school':school}if school else {}
    result=self.create(kind,count,**body)
    with api.connect(self.path)as db:
     self.assertEqual(trials.snapshot(db,self.sid)['balances'][kind]['remaining'],0)
     self.assertEqual(db.execute('SELECT count(*)FROM exam_items WHERE exam_id=?',(result['examId'],)).fetchone()[0],count)
    with self.assertRaises(api.APIError)as e:self.create(kind,count,**body)
    self.assertEqual(e.exception.status,402)
 def test_existing_accounts_are_not_retroactively_enrolled(self):
  with api.connect(self.path,True)as db:
   db.execute('DELETE FROM family_signup_trials_v1 WHERE family_id=?',(self.fid,))
  self.child()
  with api.connect(self.path)as db:self.assertIsNone(trials.current(db,self.sid));self.assertEqual(membership(db,self.session),'Free')
 def test_free_cannot_view_even_first_series_video(self):
  self.child()
  with api.connect(self.path,True)as db:
   db.execute('UPDATE family_signup_trials_v1 SET starts_at=?,ends_at=?WHERE family_id=?',(api.stamp(api.now()-timedelta(days=8)),api.stamp(api.now()-timedelta(days=1)),self.fid))
   for position in (1,2,3):db.execute("INSERT INTO series_videos(series_slug,position,title,media_url,published)VALUES('giai-de-10-phut',?,'Video QA','https://example.test/video',1)",(position,))
   self.assertTrue(premium.series(db,self.session)['series'])
   for row in premium.series(db,self.session)['series']:
    self.assertEqual(row['freePreviewCount'],0)
    for v in row['videos']:
     self.assertFalse(v['accessible'])
     with self.assertRaises(api.APIError)as e:premium.video(db,self.session,v['id'])
     self.assertEqual(e.exception.status,403)
 def test_trial_can_buy_vip_and_vip_plus_without_waiting_for_expiry(self):
  self.child();self.client.call('parent/unlock',{'password':self.password})
  for plan in ('VIP','VIP+'):
   cart=self.client.call('cart')['cart']
   result=self.client.call('cart/items/upsert',{'studentId':self.sid,'plan':plan,'period':'month','revision':cart['revision']})
   preview=self.client.call('cart/preview',{'revision':result['cart']['revision']})
   self.assertTrue(preview['quoteHash'])
 def test_trial_cannot_allocate_from_legacy_or_scheduled_pools(self):
  from backend import learning_journey as journey,premium_content as premium
  self.child()
  with api.connect(self.path,True)as db:
   for allocate in (lambda:api.create_exam(db,self.session,{'count':10,'requestKey':secrets.token_hex(12)}),lambda:premium.issue_exam(db,self.session,{},secrets.token_hex(12),'QA')):
    with self.assertRaises(api.APIError)as e:allocate()
    self.assertEqual(e.exception.status,403)
   event={'status':'published','grade':5,'kind':'practice'}
   with patch.object(journey,'event',return_value=event),self.assertRaises(api.APIError)as e:journey.start(db,self.session,'qa-event',{'requestKey':secrets.token_hex(12)})
   self.assertEqual(e.exception.status,403)
 def test_checkout_describes_same_unlock_counts_as_plan_cards(self):
  from backend.payments import checkout_preview
  self.child()
  with api.connect(self.path)as db:
   for plan,period,quantity in [('VIP','month',1),('VIP+','month',2),('VIP','year',10),('VIP+','year',20)]:
    result=checkout_preview(db,self.session,{'plan':plan,'period':period})['preview']
    self.assertIn(str(quantity)+' lượt mở khóa linh vật khi mua gói; không hết hạn.',result['rights'])
