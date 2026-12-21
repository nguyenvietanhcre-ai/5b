"""Request-local school source reads; native read snapshots never commit writers."""
import base64,json,sqlite3
from . import platform_api as api,cdnc_bank as bank
from .question_source_batch import SourceBatch
from .transaction_memo import TransactionMemo

MAX_BYTES=32*1024*1024


class Sources:
    def __init__(self,db,identities,submitted):
        self.db=db;self.ids=tuple(dict.fromkeys(self.identity(v)for v in identities));self.submitted=submitted
        self.source=SourceBatch(db,self.ids,_max_bind_batch=96)if len(self.ids)>1 and all(type(v)is int for v in self.ids)else db
        self.infos={};self.links=None;self.assets={};self.bytes=0
    def info(self,identity):
        identity=self.identity(identity)
        if identity not in self.infos:self.infos[identity]=bank.info(self.source,identity)
        return self.infos[identity]
    def revision(self,identity):
        return self.source.execute('SELECT source_sha256 FROM cdnc_question_versions_v1 WHERE version_id=?',(self.identity(identity),)).fetchone()[0]
    @staticmethod
    def identity(value):
        if isinstance(value,str)and len(value)<=19 and value.isascii()and value.isdigit()and 0<int(value)<=9223372036854775807:return int(value)
        return value
    def _prime(self):
        wanted=[]
        for identity in self.ids:
            value=self.info(identity)
            if not value:continue
            if not value['validPin']:raise api.APIError('Phiên bản câu hỏi cần được kiểm tra lại.',503)
            wanted.extend((identity,ref['sha256'])for ref in value['assetRefs']if ref['role']=='prompt'or self.submitted and ref['role']=='solution')
        self.links=set()
        if not wanted:return
        wanted=list(dict.fromkeys(wanted))
        for offset in range(0,len(wanted),48):
            selected=wanted[offset:offset+48]
            rows=self.db.execute('SELECT version_id,sha256 FROM cdnc_question_assets_v1 WHERE '+' OR '.join('(version_id=? AND sha256=?)'for _ in selected),tuple(value for pair in selected for value in pair))
            self.links.update((r[0],r[1])for r in rows)
        hashes=sorted({sha for _,sha in self.links})
        if not hashes or MAX_BYTES<=0:return
        for offset in range(0,len(hashes),96):
            selected=hashes[offset:offset+96]
            for row in self.db.execute('SELECT sha256,mime,payload FROM local_lesson_assets WHERE sha256 IN('+','.join('?'for _ in selected)+')',selected):
                payload=bytes(row[2])
                if self.bytes+len(payload)<=MAX_BYTES:
                    self.assets[row[0]]={'mime':row[1],'payload':payload};self.bytes+=len(payload)
    def asset(self,identity,sha,*,encode=True):
        identity=self.identity(identity)
        value=self.info(identity)
        if not value or not value['validPin']:return None
        if len(self.ids)>1:
            if self.links is None:self._prime()
            if(identity,sha)not in self.links:return None
            asset=self.assets.get(sha)
            if asset is None:
                row=self.db.execute('SELECT mime,payload FROM local_lesson_assets WHERE sha256=?',(sha,)).fetchone()
                if row is None:return None
                asset={'mime':row[0],'payload':bytes(row[1])}
        else:
            asset=self.assets.get(sha)
            if asset is None:
                row=self.db.execute('SELECT a.mime,a.payload FROM cdnc_question_assets_v1 l JOIN local_lesson_assets a ON a.sha256=l.sha256 WHERE l.version_id=? AND l.sha256=?',(identity,sha)).fetchone()
                if row is None:return None
                asset={'mime':row[0],'payload':bytes(row[1])}
                if self.bytes+len(asset['payload'])<=MAX_BYTES:self.assets[sha]=asset;self.bytes+=len(asset['payload'])
        if not asset.get('verified'):
            if bank.sha(asset['payload'])!=sha:return None
            asset['verified']=True
        if encode and 'dataUrl'not in asset:
            url='data:'+asset['mime']+';base64,'+base64.b64encode(asset['payload']).decode()
            if self.assets.get(sha)is asset and self.bytes+len(url.encode('utf-8'))<=MAX_BYTES:
                asset['dataUrl']=url;self.bytes+=len(url.encode('utf-8'))
            else:asset={**asset,'dataUrl':url}
        return asset
    def verify(self,identity):
        value=self.info(identity)
        if not value:return
        if not value['validPin']:raise api.APIError('Phiên bản câu hỏi cần được kiểm tra lại.',503)
        for ref in value['assetRefs']:
            if(ref['role']=='prompt'or self.submitted and ref['role']=='solution')and not self.asset(identity,ref['sha256'],encode=False):raise api.APIError('Chưa tải được hình của bài này.',503)


def verify_legacy(db,identity,submitted):
    value=bank.info(db,identity)
    if not value:return
    if not value['validPin']:raise api.APIError('Phiên bản câu hỏi cần được kiểm tra lại.',503)
    for ref in value['assetRefs']:
        if(ref['role']=='prompt'or submitted and ref['role']=='solution')and not bank.export_asset(db,identity,ref['sha256']):raise api.APIError('Chưa tải được hình của bài này.',503)


def generation(db):
    try:row=db.execute('SELECT identity,generation FROM practice_inventory_revision_v1 WHERE id=1').fetchone()
    except sqlite3.OperationalError:return None
    return tuple(row)if row else None


class RenderScope:
    def __init__(self,db,identities,submitted):
        self.db=db;self.ids=identities;self.submitted=submitted;self.raw=None;self.owned=False;self.reader=None;self.before=None;self.query_only=None
    def __enter__(self):
        if self.db is None or not self.ids:return self
        raw=self.db.db if type(self.db)is TransactionMemo else self.db
        if isinstance(raw,sqlite3.Connection)and not raw.in_transaction:
            self.raw=raw;self.query_only=raw.execute('PRAGMA query_only').fetchone()[0]
            try:
                raw.execute('PRAGMA query_only=ON');raw.execute('BEGIN');self.owned=True
                self.before=generation(raw)
                if self.before is None:
                    raw.rollback();raw.execute('PRAGMA query_only='+str(int(self.query_only)));self.owned=False;return self
            except BaseException:
                if self.owned:raw.rollback()
                raw.execute('PRAGMA query_only='+str(int(self.query_only)));raise
        try:
            if self.db.in_transaction:self.reader=Sources(self.db,self.ids,self.submitted)
            return self
        except BaseException:
            self.__exit__(*__import__('sys').exc_info());raise
    def __exit__(self,kind,value,tb):
        if self.owned:
            try:self.raw.rollback()if kind else self.raw.commit()
            finally:self.raw.execute('PRAGMA query_only='+str(int(self.query_only)))
    def changed(self,row,paper,guard):
        if not self.owned:return False
        db=self.raw
        from .system_settings import require_feature
        from .practice_ai import eligible
        from .official_paper_access import summary_only
        require_feature(db,'practice_open')
        if not db.execute('SELECT 1 FROM school_exam_attempts WHERE id=?AND student_id=?',(row['id'],row['student_id'])).fetchone():raise api.APIError('Không tìm thấy bài của em.',404)
        if generation(db)!=self.before:return True
        if'grading_allowed'in guard and eligible(db,'school',row['id'],row['student_id'])!=guard['grading_allowed']:return True
        if row['submitted_at']and summary_only(db,row['student_id'],paper)!=guard.get('summary_only',False):return True
        return False
