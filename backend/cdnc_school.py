"""Exact, revision-pinned school assembly; never relax missing source slots."""
import copy,hashlib,json,re,secrets
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from . import platform_api as api

SLUGS={'AMS':'ha-noi-amsterdam','ARC_NC':'archimedes','CG':'cau-giay','CNN':'ngoai-ngu','LTV':'luong-the-vinh','MC':'marie-curie','NTL':'nam-tu-liem','NSHN':'ngoi-sao','NTT':'nguyen-tat-thanh','TX':'thanh-xuan'}
SOURCE_TAG=('cdnc-school-candidates',5,1)


def public_candidates(db):
    from .cdnc_bank import candidate_metadata
    return candidate_metadata(db,5,all_variants=True)

@lru_cache(maxsize=1)
def configuration():
    p=Path(__file__).with_name('cdnc-blueprints.json');r=Path(__file__).with_name('cdnc-rubrics.json')
    from .cdnc_assembly import policy_digest
    return json.loads(p.read_text(encoding='utf-8-sig')),json.loads(r.read_text(encoding='utf-8-sig')),hashlib.sha256(p.read_bytes()+b'\0'+r.read_bytes()+policy_digest().encode()).hexdigest()

def resolve_school(value):
    from .practice_schools import find
    item=find(value)
    if item:return item[0]
    for code,slug in SLUGS.items():
        if value in (code,slug):return code
    raise api.APIError('Trường chưa có ma trận tạo đề.',404)

def match_slots(candidates,rng=None,*,identities=None):
    """Augmenting-path matching avoids a flexible slot starving a rare slot."""
    rng=rng or secrets.SystemRandom();assigned={};owner={};pool={p:list(dict.fromkeys(ids))for p,ids in candidates.items()}
    for ids in pool.values():rng.shuffle(ids)
    def assign(pos,seen):
        for vid in pool[pos]:
            identity=identities.get(vid,vid)if identities else vid
            if identity in seen:continue
            seen.add(identity)
            if identity not in owner or assign(owner[identity],seen):
                owner[identity]=pos;assigned[pos]=vid;return True
        return False
    for pos in sorted(pool,key=lambda p:len(pool[p])):
        if not assign(pos,set()):return None
    return assigned

def candidate_infos(db,student_id=None):
    from .practice_inventory_cache import get
    from .export_selection_index import get as selection_index
    index=selection_index(db,5)
    infos=dict(index['infos'])if index is not None else {m['versionId']:m for m in get(db,SOURCE_TAG,lambda:public_candidates(db))}
    ids=list(infos)
    if student_id is not None:
        from .practice_exports import fresh_versions
        ids=fresh_versions(db,student_id,ids,distinct=False,identity_index=index['identities']if index is not None else None);seen=set();seen_sources=set()
        for row in db.execute("SELECT json_extract(j.value,'$.sourceVersionId'),json_extract(j.value,'$.id') FROM school_exam_attempts a,json_each(a.snapshot,'$.questions')j WHERE a.student_id=?AND json_extract(j.value,'$.sourceVersionId')IS NOT NULL",(student_id,)):
            if row[0]:seen.add(row[0]);seen_sources.add(row[1])
        ids=[v for v in ids if v not in seen and infos[v]['sourceQuestionId']not in seen_sources]
    return {v:infos[v]for v in ids}

def candidate_map(db,blueprint,student_id=None,*,infos=None):
    from .cdnc_assembly import pools
    return pools(blueprint,candidate_infos(db,student_id)if infos is None else infos)

def coverage(db,school,student_id=None,*,infos=None):
    code=resolve_school(school);b,r,digest=configuration();bp=next(x for x in b['blueprints']if x['school_code']==code)
    from .cdnc_assembly import feasible
    infos=candidate_infos(db,student_id)if infos is None else infos;selected,pool=feasible(bp,infos)
    return {'id':SLUGS[code],'code':code,'name':bp['school_name'],'ready':selected is not None,'totalQuestions':bp['total_questions'],'duration':bp['duration_minutes'],'missingPositions':[p for p,ids in pool.items()if not ids],'blueprintHash':digest,'candidates':pool}

