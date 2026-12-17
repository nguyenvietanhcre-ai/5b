from contextlib import contextmanager
from unittest.mock import patch
import unittest
import test_family_child_limit as fixtures
from backend import platform_api as api

class FamilyStateReadContractTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.FamilyChildLimitTests('test_first_three_allowed_fourth_rejected_without_orphan_rows')
        self.addCleanup(self.fixture.doCleanups);self.fixture.setUp();self.client=self.fixture.client
    @contextmanager
    def observe(self):
        original=api.connect;trace=[];writers=[]
        @contextmanager
        def traced(path,write=False):
            writers.append(write)
            with original(path,write)as db:
                db.raw_connection.set_trace_callback(trace.append)
                try:yield db
                finally:db.raw_connection.set_trace_callback(None)
        with patch.object(api,'connect',traced):yield trace,writers
    def test_get_state_does_not_open_writer_or_touch_wallets(self):
        self.fixture.add(1)
        with self.observe()as(trace,writers):result=self.client.call('state')
        self.assertEqual(len(result['children']),1);self.assertNotIn(True,writers)
        self.assertFalse(any(s.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','REPLACE','BEGIN IMMEDIATE'))for s in trace))
        self.assertFalse(any('entitlement_'in s or 'family_signup_trials'in s for s in trace))
        self.assertNotIn('companionChangesRemaining',result['children'][0])
    def test_family_state_reads_do_not_grow_with_siblings(self):
        self.fixture.add(1);self.fixture.unlock();counts=[]
        for children in [1,3]:
            if children==3:self.fixture.add(2);self.fixture.add(3)
            self.client.call('state')
            with self.observe()as(trace,writers):result=self.client.call('state')
            self.assertEqual(len(result['children']),children);self.assertNotIn(True,writers)
            counts.append(sum(s.lstrip().upper().startswith('SELECT')for s in trace))
        self.assertEqual(counts[0],counts[1])
    def test_presence_refresh_is_explicit_post_and_requires_csrf(self):
        self.fixture.add(1)
        with self.observe()as(trace,writers):result=self.client.call('state',{})
        self.assertTrue(result['authenticated']);self.assertIn(True,writers)
        self.client.csrf='wrong'
        with self.assertRaises(api.APIError)as error:self.client.call('state',{})
        self.assertEqual(error.exception.status,403)

    def test_child_principal_reuses_verified_roster_without_loading_account_payload(self):
        from backend import family_accounts as family
        self.fixture.add(1)
        with api.connect(self.fixture.path)as db:
            row=family._row(self.client,db);child=family._children(db,row)[0];sql=[]
            db.set_trace_callback(sql.append);principal=family._mapped(db,row,child);db.set_trace_callback(None)
        self.assertEqual(sql,[])
        self.assertEqual(principal['account_id'],child['account_id']);self.assertEqual(principal['student_id'],child['student_id'])
        self.assertEqual(principal['birth_year'],child['birth_year']);self.assertEqual(principal['family_context'],row['context'])
        self.assertNotIn('password_hash',principal);self.assertNotIn('vip_expires_at',principal)

if __name__=='__main__':unittest.main()
