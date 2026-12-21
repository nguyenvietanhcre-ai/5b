"""Batch source lookups while retaining the existing per-version access policy.

Confined to one transaction or an authoritative validation phase without
intervening writes. No result survives this object or caches an entitlement
decision. Unknown queries retain their SQL path.
"""
import json,re
from .read_memo import Rows

VERSION='SELECT v.*,q.grade_id,q.topic_id,q.question_code,t.title topic FROM question_versions v JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE v.id=?'
NATIVE='SELECT * FROM cdnc_question_versions_v1 WHERE version_id=?'
SPECS={
 VERSION:('v.id','versions'),
 'SELECT * FROM cdnc_question_versions_v1 WHERE version_id=?':('version_id','versions'),
 'SELECT source_sha256 FROM cdnc_question_versions_v1 WHERE version_id=?':('version_id','versions'),
 'SELECT * FROM sgk_lesson_supplements_v1 WHERE version_id=?':('version_id','versions'),
 'SELECT s.* FROM sgk_editorial_versions s JOIN sgk_editorial_batches b ON b.revision=s.edition WHERE s.version_id=? AND b.active=1':('s.version_id','versions'),
 'SELECT s.* FROM sgk_free_questions s JOIN sgk_free_batches b ON b.revision=s.batch_revision WHERE s.version_id=? AND b.active=1':('s.version_id','versions'),
 "SELECT s.* FROM curriculum_sample_versions s JOIN curriculum_sample_batches b ON b.batch_id=s.batch_id WHERE s.version_id=? AND b.status='active'":('s.version_id','versions'),
 'SELECT metadata_json FROM mcq_versions WHERE version_id=?':('version_id','versions'),
 'SELECT * FROM question_access_labels WHERE version_id=?':('version_id','versions'),
 'SELECT pin_json FROM question_access_legacy WHERE version_id=?':('version_id','versions'),
 "SELECT 1 FROM question_withdrawals_v1 WHERE source_kind='native' AND source_key=?":('source_key','native'),
 "SELECT 1 FROM question_withdrawals_v1 WHERE source_kind='core' AND source_key=?":('source_key','cores'),
}
def normalized(sql):return re.sub(r'\s+',' ',sql).strip()

