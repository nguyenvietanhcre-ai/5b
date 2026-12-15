"""Committed, revision-bound SGK game rows. Never cache players, permissions or money."""
from collections import OrderedDict
from threading import RLock
import hmac
from . import platform_api as api
from .practice_inventory_cache import _key
_cache=OrderedDict();_lock=RLock()

def rows(db,grade,level=None):
    from . import sgk_free_bank as bank
    week=api.academic()[1];key=_key(db,('game-bank',grade,week),allow_writer=True)
    readonly=bool(db.in_transaction and db.execute('pragma query_only').fetchone()[0])
    with _lock:pool=_cache.get(key) if key else None
    if pool is None:
        # A writer may use an already committed cache entry, but can never
        # publish uncommitted source data under a revision that may roll back.
        pool=tuple(r for r in bank.rows(db,grade) if r['available_week']<=week)
        if key and readonly:
            with _lock:
                _cache[key]=pool
                while len(_cache)>10:_cache.popitem(last=False)
    return [r for r in pool if level is None or r['source_level']==level]

def warm(handler):
    from .practice_bootstrap import reader
    from . import sgk_free_bank as bank
    with reader(handler) as db:
        session=api.read_session(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        if not api.same_origin(handler) or not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên đăng nhập cần được tải lại.',403)
        from .system_settings import require_feature
        require_feature(db,'arena_open')
        if bank.active(db) and bank.editorial(db):rows(db,api.grade_for_student(db,session['student_id'],session['birth_year']))
