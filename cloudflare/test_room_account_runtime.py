"""Two actual local Workers, generated account DB and production room bridge.

No production credentials, database, content seal or operator configuration is
loaded. Local-only QA entrypoints are never listed in either release builder.
"""
import importlib.util
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PROJECT=Path('F:/ChatGPT Math Project') if os.name=='nt' else ROOT
Q=ROOT/'tmp_test'/('room-account-runtime-'+str(int(time.time())))
Q.mkdir(parents=True,exist_ok=True)
NODE=Path('C:/Users/ANHNV/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe') if os.name=='nt' else Path(shutil.which('node'))
SDK=Path(os.environ.get('FIVEBMATH_SHARED_PYTHON_MODULES')or(PROJECT/'work/public-release-20261129/checkout/cloudflare/python_modules'if os.name=='nt'else ROOT/'cloudflare/python_modules'))
os.environ.update(PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',NODE_BIN=str(NODE),
                  FIVEBMATH_TEST_WORK_ROOT=str(ROOT/'tmp_test'),
                  FIVEBMATH_SHARED_PYTHON_MODULES=str(SDK),
                  FIVEBMATH_WRANGLER_CLI=str(PROJECT/'node_modules/wrangler/bin/wrangler.js'))
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'cloudflare')]
from test_runtime import LocalWorker,HTTPClient,fixture_database,transfer_payload,student_login
import build_worker
from build_rooms import build as build_rooms
FAULTS='--faults' in sys.argv
BOSS='--boss' in sys.argv
SCHEDULED='--scheduled' in sys.argv


