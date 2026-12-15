"""Free three-question video exercises, using explicitly approved lesson sources."""
import json,secrets
from datetime import timedelta
from . import platform_api as api

PREPARING='Bài tập đang được bổ sung.'

def create(handler,db,session,body):
    if not isinstance(body,dict)or set(body)!={'dictionaryVideo','requestKey'}:raise api.APIError('Bài tập video không hợp lệ.')
    from . import dictionary_videos as videos
    grade,_=videos._permissions(handler,db,session,paid=True)
    identity=body['dictionaryVideo'];key=api.text_field(body,'requestKey',80,8)
    if not isinstance(identity,str)or not videos.IDENTITY.fullmatch(identity):raise api.APIError('Bài giảng không hợp lệ.')
    try:
        catalog=videos._catalogue(videos._root(handler))
        lesson=next((v for v in catalog['videos']if v['id']==identity and v['grade']==grade),None)
    except videos.NotReady:lesson=None
    if not lesson:raise api.APIError(PREPARING,409)
    criteria=api.packed({'video':identity,'type':lesson['dictionaryTypeCode'],'count':3,'level':'0'})
    sid=session['student_id']
    prior=db.execute('SELECT criteria_json,exam_id FROM practice_free_requests_v2 WHERE student_id=?AND request_key=?',(sid,key)).fetchone()
    if prior:
        if prior['criteria_json']!=criteria:raise api.APIError('Mã yêu cầu đã dùng cho bài khác.',409)
        return {'exam':api.exam_view(db,api.owned_attempt(db,session,prior['exam_id']))}
    # No paid-bank fallback. Staff/user-supplied pins opt in to this video source.
    from .cdnc_bank import candidate_metadata
    allowed={r[0]for r in db.execute('SELECT version_id FROM video_exercise_sources_v1 WHERE video_id=?AND dictionary_type_code=?AND approved=1',(identity,lesson['dictionaryTypeCode']))}
    from .question_feedback import exclusions
    withdrawn,cores=exclusions(db)
    # The approved pair bridges the video dictionary and the bank's distinct
    # topic namespaces. Never infer a link from similar-looking topic codes.
    candidates=[m for m in candidate_metadata(db,grade)if m['versionId']in allowed and m['versionId']not in withdrawn and m['coreId']not in cores and m['practiceLevel']=='0']
    by_core={m['coreId']:m['versionId']for m in candidates}
    if len(by_core)<3:raise api.APIError(PREPARING,409)
    chosen=secrets.SystemRandom().sample(sorted(by_core.values()),3)
    _,year=api.ensure_grade(db,sid,session['birth_year'])
    eid=db.execute("INSERT INTO exams(exam_code,title,grade_level,duration_minutes,status,academic_year_id,owner_student_id,mode,week_limit,created_at,response_mode)VALUES(?,?,?,10,'published',?,?,'test',35,?,'typed')",('5B-'+secrets.token_hex(5).upper(),'Bài tập video · '+lesson.get('title',lesson['dictionaryTypeCode']),grade,year,sid,api.stamp())).lastrowid
    for position,vid in enumerate(chosen,1):
        options=db.execute('SELECT options_json FROM question_versions WHERE id=?',(vid,)).fetchone()[0]
        db.execute('INSERT INTO exam_items VALUES(?,?,?,?,?)',(eid,position,vid,1,options))
    due=api.stamp(api.now()+timedelta(minutes=10))
    db.execute("INSERT INTO exam_attempts(exam_id,student_id,started_at,due_at,status,request_key)VALUES(?,?,?,?,'in_progress',?)",(eid,sid,api.stamp(),due,'video:'+key))
    db.execute('INSERT INTO practice_free_requests_v2 VALUES(?,?,?,?)',(sid,key,criteria,eid))
    from .practice_sessions import register
    register(db,'main',eid,sid,due,600000)
    return {'exam':api.exam_view(db,api.owned_attempt(db,session,eid))}
