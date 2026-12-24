"""Private child evidence, parent plans and scheduled assessments.

No synthetic lessons/events are installed. Staff explicitly review each source,
skill mapping and rubric before publishing a real assessment.
"""
import base64
import hashlib
import json
import math
import re
import secrets
import sqlite3
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from . import platform_api as api
from .learning_identity import digest, exists

BASE = '/api/v1/learning-journey'
STAFF = '/api/staff/learning-journey'


def text(value, maximum=300, empty=False):
    if not isinstance(value, str) or len(value) > maximum or (not empty and not value.strip()):
        raise api.APIError('Nội dung chưa hợp lệ hoặc quá dài.')
    return value.strip()


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise api.APIError('Giá trị số không hợp lệ.')
    return value


def points(value, zero=False):
    if type(value) not in (int, float) or not math.isfinite(value) or value < (0 if zero else .01) or value > 1000:
        raise api.APIError('Điểm cần là số hữu hạn trong phạm vi cho phép.')
    return round(value, 4)


def timestamp(value):
    try:
        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if date.tzinfo is None:
            raise ValueError()
        return api.stamp(date)
    except (TypeError, ValueError, AttributeError, OverflowError):
        raise api.APIError('Ngày giờ phải có múi giờ rõ ràng.')


def safe_href(value):
    value = text(value, 500, True)
    if value and (not value.startswith('/') or value.startswith('//') or re.search(r'[\\\s<>"\x00-\x1f]', value)):
        raise api.APIError('Chọn liên kết bài học trong website.')
    return value


def skill_ids(db, value, grade=None):
    if not isinstance(value, list) or len(value) > 12 or any(not isinstance(v, str) for v in value) or len(set(value)) != len(value):
        raise api.APIError('Danh sách kỹ năng không hợp lệ.')
    for identity in value:
        row = db.execute('SELECT grade FROM learning_skills WHERE id=?', (identity,)).fetchone()
        if not row or grade is not None and row[0] != grade:
            raise api.APIError('Kỹ năng cần tồn tại và thuộc đúng khối.')
    return value


def tag(db, source):
    cached=getattr(db,'journey_tags',None)
    if cached is not None and source in cached:return cached[source]
    row = db.execute('SELECT * FROM learning_question_tags WHERE source_key=?', (source,)).fetchone()
    if row:return dict(row)
    from .cdnc_semantics import version_tag
    return version_tag(db,source)or {'skills_json': '[]', 'equivalence_key': '', 'difficulty': '', 'visual_json': None}


def visual_spec(value):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {'type','a','b','operation','shape','count','unit'}:
        raise api.APIError('Cấu hình đồ dùng chưa hợp lệ.')
    kind = value.get('type')
    if kind not in ('sticks','objects','numberline','geometry'):
        raise api.APIError('Chọn que tính, nhóm vật, trục số hoặc hình học.')
    result = {'type': kind, 'unit': text(value.get('unit', ''), 40, True)}
    if kind == 'geometry':
        if value.get('shape') not in ('circle','square','triangle','rectangle'):
            raise api.APIError('Hình học không hợp lệ.')
        result.update(shape=value['shape'], count=integer(value.get('count'), 1, 20))
    else:
        a = integer(value.get('a'), 0, 100); b = integer(value.get('b'), 0, 100)
        op = value.get('operation')
        if op not in ('+','-') or op == '-' and b > a or op == '+' and a + b > 100:
            raise api.APIError('Đồ dùng chỉ hỗ trợ cộng/trừ không âm trong 100.')
        result.update(a=a, b=b, operation=op)
    return result


def public_skill(row):
    return {'id': row['id'], 'title': row['title'], 'grade': row['grade'],
            'prerequisites': json.loads(row['prerequisites_json']), 'lessonHref': row['lesson_href'],
            'minEvidence': row['min_evidence'], 'threshold': row['threshold'], 'revision': row['revision']}


def save_skill(db, body):
    identity = text(body.get('id'), 80)
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{1,79}', identity):
        raise api.APIError('Mã kỹ năng gồm chữ thường, số và dấu gạch ngang.')
    grade = integer(body.get('grade'), 1, 5)
    prior = db.execute('SELECT * FROM learning_skills WHERE id=?', (identity,)).fetchone()
    if prior and prior['grade'] != grade:
        raise api.APIError('Không đổi khối của kỹ năng đã lưu; tạo mã mới.', 409)
    prerequisites = skill_ids(db, body.get('prerequisites', []), grade)
    def walk(item, seen):
        if item == identity:
            raise api.APIError('Kỹ năng tiên quyết tạo vòng lặp.')
        if item in seen:
            return
        seen.add(item)
        r = db.execute('SELECT prerequisites_json FROM learning_skills WHERE id=?', (item,)).fetchone()
        for parent in json.loads(r[0]): walk(parent, seen)
    for parent in prerequisites: walk(parent, set())
    db.execute('INSERT INTO learning_skills VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,prerequisites_json=excluded.prerequisites_json,lesson_href=excluded.lesson_href,min_evidence=excluded.min_evidence,threshold=excluded.threshold,revision=learning_skills.revision+1,updated_at=excluded.updated_at',
               (identity, text(body.get('title'), 160), grade, api.packed(prerequisites), safe_href(body.get('lessonHref', '')),
                integer(body.get('minEvidence', 3), 2, 30), integer(body.get('threshold', 80), 1, 100), 1, api.stamp()))
    return {'ok': True}


def save_tag(db, body):
    source = text(body.get('sourceKey'), 200)
    if not re.fullmatch(r'((?:pilot-)?version:[1-9][0-9]*|school:[a-zA-Z0-9._:-]+|context:[a-zA-Z0-9._:-]+)', source):
        raise api.APIError('Mã nguồn cần bắt đầu bằng version:, school: hoặc context:.')
    visual = visual_spec(body.get('visual'))
    ids = skill_ids(db, body.get('skills', []))
    grades = {r[0] for i in ids for r in db.execute('SELECT grade FROM learning_skills WHERE id=?', (i,))}
    if len(grades) > 1 or visual is not None and grades and not grades <= {1,2}:
        raise api.APIError('Kỹ năng cần cùng khối; đồ dùng trực quan dành cho lớp 1–2.')
    if source.startswith('version:'):
        q=db.execute('SELECT q.grade_id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE v.id=?',(int(source.split(':')[1]),)).fetchone()
        if not q:raise api.APIError('Không tìm thấy câu hỏi đã lưu.',404)
        if grades and grades!={q[0]}:raise api.APIError('Kỹ năng khác khối câu hỏi.')
        if visual and q[0] not in (1,2):raise api.APIError('Đồ dùng này dành cho câu lớp 1–2.')
    if visual and body.get('visualReviewed') is not True:
        raise api.APIError('Xác nhận đã đối chiếu đồ dùng với dữ kiện/phép tính trước khi lưu.')
    db.execute('INSERT INTO learning_question_tags VALUES(?,?,?,?,?,?,?) ON CONFLICT(source_key) DO UPDATE SET canonical_key=excluded.canonical_key,skills_json=excluded.skills_json,equivalence_key=excluded.equivalence_key,difficulty=excluded.difficulty,visual_json=excluded.visual_json,updated_at=excluded.updated_at',
               (source, text(body.get('canonicalKey', source), 200), api.packed(ids), text(body.get('equivalenceKey', ''), 100, True),
                text(body.get('difficulty', ''), 60, True), api.packed(visual) if visual else None, api.stamp()))
    return {'ok': True}


