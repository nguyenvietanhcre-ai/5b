"""Read-only snapshots between human room clock boundaries; due transitions use the writer."""
from . import platform_api as api,game_claims as claims
from .practice_bootstrap import reader

def catalogue(handler):
    def principal(db):
        s=api.read_session(handler,db)
        if not s:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        from .system_settings import require_feature
        require_feature(db,'arena_open')
        return s
    def owner(s):return s['student_id'],s['token_hash'],s['csrf_token']
    with reader(handler) as db:
        s=principal(db);identity=owner(s);grade=api.grade_for_student(db,s['student_id'],s['birth_year'])
        result=claims._group_service(handler).catalogue(grade)
    with reader(handler) as db:
        if owner(principal(db))!=identity:raise api.APIError('Phiên chơi vừa thay đổi.',403)
    return result,200

def read(handler,rid):
    def session(db):
        result=api.read_session(handler,db)
        if not result:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        from .system_settings import require_feature
        require_feature(db,'arena_open')
        return result
    def owner(s):return s['student_id'],s['account_id'],s['token_hash'],s['csrf_token'],s.get('family_context') if isinstance(s,dict) else None
    with reader(handler) as db:
        s=session(db);identity=owner(s);service=claims._group_service(handler);room=service._load(db,rid);service._member(room,s['student_id']);now=service.clock()
        if room.get('playMode')=='bot' or room.get('hasCompanions') or room['status'] not in ('playing','intermission'):return None
        due=room.get('deadline') if room['status']=='playing' else room.get('nextAt')
        if due is None or due<=now:return None
        source=claims.pool(handler,db,room['mode'])
        if room.get('sourcePool',source)!=source:raise api.APIError('Nguồn câu của phòng không mở ở địa chỉ truy cập này.',403)
        result={'room':service.view(room,s['student_id'],now),'gameClaim':claims.public(handler,db,claims._row(db,s['student_id']))}
    with reader(handler) as db:
        s=session(db)
        if owner(s)!=identity or claims.pool(handler,db,room['mode'])!=source:raise api.APIError('Phiên chơi vừa thay đổi.',403)
    return result,200
