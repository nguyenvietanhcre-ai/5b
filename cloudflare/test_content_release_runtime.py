"""Real DO storage, sealed content bytes, closed app gate, synthetic SVG only."""
import hashlib,json,secrets,sys,tempfile,os,sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'cloudflare')]
import test_runtime as runtime
from backend.database import initialize
import test_content_release as fixtures

def run(port=22443):
 directory=Path(tempfile.mkdtemp(prefix='content-append-http-',dir=ROOT/'work'));worker=None
 fixture=fixtures.ContentReleaseTests();fixture.setUp()
 try:
  source=directory/'source.sqlite3'
  schema_fixture=os.environ.get('FIVEBMATH_OLD_CONTENT_SCHEMA')
  if schema_fixture:
   schema=json.loads(Path(schema_fixture).read_text(encoding='utf8'))['schema']
   names=json.loads(Path(os.environ['FIVEBMATH_OLD_CONTENT_MIGRATIONS']).read_text(encoding='utf8'))['names']
   with sqlite3.connect(source)as db:
    for kind in ['table','index','view','trigger']:
     for row in schema:
      if row['type']==kind and row['sql']and not row['name'].startswith('sqlite_'):db.execute(row['sql'])
    db.executemany('INSERT INTO schema_migrations(name,applied_at)VALUES(?,?)',[(n,'2026-01-01T00:00:00Z')for n in names])
  else:initialize(source)
  payload,_=runtime.transfer_payload(source,directory)
  fixture.manifest['migrationCount']=len(list((ROOT/'backend/migrations').glob('*.sql')));fixture.seal()
  token=secrets.token_urlsafe(36);worker=runtime.LocalWorker(directory,port,token,secrets.token_urlsafe(36),modern_features=True)
  cfgpath=worker.project/'wrangler.jsonc';cfg=json.loads(cfgpath.read_text());cfg['vars'].update(RELEASE_ID='c'*40,MAM_TOAN_CONTENT_RELEASE_ID=fixture.id,MAM_TOAN_SQL_METRICS='1',MAM_TOAN_SQL_LIVE_CURSOR_V2='1')
  cfgpath.write_text(json.dumps(cfg),encoding='utf8')
  (worker.project/'runtime/content-release-manifest.json').write_text(json.dumps(fixture.manifest),encoding='utf8')
  worker.start();client=runtime.HTTPClient(worker.origin);auth={'Authorization':'Bearer '+token}
  client.call('/__ops/import',payload,headers=auth)
  migrated=client.call('/__ops/content-release',{'action':'migrate'},headers=auth)
  assert migrated['migrationCount']==fixture.manifest['migrationCount']
  client.call('/__ops/content-release',{'action':'begin'},expected=404)
  client.call('/api/v1/page-bootstrap?view=identity',expected=503,raw=True)
  client.call('/__ops/content-release',{'action':'begin'},headers=auth)
  client.call('/__ops/content-release',fixture.body+b' ',headers=auth,expected=409)
  first=client.call('/__ops/content-release',fixture.body,headers=auth);assert first['inserted']==1 and first['inserted_rows']==1
  client.call('/__ops/content-release',{'action':'finalize'},headers=auth,expected=409)
  assert client.call('/__ops/content-release',fixture.body,headers=auth)['replayed']
  client.call('/__ops/content-release',{'action':'audit','table':'local_lesson_assets'},headers=auth)
  assert client.call('/__ops/content-release',{'action':'finalize'},headers=auth)['complete']==1
  worker.stop();worker.start()
  state=client.call('/__ops/content-release',fixture.body,headers=auth);assert state['replayed']and state['inserted_rows']==1
  metrics=client.call('/__ops/sql-metrics',headers=auth);assert metrics['observationLoss']is False
  assert not any(row['unknownRows']for row in metrics['series'].values())
  worker.stop();cfg['vars']['MAM_TOAN_CONTENT_RELEASE_ID']='';cfgpath.write_text(json.dumps(cfg));worker.start()
  client.call('/__ops/content-release',{'action':'begin'},headers=auth,expected=409)
  result={'passed':True,'syntheticOnly':True,'actualWorkerdHTTP':True,'closedGate503':True,'unauthorized404':True,'sealedPartMismatch409':True,'auditRequired':True,'restartRetryNoDuplicate':True,'disabledAfterRelease409':True,'noUnknownPhysicalRows':True,'existingActualBSchemaRehearsed':bool(schema_fixture),'migrationCount':migrated['migrationCount'],'directory':str(directory)}
  (directory/'RESULT.json').write_text(json.dumps(result,indent=2));print(json.dumps(result));return result
 finally:
  fixture.doCleanups()
  if worker:worker.stop()

if __name__=='__main__':run()