def evidence(db, sid, source, attempt, earned, maximum, first, assistance, equivalence, finished, href, skills=None):
    for identity in (json.loads(tag(db, source)['skills_json']) if skills is None else skills):
        known=getattr(db,'journey_skill_titles',None)
        if identity in known if known is not None else db.execute('SELECT 1 FROM learning_skills WHERE id=?', (identity,)).fetchone():
            db.execute('INSERT INTO learning_evidence VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(student_id,attempt_key,source_key,skill_id) DO UPDATE SET earned=excluded.earned,maximum=excluded.maximum,first_attempt=excluded.first_attempt,assistance=excluded.assistance WHERE learning_evidence.earned IS NOT excluded.earned OR learning_evidence.maximum IS NOT excluded.maximum OR learning_evidence.first_attempt IS NOT excluded.first_attempt OR learning_evidence.assistance IS NOT excluded.assistance',
                       (sid, source, attempt, identity, earned, maximum, int(first), assistance, equivalence, finished, href))


def collect_legacy(db, sid, target=None, target_sid=None, provider='main'):
    """Idempotent projection; retain independent retakes and unknown old assistance."""
    target = target if target is not None else db; target_sid = sid if target_sid is None else target_sid
    rows = db.execute('SELECT a.*,e.title FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.student_id=? AND a.status=\'submitted\' ORDER BY a.id DESC LIMIT 300', (sid,)).fetchall()
    for row in rows:
        retry = exists(db, 'study_retakes') and db.execute('SELECT 1 FROM study_retakes WHERE exam_id=?', (row['exam_id'],)).fetchone()
        for q in db.execute('SELECT a.position,a.awarded_points,i.max_points,i.question_version_id FROM exam_answers a JOIN exam_items i ON i.exam_id=a.exam_id AND i.position=a.position WHERE a.attempt_id=?', (row['id'],)):
            source = ('pilot-version:' if provider == 'pilot' else 'version:') + str(q['question_version_id'])
            t = tag(target, source); attempt = provider + ':' + str(row['exam_id'])
            assisted=target.execute('SELECT 1 FROM learning_assistance WHERE student_id=? AND attempt_key=? AND source_key=?',(target_sid,attempt,source)).fetchone()
            evidence(target, target_sid, source, attempt, q['awarded_points'], q['max_points'], not retry, 'visual' if assisted else 'unknown',
                     t['equivalence_key'], row['submitted_at'], '/ket-qua-thi/?id=' + str(row['exam_id']) if provider == 'main' else '/thi-thu/', None)


def legacy_history(db,sid,provider='main'):
    result=[]
    for row in db.execute('SELECT a.*,e.title FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.student_id=? AND a.status=\'submitted\' ORDER BY a.id DESC LIMIT 100',(sid,)):
        retry=exists(db,'study_retakes') and bool(db.execute('SELECT 1 FROM study_retakes WHERE exam_id=?',(row['exam_id'],)).fetchone())
        result.append({'id':provider+':'+str(row['exam_id']),'title':row['title'],'finishedAt':row['submitted_at'],'first':not retry,
                       'assistance':'unknown','score':round(row['earned_points']/row['total_points']*10,2),'equivalenceKey':'',
                       'href':'/ket-qua-thi/?id='+str(row['exam_id']) if provider=='main' else '/thi-thu/','status':'Kết quả đã lưu'})
    return result


def parent_proof(handler,db,sid,key,resource=None):
    """Read-only proof without impersonating the child or rotating family scope."""
    provider,sep,identity=key.partition(':')
    if not sep:raise api.APIError('Mã bài làm không hợp lệ.')
    if provider=='event':
        a=owned(db,sid,identity)
        if not a['submitted_at'] or not a['published_at'] or a['published_at']>api.stamp():raise api.APIError('Bài chưa đến thời điểm công bố.',403)
        if resource:
            kind,_,item=resource.partition(':')
            if kind not in ('files','pages'):raise api.APIError('Tệp không hợp lệ.')
            return attempt_resource(db,a,kind,item)
        view=attempt_view(db,a);rows=[]
        for i,q in enumerate(view['questions']):
            rows.append({'label':q['label'],'prompt':q['prompt'],'answer':view['answers'].get(str(i),''),'expected':q.get('answer'),
                         'solution':q.get('solution',[]),'mark':view['marks'][i], 'files':q['files']})
        return {'title':view['title'],'questions':rows,'pages':view['pages']}
    if provider in ('main','pilot'):
        if not identity.isdigit():raise api.APIError('Mã bài không hợp lệ.')
        if resource:raise api.APIError('Không tìm thấy tệp.',404)
        def exam(source,owner):
            a=api.owned_attempt(source,{'student_id':owner},int(identity))
            if a['status']!='submitted':raise api.APIError('Bài chưa nộp.',403)
            view=api.exam_view(source,a)
            return {'title':view['title'],'questions':[{'label':'Câu '+str(i+1),'prompt':q.get('prompt',[{'text':q.get('text','')}]),
                    'answer':view['answers'].get(q['id'],''),'expected':q.get('answer'),'solution':q.get('solution',[]),'correct':q.get('correct'),'files':[]} for i,q in enumerate(view['questions'])],'pages':0}
        if provider=='main':return exam(db,sid)
        native=getattr(handler.server,'local_pilot',None)
        if not native:raise api.APIError('Kho lưu bài này chưa sẵn sàng.',503)
        with api.connect(native.path) as source:
            mapping=source.execute('SELECT pilot_student_id FROM local_principals WHERE main_student_id=?',(sid,)).fetchone()
            if not mapping:raise api.APIError('Không tìm thấy bài của con.',404)
            return exam(source,mapping[0])
    if provider=='school':
        from .school_exams import owned as own,visible,pinned_file
        a=own(db,sid,identity)
        if not a['submitted_at']:raise api.APIError('Bài chưa nộp.',403)
        view=visible(a,db);saved=json.loads(a['snapshot'])
        if resource:
            kind,_,item=resource.partition(':')
            if kind=='files':
                from .school_essay_uploads import file
                return file(db,a,item)
            if kind=='pages' and item.isdigit() and int(item)<len(saved.get('pages',[])):
                return {'_binary':pinned_file(saved,saved['pages'][int(item)]),'contentType':'image/png','disposition':'inline'}
            raise api.APIError('Không tìm thấy tệp.',404)
        answers=json.loads(a['answers'])
        return {'title':view['title'],'questions':[{'label':q['label'],'prompt':q['prompt'],'answer':answers[i], 'expected':q.get('answer'),
                'correct':q.get('correct'),'solution':q.get('steps',[]),'files':q['attachments']} for i,q in enumerate(view['questions'])],'pages':len(saved.get('pages',[]))}
    if provider=='context':
        from .context_skinning import owned as own,view
        a=own(db,sid,identity)
        if not a['submitted_at']:raise api.APIError('Bài chưa nộp.',403)
        q=view(db,a)
        return {'title':q['title'],'questions':[{'label':'Câu đã làm','prompt':[{'text':q['prompt']}],'answer':q['answer'],
                'expected':q['correctAnswer'],'correct':q['correct'],'solution':[{'text':s.get('text','')} for s in q['sections']],'files':[]}],'pages':0}
    raise api.APIError('Không tìm thấy bài làm.',404)


def parent_summary(handler, db, sid, grade):
    from .student_skill_summary import read
    try:return read(handler,db,sid,grade)
    except sqlite3.OperationalError as error:
        if 'no such table'not in str(error) or 'student_journey'not in str(error):raise
        return legacy_parent_summary(handler,db,sid,grade)


