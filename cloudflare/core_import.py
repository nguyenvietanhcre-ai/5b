"""Sealed, bounded, resumable import into a new tenant only."""
import hashlib,json,hmac
from pathlib import Path
from backend.platform_api import APIError
import transfer

MANIFEST_PATH=Path(__file__).with_name('core-manifest.json')
MANIFEST=json.loads(MANIFEST_PATH.read_bytes()) if MANIFEST_PATH.exists() else None
STATE='_release_core_state'

def audit(database,table):
 """Read-only digest of every typed cell; never returns private row values."""
 if MANIFEST is None:raise APIError('Core audit is not configured.',503)
 if table not in MANIFEST['tables']:raise APIError('Unknown core table.',404)
 q=transfer.quote_identifier
 columns=[row['name'] for row in database.storage.sql.exec('PRAGMA table_info('+q(table)+')')]
 projection=[]
 for name in columns:
  column=q(name)
  projection.extend(['typeof('+column+')',"CASE typeof("+column+") WHEN 'blob' THEN hex("+column+") WHEN 'real' THEN printf('%!.17g',"+column+") ELSE CAST("+column+' AS TEXT) END'])
 hashes=[]
 for row in database.storage.sql.exec('SELECT '+','.join(projection)+' FROM '+q(table)).raw():
  encoded=json.dumps(list(row),ensure_ascii=False,separators=(',',':')).encode()
  hashes.append(hashlib.sha256(encoded).hexdigest())
 return {'table':table,'rows':len(hashes),'sha256':hashlib.sha256('\n'.join(sorted(hashes)).encode()).hexdigest()}

def progress(database):
 if not list(database.storage.sql.exec("SELECT 1 FROM sqlite_master WHERE name=?",STATE)):return {'next':0,'complete':False}
 row=database.storage.sql.exec('SELECT position,complete FROM '+STATE+' WHERE id=1').one()
 return {'next':row['position'],'complete':bool(row['complete'])}

def apply(database,raw):
 if MANIFEST is None:raise APIError('Core import is not configured.',503)
 try:payload=json.loads(raw)
 except (ValueError,TypeError):raise APIError('Invalid core segment.')
 if not isinstance(payload,dict) or set(payload)!={'index','statements'} or type(payload['index']) is not int:raise APIError('Invalid core segment.')
 index=payload['index']
 if not 0<=index<len(MANIFEST['segments']):raise APIError('Unknown core segment.')
 expected=MANIFEST['segments'][index]
 if len(raw)!=expected['bytes'] or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(),expected['sha256']):raise APIError('Core checksum mismatch.',409)
 current=progress(database)
 if index<current['next']:return {**current,'resumed':True}
 if index!=current['next'] or current['complete']:raise APIError('Core segment out of order.',409)
 if index==0 and transfer.table_names(database):raise APIError('Core target is not empty.',409)
 def write():
  if index==0:
   database.storage.sql.exec('CREATE TABLE '+STATE+'(id INTEGER PRIMARY KEY,position INTEGER NOT NULL,complete INTEGER NOT NULL)')
   database.storage.sql.exec('INSERT INTO '+STATE+' VALUES(1,0,0)')
  database.storage.sql.exec('PRAGMA defer_foreign_keys=ON')
  for item in payload['statements']:
   if isinstance(item,str):sql,parameters=item,()
   else:sql,parameters=item['sql'],[transfer._parameter(v) for v in item['params']]
   if len(sql.encode())>100000:raise APIError('SQL bound exceeded.',413)
   database.storage.sql.exec(sql,*parameters)
  complete=index+1==len(MANIFEST['segments'])
  if complete:
   if list(database.storage.sql.exec('PRAGMA foreign_key_check')):raise APIError('Core foreign key mismatch.',409)
   actual={n:database.storage.sql.exec('SELECT count(*) AS n FROM '+transfer.quote_identifier(n)).one()['n'] for n in MANIFEST['tables']}
   if actual!=MANIFEST['tables']:raise APIError('Core row count mismatch.',409)
   import clean_release
   clean_release.begin(database,hashlib.sha256(MANIFEST_PATH.read_bytes()).hexdigest(),transactional=False)
  database.storage.sql.exec('UPDATE '+STATE+' SET position=?,complete=? WHERE id=1',index+1,int(complete))
  return {'next':index+1,'complete':complete,'resumed':False}
 return database.transaction(write)['result']
