"""Read-only QA oracle: consume and read cursor stats in the same JS frame."""
import json
from collections import defaultdict
from pyodide.ffi import to_js
from workers import import_from_javascript,python_to_rpc
class Replayed:
    def __init__(self,data):
        self.columnNames=data['names'];self.values=data['rows'];self.index=0
        self.rowsRead=data['read'];self.rowsWritten=data['written'];self.initial=data['initial']
    def raw(self):
        while self.index<len(self.values):
            value=self.values[self.index];self.index+=1;yield value
    def __iter__(self):
        for value in self.raw():yield dict(zip(self.columnNames,value))
    def one(self):
        values=list(self)
        if len(values)!=1:raise ValueError('Expected exactly one QA row')
        return values[0]
    def toArray(self):return list(self)
class RawOracle:
    def __init__(self,inner):
        self.inner=inner;self.records=[]
        self.consume=import_from_javascript('qa_progress_sql.mjs').consume
    def __getattr__(self,name):return getattr(self.inner,name)
    def exec(self,sql,*params):
        data=json.loads(str(self.consume(getattr(self.inner,'_binding',self.inner),sql,python_to_rpc(list(params)))))
        cursor=Replayed(data)
        kind=next((name for token,name in [('FROM exam_attempts','attempts'),('FROM exam_items','items'),('FROM study_retakes','retakes'),('FROM learning_assistance','assistance'),('FROM learning_question_tags','tags'),('FROM learning_skills','skills')]if token in sql),'other')
        self.records.append((kind,len(cursor.values),cursor.rowsRead,cursor.rowsWritten,cursor.initial))
        return cursor
    def summary(self):
        groups=defaultdict(lambda:{'execAttempts':0,'returnedRows':0,'rowsRead':0,'rowsWritten':0,'initialRead':0})
        for kind,returned,read,written,initial in self.records:
            g=groups[kind];g['execAttempts']+=1;g['returnedRows']+=returned;g['rowsRead']+=read;g['rowsWritten']+=written;g['initialRead']+=initial
        return {'groups':dict(groups),**{name:sum(g[name]for g in groups.values())for name in('execAttempts','returnedRows','rowsRead','rowsWritten','initialRead')}}
