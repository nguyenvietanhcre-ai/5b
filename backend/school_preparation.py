"""Prepare a school paper on a read snapshot; commit under current ownership."""
import hmac, re
from . import platform_api as api
from .practice_bootstrap import reader,principal,identity
from .staged_exports import PreparationChanged,history_revision
from .practice_preparation import revision
from .signup_trial_pool import revision as trial_revision

def prepare(handler,body):
    if not api.same_origin(handler):raise api.APIError('Yêu cầu phải xuất phát từ website đang mở.',403)
    if not isinstance(body,dict)or set(body)-{'school','requestKey','walletConfirmation'}or not isinstance(body.get('school'),str)or not isinstance(body.get('requestKey'),str)or not re.fullmatch(r'[\w-]{8,80}',body['requestKey']):raise api.APIError('Yêu cầu tạo đề không hợp lệ.')
    with reader(handler)as db:
        row,session=principal(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        if not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên học đã thay đổi.',403)
        if api.grade_for_student(db,session['student_id'],session['birth_year'])!=5:raise api.APIError('Đề theo trường dành cho khối 5.',403)
        owner=identity(row,session);sid=session['student_id']
        prior=db.execute('SELECT 1 FROM school_exam_requests WHERE student_id=? AND request_key=?',(sid,body['requestKey'])).fetchone()
        if prior:return owner,None
        # Preserve existing monthly reconciliation for legacy direct clients.
        # The authoritative writer handles a due rollover before checking funds.
        from .entitlement_reconciliation import needs_sync
        if needs_sync(db,sid):return owner,None
        from .practice_wallet_quote import quote
        quote(db,session,'school-exams/bank-start',body,reconcile=False)
        from .learning_update import membership
        if membership(db,session)=='Free':raise api.APIError('Đề C2 CLC dành cho gói VIP trở lên.',403)
        source=revision(db);history=history_revision(db,sid);trial=trial_revision()
        memo=getattr(db,'allocation_preparations',None)
        key=('school',owner,api.packed(body),source,history,trial)
        if memo is not None and key in memo:return owner,memo[key]
        from .cdnc_school import build
        paper=build(db,body['school'],sid)
        selection={'source':source,'history':history,'trial':trial,'paper':paper}
        if memo is not None:memo[key]=selection
        return owner,selection

def issue(handler,body):
    from .cdnc_school import start
    from .school_exams import owned,visible
    for _ in range(3):
        owner,prepared=prepare(handler,body)
        try:
            with api.connect(getattr(handler.server,'capacity_writes',handler.server.database_path),True)as db:
                row,session=principal(handler,db)
                if not session or identity(row,session)!=owner:raise api.APIError('Hồ sơ vừa thay đổi.',403)
                if not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên học đã thay đổi.',403)
                attempt=start(db,session,body,prepared=prepared,defer_view=True)['attemptId']
        except PreparationChanged:continue
        with reader(handler)as db:
            row,session=principal(handler,db)
            if not session or identity(row,session)!=owner:raise api.APIError('Hồ sơ vừa thay đổi.',403)
            result={'exam':visible(owned(db,session['student_id'],attempt),db)}
        with reader(handler)as db:
            row,session=principal(handler,db)
            if identity(row,session)!=owner:raise api.APIError('Hồ sơ vừa thay đổi.',403)
        return result,200
    raise PreparationChanged()
