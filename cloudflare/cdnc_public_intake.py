"""Pinned content-only backfill. Free-plan budgets persist across UTC days.

Never updates an existing source/default or any learner/financial row. One
question is published atomically; the application stays available between ticks.
"""
import base64,hashlib,json,re,time,zlib
from datetime import datetime,timedelta,timezone
from pathlib import Path
from backend.platform_api import APIError
from backend import cdnc_bank as bank,cdnc_intake as intake
from sqlite_storage import Connection

FILE=Path(__file__).with_name('cdnc-sync-manifest.json')
M=json.loads(FILE.read_bytes())if FILE.exists()else None
REVIEW_FILE=Path(__file__).with_name('cdnc-review-manifest.json')
V=json.loads(REVIEW_FILE.read_bytes())if REVIEW_FILE.exists()else None
PAID_FILE=Path(__file__).with_name('cdnc-paid-budget.json')
P=json.loads(PAID_FILE.read_bytes())if PAID_FILE.exists()else None
_CONFIGURED=False
JOBS='_cdnc_sync_jobs_v1';PARTS='_cdnc_sync_parts_v1'
CONTENT={'topics','questions','question_versions','cdnc_bank_batches_v1','cdnc_question_versions_v1','cdnc_question_assets_v1','local_lesson_assets','local_lesson_versions','local_lesson_pins','member_bank_levels_v1','question_access_labels'}
COUNTERS={'practice_inventory_revision_v1','practice_history_work_v2','journey_control_v3'}
def packed(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha(v):return hashlib.sha256(v if isinstance(v,bytes)else packed(v).encode()).hexdigest()
START_AT=1798417800000 # User-approved 2026-12-28 07:30 Asia/Saigon.
REQUIRE_HEALTH_CONFIRMATION=True
COLD_READ_RESERVE=50000
COLD_WRITE_RESERVE=500
def policy():return {**M['policy'],**P['policy']}if P else M['policy']

def now_ms():return int(time.time()*1000)
def day():return datetime.now(timezone.utc).date().isoformat()
def tomorrow():return int((datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1,minutes=30)).timestamp()*1000)
def gate_due():
 if P:return START_AT if now_ms()<START_AT else 0
 daily=int(datetime.now(timezone.utc).replace(hour=0,minute=30,second=0,microsecond=0).timestamp()*1000)
 return max(START_AT,daily)if now_ms()<max(START_AT,daily)else 0
def held(s=None,phase='paused_until'):
 return {**public(s),'phase':phase,'nextWake':gate_due()or None,'resumeRequiresPublicHealth200':True}
def q(name):return '"'+name.replace('"','""')+'"'
def cmd(db,sql,args=()):return db.execute(sql,args)
def exists(db,name):
 known=getattr(db.database,'_cdnc_known_tables',None)
 if known is None:known=db.database._cdnc_known_tables=set()
 if name in known:return True
 found=bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table'AND name=?",(name,)).fetchone())
 if found:known.add(name)
 return found
def config():
 global _CONFIGURED
 if _CONFIGURED:return
 if not M or M.get('authorization')!='user_authorized_import':raise APIError('Content synchronization is not configured.',404)
 if M.get('id')!=sha({k:v for k,v in M.items()if k!='id'}):raise APIError('Content manifest seal mismatch.',409)
 p=M['policy']
 if not(0<p['dailyRowsWritten']<=60000 and 0<p['dailyRowsRead']<=1000000 and p['maxDatabaseBytes']<=943718400 and 1<=p['recordsPerTick']<=8):raise APIError('Unsafe content budget.',409)
 if P:
  if P.get('id')!=sha({k:v for k,v in P.items()if k!='id'})or P.get('authorization')!='user_20261230_paid_finish_bank'or P.get('baseManifestId')!=M['id']or P.get('accountId')!='3b2455eadd2dbfc383376898aceb0603'or P.get('verifiedPlan')!='Workers Paid':raise APIError('Paid delivery budget authorization differs.',409)
  paid=policy()
  if not(0<paid['dailyRowsRead']<=50000000 and 0<paid['dailyRowsWritten']<=1000000 and paid['maxDatabaseBytes']<=2147483648 and 1<=paid['recordsPerTick']<=8):raise APIError('Paid delivery budget is unsafe.',409)
  recovery=P.get('meterRecovery')
  if recovery and(recovery.get('authorization')!='provider_informed_loss_reserve_v1'or recovery.get('manifestId')!=M['id']or not re.fullmatch('[a-f0-9]{64}',recovery.get('providerProofSHA',''))or type(recovery.get('readReserve'))is not int or not 1000000<=recovery['readReserve']<=8000000 or type(recovery.get('writeReserve'))is not int or not 500<=recovery['writeReserve']<=10000):raise APIError('Invalid metering recovery reserve.',409)
  if recovery:
   expected=recovery.get('expectedState',{})
   if set(expected)!={'phase','metadataIndex','meterEpoch','read','written'}or expected['phase']!='metadata_running'or expected['metadataIndex']!=26 or not isinstance(expected['meterEpoch'],str)or any(type(expected[k])is not int or expected[k]<0 for k in('read','written')):raise APIError('Metering reconciliation requires one exact saved cursor.',409)
 if V:
  if V.get('authorization')!='user_20261228_process_all_drafts'or V.get('id')!=sha({k:v for k,v in V.items()if k!='id'})or V.get('baseManifestId')!=M['id']:raise APIError('Draft review manifest seal mismatch.',409)
  if len(set(V['sourceQuestionIds']))!=V['recordCount']or sum(p['records']for p in V['parts'])!=V['recordCount']or V.get('preserveOldVersionsAndDefaults')is not True:raise APIError('Unsafe draft review manifest.',409)
 _CONFIGURED=True
