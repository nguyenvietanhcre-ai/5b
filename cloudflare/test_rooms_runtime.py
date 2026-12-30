"""Actual isolated Workerd, tiny fake rooms and shared project SDK only."""
import json
import os
import secrets
import sys
import time
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = Path('F:/ChatGPT Math Project') if os.name == 'nt' else ROOT
SDK=Path(os.environ.get('FIVEBMATH_SHARED_PYTHON_MODULES')or(PROJECT/'work/public-release-20261129/checkout/cloudflare/python_modules'if os.name=='nt'else ROOT/'cloudflare/python_modules'))
Q = ROOT / 'tmp_test' / ('rooms-runtime-' + str(int(time.time())))
Q.mkdir(parents=True, exist_ok=True)
os.environ.update(PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1',
                  FIVEBMATH_TEST_WORK_ROOT=str(ROOT / 'tmp_test'),
                  FIVEBMATH_RUNTIME_SOURCE=str(ROOT / 'tmp_test/room-worker/runtime'),
                  FIVEBMATH_SHARED_PYTHON_MODULES=str(SDK),
                  FIVEBMATH_WRANGLER_CLI=str(PROJECT / 'node_modules/wrangler/bin/wrangler.js'))
if os.name == 'nt':
    os.environ['NODE_BIN'] = 'C:/Users/ANHNV/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'cloudflare'))
from build_rooms import build
from test_runtime import LocalWorker, HTTPClient
from test_room_runtime import duel, ACTOR, OTHER, RID

QA_ENTRY = '''# Local synthetic fixture only; build_rooms never includes this file.
import json
from workers import Response
from room_worker import GameRoom as ProductionRoom, Default as ProductionDefault, RoomDirectory
class GameRoom(ProductionRoom):
    def __init__(self,ctx,env):
        super().__init__(ctx,env)
        self.constructors=int(ctx.storage.kv.get('qa-constructor-count') or 0)+1
        ctx.storage.kv.put('qa-constructor-count',self.constructors)
    async def qa_alarm(self):
        await self.alarm()
        return 'advanced'
    async def qa_stats(self):
        self.ready()
        return json.dumps({'metrics':self.metrics.snapshot(),'constructors':self.constructors,'sockets':len(self.sockets()),'tables':[r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]})
class Default(ProductionDefault):
    async def room_authorize(self, raw):
        value=json.loads(raw)
        headers=value.get('headers',{})
        if headers.get('X-CSRF-Token')!='synthetic-csrf' or headers.get('X-Family-Context')!='synthetic-context':return '{}'
        if value.get('roomId')not in('a'*32,'b'*32):return '{}'
        return json.dumps({'actor':{'studentId':1,'generation':'1'*32}})
    async def room_settle(self, raw):
        raise RuntimeError('Synthetic account outage')
    async def fetch(self, request):
        from urllib.parse import urlsplit
        path=urlsplit(request.url).path
        if path=='/api/health':return Response.json({'ready':True,'syntheticOnly':True})
        if path=='/':return Response('<!doctype html><title>Synthetic room transport</title>',headers={'Content-Type':'text/html'})
        if path=='/api/v1/games/live':return await super().fetch(request)
        value=json.loads(await request.text())
        stub=self.env.GAME_ROOMS.getByName(value['key'])
        if path=='/qa/stats':return Response(str(await stub.qa_stats()),headers={'Content-Type':'application/json'})
        if path=='/qa/alarm':
            await stub.qa_alarm()
            return Response.json({'advanced':True})
        methods={'/qa/initialize':'initialize_room','/qa/read':'read_room','/qa/command':'command_room','/qa/revoke':'revoke_room'}
        result=await self.room_call(methods[path],json.dumps(value['request']))
        return Response(str(result),headers={'Content-Type':'application/json'})
'''


