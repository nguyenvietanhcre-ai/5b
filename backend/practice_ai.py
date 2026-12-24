"""Durable per-question AI feedback. Network work never holds the learning writer."""
from .schema_capabilities import schema_probe
import hashlib,json,re,secrets,threading,time
from pathlib import Path
from decimal import Decimal
from . import platform_api as api,practice_assessment as assessment,ai_provider as provider,ai_runtime

ERRORS={
 'input_image':('Đọc ảnh','Ảnh bài làm chưa đọc được. Em hãy dùng JPG/PNG/WebP rõ nét, chụp đủ bài và đúng chiều.','student'),
 'input_pdf':('Đọc tệp','PDF này chưa có chữ nhận diện được. Em hãy tải ảnh JPG/PNG rõ nét thay cho PDF.','student'),
 'reference':('Đối chiếu đề','Câu này chưa có lời giải hoặc dữ kiện đủ chắc để AI chấm. Bài đã lưu; cần giáo viên kiểm tra nguồn.','teacher'),
 'permission':('Quyền chấm AI','Hồ sơ chưa có quyền chấm AI đang còn hiệu lực. Em vẫn xem được phần đã chấm tự động.','admin'),
 'budget':('Hạn mức AI','Đã đạt hạn mức chấm AI của hệ thống. Bài đã lưu; hãy báo giáo viên hoặc quản trị viên.','admin'),
 'unavailable':('Kết nối AI','Dịch vụ AI chưa được cấu hình hoặc chưa sẵn sàng. Bài đã lưu; quản trị viên cần kiểm tra.','admin'),
 'api_quota_exhausted':('Dịch vụ AI','Dịch vụ AI đã hết số dư hoặc hạn mức. Em không cần sửa bài; hãy báo giáo viên.','admin'),
 'api_rate_limited':('Kết nối AI','Dịch vụ AI đang bận. Bài đã lưu; em có thể chủ động yêu cầu thử lại sau.','retry'),
 'api_authentication_failed':('Dịch vụ AI','Cấu hình kết nối AI cần được quản trị viên kiểm tra. Em không cần sửa bài.','admin'),
 'provider_error':('Chấm bài','AI chưa trả kết quả hợp lệ. Bài đã lưu. Nếu thử lại, hệ thống sẽ tạo một lượt chấm mới.','retry'),
 'interrupted':('Chấm bài','Lượt chấm bị gián đoạn, chưa xác định được kết quả. Bài đã lưu; không tự gọi lặp.','retry'),
 'needs_review':('Đối chiếu bài làm','AI chưa hiểu rõ phần trình bày. Xem các tiêu chí cần kiểm tra bên dưới; giáo viên cần đối chiếu, chưa tính điểm sai.','teacher'),
}

def wallet_condition(kind,alias='a'):
 if kind=='main':
  ordinary=f"EXISTS(SELECT 1 FROM entitlement_issues_v1 i WHERE i.student_id={alias}.student_id AND {alias}.request_key='member:'||i.request_key AND CAST(json_extract(i.payload_json,'$.examId')AS INTEGER)={alias}.exam_id AND i.kind IN('question_advanced','question_thinking','exam_general') AND EXISTS(SELECT 1 FROM entitlement_spends_v1 s WHERE s.student_id=i.student_id AND s.kind=i.kind AND s.request_key='export:'||i.request_key AND s.quantity>0))"
  trial=f"EXISTS(SELECT 1 FROM signup_trial_issues_v1 t WHERE t.student_id={alias}.student_id AND t.exam_id={alias}.exam_id AND {alias}.request_key='member:'||t.request_key AND t.quantity>0)"
  base='('+ordinary+' OR '+trial+')'
  origin=base.replace(alias+'.','origin.')
  return '('+base+f" OR EXISTS(SELECT 1 FROM study_retakes r JOIN exam_attempts origin ON origin.exam_id=r.root_exam_id AND origin.student_id={alias}.student_id WHERE r.exam_id={alias}.exam_id AND "+origin+'))'
 if kind=='school':
  base=f"json_extract({alias}.snapshot,'$.kind')='simulation' AND json_extract({alias}.snapshot,'$.practiceWallet')='exam_school' AND EXISTS(SELECT 1 FROM entitlement_spends_v1 s WHERE s.student_id={alias}.student_id AND s.kind='exam_school' AND s.request_key='school:'||{alias}.request_key AND s.quantity>0)"
  origin=base.replace(alias+'.','origin.')
  return '('+base+f" OR EXISTS(SELECT 1 FROM school_exam_retakes_v1 r JOIN school_exam_attempts origin ON origin.id=r.root_id AND origin.student_id={alias}.student_id WHERE r.attempt_id={alias}.id AND ("+origin+')))'
 return '0'

