"""Consume a native-store outbox inside the same tenant transaction as main.

The capability is explicitly provided by Cloudflare's LearningDatabase adapter.
Separate SQLite pilot stores keep their compatibility path; this module never
pretends a cross-database commit is atomic. Stable reads touch no old answers.
"""
import json
from . import platform_api as api
from .content_metadata import Batch


def synchronize(provider,db,sid):
    from .student_skill_summary import _trim
    from .learning_journey import evidence,tag
    from .learning_insights import _exam_entries
    with api.connect(provider.path,True)as native:
        mapping=native.execute('SELECT pilot_student_id FROM local_principals WHERE main_student_id=?',(sid,)).fetchone()
        saved=db.execute('SELECT mapped_student_id,invalidated FROM student_journey_external WHERE student_id=?',(sid,)).fetchone()
        if not mapping:
            if saved:
                db.execute('DELETE FROM learning_evidence WHERE student_id=? AND attempt_key LIKE \'pilot:%\'',(sid,))
                db.execute('DELETE FROM student_journey_external WHERE student_id=?',(sid,))
                db.execute("INSERT OR IGNORE INTO student_journey_dirty VALUES(?,'skill','pilot')",(sid,))
            return
        psid=mapping[0]
        pending=[dict(r)for r in native.execute('SELECT * FROM student_journey_dirty WHERE student_id=?',(psid,))]
        full=not saved or saved['mapped_student_id']!=psid or saved['invalidated']or any(r['provider']=='rebuild'for r in pending)
        if not full and not pending:return
        if saved and saved['mapped_student_id']!=psid:
            db.execute("DELETE FROM learning_evidence WHERE student_id=?AND attempt_key LIKE 'pilot:%'",(sid,))
        prior_payload=db.execute('SELECT payload_json FROM student_journey_external WHERE student_id=?',(sid,)).fetchone()[0]if saved else None
        parts={}if not saved or saved['mapped_student_id']!=psid else json.loads(prior_payload)
        if full:
            ids=[str(r[0])for r in native.execute("SELECT exam_id FROM exam_attempts WHERE student_id=?AND status='submitted' ORDER BY id DESC LIMIT 300",(psid,))]
        else:ids=[]
        ids=list(dict.fromkeys(ids+[r['attempt_id']for r in pending if r['provider']=='main']))
        if ids:
            packed=api.packed(ids)
            rows=native.execute("SELECT a.*,e.title FROM exam_attempts a JOIN exams e ON e.id=a.exam_id JOIN json_each(?) k ON CAST(a.exam_id AS TEXT)=k.value WHERE a.student_id=?AND a.status='submitted'",(packed,psid)).fetchall()
            answers={}
            for r in native.execute('SELECT a.exam_id,q.awarded_points,i.max_points,i.question_version_id FROM exam_attempts a JOIN exam_answers q ON q.attempt_id=a.id JOIN exam_items i ON i.exam_id=q.exam_id AND i.position=q.position JOIN json_each(?) k ON CAST(a.exam_id AS TEXT)=k.value WHERE a.student_id=?',(packed,psid)):answers.setdefault(str(r['exam_id']),[]).append(r)
            sources=['pilot-version:'+str(r[0])for r in native.execute('SELECT i.question_version_id FROM exam_items i JOIN exam_attempts a ON a.exam_id=i.exam_id JOIN json_each(?) k ON CAST(i.exam_id AS TEXT)=k.value WHERE a.student_id=?',(packed,psid))]
            lookup=Batch(db,sources)
            retakes={str(r[0])for r in native.execute('SELECT exam_id FROM study_retakes WHERE student_id=?',(psid,))}
            assisted={(r[0],r[1])for r in db.execute("SELECT attempt_key,source_key FROM learning_assistance WHERE student_id=?AND attempt_key LIKE 'pilot:%'",(sid,))}
            present=set()
            for row in rows:
                identity=str(row['exam_id']);present.add(identity);key='pilot:'+identity;expected=[]
                for q in answers.get(identity,[]):
                    source='pilot-version:'+str(q['question_version_id']);t=tag(lookup,source);skills=json.loads(t['skills_json'])
                    evidence(lookup,sid,source,key,q['awarded_points'],q['max_points'],identity not in retakes,'visual'if(key,source)in assisted else'unknown',t['equivalence_key'],row['submitted_at'],'/thi-thu/',skills)
                    expected.extend((source,s)for s in skills)
                _trim(db,sid,key,expected)
                history={'id':key,'title':row['title'],'finishedAt':row['submitted_at'],'first':identity not in retakes,'assistance':'unknown','score':round(row['earned_points']/row['total_points']*10,2),'equivalenceKey':'','href':'/thi-thu/','status':'Kết quả đã lưu'}
                progress=_exam_entries(native,psid,'pilot',lookup,exam_id=row['exam_id'])
                parts[identity]={'sequence':row['id'],'history':history,'progress':progress[0]if progress else None}
            for identity in set(ids)-present:
                parts.pop(identity,None);_trim(db,sid,'pilot:'+identity,[])
        if full:parts={k:v for k,v in parts.items()if k in ids}
        # The legacy window is 300 evidence attempts, 100 history, 200 comparisons.
        keep=sorted(parts,key=lambda k:parts[k]['sequence'],reverse=True)[:300];parts={k:parts[k]for k in keep}
        payload=api.packed(parts)
        if not saved or saved['mapped_student_id']!=psid or prior_payload!=payload or saved['invalidated']:
            db.execute('INSERT INTO student_journey_external VALUES(?,?,0,?) ON CONFLICT(student_id)DO UPDATE SET mapped_student_id=excluded.mapped_student_id,invalidated=0,payload_json=excluded.payload_json',(sid,psid,payload))
            db.execute("INSERT OR IGNORE INTO student_journey_dirty VALUES(?,'skill','pilot')",(sid,))
        native.execute('DELETE FROM student_journey_dirty WHERE student_id=?',(psid,))