def status(db,student_id):
    from . import signup_trials,signup_trial_pool
    if signup_trial_pool.is_fixed(signup_trials.current(db,student_id)):
        values=signup_trial_pool.inventory(db,student_id,5)
        return {'schools':values['schools'],'questionCount':0}
    keys=('id','code','name','ready','totalQuestions','duration')
    schools=[];infos=candidate_infos(db,student_id)
    from .practice_schools import SCHOOLS,project
    for code,_,_,_ in SCHOOLS:
        item=coverage(db,code,student_id,infos=infos);schools.append({k:item[k]for k in keys})
    return {'schools':project(schools,bank=True),'questionCount':len({m['sourceQuestionId']for m in infos.values()})}

def school_question(db,vid,position,max_points,rule=None,*,_source=None):
    from . import cdnc_bank as bank
    m=_source.info(vid)if _source is not None else bank.info(db,vid)
    if not m or not m['validPin']or m['status']!='published':raise api.APIError('Câu hỏi vừa thay đổi. Chưa trừ lượt; em hãy thử lại.',409)
    raw=m['rawQuestion'];fields=[];answers=[]
    for group in m.get('answerGroups',[]):
        for f in group.get('inputs',[]):
            fields.append({'id':f['input_id'],'label':f.get('label',group.get('label','Đáp số')),'kind':'select'if f.get('input_type')=='select'else'short','unit':f.get('suffix_unit',''),'auto':True,'expected':str(f.get('expected_value','')),'options':f.get('options',[])})
            answers.append(str(f.get('expected_value',''))+(' '+f['suffix_unit']if f.get('suffix_unit')else''))
    q={'id':m['sourceQuestionId'],'revision':vid,'sourceVersionId':vid,'label':'Câu '+str(position),'originalLabel':'Câu '+str(position),'originalPosition':position,'problem':raw['stem_markdown'],'prompt':m.get('prompt',[{'type':'text','text':raw['stem_markdown']}]),'options':[],'responseMode':'essay'if m['questionType']=='ESSAY'else'typed','questionType':m['questionType'],'answer':'; '.join(answers),'answerFields':fields,'nativeGroups':raw.get('answer_groups',[]),'grading':{'mode':'fields','nativeGroups':raw.get('answer_groups',[])},'method':'Đối chiếu các quan hệ đã cho và chọn cách giải phù hợp.','steps':[raw['solution_markdown']],'difficulty':int(m['practiceLevel'].strip('+')or'0'),'difficultyLabel':m['practiceLevel'],'section':'written'if m['questionType']=='ESSAY'else'answers','requiresExplanation':False,'answerInstruction':'Nhập kết quả vào từng ô.','source':{'kind':'cdnc','review':'user-authorized import; independent teacher review pending'},'status':'solved','isBankQuestion':True,'assessment':{'classification':'essay'if m['questionType']=='ESSAY'else'answer','maxPoints':str(max_points),'version':1}}
    if _source is None:bank.annotate(db,vid,q,submitted=True)
    else:bank.annotate(db,vid,q,submitted=True,_source=_source)
    q['sourceVersionId']=vid
    q['responseMode']='essay'if m['questionType']=='ESSAY'else'typed'
    q['maxPoints']=str(max_points)
    q['requiresExplanation']=m['questionType']=='ESSAY'and m['webPracticeMode']!='short_answer_proxy'
    if m.get('nativeChoice')and not m.get('responseVariant'):
        q.update(responseMode='choice',options=copy.deepcopy(m['nativeChoice']['options']),answer=m['nativeChoice']['expected'],grading={'mode':'option','expected':m['nativeChoice']['expected']},answerInstruction='Chọn một đáp án.')
        q.pop('answerFields',None);q.pop('nativeGroups',None)
    if m.get('responseVariant'):
        variant=m['responseVariant'];q['questionType']=variant['type'];q['nativeGroups']=copy.deepcopy(m['answerGroups'])
        q['grading']={'mode':'fields','nativeGroups':q['nativeGroups']};q['answerInstruction']=m['responseInstruction']
        if variant['type']=='MCQ':
            options=copy.deepcopy(variant['options']);secrets.SystemRandom().shuffle(options)
            q.update(responseMode='choice',options=[o['text']for o in options],optionIds=[o['id']for o in options],correctOptionId=variant['correct_option_id'],answer=next(o['text']for o in options if o['id']==variant['correct_option_id']),rationales=[o['rationale']for o in options],nativeGroups=[])
            q.pop('answerFields',None);q.pop('nativeGroups',None);q['grading']={'mode':'option','expected':q['answer']}
        elif variant['type']=='TRUE_FALSE':q.update(responseMode='typed',answerFields=copy.deepcopy(m['answerFields']),answer='; '.join(s['id']+') '+('Đúng'if s['correct']else'Sai')for s in variant['statements']))
    if rule:q['scoringRule']=copy.deepcopy(rule)
    return q

