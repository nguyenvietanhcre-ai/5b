"""Synthetic A/B: eight independent rooms, concurrent study, restart and idle.

Unpaced loopback saturation, not production latency/traffic or a cost forecast.
Legacy auth fixture is shared by both arms. Room alarms are real; Main's legacy
fixture scheduler is disabled here and tested separately by --scheduled QA.
"""
import json,os,secrets,shutil,sqlite3,subprocess,time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import benchmark_room_state as warm
from test_runtime import LocalWorker,HTTPClient,fixture_database,transfer_payload,student_login
from build_rooms import build as build_rooms

ROOT,PROJECT,NODE,SDK=warm.ROOT,warm.PROJECT,warm.NODE,warm.SDK
Q=ROOT/'tmp_test'/('room-mixed-'+str(int(time.time())));Q.mkdir(parents=True)
warm.harness.Q=Q
ROOMS=8;SAMPLES=20
GAME_QA='''from room_worker import GameRoom as ProductionRoom, RoomDirectory as ProductionDirectory, Default as ProductionDefault
import backend.arena as qa_arena
qa_arena.question_seconds=lambda *args:600
from backend.room_protocol import packed
from backend.room_directory import waiting_key,invite_key
import time
QA_CALLS={}
QA_DIRECTORY_TOTALS={}
QA_DIRECTORY_EPOCH=time.time()
QA_FIELDS=('rowsRead','rowsWritten','execAttempts','unknownRows','partialCursors','consumeErrors','execErrors')
def qa_counts(snapshot):return {key:sum(row.get(key,0)for row in snapshot.get('series',{}).values())for key in QA_FIELDS}
class GameRoom(ProductionRoom):
    async def qa_metrics(self):return packed(self.metrics.snapshot())
class RoomDirectory(ProductionDirectory):
    async def qa_counted(self,operation,raw):
        # SQL is sampled around every production directory operation, including
        # its lazy DDL. Scalar totals live at isolate scope across DO eviction;
        # an isolate reset still changes the epoch and invalidates the window.
        self.metrics.prepare_reader()
        before=self.metrics.snapshot()
        try:return await operation(raw)
        finally:
            after=self.metrics.snapshot()
            assert before['measurementEpoch']==after['measurementEpoch']
            assert after['rowAccounting']=='observed-complete'
            start,end=qa_counts(before),qa_counts(after)
            totals=QA_DIRECTORY_TOTALS.setdefault(str(self.ctx.id),dict.fromkeys(QA_FIELDS,0))
            for field in QA_FIELDS:
                delta=end[field]-start[field]
                assert delta>=0
                totals[field]+=delta
    async def publish_room(self,raw):return await self.qa_counted(super().publish_room,raw)
    async def list_rooms(self,raw):return await self.qa_counted(super().list_rooms,raw)
    async def lookup_room(self,raw):return await self.qa_counted(super().lookup_room,raw)
    async def qa_metrics(self):
        return packed({'measurementEpoch':{'processStartedAt':QA_DIRECTORY_EPOCH,'generation':1},
                       'series':{'qa-directory':QA_DIRECTORY_TOTALS.get(str(self.ctx.id),dict.fromkeys(QA_FIELDS,0))},
                       'rowAccounting':'observed-complete','scope':'QA isolate cumulative per-operation physical cursor deltas'})
class Default(ProductionDefault):
    async def room_call(self,method,raw):
        if method in ('initialize_room','admit_room','read_room','summary_room','command_room','compat_command_room','revoke_room'):
            QA_CALLS[method]=QA_CALLS.get(method,0)+1
        return await super().room_call(method,raw)
    async def qa_metrics(self,raw):
        import json,asyncio
        rooms=json.loads(raw)['rooms']
        async def one(room):return json.loads(str(await self.env.GAME_ROOMS.getByName(room['key']).qa_metrics()))
        keys=set(invite_key(self.env.TENANT_KEY,'duel',room['code'])for room in rooms)
        keys.update(waiting_key(self.env.TENANT_KEY,'duel',5,room['pool'],bucket)for room in rooms for bucket in range(16))
        async def directory(key):return json.loads(str(await self.env.ROOM_DIRECTORY.getByName(key).qa_metrics()))
        return packed({'rpc':dict(QA_CALLS),'rooms':await asyncio.gather(*(one(room)for room in rooms)),
                       'directories':await asyncio.gather(*(directory(key)for key in sorted(keys)))})
'''