def usage(database):
 s=database.metrics.snapshot()
 if not s.get('enabled')or s.get('engine')!='workerd'or s.get('observationLoss')or s.get('dropped'):raise APIError('Physical SQL metering is unavailable; synchronization is paused.',503)
 return tuple(sum(v.get(k,0)for v in s['series'].values())for k in ('rowsWritten','rowsRead','unknownRows','partialCursors','consumeErrors'))
def size(database):
 try:return int(database.storage.sql.databaseSize)
 except (AttributeError,TypeError,ValueError):raise APIError('Storage measurement unavailable; synchronization is paused.',503)
def get(database):
 db=Connection(database)
 if not exists(db,JOBS):return None
 row=db.execute('SELECT data_json FROM '+JOBS+' WHERE id=?',(M['id'],)).fetchone()
 return json.loads(row[0])if row else None
def public(s):
 value={k:v for k,v in s.items()if k not in('before','auditHashes')}if s else{'phase':'not_started','manifestId':M['id'],'records':M['recordCount']}
 if P:value.update(budgetProfile='workers_paid_verified_20261230',budgetPeriod=P['budgetPeriod'],budget=policy())
 return value
def allowance(s):
 return(s['written'],s['read'])if P or s['day']==day()else(0,0)
def available(s):
 w,r=allowance(s);return w+policy()['writeHeadroom']<policy()['dailyRowsWritten']and r+max(200000,policy()['readHeadroom'])<policy()['dailyRowsRead']
def metered_charge(database,s,before,after):
 epoch=str(database.metrics.started)+':'+str(getattr(database.metrics,'epoch',0))
 same=s.get('meterEpoch')==epoch and (P or s['day']==day())
 last=s.get('meterLast')
 if same and isinstance(last,list)and len(last)==2:
  delta=[max(after[i]-before[i],after[i]-last[i])for i in (0,1)]
 else:
  # A metadata invocation can read much more than an eight-question chunk.
  # Retain a conservative allowance for work lost with the previous isolate.
  reserve=8000000 if P and s.get('phase')=='metadata_running'else COLD_READ_RESERVE
  write_reserve=COLD_WRITE_RESERVE
  recovery=P.get('meterRecovery')if P else None
  if recovery and s.get('meterRecoveryApplied')!=recovery['providerProofSHA']and all(s.get(k)==v for k,v in recovery['expectedState'].items()):
   # One sealed reconciliation: preserve every prior ledger charge and cap.
   # Account-wide provider counters inform this deliberately larger reserve.
   reserve=recovery['readReserve'];write_reserve=recovery['writeReserve']
  delta=[after[0]-before[0]+write_reserve,after[1]-before[1]+reserve]
 marker={'meterEpoch':epoch,'meterLast':list(after[:2])}
 if not same and recovery and s.get('meterRecoveryApplied')!=recovery['providerProofSHA']and all(s.get(k)==v for k,v in recovery['expectedState'].items()):marker['meterRecoveryApplied']=recovery['providerProofSHA']
 return delta,marker
