"""Candidate bounded metadata for prior main-question exposure (all statuses)."""
import json,time
DDL='''CREATE INDEX journey_main_scan_v3 ON exam_attempts(student_id);
CREATE TABLE journey_main_sources_v3(student_id INTEGER,attempt_id INTEGER,question_id INTEGER,started_at TEXT,PRIMARY KEY(student_id,attempt_id,question_id));
CREATE INDEX journey_main_prior_v3 ON journey_main_sources_v3(student_id,question_id,started_at);
CREATE TABLE journey_main_source_work_v3(student_id INTEGER PRIMARY KEY,sequence INTEGER,position INTEGER NOT NULL DEFAULT 0,ready INTEGER NOT NULL DEFAULT 0);
'''

def upsert(db,records):
 if not records:return
 columns=','.join("json_extract(value,'$["+str(i)+"]')"for i in range(4))
 db.execute('INSERT INTO journey_main_sources_v3 SELECT '+columns+' FROM json_each(?)WHERE 1 ON CONFLICT(student_id,attempt_id,question_id)DO UPDATE SET started_at=excluded.started_at WHERE journey_main_sources_v3.started_at IS NOT excluded.started_at',(json.dumps(records),))

def seed_step(db,sid,*,budget=200,max_attempts=10):
 started=time.perf_counter()
 state=db.execute('SELECT *FROM journey_main_source_work_v3 WHERE student_id=?',(sid,)).fetchone()
 if not state:
  db.execute('INSERT INTO journey_main_source_work_v3(student_id)VALUES(?)',(sid,));state=db.execute('SELECT *FROM journey_main_source_work_v3 WHERE student_id=?',(sid,)).fetchone()
 if state['ready']:return {'complete':True,'attempts':0,'questions':0}
 cursor=state['sequence'];position=state['position'];questions=attempts=0
 while attempts<max_attempts and questions<budget:
  relation='>='if position else'>';tail=''if cursor is None else'AND rowid'+relation+'?';args=(sid,)if cursor is None else(sid,cursor)
  row=db.execute('SELECT rowid sequence,id,exam_id,started_at FROM exam_attempts INDEXED BY journey_main_scan_v3 WHERE student_id=?'+tail+' ORDER BY rowid LIMIT 1',args).fetchone()
  if not row:
   db.execute('UPDATE journey_main_source_work_v3 SET ready=1 WHERE student_id=?',(sid,));return {'complete':True,'attempts':attempts,'questions':questions}
  take=min(20,budget-questions)
  items=db.execute('SELECT i.position,v.question_id FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=?AND i.position>?ORDER BY i.position LIMIT ?',(row['exam_id'],position,take)).fetchall()
  upsert(db,[(sid,row['id'],item['question_id'],row['started_at'])for item in items])
  questions+=len(items);cursor=row['sequence']
  if len(items)<take:position=0;attempts+=1
  else:position=items[-1]['position']
  db.execute('UPDATE journey_main_source_work_v3 SET sequence=?,position=?WHERE student_id=?',(cursor,position,sid))
  if time.perf_counter()-started>=.05:break
 return {'complete':False,'attempts':attempts,'questions':questions}

def used_versions(db,packed_versions,sid,started_at):
 state=db.execute('SELECT ready FROM journey_main_source_work_v3 WHERE student_id=?',(sid,)).fetchone()
 if not state or not state['ready']:raise ValueError('Main source index is not ready')
 return db.execute('SELECT target.id FROM json_each(?) wanted JOIN question_versions target ON target.id=wanted.value WHERE EXISTS(SELECT 1 FROM journey_main_sources_v3 p WHERE p.student_id=?AND p.question_id=target.question_id AND p.started_at<=?LIMIT 1)',(packed_versions,sid,started_at)).fetchall()

def refresh_attempt(db,sid,identity,checkpoint=None,*,budget=20):
 """Clear/fill a changed metadata reference without acknowledging it early."""
 db.execute('UPDATE journey_main_source_work_v3 SET ready=0 WHERE student_id=?',(sid,))
 checkpoint=checkpoint or{'phase':'clear','position':0}
 if checkpoint['phase']=='clear':
  rows=db.execute('SELECT question_id FROM journey_main_sources_v3 WHERE student_id=?AND attempt_id=?LIMIT ?',(sid,identity,budget)).fetchall()
  if rows:db.execute('DELETE FROM journey_main_sources_v3 WHERE student_id=?AND attempt_id=?AND question_id IN(SELECT value FROM json_each(?))',(sid,identity,json.dumps([row[0]for row in rows])))
  return {'complete':False,'checkpoint':{'phase':'fill','position':0}if len(rows)<budget else checkpoint,'questions':len(rows)}
 row=db.execute('SELECT id,exam_id,started_at FROM exam_attempts WHERE student_id=?AND id=?',(sid,identity)).fetchone()
 if not row:return {'complete':True,'checkpoint':checkpoint,'questions':0}
 items=db.execute('SELECT i.position,v.question_id FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=?AND i.position>?ORDER BY i.position LIMIT ?',(row['exam_id'],checkpoint['position'],budget)).fetchall()
 upsert(db,[(sid,row['id'],item['question_id'],row['started_at'])for item in items])
 return {'complete':len(items)<budget,'checkpoint':{'phase':'fill','position':items[-1]['position']if items else checkpoint['position']},'questions':len(items)}
