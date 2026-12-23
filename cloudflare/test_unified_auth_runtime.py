"""Current guest/family/bootstrap contract over real local HTTP and DO storage."""
import json,secrets,sqlite3,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'cloudflare')]
import test_runtime as runtime
from backend.database import initialize
from backend import platform_api as api
from backend.website_legal import VERSION

class FamilyHTTP(runtime.HTTPClient):
 def __init__(self,origin):super().__init__(origin);self.context=''
 def call(self,path,body=None,**kwargs):
  headers={'X-Family-Context':self.context,**kwargs.pop('headers',{})}
  value=super().call(path,body,headers=headers,**kwargs)
  if isinstance(value,dict):self.context=value.get('context',self.context)
  return value

def exercise(origin):
 assert origin.startswith('http://127.0.0.1:')and not origin.endswith(':8765')
 guest=FamilyHTTP(origin);results=[]
 for view in ['identity','profile','study']:
  value=guest.call('/api/v1/page-bootstrap?view='+view)
  assert value['snapshot']['authenticated'] is False
  assert 'initialReads'not in value
 results.append('guest-bootstrap-no-login-loop-or-private-seed')
 clients=[];ids=[]
 for i in range(2):
  client=FamilyHTTP(origin);email='unified-'+str(i)+'-'+secrets.token_hex(5)+'@example.invalid'
  config=client.call('/api/family/config');assert config['legalVersion']==VERSION
  state=client.call('/api/family/register',{'email':email,'password':'synthetic-family-password','requestKey':secrets.token_hex(16),
       'legalConsent':{'accepted':True,'version':VERSION,'name':'Synthetic QA parent','contact':email,'role':'parent'}})
  assert state['authenticated']
  state=client.call('/api/family/children/add',{'name':'Con QA '+str(i+1),'age':10,'requestKey':secrets.token_hex(16)})
  sid=state['addedChildId'];state=client.call('/api/family/select',{'childId':sid});assert state['authenticated']
  for view in ['identity','profile','study']:
   value=client.call('/api/v1/page-bootstrap?view='+view);assert value['snapshot']['authenticated']
  clients.append((client,email));ids.append(sid)
 results.append('two-isolated-families-register-select-bootstrap')
 a,email=clients[0];b,_=clients[1]
 # The current Native contract conceals the existence of another family's child.
 a.call('/api/family/select',{'childId':ids[1]},expected=404)
 a.call('/api/family/select',{'childId':ids[0]},headers={'Origin':'https://foreign.example.invalid'},expected=403)
 a.call('/api/family/select',{'childId':ids[0]},headers={'X-CSRF-Token':'synthetic-invalid'},expected=403)
 a.call('/api/v1/page-bootstrap?view=profile&studentId='+str(ids[1]),expected=400)
 assert a.call('/api/v1/page-bootstrap?view=profile')['snapshot']['authenticated']
 results.append('foreign-owner-origin-csrf-and-principal-selector-rejected')
 a.call('/api/family/logout',{});assert a.call('/api/v1/page-bootstrap?view=identity')['snapshot']['authenticated']is False
 a.call('/api/family/login',{'email':email,'password':'synthetic-family-password','remember':True})
 a.call('/api/family/select',{'childId':ids[0]})
 assert a.call('/api/v1/page-bootstrap?view=profile')['snapshot']['authenticated']
 a.call('/api/family/login',{'email':email,'password':'wrong-synthetic-password'},expected=401)
 results.append('logout-guest-relogin-and-wrong-password')
 return a,results

def run(port=22437):
 directory=Path(tempfile.mkdtemp(prefix='unified-auth-http-',dir=ROOT/'work'));worker=None
 try:
  path=directory/'synthetic.sqlite3';initialize(path);api.seed_catalog(path)
  with sqlite3.connect(path)as db:
   db.execute('CREATE TABLE clean_release_state(id INTEGER PRIMARY KEY,transfer_sha256 TEXT NOT NULL,ready INTEGER NOT NULL,observed_chunks INTEGER NOT NULL)')
   db.execute("INSERT INTO clean_release_state VALUES(1,'synthetic',1,0)")
   db.execute('CREATE TABLE school_source_chunks(name TEXT NOT NULL,part INTEGER NOT NULL,data BLOB NOT NULL,sha256 TEXT NOT NULL,PRIMARY KEY(name,part))WITHOUT ROWID')
  payload,_=runtime.transfer_payload(path,directory)
  token=secrets.token_urlsafe(36);worker=runtime.LocalWorker(directory,port,token,secrets.token_urlsafe(36),modern_features=True)
  cfgpath=worker.project/'wrangler.jsonc';cfg=json.loads(cfgpath.read_text())
  flags={k:'1'for k in ['MAM_TOAN_SQL_METRICS','MAM_TOAN_SQL_LIVE_CURSOR_V2','MAM_TOAN_SQL_RESULTLESS_V1','MAM_TOAN_SQL_KNOWN_WRITERS_V1','MAM_TOAN_ARENA_JOURNAL_V1','MAM_TOAN_ARENA_READ_BATCH_V1','MAM_TOAN_ARENA_CANDIDATES_V2','MAM_TOAN_PROGRESS_READ_BATCH_V1','MAM_TOAN_REPORT_SNAPSHOT_V1','MAM_TOAN_IDLE_WORKERS_V1','MAM_TOAN_BOSS_BOARD_V1','MAM_TOAN_BULK_F14','MAM_TOAN_SCHOOL_READ_V1','SCHEDULER_DUE_V1']}
  cfg['vars'].update(flags);cfg['vars'].update(MAM_TOAN_AI_ENABLED='0',MAM_TOAN_MAIL_PROVIDER='disabled',MAM_TOAN_SEPAY_ENABLED='0')
  cfgpath.write_text(json.dumps(cfg),encoding='utf8')
  (worker.project/'runtime/clean-source-manifest.json').write_text(json.dumps({'chunks':0,'files':{},'sourceSha256':'f'*64}))
  worker.start();operator=runtime.HTTPClient(worker.origin)
  operator.call('/__ops/import',payload,headers={'Authorization':'Bearer '+token})
  worker.stop();cfg['vars']['MAM_TOAN_CLEAN_LIBRARY']='1';cfgpath.write_text(json.dumps(cfg),encoding='utf8');worker.start()
  client,checks=exercise(worker.origin)
  worker.stop();worker.start()
  assert client.call('/api/v1/page-bootstrap?view=profile')['snapshot']['authenticated']
  checks.append('remembered-family-and-child-survive-real-worker-restart')
  metrics=operator.call('/__ops/sql-metrics',headers={'Authorization':'Bearer '+token})
  assert 'example.invalid'not in json.dumps(metrics)
  assert metrics['observationLoss']is False
  output={'passed':True,'syntheticOnly':True,'actualWorkerdHTTP':True,'sharedCanonicalCore':True,'cleanLibrary':True,'checks':checks,'directory':str(directory),'noPaidAI':True,'noEmailSent':True,'publicResourcesTouched':False}
  (directory/'RESULT.json').write_text(json.dumps(output,indent=2));print(json.dumps(output));return output
 finally:
  if worker:worker.stop()

if __name__=='__main__':run()