def bounded(database,action,origin=None):
 observed={}
 origin=usage(database)if origin is None else origin
 def write():
  db=Connection(database);s=get(database)
  if not s:raise APIError('Initialize content synchronization first.',409)
  if not available(s):raise APIError('Daily synchronization allowance reached; application reserve is preserved.',429)
  if size(database)>policy()['maxDatabaseBytes']-2097152:raise APIError('Free storage reserve reached; synchronization is paused.',409)
  before=origin;result=action(db,s);after=usage(database)
  delta,marker=metered_charge(database,s,before,after)
  observed.update(written=delta[0]+20,read=delta[1]+20,marker=marker)
  if any(after[i]>before[i]for i in (2,3,4)):raise APIError('Incomplete SQL observation; synchronization is paused.',503)
  w,r=allowance(s);s.update(day=day(),written=w+delta[0]+10,read=r+delta[1]+10,**marker)
  if s['written']>policy()['dailyRowsWritten']or s['read']>policy()['dailyRowsRead']:raise APIError('Synchronization budget exceeded.',429)
  cmd(db,'UPDATE '+JOBS+' SET data_json=?WHERE id=?',(packed(s),M['id']));return result,s
 try:return database.transaction(write)['result']
 except APIError as error:
  # Rolled-back SQL still consumes provider quota. Persist that cost after the
  # question transaction rolls back, so future alarms never repeat the batch
  # against a stale allowance in the same UTC day.
  if observed:
   def charge():
    db=Connection(database);s=get(database);w,r=allowance(s);s.update(day=day(),written=w+observed['written'],read=r+observed['read'],**observed['marker'])
    if error.status==429:s.update(phase='paused_quota',nextWake=tomorrow())
    else:s.update(phase='failed',nextWake=None,error={'type':type(error).__name__,'message':str(error)[:200]})
    cmd(db,'UPDATE '+JOBS+' SET data_json=? WHERE id=?',(packed(s),M['id']))
   database.transaction(charge)
  raise
def metadata_deferred(database):
 # Every appended version invalidates all public projections. Rebuilding
 # those banks between chunks is quadratic and immediately obsolete. Keep
 # the durable metadata request held until a separately budgeted rebuild;
 # HTTP selectors still read the current source on a snapshot cache miss.
 if M is None or not hasattr(database,'storage'):return False
 s=get(database)
 return bool(s)and s.get('metadataPhase')!='complete'

def defaults(db):
 rows=[tuple(r)for r in db.execute('SELECT * FROM cdnc_response_defaults_v1 ORDER BY core_id')]
 return {'rows':len(rows),'sha256':sha(rows)}
def prefix(db,name,maximum=None):
 cols=[r['name']for r in db.execute('PRAGMA table_info('+q(name)+')')];details=list(db.execute("PRAGMA table_list('"+name+"')"))
 if any(r['name']==name and r['wr']for r in details):raise APIError('Content audit requires an explicit stable row key.',409)
 maximum=db.execute('SELECT coalesce(max(_rowid_),0)FROM '+q(name)).fetchone()[0]if maximum is None else maximum
 hashes=[];last=0
 while True:
  limit=1 if name=='local_lesson_assets'else 50
  rows=list(db.execute('SELECT _rowid_ AS __audit_key,* FROM '+q(name)+' WHERE _rowid_>? AND _rowid_<=? ORDER BY _rowid_ LIMIT '+str(limit),(last,maximum)))
  if not rows:break
  for row in rows:
   data=[]
   for col in cols:
    v=row[col];data.append({'blob':sha(bytes(v)),'bytes':len(v)}if isinstance(v,(bytes,bytearray,memoryview))else v)
   hashes.append(sha(data));last=row['__audit_key']
 return {'maxRowid':maximum,'rows':len(hashes),'sha256':sha(sorted(hashes)),'columns':cols}
class ContentOnly:
 def __init__(self,db):self.db=db
 def __getattr__(self,name):return getattr(self.db,name)
 def execute(self,sql,args=()):
  word=sql.lstrip().split(None,1)[0].upper()
  if word!='SELECT':
   m=re.match(r'(?is)^\s*INSERT(?:\s+OR\s+IGNORE)?\s+INTO\s+["`\[]?([a-z_0-9]+)',sql)
   if not m or m[1]not in CONTENT:raise APIError('Content operation may only append approved learning rows.',409)
  return self.db.execute(sql,args)
