"""Durable, rebuildable parent projections, committed with their source writes.

The outbox is populated by SQL triggers, including writes outside HTTP handlers.
Only changed attempts are projected. Stable GETs never regrade old attempts.
No authentication, entitlement, or wallet decision is cached here.
"""
import json,re,sqlite3
from types import SimpleNamespace
from datetime import datetime
from . import platform_api as api
from .content_metadata import Batch
from .learning_identity import digest

HANDLER=SimpleNamespace(server=SimpleNamespace(local_pilot=None))
PROJECTION_VERSION=2
NOTICE='Chỉ kết luận khi có đủ bài làm độc lập. Bài cũ chưa ghi mức trợ giúp được đánh dấu chưa rõ. Các nhóm CLC từ kho đề hiện có là phân loại biên tập, chờ giáo viên thẩm định.'


def available(db):
    from .schema_capabilities import schema_probe
    return bool(schema_probe(db,'student_journey_dirty','table').fetchone())


SOURCE_TABLES=frozenset(('exams','exam_items','question_versions','questions','topics','cdnc_question_versions_v1','exam_attempts','school_exam_attempts','context_questions','learning_event_attempts','exam_answers','learning_assistance','learning_evidence','learning_skills','learning_question_tags','learning_events','study_retakes','school_exam_retakes_v1','students','student_journey_dirty'))
WRITE_TABLE=re.compile(r'^\s*(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)\s+["`\[]?([\w]+)',re.I)
def observes(sql):
    match=WRITE_TABLE.match(sql)
    return bool(match and match[1].lower() in SOURCE_TABLES)

POLICY_TABLES=frozenset(('learning_skills','learning_question_tags','learning_events','exams','exam_items','question_versions','questions','topics','cdnc_question_versions_v1'))
def policy_change(sql):
    match=WRITE_TABLE.match(sql)
    return bool(match and match[1].lower()in POLICY_TABLES)


def _upsert_attempt(db,sid,provider,identity,sequence,created,history,progress=None):
    values=(sid,provider,str(identity),sequence,created,api.packed(history),api.packed(progress)if progress else None)
    db.execute('INSERT INTO student_journey_attempts VALUES(?,?,?,?,?,?,?) ON CONFLICT(student_id,provider,attempt_id) DO UPDATE SET sequence=excluded.sequence,created_at=excluded.created_at,history_json=excluded.history_json,progress_json=excluded.progress_json WHERE student_journey_attempts.sequence IS NOT excluded.sequence OR student_journey_attempts.created_at IS NOT excluded.created_at OR student_journey_attempts.history_json IS NOT excluded.history_json OR student_journey_attempts.progress_json IS NOT excluded.progress_json',values)


def _trim(db,sid,key,expected):
    # Remove a revoked tag/grade without deleting evidence of unrelated attempts.
    db.execute("DELETE FROM learning_evidence WHERE student_id=? AND attempt_key=? AND NOT EXISTS(SELECT 1 FROM json_each(?) p WHERE json_extract(p.value,'$[0]')=source_key AND json_extract(p.value,'$[1]')=skill_id)",(sid,key,api.packed(expected)))


def _absent(db,sid,provider,identity):
    db.execute('DELETE FROM student_journey_attempts WHERE student_id=? AND provider=? AND attempt_id=?',(sid,provider,str(identity)))
    db.execute('DELETE FROM learning_evidence WHERE student_id=? AND attempt_key=?',(sid,provider+':'+str(identity)))


