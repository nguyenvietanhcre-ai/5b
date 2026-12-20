"""Resumable, tenant-local row fingerprints for the Free DO CPU budget.

Only digests and progress are stored in the existing operator audit table.
At most 128 rows and roughly one second of preparation run per request.
No account row, source byte, or pagination key is returned to the operator.
"""
from collections import Counter
import base64
import hashlib
import json
import time
from backend.platform_api import APIError
from sqlite_storage import Connection
import release_audit as audit
import transfer

FORMAT='5bmath-row-audit-v3'
MAX_ROWS=128

def key(*parts):return hashlib.sha256('\0'.join(parts).encode()).hexdigest()[:40]

def put(database,identity,value,bookmark=None):
    db=Connection(database)
    db.execute('INSERT INTO '+audit.TABLE+'(release_id,baseline_json,bookmark)VALUES(?,?,?)ON CONFLICT(release_id)DO UPDATE SET baseline_json=excluded.baseline_json',(identity,audit.canonical(value).decode(),bookmark))

def load(database,identity):
    item=audit.get(database,identity)
    return json.loads(item['baseline_json'])if item else None

def layout(database,table,columns=None):
    info=list(database.storage.sql.exec('PRAGMA table_info('+audit.quote(table)+')'))
    details=list(database.storage.sql.exec("PRAGMA table_list('"+table.replace("'","''")+"')"))
    wr=next((bool(r['wr'])for r in details if r['schema']=='main'and r['name']==table),False)
    if wr:
        keys=[r['name']for r in sorted(info,key=lambda r:r['pk'])if r['pk']]
        selects=[('CAST('+audit.quote(k)+'AS TEXT)'if any(r['name']==k and'INT'in r['type'].upper()for r in info)else audit.quote(k))for k in keys]
    else:
        names={r['name']for r in info};name=next((n for n in('_rowid_','rowid','oid')if n not in names),None)
        if not name:raise APIError('Unambiguous audit key required.',409)
        keys=[name];selects=['CAST('+audit.quote(name)+'AS TEXT)']
    if not keys:raise APIError('Indexed audit key required.',409)
    return {'columns':columns or[r['name']for r in info if r['name']not in audit.DERIVED_COLUMNS.get(table,set())],
            'keys':keys,'keySelect':selects,'withoutRowid':wr,'chunks':[],'rowCount':0,'cursor':None,'done':False,
            **({'encoding':'sealed-source-size-v1'}if table=='school_source_chunks'else{})}

def encode_cursor(values):
    return [{'_blob':base64.b64encode(bytes(v)).decode()}if isinstance(v,(bytes,bytearray,memoryview))else v for v in values]

def page(database,table,metadata):
    expressions=[]
    for column in metadata['columns']:
        name=audit.quote(column)
        blob='CAST(length('+name+')AS TEXT)'if metadata.get('encoding')=='sealed-source-size-v1'and column=='data'else'hex('+name+')'
        expressions+=['typeof('+name+')',"CASE typeof("+name+")WHEN 'blob'THEN "+blob+" WHEN 'integer'THEN CAST("+name+" AS TEXT)WHEN 'real'THEN printf('%!.26g',"+name+")ELSE "+name+' END']
    order=','.join(map(audit.quote,metadata['keys']));cursor=metadata.get('cursor');where=''
    params=tuple(base64.b64decode(v['_blob'])if isinstance(v,dict)and'_blob'in v else v for v in cursor)if cursor is not None else()
    if cursor is not None:
        if not metadata['withoutRowid']:where=' WHERE '+audit.quote(metadata['keys'][0])+'>CAST(?AS INTEGER)'
        elif len(metadata['keys'])==1:where=' WHERE '+order+'>?'
        else:where=' WHERE ('+order+')>('+','.join('?'for _ in cursor)+')'
    # One result row bounds large asset conversion across the JS/Python bridge.
    rows=list(database.storage.sql.exec('SELECT '+','.join(metadata['keySelect']+expressions)+' FROM '+audit.quote(table)+where+' ORDER BY '+order+' LIMIT 1',*params).raw())
    if not rows:return None
    row=rows[0];n=len(metadata['keys']);metadata['cursor']=encode_cursor(row[:n])
    return hashlib.sha256(audit.canonical(list(row[n:]))).hexdigest()

