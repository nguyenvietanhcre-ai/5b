"""Reset revocation must invalidate an exam snapshot already being rendered."""
import os
import secrets
import unittest
from unittest.mock import patch

import test_practice_cursor as fixtures
from backend import mail_delivery as mail, platform_api as api
from backend.website_legal import VERSION
from test_family_referrals_v4 import FamilyClient
from test_google_password_onboarding import CapturingTransport
from test_platform_api import Client


class ResetOwnedExamReadTests(unittest.TestCase):
    def setUp(self):
        iterations = patch.object(api, 'ITERATIONS', 1000)
        iterations.start()
        self.addCleanup(iterations.stop)
        fixtures.PracticePersistenceTests.setUp(self)
        self.server = self.client.server
        self.email = 'owned-reset-' + secrets.token_hex(6) + '@example.test'
        self.parent = FamilyClient(self.server)
        state = self.parent.call('register', {
            'email': self.email, 'password': 'owned-reset-old-password',
            'requestKey': secrets.token_hex(16),
            'legalConsent': {'accepted': True, 'version': VERSION,
                             'name': 'Ba mẹ QA', 'contact': self.email, 'role': 'parent'},
        })
        self.family_id = state['family']['id']
        # Attach the real student/exam fixture to its family, as the capacity
        # catalogue fixtures do. Authentication below still uses real clients.
        with api.connect(self.path, True) as db:
            db.execute('INSERT INTO family_children(student_id,family_id,declared_grade,'
                       'grade_academic_year,actual_birth_year,request_key,request_digest,created_at) '
                       'VALUES(?,?,?,?,?,?,?,?)',
                       (self.session['student_id'], self.family_id, 5, api.academic()[0],
                        self.session['birth_year'], 'owned-reset-child', 'fixture', api.stamp()))
        state = self.parent.call('select', {'childId': self.session['student_id']})
        self.client.headers['Cookie'] = self.parent.headers['Cookie']
        self.client.headers['X-Family-Context'] = state['context']
        self.client.csrf = state['csrf']
        environment = patch.dict(os.environ, {
            'MAM_TOAN_MAIL_PROVIDER': 'local',
            'MAM_TOAN_RESET_BASE_URL': 'http://localhost:8765',
            'MAM_TOAN_MAIL_TOKEN_KEY_FILE': str(self.path.parent / 'reset-owned-token.key'),
        })
        environment.start()
        self.addCleanup(environment.stop)

    def test_reset_during_render_rejects_old_snapshot_and_new_parent_remains_authenticated(self):
        with api.connect(self.path, True) as db:
            account = db.execute('SELECT * FROM family_accounts WHERE id=?',
                                 (self.family_id,)).fetchone()
            mail.enqueue_reset(db, account)
        transport = CapturingTransport()
        self.assertTrue(mail.run_once(self.path, transport=transport))
        self.assertEqual(len(transport.sent), 1)
        token = transport.sent[0]['text'].split('#token=')[1]
        recovery = FamilyClient(self.server)
        result = {}
        real_view = api.exam_view

        def render_then_reset(*args, **kwargs):
            snapshot = real_view(*args, **kwargs)
            result['state'] = recovery.call('password/reset/confirm', {
                'token': token, 'newPassword': 'owned-reset-new-password',
                'confirmPassword': 'owned-reset-new-password',
            })
            return snapshot

        # Only the rendering boundary is controlled. The reset transaction,
        # cookie/revision validation and both read snapshots remain production code.
        with patch.object(api, 'exam_view', side_effect=render_then_reset):
            with self.assertRaises(api.APIError) as denied:
                self.client.call('exams/' + self.exam['id'])
        self.assertEqual(denied.exception.status, 403)
        self.assertFalse(self.parent.call('state')['authenticated'])
        with self.assertRaises(api.APIError) as revoked:
            self.client.call('exams/' + self.exam['id'])
        self.assertEqual(revoked.exception.status, 401)

        state = result['state']
        self.assertTrue(state['authenticated'])
        self.assertEqual(state['scope'], 'parent_full')
        self.assertEqual(state['activeProfile']['type'], 'parent')
        self.assertFalse(state['parentLocked'])
        self.assertIsNone(state['selectedChildId'])
        overview = recovery.call('parent/overview')
        self.assertTrue(overview['authenticated'])
        self.assertEqual([c['id'] for c in overview['children']], [self.session['student_id']])
        with api.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM family_devices '
                                        'WHERE family_id=? AND revoked_at IS NULL',
                                        (self.family_id,)).fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM family_children WHERE family_id=?',
                                        (self.family_id,)).fetchone()[0], 1)

        # Selecting the existing child with the new device restores legitimate
        # access; the rejected response was due to revocation, not lost ownership.
        state = recovery.call('select', {'childId': self.session['student_id']})
        fresh = Client(self.server)
        fresh.headers['Cookie'] = recovery.headers['Cookie']
        fresh.headers['X-Family-Context'] = state['context']
        fresh.csrf = state['csrf']
        shown = fresh.call('exams/' + self.exam['id'])['exam']
        self.assertEqual(shown['id'], self.exam['id'])
        self.assertEqual(len(shown['questions']), len(self.exam['questions']))


if __name__ == '__main__':
    unittest.main()
