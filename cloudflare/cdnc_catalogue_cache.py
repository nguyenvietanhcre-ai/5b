"""Bounded pin verification and revision-bound public facts, never learner data."""
import json,zlib,base64
from collections import OrderedDict

PAGE_SIZE=96
CACHE_BYTES=2*1024*1024
MAX_ENTRY_JSON_BYTES=8*1024*1024
CACHE_ENTRIES=4
_cache=OrderedDict()
_bytes=0
_original=None
_allocation_original=None
stats={'calls':0,'hits':0,'pages':0,'rows':0}

def compress_items(values):
 compressor=zlib.compressobj(1);chunks=[];raw_bytes=2
 def feed(raw):
  nonlocal raw_bytes
  raw_bytes+=len(raw);part=compressor.compress(raw)
  if part:chunks.append(part)
 feed(b'[')
 for i,value in enumerate(values):
  if i:feed(b',')
  feed(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8'))
 feed(b']');chunks.append(compressor.flush())
 return b''.join(chunks),raw_bytes-2

def public_payload(values):
 encoded,n=compress_items(values)
 return json.dumps({'_5bmath_public_projection':'zlib-list-v1','jsonBytes':n,'data':base64.b64encode(encoded).decode()},separators=(',',':'))

def expand_payload(value):
 if not isinstance(value,dict)or value.get('_5bmath_public_projection')!='zlib-list-v1':return value
 if set(value)!={'_5bmath_public_projection','jsonBytes','data'}or not 0<=value['jsonBytes']<=32*1024*1024:raise ValueError('Invalid public projection envelope')
 raw=zlib.decompress(base64.b64decode(value['data'],validate=True))
 if len(raw)!=value['jsonBytes']:raise ValueError('Public projection byte count differs')
 result=json.loads(raw)
 if not isinstance(result,list):raise ValueError('Public projection must be a list')
 return result

def unwrap(db):
 from backend.read_memo import ReadMemo
 from backend.transaction_memo import TransactionMemo
 while isinstance(db,(ReadMemo,TransactionMemo)):db=db.db
 return db

class PagedReader:
 def __init__(self,db):self.db=db
 def __getattr__(self,name):return getattr(self.db,name)
 def execute(self,sql,args=()):
  if 'FROM cdnc_question_versions_v1 c JOIN question_versions v'not in sql:return self.db.execute(sql,args)
  # Keep the range table first. Otherwise SQLite can restart a grade/topic
  # scan and sort the entire eligible bank for every LIMIT page.
  sql=sql.replace('FROM cdnc_question_versions_v1 c JOIN','FROM cdnc_question_versions_v1 c NOT INDEXED JOIN').replace(' JOIN question_versions v ON',' CROSS JOIN question_versions v ON').replace(' JOIN questions q ON',' CROSS JOIN questions q ON').replace(' JOIN topics ct ON',' CROSS JOIN topics ct ON')
  reader=unwrap(self.db)
  def rows():
   last=0
   while True:
    page=list(reader.execute(sql+' AND c.version_id>? ORDER BY c.version_id LIMIT '+str(PAGE_SIZE),tuple(args)+(last,)))
    stats['pages']+=1;stats['rows']+=len(page)
    if not page:return
    for row in page:yield row
    last=int(page[-1]['version_id'])
  return rows()

def candidate_metadata(db,grade,level=None,topic='',*,all_variants=False):
 global _bytes
 stats['calls']+=1
 key=None
 getter=getattr(db,'public_inventory_key',None)
 if callable(getter)and getattr(db,'public_inventory_committed',False)and db.execute('PRAGMA query_only').fetchone()[0]:
  key=getter(('cdnc-candidates-paged-v1',grade,bool(all_variants)))
  try:hash(key)
  except TypeError:key=None
 if key is not None and key in _cache:
  stats['hits']+=1;_cache.move_to_end(key);values=json.loads(zlib.decompress(_cache[key]))
 else:
  values=_original(PagedReader(db),grade,all_variants=all_variants)
  if key is not None:
   encoded,n=compress_items(values)
   if n>MAX_ENTRY_JSON_BYTES:encoded=b''
   length=len(encoded)
   if encoded and length<=CACHE_BYTES:
    if key in _cache:_bytes-=len(_cache.pop(key))
    _cache[key]=encoded;_bytes+=length
    while _bytes>CACHE_BYTES or len(_cache)>CACHE_ENTRIES:
     _,old=_cache.popitem(last=False);_bytes-=len(old)
 return [v for v in values if(not level or v['practiceLevel']==level)and(not topic or v['topicKey']==topic)]

def allocation_index(db,grade):
 # Identity pages contain prompt/rule JSON and are each read once. Keeping
 # them in ReadMemo retains up to 8 MiB alongside the complete identity map.
 # The same read-only connection, SQL, pin checks and result remain in use.
 return _allocation_original(unwrap(db),grade)

def install():
 global _original,_allocation_original
 from backend import cdnc_bank
 if cdnc_bank.candidate_metadata is not candidate_metadata:
  _original=cdnc_bank.candidate_metadata
  cdnc_bank.candidate_metadata=candidate_metadata
 from backend import public_metadata
 if public_metadata.allocation_index is not allocation_index:
  _allocation_original=public_metadata.allocation_index
  public_metadata.allocation_index=allocation_index
