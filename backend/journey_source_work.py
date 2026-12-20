"""Durable source discovery and metadata preparation for the F05 consumer."""
import json,time
from . import platform_api as api,journey_event_index as events,journey_main_index as main
from .schema_capabilities import schema_probe

DERIVED_TABLES=frozenset(('journey_control_v3','journey_build_v3','journey_work_v3','journey_generations_v3','journey_refs_v3','journey_evidence_v3','journey_attempts_v3','journey_aggregate_work_v3','journey_window_v3','journey_canonical_v3','journey_parts_v3','journey_history_v3','journey_entries_v3','journey_groups_v3','journey_event_sources_v3','journey_event_source_work_v3','journey_main_sources_v3','journey_main_source_work_v3'))

def control(db):
 if not schema_probe(db,'journey_control_v3','table').fetchone():return None
 return db.execute('SELECT *FROM journey_control_v3 WHERE id=1').fetchone()

def active(db):
 row=control(db);return bool(row and row['enabled'])

def ensure(db,sid):
 db.execute('INSERT INTO journey_build_v3(student_id,queue_ticket)SELECT ?,clock FROM journey_control_v3 WHERE id=1 AND NOT EXISTS(SELECT 1 FROM journey_build_v3 WHERE student_id=?)AND EXISTS(SELECT 1 FROM students WHERE id=?)',(sid,sid,sid))

def grade(db,sid):
 row=db.execute('SELECT s.grade_level,a.birth_year FROM students s LEFT JOIN accounts a ON a.id=s.account_id WHERE s.id=?',(sid,)).fetchone()
 if not row:return None
 return api.grade_for_student(db,sid,row['birth_year'])if row['birth_year']is not None else row['grade_level']

def pending_error():
 error=api.APIError('Bản đồ kỹ năng và kế hoạch ôn đang được cập nhật. Vui lòng thử lại sau ít phút.',503)
 error.code='learning_journey_building';return error

def backfill(db,limit=10):
 row=control(db)
 if not row:raise ValueError('F05 migration is absent')
 if not row['capture_enabled']or not row['processing_enabled']:db.execute('UPDATE journey_control_v3 SET capture_enabled=1,processing_enabled=1 WHERE id=1')
 if row['backfill_complete']:return True
 tail=''if row['backfill_cursor']is None else'WHERE id>?';args=(limit,)if row['backfill_cursor']is None else(row['backfill_cursor'],limit)
 rows=db.execute('SELECT id FROM students '+tail+' ORDER BY id LIMIT ?',args).fetchall()
 for student in rows:ensure(db,student[0])
 db.execute('UPDATE journey_control_v3 SET backfill_cursor=?,backfill_complete=?WHERE id=1',(rows[-1][0]if rows else row['backfill_cursor'],int(len(rows)<limit)))
 return len(rows)<limit

def delete_page(db,table,sid,limit=200):
 rows=db.execute('SELECT rowid FROM '+table+' WHERE student_id=?LIMIT ?',(sid,limit)).fetchall()
 if rows:db.execute('DELETE FROM '+table+' WHERE rowid IN(SELECT value FROM json_each(?))',(api.packed([row[0]for row in rows]),))
 return len(rows)<limit

def copy_step(db,row,checkpoint):
 sid=row['student_id'];table=checkpoint.get('copy_table',0);cursor=checkpoint.get('copy_cursor');names=[('learning_evidence','journey_evidence_v3'),('student_journey_attempts','journey_attempts_v3')]
 if table==2:
  tail=''if cursor is None else'AND(provider,attempt_id)>(?,?)';args=(sid,)if cursor is None else(sid,*cursor)
  rows=db.execute('SELECT provider,attempt_id FROM student_journey_dirty WHERE student_id=?'+tail+' ORDER BY provider,attempt_id LIMIT 10',args).fetchall()
  for item in rows:enqueue(db,sid,item['provider'],item['attempt_id'])
  if len(rows)==10:
   checkpoint.update(copy_table=2,copy_cursor=[rows[-1]['provider'],rows[-1]['attempt_id']]);return 'copy',checkpoint
  old=db.execute('SELECT *FROM student_journey_state WHERE student_id=?',(sid,)).fetchone()
  valid=old and json.loads(old['payload_json']).get('_projectionVersion')==2
  if valid:db.execute('UPDATE journey_build_v3 SET due_at=?WHERE student_id=?',(old['next_due_at'],sid))
  checkpoint={'initialized':True,'needs_rebuild':not valid};return 'refs'if valid else'reset',checkpoint
 old,new=names[table];take=200 if table==0 else 10;tail=''if cursor is None else'AND rowid>?';args=(sid,take)if cursor is None else(sid,cursor,take)
 rows=db.execute('SELECT rowid source_order,*FROM '+old+' WHERE student_id=?'+tail+' ORDER BY rowid LIMIT ?',args).fetchall()
 if rows:
  values=[[record[k]for k in record.keys()if k!='source_order']for record in rows];columns=','.join("json_extract(value,'$["+str(i)+"]')"for i in range(len(values[0])))
  db.execute('INSERT OR IGNORE INTO '+new+' SELECT '+columns+' FROM json_each(?)ORDER BY CAST(key AS INTEGER)',(api.packed(values),))
 if len(rows)<take:table+=1;cursor=None
 elif rows:cursor=rows[-1]['source_order']
 checkpoint.update(copy_table=table,copy_cursor=cursor);return 'copy',checkpoint

