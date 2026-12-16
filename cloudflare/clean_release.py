"""One-time, resumable clean release. Old tenants are never cleared or reused."""
import base64, hashlib, hmac, json
from pathlib import Path
from backend.platform_api import APIError

_manifest_path=Path(__file__).with_name('clean-source-manifest.json')
MANIFEST = json.loads(_manifest_path.read_text()) if _manifest_path.exists() else {'chunks':0,'files':{},'sourceSha256':''}
CHUNK = 1024 * 1024

def exists(database):
    from sqlite_storage import Connection
    from backend.schema_capabilities import schema_probe
    return bool(schema_probe(Connection(database),'clean_release_state','table').fetchone())

def is_ready(database):
    if not exists(database):return False
    row=dict(database.storage.sql.exec('SELECT * FROM clean_release_state WHERE id=1').one())
    if not row['ready']:return False
    count=row.get('observed_chunks')
    if count is None:count=database.storage.sql.exec('SELECT count(*) AS n FROM school_source_chunks').one()['n']
    return count==MANIFEST['chunks']

def install_count_guard(database,db):
    """Maintain the sealed source count without scanning every cold request."""
    if not exists(database):return
    columns={r[1]for r in db.execute('PRAGMA table_info(clean_release_state)')}
    if 'observed_chunks'not in columns:
        db.execute('ALTER TABLE clean_release_state ADD COLUMN observed_chunks INTEGER NOT NULL DEFAULT 0 CHECK(observed_chunks>=0)')
        db.execute('UPDATE clean_release_state SET observed_chunks=(SELECT count(*)FROM school_source_chunks)WHERE id=1')
    db.execute("CREATE TRIGGER IF NOT EXISTS clean_source_count_insert BEFORE INSERT ON school_source_chunks WHEN NOT EXISTS(SELECT 1 FROM school_source_chunks WHERE name=NEW.name AND part=NEW.part)BEGIN UPDATE clean_release_state SET observed_chunks=observed_chunks+1 WHERE id=1;END")
    db.execute('CREATE TRIGGER IF NOT EXISTS clean_source_count_delete AFTER DELETE ON school_source_chunks BEGIN UPDATE clean_release_state SET observed_chunks=observed_chunks-1 WHERE id=1;END')

def state(database):
    if not exists(database): return {'ready':False, 'chunks':0}
    row=database.storage.sql.exec('SELECT ready FROM clean_release_state WHERE id=1').one()
    return {'ready':is_ready(database), 'chunks':database.storage.sql.exec('SELECT count(*) AS n FROM school_source_chunks').one()['n'],
            'expectedChunks':MANIFEST['chunks'], 'sourceSha256':MANIFEST['sourceSha256']}

def begin(database, digest, transactional=True):
    def write():
        database.storage.sql.exec('CREATE TABLE clean_release_state(id INTEGER PRIMARY KEY CHECK(id=1),transfer_sha256 TEXT NOT NULL,ready INTEGER NOT NULL DEFAULT 0)')
        database.storage.sql.exec('INSERT INTO clean_release_state(id,transfer_sha256) VALUES(1,?)',digest)
        database.storage.sql.exec('CREATE TABLE school_source_chunks(name TEXT NOT NULL,part INTEGER NOT NULL,data BLOB NOT NULL,sha256 TEXT NOT NULL,PRIMARY KEY(name,part)) WITHOUT ROWID')
    if transactional:database.transaction(write)
    else:write()

def chunks(database, payload):
    if not exists(database) or is_ready(database): raise APIError('Clean import is not open.',409)
    if not isinstance(payload,dict) or set(payload)!={'chunks'} or not isinstance(payload['chunks'],list) or not 1<=len(payload['chunks'])<=8:
        raise APIError('Invalid source batch.')
    verified=[]
    for row in payload['chunks']:
        if not isinstance(row,dict) or set(row)!={'name','part','data'}:raise APIError('Invalid source chunk.')
        name,part=row['name'],row['part']
        if not isinstance(name,str) or type(part) is not int or not isinstance(row['data'],str):raise APIError('Invalid source identity.')
        file=MANIFEST['files'].get(name)
        if not file or not 0<=part<len(file['parts']):raise APIError('Unknown source chunk.')
        try:data=base64.b64decode(row['data'],validate=True)
        except (ValueError,TypeError):raise APIError('Invalid source encoding.')
        expected=file['parts'][part];digest=hashlib.sha256(data).hexdigest()
        if len(data)!=expected['bytes'] or not hmac.compare_digest(digest,expected['sha256']):raise APIError('Source checksum mismatch.')
        verified.append((name,part,data,digest))
    def write():
        written=0
        for name,part,data,digest in verified:
            old=list(database.storage.sql.exec('SELECT sha256 FROM school_source_chunks WHERE name=? AND part=?',name,part))
            if old:
                if old[0]['sha256']!=digest:raise APIError('Source conflict.',409)
                continue
            database.storage.sql.exec('INSERT INTO school_source_chunks VALUES(?,?,?,?)',name,part,memoryview(data),digest)
            written+=1
        return {'accepted':len(verified),'written':written}
    return database.transaction(write)['result']

def finalize(database, payload):
    if payload!={'sourceSha256':MANIFEST['sourceSha256']}:raise APIError('Source identity mismatch.',409)
    def write():
        actual={(r['name'],r['part']):r['sha256'] for r in database.storage.sql.exec('SELECT name,part,sha256 FROM school_source_chunks')}
        expected={(name,i):p['sha256'] for name,f in MANIFEST['files'].items() for i,p in enumerate(f['parts'])}
        if actual!=expected:raise APIError('School source import is incomplete.',409)
        if list(database.storage.sql.exec('PRAGMA foreign_key_check')):raise APIError('Foreign key validation failed.',409)
        database.storage.sql.exec('UPDATE clean_release_state SET ready=1 WHERE id=1 AND ready=0')
        return {'ready':True,'files':len(MANIFEST['files']),'chunks':len(actual),'sourceSha256':MANIFEST['sourceSha256']}
    return database.transaction(write)['result']

def source_file(database,name,expected_sha256):
    file=MANIFEST['files'].get(name)
    if not file or file['sha256']!=expected_sha256:raise APIError('Tệp nguồn chưa khớp phiên bản đề.',503)
    rows=list(database.storage.sql.exec('SELECT part,data FROM school_source_chunks WHERE name=? ORDER BY part',name))
    if [r['part'] for r in rows]!=list(range(len(file['parts']))):raise APIError('Tệp nguồn chưa đầy đủ.',503)
    data=b''.join(bytes(r['data']) for r in rows)
    if len(data)!=file['bytes'] or hashlib.sha256(data).hexdigest()!=expected_sha256:raise APIError('Tệp nguồn cần được khôi phục.',503)
    return data
