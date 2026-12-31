"""Resumable preservation audit and revision-bound catalogue delivery.

Only the sealed job's content rows and derived public snapshots are involved.
Builders execute once in a read scope, outside the short ledger write.
"""
import json,gc
from datetime import datetime,timezone
from backend import platform_api as api
from backend.platform_api import APIError
from sqlite_storage import Connection
import cdnc_public_intake as sync

def revision(db):
 return tuple(db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone())

def audit_next(database):
 def write(db,s):
  if s['phase']in('metadata_running','complete'):return {}
  if s['phase']not in('content_loaded','auditing'):raise APIError('Content delivery has not finished.',409)
  if s['phase']=='content_loaded':
   if s['processed']!=sync.M['recordCount']or(sync.V and s.get('reviewProcessed')!=sync.V['recordCount']):raise APIError('Delivery counts differ.',409)
   s.update(phase='auditing',auditTable=0,auditRowid=0,auditHashes=[],auditTables=[],auditRevision=list(revision(db)))
  names=sorted(s['before']['content']);index=s['auditTable']
  if index<len(names):
   name=names[index];old=s['before']['content'][name]
   cols=[r['name']for r in db.execute('PRAGMA table_info('+sync.q(name)+')')]
   if cols!=old['columns']:raise APIError('Original content schema differs: '+name,409)
   last=s['auditRowid'];finished=False
   # BLOB pages are one row at a time; no repeated full-bank materialization.
   for _ in range(16 if name=='local_lesson_assets'else 1):
    limit=1 if name=='local_lesson_assets'else 240
    rows=list(db.execute('SELECT _rowid_ AS __audit_key,* FROM '+sync.q(name)+' WHERE _rowid_>? AND _rowid_<=? ORDER BY _rowid_ LIMIT '+str(limit),(last,old['maxRowid'])))
    for row in rows:
     data=[]
     for col in cols:
      value=row[col];data.append({'blob':sync.sha(bytes(value)),'bytes':len(value)}if isinstance(value,(bytes,bytearray,memoryview))else value)
     s['auditHashes'].append(sync.sha(data));last=row['__audit_key']
    if len(rows)<limit:finished=True;break
   s['auditRowid']=last
   if finished:
    if len(s['auditHashes'])!=old['rows']or sync.sha(sorted(s['auditHashes']))!=old['sha256']:raise APIError('An original learning row changed: '+name,409)
    s['auditTables'].append({'table':name,'rows':old['rows'],'sha256':old['sha256']});s.update(auditTable=index+1,auditRowid=0,auditHashes=[])
  if s['auditTable']==len(names):
   if sync.defaults(db)!=s['before']['defaults']or list(db.execute('PRAGMA foreign_key_check')):raise APIError('Preservation checks failed.',409)
   if list(revision(db))!=s['auditRevision']:raise APIError('Source changed during preservation audit; retry audit.',409)
   s.update(phase='metadata_running',auditStatus='complete',metadataPhase='running',metadataIndex=0,metadataProofs=[],metadataRevision=s['auditRevision'],nextWake=None)
  return {}
 _,s=sync.bounded(database,write);return sync.public(s)

def projections(db):
 from backend import public_metadata as pm
 from backend.practice_exports import inventory
 from backend.content_retirement import retired
 from backend.sgk_free_bank import _rows as sgk_rows
 from backend.practice_options import SCHOOL_TAG,_schools,display,display_tag
 from backend.cdnc_school import SOURCE_TAG,public_candidates
 values=[]
 for g in (5,1,2,3,4):
  values.extend(((('sgk-rows',g),lambda d,g=g:[dict(r)for r in sgk_rows(d,g)]),(('lessons',g,api.academic()[1],retired(db,g)),lambda d,g=g:api.published_lessons(d,g)),(('store-stock',g),lambda d,g=g:pm.stock(d,g)),(('legacy-stock',g),lambda d,g=g:pm.legacy_stock(d,g)),(('allocation-index',g),lambda d,g=g:pm.allocation_index(d,g)),(g,lambda d,g=g:inventory(d,g)),(display_tag(g),lambda d,g=g:display(d,g))))
  if g==5:values.extend(((SCHOOL_TAG,_schools),(SOURCE_TAG,public_candidates)))
 return values

ALLOCATION_PAGE=128

