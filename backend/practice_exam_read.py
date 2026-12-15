"""Owned exam snapshots on stateless readers; expiry still belongs to the writer."""
from . import platform_api as api
from .practice_bootstrap import reader,principal,identity

class CoordinatorRequired(Exception):
    """A read discovered grading due; do not write from a stateless worker."""

def read(handler,exam_id):
    from .practice_sessions import expired
    with reader(handler) as db:
        row,session=principal(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        owner=identity(row,session)
        attempt=api.owned_attempt(db,session,exam_id)
        if attempt['status']!='submitted' and expired(db,'main',exam_id,attempt['due_at']):
            if getattr(handler.server,'defer_wallet_sync',False):raise CoordinatorRequired()
            return None
        result={'exam':api.exam_view(db,attempt)}
    # Do not return a snapshot if the device changed child/scope during rendering.
    with reader(handler) as db:
        row,session=principal(handler,db)
        if identity(row,session)!=owner:raise api.APIError('Hồ sơ hoặc phiên học vừa thay đổi.',403)
    return result,200
