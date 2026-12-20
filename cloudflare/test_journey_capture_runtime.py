"""Synthetic F18 capture budgets and migration atomicity on real Workerd SQLite.

Run directly after installing the locked root Node dependencies. No Cloudflare
credentials, production database, private school inputs or paid AI are used.
"""
import argparse,json,os,sqlite3,subprocess,sys,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.database import BACKEND,execute_sql
MIGRATION='0104_journey_capture_target_keys.sql'

def split_sql(sql):
    value=''
    for line in sql.splitlines(keepends=True):
        value+=line
        if sqlite3.complete_statement(value):
            yield value;value=''
    if value.strip():raise ValueError('Incomplete migration')

def run():
    (ROOT/'work').mkdir(exist_ok=True)
    directory=Path(tempfile.mkdtemp(prefix='f18-capture-',dir=ROOT/'work'))
    with sqlite3.connect(':memory:') as db:
        for file in sorted((BACKEND/'migrations').glob('*.sql')):
            if file.name>=MIGRATION:break
            execute_sql(db,file.read_text(encoding='utf-8'))
        schema=[r[0] for r in db.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY CASE type WHEN 'table'THEN 0 WHEN 'view'THEN 1 WHEN 'index'THEN 2 ELSE 3 END,name")]
    payload={'schema':schema,'migration':list(split_sql((BACKEND/'migrations'/MIGRATION).read_text(encoding='utf-8')))}
    file=directory/'capture-payload.json';file.write_text(json.dumps(payload),encoding='utf-8')
    env=dict(os.environ)
    for key in ('TEMP','TMP','TMPDIR'):env[key]=str(directory)
    result=subprocess.run(['node',str(Path(__file__).with_suffix('.cjs')),str(file)],cwd=ROOT,env=env,capture_output=True)
    (directory/'run.log').write_bytes(result.stdout+result.stderr)
    if result.returncode:raise RuntimeError('Capture regression failed: '+str(directory/'run.log'))
    report=json.loads((directory/'CAPTURE-WORKERD.json').read_text())
    assert report['passed'] and report['upgradeAtomicAndRowsPreserved']
    print(json.dumps({'passed':True,'directory':str(directory),'cases':len(report['cases']),'upgradeAtomicAndRowsPreserved':True,'syntheticOnly':True}))
    return report,directory

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.parse_args();run()
