"""Owned question reports, scoped withdrawals and exactly-once learner claims."""
from .schema_capabilities import schema_probe
import json,re,os
from urllib.parse import parse_qs,urlsplit
from . import platform_api as api

KINDS=('question_advanced','question_thinking')

def exclusions(db):
    if not schema_probe(db,'question_withdrawals_v1').fetchone():return set(),set()
    rows=db.execute("SELECT source_kind,source_key FROM question_withdrawals_v1 WHERE source_kind IN('native','core')").fetchall()
    return {int(r[1])for r in rows if r[0]=='native'},{int(r[1])for r in rows if r[0]=='core'}

def withdrawn(db,version_id,question_id):
    """Point checks for one question; bulk selectors can still use exclusions."""
    if not schema_probe(db,'question_withdrawals_v1').fetchone():return False
    return bool(db.execute("SELECT 1 FROM question_withdrawals_v1 WHERE source_kind='native' AND source_key=?",(str(version_id),)).fetchone() or
                db.execute("SELECT 1 FROM question_withdrawals_v1 WHERE source_kind='core' AND source_key=?",(str(question_id),)).fetchone())

def _text(value,maximum=2000):
    if not isinstance(value,str)or not 3<=len(value.strip())<=maximum:raise api.APIError('Hãy nhập nội dung từ 3 đến '+str(maximum)+' ký tự.')
    return value.strip()