def _main(db,sid,identity):
    from .learning_journey import evidence,tag
    from .learning_insights import _exam_entries
    a=db.execute("SELECT a.*,e.title FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.student_id=? AND a.exam_id=? AND a.status='submitted'",(sid,identity)).fetchone()
    if not a:return _absent(db,sid,'main',identity)
    items=db.execute('SELECT a.position,a.awarded_points,i.max_points,i.question_version_id FROM exam_answers a JOIN exam_items i ON i.exam_id=a.exam_id AND i.position=a.position WHERE a.attempt_id=?',(a['id'],)).fetchall()
    all_versions=[r[0]for r in db.execute('SELECT question_version_id FROM exam_items WHERE exam_id=? ORDER BY position',(a['exam_id'],))]
    lookup=Batch(db,['version:'+str(v)for v in all_versions])
    retry=bool(db.execute('SELECT 1 FROM study_retakes WHERE exam_id=?',(a['exam_id'],)).fetchone())
    assisted={r[0]for r in db.execute('SELECT source_key FROM learning_assistance WHERE student_id=? AND attempt_key=?',(sid,'main:'+str(identity)))}
    expected=[]
    for q in items:
        source='version:'+str(q['question_version_id']);t=tag(lookup,source);skills=json.loads(t['skills_json'])
        evidence(lookup,sid,source,'main:'+str(identity),q['awarded_points'],q['max_points'],not retry,'visual'if source in assisted else'unknown',t['equivalence_key'],a['submitted_at'],'/ket-qua-thi/?id='+str(identity),skills)
        expected.extend((source,k)for k in skills)
    _trim(db,sid,'main:'+str(identity),expected)
    equivalence=[tag(lookup,'version:'+str(v))['equivalence_key']for v in all_versions]
    h={'id':'main:'+str(identity),'title':a['title'],'finishedAt':a['submitted_at'],'first':not retry,'assistance':'unknown',
       'score':round(a['earned_points']/a['total_points']*10,2),'equivalenceKey':digest(equivalence)if equivalence and all(equivalence)else'',
       'href':'/ket-qua-thi/?id='+str(identity),'status':'Kết quả đã lưu'}
    entries=_exam_entries(lookup,sid,exam_id=a['exam_id'])
    _upsert_attempt(db,sid,'main',identity,a['id'],a['started_at'],h,entries[0]if entries else None)


def _school(db,sid,identity):
    from .learning_journey import evidence,tag
    from .school_exams import visible
    from .learning_insights import progress_entries
    a=db.execute('SELECT * FROM school_exam_attempts WHERE student_id=? AND id=? AND submitted_at IS NOT NULL',(sid,identity)).fetchone()
    if not a:return _absent(db,sid,'school',identity)
    p=json.loads(a['snapshot'])
    previous=db.execute('SELECT 1 FROM school_exam_attempts WHERE student_id=? AND paper_id=? AND created_at<? LIMIT 1',(sid,a['paper_id'],a['created_at'])).fetchone()
    # Older/custom submissions can retain a grading-only snapshot. They are
    # valid financial/AI records even when not a complete displayable paper.
    # Never roll back their source transaction or fabricate a mastery score.
    complete=isinstance(p,dict)and all(k in p for k in('id','kind','title','questions'))and isinstance(p['questions'],list)and all(isinstance(q,dict)and all(k in q for k in('id','label','problem','method','steps','answer'))for q in p['questions'])
    if not complete:
        h={'id':'school:'+identity,'title':p.get('title','Bài đã lưu')if isinstance(p,dict)else'Bài đã lưu',
           'finishedAt':a['submitted_at'],'first':not bool(previous),'assistance':'unknown','score':None,'equivalenceKey':'',
           'href':'/de-theo-truong/#'+identity,'status':'Chờ hoàn thiện thông tin bài làm'}
        _upsert_attempt(db,sid,'school',identity,0,a['created_at'],h)
        _trim(db,sid,'school:'+identity,[])
        return
    lookup=Batch(db,['school:'+q['id']for q in p['questions']]);view=visible(a,lookup)
    expected=[]
    for q in view['questions']:
        if type(q.get('correct'))is bool:
            source='school:'+q['id'];t=tag(lookup,source);skills=json.loads(t['skills_json'])
            evidence(lookup,sid,source,'school:'+identity,int(q['correct']),1,not previous,'unknown',t['equivalence_key'],a['submitted_at'],'/de-theo-truong/#'+identity,skills)
            expected.extend((source,k)for k in skills)
    _trim(db,sid,'school:'+identity,expected)
    h={'id':'school:'+identity,'title':p['title'],'finishedAt':a['submitted_at'],'first':not bool(previous),'assistance':'unknown',
       'score':round(view['correct']/view['graded']*10,2)if view['graded']==len(view['questions'])and view['graded']else None,
       'equivalenceKey':'','href':'/de-theo-truong/#'+identity,
       'status':'Đã chấm đáp số '+str(view['graded'])+'/'+str(len(view['questions']))+' câu; tự luận chờ giáo viên'if view['ungraded']else'Đã chấm đáp số'}
    entries=progress_entries(HANDLER,lookup,sid,reference=('school',identity))
    _upsert_attempt(db,sid,'school',identity,0,a['created_at'],h,entries[0]if entries else None)


