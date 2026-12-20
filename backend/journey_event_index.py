"""Candidate metadata index for event freshness; disabled until consumer gates.

Each source attempt is read in bounded question slices. The event projector uses
one earlier source representative per current canonical key, preserving the
baseline predicate without scanning every prior event for every reference.
"""
import json
from .content_metadata import Batch
from .learning_journey import tag

DDL='''CREATE INDEX journey_event_scan_v3 ON learning_event_attempts(student_id);
CREATE TABLE journey_event_sources_v3(student_id INTEGER,attempt_id TEXT,sequence INTEGER,position INTEGER,source_key TEXT,canonical TEXT,PRIMARY KEY(student_id,attempt_id,position));
CREATE INDEX journey_event_prior_v3 ON journey_event_sources_v3(student_id,canonical,sequence);
CREATE TABLE journey_event_source_work_v3(student_id INTEGER PRIMARY KEY,sequence INTEGER,position INTEGER NOT NULL DEFAULT 0,ready INTEGER NOT NULL DEFAULT 0);
'''

def seed_step(db,sid,*,budget=200,max_attempts=10):
 state=db.execute('SELECT *FROM journey_event_source_work_v3 WHERE student_id=?',(sid,)).fetchone()
 if not state:
  db.execute('INSERT INTO journey_event_source_work_v3(student_id)VALUES(?)',(sid,));state=db.execute('SELECT *FROM journey_event_source_work_v3 WHERE student_id=?',(sid,)).fetchone()
 if state['ready']:return {'complete':True,'attempts':0,'questions':0}
 cursor=state['sequence'];position=state['position'];questions=attempts=0
 while attempts<max_attempts and questions<budget:
  relation='>='if position else'>';tail=''if cursor is None else'AND a.rowid'+relation+'?';args=(sid,)if cursor is None else(sid,cursor)
  row=db.execute('SELECT a.rowid sequence,a.id,CASE WHEN length(CAST(e.snapshot_json AS BLOB))<=524288 THEN e.snapshot_json END snapshot_json FROM learning_event_attempts a INDEXED BY journey_event_scan_v3 JOIN learning_events e ON e.id=a.event_id WHERE a.student_id=?'+tail+' ORDER BY a.rowid LIMIT 1',args).fetchone()
  if not row:
   db.execute('UPDATE journey_event_source_work_v3 SET ready=1 WHERE student_id=?',(sid,));return {'complete':True,'attempts':attempts,'questions':questions}
  if row['snapshot_json']is None:raise ValueError('Oversized event metadata requires operator review')
  spec=json.loads(row['snapshot_json']);all_questions=spec['questions'];part=all_questions[position:position+min(20,budget-questions)]
  lookup=Batch(db,[q['sourceKey']for q in part]);records=[]
  for offset,q in enumerate(part):records.append((sid,row['id'],row['sequence'],position+offset,q['sourceKey'],tag(lookup,q['sourceKey']).get('canonical_key',q['sourceKey'])))
  for values in records:
   db.execute('INSERT INTO journey_event_sources_v3 VALUES(?,?,?,?,?,?)ON CONFLICT(student_id,attempt_id,position)DO UPDATE SET sequence=excluded.sequence,source_key=excluded.source_key,canonical=excluded.canonical WHERE journey_event_sources_v3.sequence IS NOT excluded.sequence OR journey_event_sources_v3.source_key IS NOT excluded.source_key OR journey_event_sources_v3.canonical IS NOT excluded.canonical',values)
  questions+=len(part);position+=len(part);cursor=row['sequence']
  if position>=len(all_questions):position=0;attempts+=1
  db.execute('UPDATE journey_event_source_work_v3 SET sequence=?,position=?WHERE student_id=?',(cursor,position,sid))
 return {'complete':False,'attempts':attempts,'questions':questions}

