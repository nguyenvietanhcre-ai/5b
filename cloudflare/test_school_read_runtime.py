"""Actual Workerd root/namespace school render with synthetic immutable inputs."""
import hashlib,json,re,secrets,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'cloudflare')]
import test_runtime as runtime
from sql_school_fixture import make
from backend import platform_api as api,entitlement_ledger

ORACLE="""export function tapSql(sql){const cursors=[];class Tap{exec(...args){const c=sql.exec(...args);cursors.push(c);return c;}}return{sql:new Tap(),observe(){let read=0,written=0;for(const c of cursors){read+=c.rowsRead;written+=c.rowsWritten;}return JSON.stringify({read,written,cursors:cursors.length});}};}"""
PROBE='''    async def school_f15_probe(self,request):
        transfer.authorize(self.env,request.headers)
        import hashlib
        from backend import platform_api as api,school_exams,practice_review
        from backend.sql_metrics import scope
        from workers import import_from_javascript,python_to_rpc
        from sql_meter import MeterSql
        from learning_storage import LearningDatabase,LearningConnection
        p=json.loads(await request.text());native=LearningDatabase(self.database)if p['native']else self.database
        if p.get('setupNative'):
            # Only the disposable QA store is populated, in its real namespace.
            def install():
                with native.parent.connect(True):
                    db=LearningConnection(native)
                    db.execute('PRAGMA defer_foreign_keys=ON')
                    for statement in p['statements']:
                        sql=statement if isinstance(statement,str)else statement['sql']
                        if 'sqlite_sequence'in sql:continue
                        db.execute(sql,()if isinstance(statement,str)else[transfer._parameter(v)for v in statement.get('params',[])])
            self.database.transaction(install)
            return Response.json({'setup':True})
        meter=self.database.metrics;s=self.database.storage.sql;s.inner=self.ctx.storage.sql;s.bridge=None
        meter.configure(enabled=False,live_cursor=True);meter.configure(enabled=True,live_cursor=True)
        oracle=import_from_javascript('qa_school_oracle.mjs').tapSql(python_to_rpc(self.ctx.storage.sql))
        self.database.storage.sql=MeterSql(type(s.inner)(oracle.sql),meter)
        os.environ['MAM_TOAN_SCHOOL_READ_V1']=str(p['flag'])
        def invoke():
            with api.connect(native,p['writer'])as db:
                row=school_exams.owned(db,p['sid'],p['id'])
                return practice_review.school_summary(db,row)if p['summary']else school_exams.visible(row,db)
        with scope(meter,'http.school'):value=self.database.run(invoke)
        metric=meter.snapshot()['series']['http.school'];observed=json.loads(str(oracle.observe()))
        return Response.json({'digest':hashlib.sha256(api.packed(value).encode()).hexdigest(),'bytes':len(api.packed(value).encode()),'score':value if p['summary']else None,'metric':metric,'oracle':observed})

'''

