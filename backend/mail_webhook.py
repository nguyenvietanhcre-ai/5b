"""Resend/Svix signature verification over the original request bytes."""
import base64
import hashlib
import hmac
import json
from . import platform_api as api
from . import mail_delivery as mail


def verify(raw, headers, at=None):
    secret = mail.read_secret('MAM_TOAN_RESEND_WEBHOOK_SECRET', '/run/5bmath/resend-webhook.key')
    if not secret:
        raise api.APIError('Webhook chưa được cấu hình.', 503)
    try:
        identity = headers.get('svix-id', '')
        timestamp = headers.get('svix-timestamp', '')
        if len(identity) > 200 or not identity or abs(mail.instant(at).timestamp() - int(timestamp)) > 300:
            raise ValueError()
        key = base64.b64decode(secret.removeprefix('whsec_'), validate=True)
        expected = base64.b64encode(hmac.new(key, identity.encode() + b'.' + timestamp.encode() + b'.' + raw, hashlib.sha256).digest()).decode()
        matches = [v.removeprefix('v1,') for v in headers.get('svix-signature', '').split() if v.startswith('v1,')]
        if not any(hmac.compare_digest(expected, v) for v in matches):
            raise ValueError()
        event = json.loads(raw)
        if not isinstance(event, dict) or not isinstance(event.get('data'), dict):
            raise ValueError()
        return identity, event
    except (ValueError, TypeError):
        raise api.APIError('Chữ ký webhook không hợp lệ.', 403) from None


def apply(db, identity, event):
    provider_id = event['data'].get('email_id')
    kind = event.get('type')
    if not isinstance(provider_id, str) or not isinstance(kind, str):
        raise api.APIError('Sự kiện webhook không hợp lệ.')
    if not db.execute('INSERT OR IGNORE INTO mail_events VALUES(?,?,?,?)', (identity, mail.stamp(), provider_id, kind)).rowcount:
        return
    reconcile(db, provider_id)


def reconcile(db, provider_id):
    for event in db.execute('SELECT type FROM mail_events WHERE provider_id=? ORDER BY received_at,id', (provider_id,)).fetchall():
        update_state(db, provider_id, event['type'])


def update_state(db, provider_id, kind):
    states = {'email.delivered': 'delivered', 'email.bounced': 'bounced', 'email.complained': 'complained', 'email.failed': 'failed'}
    state = states.get(kind)
    if not state:
        return
    jobs = db.execute("SELECT * FROM mail_outbox WHERE provider='resend' AND provider_id=?", (provider_id,)).fetchall()
    for job in jobs:
        if job['state'] in ('bounced', 'complained') and state not in ('bounced', 'complained'):
            continue
        db.execute('UPDATE mail_outbox SET state=?,error=? WHERE id=?', (state, None if state == 'delivered' else kind, job['id']))
        if state in ('bounced', 'complained'):
            db.execute('INSERT OR REPLACE INTO mail_suppressions VALUES(?,?,?)', (job['recipient'], state, mail.stamp()))


def handle(handler):
    try:
        if handler.headers.get('Transfer-Encoding') or len(handler.headers.get_all('Content-Length', [])) != 1:
            raise api.APIError('Invalid request size', 400)
        length = int(handler.headers.get('Content-Length', '0'))
        if not 0 < length <= 262144:
            raise api.APIError('Invalid request size', 413)
        identity, event = verify(handler.rfile.read(length), handler.headers)
        with api.connect(handler.server.database_path, True) as db:
            apply(db, identity, event)
        handler.json_response(200, {'received': True})
    except api.APIError as error:
        handler.json_response(error.status, {'error': str(error)})
    except (ValueError, TypeError):
        handler.json_response(400, {'error': 'Invalid webhook'})