def resolve(db,session,ref):
    if not isinstance(ref,dict):raise api.APIError('Tham chiếu câu hỏi không hợp lệ.')
    provider=ref.get('provider');sid=session['student_id'];position=ref.get('position',1)
    if type(position)is not int or not 1<=position<=500:raise api.APIError('Vị trí câu không hợp lệ.')
    vid=None;source_kind='native';source_key='';attempt_key=str(ref.get('attemptId',''));question={};wallet=None;charge=None;refund_source=None
    if provider=='main':
        if not re.fullmatch(r'[1-9][0-9]{0,12}',attempt_key):raise api.APIError('Mã bài không hợp lệ.')
        attempt=api.owned_attempt(db,session,int(attempt_key))
        if attempt['status']!='submitted':raise api.APIError('Nộp bài trước khi dùng các thao tác chữa bài.',409)
        row=db.execute('SELECT question_version_id FROM exam_items WHERE exam_id=?AND position=?',(int(attempt_key),position)).fetchone()
        if not row:raise api.APIError('Không tìm thấy câu trong bài.',404)
        vid=row[0];exam=api.exam_view(db,attempt);question=dict(exam['questions'][position-1]);encoded=api.packed(question)
        assets=exam.get('assets')or[]
        question['assets']=({k:v for k,v in assets.items()if str(k)in encoded}if isinstance(assets,dict)else[v for v in assets if str(v.get('id',''))in encoded])
        from .study_retake import root_id
        root=root_id(db,int(attempt_key))
        issued=db.execute("SELECT kind,request_key,payload_json FROM entitlement_issues_v1 WHERE student_id=?AND kind IN('question_advanced','question_thinking')AND json_extract(payload_json,'$.examId')=?",(sid,root)).fetchone()
        if issued and vid in json.loads(issued['payload_json']).get('versions',[]):
            paid=db.execute('SELECT sum(s.quantity) FROM entitlement_spends_v1 s JOIN entitlement_grants_v1 g ON g.id=s.grant_id WHERE s.student_id=?AND s.kind=?AND s.request_key=?AND g.quantity>COALESCE((SELECT sum(v.quantity)FROM entitlement_revocations_v4 v WHERE v.grant_id=g.id),0)',(sid,issued['kind'],'export:'+issued['request_key'])).fetchone()[0]
            if paid:wallet=issued['kind'];charge='export:'+issued['request_key'];refund_source='wallet'
        trial=db.execute("SELECT family_id,kind,request_key FROM signup_trial_issues_v1 WHERE student_id=?AND exam_id=?AND kind IN('question_advanced','question_thinking')",(sid,root)).fetchone()
        if trial:wallet=trial['kind'];charge='trial:'+trial['request_key'];refund_source='trial:'+str(trial['family_id'])
    elif provider=='school':
        row=db.execute('SELECT * FROM school_exam_attempts WHERE id=?AND student_id=?',(attempt_key,sid)).fetchone()
        if not row:raise api.APIError('Không tìm thấy bài của em.',404)
        if not row['submitted_at']:raise api.APIError('Nộp bài trước khi báo cáo.',409)
        items=json.loads(row['snapshot'])['questions']
        if position>len(items):raise api.APIError('Không tìm thấy câu.',404)
        question=items[position-1];vid=question.get('sourceVersionId')
        if not vid:source_kind='school';source_key=str(question['id'])+':'+str(question.get('revision',1))
    elif provider=='sgk':
        from .sgk_free_bank import info,public_question
        key=ref.get('questionKey','');revision=ref.get('revision')
        if not isinstance(key,str)or not 1<=len(key)<=200 or revision is not None and(type(revision)is not int or revision<1):raise api.APIError('Mã câu SGK không hợp lệ.')
        candidates=db.execute("SELECT version_id,metadata_json FROM sgk_lesson_supplements_v1 WHERE content_key=? UNION ALL SELECT s.version_id,s.metadata_json FROM sgk_editorial_versions s JOIN sgk_editorial_batches b ON b.revision=s.edition WHERE s.content_key=?AND b.active=1 UNION ALL SELECT s.version_id,s.metadata_json FROM sgk_free_questions s JOIN sgk_free_batches b ON b.revision=s.batch_revision WHERE s.content_key=?AND b.active=1",(key,key,key)).fetchall()
        candidates=[r for r in candidates if revision is None or json.loads(r['metadata_json']).get('revision')==revision]
        row=info(db,max((r['version_id']for r in candidates),default=0))
        if not row:raise api.APIError('Không tìm thấy câu SGK.',404)
        vid=row['version_id'];question=public_question(db,row,True);attempt_key=key
    elif provider=='lookup':
        from .practice_export import lookup,normalize_code,can_read
        code=normalize_code(ref.get('code',''));lookup(db,session,code)
        row=db.execute('SELECT * FROM practice_export_codes WHERE code=?',(code,)).fetchone()
        # Find an owned completed paper containing this exact version. Codes alone
        # never constitute a paid charge or a new entitlement.
        payload=json.loads(row['payload_json']);vid=payload.get('sourceVersionId')or payload.get('versionId')
        if not vid:raise api.APIError('Mở bài gốc trong lịch sử để báo cáo câu này.',409)
        own=db.execute("SELECT a.exam_id,i.position FROM exam_attempts a JOIN exam_items i ON i.exam_id=a.exam_id WHERE a.student_id=?AND a.status='submitted'AND i.question_version_id=? ORDER BY a.id DESC LIMIT 1",(sid,vid)).fetchone()
        if not own:raise api.APIError('Mở bài gốc đã nộp để tiếp tục.',409)
        return resolve(db,session,{'provider':'main','attemptId':own[0],'position':own[1]})
    else:raise api.APIError('Nguồn câu hỏi chưa hỗ trợ thao tác này.',400)
    core_id=None;core_vid=None;topic='';level='';title=''
    if vid:
        row=db.execute('SELECT v.question_id,q.grade_id,t.client_key,t.title FROM question_versions v JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE v.id=?',(vid,)).fetchone()
        if not row:raise api.APIError('Không tìm thấy phiên bản câu.',404)
        core_id=row[0];core_vid=vid;source_key=str(vid)
        native=db.execute('SELECT sub_topic_code,practice_level FROM cdnc_question_versions_v1 WHERE version_id=?',(vid,)).fetchone()
        if native:
            topic,level=native
            from .cdnc_bank import TOPIC_TITLES
            title=TOPIC_TITLES.get(topic,topic)
            parent=db.execute('SELECT core_version_id FROM cdnc_response_variants_v1 WHERE version_id=?',(vid,)).fetchone()
            if parent:core_vid=parent[0]
        elif re.fullmatch(r'L[1-4]_CD\d{2}_D\d{2}',row[2]or''):
            tagged=db.execute('SELECT practice_level FROM member_bank_levels_v1 WHERE version_id=?AND approved=1',(vid,)).fetchone()
            if tagged:topic,level,title=row[2],tagged[0],row[3]
    from .sgk_free_bank import info as free_info
    free=provider=='sgk' or bool(vid and free_info(db,vid))
    return {'provider':provider,'attemptKey':attempt_key,'position':position,'sourceKind':source_kind,'sourceKey':source_key,'versionId':vid,'coreId':core_id,'coreVersionId':core_vid,'topicKey':topic,'topicTitle':title,'level':level,'isFree':free,'walletKind':wallet,'chargeKey':charge,'refundSource':refund_source,'question':question}