def extras(source):
    from backend.arena import Arena
    from backend.platform_api import academic,connect
    from test_platform_api import Client
    server=SimpleNamespace(database_path=source,review_upgrades=False,arena=Arena(),server_address=('127.0.0.1',19962),server_port=19962)
    records=[]
    for n in range(ROOMS*2):
        login='synthetic-mixed-'+str(n);password=secrets.token_urlsafe(24)
        client=Client(server);state=client.call('auth/register',{'login':login,'password':password,'name':'Mầm QA '+str(n),'birthYear':academic()[0]-10})
        with connect(source)as db:sid=db.execute('SELECT id FROM students WHERE account_id=?',(state['account']['id'],)).fetchone()[0]
        records.append({'login':login,'password':password,'student_id':sid,'account_id':state['account']['id']})
    return records


def main():
    report={'passed':False,'scope':'Generated-only actual loopback Workerd A/B; unpaced study+room saturation',
            'rooms':ROOMS,'samplesPerActor':SAMPLES,'flags':{flag:'1'for flag in warm.FLAGS},'productionDataUsed':False,
            'mainLegacyAuthFixture':True,'mainSchedulerMeasured':False,'roomAlarmsReal':True,'cpuTimeAvailable':False,
            'warmReadBeforeEachNonColdWindow':True,
            'directoryAccounting':'Per-operation physical cursor deltas summed at QA isolate scope; includes lazy DDL, survives DO eviction, rejects isolate reset',
            'source':warm.source_manifest(ROOT),'arms':[],'raw':[]}
    for arm in ('A','B'):
        worker=None;folder=Q/arm;folder.mkdir()
        try:
            runtime=warm.harness.stage_school(baseline=arm=='A');entry=runtime/'backend_worker.py'
            entry.write_text(entry.read_text(encoding='utf-8')+'''
import backend.arena as qa_arena
qa_arena.question_seconds=lambda *args:600
class Default(Default):
    async def fetch(self,request):
        from urllib.parse import urlsplit
        if urlsplit(request.url).path=='/__qa/game-counters':
            from workers import Response
            import json
            return Response.json(json.loads(str(await self.env.GAME_SERVICE.qa_metrics(await request.text()))))
        return await super().fetch(request)
''',encoding='utf-8')
            os.environ['FIVEBMATH_RUNTIME_SOURCE']=str(runtime)
            source,fixture,_=fixture_database(folder);people=extras(source)
            with sqlite3.connect(source)as db:
                db.execute('CREATE TABLE group_games_qa_owner(label TEXT NOT NULL)')
                db.execute("INSERT INTO group_games_qa_owner VALUES('group-games-qa-new-synthetic-only')")
            payload,_=transfer_payload(source,folder);token=secrets.token_urlsafe(32)
            worker=LocalWorker(folder,19962,token,secrets.token_urlsafe(32))
            cfg_path=worker.project/'wrangler.jsonc';cfg=json.loads(cfg_path.read_text(encoding='utf-8'))
            cfg['vars'].update({flag:'1'for flag in warm.FLAGS});cfg['vars'].update(ROOM_ROUTING_V1='1'if arm=='B'else'0',ROOM_NEW_GAMES_V1='duel'if arm=='B'else'')
            cfg['services']=[{'binding':'GAME_SERVICE','service':'fivebmath-room-mixed-game-qa'}];cfg_path.write_text(json.dumps(cfg),encoding='utf-8')
            game=worker.project/'game';game.mkdir();staging=ROOT/'tmp_test'/('room-mixed-game-'+arm);build_rooms(staging);shutil.copytree(staging,game/'runtime')
            (game/'runtime/game_qa.py').write_text(GAME_QA,encoding='utf-8')
            if os.name=='nt':subprocess.run([str(NODE),'-e',"require('node:fs').symlinkSync(process.argv[1],process.argv[2],'junction')",str(SDK.resolve()),str(game/'python_modules')],check=True)
            else:(game/'python_modules').symlink_to(SDK.resolve(),target_is_directory=True)
            g=json.loads((ROOT/'cloudflare/wrangler-rooms.jsonc').read_text(encoding='utf-8'));g.update(name='fivebmath-room-mixed-game-qa',main='runtime/game_qa.py',vars={'TENANT_KEY':'runtime-qa'},services=[{'binding':'AUTHORITY','service':cfg['name']}]);g.pop('build',None)
            (game/'wrangler.jsonc').write_text(json.dumps(g),encoding='utf-8');worker.extra_configs=[game/'wrangler.jsonc'];worker.start()
            operator=HTTPClient(worker.origin);auth={'Authorization':'Bearer '+token};operator.call('/__ops/import',payload,headers=auth)
            actors=[student_login(worker.origin,person)[0]for person in people]
            study=student_login(worker.origin,fixture['tuition'])[0];rooms=[]
            for index in range(ROOMS):
                host,guest=actors[index*2:index*2+2]
                created=host.call('/api/v1/arena',{'action':'create','public':False,'requestKey':f'synthetic-mixed-create-{index}'})
                joined=guest.call('/api/v1/arena',{'action':'join','code':created['code'],'requestKey':f'synthetic-mixed-join-{index}'})
                host.call('/api/v1/arena',{'action':'accept','code':created['code'],'token':created['token']})
                rooms.append({'host':host,'guest':guest,'created':created,'joined':joined,'body':{'action':'state','code':created['code'],'token':created['token']}})
            time.sleep(3.1)
            def snapshot(*,fresh_game=False):
                school=operator.call('/__ops/sql-metrics',headers=auth)
                values={'school':warm.count(school),'_epochs':{'school':[school]},'_rpc':{}}
                if arm=='B':
                    if fresh_game:values.update(room={key:0 for key in values['school']},directory={key:0 for key in values['school']})
                    else:
                        query={'rooms':[{'key':'runtime-qa:duel:'+room['created']['gameClaim']['roomId'],'pool':room['created']['gameClaim']['sourcePool'],'code':room['created']['code']}for room in rooms]}
                        counters=operator.call('/__qa/game-counters',query)
                        values['_rpc']=counters['rpc']
                        for label,key in (('room','rooms'),('directory','directories')):
                            values[label]={field:sum(warm.count(item)[field]for item in counters[key])for field in values['school']}
                            values['_epochs'][label]=counters[key]
                return values
            def window(name,operation,*,fresh_game=False):
                if not fresh_game:
                    # Warm every participating object, including rooms idle
                    # during the previous four-room window. Cold/restart work
                    # is measured separately, with all of its SQL included.
                    for room in rooms:
                        assert room['host'].call('/api/v1/arena',room['body'])['status']=='playing'
                before=snapshot(fresh_game=fresh_game);started=time.perf_counter();latencies=operation();elapsed=time.perf_counter()-started;after=snapshot()
                for label,snapshots in before['_epochs'].items():
                    for index,(old,new)in enumerate(zip(snapshots,after['_epochs'][label])):
                        if warm.count(old)['execAttempts']==warm.count(new)['execAttempts']==0:continue
                        if old['measurementEpoch']!=new['measurementEpoch']:
                            diagnostic={'arm':arm,'window':name,'namespace':label,'objectIndex':index,'before':before,'after':after,'source':report['source']['sha256']}
                            (PROJECT/'docs/chat/sql-phase-c-rooms-20261230/ROOM-MIXED-EPOCH-RESET.json').write_text(json.dumps(diagnostic,indent=2),encoding='utf-8')
                            raise AssertionError('Counter epoch reset during '+name+':'+label+':'+str(index))
                namespaces={label:warm.difference(after[label],before[label])for label in after if not label.startswith('_')}
                total={key:sum(v[key]for v in namespaces.values())for key in namespaces['school']}
                assert all(value>=0 for value in total.values()),'Counter reset/negative delta'
                assert all(total[key]==0 for key in ('unknownRows','partialCursors','consumeErrors','execErrors')),total
                result={'name':name,'seconds':elapsed,'requests':{label:len(times)for label,times in latencies.items()},
                        'latencyMs':{label:warm.quantiles(times)for label,times in latencies.items()if times},'namespaces':namespaces,'total':total,
                        'gameServiceRpcCalls':{key:after['_rpc'].get(key,0)-before['_rpc'].get(key,0)for key in set(after['_rpc'])|set(before['_rpc'])}}
                arm_report['windows'].append(result);report['raw'].append({'arm':arm,'name':name,'latencyMs':latencies});print(json.dumps({'arm':arm,**result}),flush=True)
                (PROJECT/'docs/chat/sql-phase-c-rooms-20261230/ROOM-MIXED-BENCHMARK-RUNNING.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            def timed(client,path,body=None):
                start=time.perf_counter();value=client.call(path,body);return (time.perf_counter()-start)*1000,value
            def study_loop(count=SAMPLES):
                times=[]
                for _ in range(count):
                    elapsed,value=timed(study,'/api/v1/session?view=study');assert not value.get('error');times.append(elapsed)
                return times
            def game_loop(room):
                times=[]
                for _ in range(SAMPLES):
                    elapsed,value=timed(room['host'],'/api/v1/arena',room['body']);assert value['status']=='playing';times.append(elapsed)
                return times
            arm_report={'arm':arm,'windows':[]};report['arms'].append(arm_report)
            for room in rooms:assert room['host'].call('/api/v1/arena',room['body'])['status']=='playing'
            study_loop(3)
            window('study-alone',lambda:{'study':study_loop()})
            for count in (4,8):
                def mixed(count=count):
                    with ThreadPoolExecutor(max_workers=count+1)as pool:
                        studying=pool.submit(study_loop,SAMPLES*2);playing=[pool.submit(game_loop,room)for room in rooms[:count]]
                        return {'game':[t for future in playing for t in future.result()],'study':studying.result()}
                window('mixed-'+str(count)+'-rooms',mixed)
            def answers():
                def one(room):
                    elapsed,value=timed(room['host'],'/api/v1/arena',{**room['body'],'action':'answer','index':0,'answer':'wrong'})
                    assert value['battle']['answer']=='wrong';return elapsed
                with ThreadPoolExecutor(max_workers=ROOMS)as pool:return {'game':list(pool.map(one,rooms))}
            window('active-answer-eight-rooms',answers)
            window('idle-five-seconds',lambda:(time.sleep(5)or{}))
            worker.stop();worker.start()
            def cold():
                times=[]
                for room in rooms:
                    elapsed,value=timed(room['host'],'/api/v1/arena',room['body']);assert value['status']=='playing'and value['battle']['answer']=='wrong';times.append(elapsed)
                return {'first-room-read-after-restart':times}
            window('restart-first-reads',cold,fresh_game=True)
            for room in rooms:room['guest'].call('/api/v1/game-claim',{'action':'leave','claimId':room['joined']['gameClaim']['claimId']})
            arm_report['correctnessAndRestartPassed']=True
        finally:
            if worker:worker.stop()
    assert report['source']==warm.source_manifest(ROOT),'Source changed during measurement'
    report['passed']=True
    destination=PROJECT/'docs/chat/sql-phase-c-rooms-20261230'
    (destination/'ROOM-MIXED-BENCHMARK.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({'passed':True,'qaDirectory':str(Q),'arms':2}),flush=True)


if __name__=='__main__':main()
