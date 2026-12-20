"""Keep row fingerprints on the same DO; return only counts and recovery metadata.

No account rows, credentials, financial payloads or database copies leave the
tenant. New columns are ignored for old-row comparison; every old cell remains
part of its row digest. The audited cutover rejects missing or changed rows.
"""
from collections import Counter
import hashlib,json,re
from backend.platform_api import APIError
from sqlite_storage import Connection
import transfer

TABLE='release_audit_baselines'
RETIRED_EMPTY={'source_papers','source_paper_topics','child_referral_order_pins','family_replacement_pin_locks'}
DERIVED={'public_metadata_snapshots_v1','student_skill_summary','student_journey_state','student_journey_attempts','student_journey_dirty','student_journey_external','background_due_v1','practice_history_sources_v2','practice_history_dirty_v2','practice_history_index_v2','practice_history_work_v2','group_game_results_v1','group_game_result_work_v1'}
DERIVED_COLUMNS={'practice_inventory_revision_v1':{'generation'}}
DERIVED_ADDITIONS={'learning_evidence'}
from backend.journey_source_work import DERIVED_TABLES as JOURNEY_DERIVED
DERIVED.update(JOURNEY_DERIVED)
def exists(database,table):
    from backend.schema_capabilities import schema_probe
    return bool(schema_probe(Connection(database),table,'table').fetchone())
def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
def quote(value):return '"'+value.replace('"','""')+'"'
def rows(database,table,columns,*,source_lengths=False):
    expressions=[]
    for column in columns:
        name=quote(column)
        blob='CAST(length('+name+')AS TEXT)'if source_lengths and column=='data'else'hex('+name+')'
        expressions+=['typeof('+name+')',"CASE typeof("+name+") WHEN 'blob' THEN "+blob+" WHEN 'integer' THEN CAST("+name+" AS TEXT) WHEN 'real' THEN printf('%!.26g',"+name+") ELSE "+name+' END']
    # Keyset pages keep large asset tables out of a single JS/Python result.
    # OFFSET would repeatedly bill already-visited rows; use an indexed key.
    layout=list(database.storage.sql.exec('PRAGMA table_info('+quote(table)+')'))
    details=list(database.storage.sql.exec("PRAGMA table_list('"+table.replace("'","''")+"')"))
    without_rowid=next((bool(r['wr'])for r in details if r['schema']=='main'and r['name']==table),False)
    if without_rowid:
        keys=[r['name']for r in sorted(layout,key=lambda r:r['pk'])if r['pk']]
        keyselect=[('CAST('+quote(k)+' AS TEXT)'if any(r['name']==k and 'INT'in r['type'].upper()for r in layout)else quote(k))for k in keys]
    else:
        names={r['name']for r in layout};key=next((k for k in('_rowid_','rowid','oid')if k not in names),None)
        if not key:raise APIError('Table needs an unambiguous audit key.',409)
        keys=[key];keyselect=['CAST('+quote(key)+' AS TEXT)']
    if not keys:raise APIError('Table needs an indexed audit key.',409)
    order=','.join(map(quote,keys));result=[];last=None
    while True:
        where=''
        if last is not None:
            if not without_rowid:where=' WHERE '+quote(keys[0])+'>CAST(?AS INTEGER)'
            elif len(keys)==1:where=' WHERE '+quote(keys[0])+'>?'
            else:where=' WHERE ('+order+')>('+','.join('?'for _ in keys)+')'
        values=list(database.storage.sql.exec('SELECT '+','.join(keyselect+expressions)+' FROM '+quote(table)+where+' ORDER BY '+order+' LIMIT 10',*(last or())).raw())
        if not values:break
        for row in values:result.append(hashlib.sha256(canonical(list(row[len(keys):]))).hexdigest())
        last=tuple(values[-1][:len(keys)])
    return result
def snapshot(database):
    tables={}
    for table in transfer.table_names(database):
        if table in (TABLE,'sqlite_sequence'):continue
        columns=[r['name'] for r in database.storage.sql.exec('PRAGMA table_info('+quote(table)+')')if r['name']not in DERIVED_COLUMNS.get(table,set())]
        source_lengths=table=='school_source_chunks'and'data'in columns
        tables[table]={'columns':columns,'rows':rows(database,table,columns,source_lengths=source_lengths),**({'encoding':'sealed-source-size-v1'}if source_lengths else{})}
    return {'tables':tables}
def valid_id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9a-f]{40}',value):raise APIError('Release identity is invalid.',409)
    return value
def get(database,release_id):
    if not exists(database,TABLE):return None
    values=list(database.storage.sql.exec('SELECT baseline_json,is_open FROM '+TABLE+' WHERE release_id=?',valid_id(release_id)))
    return values[0] if values else None
