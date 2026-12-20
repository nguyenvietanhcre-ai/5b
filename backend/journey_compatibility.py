"""Controlled F03-reader handback under an exclusive, closed release lock.

Only derived tables are reconciled. Sources, submissions, AI, access, balances,
task states and backups are never restored or regraded here.
"""
import json,re
from . import platform_api as api,journey_source_work as source,journey_aggregate as aggregate,student_skill_summary as legacy

def tick(db,release_id):
 if not isinstance(release_id,str)or not re.fullmatch('[a-f0-9]{40}',release_id):raise api.APIError('Invalid rollback owner.',409)
 ctl=source.control(db)
 if not ctl or not ctl['enabled']or ctl['capture_enabled']or ctl['processing_enabled']:raise api.APIError('Pause and seal F05 before compatibility reconciliation.',409)
 state=json.loads(ctl['rollback_json'])
 if state and state['releaseId']!=release_id:raise api.APIError('Another release owns compatibility reconciliation.',409)
 if not state:state={'releaseId':release_id,'cursor':None,'complete':False}
 if state['complete']:return {'complete':True}
 sid=state.get('student')
 if sid is None:
  tail=''if state['cursor']is None else'WHERE id>?';args=()if state['cursor']is None else(state['cursor'],)
  row=db.execute('SELECT id FROM students '+tail+' ORDER BY id LIMIT 1',args).fetchone()
  if not row:
   state['complete']=True;db.execute('UPDATE journey_control_v3 SET rollback_json=?,rollback_ready=1 WHERE id=1',(api.packed(state),));return {'complete':True}
  sid=row[0];state.update(student=sid,phase=0,row_cursor=None)
 build=db.execute('SELECT *FROM journey_build_v3 WHERE student_id=?',(sid,)).fetchone()
 saved=db.execute('SELECT *FROM journey_generations_v3 WHERE student_id=?AND generation=?',(sid,build['published_generation']if build else None)).fetchone()
 if not saved or saved['source_revision']!=build['source_revision']or saved['hard_revision']!=build['hard_revision']:raise api.APIError('Reconcile only a complete current F05 publication.',409)
 meta=json.loads(saved['payload_json']);phase=state['phase'];cursor=state['row_cursor'];units=0
 if phase<4:
  new,old=('journey_evidence_v3','learning_evidence')if phase<2 else('journey_attempts_v3','student_journey_attempts');table=new if phase%2==0 else old
  tail=''if cursor is None else'AND rowid>?';args=(sid,)if cursor is None else(sid,cursor)
  rows=db.execute('SELECT rowid source_order,*FROM '+table+' WHERE student_id=?'+tail+' ORDER BY rowid LIMIT 200',args).fetchall();units=len(rows)
  for row in rows:
   if phase%2==0:
    values=[row[k]for k in row.keys()if k!='source_order']
    if old=='learning_evidence':db.execute('INSERT INTO learning_evidence VALUES(?,?,?,?,?,?,?,?,?,?,?)ON CONFLICT(student_id,attempt_key,source_key,skill_id)DO UPDATE SET earned=excluded.earned,maximum=excluded.maximum,first_attempt=excluded.first_attempt,assistance=excluded.assistance',values)
    else:db.execute('INSERT INTO student_journey_attempts VALUES(?,?,?,?,?,?,?)ON CONFLICT(student_id,provider,attempt_id)DO UPDATE SET sequence=excluded.sequence,created_at=excluded.created_at,history_json=excluded.history_json,progress_json=excluded.progress_json',values)
   else:
    columns=('attempt_key','source_key','skill_id')if phase<2 else('provider','attempt_id');condition=' AND '.join(k+'=?'for k in columns)
    if not db.execute('SELECT 1 FROM '+new+' WHERE student_id=?AND '+condition,(sid,*(row[k]for k in columns))).fetchone():db.execute('DELETE FROM '+old+' WHERE rowid=?',(row['source_order'],))
  if len(rows)<200:state.update(phase=phase+1,row_cursor=None)
  elif rows:state['row_cursor']=rows[-1]['source_order']
 elif phase==4:
  tail=''if cursor is None else'AND ordinal>?';args=(sid,build['published_generation'])if cursor is None else(sid,build['published_generation'],cursor)
  rows=db.execute("SELECT ordinal,part_key,payload_json FROM journey_parts_v3 WHERE student_id=?AND generation=?AND kind='skill'"+tail+' ORDER BY ordinal LIMIT 10',args).fetchall();units=len(rows)
  for row in rows:
   value=json.loads(row['payload_json']);db.execute('INSERT INTO student_skill_summary VALUES(?,?,?,?)ON CONFLICT(student_id,skill_id)DO UPDATE SET payload_json=excluded.payload_json,tasks_json=excluded.tasks_json',(sid,row['part_key'],api.packed(value['skill']),api.packed(value['tasks'])))
  if len(rows)<10:state.update(phase=5,row_cursor=None)
  elif rows:state['row_cursor']=rows[-1]['ordinal']
 elif phase==5:
  tail=''if cursor is None else'AND skill_id>?';args=(sid,)if cursor is None else(sid,cursor)
  rows=db.execute('SELECT skill_id FROM student_skill_summary WHERE student_id=?'+tail+' ORDER BY skill_id LIMIT 10',args).fetchall();units=len(rows)
  for row in rows:
   if not db.execute("SELECT 1 FROM journey_parts_v3 WHERE student_id=?AND generation=?AND kind='skill'AND part_key=?",(sid,build['published_generation'],row[0])).fetchone():db.execute('DELETE FROM student_skill_summary WHERE student_id=?AND skill_id=?',(sid,row[0]))
  if len(rows)<10:state.update(phase=6,row_cursor=None)
  elif rows:state['row_cursor']=rows[-1][0]
 elif phase==6:
  rows=db.execute('SELECT provider,attempt_id FROM student_journey_dirty WHERE student_id=?LIMIT 200',(sid,)).fetchall();units=len(rows)
  for row in rows:db.execute('DELETE FROM student_journey_dirty WHERE student_id=?AND provider=?AND attempt_id=?',(sid,*row))
  if len(rows)<200:state.update(phase=7,row_cursor=None)
 else:
  value=aggregate.render(db,sid,meta['grade'],build['published_generation'],build['render_revision'])
  payload={k:value[k]for k in('history','progressGroups')};payload.update(_projectionVersion=2,_projectionGrade=meta['grade'])
  db.execute('INSERT INTO student_journey_state VALUES(?,?,?,?)ON CONFLICT(student_id)DO UPDATE SET revision=excluded.revision,next_due_at=excluded.next_due_at,payload_json=excluded.payload_json',(sid,build['render_revision'],meta['edge'],api.packed(payload)))
  actual=legacy._render(db,sid,meta['grade'],db.execute('SELECT *FROM student_journey_state WHERE student_id=?',(sid,)).fetchone())
  if actual!=value:raise api.APIError('Legacy compatibility parity failed; keep release closed.',409)
  state={'releaseId':release_id,'cursor':sid,'complete':False}
 db.execute('UPDATE journey_control_v3 SET rollback_json=?WHERE id=1',(api.packed(state),));return {'complete':False,'units':units,'stage':'compatibility'}
