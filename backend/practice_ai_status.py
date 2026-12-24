"""Bounded job metadata only; never reads snapshots, answers or provider payloads."""
import hashlib,json

FIELDS=('id','position','state','generation','updated_at')

def version(rows):
    values=[[row[key]for key in FIELDS]for row in rows]
    return hashlib.sha256(json.dumps(values,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()

def fields(rows):
    return {'statusPath':'practice-ai/jobs/'+rows[0]['id']+'/status','statusVersion':version(rows)}

def read(db,provider,attempt,student):
    rows=db.execute('SELECT j.id,j.position,j.state,j.generation,j.updated_at FROM practice_ai_jobs j WHERE j.student_id=? AND j.provider=? AND j.attempt_id=? AND j.generation=(SELECT max(x.generation) FROM practice_ai_jobs x WHERE x.provider=j.provider AND x.attempt_id=j.attempt_id AND x.position=j.position) ORDER BY j.position',(student,provider,str(attempt))).fetchall()
    return {'version':version(rows),'pending':any(row['state']in('queued','running')for row in rows),'queuedJobId':next((row['id']for row in rows if row['state']=='queued'),None)}
