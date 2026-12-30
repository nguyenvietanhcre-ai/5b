"""Six durable job deadlines; source SQL and the earliest alarm commit together.

No provider I/O runs in atomic(). Native worker threads keep their own lifecycle.
The object retains a five-minute recovery watchdog, including while idle.
"""
import time
from backend.sql_metrics import CURRENT
JOBS=('boss','ai','trial','mail','journey','metadata')
INTERVAL={'boss':10000,'ai':1000,'trial':300000,'mail':300000,'journey':10000,'metadata':10000}
WATCHDOG=300000
LEASE={'boss':10000,'ai':181000,'trial':300000,'mail':120000,'journey':10000,'metadata':10000}

class Scheduler:
 def __init__(self,storage,*,clock=None,await_sync=None):
  self.storage=storage;self.clock=clock or(lambda:int(time.time()*1000));self.await_sync=await_sync
  self.started=False;self.atomic_depth=0;self.alarm_calls=0
  self.room_controls=False
 def rows(self,sql,*params):return list(self.storage.sql.exec(sql,*params))
 def value(self,sql,*params):
  cursor=self.storage.sql.exec(sql,*params);rows=list(cursor);names=list(cursor.columnNames)
  return rows[0][names[0]]if rows else None
 def execute(self,sql,*params):return self.storage.sql.exec(sql,*params)
 def sync(self,operation):
  if self.await_sync:return self.await_sync(operation)
  from pyodide.ffi import run_sync
  return run_sync(operation)
 async def arm(self):
  now=self.clock();due=self.value('SELECT MIN(next_due_ms) AS due FROM background_due_v1')
  history=self.value('SELECT next_due_ms FROM practice_history_work_v2 WHERE id=1')
  if history is not None:due=history if due is None else min(due,history)
  if self.room_controls:
   rooms=self.value('SELECT due_at FROM game_room_control_outbox_v1 WHERE acknowledged=0 ORDER BY due_at,control_id LIMIT 1')
   if rooms is not None:due=rooms if due is None else min(due,rooms)
  wanted=max(now+1,min(now+WATCHDOG,int(due)))if due is not None else now+WATCHDOG
  current=await self.storage.getAlarm()
  if current is None or int(current)>wanted:
   await self.storage.setAlarm(wanted);self.alarm_calls+=1
  return wanted
 def atomic(self,callback):
  telemetry=CURRENT.get()
  # This wrapper is installed only on the outer StorageDatabase transaction.
  # Nested transactions retain transactionSync and contain no async alarm call.
  async def commit(_txn):
   token=CURRENT.set(telemetry)
   try:return await self._commit(callback)
   finally:CURRENT.reset(token)
  self.sync(self.storage.transaction(commit));self.started=True
 async def _commit(self,callback):
   callback()
   # This marker and all deadlines commit with the source and alarm. Cold
   # requests recover from six durable rows, without re-reading Boss/AI data.
   # Checking each write also detects a legacy/imported uninitialised table.
   ready=self.value("SELECT recovery_version FROM background_due_v1 WHERE job='metadata'")
   if ready!=1:self.reconcile_all()
   elif not self.started:self.execute("UPDATE background_due_v1 SET state='pending' WHERE state='running'")
   await self.arm()
 def put(self,job,due,*,failure=False,expected_revision=None):
  now=self.clock();row=self.rows('SELECT revision,next_due_ms,state FROM background_due_v1 WHERE job=?',job)[0]
  # A metadata edit/new reset while its owner was awaiting I/O cannot be ACKed
  # by the older run. Preserve the wake and reconcile again in the next tick.
  if expected_revision is not None and row['revision']!=expected_revision:
   self.execute("UPDATE background_due_v1 SET state='pending' WHERE job=?",job);return
  state='idle'if due is None else'pending'
  self.execute("UPDATE background_due_v1 SET next_due_ms=?,state=?,revision=revision+1,failures=CASE WHEN ? THEN failures+1 ELSE 0 END,updated_ms=? WHERE job=? AND(next_due_ms IS NOT ? OR state<>? OR failures<>0 OR ?)",due,state,int(failure),now,job,due,state,int(failure))
 def legacy_boss_pending(self):
  suffix=" AND NOT EXISTS(SELECT 1 FROM game_room_routes_v1 r WHERE r.game='boss'AND r.room_id=boss_events.id AND r.owner='room-v1')"if self.room_controls else''
  return self.value("SELECT 1 AS pending FROM boss_events WHERE settled=0"+suffix+" LIMIT 1")
 def source_due(self,job):
  now=self.clock();seconds=now/1000
  if job=='boss':
   suffix=" AND NOT EXISTS(SELECT 1 FROM game_room_routes_v1 r WHERE r.game='boss'AND r.room_id=boss_events.id AND r.owner='room-v1')"if self.room_controls else''
   value=self.value("SELECT MIN(CASE WHEN status='defeated' OR closes_at<=? THEN ? ELSE closes_at*1000 END)AS due FROM boss_events WHERE settled=0"+suffix,seconds,now+10000)
  elif job=='ai':
   value=self.value("SELECT MIN(CASE WHEN state='queued' THEN ? ELSE CAST(strftime('%s',updated_at)AS INTEGER)*1000+181000 END)AS due FROM practice_ai_jobs j WHERE state='running' OR(state='queued' AND generation=(SELECT max(x.generation)FROM practice_ai_jobs x WHERE x.provider=j.provider AND x.attempt_id=j.attempt_id AND x.position=j.position))",now+1000)
  elif job=='mail':
   value=self.value("SELECT MIN(CAST(strftime('%s',next_at)AS INTEGER)*1000)AS due FROM mail_outbox WHERE kind='reset' AND state='queued' AND expires_at>?",time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime(seconds)))
   if value is not None:
    lease=self.value("SELECT CAST(strftime('%s',sender_until)AS INTEGER)*1000 AS due FROM mail_settings WHERE id=1")
    if lease is not None:value=max(value,lease)
  elif job=='journey':
   control=self.rows('SELECT enabled,processing_enabled,academic_year FROM journey_control_v3 WHERE id=1')[0]if self.value("SELECT 1 FROM sqlite_master WHERE type='table'AND name='journey_control_v3'")is not None else None
   if control and control['enabled']:
    value=self.value("SELECT MIN(CASE WHEN b.phase<>'idle'OR b.metadata_done<>b.metadata_revision OR b.policy_done<>(SELECT policy_revision FROM journey_control_v3 WHERE id=1)OR EXISTS(SELECT 1 FROM journey_work_v3 w WHERE w.student_id=b.student_id AND w.revision>w.done_revision)THEN max(?,b.next_due_ms)ELSE max(b.next_due_ms,CAST(strftime('%s',b.due_at)AS INTEGER)*1000)END)AS due FROM journey_build_v3 b WHERE(SELECT processing_enabled FROM journey_control_v3 WHERE id=1)=1 AND(b.phase<>'idle'OR b.metadata_done<>b.metadata_revision OR b.policy_done<>(SELECT policy_revision FROM journey_control_v3 WHERE id=1)OR b.due_at IS NOT NULL OR EXISTS(SELECT 1 FROM journey_work_v3 w WHERE w.student_id=b.student_id AND w.revision>w.done_revision))",now+100)
    if control['processing_enabled']:
     from datetime import datetime
     from backend.platform_api import VN
     edge=int(datetime(control['academic_year']+1,7,1,tzinfo=VN).timestamp()*1000)if control['academic_year']else now+1
     value=edge if value is None else min(value,edge)
   else:value=now+10000 if self.value('SELECT 1 AS pending FROM student_journey_dirty LIMIT 1')is not None else None
  elif job=='trial':
   value=self.value('SELECT MIN(due)AS due FROM (SELECT MIN(occurred_at+604800000)due FROM trial_events UNION ALL SELECT MIN(expires_at) FROM trial_keep_packages UNION ALL SELECT MIN(CASE WHEN revoked_at IS NOT NULL THEN ? ELSE min(absolute_expires_at,last_activity_at+1800000)END) FROM trial_sessions UNION ALL SELECT MIN(expires_at) FROM trial_counters UNION ALL SELECT MIN(expires_at)+1 FROM trial_browsers WHERE id NOT IN(SELECT browser_id FROM trial_sessions)AND id NOT IN(SELECT browser_id FROM trial_keep_packages)AND id NOT IN(SELECT browser_id FROM trial_counters))',now)
   if value is not None:value=min(value,now+WATCHDOG)
  else:raise ValueError('No source query for job')
  return max(now+1,int(value))if value is not None else None
 def reconcile_all(self):
  for job in JOBS:
   if job=='metadata':
    row=self.rows('SELECT revision,state FROM background_due_v1 WHERE job=?',job)[0]
    # The seeded row needs one warm check. Later cold starts retain its
    # durable completion/retry and any source-triggered revision deadline.
    if row['revision']==1:self.put(job,self.clock()+10000)
    elif row['state']=='running':self.execute("UPDATE background_due_v1 SET state='pending' WHERE job=?",job)
   else:self.put(job,self.source_due(job))
  self.execute("UPDATE background_due_v1 SET recovery_version=1 WHERE job='metadata'AND recovery_version<>1")
 def claim(self,job):
  row=self.rows('SELECT * FROM background_due_v1 WHERE job=?',job)[0]
  if row['next_due_ms']is None or row['next_due_ms']>self.clock():return None
  # A terminated handler must leave a future retry, rather than a past-due
  # loop that repeatedly starves other jobs. Fresh source hooks can still
  # advance this lease when earlier work arrives.
  self.execute("UPDATE background_due_v1 SET state='running',next_due_ms=? WHERE job=?",self.clock()+LEASE[job],job)
  return row['revision']
 def finish(self,job,revision,result=True,failed=False):
  if failed:
   self.put(job,self.clock()+INTERVAL[job],failure=True,expected_revision=revision if job=='metadata'else None);return
  if job=='metadata':self.put(job,self.clock()+10000 if result else None,expected_revision=revision);return
  due=self.source_due(job)
  if job=='mail'and not result and due is not None:
   row=self.rows('SELECT revision FROM background_due_v1 WHERE job=?',job)[0]
   if row['revision']==revision:
    interval=1000 if self.value("SELECT 1 AS pending FROM practice_ai_jobs WHERE state IN('queued','running') LIMIT 1")is not None else 10000 if self.legacy_boss_pending()is not None or self.value("SELECT 1 AS pending FROM background_due_v1 WHERE job IN('metadata','journey')AND next_due_ms<=?LIMIT 1",self.clock()+10000)is not None else WATCHDOG
    due=max(due,self.clock()+interval)
  self.put(job,due)
 def due_jobs(self):
  # Provider jobs go last so a slow provider cannot defer already-due cleanup.
  rows=self.rows('SELECT job,next_due_ms FROM background_due_v1 WHERE next_due_ms<=? ORDER BY next_due_ms,job',self.clock())
  return sorted((r['job']for r in rows),key=lambda j:(j in('mail','ai'),j=='ai'))
