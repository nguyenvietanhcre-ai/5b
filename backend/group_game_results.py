"""Disposable game facts, maintained atomically by bounded room SQL triggers."""
import math
from .schema_capabilities import schema_probe

FACT='group_game_results_v1'
WORK='group_game_result_work_v1'
MODES=('capture_flag','animal_race')

def available(db):return bool(schema_probe(db,WORK).fetchone())

def classify(mode,status,room):
    """Golden Python semantics of the existing authenticated integer-SID reader."""
    if status!='finished'or mode not in MODES:return {}
    result={};players=room.get('players',[])
    if not isinstance(players,list):raise ValueError('Unsupported group roster')
    for player in players:
        if not isinstance(player,dict):raise ValueError('Unsupported group player')
        value=player.get('studentId')
        if isinstance(value,int):sid=int(value)
        elif isinstance(value,float)and math.isfinite(value)and value.is_integer():sid=int(value)
        else:continue
        if not -(2**63)<=sid<=2**63-1 or sid in result:continue
        result[sid]='win'if room.get('winnerId')==sid else'lose'if room.get('winnerId')is not None or player.get('forfeited')else'draw'
    return result

def insert_sql(source,where=''):
    """Only trusted source expressions are accepted by this internal builder."""
    assert source in ('group_game_rooms','(SELECT NEW.id id,NEW.mode mode,NEW.status status,NEW.payload_json payload_json)')
    assert where in ('','AND r.id=?')
    player="CASE WHEN p.type='object'THEN p.value ELSE '{}'END"
    sid="json_extract("+player+",'$.studentId')"
    eligible="r.status='finished'AND r.mode IN('capture_flag','animal_race')AND(SELECT capture_enabled FROM "+WORK+" WHERE id=1)=1"
    # First numeric identity wins, matching next(player for ... == integer SID).
    # Neither isBot nor hasCompanions/source pool alters the original summary.
    return '''INSERT INTO '''+FACT+'''(room_id,student_id,mode,outcome,source_revision)
      SELECT s.room_id,s.student_id,s.mode,
        CASE WHEN s.winner_type IN('integer','real','true','false')AND s.winner=s.student_id THEN 'win'
          WHEN(s.winner_type IS NOT NULL AND s.winner_type<>'null')OR
            CASE json_type(s.player,'$.forfeited')
              WHEN 'true'THEN 1 WHEN 'integer'THEN json_extract(s.player,'$.forfeited')<>0
              WHEN 'real'THEN json_extract(s.player,'$.forfeited')<>0
              WHEN 'text'THEN length(json_extract(s.player,'$.forfeited'))>0
              WHEN 'array'THEN json_array_length(json_extract(s.player,'$.forfeited'))>0
              WHEN 'object'THEN EXISTS(SELECT 1 FROM json_each(json_extract(s.player,'$.forfeited'))LIMIT 1)
              ELSE 0 END THEN 'lose'ELSE 'draw'END,
        (SELECT capture_revision FROM '''+WORK+''' WHERE id=1)
      FROM(SELECT r.id room_id,r.mode,'''+player+''' player,CAST('''+sid+'''AS INTEGER)student_id,
          json_extract(r.payload_json,'$.winnerId')winner,json_type(r.payload_json,'$.winnerId')winner_type,
          ROW_NUMBER()OVER(PARTITION BY r.id,CAST('''+sid+'''AS INTEGER)ORDER BY CAST(p.key AS INTEGER))ordinal
        FROM '''+source+''' r CROSS JOIN json_each(CASE WHEN '''+eligible+''' THEN r.payload_json ELSE '{}'END,'$.players')p
        WHERE json_type('''+player+''','$.studentId')IN('integer','real','true','false')
          AND '''+sid+'''BETWEEN -9223372036854775808 AND 9223372036854775807
          AND '''+sid+'''=CAST('''+sid+'''AS INTEGER) '''+where+''')s WHERE ordinal=1'''

def project(db,rid):
    db.execute('DELETE FROM '+FACT+' WHERE room_id=?',(rid,))
    db.execute(insert_sql('group_game_rooms','AND r.id=?'),(rid,))

def backfill(db,limit=4):
    state=db.execute('SELECT *FROM '+WORK+' WHERE id=1').fetchone()
    if not state['capture_enabled']:raise ValueError('Game capture is disabled')
    if state['ready']:return {'complete':True,'rooms':0}
    condition=''if state['cursor']is None else' WHERE rowid>?'
    args=(limit,)if state['cursor']is None else(state['cursor'],limit)
    rows=db.execute('SELECT rowid sequence,id FROM group_game_rooms'+condition+' ORDER BY rowid LIMIT ?',args).fetchall()
    for row in rows:project(db,row['id'])
    if rows:db.execute('UPDATE '+WORK+' SET cursor=?WHERE id=1',(rows[-1]['sequence'],))
    done=len(rows)<limit
    if done:db.execute('UPDATE '+WORK+' SET ready=1 WHERE id=1')
    return {'complete':done,'rooms':len(rows)}

def legacy_counts(db,sid):
    import json
    result={'wins':0,'losses':0,'draws':0}
    for row in db.execute("SELECT payload_json FROM group_game_rooms WHERE status='finished'AND mode IN('capture_flag','animal_race')"):
        room=json.loads(row[0]);player=next((p for p in room.get('players',[])if p.get('studentId')==sid),None)
        if player:
            key='wins'if room.get('winnerId')==sid else'losses'if room.get('winnerId')is not None or player.get('forfeited')else'draws'
            result[key]+=1
    return result

def counts(db,sid):
    state=db.execute('SELECT ready,enabled,capture_enabled FROM '+WORK+' WHERE id=1').fetchone()if available(db)else None
    if not state or not all(state[k]for k in('ready','enabled','capture_enabled'))or not isinstance(sid,int):return legacy_counts(db,sid)
    result={'wins':0,'losses':0,'draws':0}
    for row in db.execute('SELECT outcome,COUNT(*)n FROM '+FACT+' WHERE student_id=?GROUP BY outcome',(sid,)):
        result[{'win':'wins','lose':'losses','draw':'draws'}[row['outcome']]]=row['n']
    return result

def disable(db):
    db.execute('UPDATE '+WORK+' SET enabled=0,ready=0,capture_enabled=0,cursor=NULL WHERE id=1')
    return {'enabled':False,'captureEnabled':False,'sourceChanged':False}
