"""Presence is bookkeeping, never an authorization decision."""
from datetime import timedelta
from . import platform_api as api
def touch(db,session):
    latest=db.execute('SELECT * FROM online_intervals WHERE student_id=? ORDER BY id DESC LIMIT 1',(session['student_id'],)).fetchone()
    current=api.stamp()
    if latest and latest['ended_at'] is None and latest['last_seen_at']>=api.stamp(api.now()-timedelta(seconds=75)):
        db.execute('UPDATE online_intervals SET last_seen_at=? WHERE id=?',(current,latest['id']))
    else:
        if latest and latest['ended_at'] is None:db.execute('UPDATE online_intervals SET ended_at=last_seen_at WHERE id=?',(latest['id'],))
        db.execute('INSERT INTO online_intervals(student_id,started_at,last_seen_at) VALUES (?,?,?)',(session['student_id'],current,current))
