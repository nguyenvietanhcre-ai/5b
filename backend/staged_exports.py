"""Read-only allocation preparation; authoritative commit and owned render are separate."""
import hmac,secrets,json
from . import platform_api as api
from .practice_bootstrap import reader,principal,identity

class PreparationChanged(api.APIError):
    def __init__(self):super().__init__('Kho hoặc lịch sử vừa thay đổi. Hãy thử lại; chưa trừ lượt.',409)

def history_revision(db,sid):
    row=db.execute('SELECT revision FROM allocation_history_revision_v4 WHERE student_id=?',(sid,)).fetchone()
    return row[0] if row else 0

def prepare(handler,body):
    from . import practice_exports as exports,practice_preparation as inputs,learning_identity
    if not api.same_origin(handler):raise api.APIError('Yêu cầu phải xuất phát từ website đang mở.',403)
    with reader(handler) as db:
        row,session=principal(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        if not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên học đã thay đổi.',403)
        owner=identity(row,session);selection=None
        from .signup_trial_pool import revision as trial_revision
        memo=getattr(db,'allocation_preparations',None)
        memo_key=('general',owner,api.packed(body),inputs.revision(db),history_revision(db,session['student_id']),trial_revision())
        if memo is not None and memo_key in memo:return owner,memo[memo_key]
        from .signup_trials import current
        if isinstance(body,dict) and body.get('kind')!='sgk' and current(db,session['student_id']):return owner,None
        # Invalid criteria retain the existing authoritative validation/error order.
        if (isinstance(body,dict) and not set(body)-{'kind','count','requestKey','level','topic','lesson','walletConfirmation','focus'} and
                body.get('kind') in exports.LABELS and type(body.get('count',10)) is int and 1<=body.get('count',10)<=100 and
                isinstance(body.get('topic',''),str) and len(body.get('topic',''))<=100 and
                (body.get('level') is None or isinstance(body['level'],str) and exports.LEVEL_KINDS.get(body['level'])==body['kind'])):
            grade=api.grade_for_student(db,session['student_id'],session['birth_year'])
            revision=inputs.revision(db);history=history_revision(db,session['student_id'])
            old=inputs.prepare(db,session,body);lesson=body.get('lesson')
            if lesson is not None:
                if body['kind']!='sgk' or body.get('count',10)!=10 or body.get('topic') or body.get('level') or not isinstance(lesson,str):return owner,None
                record=db.execute("SELECT grade_id FROM lessons WHERE client_key=? AND publication_status='published'",(lesson,)).fetchone()
                if not record or record[0]!=grade:return owner,None
                from .sgk_lesson_links import versions
                available=versions(db,grade,lesson)
            elif old is not None:
                available=learning_identity.fresh_versions(db,session['student_id'],old[2].get(body.get('topic',''),()),identity_index=old[3])
            else:
                available=learning_identity.fresh_versions(db,session['student_id'],exports.pool(db,grade,body['kind'],body.get('level'),body.get('topic','')))
            count=body.get('count',10)
            if body.get('focus')is not None:
                from .practice_focus import filter_versions
                available=filter_versions(db,session,body['focus'],available,body.get('topic',''))
            progress=None
            if body['kind'] in ('question_advanced','question_thinking'):
                from .practice_progress import select
                selected,progress=select(db,session['student_id'],grade,body['kind'],body.get('topic',''),available,count)
            else:selected=secrets.SystemRandom().sample(available,count) if len(available)>=count else []

            from .signup_trial_pool import revision as trial_revision
            selection={'revision':revision,'trialPoolRevision':trial_revision(),'history':history,'grade':grade,'availableCount':len(available),'versions':selected if len(selected)==count else []}
            selection['progress']=progress
            # Options are immutable under the source revision rechecked at commit.
            # Serialize and shuffle them on the read worker, outside the writer.
            selection['items']=[]
            vids=selection['versions']
            option_rows=dict(db.execute('SELECT id,options_json FROM question_versions WHERE id IN(SELECT value FROM json_each(?))',(api.packed(vids),))) if vids else {}
            for vid in selection['versions']:
                options=json.loads(option_rows[vid])
                secrets.SystemRandom().shuffle(options)
                selection['items'].append((vid,api.packed(options)))
        if memo is not None:memo[memo_key]=selection
    return owner,selection

def commit(handler,body,owner,selection):
    from .practice_exports import create
    from .deployment_state import website_cutover_frozen
    if website_cutover_frozen():raise api.APIError('Website đang cập nhật. Hãy thử lại.',503)
    with api.connect(getattr(handler.server,'capacity_writes',handler.server.database_path),True) as db:
        if website_cutover_frozen():raise api.APIError('Website đang cập nhật. Hãy thử lại.',503)
        row,session=principal(handler,db)
        if not session or identity(row,session)!=owner:raise api.APIError('Hồ sơ vừa thay đổi.',403)
        if not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên học đã thay đổi.',403)
        return create(db,session,body,selection=selection,defer_view=True)['examId']

def render(handler,owner,eid):
    from .question_annotations import Snapshot
    with reader(handler) as db:
        row,session=principal(handler,db)
        if not session or identity(row,session)!=owner:raise api.APIError('Hồ sơ vừa thay đổi.',403)
        result={'exam':api.exam_view(db,api.owned_attempt(db,session,eid),annotations=Snapshot(db))}
    with reader(handler) as db:
        row,session=principal(handler,db)
        if not session or identity(row,session)!=owner:raise api.APIError('Hồ sơ vừa thay đổi.',403)
    return result,200

def issue(handler,body):
    for _ in range(3):
        owner,selection=prepare(handler,body)
        try:eid=commit(handler,body,owner,selection)
        except PreparationChanged:continue
        return render(handler,owner,eid)
    raise PreparationChanged()
