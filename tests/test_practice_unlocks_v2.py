import json,secrets,tempfile,unittest,sqlite3
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from backend import platform_api as api
from backend.database import initialize
from backend.arena import Arena
from backend import mascot_unlocks,member_entitlements,entitlement_ledger,practice_exports,school_exams,school_catalogue
from test_platform_api import Client

class PracticeUnlockTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.path=Path(self.temp.name)/'qa.sqlite3'
  initialize(self.path);api.seed_catalog(self.path)
  self.client=Client(SimpleNamespace(database_path=self.path,review_upgrades=True,arena=Arena(),native_python_backend=True))
  result=self.client.call('auth/register',{'login':'qa-'+secrets.token_hex(5),'password':secrets.token_urlsafe(14),'name':'Bạn kiểm thử','birthYear':api.academic()[0]-10})
  with api.connect(self.path) as db:self.session=dict(db.execute('SELECT s.id student_id,s.account_id,a.birth_year FROM students s JOIN accounts a ON a.id=s.account_id').fetchone())

 def grant(self,kind,n):
  with api.connect(self.path,True) as db:entitlement_ledger.grant(db,self.session['student_id'],kind,'test-'+secrets.token_hex(5),n,api.stamp())

 def test_new_account_only_sprout_and_owned_switching_free(self):
  snap=self.client.call('session');self.assertEqual(snap['state']['unlockedMascots'],['sprout']);self.assertEqual(snap['state']['companionChangesRemaining'],0)
  with self.assertRaises(api.APIError) as error:self.client.call('mascot',{'mascot':'cat'})
  self.assertEqual(error.exception.status,402)
  self.grant('mascot',2)
  for code,remaining in [('cat',1),('sprout',1),('cat',1),('dog',0),('cat',0)]:
   snap=self.client.call('mascot',{'mascot':code});self.assertEqual(snap['state']['mascot'],code);self.assertEqual(snap['state']['companionChangesRemaining'],remaining)
  self.assertEqual(set(snap['state']['unlockedMascots']),{'sprout','cat','dog'})

 def test_payment_awards_once_month_year_and_no_monthly_mascot(self):
  sid=self.session['student_id'];aid=self.session['account_id']
  with api.connect(self.path,True) as db:
   for index,(tier,period,quantity) in enumerate([('VIP','month',1),('VIP','year',10),('VIP+','month',2),('VIP+','year',20)]):
    when=api.stamp();db.execute("INSERT INTO payment_orders(account_id,reference,amount,created_at,kind,vip_months,vip_unit_price,subscription_plan,subscription_period,status,paid_at,purchase_type) VALUES(?,?,1,?,'vip',?,?,?,?,'paid',?,'subscription')",(aid,'QA'+str(index),when,12 if period=='year' else 1,100000,tier,period,when))
    before=member_entitlements.snapshot(db,sid)['balances']['mascot']['remaining']
    self.assertEqual(before,sum([1,10,2,20][:index+1]));self.assertEqual(member_entitlements.snapshot(db,sid)['balances']['mascot']['remaining'],before)
   self.assertEqual(db.execute("SELECT count(*) FROM entitlement_grants_v1 WHERE kind='mascot'").fetchone()[0],4)

 def test_balance_allows_free_to_use_premium_no_debit_if_source_missing(self):
  self.grant('question_thinking',2)
  self.assertEqual(self.client.call('session')['account']['membership'],'Free')
  with self.assertRaises(api.APIError) as error:self.client.call('practice-exports',{'kind':'question_thinking','level':'+3+','count':1,'requestKey':secrets.token_hex(10)})
  self.assertEqual(error.exception.status,409)
  self.assertEqual(self.client.call('member-entitlements')['balances']['question_thinking']['remaining'],2)
  with self.assertRaises(api.APIError):self.client.call('practice-exports',{'kind':'question_advanced','level':'+3','count':1,'requestKey':secrets.token_hex(10)})

 def test_wallet_success_retry_mismatch_and_atomic_failure(self):
  self.grant('question_advanced',3)
  with api.connect(self.path) as db:ids=[r[0] for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 4")]
  body={'kind':'question_advanced','level':'+1','count':2,'requestKey':secrets.token_hex(10)}
  with patch.object(practice_exports,'pool',return_value=ids):
   first=self.client.call('practice-exports',body)['exam'];self.assertIn('CĐNC',first['title']);self.assertIn('+1',first['title'])
   self.assertEqual(self.client.call('practice-exports',body)['exam']['id'],first['id'])
   self.assertEqual(self.client.call('member-entitlements')['balances']['question_advanced']['remaining'],1)
   with self.assertRaises(api.APIError):self.client.call('practice-exports',{**body,'level':'+2'})
   with self.assertRaises(api.APIError):self.client.call('practice-exports',{**body,'requestKey':secrets.token_hex(10)})
  self.assertEqual(self.client.call('member-entitlements')['balances']['question_advanced']['remaining'],1)

 def test_sgk_never_spends_wallet_and_retry_is_idempotent(self):
  with api.connect(self.path) as db:ids=[r[0] for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 4")]
  body={'kind':'sgk','count':2,'requestKey':secrets.token_hex(10)}
  with patch.object(practice_exports,'pool',return_value=ids):
   result=self.client.call('practice-exports',body);self.assertTrue(result['exam']['title'].startswith('SGK - '));self.assertEqual(result['exam']['id'],self.client.call('practice-exports',body)['exam']['id'])
  with api.connect(self.path) as db:self.assertEqual(db.execute('SELECT count(*) FROM entitlement_spends_v1').fetchone()[0],0)

 def test_exact_practice_levels_use_only_pinned_metadata(self):
  self.assertEqual(practice_exports.LEVEL_KINDS,{'0':'question_advanced','+1':'question_advanced','+2':'question_advanced','+3':'question_thinking','+3+':'question_thinking'})
  with api.connect(self.path,True) as db:
   self.assertEqual(practice_exports.pool(db,5,'question_advanced','+1'),[])
   self.assertEqual(practice_exports.pool(db,5,'question_thinking','+3+'),[])

 def test_legacy_combined_allocator_cannot_bypass_wallet(self):
  with patch('backend.sgk_free_bank.active',return_value=True):
   with self.assertRaises(api.APIError) as error:self.client.call('exams',{'count':10,'requestKey':secrets.token_hex(10)})
   self.assertEqual(error.exception.status,402)

if __name__=='__main__':unittest.main()
