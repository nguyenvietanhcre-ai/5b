"""F05 locked backfill, independently rolled-back legacy oracle and activation."""
import json
from backend import platform_api as api,student_skill_summary as legacy
from backend import journey_projection as model,journey_source_work as source,journey_aggregate as aggregate
from sqlite_storage import Connection
import bounded_release_audit as bounded

def identity(release_id):return bounded.key(release_id,'journey-parity-v3')

class OracleRollback(Exception):
 def __init__(self,value):self.value=value

def expected(database,sid,grade):
 db=Connection(database)
 if source.active(db):raise api.APIError('Independent legacy parity must run before enabling F05.',409)
 cached=legacy.cached_read(db,sid,grade)
 if cached is not None:return cached
 # A cold/dirty legacy oracle is allowed only when its entire source window is
 # demonstrably small. Large owners require an already sealed legacy cache.
 refs=[]
 for provider,query in(
  ('main',"SELECT exam_id FROM exam_attempts WHERE student_id=?AND status='submitted'ORDER BY id DESC LIMIT 11"),
  ('school','SELECT id FROM school_exam_attempts WHERE student_id=?AND submitted_at IS NOT NULL ORDER BY created_at DESC LIMIT 11'),
  ('event','SELECT id FROM learning_event_attempts WHERE student_id=?AND submitted_at IS NOT NULL ORDER BY rowid DESC LIMIT 11'),
  ('context','SELECT id FROM context_questions WHERE student_id=?AND submitted_at IS NOT NULL ORDER BY submitted_at DESC LIMIT 11')):
  refs.extend((provider,str(r[0]))for r in db.execute(query,(sid,)))
 refs.extend((r['provider'],r['attempt_id'])for r in db.execute('SELECT provider,attempt_id FROM student_journey_dirty WHERE student_id=?LIMIT 11',(sid,))if r['provider']in legacy.PROJECTORS)
 refs=list(dict.fromkeys(refs));evidence=db.execute('SELECT COUNT(*)FROM(SELECT 1 FROM learning_evidence WHERE student_id=?LIMIT 201)',(sid,)).fetchone()[0];attempts=db.execute('SELECT COUNT(*)FROM(SELECT 1 FROM student_journey_attempts WHERE student_id=?LIMIT 21)',(sid,)).fetchone()[0]
 if len(refs)>10 or evidence>200 or attempts>20 or sum(source.source_limit(db,sid,p,k)for p,k in refs)>200:raise api.APIError('F05 independent parity requires a sealed legacy cache for this owner; keep release closed.',409)
 def oracle():
  with api.connect(database,True)as connection:
   legacy.refresh(connection,sid,grade,finalize_due=False)
   state=connection.execute('SELECT *FROM student_journey_state WHERE student_id=?',(sid,)).fetchone()
   raise OracleRollback(legacy._render(connection,sid,grade,state))
 try:database.transaction(oracle)
 except OracleRollback as rollback:return rollback.value
 raise AssertionError('Oracle must roll back every write')

def prepare(database,release_id):
 bounded.require_complete(database,release_id)
 comparison=bounded.load(database,bounded.key(release_id,'compare-v3'))
 if not comparison or not comparison.get('complete')or comparison['report']['status']!='passed':raise api.APIError('Audit original rows before F05 preparation.',409)
 def unit():
  with api.connect(database,True)as db:
   if not source.backfill(db):return {'complete':False,'stage':'discover'}
   result=model.tick(db,finalize_due=False)
   if result.get('failed'):raise api.APIError('F05 source preparation failed; keep release closed.',409)
   if result.get('idle')and db.execute("SELECT 1 FROM journey_build_v3 b JOIN students s ON s.id=b.student_id WHERE b.failures>0 OR b.phase<>'idle'OR b.published_generation IS NULL OR b.metadata_revision<>b.metadata_done OR b.policy_done<>(SELECT policy_revision FROM journey_control_v3 WHERE id=1)OR EXISTS(SELECT 1 FROM journey_work_v3 w WHERE w.student_id=b.student_id AND w.revision>w.done_revision)LIMIT 1").fetchone():raise api.APIError('F05 has held or incomplete source work; keep release closed.',409)
   return {'complete':False,'stage':'build'}if not result.get('idle')else None
 progress=database.transaction(unit).get('result')
 if progress is not None:return progress
 db=Connection(database);ctl=source.control(db);state=bounded.load(database,identity(release_id))
 seal=[ctl['clock'],ctl['policy_revision']]
 if not state or state['seal']!=seal:
  if bounded.load(database,bounded.key(release_id,'compare-journey-v3')):raise api.APIError('F05 sources changed after second audit began; use a fresh locked release.',409)
  state={'seal':seal,'cursor':None,'learners':0,'complete':False}
 if state['complete']:return {'complete':True,'stage':'parity','learners':state['learners']}
 tail=''if state['cursor']is None else'WHERE id>?';args=()if state['cursor']is None else(state['cursor'],)
 learner=db.execute('SELECT id FROM students '+tail+' ORDER BY id LIMIT 1',args).fetchone()
 if learner:
  sid=learner[0];grade=source.grade(db,sid);wanted=expected(database,sid,grade);wanted.pop('revision',None)
  build=db.execute('SELECT *FROM journey_build_v3 WHERE student_id=?',(sid,)).fetchone()
  if not build or build['published_generation']is None:raise api.APIError('F05 publication is incomplete.',409)
  generation=db.execute('SELECT source_revision,hard_revision FROM journey_generations_v3 WHERE student_id=?AND generation=?',(sid,build['published_generation'])).fetchone()
  if not generation or generation['source_revision']!=build['source_revision']or generation['hard_revision']!=build['hard_revision']:raise api.APIError('F05 published source revision is not current.',409)
  actual=aggregate.render(db,sid,grade,build['published_generation'],build['render_revision']);actual.pop('revision',None)
  if wanted!=actual:raise api.APIError('F05 independent legacy parity failed; keep release closed.',409)
  state['cursor']=sid;state['learners']+=1
 else:state['complete']=True
 database.transaction(lambda:bounded.put(database,identity(release_id),state))
 return {'complete':state['complete'],'stage':'parity','learners':state['learners']}

