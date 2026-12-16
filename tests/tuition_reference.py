"""Frozen pre-optimization preview (deployed b93a43), for financial parity QA."""
import hashlib
from backend.tuition import APIError,MAX_AMOUNT,month_field,session_calendar,snapshot,packed,safe_nickname

def preview(db, info, body):
    if set(body)-{'month'}:
        raise APIError('Chỉ cần chọn tháng để tính học phí.')
    month = month_field(body.get('month'))
    rate = info['session_fee']
    if rate is None:
        raise APIError('Admin cần cấu hình học phí mỗi buổi của lớp trước khi tính.')
    if type(rate) is not int or not 0 <= rate <= MAX_AMOUNT:
        raise APIError('Học phí mỗi buổi không hợp lệ.')
    class_id = info['id']
    students = db.execute('SELECT s.*,a.deleted_at,a.status account_status FROM students s '
        'LEFT JOIN accounts a ON a.id=s.account_id WHERE '
        'EXISTS(SELECT 1 FROM class_enrollments e WHERE e.student_id=s.id AND e.class_id=? AND e.left_at IS NULL) '
        'OR EXISTS(SELECT 1 FROM class_attendance a JOIN class_sessions c ON c.id=a.session_id '
        "WHERE a.student_id=s.id AND c.class_id=? AND substr(datetime(c.starts_at,'+7 hours'),1,7)=?) "
        'OR EXISTS(SELECT 1 FROM class_fees f WHERE f.student_id=s.id AND f.class_id=? AND f.month=?) ORDER BY s.id',
        (class_id, class_id, month, class_id, month)).fetchall()
    fees = {row['student_id']: row for row in db.execute('SELECT * FROM class_fees WHERE class_id=? AND month=? ORDER BY id', (class_id, month))}
    rows, token_students = [], []
    for student in students:
        sid = student['id']
        old = fees.get(sid)
        eligible = bool(student['account_id'] and student['deleted_at'] is None and student['status'] == 'active')
        if not eligible and not old:
            continue
        current = db.execute('SELECT 1 FROM class_enrollments WHERE student_id=? AND class_id=? AND left_at IS NULL', (sid, class_id)).fetchone()
        sessions = session_calendar(db, class_id, sid, month)
        saved = snapshot(rate, sessions)
        amount = rate*saved['chargedCount']
        paid = bool(old and (old['paid_at'] or db.execute("SELECT 1 FROM payment_orders WHERE fee_id=? AND status='paid'", (old['id'],)).fetchone()))
        locked = paid or not eligible
        if not locked and amount > MAX_AMOUNT:
            raise APIError(f'Học phí của {safe_nickname(student["full_name"])} vượt giới hạn 1.000.000.000 đồng.')
        changed = bool(not locked and (not old or old['source'] != 'calculated' or old['amount'] != amount
            or old['session_fee'] != rate or old['sessions_json'] != packed(sessions)))
        rows.append({'studentId': sid, 'fullName': safe_nickname(student['full_name']), 'accountId': student['account_id'],
            'historical': not bool(current), 'eligible': eligible, 'chargedCount': saved['chargedCount'], 'freeCount': saved['freeCount'],
            'absentCount': saved['absentCount'], 'pendingCount': saved['pendingCount'], 'amount': old['amount'] if locked and old else amount,
            'calculatedAmount': amount, 'existingAmount': old['amount'] if old else None, 'feeId': old['id'] if old else None,
            'paidAt': old['paid_at'] if old else None, 'source': old['source'] if old else 'calculated', 'locked': locked,
            'lockedReason': 'paid' if paid else 'inactive' if not eligible else None, 'sessions': sessions, 'changed': changed})
        token_students.append(dict(student))
    sessions_input = [dict(row) for row in db.execute("SELECT * FROM class_sessions WHERE class_id=? AND substr(datetime(starts_at,'+7 hours'),1,7)=? ORDER BY id", (class_id, month))]
    attendance = [dict(row) for row in db.execute('SELECT a.* FROM class_attendance a JOIN class_sessions c ON c.id=a.session_id '
        "WHERE c.class_id=? AND substr(datetime(c.starts_at,'+7 hours'),1,7)=? ORDER BY a.session_id,a.student_id", (class_id, month))]
    enrollments = [dict(row) for row in db.execute('SELECT * FROM class_enrollments WHERE class_id=? ORDER BY id', (class_id,))]
    orders = [dict(row) for row in db.execute('SELECT o.* FROM payment_orders o JOIN class_fees f ON f.id=o.fee_id '
        'WHERE f.class_id=? AND f.month=? ORDER BY o.id', (class_id, month))]
    inputs = {'class': dict(info), 'month': month, 'students': token_students, 'sessions': sessions_input,
              'attendance': attendance, 'enrollments': enrollments, 'fees': [dict(row) for row in fees.values()], 'orders': orders}
    token = hashlib.sha256(packed(inputs).encode()).hexdigest()
    totals = {key: sum(row[key] for row in rows) for key in ('chargedCount', 'freeCount', 'absentCount', 'pendingCount')}
    totals.update(students=len(rows), totalAmount=sum(row['amount'] for row in rows),
                  paidLocked=sum(row['lockedReason'] == 'paid' for row in rows), changed=sum(row['changed'] for row in rows))
    return {'classId': class_id, 'className': info['name'], 'month': month, 'sessionFee': rate,
            'previewToken': token, 'rows': rows, 'totals': totals}
