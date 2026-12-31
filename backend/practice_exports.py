"""Practice allocation from existing wallets, with pinned sources and atomic retries."""
import json,secrets,re
from threading import RLock
from datetime import timedelta
from . import platform_api as api,member_entitlements as accounts,entitlement_ledger as ledger
from .learning_identity import fresh_versions
LABELS={'sgk':'SGK','question_advanced':'CĐNC','question_thinking':'CĐNC · Tư Duy','exam_general':'Tổng hợp','exam_school':'Đề theo trường'}
LEVEL_KINDS={'0':'question_advanced','+1':'question_advanced','+2':'question_advanced','+3':'question_thinking','+3+':'question_thinking'}
# This source revision uses CD01_04 for primes; the current dictionary uses
# that same code for fraction simplification. Keep it in general/school exams.
CDNC_DICTIONARY_EXCLUDED=frozenset({'CD01_04'})
_wallet_read_gate=RLock()

def dictionary_topic(topic):
    return isinstance(topic,str) and bool(re.fullmatch(r'(?:L[1-5]_CD\d{2}_D\d{2}|CD\d{2}_\d{2})',topic))

def pool(db,grade,kind,level=None,topic=''):
    from .signup_trial_pool import exclude_reserved
    if kind=='exam_general':
        from .export_selection_index import get
        index=get(db,grade)
        if index is not None and index['defaults']:
            return exclude_reserved(db,index['defaults'],identities=index['identities'])
    return exclude_reserved(db,_pool(db,grade,kind,level,topic))

def _pool(db,grade,kind,level=None,topic=''):
    if kind=='exam_general':
        from .cdnc_bank import candidate_ids
        native=candidate_ids(db,grade)
        if native:return native
    if kind in ('sgk','exam_general'):
        from .sgk_free_bank import rows
        return [r['version_id'] for r in rows(db,grade,topic=topic)]
    if kind not in ('question_advanced','question_thinking'):return []
    from .practice_topics import matches,normalize
    normalized=normalize(grade,topic)
    if normalized is None:return []
    native_topic=normalized[1] if normalized[0] in ('native','legacy') else ''
    from .question_access import version,digest
    records=db.execute("SELECT m.version_id,m.content_sha256,m.practice_level,t.client_key FROM member_bank_levels_v1 m JOIN question_versions v ON v.id=m.version_id JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE q.grade_id=? AND m.level=? AND v.status='published' AND m.approved=1 AND NOT EXISTS(SELECT 1 FROM sgk_free_questions f WHERE f.version_id=v.id) AND NOT EXISTS(SELECT 1 FROM sgk_editorial_versions f WHERE f.version_id=v.id)",(grade,4 if kind=='question_advanced' else 5)).fetchall()
    from .cdnc_bank import candidate_metadata,exists
    from .question_feedback import exclusions
    blocked,cores=exclusions(db)
    if cores:blocked.update(r[0]for r in db.execute('SELECT id FROM question_versions WHERE question_id IN('+','.join('?'for _ in cores)+')',sorted(cores)))
    records=[r for r in records if r[0]not in blocked]
    if not records:return []
    native_pins=dict(db.execute('SELECT c.version_id,c.content_sha256 FROM json_each(?) selected JOIN cdnc_question_versions_v1 c ON c.version_id=selected.value',(json.dumps([r[0]for r in records]),)))if exists(db,'cdnc_question_versions_v1')else {}
    from .export_selection_index import get as selection_index
    public=selection_index(db,grade)
    candidates=(public['infos'][v]for v in public['defaults'])if public is not None else candidate_metadata(db,grade,level=level,topic=native_topic)
    native_ready={r['versionId']for r in candidates if(not level or r['practiceLevel']==level)and(not native_topic or r['topicKey']==native_topic)and matches(grade,topic,r['topicKey'])}
    records=[r for r in records if(level is None or r[2]==level)and matches(grade,topic,r[3])and r[1]]
    from .question_access import versions
    fallback=versions(db,(r[0]for r in records if r[0]not in native_pins))if any(r[0]not in native_pins for r in records)else{}
    return [r[0]for r in records if(r[0]in native_ready and r[1]==native_pins[r[0]]if r[0]in native_pins else digest(fallback[r[0]])==r[1])]

