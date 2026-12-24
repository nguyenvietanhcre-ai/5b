"""Bounded SQL memo for one immutable read snapshot; never shared across principals."""
from collections import OrderedDict
from .sql_metrics import memo
from collections.abc import Mapping

class Rows:
    def __init__(self,rows,description):self.rows=rows;self.description=description;self.index=0;self.rowcount=-1;self.lastrowid=None
    def fetchone(self):
        if self.index>=len(self.rows):return None
        row=self.rows[self.index];self.index+=1;return row
    def fetchall(self):rows=self.rows[self.index:];self.index=len(self.rows);return list(rows)
    def fetchmany(self,size=1):rows=self.rows[self.index:self.index+size];self.index+=len(rows);return list(rows)
    def __iter__(self):return self
    def __next__(self):
        row=self.fetchone()
        if row is None:raise StopIteration
        return row

class ReadMemo:
    def __init__(self,db):
        if not db.in_transaction or not db.execute('PRAGMA query_only').fetchone()[0]:raise ValueError('Read snapshot required')
        self.db=db;self.cache=OrderedDict();self.size=0;self.request_memberships={}
    def __getattr__(self,name):return getattr(self.db,name)
    def execute(self,sql,parameters=()):
        if not sql.lstrip().upper().startswith('SELECT'):return self.db.execute(sql,parameters)
        key=(sql,tuple(sorted(parameters.items())) if isinstance(parameters,Mapping) else tuple(parameters))
        if key in self.cache:
            memo(True)
            self.cache.move_to_end(key);rows,description,_=self.cache[key];return Rows(rows,description)
        memo(False)
        cursor=self.db.execute(sql,parameters);rows=tuple(cursor.fetchall());size=sum(sum(len(v) if isinstance(v,(bytes,str)) else 8 for v in row)for row in rows)+len(sql)
        if size<4*1024*1024:
            self.cache[key]=(rows,cursor.description,size);self.size+=size
            while self.size>8*1024*1024 or len(self.cache)>6000:
                _,(_,_,old)=self.cache.popitem(last=False);self.size-=old
        return Rows(rows,cursor.description)
