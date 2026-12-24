"""Bounded F03 preparation and independent Python/SQL parity under release lock."""
import json
from backend import platform_api as api,group_game_results as facts
from sqlite_storage import Connection
import legacy_sql_bounded_audit as bounded

def identity(release_id):return bounded.key(release_id,'group-results-parity-v1')

def prepare(database,release_id):
    bounded.require_complete(database,release_id)
    comparison=bounded.load(database,bounded.key(release_id,'compare-v3'))
    if not comparison or not comparison.get('complete')or comparison['report']['status']!='passed':raise api.APIError('Audit original rows before preparing game facts.',409)
    def step():
        with api.connect(database,True)as db:
            batch=facts.backfill(db,limit=4)
            if not batch['complete']:return {'complete':False,'stage':'backfill','rooms':batch['rooms']}
            work=db.execute('SELECT capture_revision FROM '+facts.WORK+' WHERE id=1').fetchone()
            state=bounded.load(database,identity(release_id))
            if not state or state['captureRevision']!=work['capture_revision']:
                if bounded.load(database,bounded.key(release_id,'compare-games-v1')):
                    raise api.APIError('Game sources changed after the second audit began; start a fresh locked release.',409)
                state={'cursor':None,'rooms':0,'facts':0,'complete':False,'captureRevision':work['capture_revision']}
            if not state['complete']:
                suffix=''if state['cursor']is None else' WHERE rowid>?'
                args=()if state['cursor']is None else(state['cursor'],)
                rows=db.execute('SELECT rowid sequence,id,mode,status,payload_json FROM group_game_rooms'+suffix+' ORDER BY rowid LIMIT 4',args).fetchall()
                for row in rows:
                    expected=facts.classify(row['mode'],row['status'],json.loads(row['payload_json']))if row['status']=='finished'and row['mode']in facts.MODES else{}
                    actual={int(r['student_key']):r['outcome']for r in db.execute('SELECT CAST(student_id AS TEXT)student_key,outcome FROM '+facts.FACT+' WHERE room_id=?',(row['id'],))}
                    if actual!=expected:raise api.APIError('Game result parity failed; keep release closed.',409)
                    state['facts']+=len(expected);state['rooms']+=1;state['cursor']=row['sequence']
                if len(rows)<4:
                    if state['facts']!=db.execute('SELECT COUNT(*)FROM '+facts.FACT).fetchone()[0]:raise api.APIError('Unexpected game facts; keep release closed.',409)
                    state['complete']=True
                bounded.put(database,identity(release_id),state)
            return {'complete':state['complete'],'stage':'parity','rooms':state['rooms'],'facts':state['facts']}
    return database.transaction(step).get('result')

def require_ready(database,release_id,*,enabled=True):
    if not facts.available(Connection(database)):
        raise api.APIError("F03 game facts have not been migrated; keep release closed.",409)
    state=bounded.load(database,identity(release_id));audit=bounded.load(database,bounded.key(release_id,'compare-games-v1'))
    row=Connection(database).execute('SELECT ready,enabled,capture_enabled,capture_revision FROM '+facts.WORK+' WHERE id=1').fetchone()
    if not state or not state.get('complete')or not audit or not audit.get('complete')or audit['report']['status']!='passed'or not row['ready']or not row['capture_enabled']or(enabled and not row['enabled'])or row['capture_revision']!=state['captureRevision']:
        raise api.APIError('F03 game results are not ready.',409)

def activate(database,release_id):
    def enable():
        require_ready(database,release_id,enabled=False)
        Connection(database).execute('UPDATE '+facts.WORK+' SET enabled=1 WHERE id=1')
        return {'enabled':True,'captureEnabled':True}
    return database.transaction(enable).get('result')
