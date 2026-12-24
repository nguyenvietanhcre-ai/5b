"""Server-owned pause/resume clocks. A lost heartbeat pauses at its last checkpoint."""
import re,time
from datetime import datetime,timezone
from . import platform_api as api

LEASE_SECONDS=135
HEARTBEAT_MS=45000
def row(db,provider,key):
    return db.execute('SELECT * FROM practice_sessions_v3 WHERE provider=? AND attempt_key=?',(provider,str(key))).fetchone()
def projection(db,provider,key):
    return project(row(db,provider,key))

def project(r):
    if not r:return {}
    clock=time.time();live=r['state']=='running' and clock<=r['lease_until']
    left=max(0,r['remaining_ms']-int((clock-r['checkpoint_at'])*1000)) if live else r['remaining_ms']
    return {'runState':r['state'] if r['state']!='running' or live else 'paused','remainingMs':left,'totalMs':r['total_ms'],'serverTime':int((clock if live else r['checkpoint_at'])*1000),'heartbeatIntervalMs':HEARTBEAT_MS,'leaseSeconds':LEASE_SECONDS,'presenceIncluded':True}
def paused(db,provider,key):return projection(db,provider,key).get('runState')=='paused'
def expired(db,provider,key,due):
    view=projection(db,provider,key)
    if view:return view['runState']=='running' and view['remainingMs']<=0
    return due<=api.stamp()
def register(db,provider,key,sid,due,total):
    left=max(0,int((datetime.fromisoformat(due.replace('Z','+00:00')).timestamp()-time.time())*1000))
    db.execute("INSERT OR IGNORE INTO practice_sessions_v3 VALUES(?,?,?,'paused',?,?,?,0)",(provider,str(key),sid,left,total,time.time()))
def finish(db,provider,key):
    view=projection(db,provider,key)
    if view and view['runState']!='submitted':db.execute("UPDATE practice_sessions_v3 SET state='submitted',remaining_ms=?,checkpoint_at=?,lease_until=0 WHERE provider=? AND attempt_key=?",(view['remainingMs'],time.time(),provider,str(key)))
def dispatch(db,session,method,path,body):
    m=re.fullmatch(r'/api/v1/practice-sessions/(main|school)/(\d+|[a-f0-9]{32})/(resume|pause|heartbeat)',path)
    if not m or method!='POST':raise api.APIError('Không tìm thấy.',404)
    provider,key,action=m.groups();sid=session['student_id']
    if body:raise api.APIError('Đồng hồ được quản lý bởi máy chủ.')
    if provider=='main':
        attempt=api.owned_attempt(db,session,int(key));submitted=attempt['status']=='submitted';due=attempt['due_at']
        total=db.execute('SELECT duration_minutes*60000 FROM exams WHERE id=?',(int(key),)).fetchone()[0]
    else:
        from .school_exams import owned
        import json
        attempt=owned(db,sid,key);submitted=bool(attempt['submitted_at']);due=attempt['due_at'];total=json.loads(attempt['snapshot'])['duration']*60000
    register(db,provider,key,sid,due,total)
    if submitted:finish(db,provider,key);return projection(db,provider,key)
    r=row(db,provider,key);view=projection(db,provider,key);clock=time.time();left=view['remainingMs']
    if action=='resume':state='running'
    elif action=='heartbeat':state='running' if view['runState']=='running' else 'paused'
    else:state='paused'
    db.execute('UPDATE practice_sessions_v3 SET state=?,remaining_ms=?,checkpoint_at=?,lease_until=? WHERE provider=? AND attempt_key=?',(state,left,clock,clock+LEASE_SECONDS if state=='running' else 0,provider,key))
    if state=='running':
        deadline=datetime.fromtimestamp(clock+left/1000,timezone.utc).isoformat().replace('+00:00','Z')
        if provider=='main':db.execute('UPDATE exam_attempts SET due_at=? WHERE id=?',(deadline,attempt['id']))
        # School snapshots pin their original deadline. The sidecar owns resumed time.
    if state=='running':
        from .presence import touch
        touch(db,session)
    return projection(db,provider,key)
