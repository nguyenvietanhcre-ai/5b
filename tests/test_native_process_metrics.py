"""Prototype-only contracts. Not evidence until explicitly run after Cloud perf."""
import importlib.util,json,sys,threading,unittest
from unittest.mock import patch
from pathlib import Path
from backend.sql_metrics import Collector
from backend import native_process_metrics as m
def snapshot(calls=0,label='http.exam'):
 c=Collector(True)
 if calls:c.add(label,execAttempts=calls,fetchedRows=calls,logicalChanges=0,scopes=1,duration=1)
 return c.snapshot()
def observation(calls=1,seq=1,pid=100,label='http.exam'):
 return{'process':(pid,1.5),'sequence':seq,'snapshot':snapshot(calls,label)}
class Contracts(unittest.TestCase):
 def test_missing_workers_never_claim_complete(self):
  r=m.Registry({'bootstrap_workers':2,'sql_workers':1});s=r.snapshot(snapshot())
  self.assertEqual(s['processAccounting'],'lower-bound');self.assertEqual(s['processCoverage']['observedProcessEpochs'],0)
 def test_replace_cumulative_not_add_twice(self):
  r=m.Registry({'bootstrap_workers':1})
  for seq,n in[(1,3),(1,3),(2,5),(1,3)]:
   generation=r.begin('bootstrap_workers');r.finish('bootstrap_workers',generation,observation(n,seq))
  s=r.snapshot(snapshot(2));self.assertEqual(s['series']['http.exam']['execAttempts'],7)
  self.assertEqual(s['processAccounting'],'observed-at-last-completion');self.assertEqual(s['processCoverage']['inflight'],0)
 def test_restart_retains_observed_old_and_marks_loss(self):
  r=m.Registry({'bootstrap_workers':1});g=r.begin('bootstrap_workers');r.finish('bootstrap_workers',g,observation(3))
  r.replaced('bootstrap_workers');g=r.begin('bootstrap_workers');r.finish('bootstrap_workers',g,observation(2,pid=101))
  s=r.snapshot(snapshot());self.assertEqual(s['series']['http.exam']['execAttempts'],5)
  self.assertEqual(s['processAccounting'],'lower-bound');self.assertEqual(s['processCoverage']['seenCurrentGeneration']['bootstrap_workers'],1)
 def test_inflight_is_visible(self):
  r=m.Registry({'sql_workers':1});g=r.begin('sql_workers');self.assertEqual(r.snapshot(snapshot())['processCoverage']['inflight'],1)
  r.finish('sql_workers',g,observation());self.assertEqual(r.snapshot(snapshot())['processCoverage']['inflight'],0)
 def test_invalid_snapshots_fail_open_and_never_retain_payload(self):
  r=m.Registry({'sql_workers':1})
  for obs in(None,{'process':('secret-email@example.test',1),'sequence':1,'snapshot':{}},observation(-1)):
   g=r.begin('sql_workers');r.finish('sql_workers',g,obs)
  s=r.snapshot(snapshot());self.assertEqual(s['processAccounting'],'lower-bound')
  self.assertNotIn('secret-email',json.dumps(s));self.assertEqual(s['processCoverage']['inflight'],0)
 def test_max_cardinality_reports_loss(self):
  r=m.Registry({'sql_workers':1},limit=1)
  for pid in(1,2):
   g=r.begin('sql_workers');r.finish('sql_workers',g,observation(pid=pid))
  s=r.snapshot(snapshot());self.assertEqual(s['processCoverage']['observedProcessEpochs'],1)
  self.assertEqual(s['processCoverage']['droppedProcessObservations'],1)
 def test_regression_keeps_watermarks_and_reports_loss(self):
  r=m.Registry({'sql_workers':1})
  for seq,n in((1,5),(2,2)):
   g=r.begin('sql_workers');r.finish('sql_workers',g,observation(n,seq))
  s=r.snapshot(snapshot());self.assertEqual(s['series']['http.exam']['execAttempts'],5)
  self.assertGreater(s['processCoverage']['observationLoss'],0)
 def test_independent_labels_threads_and_processes(self):
  r=m.Registry({'bootstrap_workers':2,'sql_workers':1})
  def record(lane,pid,label):
   for seq in range(1,101):
    g=r.begin(lane);r.finish(lane,g,observation(seq,seq,pid,label))
  threads=[threading.Thread(target=record,args=args)for args in(('bootstrap_workers',1,'http.exam'),('bootstrap_workers',2,'http.school'),('sql_workers',3,'http.exam'))]
  for t in threads:t.start()
  for t in threads:t.join()
  s=r.snapshot(snapshot());self.assertEqual(s['series']['http.exam']['execAttempts'],200)
  self.assertEqual(s['series']['http.school']['execAttempts'],100);self.assertEqual(s['processAccounting'],'observed-at-last-completion')
 def test_safe_json_integer_overflow_is_lower_bound(self):
  r=m.Registry({'sql_workers':1});g=r.begin('sql_workers');r.finish('sql_workers',g,observation(2**53-1))
  s=r.snapshot(snapshot(1));self.assertTrue(s['aggregateOverflow'])
  self.assertEqual(s['series']['http.exam']['execAttempts'],2**53-1);self.assertEqual(s['processAccounting'],'lower-bound')
 def test_invoke_original_result_and_exception_identity_once(self):
  calls=[];value={'business':'synthetic-private-result'}
  def success():calls.append(1);return value
  packet=m.invoke(success,());self.assertIs(packet.value,value);self.assertEqual(len(calls),1)
  error=ValueError('original business exception')
  def failure():calls.append(2);raise error
  try:m.invoke(failure,())
  except ValueError as caught:self.assertIs(caught,error)
  else:self.fail('Original exception swallowed')
  self.assertEqual(len(calls),2)
 def test_registry_does_not_retain_snapshot_source_mappings(self):
  r=m.Registry({'sql_workers':1});obs=observation();g=r.begin('sql_workers');r.finish('sql_workers',g,obs)
  obs['snapshot']['series']['http.exam']['execAttempts']=1234
  self.assertEqual(r.snapshot(snapshot())['series']['http.exam']['execAttempts'],1)