def available_counts(db,grade,student_id=0):
    """Count exactly the distinct, unseen identities accepted by allocation."""
    from .practice_inventory_cache import get
    from .public_metadata import allocation_index
    public=get(db,('allocation-index',grade),lambda:allocation_index(db,grade))
    selected=public['selected'];index={int(k):frozenset(v)for k,v in public['identities'].items()}
    ids=set().union(*map(set,selected.values()))
    fresh=set(fresh_versions(db,student_id,ids,distinct=False,identity_index=index))
    metadata={int(k):v for k,v in public['metadata'].items()}
    def count(versions):
        seen=set();total=0
        for vid in versions:
            identity=index.get(vid,())
            if vid in fresh and identity and not identity & seen:total+=1;seen.update(identity)
        return total
    def counts(versions):
        topics={}
        for vid in versions:
            if vid in metadata:topics.setdefault(metadata[vid][1],[]).append(vid)
        from .practice_topics import group_key
        groups={}
        for topic,items in list(topics.items()):
            topics['native:'+topic]=items
            if topic=='CD01_04':topics.pop(topic,None)
            key=group_key(grade,topic)
            if key:groups.setdefault(key,[]).extend(items)
        topics.update(groups)
        return {'count':count(versions),'topics':{topic:count(group)for topic,group in topics.items()}}
    levels={level:counts([vid for vid in selected[kind]if metadata.get(vid,(None,))[0]==level])for level,kind in LEVEL_KINDS.items()}
    return {'levelCounts':levels,'kindCounts':{kind:counts(versions)for kind,versions in selected.items()}}

def debit(db,sid,kind,key,quantity):
    accounts.sync(db,sid)
    try:ledger.spend(db,sid,kind,key,quantity,api.stamp())
    except ValueError as error:raise api.APIError('Không đủ số dư ví. Lượt câu và lượt đề dùng riêng.',402) from error

