"""Bounded F02 preparation behind the existing authenticated release lock."""
import json
from backend import platform_api as api,history_index as index,history_projection as history
from sqlite_storage import Connection
import bounded_release_audit as bounded
import release_audit as audit

def identity(release_id):return bounded.key(release_id,'history-parity-v2')

def prepare(database,release_id):
    before=bounded.require_complete(database,release_id)
    comparison=bounded.load(database,bounded.key(release_id,'compare-v3'))
    if not comparison or not comparison.get('complete')or comparison['report']['status']!='passed':raise api.APIError('Audit original rows before history preparation.',409)
    def step():
        with api.connect(database,True)as db:
            batch=index.tick(db,limit=4)
            if batch['failures']:raise api.APIError('History root failed; keep release closed and reconcile before retry.',409)
            work=db.execute('SELECT * FROM practice_history_work_v2 WHERE id=1').fetchone()
            if not work['ready']or db.execute('SELECT 1 FROM practice_history_dirty_v2 LIMIT 1').fetchone():
                return {'complete':False,'stage':'backfill','phase':work['phase']}
            state=bounded.load(database,identity(release_id))
            if not state or state.get('captureRevision')!=work['capture_revision']:
                state={'student':0,'status':False,'cursor':None,'pages':0,'owners':0,'complete':False,'captureRevision':work['capture_revision']}
            if state.get('complete'):
                if state['captureRevision']!=work['capture_revision']:raise api.APIError('History changed after parity seal.',409)
                return {'complete':True,'stage':'parity','pages':state['pages'],'owners':state['owners']}
            if not state['student']:
                row=db.execute('SELECT MIN(student_id)FROM practice_history_sources_v2').fetchone()[0]
                state['student']=row or 0
                if row is None:state.update(complete=True,captureRevision=work['capture_revision'])
            if not state['complete']:
                sid=state['student'];done=state['status'];cursor=state['cursor']
                expected,more=history._legacy_page_rows(db,sid,done,cursor)
                actual,new_more=index.page_rows(db,sid,done,cursor)
                if actual!=expected or more!=new_more:raise api.APIError('History parity failed; keep release closed.',409)
                state['pages']+=1
                if more:state['cursor']=[actual[-1][k]for k in('priority','time','provider','tie')]
                else:
                    state['cursor']=None
                    if not done:state['status']=True
                    else:
                        state['owners']+=1;state['status']=False
                        following=db.execute('SELECT MIN(student_id)FROM practice_history_sources_v2 WHERE student_id>?',(sid,)).fetchone()[0]
                        if following is None:state.update(complete=True,captureRevision=work['capture_revision'])
                        else:state['student']=following
            bounded.put(database,identity(release_id),state)
            return {'complete':state['complete'],'stage':'parity','pages':state['pages'],'owners':state['owners']}
    return database.transaction(step).get('result')

def activate(database,release_id):
    state=bounded.load(database,identity(release_id))
    final=bounded.load(database,bounded.key(release_id,'compare-history-v2'))
    if not state or not state.get('complete')or not final or not final.get('complete')or final['report']['status']!='passed':raise api.APIError('Complete history parity and final row audit before activation.',409)
    def enable():
        db=Connection(database)
        row=db.execute('SELECT ready,capture_revision FROM practice_history_work_v2 WHERE id=1').fetchone()
        if not row['ready']or row['capture_revision']!=state['captureRevision']or db.execute('SELECT 1 FROM practice_history_dirty_v2 LIMIT 1').fetchone()or db.execute('SELECT 1 FROM practice_history_index_v2 WHERE policy_due_at<=?LIMIT 1',(api.stamp(),)).fetchone():raise api.APIError('History is not ready.',409)
        db.execute('UPDATE practice_history_work_v2 SET enabled=1 WHERE id=1')
        return {'enabled':True,'parityPages':state['pages'],'owners':state['owners']}
    return database.transaction(enable).get('result')

def require_ready(database,release_id):
    state=bounded.load(database,identity(release_id))
    row=Connection(database).execute('SELECT ready,enabled,capture_revision FROM practice_history_work_v2 WHERE id=1').fetchone()
    final=bounded.load(database,bounded.key(release_id,'compare-history-v2'))
    if not state or not state.get('complete')or not row['ready']or not row['enabled']or row['capture_revision']!=state['captureRevision']or not final or not final.get('complete')or final['report']['status']!='passed' or Connection(database).execute('SELECT 1 FROM practice_history_index_v2 WHERE policy_due_at<=?LIMIT 1',(api.stamp(),)).fetchone():raise api.APIError('F02 history release is not ready.',409)
