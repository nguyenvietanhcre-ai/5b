"""Independent Game namespace. Public HTTP dispatch is installed by the bridge.

Room lifecycle RPCs are accessible through Worker/namespace bindings only.
Neither the public fetch handler nor an operator SQL endpoint exposes them.
"""
import json
import time
import base64
from functools import wraps
from urllib.parse import urlsplit, parse_qs
from workers import DurableObject, WorkerEntrypoint, Response
from backend.room_protocol import RoomError, identity, bounded, packed, fingerprint, TERMINAL
from backend.room_store import RoomStore, QuestionCache
from backend.room_engine import RoomEngine
from backend.room_directory import RoomDirectoryStore, waiting_key, invite_key
from backend.sql_metrics import scope as metric_scope
from sql_meter import CloudCollector, wrap
from room_sql import RoomSQL

QUESTION_CACHE = QuestionCache(maximum=16*1024*1024)


def decode(raw):
    if not isinstance(raw, str) or len(raw.encode()) > 2 * 1024 * 1024:
        raise RoomError('Invalid room RPC')
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise RoomError('Invalid room RPC')
    return result


def room_rpc(operation):
    """Domain status survives Python/JS RPC without claiming a rollback."""
    @wraps(operation)
    async def invoke(self,*args):
        try:return await operation(self,*args)
        except RoomError as error:
            return packed({'roomError':True,'error':str(error),'status':error.status})
    return invoke


def room_http(operation):
    @wraps(operation)
    async def invoke(self,*args):
        try:return await operation(self,*args)
        except RoomError as error:
            return Response.json({'error':'Phòng không còn khả dụng.'},status=error.status,headers={'Cache-Control':'no-store'})
    return invoke


def checked(raw):
    value=decode(str(raw))
    if value.get('roomError') is True:raise RoomError('Room request rejected',int(value.get('status',503)))
    return value


