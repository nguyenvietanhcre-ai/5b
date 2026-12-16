"""Pinned, resumable snapshot reconciliation into a locked existing tenant.

Unchanged rows are read/hashed and never rewritten. Daily checkpoints count real
SQL rowsWritten; no cross-day override exists. Only the operator can import.
"""
import json,hashlib,hmac,re
from pathlib import Path
from datetime import datetime,timezone
from backend.platform_api import APIError
from sqlite_storage import Connection,bind_parameters
import transfer

file=Path(__file__).with_name('delta-manifest.json')
MANIFEST=json.loads(file.read_bytes())if file.exists()else None
STATE='_release_delta_state'
q=transfer.quote_identifier
def digest(value):
 if isinstance(value,list) and len(value)%2==0:
  value=list(value)
  for i in range(0,len(value),2):
   if value[i]=='real':value[i+1]=float(value[i+1]).hex()
 return hashlib.sha256(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def exists(database):
 from backend.schema_capabilities import schema_probe
 return bool(schema_probe(Connection(database),STATE,'table').fetchone())
def state(database):
 if not exists(database):return {'next':0,'complete':False}
 row=dict(database.storage.sql.exec('SELECT * FROM '+STATE+' WHERE id=1').one());row['complete']=bool(row['complete']);return row
def ready(database,identity):
 s=state(database);return bool(s.get('complete')and s.get('source_sha256')==identity)
def project(columns):
 parts=[]
 for name in columns:
  c=q(name);parts.extend(['typeof('+c+')',"CASE typeof("+c+") WHEN 'blob' THEN hex("+c+") WHEN 'real' THEN printf('%!.17g',"+c+") ELSE CAST("+c+' AS TEXT) END'])
 return ','.join(parts)
def execute(database,sql,parameters=()):
 sql,args=bind_parameters(sql,parameters)
 try:
  cursor=database.storage.sql.exec(sql,*args);rows=list(cursor.raw());return rows,int(getattr(cursor,'rowsWritten',0))
 except Exception as error:
  message=str(error).lower()
  category=next((label for token,label in [('foreign key','foreign_key'),('unique constraint','unique'),('check constraint','check'),('too many sql variables','bind_limit'),('too big','row_limit'),('not authorized','authorization'),('on conflict','conflict_key'),('too long','statement_limit'),('does not exist','schema'),('no such','schema')]if token in message),'storage')
  raise APIError('Release statement failed: '+category,409)from error
def row_cache(database,name,spec):
 cached=getattr(database,'_delta_row_cache',None)
 if cached is not None and cached[0]==name:return cached[1]
 positions=[spec['columns'].index(c)for c in spec['pk']];result={}
 for raw in database.storage.sql.exec('SELECT '+project(spec['columns'])+' FROM '+q(name)).raw():
  row=list(raw);key=digest([v for i in positions for v in row[i*2:i*2+2]]);result[key]=digest(row)
 database._delta_row_cache=(name,result);return result
def payload_key(spec,encoded):
 result=[]
 for name in spec['pk']:
  value=encoded[spec['columns'].index(name)]
  if value is None:result.extend(['null',None])
  elif isinstance(value,str):result.extend(['text',value])
  elif 'integer'in value:result.extend(['integer',value['integer']])
  elif 'base64'in value:
   import base64
   result.extend(['blob',base64.b64decode(value['base64']).hex().upper()])
  else:raise APIError('Unsupported release primary key.')
 return digest(result)
def begin(database):
 if MANIFEST is None:raise APIError('Release manifest unavailable.',503)
 old=state(database)
 if old.get('source_sha256'):
  if old['source_sha256']!=MANIFEST['id']:raise APIError('A different release is already staged.',409)
  return old
 bookmark=transfer.bookmark(database)
 database.initialize()
 def setup():
  for name,spec in MANIFEST['tables'].items():
   sql=re.sub(r'^CREATE TABLE\s+(?:IF NOT EXISTS\s+)?','CREATE TABLE IF NOT EXISTS ',spec['sql'],count=1,flags=re.I);database.storage.sql.exec(sql)
   actual=[r['name']for r in database.storage.sql.exec('PRAGMA table_info('+q(name)+')')]
   if actual!=spec['columns']:raise APIError('Release schema mismatch: '+name,409)
  for row in list(database.storage.sql.exec("SELECT name FROM sqlite_master WHERE type='trigger'")):database.storage.sql.exec('DROP TRIGGER '+q(row['name']))
  for index in MANIFEST['indexes']:
   if not list(database.storage.sql.exec("SELECT 1 FROM sqlite_master WHERE type='index' AND name=?",index['name'])):database.storage.sql.exec(index['sql'])
  database.storage.sql.exec('CREATE TABLE '+STATE+'(id INTEGER PRIMARY KEY,source_sha256 TEXT NOT NULL,next INTEGER NOT NULL,complete INTEGER NOT NULL,day TEXT NOT NULL,writes INTEGER NOT NULL,bookmark TEXT)')
  database.storage.sql.exec('INSERT INTO '+STATE+' VALUES(1,?,0,0,?,0,?)',MANIFEST['id'],datetime.now(timezone.utc).date().isoformat(),bookmark)
 database.transaction(setup)
 return state(database)
def apply(database,raw):
 payload=json.loads(raw);index=payload.get('index')
 if type(index)is not int or not 0<=index<len(MANIFEST['segments']):raise APIError('Unknown release segment.')
 pinned=MANIFEST['segments'][index]
 if len(raw)!=pinned['bytes']or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(),pinned['sha256']):raise APIError('Release segment mismatch.',409)
 s=state(database)
 if s.get('source_sha256')!=MANIFEST['id']:raise APIError('Begin this release first.',409)
 if index<s['next']:return {**s,'replayed':True,'written':0}
 if index!=s['next']or s['complete']:raise APIError('Release segment out of order.',409)
 day=datetime.now(timezone.utc).date().isoformat();previous=s['writes']if s['day']==day else 0
 if previous>=75000:raise APIError('Free daily import budget reached; resume next UTC day.',429)
 updates=[]
 def write():
  written=0;changed=0
  database.storage.sql.exec('PRAGMA defer_foreign_keys=ON')
  if payload['kind']=='rows':
   for row in payload['rows']:
    name=row['table'];spec=MANIFEST['tables'][name]
    if spec.get('late'):continue
    cols=spec['columns'];values=[int(v['integer'])if isinstance(v,dict)and'integer'in v else float(v['real'])if isinstance(v,dict)and'real'in v else transfer._parameter(v)for v in row['values']]
    cache=row_cache(database,name,spec);key=payload_key(spec,row['values'])
    if cache.get(key)==row['sha256']:continue
    assignment=','.join(q(c)+'=excluded.'+q(c)for c in cols if c not in spec['pk'])
    action='DO UPDATE SET '+assignment if assignment else 'DO NOTHING'
    sql='INSERT INTO '+q(name)+'('+','.join(map(q,cols))+') VALUES('+','.join('?'for _ in cols)+') ON CONFLICT('+','.join(map(q,spec['pk']))+') '+action
    _,cost=execute(database,sql,values);written+=cost;changed+=1;updates.append((name,key,row['sha256']))
  elif payload['kind']=='state':
   # Actor rows have natural-key relationships and generated ledger IDs. Restore
   # their complete small graph atomically after the immutable content exists.
   for name in payload['tables']:
    _,cost=execute(database,'DELETE FROM '+q(name));written+=cost
   for row in payload['rows']:
    name=row['table'];cols=MANIFEST['tables'][name]['columns'];values=[int(v['integer'])if isinstance(v,dict)and'integer'in v else float(v['real'])if isinstance(v,dict)and'real'in v else transfer._parameter(v)for v in row['values']]
    _,cost=execute(database,'INSERT INTO '+q(name)+'('+','.join(map(q,cols))+') VALUES('+','.join('?'for _ in cols)+')',values);written+=cost;changed+=1
  elif payload['kind']=='prune':
   name=payload['table'];pk=MANIFEST['tables'][name]['pk'];wanted=set(payload['keys'])
   for typed in list(database.storage.sql.exec('SELECT '+project(pk)+' FROM '+q(name)).raw()):
    if digest(list(typed))in wanted:continue
    values=[None if typed[i]=='null'else int(typed[i+1])if typed[i]=='integer'else float(typed[i+1])if typed[i]=='real'else bytes.fromhex(typed[i+1])if typed[i]=='blob'else typed[i+1]for i in range(0,len(typed),2)]
    _,cost=execute(database,'DELETE FROM '+q(name)+' WHERE '+' AND '.join(q(c)+' IS ?'for c in pk),values);written+=cost;changed+=1
  else:raise APIError('Unsupported release operation.')
  database.storage.sql.exec('UPDATE '+STATE+' SET next=?,day=?,writes=? WHERE id=1',index+1,day,previous+written+1)
  return {'next':index+1,'complete':False,'written':written+1,'changedRows':changed,'day':day,'writes':previous+written+1}
 try:
  result=database.transaction(write)['result']
  for name,key,value in updates:
   cache=getattr(database,'_delta_row_cache',None)
   if cache is not None and cache[0]==name:cache[1][key]=value
  return result
 except BaseException:
  database._delta_row_cache=None
  raise
