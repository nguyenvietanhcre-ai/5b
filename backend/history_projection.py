"""Owned, score-prioritized history; immutable-result cache avoids regrading."""
import base64,hashlib,json,re
from . import platform_api as api
from .practice_review import school_summary,answered

def _score(db,sid,row,cached,jobs):
    provider=row['provider'];key=row['id']
    # Shared class papers have one exam id but distinct owned attempt ids.
    cache_key='attempt:'+str(row['attemptId'])if provider=='main'else key
    signature='v2:'+api.packed([row['revision'],[list(j)for j in jobs]])
    cache=cached.get((provider,cache_key))
    if cache and cache['source_revision']==signature:return cache['score'],bool(cache['perfect'])
    if cache and cache['source_revision']==hashlib.sha256(signature[3:].encode()).hexdigest():
        # The previous cache used this exact payload's SHA. Upgrade its format
        # without loading questions or recomputing an already valid grade.
        db.execute('UPDATE practice_history_scores_v1 SET source_revision=? WHERE provider=? AND attempt_key=? AND student_id=? AND source_revision=?',(signature,provider,cache_key,sid,cache['source_revision']))
        return cache['score'],bool(cache['perfect'])
    if provider=='school':
        original=db.execute('SELECT *FROM school_exam_attempts WHERE id=?AND student_id=?',(key,sid)).fetchone();score=school_summary(db,original)
    elif jobs:
        value=api.exam_view(db,api.owned_attempt(db,{'student_id':sid},int(key)));score=value.get('score')
    else:score=row['score']
    perfect=score is not None and score>=10
    db.execute('INSERT INTO practice_history_scores_v1 VALUES(?,?,?,?,?,?) ON CONFLICT(provider,attempt_key)DO UPDATE SET student_id=excluded.student_id,source_revision=excluded.source_revision,score=excluded.score,perfect=excluded.perfect',(provider,cache_key,sid,signature,score,int(perfect)))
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


def _progress_many(db,sid,rows):
    """Read only this owned page's drafts; query count does not grow per item."""
    main=[(r['attemptId'],int(r['id']))for r in rows if r['provider']=='main']
    school=[r['id']for r in rows if r['provider']=='school']
    result={}
    if main:
        selected=api.packed(main);answers={};written={};attached={}
        owner=' FROM json_each(?) selected CROSS JOIN exam_attempts a ON a.id=json_extract(selected.value,\'$[0]\') AND a.exam_id=json_extract(selected.value,\'$[1]\') AND a.student_id=? '
        for r in db.execute('SELECT a.id attempt_id,i.position,d.answer,v.grading_rule_json'+owner+'CROSS JOIN exam_items i ON i.exam_id=a.exam_id CROSS JOIN question_versions v ON v.id=i.question_version_id LEFT JOIN exam_draft_answers d ON d.attempt_id=a.id AND d.position=i.position',(selected,sid)):
            answers.setdefault(r['attempt_id'],[]).append(r)
        for table,target,suffix in (('practice_essay_drafts',written,"trim(d.explanation)<>''"),('practice_essay_attachments',attached,'d.deleted_at IS NULL')):
            for r in db.execute('SELECT a.id,d.position'+owner+'CROSS JOIN '+table+' d ON d.attempt_id=a.id WHERE '+suffix,(selected,sid)):
                target.setdefault(r[0],set()).add(r[1])
        for aid,_ in main:
            records=answers.get(aid,[]);done=0
            for r in records:
                if r['position']in written.get(aid,()) or r['position']in attached.get(aid,()):done+=1;continue
                rule=json.loads(r['grading_rule_json']);value=r['answer']or'';fields=rule.get('answerFields')
                if fields:
                    try:values=json.loads(value)
                    except ValueError:values={fields[0]['id']:value}if len(fields)==1 else{}
                    done+=int(isinstance(values,dict)and all(str(values.get(f['id'],'')).strip()for f in fields))
                else:done+=int(bool(value.strip()))
            result[('main',str(aid))]={'answeredCount':done,'totalQuestions':len(records)}
    if school:
        selected=api.packed(school);attached={}
        owner=' FROM json_each(?) selected CROSS JOIN school_exam_attempts a ON a.id=selected.value AND a.student_id=? '
        for r in db.execute('SELECT a.id,d.position'+owner+'CROSS JOIN school_exam_attachments d ON d.attempt_id=a.id WHERE d.deleted_at IS NULL',(selected,sid)):
            attached.setdefault(r[0],set()).add(r[1])
        for r in db.execute('SELECT a.id,a.snapshot,a.answers'+owner,(selected,sid)):
            questions=json.loads(r['snapshot'])['questions'];answers=json.loads(r['answers'])
            result[('school',r['id'])]={'answeredCount':sum(i in attached.get(r['id'],()) or answered(q,a)for i,(q,a)in enumerate(zip(questions,answers))),'totalQuestions':len(questions)}
    return result

