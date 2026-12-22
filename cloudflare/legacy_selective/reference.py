"""Old metadata readers used only as synthetic compatibility oracles."""
import json
def old_catalogue(db):
    result = []
    for row in db.execute('SELECT * FROM school_paper_versions p WHERE revision=(SELECT max(revision) FROM school_paper_versions WHERE paper_key=p.paper_key) ORDER BY paper_key'):
        p = json.loads(row['payload_json'])
        p['paperVersionId'] = row['id']
        p['questions'] = []
        for q in db.execute('SELECT q.* FROM school_paper_items i JOIN school_question_versions q ON q.id=i.question_version_id WHERE i.paper_version_id=? ORDER BY i.position', (row['id'],)):
            prompt = json.loads(q['prompt_json'])
            value = json.loads(q['solution_json'])
            value.update(id=q['id'], revision=q['revision'], label=q['label'], prompt=prompt, problem='\n'.join((b['text'] for b in prompt)), responseMode=q['response_mode'], options=json.loads(q['options_json']), grading=json.loads(q['grading_json']), source=json.loads(q['source_json']))
            p['questions'].append(value)
        result.append(p)
    return result
def attendance_rows(db, session_id):
    return [dict(row) for row in db.execute("SELECT a.session_id,a.student_id,a.status,coalesce(c.comment,'') comment FROM class_attendance a LEFT JOIN class_session_comments c ON c.session_id=a.session_id AND c.student_id=a.student_id WHERE a.session_id=? UNION ALL SELECT c.session_id,c.student_id,NULL,c.comment FROM class_session_comments c WHERE c.session_id=? AND NOT EXISTS (SELECT 1 FROM class_attendance a WHERE a.session_id=c.session_id AND a.student_id=c.student_id)", (session_id, session_id))]

def score_rows(db, session_id):
    return [dict(row) for row in db.execute("SELECT x.assignment_id,x.student_id,x.score,coalesce(c.comment,'') comment FROM class_scores x JOIN class_assignments a ON a.id=x.assignment_id LEFT JOIN class_assignment_comments c ON c.assignment_id=x.assignment_id AND c.student_id=x.student_id WHERE a.session_id=? UNION ALL SELECT c.assignment_id,c.student_id,NULL,c.comment FROM class_assignment_comments c JOIN class_assignments a ON a.id=c.assignment_id WHERE a.session_id=? AND NOT EXISTS (SELECT 1 FROM class_scores x WHERE x.assignment_id=c.assignment_id AND x.student_id=c.student_id)", (session_id, session_id))]

def submission_metadata(row, staff=False):
    data = {key: row[key] for key in ('id', 'assignment_id', 'student_id', 'filename', 'mime_type', 'size', 'submitted_at')}
    data['url'] = f"/api/staff/submissions/{row['id']}/file" if staff else f"/api/v1/class-submissions/{row['id']}/file"
    return data

def session_submissions(db, session_id):
    return [submission_metadata(row, True) for row in db.execute('SELECT x.id,x.assignment_id,x.student_id,x.filename,x.mime_type,x.size,x.submitted_at FROM class_submissions x JOIN class_assignments a ON a.id=x.assignment_id WHERE a.session_id=? AND x.id=(SELECT max(n.id) FROM class_submissions n WHERE n.assignment_id=x.assignment_id AND n.student_id=x.student_id)', (session_id,))]

def exists(db, table):
    return bool(db.execute('SELECT 1 FROM sqlite_master WHERE name=?', (table,)).fetchone())

OLD_ALARM_SOURCE="class SchoolBackend:\n    async def schedule_trial_cleanup(self):\n        if not self.trial_alarm_scheduled and getattr(self.env, 'QA_LEGACY_CONTRACT', '0') != '1':\n            import time\n            await self.ctx.storage.setAlarm(int(time.time() * 1000) + 3600000)\n            self.trial_alarm_scheduled = True\n"
