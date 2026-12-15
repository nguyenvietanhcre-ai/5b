"""CI contract for new unbounded literal SELECTs; dynamic SQL needs runtime QA.

Existing reviewed bulk operations are recorded by query fingerprint, not line
number. This is a regression gate, not a proof that a query is efficient.
"""
import ast,hashlib,json,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASELINE=Path(__file__).with_name('read-query-contracts.json')

def inventory():
    found={}
    for path in sorted((ROOT/'backend').glob('*.py')):
        tree=ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if not isinstance(node,ast.Call)or not isinstance(node.func,ast.Attribute)or node.func.attr!='execute'or not node.args:continue
            sql=node.args[0]
            if not isinstance(sql,ast.Constant)or not isinstance(sql.value,str):continue
            text=' '.join(sql.value.split())
            if not text.upper().startswith('SELECT ')or 'WHERE'in text.upper()or 'LIMIT'in text.upper():continue
            key=path.name+':'+hashlib.sha256(text.encode()).hexdigest()[:20]
            found[key]={'file':path.name,'line':node.lineno,'query':text}
    return found

def check():
    found=inventory();contracts=json.loads(BASELINE.read_text(encoding='utf-8'))
    added={k:v for k,v in found.items()if k not in contracts}
    if added:
        for value in added.values():print(f"Review unbounded read: {value['file']}:{value['line']}")
        raise SystemExit('New unbounded SQL requires a bounded query or an explicit reviewed bulk-read contract.')
    print(f'Read query contracts passed: {len(found)} reviewed bulk reads; new unbounded literal reads:0. Dynamic SQL still requires query-plan/budget tests.')

if __name__=='__main__':check()