class GameRoom(DurableObject):
    def __init__(self, ctx, env):
        super().__init__(ctx, env)
        self.metrics = CloudCollector()
        self.metrics.configure(enabled=True, live_cursor=True)
        self.db = RoomSQL(wrap(ctx.storage, self.metrics))
        self.store = RoomStore(self.db, self.db.transaction, question_cache=QUESTION_CACHE)
        self.engine = RoomEngine()
        self.installed = False

    def ready(self):
        self.metrics.prepare_reader()
        if not self.installed:
            self.store.install()
            self.installed = True

    def key(self, value):
        expected = identity(value.get('tenant'), value.get('game'), value.get('roomId'))
        if value['tenant'] != self.env.TENANT_KEY:
            raise RoomError('Tenant route mismatch', 403)
        if str(self.ctx.id) != str(self.env.GAME_ROOMS.idFromName(expected)):
            raise RoomError('Object route mismatch', 403)
        if value['game']=='boss':
            from backend.room_boss import BossRoomStore
            if not isinstance(self.store,BossRoomStore):
                self.store=BossRoomStore(self.db,self.db.transaction,question_cache=QUESTION_CACHE)
                if self.installed:self.store.install()
        return expected

    @room_rpc
    async def pin_boss_deck(self,raw):
        value=decode(raw);key=self.key(value);self.ready()
        if value['game']!='boss':raise RoomError('Boss pin route required',403)
        with metric_scope(self.metrics,'rpc.rooms'):
            result=self.store.pin(key,value['grade'],value['start'],value['questions'])
        await self.after(key)
        return packed(result)

    @room_rpc
    async def initialize_room(self, raw):
        self.ready()
        value = decode(raw)
        self.key(value)
        with metric_scope(self.metrics, 'rpc.rooms'):
            result = self.store.initialize(value['tenant'], value['game'], value['roomId'], value['snapshot'], value['admissions'])
        await self.after(self.key(value))
        return packed(result)

    @room_rpc
    async def admit_room(self, raw):
        self.ready()
        value = decode(raw)
        with metric_scope(self.metrics, 'rpc.rooms'):
            try:
                result = self.store.admit(self.key(value), value['actor'], value['participant'], self.engine.admit, int(time.time() * 1000))
            except RoomError as error:
                if error.status not in (400,403,404,409,410,422):raise
                return packed({'rejected': True, 'committed': False, 'requestHash': fingerprint(value), 'status': error.status})
        await self.after(self.key(value))
        return packed(result)

    @room_rpc
    async def read_room(self, raw):
        self.ready()
        value = decode(raw)
        with metric_scope(self.metrics, 'rpc.rooms'):
            result = self.store.read(self.key(value), value['actor'], self.engine.view, int(time.time() * 1000), presence=self.engine.touch, settled_view=self.engine.decorate)
        return packed(result)

    @room_rpc
    async def summary_room(self, raw):
        self.ready()
        value = decode(raw)
        from backend.room_listing import summary
        with metric_scope(self.metrics, 'rpc.rooms'):
            _, state = self.store._load(self.key(value))
            return packed(summary(state))

    @room_rpc
    async def command_room(self, raw):
        self.ready()
        value = decode(raw)
        with metric_scope(self.metrics, 'rpc.rooms'):
            result = self.store.command(self.key(value), value['actor'], value['commandId'], value['expectedRevision'], value['body'], self.engine.command, int(time.time() * 1000))
        await self.after(self.key(value))
        return packed(result)

    @room_rpc
    async def compat_command_room(self, raw):
        self.ready()
        value = decode(raw)
        with metric_scope(self.metrics, 'rpc.rooms'):
            try:
                result = self.store.command(self.key(value), value['actor'], value['commandId'], value.get('expectedRevision'), value['body'], self.engine.command, int(time.time() * 1000), legacy=True)
            except RoomError as error:
                if error.status not in (400,403,404,409,410,422):raise
                return packed({'rejected': True, 'committed': False, 'requestHash': fingerprint(value), 'status': error.status})
        await self.after(self.key(value))
        if value.get('refreshView') is True:
            # Return the current, settled view after downstream ACKs. Main
            # still rechecks the live principal before returning it to HTTP.
            with metric_scope(self.metrics, 'rpc.rooms'):
                result = self.store.read(self.key(value), value['actor'], self.engine.view, int(time.time() * 1000), presence=self.engine.touch, settled_view=self.engine.decorate)
        return packed(result)

    @room_rpc
    async def revoke_room(self, raw):
        self.ready()
        value = decode(raw)
        result = self.store.revoke(self.key(value), value['actor'])
        return packed(result)

    async def after(self, key):
        now = int(time.time() * 1000)
        due = self.store.delivery_due(key)
        remote_io = False
        if due is not None and due <= now:
            for event in self.store.pending(key):
                try:
                    # The account Worker exposes a binding-only RPC method.
                    remote_io = True
                    receipt = decode(str(await self.env.AUTHORITY.room_settle(packed(event))))
                    if not receipt.get('accepted') or receipt.get('eventId') != event['eventId']:
                        raise RoomError('Invalid account receipt', 503)
                    self.store.acknowledge(key, event['eventId'], event['signature'], receipt, now=now)
                except Exception:
                    self.store.postpone(key, event['eventId'], now)
        _, state = self.store._load(key)
        entry, directory_due = self.store.directory_work(key, now)
        if entry is not None:
            remote_io = True  # Delivery/retry can mutate due state even before IO.
            try:
                public = state['room'].get('public', state['game'] != 'duel') is True and state['room'].get('playMode', 'human') == 'human'
                for target in ('invite', 'waiting'):
                    item = dict(entry)
                    if target == 'waiting' and not public and item['status'] == 'waiting':
                        item['status'] = 'cancelled'
                    shard = (invite_key(self.env.TENANT_KEY, item['game'], item['code']) if target == 'invite'
                             else waiting_key(self.env.TENANT_KEY, item['game'], item['grade'], item['pool'], int(key.split(':')[2][0], 16)))
                    remote_io = True
                    result = decode(str(await self.env.ROOM_DIRECTORY.getByName(shard).publish_room(packed({'tenant':str(self.env.TENANT_KEY),'index':target,'entry':item}))))
                    if not result.get('accepted') and result.get('reason') != 'stale-or-rebound':
                        raise RoomError('Directory delivery failed', 503)
                self.store.directory_ack(entry)
            except Exception:
                self.store.directory_retry(now)
        # Another command can run while directory/ledger RPCs are pending.
        # Always schedule from the latest committed room, not an old snapshot.
        if remote_io:
            _, state = self.store._load(key)
            _, directory_due = self.store.directory_work(key, now)
            due = self.store.delivery_due(key)
        # With no intervening await, the synchronous reads above still describe
        # the latest committed state. Active rooms cannot enter retention.
        retention = self.store.retain(key,now) if state['room']['status'] in TERMINAL else None
        boundaries = [self.engine.due(state), due, directory_due, retention]
        boundaries = [v for v in boundaries if v is not None]
        if boundaries:
            await self.ctx.storage.setAlarm(max(now + 5, min(boundaries)))
        else:
            await self.ctx.storage.deleteAlarm()
        await self.publish()

    def sockets(self):
        return [ws for ws in self.ctx.getWebSockets() if int(ws.readyState) == 1]

    async def authorize_socket(self, attachment):
        value = decode(str(await self.env.AUTHORITY.room_authorize(packed(attachment['authorization']))))
        if not value.get('actor') or value['actor'] != attachment['actor']:
            raise RoomError('Room access changed', 403)
        return value

    @room_http
    async def fetch(self, request):
        if str(request.method) != 'GET' or request.headers.get('Upgrade', '').lower() != 'websocket':
            return Response('WebSocket required', status=426)
        query = parse_qs(urlsplit(request.url).query)
        value = {'tenant': str(self.env.TENANT_KEY), 'game': query.get('game', [''])[0], 'roomId': query.get('room', [''])[0]}
        self.key(value)
        if len(self.sockets()) >= (512 if value['game']=='boss' else 32):
            return Response('Room connection limit', status=503)
        protocol_header = request.headers.get('Sec-WebSocket-Protocol', '')
        if len(protocol_header) > 2048:
            return Response('Invalid room binding', status=403)
        protocols = [p.strip() for p in protocol_header.split(',')]
        if '5bmath-live' not in protocols:
            return Response('Protocol required', status=400)
        headers = {k: request.headers.get(k, '') for k in ('Cookie', 'Origin')}
        headers['Host'] = urlsplit(request.url).netloc
        for prefix, name in (('csrf.', 'X-CSRF-Token'), ('ctx.', 'X-Family-Context')):
            items = [p[len(prefix):] for p in protocols if p.startswith(prefix)]
            if len(items) != 1:
                return Response('Room binding required', status=403)
            try:
                decoded = base64.urlsafe_b64decode(items[0] + '=' * (-len(items[0]) % 4)).decode()
            except (ValueError, UnicodeError):
                return Response('Invalid room binding', status=403)
            if len(decoded) > 512 or '\r' in decoded or '\n' in decoded:
                return Response('Invalid room binding', status=403)
            headers[name] = decoded
        # Session cookies stay only in server-private attachments, as in the
        # previous transport. They never enter URLs, metrics, events or logs.
        headers['Cookie'] = '; '.join(part.strip() for part in headers['Cookie'].split(';') if part.strip().split('=', 1)[0] in ('5bmath_session', '5bmath_family'))
        authorization = {**value, 'headers': headers, 'method': 'POST', 'body': {}, 'url': str(request.url)}
        principal = decode(str(await self.env.AUTHORITY.room_authorize(packed(authorization))))
        actor = principal.get('actor')
        if not actor:
            return Response('Room admission required', status=403)
        # An unauthenticated arbitrary room_id must not create SQLite tables.
        self.ready()
        # Namespace-level membership/generation is checked independently of the
        # Main decision before accepting a persistent connection.
        self.store.read(self.key(value), actor, self.engine.view, int(time.time() * 1000), presence=self.engine.touch, settled_view=self.engine.decorate)
        from js import WebSocketPair, WebSocketRequestResponsePair
        client, server = WebSocketPair.new().object_values()
        self.ctx.acceptWebSocket(server)
        server.serializeAttachment(packed({'authorization': authorization, 'actor': actor, 'window': int(time.time()), 'messages': 0}))
        self.ctx.setWebSocketAutoResponse(WebSocketRequestResponsePair.new('ping', 'pong'))
        server.send('{"type":"changed"}')
        return Response(None, status=101, web_socket=client, headers={'Sec-WebSocket-Protocol': '5bmath-live'})

    async def publish(self):
        sockets=self.sockets()
        if not sockets:return
        row=self.db.execute('SELECT identity FROM room_state_v1 WHERE singleton=1').fetchone()
        if not row:return
        _,state=self.store._load(row[0])
        shared=self.store.common(row[0],int(time.time()*1000)) if state['game']=='boss' else None
        for ws in sockets:
            try:
                attachment = decode(str(ws.deserializeAttachment()))
                # Only an invalidation or the already public Boss standings.
                # Questions, answers, credentials and rewards never enter WS.
                # Protected HTTP and verify still check Main live authority.
                request=attachment['authorization']
                self.key(request)
                self.store._authorize(attachment['actor'])
                if state['game']!='boss' and str(attachment['actor']['studentId']) not in state['members']:
                    raise RoomError('Room membership changed',403)
                if shared:
                    from backend.boss_packets import packet
                    ws.send(packet(shared,attachment['actor']['studentId'],attachment['actor']['grade']))
                else:ws.send('{"type":"changed"}')
            except Exception:
                ws.close(1008, 'Room access changed')

    async def webSocketMessage(self, ws, message):
        if str(message) not in ('verify', 'ping'):
            return ws.close(1008, 'Read only channel')
        try:
            attachment = decode(str(ws.deserializeAttachment()))
            now = int(time.time())
            if now - attachment['window'] >= 10:
                attachment.update(window=now, messages=0)
            attachment['messages'] += 1
            if attachment['messages'] > 30:
                return ws.close(1008, 'Rate limit')
            await self.authorize_socket(attachment)
            if str(message) == 'verify':
                self.ready()
                request = attachment['authorization']
                self.store.read(self.key(request), attachment['actor'], self.engine.view,
                                int(time.time() * 1000), presence=self.engine.touch, settled_view=self.engine.decorate)
            ws.serializeAttachment(packed(attachment))
            ws.send('verified' if str(message) == 'verify' else 'pong')
        except Exception:
            ws.close(1008, 'Room access changed')

    async def webSocketClose(self, ws, code, reason, was_clean):
        ws.close(code if code in (1000, 1001) else 1000, 'Closed')

    async def webSocketError(self, ws, error):
        ws.close(1011, 'Reconnect required')

    async def alarm(self):
        self.ready()
        row = self.db.execute('SELECT identity FROM room_state_v1 WHERE singleton=1').fetchone()
        if not row:
            return
        key = row[0]
        tenant,game,rid=key.split(':')
        self.key({'tenant':tenant,'game':game,'roomId':rid})
        with metric_scope(self.metrics, 'rpc.rooms'):
            self.store.advance(key, self.engine.advance, int(time.time() * 1000))
        await self.after(key)


