"""Disabled F05 candidate: revisioned references and complete published fragments.

Migration/control activation and all consumer gates are required before use.
No network or provider I/O runs inside a projection unit.
"""
import json,re,time
from . import student_skill_summary as legacy,platform_api as api,journey_aggregate as aggregate
from . import journey_source_work as source,journey_event_index as event_index,journey_main_index as main_index

MAP={'learning_evidence':'journey_evidence_v3','student_journey_attempts':'journey_attempts_v3'}
class Projection:
 journey_projection_stage=True
 def __init__(self,db,offset=0):self.db=db;self.offset=offset;self.writes=0;self.trim=None;self.attempt=None;self.evidence_values=[];self.evidence_sql=None
 def execute(self,sql,args=()):
  if sql.startswith("SELECT json_extract(j.value,'$.sourceKey') FROM learning_event_attempts p JOIN learning_events e"):
   return event_index.prior_sources(self.db,*args)
  if sql.startswith('SELECT DISTINCT target.id FROM question_versions target JOIN json_each(?)'):
   return main_index.used_versions(self.db,*args)
  if sql.startswith('SELECT 1 FROM school_exam_attempts WHERE student_id=? AND paper_id=? AND (created_at<? OR created_at=? AND rowid<'):
   sid,paper,moment,_,identity=args
   return self.db.execute('SELECT 1 WHERE EXISTS(SELECT 1 FROM school_exam_attempts WHERE student_id=?AND paper_id=?AND created_at<?LIMIT 1)OR EXISTS(SELECT 1 FROM school_exam_attempts WHERE student_id=?AND paper_id=?AND created_at=?AND rowid<(SELECT rowid FROM school_exam_attempts WHERE id=?)LIMIT 1)',(sid,paper,moment,sid,paper,moment,identity))
  if sql.startswith('INSERT INTO learning_evidence VALUES'):
   self.writes+=1
   if self.offset<=self.writes-1<self.offset+200:self.evidence_values.append(args);self.evidence_sql=sql
   return None
  if sql.startswith('DELETE FROM learning_evidence WHERE student_id=? AND attempt_key=?'):
   self.trim=(sql,args);return None
  if sql.startswith('INSERT INTO student_journey_attempts VALUES')or sql.startswith('DELETE FROM student_journey_attempts WHERE'):
   self.attempt=(sql,args);return None
  sql=re.sub(r'\b(?:learning_evidence|student_journey_attempts)\b',lambda m:MAP[m[0]],sql)
  return self.db.execute(sql,args)
 def apply_evidence(self):
  if not self.evidence_values:return
  suffix=self.evidence_sql.split(' ON CONFLICT',1)[1].replace('learning_evidence','journey_evidence_v3')
  columns=','.join("json_extract(value,'$["+str(i)+"]')"for i in range(11))
  # ORDER BY preserves the legacy insertion sequence, including equal finished
  # timestamps and repeated source/skill keys within an imported attempt.
  self.db.execute('INSERT INTO journey_evidence_v3 SELECT '+columns+' FROM json_each(?)WHERE 1 ORDER BY CAST(key AS INTEGER) ON CONFLICT'+suffix,(api.packed(self.evidence_values),))
 def __getattr__(self,name):return getattr(self.db,name)

def tick(db,*,limit=10,fail=False,after_project=None,student_id=None,finalize_due=True):
 from .history_index import _atomic
 # A failed unit rolls back source ACK and stage writes together. Backoff is a
 # separate committed transaction; control-flow exceptions must still escape.
 try:return _atomic(db,lambda:_tick(db,limit=min(10,limit),fail=fail,after_project=after_project,student_id=student_id,finalize_due=finalize_due))
 except Exception as error:
  from .history_index import _control_flow
  if _control_flow(error)or fail:raise
  def delay():
   sid=student_id or getattr(error,'journey_student_id',None)
   if sid is None:raise error
   db.execute('UPDATE journey_control_v3 SET clock=clock+1 WHERE id=1')
   db.execute('UPDATE journey_build_v3 SET queue_ticket=(SELECT clock FROM journey_control_v3 WHERE id=1),failures=failures+1,next_due_ms=?WHERE student_id=?',(int(time.time()*1000)+min(300000,1000*2**min(8,db.execute('SELECT failures FROM journey_build_v3 WHERE student_id=?',(sid,)).fetchone()[0])),sid))
   return {'sid':sid,'failed':True,'retry':True}
  return _atomic(db,delay)