def is_open(database,release_id):
    if not exists(database,TABLE):return False
    values=list(database.storage.sql.exec('SELECT is_open FROM '+TABLE+' WHERE release_id=?',valid_id(release_id)))
    item=values[0] if values else None
    return bool(item and item['is_open'])
def begin(database,release_id):
    release_id=valid_id(release_id)
    old=get(database,release_id)
    if old:return {'status':'already-recorded','releaseId':release_id,'existingTables':len(json.loads(old['baseline_json'])['tables']),'accountRowsDownloaded':False}
    data=snapshot(database);bookmark=transfer.bookmark(database)
    # Small digest-only chunks avoid SQLite's row-size limit. No source row or
    # credential leaves this Durable Object, including during retries.
    chunks=[];header={'format':'5bmath-row-audit-v2','tables':{}}
    for table,metadata in data['tables'].items():
        refs=[]
        for start in range(0,len(metadata['rows']),3000):
            identity=hashlib.sha256((release_id+'\0'+table+'\0'+str(start)).encode()).hexdigest()[:40]
            chunks.append((identity,canonical({'rows':metadata['rows'][start:start+3000]}).decode()));refs.append(identity)
        header['tables'][table]={'columns':metadata['columns'],'chunks':refs,**({'encoding':metadata['encoding']}if metadata.get('encoding')else{})}
    header['sourceProofRequired']=bool(data['tables'].get('school_source_chunks',{}).get('rows'))
    encoded=canonical(header).decode()
    # This write contains digests only. It neither initializes app migrations
    # nor copies a tenant database to another system.
    def persist():
        db=Connection(database)
        db.execute('CREATE TABLE IF NOT EXISTS '+TABLE+'(release_id TEXT PRIMARY KEY,baseline_json TEXT NOT NULL,bookmark TEXT,is_open INTEGER NOT NULL DEFAULT 0 CHECK(is_open IN(0,1)))')
        for identity,payload in chunks:
            previous=db.execute('SELECT baseline_json FROM '+TABLE+' WHERE release_id=?',(identity,)).fetchone()
            if previous and previous[0]!=payload:raise APIError('Baseline chunk conflict.',409)
            db.execute('INSERT OR IGNORE INTO '+TABLE+'(release_id,baseline_json)VALUES(?,?)',(identity,payload))
        db.execute('INSERT INTO '+TABLE+'(release_id,baseline_json,bookmark) VALUES(?,?,?)',(release_id,encoded,bookmark))
    database.run(persist)
    return {'status':'recorded','releaseId':release_id,'existingTables':len(data['tables']),'recoveryBookmark':bookmark,'accountRowsDownloaded':False}
def compare(database,release_id,*,exact_business=False):
    item=get(database,release_id)
    if not item:raise APIError('Record the tenant baseline before migration.',409)
    before=json.loads(item['baseline_json']);missing={};additions={};retired=[];derived=[]
    names={r['name']for r in database.storage.sql.exec('PRAGMA table_list')if r['schema']=='main'and r['type']in('table','virtual','shadow')}
    added_tables=names-set(before['tables'])-{TABLE}
    added_tables={name for name in added_tables if not name.startswith(('sqlite_','_cf_','__cf_'))}
    if exact_business:
        for name in added_tables-DERIVED:
            if name=='cloudflare_arena_rooms'and database.storage.sql.exec('SELECT count(*) AS n FROM cloudflare_arena_rooms').one()['n']==0:continue
            missing[name]='unexpected new table'
    for table,metadata in before['tables'].items():
        if 'chunks'in metadata:
            previous=[]
            for identity in metadata['chunks']:
                chunk=list(database.storage.sql.exec('SELECT baseline_json FROM '+TABLE+' WHERE release_id=?',identity))
                if len(chunk)!=1:raise APIError('Baseline chunk missing.',409)
                previous.extend(json.loads(chunk[0]['baseline_json'])['rows'])
        else:previous=metadata['rows']
        if table not in names:
            if table in RETIRED_EMPTY and not previous:retired.append(table);continue
            missing[table]='table missing';continue
        columns={r['name'] for r in database.storage.sql.exec('PRAGMA table_info('+quote(table)+')')}
        if not set(metadata['columns'])<=columns:missing[table]='old column missing';continue
        if table in DERIVED:derived.append(table);continue
        old=Counter(previous);new=Counter(rows(database,table,metadata['columns'],source_lengths=metadata.get('encoding')=='sealed-source-size-v1'))
        removed=old-new
        if removed:missing[table]=sum(removed.values())
        added=sum((new-old).values())
        if added:
            additions[table]=added
            if exact_business and table!='schema_migrations'and table not in DERIVED_ADDITIONS:missing[table]='unexpected added business rows'
    source_verified=not before.get('sourceProofRequired')or source_proof_complete(database,release_id)
    if not source_verified:missing['school_source_chunks']='sealed source verification incomplete'
    violations=list(database.storage.sql.exec('PRAGMA foreign_key_check'))
    return {'status':'passed' if not missing and not violations else 'failed','existingTables':len(before['tables']),'oldRowsAndValuesPreserved':not missing,'comparisonScope':'Original business rows and columns; revision-bound derived caches may rebuild; only four proven-empty retired tables may disappear.','retiredProvenEmptyTables':retired,'newDerivedTables':sorted(added_tables),'derivedCachesRebuildable':derived,'unexpectedMissingOrChangedRows':missing,'newRowsInExistingTables':additions,'foreignKeyViolations':len(violations),'accountRowsDownloaded':False,'baselineStoredInTenant':True}