def create(db,session,body,*,prepared=None,defer_view=False,selection=None):
    body=dict(body);confirmation=body.pop('walletConfirmation',None)
    from .system_settings import require_feature
    def view(eid):return {'examId':eid} if defer_view else {'exam':api.exam_view(db,api.owned_attempt(db,session,eid))}
    from .learning_identity import fresh_versions
    require_feature(db,'practice_open')
    if set(body)-{'kind','count','requestKey','level','topic','lesson','school','focus'}:raise api.APIError('Tiêu chí xuất bài không hợp lệ.')
    kind=body.get('kind');count=body.get('count',10);key=api.text_field(body,'requestKey',80,8)
    level=body.get('level');topic=body.get('topic','')
    focus=body.get('focus')
    if focus is not None and(kind not in ('question_advanced','question_thinking')or not isinstance(focus,dict)or not isinstance(topic,str)or not topic.startswith('native:')):raise api.APIError('Lựa chọn luyện cùng dạng không hợp lệ.')
    if (not isinstance(kind,str) or kind not in LABELS or type(count) is not int or not 1<=count<=100 or not isinstance(topic,str) or len(topic)>100 or level is not None and (not isinstance(level,str) or LEVEL_KINDS.get(level)!=kind)):
        raise api.APIError('Loại xuất, độ khó, nội dung hoặc số câu không hợp lệ.')
    if kind=='exam_general' and (count!=10 or topic):raise api.APIError('Một lượt đề chung xuất một đề tổng hợp đủ 10 câu.')
    sid=session['student_id'];lesson_key=body.get('lesson');lesson=None
    if lesson_key is not None:
        if kind!='sgk' or count not in(3,10) or topic or level or not isinstance(lesson_key,str):raise api.APIError('Bài tập SGK cần đúng số câu và nội dung bài học.')
        lesson=db.execute("SELECT * FROM lessons WHERE client_key=? AND publication_status='published'",(lesson_key,)).fetchone()
        if not lesson or json.loads(lesson['presentation_json']).get('learningTrack')!='sgk':raise api.APIError('Không tìm thấy bài SGK.',404)
    school=body.get('school','')
    if not isinstance(school,str) or len(school)>80 or (school and kind!='exam_school'):raise api.APIError('Trường không hợp lệ.')
    criteria=api.packed({'kind':kind,'count':count,'level':level,'topic':topic,**({'lesson':lesson_key} if lesson else {}),**({'school':school}if kind=='exam_school'else{}),**({'focus':focus}if focus is not None else{})})
    from . import signup_trials as trials
    trial_prior=trials.prior(db,sid,kind,key,criteria)
    if trial_prior:return view(trial_prior)
    trial=trials.current(db,sid) if kind!='sgk' else None
    if kind=='exam_school' and not trial:raise api.APIError('Đề theo trường cần xuất tại mục tương ứng.',403)
    if kind=='sgk':
        prior=db.execute('SELECT criteria_json,exam_id FROM practice_free_requests_v2 WHERE student_id=? AND request_key=?',(sid,key)).fetchone()
        if prior:
            if prior[0]!=criteria:raise api.APIError('Mã yêu cầu đã dùng cho lựa chọn khác.',409)
            return view(prior[1])
    else:
        prior=db.execute('SELECT kind,payload_json FROM entitlement_issues_v1 WHERE student_id=? AND request_key=?',(sid,key)).fetchone()
        if prior:
            stored=json.loads(prior[1])
            if prior[0]!=kind or stored['count']!=count or stored.get('level')!=level or stored.get('topic','')!=topic or stored.get('focus')!=focus:raise api.APIError('Mã yêu cầu đã dùng cho lựa chọn khác.',409)
            return view(stored['examId'])
    grade,ayid=api.ensure_grade(db,sid,session['birth_year']);quantity=1 if kind in ('exam_general','exam_school') else count
    if kind=='exam_school' and (grade!=5 or not school or count!=10 or level or topic):raise api.APIError('Đề theo trường gồm 10 câu dành cho khối 5.',403)
    if kind=='exam_school':
        from .practice_schools import require
        require(school)
    from .practice_wallet_quote import check as check_confirmation
    check_confirmation(db,session,'practice-exports',body,confirmation)
    if trial:trials.check(db,sid,kind,quantity)
    if kind!='sgk' and not trial and accounts.snapshot(db,sid)['balances'][kind]['remaining']<quantity:raise api.APIError('Số dư ví chưa đủ cho lựa chọn này. Chưa trừ lượt.',402)
    if trial:
        available=fresh_versions(db,sid,trials.pool(db,sid,grade,kind,school,level,topic),allow_signup_trial=True)
        selection=None
    elif selection is not None:
        from .staged_exports import PreparationChanged,history_revision
        from .practice_preparation import revision
        from .signup_trial_pool import revision as trial_revision
        if selection['grade']!=grade or tuple(selection['revision'])!=revision(db) or selection['history']!=history_revision(db,sid) or selection.get('trialPoolRevision')!=trial_revision():raise PreparationChanged()
        available=selection['versions']
        if lesson and lesson['grade_id']!=grade:raise api.APIError('Bài học không thuộc khối của em.',403)
    elif lesson:
        if lesson['grade_id']!=grade:raise api.APIError('Bài học không thuộc khối của em.',403)
        from .sgk_lesson_links import versions
        available=versions(db,grade,lesson_key)
    elif prepared is not None:
        from .practice_preparation import revision
        source_revision,source_grade,groups,identities=prepared
        if source_grade!=grade or revision(db)!=source_revision:raise api.APIError('Kho câu vừa cập nhật. Em hãy thử lại; chưa trừ lượt.',409)
        available=fresh_versions(db,sid,groups.get(topic,()),identity_index=identities)
    else:available=fresh_versions(db,sid,pool(db,grade,kind,level,topic))
    if not trial:
        from .signup_trial_pool import exclude_reserved
        filtered=exclude_reserved(db,available)
        if selection is not None and filtered!=available:
            from .staged_exports import PreparationChanged
            raise PreparationChanged()
        available=filtered
    if focus is not None:
        from .practice_focus import filter_versions
        available=filter_versions(db,session,focus,available,topic)
        if selection is not None and available!=selection['versions']:
            from .staged_exports import PreparationChanged
            raise PreparationChanged()
    if lesson and len(available)<count:raise api.APIError('Bài này hiện có '+str(selection['availableCount'] if selection is not None else len(available))+'/'+str(count)+' câu đúng nội dung; bài tập đang được bổ sung. Em có thể học tiếp bài giảng.',409)
    if len(available)<count:raise api.APIError('Kho chưa đủ '+str(count)+' câu mới đúng nội dung/độ khó. Chưa trừ lượt; em có thể ôn lại trong lịch sử.',409)
    if db.execute("SELECT 1 FROM exam_attempts WHERE student_id=? AND status='in_progress' AND due_at>? AND NOT EXISTS(SELECT 1 FROM practice_sessions_v3 p WHERE p.provider='main' AND p.attempt_key=CAST(exam_attempts.exam_id AS TEXT) AND (p.state='paused' OR p.lease_until<strftime('%s','now')))",(sid,api.stamp())).fetchone():raise api.APIError('Em hãy tiếp tục hoặc nộp bài đang làm trước khi xuất bài mới.',409)
    from . import practice_progress
    progress=None
    from .signup_trial_pool import is_fixed
    if trial and is_fixed(trial):selected=available[:count]
    elif selection is not None:
        selected=list(available);progress=selection.get('progress');practice_progress.validate(db,sid,grade,kind,progress)
    elif kind in ('question_advanced','question_thinking'):selected,progress=practice_progress.select(db,sid,grade,kind,topic,available,count)
    else:selected=secrets.SystemRandom().sample(available,count)
    if len(selected)!=count:raise api.APIError('Kho chưa đủ câu mới phù hợp. Chưa trừ lượt.',409)
    code='5B-'+secrets.token_hex(5).upper();title=LABELS[kind]
    if kind=='sgk' and dictionary_topic(topic):title='CĐNC'
    if lesson:title+=' - '+lesson['title']
    if topic:
        if kind=='sgk':
            from .sgk_free_bank import rows
            label=json.loads(rows(db,grade,topic=topic)[0]['metadata_json'])['topicTitle']
        else:
            from .practice_topics import normalize
            normalized=normalize(grade,topic)
            label=normalized[2] if normalized and normalized[2] else (db.execute('SELECT title FROM topics WHERE client_key=? AND grade_id=?',(topic,grade)).fetchone() or [topic])[0]
        title+=' - '+label
    elif kind=='sgk' and not lesson:title+=' - Tổng hợp nội dung'
    if level:title+=' - '+level
    title+=' - '+code;minutes=max(10,min(180,count*3))
    if lesson:db.execute('INSERT OR IGNORE INTO lesson_progress VALUES (?,?,?)',(sid,lesson['id'],api.stamp()))
    if kind!='sgk' and not trial:debit(db,sid,kind,'export:'+key,quantity)
    eid=db.execute("INSERT INTO exams(exam_code,title,grade_level,duration_minutes,status,academic_year_id,owner_student_id,mode,week_limit,created_at,response_mode) VALUES(?,?,?,?,'published',?,?,'test',35,?,?)",(code,title,grade,minutes,ayid,sid,api.stamp(),'choice' if kind=='sgk' else 'typed')).lastrowid
    if selection is not None:
        db.executemany('INSERT INTO exam_items VALUES(?,?,?,?,?)',[(eid,position,vid,1,options) for position,(vid,options) in enumerate(selection['items'],1)])
    else:
        for position,vid in enumerate(selected,1):
            options=json.loads(db.execute('SELECT options_json FROM question_versions WHERE id=?',(vid,)).fetchone()[0]);secrets.SystemRandom().shuffle(options)
            db.execute('INSERT INTO exam_items VALUES(?,?,?,?,?)',(eid,position,vid,1,api.packed(options)))
    db.execute("INSERT INTO exam_attempts(exam_id,student_id,started_at,due_at,status,request_key) VALUES(?,?,?,?,'in_progress',?)",(eid,sid,api.stamp(),api.stamp(api.now()+timedelta(minutes=minutes)),'member:'+key))
    from .practice_sessions import register
    register(db,'main',eid,sid,api.owned_attempt(db,session,eid)['due_at'],minutes*60000)
    if kind=='sgk':db.execute('INSERT INTO practice_free_requests_v2 VALUES(?,?,?,?)',(sid,key,criteria,eid))
    elif trial:trials.issue(db,sid,kind,key,criteria,eid,quantity)
    else:db.execute('INSERT INTO entitlement_issues_v1(student_id,request_key,request_hash,kind,quantity,payload_json,created_at) VALUES(?,?,?,?,?,?,?)',(sid,key,criteria,kind,quantity,api.packed({'examId':eid,'count':count,'versions':selected,'level':level,'topic':topic,**({'focus':focus}if focus is not None else{})}),api.stamp()))
    practice_progress.commit(db,sid,grade,kind,progress,eid)

    return view(eid)

