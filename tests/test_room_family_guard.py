import unittest
from pathlib import Path
import test_family_child_limit as fixtures
from backend import platform_api as api, family_accounts as family
from backend.room_authority import read_session


class RoomFamilyGuardTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.FamilyChildLimitTests('test_first_three_allowed_fourth_rejected_without_orphan_rows')
        self.fixture.test_root = Path(__file__).resolve().parents[1]/'tmp_test/family-guard'
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.add(1)
        self.client = self.fixture.client
        self.client.headers.update({'X-CSRF-Token':self.client.csrf,'X-Family-Context':self.client.context})

    def test_game_post_authentication_remains_a_read_only_snapshot(self):
        # Use the actual family's child-selection route and current context.
        state = self.client.call('state')
        child = state['children'][0]
        self.client.call('select', {'childId': child['id']})
        self.client.headers.update({'X-CSRF-Token':self.client.csrf,'X-Family-Context':self.client.context})
        self.client.command = 'POST'
        self.client.path = '/api/v1/arena'
        with api.connect(self.fixture.path) as db:
            db.execute('PRAGMA query_only=ON')
            trace = []
            db.set_trace_callback(trace.append)
            result = read_session(self.client, db)
            db.set_trace_callback(None)
        self.assertIsNotNone(result)
        self.assertFalse(any(s.lstrip().upper().startswith(('BEGIN IMMEDIATE','INSERT','UPDATE','DELETE','REPLACE')) for s in trace))

    def test_password_setup_gate_is_not_bypassed_by_the_read_adapter(self):
        with api.connect(self.fixture.path, True) as db:
            row = family._row(self.client, db)
            db.execute("UPDATE family_accounts SET password_hash='google-only:synthetic' WHERE id=?", (row['family_id'],))
        self.client.command = 'POST'
        self.client.path = '/api/v1/arena'
        with api.connect(self.fixture.path) as db:
            with self.assertRaises(api.APIError):
                read_session(self.client, db)


if __name__ == '__main__':
    unittest.main()