def wallet_eligible(db,kind,attempt,sid):
 table='exam_attempts' if kind=='main' else 'school_exam_attempts' if kind=='school' else None
 return bool(table and db.execute('SELECT 1 FROM '+table+' a WHERE a.id=? AND a.student_id=? AND ('+wallet_condition(kind)+')',(attempt,sid)).fetchone())

def official_condition(alias='a'):
 return ("json_extract("+alias+".snapshot,'$.kind')='official' AND EXISTS(SELECT 1 FROM school_paper_versions p WHERE p.paper_key="+alias+".paper_id AND p.kind='official')")

def eligibility_condition(kind,official=False,alias='a'):
 base=wallet_condition(kind,alias)
 return '('+base+' OR ('+official_condition(alias)+'))'if kind=='school'and official else base

def eligible(db,kind,attempt,sid):
 if wallet_eligible(db,kind,attempt,sid):return True
 if kind!='school' or not member_eligible(db,sid):return False
 return bool(db.execute('SELECT 1 FROM school_exam_attempts a WHERE a.id=? AND a.student_id=? AND ('+official_condition()+')',(attempt,sid)).fetchone())

def has_work(answer):
 try:value=json.loads(answer)
 except(ValueError,TypeError):return bool(str(answer or '').strip())
 return any(str(v or '').strip()for v in value.values())if isinstance(value,dict)else bool(str(answer or '').strip())

def queued_wallet_condition():
 return "("+" OR ".join("(j.provider='"+kind+"' AND EXISTS(SELECT 1 FROM "+table+" a WHERE a.id=j.attempt_id AND a.student_id=j.student_id AND ("+wallet_condition(kind)+")))"for kind,table in [('main','exam_attempts'),('school','school_exam_attempts')])+")"

def available(db):return bool(schema_probe(db,'practice_ai_jobs').fetchone())
def error(code):
 stage,message,action=ERRORS.get(code,ERRORS['provider_error'])
 return {'code':code,'stage':stage,'message':message,'action':action}
def jobs(db,kind,attempt):
 if not available(db):return []
 return db.execute('SELECT * FROM practice_ai_jobs WHERE provider=? AND attempt_id=? AND generation=(SELECT max(generation) FROM practice_ai_jobs j WHERE j.provider=practice_ai_jobs.provider AND j.attempt_id=practice_ai_jobs.attempt_id AND j.position=practice_ai_jobs.position) ORDER BY position',(kind,str(attempt))).fetchall()

def history_states(db,sid,kind,attempts=None):
 if not available(db) or attempts==[]:return {}
 table='exam_attempts'if kind=='main'else'school_exam_attempts';exam='a.exam_id'if kind=='main'else'NULL'
 condition=eligibility_condition(kind,kind=='school'and member_eligible(db,sid))
 if attempts is not None:
  # One owned point lookup per selected display id, then only its AI jobs.
  # Starting at the owner's jobs can scan every older result before filtering.
  if kind=='main':
   # Preserve the same member: prefix predicate while using the existing
   # UNIQUE(student_id,request_key) issue/trial indexes for this page only.
   for alias in('a','origin'):
    for issue in('i','t'):
     condition=condition.replace(alias+".request_key='member:'||"+issue+'.request_key',"substr("+alias+".request_key,1,7)='member:' AND "+issue+'.request_key=substr('+alias+'.request_key,8)')
  display="a.exam_id=CAST(selected.value AS INTEGER)"if kind=='main'else'a.id=selected.value'
  rows=db.execute('SELECT j.attempt_id,j.state,'+exam+' AS exam_id FROM json_each(?) selected CROSS JOIN '+table+' a ON '+display+' AND a.student_id=? CROSS JOIN practice_ai_jobs j ON j.provider=? AND j.attempt_id=CAST(a.id AS TEXT) AND j.student_id=a.student_id WHERE CASE WHEN j.id IS NOT NULL THEN ('+condition+')ELSE 0 END AND j.generation=(SELECT max(generation)FROM practice_ai_jobs x WHERE x.provider=j.provider AND x.attempt_id=j.attempt_id AND x.position=j.position)',(api.packed(attempts),sid,kind)).fetchall()
 else:
  rows=db.execute('SELECT j.attempt_id,j.state,'+exam+' AS exam_id FROM practice_ai_jobs j JOIN '+table+' a ON a.id=j.attempt_id AND a.student_id=j.student_id WHERE j.student_id=?AND j.provider=?AND ('+('a.exam_id'if kind=='main'else'j.attempt_id')+' IN(SELECT value FROM json_each(?)))AND ('+condition+')AND j.generation=(SELECT max(generation)FROM practice_ai_jobs x WHERE x.provider=j.provider AND x.attempt_id=j.attempt_id AND x.position=j.position)',(sid,kind,api.packed(attempts if attempts is not None else [r[0]for r in db.execute('SELECT '+('exam_id'if kind=='main'else'id')+' FROM '+table+' WHERE student_id=?',(sid,))]))).fetchall()
 groups={}
 for r in rows:groups.setdefault(str(r['exam_id'])if kind=='main'else r['attempt_id'],[]).append(r['state'])
 result={}
 for key,states in groups.items():
  pending=any(s in('queued','running')for s in states);complete=all(s=='done'for s in states)
  result[key]={'aiStatus':{'state':'grading'if pending else 'done'if complete else 'attention','label':('Đang chấm'if 'running'in states else 'Đang chờ chấm')if pending else 'Xem điểm tự luận'if complete else 'Có câu cần kiểm tra'},'score':None}
 return result
