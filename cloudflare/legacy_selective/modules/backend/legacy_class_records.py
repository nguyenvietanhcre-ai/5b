"""Bounded staff session metadata after existing class authorization."""
from .zoom_classroom import submission_metadata

def populate(db,sessions):
 by={r['id']:r for r in sessions}
 for r in sessions:r.update(assignments=[],attendance=[],scores=[],submissions=[])
 ids=list(by)
 for start in range(0,len(ids),40):
  chunk=ids[start:start+40];marks=','.join('?'for _ in chunk)
  for row in db.execute('SELECT * FROM class_assignments WHERE session_id IN ('+marks+') ORDER BY id',chunk):by[row['session_id']]['assignments'].append(dict(row))
  sql="SELECT a.session_id,a.student_id,a.status,coalesce(c.comment,'') comment FROM class_attendance a LEFT JOIN class_session_comments c ON c.session_id=a.session_id AND c.student_id=a.student_id WHERE a.session_id IN ("+marks+") UNION ALL SELECT c.session_id,c.student_id,NULL,c.comment FROM class_session_comments c WHERE c.session_id IN ("+marks+") AND NOT EXISTS(SELECT 1 FROM class_attendance a WHERE a.session_id=c.session_id AND a.student_id=c.student_id)"
  for row in db.execute(sql,chunk+chunk):by[row['session_id']]['attendance'].append(dict(row))
  sql="SELECT a.session_id owner_session,x.assignment_id,x.student_id,x.score,coalesce(c.comment,'') comment,0 legacy_branch FROM class_scores x JOIN class_assignments a ON a.id=x.assignment_id LEFT JOIN class_assignment_comments c ON c.assignment_id=x.assignment_id AND c.student_id=x.student_id WHERE a.session_id IN ("+marks+") UNION ALL SELECT a.session_id,c.assignment_id,c.student_id,NULL,c.comment,1 FROM class_assignment_comments c JOIN class_assignments a ON a.id=c.assignment_id WHERE a.session_id IN ("+marks+") AND NOT EXISTS(SELECT 1 FROM class_scores x WHERE x.assignment_id=c.assignment_id AND x.student_id=c.student_id) ORDER BY owner_session,legacy_branch,assignment_id,student_id"
  for row in db.execute(sql,chunk+chunk):value=dict(row);owner=value.pop('owner_session');value.pop('legacy_branch');by[owner]['scores'].append(value)
  sql='SELECT a.session_id owner_session,x.id,x.assignment_id,x.student_id,x.filename,x.mime_type,x.size,x.submitted_at FROM class_submissions x JOIN class_assignments a ON a.id=x.assignment_id WHERE a.session_id IN ('+marks+') AND x.id=(SELECT max(n.id) FROM class_submissions n WHERE n.assignment_id=x.assignment_id AND n.student_id=x.student_id) ORDER BY owner_session,x.assignment_id,x.student_id'
  for row in db.execute(sql,chunk):by[row['owner_session']]['submissions'].append(submission_metadata(row,True))


def populate_student(db,sessions,student_id):
 """Read only this student's records in an already authorized class."""
 by={r['id']:r for r in sessions}
 for r in sessions:r.update(personal_comment='',attendance_status=None,assignments=[])
 ids=list(by)
 for start in range(0,len(ids),70):
  chunk=ids[start:start+70];marks=','.join('?'for _ in chunk)
  for r in db.execute('SELECT session_id,comment FROM class_session_comments WHERE student_id=? AND session_id IN ('+marks+')',[student_id,*chunk]):by[r['session_id']]['personal_comment']=r['comment']
  for r in db.execute('SELECT session_id,status FROM class_attendance WHERE student_id=? AND session_id IN ('+marks+')',[student_id,*chunk]):by[r['session_id']]['attendance_status']=r['status']
  sql="SELECT a.*,s.score,coalesce(c.comment,'') comment,x.id submission_id,x.filename submission_filename,x.mime_type submission_mime,x.size submission_size,x.submitted_at submission_time FROM class_assignments a LEFT JOIN class_scores s ON s.assignment_id=a.id AND s.student_id=? LEFT JOIN class_assignment_comments c ON c.assignment_id=a.id AND c.student_id=? LEFT JOIN class_submissions x ON x.id=(SELECT max(n.id) FROM class_submissions n WHERE n.assignment_id=a.id AND n.student_id=?) WHERE a.session_id IN ("+marks+") ORDER BY a.id"
  for r in db.execute(sql,[student_id,student_id,student_id,*chunk]):
   value=dict(r);submission=None
   if value['submission_id'] is not None:submission=submission_metadata({'id':value['submission_id'],'assignment_id':value['id'],'student_id':student_id,'filename':value['submission_filename'],'mime_type':value['submission_mime'],'size':value['submission_size'],'submitted_at':value['submission_time']})
   for k in ('submission_id','submission_filename','submission_mime','submission_size','submission_time'):value.pop(k)
   value['submission']=submission;by[value['session_id']]['assignments'].append(value)