def legacy_parent_summary(handler, db, sid, grade):
    collect_legacy(db, sid)
    pilot_history=[]
    provider = getattr(handler.server, 'local_pilot', None)
    if provider:
        with api.connect(provider.path) as pilot:
            mapping = pilot.execute('SELECT pilot_student_id FROM local_principals WHERE main_student_id=?', (sid,)).fetchone()
            if mapping:
                collect_legacy(pilot, mapping[0], db, sid, 'pilot')
                pilot_history=legacy_history(pilot,mapping[0],'pilot')
    other_history=[]
    if exists(db,'context_questions'):
        for row in db.execute('SELECT * FROM context_questions WHERE student_id=? AND submitted_at IS NOT NULL ORDER BY submitted_at DESC LIMIT 200',(sid,)):
            source='context:'+row['core_id'];attempt='context:'+row['id'];t=tag(db,source)
            used=db.execute('SELECT 1 FROM learning_assistance WHERE student_id=? AND attempt_key=?',(sid,attempt)).fetchone()
            assist='visual' if used else 'unknown';href='/luyen-tru-co-nho/?id='+row['id']
            evidence(db,sid,source+':'+str(row['a'])+':'+str(row['b']),attempt,row['correct'],1,True,assist,t['equivalence_key'],row['submitted_at'],href,json.loads(t['skills_json']))
            other_history.append({'id':attempt,'title':'Luyện trừ có nhớ','finishedAt':row['submitted_at'],'first':True,'assistance':assist,
                                  'score':10 if row['correct'] else 0,'equivalenceKey':'','href':href,'status':'Một câu đã nộp'})
    if exists(db,'school_exam_attempts'):
        from .school_exams import visible
        for row in db.execute('SELECT * FROM school_exam_attempts WHERE student_id=? AND submitted_at IS NOT NULL ORDER BY submitted_at DESC LIMIT 100',(sid,)):
            view=visible(row,db);snapshot=json.loads(row['snapshot']);previous=db.execute('SELECT 1 FROM school_exam_attempts WHERE student_id=? AND paper_id=? AND created_at<? LIMIT 1',(sid,row['paper_id'],row['created_at'])).fetchone()
            attempt='school:'+row['id'];href='/de-theo-truong/#'+row['id']
            for q in view['questions']:
                if type(q.get('correct'))is bool:
                    t=tag(db,'school:'+q['id']);evidence(db,sid,'school:'+q['id'],attempt,int(q['correct']),1,not previous,'unknown',t['equivalence_key'],row['submitted_at'],href)
            other_history.append({'id':attempt,'title':snapshot['title'],'finishedAt':row['submitted_at'],'first':not bool(previous),'assistance':'unknown',
                                  'score':round(view['correct']/view['graded']*10,2) if view['graded']==len(view['questions']) and view['graded'] else None,
                                  'equivalenceKey':'','href':href,'status':'Đã chấm đáp số '+str(view['graded'])+'/'+str(len(view['questions']))+' câu; tự luận chờ giáo viên' if view['ungraded'] else 'Đã chấm đáp số'})
    # Expired event drafts are finalized at their actual deadline before reporting.
    for a in db.execute('SELECT * FROM learning_event_attempts WHERE student_id=? AND submitted_at IS NULL AND due_at<=?', (sid,api.stamp())).fetchall():
        finalize(db, a, timed_out=True)
    for a in db.execute('SELECT * FROM learning_event_attempts WHERE student_id=? AND earned IS NOT NULL AND published_at<=?',(sid,api.stamp())).fetchall():
        project_event(db,a)
    rows = db.execute('SELECT * FROM learning_evidence WHERE student_id=? ORDER BY finished_at DESC LIMIT 1500', (sid,)).fetchall()
    skills = []; tasks = []; state = {r['task_key']:r['state'] for r in db.execute('SELECT * FROM learning_task_states WHERE student_id=?', (sid,))}
    for row in db.execute('SELECT * FROM learning_skills WHERE grade=? ORDER BY title', (grade,)):
        item = public_skill(row); proof = [r for r in rows if r['skill_id'] == row['id']]
        independent = [r for r in proof if r['first_attempt'] and r['assistance'] == 'none']
        distinct = []; seen = set()
        for p in reversed(independent):
            # A repeated original item is one piece of evidence, not fresh mastery.
            canonical = tag(db, p['source_key']).get('canonical_key', p['source_key'])
            if canonical not in seen: distinct.append(p); seen.add(canonical)
        distinct.sort(key=lambda p:p['finished_at'],reverse=True)
        recent = distinct[:max(5,row['min_evidence'])]
        score = round(100 * sum(p['earned'] for p in recent) / sum(p['maximum'] for p in recent), 1) if recent else None
        enough = len(recent) >= row['min_evidence']
        item.update(status='Đã vững' if enough and score >= row['threshold'] else 'Cần ôn' if enough else 'Chưa đủ dữ liệu',
                    score=score, independentCount=len(distinct), evidence=[{k:p[k] for k in ('source_key','attempt_key','earned','maximum','first_attempt','assistance','finished_at','href')} for p in proof[:30]])
        skills.append(item)
        wrong = [p for p in proof if p['earned'] < p['maximum']]
        if wrong:
            latest = wrong[0]; token = row['id'] + ':' + digest([latest['attempt_key'],latest['source_key']])[:12]
            for step,label,href in [('learn','Ôn bài nền',row['lesson_href']),('practice','Xem và chữa bài đã sai',latest['href']),('check','Kiểm lại bằng câu mới tương đương','/thi-thu/')]:
                key=token+':'+step
                followup=None
                if step=='check'and latest['attempt_key'].startswith('school:')and latest['source_key'].startswith('school:'):
                    paper=db.execute('SELECT snapshot FROM school_exam_attempts WHERE id=?AND student_id=?',(latest['attempt_key'][7:],sid)).fetchone()
                    if paper:
                        position=next((i+1 for i,q in enumerate(json.loads(paper[0])['questions'])if q['id']==latest['source_key'][7:]),None)
                        if position:followup={'provider':'school','attemptId':latest['attempt_key'][7:],'position':position}
                tasks.append({'id':key,'skillId':row['id'],'attemptKey':latest['attempt_key'],'title':label+' · '+row['title'], 'followupReference':followup,'reason':'Con còn mất điểm ở kỹ năng này trong bài đã nộp ngày '+datetime.fromisoformat(latest['finished_at'].replace('Z','+00:00')).astimezone(api.VN).strftime('%d/%m/%Y')+'.',
                              'href':href,'state':state.get(key,'todo'),'needsContent':step=='learn' and not href})
    history = pilot_history+other_history
    for a in db.execute('SELECT a.*,e.title,e.snapshot_json FROM learning_event_attempts a JOIN learning_events e ON e.id=a.event_id WHERE a.student_id=? AND a.submitted_at IS NOT NULL ORDER BY a.started_at DESC LIMIT 100', (sid,)):
        visible = a['published_at'] and a['published_at'] <= api.stamp()
        history.append({'id':'event:'+a['id'],'title':a['title'],'finishedAt':a['submitted_at'],'first':bool(a['first_attempt']),
                        'assistance':'visual' if a['assistance'] else 'none','score':round(a['earned']/a['maximum']*10,2) if visible and a['earned'] is not None else None,
                        'equivalenceKey':json.loads(a['snapshot_json']).get('equivalenceKey',''),'href':'/kiem-tra-ca-nhan/#attempt='+a['id'], 'status':'Đã công bố' if visible else 'Chờ chấm/công bố'})
    for row in db.execute('SELECT a.*,e.title FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.student_id=? AND a.status=\'submitted\' ORDER BY a.id DESC LIMIT 100', (sid,)):
        retry = exists(db,'study_retakes') and bool(db.execute('SELECT 1 FROM study_retakes WHERE exam_id=?',(row['exam_id'],)).fetchone())
        tags=[tag(db,'version:'+str(v[0]))['equivalence_key'] for v in db.execute('SELECT question_version_id FROM exam_items WHERE exam_id=? ORDER BY position',(row['exam_id'],))]
        history.append({'id':'main:'+str(row['exam_id']),'title':row['title'],'finishedAt':row['submitted_at'],'first':not retry,'assistance':'unknown',
                        'score':round(row['earned_points']/row['total_points']*10,2),'equivalenceKey':digest(tags) if tags and all(tags) else '',
                        'href':'/ket-qua-thi/?id='+str(row['exam_id']),'status':'Kết quả đã lưu'})
    history.sort(key=lambda p:p['finishedAt'],reverse=True)
    for h in history:
        h['comparison']='Chưa đủ cơ sở so sánh'
        prior=next((p for p in history if p['finishedAt']<h['finishedAt'] and p['equivalenceKey'] and p['equivalenceKey']==h['equivalenceKey'] and p['assistance']==h['assistance']!='unknown' and p['first']==h['first'] and p['score'] is not None and h['score'] is not None),None)
        if prior:h['comparison']='Cùng ma trận và mức hỗ trợ';h['delta']=round(h['score']-prior['score'],2)
    from .learning_insights import skill_chart,focused_plan,progress_entries,compare_progress
    insights={'skillChart':skill_chart(skills),'focusedPlan':focused_plan(skills,tasks),
              'progressGroups':compare_progress(progress_entries(handler,db,sid))}
    return {**insights,'skills':skills,'tasks':tasks,'history':history[:100], 'notice':'Chỉ kết luận khi có đủ bài làm độc lập. Bài cũ chưa ghi mức trợ giúp được đánh dấu chưa rõ. Các nhóm CLC từ kho đề hiện có là phân loại biên tập, chờ giáo viên thẩm định.', 'grade':grade}


