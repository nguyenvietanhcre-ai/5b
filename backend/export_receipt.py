"""Recover a committed export by owner and original criteria without spending."""
import hmac,json,re
from . import platform_api as api
from .practice_bootstrap import reader,principal,identity

def read(handler,body):
    if not api.same_origin(handler):raise api.APIError('Yêu cầu phải xuất phát từ website đang mở.',403)
    if not isinstance(body,dict)or set(body)!={'target','criteria','requestKey'}or not isinstance(body['criteria'],dict)or not isinstance(body['requestKey'],str)or not re.fullmatch(r'[\w-]{8,80}',body['requestKey']):raise api.APIError('Mã xuất đề không hợp lệ.')
    target=body['target'];criteria=body['criteria'];key=body['requestKey'];result={'found':False}
    if target not in ('practice-exports','school-exams/bank-start','school-exams/start'):raise api.APIError('Loại đề không hợp lệ.')
    with reader(handler)as db:
        row,session=principal(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        if not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên học đã thay đổi.',403)
        owner=identity(row,session);sid=session['student_id']
        if target=='practice-exports':
            records=db.execute('SELECT criteria_json,exam_id FROM practice_free_requests_v2 WHERE student_id=? AND request_key=? UNION ALL SELECT criteria_json,exam_id FROM signup_trial_issues_v1 WHERE student_id=? AND request_key=? UNION ALL SELECT request_hash,json_extract(payload_json,\'$.examId\') FROM entitlement_issues_v1 WHERE student_id=? AND request_key=?',(sid,key,sid,key,sid,key))
            expected={k:criteria.get(k)for k in('kind','count','level','topic')};expected['count']=criteria.get('count',10);expected['topic']=criteria.get('topic','')
            for k in('lesson','school','focus'):
                if k in criteria:expected[k]=criteria[k]
            for raw,eid in records:
                if json.loads(raw)==expected:
                    api.owned_attempt(db,session,eid);result={'found':True,'destination':'/lam-de/?id='+str(eid)};break
        else:
            from .school_exams import owned
            record=db.execute('SELECT attempt_id FROM school_exam_requests WHERE student_id=? AND request_key=?',(sid,key)).fetchone()
            if record:
                attempt=owned(db,sid,record[0]);paper=json.loads(attempt['snapshot'])
                from .cdnc_school import resolve_school,SLUGS
                if target=='school-exams/bank-start'and paper.get('cdncBank')and paper['school']==SLUGS[resolve_school(criteria.get('school'))]:result={'found':True,'destination':'/de-theo-truong/#'+record[0]}
                elif target=='school-exams/start'and not paper.get('cdncBank')and paper['school']==criteria.get('school')and paper['kind']==criteria.get('kind')and paper.get('year')==criteria.get('year'):result={'found':True,'destination':'/de-theo-truong/#'+record[0]}
    with reader(handler)as db:
        row,session=principal(handler,db)
        if identity(row,session)!=owner:raise api.APIError('Hồ sơ vừa thay đổi.',403)
    return result,200