def allocation_base(db,grade):
 # Source-only facts; the same selector and pin validation as allocation_index.
 from backend.practice_exports import pool
 from cdnc_catalogue_cache import unwrap
 db=unwrap(db)
 selected={kind:pool(db,grade,kind)for kind in('question_advanced','question_thinking')}
 metadata={r[0]:(r[1],r[2])for r in db.execute('SELECT m.version_id,m.practice_level,t.client_key FROM member_bank_levels_v1 m JOIN question_versions v ON v.id=m.version_id JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE q.grade_id=?',(grade,))}
 return {'selected':selected,'metadata':metadata,'ids':sorted(set().union(*map(set,selected.values())))}

def allocation_page(db,ids):
 from backend.learning_identity import keys_many
 from cdnc_catalogue_cache import unwrap
 return {str(k):sorted(v)for k,v in keys_many(unwrap(db),ids).items()}

def allocation_next(database,s,origin):
 # Each expensive prompt normalization page is its own invocation. Temporary
 # projections contain only public source identities, never learner histories.
 def tag(part):return api.packed(('cdnc-allocation-work-v1',sync.M['id'],5,part))
 key=api.packed(('allocation-index',5));work=s.get('allocationWork')
 def build():
  with api.connect(database)as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN');rev=revision(db)
   if list(rev)!=s['metadataRevision']:raise APIError('Source changed during paged allocation.',409)
   def stored(t):
    row=db.execute('SELECT payload_json FROM public_metadata_snapshots_v1 WHERE source_identity=? AND generation=? AND tag=?',(*rev,t)).fetchone()
    return row[0]if row else None
   prior=stored(key)
   if prior and prior.strip()!='null':return rev,'final',prior,True
   if work is None:return rev,'base',api.packed(allocation_base(db,5)),False
   base_raw=stored(tag('base'))
   if base_raw is None:raise APIError('Allocation base is missing.',409)
   base=json.loads(base_raw);ids=base['ids']
   if work['total']!=len(ids)or work['offset']>len(ids):raise APIError('Allocation cursor differs.',409)
   if work['offset']<len(ids):return rev,'page',api.packed(allocation_page(db,ids[work['offset']:work['offset']+ALLOCATION_PAGE])),False
   values={'selected':base['selected'],'metadata':base['metadata'],'identities':{}}
   for page in range(work['pages']):
    raw=stored(tag(page))
    if raw is None:raise APIError('Allocation identity page is missing.',409)
    records=json.loads(raw)
    if values['identities'].keys()&records.keys():raise APIError('Repeated allocation identity page.',409)
    values['identities'].update(records)
   if set(values['identities'])!={str(k)for k in ids}:raise APIError('Allocation identity coverage differs.',409)
   return rev,'final',api.packed(values),False
 rev,mode,payload,reused=database.run(build);gc.collect()
 if len(payload.encode())>8*1024*1024:raise APIError('Allocation projection exceeds safe bound.',409)
 def write(db,state):
  if state['phase']!='metadata_running'or state['metadataIndex']!=4 or state.get('allocationWork')!=work or revision(db)!=rev:raise APIError('Allocation cursor/source changed.',409)
  def store(t):db.execute('INSERT OR REPLACE INTO public_metadata_snapshots_v1 VALUES(?,?,?,?,?)',(*rev,t,payload,api.stamp()))
  if mode=='base':
   store(tag('base'));base=json.loads(payload);state['allocationWork']={'offset':0,'total':len(base['ids']),'pages':0}
  elif mode=='page':
   store(tag(work['pages']));state['allocationWork']={**work,'offset':min(work['total'],work['offset']+ALLOCATION_PAGE),'pages':work['pages']+1}
  else:
   if not reused:store(key)
   if work is not None:
    tags=[tag('base')]+[tag(n)for n in range(work['pages'])]
    db.execute('DELETE FROM public_metadata_snapshots_v1 WHERE source_identity=? AND generation=? AND tag IN(SELECT value FROM json_each(?))',(*rev,api.packed(tags)))
   state.pop('allocationWork',None)
   state['metadataProofs'].append({'tag':['allocation-index',5],'sha256':sync.sha(payload.encode()),'bytes':len(payload.encode()),'reused':reused,'boundedIdentityPages':work['pages']if work else 0});state['metadataIndex']=5
  return {}
 _,state=sync.bounded(database,write,origin);return sync.public(state)

LEGACY_PAGE=32

def legacy_base(db,grade):
 from cdnc_catalogue_cache import unwrap
 return [list(r)for r in unwrap(db).execute("SELECT v.id,q.id,v.revision,v.difficulty FROM questions q JOIN question_versions v ON v.question_id=q.id JOIN topics t ON t.id=q.topic_id WHERE q.grade_id=? AND v.status='published' AND v.difficulty IN(1,2,3,4) AND v.curriculum_week<=35 AND t.client_key IS NOT NULL ORDER BY q.id,v.revision",(grade,))]

