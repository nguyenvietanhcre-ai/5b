import unittest
import test_room_admission as admissions
from backend.room_admission import reserve_new, activate
from backend.room_authority import authorize
from backend.platform_api import APIError, read_session
from test_room_runtime import NOW


class AuthorityTests(unittest.TestCase):
    setUpClass = classmethod(admissions.AdmissionTests.setUpClass.__func__)
    tearDownClass = classmethod(admissions.AdmissionTests.tearDownClass.__func__)

    def setUp(self):
        admissions.AdmissionTests.setUp(self)
        self.prepared = admissions.AdmissionTests.prepared.__get__(self)
        _, _, snapshot = self.prepared()
        self.handler = self.clients[0]
        self.handler.headers['X-CSRF-Token'] = self.handler.csrf
        self.handler.headers['Origin'] = 'http://localhost:8765'
        session = read_session(self.handler, self.db)
        self.r = reserve_new(self.handler, self.db, session, 'synthetic', {'requestKey': 'synthetic-authorize1'}, snapshot, NOW)
        self.rid = snapshot['room']['id']
        activate(self.db, self.r['roomKey'], self.r['actor'], self.r['controlId'], {'identity': self.r['roomKey'], 'initialized': True})

    def test_owner_is_authorized_with_current_generation(self):
        value = authorize(self.handler, self.db, 'duel', self.rid, 'POST', {'action': 'state'})
        self.assertEqual(value['actor'], self.r['actor'])

    def test_unrelated_student_cannot_read_room(self):
        with self.assertRaises(APIError) as error:
            authorize(self.clients[1], self.db, 'duel', self.rid, 'GET')
        self.assertEqual(error.exception.status, 403)

    def test_logout_is_effective_without_waiting_for_cached_credential_expiry(self):
        authorize(self.handler, self.db, 'duel', self.rid, 'GET')
        self.db.execute('DELETE FROM auth_sessions WHERE account_id=?', (self.students[0]['account_id'],))
        with self.assertRaises(APIError) as error:
            authorize(self.handler, self.db, 'duel', self.rid, 'GET')
        self.assertEqual(error.exception.status, 401)

    def test_cross_origin_and_wrong_csrf_are_rejected(self):
        self.handler.headers['Origin'] = 'https://invalid.example'
        with self.assertRaises(APIError) as error:
            authorize(self.handler, self.db, 'duel', self.rid, 'POST')
        self.assertEqual(error.exception.status, 403)
        self.handler.headers['Origin'] = 'http://localhost:8765'
        self.handler.headers['X-CSRF-Token'] = 'synthetic-wrong-value'
        with self.assertRaises(APIError):
            authorize(self.handler, self.db, 'duel', self.rid, 'POST')

    def test_old_tab_claim_generation_does_not_mutate_current_room(self):
        with self.assertRaises(APIError) as error:
            authorize(self.handler, self.db, 'duel', self.rid, 'POST', {'action': 'leave', 'claimId': 'f' * 32})
        self.assertEqual(error.exception.status, 409)

    def test_foreign_token_is_rejected_even_for_owned_room(self):
        with self.assertRaises(APIError) as error:
            authorize(self.handler, self.db, 'duel', self.rid, 'POST', {'action': 'state', 'token': 'synthetic-foreign-token'})
        self.assertEqual(error.exception.status, 403)


if __name__ == '__main__':
    unittest.main()
