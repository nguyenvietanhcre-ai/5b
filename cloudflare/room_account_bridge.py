"""Binding-only account RPCs for GameRoom. No browser/operator SQL endpoint."""
import json
from email.message import Message
from types import SimpleNamespace
from urllib.parse import urlsplit
from workers import Request
from backend import platform_api as api
from backend.room_protocol import identity, RoomError, packed
from backend.public_cache import CONTROL_PATH
from backend.sql_metrics import scope as metric_scope


def parse(raw, maximum):
    if not isinstance(raw, str) or len(raw.encode()) > maximum:
        raise api.APIError('Kích thước yêu cầu phòng không hợp lệ.', 413)
    try:
        value = json.loads(raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Invalid JSON constant')))
    except (ValueError, TypeError, RecursionError) as error:
        raise api.APIError('Yêu cầu phòng không hợp lệ.') from error
    if not isinstance(value, dict):
        raise api.APIError('Yêu cầu phòng không hợp lệ.')
    return value


def handler_for(owner, value):
    url = urlsplit(value.get('url', ''))
    if url.scheme not in ('http', 'https') or not url.netloc or url.username or url.password:
        raise api.APIError('Địa chỉ phòng không hợp lệ.')
    headers = Message()
    source = value.get('headers', {})
    if not isinstance(source, dict):
        raise api.APIError('Phiên phòng không hợp lệ.')
    for name in ('Cookie', 'Origin', 'X-CSRF-Token', 'X-Family-Context'):
        content = source.get(name, '')
        if not isinstance(content, str) or len(content) > 4096 or '\r' in content or '\n' in content:
            raise api.APIError('Phiên phòng không hợp lệ.')
        headers[name] = content
    headers['Host'] = url.netloc
    server = SimpleNamespace(database_path=owner.database, review_upgrades=False, arena=owner.arena,
                             native_python_backend=True, clean_library=True, real_accounts=True,
                             group_games=owner.sgk_games, local_test_games=owner.demo_games,
                             server_port=url.port or (443 if url.scheme == 'https' else 80))
    return SimpleNamespace(server=server, headers=headers, path='/api/v1/games/live',
                           command=value.get('method'), api_headers={}, client_address=('room-binding', 0))


async def authorize(owner, raw):
    try:
        value = parse(raw, 16384)
        if value.get('tenant') != owner.env.TENANT_KEY:
            raise api.APIError('Nguồn phòng không hợp lệ.', 403)
        identity(value['tenant'], value.get('game'), value.get('roomId'))
        handler = handler_for(owner, value)
        # Reuse the complete release/maintenance gate. Its warmed control
        # state avoids an extra maintenance SELECT without caching identities.
        origin = urlsplit(value['url'])
        probe = await owner.fetch(Request(origin._replace(path=CONTROL_PATH, query='').geturl(), method='GET'))
        if probe.status != 200:
            return packed({'error': 'Hệ thống đang được cập nhật.', 'status': int(probe.status)})
        from backend.room_authority import authorize as check
        def read():
            with api.connect(owner.database) as db:
                return check(handler, db, value['game'], value['roomId'], value['method'], value.get('body'))
        owner.database.metrics.prepare_reader()
        label = 'http.arena' if value['game'] == 'duel' else 'http.boss' if value['game'] == 'boss' else 'http.group'
        with metric_scope(owner.database.metrics, label):
            result = owner.database.run(read)
        return packed(result or {'legacy': True})
    except (api.APIError, RoomError) as error:
        payload = {'error': str(error), 'status': error.status}
        if isinstance(getattr(error,'code',None),str):
            payload['code'] = error.code
        return packed(payload)


async def settle(owner, raw):
    # Game alarms continue independently while Main is being released. They
    # must retain their outbox rather than write across a closed release gate.
    target=str(owner.env.PUBLIC_ORIGIN).rstrip('/')+CONTROL_PATH
    probe=await owner.fetch(Request(target,method='GET'))
    if probe.status!=200:
        raise api.APIError('Hệ thống đang được cập nhật.',503)
    value = parse(raw, 2 * 1024 * 1024)
    snapshot = value.get('payload', {}).get('snapshot', {})
    room = snapshot.get('room', {})
    expected = identity(str(owner.env.TENANT_KEY), snapshot.get('game'), room.get('id')) + ':settlement:1'
    if snapshot.get('game')=='boss':
        prefix=identity(str(owner.env.TENANT_KEY),'boss',room.get('id'))+':boss:1:'
        valid=isinstance(value.get('eventId'),str)and value['eventId'].startswith(prefix)and(value['eventId'][len(prefix):]=='final'or value['eventId'][len(prefix):].isdigit())
    else:valid=value.get('eventId')==expected
    if not valid:
        raise api.APIError('Nguồn kết quả phòng không hợp lệ.', 403)
    from backend.room_settlement import settle as apply
    import time
    def write():
        with api.connect(owner.database, True) as db:
            return apply(db, value, int(time.time() * 1000))
    owner.database.metrics.prepare_reader()
    with metric_scope(owner.database.metrics, 'http.arena' if snapshot['game'] == 'duel' else 'http.boss' if snapshot['game']=='boss' else 'http.group'):
        result = owner.database.run(write, known_writer=True)
    from backend.room_receipts import compact_ack
    return packed(compact_ack(result))


async def reconcile(owner):
    """At most eight controls per wake; all remote IO outside the Main TX."""
    from backend import room_control
    import time
    def read():
        with api.connect(owner.database) as db:
            return room_control.read(db, int(time.time() * 1000), limit=8)
    with metric_scope(owner.database.metrics, 'job.rooms'):
        items = owner.database.run(read)
        for item in items:
            try:
                raw = await owner.env.GAME_SERVICE.room_call(item['kind'], item['payload_json'])
                result = parse(str(raw), 2 * 1024 * 1024)
                if result.get('roomError') is True:raise RoomError('Room control needs retry',int(result.get('status',503)))
                def acknowledge():
                    with api.connect(owner.database, True) as db:
                        return room_control.acknowledge(db, item, result)
                owner.database.run(acknowledge, known_writer=True)
            except Exception:
                def postpone():
                    with api.connect(owner.database, True) as db:
                        room_control.postpone(db, item['control_id'], int(time.time() * 1000))
                owner.database.run(postpone, known_writer=True)


async def dispatch(owner, handler, method, path, body):
    """Route established rooms even when creating new rooms is disabled."""
    if getattr(owner.env,'ROOM_ROUTING_V1','0') != '1' or not getattr(owner.env,'GAME_SERVICE',None):
        return None
    if path not in ('/api/v1/arena','/api/v1/game-claim','/api/v1/bot/start','/api/v1/bot/adopt') and not path.startswith(('/api/v1/group-games/','/api/v1/boss/')):
        return None
    from backend.room_requests import RoomRequests
    from request_policy import known_writer
    def run(write, callback):
        def operation():
            with api.connect(owner.database, write) as db:
                return callback(db)
        return owner.database.run(operation,known_writer=write)
    async def remote(operation, value):
        result=parse(str(await owner.env.GAME_SERVICE.room_call(operation,packed(value))),2*1024*1024)
        if result.get('roomError') is True:raise RoomError('Room request rejected',int(result.get('status',503)))
        return result
    async def directory(operation, value):
        result=parse(str(await owner.env.GAME_SERVICE.directory_call(operation,packed(value))),2*1024*1024)
        if result.get('roomError') is True:raise RoomError('Directory request rejected',int(result.get('status',503)))
        return result
    def legacy(handler, method, path, body):
        return owner.database.run(lambda:api.dispatch(handler,method,path,body),known_writer=known_writer(method,path))
    enabled = set(str(getattr(owner.env,'ROOM_NEW_GAMES_V1','')).split(',')) & {'duel','capture_flag','duel_bot','boss'}
    requests = RoomRequests(run,remote,directory,legacy,str(owner.env.TENANT_KEY),new_games=enabled)
    return await requests.dispatch(handler,method,path,body)