def build(db,school,student_id):
    from .practice_schools import require
    require(school)
    code=resolve_school(school);b,r,digest=configuration();bp=next(x for x in b['blueprints']if x['school_code']==code);rubric=next(x for x in r['rubrics']if x['school_code']==code)
    from . import cdnc_assembly,cdnc_semantics
    infos=candidate_infos(db,student_id)
    usage={r[0]+'|'+r[1]+'|'+r[2]:r[3]for r in db.execute("SELECT c.question_type,c.practice_level,c.sub_topic_code,count(*) FROM school_exam_attempts a,json_each(a.snapshot,'$.questions') j JOIN cdnc_question_versions_v1 c ON c.version_id=json_extract(j.value,'$.sourceVersionId') WHERE a.id IN(SELECT id FROM school_exam_attempts WHERE student_id=?AND json_extract(snapshot,'$.blueprint.school_code')=? ORDER BY created_at DESC,id DESC LIMIT 10) GROUP BY c.question_type,c.practice_level,c.sub_topic_code",(student_id,code))}
    from . import signup_trials,signup_trial_pool
    trial=signup_trials.current(db,student_id)
    if signup_trial_pool.is_fixed(trial):
        vids=signup_trial_pool.school_selection(db,code)
        from .learning_identity import fresh_versions
        if len(fresh_versions(db,student_id,vids,allow_signup_trial=True))!=len(vids):raise api.APIError('Bộ đề dùng thử đã được cấp trước đó. Em có thể mở lại trong lịch sử.',409)
        if len(vids)!=len(bp['slots']):raise api.APIError('Bộ dùng thử không khớp ma trận trường. Chưa trừ lượt.',409)
        selected={s['pos']:vid for s,vid in zip(bp['slots'],vids)};assembly={'mode':'fixed-signup-trial','revision':signup_trial_pool.revision()}
    else:
        from .school_paper_pool import pick
        semantic=cdnc_semantics.records(db,grade=5)
        pooled=pick(db,bp,infos,semantic,usage=usage)
        if pooled is not None:selected,assembly=pooled
        else:
            selected,assembly=cdnc_assembly.allocate(bp,infos,semantic,usage=usage)
            assembly['mode']='dynamic'
    if selected is None:raise api.APIError('Chưa đủ câu phù hợp để tạo trọn đề của trường này. Chưa trừ lượt; em có thể chọn nội dung luyện tập khác.',409)
    rules={x['rule_id']:x for x in rubric['scoring_rules']};questions=[]
    from .school_read import Sources
    source=Sources(db,list(selected.values()),True)if db.in_transaction else None
    for slot in bp['slots']:
        rule=rules.get(slot['rule_id'])
        if not rule or rule['type']!=slot['type']or rule['part_id']!=slot['part_id']:raise api.APIError('Ma trận đề cần được kiểm tra lại. Chưa trừ lượt.',503)
        q=school_question(db,selected[slot['pos']],slot['pos'],rule['points_per_question'],rule,_source=source);q.update(slotId=slot['slot_id'],ruleId=rule['rule_id']);questions.append(q)
    name=require(code)[3]
    return {'id':'cdnc-'+code.lower()+'-'+secrets.token_hex(8),'title':'Đề luyện '+name,'kind':'simulation','year':None,'school':SLUGS[code],'schoolName':name,'duration':bp['duration_minutes'],'questions':questions,'pages':[],'review':'','presentation':{'version':'cdnc-response-v1','sourceIds':[q['id']for q in questions]},'cdncBank':True,'practiceWallet':'exam_school','source':{'kind':'assembled-practice','originalQuestionCount':len(questions),'blueprintHash':digest},'blueprint':copy.deepcopy(bp),'rubric':copy.deepcopy(rubric),'maxScore':rubric['max_score'],'assemblyPolicy':assembly}