class RoomDirectory(DurableObject):
    def __init__(self, ctx, env):
        super().__init__(ctx, env)
        self.metrics = CloudCollector()
        self.metrics.configure(enabled=True, live_cursor=True)
        self.db = RoomSQL(wrap(ctx.storage, self.metrics))
        self.directory = RoomDirectoryStore(self.db, self.db.transaction)
        self.installed = False

    def ready(self, tenant):
        if tenant != self.env.TENANT_KEY:
            raise RoomError('Tenant directory mismatch', 403)
        self.metrics.prepare_reader()
        if not self.installed:
            self.directory.install()
            self.installed = True

    def check(self, key):
        if str(self.ctx.id) != str(self.env.ROOM_DIRECTORY.idFromName(key)):
            raise RoomError('Directory route mismatch', 403)

    @room_rpc
    async def publish_room(self, raw):
        value = decode(raw)
        self.ready(value['tenant'])
        entry = value['entry']
        self.directory.validate(entry)
        room_id = entry['roomKey'].split(':')[2]
        expected = (invite_key(value['tenant'], entry['game'], entry['code']) if value['index'] == 'invite'
                    else waiting_key(value['tenant'], entry['game'], entry['grade'], entry['pool'], int(room_id[0], 16)))
        self.check(expected)
        return packed(self.directory.publish(entry))

    @room_rpc
    async def list_rooms(self, raw):
        value = decode(raw)
        self.ready(value['tenant'])
        self.check(waiting_key(value['tenant'], value['game'], value['grade'], value['pool'], value['bucket']))
        return packed(self.directory.waiting(value['game'], value['grade'], value['pool'], int(time.time() * 1000), value.get('cursor')))

    @room_rpc
    async def lookup_room(self, raw):
        value = decode(raw)
        self.ready(value['tenant'])
        self.check(invite_key(value['tenant'], value['game'], value['code']))
        return packed({'room': self.directory.lookup(value['code'])})


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        if urlsplit(request.url).path == '/api/v1/games/live':
            query = parse_qs(urlsplit(request.url).query)
            try:
                key = identity(str(self.env.TENANT_KEY), query.get('game', [''])[0], query.get('room', [''])[0])
            except RoomError:
                return Response.json({'error': 'Phòng không hợp lệ.'}, status=400, headers={'Cache-Control': 'no-store'})
            return await self.env.GAME_ROOMS.getByName(key).fetch(request)
        # No unguarded room creation/mutation URL. HTTP integration must first
        # obtain a live authorization decision from the account bridge.
        return Response.json({'error': 'API không tồn tại.'}, status=404, headers={'Cache-Control': 'no-store'})

    @room_rpc
    async def room_call(self, method, raw):
        if method not in ('initialize_room', 'pin_boss_deck', 'admit_room', 'read_room', 'summary_room', 'command_room', 'compat_command_room', 'revoke_room'):
            raise RoomError('Unknown room RPC')
        value = decode(raw)
        if value.get('tenant') != self.env.TENANT_KEY:
            raise RoomError('Tenant route mismatch', 403)
        key = identity(value['tenant'], value['game'], value['roomId'])
        stub = self.env.GAME_ROOMS.getByName(key)
        return str(await getattr(stub, method)(raw))

    @room_rpc
    async def directory_call(self, method, raw):
        value = decode(raw)
        if value.get('tenant') != self.env.TENANT_KEY:
            raise RoomError('Tenant directory mismatch', 403)
        if method == 'list_shards':
            import asyncio
            async def page(bucket):
                key=waiting_key(value['tenant'],value['game'],value['grade'],value['pool'],bucket)
                return checked(await self.env.ROOM_DIRECTORY.getByName(key).list_rooms(packed({**value,'bucket':bucket})))
            pages=await asyncio.gather(*(page(bucket) for bucket in range(16)))
            entries=[entry for item in pages for entry in item['rooms']]
            entries.sort(key=lambda r:(r['createdAt'],r['roomKey']))
            return packed({'rooms':entries[:26],'more':len(entries)>26 or any(item['nextCursor'] is not None for item in pages)})
        if method == 'publish_room':
            entry = value['entry']
            RoomDirectoryStore.validate(entry)
            if value.get('index') not in ('invite', 'waiting'):
                raise RoomError('Invalid directory index')
            key = (invite_key(value['tenant'], entry['game'], entry['code']) if value['index'] == 'invite'
                   else waiting_key(value['tenant'], entry['game'], entry['grade'], entry['pool'], int(entry['roomKey'].split(':')[2][0], 16)))
        elif method == 'list_rooms':
            key = waiting_key(value['tenant'], value['game'], value['grade'], value['pool'], value['bucket'])
        elif method == 'lookup_room':
            key = invite_key(value['tenant'], value['game'], value['code'])
        else:
            raise RoomError('Unknown directory RPC')
        stub = self.env.ROOM_DIRECTORY.getByName(key)
        return str(await getattr(stub, method)(raw))
