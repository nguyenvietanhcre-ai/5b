"""Account-owned read marks for the two public articles, without reviving a bank."""
import json,sqlite3
from . import platform_api as api

KEYS=frozenset(('public-decimal','public-percent'))

def merge(completed,preferences):
    if preferences is None or 'public_articles_json'not in preferences.keys():return completed
    for key,date in json.loads(preferences['public_articles_json']).items():
        if key in KEYS and isinstance(date,str)and(key not in completed or date<completed[key]['date']):completed[key]={'date':date,'grade':5}
    return completed

def mark(db,sid,key):
    if key not in KEYS:raise api.APIError('Không tìm thấy bài đọc.',404)
    old=db.execute('SELECT p.first_completed_at FROM lesson_progress p JOIN lessons l ON l.id=p.lesson_id WHERE p.student_id=?AND l.client_key=?',(sid,key)).fetchone()
    date=old[0]if old else api.stamp();path='$.'+key
    db.execute("INSERT INTO learning_preferences(student_id,theme,public_articles_json)VALUES(?,?,json_object(?,?)) ON CONFLICT(student_id)DO UPDATE SET public_articles_json=json_set(learning_preferences.public_articles_json,?,?) WHERE json_extract(learning_preferences.public_articles_json,?)IS NULL",(sid,api.DEFAULT_THEME,key,date,path,date,path))
    value=db.execute('SELECT public_articles_json FROM learning_preferences WHERE student_id=?',(sid,)).fetchone()[0]
    first=json.loads(value)[key]
    return {'date':min(first,old[0])if old else first,'grade':5}

def study_counts(db,sid):
    # Scalar aggregates share one owned read without loading answer/history rows.
    completed="""(SELECT count(*)FROM lesson_progress WHERE student_id=?) + coalesce((SELECT count(*)FROM learning_preferences p,json_each(p.public_articles_json)j WHERE p.student_id=?AND j.key IN('public-decimal','public-percent')AND j.type='text'AND NOT EXISTS(SELECT 1 FROM lesson_progress lp JOIN lessons l ON l.id=lp.lesson_id WHERE lp.student_id=p.student_id AND l.client_key=j.key)),0)"""
    totals=""",(SELECT count(*)FROM exam_attempts WHERE student_id=?AND status='submitted'),(SELECT count(*)FROM exam_answers a JOIN exam_attempts e ON e.id=a.attempt_id WHERE e.student_id=?AND e.status='submitted'AND trim(COALESCE(json_extract(a.response_json,'$.answer'),''))<>'')"""
    try:row=db.execute('SELECT '+completed+totals,(sid,sid,sid,sid)).fetchone()
    except sqlite3.OperationalError as error:
        if 'no such column'not in str(error)or'public_articles_json'not in str(error):raise
        row=db.execute('SELECT (SELECT count(*)FROM lesson_progress WHERE student_id=?)'+totals,(sid,sid,sid)).fetchone()
    return dict(zip(('completedLessons','submittedExams','answeredQuestions'),row))

def completed_count(db,sid):
    sql="""SELECT (SELECT count(*)FROM lesson_progress WHERE student_id=?) + coalesce((SELECT count(*)FROM learning_preferences p,json_each(p.public_articles_json)j WHERE p.student_id=?AND j.key IN('public-decimal','public-percent')AND j.type='text'AND NOT EXISTS(SELECT 1 FROM lesson_progress lp JOIN lessons l ON l.id=lp.lesson_id WHERE lp.student_id=p.student_id AND l.client_key=j.key)),0)"""
    try:return db.execute(sql,(sid,sid)).fetchone()[0]
    except sqlite3.OperationalError as error:
        # The historical separate pilot DB uses selected migrations only.
        if 'no such column'not in str(error)or'public_articles_json'not in str(error):raise
        return db.execute('SELECT count(*)FROM lesson_progress WHERE student_id=?',(sid,)).fetchone()[0]