def source_questions(db, source, grade):
    if not isinstance(source,dict):raise api.APIError('Chọn nguồn câu hỏi đã lưu.')
    result=[];origin={}
    if source.get('type')=='school':
        if grade!=5:raise api.APIError('Nguồn CLC theo trường dành cho khối 5.')
        from .school_catalogue import load,source_completeness
        p=next((p for p in load(db) if p['paperVersionId']==source.get('id')),None)
        if not p or not source_completeness(p)['completeSource']:raise api.APIError('Chọn bản đề có đầy đủ nguồn.',409)
        origin={k:p.get(k) for k in ('title','source','review','paperVersionId','pages','fileHashes')}
        for q in p['questions']:
            result.append({'sourceKey':'school:'+q['id'],'label':q['label'],'prompt':q['prompt'],'mode':'essay',
                           'options':[],'grading':q['grading'],'answer':q.get('answer'), 'solution':q.get('steps',[]), 'source':q.get('source',{})})
    elif source.get('type')=='versions':
        ids=source.get('ids')
        if not isinstance(ids,list) or not 1<=len(ids)<=50 or any(type(i)is not int or i<1 for i in ids) or len(set(ids))!=len(ids):raise api.APIError('Chọn từ 1 đến 50 phiên bản câu hỏi khác nhau.')
        selected=api.packed(ids)
        versions={r['id']:r for r in db.execute("SELECT v.id,v.grading_rule_json,v.options_json,v.prompt_json,v.solution_steps_json,q.grade_id,q.question_code FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE v.id IN(SELECT value FROM json_each(?))AND v.status='published'",(selected,))}
        assets={r[0]for r in db.execute('SELECT DISTINCT question_version_id FROM question_assets WHERE question_version_id IN(SELECT value FROM json_each(?))',(selected,))}
        for n,identity in enumerate(ids,1):
            q=versions.get(identity)
            if not q or q['grade_id']!=grade:raise api.APIError('Câu hỏi phải được phát hành và thuộc đúng khối.')
            if identity in assets:
                raise api.APIError('Câu có tài sản đính kèm cần nhập qua đề theo trường hoặc chuẩn bị nguồn hình được bảo vệ trước.',409)
            rule=json.loads(q['grading_rule_json']);options=json.loads(q['options_json'])
            result.append({'sourceKey':'version:'+str(identity),'label':'Câu '+str(n),'prompt':json.loads(q['prompt_json']),
                           'mode':'choice' if options else 'typed','options':options,'grading':rule,'answer':rule.get('answer'),
                           'solution':json.loads(q['solution_steps_json']),'source':{'questionCode':q['question_code']}})
        origin={'type':'published-versions','ids':ids}
    else:raise api.APIError('Loại nguồn không hợp lệ.')
    from .content_metadata import Batch
    lookup=Batch(db,[q['sourceKey']for q in result])
    for q in result:
        t=tag(lookup,q['sourceKey']);q.update(skills=json.loads(t['skills_json']),equivalenceKey=t['equivalence_key'],difficulty=t['difficulty'],
                                       visual=json.loads(t['visual_json']) if t['visual_json'] and grade in (1,2) else None,
                                       rubric=[{'id':'result','label':'Kết quả và lập luận','maxPoints':1}])
    return {'questions':result,'origin':origin,'equivalenceKey':''}


def save_event(db,user,body):
    grade=integer(body.get('grade'),1,5);kind=body.get('kind')
    if kind not in ('curriculum','clc','graded') or kind in ('clc','graded') and grade!=5:raise api.APIError('Loại kiểm tra chưa phù hợp khối.')
    identity=body.get('id') or secrets.token_hex(16)
    old=db.execute('SELECT * FROM learning_events WHERE id=?',(identity,)).fetchone()
    if old and old['status']!='draft':raise api.APIError('Đề đã công bố được giữ nguyên; tạo đợt mới để thay nội dung.',409)
    if old and body.get('revision')!=old['revision']:raise api.APIError('Bản nháp vừa thay đổi; tải lại.',409)
    opens,closes,results=map(timestamp,(body.get('opensAt'),body.get('closesAt'),body.get('resultsAt')))
    if not opens<closes<=results:raise api.APIError('Giờ mở < giờ đóng ≤ giờ công bố.')
    month=text(body.get('month'),7)
    if not re.fullmatch(r'20[0-9]{2}-(0[1-9]|1[0-2])',month):raise api.APIError('Tháng có dạng YYYY-MM.')
    minutes=integer(body.get('durationMinutes'),1,240)
    snapshot=source_questions(db,body.get('source'),grade)
    snapshot['equivalenceKey']=text(body.get('equivalenceKey',''),100,True)
    overrides=body.get('items',{})
    if not isinstance(overrides,dict) or set(overrides)-{q['sourceKey'] for q in snapshot['questions']}:raise api.APIError('Cấu hình câu không khớp nguồn.')
    for q in snapshot['questions']:
        value=overrides.get(q['sourceKey'],{})
        q['skills']=skill_ids(db,value.get('skills',q['skills']),grade)
        rubric=value.get('rubric',q['rubric'])
        if not isinstance(rubric,list) or not 1<=len(rubric)<=20:raise api.APIError('Mỗi câu cần thang điểm từ 1 đến 20 ý.')
        q['rubric']=[{'id':str(i+1),'label':text(r.get('label'),300),'maxPoints':points(r.get('maxPoints'))} for i,r in enumerate(rubric)]
        if kind=='graded':q['mode']='essay';q['options']=[]
        if value.get('visual') is not None:q['visual']=visual_spec(value['visual'])
        if grade not in (1,2):q['visual']=None
    assessor=body.get('assessorId')
    if assessor is not None and (type(assessor)is not int or not db.execute("SELECT 1 FROM staff_users WHERE id=? AND status='active'",(assessor,)).fetchone()):raise api.APIError('Người chấm chưa hoạt động.')
    db.execute('INSERT INTO learning_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,kind=excluded.kind,grade=excluded.grade,month=excluded.month,opens_at=excluded.opens_at,closes_at=excluded.closes_at,results_at=excluded.results_at,duration_minutes=excluded.duration_minutes,snapshot_json=excluded.snapshot_json,assessor_id=excluded.assessor_id,review_json=excluded.review_json,revision=learning_events.revision+1',
               (identity,text(body.get('title'),200),kind,grade,month,opens,closes,results,minutes,api.packed(snapshot),'draft',assessor,
                api.packed({'scope':text(body.get('scope',''),500,True),'reviewed':body.get('reviewed') is True}),1,user['id'],api.stamp()))
    return {'id':identity,'ok':True}


