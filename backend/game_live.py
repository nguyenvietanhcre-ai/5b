"""Local per-room change notifications. Gameplay and XP remain atomic in SQLite.

WebSocket carries invalidations only. Private snapshots and mutations use the
existing authenticated HTTP API. One observer per server serves all subscribers.
Protocol framing is provided by vendored wsproto 1.3.2 / h11 0.16.0.
"""
import base64
import hashlib
import hmac
import json
import logging
import select
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import platform_api as api, game_claims as claims, game_presence

_creation_lock=threading.Lock()


class RoomHub:
    def __init__(self,server):
        self.server=server
        self.condition=threading.Condition()
        self.subscribers=Counter()
        self.versions={}
        self.frozen=False
        self.stop=threading.Event()
        self.worker=threading.Thread(target=self.run,name='game-room-observer',daemon=True)
        self.worker.start()

    def subscribe(self,key):
        with self.condition:
            if sum(self.subscribers.values())>=getattr(self.server,'asgi_socket_limit',512):raise api.APIError('Phòng đang bận. Em hãy thử lại.',503)
            self.subscribers[key]+=1

    def unsubscribe(self,key):
        with self.condition:
            self.subscribers[key]-=1
            if self.subscribers[key]<=0:
                del self.subscribers[key]
                self.versions.pop(key,None)

    def version(self,key):
        with self.condition:return self.versions.get(key)

    def signature(self,db,key):
        game,rid=key
        if game=='boss':
            row=db.execute('SELECT status,hp,settled FROM boss_events WHERE id=?',(rid,)).fetchone()
            progress=db.execute('SELECT count(*),coalesce(sum(resolved),0),coalesce(sum(correct),0),coalesce(sum(issued),0) FROM boss_members WHERE event_id=?',(rid,)).fetchone()
            return json.dumps([tuple(row) if row else None,tuple(progress),int(time.time())//300 if not row else None])
        if game in ('capture_flag','animal_race'):
            row=db.execute('SELECT status,payload_json,updated_at FROM group_game_rooms WHERE id=?',(rid,)).fetchone()
            return hashlib.sha256(row['payload_json'].encode()).hexdigest() if row else 'gone'
        arena=self.server.arena
        with arena.lock:
            room=next((r for r in arena.rooms.values() if r['id']==rid),None)
            if room:
                # Existing Arena remains the owner of all timeout/discipline rules.
                arena._tick(room,time.time())
            if not room:return 'gone'
            state={k:v for k,v in room.items() if k not in ('questions','players')}
            state['players']={token:{k:v for k,v in player.items() if k!='seen'} for token,player in room['players'].items()}
            return hashlib.sha256(api.packed(state).encode()).hexdigest()

    def tick_group(self,key):
        game,rid=key
        isolated=getattr(self.server,'room_service',None)
        if isolated and isolated.tenant+':'+game+':'+rid in isolated.manager.routes:return
        if game not in ('capture_flag','animal_race'):return
        with api.connect(self.server.database_path) as db:
            row=db.execute('SELECT payload_json FROM group_game_rooms WHERE id=?',(rid,)).fetchone()
            if not row:return
            room=json.loads(row[0]);now=int(time.time()*1000)
            if room['status'] not in ('waiting','playing','intermission'):return
            boundaries=[room.get('deadline'),room.get('nextAt')]
            if room['status']=='waiting':boundaries=[room.get('fillAt',room['createdAt']+30000) if room.get('hostId') else room['createdAt']+300000]
            if room['status']=='playing':boundaries += [p.get('botAt') for p in room['players'] if p.get('isBot') and not p.get('answered')]
            if not any(isinstance(t,(int,float)) and t<=now for t in boundaries):return
        from types import SimpleNamespace
        service=claims._group_service(SimpleNamespace(server=self.server))
        with api.connect(getattr(self.server,'game_writes',self.server.database_path),True) as db:
            room=service._load(db,rid)
            service._tick(db,room,service.clock())
            claims.sync_group(db,room)

    def run(self):
        while not self.stop.wait(.25):
            try:
                from .deployment_state import website_cutover_frozen
                self.frozen=website_cutover_frozen()
                if self.frozen:continue
                with self.condition:keys=tuple(self.subscribers)
                for key in keys:
                    isolated=getattr(self.server,'room_service',None)
                    room_key=isolated.tenant+':'+key[0]+':'+key[1] if isolated else None
                    if isolated and room_key in isolated.manager.routes:
                        signature=isolated.manager.versions.get(room_key)
                        with self.condition:
                            if key in self.subscribers and self.versions.get(key)!=signature:
                                self.versions[key]=signature
                                self.condition.notify_all()
                        continue
                    self.tick_group(key)
                    with api.connect(getattr(self.server,'game_reads',self.server.database_path)) as db:signature=self.signature(db,key)
                    with self.condition:
                        if key in self.subscribers and self.versions.get(key)!=signature:
                            self.versions[key]=signature
                            self.condition.notify_all()
            except Exception:
                logging.exception('Game room observer will retry')


def hub_for(server):
    with _creation_lock:
        if not hasattr(server,'game_live_hub'):server.game_live_hub=RoomHub(server)
        return server.game_live_hub


def _capability(handler,game,rid,details=False):
    with api.connect(getattr(handler.server,'game_reads',handler.server.database_path)) as db:
        session=api.read_session(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập.',401)
        if not api.same_origin(handler) or not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên kết nối đã thay đổi.',403)
        from .system_settings import require_feature
        require_feature(db,'arena_open')
        isolated=getattr(handler.server,'room_service',None)
        if isolated:
            from .room_authority import authorize
            principal=authorize(handler,db,game,rid,'POST',{},session=session)
            if principal is not None:
                # Keep transport validation in Main, then close its snapshot
                # before opening the independent room database.
                actor=principal['actor']
                grade=(actor['grade'] if 'grade'in actor else api.grade_for_student(db,session['student_id'],session['birth_year'])) if details else None
                isolated_key=(isolated,actor,grade)
            else:isolated_key=None
        else:isolated_key=None
        if isolated_key is None:
            return _legacy_capability(db,handler,session,game,rid,details)
    isolated,actor,grade=isolated_key
    try:
        isolated.manager.call('read_room',{'tenant':isolated.tenant,'game':game,'roomId':rid,'actor':actor})
    except ValueError as error:
        raise api.APIError(str(error),getattr(error,'status',403)) from error
    return (session['student_id'],grade) if details else session['student_id']


def _legacy_capability(db,handler,session,game,rid,details):
    claim=claims._row(db,session['student_id'])
    if game!='boss' and (not claim or claim['game']!=game or claim['room_id']!=rid or game=='duel' and claim['play_mode']!='human'):
        raise api.APIError('Phòng không thuộc phiên chơi của em.',403)
    if details:
        member=db.execute('SELECT grade FROM boss_members WHERE event_id=? AND student_id=?',(rid,session['student_id'])).fetchone() if game=='boss' else None
        grade=member['grade'] if member else api.grade_for_student(db,session['student_id'],session['birth_year'])
        return session['student_id'],grade
    return session['student_id']

def subscription(handler,details=False):
    """Upgrade only same-origin, CSRF/profile-bound student subscriptions."""
    from .deployment_state import website_cutover_frozen
    if website_cutover_frozen():raise api.APIError('Đang cập nhật. Em hãy thử lại.',503)
    query=parse_qs(urlsplit(handler.path).query)
    game=query.get('game',[''])[0];rid=query.get('room',[''])[0]
    import re
    from .game_transport import boss_event_pattern
    import os
    pattern=boss_event_pattern(hourly=os.environ.get('MAM_TOAN_BOSS_TEST_HOURLY')=='1') if game=='boss' else r'[a-f0-9]{32}'
    if game not in ('boss','capture_flag','animal_race','duel') or not re.fullmatch(pattern,rid):raise api.APIError('Phòng không hợp lệ.')
    protocols=[p.strip() for p in handler.headers.get('Sec-WebSocket-Protocol','').split(',')]
    if '5bmath-live' not in protocols:raise api.APIError('Kết nối chưa hợp lệ.',400)
    for prefix,header in [('csrf.','X-CSRF-Token'),('ctx.','X-Family-Context')]:
        value=next((p[len(prefix):] for p in protocols if p.startswith(prefix)),None)
        if value is not None:
            try:decoded=base64.urlsafe_b64decode(value+'='*(-len(value)%4)).decode('utf-8')
            except (ValueError,UnicodeError):raise api.APIError('Kết nối chưa hợp lệ.',400)
            if len(decoded)>512 or '\r' in decoded or '\n' in decoded:raise api.APIError('Kết nối chưa hợp lệ.',400)
            if handler.headers.get(header):del handler.headers[header]
            handler.headers[header]=decoded
    sid=_capability(handler,game,rid,details)
    return game,rid,sid


def serve(handler):
    game,rid,sid=subscription(handler)
    vendor=str(Path(__file__).parent/'_vendor')
    if vendor not in sys.path:sys.path.insert(0,vendor)
    from wsproto import ConnectionType,WSConnection
    from wsproto.events import Request,AcceptConnection,TextMessage,BytesMessage,Ping,Pong,CloseConnection
    from wsproto.utilities import RemoteProtocolError,LocalProtocolError
    ws=WSConnection(ConnectionType.SERVER)
    raw=(handler.requestline+'\r\n'+''.join(k+': '+v+'\r\n' for k,v in handler.headers.items())+'\r\n').encode('latin1')
    try:
        ws.receive_data(raw)
        if not any(isinstance(e,Request) for e in ws.events()):raise api.APIError('Cần kết nối WebSocket.',400)
    except RemoteProtocolError:raise api.APIError('Kết nối WebSocket chưa hợp lệ.',400)
    hub=hub_for(handler.server);key=(game,rid);hub.subscribe(key)
    handler.close_connection=True
    sock=handler.connection;sock.settimeout(5)
    try:
        sock.sendall(ws.send(AcceptConnection(subprotocol='5bmath-live')))
        sent=object();check=heartbeat=time.monotonic();presence=check-5;messages=0;window=check
        while not hub.stop.is_set():
            if hub.frozen:
                sock.sendall(ws.send(CloseConnection(code=1012,reason='Updating')));break
            now=time.monotonic()
            if now-check>=10:
                if _capability(handler,game,rid)!=sid:break
                check=now
            if game=='boss' and now-presence>=5:
                game_presence.touch(handler.server.database_path,rid,sid);presence=now
            version=hub.version(key)
            if version!=sent:
                message='{"type":"changed"}'
                if game=='boss':
                    from .boss_common import read,packet
                    shared=read(handler.server,rid)
                    if shared:
                        _,grade=_capability(handler,game,rid,True)
                        message=packet(shared,sid,grade)
                sock.sendall(ws.send(TextMessage(data=message)));sent=version
            if now-heartbeat>=15:
                sock.sendall(ws.send(Ping(payload=b'5b')));heartbeat=now
            readable,_,_=select.select([sock],[],[],.25)
            if not readable:
                with hub.condition:
                    if hub.versions.get(key)==sent:hub.condition.wait(timeout=.75)
                continue
            data=sock.recv(4096)
            if not data:break
            ws.receive_data(data)
            if now-window>=10:window=now;messages=0
            messages+=1
            if messages>30:
                sock.sendall(ws.send(CloseConnection(code=1008,reason='Rate limit')));break
            for event in ws.events():
                if isinstance(event,CloseConnection):sock.sendall(ws.send(event.response()));return
                if isinstance(event,Ping):sock.sendall(ws.send(event.response()))
                elif isinstance(event,TextMessage)and event.data in('ping','verify'):
                    sock.sendall(ws.send(TextMessage(data='verified'if event.data=='verify'else'pong')))
                elif isinstance(event,(TextMessage,BytesMessage)):
                    sock.sendall(ws.send(CloseConnection(code=1008,reason='Read only channel')));return
            with hub.condition:
                if hub.versions.get(key)==sent:hub.condition.wait(timeout=.75)
    except (OSError,api.APIError,RemoteProtocolError,LocalProtocolError):
        pass
    finally:hub.unsubscribe(key)
