"""A/A and A/B physical-SQL smoke benchmark, generated-only actual Workerd.

This is a serial warm Duel measurement, not a production or mixed-load SLO.
Both arms keep the same empty additive C schema; baseline application modules
are restored from f644 + the verified already-published WIP snapshot.
"""
import json
import hashlib
import math
import os
import secrets
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path
import test_room_account_runtime as harness
from test_runtime import LocalWorker,HTTPClient,fixture_database,transfer_payload,student_login
from build_rooms import build as build_rooms

ROOT,PROJECT,NODE,SDK=harness.ROOT,harness.PROJECT,harness.NODE,harness.SDK
Q=ROOT/'tmp_test'/('room-benchmark-'+str(int(time.time())))
Q.mkdir(parents=True)
harness.Q=Q
SAMPLES=100
FLAGS=('MAM_TOAN_SCHOOL_READ_V1','MAM_TOAN_BULK_F14','MAM_TOAN_IDLE_WORKERS_V1','MAM_TOAN_BOSS_BOARD_V1',
       'MAM_TOAN_ARENA_READ_BATCH_V1','MAM_TOAN_ARENA_CANDIDATES_V2','MAM_TOAN_PROGRESS_READ_BATCH_V1',
       'MAM_TOAN_REPORT_SNAPSHOT_V1','MAM_TOAN_SQL_RESULTLESS_V1','MAM_TOAN_ARENA_JOURNAL_V1',
       'MAM_TOAN_SQL_KNOWN_WRITERS_V1','MAM_TOAN_SQL_METRICS','MAM_TOAN_SQL_LIVE_CURSOR_V2')

GAME_QA='''from room_worker import GameRoom as ProductionRoom, RoomDirectory as ProductionDirectory, Default as ProductionDefault
import backend.arena as qa_arena
qa_arena.question_seconds=lambda grade,difficulty:600
from backend.room_protocol import packed
from backend.room_directory import waiting_key, invite_key
class GameRoom(ProductionRoom):
    async def qa_metrics(self):return packed(self.metrics.snapshot())
class RoomDirectory(ProductionDirectory):
    async def qa_metrics(self):return packed(self.metrics.snapshot())
class Default(ProductionDefault):
    async def qa_metrics(self,raw):
        import json,asyncio
        value=json.loads(raw)
        room=json.loads(str(await self.env.GAME_ROOMS.getByName(value['key']).qa_metrics()))
        keys=[waiting_key(self.env.TENANT_KEY,'duel',5,value['pool'],bucket)for bucket in range(16)]
        keys.append(invite_key(self.env.TENANT_KEY,'duel',value['code']))
        async def one(key):return json.loads(str(await self.env.ROOM_DIRECTORY.getByName(key).qa_metrics()))
        return packed({'room':room,'directories':await asyncio.gather(*(one(key)for key in keys))})
'''


def count(snapshot):
    fields=('rowsRead','rowsWritten','execAttempts','unknownRows','partialCursors','consumeErrors','execErrors')
    return {key:sum(row.get(key,0) for row in snapshot.get('series',{}).values()) for key in fields}


def difference(after,before):return {key:after[key]-before.get(key,0) for key in after}


def quantiles(values):
    ordered=sorted(values)
    return {label:ordered[max(0,math.ceil(len(ordered)*p)-1)] for label,p in (('p50',.5),('p95',.95),('p99',.99))}


