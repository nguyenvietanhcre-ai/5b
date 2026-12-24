"""Transactional outbox: reset first, reports only before the UTC daily reset.

Registration deliberately has no hook into this module. No AI calls occur here.
Reset outbox references are nonces; the secret used to derive links lives outside
SQLite. An uncertain network send is held for reconciliation, never blindly retried.
"""
import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import smtplib
import threading
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from . import platform_api as api

UTC = timezone.utc
VN = timezone(timedelta(hours=7))
FROM = '5BMath <hotro@5bmath.vn>'


def packed(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def instant(at=None):
    return (at or api.now()).astimezone(UTC)


def stamp(at=None):
    return instant(at).isoformat()


def read_secret(name, default=''):
    if name in os.environ and name + '_FILE' not in os.environ:
        return os.environ[name].strip()
    path = os.environ.get(name + '_FILE', default)
    if path:
        try:
            return Path(path).read_text(encoding='utf-8').strip()
        except OSError:
            return ''
    return os.environ.get(name, '').strip()


def configuration():
    key = bool(read_secret('MAM_TOAN_RESEND_API_KEY', '/run/5bmath/resend-api.key'))
    provider = os.environ.get('MAM_TOAN_MAIL_PROVIDER', 'local' if os.environ.get('MAM_TOAN_SMTP_LOCAL_TEST') == '1' else 'disabled')
    available = (provider == 'resend' and key) or (provider == 'local' and os.environ.get('MAM_TOAN_SMTP_LOCAL_TEST') == '1' and bool(os.environ.get('MAM_TOAN_SMTP_HOST')))
    return {'provider': provider, 'available': bool(available), 'external': bool(provider == 'resend' and available),
            'from': FROM, 'registrationEmails': False, 'window': '06:40–06:55', 'timezone': 'Asia/Ho_Chi_Minh',
            'keyConfigured': key, 'aiLiveEnabled': False}


def trusted_origin():
    base = os.environ.get('MAM_TOAN_RESET_BASE_URL', 'http://localhost:8765').rstrip('/')
    p = urlsplit(base)
    if (p.scheme not in ('http', 'https') or not p.hostname or p.username or p.password or p.path or p.query or p.fragment
            or p.scheme != 'https' and p.hostname not in ('localhost', '127.0.0.1')):
        raise ValueError('Invalid trusted reset origin')
    return base


def token_secret(path):
    target = Path(os.environ.get('MAM_TOAN_MAIL_TOKEN_KEY_FILE', str(Path(str(path)).parent / 'mail-token.key')))
    try:
        # Atomic exclusive creation; persistent across restarts, separate from DB.
        with target.open('xb') as f:
            f.write(secrets.token_bytes(32))
        target.chmod(0o600)
    except FileExistsError:
        pass
    key = target.read_bytes()
    if len(key) != 32:
        raise ValueError('Mail token key unavailable')
    return key


def reset_token(path, job):
    raw = ('reset:' + job['id'] + ':' + job['ref'] + ':' + job['recipient']).encode()
    return base64.urlsafe_b64encode(hmac.new(token_secret(path), raw, hashlib.sha256).digest()).decode().rstrip('=')


def enqueue_reset(db, family, at=None):
    at = instant(at)
    if db.execute("SELECT count(*) FROM mail_outbox WHERE family_id=? AND kind='reset' AND created_at>?",
                  (family['id'], stamp(at - timedelta(hours=1)))).fetchone()[0] >= 3:
        return
    identity = secrets.token_hex(16)
    ref = packed({'nonce': secrets.token_hex(16), 'revision': family['auth_revision']})
    db.execute('INSERT INTO mail_outbox(id,event_key,kind,family_id,recipient,ref,created_at,expires_at,next_at) VALUES(?,?,?,?,?,?,?,?,?)',
               (identity, 'reset:' + identity, 'reset', family['id'], family['email'], ref, stamp(at), stamp(at + timedelta(days=1)), stamp(at)))


class Rejected(Exception):
    def __init__(self, code, retry=None):
        self.code, self.retry = code, retry


class Resend:
    def request(self, method, route, data=None, event=None):
        key = read_secret('MAM_TOAN_RESEND_API_KEY', '/run/5bmath/resend-api.key')
        headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'User-Agent': '5BMath-email/1'}
        if event:
            headers['Idempotency-Key'] = event
        req = Request('https://api.resend.com' + route, data=packed(data).encode() if data is not None else None, headers=headers, method=method)
        try:
            with urlopen(req, timeout=15) as r:
                return json.loads(r.read(262144))
        except HTTPError as error:
            try:
                name = json.loads(error.read(8192)).get('name', 'http_' + str(error.code))
            except (ValueError, AttributeError):
                name = 'http_' + str(error.code)
            # A 5xx may follow acceptance. Do not blindly retry it.
            if error.code >= 500:
                raise RuntimeError('provider_result_unknown') from None
            raise Rejected(name if name in ('daily_quota_exceeded', 'monthly_quota_exceeded', 'rate_limit_exceeded') else 'provider_rejected_' + str(error.code)) from None

    def usage(self, at):
        result = self.request('GET', '/usage')
        emails = result['emails']
        for name in ('daily', 'monthly'):
            value = emails[name]
            if type(value['used']) is not int or value['used'] < 0 or value['limit'] is not None and (type(value['limit']) is not int or value['limit'] < 0):
                raise ValueError('Invalid usage')
            reset = datetime.fromisoformat(value['resets_at'].replace('Z', '+00:00'))
            if reset <= at:
                raise ValueError('Stale usage')
        return emails

    def send(self, payload, event):
        result = self.request('POST', '/emails', payload, event)
        if not isinstance(result.get('id'), str) or not result['id']:
            raise RuntimeError('provider_result_unknown')
        return result['id']


