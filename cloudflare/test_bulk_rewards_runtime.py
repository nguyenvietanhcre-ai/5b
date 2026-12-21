"""Real local Workerd: thin synthetic root/learning batch policy and cursor proof."""
import hashlib,json,secrets,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'cloudflare'),str(ROOT),str(ROOT/'tests')]
import test_runtime as runtime
import test_sql_bulk_f14 as fixtures

ORACLE="""export function tapSql(sql){const cursors=[];class Tap{exec(...args){const c=sql.exec(...args);cursors.push({c,sql:args[0]});return c;}}return{sql:new Tap(),observe(){let read=0,written=0,details=[];for(const {c,sql} of cursors){read+=c.rowsRead;written+=c.rowsWritten;details.push({sql,read:c.rowsRead,written:c.rowsWritten});}return JSON.stringify({read,written,cursors:cursors.length,details});}};}"""
DIAGNOSTIC=False

PROBE='''    async def bulk_f14_probe(self,request):
        transfer.authorize(self.env,request.headers,importing=False)
        import hashlib
        from backend import platform_api as api,boss_core,question_feedback,question_feedback_batch
        from backend.sql_metrics import scope
        from workers import import_from_javascript,python_to_rpc
        from learning_storage import LearningDatabase
        from sql_meter import MeterSql
        p=json.loads(await request.text());native=LearningDatabase(self.database) if p['native'] else self.database
        if p.get('setup'):
            def setup():
                with api.connect(native,True)as db:
                    # All tables below belong to this disposable empty QA DO.
                    names=['question_feedback_notices_v1','question_withdrawals_v1','question_reports_v1','staff_users','boss_rewards','boss_decorations','boss_answers','boss_issued','boss_members','boss_events','student_companions','students','accounts']
                    for name in names:db.execute('DROP TABLE IF EXISTS '+name)
                    for statement in p['schema']:db.execute(statement)
                    order=['accounts','students','staff_users','boss_events','student_companions','boss_members','boss_issued','boss_answers','boss_rewards','boss_decorations','question_reports_v1','question_withdrawals_v1','question_feedback_notices_v1']
                    for name in order:
                        rows=p['rows'].get(name,[])
                        if rows:
                            fields=','.join("json_extract(value,'$["+str(i)+"]')"for i in range(len(rows[0])))
                            db.execute('INSERT INTO '+name+' SELECT '+fields+' FROM json_each(?)',(api.packed(rows),))
            self.database.transaction(setup)
            return Response.json({'setup':True})
        meter=self.database.metrics;s=self.database.storage.sql;s.inner=self.ctx.storage.sql;s.bridge=None
        meter.configure(enabled=False,live_cursor=True);meter.configure(enabled=True,live_cursor=True)
        control=import_from_javascript('qa_bulk_oracle.mjs').tapSql(python_to_rpc(self.ctx.storage.sql))
        self.database.storage.sql=MeterSql(type(s.inner)(control.sql),meter)
        os.environ['MAM_TOAN_BULK_F14']=str(p['flag']);error=None;value=None
        question_feedback.api.stamp=lambda *args:'2026-12-22T00:00:00Z'
        def invoke():
            with api.connect(native,True)as db:
                if p['kind']=='boss':return boss_core.settle(db,'e',300)
                related=db.execute('SELECT *FROM question_reports_v1 ORDER BY id DESC').fetchall()
                function=question_feedback_batch.decide_related if p['flag'] and len(related)>1 else question_feedback._decide_related_legacy
                function(db,related,p['action'],'Đã kiểm tra đầy đủ.','core',{'id':1})
                return {'reportsUpdated':len(related)}
        with scope(meter,'http.staff'):
            try:value=self.database.run(invoke)
            except (ValueError,sqlite3.Error)as exc:error=type(exc).__name__+':'+str(exc)
        metric=meter.snapshot()['series']['http.staff'];oracle=json.loads(str(control.observe()))
        with api.connect(native)as db:
            facts={name:sorted([list(r)for r in db.execute('SELECT * FROM '+name)],key=repr)for name in p['tables']}
        digest=hashlib.sha256(api.packed(facts).encode()).hexdigest()
        return Response.json({'value':value,'error':error,'digest':digest,'metric':metric,'oracle':oracle})

'''


