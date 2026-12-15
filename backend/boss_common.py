"""Room-wide visible fields only; no questions, answers, cookies or raw player IDs."""
import json,time
from . import platform_api as api,game_presence

def read(runtime,rid):
    with api.connect(runtime.game_reads) as db:
        row=db.execute('SELECT id,status,hp,max_hp,closes_at FROM boss_events WHERE id=?',(rid,)).fetchone()
        if not row or row['status']!='open':return None
        online=game_presence.online(runtime.database_path,rid);marks=','.join('?' for _ in online) or 'NULL'
        players=[dict(p) for p in db.execute("SELECT s.id,s.full_name,m.name mascot,c.xp FROM boss_members b JOIN students s ON s.id=b.student_id JOIN student_companions c ON c.student_id=s.id JOIN mascots m ON m.id=c.mascot_id JOIN game_claims g ON g.student_id=b.student_id AND g.game='boss' AND g.room_id=b.event_id WHERE b.event_id=? AND s.id IN ("+marks+') ORDER BY s.id LIMIT 6',(rid,*online))]
        count=db.execute("SELECT count(*) FROM boss_members b JOIN game_claims g ON g.student_id=b.student_id AND g.game='boss' AND g.room_id=b.event_id WHERE b.event_id=? AND b.student_id IN ("+marks+')',(rid,*online)).fetchone()[0]
        ranking=[dict(p) for p in db.execute('SELECT b.student_id,s.full_name,b.grade,b.correct,b.answer_seconds FROM boss_members b JOIN students s ON s.id=b.student_id WHERE b.event_id=? AND b.submitted>0 ORDER BY b.grade,b.correct DESC,b.answer_seconds ASC,b.student_id',(rid,))]
    by_grade={};ranks={};counts={}
    for p in ranking:
        g=p['grade'];counts[g]=counts.get(g,0)+1
        if p['correct']>0:ranks[p['student_id']]=counts[g]
        if len(by_grade.setdefault(g,[]))<50:by_grade[g].append({'sid':p['student_id'],'name':api.safe_nickname(p['full_name']),'damage':p['correct'],'seconds':p['answer_seconds']})
    visible=[{'sid':p['id'],'name':api.safe_nickname(p['full_name']),'mascot':api.mascot_code(p['mascot']),'xp':p['xp']} for p in players]
    return {'base':{'id':rid,'status':row['status'],'hp':row['hp'],'maxHp':row['max_hp'],'closesAt':row['closes_at']*1000,'playersOnline':count},'players':visible,'boards':by_grade,'ranks':ranks,'serverTime':int(time.time()*1000)}

def packet(shared,sid,grade):
    def visible(row):return {**{k:v for k,v in row.items() if k!='sid'},'mine':row['sid']==sid}
    common={**{key:shared['base'][key] for key in ('id','status','hp','maxHp','closesAt','playersOnline')},'players':[visible(p) for p in shared['players']],'leaderboard':[visible(p) for p in shared['boards'].get(grade,[])],'leaderboardGrade':grade,'gradeRank':shared['ranks'].get(sid)}
    return json.dumps({'type':'boss-common','common':common,'serverTime':shared['serverTime']},ensure_ascii=False,separators=(',',':'))
