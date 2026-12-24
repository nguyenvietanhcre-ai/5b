"""Evidence snapshots and admin-approved grouped reports. No paid AI calls."""
import html
import json
import secrets
import os
from contextlib import contextmanager, ExitStack
from datetime import datetime, timedelta
from types import SimpleNamespace
from . import platform_api as api
from . import mail_delivery as mail


def snapshot_enabled():
    return os.environ.get('MAM_TOAN_REPORT_SNAPSHOT_V1') == '1'


@contextmanager
def read_snapshot(db, *, enabled=True, pooled=False):
    """Pin a connection only after immutable replay preflight has missed."""
    query_only_set=False
    try:
        if enabled:
            if not pooled:
                db.execute('PRAGMA query_only=ON');query_only_set=True
            if not db.in_transaction:db.execute('BEGIN')
        yield db
    finally:
        if query_only_set:
            try:db.rollback()
            finally:db.execute('PRAGMA query_only=OFF')


@contextmanager
def reader(path, *, enabled=None):
    """One read-only SQL snapshot; never spans provider/network I/O."""
    enabled = snapshot_enabled() if enabled is None else enabled
    with api.connect(path) as db,read_snapshot(db,enabled=enabled,pooled=getattr(path,'read_only',False)):
        yield db


def snapshot_eligible(db, fid, email, snapshot):
    live = {child['id'] for child in eligible(db, fid, email)}
    children = snapshot.get('children', [])
    return bool(children) and {child['id'] for child in children} <= live


def eligible(db, fid, email):
    try:identity=int(fid)
    except(TypeError,ValueError):return[]
    return eligible_many(db,{identity:email})[identity]


def eligible_many(db,recipients,*,counts=False):
    from .learning_update import memberships
    result={fid:0 if counts else[]for fid in recipients}
    if not recipients:return result
    columns='f.id family_id,s.account_id'+(''if counts else',c.student_id id,c.declared_grade grade,s.full_name')
    children=list(db.execute('SELECT '+columns+" FROM json_each(?)wanted JOIN family_accounts f ON f.id=CAST(wanted.key AS INTEGER)JOIN mail_recipients r ON r.family_id=f.id JOIN family_children c ON c.family_id=f.id JOIN students s ON s.id=c.student_id JOIN accounts a ON a.id=s.account_id WHERE f.status='active'AND r.opted_in=1 AND f.email COLLATE BINARY=wanted.value AND r.email COLLATE BINARY=f.email AND s.status='active'AND a.status='active'ORDER BY f.id,c.student_id",(api.packed(recipients),)))
    tiers=memberships(db,children)
    for child in children:
        tier=tiers[child['account_id']]
        if tier in ('VIP', 'VIP+'):
            if counts:result[child['family_id']]+=1
            else:result[child['family_id']].append({'id':child['id'],'name':api.safe_nickname(child['full_name']),'grade':child['grade'],'plan':tier})
    return result


def period(value):
    try:
        start = datetime.strptime(value, '%Y-%m-%d').replace(tzinfo=mail.VN)
    except (ValueError, TypeError):
        raise api.APIError('Chọn ngày Chủ Nhật đầu kỳ báo cáo.')
    if start.weekday() != 6:
        raise api.APIError('Kỳ báo cáo bắt đầu vào Chủ Nhật.')
    return start, start + timedelta(days=7)


