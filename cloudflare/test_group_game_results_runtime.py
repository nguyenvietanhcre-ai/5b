"""Actual Workerd F03 counters and corrections; all data are synthetic."""
import json,secrets,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'cloudflare')]
import test_runtime as runtime
import test_history_index_v2 as fixture
from backend import platform_api as api,group_game_results as facts

def run(port=19940):
 J=Path(tempfile.mkdtemp(prefix='f03-runtime-',dir=ROOT/'work'));worker=None;t=fixture.HistoryIndexTests()
 node_root=next(p for p in(ROOT,*ROOT.parents)if(p/'node_modules/wrangler/bin/wrangler.js').is_file());original_start=runtime.LocalWorker.start
 class Local(runtime.LocalWorker):
  def start(self):
   runtime.ROOT=node_root
   try:return original_start(self)
   finally:runtime.ROOT=ROOT
 def metric(value):return {k:v for k,v in value['metrics'].items()if k!='statements'}
 def clean(value):
  assert value['metrics']['rowsWritten']==0
  assert not any('payload_json'in q.lower()or'group_game_rooms'in q.lower()for q in value['metrics']['statements']),value['metrics']
 try:
  t.setUp();sizes=(0,1,10,50,200,1000)
  with api.connect(t.path,True)as db:
   db.execute('UPDATE group_game_result_work_v1 SET capture_enabled=0')
   for n in sizes:
    sid=5000+n;db.execute('INSERT INTO students(id,student_code,full_name,grade_level)VALUES(?,?,?,5)',(sid,'F03-'+str(n),'Synthetic game owner'))
    for i in range(n):
     room={'players':[{'studentId':sid},{'studentId':-1,'isBot':True}],'winnerId':sid if i%3==0 else-1 if i%3==1 else None,'hasCompanions':bool(i%2)}
     rid='own-'+str(n)+'-'+str(i);db.execute('INSERT INTO group_game_rooms VALUES(?,?,?,?,?,?,?)',(rid,rid.upper(),'capture_flag'if i%2 else'animal_race',5,'finished',api.packed(room),1))
   db.execute('UPDATE group_game_result_work_v1 SET capture_enabled=1')
   while not facts.backfill(db,limit=64)['complete']:pass
   db.execute('UPDATE group_game_result_work_v1 SET enabled=1')
   t.ready(db)
  payload,_=runtime.transfer_payload(t.path,J);operator=secrets.token_urlsafe(36);worker=Local(J,port,operator,secrets.token_urlsafe(36),modern_features=True)
  (worker.project/'runtime/qa_f03.py').write_text((ROOT/'cloudflare/fixtures/group_game_results_worker.txt').read_text(),encoding='utf-8')
  cfgfile=worker.project/'wrangler.jsonc';cfg=json.loads(cfgfile.read_text());cfg['main']='runtime/qa_f03.py';cfg['vars']['SCHEDULER_DUE_V1']='1';cfgfile.write_text(json.dumps(cfg))
  worker.start();client=runtime.HTTPClient(worker.origin);client.call('/__ops/import',payload,headers={'Authorization':'Bearer '+operator})
  report={'passed':False,'syntheticOnly':True,'paidCalls':0,'actualPythonWorkerd':True,'sizes':{},'directory':str(J)}
  baseline={}
  for n in sizes:
   suffix='?sid='+str(5000+n);core=client.call('/__f03/counts'+suffix);old=client.call('/__f03/legacy'+suffix);full=client.call('/__f03/summary'+suffix);profile=client.call('/__f03/profile'+suffix)
   assert core['result']==old['result'];assert full['result']['games']=={**core['result'],'total':n}
   for value in(core,full,profile):clean(value)
   assert not any('group_game_result'in q or'FROM duel_players'in q for q in profile['metrics']['statements'])
   assert core['metrics']['sql']<=5;baseline[n]=(core,full)
   report['sizes'][str(n)]={'counts':core['result'],'coreBeforeForeign':metric(core),'fullBeforeForeign':metric(full),'profile':metric(profile)}
  client.call('/__f03/add-foreign',{})
  for n in sizes:
   suffix='?sid='+str(5000+n);core=client.call('/__f03/counts'+suffix);full=client.call('/__f03/summary'+suffix)
   for value in(core,full):clean(value)
   assert core['result']==baseline[n][0]['result']and full['result']==baseline[n][1]['result']
   assert core['metrics']['rowsRead']<=baseline[n][0]['metrics']['rowsRead']+2
   assert full['metrics']['rowsRead']<=baseline[n][1]['metrics']['rowsRead']+2
   report['sizes'][str(n)].update(coreAfterForeign=metric(core),fullAfterForeign=metric(full))
  client.call('/__f03/mutate',{'rid':'own-1000-0','winner':None})
  changed=client.call('/__f03/counts?sid=6000');assert changed['result']['wins']==333 and changed['result']['draws']==334
  client.call('/__f03/mutate',{'rid':'own-1000-0','delete':True});deleted=client.call('/__f03/counts?sid=6000');assert sum(deleted['result'].values())==999
  batch=client.call('/__f03/tail-backfill',{});assert batch['result']['boundedRooms']==4
  before=client.call('/__f03/counts?sid=6000');worker.stop();worker.start();client=runtime.HTTPClient(worker.origin);cold=client.call('/__f03/counts?sid=6000')
  assert cold['result']==before['result']and cold['epoch']!=before['epoch'];clean(cold)
  client.call('/__f03/disable',{});fallback=client.call('/__f03/counts?sid=6000');assert fallback['result']==cold['result']
  assert any('payload_json'in q for q in fallback['metrics']['statements'])
  report.update(passed=True,foreignRoomsAdded=1000,noForeignPayloadReads=True,noReadWrites=True,wholeSummaryMeasured=True,includeGamesFalseSkipsGameReads=True,sameTimestampCorrection=True,sourceDeletionRetractsFacts=True,boundedWorkerdBackfill=True,restartDurable=True,readerRollbackPreservesCounts=True,cold=metric(cold),fallbackExcludedFromWarmBudget=True)
  (J/'RESULT.json').write_text(json.dumps(report,indent=2));print(json.dumps(report));return report
 finally:
  if worker:worker.stop()
  t.doCleanups()

if __name__=='__main__':
 import argparse
 p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=19940);run(p.parse_args().port)
