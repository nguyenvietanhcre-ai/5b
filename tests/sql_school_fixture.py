"""Generated synthetic CDNC questions/assets and a real fake wallet debit."""
import copy,json
from datetime import timedelta
from unittest.mock import patch
from backend import platform_api as api,cdnc_bank,cdnc_school,cdnc_variants,entitlement_ledger
import test_cdnc_bank as fixture


def make(n,*,asset_bytes=65536,string_ids=False):
 f=fixture.CDNCBankTests();f.setUp()
 try:
  root=f.bundle();questions=[];samples=[]
  for i in range(n):
   q=copy.deepcopy(f.q);q['question_id']='CD04_02_qa_'+str(i+1);questions.append(q)
   samples.append({'original_id':q['question_id'],'family_id':'CD04_02_QA'+str(i+1),'essential_decision':'Câu giả dùng để kiểm thử SQL.'})
  topic=root/'sources/CD04_02';(topic/'questions_v2.1.json').write_text(cdnc_bank.packed(questions),encoding='utf-8');(topic/'index.json').write_text(cdnc_bank.packed({'samples':samples}),encoding='utf-8')
  for path in(topic/'Hinh_Anh').glob('*.png'):path.write_bytes(path.read_bytes()+b'\0'*asset_bytes)
  manifest=json.loads((root/'manifest.json').read_text());manifest['topics'][0]['question_count']=n
  manifest['files']=[{'path':p.relative_to(root).as_posix(),'sha256':cdnc_bank.sha(p.read_bytes()),'bytes':p.stat().st_size}for p in root.rglob('*')if p.is_file()and p.name!='manifest.json']
  (root/'manifest.json').write_text(cdnc_bank.packed(manifest),encoding='utf-8')
  with f.db:
   cdnc_bank.import_bundle(f.db,root);cores=cdnc_bank.candidate_ids(f.db,5);assert len(cores)==n
   for core in cores:
    meta=cdnc_bank.info(f.db,core)
    variant=cdnc_variants.append(f.db,core,{'id':'fill-qa','type':'FILL','level':meta['practiceLevel'],'status':'ready','review_note':'Biến thể giả kiểm thử SQL, giữ đáp số nguồn.'})
    cdnc_variants.set_default(f.db,meta['sourceQuestionId'],variant)
   vids=cdnc_bank.candidate_ids(f.db,5);assert len(vids)==n
   value=cdnc_bank.info(f.db,vids[0]);kind=value['questionType'];level=value['practiceLevel']
   slots=[{'pos':i+1,'slot_id':'s'+str(i+1),'rule_id':'r1','part_id':'p1','type':kind,'sub_topics':[value['topicKey']],'level':level}for i in range(n)]
   blueprint={'school_code':'CG','school_name':'Trường giả QA','total_questions':n,'duration_minutes':37,'slots':slots}
   rubric={'school_code':'CG','max_score':10,'scoring_rules':[{'rule_id':'r1','part_id':'p1','type':kind,'points_per_question':10/n,'grading_mode':'auto_pipeline_exact'}]}
   with patch.object(cdnc_school,'configuration',return_value=({'blueprints':[blueprint]},{'rubrics':[rubric]},'qa-pinned-config')):paper=cdnc_school.build(f.db,'CG',None)
   sid=f.db.execute("INSERT INTO students(student_code,full_name,grade_level)VALUES('f15-fake-child','Bạn giả SQL',5)").lastrowid
   entitlement_ledger.grant(f.db,sid,'exam_school','qa-f15-wallet',1,api.stamp());entitlement_ledger.spend(f.db,sid,'exam_school','school:qa-f15-attempt',1,api.stamp())
   if string_ids:
    for q in paper['questions']:q['sourceVersionId']=str(q['sourceVersionId'])
   identity='f'*32;answers=[json.dumps({'G1_I1':'180000'},ensure_ascii=False)for _ in range(n)]
   f.db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at)VALUES(?,?,?,?,?,?,?,?)',(identity,sid,'qa-f15-attempt',paper['id'],api.packed(paper),api.packed(answers),api.stamp(),api.stamp(api.now()+timedelta(hours=1))))
  return f,identity,sid
 except BaseException:f.doCleanups();raise
