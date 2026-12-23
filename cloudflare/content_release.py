"""Sealed append-only public learning import; no learner tables or trigger drops."""
import base64,hashlib,json,re
from pathlib import Path
from backend.platform_api import APIError

ALLOWED=frozenset(('grades','topics','questions','question_versions','question_assets','school_paper_versions','school_question_versions','school_paper_items','local_lesson_versions','local_lesson_assets','local_lesson_pins','cdnc_bank_batches_v1','cdnc_question_versions_v1','cdnc_question_assets_v1','cdnc_response_defaults_v1','cdnc_response_variants_v1','member_bank_levels_v1','question_access_labels','question_access_legacy','question_access_policy','question_withdrawals_v1'))
file=Path(__file__).with_name('content-release-manifest.json')
MANIFEST=json.loads(file.read_bytes())if file.exists()else None
STATE='_content_release_v1';AUDITS='_content_release_audits_v1'
q=lambda x:'"'+x.replace('"','""')+'"'
def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def project(columns):
 result=[]
 for name in columns:
  col=q(name);result+=['typeof('+col+')',"CASE typeof("+col+") WHEN 'blob' THEN hex("+col+") WHEN 'real' THEN printf('%!.17g',"+col+") ELSE CAST("+col+' AS TEXT) END']
 return ','.join(result)
def one(database,sql,*args):return dict(database.storage.sql.exec(sql,*args).one())
def scalar(database,sql,*args):return next(iter(one(database,sql,*args).values()))
def command(database,sql,*args):
 # Consume the cursor completely so F16 records final physical row counters.
 list(database.storage.sql.exec(sql,*args).raw())
def state(database):
 if not list(database.storage.sql.exec("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",STATE)):return None
 rows=list(database.storage.sql.exec('SELECT id,next,complete,inserted_rows FROM '+STATE+' WHERE id=?',MANIFEST['id']))
 return dict(rows[0])if rows else None
def roots_empty(database):
 for table in ('family_accounts','accounts','students'):
  if scalar(database,'SELECT COUNT(*) AS n FROM '+q(table)):raise APIError('Public learners are present; content release requires a new preservation review.',409)
def decode(value):
 if value is None or isinstance(value,str):return value
 if not isinstance(value,dict)or len(value)!=1:raise APIError('Invalid content value.',409)
 if 'integer'in value and isinstance(value['integer'],str)and re.fullmatch(r'-?\d+',value['integer']):return int(value['integer'])
 if 'base64'in value and isinstance(value['base64'],str):return base64.b64decode(value['base64'],validate=True)
 raise APIError('Unsupported content value.',409)
