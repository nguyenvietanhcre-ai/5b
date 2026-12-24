"""Local pilot: source-pinned official papers and curated school-profile forms."""
import json,re,secrets,hashlib,os
from pathlib import Path
from fractions import Fraction
from datetime import timedelta
from functools import lru_cache
from . import platform_api as api
from . import school_catalogue as catalogue, school_essay_uploads as uploads
from .school_catalogue import source_completeness as completeness
D=Path(__file__).with_name('school-exam-data')
@lru_cache(maxsize=1)
def papers():
    source=D/'papers.json'
    if not source.exists():source=D/'catalogue-all.json'
    return json.loads(source.read_text(encoding='utf-8'))
def paper(identity):
    for p in papers():
        if p['id']==identity:return p
    raise api.APIError('Đề chưa được mở.',404)
def norm(value):
    value=value.strip().replace(',','.').replace(' ','')
    if re.fullmatch(r'[+-]?(?:[0-9]{1,30}(?:\.[0-9]{1,20})?|[0-9]{1,30}/[+-]?[0-9]{1,30})',value):
        try:return Fraction(value)
        except (ValueError,ZeroDivisionError):pass
    return value.casefold()
def owned(db,sid,id):
    r=db.execute('SELECT * FROM school_exam_attempts WHERE id=? AND student_id=?',(id,sid)).fetchone()
    if not r:raise api.APIError('Không tìm thấy bài của em.',404)
    return r
def pinned_file(p,name):
    raw=(D/name).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=p.get('fileHashes',{}).get(name):raise api.APIError('Tệp của phiên bản đề này cần được khôi phục; chưa thể tải bản khác thay thế.',503)
    return raw
def visible(row,db=None,*,_score_only=False):
    if os.environ.get('MAM_TOAN_SCHOOL_READ_V1')!='1':return _visible_legacy(row,db)
    from .school_read import RenderScope
    paper=json.loads(row['snapshot']);identities=[q['sourceVersionId']for q in paper['questions']if q.get('sourceVersionId')]if paper.get('cdncBank')else[]
    if not _score_only and len(identities)<2:return _visible_legacy(row,db,_paper=paper)
    guard={}
    with RenderScope(db,identities,bool(row['submitted_at']))as scope:
        value=_visible_legacy(row,db,_paper=paper,_source=scope.reader,_score_only=_score_only,_guard=guard)
    if scope.changed(row,paper,guard):return _visible_legacy(row,db,_score_only=_score_only)
    return value


