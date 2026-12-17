import json,unittest
from contextlib import contextmanager
from unittest.mock import patch
from backend import platform_api as api,practice_bootstrap,public_metadata,practice_inventory_cache,history_projection
import test_practice_unlocks_v2 as fixtures


class PageBootstrapTests(unittest.TestCase):
    def setUp(self):fixtures.PracticeUnlockTests.setUp(self)

    def test_profile_preserves_visible_summary_and_wallet_without_other_page_history(self):
        fixtures.PracticeUnlockTests.grant(self,'exam_general',3)
        value=self.client.call('page-bootstrap?view=profile')
        self.assertTrue(value['snapshot']['authenticated']);self.assertIsNone(value['practice'])
        self.assertEqual(value['snapshot']['lessons'],[])
        for key in ('exams','battles','activity'):self.assertEqual(value['snapshot']['state'][key],{})
        old=self.client.call('session?view=study')
        self.assertEqual(value['snapshot']['personalSummary']['study'],old['personalSummary']['study'])
        self.assertEqual(value['snapshot']['personalSummary']['continueStudy'],old['personalSummary']['continueStudy'])
        self.assertNotIn('member-entitlements',value['initialReads'])
        balance=self.client.call('member-entitlements?view=balance')
        self.assertNotIn('sourceCounts',balance)
        self.assertEqual(value['initialReads']['member-entitlements?view=balance']['balances'],balance['balances'])
        self.assertNotIn('sourceCounts',value['initialReads']['member-entitlements?view=balance'])
        self.assertEqual(balance['balances'],self.client.call('member-entitlements')['balances'])
        self.assertEqual(value['initialReads']['personal/notifications'],self.client.call('personal/notifications'))

    def test_view_cannot_select_another_principal_and_missing_auth_has_no_private_seed(self):
        with self.assertRaises(api.APIError):self.client.call('page-bootstrap?view=profile&studentId=1')
        self.client.headers.pop('Cookie',None)
        result=self.client.call('page-bootstrap?view=profile')
        self.assertFalse(result['snapshot']['authenticated']);self.assertNotIn('initialReads',result)

    def test_warm_bootstrap_is_read_only_and_session_revocation_is_immediate(self):
        self.client.call('page-bootstrap?view=profile');sql=[];real=api.connect
        @contextmanager
        def trace(*args,**kwargs):
            with real(*args,**kwargs)as db:
                db.set_trace_callback(sql.append)
                try:yield db
                finally:db.set_trace_callback(None)
        with patch.object(api,'connect',trace):self.client.call('page-bootstrap?view=profile')
        self.assertFalse(any(s.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','BEGIN IMMEDIATE'))for s in sql))
        with api.connect(self.path,True)as db:db.execute("UPDATE auth_sessions SET expires_at='2000-01-01T00:00:00Z'")
        self.assertFalse(self.client.call('page-bootstrap?view=profile')['snapshot']['authenticated'])

    def test_stock_uses_exact_persisted_revision_and_not_full_inventory(self):
        expected={'question_advanced':121,'question_thinking':71,'exam_general':41,'exam_school':9}
        with api.connect(self.path,True)as db:
            revision=db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone()
            db.execute('INSERT OR REPLACE INTO public_metadata_snapshots_v1 VALUES(?,?,?,?,?)',(*revision,api.packed(('store-stock',5)),api.packed(expected),api.stamp()))
        with patch.object(public_metadata,'stock',side_effect=AssertionError('Source scan forbidden on a warm projection')):
            self.assertEqual(self.client.call('member-entitlements')['sourceCounts'],{k:expected[k]for k in ('question_advanced','question_thinking','exam_general')})

    def test_display_seed_matches_owned_notification_endpoints(self):
        result=self.client.call('page-bootstrap?view=profile')
        for path in ('question-feedback/notices','learning-journey/notifications'):
            self.assertEqual(result['initialReads'][path],self.client.call(path))

    def test_final_snapshot_rechecks_auth_after_projection(self):
        # The test DB uses rollback journaling; end the readonly snapshot before
        # writing via a second connection, exactly at the final-check boundary.
        real=practice_bootstrap.reader;count=0
        @contextmanager
        def reader(*args,**kwargs):
            nonlocal count
            with real(*args,**kwargs)as db:yield db
            count+=1
            if count==1:
                with api.connect(self.path,True)as writer:writer.execute("UPDATE auth_sessions SET expires_at='2000-01-01T00:00:00Z'")
        with patch.object(practice_bootstrap,'reader',reader):
            with self.assertRaises(api.APIError)as caught:self.client.call('page-bootstrap?view=identity')
        self.assertEqual(caught.exception.status,403)