def initialize(database):
 if M and M.get("boundedInitialization"):
  from cdnc_bootstrap import initialize as start
  return start(database)
 config();db=Connection(database);old=get(database)
 if old:return public(old)
 if size(database)+M['sourceAssetBytes']+M['sourcePayloadCompressedBytes']>policy()['maxDatabaseBytes']-67108864:raise APIError('Staging would consume the Free storage reserve.',409)
 def write():
  db=Connection(database)
  measured=usage(database)
  before={'defaults':defaults(db),'content':{name:prefix(db,name)for name in sorted(CONTENT)}}
  cmd(db,'CREATE TABLE IF NOT EXISTS '+JOBS+'(id TEXT PRIMARY KEY,data_json TEXT NOT NULL)')
  cmd(db,'CREATE TABLE IF NOT EXISTS '+PARTS+'(job_id TEXT NOT NULL,part INTEGER NOT NULL,sha256 TEXT NOT NULL,payload BLOB NOT NULL,PRIMARY KEY(job_id,part))')
  current=usage(database)
  s={'phase':'staging','manifestId':M['id'],'records':M['recordCount'],'part':0,'offset':0,'processed':0,'inserted':0,'unchanged':0,'eligible':0,'draft':0,'day':day(),'written':current[0]-measured[0]+30,'read':current[1]-measured[1]+30,'before':before,'error':None,'nextWake':None}
  cmd(db,'INSERT INTO '+JOBS+' VALUES(?,?)',(M['id'],packed(s)))
  header={k:M[k]for k in ['jobId','authorization','cutoffExclusive']};header['batchId']=header.pop('jobId');header.update(sourceManifestSHA=M['id'],recordCount=M['recordCount'],independentTeacherReview='pending')
  prior=db.execute('SELECT manifest_sha256 FROM cdnc_bank_batches_v1 WHERE batch_id=?',(M['jobId'],)).fetchone()
  if prior and prior[0]!=bank.sha(header):raise APIError('Existing content batch has a different seal.',409)
  cmd(db,"INSERT OR IGNORE INTO cdnc_bank_batches_v1 VALUES(?,?,'user_authorized_import','pending',?,?)",(M['jobId'],bank.sha(header),packed(header),datetime.now(timezone.utc).isoformat()))
  return s
 return public(database.transaction(write)['result'])
def assets(database,items):
 if not isinstance(items,list)or not 1<=len(items)<=12:raise APIError('Invalid asset batch.',409)
 values=[]
 for item in items:
  if not isinstance(item,dict)or set(item)!={'sha256','base64'}or item['sha256']not in M['assets']:raise APIError('Unsealed asset.',409)
  spec=M['assets'][item['sha256']]
  try:raw=base64.b64decode(item['base64'],validate=True)
  except (ValueError,TypeError):raise APIError('Invalid asset encoding.',409)from None
  if len(raw)!=spec['bytes']or sha(raw)!=item['sha256']or not raw.startswith(b'\x89PNG\r\n\x1a\n'):raise APIError('Asset seal mismatch.',409)
  values.append((item['sha256'],spec['mime'],raw))
 def write(db,s):
  if s['phase']!='staging':raise APIError('Asset staging is closed.',409)
  for h,mime,raw in values:
   prior=db.execute('SELECT mime,payload FROM local_lesson_assets WHERE sha256=?',(h,)).fetchone()
   if prior:
    if prior['mime']!=mime or sha(bytes(prior['payload']))!=h:raise APIError('Existing asset pin mismatch.',409)
   else:cmd(db,'INSERT INTO local_lesson_assets VALUES(?,?,?)',(h,mime,raw))
  return {'accepted':len(values)}
 result,s=bounded(database,write);return {**result,**public(s)}
def segment(database,index,encoded):
 if type(index)is not int or not 0<=index<len(M['parts']):raise APIError('Unknown source segment.',409)
 try:data=base64.b64decode(encoded,validate=True)
 except (ValueError,TypeError):raise APIError('Invalid segment encoding.',409)from None
 spec=M['parts'][index]
 if len(data)!=spec['bytes']or sha(data)!=spec['sha256']:raise APIError('Segment seal mismatch.',409)
 def write(db,s):
  if s['phase']!='staging':raise APIError('Source staging is closed.',409)
  prior=db.execute('SELECT sha256 FROM '+PARTS+' WHERE job_id=?AND part=?',(M['id'],index)).fetchone()
  if prior and prior[0]!=spec['sha256']:raise APIError('Immutable segment differs.',409)
  cmd(db,'INSERT OR IGNORE INTO '+PARTS+' VALUES(?,?,?,?)',(M['id'],index,spec['sha256'],data));return {'acceptedPart':index}
 result,s=bounded(database,write);return {**result,**public(s)}
def inventory(database):
 db=Connection(database);present={r['sha256']:(r['mime'],r['bytes'])for r in db.execute('SELECT sha256,mime,length(payload)AS bytes FROM local_lesson_assets')if r['sha256']in M['assets']};valid=[]
 for h,(mime,n)in present.items():
  if n!=M['assets'][h]['bytes']or mime!=M['assets'][h]['mime']:raise APIError('Existing asset metadata differs.',409)
  valid.append(h)
 parts=[r[0]for r in db.execute('SELECT part FROM '+PARTS+' WHERE job_id=?',(M['id'],))]if exists(db,PARTS)else[]
 return {'state':public(get(database)),'assetsPresent':valid,'partsPresent':parts,'databaseBytes':size(database)}