def payload(db):
    names=[r[0]for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return {'schema':[r[0]for r in db.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name!='boss_day_test' ORDER BY rowid")],
            'rows':{name:[list(r)for r in db.execute('SELECT *FROM '+name)]for name in names},'tables':names}


def run(port=23220):
    folder=Path(tempfile.mkdtemp(prefix='bulk-rewards-runtime-',dir=ROOT/'work'))
    token=secrets.token_urlsafe(32);worker=runtime.LocalWorker(folder,port,token,secrets.token_urlsafe(32))
    path=worker.project/'runtime/backend_worker.py';s=path.read_text(encoding='utf-8');needle='    async def _fetch(self, request):\n';assert s.count(needle)==1
    path.write_text(s.replace(needle,PROBE+needle+"        if urlsplit(request.url).path=='/__ops/bulk-f14-probe':return await self.bulk_f14_probe(request)\n",1),encoding='utf-8')
    (worker.project/'runtime/qa_bulk_oracle.mjs').write_text(ORACLE,encoding='utf-8')
    cfg=json.loads((worker.project/'wrangler.jsonc').read_text());cfg['rules'].insert(0,{'type':'ESModule','globs':['**/qa_bulk_oracle.mjs'],'fallthrough':True});cfg['vars'].update(MAM_TOAN_SQL_METRICS='1',MAM_TOAN_SQL_LIVE_CURSOR_V2='1');(worker.project/'wrangler.jsonc').write_text(json.dumps(cfg))
    records=[]
    try:
        worker.start();client=runtime.HTTPClient(worker.origin);auth={'Authorization':'Bearer '+token}
        for native in ((False,) if DIAGNOSTIC else (False,True)):
            cases=[('boss',n,'defeated')for n in (0,1,50,1000)]+[('boss',50,'expired')]+[('feedback',n,action)for n in(1,50,1000)for action in('accepted','rejected')]
            if DIAGNOSTIC:cases=[('boss',50,'defeated'),('feedback',50,'accepted')]
            for kind,n,action in cases:
                db=fixtures.boss_fixture(n,status=action,partial=True)if kind=='boss'else fixtures.feedback_fixture(n)
                try:fixture=payload(db)
                finally:db.close()
                facts={'kind':kind,'n':n,'action':action,'native':native,'tables':fixture['tables']};arms=[]
                for flag in (0,1):
                    client.call('/__ops/bulk-f14-probe',{'setup':True,**facts,**fixture},headers=auth)
                    value=client.call('/__ops/bulk-f14-probe',{**facts,'flag':flag},headers=auth)
                    m=value['metric'];o=value['oracle'];assert m['rowsRead']==o['read']and m['rowsWritten']==o['written'],value
                    assert m['partialCursors']==m['unknownRows']==0,value
                    assert value['error']is None,value
                    arms.append(value)
                assert arms[0]['digest']==arms[1]['digest']and arms[0]['value']==arms[1]['value'],(facts,arms)
                records.append({'case':facts,'before':arms[0],'after':arms[1]})
                (folder/'RUNNING.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
                if not DIAGNOSTIC:assert arms[1]['oracle']['read']<=arms[0]['oracle']['read'],(facts,[(v['metric'],{k:v['oracle'][k]for k in('read','written','cursors')})for v in arms])
                print(json.dumps({'case':facts,'oldSQL':arms[0]['metric']['execAttempts'],'newSQL':arms[1]['metric']['execAttempts'],'oldRows':arms[0]['oracle']['read'],'newRows':arms[1]['oracle']['read']}),flush=True)
        out={'passed':not DIAGNOSTIC,'diagnosticOnly':DIAGNOSTIC,'actualWorkerd':True,'records':records,'syntheticOnly':True,'liveDataUsed':False,'liveCounterV2QAOnly':True,'independentCursorOracle':True,'scope':'thin root and namespaced policy tables; not full learning-seed initialization','paidCalls':0}
        (folder/'RESULT.json').write_text(json.dumps(out,indent=2),encoding='utf-8');print(json.dumps({'passed':True,'receipt':str(folder/'RESULT.json')}),flush=True)
        return folder/'RESULT.json'
    finally:worker.stop()


if __name__=='__main__':run()