def context(db,session,ref):
    value=resolve(db,session,ref);topic=value['topicKey'];kind='question_advanced'if value['level']in('0','+1','+2')else'question_thinking'
    from . import practice_exports as exports
    grade=api.grade_for_student(db,session['student_id'],session['birth_year'])
    eligible=bool(topic and not value.get('isFree') and value['level']in('+1','+2','+3','+3+'))
    can=bool(eligible and exports.pool(db,grade,kind,level=value['level'],topic='native:'+topic))
    prior=db.execute('SELECT id,status FROM question_reports_v1 WHERE student_id=?AND source_kind=?AND source_key=?',(session['student_id'],value['sourceKind'],value['sourceKey'])).fetchone()
    if value['sourceKind']=='school' and value['versionId']is None:
        from .practice_focus import recommendation
        return {**recommendation(db,session,ref,resolved=value),'practiceEligible':False,'report':dict(prior)if prior else None,'refundable':False}
    return {'report':dict(prior)if prior else None,'canPractice':can,'practiceEligible':eligible,'level':value['level'],'topicTitle':value['topicTitle'],'kind':kind,'topic':'native:'+topic if topic else '', 'refundable':bool(value['walletKind'])}

def create(db,session,body):
    value=resolve(db,session,body.get('reference'));reason=_text(body.get('reason'))
    old=db.execute('SELECT id,status FROM question_reports_v1 WHERE student_id=?AND source_kind=?AND source_key=?',(session['student_id'],value['sourceKind'],value['sourceKey'])).fetchone()
    if old:return {'report':dict(old),'duplicate':True}
    keys=['provider','attemptKey','position','sourceKind','sourceKey','versionId','coreId','coreVersionId','topicKey','walletKind','chargeKey','refundSource']
    identity=db.execute('INSERT INTO question_reports_v1(student_id,provider,attempt_key,position,source_kind,source_key,version_id,core_id,core_version_id,topic_key,wallet_kind,charge_key,refund_source,question_json,reason,created_at)VALUES('+','.join('?'for _ in range(16))+')',[session['student_id'],*[value[k]for k in keys],api.packed(value['question']),reason,api.stamp()]).lastrowid
    return {'report':{'id':identity,'status':'pending'},'duplicate':False}

def notices(db,sid,cursor=''):
    if cursor and not str(cursor).isdigit():raise api.APIError('Mốc thông báo không hợp lệ.')
    rows=[dict(r)for r in db.execute('SELECT id,report_id,message,wallet_kind,created_at,read_at,claimed_at,claim_key IS NOT NULL can_claim FROM question_feedback_notices_v1 WHERE student_id=?AND id<? ORDER BY id DESC LIMIT 51',(sid,int(cursor)if cursor else 9223372036854775807))]
    more=len(rows)>50;rows=rows[:50]
    counts=db.execute('SELECT COALESCE(sum(claim_key IS NOT NULL AND claimed_at IS NULL),0),COALESCE(sum(read_at IS NULL),0)FROM question_feedback_notices_v1 WHERE student_id=?',(sid,)).fetchone()
    return {'items':rows,'nextCursor':str(rows[-1]['id'])if more else None,'pendingClaims':counts[0],'unread':counts[1]}

