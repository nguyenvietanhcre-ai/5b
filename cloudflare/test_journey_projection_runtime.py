"""Actual Python Workerd: durable F05 backlog, fair owners and atomic views."""
import json,secrets,sqlite3,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'cloudflare')]
from backend.database import initialize
from backend import platform_api as api,student_skill_summary as legacy,journey_source_work as source
import test_runtime as runtime

def fixture(path,count,questions):
 initialize(path)
 with sqlite3.connect(path)as db:
  db.row_factory=sqlite3.Row
  for sid in(1,2):db.execute('INSERT INTO students(id,student_code,full_name,grade_level)VALUES(?,?,?,5)',(sid,'F05-'+str(sid),'Synthetic runtime owner'))
  db.execute("INSERT INTO staff_users(id,login,full_name,password_hash,role,created_at)VALUES(1,'f05-qa','Synthetic','not-a-login','admin','2026-01-01T00:00:00Z')")
  for skill in('qa-a','qa-b'):db.execute('INSERT INTO learning_skills VALUES(?,?,5,\'[]\',\'\',2,80,1,?)',(skill,skill,'2026-01-01T00:00:00Z'))
  for i in range(max(20,questions)):db.execute('INSERT INTO learning_question_tags VALUES(?,?,?,\'qa\',\'3\',NULL,?)',('context:qa-'+str(i),'canonical:'+str(i),api.packed(['qa-a','qa-b']),'2026-01-01T00:00:00Z'))
  for sid,n in((1,count),(2,1)):
   for i in range(n):
    key='f05-'+str(sid)+'-'+str(i);qs=[{'sourceKey':'context:qa-'+str((i+j)%max(20,questions)),'label':str(j+1),'prompt':[{'type':'text','text':'Tính 1 + 1.'}],'mode':'typed','options':[],'answer':'2','rubric':[{'id':'r','label':'Kết quả','maxPoints':1}],'skills':['qa-a','qa-b'],'grading':{'answer':'2'},'solution':[]}for j in range(questions)]
    spec=api.packed({'questions':qs,'equivalenceKey':'qa-matrix'});when='2026-01-01T00:00:00Z';earned=questions if i%2 else 0
    db.execute("INSERT INTO learning_events(id,title,kind,grade,month,opens_at,closes_at,results_at,duration_minutes,snapshot_json,status,created_by,created_at)VALUES(?,'Synthetic event','curriculum',5,'2026-01',?,?,?,10,?,'published',1,?)",(key,when,'2099-01-01T00:00:00Z',when,spec,when))
    db.execute('INSERT INTO learning_event_attempts(id,event_id,student_id,started_at,due_at,submitted_at,first_attempt,earned,maximum,grading_json,published_at)VALUES(?,?,?,?,?,?,1,?,?,?,?)',(key,key,sid,when,'2099-01-01T00:00:00Z',when,earned,questions,api.packed([{'score':1 if earned else 0}for _ in qs]),when))
  db.commit();oracle=sqlite3.connect(':memory:');oracle.row_factory=sqlite3.Row;db.backup(oracle)
  for sid in(1,2):legacy.refresh(oracle,sid,5,finalize_due=False)
  expected={sid:legacy._render(oracle,sid,5,oracle.execute('SELECT *FROM student_journey_state WHERE student_id=?',(sid,)).fetchone())for sid in(1,2)};oracle.close()
  for value in expected.values():value.pop('revision')
  while not source.backfill(db):pass
  return expected

