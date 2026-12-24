"""F05 candidate: checkpointed evidence, skill and comparison aggregation."""
import json
from collections import deque
from datetime import datetime
from . import platform_api as api,student_skill_summary as legacy
from .content_metadata import Batch
from .learning_journey import tag,public_skill
from .learning_identity import digest
from .learning_insights import skill_chart,focused_plan

DDL='''CREATE TABLE journey_aggregate_work_v3(student_id INTEGER,generation INTEGER,phase TEXT,checkpoint_json TEXT NOT NULL,PRIMARY KEY(student_id,generation));
CREATE TABLE journey_window_v3(student_id INTEGER,generation INTEGER,ordinal INTEGER,skill_id TEXT,canonical TEXT,payload_json TEXT,PRIMARY KEY(student_id,generation,ordinal));
CREATE INDEX journey_window_v3_skill ON journey_window_v3(student_id,generation,skill_id,ordinal);
CREATE INDEX journey_window_v3_wrong ON journey_window_v3(student_id,generation,skill_id,ordinal)WHERE json_extract(payload_json,'$.earned')<json_extract(payload_json,'$.maximum');
CREATE TABLE journey_canonical_v3(student_id INTEGER,generation INTEGER,skill_id TEXT,canonical TEXT,ordinal INTEGER,finished_at TEXT,payload_json TEXT,PRIMARY KEY(student_id,generation,skill_id,canonical));
CREATE INDEX journey_canonical_v3_recent ON journey_canonical_v3(student_id,generation,skill_id,finished_at DESC,ordinal DESC);
CREATE TABLE journey_parts_v3(student_id INTEGER,generation INTEGER,kind TEXT,part_key TEXT,ordinal INTEGER,sort_text TEXT,payload_json TEXT,PRIMARY KEY(student_id,generation,kind,part_key));
CREATE INDEX journey_parts_v3_order ON journey_parts_v3(student_id,generation,kind,sort_text DESC,ordinal);
CREATE TABLE journey_history_v3(student_id INTEGER,generation INTEGER,ordinal INTEGER,finished_at TEXT,equivalence TEXT,assistance TEXT,is_first INTEGER,score REAL,payload_json TEXT,PRIMARY KEY(student_id,generation,ordinal));
CREATE INDEX journey_history_v3_recent ON journey_history_v3(student_id,generation,finished_at DESC,ordinal);
CREATE INDEX journey_history_v3_compare ON journey_history_v3(student_id,generation,equivalence,assistance,is_first,finished_at DESC,ordinal)WHERE score IS NOT NULL;
CREATE TABLE journey_entries_v3(student_id INTEGER,generation INTEGER,ordinal INTEGER,group_key TEXT,finished_at TEXT,sequence INTEGER,entry_id TEXT,payload_json TEXT,PRIMARY KEY(student_id,generation,ordinal));
CREATE INDEX journey_v3_entry_group ON journey_entries_v3(student_id,generation,group_key,finished_at,sequence,entry_id,ordinal);
CREATE TABLE journey_groups_v3(student_id INTEGER,generation INTEGER,group_key TEXT,ordinal INTEGER,PRIMARY KEY(student_id,generation,group_key));
CREATE INDEX journey_groups_v3_order ON journey_groups_v3(student_id,generation,ordinal);
'''

def part(db,sid,gen,kind,key,ordinal,sort,value):
 db.execute('INSERT INTO journey_parts_v3 VALUES(?,?,?,?,?,?,?)',(sid,gen,kind,key,ordinal,sort,api.packed(value)))

def evidence_page(db,sid,cursor,take):
 if cursor is None:return db.execute('SELECT rowid source_order,*FROM journey_evidence_v3 WHERE student_id=?ORDER BY finished_at DESC,rowid ASC LIMIT ?',(sid,take)).fetchall()
 rows=db.execute('SELECT rowid source_order,*FROM journey_evidence_v3 WHERE student_id=?AND finished_at=?AND rowid>?ORDER BY rowid LIMIT ?',(sid,cursor[0],cursor[1],take)).fetchall()
 if len(rows)<take:rows+=db.execute('SELECT rowid source_order,*FROM journey_evidence_v3 WHERE student_id=?AND finished_at<?ORDER BY finished_at DESC,rowid ASC LIMIT ?',(sid,cursor[0],take-len(rows))).fetchall()
 return rows