def seal(database):
 inv=inventory(database)
 if len(inv['assetsPresent'])!=len(M['assets'])or sorted(inv['partsPresent'])!=list(range(len(M['parts']))):raise APIError('Staged source material is incomplete.',409)
 def write(db,s):
  if s['phase']=='complete':return {}
  if s['phase']not in('staging','running','paused_quota'):raise APIError('Synchronization needs operator review.',409)
  s.update(phase='running',error=None,nextWake=int(time.time()*1000)+1000);return {}
 _,s=bounded(database,write);return public(s)
def read_segment(database,manifest,index):
 row=Connection(database).execute('SELECT payload,sha256 FROM '+PARTS+' WHERE job_id=?AND part=?',(manifest['id'],index)).fetchone();spec=manifest['parts'][index]
 if not row:raise APIError('Staged segment is missing.',409)
 compressed=bytes(row['payload'])
 if sha(compressed)!=spec['sha256']or row['sha256']!=spec['sha256']:raise APIError('Staged segment changed.',409)
 z=zlib.decompressobj();raw=z.decompress(compressed,spec['rawBytes']+1)
 if len(raw)!=spec['rawBytes']or not z.eof or z.unconsumed_tail or z.unused_data:raise APIError('Invalid staged compression.',409)
 rows=json.loads(raw)
 if not isinstance(rows,list)or len(rows)!=spec['records']:raise APIError('Invalid staged record count.',409)
 return rows

def load_part(database,index):return read_segment(database,M,index)

def review_write_ready(s):
 if gate_due():raise APIError('Draft review staging is paused until 07:30 Vietnam time.',423)
 if not V or s['phase']not in('paused_operator','staging'):raise APIError('Pause the existing queue before staging reviewed revisions.',409)

def review_segment(database,index,encoded):
 if gate_due():raise APIError('Reviewed content intake is paused until 07:30 Vietnam time.',423)
 if not V or type(index)is not int or not 0<=index<len(V['parts']):raise APIError('Unknown review segment.',409)
 try:raw=base64.b64decode(encoded,validate=True)
 except(ValueError,TypeError):raise APIError('Invalid review segment encoding.',409)from None
 spec=V['parts'][index]
 if len(raw)!=spec['bytes']or sha(raw)!=spec['sha256']:raise APIError('Review segment seal mismatch.',409)
 def write(db,s):
  review_write_ready(s)
  prior=db.execute('SELECT sha256 FROM '+PARTS+' WHERE job_id=?AND part=?',(V['id'],index)).fetchone()
  if prior and prior[0]!=spec['sha256']:raise APIError('Immutable review segment differs.',409)
  cmd(db,'INSERT OR IGNORE INTO '+PARTS+' VALUES(?,?,?,?)',(V['id'],index,spec['sha256'],raw));return {'acceptedReviewPart':index}
 result,s=bounded(database,write);return {**result,**public(s)}

def review_assets(database,items):
 if gate_due():raise APIError('Reviewed content intake is paused until 07:30 Vietnam time.',423)
 if not V or not isinstance(items,list)or not 1<=len(items)<=12:raise APIError('Invalid reviewed asset batch.',409)
 values=[]
 for item in items:
  if not isinstance(item,dict)or set(item)!={'sha256','base64'}or item['sha256']not in V['assets']:raise APIError('Unsealed reviewed asset.',409)
  try:raw=base64.b64decode(item['base64'],validate=True)
  except(ValueError,TypeError):raise APIError('Invalid reviewed asset encoding.',409)from None
  h=item['sha256'];spec=V['assets'][h]
  if len(raw)!=spec['bytes']or sha(raw)!=h or not raw.startswith(b'\x89PNG\r\n\x1a\n'):raise APIError('Reviewed asset seal mismatch.',409)
  values.append((h,spec['mime'],raw))
 def write(db,s):
  review_write_ready(s)
  for h,mime,raw in values:
   prior=db.execute('SELECT mime,payload FROM local_lesson_assets WHERE sha256=?',(h,)).fetchone()
   if prior and(prior['mime']!=mime or sha(bytes(prior['payload']))!=h):raise APIError('Existing reviewed asset pin differs.',409)
   cmd(db,'INSERT OR IGNORE INTO local_lesson_assets VALUES(?,?,?)',(h,mime,raw))
  return {'acceptedReviewAssets':len(values)}
 result,s=bounded(database,write);return {**result,**public(s)}