def require_ready(database,release_id,*,enabled=True):
 db=Connection(database);ctl=source.control(db);state=bounded.load(database,identity(release_id));audit=bounded.load(database,bounded.key(release_id,'compare-journey-v3'))
 if not ctl or not state or not state.get('complete')or state['seal']!=[ctl['clock'],ctl['policy_revision']]or not audit or not audit.get('complete')or audit['report']['status']!='passed'or not ctl['capture_enabled']or not ctl['processing_enabled']or not ctl['backfill_complete']or(enabled and not ctl['enabled']):raise api.APIError('F05 preparation, independent parity and second source audit are required.',409)

def activate(database,release_id):
 def enable():
  require_ready(database,release_id,enabled=False);Connection(database).execute('UPDATE journey_control_v3 SET enabled=1 WHERE id=1');return {'enabled':True,'captureEnabled':True,'processingEnabled':True}
 return database.transaction(enable).get('result')

def pause(database):
 # Emergency pause retains the guarded published reader and original sources.
 # Switching to an old reader requires the separately audited compatibility drain.
 def stop():
  Connection(database).execute('UPDATE journey_control_v3 SET processing_enabled=0 WHERE id=1');return {'processingEnabled':False,'publishedReaderRetained':True}
 return database.transaction(stop).get('result')

def resume(database):
 def start():
  db=Connection(database);ctl=source.control(db)
  if not ctl or not ctl['enabled']or not ctl['capture_enabled']or json.loads(ctl['rollback_json']):raise api.APIError('Cannot resume a disabled or rollback-owned model.',409)
  db.execute('UPDATE journey_control_v3 SET processing_enabled=1 WHERE id=1');return {'processingEnabled':True,'publishedReaderRetained':True}
 return database.transaction(start).get('result')

def rollback_prepare(database,release_id):
 bounded.require_complete(database,release_id)
 import release_audit
 if release_audit.is_open(database,release_id):raise api.APIError('Compatibility reconciliation requires the closed release owner.',409)
 from backend import journey_compatibility
 def step():
  with api.connect(database,True)as db:
   ctl=source.control(db)
   if ctl['capture_enabled']:
    if not ctl['processing_enabled']:db.execute('UPDATE journey_control_v3 SET processing_enabled=1 WHERE id=1')
    progress=model.tick(db,finalize_due=False)
    if progress.get('failed'):raise api.APIError('Settle held F05 work before rollback.',409)
    if not progress.get('idle'):return {'complete':False,'stage':'settle'}
    if db.execute('SELECT 1 FROM journey_work_v3 WHERE revision>done_revision LIMIT 1').fetchone():raise api.APIError('Pending F05 work prevents compatibility rollback.',409)
    db.execute('UPDATE journey_control_v3 SET capture_enabled=0,processing_enabled=0 WHERE id=1')
   return journey_compatibility.tick(db,release_id)
 return database.transaction(step).get('result')

def rollback_activate(database,release_id):
 def switch():
  import release_audit
  db=Connection(database);ctl=source.control(db);state=json.loads(ctl['rollback_json'])if ctl else{};audit=bounded.load(database,bounded.key(release_id,'compare-journey-rollback-v3'))
  if release_audit.is_open(database,release_id)or not ctl or not ctl['rollback_ready']or state.get('releaseId')!=release_id or not state.get('complete')or not audit or not audit.get('complete')or audit['report']['status']!='passed':raise api.APIError('Compatibility parity and a fresh source audit are required.',409)
  db.execute('UPDATE journey_control_v3 SET enabled=0 WHERE id=1');return {'legacyReaderEnabled':True,'backupRestored':False}
 return database.transaction(switch).get('result')

def require_rollback_open(database,release_id):
 db=Connection(database);ctl=source.control(db)
 if not ctl:return
 state=json.loads(ctl['rollback_json'])
 if not state:return
 audit=bounded.load(database,bounded.key(release_id,'compare-journey-rollback-v3'))
 if ctl['enabled']or ctl['capture_enabled']or ctl['processing_enabled']or not ctl['rollback_ready']or not state.get('complete')or state.get('releaseId')!=release_id or not audit or not audit.get('complete')or audit['report']['status']!='passed':raise api.APIError('Finish owned compatibility rollback before reopening.',409)