def _visible_legacy(row,db=None,*,_paper=None,_source=None,_score_only=False,_guard=None):
    from .solution_presentation import without_retry, clean_text
    p=_paper if _paper is not None else json.loads(row['snapshot']);submitted=bool(row['submitted_at']);answers=json.loads(row['answers'])
    result={k:p.get(k) for k in ('id','title','kind','year','duration','pages','review','profile','source','presentation')}
    result.update(attemptId=row['id'],revision=row['revision'],answers=answers,submitted=submitted,dueAt=row['due_at'])
    result.update(completeness(p))
    cursor=db.execute('SELECT position FROM school_exam_cursors WHERE attempt_id=?',(row['id'],)).fetchone() if db is not None else None
    result['index']=cursor[0] if cursor else 0
    attachments=uploads.metadata(db,row['id']) if db is not None else []
    from .practice_assessment import school_paper,free_school_paper,school_submission_policy
    p=school_submission_policy(db,row)
    from .practice_ai import eligible as grading_eligible
    grading_allowed=db is not None and grading_eligible(db,'school',row['id'],row['student_id'])
    if not submitted:
        from .practice_ai import member_eligible
        grading_allowed=grading_allowed and member_eligible(db,row['student_id'])
    if _guard is not None:_guard['grading_allowed']=grading_allowed
    if not submitted or p.get('choicePresentation'):p=catalogue.restore_choices(p)
    if grading_allowed:p=school_paper(p,writing_only=not submitted or bool(p.get('aiWritingOnly')))
    else:
        from .matrix_scoring import apply
        from .practice_assessment import metadata
        p=free_school_paper(p)
        for q in p['questions']:q['assessment']=metadata(q)
        p=apply(p)
    result['scorePolicy']=p['scorePolicy']
    qs=[];correct=0;graded=0
    expected=['5','15011','4','864','2/7','15','20','30']
    for i,q in enumerate(p['questions']):
        mode=q.get('responseMode') or ('essay' if p['kind']=='official' and i>=8 else 'choice' if q.get('options') else 'typed')
        item={'id':q.get('id',p['id']+'-legacy-'+str(i+1)),'revision':q.get('revision',1),'label':q['label'],'options':q.get('options',[]),'problem':q['problem'],
              'assessment':q.get('assessment',{}),
              'prompt':q.get('prompt',[{'type':'text','text':q['problem']}]),'responseMode':mode,
              'attachments':[a for a in attachments if a['position']==i],
              'unit':q.get('unit') or (['tấn','cm³','cm','cm²','','phút','viên bi đỏ','m'][i] if p['id']=='cg-2025' and i<8 else ''),
              'sourceImages':[b['name'] for b in q.get('prompt',[]) if b['type']=='source-image'],
              'sourceStatus':q.get('status','solved'),'missingSource':q.get('source',{}).get('missingSource',False),'sourceNote':q.get('source',{}).get('sourceNote',''),'questionClarification':q.get('source',{}).get('userClarification',''),'editorialNote':q.get('source',{}).get('editorialCorrection','')}
        if q.get('nativeSource')and not _score_only:item.update(nativePrompt=q['nativePrompt'],nativeDiagrams=q.get('nativeDiagrams',[]),nativeSource=q['nativeSource'])
        if q.get('writingOnly'):item['writingOnly']=True
        if q.get('responseMode')=='choice'and answers[i]and answers[i]not in q.get('options',[]):
            legacy=catalogue.response_values({**q,'answerFields':q.get('legacyAnswerFields')},answers[i])
            item['legacyAnswerDisplay']=' · '.join(str(v)for v in (legacy or {}).values())or answers[i]
        if q.get('answerFields') is not None:
            item.update(originalLabel=q['originalLabel'],originalPosition=q['originalPosition'],difficulty=q['difficulty'],difficultyLabel=q['difficultyLabel'],section=q['section'],requiresExplanation=q['requiresExplanation'],answerInstruction=q['answerInstruction'],answerValues=catalogue.response_values(q,answers[i]),answerFields=[{k:f[k] for k in ('id','label','kind','unit')} for f in q['answerFields']])
        if q.get('sourceVersionId') and p.get('cdncBank'):
            from .cdnc_bank import annotate
            explanation_fields=[f for f in item.get('answerFields',[])if f['kind']=='explanation']
            if _score_only:
                if _source is not None:_source.verify(q['sourceVersionId'])
                else:
                    from .school_read import verify_legacy
                    verify_legacy(db,q['sourceVersionId'],submitted)
            else:
                if _source is None:annotate(db,q['sourceVersionId'],item,submitted=submitted)
                else:annotate(db,q['sourceVersionId'],item,submitted=submitted,_source=_source)
            if not _score_only and item.get('answerFields')is not None:item['answerFields'].extend(explanation_fields)
            item['responseMode']=mode
            item['isBankQuestion']=True
            item['canSubmitExplanation']=bool(mode=='essay'and grading_eligible(db,'school',row['id'],row['student_id']))
        if submitted:
            auto=mode!='essay' and q.get('grading',{}).get('mode')!='manual'
            if q.get('answerFields') is not None or mode=='choice':ok,details=catalogue.response_result(q,answers[i]);item['answerChecks']=details
            else:
                value=q['grading'].get('expected') if q.get('grading') else q['answer'] if p['kind']=='simulation' else expected[i] if i<8 else None
                ok=norm(answers[i])==norm(value) if auto else None
            if mode=='essay'and grading_eligible(db,'school',row['id'],row['student_id']):
                from .practice_assessment import school_answer_state
                direct,text=school_answer_state(q,answers[i])
                if direct or not text and not item['attachments']:ok=direct;auto=True
            correct+=int(ok is True);graded+=int(auto)
            if _score_only:item.update(correct=ok)
            else:item.update(correct=ok,answer=q['answer'],method=clean_text(q['method']),steps=[part for step in without_retry(q['steps']) for part in __import__('backend.solution_presentation',fromlist=['lines']).lines(step)],rationales=q.get('rationales',[]))
        qs.append(item)
    result['questions']=qs
    if submitted:result.update(correct=correct,graded=graded,ungraded=len(qs)-graded)
    if submitted and p.get('cdncBank')and any(q.get('scoringRule')for q in p['questions']):
        from .cdnc_variants import school_points
        earned=[school_points(q,a)for q,a in zip(p['questions'],answers)]
        for item,value in zip(qs,earned):item['earnedPoints']=str(value)if value is not None else None
        result.update(score=float(sum(v for v in earned if v is not None)),maxScore=p['maxScore'],scorePending=any(v is None for v in earned))
    if submitted:
        from .matrix_scoring import total
        result['weightedScore']=total(qs)
    if not grading_allowed:
        # Use source/matrix weights for the score while preserving the Free
        # question DTO and its original non-AI input policy.
        for item in qs:item['assessment']={}
    from .practice_sessions import projection
    if db is not None:result.update(projection(db,'school',row['id']))
    if result.get('runState')=='running':
        from datetime import datetime,timezone
        result['dueAt']=datetime.fromtimestamp((result['serverTime']+result['remainingMs'])/1000,timezone.utc).isoformat().replace('+00:00','Z')
    if db is not None and submitted:
        from .practice_ai import attach
        attach(db,'school',row['id'],result,student_id=row['student_id'])
    from .official_paper_access import summary_only,restrict
    needs_summary=bool(submitted and summary_only(db,row['student_id'],p))
    if _guard is not None:_guard['summary_only']=needs_summary
    if needs_summary:
        for item in result['questions']:restrict(item)
        result['solutionMode']='summary'
    if submitted:
        from .practice_review import school_score,school_root
        result.update(reviewScore=school_score(result),canRetake=True,rootExamId=school_root(db,row['id']) if db is not None else row['id'])
    return result
