"""Resumable, revision-bound preservation baseline for a subsequent delivery.

Snapshots only the eleven fixed content tables; never edits an existing job or
learning row. Staging remains closed until the complete baseline is durable.
"""
import json
from datetime import datetime,timezone
from backend.platform_api import APIError
from sqlite_storage import Connection
import cdnc_public_intake as sync

def revision(db):
 return list(db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone())

def initialize(database):
 sync.config();prior=sync.get(database)
 if prior:return sync.public(prior)
 if sync.size(database)+sync.M['sourceAssetBytes']+sync.M['sourcePayloadCompressedBytes']>sync.policy()['maxDatabaseBytes']-67108864:raise APIError('Delivery would consume the storage reserve.',409)
 def write():
  db=Connection(database);measured=sync.usage(database)
  retained=sync.M.get('retainedAccounting');retained_state=None
  if sync.exists(db,sync.JOBS):
   # A new delivery cannot hide another unfinished content job.
   for row in db.execute('SELECT id,data_json FROM '+sync.JOBS):
    other=json.loads(row[1])
    if row[0]!=sync.M['id']and other.get('phase')!='complete':raise APIError('Another content delivery is unfinished.',409)
    if retained and row[0]==retained['manifestId']:retained_state=other
  if retained and (not retained_state or any(retained_state[k]!=retained[k]for k in ('read','written'))):raise APIError('Prior delivery accounting changed; review the manifest.',409)
  content={}
  for name in sorted(sync.CONTENT):
   cols=[r['name']for r in db.execute('PRAGMA table_info('+sync.q(name)+')')]
   if not cols:raise APIError('Required learning table missing: '+name,409)
   details=list(db.execute("PRAGMA table_list('"+name+"')"))
   if any(r['name']==name and r['wr']for r in details):raise APIError('Learning baseline requires a stable row key.',409)
   maximum=db.execute('SELECT coalesce(max(_rowid_),0)FROM '+sync.q(name)).fetchone()[0]
   content[name]={'maxRowid':maximum,'columns':cols}
  before={'defaults':sync.defaults(db),'content':content}
  sync.cmd(db,'CREATE TABLE IF NOT EXISTS '+sync.JOBS+'(id TEXT PRIMARY KEY,data_json TEXT NOT NULL)')
  sync.cmd(db,'CREATE TABLE IF NOT EXISTS '+sync.PARTS+'(job_id TEXT NOT NULL,part INTEGER NOT NULL,sha256 TEXT NOT NULL,payload BLOB NOT NULL,PRIMARY KEY(job_id,part))')
  current=sync.usage(database)
  state={'phase':'initializing','manifestId':sync.M['id'],'records':sync.M['recordCount'],'part':0,'offset':0,'processed':0,'inserted':0,'unchanged':0,'eligible':0,'draft':0,
         'day':sync.day(),'written':current[0]-measured[0]+30+(retained['written']if retained else 0),'read':current[1]-measured[1]+30+(retained['read']if retained else 0),'before':before,'error':None,'nextWake':None,
         'baselineTable':0,'baselineRowid':0,'auditHashes':[],'baselineRevision':revision(db),'baselineStatus':'pending'}
  sync.cmd(db,'INSERT INTO '+sync.JOBS+' VALUES(?,?)',(sync.M['id'],sync.packed(state)))
  return state
 return sync.public(database.transaction(write)['result'])

def next_page(database):
 def write(db,state):
  if state['phase']=='staging'and state.get('baselineStatus')=='complete':return {}
  if state['phase']!='initializing':raise APIError('Preservation baseline is not active.',409)
  if revision(db)!=state['baselineRevision']:raise APIError('Learning source changed during baseline capture.',409)
  names=sorted(state['before']['content']);name=names[state['baselineTable']];old=state['before']['content'][name]
  cols=[r['name']for r in db.execute('PRAGMA table_info('+sync.q(name)+')')]
  if cols!=old['columns']:raise APIError('Learning schema changed during baseline capture.',409)
  last=state['baselineRowid'];finished=False
  for _ in range(16 if name=='local_lesson_assets'else 1):
   limit=1 if name=='local_lesson_assets'else 160
   rows=list(db.execute('SELECT _rowid_ AS __audit_key,* FROM '+sync.q(name)+' WHERE _rowid_>? AND _rowid_<=? ORDER BY _rowid_ LIMIT '+str(limit),(last,old['maxRowid'])))
   for row in rows:
    data=[]
    for col in cols:
     v=row[col];data.append({'blob':sync.sha(bytes(v)),'bytes':len(v)}if isinstance(v,(bytes,bytearray,memoryview))else v)
    state['auditHashes'].append(sync.sha(data));last=row['__audit_key']
   if len(rows)<limit:finished=True;break
  state['baselineRowid']=last
  if finished:
   old.update(rows=len(state['auditHashes']),sha256=sync.sha(sorted(state['auditHashes'])))
   state.update(baselineTable=state['baselineTable']+1,baselineRowid=0,auditHashes=[])
  if state['baselineTable']==len(names):
   if sync.defaults(db)!=state['before']['defaults']or list(db.execute('PRAGMA foreign_key_check')):raise APIError('Baseline default/foreign-key validation failed.',409)
   header={k:sync.M[k]for k in ['jobId','authorization','cutoffExclusive']};header['batchId']=header.pop('jobId');header.update(sourceManifestSHA=sync.M['id'],recordCount=sync.M['recordCount'],independentTeacherReview='pending')
   prior=db.execute('SELECT manifest_sha256 FROM cdnc_bank_batches_v1 WHERE batch_id=?',(sync.M['jobId'],)).fetchone()
   if prior and prior[0]!=sync.bank.sha(header):raise APIError('Content batch seal differs.',409)
   sync.cmd(db,"INSERT OR IGNORE INTO cdnc_bank_batches_v1 VALUES(?,?,'user_authorized_import','pending',?,?)",(sync.M['jobId'],sync.bank.sha(header),sync.packed(header),datetime.now(timezone.utc).isoformat()))
   state.update(phase='staging',baselineStatus='complete')
  return {}
 _,state=sync.bounded(database,write);return sync.public(state)