def start(db,session,body,*,prepared=None,defer_view=False):
    from .school_exams import owned,visible
    body=dict(body);confirmation=body.pop('walletConfirmation',None)
    if set(body)!={'school','requestKey'}or not isinstance(body['school'],str)or not isinstance(body['requestKey'],str)or not re.fullmatch(r'[\w-]{8,80}',body['requestKey']):raise api.APIError('Yêu cầu tạo đề không hợp lệ.')
    sid=session['student_id'];code=resolve_school(body['school']);key=body['requestKey']
    prior=db.execute('SELECT a.* FROM school_exam_attempts a JOIN school_exam_requests k ON k.attempt_id=a.id WHERE k.student_id=?AND k.request_key=?',(sid,key)).fetchone()
    if prior:
        p=json.loads(prior['snapshot'])
        if not p.get('cdncBank')or p['school']!=SLUGS[code]:raise api.APIError('Mã yêu cầu đã dùng cho đề khác.',409)
        return {'attemptId':prior['id']}if defer_view else {'exam':visible(prior,db)}
    from .practice_schools import require
    require(code)
    from .signup_trials import current
    trial=current(db,sid)
    from .signup_trial_pool import is_fixed
    if trial and not is_fixed(trial):raise api.APIError('Đề dùng lượt tặng cần lấy từ kho dùng thử riêng. Em hãy mở mục Luyện tập.',403)
    if trial:
        from .signup_trials import check
        check(db,sid,'exam_school',1)
    from .learning_update import membership
    if membership(db,session)=='Free':raise api.APIError('Đề C2 CLC dành cho gói VIP trở lên.',403)
    if db.execute('SELECT count(*)FROM school_exam_attempts WHERE student_id=?AND created_at>?',(sid,api.stamp(api.now()-timedelta(hours=1)))).fetchone()[0]>=20:raise api.APIError('Em hãy tiếp tục đề đang làm.',429)
    from .practice_wallet_quote import check as check_confirmation
    check_confirmation(db,session,'school-exams/bank-start',body,confirmation)
    if prepared is not None:
        from .school_preparation import PreparationChanged,revision,history_revision,trial_revision
        if tuple(prepared['source'])!=revision(db)or prepared['history']!=history_revision(db,sid)or prepared['trial']!=trial_revision():raise PreparationChanged()
        p=prepared['paper']
        if p['school']!=SLUGS[code]or p['source']['blueprintHash']!=configuration()[2]:raise PreparationChanged()
    else:p=build(db,code,sid)
    from .member_exports import debit
    if not trial:debit(db,sid,'exam_school','school:'+key,1)
    identity=secrets.token_hex(16);now=api.now();due=api.stamp(now+timedelta(minutes=p['duration']))
    db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at)VALUES(?,?,?,?,?,?,?,?)',(identity,sid,key,p['id'],api.packed(p),api.packed(['']*len(p['questions'])),api.stamp(now),due))
    from .practice_sessions import register
    register(db,'school',identity,sid,due,p['duration']*60000)
    db.execute('INSERT INTO school_exam_requests VALUES(?,?,?)',(sid,key,identity))
    if trial:
        from .signup_trials import issue_school
        issue_school(db,sid,key,identity)
    return {'attemptId':identity}if defer_view else {'exam':visible(owned(db,sid,identity),db)}