def legacy_page(db,candidates):
 from cdnc_catalogue_cache import unwrap
 from backend.question_source_batch import SourceBatch
 from backend.question_access import allowed
 db=unwrap(db);ids=[r[0]for r in candidates]
 native={r[0]for r in db.execute('SELECT version_id FROM cdnc_question_versions_v1 WHERE version_id IN(SELECT value FROM json_each(?))',(api.packed(ids),))}
 source=SourceBatch(db,ids)if db.in_transaction else db
 result=[]
 for vid,qid,rev,level in candidates:
  roles=[role for role in('Free','VIP','VIP+')if allowed(source,vid,session={'student_id':-1,'account_id':-1},purpose='practice',projected_tier=role)]
  if roles:result.append([vid,qid,rev,level,roles,vid in native and 'VIP+'in roles])
 return result

def legacy_next(database,s,origin,grade):
 def tag(part):return api.packed(('cdnc-legacy-work-v1',sync.M['id'],grade,part))
 key=api.packed(('legacy-stock',grade));work=s.get('legacyWork')
 def build():
  with api.connect(database)as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN');rev=revision(db)
   if list(rev)!=s['metadataRevision']:raise APIError('Source changed during paged legacy facts.',409)
   def stored(t):
    row=db.execute('SELECT payload_json FROM public_metadata_snapshots_v1 WHERE source_identity=? AND generation=? AND tag=?',(*rev,t)).fetchone();return row[0]if row else None
   prior=stored(key)
   if prior and prior.strip()!='null':return rev,'final',prior,True
   if work is None:return rev,'base',api.packed(legacy_base(db,grade)),False
   raw=stored(tag('base'))
   if raw is None:raise APIError('Legacy base is missing.',409)
   base=json.loads(raw)
   if work['total']!=len(base)or work['offset']>len(base):raise APIError('Legacy cursor differs.',409)
   if work['offset']<len(base):return rev,'page',api.packed(legacy_page(db,base[work['offset']:work['offset']+LEGACY_PAGE])),False
   values=[]
   for page in range(work['pages']):
    raw=stored(tag(page))
    if raw is None:raise APIError('Legacy source page is missing.',409)
    values.extend(json.loads(raw))
   if len({r[0]for r in values})!=len(values):raise APIError('Repeated legacy source page.',409)
   return rev,'final',api.packed(values),False
 rev,mode,payload,reused=database.run(build);gc.collect()
 if len(payload.encode())>8*1024*1024:raise APIError('Legacy projection exceeds safe bound.',409)
 def write(db,state):
  if state['phase']!='metadata_running'or state['metadataIndex']!=s['metadataIndex']or state.get('legacyWork')!=work or revision(db)!=rev:raise APIError('Legacy cursor/source changed.',409)
  def store(t):db.execute('INSERT OR REPLACE INTO public_metadata_snapshots_v1 VALUES(?,?,?,?,?)',(*rev,t,payload,api.stamp()))
  if mode=='base':store(tag('base'));state['legacyWork']={'grade':grade,'offset':0,'total':len(json.loads(payload)),'pages':0}
  elif mode=='page':store(tag(work['pages']));state['legacyWork']={**work,'offset':min(work['total'],work['offset']+LEGACY_PAGE),'pages':work['pages']+1}
  else:
   if not reused:store(key)
   if work is not None:db.execute('DELETE FROM public_metadata_snapshots_v1 WHERE source_identity=? AND generation=? AND tag IN(SELECT value FROM json_each(?))',(*rev,api.packed([tag('base')]+[tag(n)for n in range(work['pages'])])))
   state.pop('legacyWork',None);state['metadataProofs'].append({'tag':['legacy-stock',grade],'sha256':sync.sha(payload.encode()),'bytes':len(payload.encode()),'reused':reused,'boundedSourcePages':work['pages']if work else 0});state['metadataIndex']+=1
  return {}
 _,state=sync.bounded(database,write,origin);return sync.public(state)