def event(db,identity):
    row=db.execute('SELECT * FROM learning_events WHERE id=?',(identity,)).fetchone()
    if not row:raise api.APIError('Không tìm thấy đợt kiểm tra.',404)
    return row


def publish(db,user,identity,body):
    e=event(db,identity)
    if e['status']!='draft' or e['revision']!=body.get('revision'):raise api.APIError('Trạng thái hoặc phiên bản đã đổi.',409)
    spec=json.loads(e['snapshot_json']);review=json.loads(e['review_json'])
    if not review.get('reviewed') or not review.get('scope') or any(not q['skills'] for q in spec['questions']):raise api.APIError('Cần duyệt nguồn, phạm vi đã học, gắn kỹ năng và kiểm thang điểm trước khi công bố.')
    manual=e['kind']=='graded' or any(q['mode']=='essay' or q['grading'].get('mode')=='manual' for q in spec['questions'])
    if manual and not e['assessor_id']:raise api.APIError('Phân công giáo viên chấm trước khi công bố.')
    if e['kind']=='graded' and (not db.execute('SELECT 1 FROM learning_event_roster WHERE event_id=?',(identity,)).fetchone() or not db.execute('SELECT 1 FROM learning_correction_sessions WHERE event_id=?',(identity,)).fetchone()):raise api.APIError('Thi có chấm cần danh sách được tham gia và lịch chữa chung.')
    db.execute("UPDATE learning_events SET status='published',revision=revision+1 WHERE id=?",(identity,))
    return {'ok':True}


def permitted(db,e,sid,grade):
    if e['status']=='draft' or e['grade']!=grade:raise api.APIError('Đợt kiểm tra không thuộc khối của em.',403)
    if e['kind']=='graded' and not db.execute('SELECT 1 FROM learning_event_roster WHERE event_id=? AND student_id=?',(e['id'],sid)).fetchone():raise api.APIError('Em chưa có tên trong danh sách đợt thi này.',403)


def owned(db,sid,identity):
    a=db.execute('SELECT * FROM learning_event_attempts WHERE id=? AND student_id=?',(identity,sid)).fetchone()
    if not a:raise api.APIError('Không tìm thấy bài làm của em.',404)
    return a


def validate_answers(spec,value):
    if not isinstance(value,dict) or set(value)-{str(i) for i in range(len(spec['questions']))}:raise api.APIError('Danh sách câu trả lời không hợp lệ.')
    for v in value.values():
        if not isinstance(v,str) or len(v)>20000:raise api.APIError('Mỗi câu trả lời tối đa 20.000 ký tự.')
    if sum(len(v) for v in value.values())>150000:raise api.APIError('Bài làm quá dài; có thể gửi ảnh/PDF.')
    return value


def automatic(q,answer):
    maximum=sum(r['maxPoints'] for r in q['rubric'])
    rule=q['grading']
    if q['mode']=='essay' or rule.get('mode')=='manual':return None
    if not answer.strip():return 0
    if q['mode']=='choice':return maximum if answer==str(q['answer']) else 0
    from .answers import matches
    if 'answer' in rule:return maximum if matches(answer,rule) else 0
    if rule.get('expected') is not None:
        from .school_exams import norm
        return maximum if norm(answer)==norm(str(rule['expected'])) else 0
    return None


def finalize(db,a,timed_out=False):
    if a['submitted_at']:return
    e=event(db,a['event_id']);spec=json.loads(e['snapshot_json']);answers=json.loads(a['answers_json']);grades=[]
    for i,q in enumerate(spec['questions']):
        score=automatic(q,answers.get(str(i),''));grades.append({'score':score,'comment':'','errors':[]})
    auto=all(g['score'] is not None for g in grades)
    ended=a['due_at'] if timed_out else min(api.stamp(),a['due_at'])
    published=max(api.stamp(),e['results_at']) if auto else None
    db.execute('UPDATE learning_event_attempts SET submitted_at=?,revision=revision+1,earned=?,grading_json=?,graded_at=?,published_at=? WHERE id=? AND submitted_at IS NULL',
               (ended,sum(g['score'] for g in grades) if auto else None,api.packed(grades),api.stamp() if auto else None,published,a['id']))
    if auto:project_event(db,db.execute('SELECT * FROM learning_event_attempts WHERE id=?',(a['id'],)).fetchone())


def project_event(db,a):
    if not getattr(db,'journey_projection_stage',False):
        from .journey_source_work import active
        # The grading/source transaction already captures a durable reference.
        # Reopening a proof must not run a second unbounded evidence projector.
        if active(db):return
    if a['earned'] is None or not a['published_at'] or a['published_at']>api.stamp():return
    e=event(db,a['event_id']);spec=json.loads(e['snapshot_json']);grades=json.loads(a['grading_json'])
    prior_sources={r[0] for r in db.execute("SELECT json_extract(j.value,'$.sourceKey') FROM learning_event_attempts p JOIN learning_events e ON e.id=p.event_id JOIN json_each(e.snapshot_json,'$.questions') j WHERE p.student_id=? AND p.rowid<(SELECT rowid FROM learning_event_attempts WHERE id=?)",(a['student_id'],a['id']))}
    from .content_metadata import Batch
    lookup=db.add(prior_sources)if isinstance(db,Batch)else Batch(db,prior_sources|{q['sourceKey']for q in spec['questions']})
    prior_canonical={tag(lookup,key).get('canonical_key',key) for key in prior_sources}
    version_ids=[int(q['sourceKey'][8:])for q in spec['questions']if q['sourceKey'].startswith('version:')]
    used={r[0]for r in db.execute('SELECT DISTINCT target.id FROM question_versions target JOIN json_each(?) wanted ON target.id=wanted.value JOIN question_versions prior ON prior.question_id=target.question_id JOIN exam_items i ON i.question_version_id=prior.id JOIN exam_attempts old ON old.exam_id=i.exam_id WHERE old.student_id=? AND old.started_at<=?',(api.packed(version_ids),a['student_id'],a['started_at']))}if version_ids else set()
    for q,g in zip(spec['questions'],grades):
        fresh=bool(a['first_attempt'] and tag(lookup,q['sourceKey']).get('canonical_key',q['sourceKey']) not in prior_canonical)
        if q['sourceKey'].startswith('version:') and int(q['sourceKey'][8:])in used:fresh=False
        evidence(lookup,a['student_id'],q['sourceKey'],'event:'+a['id'],g['score'],sum(r['maxPoints'] for r in q['rubric']),fresh,
                 'visual' if a['assistance'] else 'none',spec.get('equivalenceKey',''),a['submitted_at'],'/kiem-tra-ca-nhan/#attempt='+a['id'],q['skills'])


