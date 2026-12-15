"""Password onboarding and session rotation using isolated families and fake Google."""
import os
import secrets
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from backend import family_accounts as family, family_google as google
from backend import mail_delivery as mail, platform_api as api
from backend.arena import Arena
from backend.database import initialize
from backend.website_legal import VERSION
from test_family_referrals_v4 import FamilyClient


AT = datetime(2026, 12, 13, 6, 45, tzinfo=mail.VN)
OLD_PASSWORD = 'isolated-old-password-42'
NEW_PASSWORD = 'isolated-new-password-73'


class CapturingTransport(mail.Local):
    """Exercises token issuance without opening SMTP or an HTTP connection."""
    def __init__(self):
        self.sent = []

    def send(self, payload, event):
        self.sent.append(payload)
        return 'synthetic-provider-' + event


class GooglePasswordOnboardingTests(unittest.TestCase):
    def setUp(self):
        root = Path('/qa/test-databases') if Path('/qa').exists() else Path(__file__).resolve().parents[2] / 'test-databases'
        root.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'google-password.sqlite3'
        initialize(self.path)
        api.initialize_catalog(self.path)
        self.server = SimpleNamespace(database_path=self.path, review_upgrades=False, arena=Arena())
        for patcher in (
            patch.object(api, 'ITERATIONS', 1000),
            patch.object(api, 'now', return_value=AT),
            patch.dict(os.environ, {
                'MAM_TOAN_MAIL_PROVIDER': 'resend',
                'MAM_TOAN_RESEND_API_KEY': 'synthetic-isolated-transport-key',
                'MAM_TOAN_RESET_BASE_URL': 'http://localhost:8765',
                'MAM_TOAN_MAIL_TOKEN_KEY_FILE': str(Path(self.temp.name) / 'mail-token.key'),
            }),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def count(self, sql, params=()):
        with api.connect(self.path) as db:
            return db.execute(sql, params).fetchone()[0]

    def copied_browser(self, original):
        copied = FamilyClient(self.server)
        copied.headers['Cookie'] = original.headers['Cookie']
        copied.csrf, copied.context = original.csrf, original.context
        return copied

    def google_login(self, client=None, identity=None):
        client = client or FamilyClient(self.server)
        identity = identity or {
            'sub': 'synthetic-subject-' + secrets.token_hex(6),
            'email': secrets.token_hex(8) + '@example.test',
            'name': 'Ba mẹ Google QA',
        }
        cfg = {
            'client_id': 'synthetic.apps.googleusercontent.com',
            'client_secret': 'synthetic-client-secret',
            'redirect_uris': ['http://localhost:8765' + google.CALLBACK],
        }
        with patch.object(google, 'credentials', return_value=cfg), patch.object(google, 'google_identity', return_value=identity):
            begin = client.call('google/start', {'acceptedTerms': True, 'legalVersion': VERSION})
            query = parse_qs(urlsplit(begin['url']).query)
            self.assertIsNone(google.complete(client, {'state': query['state'], 'code': ['synthetic-code']}))
            client.headers['Cookie'] = client.api_headers.pop('Set-Cookie').split(';')[0]
        return client, client.call('state'), identity

    def password_parent(self, with_child=False):
        client = FamilyClient(self.server)
        email = secrets.token_hex(8) + '@example.test'
        state = client.call('register', {
            'email': email, 'password': OLD_PASSWORD, 'requestKey': secrets.token_hex(16),
            'legalConsent': {'accepted': True, 'version': VERSION, 'name': 'Ba mẹ QA', 'contact': email, 'role': 'parent'},
        })
        state = client.call('parent/unlock', {'password': OLD_PASSWORD})
        if with_child:
            state = client.call('children/add', {'name': 'Con QA', 'age': 10, 'requestKey': secrets.token_hex(16)})
            sid = state['addedChildId']
            client.call('select', {'childId': sid})
            state = client.call('parent/unlock', {'password': OLD_PASSWORD})
        return client, state, email

    def assert_denied(self, action, status=403, code=None):
        with self.assertRaises(api.APIError) as caught:
            action()
        self.assertEqual(caught.exception.status, status)
        if code:
            self.assertEqual(getattr(caught.exception, 'code', None), code)

    def issue_reset(self, email):
        client = FamilyClient(self.server)
        client.call('password/reset/request', {'email': email})
        transport = CapturingTransport()
        self.assertTrue(mail.run_once(self.path, AT, transport))
        self.assertEqual(len(transport.sent), 1)
        return transport.sent[0]['text'].split('#token=')[1]

    def test_google_registration_is_pending_and_cannot_skip_to_family_apis(self):
        client, state, identity = self.google_login()
        self.assertTrue(state['authenticated'])
        self.assertTrue(state['onboarding']['needsPassword'])
        self.assertTrue(state['onboarding']['needsChild'])
        self.assertEqual(state['children'], [])
        self.assert_denied(lambda: FamilyClient(self.server).call('login', {
            'email': identity['email'], 'password': OLD_PASSWORD,
        }), status=401)
        attempts = (
            ('children/add', {'name': 'Not created', 'age': 10, 'requestKey': secrets.token_hex(16)}),
            ('select', {'childId': 1}),
            ('parent/unlock', {'password': OLD_PASSWORD}),
            ('parent/overview', None),
            ('cart', None),
        )
        for action, body in attempts:
            with self.subTest(action=action):
                self.assert_denied(lambda: client.call(action, body), code='family_password_setup_required')
        self.assertEqual(self.count('SELECT count(*) FROM family_children'), 0)
        self.assertEqual(self.count('SELECT count(*) FROM mail_outbox'), 0)

    def test_google_pending_cannot_bypass_through_legacy_learning_guards(self):
        client, _, _ = self.google_login()
        client.path, client.command = '/api/v1/session', 'GET'
        with api.connect(self.path) as db:
            self.assert_denied(lambda: family.read_learner_session(client, db), code='family_password_setup_required')
        client.path, client.command = '/api/v1/exams/1/answers', 'POST'
        with api.connect(self.path) as db:
            self.assert_denied(lambda: family.require_child(client, db), code='family_password_setup_required')

    def test_setup_rejects_bad_origin_csrf_context_and_mismatched_password(self):
        client, state, _ = self.google_login()
        before = self.count('SELECT password_hash FROM family_accounts WHERE id=?', (state['family']['id'],))
        payload = {'newPassword': NEW_PASSWORD, 'confirmPassword': NEW_PASSWORD}
        with patch.dict(client.headers, {'Origin': 'https://untrusted.example.test'}):
            self.assert_denied(lambda: client.call('password/setup', payload))
        old_csrf, old_context = client.csrf, client.context
        client.csrf = 'wrong-csrf'
        self.assert_denied(lambda: client.call('password/setup', payload))
        client.csrf, client.context = old_csrf, 'wrong-context'
        self.assert_denied(lambda: client.call('password/setup', payload))
        client.context = old_context
        for body in (
            {'newPassword': NEW_PASSWORD, 'confirmPassword': OLD_PASSWORD},
            {'newPassword': NEW_PASSWORD},
            {'newPassword': 'short', 'confirmPassword': 'short'},
        ):
            with self.subTest(body_fields=sorted(body)):
                self.assert_denied(lambda: client.call('password/setup', body), status=400)
        self.assertEqual(self.count('SELECT password_hash FROM family_accounts WHERE id=?', (state['family']['id'],)), before)
        self.assertTrue(client.call('state')['onboarding']['needsPassword'])
        self.assertEqual(self.count('SELECT count(*) FROM family_devices WHERE revoked_at IS NULL'), 1)

    def test_setup_keeps_login_rotates_browser_and_allows_first_child_and_password_login(self):
        client, state, identity = self.google_login()
        old = self.copied_browser(client)
        cookie, csrf, context = client.headers['Cookie'], client.csrf, client.context
        state = client.call('password/setup', {'newPassword': NEW_PASSWORD, 'confirmPassword': NEW_PASSWORD})
        self.assertTrue(state['authenticated'])
        self.assertFalse(state['onboarding']['needsPassword'])
        self.assertTrue(state['onboarding']['needsChild'])
        self.assertNotEqual(cookie, client.headers['Cookie'])
        self.assertNotEqual(csrf, client.csrf)
        self.assertNotEqual(context, client.context)
        self.assertFalse(old.call('state')['authenticated'])
        added = client.call('children/add', {'name': 'Con Google QA', 'age': 10, 'requestKey': secrets.token_hex(16)})
        self.assertEqual(len(added['children']), 1)
        logged_in = FamilyClient(self.server).call('login', {'email': identity['email'], 'password': NEW_PASSWORD})
        self.assertTrue(logged_in['authenticated'])
        self.assertFalse(logged_in['onboarding']['needsPassword'])
        self.assertEqual(self.count('SELECT count(*) FROM mail_outbox'), 0)

    def test_existing_google_identity_does_not_require_password_again(self):
        client, _, identity = self.google_login()
        client.call('password/setup', {'newPassword': NEW_PASSWORD, 'confirmPassword': NEW_PASSWORD})
        second, state, _ = self.google_login(identity=identity)
        self.assertFalse(state['onboarding']['needsPassword'])
        self.assertTrue(state['authenticated'])
        self.assert_denied(lambda: second.call('password/setup', {
            'newPassword': OLD_PASSWORD, 'confirmPassword': OLD_PASSWORD,
        }), status=409)
        self.assertTrue(FamilyClient(self.server).call('login', {
            'email': identity['email'], 'password': NEW_PASSWORD,
        })['authenticated'])
        self.assertEqual(self.count('SELECT count(*) FROM family_accounts'), 1)
        self.assertEqual(self.count('SELECT count(*) FROM family_google_identities'), 1)
        self.assertEqual(self.count('SELECT count(*) FROM mail_outbox'), 0)

    def test_password_change_keeps_current_parent_scope_and_revokes_other_devices(self):
        client, before, email = self.password_parent(with_child=True)
        other = FamilyClient(self.server)
        other.call('login', {'email': email, 'password': OLD_PASSWORD})
        copied = self.copied_browser(client)
        cookie, csrf, context = client.headers['Cookie'], client.csrf, client.context
        after = client.call('password', {'newPassword': NEW_PASSWORD, 'confirmPassword': NEW_PASSWORD})
        self.assertTrue(after['authenticated'])
        self.assertEqual(after['scope'], 'parent_full')
        self.assertEqual(after['activeProfile'], before['activeProfile'])
        self.assertEqual(after['selectedChildId'], before['selectedChildId'])
        self.assertNotEqual(cookie, client.headers['Cookie'])
        self.assertNotEqual(csrf, client.csrf)
        self.assertNotEqual(context, client.context)
        self.assertFalse(copied.call('state')['authenticated'])
        self.assertFalse(other.call('state')['authenticated'])
        self.assertEqual(self.count('SELECT count(*) FROM family_devices WHERE revoked_at IS NULL'), 1)
        with api.connect(self.path) as db:
            current = family._row(client, db)
            self.assertEqual(current['parent_password_verified'], 1)
            self.assertFalse(family._parent_expired(current))
        stale_csrf = self.copied_browser(client)
        stale_csrf.csrf = csrf
        self.assert_denied(lambda: stale_csrf.call('password', {'newPassword': OLD_PASSWORD, 'confirmPassword': OLD_PASSWORD}))
        self.assert_denied(lambda: FamilyClient(self.server).call('login', {'email': email, 'password': OLD_PASSWORD}), status=401)
        self.assertTrue(FamilyClient(self.server).call('login', {'email': email, 'password': NEW_PASSWORD})['authenticated'])

    def test_password_change_invalidates_issued_recovery_and_cancels_pending_reset_mail(self):
        client, _, email = self.password_parent()
        token = self.issue_reset(email)
        FamilyClient(self.server).call('password/reset/request', {'email': email})
        self.assertEqual(self.count("SELECT count(*) FROM mail_outbox WHERE state='queued' AND kind='reset'"), 1)
        after = client.call('password', {'newPassword': NEW_PASSWORD, 'confirmPassword': NEW_PASSWORD})
        self.assertTrue(after['authenticated'])
        self.assertEqual(self.count('SELECT count(*) FROM family_password_resets WHERE redeemed_at IS NULL'), 0)
        self.assertEqual(self.count("SELECT count(*) FROM mail_outbox WHERE state='queued' AND kind='reset'"), 0)
        self.assertEqual(self.count("SELECT count(*) FROM mail_outbox WHERE state='cancelled' AND error='password_changed'"), 1)
        self.assert_denied(lambda: FamilyClient(self.server).call('password/reset/confirm', {
            'token': token, 'newPassword': OLD_PASSWORD, 'confirmPassword': OLD_PASSWORD,
        }), status=400)

    def test_password_change_mismatch_does_not_revoke_or_replace_credentials(self):
        client, state, email = self.password_parent()
        other = FamilyClient(self.server)
        other.call('login', {'email': email, 'password': OLD_PASSWORD})
        before_cookie = client.headers['Cookie']
        self.assert_denied(lambda: client.call('password', {'newPassword': NEW_PASSWORD, 'confirmPassword': OLD_PASSWORD}), status=400)
        self.assertEqual(before_cookie, client.headers['Cookie'])
        self.assertTrue(client.call('state')['authenticated'])
        self.assertTrue(other.call('state')['authenticated'])
        self.assertEqual(self.count('SELECT count(*) FROM family_devices WHERE revoked_at IS NULL'), 2)

    def test_logout_all_still_logs_out_current_and_other_devices(self):
        client, _, email = self.password_parent()
        other = FamilyClient(self.server)
        other.call('login', {'email': email, 'password': OLD_PASSWORD})
        self.assertFalse(client.call('devices/logout-all', {})['authenticated'])
        self.assertFalse(client.call('state')['authenticated'])
        self.assertFalse(other.call('state')['authenticated'])
        self.assertEqual(self.count('SELECT count(*) FROM family_devices WHERE revoked_at IS NULL'), 0)

    def test_email_recovery_revokes_old_devices_and_signs_in_new_parent_once(self):
        client, _, email = self.password_parent()
        other = FamilyClient(self.server)
        other.call('login', {'email': email, 'password': OLD_PASSWORD})
        token = self.issue_reset(email)
        payload = {'token': token, 'newPassword': NEW_PASSWORD, 'confirmPassword': NEW_PASSWORD}
        recovery = FamilyClient(self.server)
        state = recovery.call('password/reset/confirm', payload)
        self.assertTrue(state['authenticated'])
        self.assertEqual(state['scope'], 'parent_full')
        self.assertFalse(client.call('state')['authenticated'])
        self.assertFalse(other.call('state')['authenticated'])
        self.assertEqual(self.count('SELECT count(*) FROM family_devices WHERE revoked_at IS NULL'), 1)
        self.assert_denied(lambda: recovery.call('password/reset/confirm', payload), status=400)
        self.assertTrue(FamilyClient(self.server).call('login', {'email': email, 'password': NEW_PASSWORD})['authenticated'])


if __name__ == '__main__':
    unittest.main()
