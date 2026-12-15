"""Read an unchanged duel without reserving SQLite's writer or advancing timers."""
import hashlib,hmac
from . import platform_api as api,game_claims as claims
from .arena import Arena,ArenaError
from .practice_bootstrap import reader,principal,identity

def read(handler,body):
    runtime=handler.server
    if (not getattr(runtime,'capacity_reads',None) or getattr(runtime,'local_test_games',None)
            or getattr(runtime,'local_pilot',None) or getattr(runtime,'free_vip_pilot',None)
            or getattr(runtime,'qa_arena_enabled',False)):return None
    arena=runtime.arena
    if type(arena) is not Arena:return None
    token=body.get('token');code=body.get('code')
    if not isinstance(token,str) or not isinstance(code,str):return None
    def capability(db):
        row,session=principal(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        if not api.same_origin(handler) or not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên đăng nhập cần được tải lại.',403)
        member=db.execute('SELECT m.*,d.status duel_status,d.started_at duel_started_at FROM arena_members m JOIN duels d ON d.id=m.duel_id WHERE m.token_hash=? AND m.student_id=? AND m.revoked_at IS NULL',(hashlib.sha256(token.encode()).hexdigest(),session['student_id'])).fetchone()
        if not member:raise api.APIError('Phòng không thuộc tài khoản đang đăng nhập.',403)
        source=claims.pool(handler,db)
        return session,member,source,(identity(row,session),member['room_id'],source)
    with reader(handler) as db:
        session,member,source,owner=capability(db)
        if member['result_json'] or member['duel_status']!='active' or not member['duel_started_at']:return None
        if not db.execute('SELECT 1 FROM student_grades g JOIN academic_years y ON y.id=g.academic_year_id WHERE g.student_id=? AND y.label=?',(session['student_id'],f'{api.academic()[0]}–{api.academic()[0]+1}')).fetchone():return None
        with arena.lock:
            room=arena.rooms.get(code)
            if (not room or room['id']!=member['room_id'] or room['status']!='playing'
                    or token not in room['players'] or room['players'][token].get('accountId')!=session['account_id']):return None
            if room.get('sourcePool','legacy')!=source:raise api.APIError('Nguồn câu của phòng không mở ở địa chỉ truy cập này.',403)
            # Any unsettled result still takes the authoritative writer path.
            if arena.retired or any(r['status'] in ('finished','cancelled') for r in arena.rooms.values()):return None
            checkpoint=arena.checkpoint();preview=Arena();preview.rooms=checkpoint['rooms'];preview.retired=checkpoint['retired']
            previous_seen=room['players'][token]['seen']
            try:result=preview.handle({'action':'state','code':code,'token':token,'sourcePool':source,'accountId':session['account_id']})
            except ArenaError:return None
            current=preview.rooms.get(code)
            if not current or token not in current['players']:return None
            seen=current['players'][token]['seen'];current['players'][token]['seen']=previous_seen
            # Reuse the real engine's cleanup/timer rules on a mutable copy.
            # If *any* room would change, the normal writer performs it instead.
            if preview.rooms!=arena.rooms or preview.retired!=arena.retired:return None
            room['players'][token]['seen']=seen
            result['gameClaim']=claims.public(handler,db,claims._row(db,session['student_id']))
        result['arenaDiscipline']=api.arena_discipline(db,session['student_id'])
    with reader(handler) as db:
        _,current,_,proof=capability(db)
        if proof!=owner:raise api.APIError('Hồ sơ hoặc phiên phòng vừa thay đổi.',403)
        if current['result_json'] or current['duel_status']!='active':return None
    return result,200