def _event(db,sid,identity):
    from .learning_journey import project_event,tag
    from .learning_insights import progress_entries
    a=db.execute('SELECT a.*,a.rowid sequence,e.title,e.snapshot_json FROM learning_event_attempts a JOIN learning_events e ON e.id=a.event_id WHERE a.student_id=? AND a.id=? AND a.submitted_at IS NOT NULL',(sid,identity)).fetchone()
    if not a:return _absent(db,sid,'event',identity)
    spec=json.loads(a['snapshot_json']);lookup=Batch(db,[q['sourceKey']for q in spec['questions']])
    published=bool(a['earned']is not None and a['published_at']and a['published_at']<=api.stamp())
    if published:
        project_event(lookup,a)
        _trim(db,sid,'event:'+identity,[(q['sourceKey'],s)for q in spec['questions']for s in q['skills']])
    else:_trim(db,sid,'event:'+identity,[])
    h={'id':'event:'+identity,'title':a['title'],'finishedAt':a['submitted_at'],'first':bool(a['first_attempt']),
       'assistance':'visual'if a['assistance']else'none','score':round(a['earned']/a['maximum']*10,2)if published else None,
       'equivalenceKey':spec.get('equivalenceKey',''),'href':'/kiem-tra-ca-nhan/#attempt='+identity,'status':'Đã công bố'if published else'Chờ chấm/công bố'}
    entries=progress_entries(HANDLER,lookup,sid,reference=('event',identity))
    _upsert_attempt(db,sid,'event',identity,a['sequence'],a['started_at'],h,entries[0]if entries else None)


def _context(db,sid,identity):
    from .learning_journey import evidence,tag
    a=db.execute('SELECT * FROM context_questions WHERE student_id=? AND id=? AND submitted_at IS NOT NULL',(sid,identity)).fetchone()
    if not a:return _absent(db,sid,'context',identity)
    source='context:'+a['core_id'];lookup=Batch(db,[source]);t=tag(lookup,source)
    used=db.execute('SELECT 1 FROM learning_assistance WHERE student_id=? AND attempt_key=?',(sid,'context:'+identity)).fetchone()
    assist='visual'if used else'unknown';href='/luyen-tru-co-nho/?id='+identity;key=source+':'+str(a['a'])+':'+str(a['b'])
    skills=json.loads(t['skills_json'])
    evidence(lookup,sid,key,'context:'+identity,a['correct'],1,True,assist,t['equivalence_key'],a['submitted_at'],href,skills)
    _trim(db,sid,'context:'+identity,[(key,s)for s in skills])
    h={'id':'context:'+identity,'title':'Luyện trừ có nhớ','finishedAt':a['submitted_at'],'first':True,'assistance':assist,'score':10 if a['correct']else 0,'equivalenceKey':'','href':href,'status':'Một câu đã nộp'}
    _upsert_attempt(db,sid,'context',identity,a['ordinal'],a['created_at'],h)


PROJECTORS={'main':_main,'school':_school,'event':_event,'context':_context}


