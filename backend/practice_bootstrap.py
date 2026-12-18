"""Cookie/context bound practice bootstrap. Public inventory alone is cached."""
from contextlib import contextmanager
from . import platform_api as api,family_accounts as family,member_entitlements as wallets
from .entitlement_reconciliation import needs_sync

@contextmanager
def reader(handler,*,pool=None):
    target=pool if pool is not None else getattr(handler.server,'capacity_reads',handler.server.database_path)
    pooled=getattr(target,'read_only',False)
    with api.connect(target) as db:
        if not pooled:db.execute('PRAGMA query_only=ON')
        if not db.in_transaction:db.execute('BEGIN')
        # Membership reuse is limited to this immutable read snapshot. The
        # second capability check receives a new memo and sees current data.
        db.request_memberships={}
        try:yield db
        finally:
            if not pooled:db.rollback();db.execute('PRAGMA query_only=OFF')

def principal(handler,db,bootstrap=False,study=False,*,plans=False):
    if study:return (family._row(handler,db) if family.family_present(handler) else None),api.read_session(handler,db)
    row=None
    if family.family_present(handler):
        row=family._row(handler,db)
        if not row:return None,None
        family._context(handler,row,required=not bootstrap)
        if row['scope']!='child':
            # Initial navigation has the signed family cookie, before the SPA
            # knows its context. Only the plan display may bind the parent's
            # already selected child; learner pages keep their existing gate.
            if plans and row['scope']=='parent_full' and row['active_profile']=='parent' and not family._parent_expired(row):
                family._require(row,full=True)
                if row['selected_student_id']is None:return row,None
            elif bootstrap:return row,None
            else:raise family.access_changed('Hãy chọn con để học.')
    if row:
        if family._parent_expired(row):raise family.access_changed('Phiên gia đình đã thay đổi.')
        return row,family._mapped(db,row,family._child(db,row))
    return row,api.read_session(handler,db)

def identity(row,session):
    if row:return ('family',row['id'],row['context'],row['csrf_token'],row['scope'],row['selected_student_id'],row['active_profile'])
    if session:return ('student',session['student_id'],session['account_id'],session['csrf_token'])
    return None

def due_work(db,session):
    if not session:return False
    year=api.academic()[0]
    if not db.execute('SELECT 1 FROM student_grades g JOIN academic_years y ON y.id=g.academic_year_id WHERE g.student_id=? AND y.label=?',(session['student_id'],f'{year}–{year+1}')).fetchone():return True
    return bool(db.execute("SELECT 1 FROM exam_attempts a WHERE student_id=? AND status='in_progress' AND due_at<=? AND NOT EXISTS(SELECT 1 FROM practice_sessions_v3 c WHERE c.provider='main' AND c.attempt_key=CAST(a.exam_id AS TEXT) AND (c.state='paused' OR c.state='running' AND c.lease_until<strftime('%s','now'))) LIMIT 1",(session['student_id'],api.stamp())).fetchone())

def synchronize(handler,bootstrap,owner,due,maintenance,study=False):
    if getattr(handler.server,'defer_wallet_sync',False):
        from .capacity_jobs import SynchronizationRequired
        raise SynchronizationRequired(bootstrap,owner,study)
    # Recheck capability and due revisions inside the authoritative writer.
    with api.connect(getattr(handler.server,'capacity_writes',handler.server.database_path),True) as db:
        row,session=principal(handler,db,bootstrap,study)
        if identity(row,session)!=owner:raise family.access_changed('Hồ sơ vừa thay đổi.')
        children=[session['student_id']]if session else[]
        for sid in children:wallets.sync(db,sid)
        maintenance=due_work(db,session)
        if maintenance and session:
            from .practice_sessions import expired
            api.ensure_grade(db,session['student_id'],session['birth_year'])
            for attempt in db.execute("SELECT a.*,e.title,e.exam_code,e.grade_level,e.response_mode FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.student_id=? AND a.status='in_progress' AND a.due_at<=?",(session['student_id'],api.stamp())).fetchall():
                if expired(db,'main',attempt['exam_id'],attempt['due_at']):api.submit(db,attempt)