def metadata_step(db,row,checkpoint,policy):
 sid=row['student_id'];target=[row['metadata_revision'],policy]
 if row['metadata_done']>=0 and row['policy_done']==policy:
  return hot_metadata_step(db,row,checkpoint)
 if checkpoint.get('metadata_target')!=target:
  checkpoint.update(metadata_target=target,metadata_phase=0)
 phase=checkpoint['metadata_phase']
 if phase<2:
  table=('journey_event_sources_v3','journey_main_sources_v3')[phase]
  if delete_page(db,table,sid):
   state=('journey_event_source_work_v3','journey_main_source_work_v3')[phase];db.execute('DELETE FROM '+state+' WHERE student_id=?',(sid,));checkpoint['metadata_phase']+=1
 elif phase<4:
  step=(events,main)[phase-2].seed_step(db,sid)
  if step['complete']:checkpoint['metadata_phase']+=1
 else:
  pending=db.execute("SELECT provider,attempt_id,revision FROM journey_work_v3 WHERE student_id=?AND provider IN('_main_meta','_event_meta')AND revision>done_revision ORDER BY first_ticket LIMIT 10",(sid,)).fetchall()
  if pending:
   for item in pending:db.execute('UPDATE journey_work_v3 SET done_revision=?WHERE student_id=?AND provider=?AND attempt_id=?AND revision=?',(item['revision'],sid,item['provider'],item['attempt_id'],item['revision']))
   return False
  db.execute('UPDATE journey_build_v3 SET metadata_done=?,policy_done=?WHERE student_id=?',(target[0],target[1],sid));checkpoint.pop('metadata_target',None);checkpoint.pop('metadata_phase',None);return True
 return False

def hot_metadata_step(db,row,checkpoint):
 sid=row['student_id'];item=db.execute("SELECT *FROM journey_work_v3 WHERE student_id=?AND provider IN('_main_meta','_event_meta')AND revision>done_revision ORDER BY first_ticket LIMIT 1",(sid,)).fetchone()
 if not item:
  for table in('journey_event_source_work_v3','journey_main_source_work_v3'):db.execute('UPDATE '+table+' SET ready=1 WHERE student_id=?',(sid,))
  db.execute('UPDATE journey_build_v3 SET metadata_done=?WHERE student_id=?',(row['metadata_revision'],sid));checkpoint.pop('hot_metadata',None);return True
 key=[item['provider'],item['attempt_id'],item['revision']];state=checkpoint.get('hot_metadata',{})
 if state.get('key')!=key:state={'key':key,'phase':'refresh','cursor':None}
 identity,edge=json.loads(item['attempt_id']);is_main=item['provider']=='_main_meta'
 if state['phase']=='refresh':
  if is_main:result=main.refresh_attempt(db,sid,identity,state['cursor']);state['cursor']=result['checkpoint']
  else:
   source_limit(db,sid,'event',identity);result=events.refresh_attempt(db,sid,identity,state['cursor']or 0);state['cursor']=result['position']
  if result['complete']:state.update(phase='replay',cursor=None)
 else:
  # Only later event attempts can have their freshness changed by this source.
  # A normal new draft/event therefore does not replay old completed history.
  cursor=state['cursor']
  if is_main:
   tail=''if cursor is None else'AND(started_at,rowid)>(?,?)';args=(sid,edge)if cursor is None else(sid,edge,*cursor)
   records=db.execute('SELECT id,started_at,rowid sequence FROM learning_event_attempts INDEXED BY journey_event_started_v3 WHERE student_id=?AND started_at>=?AND submitted_at IS NOT NULL '+tail+' ORDER BY started_at,rowid LIMIT 10',args).fetchall()
   if records:state['cursor']=[records[-1]['started_at'],records[-1]['sequence']]
  else:
   records=db.execute('SELECT id,rowid sequence FROM learning_event_attempts INDEXED BY journey_event_submitted_v3 WHERE student_id=?AND rowid>?AND submitted_at IS NOT NULL ORDER BY rowid LIMIT 10',(sid,edge if cursor is None else cursor)).fetchall()
   if records:state['cursor']=records[-1]['sequence']
  for record in records:enqueue(db,sid,'event',record['id'])
  if len(records)<10:
   db.execute('UPDATE journey_work_v3 SET done_revision=?WHERE student_id=?AND provider=?AND attempt_id=?AND revision=?',(item['revision'],sid,item['provider'],item['attempt_id'],item['revision']));checkpoint.pop('hot_metadata',None);return False
 checkpoint['hot_metadata']=state;return False