def attempt_view(db,a,staff=False):
    if not a['submitted_at'] and a['due_at']<=api.stamp():
        finalize(db,a,True);a=db.execute('SELECT * FROM learning_event_attempts WHERE id=?',(a['id'],)).fetchone()
    e=event(db,a['event_id']);spec=json.loads(e['snapshot_json'])
    released=bool(a['published_at'] and a['published_at']<=api.stamp() and a['earned'] is not None)
    if released:project_event(db,a)
    questions=[];files={}
    for row in db.execute('SELECT id,position,filename,mime FROM learning_event_files WHERE attempt_id=?',(a['id'],)):
        files.setdefault(row['position'],[]).append(dict(row))
    for i,q in enumerate(spec['questions']):
        value={k:q[k] for k in ('sourceKey','label','prompt','mode','options','rubric')}
        value['position']=i
        if not a['first_attempt'] and q.get('visual'):value['visual']=q['visual']
        if released or staff:value.update(answer=q.get('answer'),solution=q.get('solution',[]),grading=q['grading'])
        value['files']=files.get(i,[])
        questions.append(value)
    correction=db.execute('SELECT * FROM learning_correction_sessions WHERE event_id=?',(e['id'],)).fetchone()
    value={'id':a['id'],'eventId':a['event_id'],'title':e['title'],'kind':e['kind'],'questions':questions,'answers':json.loads(a['answers_json']),
           'revision':a['revision'],'startedAt':a['started_at'],'dueAt':a['due_at'],'serverNow':api.stamp(),'submittedAt':a['submitted_at'],
           'first':bool(a['first_attempt']),'assistance':bool(a['assistance']),'maximum':a['maximum'],'resultsAt':e['results_at'],
           'released':released,'status':'Đã công bố' if released else 'Chờ chấm/công bố' if a['submitted_at'] else 'Đang làm',
           'pages':len(spec.get('origin',{}).get('pages',[])),'correction':dict(correction) if correction else None}
    if released or staff:value.update(earned=a['earned'],marks=json.loads(a['grading_json']) if a['grading_json'] else None)
    return value


def start(db,session,identity,body):
    sid=session['student_id'];e=event(db,identity);grade=api.grade_for_student(db,sid,session['birth_year']);permitted(db,e,sid,grade)
    key=text(body.get('requestKey'),80);retry=body.get('retryOf');signature=digest([identity,retry])
    prior=db.execute('SELECT * FROM learning_event_requests WHERE student_id=? AND request_key=?',(sid,key)).fetchone()
    if prior:
        if prior['payload_hash']!=signature:raise api.APIError('Mã yêu cầu đã dùng cho bài khác.',409)
        return {'attempt':attempt_view(db,owned(db,sid,prior['attempt_id']))}
    if retry:
        original=owned(db,sid,retry)
        if original['event_id']!=identity or not original['first_attempt'] or not original['submitted_at'] or not original['published_at'] or original['published_at']>api.stamp():raise api.APIError('Chỉ ôn lại bài đầu tiên sau khi công bố kết quả.',409)
        active=db.execute('SELECT * FROM learning_event_attempts WHERE event_id=? AND student_id=? AND first_attempt=0 AND submitted_at IS NULL',(identity,sid)).fetchone()
        if active and active['due_at']<=api.stamp():finalize(db,active,True);active=None
    else:
        active=db.execute('SELECT * FROM learning_event_attempts WHERE event_id=? AND student_id=? AND first_attempt=1',(identity,sid)).fetchone()
    if active:
        aid=active['id']
    else:
        from .signup_trials import current as signup_trial
        if signup_trial(db,sid):raise api.APIError('Ưu đãi tài khoản mới chỉ xuất câu và đề từ kho dùng thử tại mục Luyện tập.',403)
        if not retry and (e['status']!='published' or not e['opens_at']<=api.stamp()<e['closes_at']):raise api.APIError('Đợt kiểm tra chưa mở hoặc đã hết giờ.',409)
        spec=json.loads(e['snapshot_json']);aid=secrets.token_hex(16)
        due=api.stamp(api.now()+timedelta(minutes=e['duration_minutes']))
        if not retry:due=min(due,e['closes_at'])
        maximum=sum(r['maxPoints'] for q in spec['questions'] for r in q['rubric'])
        db.execute('INSERT INTO learning_event_attempts(id,event_id,student_id,started_at,due_at,first_attempt,retry_of,maximum) VALUES(?,?,?,?,?,?,?,?)',
                   (aid,identity,sid,api.stamp(),due,int(not retry),retry,maximum))
    db.execute('INSERT INTO learning_event_requests VALUES(?,?,?,?)',(sid,key,signature,aid))
    return {'attempt':attempt_view(db,owned(db,sid,aid))}


def learner(db,session,method,path,body):
    sid=session['student_id'];grade=api.grade_for_student(db,sid,session['birth_year'])
    if isinstance(session,dict) and session.get('family_scope') not in (None,'child'):
        raise api.APIError('Chọn hồ sơ học sinh để mở mục kiểm tra cá nhân.',403)
    if path in (BASE+'/notifications',BASE+'/notifications/read'):
        from .learning_insights import notifications
        if path.endswith('/read') and method=='POST':return notifications(db,session,body.get('keys'))
        if path.endswith('/notifications') and method=='GET':return notifications(db,session,finalize_due=False)
        raise api.APIError('Phương thức không hợp lệ.',405)
    if path==BASE+'/assistance' and method=='POST':
        if grade not in (1,2):raise api.APIError('Đồ dùng này dành cho lớp 1–2.',403)
        if body.get('provider')=='context':
            from .context_skinning import owned as context_owned
            q=context_owned(db,sid,text(body.get('id'),80));source='context:'+q['core_id'];attempt='context:'+q['id']
        else:
            identity=body.get('examId')
            if type(identity)is not int or identity<1:raise api.APIError('Chọn đúng bài làm.')
            a=api.owned_attempt(db,session,identity);pos=integer(body.get('position'),1,100)
            q=db.execute('SELECT question_version_id FROM exam_items WHERE exam_id=? AND position=?',(identity,pos)).fetchone()
            if not q:raise api.APIError('Không tìm thấy câu.',404)
            source='version:'+str(q[0]);attempt='main:'+str(identity)
            if not tag(db,source)['visual_json']:raise api.APIError('Câu chưa được gắn đồ dùng.',403)
        db.execute('INSERT OR IGNORE INTO learning_assistance VALUES(?,?,?,?,?)',(sid,attempt,source,'visual',api.stamp()))
        return {'ok':True}
    if path==BASE and method=='GET':
        events=[]
        for e in db.execute("SELECT e.*,a.id attempt_id,a.submitted_at,a.published_at,a.earned,a.first_attempt FROM(SELECT id,title,kind,month,opens_at,closes_at,results_at,duration_minutes,status,json_extract(review_json,'$.scope')scope FROM learning_events WHERE grade=?AND status!='draft'ORDER BY month DESC,opens_at DESC LIMIT 100)e LEFT JOIN learning_event_attempts a ON a.event_id=e.id AND a.student_id=?AND a.first_attempt=1 WHERE e.kind!='graded'OR EXISTS(SELECT 1 FROM learning_event_roster r WHERE r.event_id=e.id AND r.student_id=?)ORDER BY e.month DESC,e.opens_at DESC",(grade,sid,sid)):
            value={k:e[k] for k in ('id','title','kind','month','opens_at','closes_at','results_at','duration_minutes','status')}
            value['attempt']={'id':e['attempt_id'],'submittedAt':e['submitted_at'],'released':bool(e['published_at']and e['published_at']<=api.stamp()and e['earned']is not None),'first':bool(e['first_attempt'])}if e['attempt_id']else None
            value['scope']=e['scope']or'';events.append(value)
        return {'events':events,'serverNow':api.stamp(),'grade':grade}
    match=re.fullmatch(BASE+r'/events/([a-f0-9]{32})/(start|leaderboard)',path)
    if match:
        from .system_settings import require_feature
        if match[2]=='start' and method=='POST':
            require_feature(db,'practice_open')
            return start(db,session,match[1],body)
        if match[2]=='leaderboard' and method=='GET':
            require_feature(db,'leaderboard_open')
            return leaderboard(db,session,match[1])
    match=re.fullmatch(BASE+r'/attempts/([a-f0-9]{32})(?:/(save|submit|visual|files|pages)(?:/([a-z0-9]+))?)?',path)
    if match:
        a=owned(db,sid,match[1]);action=match[2]
        if method=='GET' and action is None:return {'attempt':attempt_view(db,a)}
        if method=='GET' and action in ('files','pages'):return attempt_resource(db,a,action,match[3])
        if method!='POST':raise api.APIError('Phương thức không hợp lệ.',405)
        if a['submitted_at'] or a['due_at']<=api.stamp():
            if action=='submit':finalize(db,a,a['due_at']<=api.stamp());return {'attempt':attempt_view(db,owned(db,sid,a['id']))}
            raise api.APIError('Bài đã chốt; không thể sửa hoặc nộp bổ sung.',409)
        if type(body.get('revision'))is not int or body['revision']!=a['revision']:raise api.APIError('Bài vừa đổi trên thiết bị khác. Tải lại trước khi lưu.',409)
        spec=json.loads(event(db,a['event_id'])['snapshot_json'])
        if action in ('save','submit'):
            answers=validate_answers(spec,body.get('answers'))
            db.execute('UPDATE learning_event_attempts SET answers_json=?,revision=revision+1 WHERE id=?',(api.packed(answers),a['id']))
            a=owned(db,sid,a['id'])
            if action=='submit':finalize(db,a)
        elif action=='visual':
            pos=integer(body.get('position'),0,len(spec['questions'])-1)
            if a['first_attempt'] or not spec['questions'][pos].get('visual'):raise api.APIError('Đồ dùng chỉ mở khi ôn lại câu đã được cấu hình.',403)
            db.execute('UPDATE learning_event_attempts SET assistance=1,revision=revision+1 WHERE id=?',(a['id'],))
        elif action=='files':
            pos=integer(body.get('position'),0,len(spec['questions'])-1)
            from .school_essay_uploads import decode
            payload,mime,sha=decode(body)
            if db.execute('SELECT count(*) FROM learning_event_files WHERE attempt_id=?',(a['id'],)).fetchone()[0]>=20:raise api.APIError('Tối đa 20 tệp mỗi bài.')
            db.execute('INSERT OR IGNORE INTO learning_event_files VALUES(?,?,?,?,?,?,?,?)',(secrets.token_hex(16),a['id'],pos,body['filename'],mime,sha,payload,api.stamp()))
            db.execute('UPDATE learning_event_attempts SET revision=revision+1 WHERE id=?',(a['id'],))
        else:raise api.APIError('Không có thao tác này.',404)
        return {'attempt':attempt_view(db,owned(db,sid,a['id']))}
    raise api.APIError('Không tìm thấy chức năng.',404)


