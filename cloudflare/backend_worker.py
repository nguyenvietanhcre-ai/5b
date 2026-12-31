"""5BMath's same-origin API service; Pages serves the static site separately."""
import json
import os
import re
import sqlite3
from types import SimpleNamespace
from urllib.parse import urlsplit

from workers import DurableObject, Request, Response, WorkerEntrypoint

from backend.arena import Arena, ArenaError
from backend.platform_api import APIError
from backend.public_cache import CONTROL_PATH, owner_control, invalidates, response_headers as public_response_headers
from sqlite_storage import StorageDatabase
import crypto_compat
from backend.sql_metrics import scope as metric_scope, route as metric_route
import transfer
import clean_release
import core_import
import release_audit
import bounded_release_audit
import delta_release
import auth_mail_bridge
from release_bridge import website_request,bunny_transport,bunny_lifecycle,install_release,require_complete


def api_path(path):
    return path.startswith(('/api/v1/', '/api/staff/', '/api/local-pilot/', '/api/family/', '/api/trial/', '/api/website/')) or path in ('/api/health', '/api/grade', '/api/webhooks/sepay','/api/site-visibility/check',CONTROL_PATH,'/quan-tri/bao-tri/','/quan-tri/bao-tri')


async def bounded_body(request, limit):
    length = request.headers.get('Content-Length')
    if length is not None and (not re.fullmatch(r'[0-9]+', length) or int(length) > limit):
        raise APIError('Kích thước dữ liệu không hợp lệ.', 413)
    if request.body is None:
        return b''
    reader = request.body.getReader()
    data = bytearray()
    while True:
        part = await reader.read()
        if part.done:
            return bytes(data)
        if len(data) + part.value.byteLength > limit:
            await reader.cancel()
            raise APIError('Kích thước dữ liệu vượt giới hạn.', 413)
        data.extend(part.value.to_bytes())


def configure(env):
    os.environ['MAM_TOAN_SCHOOL_READ_V1']=getattr(env,'MAM_TOAN_SCHOOL_READ_V1','0')
    os.environ['MAM_TOAN_BULK_F14']=getattr(env,'MAM_TOAN_BULK_F14','0')
    os.environ['MAM_TOAN_IDLE_WORKERS_V1']=getattr(env,'MAM_TOAN_IDLE_WORKERS_V1','0')
    os.environ['MAM_TOAN_BOSS_BOARD_V1']=getattr(env,'MAM_TOAN_BOSS_BOARD_V1','0')
    # All bindings below are fixed per deployed Worker, never request data.
    os.environ['MAM_TOAN_PUBLIC_ORIGIN'] = env.PUBLIC_ORIGIN
    os.environ['MAM_TOAN_CLEAN_LIBRARY'] = getattr(env,'MAM_TOAN_CLEAN_LIBRARY','0')
    os.environ['MAM_TOAN_CURRICULUM_SAMPLES'] = getattr(env,'MAM_TOAN_CURRICULUM_SAMPLES','0')
    os.environ['MAM_TOAN_ARENA_READ_BATCH_V1'] = getattr(env,'MAM_TOAN_ARENA_READ_BATCH_V1','0')
    os.environ['MAM_TOAN_ARENA_CANDIDATES_V2'] = getattr(env,'MAM_TOAN_ARENA_CANDIDATES_V2','0')
    os.environ['MAM_TOAN_PROGRESS_READ_BATCH_V1'] = getattr(env,'MAM_TOAN_PROGRESS_READ_BATCH_V1','0')
    os.environ['MAM_TOAN_REPORT_SNAPSHOT_V1'] = getattr(env,'MAM_TOAN_REPORT_SNAPSHOT_V1','0')
    os.environ['MAM_TOAN_RESET_BASE_URL'] = env.PUBLIC_ORIGIN
    auth_mail_bridge.configure(env)
    from backend import ai_provider
    os.environ['OPENAI_API_KEY']=getattr(env,'OPENAI_API_KEY','')
    os.environ['MAM_TOAN_AI_PROVIDER']=getattr(env,'MAM_TOAN_AI_PROVIDER','disabled')
    os.environ['MAM_TOAN_AI_ENABLED']=getattr(env,'MAM_TOAN_AI_ENABLED','0')
    ai_provider.open_request=auth_mail_bridge.openai_urlopen
    bunny=getattr(env,'BUNNY_STREAM_CONFIG_JSON',None)
    if bunny is not None:os.environ['BUNNY_STREAM_CONFIG_JSON']=bunny
    for name in ('BANK_ID', 'BANK_ACCOUNT', 'BANK_NAME', 'SEPAY_ENABLED', 'SEPAY_WEBHOOK_SECRET'):
        value = getattr(env, 'MAM_TOAN_' + name, None)
        if value is not None:
            os.environ['MAM_TOAN_' + name] = value