def view(row):
 result=json.loads(row['result_json'])if row['result_json']else None
 return {'id':row['id'],'position':row['position'],'questionId':row['question_id'],'state':row['state'],
         'label':'Đang chờ chấm'if row['state']=='queued'else 'Đang chấm'if row['state']=='running'else 'Cần xác nhận bản đọc'if row['state']=='confirm'else 'Đã chấm'if row['state']=='done'else 'Chưa thể chấm',
         'result':result,'error':json.loads(row['error_json'])if row['error_json']else None,
         'transcript':json.loads(row['transcript_json'])if row['transcript_json']else None,'generation':row['generation']}

def native_reference(question,lesson=None):
 """Build private grading context; never mutate a visible question object."""
 if not(question.get('nativeGroups')or question.get('gradingRule',{}).get('nativeGroups')):return question
 from .solution_presentation import plain
 q=dict(question);lesson=lesson or q.get('nativeLesson')or {}
 parts={part.get('key'):plain(part.get('blocks',[]))for part in lesson.get('sections',[])}
 detail=[parts['detail']]if parts.get('detail')else list(q.get('steps',[]))
 if parts.get('key'):detail=['Điểm mấu chốt: '+parts['key'],*detail]
 if detail:q['steps']=detail
 if parts.get('thinking'):q['method']=parts['thinking']
 images=[];seen=set()
 for role,source in (('prompt',q.get('nativeDiagrams',[])),('solution',q.get('nativeSolutionDiagrams',[]))):
  for image in source:
   if not isinstance(image,dict):images.append(image);continue
   image={**image,'dataUrl':image.get('dataUrl',image.get('src','')),'referenceRole':image.get('referenceRole',role)}
   identity=image['dataUrl']if isinstance(image['dataUrl'],str)and image['dataUrl']else image.get('sha256')
   if identity and identity in seen:continue
   if identity:seen.add(identity)
   images.append(image)
 q['nativeDiagrams']=images
 q.pop('nativeSolutionDiagrams',None)
 return q

def enqueue(db,kind,attempt,sid,questions,answers,files=None):
 if not available(db):return
 for pos,q in enumerate(questions):
  if q.get('responseMode')!='essay':continue
  if db.execute('SELECT 1 FROM practice_ai_jobs WHERE provider=? AND attempt_id=? AND position=?',(kind,str(attempt),pos)).fetchone():continue
  q=native_reference(q)
  answer=answers[pos]if isinstance(answers,list)else answers.get(str(q['id']),'')
  try:values=json.loads(answer)
  except(ValueError,TypeError):values=None
  if q.get('writingOnly')and kind=='school':answer=assessment.presentation_text(q,answer)
  elif isinstance(values,dict):answer='\n'.join(str(k)+': '+str(v)for k,v in values.items()if str(v).strip())
  images=[f['id']for f in files or [] if f['position']==pos]
  snapshot={'question':q,'assessment':q.get('assessment',assessment.metadata(q)),'files':images,'rubric':assessment.rubric(q)}
  stamp=api.stamp();identity=secrets.token_hex(16)
  db.execute('INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
             (identity,kind,str(attempt),sid,pos,str(q['id']),api.packed(snapshot),str(answer),'queued',stamp,stamp))

def member_eligible(db,sid):
 from .learning_update import membership
 row=db.execute("SELECT s.account_id FROM students s JOIN accounts a ON a.id=s.account_id WHERE s.id=? AND s.status='active' AND a.status='active'",(sid,)).fetchone()
 return bool(row and membership(db,row)!='Free')

def school_enqueue(db,row):
 if not eligible(db,'school',row['id'],row['student_id']):return
 if not member_eligible(db,row['student_id']):return
 from .school_essay_uploads import metadata
 p=assessment.school_paper(assessment.school_submission_policy(db,row));answers=json.loads(row['answers']);files=metadata(db,row['id'])
 for index,q in enumerate(p['questions']):
  if q.get('responseMode')!='essay':continue
  correct,text=assessment.school_answer_state(q,answers[index])
  if not (text if q.get('writingOnly')else has_work(answers[index])) and not any(f['position']==index for f in files):q['responseMode']='typed'
 # Source parts such as “the rule above” need their pinned sibling context.
 originals=[(q.get('id'),q.get('source',{}).get('excerptGroup'),q['problem'])for q in p['questions']]
 for q in p['questions']:
  group=q.get('source',{}).get('excerptGroup')
  if q.get('responseMode')!='essay' or group is None:continue
  context=[problem for identity,source_group,problem in originals if identity!=q.get('id') and source_group==group]
  if context:q['problem']='Dữ kiện chung của câu: '+'\n'.join(context)+'\nÝ cần chấm: '+q['problem']
 enqueue(db,'school',row['id'],row['student_id'],p['questions'],answers,files)