def skill_value(db,sid,row,proof,count,recent,wrong):
 item=public_skill(row);score=round(100*sum(p['earned']for p in recent)/sum(p['maximum']for p in recent),1)if recent else None;enough=count>=row['min_evidence']
 item.update(status='Đã vững'if enough and score>=row['threshold']else'Cần ôn'if enough else'Chưa đủ dữ liệu',score=score,independentCount=count,evidence=[{k:p[k]for k in('source_key','attempt_key','earned','maximum','first_attempt','assistance','finished_at','href')}for p in proof])
 tasks=[]
 if wrong:
  token=row['id']+':'+digest([wrong['attempt_key'],wrong['source_key']])[:12];followup=None
  if wrong['attempt_key'].startswith('school:')and wrong['source_key'].startswith('school:'):
   position=db.execute("SELECT CAST(j.key AS INTEGER)+1 FROM school_exam_attempts a CROSS JOIN json_each(a.snapshot,'$.questions')j WHERE a.student_id=?AND a.id=?AND json_extract(j.value,'$.id')=?LIMIT 1",(sid,wrong['attempt_key'][7:],wrong['source_key'][7:])).fetchone()
   if position:followup={'provider':'school','attemptId':wrong['attempt_key'][7:],'position':position[0]}
  for step,label,href in [('learn','Ôn bài nền',row['lesson_href']),('practice','Xem và chữa bài đã sai',wrong['href']),('check','Kiểm lại bằng câu mới tương đương','/thi-thu/')]:
   tasks.append({'id':token+':'+step,'skillId':row['id'],'attemptKey':wrong['attempt_key'],'title':label+' · '+row['title'],'followupReference':followup if step=='check'else None,'reason':'Con còn mất điểm ở kỹ năng này trong bài đã nộp ngày '+datetime.fromisoformat(wrong['finished_at'].replace('Z','+00:00')).astimezone(api.VN).strftime('%d/%m/%Y')+'.','href':href,'state':'todo','needsContent':step=='learn'and not href})
 return {'skill':item,'tasks':tasks}

def group_value(data):
 baseline=data.get('baseline');latest=data.get('latest');ref=data['lastFirst'];note='Cần thêm một bài cùng dạng và chuyên đề.';reliable=False;delta=None
 if data['scored']>1:
  delta=round(latest['score']-baseline['score'],2);same_matrix=bool(baseline['equivalenceKey']and baseline['equivalenceKey']==latest['equivalenceKey']or baseline['matrix']and baseline['matrix']==latest['matrix']);same_help=baseline['assistance']==latest['assistance']and latest['assistance']!='unknown';reused=bool(set(baseline['questionKeys'])&set(latest['questionKeys']));reliable=same_matrix and same_help and not reused
  if not same_matrix:note='Cùng dạng/chuyên đề; khác hoặc chưa xác nhận độ khó, thang điểm. Chênh lệch chỉ để tham khảo.'
  elif not same_help:note='Chưa ghi đủ hoặc khác mức trợ giúp; chênh lệch chỉ để tham khảo.'
  elif reused:note='Có câu đã gặp; kết quả có thể chịu ảnh hưởng của việc nhớ bài.'
  else:note='Cùng ma trận và mức trợ giúp, dùng câu khác nhau.'
 return {'id':ref['groupKey'],'kindTitle':ref['kindTitle'],'topicTitle':ref['topicTitle']or'Chưa gắn chuyên đề','grade':ref['grade'],'baseline':baseline,'latest':latest,'delta':delta,'reliable':reliable,'note':note,'assessment':('Tiến bộ'if delta>0 else'Giữ phong độ'if delta==0 else'Cần ôn thêm')if reliable else'Chưa kết luận tiến bộ','points':data['points'],'firstAttemptCount':data['firsts'],'retakeCount':data['retakes'],'lastAt':ref['finishedAt']}