def result(handler,bootstrap=False,study=False,options=False,page_view=None):
    from .practice_options import catalogue as options_catalogue
    from .practice_exports import catalogue
    catalogue=options_catalogue if options else catalogue
    from .practice_projector import snapshot as project
    first=True;owner=None
    for _ in range(3):
        with reader(handler) as db:
            row,session=principal(handler,db,bootstrap,study,plans=page_view=='plans')
            current=identity(row,session)
            if first:owner=current;first=False
            elif current!=owner:raise family.access_changed('Hồ sơ vừa thay đổi.')
            visible_wallet=session and page_view in(None,'profile')
            children=[session['student_id']]if visible_wallet else[]
            due=[sid for sid in children if needs_sync(db,sid)]
            maintenance=due_work(db,session)if page_view in(None,'profile','dashboard')else False
            if not due and not maintenance:
                if not bootstrap:
                    if study:
                        data=api.with_qa_arena_metadata(handler,db,api.state_view(db,session,read_only=True,exam_summaries=True)) if session else {'authenticated':False}
                    else:
                        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
                        data=catalogue(db,session,reconcile=False)
                else:
                    family_state=family._state(db,row,reconcile=False) if row else {'authenticated':False}
                    config=family.request(handler,'GET','/api/family/config')[0]
                    inventory=catalogue(db,session,reconcile=False) if session and page_view is None else None
                    snapshot=api.with_qa_arena_metadata(handler,db,(_page_snapshot(db,session,page_view) if page_view else project(db,session,inventory,minimal=options))) if session else {'authenticated':bool(row),'familyParent':bool(row),'csrf':row['csrf_token'] if row else '', 'name':'','account':None,'state':{}}
                    data={'family':family_state,'config':config,'snapshot':snapshot,'practice':inventory}
                    if session and page_view not in ('identity','entry','plans'):
                        initial=_common_reads(db,session,page_view)
                        if page_view=='profile':initial.update(_profile_reads(handler,db,session,snapshot))
                        data['initialReads']=initial
        if due or maintenance:
            synchronize(handler,bootstrap,owner,due,maintenance,study or page_view=='plans');continue
        with reader(handler) as db:
            row,session=principal(handler,db,bootstrap,study,plans=page_view=='plans')
            if identity(row,session)!=owner:raise family.access_changed('Hồ sơ hoặc phiên học vừa thay đổi.')
        return data,200
    raise api.APIError('Quyền học vừa cập nhật. Em hãy thử lại.',409)


def bootstrap(handler):
    if getattr(handler.server,'local_pilot',None) or getattr(handler.server,'free_vip_pilot',None):raise api.APIError('Dùng luồng tương thích của bản thử.',409)
    from urllib.parse import parse_qs,urlsplit
    return result(handler,True,options=parse_qs(urlsplit(handler.path).query).get("view")==["options"])
def read_catalogue(handler):return result(handler)
def read_options(handler):return result(handler,options=True)

def study(handler):return result(handler,study=True)


def _page_snapshot(db,session,view):
    if view=='entry' and isinstance(session,dict)and session.get('family_scope')=='child':
        return family.learning_payload(session,{'authenticated':True,'csrf':session['csrf_token'],'name':api.safe_nickname(session['full_name']),'partial':True,'account':{'id':session['account_id']},'state':{}})
    if view=='entry':view='identity'
    if view=='identity':return api.identity_view(db,session)
    if view=='plans':return api.plan_view(db,session)
    data=api.state_view(db,session,read_only=True,exam_summaries=True,page_view=view)
    if view=='exam':
        active=db.execute("SELECT exam_id FROM exam_attempts WHERE student_id=? AND status='in_progress' ORDER BY id DESC LIMIT 1",(session['student_id'],)).fetchone()
        data['state']['activeExam']=str(active[0])if active else''
    return data


def _common_reads(db,session,view=None):
    # Initial notices display recorded facts; deadline finalization belongs to
    # the explicit attempt/action path, not a badge or page load.
    if view!='profile':
        from .learning_insights import notification_counts
        return {'learning-journey/notification-count':notification_counts(db,session)}
    from .learning_insights import notifications
    return {'learning-journey/notifications':notifications(db,session,finalize_due=False)}


def _profile_reads(handler,db,session,snapshot):
    """The visible profile panels share this already verified read snapshot."""
    from .boss_events import _clock,_decorations
    from .family_personal import safe_notices
    from .question_feedback import notices
    grade=snapshot['state']['grade'];now=_clock(handler)
    return {'boss/decorations':{'items':_decorations(db,session['student_id'],now),'serverTime':now*1000},
            'member-entitlements?view=balance':wallets.snapshot(db,session['student_id'],reconcile=False),
            'personal/notifications':safe_notices(db,session),
            'question-feedback/notices':notices(db,session['student_id']),
            'classes/unread':{'classroomUnread':snapshot['account']['classroomUnread']}}


def page_bootstrap(handler):
    from urllib.parse import parse_qs,urlsplit
    query=parse_qs(urlsplit(handler.path).query)
    view=query.get('view',['identity'])[0]
    if set(query)-{'view'}or view not in ('entry','identity','plans','profile','study','arena','battle-result','classroom','exam','dashboard'):
        raise api.APIError('Trang không hợp lệ.')
    if getattr(handler.server,'local_pilot',None)or getattr(handler.server,'free_vip_pilot',None):
        raise api.APIError('Dùng luồng tương thích của bản thử.',409)
    return result(handler,True,page_view=view)


def display(handler,kind):
    """Small private display; revalidate capability after leaving its snapshot."""
    for _ in range(3):
        with reader(handler)as db:
            row,session=principal(handler,db)
            if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
            owner=identity(row,session)
            due=kind=='balance'and needs_sync(db,session['student_id'])
            if not due:
                if kind=='balance':data=wallets.snapshot(db,session['student_id'],reconcile=False)
                elif kind=='notification-count':
                    from .learning_insights import notification_counts
                    data=notification_counts(db,session)
                else:raise ValueError('Unknown display')
        if due:synchronize(handler,False,owner,[],False);continue
        with reader(handler)as db:
            row,session=principal(handler,db)
            if identity(row,session)!=owner:raise family.access_changed('Hồ sơ vừa thay đổi.')
        return data,200
    raise api.APIError('Quyền học vừa cập nhật. Em hãy thử lại.',409)