def main_questions(db,attempt):
 rows=db.execute('SELECT i.position,i.max_points,v.id,v.grading_rule_json,v.prompt_json,v.solution_steps_json,v.hints_json FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=? ORDER BY i.position',(attempt['exam_id'],)).fetchall()
 result=[]
 for r in rows:
  rule=json.loads(r['grading_rule_json']);mode=assessment.main_rule(rule,'typed')
  q={'id':str(r['position']),'revision':r['id'],'responseMode':mode,'problem':api.blocks_text(json.loads(r['prompt_json'])),
                 'answer':str(rule.get('answer','')),'gradingRule':rule,'steps':[api.blocks_text([b])for b in json.loads(r['solution_steps_json'])],
                 'method':api.blocks_text(json.loads(r['hints_json'])),'assessment':{'maxPoints':str(assessment.points(r['max_points'] if rule.get('nativeGroups') else rule.get('maxPoints',r['max_points']))or r['max_points']),'version':assessment.VERSION}}
  if rule.get('nativeGroups'):
   from .cdnc_bank import annotate,info
   native={};annotate(db,r['id'],native,submitted=True);entry=info(db,r['id'])
   q['contentKey']=native.get('contentKey',q['id'])
   q['nativeDiagrams']=native.get('nativeDiagrams',[])
   q['nativeSolutionDiagrams']=native.get('nativeSolutionDiagrams',[])
   lesson=native.get('nativeLesson')or (entry or {}).get('lesson')or {}
   q=native_reference(q,lesson)
  result.append(q)
 return result
def main_enqueue(db,attempt):
 if not wallet_eligible(db,'main',attempt['id'],attempt['student_id']):return
 if not member_eligible(db,attempt['student_id']):return
 from .wallet_essay_uploads import metadata
 files=[{**f,'position':f['position']-1,'id':'main:'+f['id']}for f in metadata(db,attempt['id'])]
 explanations={str(r['position']):r['explanation']for r in db.execute('SELECT position,explanation FROM practice_essay_drafts WHERE attempt_id=?',(attempt['id'],))}
 # Private source images/references are needed only when a pupil supplied
 # an explanation or an active attachment for the essay grading path.
 answers={str(r['position']):r['answer']for r in db.execute('SELECT position,answer FROM exam_draft_answers WHERE attempt_id=?',(attempt['id'],))}
 if not files and not any(text.strip()for text in explanations.values()):return
 qs=main_questions(db,attempt)
 if not any(q['responseMode']=='essay'for q in qs):return
 for index,q in enumerate(qs):
  if q['responseMode']!='essay':continue
  answer=answers.get(q['id'],'');text=explanations.get(q['id'],'').strip();has_files=any(f['position']==index for f in files)
  if not text and not has_files:
   q['responseMode']='typed';continue
  q['writingOnly']=True
  # Main answers use a separate explanation column, already plain reasoning.
  answers[q['id']]=text
 enqueue(db,'main',attempt['id'],attempt['student_id'],qs,answers,files)