def claim(db,session,identity):
    sid=session['student_id'];row=db.execute('SELECT *FROM question_feedback_notices_v1 WHERE id=?AND student_id=?',(identity,sid)).fetchone()
    if not row:raise api.APIError('Không tìm thấy thông báo của em.',404)
    if not row['claim_key']or row['wallet_kind']not in KINDS:raise api.APIError('Thông báo này không có khoản hoàn.',409)
    if not row['claimed_at']:
        report=db.execute('SELECT *FROM question_reports_v1 WHERE id=?',(row['report_id'],)).fetchone()
        original=resolve(db,session,{'provider':report['provider'],'attemptId':report['attempt_key'],'position':report['position']})
        if not original['walletKind']:raise api.APIError('Chứng từ đã được hủy hoặc hoàn trước đó. Khoản hoàn này cần được kiểm tra lại.',409)
        from .signup_trials import current
        trial=current(db,sid)
        # Restore the original trial allowance while it is active. An unclaimed
        # award after its end is a one-question compensation, never a new trial.
        restored_trial=trial and row['refund_source']=='trial:'+str(trial['family_id'])
        if not restored_trial:
            from .entitlement_ledger import grant
            grant(db,sid,row['wallet_kind'],'question-refund:'+row['claim_key'],1,api.stamp())
        db.execute('UPDATE question_feedback_notices_v1 SET claimed_at=?,read_at=COALESCE(read_at,?)WHERE id=?',(api.stamp(),api.stamp(),identity))
    from .member_entitlements import snapshot
    return {'claimed':True,'noticeId':identity,'wallet':snapshot(db,sid)}

def learner(db,session,method,path,body,query=''):
    base='/api/v1/question-feedback'
    if path==base+'/context'and method=='POST':return context(db,session,body.get('reference'))
    if path==base+'/reports'and method=='POST':return create(db,session,body)
    if path==base+'/notices'and method=='GET':return notices(db,session['student_id'],parse_qs(query).get('cursor',[''])[0])
    match=re.fullmatch(base+r'/notices/(\d+)/(claim|read)',path)
    if match and method=='POST':
        if match[2]=='claim':return claim(db,session,int(match[1]))
        db.execute('UPDATE question_feedback_notices_v1 SET read_at=COALESCE(read_at,?)WHERE id=?AND student_id=?',(api.stamp(),int(match[1]),session['student_id']));return notices(db,session['student_id'])
    raise api.APIError('Không tìm thấy.',404)