def _skills(db,sid,grade):
    from .learning_journey import tag,public_skill
    rows=db.execute('SELECT * FROM learning_evidence WHERE student_id=? ORDER BY finished_at DESC LIMIT 1500',(sid,)).fetchall()
    lookup=Batch(db,[r['source_key']for r in rows]);old={r['skill_id']:(r['payload_json'],r['tasks_json'])for r in db.execute('SELECT * FROM student_skill_summary WHERE student_id=?',(sid,))}
    # At most the retained evidence window is read; only changed skill rows write.
    changed=False;keep=set()
    school_ids=sorted({r['attempt_key'][7:]for r in rows if r['earned']<r['maximum']and r['attempt_key'].startswith('school:')and r['source_key'].startswith('school:')})
    school_positions={}
    if school_ids:
        for paper in db.execute('SELECT id,snapshot FROM school_exam_attempts WHERE student_id=?AND id IN(SELECT value FROM json_each(?))',(sid,api.packed(school_ids))):
            school_positions[paper['id']]={q.get('id'):i+1 for i,q in enumerate(json.loads(paper['snapshot'])['questions'])}
    for row in db.execute('SELECT * FROM learning_skills WHERE grade=? ORDER BY title',(grade,)):
        keep.add(row['id']);item=public_skill(row);proof=[dict(r)for r in rows if r['skill_id']==row['id']]
        independent=[r for r in proof if r['first_attempt']and r['assistance']=='none'];distinct=[];seen=set()
        for p in reversed(independent):
            canonical=tag(lookup,p['source_key']).get('canonical_key',p['source_key'])
            if canonical not in seen:distinct.append(p);seen.add(canonical)
        distinct.sort(key=lambda p:p['finished_at'],reverse=True);recent=distinct[:max(5,row['min_evidence'])]
        score=round(100*sum(p['earned']for p in recent)/sum(p['maximum']for p in recent),1)if recent else None
        enough=len(recent)>=row['min_evidence']
        item.update(status='Đã vững'if enough and score>=row['threshold']else'Cần ôn'if enough else'Chưa đủ dữ liệu',score=score,
                    independentCount=len(distinct),evidence=[{k:p[k]for k in('source_key','attempt_key','earned','maximum','first_attempt','assistance','finished_at','href')}for p in proof[:30]])
        tasks=[];wrong=[p for p in proof if p['earned']<p['maximum']]
        if wrong:
            latest=wrong[0];token=row['id']+':'+digest([latest['attempt_key'],latest['source_key']])[:12];followup=None
            if latest['attempt_key'].startswith('school:')and latest['source_key'].startswith('school:'):
                position=school_positions.get(latest['attempt_key'][7:],{}).get(latest['source_key'][7:])
                if position:followup={'provider':'school','attemptId':latest['attempt_key'][7:],'position':position}
            for step,label,href in [('learn','Ôn bài nền',row['lesson_href']),('practice','Xem và chữa bài đã sai',latest['href']),('check','Kiểm lại bằng câu mới tương đương','/thi-thu/')]:
                tasks.append({'id':token+':'+step,'skillId':row['id'],'attemptKey':latest['attempt_key'],'title':label+' · '+row['title'],
                    'followupReference':followup if step=='check'else None,'reason':'Con còn mất điểm ở kỹ năng này trong bài đã nộp ngày '+datetime.fromisoformat(latest['finished_at'].replace('Z','+00:00')).astimezone(api.VN).strftime('%d/%m/%Y')+'.',
                    'href':href,'state':'todo','needsContent':step=='learn'and not href})
        values=(api.packed(item),api.packed(tasks))
        if old.get(row['id'])!=values:
            db.execute('INSERT INTO student_skill_summary VALUES(?,?,?,?) ON CONFLICT(student_id,skill_id) DO UPDATE SET payload_json=excluded.payload_json,tasks_json=excluded.tasks_json',(sid,row['id'],*values));changed=True
    for key in old.keys()-keep:
        db.execute('DELETE FROM student_skill_summary WHERE student_id=? AND skill_id=?',(sid,key));changed=True
    return changed


