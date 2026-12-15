"""Wallet preview and transaction-time comparison; never debit for a preview."""
import hashlib
from . import platform_api as api

def quote(db,session,target,criteria,*,reconcile=True):
    if target not in ('practice-exports','school-exams/bank-start') or not isinstance(criteria,dict):raise api.APIError('Lựa chọn xuất đề không hợp lệ.')
    values={k:v for k,v in criteria.items()if k not in ('requestKey','walletConfirmation')}
    if target=='school-exams/bank-start':
        if set(values)!={'school'}:raise api.APIError('Trường không hợp lệ.')
        from .cdnc_school import configuration,resolve_school
        code=resolve_school(values['school']);blueprints,_,_=configuration()
        from .practice_schools import require
        require(code)
        info=next(p for p in blueprints['blueprints']if p['school_code']==code)
        kind='exam_school';count=info['total_questions']
    else:
        if set(values)-{'kind','count','level','topic','lesson','school','focus'}:raise api.APIError('Lựa chọn không hợp lệ.')
        kind=values.get('kind');count=values.get('count',10)
        if kind not in ('sgk','question_advanced','question_thinking','exam_general','exam_school')or type(count)is not int or not 1<=count<=100:raise api.APIError('Loại đề hoặc số câu không hợp lệ.')
        if kind in('exam_general','exam_school')and count!=10:raise api.APIError('Đề này gồm 10 câu.')
        if kind=='exam_school':
            from .practice_schools import require
            require(values.get('school',''))
    if values.get('focus')is not None:
        if kind not in('question_advanced','question_thinking'):raise api.APIError('Ví luyện cùng dạng không hợp lệ.')
        from .practice_focus import source_scope
        spec,_=source_scope(db,session,values['focus'])
        topic=values.get('topic','')
        if not isinstance(topic,str)or not topic.startswith('native:')or topic[7:]not in spec['topics']:raise api.APIError('Dạng luyện không khớp câu nguồn.',409)

    quantity=0 if kind=='sgk'else 1 if kind in('exam_general','exam_school')else count
    sid=session['student_id']
    from .signup_trials import snapshot
    trial=snapshot(db,sid)if quantity else None
    from .member_entitlements import snapshot as wallet
    balances=(trial or wallet(db,sid,reconcile=reconcile))['balances']if quantity else {}
    balance=balances[kind]['remaining']if quantity else 0
    unit='lượt'if kind in('exam_general','exam_school')else'câu'
    label={'question_advanced':'Ví Nâng Cao','question_thinking':'Ví Tư Duy','exam_general':'Ví đề chung','exam_school':'Ví đề theo trường','sgk':'SGK'}[kind]
    result={'kind':kind,'source':'trial'if trial else'wallet','label':label+(' dùng thử'if trial else''),'balance':balance,'count':count,'quantity':quantity,'remaining':balance-quantity,'unit':unit,'studentId':sid,'criteria':hashlib.sha256((target+'\0'+api.packed(values)).encode()).hexdigest()}
    if quantity and balance<quantity:raise api.APIError('Số dư ví chưa đủ. Chưa trừ lượt.',402)
    return result

def check(db,session,target,body,confirmation):
    # Legacy API clients keep their atomic wallet validation. The current UI
    # submits this preview to detect balance/profile/criteria changes at commit.
    if confirmation is None:return
    current=quote(db,session,target,body)
    if not isinstance(confirmation,dict)or confirmation!=current:raise api.APIError('Số dư hoặc lựa chọn vừa thay đổi. Hãy kiểm tra ví và xác nhận lại; chưa trừ lượt.',409)