def store_slice(database,release_id,kind,table,metadata,digests):
    if not digests:return
    identity=key(release_id,kind,table,str(len(metadata['chunks'])))
    value={'rows':digests};prior=load(database,identity)
    if prior and prior!=value:raise APIError('Audit slice conflict.',409)
    put(database,identity,value);metadata['chunks'].append(identity);metadata['rowCount']+=len(digests)

def counts(database,metadata):
    result=Counter()
    for identity in metadata['chunks']:
        value=load(database,identity)
        if not value:raise APIError('Audit slice missing.',409)
        result.update(value['rows'])
    return result

def begin(database,release_id,bookmark=None,*,max_rows=MAX_ROWS):
    audit.valid_id(release_id)
    if type(max_rows)is not int or not 1<=max_rows<=MAX_ROWS:raise ValueError('Invalid audit batch')
    def prepare():
        data=load(database,release_id)
        if not data:
            tables={}
            for table in transfer.table_names(database):
                if table not in(audit.TABLE,'sqlite_sequence'):tables[table]=layout(database,table)
            Connection(database).execute('CREATE TABLE IF NOT EXISTS '+audit.TABLE+'(release_id TEXT PRIMARY KEY,baseline_json TEXT NOT NULL,bookmark TEXT,is_open INTEGER NOT NULL DEFAULT 0 CHECK(is_open IN(0,1)))')
            data={'format':FORMAT,'tables':tables,'baselineComplete':False,'baselineIndex':0,'sourceProofRequired':False}
        if data.get('format')!=FORMAT:raise APIError('A different baseline format already exists.',409)
        names=sorted(data['tables']);index=data['baselineIndex'];started_index=index;processed=0;deadline=time.monotonic()+1
        while index<len(names)and index-started_index<32 and processed<max_rows and(processed==0 or time.monotonic()<deadline):
            name=names[index];metadata=data['tables'][name];digests=[]
            while processed<max_rows and(processed==0 or time.monotonic()<deadline):
                digest=page(database,name,metadata)
                if digest is None:metadata['done']=True;metadata['cursor']=None;index+=1;break
                digests.append(digest);processed+=1
            store_slice(database,release_id,'before-v3',name,metadata,digests)
        data['baselineIndex']=index;data['baselineComplete']=index==len(names)
        data['sourceProofRequired']=bool(data['tables'].get('school_source_chunks',{}).get('rowCount'))
        put(database,release_id,data,bookmark)
        return {'status':'recorded'if data['baselineComplete']else'preparing','complete':data['baselineComplete'],
                'existingTables':len(names),'tablesDone':index,'rowsThisBatch':processed,'accountRowsDownloaded':False}
    return database.transaction(prepare)['result']

def require_complete(database,release_id):
    data=load(database,release_id)
    if not data or data.get('format')!=FORMAT or not data.get('baselineComplete'):raise APIError('Complete the bounded baseline before migration.',409)
    return data