def inventory(db,grade):
    from .sgk_free_bank import rows,catalogue as sgk_catalogue
    from . import school_catalogue
    from .school_catalogue import source_completeness
    available=rows(db,grade)
    values={'sgk':sgk_catalogue(db,grade,available=available)}
    topics=[{'id':r[0],'title':r[1]} for r in db.execute("SELECT DISTINCT t.client_key,t.title FROM topics t JOIN lessons l ON l.topic_id=t.id WHERE t.grade_id=? AND l.kind='topic' AND t.client_key IS NOT NULL AND lower(t.client_key) NOT LIKE '%sgk%' ORDER BY t.id",(grade,))]
    for r in db.execute('SELECT DISTINCT t.client_key,t.title FROM topics t JOIN questions q ON q.topic_id=t.id JOIN question_versions v ON v.question_id=q.id JOIN member_bank_levels_v1 m ON m.version_id=v.id WHERE t.grade_id=? ORDER BY t.client_key',(grade,)):
        if r[0] and r[0]not in CDNC_DICTIONARY_EXCLUDED and not any(t['id']==r[0] for t in topics):topics.append({'id':r[0],'title':r[1]})
    from .practice_topics import groups
    values['advancedTopics']=[{'id':'group:'+g['code'],'title':g['title']} for g in groups(grade)];values.update(available_counts(db,grade))
    values['sourceCounts']={'exam_general':len(pool(db,grade,'exam_general'))};schools={}
    for paper in school_catalogue.load(db):
        entry=schools.setdefault(paper['school'],{'id':paper['school'],'name':paper.get('schoolName',paper['school']),'years':[],'availability':{},'simulationAvailable':False})
        complete=source_completeness(paper)['exportableSource']
        if paper['kind']=='official':
            if paper['year'] not in entry['years']:entry['years'].append(paper['year'])
            year=str(paper['year']);entry['availability'][year]=entry['availability'].get(year,False) or complete
        elif paper['kind']=='simulation':entry['simulationAvailable']=entry['simulationAvailable'] or complete
    for entry in schools.values():entry['years'].sort(reverse=True)
    from .practice_schools import project
    values['schools']=project(list(schools.values()))
    return values