def tick(db,stage,sid,grade,gen,*,limit=200):
 saved=db.execute('SELECT phase,checkpoint_json FROM journey_aggregate_work_v3 WHERE student_id=?AND generation=?',(sid,gen)).fetchone()
 if not saved:
  db.execute("INSERT INTO journey_aggregate_work_v3 VALUES(?,?,'evidence','{}')",(sid,gen));phase='evidence';data={}
 else:phase=saved['phase'];data=json.loads(saved['checkpoint_json'])
 units=0
 if phase=='evidence':
  cursor=data.get('cursor');count=data.get('count',0);take=min(limit,1500-count)
  rows=evidence_page(db,sid,cursor,take);lookup=Batch(stage,[r['source_key']for r in rows]);records=[];canonical=[]
  for row in rows:
   record=dict(row);record.pop('source_order');key=tag(lookup,row['source_key']).get('canonical_key',row['source_key']);ordinal=count+len(records);records.append([sid,gen,ordinal,row['skill_id'],key,api.packed(record)])
   if row['first_attempt']and row['assistance']=='none':canonical.append([sid,gen,row['skill_id'],key,ordinal,row['finished_at'],api.packed(record)])
  if records:db.execute("INSERT INTO journey_window_v3 SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]'),json_extract(value,'$[2]'),json_extract(value,'$[3]'),json_extract(value,'$[4]'),json_extract(value,'$[5]')FROM json_each(?)",(api.packed(records),))
  if canonical:db.execute("INSERT INTO journey_canonical_v3 SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]'),json_extract(value,'$[2]'),json_extract(value,'$[3]'),json_extract(value,'$[4]'),json_extract(value,'$[5]'),json_extract(value,'$[6]')FROM json_each(?)WHERE 1 ON CONFLICT(student_id,generation,skill_id,canonical)DO UPDATE SET ordinal=excluded.ordinal,finished_at=excluded.finished_at,payload_json=excluded.payload_json WHERE excluded.ordinal>journey_canonical_v3.ordinal",(api.packed(canonical),))
  units=len(rows);count+=len(rows);data={'count':count,'cursor':[rows[-1]['finished_at'],rows[-1]['source_order']]if rows else cursor}
  if len(rows)<take or count>=1500:phase='skills';data={'ordinal':0}
 elif phase=='skills':
  row=data.get('row')
  if not row:
   cursor=data.get('skill_cursor');tail=''if cursor is None else'AND(title>?OR(title=?AND rowid>?))';args=(grade,)if cursor is None else(grade,cursor[0],cursor[0],cursor[1]);row=db.execute('SELECT rowid source_order,*FROM learning_skills WHERE grade=?'+tail+' ORDER BY title,rowid LIMIT 1',args).fetchone()
   if row:data.update(row=dict(row),count=0,recent=[],canonical_cursor=None)
   else:phase='inputs';data={'provider':0,'count':0,'history_ordinal':0,'entry_ordinal':0}
  if row:
   row=dict(row);cursor=data.get('canonical_cursor');tail=''if cursor is None else'AND(finished_at,ordinal)<(?,?)';args=(sid,gen,row['id'],limit)if cursor is None else(sid,gen,row['id'],*cursor,limit)
   records=db.execute('SELECT ordinal,finished_at,payload_json FROM journey_canonical_v3 WHERE student_id=?AND generation=?AND skill_id=?'+tail+' ORDER BY finished_at DESC,ordinal DESC LIMIT ?',args).fetchall();units=len(records);data['count']+=len(records)
   for record in records:
    if len(data['recent'])<max(5,row['min_evidence']):data['recent'].append(json.loads(record['payload_json']))
   if records:data['canonical_cursor']=[records[-1]['finished_at'],records[-1]['ordinal']]
   if len(records)<limit:
    proof=[json.loads(r[0])for r in db.execute('SELECT payload_json FROM journey_window_v3 WHERE student_id=?AND generation=?AND skill_id=?ORDER BY ordinal LIMIT 30',(sid,gen,row['id']))]
    wrong=db.execute("SELECT payload_json FROM journey_window_v3 WHERE student_id=?AND generation=?AND skill_id=?AND json_extract(payload_json,'$.earned')<json_extract(payload_json,'$.maximum')ORDER BY ordinal LIMIT 1",(sid,gen,row['id'])).fetchone()
    part(db,sid,gen,'skill',row['id'],data['ordinal'],'',skill_value(db,sid,row,proof,data['count'],data['recent'],json.loads(wrong[0])if wrong else None));data={'skill_cursor':[row['title'],row['source_order']],'ordinal':data['ordinal']+1}
 elif phase=='inputs':
  providers=('context','school','event','main');i=data['provider'];count=data['count'];cursor=data.get('cursor')
  if i==0 and count==0 and cursor is None:
   if db.execute('SELECT 1 FROM student_journey_external WHERE student_id=?',(sid,)).fetchone():raise ValueError('POC external projection path is not implemented')
  if i>=4:phase='history';data={'count':0}
  else:
   provider=providers[i];field='created_at'if provider=='school'else'sequence';tail=''if cursor is None else'AND('+field+'<?OR('+field+'=?AND rowid>?))';take=min(10,200-count);args=(sid,provider,take)if cursor is None else(sid,provider,cursor[0],cursor[0],cursor[1],take)
   rows=db.execute('SELECT rowid source_order,*FROM journey_attempts_v3 WHERE student_id=?AND provider=?'+tail+' ORDER BY '+field+' DESC,rowid LIMIT ?',args).fetchall();units=len(rows)
   for row in rows:
    if count<(200 if provider=='context'else 100):
     h=json.loads(row['history_json']);db.execute('INSERT INTO journey_history_v3 VALUES(?,?,?,?,?,?,?,?,?)',(sid,gen,data['history_ordinal'],h['finishedAt'],h['equivalenceKey'],h['assistance'],int(h['first']),h['score'],api.packed(h)));data['history_ordinal']+=1
    if row['progress_json']:
     entry=json.loads(row['progress_json']);ordinal=data['entry_ordinal'];db.execute('INSERT INTO journey_entries_v3 VALUES(?,?,?,?,?,?,?,?)',(sid,gen,ordinal,entry['groupKey'],entry['finishedAt'],entry.get('sequence',0),entry['id'],api.packed(entry)))
     db.execute('INSERT INTO journey_groups_v3 SELECT ?,?,?,?WHERE NOT EXISTS(SELECT 1 FROM journey_groups_v3 WHERE student_id=?AND generation=?AND group_key=?)',(sid,gen,entry['groupKey'],ordinal,sid,gen,entry['groupKey']));data['entry_ordinal']+=1
    count+=1
   cursor=[rows[-1][field],rows[-1]['source_order']]if rows else cursor
   if len(rows)<take or count>=200:i+=1;count=0;cursor=None
   data.update(provider=i,count=count,cursor=cursor)
 elif phase=='history':
  cursor=data.get('cursor');tail=''if cursor is None else'AND(finished_at<?OR(finished_at=?AND ordinal>?))';args=(sid,gen,10)if cursor is None else(sid,gen,cursor[0],cursor[0],cursor[1],10)
  rows=db.execute('SELECT *FROM journey_history_v3 WHERE student_id=?AND generation=?'+tail+' ORDER BY finished_at DESC,ordinal LIMIT ?',args).fetchall();units=len(rows)
  for row in rows:
   h=json.loads(row['payload_json']);h['comparison']='Chưa đủ cơ sở so sánh';prior=None
   if h['score']is not None and h['equivalenceKey']and h['assistance']!='unknown':prior=db.execute('SELECT payload_json FROM journey_history_v3 WHERE student_id=?AND generation=?AND equivalence=?AND assistance=?AND is_first=?AND score IS NOT NULL AND finished_at<?ORDER BY finished_at DESC,ordinal LIMIT 1',(sid,gen,h['equivalenceKey'],h['assistance'],int(h['first']),h['finishedAt'])).fetchone()
   if prior:h['comparison']='Cùng ma trận và mức hỗ trợ';h['delta']=round(h['score']-json.loads(prior[0])['score'],2)
   part(db,sid,gen,'history',str(data['count']),data['count'],'',h);data['count']+=1
  if rows:data['cursor']=[rows[-1]['finished_at'],rows[-1]['ordinal']]
  if len(rows)<10 or data['count']>=100:phase='groups';data={}
 elif phase=='groups':
  group=data.get('group')
  if not group:
   cursor=data.get('group_cursor',-1);group=db.execute('SELECT group_key,ordinal FROM journey_groups_v3 WHERE student_id=?AND generation=?AND ordinal>?ORDER BY ordinal LIMIT 1',(sid,gen,cursor)).fetchone()
   if group:data.update(group=dict(group),firsts=0,retakes=0,scored=0,points=[],cursor=None)
   else:phase='ready';data={}
  if group:
   group=dict(group);cursor=data.get('cursor');tail=''if cursor is None else'AND(finished_at,sequence,entry_id,ordinal)>(?,?,?,?)';args=(sid,gen,group['group_key'],limit)if cursor is None else(sid,gen,group['group_key'],*cursor,limit)
   rows=db.execute('SELECT *FROM journey_entries_v3 WHERE student_id=?AND generation=?AND group_key=?'+tail+' ORDER BY finished_at,sequence,entry_id,ordinal LIMIT ?',args).fetchall();units=len(rows)
   for row in rows:
    entry=json.loads(row['payload_json'])
    if not entry['first']:data['retakes']+=1;continue
    data['firsts']+=1;data['lastFirst']=entry;data['points']=(data['points']+[entry])[-8:]
    if entry['score']is not None:
     data['scored']+=1
     if 'baseline'not in data:data['baseline']=entry
     data['latest']=entry
   if rows:data['cursor']=[rows[-1]['finished_at'],rows[-1]['sequence'],rows[-1]['entry_id'],rows[-1]['ordinal']]
   if len(rows)<limit:
    if data['firsts']:
     value=group_value(data);part(db,sid,gen,'group',group['group_key'],group['ordinal'],value['lastAt'],value)
    data={'group_cursor':group['ordinal']}
 elif phase!='ready':raise ValueError('Unknown aggregation phase')
 db.execute('UPDATE journey_aggregate_work_v3 SET phase=?,checkpoint_json=?WHERE student_id=?AND generation=?',(phase,api.packed(data),sid,gen))
 return {'complete':phase=='ready','phase':phase,'units':units}

def render(db,sid,grade,gen,revision):
 skills=[];tasks=[]
 for row in db.execute("SELECT payload_json FROM journey_parts_v3 WHERE student_id=?AND generation=?AND kind='skill'ORDER BY ordinal",(sid,gen)):
  value=json.loads(row[0]);skills.append(value['skill']);tasks.extend(value['tasks'])
 states={r['task_key']:r['state']for r in db.execute('SELECT task_key,state FROM learning_task_states WHERE student_id=?',(sid,))}
 for task in tasks:task['state']=states.get(task['id'],'todo')
 history=[json.loads(row[0])for row in db.execute("SELECT payload_json FROM journey_parts_v3 WHERE student_id=?AND generation=?AND kind='history'ORDER BY ordinal",(sid,gen))]
 groups=[json.loads(row[0])for row in db.execute("SELECT payload_json FROM journey_parts_v3 WHERE student_id=?AND generation=?AND kind='group'ORDER BY sort_text DESC,ordinal",(sid,gen))]
 return {'history':history,'progressGroups':groups,'skills':skills,'tasks':tasks,'skillChart':skill_chart(skills),'focusedPlan':focused_plan(skills,tasks),'notice':legacy.NOTICE,'grade':grade,'revision':revision}
