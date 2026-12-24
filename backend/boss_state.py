"""Owned Boss HTTP state: batch immutable facts, keep all private fields fresh."""
from . import platform_api as api,game_claims as claims,boss_board

def read(handler,db,session,now,grade,active,next_window,scheduled,claim):
    from . import boss_events as events
    sid=session['student_id'];database=handler.server.database_path
    latest=db.execute('SELECT e.* FROM boss_events e JOIN boss_members m ON m.event_id=e.id WHERE m.student_id=? AND e.settled=1 ORDER BY e.opens_at DESC LIMIT 1',(sid,)).fetchone()
    pool=claims.pool(handler,db,'boss');official=pool.startswith('sgk-free:')
    previous=db.execute("SELECT e.* FROM boss_events e WHERE(e.settled=1 OR e.closes_at<=? OR e.status='defeated')AND EXISTS(SELECT 1 FROM boss_members m WHERE m.event_id=e.id AND m.grade=?)AND((?=1 AND e.bank_revision LIKE 'sgk-free-%')OR(?=0 AND e.bank_revision NOT LIKE 'sgk-free-%'))ORDER BY e.opens_at DESC,e.id DESC LIMIT 1",(now,grade,official,official)).fetchone()
    records={r['id']:r for r in(scheduled,latest)if r is not None};ids=list(records)
    if len(ids)==1:
        member=db.execute('SELECT *FROM boss_members WHERE event_id=? AND student_id=?',(ids[0],sid)).fetchone()
        members={ids[0]:member}if member is not None else{}
    else:
        members={r['event_id']:r for r in db.execute('SELECT *FROM boss_members WHERE event_id IN(SELECT value FROM json_each(?))AND student_id=?',(api.packed(ids),sid)).fetchall()}if ids else{}
    selected=[(key,members[key]['grade']if key in members else grade)for key in ids]
    pairs=[*selected,*([(previous['id'],grade)]if previous else[])]
    boards=boss_board.read_many(db,database,pairs)
    if len(selected)==1:
        event,g=selected[0]
        deck=db.execute('SELECT event_id,grade,sha256 FROM boss_decks WHERE event_id=? AND grade=?',(event,g)).fetchone()
        decks={(event,g):deck}if deck is not None else{}
    else:
        packed=api.packed([{'event':event,'grade':g}for event,g in selected])
        decks={(r['event_id'],r['grade']):r for r in db.execute("SELECT d.event_id,d.grade,d.sha256 FROM boss_decks d WHERE(d.event_id,d.grade)IN(SELECT json_extract(value,'$.event'),json_extract(value,'$.grade')FROM json_each(?))",(packed,)).fetchall()}if selected else{}
    views={}
    def view(record):
        if record is None:return None
        rid=record['id']
        if rid not in views:
            member=members.get(rid);g=member['grade']if member else grade
            prepared={'record':record,'member':member,'claim':claim,'ranking':boards[(rid,g)],'deck':decks.get((rid,g))}
            views[rid]=events._view(db,record,sid,None,now,grade,database,cached=prepared)
        return views[rid]
    event=view(scheduled);recent=view(latest)
    ready=bool(event['deckHash'])if event and event['deckMode']else events._ready(db,grade)
    previous_board=None
    if previous:
        ranking=boards[(previous['id'],grade)]
        previous_board={'id':previous['id'],'boss':previous['boss'],'opensAt':previous['opens_at']*1000,'leaderboardGrade':grade,'previous':True,'leaderboard':[{'name':events.safe_nickname(p['full_name']),'damage':p['correct'],'seconds':p['answer_seconds'],'mine':p['student_id']==sid}for p in ranking]}
    return{'previousBoard':previous_board,'curriculumWeek':api.academic()[1],'serverTime':now*1000,'current':active,'next':next_window,'sourceReady':ready,'event':event,'recent':recent,'reason':''if ready else'Boss đang chờ nguồn câu hỏi phù hợp.','gameClaim':claims.public(handler,db,claim)},200