def compare(database,release_id,*,max_rows=MAX_ROWS,scope="v3"):
    if scope not in("v3","history-v2","games-v1","journey-v3","journey-rollback-v3"):raise ValueError("Invalid audit scope")
    if scope=='journey-rollback-v3':
        from backend.journey_source_work import control
        row=control(Connection(database));state=json.loads(row['rollback_json'])if row else{}
        if not row or not row['rollback_ready']or not state.get('complete')or state.get('releaseId')!=release_id:raise APIError('Complete owned compatibility parity before its audit.',409)
    if type(max_rows)is not int or not 1<=max_rows<=MAX_ROWS:raise ValueError('Invalid audit batch')
    def check():
        before=require_complete(database,release_id);identity=key(release_id,'compare-'+scope);state=load(database,identity)
        if state and state.get('complete'):return state['report']
        if not state:
            names={r['name']for r in database.storage.sql.exec('PRAGMA table_list')if r['schema']=='main'and r['type']in('table','virtual','shadow')}
            added={n for n in names-set(before['tables'])-{audit.TABLE}if not n.startswith(('sqlite_','_cf_','__cf_'))}
            missing={}
            for name in added-audit.DERIVED:
                if name=='cloudflare_arena_rooms'and database.storage.sql.exec('SELECT count(*)AS n FROM cloudflare_arena_rooms').one()['n']==0:continue
                missing[name]='unexpected new table'
            state={'index':0,'complete':False,'missing':missing,'additions':{},'retired':[],'derived':[],'added':sorted(added),'current':None}
        names=sorted(before['tables']);index=state['index'];started_index=index;processed=0;deadline=time.monotonic()+1
        while index<len(names)and index-started_index<32 and processed<max_rows and(processed==0 or time.monotonic()<deadline):
            name=names[index];old=before['tables'][name]
            if not state['current']:
                # A release comparison follows schema-changing operations and
                # must inspect actual storage, never a prior startup snapshot.
                # This is an explicit operator audit, outside page/API reads.
                present=any(r['schema']=='main'and r['name']==name and r['type']in('table','virtual','shadow')for r in Connection(database).execute("PRAGMA table_list('"+name.replace("'","''")+"')"))
                if not present:
                    if name in audit.RETIRED_EMPTY and old['rowCount']==0:state['retired'].append(name)
                    else:state['missing'][name]='table missing'
                    index+=1;continue
                columns={r['name']for r in database.storage.sql.exec('PRAGMA table_info('+audit.quote(name)+')')}
                if not set(old['columns'])<=columns:state['missing'][name]='old column missing';index+=1;continue
                if name in audit.DERIVED or(scope=='history-v2'and name=='practice_history_scores_v1')or(scope=='journey-rollback-v3'and name=='learning_evidence'):state['derived'].append(name);index+=1;continue
                state['current']=layout(database,name,old['columns'])
            metadata=state['current'];digests=[]
            while processed<max_rows and(processed==0 or time.monotonic()<deadline):
                digest=page(database,name,metadata)
                if digest is None:metadata['done']=True;metadata['cursor']=None;break
                digests.append(digest);processed+=1
            store_slice(database,release_id,'after-'+scope,name,metadata,digests)
            if metadata['done']:
                previous=counts(database,old);current=counts(database,metadata);removed=sum((previous-current).values());added=sum((current-previous).values())
                if removed:state['missing'][name]=removed
                if added:
                    state['additions'][name]=added
                    if name!='schema_migrations'and name not in audit.DERIVED_ADDITIONS:state['missing'][name]='unexpected added business rows'
                state['current']=None;index+=1
        state['index']=index;state['complete']=index==len(names)
        if state['complete']:
            if before.get('sourceProofRequired')and not audit.source_proof_complete(database,release_id):state['missing']['school_source_chunks']='sealed source verification incomplete'
            violations=len(list(database.storage.sql.exec('PRAGMA foreign_key_check')))
            report={'complete':True,'status':'passed'if not state['missing']and not violations else'failed','existingTables':len(names),
                    'oldRowsAndValuesPreserved':not state['missing'],'retiredProvenEmptyTables':state['retired'],
                    'derivedCachesRebuildable':state['derived'],'newDerivedTables':state['added'],
                    'unexpectedMissingOrChangedRows':state['missing'],'newRowsInExistingTables':state['additions'],
                    'foreignKeyViolations':violations,'accountRowsDownloaded':False,'baselineStoredInTenant':True}
            state['report']=report
        else:report={'complete':False,'status':'preparing','tablesDone':index,'existingTables':len(names),'rowsThisBatch':processed,'accountRowsDownloaded':False}
        put(database,identity,state);return report
    return database.transaction(check)['result']

def finalize(database,release_id):
    require_complete(database,release_id);state=load(database,key(release_id,'compare-v3'))
    if not state or not state.get('complete')or state['report']['status']!='passed':raise APIError('Complete the bounded row audit before opening.',409)
    if not audit.source_proof_complete(database,release_id)and load(database,release_id).get('sourceProofRequired'):raise APIError('Complete the sealed source proof before opening.',409)
    before=load(database,release_id)
    if audit.exists(database,'journey_control_v3'):
        from journey_release import require_rollback_open
        require_rollback_open(database,release_id)
    if 'practice_history_work_v2'not in before['tables']and audit.exists(database,'practice_history_work_v2'):
        from history_release import require_ready
        require_ready(database,release_id)
    if 'group_game_result_work_v1'not in before['tables']and audit.exists(database,'group_game_result_work_v1'):
        from game_results_release import require_ready
        require_ready(database,release_id)
    if 'journey_control_v3'not in before['tables']and audit.exists(database,'journey_control_v3'):
        from journey_release import require_ready
        require_ready(database,release_id)
    database.transaction(lambda:Connection(database).execute('UPDATE '+audit.TABLE+' SET is_open=1 WHERE release_id=?',(audit.valid_id(release_id),)))
    return state['report']
