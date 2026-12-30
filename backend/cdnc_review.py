"""Append an explicitly reviewed replacement for an unpublished source draft.

Original question, answer, lesson and default rows remain immutable. Topic
corrections receive a separate parent question, linked by the same source ID.
"""
import copy
from backend import cdnc_bank as bank,platform_api as api
from backend.question_access import digest,version

def append_revision(db,q,prepared,assets,batch_id):
 p=copy.deepcopy(prepared);source=q['question_id'];bank.validate_question(q,q['sub_topic_code'])
 if p['rawQuestion']!=q or not p['eligible']or not p['activeCore']:raise ValueError('Only ready reviewed source replacements may be published')
 if p['sourceIndexMetadata'].get('draft_review_authorization')!='user_20261228_process_all_drafts':raise ValueError('Explicit draft repair authorization required')
 seal=bank.sha({'question':q,'reviewPayload':p,'reviewVersion':1})
 prior=db.execute('SELECT version_id FROM cdnc_question_versions_v1 WHERE source_question_id=? AND source_sha256=?',(source,seal)).fetchone()
 if prior:return {'inserted':False,'versionId':prior[0]}
 old=list(db.execute('SELECT c.version_id,c.eligible,c.raw_json,v.question_id,v.status,q.grade_id,q.topic_id FROM cdnc_question_versions_v1 c JOIN question_versions v ON v.id=c.version_id JOIN questions q ON q.id=v.question_id WHERE c.source_question_id=? ORDER BY c.version_id DESC',(source,)))
 if not old or any(r['eligible']or r['status']!='draft'for r in old):raise ValueError('Source is absent or has a usable issued version; manual review required')
 expected=p['sourceIndexMetadata'].get('reviewed_source_raw_sha256')
 if expected and bank.sha(__import__('json').loads(old[0]['raw_json']))!=expected:raise ValueError('Original draft content differs from the reviewed source')
 if db.execute('SELECT 1 FROM cdnc_response_defaults_v1 WHERE core_id=?',(source,)).fetchone():raise ValueError('An existing response default must not be changed')
 grade=q['grade'];topic=q['sub_topic_code'];t=db.execute('SELECT id FROM topics WHERE grade_id=? AND client_key=?',(grade,topic)).fetchone()
 if not t:raise ValueError('Reviewed canonical topic must already exist')
 if old[0]['grade_id']!=grade:raise ValueError('Source grade cannot change')
 qid=old[0]['question_id']
 if old[0]['topic_id']!=t[0]:
  code='CDNC-'+source+'-review-'+bank.sha(topic)[:10]
  existing=db.execute('SELECT id,grade_id,topic_id FROM questions WHERE question_code=?',(code,)).fetchone()
  if existing and(existing['grade_id']!=grade or existing['topic_id']!=t[0]):raise ValueError('Reviewed parent conflict')
  qid=existing['id']if existing else db.execute('INSERT INTO questions(grade_id,topic_id,question_code)VALUES(?,?,?)',(grade,t[0],code)).lastrowid
 revision=db.execute('SELECT coalesce(max(revision),0)+1 FROM question_versions WHERE question_id=?',(qid,)).fetchone()[0]
 lesson_revision=db.execute('SELECT coalesce(max(revision),0)+1 FROM local_lesson_versions WHERE content_key=?',(p['contentKey'],)).fetchone()[0]
 p['lesson']['revision']=lesson_revision
 values={f['id']:str(f['expected'])for f in p['answerFields']};answer=next(iter(values.values()))if len(values)==1 else bank.packed(values)
 rule={'responseType':'typed','nativeGroups':p['nativeGroups'],'answerFields':p['answerFields'],'answer':answer,'essay':q['question_type']=='ESSAY','originalQuestionType':q['question_type'],'practiceLevel':p['practiceLevel'],'webPracticeMode':q['web_practice_mode'],'gradingMode':'native_groups','contentKey':p['contentKey']};options=[]
 if p.get('nativeChoice'):
  rule.update(responseType='choice',answer=p['nativeChoice']['expected']);rule.pop('nativeGroups',None);rule.pop('answerFields',None);options=p['nativeChoice']['options']
 vid=db.execute("INSERT INTO question_versions(question_id,revision,difficulty,curriculum_week,prompt_json,grading_rule_json,solution_steps_json,hints_json,status,options_json)VALUES(?,?,?,NULL,?,?,?,?,'published',?)",(qid,revision,{'0':1,'+1':2,'+2':3,'+3':4}[q['level']],bank.packed(p['prompt']),bank.packed(rule),bank.packed(p['lesson']['sections'][-1]['blocks']),bank.packed(p['lesson']['sections'][0]['blocks']),bank.packed(options))).lastrowid
 pin=digest(version(db,vid))
 db.execute('INSERT INTO cdnc_question_versions_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(vid,source,seal,batch_id,topic,p['practiceLevel'],q['question_type'],q['web_practice_mode'],1,1,p['familyId'],bank.packed(q),bank.packed(p),pin))
 for h,v in assets.items():
  if bank.sha(v['payload'])!=h:raise ValueError('Review asset digest mismatch')
  prior=db.execute('SELECT mime,payload FROM local_lesson_assets WHERE sha256=?',(h,)).fetchone()
  if prior and(prior['mime']!=v['mime']or bank.sha(bytes(prior['payload']))!=h):raise ValueError('Existing asset changed')
  db.execute('INSERT OR IGNORE INTO local_lesson_assets VALUES(?,?,?)',(h,v['mime'],v['payload']))
 for a in p['assetRefs']:
  if not db.execute('SELECT 1 FROM local_lesson_assets WHERE sha256=?',(a['sha256'],)).fetchone():raise ValueError('Reviewed asset has not been staged')
  db.execute('INSERT OR IGNORE INTO cdnc_question_assets_v1 VALUES(?,?,?,?)',(vid,a['sha256'],a['role'],a['alt']))
 db.execute('INSERT INTO local_lesson_versions VALUES(?,?,?,?)',(p['contentKey'],lesson_revision,bank.sha(p['lesson']),bank.packed(p['lesson'])))
 db.execute('INSERT INTO local_lesson_pins VALUES(?,?,?)',(vid,p['contentKey'],lesson_revision))
 note='user_authorized_draft_repair; independent_teacher_pending; '+batch_id
 db.execute('INSERT INTO member_bank_levels_v1(version_id,level,approved,reviewed_by,source,content_sha256,practice_level)VALUES(?,?,?,?,?,?,?)',(vid,4 if p['practiceLevel']in('0','+1','+2')else 5,1,'user-authorized draft repair',note,pin,p['practiceLevel']))
 db.execute('INSERT INTO question_access_labels(version_id,tier,purposes_json,review_status,source_note,content_sha256,revision,updated_at)VALUES(?,?,?,?,?,?,1,?)',(vid,'vip'if p['practiceLevel']in('0','+1','+2')else'vip_plus',bank.packed(['practice','premium','exam-sale']),'approved',note,pin,api.stamp()))
 return {'inserted':True,'sourceId':source,'versionId':vid,'supersedesDraftVersionId':old[0]['version_id'],'canonicalTopic':topic,'lessonRevision':lesson_revision}
