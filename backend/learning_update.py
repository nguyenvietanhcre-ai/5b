"""Membership, usage, classroom views and pending bank-transfer orders."""
from collections import defaultdict
from datetime import datetime, timedelta
import os

from .platform_api import APIError, VN, now, stamp
from .nickname_policy import safe_nickname

LIMITS = {'content': 1, 'combined': 1, 'human': 3, 'bot': 5}


def unlimited_games():
    """Temporary game-only policy, enabled explicitly by the local runtime."""
    return os.environ.get('MAM_TOAN_UNLIMITED_GAMES') == '1'


def membership(db, session, *, include_trial=True):
    # Only immutable per-request read snapshots expose this memo. Writers and
    # fresh principal rechecks always evaluate current entitlements normally.
    memo=getattr(db,'request_memberships',None)
    if memo is None:return _membership(db,session,include_trial=include_trial)
    key=(session['account_id'],include_trial)
    if key not in memo:memo[key]=_membership(db,session,include_trial=include_trial)
    return memo[key]


def _membership(db, session, *, include_trial=True):
    aid = session['account_id']
    if db.execute('SELECT 1 FROM access_entitlements WHERE account_id=? AND starts_at<=? AND (ends_at IS NULL OR ends_at>?)',
                  (aid, stamp(), stamp())).fetchone():
        return 'SVip'
    account = db.execute('SELECT vip_plus_expires_at,vip_expires_at FROM accounts WHERE id=?', (aid,)).fetchone()
    if not account:raise APIError('Tài khoản không còn hoạt động.',401)
    plus,expiry=account
    if plus and plus>stamp():return 'VIP+'
    from .family_personal import bonus_tier
    bonus = bonus_tier(db,aid)
    if (plus and plus > stamp()) or bonus == 'VIP+':
        return 'VIP+'
    if (expiry and expiry > stamp()) or bonus == 'VIP':return 'VIP'
    from .signup_trials import by_account
    return 'VIP+' if include_trial and by_account(db,aid) else 'Free'


def memberships(db,sessions,*,include_trial=True):
    """Batch current rights for a visible roster, confined to this SQL snapshot."""
    from .platform_api import packed
    sessions=list(sessions);ids=list({s['account_id']for s in sessions})
    if not ids:return{}
    now_at=stamp();selected=packed(ids)
    accounts={r['id']:r for r in db.execute('SELECT a.id,a.vip_expires_at,a.vip_plus_expires_at,EXISTS(SELECT 1 FROM access_entitlements e WHERE e.account_id=a.id AND e.starts_at<=?AND(e.ends_at IS NULL OR e.ends_at>?)) internal FROM accounts a WHERE a.id IN(SELECT value FROM json_each(?))',(now_at,now_at,selected))}
    bonus={}
    for aid,tier in db.execute('SELECT account_id,tier FROM child_referral_periods WHERE account_id IN(SELECT value FROM json_each(?))AND starts_at<=?AND ends_at>? UNION ALL SELECT s.account_id,r.tier FROM family_referral_rewards_v4 r JOIN students s ON s.id=r.student_id WHERE s.account_id IN(SELECT value FROM json_each(?))AND r.revoked_at IS NULL AND r.starts_at<=?AND r.ends_at>?',(selected,now_at,now_at,selected,now_at,now_at)):
        if bonus.get(aid)!='VIP+':bonus[aid]=tier
    trials=set()
    if include_trial:
        from .signup_trials import installed
        if installed(db):trials={r[0]for r in db.execute("SELECT s.account_id FROM family_signup_trials_v1 t JOIN students s ON s.id=t.student_id JOIN accounts a ON a.id=s.account_id WHERE s.account_id IN(SELECT value FROM json_each(?))AND t.starts_at<=?AND t.ends_at>?AND s.status='active'AND a.status='active'",(selected,now_at,now_at))}
    result={}
    for aid in ids:
        a=accounts.get(aid)
        if a is None:raise APIError('Tài khoản không còn hoạt động.',401)
        result[aid]='SVip'if a['internal']else'VIP+'if(a['vip_plus_expires_at']or'')>now_at or bonus.get(aid)=='VIP+'else'VIP'if(a['vip_expires_at']or'')>now_at or bonus.get(aid)=='VIP'else'VIP+'if aid in trials else'Free'
    return result


def usage(db, session):
    from .system_settings import settings
    day = now().astimezone(VN).date().isoformat()
    counts = dict(db.execute('SELECT category,count(*) FROM daily_usage WHERE student_id=? AND day=? GROUP BY category',
                             (session['student_id'], day)))
    paid = membership(db, session) != 'Free'
    limits = settings(db)['free_limits']
    games_open = unlimited_games()
    return {key: {'used': counts.get(key, 0),
                  'limit': None if paid or games_open and key in ('human', 'bot') else limits[key]}
            for key in LIMITS}


def consume(db, session, category, key):
    if db.execute('SELECT 1 FROM daily_usage WHERE student_id=? AND category=? AND request_key=?',
                  (session['student_id'], category, key)).fetchone():
        return
    value = usage(db, session)[category]
    if value['limit'] is not None and value['used'] >= value['limit']:
        raise APIError('Em đã dùng hết lượt hôm nay. Vào Nâng cấp gói để luyện tập không giới hạn.', 429)
    db.execute('INSERT INTO daily_usage VALUES (?,?,?,?)',
               (session['student_id'], now().astimezone(VN).date().isoformat(), category, key))


