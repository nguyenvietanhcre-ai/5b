"""Independent JS observations of actual metered cursors; no replayed rows."""
import json,secrets,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'cloudflare'),str(ROOT)]
import test_runtime as runtime

ORACLE='''export function tapSql(sql) {
  let last,calls=0;
  class TappedSql {
    exec(...args) { calls++;last=sql.exec(...args);return last; }
  }
  return {sql:new TappedSql(),executions(){return calls;},observe() {
    return JSON.stringify({read:last.rowsRead,written:last.rowsWritten});
  }};
}
'''

PROBE='''    async def f16_live_probe(self, request):
        from workers import import_from_javascript,python_to_rpc
        from backend.sql_metrics import scope
        from sql_meter import MeterCursor
        from sqlite_storage import Connection
        p=json.loads(await request.text())
        helper=import_from_javascript('qa_cursor_oracle.mjs')
        c=self.database.metrics
        s=self.database.storage.sql
        c.configure(enabled=False,live_cursor=True)
        list(s.exec('CREATE TABLE IF NOT EXISTS f16_live(n INTEGER PRIMARY KEY,v TEXT)'))
        list(s.exec('DELETE FROM f16_live'))
        list(s.exec("WITH RECURSIVE q(n) AS (VALUES(0) UNION ALL SELECT n+1 FROM q WHERE n<4999) INSERT INTO f16_live SELECT n,'synthetic-secret@example.test' FROM q"))
        c.configure(enabled=True,live_cursor=True)
        # Tap the original cursor before the production facade and SDK convert
        # it; the independent oracle neither consumes nor wraps returned rows.
        control=helper.tapSql(python_to_rpc(s.inner))
        from sql_meter import MeterSql
        s=MeterSql(type(s.inner)(control.sql),c)
        self.database.storage.sql=s
        oracle=control.observe
        cases=[]
        for n in (0,1,10,50,200,1000,5000):
            for method in ('next','iter','raw','raw-array','array','mixed','two-raw','partial','one'):
                c.configure(enabled=False,live_cursor=True)
                c.configure(enabled=True,live_cursor=True)
                with scope(c,'http.exam'):
                    cursor=s.exec('SELECT n FROM f16_live WHERE n<? ORDER BY n',n)
                    initial=json.loads(str(oracle()))
                    count=0;error=False
                    if method=='next':
                        while True:
                            value=cursor.next()
                            if value.done:break
                            count+=1
                    elif method=='iter':count=len(list(cursor))
                    elif method=='raw':count=len(list(cursor.raw()))
                    elif method=='raw-array':count=len(cursor.raw().toArray())
                    elif method=='array':count=len(cursor.toArray())
                    elif method=='mixed':
                        value=cursor.raw().next();count+=int(not value.done)
                        value=cursor.next();count+=int(not value.done)
                        count+=len(cursor.toArray())
                    elif method=='two-raw':
                        first=cursor.raw();second=cursor.raw()
                        count+=int(not first.next().done)
                        count+=int(not second.next().done)
                        count+=len(cursor.toArray())
                    elif method=='partial':count=int(not cursor.next().done)
                    elif method=='one':
                        try:cursor.one();count=1
                        except Exception:error=True
                    final=json.loads(str(oracle()))
                    measured=c.snapshot()['series']['http.exam']
                    cases.append({'n':n,'method':method,'count':count,'error':error,'initial':initial,
                                  'final':final,'measured':measured})
                    # Re-observation cannot add rows or change position.
                    before=c.snapshot();c.snapshot();c.snapshot()
                    assert c.snapshot()==before
        # Telemetry method resolution fails before SQL, on every retry too.
        from types import SimpleNamespace
        fallback_cases=[]
        original_bridge,original_exec=s.bridge,s.scoped_exec
        for bad in(SimpleNamespace(),SimpleNamespace(execScoped='not-callable')):
            s.bridge=bad;s.scoped_exec=None
            for _ in range(2):
                c.configure(enabled=False,live_cursor=True);c.configure(enabled=True,live_cursor=True)
                with scope(c,'http.exam'):
                    before_execs=int(control.executions())
                    rows=s.exec('SELECT n FROM f16_live WHERE n<10 ORDER BY n').toArray()
                    observed=c.snapshot()
                    assert len(rows)==10 and int(control.executions())==before_execs+1
                    assert observed['observationLoss']and observed['rowAccounting']=='lower-bound'
                    assert observed['series']['http.exam']['execAttempts']==1
                    assert observed['series']['http.exam']['execErrors']==0
                    fallback_cases.append({'once':True,'returnedRows':10,'observationLoss':True})
        s.bridge,s.scoped_exec=original_bridge,original_exec
        # Late raw/native cursors cannot pollute a reset epoch, including errors.
        c.configure(enabled=False,live_cursor=True)
        c.configure(enabled=True,live_cursor=True)
        with scope(c,'http.exam'):
            old=s.exec('SELECT n FROM f16_live WHERE n<10 ORDER BY n');old.next()
            old_raw=s.exec('SELECT n FROM f16_live WHERE n<10 ORDER BY n').raw();old_raw.next()
        c.configure(enabled=False,live_cursor=True)
        c.configure(enabled=True,live_cursor=True)
        reset_snapshot=c.snapshot()
        assert len(old.toArray())==9 and len(old_raw.toArray())==9
        try:old.one()
        except Exception:pass
        assert c.snapshot()==reset_snapshot
        # An abandoned current cursor is lower-bound until the caller drains it.
        from backend.sql_metrics import CURRENT
        scope_token=CURRENT.set(None)
        unscoped=s.exec('SELECT n FROM f16_live WHERE n<10 ORDER BY n')
        assert c.snapshot()['rowAccounting']=='lower-bound'
        unscoped.raw().toArray()
        complete=c.snapshot();assert complete['rowAccounting']=='observed-complete'
        assert complete['series']['unscoped']['execAttempts']==1
        CURRENT.reset(scope_token)
        extended={'lateRawAndNativeEpochIsolated':True,'unscopedComplete':complete,'fallbackCases':fallback_cases}
        # Direct writes, trigger/index work and adapter metadata remain physical
        # statements; collector never executes a replacement query.
        c.configure(enabled=False,live_cursor=True)
        list(s.exec('CREATE TABLE IF NOT EXISTS f16_audit(v INTEGER)'))
        list(s.exec('CREATE INDEX IF NOT EXISTS f16_idx ON f16_live(v)'))
        list(s.exec('CREATE TRIGGER IF NOT EXISTS f16_trigger AFTER UPDATE ON f16_live BEGIN INSERT INTO f16_audit VALUES(new.n);END'))
        c.configure(enabled=True,live_cursor=True)
        writes=[]
        with scope(c,'http.staff'):
            for statement in ("UPDATE f16_live SET v='changed' WHERE n=0",
                              "INSERT INTO f16_live(n,v) VALUES(6000,'qa') ON CONFLICT(n) DO UPDATE SET v=excluded.v",
                              'DELETE FROM f16_live WHERE n=6000'):
                c.configure(enabled=False,live_cursor=True)
                c.configure(enabled=True,live_cursor=True)
                cursor=s.exec(statement);list(cursor)
                writes.append({'oracle':json.loads(str(oracle())),
                               'meter':c.snapshot()['series']['http.staff']})
        c.configure(enabled=False,live_cursor=True)
        c.configure(enabled=True,live_cursor=True)
        with scope(c,'http.staff'):
            self.database.run(lambda:Connection(self.database).execute("UPDATE f16_live SET v='adapter' WHERE n=0"))
        adapter=c.snapshot()
        with scope(c,'job.history'):
            try:
                def fail():
                    list(s.exec('INSERT INTO f16_audit VALUES(-1)'))
                    raise ValueError('synthetic rollback')
                self.database.transaction(fail)
            except ValueError:pass
            try:s.exec('SELECT missing FROM f16_live')
            except Exception:pass
        result=c.snapshot()
        c.configure(enabled=False,live_cursor=True)
        rolled_back=int(s.exec('SELECT count(*) n FROM f16_audit WHERE v=-1').one()['n'])
        c.configure(enabled=True,live_cursor=True)
        return Response.json({'cases':cases,'writes':writes,'adapter':adapter,'rollbackRows':rolled_back,'metrics':result,'extended':extended})

'''

