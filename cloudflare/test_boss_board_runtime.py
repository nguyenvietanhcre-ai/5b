"""Actual Workerd Boss reader parity and independent live-cursor observations."""
import json,secrets,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'cloudflare'),str(ROOT),str(ROOT/'tests')]
import test_runtime as runtime
from backend import platform_api as api
import test_boss_shared_decks as fixtures

ORACLE='''export function tapSql(sql) {
 let cursors=[];
 class TappedSql {exec(...args){const c=sql.exec(...args);cursors.push(c);return c;}}
 return {sql:new TappedSql(),observe(){let read=0,written=0;for(const c of cursors){read+=c.rowsRead;written+=c.rowsWritten;}return JSON.stringify({read,written,cursors:cursors.length});}};
}'''

PROBE='''    async def boss_board_probe(self,request):
        transfer.authorize(self.env,request.headers,importing=False)
        from workers import import_from_javascript,python_to_rpc
        from backend import platform_api as api,boss_board,boss_events
        from backend.sql_metrics import scope
        from sql_meter import MeterSql
        from types import SimpleNamespace
        import hashlib,time
        p=json.loads(await request.text());n=int(p['n']);assert 0<=n<=1000
        c=self.database.metrics;s=self.database.storage.sql
        s.inner=self.ctx.storage.sql;s.bridge=None
        if p.get('setup'):
            self.database.initialize();self.ready=True
            def setup():
                with api.connect(self.database,True)as db:
                    db.execute("DELETE FROM boss_members WHERE student_id IN(SELECT id FROM students WHERE student_code LIKE'f11-load-%')")
                    db.execute("DELETE FROM students WHERE student_code LIKE'f11-load-%'")
                    db.execute('UPDATE boss_members SET submitted=?,correct=?,answer_seconds=20 WHERE student_id=? AND event_id=?',(int(n>0),int(n>0),p['sid'],p['event']))
                    for i in range(max(0,n-1)):
                        sid=db.execute('INSERT INTO students(student_code,full_name,grade_level)VALUES(?,?,5)',('f11-load-'+str(i),'Bạn QA '+str(i))).lastrowid
                        db.execute('INSERT INTO boss_members(event_id,student_id,grade,submitted,correct,answer_seconds)VALUES(?,?,5,2,2,10)',(p['event'],sid))
            self.database.run(setup);boss_board.clear();return Response.json({'setup':True,'n':n})
        helper=import_from_javascript('qa_boss_oracle.mjs')
        c.configure(enabled=False,live_cursor=True);c.configure(enabled=True,live_cursor=True)
        control=helper.tapSql(python_to_rpc(self.ctx.storage.sql));self.database.storage.sql=MeterSql(type(s.inner)(control.sql),c)
        os.environ['MAM_TOAN_BOSS_BOARD_V1']=str(p['flag'])
        boss_events._clock=lambda _:int(p['now'])
        server=SimpleNamespace(database_path=self.database,arena=self.arena,review_upgrades=True)
        # Keep the same case-insensitive header object as the real handler.
        # Converting HTTP headers to a plain dict loses Cookie lookup semantics.
        handler=SimpleNamespace(server=server,headers=request.headers,client_address=('qa-loopback',1),path='/api/v1/boss/state',api_headers={})
        with scope(c,'http.boss'):
            def invoke():return api.dispatch(handler,'GET',handler.path,None)
            payload,status=self.database.run(invoke)
        assert status==200
        def normalize(value):
            if isinstance(value,dict):return {k:normalize(v)for k,v in value.items()if k!='serverTime'}
            if isinstance(value,list):return [normalize(v)for v in value]
            return value
        metric=c.snapshot()['series']['http.boss'];oracle=json.loads(str(control.observe()))
        question=(payload.get('event')or{}).get('question')or{}
        assert 'answer'not in question
        return Response.json({'metric':metric,'oracle':oracle,'digest':hashlib.sha256(api.packed(normalize(payload)).encode()).hexdigest(),'boardSize':len((payload.get('event')or{}).get('leaderboard',[])),'rank':(payload.get('event')or{}).get('gradeRank'),'cache':boss_board.stats()})

'''