def _tick(db,*,limit=10,fail=False,after_project=None,student_id=None,finalize_due=True):
 started=time.perf_counter()
 try:
  ctl=source.control(db)
  if not ctl or not ctl['capture_enabled']or not ctl['processing_enabled']:return {'idle':True}
  if ctl['academic_year']!=api.academic()[0]:
   db.execute('UPDATE journey_control_v3 SET academic_year=?,policy_revision=policy_revision+1,clock=clock+1 WHERE id=1',(api.academic()[0],));ctl=source.control(db)
  suffix=''if student_id is None else'AND b.student_id=?';args=(int(time.time()*1000),ctl['policy_revision'])if student_id is None else(int(time.time()*1000),ctl['policy_revision'],student_id)
  args=(args[0],args[1],api.stamp()if finalize_due else'',*args[2:])
  row=db.execute("SELECT b.* FROM journey_build_v3 b WHERE next_due_ms<=?AND(b.phase<>'idle'OR b.metadata_done<>b.metadata_revision OR b.policy_done<>?OR b.due_at<=?OR EXISTS(SELECT 1 FROM journey_work_v3 w WHERE w.student_id=b.student_id AND w.revision>w.done_revision))"+suffix+' ORDER BY queue_ticket,student_id LIMIT 1',args).fetchone()
  if not row:return {'idle':True}
  sid=row['student_id'];projected=0;question_units=0;evidence_units=0;stage=Projection(db)
  checkpoint=json.loads(row['checkpoint_json']);phase=row['phase'];discovered=0
  grade=source.grade(db,sid)
  if grade is None:
   db.execute("UPDATE journey_build_v3 SET phase='idle',next_due_ms=9223372036854775807 WHERE student_id=?",(sid,));return {'sid':sid,'removed':True}
  def save(next_phase=phase):
   db.execute('UPDATE journey_build_v3 SET phase=?,checkpoint_json=?WHERE student_id=?',(next_phase,api.packed(checkpoint),sid))
   db.execute('UPDATE journey_control_v3 SET clock=clock+1 WHERE id=1')
   db.execute('UPDATE journey_build_v3 SET queue_ticket=(SELECT clock FROM journey_control_v3 WHERE id=1)WHERE student_id=?',(sid,))
   return {'sid':sid,'references':projected+evidence_units,'questions':question_units,'phase':next_phase,'published':False,'seconds':time.perf_counter()-started}
  if phase=='copy':
   phase,checkpoint=source.copy_step(db,row,checkpoint);return save(phase)
  if finalize_due and row['due_at']and row['due_at']<=api.stamp():
   due=source.due_step(db,sid,row['due_at'],checkpoint.get('due_cursor'))
   if due['complete']:db.execute('UPDATE journey_build_v3 SET due_at=NULL WHERE student_id=?',(sid,));checkpoint.pop('due_cursor',None)
   else:checkpoint['due_cursor']=due['cursor']
   return save(phase)
  rebuild=db.execute("SELECT revision FROM journey_work_v3 WHERE student_id=?AND provider='rebuild'AND revision>done_revision",(sid,)).fetchone()
  if checkpoint.get('applied_policy')!=ctl['policy_revision']or checkpoint.get('grade')!=grade or rebuild and checkpoint.get('rebuild_revision')!=rebuild[0]:
   if rebuild and checkpoint.get('rebuild_revision')!=rebuild[0]:db.execute('UPDATE journey_build_v3 SET metadata_done=-1 WHERE student_id=?',(sid,))
   checkpoint.update(applied_policy=ctl['policy_revision'],grade=grade,rebuild_revision=rebuild[0]if rebuild else None,content_changed=True)
   if row['published_generation']is not None or checkpoint.get('needs_rebuild'):
    checkpoint['reset_table']=0;phase='reset'
   db.execute('UPDATE journey_build_v3 SET source_revision=(SELECT clock FROM journey_control_v3),hard_revision=(SELECT clock FROM journey_control_v3)WHERE student_id=?',(sid,));return save(phase)
  if row['metadata_done']!=row['metadata_revision']or row['policy_done']!=ctl['policy_revision']:
   complete=source.metadata_step(db,row,checkpoint,ctl['policy_revision']);return save('refs'if complete and phase=='idle'else phase)
  if phase=='reset':
   i=checkpoint.get('reset_table',0)
   if source.delete_page(db,('journey_attempts_v3','journey_refs_v3')[i],sid):i+=1
   checkpoint['reset_table']=i
   if i==2:
    phase='seed';checkpoint={k:v for k,v in checkpoint.items()if k in('initialized','applied_policy','grade','rebuild_revision')}
   return save(phase)
  if phase=='gc':
   pending_work=db.execute('SELECT 1 FROM journey_work_v3 WHERE student_id=?AND revision>done_revision LIMIT 1',(sid,)).fetchone()
   if pending_work:phase='refs';checkpoint.pop('gc_generation',None);checkpoint.pop('gc_table',None)
   else:
    target=checkpoint.get('gc_generation')
    if target is None:
     old=db.execute('SELECT generation FROM journey_aggregate_work_v3 WHERE student_id=?AND generation<?AND generation IS NOT ?ORDER BY generation LIMIT 1',(sid,row['published_generation'],row['previous_generation'])).fetchone()
     if not old:return save('idle')
     target=old[0];checkpoint.update(gc_generation=target,gc_table=0)
    tables=('journey_window_v3','journey_canonical_v3','journey_parts_v3','journey_history_v3','journey_entries_v3','journey_groups_v3','journey_generations_v3','journey_aggregate_work_v3');i=checkpoint['gc_table'];table=tables[i]
    obsolete=db.execute('SELECT rowid FROM '+table+' WHERE student_id=?AND generation=?LIMIT 200',(sid,target)).fetchall()
    if obsolete:db.execute('DELETE FROM '+table+' WHERE rowid IN(SELECT value FROM json_each(?))',(api.packed([item[0]for item in obsolete]),))
    if len(obsolete)<200:
     i+=1;checkpoint['gc_table']=i
     if i==len(tables):checkpoint.pop('gc_generation',None);checkpoint.pop('gc_table',None)
    return save('gc')
  if phase=='seed':
   providers=('main','school','event','context');i=checkpoint.get('provider',0);cursor=checkpoint.get('cursor');count=checkpoint.get('count',0);ordinal=checkpoint.get('ordinal',0)
   if i<4:
    provider=providers[i];maximum={'main':300,'school':200,'event':None,'context':200}[provider]
    take=limit if maximum is None else min(limit,maximum-count)
    if provider=='main':
     tail=''if cursor is None else'AND id<?';args=(sid,take)if cursor is None else(sid,cursor,take)
     records=db.execute("SELECT exam_id identity,id sequence FROM exam_attempts WHERE student_id=?AND status='submitted' "+tail+' ORDER BY id DESC LIMIT ?',args).fetchall()
    elif provider=='event':
     tail=''if cursor is None else'AND rowid<?';args=(sid,take)if cursor is None else(sid,cursor,take)
     records=db.execute('SELECT id identity,rowid sequence FROM learning_event_attempts WHERE student_id=?AND submitted_at IS NOT NULL '+tail+' ORDER BY rowid DESC LIMIT ?',args).fetchall()
    else:
     table,field=('school_exam_attempts','created_at')if provider=='school'else('context_questions','submitted_at')
     tail=''if cursor is None else'AND('+field+'<?OR('+field+'=?AND rowid>?))'
     args=(sid,take)if cursor is None else(sid,cursor[0],cursor[0],cursor[1],take)
     records=db.execute('SELECT id identity,'+field+' moment,rowid sequence FROM '+table+' WHERE student_id=?AND submitted_at IS NOT NULL '+tail+' ORDER BY '+field+' DESC,rowid ASC LIMIT ?',args).fetchall()
    for record in records:
     identity=str(record['identity']);version=db.execute('SELECT revision FROM journey_work_v3 WHERE student_id=?AND provider=?AND attempt_id=?',(sid,provider,identity)).fetchone();ordinal+=1
     db.execute('INSERT OR IGNORE INTO journey_refs_v3 VALUES(?,?,?,?,?,0)',(sid,ordinal,provider,identity,version[0]if version else 0))
    count+=len(records);discovered=len(records)
    if records:cursor=[records[-1]['moment'],records[-1]['sequence']]if provider in('school','context')else records[-1]['sequence']
    if len(records)<take or maximum is not None and count>=maximum:i+=1;cursor=None;count=0
    checkpoint.update(provider=i,cursor=cursor,count=count,ordinal=ordinal)
   else:
    tail=''if cursor is None else'AND(provider,attempt_id)>(?,?)';args=(sid,limit)if cursor is None else(sid,*cursor,limit)
    records=db.execute('SELECT *FROM journey_work_v3 WHERE student_id=?AND revision>done_revision '+tail+' ORDER BY provider,attempt_id LIMIT ?',args).fetchall()
    for record in records:
     ordinal+=1;db.execute('INSERT OR IGNORE INTO journey_refs_v3 VALUES(?,?,?,?,?,0)',(sid,ordinal,record['provider'],record['attempt_id'],record['revision']))
    discovered=len(records);cursor=[records[-1]['provider'],records[-1]['attempt_id']]if records else cursor
    checkpoint.update(provider=i,cursor=cursor,ordinal=ordinal)
    if len(records)<limit:phase='refs'
   db.execute('UPDATE journey_build_v3 SET phase=?,checkpoint_json=?WHERE student_id=?',(phase,api.packed(checkpoint),sid))
  if row['phase']!='seed':
   # Mirror original/manual evidence in source insertion order before derived
   # projectors. It is a separate bounded reference, never a bulk table copy.
   evidence=db.execute("SELECT *FROM journey_work_v3 WHERE student_id=?AND provider='evidence'AND revision>done_revision ORDER BY first_ticket LIMIT 10",(sid,)).fetchall()
   if evidence:
    evidence_units=len(evidence)
    checkpoint['content_changed']=True
    for item in evidence:
     source.mirror(db,sid,item['attempt_id']);db.execute("UPDATE journey_work_v3 SET done_revision=?WHERE student_id=?AND provider='evidence'AND attempt_id=?AND revision=?",(item['revision'],sid,item['attempt_id'],item['revision']))
    return save(phase)
   updates=db.execute('SELECT *FROM journey_work_v3 WHERE student_id=?AND revision>done_revision ORDER BY provider,attempt_id LIMIT ?',(sid,limit)).fetchall()
   ordinal=db.execute('SELECT COALESCE(MAX(ordinal),0)FROM journey_refs_v3 WHERE student_id=?',(sid,)).fetchone()[0]
   for update in updates:
    ordinal+=1
    db.execute('INSERT INTO journey_refs_v3 VALUES(?,?,?,?,?,0)ON CONFLICT(student_id,provider,attempt_id)DO UPDATE SET revision=excluded.revision,done=0 WHERE journey_refs_v3.revision<>excluded.revision',(sid,ordinal,update['provider'],update['attempt_id'],update['revision']))
   if phase=='idle':phase='refs';db.execute("UPDATE journey_build_v3 SET phase='refs'WHERE student_id=?",(sid,))
  refs=[]if row['phase']=='seed'else db.execute('SELECT *FROM journey_refs_v3 WHERE student_id=?AND done=0 ORDER BY ordinal LIMIT ?',(sid,limit)).fetchall();question_units=0
  for work in refs:
   # Each complete reference has metadata/permission reads in addition to its
   # evidence batch. Four references keeps the tested SQL budget independent of
   # how fast a particular host happens to execute the cooperative time check.
   if projected>=4:break
   if not work['provider'].startswith('_'):checkpoint['content_changed']=True
   if work['provider']in legacy.PROJECTORS:
    count=source.source_limit(db,sid,work['provider'],work['attempt_id'])
    if question_units and question_units+count>200:break
    question_units+=count
    key=[work['provider'],work['attempt_id'],work['revision']];same=checkpoint.get('project_key')==key;offset=checkpoint.get('project_offset',0)if same else 0;trim_cursor=checkpoint.get('trim_cursor')if same else None
    stage=Projection(db,offset);legacy.PROJECTORS[work['provider']](stage,sid,work['attempt_id']);stage.apply_evidence();projected+=1
    if stage.writes>offset+200:
     checkpoint.update(project_key=key,project_offset=offset+200,trim_cursor=None);return save('refs')
    if stage.trim:
     sql,params=stage.trim;valid={tuple(v)for v in json.loads(params[2])}if len(params)>2 else set()
     tail=''if trim_cursor is None else'AND(source_key,skill_id)>(?,?)';args=params[:2]if trim_cursor is None else(*params[:2],*trim_cursor)
     records=db.execute('SELECT rowid source_order,source_key,skill_id FROM journey_evidence_v3 WHERE student_id=?AND attempt_key=?'+tail+' ORDER BY source_key,skill_id LIMIT 200',args).fetchall()
     obsolete=[item['source_order']for item in records if(item['source_key'],item['skill_id'])not in valid]
     if obsolete:db.execute('DELETE FROM journey_evidence_v3 WHERE rowid IN(SELECT value FROM json_each(?))',(api.packed(obsolete),))
     if len(records)==200:checkpoint.update(project_key=key,project_offset=stage.writes,trim_cursor=[records[-1]['source_key'],records[-1]['skill_id']]);return save('refs')
    if stage.attempt:
     sql,params=stage.attempt;db.execute(sql.replace('student_journey_attempts','journey_attempts_v3'),params)
    checkpoint.pop('project_key',None);checkpoint.pop('project_offset',None);checkpoint.pop('trim_cursor',None)
    if after_project:after_project(db,work)
   if fail:raise RuntimeError('synthetic interruption')
   db.execute('UPDATE journey_work_v3 SET done_revision=?WHERE student_id=?AND provider=?AND attempt_id=?AND revision=?',(work['revision'],sid,work['provider'],work['attempt_id'],work['revision']))
   db.execute('UPDATE journey_refs_v3 SET done=1 WHERE student_id=?AND provider=?AND attempt_id=?',(sid,work['provider'],work['attempt_id']))
   if time.perf_counter()-started>=.05:break
  pending=phase=='seed'or db.execute('SELECT 1 FROM journey_refs_v3 WHERE student_id=?AND done=0 LIMIT 1',(sid,)).fetchone()or db.execute('SELECT 1 FROM journey_work_v3 WHERE student_id=?AND revision>done_revision LIMIT 1',(sid,)).fetchone()
  published=False
  aggregation=None
  if not pending:
   if row['published_generation']is not None and not checkpoint.get('content_changed',True):
    saved=db.execute('SELECT payload_json FROM journey_generations_v3 WHERE student_id=?AND generation=?',(sid,row['published_generation'])).fetchone();meta=json.loads(saved[0]);meta['edge']=source.edge(db,sid)
    db.execute('UPDATE journey_generations_v3 SET source_revision=?,hard_revision=?,payload_json=?WHERE student_id=?AND generation=?',(row['source_revision'],row['hard_revision'],api.packed(meta),sid,row['published_generation']))
    db.execute('UPDATE journey_build_v3 SET due_at=?WHERE student_id=?',(meta['edge'],sid));return save('idle')
   if checkpoint.get('aggregate_source_revision')!=row['source_revision']:
    generation=row['generation']+1;checkpoint.update(aggregate_generation=generation,aggregate_source_revision=row['source_revision'])
    db.execute('UPDATE journey_build_v3 SET generation=?,checkpoint_json=?WHERE student_id=?',(generation,api.packed(checkpoint),sid))
   else:generation=checkpoint['aggregate_generation']
   aggregation=aggregate.tick(db,Projection(db),sid,grade,generation)
   if aggregation['complete']:
    # Only a small pointer/metadata write publishes already-durable fragments.
    old_snapshot=db.execute('SELECT payload_json FROM journey_generations_v3 WHERE student_id=?AND generation=?',(sid,row['published_generation'])).fetchone()
    legacy_revision=db.execute('SELECT revision FROM student_journey_state WHERE student_id=?',(sid,)).fetchone()
    revision=max(row['render_revision'],legacy_revision[0]if legacy_revision else 0)+1
    due=source.edge(db,sid)
    if not finalize_due and row['due_at']:due=min(due,row['due_at'])if due else row['due_at']
    db.execute('INSERT INTO journey_generations_v3 VALUES(?,?,?,?,?)',(sid,generation,row['source_revision'],row['hard_revision'],api.packed({'revision':revision,'grade':grade,'policy':ctl['policy_revision'],'edge':due,'academic':api.academic()[0]})))
    changed=db.execute("UPDATE journey_build_v3 SET previous_generation=published_generation,published_generation=?,render_revision=?,generation=?,phase='gc',due_at=?WHERE student_id=?AND source_revision=?",(generation,revision,generation,due,sid,row['source_revision'])).rowcount
    assert changed==1;published=True
    checkpoint['content_changed']=False
    checkpoint.pop('gc_generation',None);checkpoint.pop('gc_table',None)
   else:db.execute("UPDATE journey_build_v3 SET phase='aggregate'WHERE student_id=?",(sid,))
  db.execute('UPDATE journey_control_v3 SET clock=clock+1')
  db.execute('UPDATE journey_build_v3 SET queue_ticket=(SELECT clock FROM journey_control_v3 WHERE id=1)WHERE student_id=?',(sid,))
  db.execute('UPDATE journey_build_v3 SET checkpoint_json=?,failures=0 WHERE student_id=?',(api.packed(checkpoint),sid))
  return {'sid':sid,'references':projected,'questions':question_units,'discovered':discovered,'projected':projected,'aggregation':aggregation,'published':published,'seconds':time.perf_counter()-started}
 except BaseException as error:
  if 'sid'in locals():error.journey_student_id=sid
  raise