def run(port=23320):
    folder=Path(tempfile.mkdtemp(prefix='school-read-runtime-',dir=ROOT/'work'));f,key,sid=make(50,asset_bytes=1024)
    token=secrets.token_urlsafe(32);worker=None;records=[]
    try:
        with f.db:
            row=f.db.execute('SELECT *FROM school_exam_attempts WHERE id=?',(key,)).fetchone();paper=json.loads(row['snapshot']);answers=json.loads(row['answers']);cases=[]
            for n in(1,10,50):
                for submitted in(False,True):
                    identity=('s'if submitted else'd')+str(n);request='qa-f15-'+identity;p={**paper,'questions':paper['questions'][:n]}
                    entitlement_ledger.grant(f.db,sid,'exam_school','grant-'+identity,1,api.stamp());entitlement_ledger.spend(f.db,sid,'exam_school','school:'+request,1,api.stamp())
                    f.db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at)VALUES(?,?,?,?,?,?,?,?,?)',(identity,sid,request,row['paper_id'],api.packed(p),api.packed(answers[:n]),row['created_at'],row['due_at'],api.stamp()if submitted else None));cases.append((n,submitted,identity))
        payload,_=runtime.transfer_payload(f.path,folder)
        worker=runtime.LocalWorker(folder,port,token,secrets.token_urlsafe(32))
        # Generated CDNC question IDs are absent from the private official
        # policy. Exercise the real Free mapper with that empty lookup,
        # matching the Native parity fixture without shipping private data.
        policy=worker.project/'runtime/backend/school-exam-data/learning-policy.json'
        policy.parent.mkdir(parents=True,exist_ok=True)
        policy.write_text(json.dumps({'version':'qa-generated-cdnc','questions':{}}),encoding='utf-8')
        names=set(json.loads((worker.project/'runtime/learning-names.json').read_text()))
        ddl={r[0].rstrip(';').strip():r[1]for r in f.db.execute('SELECT sql,tbl_name FROM sqlite_master WHERE sql IS NOT NULL')}
        native_statements=[]
        for item in payload['statements']:
            if isinstance(item,str):table=ddl.get(item.rstrip(';').strip())
            else:
                match=re.match(r'INSERT INTO "((?:[^"]|"")+)"',item['sql']);table=match[1].replace('""','"')if match else None
            if table in names and table!='sqlite_sequence':native_statements.append(item)
        path=worker.project/'runtime/backend_worker.py';s=path.read_text(encoding='utf-8');needle='    async def _fetch(self, request):\n';assert s.count(needle)==1
        path.write_text(s.replace(needle,PROBE+needle+"        if urlsplit(request.url).path=='/__ops/school-f15-probe':return await self.school_f15_probe(request)\n",1),encoding='utf-8')
        (worker.project/'runtime/qa_school_oracle.mjs').write_text(ORACLE,encoding='utf-8')
        cfg=json.loads((worker.project/'wrangler.jsonc').read_text());cfg['rules'].insert(0,{'type':'ESModule','globs':['**/qa_school_oracle.mjs'],'fallthrough':True});cfg['vars'].update(MAM_TOAN_SQL_METRICS='1',MAM_TOAN_SQL_LIVE_CURSOR_V2='1');(worker.project/'wrangler.jsonc').write_text(json.dumps(cfg))
        worker.start();client=runtime.HTTPClient(worker.origin);auth={'Authorization':'Bearer '+token};client.call('/__ops/import',payload,headers=auth)
        for native in(False,True):
            if native:client.call('/__ops/school-f15-probe',{'native':True,'setupNative':True,'statements':native_statements},headers=auth)
            for n,submitted,identity in cases:
                for writer in(False,True):
                    for summary in((False,True)if submitted else(False,)):
                        arms=[]
                        for flag in(0,1):
                            arm=client.call('/__ops/school-f15-probe',{'id':identity,'sid':sid,'native':native,'writer':writer,'summary':summary,'flag':flag},headers=auth);m=arm['metric'];o=arm['oracle']
                            assert m['rowsRead']==o['read']and m['rowsWritten']==o['written']and m['execAttempts']==o['cursors'],arm
                            assert o['written']==0 and m['unknownRows']==0 and m['partialCursors']==0,arm
                            arms.append(arm)
                        record={'n':n,'submitted':submitted,'writer':writer,'summary':summary,'nativeNamespace':native,'before':arms[0],'after':arms[1]};records.append(record)
                        (folder/'CHECKPOINT.json').write_text(json.dumps(records,indent=2))
                        assert arms[0]['digest']==arms[1]['digest'],record
                        assert arms[1]['oracle']['read']<=arms[0]['oracle']['read'],record
                        print(json.dumps({k:record[k]for k in('n','submitted','writer','summary','nativeNamespace')}),flush=True)
        result={'passed':True,'syntheticOnly':True,'actualWorkerd':True,'fullFakeSchema':True,'userHttpAuthTested':False,'operatorOnlyProbe':True,'records':records,'paidCalls':0,'productionV2Enabled':False}
        receipt=folder/'RESULT.json';receipt.write_text(json.dumps(result,indent=2));return receipt
    finally:
        if worker:worker.stop()
        f.doCleanups()


if __name__=='__main__':print(run())
