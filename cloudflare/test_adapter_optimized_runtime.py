"""The existing real-Workerd integration suite with the three opt-in flags on."""
import json,sys
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1])]
import test_runtime as runtime

def run():
 original=runtime.LocalWorker.__init__
 def configured(self,*args,**kwargs):
  original(self,*args,**kwargs)
  path=self.project/'wrangler.jsonc';config=json.loads(path.read_text(encoding='utf-8'))
  config['vars'].update(MAM_TOAN_ARENA_CANDIDATES_V2='1',MAM_TOAN_ARENA_JOURNAL_V1='1',MAM_TOAN_SQL_KNOWN_WRITERS_V1='1',
   MAM_TOAN_SQL_RESULTLESS_V1='1',MAM_TOAN_SQL_METRICS='1',MAM_TOAN_SQL_LIVE_CURSOR_V2='1')
  path.write_text(json.dumps(config),encoding='utf-8')
 runtime.LocalWorker.__init__=configured
 try:return runtime.run(22450)
 finally:runtime.LocalWorker.__init__=original

if __name__=='__main__':raise SystemExit(run())