class SourceBatch:
    def __init__(self,db,identities,*,preloaded_versions=None,_max_bind_batch=None):
        if not db.in_transaction:raise ValueError('Source transaction required')
        if _max_bind_batch is not None and(type(_max_bind_batch)is not int or not 1<=_max_bind_batch<=96):raise ValueError('Invalid source bind batch')
        # The pinned Workerd rejects ten compound terms; use five.
        # The default JSON strategy is unchanged for every other caller.
        self._max_bind_batch=min(5,_max_bind_batch)if _max_bind_batch is not None else None
        self.db=db;self.ids=set(identities);self.cache={};self.schema={};self.covered={};self._structure=None
        if preloaded_versions is not None:
            if not set(preloaded_versions)<=self.ids:raise ValueError('Preloaded versions exceed the selected scope')
            self.cache[VERSION]={identity:([row],None)for identity,row in preloaded_versions.items()}
            self.cache[VERSION][None]=([],None);self.covered[VERSION]=set(self.ids)
        versions=self._load(VERSION,'v.id',self.ids)
        self.cores={str(row['question_id'])for values,_ in versions.values()for row in values}
    def __getattr__(self,name):return getattr(self.db,name)
    def schema_capabilities(self):
        delegated=getattr(self.db,'schema_capabilities',None)
        if callable(delegated):return delegated()
        if not self.db.in_transaction:return None
        if self._structure is None:self._structure={r[0]:r[1]for r in self.db.execute("SELECT name,type FROM sqlite_master WHERE type IN('table','view')")}
        return self._structure
    def _load(self,sql,field,values,cache_key=None):
        key=cache_key or sql
        values=set(values);needed=values-self.covered.get(key,set())
        if key in self.cache and not needed:return self.cache[key]
        if not needed:
            self.cache[key]={None:([],None)};self.covered[key]=set();return self.cache[key]
        select,sep,tail=sql.partition(' FROM ');assert sep
        if sql==NATIVE:select+=", json_extract(payload_json,'$.coreVersionId') AS __batch_core"
        groups={};values=sorted(needed)
        point=select+', '+field+' AS __lookup_key FROM '+tail
        if self._max_bind_batch is None:
            chunks=[(point.replace(field+'=?',field+' IN(SELECT value FROM json_each(?))'),(json.dumps(values),))]
        else:
            # Workerd bills the ephemeral IN set too. Bounded UNION ALL keeps
            # indexed point-lookup reads while crossing the bridge once.
            chunks=[(' UNION ALL '.join(point for _ in values[i:i+self._max_bind_batch]),values[i:i+self._max_bind_batch])for i in range(0,len(values),self._max_bind_batch)]
        for query,parameters in chunks:
            cursor=self.db.execute(query,parameters);desc=cursor.description
            for row in cursor:groups.setdefault(row[-1],[]).append(row)
        if key not in self.cache:self.cache[key]={}
        self.cache[key].update({value:(rows,desc)for value,rows in groups.items()});self.cache[key][None]=([],desc)
        self.covered.setdefault(key,set()).update(needed)
        if sql==NATIVE:
            # Response variants require their immutable parent pin too. Gather
            # every missing parent together before any per-question lookup.
            parents={row['__batch_core']for rows in groups.values()for row in rows if type(row['__batch_core'])is int and row['__batch_core']not in self.ids}
            if parents:
                self.ids.update(parents);versions=self._load(VERSION,'v.id',parents)
                self.cores.update(str(row['question_id'])for rows,_ in versions.values()for row in rows)
                self._load(NATIVE,'version_id',parents)
        return self.cache[key]
    def execute(self,sql,parameters=()):
        clean=normalized(sql);params=tuple(parameters)
        if clean.upper().startswith('PRAGMA TABLE_LIST')and not params:
            if clean not in self.schema:
                c=self.db.execute(sql);self.schema[clean]=(tuple(c.fetchall()),c.description)
            rows,desc=self.schema[clean];return Rows(rows,desc)
        spec=SPECS.get(clean)
        if spec and len(params)==1:
            field,kind=spec;values=self.ids if kind=='versions'else set(map(str,self.ids))if kind=='native'else self.cores
            if params[0]in values:
                grouped=self._load(clean,field,values);rows,desc=grouped.get(params[0],grouped[None]);return Rows(rows,desc)
        if clean=='SELECT max(revision) FROM sgk_editorial_versions WHERE content_key=?'and len(params)==1:
            key='editorial-max'
            if key not in self.cache:
                c=self.db.execute('SELECT max(revision),content_key FROM sgk_editorial_versions WHERE content_key IN(SELECT content_key FROM sgk_editorial_versions WHERE version_id IN(SELECT value FROM json_each(?))) GROUP BY content_key',(json.dumps(sorted(self.ids)),))
                self.cache[key]={r[1]:r[0]for r in c}
            if params[0]in self.cache[key]:return Rows([(self.cache[key][params[0]],)],(('max(revision)',None,None,None,None,None,None),))
        if clean=="SELECT 1 FROM question_withdrawals_v1 w WHERE(w.source_kind='native'AND w.source_key=?)OR(w.source_kind='core'AND w.source_key=CAST((SELECT question_id FROM question_versions WHERE id=?)AS TEXT))"and len(params)==2 and str(params[1])==params[0]and params[1]in self.ids:
            key='sgk-withdrawn'
            if key not in self.cache:
                self.cache[key]={r[0]for r in self.db.execute("SELECT v.id FROM question_versions v JOIN json_each(?) j ON v.id=j.value WHERE EXISTS(SELECT 1 FROM question_withdrawals_v1 w WHERE(w.source_kind='native'AND w.source_key=CAST(v.id AS TEXT))OR(w.source_kind='core'AND w.source_key=CAST(v.question_id AS TEXT)))",(json.dumps(sorted(self.ids)),))}
            return Rows([(1,)]if params[1]in self.cache[key]else[],(('1',None,None,None,None,None,None),))
        if clean=='SELECT 1 FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id WHERE a.student_id=?AND i.question_version_id=?LIMIT 1'and len(params)==2 and params[1]in self.ids:
            key=('owned',params[0])
            if key not in self.cache:self.cache[key]={r[0]for r in self.db.execute('SELECT DISTINCT i.question_version_id FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id JOIN json_each(?) j ON i.question_version_id=j.value WHERE a.student_id=?',(json.dumps(sorted(self.ids)),params[0]))}
            return Rows([(1,)]if params[1]in self.cache[key]else[],(('1',None,None,None,None,None,None),))
        return self.db.execute(sql,parameters)
