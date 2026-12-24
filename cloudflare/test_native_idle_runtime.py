"""Actual Workerd preflight/index/freeze checks, with an independent cursor tap."""
import json,secrets,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'cloudflare'),str(ROOT),str(ROOT/'tests')]
import test_runtime as runtime
from backend import platform_api as api
import test_boss_shared_decks as fixtures

ORACLE="""export function tapSql(sql){let cursors=[];class Tap{exec(...args){const c=sql.exec(...args);cursors.push(c);return c;}}return{sql:new Tap(),observe(){let read=0,written=0;for(const c of cursors){read+=c.rowsRead;written+=c.rowsWritten;}return JSON.stringify({read,written,cursors:cursors.length});}};}"""

PROBE='''    async def idle_preflight_probe(self,request):
        transfer.authorize(self.env,request.headers,importing=False)
        from backend import platform_api as api,background_workers as jobs,practice_ai
        from backend.sql_metrics import scope
        from workers import import_from_javascript,python_to_rpc
        from sql_meter import MeterSql
        from datetime import datetime,timezone,timedelta
        p=json.loads(await request.text());now=datetime.fromtimestamp(p['now'],timezone.utc)
        meter=self.database.metrics;s=self.database.storage.sql;s.inner=self.ctx.storage.sql;s.bridge=None
        if p.get('setup'):
            self.database.initialize();self.ready=True
            def setup():
                with api.connect(self.database,True)as db:
                    db.execute("DELETE FROM practice_ai_jobs WHERE id LIKE'qa-f12-%'")
                    db.execute("INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,created_at,updated_at)SELECT 'qa-f12-'||value,'school','qa-attempt-'||value,?,1,'q-qa','{}','Bài giả','running',?,?FROM json_each(?)",(p['sid'],api.stamp(now),api.stamp(now),api.packed(list(range(1000)))))
                    db.execute('UPDATE practice_history_work_v2 SET phase=2,ready=1,enabled=1,next_due_ms=NULL WHERE id=1')
                    db.execute('UPDATE journey_control_v3 SET enabled=1,capture_enabled=1,processing_enabled=1,backfill_complete=1,academic_year=?WHERE id=1',(api.academic()[0],))
            self.database.run(setup)
            return Response.json({'setup':True,'syntheticOnly':True})
        helper=import_from_javascript('qa_idle_oracle.mjs')
        meter.configure(enabled=False,live_cursor=True);meter.configure(enabled=True,live_cursor=True)
        control=helper.tapSql(python_to_rpc(self.ctx.storage.sql));self.database.storage.sql=MeterSql(type(s.inner)(control.sql),meter)
        def inspect():
            with api.connect(self.database)as db:
                hints={'aiFresh':jobs.ai_hint(db,now),'aiStale':jobs.ai_hint(db,now+timedelta(minutes=3,seconds=1)),'bossFresh':jobs.boss_hint(db,p['now']),'bossTimeout':jobs.boss_hint(db,p['now']+61),'mailEmpty':jobs.mail_hint(db,now),'historyIdle':jobs.history_hint(db),'journeyIdle':jobs.journey_hint(db)}
                plan=[list(r)for r in db.execute("EXPLAIN QUERY PLAN SELECT 1 FROM practice_ai_jobs WHERE state='running'AND updated_at<?LIMIT 1",(api.stamp(now),))]
            hints['frozenStepClaimed']=practice_ai.step(self.database,frozen=lambda:True)
            return hints,plan
        with scope(meter,'job.ai'):hints,plan=self.database.run(inspect)
        metric=meter.snapshot()['series']['job.ai'];oracle=json.loads(str(control.observe()))
        # Verify index rewriting in a deliberately thin fake namespace;
        # the full learning initializer additionally needs its seed artifact.
        from learning_storage import LearningDatabase
        from backend.database import execute_sql,BACKEND
        native=LearningDatabase(self.database)
        def native_setup():
            with api.connect(native,True)as db:
                db.execute('CREATE TABLE practice_ai_jobs(id TEXT PRIMARY KEY,state TEXT,updated_at TEXT)')
                execute_sql(db,(BACKEND/'migrations/0107_idle_ai_running_index.sql').read_text())
        self.database.run(native_setup)
        def native_probe():
            with api.connect(native)as db:return [list(r)for r in db.execute("EXPLAIN QUERY PLAN SELECT 1 FROM practice_ai_jobs WHERE state='running'AND updated_at<?LIMIT 1",(api.stamp(now),))]
        native_plan=self.database.run(native_probe)
        return Response.json({'hints':hints,'plan':plan,'nativePlan':native_plan,'nativeScope':'thin namespaced index DDL and query plan, not full learning-seed initialization','metric':metric,'oracle':oracle,'oracleScope':'root hints and frozen claim before thin namespace DDL','syntheticOnly':True,'paidCalls':0})

'''