def run(port=23110):
    (ROOT/'work').mkdir(exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='boss-board-runtime-',dir=ROOT/'work'))
    fixture_tmp=folder/'fixture-tmp';fixture_tmp.mkdir();prior_tmp=tempfile.tempdir;tempfile.tempdir=str(fixture_tmp)
    f=fixtures.SharedDeckApiTests('test_get_state_never_builds_bank_or_writes')
    try:
        f.setUp()
        joined=f.join(f.clients[0],1)
        with api.connect(f.path)as db:sid=db.execute('SELECT student_id FROM boss_members WHERE event_id=?',(joined['event']['id'],)).fetchone()[0]
        payload,_=runtime.transfer_payload(f.path,folder)
        facts={'event':joined['event']['id'],'sid':sid,'now':f.now}
        actor=f.clients[0];cookie=actor.headers['Cookie'];csrf=actor.csrf
    finally:f.doCleanups();tempfile.tempdir=prior_tmp
    token=secrets.token_urlsafe(32);worker=runtime.LocalWorker(folder,port,token,secrets.token_urlsafe(32))
    path=worker.project/'runtime/backend_worker.py';s=path.read_text();needle='    async def _fetch(self, request):\n';assert s.count(needle)==1
    path.write_text(s.replace(needle,PROBE+needle+"        if urlsplit(request.url).path=='/__ops/boss-board-probe':return await self.boss_board_probe(request)\n",1))
    (worker.project/'runtime/qa_boss_oracle.mjs').write_text(ORACLE)
    cfg=json.loads((worker.project/'wrangler.jsonc').read_text())
    cfg['rules'].insert(0,{'type':'ESModule','globs':['**/qa_boss_oracle.mjs'],'fallthrough':True})
    cfg['vars'].update(MAM_TOAN_SQL_METRICS='1',MAM_TOAN_SQL_LIVE_CURSOR_V2='1',MAM_TOAN_BOSS_BOARD_V1='1');(worker.project/'wrangler.jsonc').write_text(json.dumps(cfg))
    records=[]
    try:
        worker.start();client=runtime.HTTPClient(worker.origin);auth={'Authorization':'Bearer '+token,'Cookie':cookie,'X-CSRF-Token':csrf};client.call('/__ops/import',payload,headers=auth)
        for n in(0,1,50,1000):
            client.call('/__ops/boss-board-probe',{'setup':True,'n':n,**facts},headers=auth)
            cases=[]
            for flag in(0,1,1):
                value=client.call('/__ops/boss-board-probe',{'n':n,'flag':flag,**facts},headers=auth)
                m=value['metric'];o=value['oracle'];assert m['rowsRead']==o['read']and m['rowsWritten']==o['written']==0,(n,flag,value)
                assert m['unknownRows']==m['partialCursors']==0,value
                assert value['boardSize']==min(n,50),(n,value)
                cases.append(value)
            assert len({v['digest']for v in cases})==1,(n,cases)
            old,cold,warm=cases
            assert warm['metric']['execAttempts']<=old['metric']['execAttempts'],(n,cases)
            assert warm['metric']['rowsRead']<=old['metric']['rowsRead']+4,(n,cases)
            if n>=50:assert warm['metric']['rowsRead']<old['metric']['rowsRead'],(n,cases)
            records.append({'n':n,'cases':cases})
        out={'passed':True,'syntheticOnly':True,'actualWorkerd':True,'liveCounterV2QAOnly':True,'independentNativeCursorOracle':True,'records':records,'paidCalls':0,'liveDataUsed':False,'scope':'full authenticated dispatch in real DO with test clock, not a latency benchmark'}
        (folder/'RESULT.json').write_text(json.dumps(out,indent=2));print(json.dumps({'passed':True,'cases':12,'receipt':str(folder/'RESULT.json')}),flush=True)
    finally:worker.stop()

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=23110);run(parser.parse_args().port)