def attach(db,kind,attempt,result,student_id=None):
 row=db.execute('SELECT student_id FROM practice_ai_jobs WHERE provider=?AND attempt_id=?LIMIT 1',(kind,str(attempt))).fetchone()
 if not row:
  # Read-only recovery hint: only the authenticated POST below can enqueue.
  if kind=='school'and student_id is not None and member_eligible(db,student_id)and eligible(db,kind,attempt,student_id):
   answers=result.get('answers',[])
   work=any(q.get('responseMode')=='essay'and ((assessment.presentation_text(q,answers[i])if q.get('writingOnly')else has_work(answers[i]))or q.get('attachments'))for i,q in enumerate(result.get('questions',[])))
   if work:result['aiAssessment']={'state':'preparing','label':'Đang chuẩn bị chấm','jobs':[],'preparePath':'practice-ai/school/'+str(attempt)+'/prepare','weightStatus':'unverified'}
  return result
 if not eligible(db,kind,attempt,row['student_id']):return result
 rows=jobs(db,kind,attempt)
 if not rows:return result
 from .practice_ai_status import fields as status_fields
 status=status_fields(rows)
 states=[view(r)for r in rows];bypos={r['position']:r for r in rows};views={v['position']:v for v in states};pending=any(r['state']in('queued','running')for r in rows)
 if not result.get('questions'):
  result['aiAssessment']={'state':'grading'if pending else 'attention','label':('Đang chấm'if any(r['state']=='running'for r in rows)else 'Đang chờ chấm')if pending else 'Xem kết quả tự luận','jobs':states,**status};result['score']=None;return result
 for i,q in enumerate(result.get('questions',[])):
  if i in bypos:
   row=bypos[i];q['aiFeedback']=views[i];q['correct']=None
   if kind=='main':q['responseMode']='essay'
   saved=json.loads(row['snapshot_json'])['assessment'];current=q.get('assessment',{})
   # Render newly resolved source/matrix weights without changing the pinned
   # grading context or stored provider result of an older submission.
   q['assessment']={**saved,**current}if assessment.points(current.get('maxPoints'))is not None else saved
 maximum=Decimal(0);earned=Decimal(0);known=True;complete=all(r['state']=='done'and 0<=r['position']<len(result['questions'])for r in rows)
 for i,q in enumerate(result.get('questions',[])):
  m=assessment.points(q.get('assessment',{}).get('maxPoints'))
  if m is None:known=False;continue
  maximum+=m
  if i in bypos:
   v=views[i]['result'];score=v.get('score')if isinstance(v,dict)else None
   e=assessment.earned(m,score)if bypos[i]['state']=='done'and type(score)in(int,float)else None
   if e is None:complete=False
   if e is not None:earned+=Decimal(e)
   q['earnedPoints']=e
   if isinstance(v,dict):v.update(earnedPoints=e,maxPoints=str(m))
  elif q.get('correct')is not None:
   partial=q.get('earnedPoints')
   try:partial=Decimal(str(partial))if partial is not None else None
   except Exception:partial=None
   e=partial if partial is not None and partial.is_finite()and 0<=partial<=m else m if q['correct']else Decimal(0)
   earned+=e;q['earnedPoints']=str(e)
  else:complete=False
 normalized=float(earned/maximum*10)if known and complete and maximum else None
 result['aiAssessment']={'state':'grading'if pending else 'done'if complete else 'attention','label':('Đang chấm'if any(r['state']=='running'for r in rows)else 'Đang chờ chấm')if pending else 'Đã chấm'if complete else 'Có câu cần kiểm tra',
                          'jobs':states,'weightStatus':'verified'if known else 'unverified','earned':str(earned),'maximum':str(maximum)if known else None,
                          'finalScore':str(earned)if known and complete else None,'normalizedScore':normalized,
                          'scorePolicy':result.get('scorePolicy')}
 result['aiAssessment'].update(status)
 if kind=='main':result['score']=normalized
 return result

