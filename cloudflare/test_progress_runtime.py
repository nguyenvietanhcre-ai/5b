"""Actual local Workerd: frozen F08-A progress oracle versus F06, fake data."""
import hashlib,json,secrets,sqlite3,sys,tempfile
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'cloudflare'),str(ROOT/'tests')]
import test_runtime as runtime
import test_progress_read_batch as fixtures
from test_progress_read_batch import seed,SID
from backend.database import initialize
from backend import platform_api as api

PROBE='''    async def progress_metadata_probe(self,request):
        import hashlib
        from types import SimpleNamespace
        from datetime import datetime,timedelta,timezone
        from backend import platform_api as api,learning_insights as new,qa_f08_insights as old
        from backend.sql_metrics import scope
        from qa_progress_sql_trace import RawOracle
        from backend import school_catalogue
        from pathlib import Path
        p=json.loads(await request.text())
        if not self.ready:self.database.initialize();self.ready=True
        os.environ['MAM_TOAN_PROGRESS_READ_BATCH_V1']=str(p['flag'])
        start=datetime(2026,12,18,8,tzinfo=timezone.utc)
        after=api.stamp(start);before=api.stamp(start+timedelta(seconds=p['n']))
        if p.get('mixed'):after='2026-12-01';before='2027-01-01'
        raw=self.database.storage.sql.inner;trace=RawOracle(raw);self.database.storage.sql.inner=trace
        original_policy=school_catalogue.D;school_catalogue.D=Path(__file__).with_name('qa_progress_school');school_catalogue._learning_manifest.cache_clear()
        self.database.metrics.series.clear()
        # Both arms must evaluate live membership predicates at the same second.
        # Otherwise a clock tick changes SQL bind keys and TransactionMemo hits.
        original_now=api.now;business_as_of=datetime(2026,12,23,0,tzinfo=timezone.utc)
        api.now=lambda:business_as_of
        try:
            with scope(self.database.metrics,'http.reports'):
                def read():
                    with api.connect(self.database)as db:
                        return (new if p['flag']else old).progress_entries(SimpleNamespace(server=SimpleNamespace()),db,p['sid'],after,before)
                value=self.database.transaction(read)['result']
        finally:
            api.now=original_now
            self.database.storage.sql.inner=raw;school_catalogue.D=original_policy;school_catalogue._learning_manifest.cache_clear()
        digest=hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        kinds={k:sum(r['id'].startswith(k+':')for r in value)for k in('main','pilot','event','school')}
        return Response.json({'businessAsOf':api.stamp(business_as_of),'entries':len(value),'questions':sum(v['questionCount']for v in value),'kinds':kinds,'hiddenScores':sum(r['score']is None for r in value),'dtoDigest':digest,'oracle':trace.summary(),'metrics':self.database.metrics.snapshot()['series']['http.reports']})

'''

