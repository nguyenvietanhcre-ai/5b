"""Authenticated exports using approved version IDs, with atomic quota debit."""
import json
import secrets
from datetime import timedelta
from . import platform_api as api
from . import member_entitlements as accounts
from . import entitlement_ledger as ledger

LABELS = {'question_advanced':'Câu Nâng cao','question_thinking':'Câu Tư duy',
          'exam_general':'Đề chung','exam_school':'Đề theo trường'}


def pool(db, grade, kind):
    if kind == 'exam_general':
        from .sgk_free_bank import rows
        return [r['version_id'] for r in rows(db,grade)]
    if kind not in ('question_advanced','question_thinking'):
        return []
    from .question_access import version,digest
    return [r[0] for r in db.execute("SELECT m.version_id,m.content_sha256 FROM member_bank_levels_v1 m "
        "JOIN question_versions v ON v.id=m.version_id JOIN questions q ON q.id=v.question_id "
        "WHERE q.grade_id=? AND m.level=? AND v.status='published' AND m.approved=1 "
        "AND NOT EXISTS (SELECT 1 FROM sgk_free_questions f WHERE f.version_id=v.id)",
        (grade,4 if kind=='question_advanced' else 5)) if r[1] and digest(version(db,r[0]))==r[1]]


def debit(db, sid, kind, key, quantity):
    accounts.sync(db,sid)
    try:
        ledger.spend(db,sid,kind,key,quantity,api.stamp())
    except ValueError as error:
        raise api.APIError('Không đủ lượt '+LABELS[kind]+'. Lượt câu và lượt đề không thay thế cho nhau.',402) from error


def create(db,session,body):
    from .learning_update import membership
    from .system_settings import require_feature
    require_feature(db,'practice_open')
    if set(body)-{'kind','count','requestKey'}:
        raise api.APIError('Chỉ gửi loại lượt, số câu và mã yêu cầu.')
    kind=body.get('kind'); count=body.get('count',10); key=api.text_field(body,'requestKey',80,8)
    if kind not in ('question_advanced','question_thinking','exam_general') or type(count) is not int or not 1<=count<=100:
        raise api.APIError('Loại xuất hoặc số câu không hợp lệ.')
    if kind=='exam_general' and count!=10:
        raise api.APIError('Một lượt đề chung xuất một đề đủ 10 câu.')
    tier=membership(db,session)
    if tier not in ('VIP','VIP+','SVip') or kind=='question_thinking' and tier not in ('VIP+','SVip'):
        raise api.APIError('Loại nội dung này cần gói '+('VIP+' if kind=='question_thinking' else 'VIP')+'.',403)
    sid=session['student_id']
    prior=db.execute('SELECT kind,quantity,payload_json FROM entitlement_issues_v1 WHERE student_id=? AND request_key=?',(sid,key)).fetchone()
    if prior:
        stored=json.loads(prior[2])
        if prior[0]!=kind or stored['count']!=count:
            raise api.APIError('Mã yêu cầu đã dùng cho lựa chọn khác.',409)
        return {'exam':api.exam_view(db,api.owned_attempt(db,session,stored['examId']))}
    grade,ayid=api.ensure_grade(db,sid,session['birth_year'])
    available=pool(db,grade,kind)
    # Each export uses fresh identities. Existing attempts remain accessible without another debit.
    seen={r[0] for r in db.execute('SELECT i.question_version_id FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE a.student_id=?',(sid,))}
    available=[v for v in available if v not in seen]
    if len(available)<count:
        raise api.APIError('Kho chưa đủ '+str(count)+' câu mới phù hợp. Chưa trừ lượt; em có thể xem lại bài trong lịch sử.',409)
    active=db.execute("SELECT 1 FROM exam_attempts WHERE student_id=? AND status='in_progress' AND due_at>?",(sid,api.stamp())).fetchone()
    if active:
        raise api.APIError('Em hãy nộp hoặc tiếp tục bài đang làm trước khi xuất bài mới.',409)
    selected=secrets.SystemRandom().sample(available,count)
    quantity=1 if kind=='exam_general' else count
    debit(db,sid,kind,'export:'+key,quantity)
    minutes=max(10,min(180,count*3))
    eid=db.execute("INSERT INTO exams(exam_code,title,grade_level,duration_minutes,status,academic_year_id,owner_student_id,mode,week_limit,created_at,response_mode) VALUES(?,?,?,?,'published',?,?,'test',35,?,'typed')",
        ('5B-'+secrets.token_hex(5).upper(),LABELS[kind],grade,minutes,ayid,sid,api.stamp())).lastrowid
    for position,vid in enumerate(selected,1):
        options=json.loads(db.execute('SELECT options_json FROM question_versions WHERE id=?',(vid,)).fetchone()[0])
        secrets.SystemRandom().shuffle(options)
        db.execute('INSERT INTO exam_items VALUES(?,?,?,?,?)',(eid,position,vid,1,api.packed(options)))
    db.execute("INSERT INTO exam_attempts(exam_id,student_id,started_at,due_at,status,request_key) VALUES(?,?,?,?,'in_progress',?)",
        (eid,sid,api.stamp(),api.stamp(api.now()+timedelta(minutes=minutes)),'member:'+key))
    db.execute('INSERT INTO entitlement_issues_v1(student_id,request_key,request_hash,kind,quantity,payload_json,created_at) VALUES(?,?,?,?,?,?,?)',
        (sid,key,kind+':'+str(count),kind,quantity,api.packed({'examId':eid,'count':count,'versions':selected}),api.stamp()))
    return {'exam':api.exam_view(db,api.owned_attempt(db,session,eid))}
