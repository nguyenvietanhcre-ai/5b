"""Bounded metadata for one progress cohort; legacy policy/renderers stay live.

Only rows selected by the caller's owner/window query enter a cohort. No view
survives a cohort or a write/transaction change. Autocommit callers keep their
existing read boundary: this optimization does not solve snapshot isolation.
"""
import json
import os
from collections import defaultdict
from .read_memo import Rows

COHORT = 64
BIND_CHUNK = 40  # Bounded OR seeks; at most 81 bindings for two-key reads.
MAX_ROWS = 4096
MAX_BYTES = 2 * 1024 * 1024
ITEM_SQL = 'SELECT v.id,v.difficulty,i.max_points,q.topic_id,t.title,t.client_key FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE i.exam_id=? ORDER BY i.position'
RETRY_SQL = 'SELECT 1 FROM study_retakes WHERE exam_id=?'
HELP_SQL = 'SELECT DISTINCT kind FROM learning_assistance WHERE student_id=? AND attempt_key=?'
VERSION_SQL = "SELECT source_question_id,sub_topic_code,practice_level,json_extract(raw_json,'$.stem_markdown') FROM cdnc_question_versions_v1 WHERE version_id=?"
TAG_SQL = 'SELECT * FROM learning_question_tags WHERE source_key=?'

def shape(sql):return ''.join(sql.split())

class Record:
    def __init__(self,names,values):self.names=tuple(names);self.values=tuple(values)
    def __getitem__(self,k):return self.values[k if isinstance(k,(int,slice))else self.names.index(k)]
    def __iter__(self):return iter(self.values)
    def __len__(self):return len(self.values)
    def keys(self):return self.names

def rows(names,values):
    return Rows([Record(names,v)for v in values],tuple((n,None,None,None,None,None,None)for n in names))

class BudgetExceeded(Exception):pass

class Budget:
    def __init__(self,initial=0):self.size=initial;self.rows=0
    def add(self,count,size):
        self.rows+=count;self.size+=size
        if self.rows>MAX_ROWS or self.size>MAX_BYTES:raise BudgetExceeded()

class Metadata:
    def __init__(self,db,budget=None):
        self.db=db;self.read_db=getattr(db,'raw_connection',db)
        self.budget=budget if budget is not None else Budget()
        self.cache={};self.tags=None;self.titles=None;self.size=0;self.count=0;self.valid=True;self.building=True;self.revision=self.epoch()
    def __getattr__(self,name):return getattr(self.db,name)
    def epoch(self):
        stats=getattr(self.db,'stats',{})
        return(getattr(self.db,'total_changes',None),getattr(self.db,'in_transaction',None),stats.get('invalidations')if isinstance(stats,dict)else None)
    def current(self):
        current=self.epoch()
        changed=current[:2]!=self.revision[:2]or not self.building and current!=self.revision
        if self.valid and changed:self.valid=False;self.cache.clear();self.tags=self.titles=None
        return self.valid
    def finish(self):
        # Read-only construction can prime TransactionMemo's first-read epoch.
        # Own writes or a changed transaction boundary still refuse this view.
        current=self.epoch()
        if not self.valid or current[:2]!=self.revision[:2]:raise BudgetExceeded()
        self.revision=current;self.building=False;return self
    @property
    def journey_tags(self):return self.tags if self.current()else None
    @property
    def journey_skill_titles(self):return self.titles if self.current()else None
    def account(self,values):
        cost=512+sum(len(v.encode('utf-8'))*4 if isinstance(v,str)else len(v)*4 if isinstance(v,bytes)else 32 for v in values)
        self.budget.add(1,cost);self.count+=1;self.size+=cost
    def load(self,sql,values,*,key,per_key=()):
        values=list(dict.fromkeys(values))
        for start in range(0,len(values),BIND_CHUNK):
            part=values[start:start+BIND_CHUNK]
            # The non-null length guard is true for every matched key. It keeps
            # SQLite from rewriting OR into an IN driver whose own rows add to
            # engine rowsRead. Each branch stays an ordinary indexed equality.
            predicate=key+'=? AND length('+key+')>=0'
            if per_key:predicate+=' AND '+per_key[0]+'=?'
            args=tuple(v for item in part for v in((item,per_key[1])if per_key else(item,)))
            cursor=self.read_db.execute(sql.replace('{keys}',' OR '.join('('+predicate+')'for _ in part)),args+(MAX_ROWS+1,))
            names=[d[0]for d in cursor.description]
            for value in cursor:
                self.account(value);yield Record(names,value)
    def remember(self,sql,params,names,values):
        cost=192+sum(len(v.encode('utf-8'))*4 if isinstance(v,str)else 32 for v in params)+16*len(values)
        self.budget.add(0,cost);self.size+=cost;self.cache[(shape(sql),tuple(params))]=(tuple(names),tuple(values))
    def execute(self,sql,params=()):
        if not isinstance(params,(tuple,list)):return self.db.execute(sql,params)
        if self.current():
            found=self.cache.get((shape(sql),tuple(params)))
            if found is not None:return rows(*found)
            # Cache only constant schema probes, not arbitrary or policy reads.
            if sql.startswith('SELECT 1 FROM sqlite_master WHERE name=?'):
                cursor=self.db.execute(sql,params);values=tuple(tuple(r)for r in cursor)
                names=tuple(d[0]for d in cursor.description);self.remember(sql,params,names,values)
                return rows(names,values)
        result=self.db.execute(sql,params)
        if not sql.lstrip().upper().startswith('SELECT'):self.valid=False;self.cache.clear();self.tags=self.titles=None
        return result
    def executemany(self,*args):self.valid=False;self.cache.clear();return self.db.executemany(*args)
    def executescript(self,*args):self.valid=False;self.cache.clear();return self.db.executescript(*args)
    def commit(self):self.valid=False;self.cache.clear();return self.db.commit()
    def rollback(self):self.valid=False;self.cache.clear();return self.db.rollback()