def _history(db,sid):
    from .learning_insights import compare_progress
    history=[];entries=[]
    external=db.execute('SELECT payload_json FROM student_journey_external WHERE student_id=?',(sid,)).fetchone()
    if external:
        parts=sorted(json.loads(external[0]).values(),key=lambda p:p['sequence'],reverse=True)
        history.extend(p['history']for p in parts[:100]);entries.extend(p['progress']for p in parts[:200]if p['progress'])
    for provider in ('context','school','event','main'):
        order='created_at DESC'if provider=='school'else'sequence DESC'
        rows=db.execute('SELECT history_json,progress_json FROM student_journey_attempts WHERE student_id=? AND provider=? ORDER BY '+order+' LIMIT 200',(sid,provider)).fetchall()
        history.extend(json.loads(r['history_json'])for r in rows[:200 if provider=='context'else 100])
        entries.extend(json.loads(r['progress_json'])for r in rows if r['progress_json'])
    history.sort(key=lambda p:p['finishedAt'],reverse=True)
    for h in history:
        h['comparison']='Chưa đủ cơ sở so sánh'
        prior=next((p for p in history if p['finishedAt']<h['finishedAt']and p['equivalenceKey']and p['equivalenceKey']==h['equivalenceKey']and p['assistance']==h['assistance']!='unknown'and p['first']==h['first']and p['score']is not None and h['score']is not None),None)
        if prior:h['comparison']='Cùng ma trận và mức hỗ trợ';h['delta']=round(h['score']-prior['score'],2)
    return {'history':history[:100],'progressGroups':compare_progress(entries),'_projectionVersion':PROJECTION_VERSION}


def _due(db,sid,previous):
    from .learning_journey import finalize
    for a in db.execute('SELECT * FROM learning_event_attempts WHERE student_id=? AND submitted_at IS NULL AND due_at<=?',(sid,api.stamp())).fetchall():finalize(db,a,True)
    if previous:
        for a in db.execute('SELECT id FROM learning_event_attempts WHERE student_id=? AND published_at>=? AND published_at<=?',(sid,previous,api.stamp())):
            db.execute("INSERT OR IGNORE INTO student_journey_dirty VALUES(?,'event',?)",(sid,a['id']))


def refresh(db,sid,grade=None,*,finalize_due=True):
    from .journey_source_work import active
    if active(db):
        # GETs never drain references. The durable worker owns bounded units.
        from .journey_source_work import ensure
        ensure(db,sid)
        return
    # Explicit reads/background batches own their bounded work. Do not drain
    # unrelated students again when this connection exits after a refresh.
    if hasattr(db,'defer_learning_flush'):db.defer_learning_flush=True
    old=db.execute('SELECT * FROM student_journey_state WHERE student_id=?',(sid,)).fetchone()
    if grade is None:
        student=db.execute('SELECT s.grade_level,a.birth_year FROM students s LEFT JOIN accounts a ON a.id=s.account_id WHERE s.id=?',(sid,)).fetchone()
        if not student:return
        grade=api.grade_for_student(db,sid,student['birth_year'])if student['birth_year']is not None else student['grade_level']
    if finalize_due:_due(db,sid,old['next_due_at']if old else None)
    pending=[dict(r)for r in db.execute('SELECT * FROM student_journey_dirty WHERE student_id=?',(sid,))]
    rebuild=not old or json.loads(old['payload_json']).get('_projectionVersion')!=PROJECTION_VERSION or any(r['provider']=='rebuild'for r in pending)
    if rebuild:
        db.execute('DELETE FROM student_journey_attempts WHERE student_id=?',(sid,))
        refs=[]
        for provider,query in (
            ('main',"SELECT exam_id FROM exam_attempts WHERE student_id=? AND status='submitted' ORDER BY id DESC LIMIT 300"),
            ('school','SELECT id FROM school_exam_attempts WHERE student_id=? AND submitted_at IS NOT NULL ORDER BY created_at DESC LIMIT 200'),
            ('event','SELECT id FROM learning_event_attempts WHERE student_id=? AND submitted_at IS NOT NULL ORDER BY rowid DESC'),
            ('context','SELECT id FROM context_questions WHERE student_id=? AND submitted_at IS NOT NULL ORDER BY submitted_at DESC LIMIT 200')):
            refs.extend((provider,str(r[0]))for r in db.execute(query,(sid,)))
    else:refs=[]
    # A policy rebuild can coincide with an attempt withdrawal in one commit.
    # Process those absent attempts too so their old evidence is retracted.
    refs.extend((r['provider'],r['attempt_id'])for r in pending if r['provider']in PROJECTORS)
    for provider,identity in dict.fromkeys(refs):PROJECTORS[provider](db,sid,identity)
    changed=_skills(db,sid,grade)
    payload=api.packed({**_history(db,sid),'_projectionGrade':grade})
    edge=db.execute("SELECT MIN(edge) FROM (SELECT due_at edge FROM learning_event_attempts WHERE student_id=? AND submitted_at IS NULL UNION ALL SELECT published_at FROM learning_event_attempts WHERE student_id=? AND earned IS NOT NULL AND published_at>?)",(sid,sid,api.stamp())).fetchone()[0]
    if not old or changed or old['payload_json']!=payload or old['next_due_at']!=edge:
        db.execute('INSERT INTO student_journey_state VALUES(?,?,?,?) ON CONFLICT(student_id) DO UPDATE SET revision=excluded.revision,next_due_at=excluded.next_due_at,payload_json=excluded.payload_json',(sid,old['revision']+1 if old else 1,edge,payload))
    db.execute('DELETE FROM student_journey_dirty WHERE student_id=?',(sid,))