def metadata_next(database):
 from backend.read_memo import ReadMemo
 origin=sync.usage(database);s=sync.get(database)
 if s['phase']=='complete':return sync.public(s)
 if s['phase']!='metadata_running'or s.get('auditStatus')!='complete':raise APIError('Preservation audit must finish first.',409)
 if not sync.available(s):raise APIError('Catalogue budget reserve reached.',429)
 gc.collect()
 if s['metadataIndex']==4:return allocation_next(database,s,origin)
 if s['metadataIndex']in(3,12,19,26,33):return legacy_next(database,s,origin,{3:5,12:1,19:2,26:3,33:4}[s['metadataIndex']])
 def build():
  with api.connect(database)as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN');rev=revision(db)
   if list(rev)!=s['metadataRevision']:raise APIError('Source changed during catalogue delivery.',409)
   items=projections(ReadMemo(db));i=s['metadataIndex']
   if i>=len(items):return rev,items,None,None,None
   tag,builder=items[i];key=api.packed(tag)
   prior=db.execute("SELECT payload_json FROM public_metadata_snapshots_v1 WHERE source_identity=? AND generation=? AND tag=? AND trim(payload_json,char(9)||char(10)||char(13)||' ')<>'null'",(*rev,key)).fetchone()
   if prior:payload=prior[0]
   else:
    from backend.cdnc_school import SOURCE_TAG
    from cdnc_catalogue_cache import public_payload
    values=builder(ReadMemo(db))
    payload=public_payload(values)if tag==SOURCE_TAG else api.packed(values)
   if payload=='null'or len(payload.encode())>8*1024*1024:raise APIError('Catalogue projection exceeds the safe cell bound.',409)
   return rev,items,key,payload,bool(prior)
 rev,items,key,payload,prior=database.run(build)
 gc.collect()
 def write(db,state):
  if state['phase']!='metadata_running'or state['metadataIndex']!=s['metadataIndex']or revision(db)!=rev:raise APIError('Catalogue cursor/source changed.',409)
  if key is not None:
   if not prior:db.execute('INSERT OR REPLACE INTO public_metadata_snapshots_v1 VALUES(?,?,?,?,?)',(*rev,key,payload,api.stamp()))
   state['metadataProofs'].append({'tag':json.loads(key),'sha256':sync.sha(payload.encode()),'bytes':len(payload.encode()),'reused':prior});state['metadataIndex']+=1
  if state['metadataIndex']==len(items):
   # Future deliveries are not complete until their fast export index is ready.
   # Keep the same ledger/cap and bound each extra step to 128 source versions.
   # Completed historical jobs remain complete and are never reopened here.
   from backend.export_selection_index import pending,step
   grade=pending(db)
   if grade is not None:
    state['exportIndexPreparation']=step(db,grade)
    return {}
   state.pop('exportIndexPreparation',None)
   physical=getattr(db,'public_metadata_tag',lambda v:v)
   for tag,_ in items:
    if not db.execute("SELECT 1 FROM public_metadata_snapshots_v1 WHERE source_identity=? AND generation=? AND tag=? AND trim(payload_json,char(9)||char(10)||char(13)||' ')<>'null'",(*rev,physical(api.packed(tag)))).fetchone():raise APIError('A required catalogue projection is missing.',409)
   if sync.defaults(db)!=state['before']['defaults']or list(db.execute('PRAGMA foreign_key_check')):raise APIError('Final preservation checks failed.',409)
   state.update(phase='complete',metadataPhase='complete',nextWake=None,completedAt=datetime.now(timezone.utc).isoformat(),completionAudit={'oldLearningRowsPreserved':True,'defaultRowsPreserved':state['before']['defaults']['rows'],'foreignKeyErrors':0,'learnerTablesWritten':0,'reviewedRevisionsInserted':state.get('reviewInserted',0),'catalogueProjections':len(items),'sourceRevision':list(rev)})
  return {}
 _,state=sync.bounded(database,write,origin);return sync.public(state)

def final_report(database):
 s=sync.get(database)
 if s.get('phase')!='complete':raise APIError('Delivery is not complete.',409)
 def read():
  with api.connect(database)as db:
   db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
   if list(revision(db))!=s['metadataRevision']:raise APIError('Catalogue source has changed.',409)
   rows=[dict(r)for r in db.execute('SELECT q.grade_id AS grade,count(*) AS versions,count(DISTINCT c.source_question_id)AS sourceIds FROM cdnc_question_versions_v1 c JOIN question_versions v ON v.id=c.version_id JOIN questions q ON q.id=v.question_id GROUP BY q.grade_id')]
   from backend.cdnc_bank import candidate_metadata
   selected={str(g):len(candidate_metadata(db,g))for g in range(1,6)}
   return {'passed':sync.defaults(db)==s['before']['defaults']and not list(db.execute('PRAGMA foreign_key_check')),'state':sync.public(s),'byGrade':rows,'selectableByGrade':selected,'defaultChoices':sync.defaults(db),'sourceRevision':list(revision(db))}
 origin=sync.usage(database);result=database.run(read)
 sync.bounded(database,lambda db,state:{},origin)
 return result
