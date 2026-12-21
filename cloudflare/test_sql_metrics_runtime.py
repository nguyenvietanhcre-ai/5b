"""Actual Workerd cursor oracle; only temporary local synthetic stores."""
import json,os,secrets,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'cloudflare')]
import test_runtime as runtime

PROBE='''    async def f16_probe(self, request):
        from backend.sql_metrics import scope, Collector
        from sql_meter import MeterCursor
        from sqlite_storage import Connection
        import time
        p=json.loads(await request.text())
        s=self.database.storage.sql
        c=self.database.metrics
        c.enabled=False
        list(s.exec('CREATE TABLE IF NOT EXISTS f16_q(n INTEGER PRIMARY KEY,v TEXT)'))
        list(s.exec('DELETE FROM f16_q'))
        for i in range(p.get('n',3)):list(s.exec('INSERT INTO f16_q VALUES(?,?)',i,'synthetic-secret@example.test'))
        self.database.transaction(lambda:None)
        c.series.clear(); c.enabled=p.get('enabled',True)
        oracle={'execAttempts':0,'rowsRead':0,'rowsWritten':0}
        result=[]
        with scope(c,'http.exam'):
            cursor=s.exec('SELECT * FROM f16_q ORDER BY n')
            oracle['execAttempts']+=1
            raw=cursor.inner if isinstance(cursor,MeterCursor)else cursor
            first=cursor.raw().next()
            if not first.done:result.append(first.value.to_py()if hasattr(first.value,'to_py')else list(first.value))
            result.extend([[r['n'],r['v']]for r in cursor])
            oracle['rowsRead']+=int(raw.rowsRead);oracle['rowsWritten']+=int(raw.rowsWritten)
            def change():
                cursor=s.exec('UPDATE f16_q SET v=? WHERE n=0','updated')
                raw=cursor.inner if isinstance(cursor,MeterCursor)else cursor
                list(cursor)
                oracle['execAttempts']+=1
                oracle['rowsRead']+=int(raw.rowsRead);oracle['rowsWritten']+=int(raw.rowsWritten)
            self.database.transaction(change)
            # Adapter metadata must count as a physical query, separately.
            before=c.snapshot()
            self.database.run(lambda:Connection(self.database).execute('UPDATE f16_q SET v=? WHERE n=0',('adapter',)))
            after=c.snapshot()
        # Failed SQL must not claim exact zero rows. Rollback remains intact.
        with scope(c,'job.history'):
            try:
                def abort():
                    list(s.exec("INSERT INTO f16_q VALUES(-1,'rollback')"))
                    raise ValueError('synthetic-only')
                self.database.transaction(abort)
            except ValueError:pass
            try:s.exec('SELECT missing FROM f16_q')
            except Exception:pass
        c.enabled=False
        rollback=list(s.exec('SELECT count(*) n FROM f16_q WHERE n=-1'))[0]['n']
        # Sampling records the one row reached without forcing the remainder.
        c.enabled=p.get('enabled',True)
        with scope(c,'http.arena'):
            partial=s.exec('SELECT n FROM f16_q ORDER BY n')
            first=partial.next()
        # Workload timing: same query + complete consumption; enough iterations
        # to exceed timer granularity, not a production latency claim.
        loops=p.get('loops',1000)
        times={}
        for enabled in (False,True,True,False)*3:
            c.enabled=enabled
            began=time.perf_counter()
            iterations=0
            with scope(c,'http.family'):
                while iterations<loops or time.perf_counter()-began<1.0:
                    list(s.exec('SELECT n FROM f16_q WHERE n=0'))
                    iterations+=1
            times.setdefault(str(enabled),[]).append((time.perf_counter()-began)*1000/iterations)
        c.enabled=p.get('enabled',True)
        snapshot=c.snapshot()
        return Response.json({'n':p.get('n',3),'resultCount':len(result),'oracle':oracle,'beforeAdapter':before,'afterAdapter':after,'metrics':snapshot,'rollbackRows':rollback,'timingsMsPerCall':times,'partialDone':bool(first.done)})

'''

def run(port=21260):
    (ROOT/'work').mkdir(exist_ok=True)
    directory=Path(tempfile.mkdtemp(prefix='sql-f16-runtime-',dir=ROOT/'work'))
    token=secrets.token_urlsafe(36)
    worker=runtime.LocalWorker(directory,port,token,secrets.token_urlsafe(36))
    p=worker.project/'runtime/backend_worker.py';v=p.read_text(encoding='utf-8')
    needle='    async def _fetch(self, request):\n'
    assert needle in v
    v=v.replace(needle,PROBE+needle+"        if urlsplit(request.url).path=='/__ops/f16-probe':return await self.f16_probe(request)\n",1)
    p.write_text(v,encoding='utf-8')
    cfg=worker.project/'wrangler.jsonc';config=json.loads(cfg.read_text());config['vars']['MAM_TOAN_SQL_METRICS']='1';cfg.write_text(json.dumps(config))
    records=[]
    try:
        worker.start();client=runtime.HTTPClient(worker.origin)
        client.call('/__ops/sql-metrics',expected=404)
        auth={'Authorization':'Bearer '+token}
        previous=client.call('/__ops/sql-metrics',headers=auth)
        current=client.call('/__ops/sql-metrics',headers=auth)
        assert current['series']['ops.metrics']['execAttempts']==0,current
        assert sum(x['execAttempts']for x in previous['series'].values())==sum(x['execAttempts']for x in current['series'].values()),current
        for n in (0,1,10,50,200,1000):
            data=client.call('/__ops/f16-probe',{'n':n,'enabled':True,'loops':1000})
            assert data['resultCount']==n and data['rollbackRows']==0,data
            before=data['beforeAdapter']['series']['http.exam'];after=data['afterAdapter']['series']['http.exam']
            assert after['execAttempts']-before['execAttempts']==2,(n,before,after)
            # A transaction's initial schema inspection is real SQL and is
            # deliberately counted, not silently removed from the oracle.
            assert before['execAttempts']==data['oracle']['execAttempts'],(n,before,data['oracle'])
            assert before['rowsRead']==data['oracle']['rowsRead'],data
            assert before['rowsWritten']==data['oracle']['rowsWritten'],data
            history=data['metrics']['series']['job.history'];assert history['execErrors']==1 and history['unknownRows']==1,history
            arena=data['metrics']['series']['http.arena'];assert arena['partialCursors']==int(n>0),arena
            assert arena['rowsRead']<=1,arena
            assert 'synthetic-secret'not in json.dumps(data['metrics'])
            import statistics
            off=data['timingsMsPerCall']['False'];on=data['timingsMsPerCall']['True']
            threshold=max(.2,.05*statistics.median(off))
            delta50=statistics.median(on)-statistics.median(off)
            delta95=sorted(on)[-1]-sorted(off)[-1]
            assert max(delta50,delta95)<=threshold,(n,off,on,threshold)
            data['overheadGate']={'passed':True,'thresholdMs':threshold,'deltaP50Ms':delta50,'deltaP95Ms':delta95,'unit':'batch mean per call; not request p95','minimumBatchMs':1000}
            records.append(data)
        result={'passed':True,'syntheticOnly':True,'actualWorkerd':True,'privateExportZeroSQL':True,'directory':str(directory),'cases':records}
        (directory/'RESULT.json').write_text(json.dumps(result,indent=2))
        print(json.dumps({'passed':True,'syntheticOnly':True,'directory':str(directory),'cases':len(records)}),flush=True)
        return result
    finally:worker.stop()

if __name__=='__main__':run()