def validate(configured):
 if not MANIFEST or not configured or configured!=MANIFEST.get('id'):raise APIError('Content release is disabled.',409)
 if not re.fullmatch(r'[a-f0-9]{64}',configured):raise APIError('Invalid content identity.',409)
 sealed={k:v for k,v in MANIFEST.items()if k!='id'}
 if hashlib.sha256(json.dumps(sealed,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()!=configured:
  raise APIError('Content manifest seal mismatch.',409)
 if set(MANIFEST['tables'])-ALLOWED:raise APIError('Content manifest contains a forbidden table.',409)
 for name,spec in MANIFEST['tables'].items():
  if not spec['pk']or not set(spec['pk'])<=set(spec['columns']):raise APIError('Invalid content primary key.',409)
  if any(not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',c)for c in spec['columns']):raise APIError('Invalid content column.',409)
def begin(database):
 old=state(database)
 if old:return old
 roots_empty(database)
 for name,spec in MANIFEST['tables'].items():
  cols=[r['name']for r in database.storage.sql.exec('PRAGMA table_info('+q(name)+')')]
  if cols!=spec['columns']:raise APIError('Content schema mismatch: '+name,409)
  if scalar(database,'SELECT COUNT(*) AS n FROM '+q(name))!=spec['beforeCount']:raise APIError('Content baseline count changed: '+name,409)
 def write():
  command(database,'CREATE TABLE IF NOT EXISTS '+STATE+'(id TEXT PRIMARY KEY,next INTEGER NOT NULL,complete INTEGER NOT NULL,inserted_rows INTEGER NOT NULL)')
  command(database,'CREATE TABLE IF NOT EXISTS '+AUDITS+'(release_id TEXT NOT NULL,name TEXT NOT NULL,rows INTEGER NOT NULL,sha256 TEXT NOT NULL,PRIMARY KEY(release_id,name))')
  command(database,'INSERT INTO '+STATE+' VALUES(?,0,0,0)',MANIFEST['id'])
 database.transaction(write);return state(database)
def migrate(database):
 roots_empty(database)
 database.initialize()
 count=scalar(database,'SELECT COUNT(*) AS n FROM schema_migrations')
 if 'migrationCount'in MANIFEST and count!=MANIFEST['migrationCount']:raise APIError('Canonical migration set is incomplete.',409)
 return {'migrated':True,'migrationCount':count,'applicationGateRemainsClosed':True}
def part(database,raw,payload):
 index=payload.get('index');s=state(database)
 if s is None:raise APIError('Begin content release first.',409)
 if type(index)is not int or not 0<=index<len(MANIFEST['parts']):raise APIError('Unknown content part.',409)
 expected=MANIFEST['parts'][index]
 if len(raw)!=expected['bytes']or hashlib.sha256(raw).hexdigest()!=expected['sha256']:raise APIError('Content part identity mismatch.',409)
 if index<s['next']:return {**s,'replayed':True,'inserted':0}
 if s['complete']or index!=s['next']:raise APIError('Content parts must be applied in order.',409)
 # This is a logical insert limit, never a claim about billed SQLite rows.
 # The deployer also checks account quota and observed F16 physical counters.
 if s['inserted_rows']+len(payload['rows'])>MANIFEST.get('maxInsertRows',10000):raise APIError('Content insertion limit reached.',429)
 def write():
  inserted=0
  for row in payload['rows']:
   name=row['table']
   if name not in MANIFEST['tables']:raise APIError('Forbidden content target.',409)
   spec=MANIFEST['tables'][name];cols=spec['columns'];values=[decode(v)for v in row['values']]
   if len(values)!=len(cols):raise APIError('Content arity mismatch.',409)
   pk=[values[cols.index(c)]for c in spec['pk']]
   where=' AND '.join(q(c)+' IS ?'for c in spec['pk'])
   old=list(database.storage.sql.exec('SELECT '+project(cols)+' FROM '+q(name)+' WHERE '+where,*pk).raw())
   if old:
    if len(old)!=1 or digest(list(old[0]))!=row['sha256']:raise APIError('Refusing to overwrite existing public content.',409)
    continue
   command(database,'INSERT INTO '+q(name)+'('+','.join(map(q,cols))+') VALUES('+','.join('?'for _ in cols)+')',*values)
   actual=list(database.storage.sql.exec('SELECT '+project(cols)+' FROM '+q(name)+' WHERE '+where,*pk).raw())
   if len(actual)!=1 or digest(list(actual[0]))!=row['sha256']:raise APIError('Stored content differs from the sealed row.',409)
   inserted+=1
  command(database,'DELETE FROM '+AUDITS+' WHERE release_id=?',MANIFEST['id'])
  command(database,'UPDATE '+STATE+' SET next=next+1,inserted_rows=inserted_rows+? WHERE id=?',inserted,MANIFEST['id'])
  return {'inserted':inserted}
 result=database.transaction(write)['result'];return {**state(database),**result}
def audit(database,name):
 s=state(database)
 if not s or s['next']!=len(MANIFEST['parts']):raise APIError('All content parts must be applied before auditing.',409)
 if name not in MANIFEST['tables']:raise APIError('Unknown content audit table.',409)
 spec=MANIFEST['tables'][name]
 hashes=[digest(list(r))for r in database.storage.sql.exec('SELECT '+project(spec['columns'])+' FROM '+q(name)).raw()]
 actual=hashlib.sha256('\n'.join(sorted(hashes)).encode()).hexdigest()
 if len(hashes)!=spec['count']or actual!=spec['sha256']:raise APIError('Public content audit mismatch: '+name,409)
 def record():command(database,'INSERT INTO '+AUDITS+' VALUES(?,?,?,?) ON CONFLICT(release_id,name) DO UPDATE SET rows=excluded.rows,sha256=excluded.sha256',MANIFEST['id'],name,len(hashes),actual)
 database.transaction(record);return {'table':name,'rows':len(hashes),'sha256':actual,'passed':True}
def finalize(database):
 s=state(database)
 if not s or s['next']!=len(MANIFEST['parts']):raise APIError('Content import is incomplete.',409)
 roots_empty(database)
 for name,spec in MANIFEST['tables'].items():
  rows=list(database.storage.sql.exec('SELECT rows,sha256 FROM '+AUDITS+' WHERE release_id=? AND name=?',MANIFEST['id'],name))
  if not rows or rows[0]['rows']!=spec['count']or rows[0]['sha256']!=spec['sha256']:raise APIError('Content audit is incomplete.',409)
  if scalar(database,'SELECT COUNT(*) AS n FROM '+q(name))!=spec['count']:raise APIError('Content changed after audit.',409)
 if list(database.storage.sql.exec('PRAGMA foreign_key_check')):raise APIError('Content foreign key check failed.',409)
 database.transaction(lambda:command(database,'UPDATE '+STATE+' SET complete=1 WHERE id=?',MANIFEST['id']))
 return state(database)
def dispatch(database,configured,raw):
 validate(configured)
 try:payload=json.loads(raw)
 except (ValueError,TypeError):raise APIError('Invalid content request.')from None
 if not isinstance(payload,dict):raise APIError('Invalid content request.')
 action=payload.get('action')
 if action=='migrate'and set(payload)=={'action'}:return migrate(database)
 if action=='begin'and set(payload)=={'action'}:return begin(database)
 if action=='status'and set(payload)=={'action'}:return state(database)or {'next':0,'complete':False}
 if action=='part'and set(payload)=={'action','index','rows'}:return part(database,raw,payload)
 if action=='audit'and set(payload)=={'action','table'}:return audit(database,payload['table'])
 if action=='finalize'and set(payload)=={'action'}:return finalize(database)
 raise APIError('Unknown content action.',404)
