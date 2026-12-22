"""Page-local metadata for the existing legacy admin profile reader."""
from .platform_api import academic,packed,stamp,mascot_code
from .nickname_policy import safe_nickname

def grades_for_students(db,students):
    """Same declared-grade policy for an already selected set of learners."""
    students=dict(students);year=academic()[0]
    result={sid:max(1,min(5,year-birth-5))for sid,birth in students.items()}
    selected=packed(list(students));found=set()
    if students and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='family_children'").fetchone():
        for sid,grade,anchor in db.execute('SELECT student_id,declared_grade,grade_academic_year FROM family_children WHERE student_id IN(SELECT value FROM json_each(?))',(selected,)):
            result[sid]=max(1,min(5,grade+max(0,year-anchor)));found.add(sid)
    remaining=[sid for sid in students if sid not in found]
    if remaining and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='local_pilot_family_grades'").fetchone():
        for sid,grade,anchor in db.execute('SELECT pilot_student_id,declared_grade,grade_academic_year FROM local_pilot_family_grades WHERE pilot_student_id IN(SELECT value FROM json_each(?))',(packed(remaining),)):
            result[sid]=max(1,min(5,grade+max(0,year-anchor)))
    return result


def account_profiles(db,rows):
    rows=list(rows)
    if not rows:return[]
    current=stamp();ids=packed([r['id']for r in rows]);grants={}
    for aid,end in db.execute('SELECT account_id,ends_at FROM access_entitlements WHERE account_id IN(SELECT value FROM json_each(?))AND starts_at<=?AND(ends_at IS NULL OR ends_at>?)',(ids,current,current)):
        grants.setdefault(aid,[]).append(end)
    plus=dict(db.execute('SELECT id,vip_plus_expires_at FROM accounts WHERE id IN(SELECT value FROM json_each(?))',(ids,)))
    companions={r['student_id']:r for r in db.execute('SELECT c.student_id,m.name,c.xp FROM student_companions c JOIN mascots m ON m.id=c.mascot_id WHERE c.student_id IN(SELECT value FROM json_each(?))',(packed([r['student_id']for r in rows]),))}
    grades=grades_for_students(db,((r['student_id'],r['birth_year'])for r in rows));result=[]
    for row in rows:
        active=grants.get(row['id'],[]);until=plus.get(row['id'])
        if active:tier,expiry='SVip',None if None in active else max(active)
        elif(until or'')>current:tier,expiry='VIP+',until
        elif row['vip_expires_at']and row['vip_expires_at']>current:tier,expiry='VIP',row['vip_expires_at']
        else:tier,expiry='Free',None
        companion=companions.get(row['student_id'])
        result.append({**dict(row),'full_name':safe_nickname(row['full_name']),'grade_level':grades[row['student_id']],'membership':tier,'membership_expires_at':expiry,'mascot':mascot_code(companion['name']if companion else None),'points':companion['xp']if companion else 0})
    return result