def prepare(path, fid, week, runtime=None, at=None):
    start, end = period(week)
    if end > mail.instant(at).astimezone(mail.VN):
        raise api.APIError('Kỳ học tập chưa kết thúc.', 409)
    # Freeze all facts from the same Sunday-to-Saturday period before approval.
    consistent = snapshot_enabled()
    cutoff = api.stamp() if consistent else None
    with api.connect(path) as db, ExitStack() as sources:
        old = db.execute('SELECT id FROM mail_reports WHERE family_id=? AND week=?', (fid, week)).fetchone()
        if old:
            return old[0]
        # Existing snapshots are immutable and need no new source snapshot.
        # Pin all eligibility/lesson/progress reads after that cheap replay.
        sources.enter_context(read_snapshot(db,enabled=consistent,pooled=getattr(path,'read_only',False)))
        family = db.execute('SELECT email FROM family_accounts WHERE id=?', (fid,)).fetchone()
        children = eligible(db, fid, family['email']) if family else []
        if not children:
            raise api.APIError('Gia đình cần xác nhận địa chỉ nhận, đồng ý nhận báo cáo và có con dùng VIP/VIP+.', 409)
        from .learning_insights import progress_entries
        handler = SimpleNamespace(server=runtime or SimpleNamespace())
        if consistent:handler.report_as_of = cutoff
        provider = getattr(handler.server, 'local_pilot', None)
        if consistent and provider:
            # Pin this source once for every child. Main and pilot each have
            # their own snapshot; this is not a distributed atomic snapshot.
            handler.report_pilot_db = sources.enter_context(reader(provider.path, enabled=True))
        for child in children:
            lessons = [dict(r) for r in db.execute('SELECT l.title,p.first_completed_at FROM lesson_progress p JOIN lessons l ON l.id=p.lesson_id WHERE p.student_id=? AND p.first_completed_at>=? AND p.first_completed_at<? ORDER BY p.first_completed_at,l.id',
                                                  (child['id'], api.stamp(start), api.stamp(end)))]
            entries = progress_entries(handler, db, child['id'], api.stamp(start), api.stamp(end))
            entries = [r for r in entries if r['finishedAt'] and start <= datetime.fromisoformat(r['finishedAt'].replace('Z', '+00:00')) < end]
            child['lessons'] = lessons
            child['exercises'] = [{k: r[k] for k in ('title', 'kindTitle', 'finishedAt', 'score', 'topicTitle')} for r in entries]
        snapshot = {'week': week, 'end': (end - timedelta(days=1)).date().isoformat(), 'children': children,
                    'createdAt': mail.stamp(at), 'aiGenerated': False, 'source': 'recorded_learning_activities'}
    with api.connect(path, True) as db:
        if consistent:
            existing = db.execute('SELECT id FROM mail_reports WHERE family_id=? AND week=?', (fid, week)).fetchone()
            if existing:return existing[0]
            fresh = db.execute('SELECT email FROM family_accounts WHERE id=?', (fid,)).fetchone()
            current = eligible(db, fid, fresh['email']) if fresh and fresh['email']==family['email'] else []
            expected = {(child['id'],child['grade'],child['plan']) for child in children}
            actual = {(child['id'],child['grade'],child['plan']) for child in current}
            if not expected or actual != expected:
                raise api.APIError('Điều kiện nhận báo cáo vừa thay đổi. Vui lòng thử lại.',409)
        identity = secrets.token_hex(16)
        db.execute('INSERT OR IGNORE INTO mail_reports(id,family_id,week,snapshot_json,created_at) VALUES(?,?,?,?,?)',
                   (identity, fid, week, mail.packed(snapshot), mail.stamp(at)))
        return db.execute('SELECT id FROM mail_reports WHERE family_id=? AND week=?', (fid, week)).fetchone()[0]


def prepare_due(path, runtime=None, at=None):
    at = mail.instant(at)
    # Prepare drafts before delivery window. Never approve or send AI output implicitly.
    local = at.astimezone(mail.VN)
    if local.hour != 6 or local.minute >= 40:
        return
    week = mail.current_week(at)
    with api.connect(path) as db:
        enabled = db.execute('SELECT reports_enabled FROM mail_settings WHERE id=1').fetchone()[0]
        ids = [r[0] for r in db.execute('SELECT r.family_id FROM mail_recipients r WHERE opted_in=1 AND NOT EXISTS(SELECT 1 FROM mail_reports p WHERE p.family_id=r.family_id AND p.week=?)', (week,))] if enabled else []
    for fid in ids:
        try:
            prepare(path, fid, week, runtime, at)
        except api.APIError:
            continue


