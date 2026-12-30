"""Account-owned creation snapshots. Never accepts client identity/questions."""
import hashlib
from copy import deepcopy
from . import platform_api as api, game_claims as claims
from .arena import Arena, ArenaError
from .nickname_policy import safe_nickname
from .room_protocol import RoomError


def participant(handler, db, session):
    grade, _ = api.ensure_grade(db, session['student_id'], session['birth_year'])
    pet = db.execute('SELECT c.xp,m.name FROM student_companions c JOIN mascots m ON m.id=c.mascot_id WHERE c.student_id=?', (session['student_id'],)).fetchone()
    if not pet:
        raise api.APIError('Hồ sơ linh vật chưa sẵn sàng.', 409)
    outcomes = dict(db.execute("SELECT p.outcome,count(*) FROM duel_players p JOIN duels d ON d.id=p.duel_id WHERE p.student_id=? AND d.status='completed' GROUP BY p.outcome", (session['student_id'],)))
    stats = {'xp': pet['xp'], 'level': api.rank_level(pet['xp']), 'wins': outcomes.get('win', 0),
             'losses': outcomes.get('lose', 0), 'mascot': api.mascot_code(pet['name'])}
    import secrets
    return {'accountId': session['account_id'], 'name': safe_nickname(session['full_name']),
            'grade': grade, 'stats': stats, 'token': secrets.token_urlsafe(32)}


def duel_snapshot(handler, db, session, body, now):
    if 'public' in body and type(body['public']) is not bool:
        raise api.APIError('Lựa chọn phòng công khai không hợp lệ.')
    member = participant(handler, db, session)
    api._require_arena_available(db, session['student_id'])
    native = api.native_test_games(handler)
    source = native.arena if native is not None else api.qa_arena_source(handler, db)
    if getattr(handler.server, 'qa_arena_enabled', False) is True and source is None:
        raise api.APIError('Nguồn Đấu trí QA chưa được cấu hình an toàn.', 503)
    from .content_retirement import retired
    from .curriculum_samples import active as samples_active
    from .sgk_free_bank import active as sgk_active
    if retired(db, member['grade']) and source is None and not samples_active(db, member['grade']) and not sgk_active(db):
        raise api.APIError('Đấu trí đang chờ ngân hàng mới; lịch sử được giữ.', 503)
    from .question_bank import arena_questions
    factory = source.questions if source is not None else lambda g, d, s: arena_questions(db, g, d, s, api.academic()[1])
    arena = Arena()
    data = {'action': 'quick' if body.get('action') == 'quick' else 'create', 'grade': member['grade'],
            'name': member['name'], 'accountId': member['accountId'], 'stats': member['stats'],
            'difficulty': 0, 'scope': body.get('scope', 'weekly'), 'public': body.get('public', False),
            'sourcePool': claims.pool(handler, db)}
    try:
        entered = arena.handle(data, question_provider=factory, now=now / 1000)
    except ArenaError as error:
        raise api.APIError(str(error), error.status) from error
    room = arena.rooms[entered['code']]
    room['players'][member['token']] = room['players'].pop(entered['token'])
    room['host'] = member['token']
    return {'game': 'duel', 'room': deepcopy(room), 'members': {str(session['student_id']): member}}


def register_duel_member(db, room_key, room, student_id, member):
    old = db.execute('SELECT duel_id FROM arena_members WHERE room_id=? LIMIT 1', (room['id'],)).fetchone()
    if old:
        duel_id = old[0]
    else:
        duel_id = db.execute("INSERT INTO duels(grade_id,mode,join_code,status,difficulty,curriculum_mode,settings_json,created_at) VALUES(?,?,?,'waiting',?,?,?,?)",
                             (room['grade'], 'public' if room.get('public') else 'friends', room['code'], 1,
                              'weekly' if room['scope'] == 'weekly' else 'exam',
                              api.packed({'runtime': 'room-do-v1', 'roomKey': room_key}), api.stamp())).lastrowid
    token_hash = hashlib.sha256(member['token'].encode()).hexdigest()
    prior = db.execute('SELECT student_id FROM arena_members WHERE token_hash=?', (token_hash,)).fetchone()
    if prior:
        if prior[0] != student_id:
            raise RoomError('Duel token ownership changed', 409)
        return duel_id
    slot = db.execute('SELECT count(*) FROM arena_members WHERE room_id=?', (room['id'],)).fetchone()[0] + 1
    if slot > 2:
        raise RoomError('Duel room is full', 409)
    db.execute('INSERT INTO arena_members(room_id,token_hash,student_id,duel_id) VALUES(?,?,?,?)', (room['id'], token_hash, student_id, duel_id))
    db.execute('INSERT INTO duel_players(duel_id,student_id,slot) VALUES(?,?,?)', (duel_id, student_id, slot))
    return duel_id


