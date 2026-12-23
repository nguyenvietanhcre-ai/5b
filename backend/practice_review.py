"""Owned review scores, exact school retakes and lightweight history projections."""
from .schema_capabilities import schema_probe
import json,secrets,os
from datetime import timedelta
from . import platform_api as api

PERFECT='Em đã làm đúng hết, hãy chọn đề khác để luyện tập.'

def school_root(db,key):
    row=db.execute('SELECT root_id FROM school_exam_retakes_v1 WHERE attempt_id=?',(key,)).fetchone()
    return row[0]if row else key

def school_score(value):
    ai=value.get('aiAssessment')
    if ai:
        if ai.get('state')!='done' or ai.get('weightStatus')!='verified':return None
        maximum=float(ai.get('maximum')or 0)
        return 10*float(ai['earned'])/maximum if maximum else None
    if value.get('scorePending')or value.get('ungraded',0):return None
    if 'scorePolicy'in value:
        policy=value['scorePolicy']
        if policy.get('required')or policy.get('state')=='ready':return value.get('weightedScore')
    if value.get('maxScore'):
        return 10*float(value.get('score',0))/float(value['maxScore'])
    return 10*value.get('correct',0)/len(value['questions'])if value.get('questions')else None

def school_summary(db,row):
    from .school_exams import visible
    return school_score(visible(row,db,_score_only=True))if os.environ.get('MAM_TOAN_SCHOOL_READ_V1')=='1'else school_score(visible(row,db))

def main_perfect(db,sid,eid):
    from .study_retake import root_id
    root=root_id(db,eid)
    rows=db.execute("SELECT a.* FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id WHERE a.student_id=?AND a.status='submitted'AND COALESCE(r.root_exam_id,a.exam_id)=?",(sid,root)).fetchall()
    has_ai=schema_probe(db,'practice_ai_jobs').fetchone()
    ai_attempts={r[0]for r in db.execute("SELECT DISTINCT attempt_id FROM practice_ai_jobs WHERE provider='main'AND attempt_id IN(SELECT CAST(value AS TEXT)FROM json_each(?))",(api.packed([r['id']for r in rows]),))}if has_ai else set()
    for r in rows:
        if r['total_points']and r['earned_points']>=r['total_points']:
            if str(r['id'])not in ai_attempts:return True
        if str(r['id'])in ai_attempts:
            value=api.exam_view(db,api.owned_attempt(db,{'student_id':sid},r['exam_id']))
            if value.get('score')is not None and value['score']>=10:return True
    return False

def school_retake(db,session,key,body):
    from .school_exams import owned,visible
    if not isinstance(body,dict)or set(body)!={'requestKey'}:raise api.APIError('Yêu cầu làm lại không hợp lệ.')
    request=api.text_field(body,'requestKey',80,8);sid=session['student_id'];row=owned(db,sid,key)
    prior=db.execute('SELECT *FROM school_retake_requests_v1 WHERE student_id=?AND request_key=?',(sid,request)).fetchone()
    if prior:
        if prior['from_id']!=key:raise api.APIError('Mã yêu cầu đã dùng cho đề khác.',409)
        return {'exam':visible(owned(db,sid,prior['attempt_id']),db)}
    if not row['submitted_at']:raise api.APIError('Nộp bài trước khi làm lại.',409)
    root=school_root(db,key)
    attempts=db.execute("SELECT a.* FROM school_exam_attempts a LEFT JOIN school_exam_retakes_v1 r ON r.attempt_id=a.id WHERE a.student_id=?AND COALESCE(r.root_id,a.id)=?",(sid,root)).fetchall()
    for attempt in attempts:
        if attempt['submitted_at']and (school_summary(db,attempt)or 0)>=10:raise api.APIError(PERFECT,409)
    # Reuse an already-open retry of this paper; unrelated drafts stay untouched.
    active=next((r for r in attempts if not r['submitted_at']),None)
    if active:
        db.execute('INSERT INTO school_retake_requests_v1 VALUES(?,?,?,?)',(sid,request,key,active['id']))
        return {'exam':visible(active,db)}
    snapshot=json.loads(row['snapshot'])
    from .question_feedback import exclusions
    versions,cores=exclusions(db)
    school_keys=api.packed([str(q['id'])+':'+str(q.get('revision',1))for q in snapshot['questions']])
    blocked={r[0]for r in db.execute("SELECT source_key FROM question_withdrawals_v1 WHERE source_kind='school'AND source_key IN(SELECT value FROM json_each(?))",(school_keys,))}
    selected=api.packed([q['sourceVersionId']for q in snapshot['questions']if q.get('sourceVersionId')])
    facts={r['id']:r for r in db.execute('SELECT id,question_id,status FROM question_versions WHERE id IN(SELECT value FROM json_each(?))',(selected,))}
    for q in snapshot['questions']:
        if str(q['id'])+':'+str(q.get('revision',1))in blocked:raise api.APIError('Câu trong đề đang được kiểm tra; kết quả cũ vẫn được giữ.',409)
        vid=q.get('sourceVersionId')
        if vid:
            version=facts.get(vid)
            if not version or version['status']!='published' or vid in versions or version['question_id']in cores:raise api.APIError('Câu trong đề đang được kiểm tra; kết quả cũ vẫn được giữ.',409)
    new=secrets.token_hex(16);due=api.stamp(api.now()+timedelta(minutes=snapshot['duration']))
    db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at)VALUES(?,?,?,?,?,?,?,?)',(new,sid,'retake:'+request,row['paper_id'],row['snapshot'],api.packed(['']*len(snapshot['questions'])),api.stamp(),due))
    db.execute('INSERT INTO school_exam_retakes_v1 VALUES(?,?,?,?,?)',(new,root,key,sid,request))
    db.execute('INSERT INTO school_retake_requests_v1 VALUES(?,?,?,?)',(sid,request,key,new))
    from .practice_sessions import register
    register(db,'school',new,sid,due,snapshot['duration']*60000)
    return {'exam':visible(owned(db,sid,new),db)}

def answered(question,answer):
    if question.get('answerFields'):
        from .school_catalogue import response_values
        values=response_values(question,answer)
        return all(str(values.get(f['id'],'')).strip()for f in question['answerFields'])
    return bool(str(answer or'').strip())