def enrolled(db, session, class_id):
    if membership(db, session) != 'SVip':
        raise APIError('Lớp Zoom dành cho học sinh nội bộ.', 403)
    row = db.execute('SELECT c.*,t.full_name teacher FROM online_classes c JOIN teachers t ON t.id=c.teacher_id '
                     'JOIN class_enrollments e ON e.class_id=c.id WHERE c.id=? AND e.student_id=? '
                     'AND e.left_at IS NULL AND c.status=\'active\'', (class_id, session['student_id'])).fetchone()
    if not row:
        raise APIError('Lớp học không thuộc tài khoản của em.', 403)
    return dict(row)


def local_date(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(VN).date()


def classroom(db, session, class_id, query):
    from .zoom_classroom import notice_snapshot
    info = enrolled(db, session, class_id)
    start, end = (query.get(k, [''])[0] for k in ('from', 'to'))
    try:
        if start: datetime.strptime(start, '%Y-%m-%d')
        if end: datetime.strptime(end, '%Y-%m-%d')
    except ValueError:
        raise APIError('Ngày lọc không hợp lệ.')
    if start and end and start > end:
        raise APIError('Từ ngày phải trước hoặc bằng đến ngày.')
    sessions = [dict(r) for r in db.execute('SELECT * FROM class_sessions WHERE class_id=? ORDER BY starts_at DESC', (class_id,))]
    month_scores, cycle_scores = defaultdict(list), defaultdict(list)
    anchor = datetime.fromisoformat(db.execute('SELECT instruction_starts_on FROM academic_years WHERE id=?', (info['academic_year_id'],)).fetchone()[0]).date()
    assignments = []
    calendar_by_month=defaultdict(list)
    from .class_records import populate_student
    populate_student(db,sessions,session['student_id'])
    for lesson in sessions:
        date = local_date(lesson['starts_at'])
        lesson['date'] = date.isoformat()
        calendar_by_month[date.strftime('%Y-%m')].append({'id':lesson['id'],'title':lesson['title'],'startsAt':lesson['starts_at'],'date':lesson['date'],'status':lesson['attendance_status']})
        lesson['complete'] = bool(lesson['assignments']) and all(a['score'] is not None for a in lesson['assignments'])
        assignments.extend(lesson['assignments'])
        for a in lesson['assignments']:
            if a['score'] is not None:
                month_scores[date.strftime('%Y-%m')].append(a['score'])
        cycle = max(0, (date-anchor).days // 14)
        cycle_scores[cycle].extend(a['score'] for a in lesson['assignments'] if a['score'] is not None)
    fees = []
    from .tuition import fee_detail
    for r in db.execute('SELECT * FROM class_fees WHERE class_id=? AND student_id=? ORDER BY month DESC', (class_id, session['student_id'])):
        calendar=sorted(calendar_by_month[r['month']],key=lambda r:(r['startsAt'],r['id']))
        fees.append(fee_detail(db,r,calendar=calendar))
    return {'class': info, 'sessions': [s for s in sessions if (not start or s['date'] >= start) and (not end or s['date'] <= end)],
            'months': [{'month': m, 'average': round(sum(v)/len(v), 2)} for m, v in sorted(month_scores.items())],
            'cycles': [{'index': c, 'from': (anchor+timedelta(days=c*14)).isoformat(),
                        'to': (anchor+timedelta(days=c*14+13)).isoformat(),
                        'average': round(sum(v)/len(v), 2) if v else None} for c, v in sorted(cycle_scores.items(), reverse=True)], 'fees': fees,
            **notice_snapshot(db, session, class_id)}


def class_ranking(db, session, class_id, query):
    info = enrolled(db, session, class_id)
    assignment = query.get('assignment', [''])[0]
    cycle = query.get('cycle', [''])[0]
    if not assignment and not cycle: raise APIError('Chọn bài tập hoặc chu kỳ.')
    if assignment and not db.execute('SELECT 1 FROM class_assignments a JOIN class_sessions s ON s.id=a.session_id WHERE a.id=? AND s.class_id=?', (assignment, class_id)).fetchone():
        raise APIError('Bài tập không thuộc lớp này.', 404)
    anchor = datetime.fromisoformat(db.execute('SELECT instruction_starts_on FROM academic_years WHERE id=?', (info['academic_year_id'],)).fetchone()[0]).date()
    try: index = int(cycle) if cycle else None
    except ValueError: raise APIError('Chu kỳ không hợp lệ.')
    if index is not None and not 0 <= index <= 30: raise APIError('Chu kỳ không hợp lệ.')
    students = db.execute('SELECT s.id,s.full_name FROM students s JOIN class_enrollments e ON e.student_id=s.id WHERE e.class_id=? AND e.left_at IS NULL', (class_id,)).fetchall()
    rows = []
    scores_by_student=defaultdict(list)
    for r in db.execute('SELECT x.student_id,x.score,s.starts_at,a.id FROM class_scores x JOIN class_assignments a ON a.id=x.assignment_id JOIN class_sessions s ON s.id=a.session_id JOIN class_enrollments e ON e.student_id=x.student_id AND e.class_id=s.class_id AND e.left_at IS NULL WHERE s.class_id=?'+(' AND a.id=?' if assignment else ''), (class_id,assignment) if assignment else (class_id,)):
        if str(r['id'])==assignment if assignment else max(0,(local_date(r['starts_at'])-anchor).days//14)==index:scores_by_student[r['student_id']].append(r['score'])
    for student in students:
        scores = scores_by_student[student['id']]
        rows.append({'name': safe_nickname(student['full_name']), 'mine': student['id'] == session['student_id'], 'value': round(sum(scores)/len(scores), 2) if scores else None})
    rows.sort(key=lambda r: -(r['value'] if r['value'] is not None else -1))
    previous, rank = object(), 0
    for i, row in enumerate(rows, 1):
        if row['value'] != previous: rank = i
        previous = row['value']
        row['rank'] = rank if row['value'] is not None else None
    return {'rows': rows}


def payment(db, session, body):
    from .payments import create_order
    return create_order(db, session, body)