def read(db,sid,grade=None):
 row=db.execute('SELECT b.source_revision,b.hard_revision,b.render_revision,b.published_generation,s.source_revision published_source,s.hard_revision published_hard,s.payload_json FROM journey_build_v3 b LEFT JOIN journey_generations_v3 s ON s.student_id=b.student_id AND s.generation=b.published_generation WHERE b.student_id=?',(sid,)).fetchone()
 if not row or not row['payload_json']or row['hard_revision']>row['published_hard']:return None
 meta=json.loads(row['payload_json']);ctl=source.control(db);grade=source.grade(db,sid)if grade is None else grade
 if meta['grade']!=grade or meta['policy']!=ctl['policy_revision']or meta['academic']!=api.academic()[0]or meta['edge']and meta['edge']<=api.stamp():return None
 result=Sealed(aggregate.render(db,sid,grade,row['published_generation'],row['render_revision']))
 result.seal=(sid,grade,row['published_generation'],row['published_hard'],meta['policy'],meta['edge'],meta['academic'])
 if row['source_revision']>row['published_source']:result['updating']=True
 return result

class Sealed(dict):
 """The internal content seal is an attribute and never serialized to JSON."""

def valid_result(db,result):
 if not isinstance(result,Sealed):return True
 sid,grade,generation,hard,policy,edge,academic=result.seal
 row=db.execute('SELECT hard_revision,published_generation FROM journey_build_v3 WHERE student_id=?',(sid,)).fetchone();ctl=source.control(db)
 return bool(row and ctl and ctl['enabled']and row['hard_revision']<=hard and row['published_generation']==generation and ctl['policy_revision']==policy and source.grade(db,sid)==grade and academic==api.academic()[0]and(not edge or edge>api.stamp()))

def update_task(db,sid,grade,body):
 task=body.get('taskId');wanted=body.get('state')
 if not isinstance(task,str)or len(task)>250 or wanted not in('todo','done'):raise api.APIError('Nhiệm vụ không thuộc kế hoạch hiện tại.')
 value=read(db,sid,grade)
 if value is None:raise source.pending_error()
 if task not in{t['id']for t in value['tasks']}:raise api.APIError('Nhiệm vụ không thuộc kế hoạch hiện tại.')
 previous=next(t['state']for t in value['tasks']if t['id']==task)
 if 'revision'in body and body['revision']!=value['revision']and previous!=wanted:raise api.APIError('Kế hoạch vừa thay đổi. Hãy tải lại trước khi lưu.',409)
 if previous!=wanted:
  db.execute('INSERT INTO learning_task_states VALUES(?,?,?,?)ON CONFLICT(student_id,task_key)DO UPDATE SET state=excluded.state,updated_at=excluded.updated_at',(sid,task,wanted,api.stamp()))
 revision=db.execute('SELECT render_revision FROM journey_build_v3 WHERE student_id=?',(sid,)).fetchone()[0]
 return {'task':{'id':task,'state':wanted},'revision':revision}if body.get('patch')is True else read(db,sid,grade)
