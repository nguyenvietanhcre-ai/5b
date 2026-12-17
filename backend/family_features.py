"""Family recovery, one companion reselect and truthful retention on closure."""
import hashlib
from datetime import timedelta
from . import platform_api as api


def recovery_config():
    from .mail_delivery import configuration
    cfg = configuration()
    return {'available': cfg['available'], 'delivery': 'local-test' if cfg['provider']=='local' else 'resend' if cfg['external'] else 'unavailable'}


def recovery(handler, action, body):
    from .family_accounts import _email, _new_device, _rotate, _state
    api.limit_auth(handler)
    if action.endswith('/request'):
        email = _email(body)
        if not recovery_config()['available']:
            raise api.APIError('Chức năng gửi liên kết chưa được cấu hình.', 503)
        from .mail_delivery import enqueue_reset
        with api.connect(handler.server.database_path, True) as db:
            row = db.execute("SELECT * FROM family_accounts WHERE email=? AND status='active'", (email,)).fetchone()
            if row:
                enqueue_reset(db, row)
        return {'ok': True, 'message': 'Vui lòng kiểm tra hộp thư.'}, 200
    password, token = body.get('newPassword'), body.get('token')
    if not isinstance(password, str) or password != body.get('confirmPassword'):
        raise api.APIError('Hai mật khẩu mới cần trùng nhau.')
    credential = api.password_hash(password)
    if not isinstance(token, str) or not 20 <= len(token) <= 128:
        raise api.APIError('Liên kết không hợp lệ hoặc đã hết hạn.')
    with api.connect(handler.server.database_path, True) as db:
        row = db.execute("SELECT r.* FROM family_password_resets r JOIN family_accounts f ON f.id=r.family_id "
                         "WHERE token_hash=? AND redeemed_at IS NULL AND expires_at>? AND f.status='active'",
                         (hashlib.sha256(token.encode()).hexdigest(), api.stamp())).fetchone()
        if not row:
            raise api.APIError('Liên kết không hợp lệ hoặc đã hết hạn.')
        db.execute('UPDATE family_password_resets SET redeemed_at=? WHERE family_id=? AND redeemed_at IS NULL', (api.stamp(), row['family_id']))
        db.execute("UPDATE mail_outbox SET state='cancelled',error='password_changed' WHERE family_id=? AND kind='reset' AND state='queued'", (row['family_id'],))
        db.execute('UPDATE family_accounts SET password_hash=?,auth_revision=auth_revision+1 WHERE id=?', (credential, row['family_id']))
        db.execute('UPDATE family_devices SET revoked_at=? WHERE family_id=? AND revoked_at IS NULL', (api.stamp(), row['family_id']))
        family = db.execute('SELECT * FROM family_accounts WHERE id=?', (row['family_id'],)).fetchone()
        # The reset token authorizes this family, regardless of any identity that
        # happened to be signed in on this browser before the link was opened.
        device = _new_device(handler, db, family, remember=True, existing=None)
        parent = _rotate(handler, db, device, 'parent_full',
                         password_verified=True, active_profile='parent')
        state = _state(db, parent)
    return {'ok': True, **state}, 200


def companion_remaining(db,sid):
    from .member_entitlements import snapshot
    return snapshot(db,sid)['balances']['mascot']['remaining']

def reselect(db,sid,code):
    from .mascot_unlocks import select
    return select(db,sid,code)


def daily_counts(db, sid):
    local = api.now().astimezone(api.VN).replace(hour=0, minute=0, second=0, microsecond=0)
    start, end = api.stamp(local), api.stamp(local + timedelta(days=1))
    exams = db.execute("SELECT count(*) FROM exam_attempts WHERE student_id=? AND status='submitted' AND submitted_at>=? AND submitted_at<?", (sid,start,end)).fetchone()[0]
    answers = db.execute("SELECT count(*) FROM exam_answers a JOIN exam_attempts e ON e.id=a.attempt_id WHERE e.student_id=? AND e.status='submitted' AND e.submitted_at>=? AND e.submitted_at<? AND trim(COALESCE(json_extract(a.response_json,'$.answer'),''))<>''", (sid,start,end)).fetchone()[0]
    lessons = db.execute('SELECT count(*) FROM lesson_progress WHERE student_id=? AND first_completed_at>=? AND first_completed_at<?', (sid,start,end)).fetchone()[0]
    return {'date': local.date().isoformat(), 'timezone': 'Asia/Ho_Chi_Minh', 'submittedExams': exams, 'answeredQuestions': answers, 'completedLessons': lessons}


def daily_counts_many(db,ids):
    ids=list(ids);local=api.now().astimezone(api.VN).replace(hour=0,minute=0,second=0,microsecond=0)
    start,end=api.stamp(local),api.stamp(local+timedelta(days=1));selected=api.packed(ids)
    result={sid:{'date':local.date().isoformat(),'timezone':'Asia/Ho_Chi_Minh','submittedExams':0,'answeredQuestions':0,'completedLessons':0}for sid in ids}
    queries=(('submittedExams',"SELECT student_id,count(*)FROM exam_attempts WHERE student_id IN(SELECT value FROM json_each(?))AND status='submitted'AND submitted_at>=?AND submitted_at<?GROUP BY student_id"),('answeredQuestions',"SELECT e.student_id,count(*)FROM exam_answers a JOIN exam_attempts e ON e.id=a.attempt_id WHERE e.student_id IN(SELECT value FROM json_each(?))AND e.status='submitted'AND e.submitted_at>=?AND e.submitted_at<?AND trim(coalesce(json_extract(a.response_json,'$.answer'),''))<>''GROUP BY e.student_id"),('completedLessons',"SELECT student_id,count(*)FROM lesson_progress WHERE student_id IN(SELECT value FROM json_each(?))AND first_completed_at>=?AND first_completed_at<?GROUP BY student_id"))
    for key,sql in queries:
        for sid,count in db.execute(sql,(selected,start,end)):result[sid][key]=count
    return result


def today(handler, db, child):
    result = daily_counts(db, child['student_id'])
    provider = getattr(handler.server, 'local_pilot', None)
    if provider:
        with api.connect(provider.path) as pilot:
            mapped = pilot.execute('SELECT pilot_student_id FROM local_principals WHERE main_student_id=?', (child['student_id'],)).fetchone()
            if mapped:
                extra = daily_counts(pilot, mapped[0])
                for key in ('submittedExams','answeredQuestions','completedLessons'):
                    result[key] += extra[key]
    return result