def source_limit(db,sid,provider,identity):
 """Reject malformed oversized imports without ACK; never truncate evidence."""
 if provider=='main':
  count=db.execute('SELECT COUNT(*)FROM(SELECT 1 FROM exam_items WHERE exam_id=?LIMIT 201)',(identity,)).fetchone()[0]
  if count>200:raise ValueError('F05 oversized main source; operator review required')
  return count
 elif provider in('school','event'):
  if provider=='school':row=db.execute("SELECT length(CAST(snapshot AS BLOB)),CASE WHEN length(CAST(snapshot AS BLOB))<=524288 THEN json_array_length(snapshot,'$.questions')END FROM school_exam_attempts WHERE student_id=?AND id=?",(sid,identity)).fetchone()
  else:row=db.execute("SELECT length(CAST(e.snapshot_json AS BLOB)),CASE WHEN length(CAST(e.snapshot_json AS BLOB))<=524288 THEN json_array_length(e.snapshot_json,'$.questions')END FROM learning_event_attempts a JOIN learning_events e ON e.id=a.event_id WHERE a.student_id=?AND a.id=?",(sid,identity)).fetchone()
  if row and(row[0]>524288 or(row[1]or 0)>200):raise ValueError('F05 oversized source; operator review required')
  return (row[1]or 0)if row else 0
 return 1

def enqueue(db,sid,provider,identity,hard=True):
 if provider=='rebuild':identity=''
 ensure(db,sid);db.execute('UPDATE journey_control_v3 SET clock=clock+1 WHERE id=1');revision=db.execute('SELECT clock FROM journey_control_v3 WHERE id=1').fetchone()[0]
 db.execute('UPDATE journey_build_v3 SET source_revision=?,hard_revision=CASE WHEN ?THEN ?ELSE hard_revision END,next_due_ms=0 WHERE student_id=?',(revision,int(hard),revision,sid))
 db.execute('INSERT INTO journey_work_v3 VALUES(?,?,?,?,0,?)ON CONFLICT(student_id,provider,attempt_id)DO UPDATE SET revision=excluded.revision',(sid,provider,str(identity),revision,revision))

def due_step(db,sid,previous,cursor=None):
 from .learning_journey import finalize
 row=db.execute('SELECT *FROM learning_event_attempts WHERE student_id=?AND submitted_at IS NULL AND due_at<=?ORDER BY due_at LIMIT 1',(sid,api.stamp())).fetchone()
 if row:finalize(db,row,True);return {'complete':False,'cursor':cursor}
 # Published-at edges carry a cursor, so multiple equal timestamps are neither
 # skipped nor re-enqueued forever while their complete snapshot is building.
 tail=''if cursor is None else'AND(published_at,id)>(?,?)';args=(sid,previous,api.stamp())if cursor is None else(sid,previous,api.stamp(),*cursor)
 rows=db.execute('SELECT id,published_at FROM learning_event_attempts WHERE student_id=?AND published_at>=?AND published_at<=?AND earned IS NOT NULL '+tail+' ORDER BY published_at,id LIMIT 11',args).fetchall()
 for row in rows[:10]:enqueue(db,sid,'event',row['id'])
 # A large simultaneous release becomes ordinary revisioned references through
 # a durable cursor in the caller instead of one unbounded SELECT/finalize.
 return {'complete':len(rows)<=10,'cursor':[rows[9]['published_at'],rows[9]['id']]if len(rows)>10 else cursor}

def mirror(db,sid,key):
 attempt,source,skill=json.loads(key);args=(sid,attempt,source,skill)
 row=db.execute('SELECT *FROM learning_evidence WHERE student_id=?AND attempt_key=?AND source_key=?AND skill_id=?',args).fetchone()
 if not row:db.execute('DELETE FROM journey_evidence_v3 WHERE student_id=?AND attempt_key=?AND source_key=?AND skill_id=?',args);return
 values=[row[k]for k in row.keys()]
 db.execute('INSERT INTO journey_evidence_v3 VALUES(?,?,?,?,?,?,?,?,?,?,?)ON CONFLICT(student_id,attempt_key,source_key,skill_id)DO UPDATE SET earned=excluded.earned,maximum=excluded.maximum,first_attempt=excluded.first_attempt,assistance=excluded.assistance',values)

def edge(db,sid):
 a=db.execute('SELECT MIN(due_at)FROM learning_event_attempts WHERE student_id=?AND submitted_at IS NULL',(sid,)).fetchone()[0]
 b=db.execute('SELECT MIN(published_at)FROM learning_event_attempts WHERE student_id=?AND earned IS NOT NULL AND published_at>?',(sid,api.stamp())).fetchone()[0]
 return min(x for x in(a,b)if x is not None)if a is not None or b is not None else None