def catalogue(db,session,*,reconcile=True):
    from .practice_inventory_cache import get
    grade=api.grade_for_student(db,session['student_id'],session['birth_year'])
    values=accounts.snapshot(db,session['student_id'],reconcile=reconcile)
    from . import signup_trials as trials
    is_trial=bool(values.get('signupTrial'))
    values.update(trials.inventory(db,session['student_id'],grade) if is_trial else get(db,grade,lambda:inventory(db,grade)))
    if not is_trial and (db.execute('SELECT 1 FROM exam_attempts WHERE student_id=? LIMIT 1',(session['student_id'],)).fetchone()or db.execute('SELECT 1 FROM school_exam_attempts WHERE student_id=? LIMIT 1',(session['student_id'],)).fetchone()or db.execute('SELECT 1 FROM learning_event_attempts WHERE student_id=? LIMIT 1',(session['student_id'],)).fetchone()):
        values.update(available_counts(db,grade,session['student_id']))
    if is_trial:
        official=inventory_schools(db)
        merged={x['id']:x for x in values['schools']}
        for x in official:
            prior=merged.setdefault(x['id'],{**x,'simulationAvailable':False})
            prior['years']=x['years'];prior['availability']=x['availability']
        values['schools']=list(merged.values())
    from .practice_sessions import project
    clocks={r['attempt_key']:r for r in db.execute("SELECT * FROM practice_sessions_v3 WHERE student_id=? AND provider='school'",(session['student_id'],))}
    from .history_projection import latest_owned
    values['schoolHistory']=[{**project(clocks.get(r['id'])),'id':r['id'],'title':r['title'],'submitted':bool(r['submitted_at'])} for r in db.execute("SELECT id,json_extract(snapshot,'$.title') title,submitted_at FROM school_exam_attempts WHERE student_id=? AND id IN(SELECT id FROM ("+latest_owned('school')+")WHERE ordinal=1)AND(submitted_at IS NULL OR id IN(SELECT id FROM school_exam_attempts WHERE student_id=? AND submitted_at IS NOT NULL ORDER BY created_at DESC,id DESC LIMIT 100))ORDER BY created_at DESC,rowid DESC",(session['student_id'],session['student_id'],session['student_id']))]
    return values


def read_catalogue(handler):
    from .practice_bootstrap import read_catalogue as read
    return read(handler)


def inventory_schools(db):
    from .school_catalogue import load,source_completeness
    schools={}
    for paper in load(db):
        if paper['kind']!='official':continue
        entry=schools.setdefault(paper['school'],{'id':paper['school'],'name':paper.get('schoolName',paper['school']),'years':[],'availability':{}})
        year=str(paper['year'])
        if paper['year']not in entry['years']:entry['years'].append(paper['year'])
        entry['availability'][year]=entry['availability'].get(year,False)or source_completeness(paper)['exportableSource']
    for entry in schools.values():entry['years'].sort(reverse=True)
    from .practice_schools import project
    return project(list(schools.values()))
