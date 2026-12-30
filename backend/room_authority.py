"""Live account authorization for isolated rooms; no entitlement/session TTL.

The transport must also apply its normal site/release/maintenance gate. This
guard is deliberately measured as account work, separately from room SQL.
"""
import hmac
import json
from . import platform_api as api, game_claims as claims
from .system_settings import require_feature


class ReadHandler:
    """Authorization is a read even when the outer game command is POST."""
    command = 'GET'
    def __init__(self, handler):
        self.handler = handler
    def __getattr__(self, name):
        return getattr(self.handler, name)


def read_session(handler, db):
    return api.read_session(ReadHandler(handler), db)


def authorize(handler, db, game, room_id, method, body=None, *, session=None):
    body = body or {}
    if method not in ('GET', 'POST'):
        raise api.APIError('Phương thức không hợp lệ.', 405)
    session = read_session(handler, db) if session is None else session
    if not session:
        raise api.APIError('Em hãy đăng nhập để tiếp tục.', 401)
    if method == 'POST' and (not api.same_origin(handler) or not hmac.compare_digest(handler.headers.get('X-CSRF-Token', ''), session['csrf_token'])):
        raise api.APIError('Phiên đăng nhập cần được tải lại.', 403)
    require_feature(db, 'arena_open')
    route = db.execute('SELECT * FROM game_room_routes_v1 WHERE game=? AND room_id=? AND owner=?', (game, room_id, 'room-v1')).fetchone()
    if not route:
        return None  # The gateway may route an existing legacy room normally.
    member = db.execute('SELECT generation,state,participant_json FROM game_room_admissions_v1 WHERE room_key=? AND student_id=?', (route['room_key'], session['student_id'])).fetchone()
    row = claims._row(db, session['student_id'])
    terminal = route['status'] in ('finished', 'cancelled', 'expired', 'defeated')
    if game=='boss' and body.get('action')in(None,'state') and (not member or member['state']=='closed'and not terminal):
        from .room_protocol import OBSERVER
        return {'roomKey':route['room_key'],'game':game,'roomId':room_id,
                'actor':{'studentId':session['student_id'],'generation':OBSERVER,'grade':api.grade_for_student(db,session['student_id'],session['birth_year'])},
                'terminal':route['status']in ('defeated','expired'),'claim':claims.public(handler,db,row)}
    if not member:
        raise api.APIError('Em không thuộc phòng này.', 403)
    detached_read = game in ('capture_flag','animal_race') and member['state'] == 'closed' and (method == 'GET' or body.get('action') in ('state','leave'))
    if not terminal:
        if not detached_read and (not row or row['room_id'] != room_id or row['game'] != game or row['claim_id'] != member['generation']):
            raise api.APIError('Phiên phòng đã thay đổi.', 409)
        if not detached_read and member['state'] != 'active':
            raise api.APIError('Phòng đang được kết nối lại. Em hãy thử lại.', 503)
        if body.get('claimId') is not None and body['claimId'] != member['generation']:
            raise api.APIError('Phiên phòng đã thay đổi.', 409)
        if body.get('action') not in ('leave','release') and game!='boss' and route['source_pool'] != claims.pool(handler, db, game):
            raise api.APIError('Nguồn câu của phòng không mở ở địa chỉ truy cập này.', 403)
    participant = json.loads(member['participant_json'])
    if game == 'duel' and body.get('token') is not None and not hmac.compare_digest(str(body['token']), str(participant['token'])):
        raise api.APIError('Phiên phòng không hợp lệ.', 403)
    actor={'studentId':session['student_id'],'generation':member['generation']}
    if game=='boss':actor['grade']=participant['grade']
    return {'roomKey': route['room_key'], 'game': game, 'roomId': room_id,
            'actor': actor,
            'terminal': terminal, 'claim': claims.public(handler, db, row)}