def run(port=23120):
    (ROOT/'work').mkdir(exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='idle-preflight-runtime-',dir=ROOT/'work'))
    fixture_tmp=folder/'fixture-tmp';fixture_tmp.mkdir();prior_tmp=tempfile.tempdir;tempfile.tempdir=str(fixture_tmp)
    f=fixtures.SharedDeckApiTests('test_get_state_never_builds_bank_or_writes')
    try:
        f.setUp();joined=f.join(f.clients[0],1)
        with api.connect(f.path)as db:sid=db.execute('SELECT student_id FROM boss_members WHERE event_id=?',(joined['event']['id'],)).fetchone()[0]
        payload,_=runtime.transfer_payload(f.path,folder);facts={'sid':sid,'now':f.now}
    finally:f.doCleanups();tempfile.tempdir=prior_tmp
    token=secrets.token_urlsafe(32);worker=runtime.LocalWorker(folder,port,token,secrets.token_urlsafe(32));path=worker.project/'runtime/backend_worker.py';s=path.read_text();needle='    async def _fetch(self, request):\n';assert s.count(needle)==1
    path.write_text(s.replace(needle,PROBE+needle+"        if urlsplit(request.url).path=='/__ops/idle-preflight-probe':return await self.idle_preflight_probe(request)\n",1))
    (worker.project/'runtime/qa_idle_oracle.mjs').write_text(ORACLE)
    cfg=json.loads((worker.project/'wrangler.jsonc').read_text());cfg['rules'].insert(0,{'type':'ESModule','globs':['**/qa_idle_oracle.mjs'],'fallthrough':True});cfg['vars'].update(MAM_TOAN_SQL_METRICS='1',MAM_TOAN_SQL_LIVE_CURSOR_V2='1');(worker.project/'wrangler.jsonc').write_text(json.dumps(cfg))
    try:
        worker.start();client=runtime.HTTPClient(worker.origin);auth={'Authorization':'Bearer '+token};client.call('/__ops/import',payload,headers=auth);client.call('/__ops/idle-preflight-probe',{'setup':True,**facts},headers=auth)
        value=client.call('/__ops/idle-preflight-probe',facts,headers=auth)
        assert value['hints']=={'aiFresh':False,'aiStale':True,'bossFresh':False,'bossTimeout':True,'mailEmpty':False,'historyIdle':False,'journeyIdle':False,'frozenStepClaimed':False},value
        assert any('practice_ai_running_updated_v1'in str(r)and'updated_at'in str(r)for r in value['plan']),value
        assert any('practice_ai_running_updated_v1'in str(r)and'updated_at'in str(r)for r in value['nativePlan']),value
        m=value['metric'];o=value['oracle'];assert m['rowsRead']==o['read']and m['rowsWritten']==o['written']==0,value
        assert m['unknownRows']==m['partialCursors']==0,value
        out={'passed':True,'actualWorkerd':True,'syntheticOnly':True,'liveDataUsed':False,'liveCounterV2QAOnly':True,'independentCursorOracle':True,'records':value,'paidCalls':0};(folder/'RESULT.json').write_text(json.dumps(out,indent=2));print(json.dumps({'passed':True,'receipt':str(folder/'RESULT.json')}),flush=True)
    finally:worker.stop()

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=23120);run(parser.parse_args().port)
