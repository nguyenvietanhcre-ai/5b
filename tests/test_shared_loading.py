import json,sqlite3,unittest
from unittest.mock import patch
from backend.read_memo import ReadMemo
from backend import public_metadata,platform_api as api
import test_capacity_family_catalogue as fixtures

class ReadMemoTests(unittest.TestCase):
 def test_read_snapshot_required_and_named_values_distinct(self):
  db=sqlite3.connect(':memory:');self.addCleanup(db.close)
  with self.assertRaises(ValueError):ReadMemo(db)
  db.execute('PRAGMA query_only=ON');db.execute('BEGIN');memo=ReadMemo(db)
  self.assertEqual(memo.execute('SELECT :n',{'n':1}).fetchone(),(1,))
  self.assertEqual(memo.execute('SELECT :n',{'n':2}).fetchone(),(2,))
  self.assertEqual(memo.execute('SELECT :n',{'n':1}).fetchall(),[(1,)])
  with self.assertRaises(sqlite3.OperationalError):memo.execute('CREATE TABLE unsafe(id)')
 def test_rows_are_independent_and_query_runs_once(self):
  db=sqlite3.connect(':memory:');self.addCleanup(db.close);db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
  trace=[];db.set_trace_callback(trace.append);memo=ReadMemo(db)
  a=memo.execute('SELECT 1 UNION ALL SELECT 2');b=memo.execute('SELECT 1 UNION ALL SELECT 2')
  self.assertEqual(a.fetchone(),(1,));self.assertEqual(b.fetchall(),[(1,),(2,)])
  self.assertEqual(a.fetchall(),[(2,)]);self.assertEqual(sum(s.startswith('SELECT 1')for s in trace),1)

class SelectedCatalogueTests(fixtures.FamilyCatalogueCapacityTests):
 def test_only_selected_owned_child_and_foreign_rejected(self):
  sid=self.session['student_id'];self.client.path='/api/family/cart/catalog?childId='+str(sid)
  actual=self.request();self.assertEqual(list(actual['balances']),[str(sid)])
  self.client.path='/api/family/cart/catalog?childId=999999999'
  with self.assertRaises(api.APIError)as error:self.request()
  self.assertEqual(error.exception.status,403)
 def test_brief_and_summary_never_scan_inventory(self):
  with patch('backend.family_cart._catalogue',side_effect=AssertionError('No inventory scan')),patch('backend.purchased_credits.catalogue',side_effect=AssertionError('No inventory scan')):
   self.client.path='/api/family/cart/brief';value=self.request();self.assertEqual(value['cart']['items'],[])
   self.client.path='/api/family/cart/summary';self.assertEqual(self.request()['count'],0)
 def test_persistent_projection_rejects_stale_revision(self):
  with api.connect(self.path,True)as db:
   identity,generation=db.execute('SELECT identity,generation FROM practice_inventory_revision_v1').fetchone()
   db.execute('INSERT INTO public_metadata_snapshots_v1 VALUES(?,?,?,?,?)',(identity,generation,api.packed(('test',5)),json.dumps({'count':7}),api.stamp()))
   self.assertEqual(public_metadata.lookup(db,('test',5)),{'count':7})
   db.execute('UPDATE practice_inventory_revision_v1 SET generation=generation+1')
   self.assertIsNone(public_metadata.lookup(db,('test',5)))
 def test_plan_session_never_loads_practice_or_full_view(self):
  with api.connect(self.path)as db:
   with patch('backend.practice_exports.catalogue',side_effect=AssertionError('No full practice bootstrap')):
    result=api.plan_view(db,{**self.session,'csrf_token':'qa-plans-only'})
   self.assertTrue(result['partial']);self.assertEqual(result['account']['id'],self.session['account_id'])
 def test_projected_legacy_counts_equal_authoritative_selector(self):
  from backend import purchased_credits
  from backend.question_bank import published_version_ids
  from datetime import timedelta
  for tier in ('Free','VIP','VIP+'):
   with api.connect(self.path,True)as db:
    expiry=api.stamp(api.now()+timedelta(days=30))
    db.execute('UPDATE accounts SET vip_expires_at=?,vip_plus_expires_at=? WHERE id=?',(expiry if tier=='VIP'else None,expiry if tier=='VIP+'else None,self.session['account_id']))
   with api.connect(self.path)as db:
    expected=[len(published_version_ids(db,5,n,session=self.session,purpose='practice'))for n in (1,2,3,4)]
    self.assertEqual(purchased_credits.main_inventory(db,self.session,5),(sum(expected),max(expected)))
 def test_warm_catalogue_has_no_per_question_source_scan(self):
  public_metadata.warm(self.path)
  self.client.path='/api/family/cart/catalog?childId='+str(self.session['student_id'])
  with patch('backend.question_bank.published_version_ids',side_effect=AssertionError('No scan')),patch('backend.cdnc_bank.info',side_effect=AssertionError('No scan')):
   self.assertIn(str(self.session['student_id']),self.request()['balances'])
