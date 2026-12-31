"""Verify reusable SGK inputs outside the wallet writer; recheck revision at debit."""
from collections import OrderedDict
from threading import RLock
from types import MappingProxyType
from . import platform_api as api,learning_identity
_cache=OrderedDict();_lock=RLock()

def revision(db):return tuple(db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone())

def prepare(db,session,body):
    if body.get('kind') not in ('sgk','exam_general') or body.get('lesson'):return None
    if body.get('kind')=='exam_general':
        from .export_selection_index import get
        grade=api.grade_for_student(db,session['student_id'],session['birth_year'])
        index=get(db,grade)
        if index is not None and index['defaults']:
            return (revision(db),grade,{'':index['defaults']},index['identities'])
        from .cdnc_bank import candidate_ids
        grade=api.grade_for_student(db,session['student_id'],session['birth_year'])
        if candidate_ids(db,grade):return None
    from .sgk_free_bank import active,rows
    if not active(db):return None
    from .practice_inventory_cache import _key
    grade=api.grade_for_student(db,session['student_id'],session['birth_year']);key=_key(db,grade)
    if key is None:return None
    with _lock:
        if key not in _cache:
            selected=rows(db,grade);groups={'':tuple(r['version_id'] for r in selected)}
            for row in selected:groups.setdefault(row['topic_key'],[]).append(row['version_id'])
            groups={name:tuple(ids) for name,ids in groups.items()}
            identities=learning_identity.keys_many(db,groups[''])
            _cache[key]=(revision(db),grade,MappingProxyType(groups),MappingProxyType(identities))
            while len(_cache)>10:_cache.popitem(last=False)
        _cache.move_to_end(key)
        return _cache[key]

def issue(handler,body):
    import hmac
    from .practice_bootstrap import reader,principal,identity
    from .practice_exports import create
    if not api.same_origin(handler):raise api.APIError('Yêu cầu phải xuất phát từ website đang mở.',403)
    with reader(handler) as db:
        row,session=principal(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        if not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên học đã thay đổi.',403)
        owner=identity(row,session);prepared=prepare(db,session,body)
    with api.connect(getattr(handler.server,'capacity_writes',handler.server.database_path),True) as db:
        row,session=principal(handler,db)
        if identity(row,session)!=owner:raise api.APIError('Hồ sơ vừa thay đổi.',403)
        record=create(db,session,body,prepared=prepared,defer_view=True)
    with reader(handler) as db:
        row,session=principal(handler,db)
        if identity(row,session)!=owner:raise api.APIError('Hồ sơ vừa thay đổi.',403)
        result={'exam':api.exam_view(db,api.owned_attempt(db,session,record['examId']))}
    with reader(handler) as db:
        row,session=principal(handler,db)
        if identity(row,session)!=owner:raise api.APIError('Hồ sơ vừa thay đổi.',403)
    return result,200