def refresh_attempt(db,sid,identity,position=0,*,budget=20):
 """Caller keeps readiness closed until every metadata reference is complete."""
 db.execute('UPDATE journey_event_source_work_v3 SET ready=0 WHERE student_id=?',(sid,))
 row=db.execute('SELECT a.rowid sequence,e.snapshot_json FROM learning_event_attempts a JOIN learning_events e ON e.id=a.event_id WHERE a.student_id=?AND a.id=?',(sid,identity)).fetchone()
 if not row:
  rows=db.execute('SELECT position FROM journey_event_sources_v3 WHERE student_id=?AND attempt_id=?LIMIT ?',(sid,identity,budget)).fetchall()
  for r in rows:db.execute('DELETE FROM journey_event_sources_v3 WHERE student_id=?AND attempt_id=?AND position=?',(sid,identity,r[0]))
  return {'complete':len(rows)<budget,'position':0,'questions':len(rows)}
 questions=json.loads(row['snapshot_json'])['questions'];part=questions[position:position+budget];lookup=Batch(db,[q['sourceKey']for q in part])
 for offset,q in enumerate(part):
  values=(sid,identity,row['sequence'],position+offset,q['sourceKey'],tag(lookup,q['sourceKey']).get('canonical_key',q['sourceKey']))
  db.execute('INSERT INTO journey_event_sources_v3 VALUES(?,?,?,?,?,?)ON CONFLICT(student_id,attempt_id,position)DO UPDATE SET sequence=excluded.sequence,source_key=excluded.source_key,canonical=excluded.canonical WHERE journey_event_sources_v3.sequence IS NOT excluded.sequence OR journey_event_sources_v3.source_key IS NOT excluded.source_key OR journey_event_sources_v3.canonical IS NOT excluded.canonical',values)
 position+=len(part)
 if position>=len(questions):
  remaining=budget-len(part)
  old=db.execute('SELECT position FROM journey_event_sources_v3 WHERE student_id=?AND attempt_id=?AND position>=?LIMIT ?',(sid,identity,len(questions),remaining)).fetchall()
  for r in old:db.execute('DELETE FROM journey_event_sources_v3 WHERE student_id=?AND attempt_id=?AND position=?',(sid,identity,r[0]))
  return {'complete':len(old)<remaining,'position':position,'questions':len(part)+len(old)}
 return {'complete':False,'position':position,'questions':len(part)}

def refresh_canonical(db,sid,cursor=None,*,budget=200):
 db.execute('UPDATE journey_event_source_work_v3 SET ready=0 WHERE student_id=?',(sid,))
 tail=''if cursor is None else'AND(attempt_id,position)>(?,?)';args=(sid,budget)if cursor is None else(sid,*cursor,budget)
 rows=db.execute('SELECT attempt_id,position,source_key,canonical FROM journey_event_sources_v3 WHERE student_id=?'+tail+' ORDER BY attempt_id,position LIMIT ?',args).fetchall();lookup=Batch(db,[r['source_key']for r in rows])
 for row in rows:
  canonical=tag(lookup,row['source_key']).get('canonical_key',row['source_key'])
  if row['canonical']!=canonical:db.execute('UPDATE journey_event_sources_v3 SET canonical=?WHERE student_id=?AND attempt_id=?AND position=?',(canonical,sid,row['attempt_id'],row['position']))
 return {'complete':len(rows)<budget,'cursor':[rows[-1]['attempt_id'],rows[-1]['position']]if rows else cursor,'questions':len(rows)}

def prior_sources(db,sid,identity):
 state=db.execute('SELECT ready FROM journey_event_source_work_v3 WHERE student_id=?',(sid,)).fetchone()
 if not state or not state['ready']:raise ValueError('Event source index is not ready')
 row=db.execute('SELECT a.rowid sequence,e.snapshot_json FROM learning_event_attempts a JOIN learning_events e ON e.id=a.event_id WHERE a.student_id=?AND a.id=?',(sid,identity)).fetchone()
 if not row:return []
 keys=[q['sourceKey']for q in json.loads(row['snapshot_json'])['questions']];lookup=Batch(db,keys);canonical={tag(lookup,k).get('canonical_key',k)for k in keys};result=[]
 return db.execute('SELECT p.source_key FROM json_each(?) k JOIN journey_event_sources_v3 p ON p.rowid=(SELECT rowid FROM journey_event_sources_v3 s WHERE s.student_id=?AND s.canonical IS k.value AND s.sequence<?ORDER BY s.sequence LIMIT 1)',(json.dumps(list(canonical)),sid,row['sequence'])).fetchall()
