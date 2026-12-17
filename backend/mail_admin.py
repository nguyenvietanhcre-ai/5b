"""Admin-only mail operations. No arbitrary-recipient send endpoint."""
import hmac
import json
from . import platform_api as api
from . import mail_delivery as mail
from . import mail_reports as reports

PREFIX = '/api/staff/email'


def dispatch(handler, method, path, body):
    from .staff_api import read_session, require_admin
    with api.connect(handler.server.database_path) as db:
        user = read_session(handler, db)
        if not user:
            raise api.APIError('Đăng nhập quản trị để tiếp tục.', 401)
        require_admin(user)
        if method == 'POST' and (not api.same_origin(handler) or not hmac.compare_digest(handler.headers.get('X-CSRF-Token', ''), user['csrf_token'])):
            raise api.APIError('Phiên đăng nhập cần được tải lại.', 403)
    database = handler.server.database_path
    if method == 'GET' and path == PREFIX:
        with api.connect(database) as db:
            settings = dict(db.execute('SELECT reports_enabled,last_error,last_tick,quota_json,quota_at FROM mail_settings WHERE id=1').fetchone())
            settings['quota'] = json.loads(settings.pop('quota_json') or 'null')
            families = [dict(r) for r in db.execute('SELECT f.id,f.email,p.display_name name,coalesce(r.opted_in,0) optedIn,r.email confirmedEmail,r.confirmed_at confirmedAt FROM family_accounts f JOIN family_parent_profiles p ON p.family_id=f.id LEFT JOIN mail_recipients r ON r.family_id=f.id WHERE f.status=\'active\' ORDER BY f.id DESC LIMIT 500')]
            eligible=reports.eligible_many(db,{f['id']:f['email']for f in families},counts=True)
            for family in families:family['eligibleChildren']=eligible[family['id']]
            jobs = [dict(r) for r in db.execute('SELECT id,kind,family_id,recipient,state,created_at,attempted_at,provider_id,error FROM mail_outbox ORDER BY created_at DESC LIMIT 150')]
            counts = [dict(r) for r in db.execute('SELECT kind,state,count(*) total FROM mail_outbox GROUP BY kind,state')]
            snapshots = [dict(r) for r in db.execute('SELECT id,family_id,week,state,comment,snapshot_json FROM mail_reports ORDER BY week DESC,family_id LIMIT 150')]
            for row in snapshots:
                row['snapshot'] = json.loads(row.pop('snapshot_json'))
        return {'configuration': mail.configuration(), 'settings': settings, 'families': families, 'jobs': jobs,
                'reports': snapshots, 'counts': counts, 'currentWeek': mail.current_week(), 'serverTime': mail.stamp()}
    if method != 'POST':
        raise api.APIError('Không tìm thấy chức năng email.', 404)
    if path == PREFIX + '/prepare':
        return {'reportId': reports.prepare(database, body.get('familyId'), body.get('week'), handler.server)}
    if path == PREFIX + '/preview':
        with api.connect(database) as db:
            row = db.execute('SELECT * FROM mail_reports WHERE id=?', (body.get('reportId'),)).fetchone()
            if not row:
                raise api.APIError('Không tìm thấy báo cáo.', 404)
            comment = body.get('comment', row['comment'])
            if not isinstance(comment, str) or len(comment) > 6000:
                raise api.APIError('Nhận xét tối đa 6.000 ký tự.')
            subject, text, markup = reports.render(json.loads(row['snapshot_json']), comment)
            return {'subject': subject, 'text': text, 'html': markup}
    with api.connect(database, True) as db:
        if path == PREFIX + '/settings':
            if type(body.get('reportsEnabled')) is not bool:
                raise api.APIError('Chọn trạng thái lịch gửi.')
            db.execute('UPDATE mail_settings SET reports_enabled=? WHERE id=1', (int(body['reportsEnabled']),))
        elif path == PREFIX + '/recipient':
            family = db.execute('SELECT * FROM family_accounts WHERE id=?', (body.get('familyId'),)).fetchone()
            if not family or type(body.get('optedIn')) is not bool:
                raise api.APIError('Gia đình không hợp lệ.')
            if body['optedIn'] and body.get('confirmedWithParent') is not True:
                raise api.APIError('Cần đối chiếu địa chỉ và ý muốn nhận báo cáo với phụ huynh.')
            db.execute('INSERT INTO mail_recipients VALUES(?,?,?,?,?) ON CONFLICT(family_id) DO UPDATE SET email=excluded.email,opted_in=excluded.opted_in,confirmed_at=excluded.confirmed_at,confirmed_by=excluded.confirmed_by',
                       (family['id'], family['email'], int(body['optedIn']), mail.stamp(), user['id']))
            if not body['optedIn']:
                db.execute("UPDATE mail_outbox SET state='cancelled',error='opted_out' WHERE family_id=? AND kind='report' AND state='queued'", (family['id'],))
        elif path == PREFIX + '/approve':
            return {'jobId': reports.approve(db, body.get('reportId'), user, body.get('comment', ''))}
        elif path == PREFIX + '/cancel':
            db.execute("UPDATE mail_outbox SET state='cancelled',error='admin_cancelled' WHERE id=? AND state='queued'", (body.get('jobId'),))
        else:
            raise api.APIError('Không tìm thấy chức năng email.', 404)
    return {'saved': True}