def audit(database,name):
 if name not in MANIFEST['tables']:raise APIError('Unknown release table.')
 hashes=[digest(list(row))for row in database.storage.sql.exec('SELECT '+project(MANIFEST['tables'][name]['columns'])+' FROM '+q(name)).raw()]
 return {'table':name,'rows':len(hashes),'sha256':hashlib.sha256('\n'.join(sorted(hashes)).encode()).hexdigest()}
def finalize(database):
 s=state(database)
 if s.get('next')!=len(MANIFEST['segments']):raise APIError('Release data is incomplete.',409)
 if list(database.storage.sql.exec('PRAGMA foreign_key_check')):raise APIError('Release foreign keys failed.',409)
 for name,expected in MANIFEST.get('auxiliary',{}).items():
  rows=list(database.storage.sql.exec('SELECT sha256,bytes FROM _release_auxiliary_state WHERE name=?',name))
  if not rows or dict(rows[0])!=expected:raise APIError('Auxiliary snapshot archive incomplete.',409)
 def finish():
  for trigger in MANIFEST['triggers']:
   if not list(database.storage.sql.exec("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name=?",trigger['name'])):database.storage.sql.exec(trigger['sql'])
  database.storage.sql.exec('UPDATE '+STATE+' SET complete=1 WHERE id=1')
 database.transaction(finish);return state(database)