def dispatch(handler,db,session,method,path,body):
 if getattr(handler.server,'native_python_backend',False)is not True:raise api.APIError('Không tìm thấy.',404)
 from .system_settings import require_feature
 require_feature(db,'practice_open')
 if not available(db):raise api.APIError('Chấm tự luận chưa sẵn sàng.',503)
 status_match=re.fullmatch(r'/api/v1/practice-ai/jobs/([a-f0-9]{32})/status',path)
 if status_match and method=='GET':
  row=db.execute('SELECT provider,attempt_id,student_id FROM practice_ai_jobs WHERE id=? AND student_id=?',(status_match[1],session['student_id'])).fetchone()
  if not row or not eligible(db,row['provider'],row['attempt_id'],session['student_id']):raise api.APIError('Không tìm thấy bài chấm của em.',404)
  from .learning_update import membership
  if membership(db,session)=='Free':raise api.APIError('Chấm AI dành cho hồ sơ VIP/VIP+.',403)
  from .practice_ai_status import read
  return read(db,row['provider'],row['attempt_id'],session['student_id'])
 if path.startswith('/api/v1/practice-ai/exams/'):
  from .wallet_essay_uploads import dispatch as files_dispatch
  return files_dispatch(handler,db,session,method,path,body)
 match=re.fullmatch(r'/api/v1/practice-ai/school/([a-f0-9]{32})/prepare',path)
 if match and method=='POST':
  if body!={}:raise api.APIError('Yêu cầu chấm không hợp lệ.')
  row=db.execute('SELECT * FROM school_exam_attempts WHERE id=? AND student_id=?',(match[1],session['student_id'])).fetchone()
  if not row or not row['submitted_at']or not eligible(db,'school',row['id'],session['student_id']):raise api.APIError('Không tìm thấy bài cần chấm.',404)
  if not member_eligible(db,session['student_id']):raise api.APIError('Hồ sơ chưa có quyền chấm AI.',403)
  school_enqueue(db,row)
  return {'accepted':True}
 match=re.fullmatch(r'/api/v1/practice-ai/jobs/([a-f0-9]{32})/(confirm|retry|repair|image|process)',path)
 if not match or method!=('GET'if match[2]=='image'else 'POST'):raise api.APIError('Không tìm thấy.',404)
 row=db.execute('SELECT * FROM practice_ai_jobs WHERE id=? AND student_id=?',(match[1],session['student_id'])).fetchone()
 if not row or not eligible(db,row['provider'],row['attempt_id'],session['student_id']):raise api.APIError('Không tìm thấy bài chấm của em.',404)
 from .learning_update import membership
 if membership(db,session)=='Free':raise api.APIError('Chấm AI dành cho hồ sơ VIP/VIP+.',403)
 if match[2]=='process':
  if body!={}:raise api.APIError('Yêu cầu chấm không hợp lệ.')
  return {'_practiceAIProcess':row['id']}
 if match[2]=='image':
  ids=json.loads(row['snapshot_json'])['files']
  image=read_image(db,row,ids[0])if ids else None
  if not image:raise api.APIError('Không tìm thấy ảnh của câu này.',404)
  return {'_binary':bytes(image['payload']),'contentType':image['mime'],'disposition':'inline; filename="answer-reading"'}
 if match[2]=='confirm':
  if row['state']!='confirm' or set(body)!={'text'} or not isinstance(body['text'],str)or not 1<=len(body['text'].strip())<=20000:raise api.APIError('Hãy xác nhận bản đọc hợp lệ.',409)
  db.execute("UPDATE practice_ai_jobs SET submission_text=?,state='queued',updated_at=? WHERE id=? AND state='confirm'",(body['text'].strip(),api.stamp(),row['id']))
 elif match[2]=='repair':
  if row['state']!='failed' or json.loads(row['error_json'])['action']!='student' or set(body)!={'image','requestKey'}or not isinstance(body['requestKey'],str)or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',body['requestKey']):raise api.APIError('Chỉ thay ảnh cho câu đang lỗi đọc tệp.',409)
  from .ai_runtime import normalize_image
  from .ai_feedback import image_payload
  raw,mime=image_payload(normalize_image(body['image']));latest=db.execute('SELECT max(generation)FROM practice_ai_jobs WHERE provider=?AND attempt_id=?AND position=?',(row['provider'],row['attempt_id'],row['position'])).fetchone()[0]
  if latest!=row['generation']:return {'accepted':True}
  attachment=secrets.token_hex(16);identity=secrets.token_hex(16);stamp=api.stamp();snapshot=json.loads(row['snapshot_json']);snapshot['files']=['repair:'+attachment]
  table='school_exam_attachments'if row['provider']=='school'else'practice_essay_attachments'
  used=db.execute('SELECT coalesce(sum(size),0) FROM '+table+' WHERE attempt_id=?',(row['attempt_id'],)).fetchone()[0]
  used+=db.execute('SELECT coalesce(sum(u.size),0)FROM practice_ai_uploads u JOIN practice_ai_jobs j ON j.id=u.job_id WHERE j.attempt_id=?AND j.student_id=?',(row['attempt_id'],row['student_id'])).fetchone()[0]
  if used+len(raw)>32*1024*1024:raise api.APIError('Bài đã đạt giới hạn lưu ảnh; cần giáo viên kiểm tra.',413)
  db.execute('INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,created_at,updated_at,generation)VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(identity,row['provider'],row['attempt_id'],row['student_id'],row['position'],row['question_id'],api.packed(snapshot),row['submission_text'],'queued',stamp,stamp,latest+1))
  db.execute('INSERT INTO practice_ai_uploads VALUES(?,?,?,?,?,?,?)',(attachment,identity,mime,raw,len(raw),hashlib.sha256(raw).hexdigest(),stamp))
 else:
  if body!={'confirmed':True}or row['state']!='failed' or json.loads(row['error_json'])['action']!='retry':raise api.APIError('Lượt này không thể tự gửi lại.',409)
  latest=db.execute('SELECT max(generation) FROM practice_ai_jobs WHERE provider=? AND attempt_id=? AND position=?',(row['provider'],row['attempt_id'],row['position'])).fetchone()[0]
  if latest!=row['generation']:
   newer=db.execute('SELECT * FROM practice_ai_jobs WHERE provider=? AND attempt_id=? AND position=? AND generation=?',(row['provider'],row['attempt_id'],row['position'],latest)).fetchone();return {'job':view(newer)}
  identity=secrets.token_hex(16);stamp=api.stamp()
  db.execute('INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,transcript_json,created_at,updated_at,generation) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(identity,row['provider'],row['attempt_id'],row['student_id'],row['position'],row['question_id'],row['snapshot_json'],row['submission_text'],'queued',row['transcript_json'],stamp,stamp,latest+1))
 return {'accepted':True}

class JobError(Exception):
 def __init__(self,code):self.code=code

def read_image(db,job,identity):
 if identity.startswith('repair:'):
  return db.execute('SELECT u.payload,u.mime FROM practice_ai_uploads u JOIN practice_ai_jobs j ON j.id=u.job_id WHERE u.id=?AND j.attempt_id=?AND j.position=?AND j.student_id=?',(identity[7:],job['attempt_id'],job['position'],job['student_id'])).fetchone()
 if identity.startswith('main:'):
  return db.execute('SELECT payload,mime FROM practice_essay_attachments WHERE id=?AND attempt_id=?AND position=?AND deleted_at IS NULL',(identity[5:],job['attempt_id'],job['position']+1)).fetchone()
 return db.execute('SELECT payload,mime FROM school_exam_attachments WHERE id=?AND attempt_id=?AND position=?AND deleted_at IS NULL',(identity,job['attempt_id'],job['position'])).fetchone()

def write(database,action):
 """Commit each phase separately on SQLite and Durable Object storage."""
 def perform():
  with api.connect(database,True)as db:return action(db)
 return database.run(perform)if hasattr(database,'run')else perform()

def paid(database,job,operation,content,action):
 """Reserve before IO; a replay must never issue a second provider request."""
 with api.connect(database)as scope:
  if not eligible(scope,job['provider'],job['attempt_id'],job['student_id']):raise JobError('permission')
 store=database if hasattr(database,'run')else Path(database).parent/'ai-feedback-pilot.sqlite3'
 key='practice:'+job['id'];digest=hashlib.sha256(content).hexdigest();claim=secrets.token_hex(16)
 def reserve(db):
  if not hasattr(database,'run'):
   for statement in ai_runtime.SCHEMA.split(';'):
    if statement.strip():db.execute(statement)
  old=db.execute('SELECT * FROM ai_calls WHERE attempt_id=? AND operation=?',(key,operation)).fetchone()
  if old:
   if old['state']=='done'and old['digest']==digest:return json.loads(old['result'])
   raise JobError('interrupted')
  stamp=api.stamp()
  for prefix,limit in ((stamp[:10],1),(stamp[:7],5)):
   spent=db.execute('SELECT coalesce(sum(reservation),0)FROM ai_calls WHERE created_at LIKE ?',(prefix+'%',)).fetchone()[0]
   if spent+ai_runtime.RESERVATION>limit:raise JobError('budget')
  db.execute('INSERT INTO ai_calls VALUES(?,?,?,?,?,?,?,?)',(key,operation,claim,digest,'running',stamp,ai_runtime.RESERVATION,None))
  return None
 cached=write(store,reserve)
 if cached is not None:return cached
 try:result=action()
 except Exception:
  write(store,lambda db:db.execute("UPDATE ai_calls SET state='failed' WHERE attempt_id=? AND operation=? AND claim=?",(key,operation,claim)))
  raise
 # Release the unused reservation only when the bounded provider reports usage.
 cost=result.get('usage',{}).get('estimatedCost')if isinstance(result,dict)else None
 import math
 cost=cost if type(cost)in(int,float)and math.isfinite(cost)and cost>=0 else ai_runtime.RESERVATION
 write(store,lambda db:db.execute("UPDATE ai_calls SET state='done',result=?,reservation=? WHERE attempt_id=? AND operation=? AND claim=?",(api.packed(result),cost,key,operation,claim)))
 return result

def process(database,job,grade=None,ocr=None):
 with api.connect(database)as db:
  if not eligible(db,job['provider'],job['attempt_id'],job['student_id']):raise JobError('permission')
 snapshot=json.loads(job['snapshot_json']);q=snapshot['question'];text=job['submission_text'];transcript=json.loads(job['transcript_json'])if job['transcript_json']else None
 with api.connect(database)as db:
  active=db.execute("SELECT s.account_id FROM students s JOIN accounts a ON a.id=s.account_id WHERE s.id=? AND s.status='active' AND a.status='active'",(job['student_id'],)).fetchone()
  from .learning_update import membership
  if not active or membership(db,active)=='Free':raise JobError('permission')
 if not snapshot.get('rubric'):raise JobError('reference')
 if not grade and (not ai_runtime.enabled()or not provider.ready()):raise JobError('unavailable')
 if snapshot['files']and not transcript:
  chunks=[];uncertain=False
  for index,identity in enumerate(snapshot['files']):
   with api.connect(database)as db:
    image=read_image(db,job,identity)
   if not image:raise JobError('input_image')
   raw=bytes(image['payload'])
   if image['mime']=='application/pdf':
    import io
    from pypdf import PdfReader
    try:value='\n'.join(p.extract_text()or''for p in PdfReader(io.BytesIO(raw)).pages)
    except Exception:raise JobError('input_pdf')
    if not value.strip():raise JobError('input_pdf')
    chunks.append(value)
   else:
    transcriber=ocr or provider.transcribe
    try:value=paid(database,job,'ocr:'+str(index),raw,lambda:transcriber(raw,image['mime']))
    except (ValueError,OSError):raise JobError('input_image')
    chunks.append(value['text']);uncertain=uncertain or value.get('uncertain',True)
  text=(text+'\n'+'\n'.join(chunks)).strip()
  transcript={'text':text,'notice':'Nội dung đọc từ ảnh bài làm.'}
  if uncertain:
   transcript['notice']='Có chữ hoặc phép tính chưa rõ. Em đối chiếu ảnh, sửa bản đọc rồi xác nhận để chấm.'
   return 'confirm',None,transcript
 if not text.strip():
  return 'done',{'provider':'empty-submission','score':0,'total':10,'summary':'Câu này không có bài làm được nộp.','criteria':[]},None
 scorer=grade or provider.grade
 result=paid(database,job,'grade',text.encode(),lambda:scorer(snapshot['rubric'],text))
 if result.get('provider')!='openai':raise JobError('provider_error')
 score=result.get('score')
 if result.get('status')!='done'or type(score)not in(int,float)or not 0<=score<=10:
  return 'needs_review',result,None
 result={**result,'earnedPoints':assessment.earned(snapshot['assessment'].get('maxPoints'),score),'maxPoints':snapshot['assessment'].get('maxPoints')}
 return 'done',result,transcript

def step(database,grade=None,ocr=None,job_id=None,*,frozen=lambda:False):
 def claim(db):
  if frozen():return None
  if not available(db):return None
  from .system_settings import require_feature
  try:require_feature(db,'practice_open')
  except api.APIError:return None
  from datetime import datetime,timedelta,timezone
  stale=(datetime.now(timezone.utc)-timedelta(minutes=3)).isoformat(timespec='seconds').replace('+00:00','Z')
  db.execute("UPDATE practice_ai_jobs SET state='failed',error_json=?,updated_at=? WHERE state='running' AND updated_at<?",(api.packed(error('interrupted')),api.stamp(),stale))
  latest="j.generation=(SELECT max(x.generation) FROM practice_ai_jobs x WHERE x.provider=j.provider AND x.attempt_id=j.attempt_id AND x.position=j.position)"
  if job_id is None:row=db.execute("SELECT j.* FROM practice_ai_jobs j WHERE j.state='queued' AND "+latest+" ORDER BY j.created_at,j.id LIMIT 1").fetchone()
  else:row=db.execute("SELECT j.* FROM practice_ai_jobs j WHERE j.id=? AND j.state='queued' AND "+latest,(job_id,)).fetchone()
  if not row:return None
  changed=db.execute("UPDATE practice_ai_jobs SET state='running',updated_at=? WHERE id=? AND state='queued'",(api.stamp(),row['id']))
  return dict(row)if changed.rowcount==1 else None
 job=write(database,claim)
 if not job:return False
 try:state,result,transcript=process(database,job,grade,ocr);issue=error('needs_review')if state=='needs_review'else None
 except Exception as exc:
  state='failed';result=transcript=None;issue=error(getattr(exc,'code','provider_error'))
 def finish(db):
  db.execute("UPDATE practice_ai_jobs SET state=?,result_json=?,error_json=?,transcript_json=coalesce(?,transcript_json),updated_at=? WHERE id=? AND state='running'",(state,api.packed(result)if result else None,api.packed(issue)if issue else None,api.packed(transcript)if transcript else None,api.stamp(),job['id']))
 write(database,finish)
 return True

def complete_request(handler,method,path,payload,status):
 """Only a previously authenticated dispatch can authorize processing a job."""
 if status!=200 or method!='POST' or not re.fullmatch(r'/api/v1/practice-ai/jobs/[a-f0-9]{32}/process',path):return payload,status
 identity=payload.get('_practiceAIProcess')if isinstance(payload,dict)else None
 if not identity:return payload,status
 database=handler.server.database_path
 step(database,job_id=identity)
 # Recheck the live session, owner, membership and CSRF after provider IO.
 from .platform_api import dispatch as api_dispatch
 def authorized():return api_dispatch(handler,method,path,{})
 (database.run(authorized)if hasattr(database,'run')else authorized())
 with api.connect(database)as db:
  row=db.execute('SELECT * FROM practice_ai_jobs WHERE id=?',(identity,)).fetchone()
  return {'job':view(row)},200

def start_worker(database,frozen=lambda:False):
 from .background_workers import selected, start_ai
 if selected(database):return start_ai(database, frozen)
 stop=threading.Event()
 def run():
  import os
  if os.environ.get('MAM_TOAN_PRACTICE_AI_WORKER')=='0':return
  while not stop.wait(.75):
   try:
    if not frozen():step(database)
   except Exception:
    import logging
    logging.exception('Practice AI queue needs attention; saved answers retained')
 thread=threading.Thread(target=run,name='practice-ai-feedback',daemon=True);thread.start();return thread,stop