def review_seal(database):
 if gate_due():raise APIError('Reviewed content intake is paused until 07:30 Vietnam time.',423)
 def write(db,s):
  review_write_ready(s)
  for i,spec in enumerate(V['parts']):
   row=db.execute('SELECT sha256,length(payload)FROM '+PARTS+' WHERE job_id=?AND part=?',(V['id'],i)).fetchone()
   if not row or row[0]!=spec['sha256']or row[1]!=spec['bytes']:raise APIError('Review segments are incomplete.',409)
  for h,spec in V['assets'].items():
   row=db.execute('SELECT mime,length(payload)FROM local_lesson_assets WHERE sha256=?',(h,)).fetchone()
   if not row or tuple(row)!=(spec['mime'],spec['bytes']):raise APIError('Review assets are incomplete.',409)
  for h,spec in V.get('existingAssetPins',{}).items():
   row=db.execute('SELECT mime,payload FROM local_lesson_assets WHERE sha256=?',(h,)).fetchone()
   if not row or row[0]!=spec['mime']or len(bytes(row[1]))!=spec['bytes']or sha(bytes(row[1]))!=h:raise APIError('An original reviewed image is missing or differs.',409)
  for source,expected in V.get('existingDraftPins',{}).items():
   row=db.execute('SELECT raw_json FROM cdnc_question_versions_v1 WHERE source_question_id=? ORDER BY version_id DESC LIMIT 1',(source,)).fetchone()
   if not row or sha(json.loads(row[0]))!=expected:raise APIError('An original reviewed draft is missing or differs.',409)
  prior=db.execute('SELECT manifest_sha256 FROM cdnc_bank_batches_v1 WHERE batch_id=?',(V['jobId'],)).fetchone()
  if prior and prior[0]!=V['id']:raise APIError('Existing review batch has a different seal.',409)
  cmd(db,"INSERT OR IGNORE INTO cdnc_bank_batches_v1 VALUES(?,?,'user_authorized_import','pending',?,?)",(V['jobId'],V['id'],packed(V),datetime.now(timezone.utc).isoformat()))
  s.update(reviewId=V['id'],reviewReady=True,reviewProcessed=s.get('reviewProcessed',0),reviewPart=s.get('reviewPart',0),reviewOffset=s.get('reviewOffset',0),reviewInserted=s.get('reviewInserted',0));return {'reviewReady':True}
 result,s=bounded(database,write);return {**result,**public(s)}

def finish(db,s):
 if P:
  if s['processed']!=M['recordCount']or(V and s.get('reviewProcessed')!=V['recordCount']):raise APIError('Loaded delivery counts differ.',409)
  s.update(phase='content_loaded',auditStatus='pending',metadataPhase='held_for_budgeted_rebuild',nextWake=None)
  return
 if s['processed']!=M['recordCount']or defaults(db)!=s['before']['defaults']or list(db.execute('PRAGMA foreign_key_check')):raise APIError('Synchronization final invariants failed.',409)
 if V and s.get('reviewProcessed')!=V['recordCount']:raise APIError('Reviewed revisions are incomplete.',409)
 for name,old in s['before']['content'].items():
  if prefix(db,name,old['maxRowid'])!=old:raise APIError('An original learning row changed: '+name,409)
 s.update(phase='complete',metadataPhase='held_for_budgeted_rebuild',nextWake=None,completionAudit={'oldLearningRowsPreserved':True,'defaultRowsPreserved':s['before']['defaults']['rows'],'foreignKeyErrors':0,'learnerTablesWritten':0,'reviewedRevisionsInserted':s.get('reviewInserted',0)},completedAt=datetime.now(timezone.utc).isoformat())

def tick_review(database,origin):
 s=get(database)
 if not V:return public(s)
 if not s.get('reviewReady')or s.get('reviewId')!=V['id']:return {**public(s),'phase':'paused_review_staging','nextWake':None}
 part=s.get('reviewPart',0);rows=read_segment(database,V,part)
 def write(db,s):
  from backend import cdnc_review
  for record in rows[s.get('reviewOffset',0):s.get('reviewOffset',0)+policy()['recordsPerTick']]:
   q,p=record['q'],record['p']
   if q['question_id']not in V['sourceQuestionIds']or record['preparedSHA']!=sha({'q':q,'p':p}):raise APIError('Reviewed source seal mismatch.',409)
   row=cdnc_review.append_revision(ContentOnly(db),q,p,{},V['jobId']);s['reviewProcessed']+=1;s['reviewOffset']+=1
   if row['inserted']:s['reviewInserted']+=1;s['inserted']+=1;s['eligible']+=1
  if s['reviewOffset']==len(rows):s['reviewPart']+=1;s['reviewOffset']=0
  if s['reviewPart']==len(V['parts']):finish(db,s)
  else:s.update(phase='review_running',nextWake=now_ms()+1000)
  return {}
 _,s=bounded(database,write,origin);return public(s)
