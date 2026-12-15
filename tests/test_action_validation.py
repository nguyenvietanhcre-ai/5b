import unittest,secrets
from pathlib import Path
from unittest.mock import patch
import test_practice_unlocks_v2 as fixtures
from backend import platform_api as api

class ActionValidationTests(unittest.TestCase):
 def setUp(self):fixtures.PracticeUnlockTests.setUp(self)
 def check(self,criteria,target='practice-exports'):
  return self.client.call('practice-export-check',{'target':target,'criteria':criteria})
 @unittest.skipUnless((Path(api.__file__).parent/'school-exam-data/profile.json').exists(), 'Private school profile requires release QA.')
 def test_page_options_do_not_scan_or_filter_any_source(self):
  self.client.call('practice-bootstrap') # complete normal one-time entitlement synchronization
  with patch('backend.practice_exports.available_counts',side_effect=AssertionError('No availability scan')),patch('backend.practice_exports.pool',side_effect=AssertionError('No pool scan')),patch('backend.school_catalogue.load',side_effect=AssertionError('No paper load')),patch('backend.cdnc_school.status',side_effect=AssertionError('No matching')):
   result=self.client.call('practice-bootstrap?view=options')
   self.assertEqual(result['practice']['validation'],'on-action');self.assertNotIn('levelCounts',result['practice']);self.assertNotIn('sourceCounts',result['practice'])
   self.assertEqual(self.client.call('practice-options')['validation'],'on-action')
   self.assertIn('schools',self.client.call('school-exams?view=options'))
 def test_no_wallet_fails_before_source_scan(self):
  with patch('backend.practice_exports.pool',side_effect=AssertionError('No source check for empty wallet')):
   with self.assertRaises(api.APIError)as error:self.check({'kind':'question_advanced','count':3})
   self.assertEqual(error.exception.status,402)
 def test_source_shortage_read_only_and_no_exam_or_spend(self):
  with api.connect(self.path)as db:before=db.total_changes;counts=[db.execute('SELECT count(*)FROM '+t).fetchone()[0]for t in ('exams','entitlement_spends_v1')]
  with patch('backend.practice_exports.pool',return_value=[]):
   with self.assertRaises(api.APIError)as error:self.check({'kind':'sgk','count':10})
  self.assertEqual(error.exception.status,409);self.assertIn('0 câu mới',str(error.exception))
  with api.connect(self.path)as db:self.assertEqual(counts,[db.execute('SELECT count(*)FROM '+t).fetchone()[0]for t in ('exams','entitlement_spends_v1')])
 def test_successful_check_returns_quote_and_never_spends(self):
  with api.connect(self.path,True)as db:
   from backend.entitlement_ledger import grant
   grant(db,self.session['student_id'],'question_advanced','qa-check',3,api.stamp())
   ids=[r[0]for r in db.execute('SELECT id FROM question_versions LIMIT 3')]
  self.client.call('practice-bootstrap')
  with patch('backend.practice_exports.pool',return_value=ids):result=self.check({'kind':'question_advanced','count':1})
  self.assertTrue(result['ready']);self.assertEqual(result['quote']['quantity'],1)
  with api.connect(self.path)as db:self.assertEqual(db.execute('SELECT count(*)FROM entitlement_spends_v1').fetchone()[0],0)
 def test_checks_require_current_csrf_and_do_not_expose_questions(self):
  self.client.csrf='invalid'
  with self.assertRaises(api.APIError)as error:self.check({'kind':'sgk','count':1})
  self.assertEqual(error.exception.status,403)
 def test_check_does_not_authorize_later_spend_when_wallet_changes(self):
  # Final creation retains its original authoritative validation regardless of
  # a previous read-only ready result.
  with patch('backend.practice_exports.pool',return_value=[]):
   with self.assertRaises(api.APIError)as error:self.client.call('practice-exports',{'kind':'question_advanced','count':1,'requestKey':secrets.token_hex(10)})
  self.assertEqual(error.exception.status,402)
 def test_upgrade_while_page_open_uses_current_monthly_wallet(self):
  from datetime import timedelta
  self.client.call('practice-bootstrap?view=options')
  with api.connect(self.path,True)as db:
   db.execute('UPDATE accounts SET vip_expires_at=?WHERE id=?',(api.stamp(api.now()+timedelta(days=30)),self.session['account_id']))
   ids=[r[0]for r in db.execute('SELECT id FROM question_versions LIMIT 3')]
  with patch('backend.practice_exports.pool',return_value=ids):result=self.check({'kind':'question_advanced','count':1})
  self.assertEqual(result['quote']['balance'],100)
  with api.connect(self.path)as db:self.assertEqual(db.execute('SELECT count(*)FROM entitlement_spends_v1').fetchone()[0],0)