def archive(database,payload):
 import base64
 name=payload.get('name');spec=MANIFEST.get('auxiliary',{}).get(name)
 if not spec or set(payload)!={'name','base64'}:raise APIError('Unknown auxiliary snapshot.',409)
 raw=base64.b64decode(payload['base64'],validate=True)
 if len(raw)!=spec['bytes']or hashlib.sha256(raw).hexdigest()!=spec['sha256']:raise APIError('Auxiliary checksum mismatch.',409)
 s=state(database)
 if s.get('source_sha256')!=MANIFEST['id']:raise APIError('Begin release first.',409)
 day=datetime.now(timezone.utc).date().isoformat();previous=s['writes']if s['day']==day else 0
 if previous>=75000:raise APIError('Free daily import budget reached.',429)
 def write():
  database.storage.sql.exec('CREATE TABLE IF NOT EXISTS _release_auxiliary_state(name TEXT PRIMARY KEY,data BLOB NOT NULL,sha256 TEXT NOT NULL,bytes INTEGER NOT NULL)')
  old=list(database.storage.sql.exec('SELECT sha256 FROM _release_auxiliary_state WHERE name=?',name))
  if old and old[0]['sha256']==spec['sha256']:return {'name':name,**spec,'written':0}
  _,cost=execute(database,'INSERT INTO _release_auxiliary_state VALUES(?,?,?,?) ON CONFLICT(name)DO UPDATE SET data=excluded.data,sha256=excluded.sha256,bytes=excluded.bytes',(name,raw,spec['sha256'],len(raw)))
  database.storage.sql.exec('UPDATE '+STATE+' SET day=?,writes=? WHERE id=1',day,previous+cost+1)
  return {'name':name,**spec,'written':cost+1}
 return database.transaction(write)['result']