def stage_school(*,baseline=False):
    runtime=Q/('baseline-source' if baseline else 'school-source')
    runtime.mkdir()
    for folder,names in (('cloudflare',build_worker.MODULES),('backend',build_worker.BACKEND_MODULES)):
        for name in names:
            target=runtime/('backend/'+name if folder=='backend' else name)
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/folder/name,target)
    if baseline:
        evidence=PROJECT/'docs/chat/sql-phase-c-rooms-20261230/baseline-published-wip/source'
        changed=subprocess.run(['git','diff','f64421eb9bec2e429ad79dba8465c982fc0448cc','--name-only'],cwd=ROOT,capture_output=True,text=True,check=True).stdout.splitlines()
        tracked=set(subprocess.run(['git','ls-tree','-r','--name-only','f64421eb9bec2e429ad79dba8465c982fc0448cc'],cwd=ROOT,capture_output=True,text=True,check=True).stdout.splitlines())
        for name in changed:
            if not name.startswith(('backend/','cloudflare/')):continue
            target=runtime/(name[11:] if name.startswith('cloudflare/') else name)
            if not target.is_file():continue
            published=evidence/name
            if published.is_file():target.write_bytes(published.read_bytes())
            elif name not in tracked:target.unlink()
            else:
                old=subprocess.run(['git','show','f64421eb9bec2e429ad79dba8465c982fc0448cc:'+name],cwd=ROOT,capture_output=True,check=True)
                target.write_bytes(old.stdout)
    names=('youtube-lesson-catalogue.json','lesson-content-v1.json','schema-relations.json','learning-catalog.json',
           'nickname-policy.json','trial-content.json','learning-skill-catalogue.json','cdnc-blueprints.json',
           'cdnc-response-variants.json','cdnc-rubrics.json','cdnc-school-topic-policy.json','practice-topic-groups.json',
           'sgk-lesson-links-v1.json','signup-trial-pool.json')
    for name in names:shutil.copyfile(ROOT/'backend'/name,runtime/'backend'/name)
    (runtime/'backend/migrations').mkdir()
    for path in (ROOT/'backend/migrations').glob('*.sql'):
        shutil.copyfile(path,runtime/'backend/migrations'/path.name)
    shutil.copyfile(ROOT/'cloudflare/learning-names.json',runtime/'learning-names.json')
    # Only local-generated fixture sources are added by this QA wrapper.
    entry=runtime/'backend_worker.py'
    entry.rename(runtime/'school_production.py')
    entry.write_text('''from school_production import *
class SchoolBackend(SchoolBackend):
    def initialize(self):
        super().initialize()
        from types import SimpleNamespace
        self.qa_source=SimpleNamespace(qa_only=True,purpose='arena-duel-QA',metadata=lambda:{'qaOnly':True,'ready':True},questions=lambda *args:[{'id':'synthetic-q'+str(n),'text':'1 + 1 = ?','answer':'2','difficulty':0,'responseMode':'input'} for n in range(20)])
        self.qa_bot=SimpleNamespace(qa_only=True,purpose='arena-bot-qa',metadata=lambda:{'qaOnly':True,'purpose':'arena-bot-qa'},questions=self.qa_source.questions)
        if not getattr(self,'qa_group_installed',False):
            from backend.group_games import QuestionSource
            from backend.group_game_bots import BotGroupGames
            source=QuestionSource([{'id':'synthetic-group'+str(n),'revision':1,'purpose':'group-games','grade':5,'text':'1 + 1 = ?','answer':'2','answerKind':'number','responseMode':'typed'}for n in range(20)],qa_only=True,revision='synthetic-group-v1')
            self.sgk_games=BotGroupGames(source,policy_approved=True,qa_only=True)
            self.qa_group_installed=True
    async def _fetch(self,request):
        if request.url.endswith('/qa/room-metrics'):
            from workers import Response
            self.initialize()
            return Response.json(self.database.metrics.snapshot())
        return await super()._fetch(request)
''',encoding='utf-8')
    # Handler-local QA source is injected only in this staged test copy.
    production=runtime/'school_production.py'
    source=production.read_text(encoding='utf-8')
    needle='            handler.command=method'
    assert source.count(needle)==1
    source=source.replace(needle,needle+"\n            handler.server.qa_arena_enabled=True\n            handler.server.qa_arena_source=self.qa_source\n            handler.server.qa_arena_bot_source=self.qa_bot\n            handler.server.server_address=('127.0.0.1',19962)")
    production.write_text(source,encoding='utf-8')
    if not baseline:
        with entry.open('a',encoding='utf-8')as out:out.write('''
import room_account_bridge as qa_bridge
qa_original_handler=qa_bridge.handler_for
def qa_handler(owner,value):
    handler=qa_original_handler(owner,value)
    handler.server.qa_arena_enabled=True
    handler.server.qa_arena_source=owner.qa_source
    handler.server.qa_arena_bot_source=owner.qa_bot
    handler.server.server_address=('127.0.0.1',19962)
    return handler
qa_bridge.handler_for=qa_handler
''')
    if FAULTS and not baseline:
        with entry.open('a',encoding='utf-8')as out:out.write('''
class SchoolBackend(SchoolBackend):
    async def room_settle(self,raw):
        result=await super().room_settle(raw)
        value=json.loads(raw)
        key='qa-result-lost:'+value['eventId']
        if not self.ctx.storage.kv.get(key):
            self.ctx.storage.kv.put(key,True)
            return json.dumps({'error':'Synthetic lost settlement response','status':503})
        return result
''')
    if SCHEDULED and not baseline:
        with entry.open('a',encoding='utf-8')as out:out.write('''
class SchoolBackend(SchoolBackend):
    def __init__(self,ctx,env):
        super().__init__(ctx,env)
        self.scheduler_enabled=True
    async def _fetch(self,request):
        if request.url.endswith('/api/v1/qa/room-controls'):
            self.initialize()
            from workers import Response
            from backend import platform_api as qa_api
            def read():
                with qa_api.connect(self.database)as db:
                    return {'pending':db.execute('SELECT count(*) FROM game_room_control_outbox_v1 WHERE acknowledged=0').fetchone()[0],
                            'reserved':db.execute("SELECT count(*) FROM game_room_admissions_v1 WHERE state='reserved'").fetchone()[0]}
            return Response.json(self.database.run(read))
        return await super()._fetch(request)
''')
    if BOSS and not baseline:
        with entry.open('a',encoding='utf-8')as out:out.write('''
class SchoolBackend(SchoolBackend):
    def initialize(self):
        super().initialize()
        if not getattr(self,'qa_boss_window',None):
            import time
            from datetime import datetime
            from backend import boss_core,boss_events
            now=int(time.time());day=datetime.fromtimestamp(now,boss_core.VN).date().isoformat()
            self.qa_boss_window={'id':day+'-test-h00','day':day,'slot':'test-h00','boss':boss_core.BOSSES[2],'opens_at':now-60,'closes_at':now+1800,'super':False}
            following={**self.qa_boss_window,'id':day+'-test-h01','opens_at':now+3600,'closes_at':now+5400}
            boss_events._window=lambda _: (self.qa_boss_window,following)
    async def _fetch(self,request):
        if request.url.endswith('/qa/boss-expire'):
            self.initialize()
            from workers import Response
            from backend.room_protocol import packed
            raw=packed({'tenant':str(self.env.TENANT_KEY),'game':'boss','roomId':self.qa_boss_window['id']})
            result=await self.env.GAME_SERVICE.room_call('qa_boss_expire',raw)
            return Response.json(json.loads(str(result)))
        return await super()._fetch(request)
''')
    return runtime