class Local:
    def usage(self, at):
        tomorrow = at.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        month = (at.replace(day=28) + timedelta(days=4)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return {'daily': {'used': 0, 'limit': 100, 'resets_at': stamp(tomorrow)},
                'monthly': {'used': 0, 'limit': 3000, 'resets_at': stamp(month)}}

    def send(self, payload, event):
        if os.environ.get('MAM_TOAN_SMTP_LOCAL_TEST') != '1':
            raise Rejected('local_not_enabled')
        message = EmailMessage()
        for field, value in (('From', payload['from']), ('To', payload['to'][0]), ('Subject', payload['subject']), ('Reply-To', 'hotro@5bmath.vn'), ('Message-ID', '<' + event.replace(':', '.') + '@5bmath.local>')):
            message[field] = value
        message.set_content(payload['text'])
        message.add_alternative(payload['html'], subtype='html')
        with smtplib.SMTP(os.environ['MAM_TOAN_SMTP_HOST'], int(os.environ.get('MAM_TOAN_SMTP_PORT', '1025')), timeout=10) as smtp:
            smtp.send_message(message)
        return 'local:' + event


def report_window(at):
    at = instant(at).astimezone(VN)
    return at.hour == 6 and 40 <= at.minute < 55


def current_week(at=None):
    day = instant(at).astimezone(VN).date()
    sunday = day - timedelta(days=(day.weekday() + 1) % 7)
    return (sunday - timedelta(days=7)).isoformat()


def remaining(db, usage, at):
    # run_once has already merged the provider snapshot with the durable cached
    # reservation count for the same resets_at window. A UTC-calendar ledger
    # floor is incorrect when the provider's monthly cycle resets mid-month.
    limits = []
    for key in ('daily', 'monthly'):
        value = usage[key]
        if value['limit'] is not None:
            limits.append(max(0, value['limit'] - value['used']))
    return min(limits) if limits else 1000000


def payload(path, job, at):
    if job['kind'] == 'reset':
        try:
            origin = trusted_origin()
        except ValueError:
            raise Rejected('reset_origin_invalid') from None
        token = reset_token(path, job)
        with api.connect(path, True) as db:
            family = db.execute('SELECT * FROM family_accounts WHERE id=?', (job['family_id'],)).fetchone()
            ref = json.loads(job['ref'])
            if not family or family['status'] != 'active' or family['email'] != job['recipient'] or family['auth_revision'] != ref['revision']:
                raise Rejected('account_changed')
            # The 20-minute clock starts at delivery attempt, not when quota queued it.
            db.execute('INSERT OR REPLACE INTO family_password_resets VALUES(?,?,?,?,NULL)',
                       (hashlib.sha256(token.encode()).hexdigest(), job['family_id'], api.stamp(at), api.stamp(at + timedelta(minutes=20))))
        link = origin + '/gia-dinh/?reset=1#token=' + token
        text = 'Mở liên kết để tự đặt mật khẩu mới trong 20 phút. Nếu không yêu cầu, hãy bỏ qua thư.\n\n' + link
        markup = '<p>Mở liên kết dưới đây để tự đặt mật khẩu mới trong 20 phút.</p><p><a href="' + html.escape(link, quote=True) + '">Đặt lại mật khẩu</a></p><p>Nếu không yêu cầu, hãy bỏ qua thư.</p>'
        subject = '5BMath — Đặt lại mật khẩu'
    else:
        from .mail_reports import render, eligible, reader
        with reader(path) as db:
            report = db.execute("SELECT * FROM mail_reports WHERE id=? AND state='approved'", (job['ref'],)).fetchone()
            if not report or not eligible(db, job['family_id'], job['recipient']):
                raise Rejected('report_not_eligible')
            snapshot = json.loads(report['snapshot_json'])
            # Check the same child ownership/paid eligibility again at dispatch.
            live_ids = {c['id'] for c in eligible(db, job['family_id'], job['recipient'])}
            if not {c['id'] for c in snapshot['children']} <= live_ids:
                raise Rejected('report_membership_changed')
            subject, text, markup = render(snapshot, report['comment'])
    return {'from': FROM, 'to': [job['recipient']], 'reply_to': 'hotro@5bmath.vn', 'subject': subject,
            'text': text, 'html': markup}


def run_once(path, at=None, transport=None, frozen=lambda: False):
    """One serialized send, with all network I/O outside SQLite transactions."""
    at = instant(at)
    cfg = configuration()
    if frozen() or not cfg['available'] and transport is None:
        return False
    claim = secrets.token_hex(16)
    with api.connect(path, True) as db:
        if frozen():return False
        settings = db.execute('SELECT * FROM mail_settings WHERE id=1').fetchone()
        if settings['sender_until'] and settings['sender_until'] > stamp(at):
            return False
        # A process died after attempting a send. Preserve uncertainty across restarts.
        db.execute("UPDATE mail_outbox SET state='unknown',error='interrupted_send' WHERE state='sending'")
        db.execute('UPDATE mail_settings SET sender_claim=?,sender_until=?,last_tick=? WHERE id=1',
                   (claim, stamp(at + timedelta(minutes=2)), stamp(at)))
    try:
        transport = transport or (Resend() if cfg['provider'] == 'resend' else Local())
        try:
            usage = transport.usage(at)
        except Exception:
            with api.connect(path, True) as db:
                db.execute("UPDATE mail_settings SET last_error='usage_unavailable' WHERE id=1")
            return False
        with api.connect(path, True) as db:
            previous = db.execute('SELECT quota_json FROM mail_settings WHERE id=1').fetchone()[0]
            cached = json.loads(previous) if previous else {}
            for key in ('daily', 'monthly'):
                if cached.get(key, {}).get('resets_at') == usage[key]['resets_at']:
                    usage[key]['used'] = max(usage[key]['used'], cached[key]['used'])
            db.execute('UPDATE mail_settings SET quota_json=?,quota_at=?,last_error=NULL WHERE id=1', (packed(usage), stamp(at)))
            db.execute("UPDATE mail_outbox SET state='cancelled',error='expired' WHERE state='queued' AND expires_at<=?", (stamp(at),))
            slots = remaining(db, usage, at)
            if slots <= 0:
                return False
            allow = bool(settings['reports_enabled'] and report_window(at))
            job = db.execute("SELECT * FROM mail_outbox WHERE state='queued' AND next_at<=? AND (kind='reset' OR ?=1) ORDER BY CASE kind WHEN 'reset' THEN 0 ELSE 1 END,created_at,id LIMIT 1", (stamp(at), int(allow))).fetchone()
            if not job:
                return False
            job = dict(job)
            if db.execute('SELECT 1 FROM mail_suppressions WHERE email=?', (job['recipient'],)).fetchone():
                db.execute("UPDATE mail_outbox SET state='cancelled',error='recipient_suppressed' WHERE id=?", (job['id'],))
                return True
            db.execute("UPDATE mail_outbox SET state='sending',attempted_at=?,attempts=attempts+1,provider=? WHERE id=?", (stamp(at), cfg['provider'], job['id']))
            attempt = db.execute('INSERT INTO mail_attempts(outbox_id,started_at) VALUES(?,?)', (job['id'], stamp(at))).lastrowid
            for value in usage.values():
                if isinstance(value, dict) and 'used' in value:
                    value['used'] += 1
            db.execute('UPDATE mail_settings SET quota_json=? WHERE id=1', (packed(usage),))
        try:
            if frozen():
                raise Rejected('cutover_wait', stamp(at + timedelta(minutes=1)))
            content = payload(path, job, at)
            provider_id = transport.send(content, job['event_key'])
            state = 'captured' if cfg['provider'] == 'local' else 'accepted'
            error, counted, retry = None, 1, None
        except Rejected as e:
            state, provider_id, error, counted, retry = 'failed', None, e.code, 0, e.retry
            if e.code in ('daily_quota_exceeded', 'monthly_quota_exceeded'):
                key = 'daily' if e.code.startswith('daily') else 'monthly'
                retry = usage[key]['resets_at']
            elif e.code == 'rate_limit_exceeded':
                retry = stamp(at + timedelta(seconds=30))
            if retry:
                state = 'queued'
        except Exception:
            state, provider_id, error, counted, retry = 'unknown', None, 'send_result_unknown', 1, None
        with api.connect(path, True) as db:
            if not counted:
                for key in ('daily', 'monthly'):
                    usage[key]['used'] = max(0, usage[key]['used'] - 1)
                db.execute('UPDATE mail_settings SET quota_json=? WHERE id=1', (packed(usage),))
            db.execute('UPDATE mail_outbox SET state=?,provider_id=?,error=?,next_at=? WHERE id=? AND state=\'sending\'',
                       (state, provider_id, error, retry or stamp(at), job['id']))
            db.execute('UPDATE mail_attempts SET counted=?,outcome=? WHERE id=?', (counted, state, attempt))
            if provider_id and cfg['provider'] == 'resend':
                from .mail_webhook import reconcile
                reconcile(db, provider_id)
        return True
    finally:
        with api.connect(path, True) as db:
            db.execute('UPDATE mail_settings SET sender_claim=NULL,sender_until=NULL WHERE id=1 AND sender_claim=?', (claim,))


def start_worker(path, frozen=lambda: False, runtime=None):
    from .background_workers import selected, start_mail
    if selected(path):return start_mail(path, frozen, runtime)
    stop = threading.Event()
    def loop():
        while not stop.wait(1):
            if frozen():
                continue
            try:
                from .mail_reports import prepare_due
                if configuration()['available']:
                    prepare_due(path, runtime=runtime)
                    if not run_once(path, frozen=frozen):
                        stop.wait(14)
            except Exception:
                # No payload, token, recipient or exception URL in logs.
                stop.wait(14)
    thread = threading.Thread(target=loop, name='family-mail-outbox', daemon=True)
    thread.start()
    return thread, stop