def flush(db,limit=1,*,finalize_due=True):
    from .journey_source_work import active
    if active(db):
        from .journey_projection import tick
        return tick(db,limit=10,finalize_due=finalize_due)
    if not available(db):return
    for row in db.execute('SELECT DISTINCT student_id FROM student_journey_dirty ORDER BY student_id LIMIT ?',(limit,)).fetchall():refresh(db,row[0],finalize_due=finalize_due)

def start_worker(path,*,frozen=lambda:False):
    from .background_workers import selected, start_journey
    if selected(path):return start_journey(path, frozen)
    import threading,logging
    stop=threading.Event()
    def loop():
        delay=5
        while not stop.wait(delay):
            delay=5
            if frozen():continue
            try:
                with api.connect(path,True)as db:
                    db.defer_learning_flush=True
                    result=flush(db,limit=1)
                    if isinstance(result,dict)and not result.get('idle')and not result.get('failed'):delay=.1
            except Exception:logging.exception('Journey projection preparation failed')
    worker=threading.Thread(target=loop,name='journey-projection',daemon=True);worker.start();return worker,stop


def read(handler,db,sid,grade):
    # The historical isolated pilot store has its own writer boundary. Keep its
    # compatibility reader until that store is explicitly migrated.
    provider=getattr(handler.server,'local_pilot',None)
    if provider:
        if getattr(provider.path,'external_journey',False):
            from .native_journey_projection import synchronize
            synchronize(provider,db,sid)
        else:
            from .learning_journey import legacy_parent_summary
            return legacy_parent_summary(handler,db,sid,grade)
    if not provider:
        from .journey_source_work import active,pending_error
        if active(db):
            from .journey_projection import read as published
            result=published(db,sid,grade)
            if result is None:raise pending_error()
            return result
    state=db.execute('SELECT s.*,EXISTS(SELECT 1 FROM student_journey_dirty d WHERE d.student_id=s.student_id) dirty FROM student_journey_state s WHERE s.student_id=?',(sid,)).fetchone()
    cached=json.loads(state['payload_json'])if state else{}
    if not state or state['dirty'] or cached.get('_projectionVersion')!=PROJECTION_VERSION or cached.get('_projectionGrade')!=grade or state['next_due_at']and state['next_due_at']<=api.stamp():
        refresh(db,sid,grade);state=db.execute('SELECT * FROM student_journey_state WHERE student_id=?',(sid,)).fetchone()
    return _render(db,sid,grade,state)


def cached_read(db,sid,grade):
    """No projection work or source-history reads on a stable map GET."""
    from .journey_source_work import active
    if active(db):
        from .journey_projection import read as published
        return published(db,sid,grade)
    state=db.execute("SELECT s.revision,s.payload_json FROM student_journey_state s WHERE s.student_id=? AND json_extract(s.payload_json,'$._projectionVersion')=? AND json_extract(s.payload_json,'$._projectionGrade')=? AND (s.next_due_at IS NULL OR s.next_due_at>?) AND NOT EXISTS(SELECT 1 FROM student_journey_dirty d WHERE d.student_id=s.student_id)",(sid,PROJECTION_VERSION,grade,api.stamp())).fetchone()
    return _render(db,sid,grade,state)if state else None