def attempt_resource(db,a,action,identity):
    if action=='files':
        row=db.execute('SELECT * FROM learning_event_files WHERE id=? AND attempt_id=?',(identity,a['id'])).fetchone()
        if not row:raise api.APIError('Không tìm thấy tệp.',404)
        return {'_binary':bytes(row['payload']),'contentType':row['mime'],'disposition':'attachment; filename="bai-lam'+('.pdf' if row['mime']=='application/pdf' else '.image')+'"'}
    spec=json.loads(event(db,a['event_id'])['snapshot_json']);origin=spec.get('origin',{});pages=origin.get('pages',[])
    if not identity or not identity.isdigit() or int(identity)>=len(pages):raise api.APIError('Không tìm thấy trang nguồn.',404)
    from .school_exams import pinned_file
    return {'_binary':pinned_file(origin,pages[int(identity)]),'contentType':'image/png','disposition':'inline'}


def leaderboard(db,session,identity):
    e=event(db,identity);sid=session['student_id'];permitted(db,e,sid,api.grade_for_student(db,sid,session['birth_year']))
    if api.stamp()<e['results_at']:return {'rows':[],'notice':'Bảng xếp hạng mở sau thời điểm công bố kết quả.'}
    rows=[]
    for a in db.execute('SELECT a.*,s.full_name FROM learning_event_attempts a JOIN students s ON s.id=a.student_id WHERE a.event_id=? AND a.first_attempt=1 AND a.assistance=0 AND a.submitted_at IS NOT NULL AND a.earned IS NOT NULL AND a.published_at<=? ORDER BY a.earned DESC,a.submitted_at,a.id',(identity,api.stamp())):
        duration=max(0,int((datetime.fromisoformat(a['submitted_at'].replace('Z','+00:00'))-datetime.fromisoformat(a['started_at'].replace('Z','+00:00'))).total_seconds()))
        rows.append({'name':a['full_name'],'score':round(a['earned']/a['maximum']*10,2),'earned':a['earned'],'duration':duration,'mine':a['student_id']==sid})
    rows.sort(key=lambda r:(-r['earned'],r['duration']))
    previous=None;rank=0
    for i,row in enumerate(rows,1):
        pair=(row.pop('earned'),row['duration'])
        if pair!=previous:rank=i
        row['rank']=rank;previous=pair
    mine=next((r for r in rows if r['mine']),None)
    return {'rows':rows[:100],'mine':mine,'notice':'Cùng khối, cùng đề và đợt. Chỉ lần đầu không trợ giúp; điểm trước, thời gian sau; bằng nhau đồng hạng.'}


def mark(db,user,aid,body):
    a=db.execute('SELECT * FROM learning_event_attempts WHERE id=?',(aid,)).fetchone()
    if not a:raise api.APIError('Không tìm thấy bài làm.',404)
    e=event(db,a['event_id'])
    if user['role']!='admin' and e['assessor_id']!=user['id']:raise api.APIError('Bài này chưa được phân công cho thầy/cô.',403)
    if not a['submitted_at']:raise api.APIError('Bài chưa được nộp.',409)
    if body.get('revision')!=a['revision']:raise api.APIError('Bài chấm vừa thay đổi. Tải lại.',409)
    spec=json.loads(e['snapshot_json']);marks=body.get('marks')
    if not isinstance(marks,list) or len(marks)!=len(spec['questions']):raise api.APIError('Chấm đủ tất cả câu.')
    result=[]
    for q,g in zip(spec['questions'],marks):
        parts=g.get('parts')
        if not isinstance(parts,list) or len(parts)!=len(q['rubric']):raise api.APIError('Chấm từng ý theo thang điểm.')
        values=[]
        for value,r in zip(parts,q['rubric']):
            v=points(value,True)
            if v>r['maxPoints']:raise api.APIError('Điểm từng ý vượt thang điểm.')
            values.append(v)
        errors=g.get('errors',[])
        if not isinstance(errors,list) or len(errors)>10:raise api.APIError('Nhóm lỗi không hợp lệ.')
        result.append({'parts':values,'score':sum(values),'comment':text(g.get('comment',''),3000,True),'errors':[text(v,100) for v in errors]})
    release=body.get('publish') is True;total=sum(g['score'] for g in result)
    db.execute('INSERT INTO learning_grade_audit(attempt_id,staff_id,before_json,after_json,created_at) VALUES(?,?,?,?,?)',(aid,user['id'],a['grading_json'],api.packed(result),api.stamp()))
    db.execute('UPDATE learning_event_attempts SET earned=?,grading_json=?,graded_at=?,published_at=?,revision=revision+1 WHERE id=?',(total,api.packed(result),api.stamp(),max(api.stamp(),e['results_at']) if release else None,aid))
    # A revised unpublished grade must stop appearing in the parent projection.
    db.execute('DELETE FROM learning_evidence WHERE student_id=? AND attempt_key=?',(a['student_id'],'event:'+aid))
    updated=db.execute('SELECT * FROM learning_event_attempts WHERE id=?',(aid,)).fetchone();project_event(db,updated)
    return {'attempt':attempt_view(db,updated,True)}


