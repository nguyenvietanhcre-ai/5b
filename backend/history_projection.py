"""Owned, score-prioritized history; immutable-result cache avoids regrading."""
import base64,hashlib,json,re
from . import platform_api as api
from .practice_review import school_summary,answered

def _score(db,sid,row,cached,jobs):
    provider=row['provider'];key=row['id']
    # Shared class papers have one exam id but distinct owned attempt ids.
    cache_key='attempt:'+str(row['attemptId'])if provider=='main'else key
    signature=hashlib.sha256(api.packed([row['revision'],[list(j)for j in jobs]]).encode()).hexdigest()
    cache=cached.get((provider,cache_key))
    if cache and cache['source_revision']==signature:return cache['score'],bool(cache['perfect'])
    if provider=='school':
        original=db.execute('SELECT *FROM school_exam_attempts WHERE id=?AND student_id=?',(key,sid)).fetchone();score=school_summary(db,original)
    elif jobs:
        value=api.exam_view(db,api.owned_attempt(db,{'student_id':sid},int(key)));score=value.get('score')
    else:score=row['score']
    perfect=score is not None and score>=10
    db.execute('INSERT INTO practice_history_scores_v1 VALUES(?,?,?,?,?,?) ON CONFLICT(provider,attempt_key)DO UPDATE SET source_revision=excluded.source_revision,score=excluded.score,perfect=excluded.perfect',(provider,cache_key,sid,signature,score,int(perfect)))
    return score,perfect

def _progress(db,sid,row):
    if row['provider']=='main':
        answers=db.execute('SELECT i.position,d.answer,v.grading_rule_json FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id LEFT JOIN exam_draft_answers d ON d.attempt_id=?AND d.position=i.position WHERE i.exam_id=?',(row['attemptId'],int(row['id']))).fetchall()
        written={r[0]for r in db.execute("SELECT position FROM practice_essay_drafts WHERE attempt_id=?AND trim(explanation)<>''",(row['attemptId'],))}
        attached={r[0]for r in db.execute('SELECT position FROM practice_essay_attachments WHERE attempt_id=?AND deleted_at IS NULL',(row['attemptId'],))}
        total=len(answers);done=0
        for r in answers:
            if r['position']in written or r['position']in attached:
                done+=1;continue
            rule=json.loads(r['grading_rule_json']);value=r['answer']or'';fields=rule.get('answerFields')
            if fields:
                try:values=json.loads(value)
                except ValueError:values={fields[0]['id']:value}if len(fields)==1 else{}
                done+=int(isinstance(values,dict)and all(str(values.get(f['id'],'')).strip()for f in fields))
            else:done+=int(bool(value.strip()))
    else:
        r=db.execute('SELECT snapshot,answers FROM school_exam_attempts WHERE id=?AND student_id=?',(row['id'],sid)).fetchone()
        questions=json.loads(r['snapshot'])['questions'];answers=json.loads(r['answers']);total=len(questions)
        attached={r[0]for r in db.execute('SELECT position FROM school_exam_attachments WHERE attempt_id=?AND deleted_at IS NULL',(row['id'],))}
        done=sum(i in attached or answered(q,a)for i,(q,a)in enumerate(zip(questions,answers)))
    return {'answeredCount':done,'totalQuestions':total}

def page(db,session,status,cursor=''):
    if status not in('pending','completed'):raise api.APIError('Danh sách không hợp lệ.')
    sid=session['student_id'];done=status=='completed';value=None
    if cursor:
        try:
            value=json.loads(base64.urlsafe_b64decode(cursor+'='*(-len(cursor)%4)))
            if len(value)!=4 or value[0]not in(0,1)or any(not isinstance(v,str)for v in value[1:]):raise ValueError()
        except Exception as error:raise api.APIError('Mốc lịch sử không hợp lệ.')from error
    rows=[]
    for r in db.execute("SELECT CAST(a.exam_id AS TEXT)id,'main'provider,e.title,a.id attemptId,a.submitted_at submittedAt,a.started_at startedAt,CASE WHEN a.total_points>0 THEN 10.0*a.earned_points/a.total_points ELSE NULL END score,COALESCE(a.submitted_at,a.started_at)time,printf('%020d',a.id)tie,COALESCE(a.submitted_at,'')||':'||COALESCE(a.earned_points,'')||':'||COALESCE(a.total_points,'')revision FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.student_id=?AND a.status=?",(sid,'submitted'if done else'in_progress')):rows.append(dict(r))
    for r in db.execute("SELECT id,'school'provider,json_extract(snapshot,'$.title')title,id attemptId,submitted_at submittedAt,created_at startedAt,NULL score,COALESCE(submitted_at,created_at)time,printf('%020d',rowid)tie,CAST(revision AS TEXT)revision FROM school_exam_attempts WHERE student_id=?AND submitted_at "+('IS NOT NULL'if done else'IS NULL'),(sid,)):rows.append(dict(r))
    cached={};jobs={}
    if done:
        cached={(r['provider'],r['attempt_key']):r for r in db.execute('SELECT *FROM practice_history_scores_v1 WHERE student_id=?',(sid,))}
        for j in db.execute('SELECT provider,attempt_id,id,state,generation,updated_at FROM practice_ai_jobs WHERE student_id=?ORDER BY id',(sid,)):
            jobs.setdefault((j['provider'],j['attempt_id']),[]).append((j['id'],j['state'],j['generation'],j['updated_at']))
    for r in rows:
        score,perfect=_score(db,sid,r,cached,jobs.get((r['provider'],str(r['attemptId'])),[]))if done else(None,False)
        r.update(score=score,perfect=perfect,priority=int(perfect),submitted=done)
    key=lambda r:(-r['priority'],r['time'],r['provider'],r['tie'])
    rows.sort(key=key,reverse=True)
    if value:rows=[r for r in rows if key(r)<(-value[0],*value[1:])]
    more=len(rows)>12;rows=rows[:12]
    from .practice_sessions import project
    for r in rows:
        clock=db.execute('SELECT *FROM practice_sessions_v3 WHERE student_id=?AND provider=?AND attempt_key=?',(sid,r['provider'],r['id'])).fetchone()
        r.update(project(clock))
        if not done:r.update(_progress(db,sid,r))
        r['title']=re.sub(r'\s*(?:[·—-]\s*)?(?:5B-[A-F0-9]{6,}|RETAKE-[a-f0-9]+)\s*$','',r['title'])
        for field in ['attemptId','revision']:r.pop(field,None)
    next_cursor=base64.urlsafe_b64encode(api.packed([rows[-1][k]for k in('priority','time','provider','tie')]).encode()).decode().rstrip('=')if more else None
    return {'items':rows,'nextCursor':next_cursor,'status':status}
