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

def metadata_next(database):
 from backend.read_memo import ReadMemo
 origin=sync.usage(database);s=sync.get(database)
 if s['phase']=='complete':return sync.public(s)
 if s['phase']!='metadata_running'or s.get('auditStatus')!='complete':raise APIError('Preservation audit must finish first.',409)
 if not sync.available(s):raise APIError('Catalogue budget reserve reached.',429)
 gc.collect()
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