def page(db,session,status,cursor='',*,order='priority',limit=12):
    if status not in('pending','completed'):raise api.APIError('Danh sách không hợp lệ.')
    if order not in ('priority','recent') or order=='recent' and status!='completed':raise api.APIError('Thứ tự lịch sử không hợp lệ.')
    try:limit=int(limit)
    except (TypeError,ValueError):raise api.APIError('Số đề không hợp lệ.')
    if not 1<=limit<=12:raise api.APIError('Số đề không hợp lệ.')
    recent=order=='recent'
    sid=session['student_id'];done=status=='completed';value=None
    if cursor:
        try:
            value=json.loads(base64.urlsafe_b64decode(cursor+'='*(-len(cursor)%4)))
            if len(value)!=4 or value[0]not in(0,1)or any(not isinstance(v,str)for v in value[1:]):raise ValueError()
        except Exception as error:raise api.APIError('Mốc lịch sử không hợp lệ.')from error
    rows,more=_page_rows(db,sid,done,value,recent=recent,limit=limit)
    from .practice_sessions import project
    clocks={(r['provider'],r['attempt_key']):r for r in db.execute("SELECT c.* FROM json_each(?) selected CROSS JOIN practice_sessions_v3 c ON c.provider=json_extract(selected.value,'$[0]') AND c.attempt_key=json_extract(selected.value,'$[1]') WHERE c.student_id=?",(api.packed([(r['provider'],r['id'])for r in rows]),sid))}if rows else{}
    progress=_progress_many(db,sid,rows)if not done else{}
    for r in rows:
        clock=clocks.get((r['provider'],r['id']))
        r.update(project(clock))
        if not done:r.update(progress[(r['provider'],str(r['attemptId']))])
        r['title']=re.sub(r'\s*(?:[·—-]\s*)?(?:5B-[A-F0-9]{6,}|RETAKE-[a-f0-9]+)\s*$','',r['title'])
        for field in ['attemptId','revision']:r.pop(field,None)
    from .practice_ai import history_states
    for kind in ('main','school'):
        states=history_states(db,sid,kind,[r['id']for r in rows if r['provider']==kind])
        for r in rows:
            if r['provider']==kind and r['id']in states:r['aiStatus']=states[r['id']]['aiStatus']
    next_cursor=base64.urlsafe_b64encode(api.packed([0 if recent else rows[-1]['priority'],*[rows[-1][k]for k in('time','provider','tie')]]).encode()).decode().rstrip('=')if more else None
    return {'items':rows,'nextCursor':next_cursor,'status':status}


def latest_owned(kind):
    if kind=='main':
        return "SELECT a.id,ROW_NUMBER()OVER(PARTITION BY COALESCE(r.root_exam_id,a.exam_id)ORDER BY a.id DESC)ordinal FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.student_id=?"
    if kind=='school':
        return "SELECT a.id,ROW_NUMBER()OVER(PARTITION BY COALESCE(r.root_id,a.id)ORDER BY a.rowid DESC)ordinal FROM school_exam_attempts a LEFT JOIN school_exam_retakes_v1 r ON r.attempt_id=a.id AND r.student_id=a.student_id WHERE a.student_id=?"
    raise ValueError('Unknown history provider')

def _candidates(done):
    status='submitted'if done else'in_progress'
    return ("WITH latest_main AS ("+latest_owned('main')+"),latest_school AS ("+latest_owned('school')+") "+
        "SELECT CAST(a.exam_id AS TEXT)id,'main'provider,e.title,a.id attemptId,a.submitted_at submittedAt,a.started_at startedAt, "+
        "CASE WHEN a.total_points>0 THEN 10.0*a.earned_points/a.total_points ELSE NULL END score,COALESCE(a.submitted_at,a.started_at)time,printf('%020d',a.id)tie, "+
        "COALESCE(a.submitted_at,'')||':'||COALESCE(a.earned_points,'')||':'||COALESCE(a.total_points,'')revision "+
        "FROM latest_main l JOIN exam_attempts a ON a.id=l.id JOIN exams e ON e.id=a.exam_id WHERE l.ordinal=1 AND a.status='"+status+"' "+
        "UNION ALL SELECT a.id,'school',json_extract(a.snapshot,'$.title'),a.id,a.submitted_at,a.created_at,NULL, "+
        "COALESCE(a.submitted_at,a.created_at),printf('%020d',a.rowid),CAST(a.revision AS TEXT)||':school-matrix-20261221-v2' "+
        "FROM latest_school l JOIN school_exam_attempts a ON a.id=l.id WHERE l.ordinal=1 AND a.submitted_at "+('IS NOT NULL'if done else'IS NULL'))


