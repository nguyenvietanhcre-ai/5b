"""Zero-row schema capability probes for optional runtime relations.

Transaction wrappers reuse the schema within their current SQLite snapshot.
Raw/autocommit connections retain live probes. DDL and transaction boundaries
invalidate the wrapper; index/trigger probes keep sqlite_master semantics.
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
    capabilities=getattr(db,'schema_capabilities',None)
    relations=capabilities() if callable(capabilities) else None
    if relations is not None:
        relation=relations.get(name)
        # Runtime-owned Cloudflare metadata is also present in the startup
        # snapshot. Unknown missing names remain live, including external test
        # fixtures and metadata created by a release operation after startup.
        if relation is None and name not in RELATIONS and callable(getattr(db,'committed_structure',None)):
            return db.execute('SELECT 1 FROM sqlite_master WHERE name=?'+(' AND type=?'if kind else''),(name,kind)if kind else(name,))
        found=relation is not None
        if kind=='view':found=relation=='view'
        elif kind=='table':found=relation in ('table','virtual','shadow')
        return Rows([(1,)]if found else[],DESCRIPTION)
    # Raw/autocommit callers stay live. Query structure only, never user rows.
    sql='SELECT 1 FROM sqlite_master WHERE name=?'+(' AND type=?'if kind else" AND type IN('table','view')")
    return db.execute(sql,(name,kind)if kind else(name,))
