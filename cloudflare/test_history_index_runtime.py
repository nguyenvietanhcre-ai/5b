"""Actual Python Workerd SQL counters, synthetic data only, no paid providers."""
import importlib.util,json,os,secrets,sqlite3,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'cloudflare')]
import test_runtime as runtime
from backend import platform_api as api,history_index as index
import test_history_index_v2 as fixtures

def run(port=19872,pending=False,ledger_only=False):
 J=Path(tempfile.mkdtemp(prefix='f02-runtime-',dir=ROOT/'work'));worker=None;t=fixtures.HistoryIndexTests()
 node_root=next(p for p in(ROOT,*ROOT.parents)if(p/'node_modules/wrangler/bin/wrangler.js').is_file());original_start=runtime.LocalWorker.start
 class Local(runtime.LocalWorker):
  def start(self):
   runtime.ROOT=node_root
   try:return original_start(self)
   finally:runtime.ROOT=ROOT
 try:
  t.setUp();owners={};cases={}
  with api.connect(t.path,True)as db:
   for size in (()if ledger_only else(0,1,10,50,200,1000)):
    sid=5000+size;owners[size]=sid
    db.execute('INSERT INTO students(id,student_code,full_name,grade_level)VALUES(?,?,?,5)',(sid,'F02-QA-'+str(size),'Synthetic scale owner'))
    for _ in range(size):
     if not pending:t.clone(db,sid=sid)
     else:
      columns=[r[1]for r in db.execute('PRAGMA table_info(exams)')if r[1]!='id'];names=','.join(columns)
      values=','.join('?'if c=='exam_code'else str(sid)if c=='owner_student_id'else c for c in columns)
      eid=db.execute('INSERT INTO exams('+names+')SELECT '+values+' FROM exams WHERE id=?',('F02-PENDING-'+secrets.token_hex(12),t.exam['id'])).lastrowid
      fields=[r[1]for r in db.execute('PRAGMA table_info(exam_items)')];columns=','.join(fields);values=','.join('?'if c=='exam_id'else c for c in fields)
      db.execute('INSERT INTO exam_items('+columns+')SELECT '+values+' FROM exam_items WHERE exam_id=?',(eid,t.exam['id']))
      db.execute("INSERT INTO exam_attempts(exam_id,student_id,started_at,due_at,status,request_key)VALUES(?,?,'2026-01-01T00:00:00Z','2099-01-01T00:00:00Z','in_progress',?)",(eid,sid,secrets.token_hex(12)))
    cases['main-'+str(size)]=(size,sid)
   db.execute("UPDATE accounts SET vip_expires_at='2099-01-01T00:00:00Z' WHERE id=?",(t.session['account_id'],))
   question={'id':'f02-qa-q','label':'Câu 1','responseMode':'typed','requiresExplanation':False,'originalLabel':'Câu 1','originalPosition':1,'difficulty':1,'difficultyLabel':'Cơ bản','section':'answers','answerInstruction':'Nhập đáp số.','answerFields':[{'id':'answer','label':'Đáp số','kind':'short','unit':'','auto':True,'expected':'13'}],'grading':{'mode':'fields'},'maxPoints':'2','problem':'Tính 8 + 5.','answer':'13','steps':['8 + 5 = 13.'],'method':'Cộng.','status':'solved'}
   paper={'id':'f02-qa-paper','title':'Synthetic school scale','kind':'official','school':'cau-giay','year':2021,'duration':60,'questions':[question],'pages':[],'source':{}}
   db.execute('INSERT INTO school_paper_versions VALUES(?,?,?,?,?,?,?,?)',('f02-qa-paper-r1','f02-qa-paper',1,'official','cau-giay',2021,api.packed({k:v for k,v in paper.items()if k!='questions'}),'f02-synthetic'))
   for family,counts in([]if ledger_only else[('school-auto',(0,1,10,50,200,1000)),('school-ai',()if pending else(50,1000))]):
    for size in counts:
     sid=10000+(2000 if family=='school-ai'else 0)+size;cases[family+'-'+str(size)]=(size,sid)
     account_key='F02-QA-'+str(sid)
     aid=db.execute("INSERT INTO accounts(account_code,login_identifier,birth_year,invite_code,vip_expires_at,created_at)VALUES(?,?,2016,?,'2099-01-01T00:00:00Z','2026-01-01T00:00:00Z')",(account_key,account_key,account_key)).lastrowid
     db.execute('INSERT INTO students(id,student_code,full_name,grade_level,account_id)VALUES(?,?,?,5,?)',(sid,'F02-'+family+str(size),'Synthetic school owner',aid))
     for n in range(size):
      key=secrets.token_hex(16)
      db.execute('INSERT INTO school_exam_attempts(id,student_id,request_key,paper_id,snapshot,answers,created_at,due_at,submitted_at)VALUES(?,?,?,?,?,?,?,?,?)',(key,sid,key,paper['id'],api.packed(paper),'["0"]','2026-01-01T00:00:00Z','2099-01-01T00:00:00Z',None if pending else'2026-01-01T00:00:00Z'))
      if family=='school-ai':
       db.execute("INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,result_json,created_at,updated_at)VALUES(?,'school',?,?,0,'f02-qa-q',?,'Synthetic fixture','done',?,'2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')",(secrets.token_hex(16),key,sid,api.packed({'assessment':{'maxPoints':'2'}}),api.packed({'score':6,'status':'done','provider':'qa-fixture','summary':'Synthetic test result'})))
   if ledger_only:
    for size in(50,1000):
     sid=40000+size;owners[size]=sid;cases['main-ledger-'+str(size)]=(size,sid)
     db.execute('INSERT INTO students(id,student_code,full_name,grade_level)VALUES(?,?,?,5)',(sid,'F02-MAIN-LEDGER-'+str(size),'Synthetic old ledger owner'))
     # Old unrelated issues must not turn 12 selected AI-state lookups into
     # owner-wide scans. No spend/grant is created; these jobs stay ineligible.
     for n in range(size):
      db.execute("INSERT INTO entitlement_issues_v1(student_id,request_key,request_hash,kind,quantity,payload_json,created_at)VALUES(?,?,'qa','exam_general',1,'{\"examId\":-1}','2026-01-01T00:00:00Z')",(sid,'old-issue-'+str(n)))
     for n in range(size):
      eid,attempt=t.clone(db,sid=sid)
      db.execute('UPDATE exam_attempts SET request_key=?WHERE id=?',('member:missing-'+str(n),attempt))
      db.execute("INSERT INTO practice_ai_jobs(id,provider,attempt_id,student_id,position,question_id,snapshot_json,submission_text,state,result_json,created_at,updated_at)VALUES(?,'main',?,?,0,'qa-main',?,'Synthetic','done',?,'2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')",(secrets.token_hex(16),str(attempt),sid,api.packed({'assessment':{'maxPoints':'2'}}),api.packed({'score':6,'status':'done','provider':'qa-fixture'})))
   t.ready(db)
   first=dict(db.execute('SELECT id,exam_id,student_id FROM exam_attempts WHERE student_id=?ORDER BY id DESC LIMIT 1',(owners[1000],)).fetchone())
  payload,_=runtime.transfer_payload(t.path,J)
  operator=secrets.token_urlsafe(36);worker=Local(J,port,operator,secrets.token_urlsafe(36),modern_features=True)
  (worker.project/'runtime/qa_f02.py').write_text((ROOT/'cloudflare/fixtures/history_index_worker.txt').read_text(),encoding='utf-8')
  cfgfile=worker.project/'wrangler.jsonc';cfg=json.loads(cfgfile.read_text());cfg['main']='runtime/qa_f02.py';cfg['vars']['SCHEDULER_DUE_V1']='1';cfgfile.write_text(json.dumps(cfg))
  worker.start();client=runtime.HTTPClient(worker.origin);client.call('/__ops/import',payload,headers={'Authorization':'Bearer '+operator})
  report={'passed':False,'syntheticOnly':True,'paidCalls':0,'sizes':{},'directory':str(J),'status':'pending'if pending else'completed','ledgerOnly':ledger_only}
  status_query='&status=pending'if pending else'&status=completed'
  for name,(size,sid)in cases.items():
   measurements=[];cursor=None;count=0
   while True:
    suffix='?sid='+str(sid)+status_query+(('&cursor='+__import__('urllib.parse',fromlist=['quote']).quote(json.dumps(cursor)))if cursor else'')
    actual=client.call('/__f02/core'+suffix);legacy=client.call('/__f02/legacy'+suffix)
    assert actual['result']['items']==legacy['result'][0]and actual['result']['more']==legacy['result'][1]
    metric=actual['metrics'];assert metric['rowsWritten']==0,metric
    assert metric['sql']<=8,metric
    assert metric['rowsRead']<=300,(size,metric)
    assert not any('ROW_NUMBER'in q or 'practice_ai_jobs'in q or q.lstrip().upper().startswith(('INSERT ','UPDATE ','DELETE '))for q in metric['statements'])
    measurements.append({k:v for k,v in metric.items()if k!='statements'});count+=len(actual['result']['items'])
    if not actual['result']['more']:break
    cursor=[actual['result']['items'][-1][k]for k in('priority','time','provider','tie')]
   assert count==size,(size,count)
   full=client.call('/__f02/page?sid='+str(sid)+status_query);assert full['metrics']['rowsWritten']==0
   # Count the complete DTO too: a LIMIT on the head query cannot mask an
   # owner scan in progress, clocks or selected AI-state hydration.
   assert full['metrics']['rowsRead']<=300,(name,full['metrics'])
   if name.startswith('main-'):assert full['metrics']['sql']<=8,(name,full['metrics'])
   report['sizes'][name]={'items':count,'pages':len(measurements),'maxRowsRead':max(m['rowsRead']for m in measurements),'maxSQL':max(m['sql']for m in measurements),'fullPage':{k:v for k,v in full['metrics'].items()if k!='statements'}}
  for family in('main','school-auto','school-ai','main-ledger'):
   if family+'-1000'in report['sizes']:
    assert report['sizes'][family+'-1000']['fullPage']['rowsRead']<=report['sizes'][family+'-50']['fullPage']['rowsRead']+10
  before=client.call('/__f02/page?sid='+str(owners[1000])+status_query);old_cursor=before['result']['nextCursor']
  if not pending:client.call('/__f02/mutate',{'sid':first['student_id'],'attempt':first['id'],'earned':2,'fail':True})
  fallback=client.call('/__f02/page?sid='+str(first['student_id'])+status_query)
  # The changed perfect attempt sorts after all remaining nonperfect attempts.
  if not pending:assert str(first['exam_id'])not in[r['id']for r in fallback['result']['items']]
  client.call('/__f02/tick')
  worker.stop();worker.start();client=runtime.HTTPClient(worker.origin)
  cold=client.call('/__f02/page?sid='+str(first['student_id'])+status_query)
  assert cold['result']==fallback['result'];assert cold['epoch']!=before['epoch']
  assert cold['metrics']['rowsWritten']==0,cold['metrics']
  if old_cursor:client.call('/__f02/page?sid='+str(first['student_id'])+status_query+'&cursor='+old_cursor)
  report.update(passed=True,restartPreservedReady=True,oldCursorAccepted=True,projectionFailurePreservedMutation=not pending,compatibilityReaderFresh=not pending)
  (J/'RESULT.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
  return report
 finally:
  if worker:worker.stop()
  t.doCleanups()

if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser();parser.add_argument('--pending',action='store_true');parser.add_argument('--ledger-only',action='store_true');parser.add_argument('--port',type=int,default=19872);args=parser.parse_args();run(args.port,args.pending,args.ledger_only)