def group_snapshot(handler, db, session, body, now):
    import secrets
    from .room_engine import IsolatedGroup
    mode = body.get('mode')
    if mode == 'animal_race':
        raise api.APIError('Đua Thú đã được thay bằng Cướp Cờ. Em hãy chọn Cướp Cờ để tạo trận mới.', 410)
    if mode != 'capture_flag' or body.get('playMode', 'human') not in ('human', 'bot'):
        raise api.APIError('Game hoặc chế độ chơi không hợp lệ.')
    if 'public' in body and type(body['public']) is not bool:
        raise api.APIError('Lựa chọn phòng công khai không hợp lệ.')
    service = claims._group_service(handler)
    runtime = getattr(handler.server, 'local_test_games', None)
    if runtime is not None and not runtime.allowed(handler, group_games=True):
        raise api.APIError('Nguồn game thử cục bộ chỉ mở qua địa chỉ localhost đã cấu hình.', 403)
    if not service.enabled():
        raise api.APIError('Game đang chờ nguồn câu hỏi và chính sách lượt chơi được duyệt.', 503)
    member = participant(handler, db, session)
    member.update(mascot=member['stats']['mascot'], xp=member['stats']['xp'])
    questions = service.source.select(member['grade'], mode)
    sid = session['student_id']
    room = {'id':secrets.token_hex(16),'code':secrets.token_hex(4).upper(),
            'mode':mode,'grade':member['grade'],'createdAt':now,'status':'waiting',
            'mapIndex':secrets.randbelow(10),'round':0,'target':5,'players':[],
            'questions':questions,'deadline':None,'nextAt':None,'rankings':[],
            'winnerId':None,'endReason':None,'sourceRevision':service.source.revision,
            'sourcePool':claims.pool(handler, db, mode),'hostId':sid,'fillAt':now+30000,
            'hostDecision':False,'playMode':body.get('playMode','human'),
            'public':False if body.get('playMode') == 'bot' else body.get('public',True)}
    room['players'].append({'studentId':sid,'name':member['name'],'mascot':member['mascot'],
            'xp':member['xp'],'seat':0,'steps':0,'correct':0,'totalTimeMs':0,
            'lastStepAt':now,'answered':False,'answerCorrect':None,'forfeited':False})
    if room['playMode'] == 'bot':
        room['ranked'] = False
        for seat, mascot in enumerate(('dog','cat','rabbit','sprout'),1):
            room['players'].append({'studentId':-seat,'name':'BOT '+str(seat),'isBot':True,
                 'mascot':mascot,'xp':0,'seat':seat,'steps':0,'correct':0,'totalTimeMs':0,
                 'lastStepAt':now,'answered':False,'answerCorrect':None,'forfeited':False})
        IsolatedGroup(room, now)._start_round(room, now)
    return {'game':mode,'room':room,'members':{str(sid):member}}


def bot_snapshot(handler,db,session,body,now):
    import secrets
    from .arena import question_seconds
    from .question_bank import arena_questions
    scope=body.get('scope','weekly')
    if scope not in ('weekly','all'):raise api.APIError('Phạm vi luyện tập không hợp lệ.')
    api.text_field(body,'requestKey',80,8)
    member=participant(handler,db,session)
    native=api.native_test_games(handler)
    source=native.bot if native is not None else api.qa_arena_bot_source(handler,db)
    if getattr(handler.server,'qa_arena_enabled',False) is True and source is None:
        raise api.APIError('Nguồn câu bot QA riêng chưa được cấu hình an toàn.',503)
    try:bank=source.questions(member['grade'],0,scope) if source is not None else arena_questions(db,member['grade'],0,scope,api.academic()[1])
    except ArenaError as error:raise api.APIError(str(error),error.status) from error
    if len(bank)!=20:raise api.APIError('Chưa đủ câu BOT cho phiên luyện tập.',503)
    grace=max(question_seconds(member['grade'],q['difficulty']) for q in bank)*1000+60000
    hard=now+5000+sum(question_seconds(member['grade'],q['difficulty'])*1000+3000 for q in bank)+grace
    initial={'grade':member['grade'],'index':0,'hp':100,'opponentHp':100,'opponent':'BOT','botLevel':1,
             'readyAt':now+5000,'answer':None,'resolved':False,'correct':0,'feedback':'','review':[]}
    metadata=native.metadata('bot') if native is not None else source.metadata() if source is not None else None
    room={'id':secrets.token_hex(16),'code':secrets.token_hex(4).upper(),'grade':member['grade'],
          'scope':scope,'created':now/1000,'public':False,'status':'playing','playMode':'bot',
          'sourcePool':claims.pool(handler,db),'questions':bank,'expiresAt':min(now+grace,hard)/1000,
          'questionSource':metadata,'bot':{'initial':initial,'state':{},'checkpointRevision':0,
                                        'idleGraceMs':grace,'hardExpiresAt':hard}}
    return {'game':'duel','room':room,'members':{str(session['student_id']):member}}
