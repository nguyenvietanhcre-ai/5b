"""Server-side Google authorization code flow, PKCE and browser-bound state.

Only verified email and basic profile are requested. Google access tokens and
authorization codes are never persisted. Existing password accounts must not be
silently linked by an unverified email match.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import timedelta
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlencode, urlsplit, parse_qs
from urllib.request import Request, urlopen
from . import platform_api as api
from . import mail_delivery as mail

COOKIE = '5bmath_google_flow'
CALLBACK = '/api/family/google/callback'


def credentials():
    try:
        value = json.loads(Path(os.environ.get('MAM_TOAN_GOOGLE_OAUTH_FILE', '/run/5bmath/google-oauth.json')).read_text(encoding='utf-8'))
        value = value.get('web', value)
        if not value.get('client_id', '').endswith('.apps.googleusercontent.com') or not value.get('client_secret'):
            return None
        return value
    except (OSError, ValueError, AttributeError):
        return None


def redirect_uri():
    return mail.trusted_origin() + CALLBACK


def configuration():
    cfg = credentials()
    try:
        ready = bool(cfg and redirect_uri() in cfg.get('redirect_uris', []))
    except ValueError:
        ready = False
    return {'available': ready, 'reason': '' if ready else 'Đăng ký Google đang chờ kết nối cấu hình của 5BMath.'}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def verifier(path, state):
    return base64.urlsafe_b64encode(hmac.new(mail.token_secret(path), ('google-pkce:' + state).encode(), hashlib.sha256).digest()).decode().rstrip('=')


def start(handler, body):
    from .family_referrals import normalize
    from .website_legal import VERSION
    from .system_settings import require_feature
    api.limit_auth(handler)
    if not configuration()['available']:
        raise api.APIError(configuration()['reason'], 503)
    if body.get('acceptedTerms') is not True or body.get('legalVersion') != VERSION:
        raise api.APIError('Ba mẹ cần đồng ý điều khoản và thông báo dữ liệu đang hiển thị.')
    referral = normalize(body.get('referralCode', ''))
    state, binding = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    path = handler.server.database_path
    with api.connect(path, True) as db:
        db.execute('DELETE FROM family_google_flows WHERE expires_at<?', (api.stamp(),))
        db.execute('INSERT INTO family_google_flows VALUES(?,?,?,?,?,NULL)',
                   (digest(state), digest(binding), referral, VERSION, api.stamp(api.now() + timedelta(minutes=10))))
    secure = '; Secure' if redirect_uri().startswith('https://') else ''
    handler.api_headers = {'Set-Cookie': COOKIE + '=' + binding + '; Path=/api/family/google; Max-Age=600; HttpOnly; SameSite=Lax' + secure}
    cfg = credentials()
    query = {'client_id': cfg['client_id'], 'redirect_uri': redirect_uri(), 'response_type': 'code',
             'scope': 'openid email profile', 'state': state, 'access_type': 'online', 'prompt': 'select_account',
             'code_challenge': base64.urlsafe_b64encode(hashlib.sha256(verifier(path, state).encode()).digest()).decode().rstrip('='), 'code_challenge_method': 'S256'}
    return {'url': 'https://accounts.google.com/o/oauth2/v2/auth?' + urlencode(query)}


def google_identity(code, proof):
    cfg = credentials()
    req = Request('https://oauth2.googleapis.com/token', method='POST',
                  data=urlencode({'code': code, 'client_id': cfg['client_id'], 'client_secret': cfg['client_secret'],
                                  'redirect_uri': redirect_uri(), 'grant_type': 'authorization_code', 'code_verifier': proof}).encode(),
                  headers={'Content-Type': 'application/x-www-form-urlencoded'})
    with urlopen(req, timeout=15) as response:
        token = json.loads(response.read(65536))
    if not isinstance(token.get('access_token'), str) or token.get('token_type', '').lower() != 'bearer':
        raise ValueError('Invalid token response')
    # The access token comes only from our authenticated, PKCE-bound code exchange.
    # Identity is read directly from Google's HTTPS userinfo endpoint, not decoded
    # from an unverified browser-supplied JWT or matched by email alone.
    req = Request('https://openidconnect.googleapis.com/v1/userinfo', headers={'Authorization': 'Bearer ' + token['access_token']})
    with urlopen(req, timeout=15) as response:
        identity = json.loads(response.read(65536))
    if identity.get('email_verified') is not True or not isinstance(identity.get('sub'), str) or not 1 <= len(identity['sub']) <= 255:
        raise ValueError('Google identity not verified')
    from .family_accounts import _email
    identity['email'] = _email(identity)
    return identity


def complete(handler, query):
    path = handler.server.database_path
    if not configuration()['available']:
        return 'unavailable'
    state, code = query.get('state', [''])[0], query.get('code', [''])[0]
    if not isinstance(state, str) or len(state) > 128:
        return 'failed'
    cookie = SimpleCookie()
    try:
        cookie.load(handler.headers.get('Cookie', ''))
        binding = cookie[COOKIE].value
    except (KeyError, ValueError):
        return 'failed'
    with api.connect(path, True) as db:
        lifecycle = getattr(handler.server, 'google_flow_lifecycle', None)
        replay = bool(lifecycle and lifecycle('claimed_here', digest(state)))
        flow = db.execute('SELECT * FROM family_google_flows WHERE state_hash=? AND (consumed_at IS NULL OR ?=1) AND expires_at>?', (digest(state), int(replay), api.stamp())).fetchone()
        if not flow or not hmac.compare_digest(flow['binding_hash'], digest(binding)):
            return 'failed'
        if not replay:
            db.execute('UPDATE family_google_flows SET consumed_at=? WHERE state_hash=?', (api.stamp(), digest(state)))
            if lifecycle:
                lifecycle('claimed', digest(state))
                db.commit()
        flow = dict(flow)
    if query.get('error'):
        return 'cancelled'
    if not code or len(code) > 4096:
        return 'failed'
    identity = google_identity(code, verifier(path, state))
    from .family_accounts import _new_device, _record_registration_consent, _row
    from .family_referrals import attribute
    from .system_settings import require_feature
    from .website_legal import VERSION
    with api.connect(path, True) as db:
        linked = db.execute('SELECT f.* FROM family_accounts f JOIN family_google_identities g ON g.family_id=f.id WHERE g.subject=?', (identity['sub'],)).fetchone()
        if linked:
            if linked['status'] != 'active':
                return 'failed'
            family = linked
        else:
            require_feature(db, 'registration_open')
            if flow['consent_version'] != VERSION:
                return 'terms_changed'
            email = identity['email']
            if (db.execute('SELECT 1 FROM family_accounts WHERE email=?', (email,)).fetchone()
                    or db.execute('SELECT 1 FROM accounts WHERE lower(login_identifier)=?', (email,)).fetchone()
                    or db.execute('SELECT 1 FROM staff_users WHERE lower(login)=?', (email,)).fetchone()):
                return 'existing'  # Never attach Google to a password account by email alone.
            name = identity.get('name')
            name = name.strip()[:120] if isinstance(name, str) else 'Phụ huynh'
            if len(name) < 2 or any(ord(c) < 32 for c in name):
                name = 'Phụ huynh'
            fid = db.execute('INSERT INTO family_accounts(email,password_hash,registration_key,registration_digest,created_at) VALUES(?,?,?,?,?)',
                             (email, 'google-only:' + secrets.token_hex(32), 'google:' + digest(identity['sub']), digest(identity['sub'] + ':' + email), api.stamp())).lastrowid
            db.execute('INSERT INTO family_parent_profiles VALUES(?,?,?,?)', (fid, name, 'self_declared', api.stamp()))
            db.execute('INSERT INTO family_google_identities VALUES(?,?,?,?)', (identity['sub'], fid, email, api.stamp()))
            _record_registration_consent(db, fid, {'legalConsent': {'accepted': True, 'version': VERSION, 'name': name, 'contact': email, 'role': 'parent'}})
            from .signup_trials import register
            register(db,fid)
            attribute(db, fid, flow['referral_code'])
            family = db.execute('SELECT * FROM family_accounts WHERE id=?', (fid,)).fetchone()
        old = _row(handler, db)
        old = old if old and old['family_id'] == family['id'] else None
        _new_device(handler, db, family, True, None, old)
    return None


def callback(handler):
    try:
        query = parse_qs(urlsplit(handler.path).query)
        # Reject duplicate protocol parameters, including duplicate state/code.
        if any(len(v) != 1 for k, v in query.items() if k in ('state', 'code', 'error')):
            result = 'failed'
        else:
            result = complete(handler, query)
    except Exception:
        result = 'failed'
    handler.api_headers = {**getattr(handler, 'api_headers', {}), 'Location': '/gia-dinh/' + ('?google=' + result if result else ''),
                           'Referrer-Policy': 'no-referrer'}
    handler.respond(303, b'', 'text/plain; charset=utf-8')