def render(snapshot, comment=''):
    esc = html.escape
    subject = '5BMath · Tuần học ' + snapshot['week'] + ' – ' + snapshot['end']
    parts = [subject, '']
    sections = []
    for child in snapshot['children']:
        text = [child['name'] + ' · Lớp ' + str(child['grade'])]
        lessons, exercises = child['lessons'], child['exercises']
        text.append('Đánh dấu hoàn thành: ' + str(len(lessons)) + ' bài giảng. Dấu hoàn thành chưa xác nhận con đã hiểu bài.')
        text.extend('• ' + r['title'] for r in lessons)
        text.append('Bài luyện/kiểm tra đã nộp được ghi nhận: ' + str(len(exercises)) + '.')
        text.extend('• ' + r['title'] + (' · ' + str(r['score']) + '/10' if r['score'] is not None else ' · Chưa có điểm công bố') for r in exercises)
        if not lessons and not exercises:
            text.append('Chưa có hoạt động học tập trong kỳ được ghi nhận ở các nguồn này; chưa đủ dữ liệu để nhận xét tiến bộ.')
        text.append('Gợi ý đồng hành: cùng con xem lại bài đã học, hỏi con giải thích cách làm và ôn các câu còn vướng.')
        parts.extend(text + [''])
        sections.append('<section style="border-top:1px solid #ddd;padding:16px 0"><h2>' + esc(text[0]) + '</h2>' + ''.join('<p>' + esc(line) + '</p>' for line in text[1:]) + '</section>')
    if comment:
        parts.extend(['Nhận xét của người phụ trách:', comment, ''])
        sections.append('<h2>Nhận xét của người phụ trách</h2><p>' + esc(comment).replace('\n', '<br>') + '</p>')
    parts.extend(['Báo cáo tổng hợp hoạt động đã ghi nhận, không phải kết luận đầy đủ về năng lực của con.',
                  'Để dừng nhận báo cáo, trả lời thư này với nội dung Dừng báo cáo.', '5BMath · Gieo Mầm Toán'])
    markup = '<!doctype html><html lang="vi"><meta charset="utf-8"><body style="margin:0;background:#FFF9ED;color:#203A32;font:16px/1.6 Arial,sans-serif"><main style="max-width:640px;padding:24px;margin:auto"><h1 style="font-size:24px;color:#1F6248">' + esc(subject) + '</h1>' + ''.join(sections) + '<p>' + esc(parts[-3]) + '</p><p>Để dừng nhận báo cáo, trả lời thư này với nội dung Dừng báo cáo.</p><p>5BMath · Gieo Mầm Toán</p></main></body></html>'
    return subject, '\n'.join(parts), markup


def approve(db, report_id, user, comment, at=None):
    if not isinstance(comment, str) or len(comment) > 6000:
        raise api.APIError('Nhận xét tối đa 6.000 ký tự.')
    row = db.execute('SELECT p.*,f.email FROM mail_reports p JOIN family_accounts f ON f.id=p.family_id WHERE p.id=?', (report_id,)).fetchone()
    if not row or row['state'] == 'cancelled':
        raise api.APIError('Không tìm thấy bản báo cáo còn hiệu lực.', 404)
    permitted = (snapshot_eligible(db,row['family_id'],row['email'],json.loads(row['snapshot_json']))
                 if snapshot_enabled() else bool(eligible(db,row['family_id'],row['email'])))
    if not permitted:
        raise api.APIError('Gia đình chưa đủ điều kiện nhận báo cáo.', 409)
    old = db.execute('SELECT * FROM mail_outbox WHERE event_key=?', ('report:' + str(row['family_id']) + ':' + row['week'],)).fetchone()
    if old:
        return old['id']  # Immutable approved content: repeated clicks cannot mutate a sending request.
    db.execute("UPDATE mail_reports SET state='approved',comment=?,approved_by=? WHERE id=?", (comment.strip(), user['id'], report_id))
    _, end = period(row['week'])
    if end + timedelta(days=7) <= mail.instant(at).astimezone(mail.VN):
        raise api.APIError('Báo cáo đã quá kỳ gửi; cần kiểm tra trước khi gửi.', 409)
    identity = secrets.token_hex(16)
    db.execute('INSERT INTO mail_outbox(id,event_key,kind,family_id,recipient,ref,created_at,expires_at,next_at) VALUES(?,?,?,?,?,?,?,?,?)',
               (identity, 'report:' + str(row['family_id']) + ':' + row['week'], 'report', row['family_id'], row['email'], report_id,
                mail.stamp(at), mail.stamp(end + timedelta(days=7)), mail.stamp(at)))
    return identity