def run(port=22417):
    (ROOT/'work').mkdir(exist_ok=True)
    directory=Path(tempfile.mkdtemp(prefix='f16-live-runtime-',dir=ROOT/'work'))
    token=secrets.token_urlsafe(36)
    worker=runtime.LocalWorker(directory,port,token,secrets.token_urlsafe(36))
    (worker.project/'runtime/qa_cursor_oracle.mjs').write_text(ORACLE,encoding='utf-8')
    config=worker.project/'wrangler.jsonc';cfg=json.loads(config.read_text())
    cfg['vars'].update(MAM_TOAN_SQL_METRICS='1',MAM_TOAN_SQL_LIVE_CURSOR_V2='1')
    next(rule for rule in cfg['rules'] if rule['type']=='ESModule')['globs'].append('**/qa_cursor_oracle.mjs')
    config.write_text(json.dumps(cfg),encoding='utf-8')
    target=worker.project/'runtime/backend_worker.py';code=target.read_text(encoding='utf-8')
    needle='    async def _fetch(self, request):\n';assert code.count(needle)==1
    target.write_text(code.replace(needle,PROBE+needle+"        if urlsplit(request.url).path=='/__ops/f16-live-probe':return await self.f16_live_probe(request)\n"),encoding='utf-8')
    try:
        worker.start();client=runtime.HTTPClient(worker.origin)
        client.call('/__ops/sql-metrics',expected=404)
        result=client.call('/__ops/f16-live-probe',{})
        for case in result['cases']:
            m,o=case['measured'],case['final']
            assert m['execAttempts']==1 and m['unknownRows']==0,case
            assert (m['rowsRead'],m['rowsWritten'])==(o['read'],o['written']),case
            partial=case['method']=='partial' and case['n']>0 or case['method']=='one' and case['n']!=1
            assert m['partialCursors']==int(partial),case
            assert m['consumeErrors']==int(case['error']),case
            if case['method'] not in ('one','partial'):assert case['count']==case['n'],case
        assert any(x['final']['read']>x['initial']['read'] for x in result['cases']),result
        for w in result['writes']:
            assert w['meter']['rowsRead']==w['oracle']['read'],w
            assert w['meter']['rowsWritten']==w['oracle']['written'],w
        assert result['rollbackRows']==0,result
        assert result['metrics']['series']['job.history']['execErrors']==1,result
        assert 'synthetic-secret' not in json.dumps(result['metrics'])
        headers={'Authorization':'Bearer '+token}
        a=client.call('/__ops/sql-metrics',headers=headers)
        b=client.call('/__ops/sql-metrics',headers=headers)
        assert sum(v['execAttempts'] for v in a['series'].values())==sum(v['execAttempts'] for v in b['series'].values())
        assert client.last_headers['cache-control']=='no-store'
        assert len(json.dumps(b).encode())<=65536
        result.update(passed=True,syntheticOnly=True,actualWorkerd=True,independentJSOracle=True,
                      privateExportZeroSQL=True,directory=str(directory))
        (directory/'RESULT.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        print(json.dumps({'passed':True,'cases':len(result['cases']),'directory':str(directory)}),flush=True)
        return result
    finally:worker.stop()

if __name__=='__main__':run()
