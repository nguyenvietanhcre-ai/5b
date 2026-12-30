"""Family profile cap with real SQLite transactions; no live accounts or services."""
import secrets
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend import family_accounts as family, platform_api as api
from backend.arena import Arena
from backend.database import initialize
from backend.website_legal import VERSION
from test_family_referrals_v4 import FamilyClient


class FamilyChildLimitTests(unittest.TestCase):
    def setUp(self):
        root = getattr(self,'test_root',None) or (Path('/qa/test-databases') if Path('/qa').exists() else Path(__file__).resolve().parents[2] / 'test-databases')
        root.mkdir(parents=True,exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'child-limit.sqlite3'
        initialize(self.path)
        api.initialize_catalog(self.path)
        self.server = SimpleNamespace(database_path=self.path, review_upgrades=False, arena=Arena())
        p = patch.object(api, 'ITERATIONS', 1000)
        p.start()
        self.addCleanup(p.stop)
        self.client, self.registered = self.register()
        self.fid = self.registered['family']['id']

    def register(self, child=None):
        client = FamilyClient(self.server)
        email = secrets.token_hex(8) + '@example.test'
        body = {'email': email, 'password': 'isolated-parent-password', 'requestKey': secrets.token_hex(16),
                'legalConsent': {'accepted': True, 'version': VERSION, 'name': 'Ba mẹ QA', 'contact': email, 'role': 'parent'}}
        if child is not None:
            body['child'] = child
        return client, client.call('register', body)

    def body(self, index):
        return {'name': 'Con QA ' + str(index), 'age': 10, 'requestKey': secrets.token_hex(16)}

    def unlock(self, client=None):
        return (client or self.client).call('parent/unlock', {'password': 'isolated-parent-password'})

    def add(self, index, client=None):
        body = self.body(index)
        return (client or self.client).call('children/add', body), body

    def created_counts(self):
        tables = ('accounts', 'students', 'family_children', 'student_companions', 'learning_preferences',
                  'website_account_consents', 'family_child_consents', 'entitlement_grants_v1', 'family_signup_trials_v1')
        with api.connect(self.path) as db:
            return {table: db.execute('SELECT count(*) FROM ' + table).fetchone()[0] for table in tables}

    def assert_limit(self, client=None):
        before = self.created_counts()
        with self.assertRaises(api.APIError) as caught:
            self.add(4, client)
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(caught.exception.code, 'family_child_limit_reached')
        self.assertEqual(self.created_counts(), before)

    def test_first_three_allowed_fourth_rejected_without_orphan_rows(self):
        self.assertEqual(self.registered['childCapacity'], {'limit': 3, 'used': 0, 'remaining': 3, 'canAdd': True})
        # The minimal first-child flow remains available before parent unlock.
        first, _ = self.add(1)
        self.assertEqual(first['childCapacity']['used'], 1)
        self.assertFalse(first['childCapacity']['canAdd'])
        self.unlock()
        for index in (2, 3):
            state, _ = self.add(index)
            self.assertEqual(state['childCapacity']['used'], index)
            self.assertEqual(state['childCapacity']['remaining'], 3-index)
        self.assertFalse(state['childCapacity']['canAdd'])
        self.assert_limit()
        with api.connect(self.path) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())

    def test_third_request_replay_succeeds_at_cap_and_mismatch_does_not(self):
        self.unlock()
        for index in (1, 2, 3):
            state, body = self.add(index)
        before = self.created_counts()
        repeated = self.client.call('children/add', body)
        self.assertEqual(repeated['addedChildId'], state['addedChildId'])
        with self.assertRaises(api.APIError) as caught:
            self.client.call('children/add', {**body, 'name': 'Tên khác QA'})
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(self.created_counts(), before)

    def test_two_devices_competing_for_last_slot_create_exactly_one(self):
        self.unlock()
        self.add(1)
        self.add(2)
        barrier = threading.Barrier(2)

        def attempt(index):
            client = FamilyClient(self.server)
            client.headers['Cookie'] = self.client.headers['Cookie']
            client.csrf, client.context = self.client.csrf, self.client.context
            barrier.wait(timeout=10)
            try:
                return self.add(index, client)[0]['addedChildId']
            except api.APIError as error:
                return error.code

        before = self.created_counts()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, (3, 4)))
        self.assertEqual(sum(type(value) is int for value in results), 1)
        self.assertEqual(results.count('family_child_limit_reached'), 1)
        after = self.created_counts()
        for table in ('accounts', 'students', 'family_children', 'student_companions', 'learning_preferences',
                      'website_account_consents', 'family_child_consents'):
            self.assertEqual(after[table], before[table]+1, table)
        self.assertEqual(after['family_signup_trials_v1'], before['family_signup_trials_v1'])

    def test_inactive_profile_still_counts_towards_created_limit(self):
        self.unlock()
        for index in (1, 2, 3):
            state, _ = self.add(index)
        sid = state['addedChildId']
        with api.connect(self.path, True) as db:
            db.execute("UPDATE accounts SET status='suspended' WHERE id=(SELECT account_id FROM students WHERE id=?)", (sid,))
        state = self.client.call('state')
        self.assertEqual(len(state['children']), 2)
        self.assertEqual(state['childCapacity']['used'], 3)
        self.assertEqual(state['childCapacity']['remaining'], 0)
        self.assert_limit()

    def test_legacy_registration_child_uses_the_same_three_profile_limit(self):
        client, state = self.register({'name': 'Con đăng ký QA', 'age': 10})
        self.assertEqual(len(state['children']), 1)
        self.assertEqual(state['childCapacity']['used'], 1)
        self.unlock(client)
        self.add(2, client)
        self.add(3, client)
        self.assert_limit(client)

    def test_child_only_device_does_not_receive_sibling_capacity(self):
        self.unlock()
        for index in (1, 2, 3):
            state, _ = self.add(index)
        state = self.client.call('devices/configure', {'childOnly': True, 'childId': state['addedChildId'], 'remember': True})
        self.assertEqual(len(state['children']), 1)
        self.assertEqual(state['childCapacity'], {'limit': 3, 'canAdd': False})
        self.assertEqual(self.client.call('state')['childCapacity'], {'limit': 3, 'canAdd': False})

    def test_google_password_pending_does_not_allow_child_creation(self):
        with api.connect(self.path, True) as db:
            db.execute("UPDATE family_accounts SET password_hash='google-only:synthetic-fixture' WHERE id=?", (self.fid,))
        state = self.client.call('state')
        self.assertTrue(state['onboarding']['needsPassword'])
        self.assertFalse(state['childCapacity']['canAdd'])
        before = self.created_counts()
        with self.assertRaises(api.APIError) as caught:
            self.add(1)
        self.assertEqual(caught.exception.code, 'family_password_setup_required')
        self.assertEqual(self.created_counts(), before)

    def test_existing_family_above_limit_keeps_profiles_and_cannot_add(self):
        self.unlock()
        # Fixture only: represents a family retained from before the new policy.
        with patch.object(family, 'MAX_CHILDREN', 4):
            for index in (1, 2, 3, 4):
                self.add(index)
        state = self.client.call('state')
        self.assertEqual(len(state['children']), 4)
        self.assertEqual(state['childCapacity'], {'limit': 3, 'used': 4, 'remaining': 0, 'canAdd': False})
        self.assert_limit()
