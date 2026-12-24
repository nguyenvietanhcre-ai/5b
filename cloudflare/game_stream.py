"""Room invalidations on the existing DO; gameplay stays in its SQL transaction."""
import base64,hmac,json,re,time
from email.message import Message
from types import SimpleNamespace
from urllib.parse import parse_qs,urlsplit
from backend import platform_api as api,game_claims as claims

class GameStreams:
    def __init__(self,owner):self.owner=owner;self.ctx=owner.ctx
    def sockets(self):
        try:return[ws for ws in self.ctx.getWebSockets()if int(ws.readyState)==1]
        except AttributeError:return []
    def attachment(self,ws):
        try:return json.loads(str(ws.deserializeAttachment()))
        except (ValueError,TypeError):return None
    def handler(self,headers,path):
        message=Message()
        for key,value in headers.items():message[key]=value
        server=SimpleNamespace(database_path=self.owner.database,review_upgrades=False,arena=self.owner.arena,
            native_python_backend=True,school_exam_backend=True,clean_library=True,real_accounts=True,
            group_games=self.owner.sgk_games,local_test_games=self.owner.demo_games,server_port=urlsplit(headers.get('Origin','')).port or(443 if headers.get('Origin','').startswith('https:')else 80))
        return SimpleNamespace(server=server,headers=message,path=path,api_headers={},command='GET',client_address=('stream',0))
    def authorize(self,data):
        h=self.handler(data['headers'],'/api/v1/games/live');game,rid=data['game'],data['room']
        def read():
            with api.connect(self.owner.database)as db:
                session=api.read_session(h,db)
                if not session:raise api.APIError('Phiên đã hết hạn.',401)
                if not api.same_origin(h)or not hmac.compare_digest(h.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên đã đổi.',403)
                from backend.system_settings import require_feature
                require_feature(db,'arena_open')
                claim=claims._row(db,session['student_id'])
                if not claim or claim['game']!=game or claim['room_id']!=rid or game=='duel'and claim['play_mode']!='human':raise api.APIError('Phòng không thuộc phiên.',403)
                if game=='boss'and not db.execute('SELECT 1 FROM boss_members WHERE event_id=? AND student_id=?',(rid,session['student_id'])).fetchone():raise api.APIError('Chưa tham gia phòng.',403)
                return session['student_id']
        sid=self.owner.database.run(read)
        if data.get('sid')is not None and data['sid']!=sid:raise api.APIError('Hồ sơ đã đổi.',403)
        return sid
    def due(self,data):
        game,rid=data['game'],data['room'];values=[]
        if game=='duel':
            room=next((r for r in self.owner.arena.rooms.values()if r['id']==rid),None)
            if room:
                if room['status']=='preparing':values=[room.get('readyAt')]
                elif room['status']=='playing':values=[room.get('nextAt')if room.get('resolved')else room.get('defenseUntil')or room.get('deadline')]
            return min((int(v*1000)for v in values if isinstance(v,(int,float))),default=None)
        def read():
            with api.connect(self.owner.database)as db:
                if game=='boss':
                    row=db.execute("SELECT closes_at FROM boss_events WHERE id=?AND status='open'",(rid,)).fetchone()
                    return int(row[0]*1000)if row else None
                row=db.execute('SELECT payload_json FROM group_game_rooms WHERE id=?',(rid,)).fetchone()
                if not row:return None
                room=json.loads(row[0]);status=room.get('status');values=[]
                if status=='waiting':
                    if room.get('hostId')and(room.get('hostDecision')or len(room.get('players',[]))>=5):return None
                    values=[room.get('fillAt',room['createdAt']+30000)if room.get('hostId')else room['createdAt']+300000]
                elif status=='playing':values=[room.get('deadline'),*[p.get('botAt')for p in room.get('players',[])if p.get('isBot')and not p.get('answered')]]
                elif status=='intermission':values=[room.get('nextAt')]
                return min((int(v)for v in values if isinstance(v,(int,float))),default=None)
        return self.owner.database.run(read)
    async def arm(self):
        dues=[a.get('due')for ws in self.sockets()if(a:=self.attachment(ws))and a.get('due')is not None]
        if not dues:return
        wanted=max(int(time.time()*1000)+5,min(dues));current=await self.ctx.storage.getAlarm()
        if current is None or int(current)>wanted:await self.ctx.storage.setAlarm(wanted)
    async def upgrade(self,request):
        if str(request.method)!='GET'or request.headers.get('Upgrade','').lower()!='websocket':return self.response('WebSocket required',426)
        if len(self.sockets())>=512:raise api.APIError('Phòng đang bận.',503)
        query=parse_qs(urlsplit(request.url).query);game=query.get('game',[''])[0];rid=query.get('room',[''])[0]
        from backend.game_transport import boss_event_pattern
        if game not in('duel','capture_flag','animal_race','boss')or not re.fullmatch(boss_event_pattern(hourly=True)if game=='boss'else r'[a-f0-9]{32}',rid):raise api.APIError('Phòng không hợp lệ.',400)
        protocols=[p.strip()for p in request.headers.get('Sec-WebSocket-Protocol','').split(',')]
        if '5bmath-live'not in protocols:raise api.APIError('Protocol required.',400)
        headers={k:request.headers.get(k,'')for k in('Cookie','Origin','Host')}
        headers['Host']=urlsplit(request.url).netloc
        for prefix,name in [('csrf.','X-CSRF-Token'),('ctx.','X-Family-Context')]:
            items=[p[len(prefix):]for p in protocols if p.startswith(prefix)]
            if len(items)!=1:raise api.APIError('Protocol binding required.',403)
            try:value=base64.urlsafe_b64decode(items[0]+'='*(-len(items[0])%4)).decode()
            except (ValueError,UnicodeError):raise api.APIError('Invalid binding.',403)
            if len(value)>512 or '\r'in value or '\n'in value:raise api.APIError('Invalid binding.',403)
            headers[name]=value
        # Keep only authentication cookies in the server-private attachment.
        headers['Cookie']='; '.join(v.strip()for v in headers['Cookie'].split(';')if v.strip().split('=',1)[0]in('5bmath_session','5bmath_family'))
        data={'game':game,'room':rid,'headers':headers};data['sid']=self.authorize(data);data['due']=self.due(data)
        from js import WebSocketPair,WebSocketRequestResponsePair
        from workers import Response
        client,server=WebSocketPair.new().object_values();self.ctx.acceptWebSocket(server)
        server.serializeAttachment(json.dumps(data));self.ctx.setWebSocketAutoResponse(WebSocketRequestResponsePair.new('ping','pong'))
        server.send('{"type":"changed"}');await self.arm()
        return Response(None,status=101,web_socket=client,headers={'Sec-WebSocket-Protocol':'5bmath-live'})
    def response(self,message,status):
        from workers import Response
        return Response(message,status=status)
    async def message(self,ws,message):
        data=self.attachment(ws)
        if not data:return ws.close(1008,'Missing subscription')
        if str(message)not in('verify','ping'):return ws.close(1008,'Read only channel')
        try:self.authorize(data)
        except api.APIError:return ws.close(1008,'Access changed')
        ws.send('verified'if str(message)=='verify'else'pong');await self.arm()
    async def publish(self,keys=None,*,reauthorize=False):
        for ws in self.sockets():
            data=self.attachment(ws)
            if not data or keys is not None and(data['game'],data['room'])not in keys:continue
            try:
                self.authorize(data);data['due']=self.due(data);ws.serializeAttachment(json.dumps(data));ws.send('{"type":"changed"}')
            except api.APIError:
                ws.send('{"type":"changed"}');ws.close(1008,'Access changed')
            except Exception:ws.close(1011,'Reconnect required')
        await self.arm()
    async def after(self,method,path,body,payload):
        if method!='POST'or not self.sockets():return
        if path.startswith(('/api/family/','/api/staff/')):
            await self.publish(set(),reauthorize=True)
            # Revocations are checked even when no game payload was returned.
            for ws in self.sockets():
                data=self.attachment(ws)
                if data:
                    try:self.authorize(data)
                    except api.APIError:ws.close(1008,'Access changed')
            return
        if not path.startswith(('/api/v1/arena','/api/v1/group-games','/api/v1/boss','/api/v1/game-claim')):return
        keys=set()
        if isinstance(payload,dict):
            for name in('room','claim','gameClaim'):
                item=payload.get(name)
                if isinstance(item,dict)and(item.get('roomId')or item.get('id'))and(item.get('game')or item.get('mode')):keys.add((item.get('game')or item.get('mode'),str(item.get('roomId')or item['id'])))
        if path=='/api/v1/arena':
            code=(body or{}).get('code')
            keys.update(('duel',r['id'])for r in self.owner.arena.rooms.values()if code and r.get('code')==str(code).upper())
        await self.publish(keys or None)
    async def tick(self):
        now=int(time.time()*1000);keys={(a['game'],a['room'])for ws in self.sockets()if(a:=self.attachment(ws))and a.get('due')is not None and a['due']<=now}
        for game,rid in keys:
            def advance():
                if game=='duel':
                    room=next((r for r in self.owner.arena.rooms.values()if r['id']==rid),None)
                    if room:self.owner.arena._tick(room,time.time())
                elif game=='boss':
                    from backend.boss_events import _settle_due
                    with api.connect(self.owner.database,True)as db:
                        db.defer_learning_flush=True;_settle_due(db,int(time.time()))
                else:
                    h=self.handler({},'');service=claims._group_service(h)
                    with api.connect(self.owner.database,True)as db:
                        room=service._load(db,rid);service._tick(db,room,service.clock());claims.sync_group(db,room)
            self.owner.database.run(advance)
        if keys:await self.publish(keys)
        else:await self.arm()
