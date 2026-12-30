"""Append-only operator intake. Existing sources/defaults/accounts are never edited."""
import copy,json,re
from datetime import datetime
from . import cdnc_bank as bank,platform_api as api
from .question_access import digest,version

def append_prepared(db,q,payload,assets,batch_id):
 old=db.execute('SELECT c.version_id,c.batch_id FROM cdnc_question_versions_v1 c WHERE c.source_question_id=?ORDER BY c.version_id LIMIT 1',(q['question_id'],)).fetchone()
 if old:return {'inserted':False,'versionId':old[0],'sameBatch':old[1]==batch_id}
 bank.validate_question(q,q['sub_topic_code'])
 if payload['rawQuestion']!=q or payload['grade']!=q['grade']or payload['sourceQuestionId']!=q['question_id']:raise ValueError('Prepared source identity mismatch')
 grade=q['grade'];topic=q['sub_topic_code'];title=payload['topicTitle']
 t=db.execute('SELECT id FROM topics WHERE grade_id=?AND client_key=?',(grade,topic)).fetchone()
 tid=t[0]if t else db.execute('INSERT INTO topics(grade_id,title,theory_json,client_key)VALUES(?,?,?,?)',(grade,title,'[]',topic)).lastrowid
 code='CDNC-'+q['question_id']
 if db.execute('SELECT 1 FROM questions WHERE question_code=?',(code,)).fetchone():raise ValueError('Existing non-native question code conflict')
 qid=db.execute('INSERT INTO questions(grade_id,topic_id,question_code)VALUES(?,?,?)',(grade,tid,code)).lastrowid
 values={f['id']:str(f['expected'])for f in payload['answerFields']};answer=next(iter(values.values()))if len(values)==1 else bank.packed(values)
 rule={'responseType':'typed','nativeGroups':payload['nativeGroups'],'answerFields':payload['answerFields'],'answer':answer,'essay':q['question_type']=='ESSAY','originalQuestionType':q['question_type'],'practiceLevel':payload['practiceLevel'],'webPracticeMode':q['web_practice_mode'],'gradingMode':'native_groups'if payload['eligible']else'manual','contentKey':payload['contentKey']};options=[]
 if payload.get('nativeChoice'):
  rule.update(responseType='choice',answer=payload['nativeChoice']['expected']);rule.pop('nativeGroups',None);rule.pop('answerFields',None);options=payload['nativeChoice']['options']
 status='published'if payload['eligible']else'draft';source_sha=bank.sha({'question':q,'metadata':payload['sourceIndexMetadata'],'assetRefs':payload['assetRefs'],'lesson':payload['lesson'],'intakeVersion':1})
 vid=db.execute('INSERT INTO question_versions(question_id,revision,difficulty,curriculum_week,prompt_json,grading_rule_json,solution_steps_json,hints_json,status,options_json)VALUES(?,1,?,NULL,?,?,?,?,?,?)',(qid,{'0':1,'+1':2,'+2':3,'+3':4}[q['level']],bank.packed(payload['prompt']),bank.packed(rule),bank.packed(payload['lesson']['sections'][-1]['blocks']),bank.packed(payload['lesson']['sections'][0]['blocks']),status,bank.packed(options))).lastrowid
 pin=digest(version(db,vid))
 db.execute('INSERT INTO cdnc_question_versions_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(vid,q['question_id'],source_sha,batch_id,topic,payload['practiceLevel'],q['question_type'],q['web_practice_mode'],int(payload['activeCore']),int(payload['eligible']),payload['familyId'],bank.packed(q),bank.packed(payload),pin))
 for identity,data in assets.items():
  if bank.sha(data['payload'])!=identity:raise ValueError('Asset digest mismatch')
  prior=db.execute('SELECT mime,payload FROM local_lesson_assets WHERE sha256=?',(identity,)).fetchone()
  if prior and(prior['mime']!=data['mime']or bank.sha(bytes(prior['payload']))!=identity):raise ValueError('Stored asset pin mismatch')
  db.execute('INSERT OR IGNORE INTO local_lesson_assets VALUES(?,?,?)',(identity,data['mime'],data['payload']))
 for asset in payload['assetRefs']:db.execute('INSERT OR IGNORE INTO cdnc_question_assets_v1 VALUES(?,?,?,?)',(vid,asset['sha256'],asset['role'],asset['alt']))
 lesson=payload['lesson'];key=payload['contentKey'];db.execute('INSERT INTO local_lesson_versions VALUES(?,?,?,?)',(key,1,bank.sha(lesson),bank.packed(lesson)));db.execute('INSERT INTO local_lesson_pins VALUES(?,?,?)',(vid,key,1))
 note='user_authorized_import; independent_teacher_pending; '+batch_id
 db.execute('INSERT INTO member_bank_levels_v1(version_id,level,approved,reviewed_by,source,content_sha256,practice_level)VALUES(?,?,?,?,?,?,?)',(vid,4 if payload['practiceLevel']in('0','+1','+2')else 5,int(payload['eligible']),'user-authorized import',note,pin,payload['practiceLevel']))
 db.execute('INSERT INTO question_access_labels(version_id,tier,purposes_json,review_status,source_note,content_sha256,revision,updated_at)VALUES(?,?,?,?,?,?,1,?)',(vid,'vip'if payload['practiceLevel']in('0','+1','+2')else'vip_plus',bank.packed(['practice','premium','exam-sale']),'approved'if payload['eligible']else'draft',note,pin,api.stamp()))
 return {'inserted':True,'versionId':vid,'grade':grade,'eligible':payload['eligible'],'pendingReasons':payload['sourceIndexMetadata'].get('pending_reasons',[])}

def import_prepared(db,manifest,records):
 cutoff=manifest.get('cutoffExclusive','')
 if manifest.get('authorization')!='user_authorized_import'or not isinstance(cutoff,str)or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T00:00:00\+07:00',cutoff):raise ValueError('Approved cutoff intake manifest required')
 try:datetime.fromisoformat(cutoff)
 except ValueError:raise ValueError('Approved cutoff intake manifest required')from None
 batch=manifest['batchId'];seal=bank.sha(manifest);prior=db.execute('SELECT manifest_sha256 FROM cdnc_bank_batches_v1 WHERE batch_id=?',(batch,)).fetchone()
 if prior and prior[0]!=seal:raise ValueError('Immutable intake manifest changed')
 from .cdnc_variants import default_ids
 defaults=default_ids(db);db.execute("INSERT OR IGNORE INTO cdnc_bank_batches_v1 VALUES(?,?,'user_authorized_import','pending',?,?)",(batch,seal,bank.packed(manifest),api.stamp()))
 result={'batchId':batch,'inserted':0,'unchanged':0,'eligible':0,'draft':0,'byGrade':{},'versions':[]};seen=set()
 for q,payload,assets in records:
  if q['question_id']in seen:raise ValueError('Duplicate normalized source ID')
  seen.add(q['question_id']);row=append_prepared(db,q,payload,assets,batch)
  if not row['inserted']:result['unchanged']+=1;continue
  result['inserted']+=1;result['eligible']+=int(row['eligible']);result['draft']+=int(not row['eligible']);g=result['byGrade'].setdefault(str(q['grade']),{'inserted':0,'eligible':0,'draft':0});g['inserted']+=1;g['eligible']+=int(row['eligible']);g['draft']+=int(not row['eligible']);result['versions'].append({'sourceId':q['question_id'],**row})
 if defaults!=default_ids(db):raise ValueError('Existing response defaults changed')
 result['defaultsUnchanged']=True;return result