def _render(db,sid,grade,state):
    rows=db.execute('SELECT ss.payload_json,ss.tasks_json FROM student_skill_summary ss JOIN learning_skills s ON s.id=ss.skill_id WHERE ss.student_id=? AND s.grade=? ORDER BY s.title',(sid,grade)).fetchall()
    skills=[json.loads(r['payload_json'])for r in rows];tasks=[t for r in rows for t in json.loads(r['tasks_json'])]
    states={r['task_key']:r['state']for r in db.execute('SELECT task_key,state FROM learning_task_states WHERE student_id=?',(sid,))}
    for t in tasks:t['state']=states.get(t['id'],'todo')
    from .learning_insights import skill_chart,focused_plan
    cached=json.loads(state['payload_json']);cached.pop('_projectionVersion',None);cached.pop('_projectionGrade',None)
    return {**cached,'skills':skills,'tasks':tasks,'skillChart':skill_chart(skills),
            'focusedPlan':focused_plan(skills,tasks),'notice':NOTICE,'grade':grade,'revision':state['revision']}


def update_task(handler,db,sid,grade,body):
    provider=getattr(handler.server,'local_pilot',None)
    if not provider:
        from .journey_source_work import active
        if active(db):
            from .journey_projection import update_task as published_update
            return published_update(db,sid,grade,body)
    if provider and getattr(provider.path,'external_journey',False):
        from .native_journey_projection import synchronize
        synchronize(provider,db,sid)
    task=body.get('taskId');wanted=body.get('state')
    if not isinstance(task,str)or len(task)>250 or wanted not in('todo','done'):raise api.APIError('Nhiệm vụ không thuộc kế hoạch hiện tại.')
    state=db.execute('SELECT * FROM student_journey_state WHERE student_id=?',(sid,)).fetchone()
    cached=json.loads(state['payload_json'])if state else{}
    if not state or db.execute('SELECT 1 FROM student_journey_dirty WHERE student_id=? LIMIT 1',(sid,)).fetchone()or cached.get('_projectionVersion')!=PROJECTION_VERSION or cached.get('_projectionGrade')!=grade or state['next_due_at']and state['next_due_at']<=api.stamp():
        refresh(db,sid,grade);state=db.execute('SELECT * FROM student_journey_state WHERE student_id=?',(sid,)).fetchone()
    skill=db.execute('SELECT ss.tasks_json FROM student_skill_summary ss JOIN learning_skills s ON s.id=ss.skill_id WHERE ss.student_id=? AND ss.skill_id=? AND s.grade=?',(sid,task.split(':',1)[0],grade)).fetchone()
    if not skill or task not in{t['id']for t in json.loads(skill[0])}:raise api.APIError('Nhiệm vụ không thuộc kế hoạch hiện tại.')
    prior=db.execute('SELECT state FROM learning_task_states WHERE student_id=? AND task_key=?',(sid,task)).fetchone()
    previous=prior[0]if prior else'todo'
    if 'revision'in body and body['revision']!=state['revision']and previous!=wanted:raise api.APIError('Kế hoạch vừa thay đổi. Hãy tải lại trước khi lưu.',409)
    revision=state['revision']
    if previous!=wanted:
        db.execute('INSERT INTO learning_task_states(student_id,task_key,state,updated_at) VALUES(?,?,?,?) ON CONFLICT(student_id,task_key) DO UPDATE SET state=excluded.state,updated_at=excluded.updated_at',(sid,task,wanted,api.stamp()))
        revision=db.execute('SELECT revision FROM student_journey_state WHERE student_id=?',(sid,)).fetchone()[0]
    if body.get('patch')is True:return {'task':{'id':task,'state':wanted},'revision':revision}
    return read(handler,db,sid,grade)