def dispatch(handler,db,session,method,path,body):
    if getattr(handler.server,'native_python_backend',False) is not True:raise api.APIError('Không tìm thấy.',404)
    from .system_settings import require_feature
    require_feature(db,'practice_open')
    sid=session['student_id']
    if not sid:raise api.APIError('Hãy chọn hồ sơ con.',403)
    from .learning_update import membership
    grade,_=api.ensure_grade(db,sid,session['birth_year'])
    base='/api/v1/school-exams'
    match=re.fullmatch(base+r'/attempts/([a-f0-9]{32})/retake',path)
    if match and method=='POST':
        from .practice_review import school_retake
        return school_retake(db,session,match[1],body)
    match=re.fullmatch(base+r'/attempts/([a-f0-9]{32})/retake',path)
    if match and method=='POST':
        from .practice_review import school_retake
        return school_retake(db,session,match[1],body)
    if path==base+'/bank-status' and method=='GET':
        if grade!=5:raise api.APIError('Đề theo trường dành cho khối 5.',403)
        from .cdnc_school import status
        return status(db,sid)
    if path==base+'/bank-start' and method=='POST':
        if grade!=5:raise api.APIError('Đề theo trường dành cho khối 5.',403)
        from .cdnc_school import start
        return start(db,session,body)
    if method=='GET' and path==base:
        schools={}
        for p in catalogue.load(db):
            if p['kind']!='official':continue
            s=schools.setdefault(p['school'],{'id':p['school'],'name':p.get('schoolName','THCS Cầu Giấy'),'years':[],'notices':{},'availability':{}})
            if p['year'] not in s['years']:s['years'].append(p['year'])
            if p.get('review'):s['notices'].setdefault(str(p['year']),[]).append(p['review'])
            info=completeness(p);year=str(p['year']);available=s['availability'].get(year)
            if available is None or info['completeSource'] or (info['exportableSource'] and not available['exportableSource']):s['availability'][year]=info
        for s in schools.values():s['years'].sort(reverse=True)
        from .practice_ai import history_states
        from .history_projection import latest_owned
        ai_history=history_states(db,sid,'school')
        from .practice_schools import project
        return {'schools':project(list(schools.values())),
          'profile':json.loads((D/'profile.json').read_text(encoding='utf-8')),
          'history':[{'id':r['id'],'title':json.loads(r['snapshot'])['title'],'submitted':bool(r['submitted_at']),**ai_history.get(r['id'],{})} for r in db.execute('SELECT * FROM school_exam_attempts WHERE id IN(SELECT id FROM('+latest_owned('school')+') WHERE ordinal=1) ORDER BY created_at DESC,rowid DESC LIMIT 30',(sid,))]}
    m=re.fullmatch(base+r'/attempts/([a-f0-9]{32})/media/([a-z0-9-]+\.png)',path)
    if m and method=='GET':
        p=json.loads(owned(db,sid,m[1])['snapshot'])
        if m[2] not in p['pages']:raise api.APIError('Không tìm thấy.',404)
        return {'_binary':pinned_file(p,m[2]),'contentType':'image/png','disposition':'inline'}
    if method=='POST' and path==base+'/start':
        body=dict(body);confirmation=body.pop('walletConfirmation',None)
        if set(body)!={'school','kind','year','requestKey'} or not isinstance(body['school'],str) or body['kind'] not in ('official','simulation') or not isinstance(body['requestKey'],str) or not re.fullmatch(r'[\w-]{8,80}',body['requestKey']):raise api.APIError('Yêu cầu không hợp lệ.')
        if body['kind']!='official' and grade!=5:raise api.APIError('Đề theo trường dành cho khối 5.',403)
        key=body['requestKey'];r=db.execute('SELECT a.* FROM school_exam_attempts a JOIN school_exam_requests k ON k.attempt_id=a.id WHERE k.student_id=? AND k.request_key=?',(sid,key)).fetchone()
        if r:
            old=json.loads(r['snapshot'])
            from .practice_schools import find
            former=find(old.get('school','cau-giay'));requested=find(body['school'])
            same=former[0]==requested[0]if former and requested else old.get('school','cau-giay')==body['school']
            if old['kind']!=body['kind'] or old['year']!=body['year'] or not same:raise api.APIError('Yêu cầu đã dùng cho đề khác.',409)
            return {'exam':visible(r,db)}
        from .practice_schools import require
        scope=require(body['school']);body['school']=scope[1]
        from .signup_trials import current
        if body['kind']!='official' and current(db,sid):raise api.APIError('Ưu đãi tài khoản mới chỉ xuất đề từ kho dùng thử tại mục Luyện tập.',403)
        if body['kind']!='official' and membership(db,session)=='Free':raise api.APIError('Đề C2 CLC dành cho gói VIP trở lên.',403)
        if (body['kind']=='official' and type(body['year']) is not int) or (body['kind']=='simulation' and body['year'] is not None):raise api.APIError('Năm chưa có đề chính thức được mở.',404)
        candidates=[p for p in catalogue.load(db) if p['kind']==body['kind'] and p['school']==body['school'] and p['year']==body['year']]
        if not candidates:raise api.APIError('Năm chưa có đề chính thức được mở.',404)
        complete=[p for p in candidates if completeness(p)['exportableSource']]
        if not complete:raise api.APIError('Chưa thể xuất đề đầy đủ. '+completeness(candidates[0])['sourceCompletenessNote'],409)
        candidates=complete
        if db.execute('SELECT count(*) FROM school_exam_attempts WHERE student_id=? AND created_at>?',(sid,api.stamp(api.now()-timedelta(hours=1)))).fetchone()[0]>=20:raise api.APIError('Hãy tiếp tục đề đang làm.',429)
        pending=db.execute('SELECT * FROM school_exam_attempts WHERE student_id=? AND submitted_at IS NULL ORDER BY created_at DESC',(sid,)).fetchall()
        for r in pending:
            previous=json.loads(r['snapshot'])
            if previous['kind']==body['kind'] and previous.get('school','cau-giay')==body['school'] and previous['year']==body['year'] and completeness(previous)['exportableSource'] and previous.get('presentation',{}).get('version')==catalogue.presentation_version():
                db.execute('INSERT INTO school_exam_requests VALUES (?,?,?)',(sid,key,r['id']))
                return {'exam':visible(r,db)}
        last=db.execute('SELECT paper_id FROM school_exam_attempts WHERE student_id=? AND paper_id IN ('+','.join('?' for p in candidates)+') ORDER BY created_at DESC,id DESC LIMIT 1',(sid,*[p['id'] for p in candidates])).fetchone()
        fresh=[p for p in candidates if not last or p['id']!=last[0]]
        p=catalogue.learning_paper(secrets.choice(fresh or candidates));identity=secrets.token_hex(16);start=api.now()
        p['schoolName']=scope[3]
        from .member_exports import debit
        wallet=None if body['kind']=='official' else 'exam_school'
        if wallet:debit(db,sid,wallet,'school:'+key,1)
        p['practiceWallet']=wallet
        if wallet:
            from .practice_assessment import school_paper
            p=school_paper(p)
        p['title']=('Đề chính thức' if body['kind']=='official' else 'Luyện trường')+' - '+p.get('schoolName',p['school'])+(' - '+str(p['year']) if body['kind']=='official' else '')+' - '+p['id']+'-'+identity[:6].upper()
        db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at) VALUES (?,?,?,?,?,?,?,?)',(identity,sid,key,p['id'],api.packed(p),api.packed(['']*len(p['questions'])),api.stamp(start),api.stamp(start+timedelta(minutes=p['duration']))))
        from .practice_sessions import register
        register(db,'school',identity,sid,api.stamp(start+timedelta(minutes=p['duration'])),p['duration']*60000)
        db.execute('INSERT INTO school_exam_requests VALUES (?,?,?)',(sid,key,identity))
        return {'exam':visible(owned(db,sid,identity),db)}
    m=re.fullmatch(base+r'/attempts/([a-f0-9]{32})(?:/attachments(?:/([a-f0-9]{32})(/remove)?)?)',path)
    if m:
        r=owned(db,sid,m[1])
        if method=='GET' and m[2] and not m[3]:return uploads.file(db,r,m[2])
        if method=='POST' and not m[2]:uploads.upload(db,r,body)
        elif method=='POST' and m[2] and m[3]:uploads.remove(db,r,m[2],body)
        else:raise api.APIError('Phương thức không hợp lệ.',405)
        return {'exam':visible(owned(db,sid,r['id']),db)}
    m=re.fullmatch(base+r'/attempts/([a-f0-9]{32})(?:/(save|submit|pdf|pdf-solutions|answers|cursor|scratch))?',path)
    if not m:raise api.APIError('Không tìm thấy.',404)
    r=owned(db,sid,m[1]);action=m[2]
    if grade!=5 and json.loads(r['snapshot'])['kind']!='official':raise api.APIError('Đề theo trường dành cho khối 5.',403)
    if method=='GET' and not action:return {'exam':visible(r,db)}
    if action=='scratch':
        from .school_scratchpads import access
        return access(db,r,handler,method,body)
    if method=='POST' and action=='cursor':
        if set(body)!={'position'} or type(body['position']) is not int or not 0<=body['position']<len(json.loads(r['snapshot'])['questions']):raise api.APIError('Câu hỏi không hợp lệ.')
        db.execute('INSERT INTO school_exam_cursors VALUES (?,?) ON CONFLICT(attempt_id) DO UPDATE SET position=excluded.position',(r['id'],body['position']))
        return {'index':body['position']}
    if method=='GET' and action in ('pdf','pdf-solutions'):
        p=json.loads(r['snapshot']);suffix='-solutions' if action=='pdf-solutions' else ''
        if not completeness(p)['exportableSource']:raise api.APIError('Bài này lưu theo bản nguồn chưa đủ câu. Hãy chọn lại Trường → Năm để mở bản đầy đủ; bài làm cũ vẫn được giữ.',409)
        from .school_solution_pdf import render_common
        from .official_paper_access import summary_only
        raw=render_common(p,lambda name:pinned_file(p,name),include_solutions=bool(suffix),summary_only=summary_only(db,sid,p))
        return {'_binary':raw,'contentType':'application/pdf','disposition':'attachment; filename="5BMath-'+p['id']+suffix+'.pdf"'}
    if method=='POST' and action=='answers':
        if set(body)!={'position','answer','revision'} or type(body['position']) is not int or not isinstance(body['answer'],str):raise api.APIError('Câu hỏi không hợp lệ.')
        position=body['position'];p=json.loads(r['snapshot']);answers=json.loads(r['answers'])
        if not 0<=position<len(answers):raise api.APIError('Câu hỏi không hợp lệ.')
        if p['kind']=='official' and not p['questions'][position].get('grading') and position==1 and body['answer'].strip().upper()=='A':body={**body,'answer':'15011'}
        answers[position]=body['answer'];body={'answers':answers,'revision':body['revision']};action='save'
    if method=='POST' and action in ('save','submit'):
        if set(body)!={'answers','revision'} or type(body['revision']) is not int or not isinstance(body['answers'],list):raise api.APIError('Dữ liệu bài làm không hợp lệ.')
        from .practice_assessment import school_paper,free_school_paper
        from .practice_ai import eligible as grading_eligible
        raw=json.loads(r['snapshot']);raw=catalogue.restore_choices(raw)if not r['submitted_at']or raw.get('choicePresentation')else raw
        from .practice_ai import member_eligible
        writing_allowed=grading_eligible(db,'school',r['id'],sid)and member_eligible(db,sid)
        p=school_paper(raw,writing_only=not r['submitted_at']or bool(raw.get('aiWritingOnly'))) if writing_allowed else free_school_paper(raw);answers=body['answers']
        if len(answers)!=len(p['questions']) or any(not isinstance(a,str) or len(a)>(catalogue.response_limit(q) if q.get('answerFields') is not None else 20000 if q.get('responseMode')=='essay' or p['kind']=='official' and i>=8 else 2000) for i,(a,q) in enumerate(zip(answers,p['questions']))):raise api.APIError('Đáp án quá dài hoặc thiếu câu.')
        for i,(a,q) in enumerate(zip(answers,p['questions'])):
            if q.get('answerFields') is not None:catalogue.response_values(q,a)
            if q.get('options') and a and a not in q['options']and not(q.get('legacyAnswerFields')and a==json.loads(r['answers'])[i]):raise api.APIError('Phương án không hợp lệ.')
        if r['submitted_at']:
            if action=='submit' and json.loads(r['answers'])==answers:return {'exam':visible(r,db)}
            raise api.APIError('Bài đã nộp.',409)
        if body['revision']!=r['revision']:raise api.APIError('Bài được sửa ở cửa sổ khác. Hãy tải lại trước khi sửa tiếp.',409)
        from .practice_sessions import expired,finish
        if action=='submit' or expired(db,'school',r['id'],r['due_at']):
            db.execute('INSERT OR IGNORE INTO school_submission_policy_v1 VALUES(?,?,1,?)',(r['id'],int(writing_allowed),api.stamp()))
        if expired(db,'school',r['id'],r['due_at']):
            # Preserve last saved answers, close without accepting late edits.
            db.execute('UPDATE school_exam_attempts SET submitted_at=?,revision=revision+1 WHERE id=?',(api.stamp(),r['id']))
        else:
            saved=db.execute('UPDATE school_exam_attempts SET answers=?,revision=revision+1,submitted_at=? WHERE id=? AND revision=? AND submitted_at IS NULL',(api.packed(answers),api.stamp() if action=='submit' else None,r['id'],body['revision']))
            if saved.rowcount!=1:raise api.APIError('Bài đã được thay đổi. Hãy tải lại.',409)
        if action=='submit' or owned(db,sid,r['id'])['submitted_at']:
            finish(db,'school',r['id'])
            from .practice_ai import school_enqueue
            school_enqueue(db,owned(db,sid,r['id']))
        return {'exam':visible(owned(db,sid,r['id']),db)}
    raise api.APIError('Phương thức không hợp lệ.',405)
