"""Actual Python Workerd F04 gating, isolated data and mock provider only.

--duration600 runs ten wall-clock minutes of steady-state maintenance pings.
No production config, namespace, keys, accounts or database are accessed.
"""
import argparse,hashlib,importlib.util,json,os,secrets,sqlite3,sys,tempfile,time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'cloudflare')]
import test_runtime as runtime
from backend.database import initialize
from backend.platform_api import initialize_catalog

def run(duration=3,port=19860):
 root=ROOT/'work';root.mkdir(exist_ok=True);J=Path(tempfile.mkdtemp(prefix='f04-runtime-',dir=root));worker=None
 node_root=next(p for p in (ROOT,*ROOT.parents)if(p/'node_modules/wrangler/bin/wrangler.js').is_file())
 original_start=runtime.LocalWorker.start
 class Local(runtime.LocalWorker):
  def start(self):
   runtime.ROOT=node_root
   try:return original_start(self)
   finally:runtime.ROOT=ROOT
 try:
  source=J/'source.sqlite3';initialize(source);initialize_catalog(source)
  with sqlite3.connect(source)as db:
   db.execute("INSERT INTO students(id,student_code,full_name,grade_level)VALUES(1,'F04-QA','Synthetic',5)")
   db.execute("INSERT INTO family_accounts(id,email,password_hash,registration_key,registration_digest,created_at)VALUES(1,'qa@example.test','not-a-login','qa','qa','2026-12-19T00:00:00Z')")
  payload,_=runtime.transfer_payload(source,J)
  operator=secrets.token_urlsafe(36);worker=Local(J,port,operator,secrets.token_urlsafe(36),modern_features=True)
  fixture=Path(__file__).parent/'fixtures/background_scheduler_worker.txt';(worker.project/'runtime/qa_f04.py').write_text(fixture.read_text(encoding='utf8'),encoding='utf8')
  file=worker.project/'wrangler.jsonc';cfg=json.loads(file.read_text());cfg['main']='runtime/qa_f04.py';cfg['durable_objects']['bindings'].append({'name':'FAKE','class_name':'FakeProvider'});cfg['migrations'][0]['new_sqlite_classes'].append('FakeProvider');file.write_text(json.dumps(cfg))
  worker.start();client=runtime.HTTPClient(worker.origin);client.call('/__ops/import',payload,headers={'Authorization':'Bearer '+operator})
  client.call('/api/site-visibility/check',expected=204,raw=True);client.call('/api/site-visibility/check',expected=204,raw=True);client.call('/__f04/reset-metrics')
  for _ in range(40):client.call('/api/site-visibility/check',expected=204,raw=True)
  before=client.call('/__f04/metrics')['/api/site-visibility/check'];assert before['bossSQL']==40,before
  worker.stop();cfg['vars']['SCHEDULER_DUE_V1']='1';file.write_text(json.dumps(cfg));worker.start();client=runtime.HTTPClient(worker.origin)
  client.call('/api/site-visibility/check',expected=204,raw=True)
  client.call('/__f04/control',{'ai':'qa-done','mail':'qa-reset','trial':True,'boss':'qa-close','bossSeconds':3,'reward':True,'dirty':True,'metadataDue':True,'metadataFail':True})
  deadline=time.monotonic()+35
  while time.monotonic()<deadline:
   state=client.call('/__f04/state');a={r['id']:r['state']for r in state['ai']};b={r['id']:r['settled']for r in state['boss']}
   if a.get('qa-done')=='done'and b.get('qa-close')==1 and state['trial']==0 and state['dirty']==0 and state['mail'][0]['state']=='accepted':break
   time.sleep(.25)
  else:raise AssertionError('F04 independent jobs did not progress: '+json.dumps(state))
  assert next(r for r in state['due']if r['job']=='metadata')['failures']>0,'Metadata failure fixture was not exercised'
  calls=client.call('/__f04/provider')['calls'];assert {r['job']:r['n']for r in calls}=={'qa-done':1};assert state['calls']==[{'operation':'grade','state':'done'}]
  rewards=client.call('/__f04/rewards');assert rewards['xp']==[{'student_id':1,'xp':6}]and len(rewards['rewards'])==1,rewards
  client.call('/__f04/control',{'settleAgain':'qa-close'});assert client.call('/__f04/rewards')==rewards,'Boss replay duplicated XP'
  slow_started=time.monotonic();client.call('/__f04/control',{'metadataFail':False,'silenceMetadata':True,'ai':'qa-slow','providerDelay':2500,'boss':'qa-slow-close','bossSeconds':3,'trial':True,'dirty':True})
  deadline=time.monotonic()+15
  while time.monotonic()<deadline:
   slow=client.call('/__f04/state')
   if next(r for r in slow['ai']if r['id']=='qa-slow')['state']=='done'and next(r for r in slow['boss']if r['id']=='qa-slow-close')['settled']==1 and slow['trial']==0 and slow['dirty']==0:break
   time.sleep(.1)
  else:raise AssertionError('Slow provider lost another job deadline: '+json.dumps(slow))
  slow_elapsed=round(time.monotonic()-slow_started,2)
  client.call('/__f04/control',{'ai':'qa-fail','providerDelay':0,'mail':'qa-reset-two'})
  deadline=time.monotonic()+15
  while time.monotonic()<deadline:
   failure=client.call('/__f04/state')
   if next(r for r in failure['ai']if r['id']=='qa-fail')['state']=='failed'and next(r for r in failure['mail']if r['id']=='qa-reset-two')['state']=='accepted':break
   time.sleep(.1)
  else:raise AssertionError('Provider failure lost reset deadline: '+json.dumps(failure))
  client.call('/__f04/control',{'ai':'qa-lease','boss':'qa-lease-close','bossSeconds':3,'trial':True,'dirty':True,'mail':'qa-lease-reset','metadataDue':True,'hardAbort':True})
  deadline=time.monotonic()+20;lease_seen=False
  while time.monotonic()<deadline:
   terminated=client.call('/__f04/state');meta=next(r for r in terminated['due']if r['job']=='metadata')
   if meta['state']in('running','pending')and meta['next_due_ms']is not None and meta['next_due_ms']-int(time.time()*1000)>5000:lease_seen=True
   if next(r for r in terminated['ai']if r['id']=='qa-lease')['state']=='done'and next(r for r in terminated['boss']if r['id']=='qa-lease-close')['settled']==1 and terminated['trial']==0 and terminated['dirty']==0 and next(r for r in terminated['mail']if r['id']=='qa-lease-reset')['state']=='accepted':break
   time.sleep(.1)
  else:raise AssertionError('Terminated metadata handler starved other jobs: '+json.dumps(terminated))
  # The receipt commits with the actual running lease, before the handler
  # throws. Poll latency must not turn a committed 10-second lease into a
  # false failure merely because fewer than five seconds remain when read.
  receipts=terminated.get('abortReceipts',[])
  assert receipts and all(r['state']=='running'and r['next_due_ms']-r['claim_ms']>=10000 for r in receipts),'Committed retry lease receipt missing or shorter than 10 seconds'
  (J/'LEASE-RECEIPTS.json').write_text(json.dumps({'pollObservedFiveSecondsRemaining':lease_seen,'committedReceipts':receipts},indent=2))
  client.call('/__f04/control',{'hardAbort':False,'silenceMetadata':True})
  client.call('/__f04/control',{'metadataFail':False,'silenceMetadata':True,'ai':'qa-crash','providerDelay':10000})
  deadline=time.monotonic()+15
  while time.monotonic()<deadline:
   calls=client.call('/__f04/provider')['calls']
   if any(r['job']=='qa-crash'for r in calls):break
   time.sleep(.1)
  else:raise AssertionError('Mock provider did not start')
  worker.stop();worker.start();client=runtime.HTTPClient(worker.origin);client.call('/api/site-visibility/check',expected=204,raw=True)
  state=client.call('/__f04/state');assert next(r for r in state['ai']if r['id']=='qa-done')['state']=='done'
  assert next(r for r in state['ai']if r['id']=='qa-crash')['state']=='running'
  client.call('/__f04/control',{'boss':'qa-active','bossSeconds':1200,'silenceMetadata':True});client.call('/__f04/reset-metrics')
  started=time.monotonic();samples=[];after={key:0 for key in before};cold_batches=[]
  while True:
   prior=client.call('/__f04/metrics')
   stamp=time.monotonic()
   with ThreadPoolExecutor(max_workers=3)as pool:
    results=list(pool.map(lambda _:runtime.HTTPClient(worker.origin).call('/api/site-visibility/check',expected=204,raw=True),range(3)))
   current=client.call('/__f04/metrics');same=prior['_epoch']==current['_epoch'];cold=prior['_cold']or not same
   initial=prior.get('/api/site-visibility/check',{})if same else{}
   delta={key:current.get('/api/site-visibility/check',{}).get(key,0)-initial.get(key,0)for key in before}
   sample={'elapsedSeconds':round(stamp-started,2),'tabs':3,'ms':round((time.monotonic()-stamp)*1000,2),'coldRecovery':cold,'counters':delta,'epochBefore':str(prior['_epoch']),'epochAfter':str(current['_epoch']),'coldBefore':prior['_cold'],'coldAfter':current['_cold']};samples.append(sample)
   (J/'PERF-SAMPLES.json').write_text(json.dumps(samples,indent=2))
   assert delta['bossSQL']==0,'Cold or warm ping read Boss source: '+json.dumps(sample)
   if cold:cold_batches.append(sample)
   else:
    assert delta['bossSQL']==0 and delta['rowsWritten']==0 and delta['setAlarm']==0 and delta['transactions']==0,delta
    for key in after:after[key]+=delta[key]
   if time.monotonic()-started>=duration:break
   # Keep the requested15-second cadence, including request/measurement time.
   next_at=started+min(duration,15*len(samples));time.sleep(max(.01,next_at-time.monotonic()))
  # Local Workerd repeatedly evicts this Python DO between15second batches.
  # Require the full window, zero Boss SQL for ALL pings including cold,
  # and separately verify the stronger no-transaction/write/alarm warm gate.
  assert len(samples)>=max(2,int(duration/15))
  assert len(samples)>len(cold_batches),'No warm samples'
  calls=client.call('/__f04/provider')['calls'];assert all(r['n']==1 for r in calls)and len(calls)==5,calls
  report={'passed':True,'syntheticOnly':True,'actualPythonWorkerd':True,'durationSeconds':round(time.monotonic()-started,2),'baseline40Pings':before,'candidatePings':after,'samples':samples,'independentJobsAfterMetadataError':True,'bossTrialJourneyResetProgress':True,'aiReservationBeforeMockIO':True,'providerOutsideTransaction':True,'doneAIUnchangedAfterRestart':True,'interruptedProviderNotReplayed':True,'realPaidCalls':0,'evidence':str(J)}
  report.update(bossXpExactlyOnce=True,providerFailureResetProgress=True,slowProviderSeconds=2.5,allSlowBatchJobsDoneSeconds=slow_elapsed,coldRecoveryBatches=cold_batches,ramCounterResetsHandled=True,allPings={key:sum(sample['counters'][key]for sample in samples)for key in before},durableRecoveryWithoutBossSource=True,terminatedHandlerLeasePreventsStarvation=True)
  (J/'REPORT.json').write_text(json.dumps(report,indent=2));print(json.dumps(report));return 0
 except BaseException as error:
  (J/'FAILURE.json').write_text(json.dumps({'passed':False,'error':str(error),'type':type(error).__name__,'samples':locals().get('samples',[])}));raise
 finally:
  if worker:worker.stop()

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--duration',type=int,default=3);p.add_argument('--port',type=int,default=19860);args=p.parse_args();raise SystemExit(run(args.duration,args.port))