def run(port=19980,count=1000,questions=1):
 if not 1<=count<=1000 or not 1<=questions<=200:raise ValueError('Invalid synthetic size')
 (ROOT/'work').mkdir(exist_ok=True);directory=Path(tempfile.mkdtemp(prefix='f05-runtime-',dir=ROOT/'work'));worker=None
 node_root=next(p for p in(ROOT,*ROOT.parents)if(p/'node_modules/wrangler/bin/wrangler.js').is_file());start=runtime.LocalWorker.start
 class Local(runtime.LocalWorker):
  def start(self):
   runtime.ROOT=node_root
   try:return start(self)
   finally:runtime.ROOT=ROOT
 try:
  path=directory/'synthetic.sqlite3';expected=fixture(path,count,questions);payload,_=runtime.transfer_payload(path,directory);operator=secrets.token_urlsafe(36);worker=Local(directory,port,operator,secrets.token_urlsafe(36),modern_features=True)
  (worker.project/'runtime/qa_f05.py').write_text((ROOT/'cloudflare/fixtures/journey_projection_worker.txt').read_text(),encoding='utf-8');cfgfile=worker.project/'wrangler.jsonc';cfg=json.loads(cfgfile.read_text());cfg['main']='runtime/qa_f05.py';cfg['vars']['SCHEDULER_DUE_V1']='0';cfgfile.write_text(json.dumps(cfg))
  worker.start();client=runtime.HTTPClient(worker.origin);client.call('/__ops/import',payload,headers={'Authorization':'Bearer '+operator});samples=[];started=time.perf_counter();published=set();other=None;restarted=False
  for i in range(6000):
   value=client.call('/__f05/tick',{});result=value['result'];metric={k:v for k,v in value['metrics'].items()if k!='statements'};samples.append({'result':result,'metrics':metric,'seconds':value['seconds']})
   if result.get('failed'):client.call('/__f05/tick-unsafe',{});raise AssertionError(result)
   if result.get('idle'):break
   if result.get('sid')==2 and other is None:other=i
   assert result.get('references',0)<=10 and result.get('questions',0)<=200
   assert (result.get('aggregation')or{}).get('units',0)<=200
   if result.get('published'):published.add(result['sid'])
   if result.get('sid')==1 and 1 not in published:assert client.call('/__f05/read',{'sid':1})['result']is None
   if i==min(150,count//2+10):worker.stop();worker.start();client=runtime.HTTPClient(worker.origin);restarted=True
  else:raise AssertionError('F05 did not converge')
  for sid in(1,2):
   actual=client.call('/__f05/read',{'sid':sid});actual['result'].pop('revision');assert actual['result']==expected[sid],sid;assert actual['metrics']['rowsWritten']==0
  # Exercise the actual alarm dispatcher after the deterministic manual-budget
  # run. Regrading one retained result must converge without a foreground tick.
  initial=client.call('/__f05/read',{'sid':1})['result'];client.call('/__f05/enable',{});worker.stop();cfg['vars']['SCHEDULER_DUE_V1']='1';cfgfile.write_text(json.dumps(cfg));worker.start();client=runtime.HTTPClient(worker.origin)
  changed='f05-1-'+str(count-1);wanted=0 if(count-1)%2 else 1;client.call('/__f05/mutate',{'id':changed,'score':wanted});alarm_started=time.perf_counter()
  while time.perf_counter()-alarm_started<120:
   visible=client.call('/__f05/read',{'sid':1});value=visible['result']
   if value and value['revision']>initial['revision']:break
   time.sleep(.1)
  else:raise AssertionError('F05 alarm did not converge without foreground projection')
  alarm_elapsed=time.perf_counter()-alarm_started;assert visible['metrics']['rowsWritten']==0
  with sqlite3.connect(path)as db:
   db.row_factory=sqlite3.Row;db.execute('UPDATE journey_control_v3 SET enabled=0,capture_enabled=0');db.execute('UPDATE learning_event_attempts SET earned=?,grading_json=?WHERE id=?',(wanted*questions,api.packed([{'score':wanted}for _ in range(questions)]),changed));legacy.refresh(db,1,5,finalize_due=False);wanted_dto=legacy._render(db,1,5,db.execute('SELECT *FROM student_journey_state WHERE student_id=1').fetchone());wanted_dto.pop('revision')
  actual_dto=dict(value);actual_dto.pop('revision');assert actual_dto==wanted_dto,'Alarm regrade differs from independent legacy oracle'
  assert other is not None and other<=1
  (directory/'SAMPLES.json').write_text(json.dumps(samples,indent=2))
  worst=max(samples,key=lambda v:v['metrics']['sql'])
  assert worst['metrics']['sql']<=160,'F05 unit SQL budget exceeded: '+json.dumps(worst)
  assert max(v['metrics']['rowsRead']for v in samples)<=5000,'F05 unit rescanned an unbounded source set'
  report={'passed':True,'actualPythonWorkerd':True,'syntheticOnly':True,'directory':str(directory),'count':count,'questions':questions,'ticks':len(samples),'firstOtherStudentTick':other,'seconds':time.perf_counter()-started,'maxSQL':max(v['metrics']['sql']for v in samples),'maxRowsRead':max(v['metrics']['rowsRead']for v in samples),'maxRowsWritten':max(v['metrics']['rowsWritten']for v in samples),'maxUnitSeconds':max(v['seconds']for v in samples),'restartDuringBuild':restarted,'noPartialSnapshot':True,'goldenDTO':True,'readWrites':0,'paidCalls':0}
  ordered=sorted(v['seconds']for v in samples);report.update(p95UnitSeconds=ordered[int((len(ordered)-1)*.95)],unitsOver200ms=sum(v>.2 for v in ordered),wallBudgetIsCooperative=True)
  report.update(actualAlarmRegrade=True,alarmConvergenceSeconds=alarm_elapsed,alarmReadWrites=0)
  (directory/'SAMPLES.json').write_text(json.dumps(samples,indent=2));(directory/'RESULT.json').write_text(json.dumps(report,indent=2));print(json.dumps(report));return report
 finally:
  if worker:worker.stop()

if __name__=='__main__':
 import argparse
 p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=19980);p.add_argument('--count',type=int,default=1000);p.add_argument('--questions',type=int,default=1);args=p.parse_args();run(args.port,args.count,args.questions)