def main():
    report={'passed':False,'scope':'Two actual loopback Workerd Workers; generated accounts/questions only','librariesCopied':0,'productionDatabaseImported':False}
    worker=None
    try:
        runtime=stage_school()
        os.environ['FIVEBMATH_RUNTIME_SOURCE']=str(runtime)
        source,fixture,_=fixture_database(Q)
        import sqlite3
        with sqlite3.connect(source)as db:
            db.execute('CREATE TABLE group_games_qa_owner(label TEXT NOT NULL)')
            db.execute("INSERT INTO group_games_qa_owner VALUES('group-games-qa-new-synthetic-only')")
        if BOSS:
            from backend import platform_api as api
            from backend.boss_bank import activate
            from test_boss_shared_decks import questions
            with api.connect(source,True)as db:
                admin=db.execute("SELECT * FROM staff_users WHERE role='admin' LIMIT 1").fetchone()
                activate(db,admin,{'revision':'synthetic-boss-v1','questions':questions()})
        payload,_=transfer_payload(source,Q)
        token=secrets.token_urlsafe(32)
        worker=LocalWorker(Q,19962,token,secrets.token_urlsafe(32))
        config_path=worker.project/'wrangler.jsonc'
        config=json.loads(config_path.read_text(encoding='utf-8'))
        config['vars'].update(ROOM_ROUTING_V1='1',ROOM_NEW_GAMES_V1='duel,capture_flag,duel_bot'+(',boss'if BOSS else''),MAM_TOAN_SQL_METRICS='1',MAM_TOAN_SQL_LIVE_CURSOR_V2='1')
        config['services']=[{'binding':'GAME_SERVICE','service':'fivebmath-room-account-game-qa'}]
        config_path.write_text(json.dumps(config),encoding='utf-8')
        game=worker.project/'game'
        game.mkdir()
        build_rooms(ROOT/'tmp_test/room-account-game-source')
        shutil.copytree(ROOT/'tmp_test/room-account-game-source',game/'runtime')
        subprocess.run([str(NODE),'-e',"require('node:fs').symlinkSync(process.argv[1],process.argv[2],'junction')",str(SDK.resolve()),str(game/'python_modules')],check=True) if os.name=='nt' else (game/'python_modules').symlink_to(SDK,target_is_directory=True)
        game_config=json.loads((ROOT/'cloudflare/wrangler-rooms.jsonc').read_text(encoding='utf-8'))
        game_config.update(name='fivebmath-room-account-game-qa',main='runtime/room_worker.py',vars={'TENANT_KEY':'runtime-qa'},services=[{'binding':'AUTHORITY','service':config['name']}])
        game_config.pop('build',None)
        if FAULTS:
            (game/'runtime/fault_rooms.py').write_text('''from room_worker import GameRoom as ProductionRoom, RoomDirectory, Default
import json
class GameRoom(ProductionRoom):
    async def initialize_room(self,raw):
        result=await super().initialize_room(raw)
        value=json.loads(result)
        if value.get('initialized') and not self.ctx.storage.kv.get('qa-initialize-response-lost'):
            self.ctx.storage.kv.put('qa-initialize-response-lost',True)
            return json.dumps({'roomError':True,'status':503,'error':'Synthetic lost initialization response'})
        return result
''',encoding='utf-8')
            game_config['main']='runtime/fault_rooms.py'
        if BOSS:
            (game/'runtime/qa_boss_rooms.py').write_text(('from fault_rooms import *\n'if FAULTS else'from room_worker import *\n')+'''
from room_worker import decode,packed,identity
class GameRoom(GameRoom):
    async def qa_boss_expire(self,raw):
        value=decode(raw);key=self.key(value);self.ready()
        _,state=self.store._load(key)
        self.store.advance(key,None,state['room']['event']['closes_at']*1000)
        await self.after(key)
        return packed({'advanced':True})
class Default(Default):
    async def room_call(self,method,raw):
        if method=='qa_boss_expire':
            value=decode(raw);key=identity(str(self.env.TENANT_KEY),'boss',value['roomId'])
            return str(await self.env.GAME_ROOMS.getByName(key).qa_boss_expire(raw))
        return await super().room_call(method,raw)
''',encoding='utf-8')
            game_config['main']='runtime/qa_boss_rooms.py'
        (game/'wrangler.jsonc').write_text(json.dumps(game_config),encoding='utf-8')
        worker.extra_configs=[game/'wrangler.jsonc']
        worker.start()
        operator=HTTPClient(worker.origin)
        operator.call('/__ops/import',payload,headers={'Authorization':'Bearer '+token})
        host,_=student_login(worker.origin,fixture['tuition'])
        guest,_=student_login(worker.origin,fixture['other'])
        def call(client,body,expected=200):return client.call('/api/v1/arena',body,expected=expected)
        create_body={'action':'create','public':True,'requestKey':'synthetic-http-create1'}
        if FAULTS:call(host,create_body,503)
        if FAULTS and SCHEDULED:
            controls=None
            for _ in range(40):
                controls=host.call('/api/v1/qa/room-controls')
                if controls['pending']==controls['reserved']==0:break
                time.sleep(.25)
            assert controls['pending']==controls['reserved']==0,controls
            report['mainControlOutboxDrainsWithoutAdmissionRetry']=True
        created=call(host,create_body)
        assert created['gameClaim']['roomRuntime']=='room-v1'
        listed=call(guest,{'action':'list'})
        assert created['code'] in [r['code']for r in listed['rooms']]
        entered=call(guest,{'action':'quick','requestKey':'synthetic-http-quick1'})
        assert entered['code']==created['code']
        retried=call(guest,{'action':'quick','requestKey':'synthetic-http-quick1'})
        assert (retried['code'],retried['token'])==(entered['code'],entered['token'])
        state=call(host,{'action':'state','code':created['code'],'token':created['token']})
        assert state['status'] in ('preparing','playing')
        call(host,{'action':'state','code':created['code'],'token':entered['token']},403)
        time.sleep(3.1)
        playing=call(host,{'action':'state','code':created['code'],'token':created['token']})
        assert playing['status']=='playing'
        result=call(host,{'action':'answer','code':created['code'],'token':created['token'],'index':0,'answer':'3'})
        replay=call(host,{'action':'answer','code':created['code'],'token':created['token'],'index':0,'answer':'3'})
        assert result['battle']['answer']==replay['battle']['answer']=='3'
        left=guest.call('/api/v1/game-claim',{'action':'leave','claimId':entered['gameClaim']['claimId']})
        assert left['left'] and left['claim'] is None
        final=call(host,{'action':'state','code':created['code'],'token':created['token']})
        for _ in range(15):
            if not final.get('settlementPending'):break
            time.sleep(.4)
            final=call(host,{'action':'state','code':created['code'],'token':created['token']})
        assert final['status']=='finished' and final['settlementPending'] is False
        assert final['result']['points']==0
        group_body={'mode':'capture_flag','public':True,'requestKey':'synthetic-worker-group-create'}
        if FAULTS:host.call('/api/v1/group-games/rooms',group_body,expected=503)
        group=host.call('/api/v1/group-games/rooms',group_body)
        rid=group['room']['id']
        entered_group=guest.call('/api/v1/group-games/join',{'code':group['room']['code'],'requestKey':'synthetic-worker-group-join1'})
        old_generation=entered_group['gameClaim']['claimId']
        guest.call('/api/v1/group-games/rooms/'+rid+'/leave',{'requestKey':'synthetic-worker-group-leave'})
        guest.call('/api/v1/group-games/rooms/'+rid,expected=403)
        rejoined=guest.call('/api/v1/group-games/join',{'code':group['room']['code'],'requestKey':'synthetic-worker-group-join2'})
        assert rejoined['gameClaim']['claimId']!=old_generation
        disbanded=host.call('/api/v1/group-games/rooms/'+rid+'/leave',{'requestKey':'synthetic-worker-group-disband'})
        for _ in range(15):
            if not disbanded['room'].get('settlementPending'):break
            time.sleep(.4)
            disbanded=host.call('/api/v1/group-games/rooms/'+rid)
        assert disbanded['room']['status']=='cancelled' and disbanded['room']['settlementPending'] is False
        bot_body={'requestKey':'synthetic-worker-bot-create','scope':'weekly'}
        if FAULTS:host.call('/api/v1/bot/start',bot_body,expected=503)
        bot=host.call('/api/v1/bot/start',bot_body)
        saved=host.call('/api/v1/game-claim',{'action':'touch','claimId':bot['gameClaim']['claimId'],'expectedRevision':0,'state':{'index':1,'hp':90,'opponentHp':100,'correct':1}})
        assert saved['claim']['checkpointRevision']==1 and saved['claim']['botBattle']['hp']==90
        host.call('/api/v1/game-claim',{'action':'release','claimId':bot['gameClaim']['claimId'],'reason':'finish'})
        if BOSS:
            boss_body={'requestKey':'synthetic-worker-boss-join1'}
            if FAULTS:host.call('/api/v1/boss/join',boss_body,expected=503)
            joined_boss=host.call('/api/v1/boss/join',boss_body)
            friend_boss=guest.call('/api/v1/boss/join',{'requestKey':'synthetic-worker-boss-join2'})
            assert joined_boss['event']['question']==friend_boss['event']['question']
            boss_answer={'eventId':joined_boss['event']['id'],'claimId':joined_boss['gameClaim']['claimId'],
                         'requestKey':'synthetic-worker-boss-answer1','questionId':joined_boss['event']['question']['id'],'answer':'2'}
            boss_cookies=[]
            for cookie_handler in host.opener.handlers:
                jar=getattr(cookie_handler,'cookiejar',None)
                if jar is not None:boss_cookies=[{'name':c.name,'value':c.value,'domain':'127.0.0.1','path':'/','httpOnly':True,'sameSite':'Lax'}for c in jar]
            boss_input=Q/'synthetic-boss-socket-input.json';boss_output=Q/'boss-socket-report.json'
            boss_input.write_text(json.dumps({'origin':worker.origin,'cookies':boss_cookies,'csrf':host.csrf,'answer':boss_answer}),encoding='utf-8')
            boss_environment=dict(worker.environment);boss_environment['NODE_PATH']=str(PROJECT/'node_modules')
            subprocess.run([str(NODE),str(ROOT/'cloudflare/test_room_boss_socket.cjs'),str(boss_input),str(boss_output)],env=boss_environment,cwd=ROOT,check=True)
            report['bossSharedPublicSocket']=json.loads(boss_output.read_text(encoding='utf-8'))
            boss_hit=host.call('/api/v1/boss/answer',boss_answer)
            boss_replay=host.call('/api/v1/boss/answer',boss_answer)
            assert boss_hit['event']['hp']==boss_replay['event']['hp']==99
            assert boss_hit['answer']['damage']==1
            host.call('/api/v1/game-claim',{'action':'leave','claimId':joined_boss['gameClaim']['claimId']})
            spectator=host.call('/api/v1/boss/state')
            assert not spectator['event']['joined'] and spectator['event']['question']is None
            reentered=host.call('/api/v1/boss/join',{'requestKey':'synthetic-worker-boss-rejoin'})
            assert reentered['event']['submitted']==1
            assert reentered['gameClaim']['claimId']!=joined_boss['gameClaim']['claimId']
            host.call('/api/v1/qa/boss-expire',{})
            final_boss=None
            for _ in range(35):
                final_boss=host.call('/api/v1/boss/state')
                if final_boss['event']['status']=='expired' and not final_boss['event'].get('settlementPending'):break
                time.sleep(.4)
            assert final_boss['event']['status']=='expired' and final_boss['event']['rewardXp']==4
            assert final_boss['gameClaim']is None
            report.update(bossSharedDeckAndGlobalHp=True,bossLeaveRejoinPreservesProgress=True,bossFinalPagedSettlementAndXp=True)
        socket_body={'action':'create','requestKey':'synthetic-worker-socket-create'}
        if FAULTS:call(host,socket_body,503)
        socket_room=call(host,socket_body)
        cookies=[]
        for handler in host.opener.handlers:
            jar=getattr(handler,'cookiejar',None)
            if jar is not None:cookies=[{'name':c.name,'value':c.value,'domain':'127.0.0.1','path':'/','httpOnly':True,'sameSite':'Lax'}for c in jar]
        socket_input=Q/'synthetic-socket-input.json'
        socket_input.write_text(json.dumps({'origin':worker.origin,'cookies':cookies,'csrf':host.csrf,
                               'code':socket_room['code'],'token':socket_room['token'],'roomId':socket_room['gameClaim']['roomId']}),encoding='utf-8')
        socket_output=Q/'socket-account-report.json'
        environment=dict(worker.environment)
        environment['NODE_PATH']=str(PROJECT/'node_modules')
        subprocess.run([str(NODE),str(ROOT/'cloudflare/test_room_account_socket.cjs'),str(socket_input),str(socket_output)],env=environment,cwd=ROOT,check=True)
        socket_report=json.loads(socket_output.read_text(encoding='utf-8'))
        report.update(passed=True,duelLifecycle=True,groupWaitingLeaveRejoinDisband=True,botCheckpointAndZeroXpRelease=True,
                      actualAccountAuthorization=True,foreignTokenRejected=True,settlementAcknowledged=True,
                      directoryAcrossWorkerBinding=True,liveAccountSocket=socket_report)
        if FAULTS:report.update(lostInitializeResponseAfterCommitRecovered=True,lostMainSettlementResponseAfterCommitRecovered=True)
    finally:
        if worker:worker.stop()
        (Q/'REPORT.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        evidence=PROJECT/'docs/chat/sql-phase-c-rooms-20261230'
        if evidence.is_dir():
            saved={**report,'qaDirectory':str(Q)}
            filename='ROOM-ACCOUNT-SCHEDULED.json'if SCHEDULED else('ROOM-ACCOUNT-BOSS-FAULTS.json'if FAULTS else'ROOM-ACCOUNT-BOSS.json')if BOSS else('ROOM-ACCOUNT-FAULTS.json' if FAULTS else 'ROOM-ACCOUNT-WORKERD.json')
            (evidence/filename).write_text(json.dumps(saved,indent=2),encoding='utf-8')
            receipts=evidence/'account-runtime-runs';receipts.mkdir(exist_ok=True)
            (receipts/(Q.name+'.json')).write_text(json.dumps(saved,indent=2),encoding='utf-8')
    print(json.dumps(report),flush=True)


if __name__=='__main__':main()