def run(port=21520):
    (ROOT/'work').mkdir(exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='progress-runtime-',dir=ROOT/'work'));source=folder/'synthetic.sqlite3';initialize(source)
    db=sqlite3.connect(source,isolation_level=None);db.row_factory=sqlite3.Row;db.execute('PRAGMA foreign_keys=ON');seed(db,1000)
    from backend.transaction_memo import TransactionMemo
    from types import SimpleNamespace
    fixture=fixtures.ProgressReadBatchTests();fixture.path=source;fixture.raw=db;fixture.db=TransactionMemo(db);fixture.handler=SimpleNamespace(server=SimpleNamespace())
    fixture.test_event_publication_multi_skill_and_foreign_owner()
    fixture.test_school_metadata_tied_retakes_keep_visible_reader_and_snapshots()
    start=datetime(2026,12,18,8,tzinfo=timezone.utc)
    db.execute('BEGIN')
    for i in range(1000):db.execute('UPDATE exam_attempts SET submitted_at=? WHERE id=?',(api.stamp(start+timedelta(seconds=i)),10001+i))
    db.execute('COMMIT')
    assert not db.execute('PRAGMA foreign_key_check').fetchone();db.close()
    payload,_=runtime.transfer_payload(source,folder);token=secrets.token_urlsafe(36);worker=runtime.LocalWorker(folder,port,token,secrets.token_urlsafe(36));records=[]
    # The oracle is the exact parent source on private runs. CI uses the same
    # immutable legacy body from the reviewed parent embedded in this fixture.
    oracle=ROOT/'tests/progress_f08_oracle.py'
    assert hashlib.sha256(oracle.read_bytes()).hexdigest()=='a2cef8757331febfb6397138c29a61eb3e5309345c2401dadecb7e20938c561d'
    target=worker.project/'runtime/backend/qa_f08_insights.py';target.write_bytes(oracle.read_bytes())
    (worker.project/'runtime/qa_progress_sql_trace.py').write_bytes(Path(__file__).with_name('progress_sql_oracle.py').read_bytes())
    (worker.project/'runtime/qa_progress_sql.mjs').write_bytes(Path(__file__).with_name('progress_sql_oracle.mjs').read_bytes())
    policy=worker.project/'runtime/qa_progress_school';policy.mkdir();(policy/'learning-policy.json').write_text(json.dumps({'version':'qa-progress-only','questions':{}}))
    path=worker.project/'runtime/backend_worker.py';text=path.read_text();needle='    async def _fetch(self, request):\n';route="        if urlsplit(request.url).path=='/__ops/progress-metadata-probe':return await self.progress_metadata_probe(request)\n"
    assert text.count(needle)==1;path.write_text(text.replace(needle,PROBE+needle+route,1))
    path=worker.project/'wrangler.jsonc';cfg=json.loads(path.read_text());cfg['vars'].update(MAM_TOAN_SQL_METRICS='1',MAM_TOAN_ARENA_READ_BATCH_V1='1',MAM_TOAN_PROGRESS_READ_BATCH_V1='1');cfg['rules'].append({'type':'ESModule','globs':['**/*.mjs'],'fallthrough':True});path.write_text(json.dumps(cfg))
    try:
        worker.start();client=runtime.HTTPClient(worker.origin);auth={'Authorization':'Bearer '+token};client.call('/__ops/import',payload,headers=auth)
        for n in(0,1,10,50,64,65,98,99,200,500,1000):
            pair=[]
            for flag in(0,1):
                r=client.call('/__ops/progress-metadata-probe',{'flag':flag,'n':n,'sid':SID},headers=auth)
                records.append({'n':n,'flag':flag,**r});pair.append(r)
                assert r['entries']==n and r['questions']==n*3,r
                m=r['metrics'];assert m['rowsWritten']==m['unknownRows']==m['partialCursors']==0,m
                assert all(m[k]==r['oracle'][k]for k in('execAttempts','rowsRead','rowsWritten')),r
            assert pair[0]['dtoDigest']==pair[1]['dtoDigest'],n
            before,after=[r['metrics']for r in pair]
            print(json.dumps({'n':n,'beforeSQL':before['execAttempts'],'afterSQL':after['execAttempts'],'beforeRows':before['rowsRead'],'afterRows':after['rowsRead']}),flush=True)
            assert after['rowsRead']<=before['rowsRead'],(n,pair)
            if n>=50:assert after['execAttempts']<=before['execAttempts']*.2,(n,pair)
        mixed=[]
        for flag in(0,1):
            r=client.call('/__ops/progress-metadata-probe',{'flag':flag,'n':1000,'sid':SID,'mixed':True},headers=auth);mixed.append({'flag':flag,**r})
            assert r['kinds']=={'main':1000,'pilot':0,'event':2,'school':2}and r['hiddenScores']==1,r
            assert r['metrics']['rowsWritten']==r['metrics']['unknownRows']==r['metrics']['partialCursors']==0,r
        (folder/'MIXED-ORACLE.json').write_text(json.dumps(mixed,indent=2))
        assert mixed[0]['businessAsOf']==mixed[1]['businessAsOf']=='2026-12-23T00:00:00Z'
        assert mixed[0]['dtoDigest']==mixed[1]['dtoDigest']
        assert mixed[1]['metrics']['rowsRead']<=mixed[0]['metrics']['rowsRead']and mixed[1]['metrics']['execAttempts']<=mixed[0]['metrics']['execAttempts'],mixed
        foreign=client.call('/__ops/progress-metadata-probe',{'flag':1,'n':1000,'sid':SID+1,'mixed':True},headers=auth);assert foreign['entries']==0,foreign
        out={'passed':True,'syntheticOnly':True,'actualLocalWorkerd':True,'retainedMainExams':1000,'selectedByOwnerAndTimeWindow':True,'directFinalJsCursorCounters':True,'pythonBindingInitialCounterSnapshotNotUsedForGate':True,'frozenOracleSha256':hashlib.sha256(oracle.read_bytes()).hexdigest(),'records':records,'mixed':mixed,'foreignOwnerEntries':foreign['entries'],'paidCalls':0}
        (folder/'RESULT.json').write_text(json.dumps(out,indent=2));print(json.dumps({'passed':True,'cases':len(records),'receipt':str(folder/'RESULT.json')}),flush=True);return out
    finally:worker.stop()

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=21520);run(p.parse_args().port)