def _repair_scores(db,sid,rows):
    # Repair only missing/revised entries, never reload or regrade a valid page.
    for row in rows:
        jobs=json.loads(row['signature'][3:])[1]
        key=('attempt:'+str(row['attemptId']))if row['provider']=='main'else row['id']
        cache={(row['provider'],key):{'source_revision':row['cache_revision'],'score':row['cached_score'],'perfect':row['perfect']}}if row['cache_revision']is not None else{}
        _score(db,sid,row,cache,jobs)


def _page_rows(db,sid,done,value,*,recent=False,limit=12):
    from . import history_index
    if history_index.usable(db,sid):return history_index.page_rows(db,sid,done,value,recent=recent,limit=limit)
    active=history_index.available(db)and db.execute('SELECT enabled FROM practice_history_work_v2 WHERE id=1').fetchone()[0]
    if not active:return _legacy_page_rows(db,sid,done,value,recent=recent,limit=limit)
    # Exactly one compatibility-reader invocation for this owned tab/cursor.
    # No model backfill is performed by GET. Do not count this exception path
    # as a successful v2 warm read; its legacy source scan can cost more.
    import logging,time
    started=time.monotonic();count=None
    try:
        rows,more=_legacy_page_rows(db,sid,done,value,recent=recent,limit=limit);count=len(rows)
        return rows,more
    finally:
        logging.warning('History v2 compatibility fallback status=%s cursor=%s rows=%s ms=%s',
            'completed'if done else'pending',bool(value),count,round((time.monotonic()-started)*1000,2))


def _legacy_page_rows(db,sid,done,value,*,recent=False,limit=12):
    args=[sid,sid]
    candidates=_candidates(done)
    if done:
        from .history_index import stale_attempts
        invalidated=api.packed(stale_attempts(db,sid))
        cte="""WITH candidates AS ("""+candidates+"""),
        jobs AS (SELECT provider,attempt_id,json_group_array(json_array(id,state,generation,updated_at))payload
          FROM (SELECT provider,attempt_id,id,state,generation,updated_at FROM practice_ai_jobs WHERE student_id=? ORDER BY id)
          GROUP BY provider,attempt_id),
        prepared AS (SELECT c.*,s.score cached_score,s.perfect,CASE WHEN EXISTS(SELECT 1 FROM json_each(?) changed
            WHERE json_extract(changed.value,'$[0]')=c.provider AND json_extract(changed.value,'$[1]')=s.attempt_key)
            THEN NULL ELSE s.source_revision END cache_revision,
          'v2:'||json_array(c.revision,json(COALESCE(j.payload,'[]')))signature
          FROM candidates c LEFT JOIN jobs j ON j.provider=c.provider AND j.attempt_id=CAST(c.attemptId AS TEXT)
          LEFT JOIN practice_history_scores_v1 s ON s.provider=c.provider AND s.attempt_key=CASE WHEN c.provider='main' THEN 'attempt:'||c.attemptId ELSE c.id END AND s.student_id=?) """
        args.extend([sid,invalidated,sid])
        missing=[dict(r)for r in db.execute(cte+'SELECT * FROM prepared WHERE cache_revision IS NULL OR cache_revision<>signature',args)]
        if missing:_repair_scores(db,sid,missing)
        columns='id,provider,title,attemptId,submittedAt,startedAt,cached_score score,time,tie,revision,perfect,perfect priority,1 submitted'
        source='prepared'
    else:
        cte='WITH candidates AS ('+candidates+') '
        columns='id,provider,title,attemptId,submittedAt,startedAt,NULL score,time,tie,revision,0 perfect,0 priority,0 submitted'
        source='candidates'
    query=cte+'SELECT '+columns+' FROM '+source
    if value and recent:
        query+=' WHERE (time,provider,tie)<(?,?,?)'
        args.extend(value[1:])
    elif value:
        # Same ordering as (-priority,time,provider,tie) descending. A perfect
        # paper stays behind an unfinished-score paper exactly as before.
        query+=' WHERE ('+('perfect'if done else'0')+'>? OR ('+('perfect'if done else'0')+'=? AND (time,provider,tie)<(?,?,?)))'
        args.extend([value[0],value[0],*value[1:]])
    query+=' ORDER BY '+('perfect'if done and not recent else'0+0')+' ASC,time DESC,provider DESC,tie DESC LIMIT ?'
    args.append(limit+1)
    rows=[dict(r)for r in db.execute(query,args)]
    for r in rows:r['perfect']=bool(r['perfect']);r['submitted']=bool(r['submitted'])
    return rows[:limit],len(rows)>limit
