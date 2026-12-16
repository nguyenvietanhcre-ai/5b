"""Zero-row schema capability probes for optional runtime relations.

PRAGMA table_list retains table/view distinctions without scanning sqlite_schema
or reading a row of account data. No result survives the current SQL call, so
DDL, rollback and external migrations are immediately visible. Index/trigger
probes keep their original sqlite_master semantics.
"""
import json,re
from pathlib import Path
from .read_memo import Rows

RELATIONS=frozenset(json.loads(Path(__file__).with_name('schema-relations.json').read_text()))
DESCRIPTION=(('1',None,None,None,None,None,None),)

def schema_probe(db,name,kind=None):
    if kind not in(None,'table','view'):raise ValueError('Unsupported schema probe')
    if not isinstance(name,str)or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*',name)or(kind is None and name not in RELATIONS):
        sql='SELECT 1 FROM sqlite_master WHERE name=?'+(' AND type=?'if kind else'')
        return db.execute(sql,(name,kind)if kind else(name,))
    found=False
    for row in db.execute("PRAGMA table_list('"+name+"')"):
        if row[0]!='main' or row[1]!=name:continue
        found=kind is None or(row[2]=='view'if kind=='view'else row[2]in('table','virtual','shadow'))
        if found:break
    return Rows([(1,)]if found else[],DESCRIPTION)