def enabled():return os.environ.get('MAM_TOAN_PROGRESS_READ_BATCH_V1')=='1'
def capable(db):
    stats=getattr(db,'stats',None)
    return isinstance(stats,dict)and 'invalidations'in stats

def retained(row):return 256+sum(len(v.encode('utf-8'))*4 if isinstance(v,str)else len(v)*4 if isinstance(v,bytes)else 32 for v in row)

def parts(cursor):
    part=[];size=0
    for row in cursor:
        cost=retained(row)
        if part and(len(part)>=COHORT or size+cost>MAX_BYTES//4):yield part;part=[];size=0
        part.append(row);size+=cost
        if cost>MAX_BYTES//4:yield part;part=[];size=0
    if part:yield part

def tags_for(db,keys,extra_skills=(),budget=None):
    from .learning_identity import exists
    from .learning_journey import tag
    view=Metadata(db,budget);keys=list(dict.fromkeys(keys))
    if any(not isinstance(k,str)for k in keys):raise BudgetExceeded()
    inherited=getattr(db,'journey_tags',None)
    found={k:inherited[k]for k in keys if inherited is not None and k in inherited}
    if exists(view,'learning_question_tags'):
        missing=[k for k in keys if k not in found]
        for r in view.load('SELECT source_key,canonical_key,skills_json,equivalence_key,difficulty FROM learning_question_tags WHERE {keys} LIMIT ?',missing,key='source_key'):found[r['source_key']]=dict(r)
        fallback=[k for k in missing if k not in found]
        versions=[int(k[8:])for k in fallback if k.startswith('version:')and k[8:].isdigit()]
        if versions and exists(view,'cdnc_question_versions_v1'):
            values={r[0]:tuple(r)[1:]for r in view.load("SELECT version_id,source_question_id,sub_topic_code,practice_level,json_extract(raw_json,'$.stem_markdown') FROM cdnc_question_versions_v1 WHERE {keys} LIMIT ?",versions,key='version_id')}
            for identity in versions:view.remember(VERSION_SQL,(identity,),('source_question_id','sub_topic_code','practice_level','stem'),[values[identity]]if identity in values else[])
        # Original fallback preserves source aliases, core semantics and absence.
        for k in fallback:
            view.remember(TAG_SQL,(k,),('source_key',),[])
            found[k]=tag(view,k)
        skills=list(extra_skills)
        for t in found.values():skills.extend(json.loads(t.get('skills_json','[]')))
    else:skills=list(extra_skills);found={k:{}for k in keys}
    if any(not isinstance(s,str)for s in skills):raise BudgetExceeded()
    known=getattr(db,'journey_skill_titles',None)
    if known is not None:titles={s:known[s]for s in skills if s in known}
    else:
        titles={}
        # Preserve the existing memo's hot title lookups across cohorts. Each
        # unique skill is queried once per cohort on autocommit readers and
        # once per immutable transaction with the existing bounded memo.
        for identity in dict.fromkeys(skills):
            row=db.execute('SELECT title FROM learning_skills WHERE id=?',(identity,)).fetchone()
            if row:view.account((identity,row[0]));titles[identity]=row[0]
    cost=256*len(found)+256*len(titles);view.budget.add(0,cost);view.size+=cost
    view.tags=found;view.titles=titles;return view.finish()

def exam_rows(db,tags_db,cursor,sid,provider):
    from .learning_identity import exists
    if not enabled()or not capable(db)or not capable(tags_db):
        for row in cursor:yield row,db,tags_db
        return
    for part in parts(cursor):
        source,lookup=db,tags_db
        if enabled()and capable(db)and capable(tags_db)and len(part)>1:
            try:
                ids=[a['exam_id']for a in part]
                if any(type(i)is not int or i<=0 for i in ids):raise BudgetExceeded()
                budget=Budget(sum(retained(r)for r in part));view=Metadata(db,budget);items=defaultdict(list);retry=set();helped=defaultdict(list)
                for r in view.load('SELECT v.id,v.difficulty,i.max_points,q.topic_id,t.title,t.client_key,i.exam_id,i.position FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE {keys} LIMIT ?',ids,key='i.exam_id'):
                    if type(r['position'])is not int:raise BudgetExceeded()
                    items[r['exam_id']].append((r['position'],tuple(r)[:6]))
                for identity in items:items[identity]=[v for _,v in sorted(items[identity],key=lambda p:p[0])]
                if exists(view,'study_retakes'):retry={r[0]for r in view.load('SELECT exam_id FROM study_retakes WHERE {keys} LIMIT ?',ids,key='exam_id')}
                if exists(view,'learning_assistance'):
                    keys=[provider+':'+str(i)for i in ids]
                    for r in view.load('SELECT DISTINCT attempt_key,kind FROM learning_assistance WHERE {keys} LIMIT ?',keys,key='attempt_key',per_key=('student_id',sid)):helped[r['attempt_key']].append((r['kind'],))
                for i in ids:
                    view.remember(ITEM_SQL,(i,),('id','difficulty','max_points','topic_id','title','client_key'),items[i])
                    view.remember(RETRY_SQL,(i,),('1',),[(1,)]if i in retry else[])
                    view.remember(HELP_SQL,(sid,provider+':'+str(i)),('kind',),helped[provider+':'+str(i)])
                prefix='pilot-version:'if provider=='pilot'else'version:'
                lookup=tags_for(tags_db,[prefix+str(q[0])for group in items.values()for q in group],budget=budget)
                source=view.finish()
            except BudgetExceeded:
                source,lookup=db,tags_db
                view=items=retry=helped=None
        for row in part:yield row,source,lookup

def detail_rows(db,cursor,provider):
    if not enabled()or not capable(db):
        for row in cursor:yield row,db
        return
    for part in parts(cursor):
        lookup=db
        if enabled()and capable(db)and len(part)>1:
            try:
                keys=[];skills=[]
                for a in part:
                    spec=json.loads(a['snapshot_json'if provider=='event'else'snapshot'])
                    for q in spec['questions']:
                        keys.append(q['sourceKey']if provider=='event'else'school:'+q['id'])
                        if provider=='event':skills.extend(q['skills'])
                lookup=tags_for(db,keys,skills,Budget(sum(retained(r)for r in part)))
            except BudgetExceeded:lookup=db
        for row in part:yield row,lookup