class ProjectionAndScopeContracts(unittest.TestCase):
 def test_same_batch_scope_is_not_counted_twice_and_other_routes_are_preserved(self):
  from backend.sql_metrics import scope,CURRENT
  c=Collector(True);calls=[]
  class Operation:
   payload=(1,)
   @m.operation_scope
   def call(self):calls.append(1);return CURRENT.get()
  op=Operation()
  with patch.object(m,'NATIVE',c),patch.dict('os.environ',{'MAM_TOAN_SQL_PROCESS_METRICS_V1':'1'}):
   with scope(c,'batch.sql'):self.assertEqual(op.call(),(c,'batch.sql'))
   self.assertEqual(c.snapshot()['series']['batch.sql']['scopes'],1)
   op.payload=({'path':'/api/v1/exams/0'},)
   with scope(c,'batch.sql'):self.assertEqual(op.call(),(c,'http.exam'))
  self.assertEqual(len(calls),2);self.assertEqual(c.snapshot()['series']['http.exam']['scopes'],1)
 def test_compact_ipc_projection_is_scalar_bounded_and_does_not_keep_source_maps(self):
  c=Collector(True)
  from backend.sql_metrics import LABELS
  for label in LABELS:c.add(label,execAttempts=9007199254740991,duration=1e300)
  c.series['http.exam']['not_a_metric']='synthetic-secret-query'
  with patch.object(m,'NATIVE',c):small=m.ipc_snapshot()
  self.assertLess(len(json.dumps(small).encode()),65536);self.assertNotIn('synthetic-secret-query',json.dumps(small))
  self.assertNotIn('units',small);self.assertNotIn('processStartedAt',small)
  c.series['http.exam']['execAttempts']=1
  self.assertEqual(small['series']['http.exam']['execAttempts'],9007199254740991)
  self.assertEqual(m.scalar_snapshot(small)['series'],small['series'])
 def test_invalid_ipc_counters_fail_open_after_one_business_execution(self):
  c=Collector(True);c.add('http.exam',execAttempts=1);c.series['http.exam']['execAttempts']=2**53
  value={'result':'synthetic-value'};calls=[]
  def success():calls.append(1);return value
  with patch.object(m,'NATIVE',c):result=m.invoke(success,())
  self.assertIs(result.value,value);self.assertEqual(calls,[1]);self.assertIsNone(result.observation)
if __name__=='__main__':unittest.main(verbosity=2)