def tick(database,origin=None):
 if gate_due():return held()
 origin=usage(database)if origin is None else origin
 s=get(database)
 if not s or s['phase']not in('running','paused_quota','review_running'):return public(s)
 if REQUIRE_HEALTH_CONFIRMATION and s.get('healthConfirmedAt',0)<START_AT:return held(s,'paused_waiting_health')
 if not available(s):return {**public(s),'phase':'paused_quota','nextWake':tomorrow()}
 if not pin_index_ready(database):
  prepare_index(database,origin);origin=usage(database);s=get(database)
  if not available(s):return {**public(s),'phase':'paused_quota','nextWake':tomorrow()}
 if s['part']>=len(M['parts']):return tick_review(database,origin)if V else public(s)
 rows=load_part(database,s['part'])
 def write(db,s):
  current=rows[s['offset']:s['offset']+policy()['recordsPerTick']]
  for record in current:
   row=intake.append_prepared(ContentOnly(db),record['q'],record['p'],{},M['jobId']);s['processed']+=1
   if row['inserted']:
    s['inserted']+=1;s['eligible'if row['eligible']else'draft']+=1
   else:s['unchanged']+=1
   s['offset']+=1
  if s['offset']==len(rows):s['part']+=1;s['offset']=0
  if s['part']==len(M['parts']):
   if V:s.update(phase='review_running',nextWake=now_ms()+1000)
   else:finish(db,s)
  else:s.update(phase='running',nextWake=int(time.time()*1000)+1000)
  return {}
 _,s=bounded(database,write,origin);return public(s)
def _audit(database):
 db=Connection(database);s=get(database)
 if not s:raise APIError('Synchronization is not initialized.',409)
 if defaults(db)!=s['before']['defaults']:raise APIError('Existing default choices changed.',409)
 for name,old in s['before']['content'].items():
  if prefix(db,name,old['maxRowid'])!=old:raise APIError('An original learning row changed: '+name,409)
 return {'passed':True,'oldLearningRowsPreserved':True,'defaultRowsPreserved':s['before']['defaults']['rows'],'learnerTablesWritten':0,'state':public(s)}
def audit(database):return database.transaction(lambda:_audit(database))['result']
def control(database,resume):
 if resume and gate_due():raise APIError('Content intake is paused until 07:30 Vietnam time.',423)
 def write():
  before=usage(database);db=Connection(database);s=get(database)
  if s['phase']in('initializing','staging','complete','content_loaded','auditing','metadata_running'):raise APIError('This phase cannot be paused or resumed.',409)
  s.update(phase='running'if resume else'paused_operator',error=None,nextWake=(int(time.time()*1000)+1000 if available(s)else tomorrow())if resume else None)
  if resume:s['healthConfirmedAt']=now_ms()
  after=usage(database);w,r=allowance(s);s.update(day=day(),written=w+after[0]-before[0]+10,read=r+after[1]-before[1]+10)
  cmd(db,'UPDATE '+JOBS+' SET data_json=? WHERE id=?',(packed(s),M['id']));return s
 return public(database.transaction(write)['result'])

PIN_INDEX='cdnc_sync_lesson_pin_lookup_v1'
def pin_index_ready(database):
 if getattr(database,'_cdnc_pin_index_ready',False):return True
 row=Connection(database).execute("SELECT sql FROM sqlite_master WHERE type='index'AND name=?",(PIN_INDEX,)).fetchone()
 if not row:return False
 if row[0]!='CREATE INDEX '+PIN_INDEX+' ON local_lesson_pins(content_key,lesson_revision,version_id)':raise APIError('Existing lookup index differs.',409)
 database._cdnc_pin_index_ready=True;return True
def prepare_index(database,origin=None):
 if gate_due():raise APIError('Lookup preparation is paused until the approved intake window.',423)
 origin=usage(database)if origin is None else origin
 def write():
  db=Connection(database);s=get(database)
  if not s or s['phase']not in('staging','running','paused_operator','paused_quota','review_running'):raise APIError('Content synchronization is not active.',409)
  prior=db.execute("SELECT sql FROM sqlite_master WHERE type='index'AND name=?",(PIN_INDEX,)).fetchone()
  definition='CREATE INDEX '+PIN_INDEX+' ON local_lesson_pins(content_key,lesson_revision,version_id)'
  if prior:
   if prior[0]!=definition:raise APIError('Existing lookup index differs.',409)
   return {'prepared':True,'alreadyPresent':True,'state':public(s)}
  count=db.execute('SELECT count(*)FROM local_lesson_pins').fetchone()[0];w,r=allowance(s)
  if w+count+100>policy()['dailyRowsWritten']:raise APIError('Lookup index must wait for the next UTC day.',429)
  before=origin;cmd(db,definition);after=usage(database)
  delta,marker=metered_charge(database,s,before,after);s.update(day=day(),written=w+delta[0]+20,read=r+delta[1]+20,**marker)
  cmd(db,'UPDATE '+JOBS+' SET data_json=? WHERE id=?',(packed(s),M['id']))
  plan=[tuple(row)for row in db.execute('EXPLAIN QUERY PLAN SELECT version_id FROM local_lesson_pins WHERE content_key=?AND lesson_revision=?',('synthetic-nonexistent-key',1))]
  return {'prepared':True,'alreadyPresent':False,'indexedRows':count,'physicalWrites':after[0]-before[0],'plan':plan,'state':public(s)}
 result=database.transaction(write)['result'];database._cdnc_pin_index_ready=True;return result