def source_identity(release_id):return hashlib.sha256((valid_id(release_id)+'\0source-proof-v1').encode()).hexdigest()[:40]

def source_manifest():
    import clean_release
    manifest=clean_release.MANIFEST
    expected=[(name,part,item)for name,file in sorted(manifest['files'].items())for part,item in enumerate(file['parts'])]
    if len(expected)!=manifest['chunks']:raise APIError('Sealed source manifest is incomplete.',409)
    return manifest,expected

def source_proof_complete(database,release_id):
    item=get(database,source_identity(release_id))
    if not item:return False
    value=json.loads(item['baseline_json']);manifest,expected=source_manifest()
    return value.get('kind')=='source-proof-v1'and value.get('manifest')==manifest['sourceSha256']and value.get('next')==len(expected)

def verify_source_batch(database,release_id):
    """Verify at most four original 1MiB source chunks in the owning DO.

    A SELECT hex(data) over all chunks would materialize hundreds of MiB across
    the JS/Python boundary. The small row audit preserves names, lengths and
    seals; this resumable pass proves every byte against the sealed manifest.
    No source bytes or account rows leave the DO.
    """
    root=get(database,release_id)
    if not root:raise APIError('Record the tenant baseline first.',409)
    if not json.loads(root['baseline_json']).get('sourceProofRequired'):return {'complete':True,'verifiedChunks':0,'totalChunks':0}
    manifest,expected=source_manifest();identity=source_identity(release_id)
    if not expected:raise APIError('A nonempty source requires its sealed manifest.',409)
    def verify():
        item=get(database,identity)
        value=json.loads(item['baseline_json'])if item else{'kind':'source-proof-v1','manifest':manifest['sourceSha256'],'next':0}
        if value.get('kind')!='source-proof-v1'or value.get('manifest')!=manifest['sourceSha256']or type(value.get('next'))is not int or not 0<=value['next']<=len(expected):raise APIError('Source proof identity mismatch.',409)
        stop=min(value['next']+4,len(expected))
        for name,part,seal in expected[value['next']:stop]:
            cursor=database.storage.sql.exec('SELECT data,sha256 FROM school_source_chunks WHERE name=?AND part=?',name,part)
            found=list(cursor)
            if len(found)!=1:raise APIError('Sealed source chunk is missing.',409)
            data=bytes(found[0]['data'])
            if len(data)!=seal['bytes']or found[0]['sha256']!=seal['sha256']or hashlib.sha256(data).hexdigest()!=seal['sha256']:raise APIError('Sealed source chunk checksum mismatch.',409)
        value['next']=stop
        Connection(database).execute('INSERT INTO '+TABLE+'(release_id,baseline_json)VALUES(?,?)ON CONFLICT(release_id)DO UPDATE SET baseline_json=excluded.baseline_json',(identity,canonical(value).decode()))
        return {'complete':stop==len(expected),'verifiedChunks':stop,'totalChunks':len(expected),'sourceBytesDownloaded':False}
    return database.transaction(verify)['result']

def finalize(database,release_id,*,exact_business=False):
    report=compare(database,release_id,exact_business=exact_business)
    if report['status']!='passed':raise APIError('Tenant row audit failed; the release remains closed.',409)
    before=json.loads(get(database,release_id)['baseline_json'])
    if exists(database,'journey_control_v3'):
        from journey_release import require_rollback_open
        require_rollback_open(database,release_id)
    if 'journey_control_v3'not in before['tables']and exists(database,'journey_control_v3'):
        from journey_release import require_ready
        require_ready(database,release_id)
    database.run(lambda:Connection(database).execute('UPDATE '+TABLE+' SET is_open=1 WHERE release_id=?',(valid_id(release_id),)))
    return report