class SchoolBackend(DurableObject):
    def __init__(self, ctx, env):
        self.ctx, self.env = ctx, env
        self.arena = Arena()
        self.database = StorageDatabase(ctx.storage, self.arena)
        self.database.resultless_enabled=getattr(env,'MAM_TOAN_SQL_RESULTLESS_V1','0')=='1'
        if getattr(env,'MAM_TOAN_ARENA_JOURNAL_V1','0')=='1':self.database.enable_room_journal()
        self.database.metrics.configure(enabled=getattr(env,"MAM_TOAN_SQL_METRICS","0")=="1",
                                        live_cursor=getattr(env,"MAM_TOAN_SQL_LIVE_CURSOR_V2","0")=="1")
        import bounded_public_metadata
        bounded_public_metadata.install()
        self.sgk_games = None
        from game_stream import GameStreams
        self.streams=GameStreams(self)
        self.ready = False
        self.clean_sealed = False
        self.delta_sealed = False
        self.learning = None
        self.demo_games = None
        self.trial_alarm_scheduled=False
        self.public_metadata_pending=True
        self.journey_pending=True
        self.ai_pending=False
        self.boss_alarm_active=False
        self.scheduler=None
        self.scheduler_enabled=getattr(env,'SCHEDULER_DUE_V1','0')=='1' and getattr(env,'QA_LEGACY_CONTRACT','0')!='1'
        if getattr(env,'DEMO_GAMES_ENABLED','false')=='true':
            from native_learning import CloudDemoGames
            self.demo_games = CloudDemoGames()

    def initialize(self):
        if not self.ready:
            if self.scheduler_enabled and self.scheduler is None:
                from background_scheduler import Scheduler
                self.scheduler=Scheduler(self.database.storage)
                self.scheduler.room_controls=getattr(self.env,'GAME_SERVICE',None)is not None
                self.database.atomic_transaction=self.scheduler.atomic
            from backend.platform_api import initialize_catalog
            self.database.initialize()
            # A cold isolate must not issue 35 ignored inserts on every start.
            # Check reference identities and the pinned signup-pool revision; the initializer
            # still fills genuinely missing rows without changing existing ones.
            def reference_catalog_ready():
                from backend.platform_api import MASCOT_NAMES
                expected=set(MASCOT_NAMES.values())
                with self.database.connect()as db:
                    names={r[0]for r in db.execute('SELECT name FROM mascots WHERE name IN(SELECT value FROM json_each(?))',(json.dumps(sorted(expected)),))}
                    levels={r[0]for r in db.execute('SELECT level FROM mascot_levels WHERE level BETWEEN 1 AND 15')}
                    from backend.signup_trial_pool import revision
                    pool=db.execute('SELECT revision FROM signup_trial_pool_state_v2 WHERE id=1').fetchone()
                return names==expected and levels==set(range(1,16))and bool(pool and pool[0]==revision())
            if not self.database.run(reference_catalog_ready):self.database.run(lambda: initialize_catalog(self.database))
            self.database.restore_arena()
            if getattr(self.env,'NATIVE_LEARNING_ENABLED','false')=='true':
                from native_learning import CloudLearning
                self.learning = CloudLearning(self.database)
                self.database.run(self.learning.path.initialize)
                from backend import platform_api as api
                from backend.content_retirement import activate,retired
                def retire_legacy_grade5():
                    with api.connect(self.database,True) as db:
                        if not retired(db,5):activate(db)
                self.database.run(retire_legacy_grade5)
            from backend.sgk_free_bank import attach_server
            sgk=SimpleNamespace(database_path=self.database)
            self.database.run(lambda:attach_server(sgk))
            self.sgk_games=getattr(sgk,'group_games',None)
            self.ready = True

    def clean_is_ready(self):
        if not self.clean_sealed:self.clean_sealed=clean_release.is_ready(self.database)
        return self.clean_sealed

    def delta_is_ready(self,identity):
        if not self.delta_sealed:self.delta_sealed=delta_release.ready(self.database,identity)
        return self.delta_sealed

    async def schedule_trial_cleanup(self):
        if getattr(self.env,'QA_LEGACY_CONTRACT','0')=='1':return
        if self.scheduler is not None:return
        active=bool(list(self.database.storage.sql.exec('SELECT 1 FROM boss_events WHERE settled=0 LIMIT 1')))
        if self.ai_pending or not self.trial_alarm_scheduled or active and not self.boss_alarm_active:
            import time
            await self.ctx.storage.setAlarm(int(time.time()*1000)+(1000 if self.ai_pending else 10000 if active or self.public_metadata_pending or self.journey_pending else 300000))
            self.trial_alarm_scheduled=True
            self.boss_alarm_active=active

    async def alarm(self):
        self.database.metrics.prepare_reader()
        with metric_scope(self.database.metrics,"job.alarm"):
            import cdnc_public_intake as sync
            intake_origin=sync.alarm_origin(self)
            self.stream_alarm_ready=False
            result=await self._alarm()
            if self.stream_alarm_ready:await self.streams.tick()
            await sync.background(self,intake_origin)
            return result

    async def _alarm(self):
        if str(self.ctx.id) != str(self.env.SCHOOLS.idFromName(self.env.TENANT_KEY)):
            return
        configure(self.env)
        delta_id=getattr(self.env,'RELEASE_DELTA_ID','')
        if delta_id and not self.delta_is_ready(delta_id):return
        if getattr(self.env,'MAM_TOAN_CLEAN_LIBRARY','0')=='1' and not self.clean_is_ready():
            return
        release_id=getattr(self.env,'RELEASE_ID','')
        if release_id and not release_audit.is_open(self.database,release_id):
            import time
            await self.ctx.storage.setAlarm(int(time.time()*1000)+30000)
            return
        self.initialize()
        self.stream_alarm_ready=True
        if self.scheduler is not None:
            await self.durable_alarm()
            return
        from backend import platform_api as api
        from backend.trial_experience import cleanup
        def expire():
            with api.connect(self.database,True) as db:
                db.defer_learning_flush=True
                cleanup(db)
                from backend.boss_events import _settle_due
                import time
                _settle_due(db,int(time.time()))
        self.database.run(expire)
        auth_mail_bridge.mail_tick(self.database)
        from backend import practice_ai
        practice_ai.step(self.database)
        with practice_ai.api.connect(self.database)as db:self.ai_pending=bool(db.execute("SELECT 1 FROM practice_ai_jobs WHERE state IN('queued','running') LIMIT 1").fetchone())
        # A policy edit must not regrade every learner in its HTTP transaction.
        # Drain at most one learner per alarm; the outbox survives eviction.
        from backend.student_skill_summary import flush
        def prepare_journey():
            with api.connect(self.database,True)as db:
                db.defer_learning_flush=True
                flush(db,limit=1)
                return bool(db.execute('SELECT 1 FROM student_journey_dirty LIMIT 1').fetchone())
        try:self.journey_pending=bool(self.database.transaction(prepare_journey).get('result'))
        except Exception as error:
            from js import console
            console.error(json.dumps(crypto_compat.safe_error_report(error),ensure_ascii=True))
            self.journey_pending=True
        # Persist one revision-bound source projection per tick. This survives
        # isolate eviction and never contains a learner's rights, wallet or work.
        from backend.public_metadata import warm
        try:self.public_metadata_pending=bool(self.database.transaction(lambda:warm(self.database,grades=(5,1,2,3,4),limit=1)).get('result'))
        except Exception as error:
            from js import console
            console.error(json.dumps(crypto_compat.safe_error_report(error),ensure_ascii=True))
            self.public_metadata_pending=False
        self.trial_alarm_scheduled=False
        await self.schedule_trial_cleanup()

    async def durable_alarm(self):
        from backend import platform_api as api
        scheduler=self.scheduler
        if scheduler.room_controls:
            from room_account_bridge import reconcile
            await reconcile(self)
        from backend import history_index
        with metric_scope(self.database.metrics,"job.history"):
            with api.connect(self.database)as db:
                history_due=db.execute('SELECT next_due_ms FROM practice_history_work_v2 WHERE id=1').fetchone()[0]
            if history_due is not None and history_due<=scheduler.clock():
                try:
                    def prepare_history():
                        with api.connect(self.database,True)as db:history_index.tick(db,limit=4)
                    self.database.transaction(prepare_history)
                except Exception as error:
                    from js import console
                    console.error(json.dumps({'schedulerJob':'history','error':type(error).__name__}))
                    def postpone_history():
                        with api.connect(self.database,True)as db:
                            db.execute('UPDATE practice_history_work_v2 SET next_due_ms=? WHERE id=1',(scheduler.clock()+10000,))
                    self.database.transaction(postpone_history)
        for job in scheduler.due_jobs():
            with metric_scope(self.database.metrics,"job."+job):
                revision=self.database.transaction(lambda:scheduler.claim(job)).get('result')
                if revision is None:continue
                result=True;failed=False
                try:
                    if job=='boss':
                        from backend.boss_events import _settle_due
                        def settle():
                            with api.connect(self.database,True)as db:
                                db.defer_learning_flush=True
                                import time
                                _settle_due(db,int(time.time()))
                        self.database.run(settle)
                    elif job=='trial':
                        from backend.trial_experience import cleanup
                        def expire():
                            with api.connect(self.database,True)as db:
                                db.defer_learning_flush=True;cleanup(db)
                        self.database.run(expire)
                    elif job=='journey':
                        from backend.student_skill_summary import flush
                        def prepare():
                            with api.connect(self.database,True)as db:
                                db.defer_learning_flush=True;flush(db,limit=1)
                        self.database.transaction(prepare)
                    elif job=='metadata':
                        from backend.public_metadata import warm
                        result=bool(self.database.transaction(lambda:warm(self.database,grades=(5,1,2,3,4),limit=1)).get('result'))
                    elif job=='mail':result=bool(auth_mail_bridge.mail_tick(self.database))
                    elif job=='ai':
                        from backend import practice_ai
                        result=bool(practice_ai.step(self.database))
                except Exception as error:
                    failed=True
                    from js import console
                    console.error(json.dumps({'schedulerJob':job,'error':type(error).__name__}))
                self.database.transaction(lambda:scheduler.finish(job,revision,result,failed))
        from backend.sql_metrics import CURRENT
        telemetry=CURRENT.get()
        async def arm(_txn):
            token=CURRENT.set(telemetry)
            try:await scheduler.arm()
            finally:CURRENT.reset(token)
        await self.ctx.storage.transaction(arm)

    async def fetch(self, request):
        path=urlsplit(request.url).path
        control=owner_control(self)
        if path==CONTROL_PATH and str(request.method) in ('GET','HEAD'):
            # The first probe uses the complete release/maintenance gate. Warm
            # probes read only this DO owner's memory, with zero SQL/storage IO.
            for _ in range(3):
                version=control.version
                if control.open_version!=version:
                    target=urlsplit(request.url)._replace(path='/api/site-visibility/check',query='').geturl()
                    probe=await self.fetch(Request(target,method='GET'))
                    if probe.status!=204:return probe
                    if control.version!=version:continue
                    control.open_version=version
                return Response.json({'version':version},headers={'Cache-Control':'no-store'})
            return Response.json({'error':'Public content is updating.'},status=503,headers={'Cache-Control':'no-store'})
        reset=invalidates(str(request.method),path) and path!='/__ops/cdnc-intake'
        response=None
        self.database.metrics.prepare_reader()
        try:
            with metric_scope(self.database.metrics,metric_route(path)):
                response=await self._fetch(request)
                if response.status>=400:
                    from backend.sql_metrics import label_for,safe_add
                    safe_add(self.database.metrics,label_for(self.database.metrics),httpErrors=1)
                return response
        finally:
            if reset and response is not None and 200<=response.status<400:control.invalidate()

    async def _fetch(self, request):
        path = urlsplit(request.url).path
        method = str(request.method)
        try:
            configure(self.env)
            if path=='/__ops/school-paper-pool':
                transfer.authorize(self.env,request.headers,importing=False)
                if method!='POST':raise APIError('Pool preparation requires POST.',405)
                if str(self.ctx.id)!=str(self.env.SCHOOLS.idFromName(self.env.TENANT_KEY)):raise APIError('Pool tenant mismatch.',409)
                body=json.loads(await bounded_body(request,128))
                if not isinstance(body,dict)or set(body)!={'action'}or body['action']not in('step','status'):raise APIError('Invalid pool action.')
                from backend import school_paper_pool as pool
                made=self.database.transaction(lambda:pool.warm(self.database,limit=1))['result']if body['action']=='step'else 0
                def read():
                    with self.database.connect()as db:
                        db.execute('PRAGMA query_only=ON');db.execute('BEGIN');return pool.status(db)
                return Response.json({'made':made,**self.database.run(read)},headers={'Cache-Control':'no-store'})
            if path=='/__ops/export-selection-index':
                transfer.authorize(self.env,request.headers,importing=False)
                if method!='POST':raise APIError('Index preparation requires POST.',405)
                if str(self.ctx.id)!=str(self.env.SCHOOLS.idFromName(self.env.TENANT_KEY)):raise APIError('Index tenant mismatch.',409)
                body=json.loads(await bounded_body(request,256))
                if not isinstance(body,dict)or set(body)not in({'grade'},{'grade','prime'})or type(body['grade'])is not int or body['grade']not in range(1,6)or type(body.get('prime',False))is not bool:raise APIError('Invalid index grade.')
                from backend.export_selection_index import step
                from sqlite_storage import Connection
                if body.get('prime'):
                    def load():
                        from backend import export_selection_index as ix
                        with self.database.connect()as db:
                            db.execute('PRAGMA query_only=ON');db.execute('BEGIN');value=ix.get(db,body['grade'])
                            return {'ready':value is not None,'grade':body['grade'],'versions':len(value['infos'])if value is not None else 0,'cacheBytes':ix._bytes}
                    payload=self.database.run(load)
                else:payload=self.database.transaction(lambda:step(Connection(self.database),body['grade'])).get('result')
                return Response.json(payload,headers={'Cache-Control':'no-store'})
            if path=='/__ops/cdnc-intake':
                transfer.authorize(self.env,request.headers,importing=False)
                if method!='POST':raise APIError('Content control requires POST.',405)
                if str(self.ctx.id)!=str(self.env.SCHOOLS.idFromName(self.env.TENANT_KEY)):
                    raise APIError('Content synchronization tenant mismatch.',409)
                import cdnc_public_intake as sync
                payload=sync.dispatch(self.database,json.loads(await bounded_body(request,1024*1024)))
                if payload.get('nextWake'):await sync.arm(self,int(payload['nextWake']))
                return Response.json(payload,headers={'Cache-Control':'no-store'})
            if path=='/__ops/content-release':
                transfer.authorize(self.env,request.headers,importing=False)
                if method!='POST':raise APIError('Content control requires POST.',405)
                if str(self.ctx.id)!=str(self.env.SCHOOLS.idFromName(self.env.TENANT_KEY)):
                    raise APIError('Content release tenant mismatch.',409)
                release_id=getattr(self.env,'RELEASE_ID','')
                if not release_id or release_audit.is_open(self.database,release_id):
                    raise APIError('Content release requires the application gate closed.',409)
                from content_release import dispatch as content_control
                payload=content_control(self.database,getattr(self.env,'MAM_TOAN_CONTENT_RELEASE_ID',''),await bounded_body(request,1024*1024))
                return Response.json(payload,headers={'Cache-Control':'no-store'})
            if path.startswith('/__ops/'):
                transfer.authorize(self.env, request.headers, importing=method == 'POST')
                release_id=getattr(self.env,'RELEASE_ID','')
                if path.startswith('/__ops/delta-') and (delta_release.MANIFEST is None or getattr(self.env,'RELEASE_DELTA_ID','')!=delta_release.MANIFEST['id']):
                    raise APIError('This tenant is not locked for the staged release.',409)
                if path=='/__ops/sql-metrics' and method=='GET':
                    return Response.json(self.database.metrics.snapshot(),headers={'Cache-Control':'no-store'})
                if path in('/__ops/journey-pause','/__ops/journey-resume')and method=='POST':
                    body=json.loads(await bounded_body(request,256))
                    control='pause'if path.endswith('-pause')else'resume'
                    if body!={control:True}or type(body.get(control))is not bool:raise APIError('Invalid journey control.',400)
                    from journey_release import pause,resume
                    payload=(pause if control=='pause'else resume)(self.database)
                elif path=='/__ops/game-results-disable'and method=='POST':
                    body=json.loads(await bounded_body(request,256))
                    if body!={'disable':True}or type(body.get('disable'))is not bool:raise APIError('Invalid game reader control.',400)
                    from backend import group_game_results
                    from sqlite_storage import Connection
                    if not group_game_results.available(Connection(self.database)):raise APIError('Game result model is absent.',409)
                    payload=self.database.transaction(lambda:group_game_results.disable(Connection(self.database))).get('result')
                elif path == '/__ops/core-progress' and method == 'GET':
                    payload=core_import.progress(self.database)
                elif path == '/__ops/delta-state' and method == 'GET':
                    payload=delta_release.state(self.database)
                elif path == '/__ops/delta-begin' and method == 'POST':
                    payload=delta_release.begin(self.database)
                elif path == '/__ops/delta-segment' and method == 'POST':
                    payload=delta_release.apply(self.database,await bounded_body(request,3*1024*1024))
                elif path == '/__ops/delta-batch' and method == 'POST':
                    import base64
                    raw=await bounded_body(request,3*1024*1024)
                    if request.headers.get('Content-Encoding','')=='gzip' and raw.startswith(b'\x1f\x8b'):
                        import gzip,io
                        with gzip.GzipFile(fileobj=io.BytesIO(raw))as compressed:raw=compressed.read(3*1024*1024+1)
                        if len(raw)>3*1024*1024:raise APIError('Release batch exceeds bound.',413)
                    batch=json.loads(raw)
                    if not isinstance(batch,list)or not 1<=len(batch)<=8:raise APIError('Invalid release batch.')
                    written=0;changed=0
                    for segment in batch:
                        payload=delta_release.apply(self.database,base64.b64decode(segment,validate=True))
                        written+=payload.get('written',0);changed+=payload.get('changedRows',0)
                    payload={**payload,'written':written,'changedRows':changed}
                elif path == '/__ops/delta-audit' and method == 'GET':
                    from urllib.parse import parse_qs
                    names=parse_qs(urlsplit(request.url).query).get('table',[])
                    if len(names)!=1:raise APIError('One release table is required.')
                    payload=delta_release.audit(self.database,names[0])
                elif path == '/__ops/delta-audits' and method == 'POST':
                    names=json.loads(await bounded_body(request,4096))
                    if not isinstance(names,list)or not 1<=len(names)<=8:raise APIError('Invalid audit batch.')
                    payload=[delta_release.audit(self.database,name)for name in names]
                elif path == '/__ops/delta-finalize' and method == 'POST':
                    payload=delta_release.finalize(self.database)
                    self.delta_sealed=True
                elif path == '/__ops/delta-archive' and method == 'POST':
                    payload=delta_release.archive(self.database,json.loads(await bounded_body(request,2*1024*1024)))
                elif path == '/__ops/core-audit' and method == 'GET':
                    from urllib.parse import parse_qs
                    names=parse_qs(urlsplit(request.url).query).get('table',[])
                    if len(names)!=1:raise APIError('One table is required.')
                    payload=core_import.audit(self.database,names[0])
                elif path == '/__ops/core-segment' and method == 'POST':
                    payload=core_import.apply(self.database,await bounded_body(request,3*1024*1024))
                elif path == '/__ops/source-chunks' and method == 'POST':
                    payload=clean_release.chunks(self.database,json.loads(await bounded_body(request,4*1024*1024)))
                elif path == '/__ops/clean-finalize' and method == 'POST':
                    payload=clean_release.finalize(self.database,json.loads(await bounded_body(request,4096)))
                elif path == '/__ops/source-check' and method == 'GET':
                    from urllib.parse import parse_qs
                    names=parse_qs(urlsplit(request.url).query).get('name',[])
                    if not 1<=len(names)<=8:raise APIError('Invalid source check.')
                    payload={'sources':[]}
                    for name in names:
                        file=clean_release.MANIFEST['files'].get(name)
                        if not file:raise APIError('Unknown source.')
                        raw=clean_release.source_file(self.database,name,file['sha256'])
                        payload['sources'].append({'name':name,'bytes':len(raw),'sha256':file['sha256']})
                elif path == '/__ops/source-progress' and method == 'GET':
                    payload={'chunks':[dict(r) for r in self.database.storage.sql.exec('SELECT name,part,sha256 FROM school_source_chunks')] if clean_release.exists(self.database) else []}
                elif path=='/__ops/sql-release-baseline' and method=='POST':
                    payload=json.loads(await bounded_body(request,4096))
                    if not release_id or payload!={'releaseId':release_id}:raise APIError('Release identity mismatch.',409)
                    if getattr(self.env,'NATIVE_LEARNING_ENABLED','false')!='false':raise APIError('Unexpected native learning configuration.',409)
                    delta_id=getattr(self.env,'RELEASE_DELTA_ID','')
                    if not self.clean_is_ready()or not delta_id or not self.delta_is_ready(delta_id):raise APIError('Existing source seals are incomplete.',409)
                    bookmark=None
                    if not release_audit.get(self.database,release_id):
                        try:bookmark=await self.ctx.storage.getCurrentBookmark()
                        except Exception as error:
                            if not any(message in str(error).lower()for message in('not implemented','not supported','local mode')):raise
                    payload=bounded_release_audit.begin(self.database,release_id,bookmark)
                elif path in('/__ops/sql-release-migrate','/__ops/sql-release-prepare','/__ops/sql-release-journey','/__ops/sql-release-source','/__ops/sql-release-identity','/__ops/sql-release-finalize','/__ops/sql-release-history','/__ops/sql-release-history-audit','/__ops/sql-release-history-activate','/__ops/sql-release-games','/__ops/sql-release-games-activate','/__ops/sql-release-games-audit','/__ops/sql-release-journey-v3','/__ops/sql-release-journey-v3-audit','/__ops/sql-release-journey-v3-activate','/__ops/sql-release-journey-v3-rollback','/__ops/sql-release-journey-v3-rollback-audit','/__ops/sql-release-journey-v3-rollback-activate') and method=='POST':
                    payload=json.loads(await bounded_body(request,4096))
                    expected={'releaseId','grade'}if path.endswith('-prepare')else{'releaseId'}
                    if not isinstance(payload,dict)or set(payload)!=expected or not release_id or payload['releaseId']!=release_id:raise APIError('Release identity mismatch.',409)
                    bounded_release_audit.require_complete(self.database,release_id)
                    if getattr(self.env,'NATIVE_LEARNING_ENABLED','false')!='false':raise APIError('Unexpected native learning configuration.',409)
                    delta_id=getattr(self.env,'RELEASE_DELTA_ID','')
                    if not self.clean_is_ready()or not delta_id or not self.delta_is_ready(delta_id):raise APIError('Existing source seals are incomplete.',409)
                    self.initialize()
                    if path.endswith('-prepare'):
                        grade=payload['grade']
                        if type(grade)is not int or grade not in range(1,6):raise APIError('Invalid preparation grade.')
                        from backend.public_metadata import warm
                        payload={'made':self.database.transaction(lambda:warm(self.database,grades=(grade,),limit=1)).get('result'),'grade':grade}
                    elif path.endswith('-journey'):
                        from backend import platform_api as api
                        from backend.student_skill_summary import flush
                        def prepare_one_learner():
                            with api.connect(self.database,True)as db:
                                db.defer_learning_flush=True
                                # Never submit an overdue assessment as a side
                                # effect of a locked code deployment.
                                flush(db,limit=1,finalize_due=False)
                                return db.execute('SELECT count(DISTINCT student_id)FROM student_journey_dirty').fetchone()[0]
                        payload={'remainingLearners':self.database.transaction(prepare_one_learner).get('result')}
                    elif path.endswith('-journey-v3-rollback'):
                        from journey_release import rollback_prepare
                        payload=rollback_prepare(self.database,release_id)
                    elif path.endswith('-journey-v3-rollback-audit'):
                        payload=bounded_release_audit.compare(self.database,release_id,scope='journey-rollback-v3')
                    elif path.endswith('-journey-v3-rollback-activate'):
                        from journey_release import rollback_activate
                        payload=rollback_activate(self.database,release_id)
                    elif path.endswith('-journey-v3'):
                        from journey_release import prepare
                        payload=prepare(self.database,release_id)
                    elif path.endswith('-journey-v3-audit'):
                        payload=bounded_release_audit.compare(self.database,release_id,scope='journey-v3')
                    elif path.endswith('-journey-v3-activate'):
                        from journey_release import activate
                        payload=activate(self.database,release_id)
                    elif path.endswith('-history'):
                        from history_release import prepare
                        payload=prepare(self.database,release_id)
                    elif path.endswith('-history-audit'):
                        payload=bounded_release_audit.compare(self.database,release_id,scope='history-v2')
                    elif path.endswith('-history-activate'):
                        from history_release import activate
                        payload=activate(self.database,release_id)
                    elif path.endswith('-games'):
                        from game_results_release import prepare
                        payload=prepare(self.database,release_id)
                    elif path.endswith('-games-activate'):
                        from game_results_release import activate
                        payload=activate(self.database,release_id)
                    elif path.endswith('-games-audit'):
                        payload=bounded_release_audit.compare(self.database,release_id,scope='games-v1')
                    elif path.endswith('-identity'):
                        from identity_diagnostics import check
                        payload=self.database.transaction(lambda:check(self.database)).get('result')
                    elif path.endswith('-source'):payload=release_audit.verify_source_batch(self.database,release_id)
                    elif path.endswith('-finalize'):payload=bounded_release_audit.finalize(self.database,release_id)
                    else:payload={'migrated':True,'releaseId':release_id}
                elif path=='/__ops/sql-release-audit' and method=='GET':
                    payload=bounded_release_audit.compare(self.database,release_id)
                elif path == '/__ops/release-begin' and method == 'POST':
                    raw=await bounded_body(request,4096)
                    if json.loads(raw)!={'releaseId':release_id}:raise APIError('Release identity mismatch.',409)
                    payload=release_audit.begin(self.database,release_id)
                elif path == '/__ops/release-audit' and method == 'GET':
                    payload=release_audit.compare(self.database,release_id)
                elif path == '/__ops/release-finalize' and method == 'POST':
                    raw=await bounded_body(request,4096)
                    if json.loads(raw)!={'releaseId':release_id}:raise APIError('Release identity mismatch.',409)
                    require_complete(self.database)
                    payload=release_audit.finalize(self.database,release_id)
                elif path == '/__ops/status' and method == 'GET':
                    payload = {**transfer.status(self.database),'cleanRelease':clean_release.state(self.database)}
                elif path == '/__ops/export' and method == 'GET':
                    payload = transfer.export_data(self.database)
                elif path == '/__ops/import' and method == 'POST':
                    raw = await bounded_body(request, transfer.MAX_TRANSFER)
                    if not 0 < len(raw) <= transfer.MAX_TRANSFER:
                        raise APIError('Tệp chuyển dữ liệu vượt giới hạn 16 MiB.', 413)
                    data=json.loads(raw)
                    expected=getattr(self.env,'CLEAN_TRANSFER_SHA256','')
                    clean=getattr(self.env,'MAM_TOAN_CLEAN_LIBRARY','0')=='1'
                    if clean and (not expected or data.get('transferSha256')!=expected):raise APIError('Unexpected clean source.',409)
                    if clean and clean_release.exists(self.database):raise APIError('Already imported.',409)
                    payload = transfer.import_data(self.database, data)
                    if clean:clean_release.begin(self.database,expected)
                    self.ready = False
                    self.learning = None
                elif path == '/__ops/release-content' and method == 'POST':
                    if release_id and not release_audit.get(self.database,release_id):raise APIError('Record the tenant baseline before migration.',409)
                    self.initialize()
                    raw=await bounded_body(request,4096)
                    payload=install_release(self.database,self.learning,json.loads(raw))
                    self.learning=None
                    self.ready=False
                else:
                    raise APIError('API không tồn tại.', 404)
                return Response.json(payload, headers={'Cache-Control': 'no-store'})
            if not api_path(path):
                raise APIError('API không tồn tại.', 404)
            from backend import site_visibility as visibility
            # The recovery HTML is self-contained and must remain reachable
            # even if release storage or the learning subsystem is unavailable.
            if path in (visibility.PORTAL,visibility.PORTAL.rstrip('/')) and method in ('GET','HEAD'):
                return Response(visibility.page(True) if method=='GET' else b'',status=200,headers=visibility.headers(True))
            recovery=path in visibility.RECOVERY
            release_id=getattr(self.env,'RELEASE_ID','')
            if release_id and path!='/api/health' and not recovery and not release_audit.is_open(self.database,release_id):
                return Response('Bản cập nhật đang được kiểm tra. Vui lòng quay lại sau ít phút.',status=503,headers={'Cache-Control':'no-store','Retry-After':'30','X-5BMath-Maintenance':'1'})
            pending_import = (getattr(self.env,'MAM_TOAN_CLEAN_LIBRARY','0')=='1' and not self.clean_is_ready()) or (getattr(self.env, 'TRANSFER_ENABLED', 'false') == 'true' and not transfer.has_user_tables(self.database))
            delta_id=getattr(self.env,'RELEASE_DELTA_ID','')
            if delta_id and not self.delta_is_ready(delta_id):pending_import=True
            if path == '/api/health' and method == 'GET':
                if self.scheduler_enabled and not pending_import and (not release_id or release_audit.is_open(self.database,release_id)):
                    self.initialize()
                return Response.json({'status': 'ok', 'ready': not pending_import and (not release_id or release_audit.is_open(self.database,release_id)),
                                      'backend': 'python-durable-object-sqlite'}, headers={'Cache-Control': 'no-store'})
            if pending_import:
                raise APIError('Hệ thống đang chuyển dữ liệu. Vui lòng quay lại sau.', 503)
            if recovery:
                self.database.initialize()
            else:
                self.initialize()
                await self.schedule_trial_cleanup()
            if not visibility.exempt(method,path) and self.database.run(lambda:visibility.read(self.database))['hidden']:
                return Response(visibility.page() if method!='HEAD' else b'',status=503,headers=visibility.headers())
            if path=='/api/v1/games/live' and getattr(self.env,'GAME_PUSH_V1','0')=='1':
                return await self.streams.upgrade(request)
            if path=='/api/site-visibility/check' and method in ('GET','HEAD'):
                return Response(None,status=204,headers={'Cache-Control':'no-store'})
            crypto_compat.install()
            body = None
            raw = b''
            if method == 'POST':
                if request.headers.get('Content-Type', '').split(';')[0].strip().lower() != 'application/json':
                    raise APIError('Use application/json', 415)
                limit = 32768 if path.startswith(('/api/family/','/api/trial/')) else 262144 if path.startswith(('/api/staff/','/api/website/admin/')) else 16384
                if path in ('/api/staff/lessons','/api/staff/native-lessons'):limit=8*1024*1024
                if re.fullmatch(r'/api/v1/school-exams/attempts/[a-f0-9]{32}/attachments',path)or re.fullmatch(r'/api/v1/practice-ai/exams/\d+/files',path)or re.fullmatch(r'/api/v1/practice-ai/jobs/[a-f0-9]{32}/repair',path):limit=3*1024*1024
                if re.fullmatch(r'/api/v1/exams/\d+/answers',path)or re.fullmatch(r'/api/v1/practice-ai/jobs/[a-f0-9]{32}/confirm',path):limit=128*1024
                if re.fullmatch(r'/api/v1/school-exams/attempts/[a-f0-9]{32}/(?:answers|save|submit)',path):limit=512*1024
                if re.fullmatch(r'/api/v1/school-exams/attempts/[a-f0-9]{32}/scratch',path):limit=1048576+2048
                if re.fullmatch(r'/api/v1/(?:exams/[0-9]+|school-exams/attempts/[a-f0-9]{32})/scratch/beacon',path):limit=60000
                if re.fullmatch(r'/api/(?:v1|local-pilot)/exams/\d+/scratch',path):limit=1048576+2048
                if re.fullmatch(r'/api/v1/classes/\d+/assignments/\d+/submissions', path):
                    limit = 4 * ((10 * 1024 * 1024 + 2) // 3) + 2048
                raw = await bounded_body(request, limit)
                if not 0 < len(raw) <= limit:
                    raise APIError('Invalid body', 413)
                if path != '/api/webhooks/sepay':
                    body = json.loads(raw, parse_constant=lambda value: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
                    if not isinstance(body, dict):
                        raise APIError('Dữ liệu gửi lên không hợp lệ.')
            elif method != 'GET':
                raise APIError('API không tồn tại.', 404)
            headers = request.headers
            if headers.get_all('Host'):
                del headers['Host']
            headers['Host'] = urlsplit(request.url).netloc
            handler = SimpleNamespace(server=SimpleNamespace(database_path=self.database, review_upgrades=False, arena=self.arena),
                                      headers=headers, path=urlsplit(request.url).path + ('?' + urlsplit(request.url).query if urlsplit(request.url).query else ''),
                                      api_headers={}, client_address=(headers.get('X-5BMath-Client-IP', 'unknown'), 0))
            handler.server.server_port = urlsplit(request.url).port or (443 if request.url.startswith('https:') else 80)
            handler.server.local_pilot_ports = {handler.server.server_port}
            handler.server.local_pilot = self.learning
            handler.server.cloud_learning_provider = self.learning
            handler.server.cloud_pdf_enabled = True
            handler.server.local_test_games = self.demo_games
            handler.server.cloud_demo_games = self.demo_games
            handler.server.cloud_paid_credits_enabled = self.learning is not None
            handler.server.bunny_stream_transport = bunny_transport
            handler.server.bunny_upload_lifecycle = bunny_lifecycle
            handler.server.google_flow_lifecycle = auth_mail_bridge.google_lifecycle
            handler.command=method
            handler.server.native_python_backend = True
            handler.server.clean_library = True
            handler.server.group_games = self.sgk_games
            handler.server.school_exam_backend = True
            handler.server.real_accounts = True
            handler.server.family_registration_enabled = getattr(self.env,'QA_LEGACY_CONTRACT','0')!='1'
            handler.server.website_readiness_enabled = getattr(self.env,'QA_LEGACY_CONTRACT','0')!='1'
            if method=='GET' and path=='/api/family/google/callback':
                from backend.family_google import callback as google_callback
                handler.respond=lambda status,body,content_type:None
                def callback():
                    google_callback(handler)
                    return {},303
            elif path.startswith('/api/family/'):
                from backend.family_accounts import request as family_request
                callback=lambda:family_request(handler,method,path,body)
            elif path.startswith('/api/trial/'):
                from backend.trial_experience import route as trial_request
                callback=lambda:trial_request(handler,method,path,body)
            elif path.startswith('/api/website/'):
                callback=lambda:website_request(handler,method,path,body)
            elif path.startswith('/api/staff/question-access'):
                from backend.question_access import request as question_request
                callback=lambda:question_request(handler,method,path,body)
            elif path.startswith('/api/local-pilot/'):
                if self.learning is None:raise APIError('Kho học tập chưa được cấu hình.',503)
                from urllib.parse import parse_qs
                from backend.system_settings import require_feature
                route = path[len('/api/local-pilot/'):]
                callback = lambda: (self.learning.request(handler,method,route,body,parse_qs(urlsplit(request.url).query)),200)
            elif path == '/api/webhooks/sepay':
                from backend.payments import receive_webhook
                for name in ('X-SePay-Timestamp', 'X-SePay-Signature'):
                    if len(headers.get_all(name, [])) != 1:
                        raise APIError('Invalid webhook authentication', 401)
                callback = lambda: receive_webhook(self.database, headers, raw)
            elif path.startswith('/api/staff/'):
                from backend.staff_api import dispatch
                callback = lambda: dispatch(handler, method, path, body)
            else:
                from backend.platform_api import dispatch
                callback = lambda: dispatch(handler, method, path, body)
            from request_policy import known_writer
            declared=getattr(self.env,'MAM_TOAN_SQL_KNOWN_WRITERS_V1','0')=='1'and known_writer(method,path)
            from room_account_bridge import dispatch as room_dispatch
            isolated = await room_dispatch(self,handler,method,path,body)
            payload, status = isolated if isolated is not None else self.database.run(callback,known_writer=declared)
            if isolated is None and getattr(self.env,'GAME_PUSH_V1','0')=='1':await self.streams.after(method,path,body,payload)
            from backend.practice_ai import complete_request
            payload,status=complete_request(handler,method,path,payload,status)
            if self.scheduler is None and isinstance(payload,dict)and (payload.get('exam',{}).get('aiAssessment',{}).get('state')=='grading' or payload.get('accepted')):
                self.ai_pending=True
                await self.schedule_trial_cleanup()
            if self.scheduler is None and path=='/api/family/password/reset/request' and method=='POST' and status<400:
                import time
                await self.ctx.storage.setAlarm(int(time.time()*1000)+1000)
            if isinstance(payload,dict) and 'authenticated' in payload:payload['localPilotEnabled']=self.learning is not None
            response_headers = {**handler.api_headers, 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
            if not urlsplit(request.url).query and not handler.api_headers.get('Set-Cookie'):
                response_headers.update(public_response_headers(request.headers,path,status))
            if isinstance(payload,dict) and isinstance(payload.get('_lesson_binary'),bytes):
                from urllib.parse import quote
                return Response(payload['_lesson_binary'],status=status,headers={**response_headers,'Content-Type':payload['mime'],'Content-Disposition':'attachment; filename="lesson-material.pdf"; filename*=UTF-8'''+quote(payload['filename'],safe=''),'Content-Security-Policy':"sandbox; default-src 'none'"})
            if isinstance(payload,dict) and isinstance(payload.get('_local_binary'),bytes):
                return Response(payload['_local_binary'],status=status,headers={**response_headers,'Content-Type':payload['mime'],'Content-Security-Policy':"sandbox; default-src 'none'"})
            if isinstance(payload, dict) and isinstance(payload.get('_binary'), bytes):
                response_headers.update({'Content-Type': payload['contentType'], 'Content-Disposition': payload['disposition'],
                                         'Content-Security-Policy': "sandbox; default-src 'none'"})
                return Response(payload['_binary'], status=status, headers=response_headers)
            return Response.json(payload, status=status, headers=response_headers)
        except (APIError, ArenaError) as error:
            payload = {'error': str(error)}
            if getattr(error, 'arenaDiscipline', None):
                payload['arenaDiscipline'] = error.arenaDiscipline
            if getattr(error,'familyAccessChanged',False):payload['familyAccessChanged']=True
            if isinstance(getattr(error,'code',None),str):payload['code']=error.code
            if getattr(error,'allocation',None) is not None:payload.update(reconfirm=True,allocation=error.allocation)
            for key in ('gameClaim','gameConflicts'):
                if hasattr(error,key):payload[key]=getattr(error,key)
            return Response.json(payload, status=error.status, headers={'Cache-Control': 'no-store'})
        except (ValueError, UnicodeError, TypeError, RecursionError):
            return Response.json({'error': 'Dữ liệu gửi lên không hợp lệ.'}, status=400, headers={'Cache-Control': 'no-store'})
        except sqlite3.Error as error:
            from js import console
            console.error(json.dumps(crypto_compat.safe_error_report(error), ensure_ascii=True))
            return Response.json({'error': 'Chưa thể lưu dữ liệu. Em hãy thử lại.'}, status=503, headers={'Cache-Control': 'no-store'})
        except Exception as error:
            from js import console
            console.error(json.dumps(crypto_compat.safe_error_report(error), ensure_ascii=True))
            return Response.json({'error': 'Chưa thể xử lý yêu cầu. Em hãy thử lại.'}, status=503, headers={'Cache-Control': 'no-store'})


    async def room_authorize(self,raw):
        configure(self.env)
        self.initialize()
        from room_account_bridge import authorize
        return await authorize(self,raw)

    async def room_settle(self,raw):
        configure(self.env)
        self.initialize()
        from room_account_bridge import settle
        return await settle(self,raw)

    async def room_owner(self,raw):
        configure(self.env)
        self.initialize()
        from room_account_bridge import parse
        from backend.room_protocol import identity, packed
        value=parse(raw,1024)
        if value.get('tenant')!=self.env.TENANT_KEY:raise APIError('Invalid room route.',403)
        key=identity(value['tenant'],value.get('game'),value.get('roomId'))
        from backend import platform_api as api
        def read():
            with api.connect(self.database)as db:
                return bool(db.execute("SELECT 1 FROM game_room_routes_v1 WHERE room_key=? AND owner='room-v1'",(key,)).fetchone())
        with metric_scope(self.database.metrics,'rpc.rooms'):
            return packed({'isolated':self.database.run(read)})

    async def webSocketMessage(self,ws,message):
        configure(self.env);self.initialize();self.database.metrics.prepare_reader()
        with metric_scope(self.database.metrics,'api.game-stream'):
            return await self.streams.message(ws,message)

    async def webSocketClose(self,ws,code,reason,was_clean):
        ws.close(code if code in (1000,1001) else 1000,'Closed')

    async def webSocketError(self,ws,error):
        ws.close(1011,'Reconnect required')

class Default(WorkerEntrypoint):
    async def room_authorize(self,raw):
        stub=self.env.SCHOOLS.getByName(self.env.TENANT_KEY)
        return str(await stub.room_authorize(raw))

    async def room_settle(self,raw):
        stub=self.env.SCHOOLS.getByName(self.env.TENANT_KEY)
        return str(await stub.room_settle(raw))

    async def fetch(self, request):
        path = urlsplit(request.url).path
        if path=='/api/v1/games/live' and getattr(self.env,'ROOM_ROUTING_V1','0')=='1' and getattr(self.env,'GAME_SERVICE',None):
            from urllib.parse import parse_qs
            from backend.room_protocol import identity, packed, RoomError
            query=parse_qs(urlsplit(request.url).query)
            try:
                value={'tenant':str(self.env.TENANT_KEY),'game':query.get('game',[''])[0],'roomId':query.get('room',[''])[0]}
                identity(value['tenant'],value['game'],value['roomId'])
            except RoomError:
                return Response.json({'error':'Phòng không hợp lệ.'},status=400,headers={'Cache-Control':'no-store'})
            stub=self.env.SCHOOLS.getByName(self.env.TENANT_KEY)
            routed=json.loads(str(await stub.room_owner(packed(value))))
            if routed.get('isolated'):
                return await self.env.GAME_SERVICE.fetch(request)
        if path=='/api/v1/games/capabilities':
            if str(request.method) not in ('GET','HEAD'):
                return Response.json({'error':'Method not allowed'},status=405,headers={'Cache-Control':'no-store'})
            from backend.game_transport import capabilities
            # Advertise the opt-in DO WebSocket handler at the edge
            # without waking the Durable Object or touching a learner store.
            return Response.json(capabilities(websocket=getattr(self.env,'GAME_PUSH_V1','0')=='1'),headers={'Cache-Control':'no-store'})
        if path == '/api/grade':
            stub=self.env.SCHOOLS.getByName(self.env.TENANT_KEY)
            check=await stub.fetch(Request(urlsplit(request.url)._replace(path='/api/site-visibility/check',query='').geturl(),method='GET'))
            if check.status!=204:return check
            try:
                if str(request.method) != 'POST':
                    raise APIError('API không tồn tại.', 404)
                if request.headers.get('Content-Type', '').split(';')[0].strip().lower() != 'application/json':
                    raise APIError('Use application/json', 415)
                raw = await bounded_body(request, 16384)
                body = json.loads(raw)
                if not isinstance(body, dict) or not isinstance(body.get('kind'), str):
                    raise ValueError('Invalid body')
                from backend.content import grade
                return Response.json(grade(body['kind'], body.get('answers')), headers={'Cache-Control': 'no-store'})
            except APIError as error:
                return Response.json({'error': str(error)}, status=error.status)
            except (ValueError, UnicodeError, TypeError, RecursionError):
                return Response.json({'error': 'Invalid quiz or answers'}, status=400)
        if not api_path(path) and not path.startswith('/__ops/'):
            return Response.json({'error': 'API không tồn tại.'}, status=404)
        # The edge overwrites CF-Connecting-IP. Never accept the internal header
        # supplied by the browser; DO bindings are accessible only to this Worker.
        headers = request.headers
        if headers.get_all('X-5BMath-Client-IP'):
            del headers['X-5BMath-Client-IP']
        headers['X-5BMath-Client-IP'] = headers.get('CF-Connecting-IP', 'unknown')
        forwarded = Request(request, headers=list(headers.items()))
        stub = self.env.SCHOOLS.getByName(self.env.TENANT_KEY)
        return await stub.fetch(forwarded)
