"""Authenticated report prepare/replay on real Workerd, fake stores only."""
import hashlib,json,secrets,sqlite3,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'cloudflare')]
import test_runtime as runtime
import test_mail_delivery as fixture
from test_progress_read_batch import seed
from backend import platform_api as api,history_index as history,group_game_results as games,journey_source_work as source,journey_projection as journey

PROBE='''    async def _fetch(self,request):
        path=urlsplit(request.url).path
        if path=='/__ops/qa-report-state':
            if request.headers.get('Authorization')!='Bearer '+self.env.OPERATOR_TOKEN:return Response('denied',status=403)
            import hashlib
            from backend import platform_api as api
            p=json.loads(await request.text())
            def inspect():
                with api.connect(self.database)as db:
                    rows=[dict(r)for r in db.execute('SELECT id,state,snapshot_json FROM mail_reports WHERE family_id=?',(p['familyId'],))]
                    return {'reports':[{'id':r['id'],'state':r['state'],'snapshot':json.loads(r['snapshot_json']),
                        'digest':hashlib.sha256(r['snapshot_json'].encode()).hexdigest()}for r in rows],
                        'outbox':db.execute('SELECT count(*)FROM mail_outbox').fetchone()[0]}
            return Response.json(self.database.run(inspect))
        if path!='/api/staff/email/prepare':return await self._real_fetch(request)
        from backend import mail_delivery as mail
        from datetime import datetime
        old_clock=mail.instant
        fixed=datetime(2026,12,13,6,45,tzinfo=mail.VN)
        # Freeze only this test request's report clock, as in existing QA.
        # Do not change API/trial/alarm clocks or install a production route.
        mail.instant=lambda at=None:old_clock(at if at is not None else fixed)
        self.database.metrics.configure(enabled=False,live_cursor=self.env.MAM_TOAN_SQL_LIVE_CURSOR_V2=='1')
        self.database.metrics.configure(enabled=True,live_cursor=self.env.MAM_TOAN_SQL_LIVE_CURSOR_V2=='1')
        try:return await self._real_fetch(request)
        finally:mail.instant=old_clock

'''

def run(port=22430):
    (ROOT/'work').mkdir(exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='report-snapshot-runtime-',dir=ROOT/'work'))
    case=fixture.MailTests(methodName='test_registration_sends_zero_mail');case.setUp();workers=[]
    try:
        ids=case.children()
        connection=sqlite3.connect(case.path,isolation_level=None);connection.row_factory=sqlite3.Row
        try:
            connection.execute('PRAGMA foreign_keys=ON')
            for index,sid in enumerate(ids):seed(connection,3,sid=sid,exam_start=10001+index*2000,foreign=False)
            connection.execute("UPDATE accounts SET vip_plus_expires_at='2099-01-01T00:00:00Z'")
        finally:connection.close()
        with api.connect(case.path,True)as db:
            for _ in range(10000):
                history.tick(db,limit=64)
                if db.execute('SELECT ready FROM practice_history_work_v2').fetchone()[0]:break
            else:raise AssertionError('Fake history failed to converge')
            db.execute('UPDATE practice_history_work_v2 SET enabled=1')
            while not games.backfill(db,limit=64)['complete']:pass
            db.execute('UPDATE group_game_result_work_v1 SET enabled=1,capture_enabled=1')
            while not source.backfill(db):pass
            db.execute('UPDATE journey_control_v3 SET enabled=1,capture_enabled=1,processing_enabled=1')
        for _ in range(10000):
            with api.connect(case.path,True)as db:state=journey.tick(db,finalize_due=False)
            assert not state.get('failed'),state
            if state.get('idle'):break
        else:raise AssertionError('Fake journey failed to converge')
        payload,_=runtime.transfer_payload(case.path,folder)
        records=[]
        for live in (False,True):
            directory=folder/('live'if live else'legacy');directory.mkdir()
            token=secrets.token_urlsafe(36)
            worker=runtime.LocalWorker(directory,port+int(live),token,secrets.token_urlsafe(36));workers.append(worker)
            file=worker.project/'runtime/backend_worker.py';code=file.read_text();needle='    async def _fetch(self, request):\n'
            assert code.count(needle)==1
            file.write_text(code.replace(needle,PROBE+'    async def _real_fetch(self, request):\n',1))
            config=worker.project/'wrangler.jsonc';cfg=json.loads(config.read_text())
            cfg['vars'].update(MAM_TOAN_SQL_METRICS='1',MAM_TOAN_SQL_LIVE_CURSOR_V2=str(int(live)),
                MAM_TOAN_REPORT_SNAPSHOT_V1='1',MAM_TOAN_ARENA_READ_BATCH_V1='1',MAM_TOAN_PROGRESS_READ_BATCH_V1='1')
            config.write_text(json.dumps(cfg));worker.start()
            client=runtime.HTTPClient(worker.origin);auth={'Authorization':'Bearer '+token}
            client.call('/__ops/import',payload,headers=auth)
            denied=runtime.HTTPClient(worker.origin)
            denied.call('/api/staff/email/prepare',{'familyId':case.fid,'week':'2026-12-06'},expected=401)
            assert client.call('/__ops/qa-report-state',{'familyId':case.fid},headers=auth)['reports']==[]
            client.call('/api/staff/login',{'login':'test-admin','password':'test-password'})
            created=client.call('/api/staff/email/prepare',{'familyId':case.fid,'week':'2026-12-06'})
            first=client.call('/__ops/qa-report-state',{'familyId':case.fid},headers=auth)
            assert len(first['reports'])==1 and first['outbox']==0,first
            snapshot=first['reports'][0]['snapshot']
            assert len(snapshot['children'])==2 and [len(child['exercises'])for child in snapshot['children']]==[3,3],snapshot
            replay=client.call('/api/staff/email/prepare',{'familyId':case.fid,'week':'2026-12-06'})
            second=client.call('/__ops/qa-report-state',{'familyId':case.fid},headers=auth)
            assert replay==created and first==second,(created,replay,first,second)
            metrics=client.call('/__ops/sql-metrics',headers=auth)
            assert metrics['series']['http.staff']['rowsWritten']==0,metrics
            records.append({'liveV2':live,'created':created,'state':first,'replay':replay,'metrics':metrics})
            worker.stop();workers.remove(worker)
        assert records[0]['state']['reports'][0]['digest']==records[1]['state']['reports'][0]['digest'],records
        result={'passed':True,'syntheticOnly':True,'actualWorkerd':True,'realHttpAuthAndPreflightReplay':True,
                'snapshotFlagOnBothMeterModes':True,'allModelsOn':True,'replayNoWrites':True,
                'paidCalls':0,'emailsSent':0,'records':records,'directory':str(folder)}
        (folder/'RESULT.json').write_text(json.dumps(result,indent=2))
        print(json.dumps({'passed':True,'meterModes':2,'receipt':str(folder/'RESULT.json')}),flush=True)
        return result
    finally:
        for worker in workers:worker.stop()
        case.doCleanups()

if __name__=='__main__':run()