def editor_sources(db,*,papers=True):
    data={'versions':[{'id':r['id'],'grade':r['grade_id'],'code':r['question_code'],'title':api.blocks_text(json.loads(r['prompt_json']))[:160]}for r in db.execute("SELECT v.id,q.grade_id,q.question_code,v.prompt_json FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE v.status='published' ORDER BY q.grade_id,v.id LIMIT 2000")]}
    if papers:
        from .school_catalogue import load,source_completeness
        data['papers']=[{'id':p['paperVersionId'],'title':p['title'],'count':len(p['questions'])}for p in load(db)if source_completeness(p)['completeSource']]
    return data


def staff(db,user,method,path,body):
    admin=user['role']=='admin'
    if path==STAFF+'/list'and method=='GET':
        events=[dict(r)for r in db.execute('SELECT id,title,grade,month,status,opens_at,closes_at FROM learning_events'+(''if admin else' WHERE assessor_id=?')+' ORDER BY created_at DESC',()if admin else(user['id'],))]
        return{'events':events,'admin':admin}
    editor=re.fullmatch(STAFF+r'/editor-data/(skills|tag|event)',path)
    if editor and method=='GET':
        if not admin:raise api.APIError('Chỉ quản trị được cấu hình học liệu.',403)
        data={'skills':[dict(r)for r in db.execute('SELECT id,title,grade FROM learning_skills ORDER BY grade,title')]}
        if editor[1] in ('tag','event'):data.update(editor_sources(db,papers=editor[1]=='event'))
        if editor[1]=='event':data['staff']=[{'id':r['id'],'name':r['full_name']}for r in db.execute("SELECT id,full_name FROM staff_users WHERE status='active'")]
        return data
    if path==STAFF+'/editor-metadata'and method=='GET':
        if not admin:raise api.APIError('Chỉ quản trị được cấu hình học liệu.',403)
        return{'skills':[public_skill(r)for r in db.execute('SELECT * FROM learning_skills ORDER BY grade,title')],'staff':[{'id':r['id'],'name':r['full_name']}for r in db.execute("SELECT id,full_name FROM staff_users WHERE status='active'")]}
    if path==STAFF and method=='GET':
        events=[dict(r) for r in db.execute('SELECT * FROM learning_events'+(''if admin else' WHERE assessor_id=?')+' ORDER BY created_at DESC',()if admin else(user['id'],))]
        return {'events':events,'skills':[public_skill(r) for r in db.execute('SELECT * FROM learning_skills ORDER BY grade,title')],
                'staff':[{'id':r['id'],'name':r['full_name']} for r in db.execute("SELECT * FROM staff_users WHERE status='active'")] if admin else [],'admin':admin}
    if path==STAFF+'/sources' and method=='GET':
        if not admin:raise api.APIError('Chỉ quản trị được biên tập nguồn.',403)
        return editor_sources(db)
    if path==STAFF+'/source-preview' and method=='POST':
        if not admin:raise api.APIError('Chỉ quản trị được biên tập nguồn.',403)
        return source_questions(db,body.get('source'),integer(body.get('grade'),1,5))
    if path in (STAFF+'/skills',STAFF+'/tags',STAFF+'/events') and method=='POST':
        if not admin:raise api.APIError('Chỉ quản trị được cấu hình học liệu.',403)
        return save_skill(db,body) if path.endswith('/skills') else save_tag(db,body) if path.endswith('/tags') else save_event(db,user,body)
    match=re.fullmatch(STAFF+r'/events/([a-f0-9]{32})(?:/(publish|roster|correction))?',path)
    if match:
        e=event(db,match[1])
        if not admin and e['assessor_id']!=user['id']:raise api.APIError('Chưa được phân công.',403)
        if method=='GET' and match[2] is None:
            rows=[]
            for a in db.execute('SELECT a.*,s.full_name FROM learning_event_attempts a JOIN students s ON s.id=a.student_id WHERE a.event_id=? ORDER BY a.started_at',(e['id'],)):
                rows.append({'id':a['id'],'name':a['full_name'],'submittedAt':a['submitted_at'],'gradedAt':a['graded_at'],'publishedAt':a['published_at'],'first':bool(a['first_attempt'])})
            return {'event':dict(e),'attempts':rows,'roster':[r[0] for r in db.execute('SELECT student_id FROM learning_event_roster WHERE event_id=?',(e['id'],))],
                    'correction':dict(r) if (r:=db.execute('SELECT * FROM learning_correction_sessions WHERE event_id=?',(e['id'],)).fetchone()) else None}
        if method=='POST':
            if not admin:raise api.APIError('Quản trị thiết lập đợt thi.',403)
            if match[2]=='publish':return publish(db,user,e['id'],body)
            if match[2]=='roster':
                ids=body.get('studentIds')
                if not isinstance(ids,list) or len(ids)>2000 or any(type(i)is not int for i in ids):raise api.APIError('Danh sách học sinh không hợp lệ.')
                births=list(db.execute('SELECT s.id,a.birth_year FROM students s JOIN accounts a ON a.id=s.account_id WHERE s.id IN(SELECT value FROM json_each(?))',(api.packed(ids),)))
                grades=api.grades_for_students(db,births)
                if any(grades.get(sid)!=e['grade']for sid in ids):raise api.APIError('Danh sách phải gồm học sinh đúng khối.')
                # Keep existing participants; removing purchased access is a separate action.
                for sid in set(ids):db.execute('INSERT OR IGNORE INTO learning_event_roster VALUES(?,?)',(e['id'],sid))
                return {'ok':True}
            if match[2]=='correction':
                start,end=timestamp(body.get('startsAt')),timestamp(body.get('endsAt'))
                if not e['results_at']<=start<end:raise api.APIError('Buổi chữa diễn ra sau công bố và có giờ kết thúc.')
                location=text(body.get('location'),500)
                if not (location.startswith('https://') or location.startswith('/')) or re.search(r'[\s<>"\\]',location) or location.startswith('//'):raise api.APIError('Chọn URL HTTPS hoặc đường dẫn website cho buổi chữa.')
                db.execute('INSERT INTO learning_correction_sessions VALUES(?,?,?,?,?,?) ON CONFLICT(event_id) DO UPDATE SET starts_at=excluded.starts_at,ends_at=excluded.ends_at,location=excluded.location,notes=excluded.notes,updated_at=excluded.updated_at',(e['id'],start,end,location,text(body.get('notes',''),2000,True),api.stamp()))
                return {'ok':True}
    match=re.fullmatch(STAFF+r'/attempts/([a-f0-9]{32})(?:/(mark|files|pages)(?:/([a-z0-9]+))?)?',path)
    if match:
        a=db.execute('SELECT * FROM learning_event_attempts WHERE id=?',(match[1],)).fetchone()
        if not a:raise api.APIError('Không tìm thấy bài làm.',404)
        e=event(db,a['event_id'])
        if not admin and e['assessor_id']!=user['id']:raise api.APIError('Chưa được phân công.',403)
        if method=='GET' and match[2] is None:return {'attempt':attempt_view(db,a,True)}
        if method=='GET' and match[2] in ('files','pages'):return attempt_resource(db,a,match[2],match[3])
        if method=='POST' and match[2]=='mark':return mark(db,user,a['id'],body)
    raise api.APIError('Không tìm thấy chức năng.',404)