def dispatch(database,body):
 config()
 if not isinstance(body,dict)or body.get('manifestId')!=M['id']:raise APIError('Content manifest identity mismatch.',409)
 action=body.get('action')
 if P and action in('audit-next','metadata-next','final-report')and set(body)=={'action','manifestId'}:
  from cdnc_paid_finish import audit_next,metadata_next,final_report
  return {'audit-next':audit_next,'metadata-next':metadata_next,'final-report':final_report}[action](database)
 if action=='initialize'and set(body)=={'action','manifestId'}:return initialize(database)
 if action=='initialize-next'and M.get('boundedInitialization')and set(body)=={'action','manifestId'}:
  from cdnc_bootstrap import next_page
  return next_page(database)
 if action=='status'and set(body)=={'action','manifestId'}:
  if gate_due():return held()
  s=get(database)
  return held(s,'paused_waiting_health')if s and s['phase']in('running','paused_quota','review_running')and REQUIRE_HEALTH_CONFIRMATION and s.get('healthConfirmedAt',0)<START_AT else public(s)
 if action=='inventory'and set(body)=={'action','manifestId'}:return inventory(database)
 if action=='assets'and set(body)=={'action','manifestId','items'}:return assets(database,body['items'])
 if action=='segment'and set(body)=={'action','manifestId','index','base64'}:return segment(database,body['index'],body['base64'])
 if action=='seal'and set(body)=={'action','manifestId'}:return seal(database)
 if action=='tick'and set(body)=={'action','manifestId'}:return tick(database)
 if action=='audit'and set(body)=={'action','manifestId'}:return audit(database)
 if action in('pause','resume')and set(body)=={'action','manifestId'}:return control(database,action=='resume')
 if action=='prepare-index'and set(body)=={'action','manifestId'}:return prepare_index(database)
 if action=='review-segment'and set(body)=={'action','manifestId','index','base64'}:return review_segment(database,body['index'],body['base64'])
 if action=='review-assets'and set(body)=={'action','manifestId','items'}:return review_assets(database,body['items'])
 if action=='review-seal'and set(body)=={'action','manifestId'}:return review_seal(database)
 raise APIError('Unknown content synchronization action.',404)
async def arm(owner,due):
 current=await owner.ctx.storage.getAlarm()
 if current is None or int(current)>due:await owner.ctx.storage.setAlarm(due)
def owns_job(owner):
 try:return str(owner.ctx.id)==str(owner.env.SCHOOLS.idFromName(owner.env.TENANT_KEY))
 except AttributeError:return False

def alarm_origin(owner):
 if M is None or not owns_job(owner)or gate_due():return None
 try:origin=usage(owner.database)
 except Exception:
  owner._cdnc_meter_unavailable=True;return None
 owner._cdnc_meter_unavailable=False;return origin
async def background(owner,origin=None):
 if M is None or not owns_job(owner)or getattr(owner,'_cdnc_sync_finished',False)or getattr(owner,'_cdnc_meter_unavailable',False):return
 if gate_due():
  await arm(owner,gate_due());return
 if getattr(owner,'_cdnc_storage_cooldown',0)>now_ms():return
 s=get(owner.database)
 if not s or s['phase']in('staging','complete','failed','paused_operator'):
  if s and s['phase']=='complete':owner._cdnc_sync_finished=True
  return
 try:
  result=tick(owner.database,origin)
  if result['phase']=='complete':owner._cdnc_sync_finished=True
  elif result.get('nextWake'):await arm(owner,int(result['nextWake']))
 except Exception as error:
  if isinstance(error,APIError)and error.status==429:await arm(owner,tomorrow());return
  text=str(error).lower()
  if 'quota'in text or 'daily limit'in text:
   owner._cdnc_storage_cooldown=tomorrow()
   try:await arm(owner,tomorrow())
   except Exception:pass
   return
  def fail():
   db=Connection(owner.database);s=get(owner.database);s.update(phase='failed',error={'type':type(error).__name__,'message':str(error)[:200]},nextWake=None);cmd(db,'UPDATE '+JOBS+' SET data_json=?WHERE id=?',(packed(s),M['id']))
  owner.database.transaction(fail)
