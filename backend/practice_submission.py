"""Commit grading durably, then build the owned full review on a reader."""
import hmac,sqlite3
from . import platform_api as api
from .practice_bootstrap import principal,identity,reader

def _open(handler):
    from .deployment_state import website_cutover_frozen
    if website_cutover_frozen():raise api.APIError('Website đang cập nhật. Hãy thử lại.',503)


def _visible(db):
    # Staged requests bypass Handler.do_POST. Preserve its fail-closed site gate
    # on each existing transaction, including the authoritative writer.
    from . import site_visibility
    try:hidden=site_visibility.state(db)['hidden']
    except (sqlite3.Error,ValueError,TypeError,AttributeError,api.APIError)as error:
        raise api.APIError('Website đang cập nhật. Hãy thử lại.',503)from error
    if hidden:raise api.APIError('Website đang cập nhật. Hãy thử lại.',503)


def _session(handler,db,exam_id,owner=None,body=None):
    _visible(db)
    if not api.same_origin(handler):raise api.APIError('Yêu cầu phải xuất phát từ website đang mở.',403)
    row,session=principal(handler,db)
    if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
    if not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):
        raise api.APIError('Phiên đăng nhập cần được tải lại.',403)
    own=identity(row,session)
    if owner is not None and own!=owner:raise api.APIError('Hồ sơ hoặc phiên học vừa thay đổi.',403)
    attempt=api.owned_attempt(db,session,exam_id)
    body={}if body is None else body
    if not isinstance(body,dict):raise api.APIError('Dữ liệu gửi lên không hợp lệ.')
    if 'revision'in body:
        if type(body['revision'])is not int:raise api.APIError('Phiên bản bài làm không hợp lệ.')
        # A committed submission remains replayable after its last ACK was lost.
        if attempt['status']!='submitted':
            revision=db.execute('SELECT revision FROM family_exam_revisions WHERE attempt_id=?',(attempt['id'],)).fetchone()
            if body['revision']!=(revision[0]if revision else 0):
                raise api.APIError('Bài làm vừa được lưu trên thiết bị khác. Hãy tải lại trước khi nộp.',409)
    return own,attempt


def prepare(handler,exam_id,body=None):
    """Reject stale capabilities before entering the bounded writer queue."""
    _open(handler)
    with reader(handler)as db:
        own,_=_session(handler,db,exam_id,body=body)
    return own


def commit(handler,exam_id,owner=None,body=None):
    """The transaction/SAVEPOINT owns all scoring and side effects."""
    _open(handler)
    with api.connect(getattr(handler.server,'capacity_writes',handler.server.database_path),True) as db:
        _open(handler)
        own,attempt=_session(handler,db,exam_id,owner,body)
        api.submit(db,attempt)
    return {'owner':own,'examId':exam_id}


def render(handler,owner,exam_id):
    """Personal answers and scores are always fresh, never shared cached."""
    _open(handler)
    reviews=getattr(handler.server,'review_reads',None)
    with reader(handler,pool=reviews) as db:
        _visible(db)
        row,session=principal(handler,db)
        if identity(row,session)!=owner:raise api.APIError('Hồ sơ hoặc phiên học vừa thay đổi.',403)
        attempt=api.owned_attempt(db,session,exam_id)
        if attempt['status']!='submitted':raise api.APIError('Bài chưa được chốt. Em hãy kiểm tra lại.',409)
        result={'exam':api.exam_view(db,attempt)}
    with reader(handler,pool=reviews) as db:
        _visible(db)
        row,session=principal(handler,db)
        if identity(row,session)!=owner:raise api.APIError('Hồ sơ hoặc phiên học vừa thay đổi.',403)
    return result,200


def issue(handler,exam_id,body=None):
    """Compatibility path for synchronous servers and direct API callers."""
    result=commit(handler,exam_id,body=body)
    return render(handler,result['owner'],exam_id)