def source_manifest(root):
    entries=[]
    for folder in ('backend','cloudflare','frontend','scripts'):
        for path in sorted((root/folder).rglob('*')):
            if path.is_file()and not path.is_symlink()and path.suffix in ('.py','.js','.mjs','.sql','.json','.jsonc','.cjs','.css','.html'):
                entries.append({'path':path.relative_to(root).as_posix(),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    return {'sha256':hashlib.sha256(json.dumps(entries,sort_keys=True).encode()).hexdigest(),'files':entries}


def main():
    report={'passed':False,'scope':'Synthetic serial warm Duel, actual loopback Workerd, per-request timings',
            'samplesPerWindow':SAMPLES,'flags':{flag:'1'for flag in FLAGS},'productionDataUsed':False,
            'librariesCopied':0,'additiveEmptySchemaSharedAcrossArms':True,'syntheticQuestionSeconds':600,'windows':[],
            'candidateSource':source_manifest(ROOT),'stagedSources':{}}
    raw=[]
    for arm in ('A','B'):
        worker=None
        folder=Q/arm;folder.mkdir()
        try:
            runtime=harness.stage_school(baseline=arm=='A')
            report['stagedSources'][arm]=source_manifest(runtime)
            entry=runtime/'backend_worker.py'
            entry.write_text(entry.read_text(encoding='utf-8')+'''
import backend.arena as qa_arena
qa_arena.question_seconds=lambda grade,difficulty:600
class Default(Default):
    async def fetch(self,request):
        from urllib.parse import urlsplit
        if urlsplit(request.url).path=='/__qa/game-counters':
            import json
            from workers import Response
            return Response.json(json.loads(str(await self.env.GAME_SERVICE.qa_metrics(await request.text()))))
        return await super().fetch(request)
''',encoding='utf-8')
            os.environ['FIVEBMATH_RUNTIME_SOURCE']=str(runtime)
            source,fixture,_=fixture_database(folder)
            with sqlite3.connect(source)as db:
                db.execute('CREATE TABLE group_games_qa_owner(label TEXT NOT NULL)')
                db.execute("INSERT INTO group_games_qa_owner VALUES('group-games-qa-new-synthetic-only')")
            payload,_=transfer_payload(source,folder)
            token=secrets.token_urlsafe(32)
            worker=LocalWorker(folder,19962,token,secrets.token_urlsafe(32))
            config_path=worker.project/'wrangler.jsonc'
            config=json.loads(config_path.read_text(encoding='utf-8'))
            config['vars'].update({flag:'1'for flag in FLAGS})
            config['vars'].update(ROOM_ROUTING_V1='1' if arm=='B' else '0',ROOM_NEW_GAMES_V1='duel' if arm=='B' else '')
            config['services']=[{'binding':'GAME_SERVICE','service':'fivebmath-room-benchmark-game-qa'}]
            config_path.write_text(json.dumps(config),encoding='utf-8')
            game=worker.project/'game';game.mkdir()
            staging=ROOT/'tmp_test'/('room-benchmark-game-'+arm)
            build_rooms(staging)
            shutil.copytree(staging,game/'runtime')
            (game/'runtime/game_qa.py').write_text(GAME_QA,encoding='utf-8')
            if os.name=='nt':subprocess.run([str(NODE),'-e',"require('node:fs').symlinkSync(process.argv[1],process.argv[2],'junction')",str(SDK.resolve()),str(game/'python_modules')],check=True)
            else:(game/'python_modules').symlink_to(SDK,target_is_directory=True)
            g=json.loads((ROOT/'cloudflare/wrangler-rooms.jsonc').read_text(encoding='utf-8'))
            g.update(name='fivebmath-room-benchmark-game-qa',main='runtime/game_qa.py',vars={'TENANT_KEY':'runtime-qa'},services=[{'binding':'AUTHORITY','service':config['name']}])
            g.pop('build',None)
            (game/'wrangler.jsonc').write_text(json.dumps(g),encoding='utf-8')
            worker.extra_configs=[game/'wrangler.jsonc']
            worker.start()
            operator=HTTPClient(worker.origin)
            auth={'Authorization':'Bearer '+token}
            operator.call('/__ops/import',payload,headers=auth)
            host,_=student_login(worker.origin,fixture['tuition'])
            guest,_=student_login(worker.origin,fixture['other'])
            one=host.call('/api/v1/arena',{'action':'quick','requestKey':'synthetic-benchmark-host'})
            two=guest.call('/api/v1/arena',{'action':'quick','requestKey':'synthetic-benchmark-guest'})
            assert one['code']==two['code']
            body={'action':'state','code':one['code'],'token':one['token']}
            time.sleep(3.1)
            for _ in range(10):assert host.call('/api/v1/arena',body)['status']=='playing'
            def snapshot():
                values={'school':count(operator.call('/__ops/sql-metrics',headers=auth))}
                if arm=='B':
                    game=operator.call('/__qa/game-counters',{'key':'runtime-qa:duel:'+one['gameClaim']['roomId'],'pool':one['gameClaim']['sourcePool'],'code':one['code']})
                    values['room']=count(game['room'])
                    fields=list(values['room'])
                    values['directory']={key:sum(count(item)[key]for item in game['directories'])for key in fields}
                return values
            for window in range(2):
                before=snapshot();times=[]
                for _ in range(SAMPLES):
                    started=time.perf_counter()
                    state=host.call('/api/v1/arena',body)
                    times.append((time.perf_counter()-started)*1000)
                    assert state['status']=='playing' and state['battle']['index']==0
                after=snapshot()
                namespaces={name:difference(after[name],before[name])for name in after}
                total={key:sum(counts[key]for counts in namespaces.values())for key in namespaces['school']}
                assert all(total[key]==0 for key in ('unknownRows','partialCursors','consumeErrors','execErrors')),total
                label=arm+str(window+1)
                report['windows'].append({'window':label,'requests':SAMPLES,'latencyMs':quantiles(times),
                                          'namespaces':namespaces,'total':total})
                raw.append({'window':label,'latencyMs':times})
                print(json.dumps(report['windows'][-1]),flush=True)
            guest.call('/api/v1/game-claim',{'action':'leave','claimId':two['gameClaim']['claimId']})
        finally:
            if worker:worker.stop()
    report['passed']=True
    assert report['candidateSource']==source_manifest(ROOT),'Source changed during benchmark'
    report['pooledPerRequestLatencyMs']={arm:quantiles([value for window in raw if window['window'].startswith(arm)for value in window['latencyMs']])for arm in ('A','B')}
    destination=PROJECT/'docs/chat/sql-phase-c-rooms-20261230'
    for name,value in (('ROOM-STATE-BENCHMARK-FINAL.json',report),('ROOM-STATE-BENCHMARK-FINAL-RAW.json',raw)):
        (destination/name).write_text(json.dumps(value,indent=2),encoding='utf-8')
    print(json.dumps({'passed':True,'qaDirectory':str(Q),'windows':len(report['windows'])}),flush=True)


if __name__=='__main__':main()
