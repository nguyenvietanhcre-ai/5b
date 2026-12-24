"""Read-only source eligibility; preserve normal due-wallet reconciliation.

Never issue an exam or spend a credit.
"""
import hmac
from . import platform_api as api
from .practice_bootstrap import reader,principal,identity

def request(handler,body):
    if not api.same_origin(handler):raise api.APIError('Yêu cầu phải xuất phát từ website đang mở.',403)
    if not isinstance(body,dict)or set(body)!={'target','criteria'}or not isinstance(body['criteria'],dict):raise api.APIError('Lựa chọn xuất đề không hợp lệ.')
    target=body['target'];criteria=body['criteria']
    if target not in ('practice-exports','school-exams/bank-start','school-exams/start'):raise api.APIError('Loại xuất đề không hợp lệ.')
    # A monthly rollover or a parent upgrade can happen while this page stays
    # open. Reconcile using the existing guarded writer, before the source read.
    from .entitlement_reconciliation import needs_sync
    from .practice_bootstrap import synchronize
    with reader(handler)as db:
        row,session=principal(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        if not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên học đã thay đổi.',403)
        sync_owner=identity(row,session);due=[session['student_id']]if needs_sync(db,session['student_id'])else[]
    if due:synchronize(handler,False,sync_owner,due,False)
    with reader(handler)as db:
        row,session=principal(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        if not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên học đã thay đổi.',403)
        owner=identity(row,session);sid=session['student_id'];grade=api.grade_for_student(db,sid,session['birth_year'])
        if owner!=sync_owner:raise api.APIError('Hồ sơ vừa thay đổi. Hãy mở lại lựa chọn.',403)
        from .system_settings import require_feature
        require_feature(db,'practice_open')
        quote=None
        if target!='school-exams/start':
            from .practice_wallet_quote import quote as wallet_quote
            quote=wallet_quote(db,session,target,criteria,reconcile=False)
        if target=='practice-exports':
            from . import practice_exports as exports,signup_trials as trials
            from .learning_identity import fresh_versions
            if db.execute("SELECT 1 FROM exam_attempts WHERE student_id=? AND status='in_progress' AND due_at>? AND NOT EXISTS(SELECT 1 FROM practice_sessions_v3 p WHERE p.provider='main' AND p.attempt_key=CAST(exam_attempts.exam_id AS TEXT) AND (p.state='paused' OR p.lease_until<strftime('%s','now')))",(sid,api.stamp())).fetchone():raise api.APIError('Em hãy tiếp tục hoặc lưu bài đang làm trước khi xuất bài mới. Chưa trừ lượt.',409)
            if set(criteria)-{'kind','count','level','topic','lesson','school','focus'}:raise api.APIError('Tiêu chí xuất bài không hợp lệ.')
            kind=criteria.get('kind');count=criteria.get('count',10);level=criteria.get('level');topic=criteria.get('topic','');school=criteria.get('school','')
            if not isinstance(topic,str)or len(topic)>100 or level is not None and (not isinstance(level,str)or exports.LEVEL_KINDS.get(level)!=kind):raise api.APIError('Độ khó hoặc nội dung không hợp lệ.')
            if criteria.get('lesson')is not None and (not isinstance(criteria['lesson'],str)or kind!='sgk'):raise api.APIError('Bài học không hợp lệ.')
            if not isinstance(school,str)or school and kind!='exam_school':raise api.APIError('Trường không hợp lệ.')
            if kind in ('exam_general','exam_school')and (topic or level):raise api.APIError('Tiêu chí đề không hợp lệ.')
            if kind=='exam_school'and (grade!=5 or not school):raise api.APIError('Đề theo trường dành cho khối 5.',403)
            trial=trials.current(db,sid)if kind!='sgk'else None
            if trial:
                trials.check(db,sid,kind,1 if kind in('exam_general','exam_school')else count)
                available=fresh_versions(db,sid,trials.pool(db,sid,grade,kind,school,level,topic),allow_signup_trial=True)
            elif kind=='exam_school':raise api.APIError('Hãy chọn xuất đề theo trường tại mục tương ứng.',403)
            elif criteria.get('lesson')is not None:
                lesson=db.execute("SELECT * FROM lessons WHERE client_key=?AND publication_status='published'",(criteria['lesson'],)).fetchone()
                if kind!='sgk'or count!=10 or topic or level or not lesson or lesson['grade_id']!=grade or __import__('json').loads(lesson['presentation_json']).get('learningTrack')!='sgk':raise api.APIError('Bài học hoặc lựa chọn không hợp lệ.',403)
                from .sgk_lesson_links import versions
                available=versions(db,grade,criteria['lesson'])
            else:
                available=fresh_versions(db,sid,exports.pool(db,grade,kind,level,topic))
            if criteria.get('focus')is not None:
                from .practice_focus import filter_versions
                available=filter_versions(db,session,criteria['focus'],available,topic)
            if len(available)<count:raise api.APIError(f'Em chọn {count} câu nhưng hiện chỉ còn {len(available)} câu mới phù hợp. Chưa trừ lượt. Em hãy chọn lại số câu hoặc nội dung.',409)
        elif target=='school-exams/bank-start':
            if grade!=5:raise api.APIError('Đề theo trường dành cho khối 5.',403)
            from .signup_trials import current
            trial=current(db,sid)
            from .signup_trial_pool import is_fixed,school_selection
            if trial:
                if not is_fixed(trial):raise api.APIError('Ưu đãi này chỉ xuất đề từ kho dùng thử.',403)
                from .learning_identity import fresh_versions
                vids=school_selection(db,criteria['school'])
                if len(fresh_versions(db,sid,vids,allow_signup_trial=True))!=len(vids):raise api.APIError('Bộ dùng thử đã được cấp. Em có thể mở lại trong lịch sử.',409)
            from .cdnc_school import coverage
            if not trial and not coverage(db,criteria['school'],sid)['ready']:raise api.APIError('Hiện chưa đủ câu mới phù hợp để ghép trọn đề của trường này. Chưa trừ lượt. Em hãy chọn trường khác hoặc ôn lại bài đã làm.',409)
        else:
            if set(criteria)!={'school','kind','year'}or criteria['kind']!='official'or type(criteria['year'])is not int or not isinstance(criteria['school'],str):raise api.APIError('Chọn Trường và Năm thi hợp lệ.')
            from .school_catalogue import load,source_completeness
            from .practice_schools import require,find
            code=require(criteria['school'])[0]
            papers=[p for p in load(db)if p['kind']=='official'and find(p['school'])and find(p['school'])[0]==code and p['year']==criteria['year']]
            if not papers:raise api.APIError('Chưa có đề của trường và năm này.',404)
            if not any(source_completeness(p)['exportableSource']for p in papers):raise api.APIError('Đề này chưa đủ nội dung để xuất trọn vẹn. Em hãy chọn năm thi khác.',409)
    with reader(handler)as db:
        row,session=principal(handler,db)
        if identity(row,session)!=owner:raise api.APIError('Hồ sơ vừa thay đổi. Hãy mở lại lựa chọn.',403)
    return {'ready':True,'quote':quote},200