def staff(db,user,method,path,body,query):
    from .staff_api import require_admin,audit
    require_admin(user);base='/api/staff/question-reports'
    if path==base+'/count'and method=='GET':return {'pending':db.execute("SELECT count(*)FROM question_reports_v1 WHERE status='pending'").fetchone()[0]}
    if path==base and method=='GET':
        status=parse_qs(query).get('status',['pending'])[0]
        if status not in('pending','accepted','rejected','all'):raise api.APIError('Trạng thái không hợp lệ.')
        page=max(1,min(100000,int(parse_qs(query).get('page',['1'])[0])))
        where=''if status=='all'else'WHERE r.status=?';args=[]if status=='all'else[status]
        rows=[dict(r)for r in db.execute('SELECT r.*,s.full_name FROM question_reports_v1 r JOIN students s ON s.id=r.student_id '+where+' ORDER BY r.id DESC LIMIT 25 OFFSET ?',[*args,(page-1)*25])]
        for r in rows:r['question']=json.loads(r.pop('question_json'))
        if os.environ.get('MAM_TOAN_BULK_F14')=='1':
            from .question_feedback_batch import counts
            total,pending=counts(db,status)
        else:
            total=db.execute('SELECT count(*)FROM question_reports_v1 r '+where,args).fetchone()[0]
            pending=db.execute("SELECT count(*)FROM question_reports_v1 WHERE status='pending'").fetchone()[0]
        return {'rows':rows,'page':page,'pageSize':25,'total':total,'pending':pending}
    match=re.fullmatch(base+r'/(\d+)/decision',path)
    if not match or method!='POST':raise api.APIError('Không tìm thấy.',404)
    report=db.execute('SELECT *FROM question_reports_v1 WHERE id=?',(int(match[1]),)).fetchone()
    if not report:raise api.APIError('Không tìm thấy báo cáo.',404)
    action=body.get('action');scope=body.get('scope');message=_text(body.get('message')or('Đã xác nhận lỗi và ngừng cung cấp câu hỏi này.'if action=='accepted'else''))
    if action not in('accepted','rejected')or action=='accepted'and scope not in('variant','core'):raise api.APIError('Chọn quyết định và phạm vi hợp lệ.')
    if report['status']!='pending':
        if report['status']==action and report['decision_message']==message and (action!='accepted'or report['decision_scope']==scope):return {'decided':True,'duplicate':True}
        raise api.APIError('Báo cáo đã được xử lý. Hãy tải lại.',409)
    related=[report]
    if action=='accepted':
        if report['version_id']:
            column='question_id'if scope=='core'else'id';identity=report['core_id']if scope=='core'else report['version_id']
            # A source response is also the pin anchor for its sibling variants.
            # Variant withdrawal is enforced by the deny-list without invalidating
            # that shared anchor. Whole-core withdrawal retires every version.
            if scope=='core':db.execute("UPDATE question_versions SET status='retired'WHERE question_id=?",(identity,))
            elif not db.execute('SELECT 1 FROM cdnc_question_versions_v1 WHERE version_id=?',(identity,)).fetchone():db.execute("UPDATE question_versions SET status='retired'WHERE id=?",(identity,))
            source='core'if scope=='core'else'native';key=str(identity)
            related=db.execute("SELECT *FROM question_reports_v1 WHERE status='pending'AND "+('core_id=?'if scope=='core'else'version_id=?'),(identity,)).fetchall()
        else:source=report['source_kind'];key=report['source_key'];related=db.execute("SELECT *FROM question_reports_v1 WHERE status='pending'AND source_kind=?AND source_key=?",(source,key)).fetchall()
        db.execute('INSERT OR IGNORE INTO question_withdrawals_v1 VALUES(?,?,?,?)',(source,key,report['id'],api.stamp()))
        db.execute('UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1')
    if os.environ.get('MAM_TOAN_BULK_F14')=='1' and len(related)>1:
        from .question_feedback_batch import decide_related
        decide_related(db,related,action,message,scope,user)
    else:_decide_related_legacy(db,related,action,message,scope,user)
    audit(db,user,action,'question_report',report['id'],'Xử lý báo cáo câu hỏi: '+message)
    return {'decided':True,'reportsUpdated':len(related)}

def blocked_school(db,key,revision):
    return bool(db.execute("SELECT 1 FROM question_withdrawals_v1 WHERE source_kind='school'AND source_key=?",(str(key)+':'+str(revision),)).fetchone())


def _decide_related_legacy(db,related,action,message,scope,user):
    for row in related:
        db.execute('UPDATE question_reports_v1 SET status=?,decision_message=?,decision_scope=?,staff_id=?,decided_at=?WHERE id=?',(action,message,scope if action=='accepted'else None,user['id'],api.stamp(),row['id']))
        eligible=action=='accepted'and row['wallet_kind']in KINDS and row['charge_key']
        claim_key=(row['charge_key']+':'+str(row['core_id']))if eligible else None
        # A prior resolved report/retake for this same debit already owns the claim.
        if claim_key and db.execute('SELECT 1 FROM question_feedback_notices_v1 WHERE student_id=?AND claim_key=?',(row['student_id'],claim_key)).fetchone():claim_key=None
        text=('Báo cáo câu hỏi #'+str(row['id'])+' đã được chấp nhận. 'if action=='accepted'else'Phản hồi báo cáo câu hỏi #'+str(row['id'])+': ')+message
        if claim_key:text+=' Em được hoàn 1 câu vào '+('ví Nâng Cao'if row['wallet_kind']=='question_advanced'else'ví Tư Duy')+'. Bấm Nhận để cộng vào ví.'
        db.execute('INSERT OR IGNORE INTO question_feedback_notices_v1(student_id,report_id,message,wallet_kind,claim_key,refund_source,created_at)VALUES(?,?,?,?,?,?,?)',(row['student_id'],row['id'],text,row['wallet_kind']if claim_key else None,claim_key,row['refund_source'],api.stamp()))