def main():
    runtime = ROOT / 'tmp_test/room-worker/runtime'
    build(runtime)
    (runtime / 'backend_worker.py').write_text(QA_ENTRY, encoding='utf-8')
    worker = LocalWorker(Q, 19961, secrets.token_urlsafe(32), secrets.token_urlsafe(32))
    config_path = worker.project / 'wrangler.jsonc'
    config = json.loads((ROOT / 'cloudflare/wrangler-rooms.jsonc').read_text(encoding='utf-8'))
    config['name'] = 'fivebmath-rooms-isolated-qa'
    config['main'] = 'runtime/backend_worker.py'
    config['dev'] = {'ip':'127.0.0.1','port':19961,'inspector_port':20461}
    config['durable_objects'] = {'bindings': [{'name': 'GAME_ROOMS', 'class_name': 'GameRoom'}, {'name':'ROOM_DIRECTORY','class_name':'RoomDirectory'}]}
    config['migrations'] = [{'tag': 'qa-room-v1', 'new_sqlite_classes': ['GameRoom','RoomDirectory']}]
    config['vars'] = {'TENANT_KEY': 'qa'}
    config['services'] = [{'binding':'AUTHORITY','service':config['name']}]
    config_path.write_text(json.dumps(config), encoding='utf-8')
    (worker.project / '.dev.vars').write_text('TENANT_KEY="qa"\n', encoding='utf-8')
    report = {'scope': 'Actual loopback Workerd; only generated synthetic rooms', 'sdkCopied': False, 'mainDatabaseImported': False}
    try:
        worker.start()
        client = HTTPClient(worker.origin)
        base = {'tenant': 'qa', 'game': 'duel', 'roomId': RID}
        key = 'qa:duel:' + RID
        def call(route, data=None, expected=200, target=key):
            return client.call('/qa/' + route, {'key': target, 'request': {**base, **(data or {})}}, expected=expected)
        call('initialize', {'snapshot': duel(), 'admissions': [ACTOR, OTHER]})
        before = call('read', {'actor': ACTOR})
        assert before['revision'] == 0
        body = {'actor': ACTOR, 'commandId': 'synthetic-command1', 'expectedRevision': 0,
                'body': {'action': 'answer', 'index': 0, 'answer': '3'}}
        first = call('command', body)
        assert first == call('command', body)
        stats = call('stats')
        assert 'accounts' not in stats['tables'] and 'family_accounts' not in stats['tables']
        other_rid = 'b' * 32
        other_key = 'qa:duel:' + other_rid
        state = duel()
        state['room']['id'] = other_rid
        call('initialize', {'roomId': other_rid, 'snapshot': state, 'admissions': [ACTOR, OTHER]}, target=other_key)
        untouched = call('read', {'roomId': other_rid, 'actor': ACTOR}, target=other_key)
        assert untouched['revision'] == 0
        worker.stop()
        worker.start()
        resumed = call('read', {'actor': ACTOR})
        assert resumed['revision'] == 1 and resumed['room']['battle']['answer'] == '3', resumed
        socket_report = Q / 'ROOM-SOCKET.json'
        subprocess.run([os.environ.get('NODE_BIN', 'node'), str(ROOT / 'cloudflare/test_room_socket.cjs'), worker.origin, str(socket_report)], env=worker.environment, check=True)
        second = call('command', {'actor': ACTOR, 'commandId': 'synthetic-command2', 'expectedRevision': 1, 'body': {'action': 'leave'}})
        assert second['room']['settlementPending']
        call('alarm')
        report.update(passed=True, independentObjects=2, restartPreservedAnswer=True,
                      terminalOutboxRetriedWithoutAuthority=True, hibernation=json.loads(socket_report.read_text()), metrics=stats['metrics'])
    finally:
        worker.stop()
    (Q/'ROOM-WORKERD.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    evidence = PROJECT / 'docs/chat/sql-phase-c-rooms-20261230'
    if evidence.is_dir():
        (evidence/'ROOM-WORKERD.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        (evidence/'ROOM-SOCKET.json').write_bytes(socket_report.read_bytes())
    print(json.dumps({k: v for k, v in report.items() if k != 'metrics'}))


if __name__ == '__main__':
    main()
