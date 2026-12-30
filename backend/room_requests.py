"""HTTP compatibility orchestration; no account transaction spans room RPC.

Native and Worker transports supply short account runners and private RPCs.
Clients cannot select the actor, generation, tenant or question snapshot.
"""
import hashlib
import hmac
import json
import re
import time
from urllib.parse import parse_qs, urlsplit
from . import platform_api as api, game_claims as claims, room_control
from .room_protocol import RoomError, packed
from .room_authority import authorize, read_session
from .room_blueprints import duel_snapshot, group_snapshot, bot_snapshot, participant
from .room_admission import reserve_new, reserve_join, reservation


def session_for(handler, db, method):
    session = read_session(handler, db)
    if not session:
        raise api.APIError('Em hãy đăng nhập để tiếp tục.', 401)
    if method == 'POST' and (not api.same_origin(handler) or not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''), session['csrf_token'])):
        raise api.APIError('Phiên đăng nhập cần được tải lại.', 403)
    from .system_settings import require_feature
    require_feature(db, 'arena_open')
    return session


class RoomRequests:
    def __init__(self, run, remote, directory, legacy, tenant, *, new_games=(), clock=None):
        self.run, self.remote, self.directory, self.legacy = run, remote, directory, legacy
        self.tenant, self.new_games = tenant, frozenset(new_games)
        self.clock = clock or (lambda:int(time.time()*1000))

    async def deliver(self, reserved):
        if reserved.get('envelope') is None:
            return None
        item = {'control_id':reserved['controlId'],'room_key':reserved['roomKey'],
                'kind':reserved['method'],'payload_json':packed(reserved['envelope'])}
        result = await self.remote(item['kind'], reserved['envelope'])
        self.run(True, lambda db:room_control.acknowledge(db, item, result))
        if result.get('rejected'):
            raise RoomError('Room command rejected', result['status'])
        return result

    async def reply(self, handler, route, actor, *, credentials=False, left_value=None, closing=False, terminal=False):
        value = left_value
        if value is None and terminal:
            def history(db):
                row=db.execute("SELECT receipt_json FROM game_room_receipts_v1 WHERE event_id=?",(self.tenant+':'+route['game']+':'+route['room_id']+':settlement:1',)).fetchone()
                if not row:return None
                receipt=json.loads(row[0]);sid=str(actor['studentId'])
                if receipt.get('historyReady') is not True or sid not in receipt.get('results',{}):return None
                if route['game']=='duel':
                    view=receipt.get('roomViews',{}).get(sid)
                    if view is None:return None
                    view['result']=receipt['results'][sid]
                else:view=receipt['results'][sid]
                view['settlementPending']=False
                return {'revision':None,'room':view}
            value=self.run(False,history)
        if value is None:
            value = await self.remote('read_room', {'tenant':self.tenant,'game':route['game'],
                                                   'roomId':route['room_id'],'actor':actor})
        def recheck(db):
            session = session_for(handler, db, 'GET')
            if session['student_id'] != actor['studentId']:
                raise api.APIError('Hồ sơ đã thay đổi.',409)
            live=authorize(handler,db,route['game'],route['room_id'],'GET',{'action':'leave' if closing else 'state'},session=session)
            if not live or live['actor']!=actor:raise api.APIError('Phiên phòng đã thay đổi.',409)
            return live['claim'], api.arena_discipline(db, session['student_id']) if route['game']=='duel' else None
        claim, discipline = self.run(False, recheck)
        metadata = {'runtime':'room-v1','roomId':route['room_id'],'revision':value['revision']}
        if credentials:
            own = (claim or {}).get('credentials')
            if not own:
                raise api.APIError('Phòng vừa kết thúc. Em hãy thử lại.',409)
            result = dict(own)
        elif route['game'] == 'duel':
            result = value['room']
        else:
            result = {'room':value['room']}
            if closing:result['room']['question']=None
        result.update(gameClaim=claim, roomRoute=metadata)
        if discipline is not None:result['arenaDiscipline']=discipline
        return result, 200

    async def candidates(self, handler, game, method):
        def scope(db):
            session = session_for(handler, db, method)
            return {'grade':api.grade_for_student(db, session['student_id'], session['birth_year']),
                    'pool':claims.pool(handler, db, game), 'own':dict(claims._row(db,session['student_id']) or {})}
        context = self.run(False, scope)
        # Fixed 16 independent shards, at most 25 entries each. No account or
        # question bank scan or N+1 room reads. A single service invocation
        # fans out inside Game, staying below the cross-Worker call budget.
        value = await self.directory('list_shards', {'tenant':self.tenant,'game':game,
                    'grade':context['grade'],'pool':context['pool']})
        found = [r for r in value['rooms'] if r['roomKey'].split(':')[2] != context['own'].get('room_id')]
        found.sort(key=lambda r:(r['createdAt'],r['roomKey']))
        return found[:25]

    async def create(self, handler, game, body):
        def prepare(db):
            session = session_for(handler, db, 'POST')
            builder = duel_snapshot if game == 'duel' else group_snapshot
            snapshot = builder(handler, db, session, body, self.clock())
            return reserve_new(handler, db, session, self.tenant, body, snapshot, self.clock())
        reserved = self.run(True, prepare)
        await self.deliver(reserved)
        route = {'game':game,'room_id':reserved['roomKey'].split(':')[2]}
        return await self.reply(handler, route, reserved['actor'], credentials=game=='duel')

    def admission_intent(self, handler, game, action, body):
        def read(db):
            session=session_for(handler,db,'POST')
            signature=claims.signature(game,'room-admission:'+action,body,claims.pool(handler,db,game))
            old=None
            if isinstance(body.get('requestKey'),str):
                old=db.execute('SELECT room_key,generation,signature,state FROM game_room_admissions_v1 WHERE student_id=? AND request_key=?',(session['student_id'],claims.key(body))).fetchone()
                if not old:
                    ledger=db.execute('SELECT game,room_id FROM game_claim_requests WHERE student_id=? AND request_key=?',(session['student_id'],body['requestKey'])).fetchone()
                    if ledger:
                        owned=db.execute("SELECT 1 FROM game_room_routes_v1 WHERE game=? AND room_id=? AND owner='room-v1'",(ledger['game'],ledger['room_id'])).fetchone()
                        if owned:raise api.APIError('Lượt chơi này đã kết thúc. Em hãy bắt đầu lượt mới.',409)
                        return signature,{'legacy':True}
            if not old:return signature,None
            current=claims._row(db,session['student_id'])
            if old['signature']!=signature or old['state']=='closed' or not current or current['claim_id']!=old['generation']:
                raise api.APIError('Lượt chơi này đã thay đổi hoặc đã kết thúc.',409)
            return signature,reservation(db,old['room_key'],session['student_id'])
        signature,old=self.run(False,read)
        return {**body,'_roomIntent':signature},old

    async def replay_admission(self, handler, reserved, game):
        await self.deliver(reserved)
        route={'game':game,'room_id':reserved['roomKey'].split(':')[2]}
        return await self.reply(handler,route,reserved['actor'],credentials=game=='duel')

    async def join(self, handler, route, body):
        # Authenticate before retrieving even a private server-side summary.
        self.run(False, lambda db:session_for(handler, db, 'POST'))
        current = await self.remote('summary_room', {'tenant':self.tenant,'game':route['game'],'roomId':route['room_id']})
        def prepare(db):
            session = session_for(handler, db, 'POST')
            return reserve_join(handler, db, session, self.tenant, body, current,
                                participant(handler, db, session), self.clock(), game=route['game'])
        reserved = self.run(True, prepare)
        await self.deliver(reserved)
        return await self.reply(handler, route, reserved['actor'], credentials=route['game']=='duel')

    async def mutate(self, handler, route, method, body, action):
        def check(db):
            return authorize(handler, db, route['game'], route['room_id'], method, {**body,'action':action})
        principal = self.run(False, check)
        if principal is None:
            return None
        if principal['terminal']:
            return await self.reply(handler,route,principal['actor'],terminal=True,closing=action=='leave')
        value = None
        core = {k:body[k] for k in ('index','round','answer','emote','composition') if k in body}
        core['action'] = action
        nonce = body.get('requestKey') or (self.clock() if action == 'emote' else core)
        command_id = hashlib.sha256(packed([principal['actor'],action,route['room_id'] if action in ('accept','leave') else nonce]).encode()).hexdigest()
        if action in ('accept','leave','start','wait') and not principal['terminal']:
            def prepare(db):
                live = check(db)
                return room_control.prepare_command(db, live, self.tenant, core, command_id, self.clock())
            item = self.run(True, prepare)
            if not item['acknowledged']:
                value = await self.deliver({'controlId':item['control_id'],'roomKey':item['room_key'],
                            'method':item['kind'],'envelope':json.loads(item['payload_json'])})
            elif item.get('response_json'):
                value = json.loads(item['response_json'])
        elif action != 'state':
            value = await self.remote('compat_command_room', {'tenant':self.tenant,'game':route['game'],
                    'roomId':route['room_id'],'actor':principal['actor'],'commandId':command_id,
                    'expectedRevision':None,'body':core,'refreshView':True})
            if value.get('rejected'):
                raise RoomError('Room command rejected', value['status'])
        # Waiting guests are removed by the original rules. Their successful
        # leave response is safe, but a subsequent room read must be denied.
        removed = (value and action == 'leave' and route['game'] != 'duel'
                   and value['room']['status'] == 'waiting'
                   and not any(p['studentId']==principal['actor']['studentId'] for p in value['room']['players']))
        refreshed = value and action not in ('state','accept','leave','start','wait')
        return await self.reply(handler, route, principal['actor'], left_value=value if removed or refreshed else None,closing=action=='leave')

    def route(self, handler, game, body, rid=None):
        def read(db):
            # A route hint grants no access. join/mutate perform live account
            # authorization before any Room RPC and recheck after that IO.
            if rid is not None:
                row = db.execute("SELECT game,room_id,room_key FROM game_room_routes_v1 WHERE game IN ('capture_flag','animal_race') AND room_id=? AND owner='room-v1'", (rid,)).fetchone()
            elif game == 'duel':
                code=str(body.get('code','')).upper()
                if isinstance(body.get('token'),str):
                    # Finished legacy rooms can have recycled short codes.
                    # The already registered token selects its original owner.
                    token=hashlib.sha256(body['token'].encode()).hexdigest()
                    row=db.execute("SELECT r.game,r.room_id,r.room_key FROM arena_members m JOIN game_room_routes_v1 r ON r.game='duel' AND r.room_id=m.room_id AND r.join_code=? AND r.owner='room-v1' WHERE m.token_hash=?",(code,token)).fetchone()
                else:
                    row = db.execute("SELECT game,room_id,room_key FROM game_room_routes_v1 WHERE game='duel' AND join_code=? AND owner='room-v1'", (code,)).fetchone()
            else:
                row = db.execute("SELECT game,room_id,room_key FROM game_room_routes_v1 WHERE game IN ('capture_flag','animal_race') AND join_code=? AND owner='room-v1'", (str(body.get('code','')).upper(),)).fetchone()
            return dict(row) if row else None
        return self.run(False, read)

    async def claim(self, handler, method, body):
        def read(db):
            session=session_for(handler,db,method)
            row=claims._row(db,session['student_id'])
            if not claims.room_owned(row):return None
            if method=='POST' and body.get('claimId')!=row['claim_id']:
                claims.conflict(handler,db,session,'Phiên phòng đã thay đổi.',row)
            action=body.get('action') if body.get('action') in ('leave','release') else 'leave' if method=='GET' else 'state'
            principal=authorize(handler,db,row['game'],row['room_id'],method,{**body,'action':action},session=session)
            return dict(row),principal
        prepared=self.run(False,read)
        if prepared is None:return None
        row,principal=prepared
        if row['game']=='boss':
            if method=='POST' and body.get('action')=='leave':
                command_id=hashlib.sha256(packed([principal['actor'],'leave']).encode()).hexdigest()
                item=self.run(True,lambda db:room_control.prepare_command(db,principal,self.tenant,{'action':'leave'},command_id,self.clock()))
                if not item['acknowledged']:
                    await self.deliver({'controlId':item['control_id'],'roomKey':item['room_key'],'method':item['kind'],'envelope':json.loads(item['payload_json'])})
                def left(db):
                    session=session_for(handler,db,'GET')
                    if session['student_id']!=row['student_id']:raise api.APIError('Hồ sơ đã thay đổi.',409)
                    return {'claim':claims.public(handler,db,claims._row(db,session['student_id'])),'left':True},200
                return self.run(False,left)
            if method=='POST'and body.get('action')!='touch':raise api.APIError('Thao tác Boss không hợp lệ.',409)
            # Presence is coalesced in the room, never in the account database.
            await self.remote('read_room',{'tenant':self.tenant,'game':'boss','roomId':row['room_id'],'actor':principal['actor']})
            def current(db):
                live=authorize(handler,db,'boss',row['room_id'],'GET',{'action':'state'})
                if live['actor']!=principal['actor']:raise api.APIError('Phiên Boss đã thay đổi.',409)
                return {'claim':live['claim']},200
            return self.run(False,current)
        if row['game']=='duel' and row['play_mode']=='bot':
            return await self.bot_claim(handler,method,body,row,principal)
        route={'game':row['game'],'room_id':row['room_id']}
        if method=='POST' and body.get('action')=='leave':
            result,status=await self.mutate(handler,route,method,body,'leave')
            return {'claim':result['gameClaim'],'left':True},status
        if method not in ('GET','POST') or method=='POST' and body.get('action')!='touch':
            raise api.APIError('Hãy rời phòng thực tế trước; không thể xóa riêng quyền giữ chỗ.',409)
        current=await self.remote('summary_room',{'tenant':self.tenant,'game':row['game'],'roomId':row['room_id']})
        def recheck(db):
            session=session_for(handler,db,'GET')
            if session['student_id']!=row['student_id']:raise api.APIError('Hồ sơ đã thay đổi.',409)
            actual=claims._row(db,session['student_id'])
            value=claims.public(handler,db,actual)
            if actual and actual['claim_id']==row['claim_id']:
                value.update(roomStatus=current['status'],playersCount=current['playerCount'],
                             roomReady=current['status']=='challenged' if row['game']=='duel' else current['status']=='waiting' and current.get('hostDecision',False))
            return {'claim':value},200
        return self.run(False,recheck)

    async def bot_claim(self,handler,method,body,row,principal,*,source_result=False):
        base={'tenant':self.tenant,'game':'duel','roomId':row['room_id'],'actor':principal['actor']}
        if method=='POST':
            action=body.get('action')
            if action not in ('touch','release','leave'):raise api.APIError('Thao tác phiên trò chơi không hợp lệ.')
            core={k:body[k] for k in ('action','state','expectedRevision','reason') if k in body}
            nonce=self.clock()//10000 if action=='touch' and body.get('state') is None else core
            command=hashlib.sha256(packed([principal['actor'],nonce]).encode()).hexdigest()
            value=await self.remote('compat_command_room',{**base,'commandId':command,'expectedRevision':None,'body':core})
            if value.get('rejected'):raise api.APIError('Bản lưu BOT đã thay đổi. Em hãy tải lại trận để đồng bộ.',value['status'])
        summary=parse_qs(urlsplit(handler.path).query).get('view')==['summary'] and method=='GET'
        accessible=(principal.get('claim') or {}).get('sourceAvailable',False)
        full=not summary and accessible
        value=await self.remote('read_room' if full else 'summary_room',base)
        current=value['room'] if full else value
        def recheck(db):
            session=session_for(handler,db,'GET')
            if session['student_id']!=row['student_id']:raise api.APIError('Hồ sơ đã thay đổi.',409)
            actual=claims._row(db,session['student_id'])
            claim=claims.public(handler,db,actual)
            if actual and actual['claim_id']==row['claim_id']:
                live=authorize(handler,db,'duel',row['room_id'],'GET',{'action':'leave' if not full else 'state'},session=session)
                if not live or live['actor']!=principal['actor']:raise api.APIError('Phiên phòng đã thay đổi.',409)
                claim.update(checkpointRevision=current['checkpointRevision'],expiresAt=current['expiresAt'] if full else int(current['expiresAt']*1000),roomStatus=current['status'])
                if full and claim['sourceAvailable']:claim['botBattle']=current['botBattle']
            return {'claim':claim},200
        result=self.run(False,recheck)
        return (result,current.get('questionSource')) if source_result else result

    async def start_bot(self,handler,body):
        body,old=self.admission_intent(handler,'duel','bot-start',body)
        if old and old.get('legacy'):return None
        if not old and 'duel_bot' not in self.new_games:return None
        if old:reserved=old
        else:
            def prepare(db):
                session=session_for(handler,db,'POST')
                snapshot=bot_snapshot(handler,db,session,body,self.clock())
                reserved=reserve_new(handler,db,session,self.tenant,body,snapshot,self.clock())
                from .learning_update import consume
                consume(db,session,'bot',body['requestKey'])
                return reserved
            reserved=self.run(True,prepare)
        await self.deliver(reserved)
        def prepare_read(db):
            session=session_for(handler,db,'POST')
            row=claims._row(db,session['student_id'])
            if not row or row['claim_id']!=reserved['actor']['generation']:raise api.APIError('Phiên luyện BOT vừa thay đổi.',409)
            principal=authorize(handler,db,'duel',row['room_id'],'GET',{'action':'state'},session=session)
            return dict(row),principal
        row,principal=self.run(False,prepare_read)
        (value,status),source=await self.bot_claim(handler,'GET',{},row,principal,source_result=True)
        claim=value['claim']
        if not claim or 'botBattle' not in claim:raise api.APIError('Phiên luyện BOT vừa kết thúc.',409)
        result={'status':'started','questions':claim['botBattle']['questions'],'botBattle':claim['botBattle'],'gameClaim':claim,
                'botRules':{'level':1,'ranked':False,'xpAward':0,'normalAccuracy':'existing-neutral-level'},
                'gradingMode':'client-demo','ranked':False,'xpAward':0}
        if source is not None:result['questionSource']=source
        return result,status

    async def dispatch(self, handler, method, path, body):
        if body is not None and not isinstance(body,dict):
            raise api.APIError('Dữ liệu yêu cầu không hợp lệ.')
        body = body or {}
        if path.startswith('/api/v1/boss/'):
            from .room_boss_accounts import dispatch
            try:return await dispatch(self,handler,method,path,body)
            except RoomError as error:raise api.APIError('Boss đang được kết nối lại. Em hãy thử lại.',error.status) from error
        if path=='/api/v1/bot/start' and method=='POST':
            try:return await self.start_bot(handler,body)
            except RoomError as error:raise api.APIError('Chưa thể kết nối phiên luyện BOT. Em hãy thử lại.',error.status) from error
        if path=='/api/v1/bot/adopt' and method=='POST':
            body={**body,'action':'touch'}
            path='/api/v1/game-claim'
        if path=='/api/v1/game-claim':
            try:return await self.claim(handler,method,body)
            except RoomError as error:raise api.APIError('Phòng đang được kết nối lại. Em hãy thử lại.',error.status) from error
        duel = path == '/api/v1/arena' and method == 'POST'
        group = path.startswith('/api/v1/group-games/')
        if not duel and not group:
            return None
        try:
            if duel:
                game, action = 'duel', body.get('action')
                create, join, listing = action in ('create','quick'), action=='join', action=='list'
            else:
                if method=='POST':
                    from .group_games import request_key
                    request_key(body)
                query = parse_qs(urlsplit(handler.path).query)
                game = body.get('mode',query.get('mode',['capture_flag'])[0])
                create = method=='POST' and path in ('/api/v1/group-games/rooms','/api/v1/group-games/quick')
                join = method=='POST' and path=='/api/v1/group-games/join'
                listing = method=='GET' and path=='/api/v1/group-games/rooms'
                action = 'quick' if path.endswith('/quick') else 'create'
                match = re.fullmatch(r'/api/v1/group-games/rooms/([a-f0-9]{32})(?:/(answer|leave|start|wait))?',path)
                if match:
                    rid, operation = match.groups()
                    if (method=='GET' and operation is None) or (method=='POST' and operation is not None):
                        route = self.route(handler, game, body, rid)
                        return await self.mutate(handler, route, method, body, operation or 'state') if route else None
                    return None
            if listing:
                if game not in self.new_games:
                    return None
                entries = await self.candidates(handler, game, method)
                old, status = self.legacy(handler, method, path, body)
                if duel:
                    # Existing client only needs join metadata from a room
                    # listing. Personal stats are returned by its own API.
                    extra = [{'code':r['code'],'grade':r['grade'],'scope':r.get('scope','weekly'),**r.get('display',{})} for r in entries]
                else:
                    extra = [{'id':r['roomKey'].split(':')[2],'code':r['code'],'mode':game,'status':'waiting','grade':r['grade'],'playerCount':r['humans']} for r in entries]
                old['rooms'] = (old.get('rooms',[]) + extra)[:25]
                return old, status
            if create:
                body,old=self.admission_intent(handler,game,action,body)
                if old and old.get('legacy'):return None
                if old:return await self.replay_admission(handler,old,game)
                if game not in self.new_games:
                    return None
                if action == 'quick':
                    if body.get('playMode','human') != 'human':
                        raise api.APIError('Tìm nhanh chỉ ghép người chơi thật.')
                    entries = await self.candidates(handler, game, method)
                    if game == 'duel':entries = [r for r in entries if r.get('scope','weekly') == body.get('scope','weekly')]
                    if entries:
                        chosen = entries[0]
                        route = {'game':game,'room_id':chosen['roomKey'].split(':')[2]}
                        return await self.join(handler,route,{**body,'code':chosen['code']})
                    body = {**body,'public':True}
                return await self.create(handler,game,body)
            if join:
                route = self.route(handler,game,body)
                if not route:return None
                body,old=self.admission_intent(handler,route['game'],'join',body)
                if old and old.get('legacy'):return None
                return await self.replay_admission(handler,old,route['game']) if old else await self.join(handler,route,body)
            if duel and action in ('state','answer','next','accept','leave','emote'):
                route = self.route(handler,game,body)
                return await self.mutate(handler,route,method,body,action) if route else None
            return None
        except RoomError as error:
            message = 'Phòng vừa thay đổi. Em hãy thử lại.' if error.status==409 else 'Chưa thể kết nối phòng. Em hãy thử lại.'
            raise api.APIError(message,error.status) from error
