"""Owned source-paper recommendations; same wallet, freshness and approval gates."""
import collections,json
from . import platform_api as api,cdnc_semantics as sem

LEVELS=('0','+1','+2','+3','+3+')

def source_scope(db,session,reference,*,resolved=None):
 if not isinstance(reference,dict)or set(reference)-{'provider','attemptId','position'}or reference.get('provider')!='school':raise api.APIError('Chọn câu đã nộp trong đề sưu tầm.',400)
 if resolved is None:
  from .question_feedback import resolve
  resolved=resolve(db,session,reference)
 if resolved['sourceKind']!='school' or resolved['versionId']:raise api.APIError('Câu này dùng nhãn dạng CĐNC hiện có.',400)
 q=resolved['question'];tag=db.execute('SELECT skills_json FROM learning_question_tags WHERE source_key=?',('school:'+str(q.get('id','')),)).fetchone()
 skills=json.loads(tag[0])if tag else[]
 spec=sem.source(q,skills)
 if q.get('status')=='source_issue' or q.get('source',{}).get('missingSource')or q.get('source',{}).get('missingEssentialFigure'):spec.update(topics=[],reason='Câu nguồn cần được đối chiếu trước khi chọn bài luyện tiếp.')
 if not spec['topics']:spec.setdefault('reason','Dạng này đang được bổ sung liên kết bài luyện.')
 return spec,q

def filter_versions(db,session,reference,versions,topic):
 spec,_=source_scope(db,session,reference)
 if not isinstance(topic,str)or not topic.startswith('native:')or topic[7:]not in spec['topics']:raise api.APIError('Dạng luyện không khớp câu nguồn. Chưa trừ lượt.',409)
 from .cdnc_bank import candidate_metadata
 meta={m['versionId']:m for m in candidate_metadata(db,5)};semantic=sem.records(db)
 return [v for v in versions if v in meta and sem.compatible(spec,meta[v]['topicKey'],semantic.get(meta[v]['coreId'],sem.native(meta[v]['topicKey']))['features'])]

def recommendation(db,session,reference,*,resolved=None):
 spec,q=source_scope(db,session,reference,resolved=resolved)
 empty={'canPractice':False,'topicTitle':spec['label']or'Luyện cùng dạng','kind':'question_advanced','topic':'','reason':spec.get('reason','Chưa có câu mới cùng dạng phù hợp; em có thể xem lại lời giải.'),'focus':reference}
 if api.grade_for_student(db,session['student_id'],session['birth_year'])!=5:return {**empty,'reason':'Bài luyện cùng dạng này dành cho hồ sơ khối 5.'}
 if not spec['topics']:return empty
 from .cdnc_bank import candidate_metadata
 from .learning_identity import fresh_versions
 meta=candidate_metadata(db,5);semantic=sem.records(db)
 # The bank's source namespace and all withdrawals/immutable pins are retained.
 possible=[m for m in meta if sem.compatible(spec,m['topicKey'],semantic.get(m['coreId'],sem.native(m['topicKey']))['features'])]
 fresh=set(fresh_versions(db,session['student_id'],[m['versionId']for m in possible],distinct=False))
 possible=[m for m in possible if m['versionId']in fresh]
 difficulty=q.get('difficulty',2)
 target={1:'0',2:'+1',3:'+2',4:'+3'}.get(difficulty,'+1')
 allowed=list(reversed(LEVELS[:LEVELS.index(target)+1]))
 from .practice_exports import pool,LEVEL_KINDS
 for level in allowed:
  kind=LEVEL_KINDS[level];per_topic=collections.defaultdict(set)
  eligible=set(pool(db,5,kind,level=level))
  for m in possible:
   if m['practiceLevel']==level and m['versionId']in eligible:per_topic[m['topicKey']].add(m['coreId'])
  if per_topic:
   topic=max(sorted(per_topic),key=lambda t:len(per_topic[t]))
   return {'canPractice':True,'topicTitle':spec['label'],'kind':kind,'topic':'native:'+topic,'level':level,'focus':reference,'availableCount':len(per_topic[topic]),'mappingRevision':sem.REVISION}
 return empty
