"""Compact, evidence-backed charts, first-attempt comparisons and child notices."""
import json
from collections import defaultdict
from contextlib import nullcontext
from . import platform_api as api
from .learning_identity import digest,exists
from .progress_reads import exam_rows,detail_rows

CHART_GROUPS=(
 ('numbers','Số và phép tính',('bt','ch','sc','tx','ds','cs')),
 ('ratios','Phân số, tỉ số, phần trăm',('ps','pt','th','tl')),
 ('word','Toán lời văn',('tu','ns','cd','tb','tt')),
 ('geometry','Hình học và đo lường',('hp','hk','ht','dd')),
 ('counting','Đếm và thống kê',('dt','tk')),
 ('reasoning','Tư duy và lập luận',('dc','gt','kt','lg','bb','ng')),
)


def skill_chart(skills):
    groups=[]
    included=set()
    for identity,title,codes in CHART_GROUPS:
        ids={'clc-'+c for c in codes};rows=[s for s in skills if s['id'] in ids]
        if rows:groups.append(_chart_group(identity,title,rows));included.update(s['id'] for s in rows)
    others=[s for s in skills if s['id'] not in included]
    if others:groups.append(_chart_group('other','Kỹ năng khác',others))
    return {'groups':groups,'total':len(skills),'mastered':sum(s['status']=='Đã vững' for s in skills),
            'review':sum(s['status']=='Cần ôn' for s in skills),'unknown':sum(s['status']=='Chưa đủ dữ liệu' for s in skills)}


def _chart_group(identity,title,rows):
    return {'id':identity,'title':title,'skillIds':[s['id'] for s in rows], 'total':len(rows),
            'mastered':sum(s['status']=='Đã vững' for s in rows),'review':sum(s['status']=='Cần ôn' for s in rows),
            'unknown':sum(s['status']=='Chưa đủ dữ liệu' for s in rows)}


def focused_plan(skills,tasks):
    by_skill={s['id']:s for s in skills};groups=[]
    for identity in dict.fromkeys(t['skillId'] for t in tasks):
        rows=[t for t in tasks if t['skillId']==identity];available=[t for t in rows if not t.get('needsContent')]
        pending=[t for t in available if t['state']!='done']
        if not pending:continue
        s=by_skill[identity]
        groups.append({'skillId':identity,'title':s['title'],'steps':available,'current':pending[0],
                       'done':sum(t['state']=='done' for t in available),'total':len(available),
                       'score':s['score'],'independentCount':s['independentCount']})
    # One stable focus first; finishing a step does not reorder unfinished topics.
    groups.sort(key=lambda g:(g['score'] is None,g['score'] if g['score'] is not None else 101,g['title']))
    return {'focus':groups[0] if groups else None,'targets':groups,'remaining':len(groups)}


def _tag(db,key):
    if not exists(db,'learning_question_tags'):return {}
    from .learning_journey import tag
    return tag(db,key)


def _item(db,key,topic_key,topic_title,difficulty,mode,maximum):
    tagged=_tag(db,key);skills=json.loads(tagged.get('skills_json','[]'))
    topics=[]
    for sid in skills:
        known=getattr(db,'journey_skill_titles',None)
        row=(known[sid],)if known is not None and sid in known else None if known is not None else db.execute('SELECT title FROM learning_skills WHERE id=?',(sid,)).fetchone()
        if row:topics.append((sid,row[0]))
    if not topics and topic_key:topics=[(topic_key,topic_title)]
    return {'topics':topics,'difficulty':difficulty,'mode':mode,'maximum':maximum,
            'canonical':tagged.get('canonical_key',key)}


def _entry(identity,title,kind,kind_title,grade,finished,score,first,assistance,items,equivalence='',sequence=0):
    topics={key:title for item in items for key,title in item['topics']}
    topic_keys=sorted(topics)
    # Compare descriptions can be grouped without certifying equal difficulty.
    group_key=digest([grade,kind,topic_keys or [identity]])
    matrix=digest(sorted((tuple(sorted(key for key,_ in i['topics'])),str(i['difficulty']),str(i['mode']),i['maximum']) for i in items)) if items and all(i['topics'] and i['difficulty'] is not None for i in items) else ''
    return {'id':identity,'title':title,'kind':kind,'kindTitle':kind_title,'grade':grade,'finishedAt':finished,
            'score':score,'first':bool(first),'assistance':assistance,'groupKey':group_key,
            'topicTitle':' · '.join(topics[k] for k in topic_keys),'topicKeys':topic_keys,'matrix':matrix,
            'equivalenceKey':equivalence,'questionKeys':sorted(set(i['canonical'] for i in items)),
            'sequence':sequence,'questionCount':len(items)}


def topic_identity(provider,grade,client_key,topic_id):
    # Numeric topic IDs belong to one database; never equate unrelated stores.
    return 'curriculum:'+str(grade)+':'+client_key if client_key else provider+'-topic:'+str(topic_id)


def _exam_entries(db,sid,provider='main',tags_db=None,after=None,before=None,exam_id=None):
    rows=[]
    condition=' AND a.exam_id=?'if exam_id is not None else''
    params=(sid,after,after,before,before)+((exam_id,)if exam_id is not None else())+(-1 if after or before else 200,)
    attempts=db.execute("SELECT a.*,e.title,e.grade_level,e.mode FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.student_id=? AND a.status='submitted' AND (? IS NULL OR a.submitted_at>=?) AND (? IS NULL OR a.submitted_at<?)"+condition+" ORDER BY a.id DESC LIMIT ?",params)
    for a,source,lookup in exam_rows(db,tags_db if tags_db is not None else db,attempts,sid,provider):
        retry=exists(source,'study_retakes') and bool(source.execute('SELECT 1 FROM study_retakes WHERE exam_id=?',(a['exam_id'],)).fetchone())
        items=[];assisted=[]
        for q in source.execute('SELECT v.id,v.difficulty,i.max_points,q.topic_id,t.title,t.client_key FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE i.exam_id=? ORDER BY i.position',(a['exam_id'],)):
            key=('pilot-version:' if provider=='pilot' else 'version:')+str(q['id'])
            items.append(_item(lookup,key,topic_identity(provider,a['grade_level'],q['client_key'],q['topic_id']),q['title'],q['difficulty'],'auto',q['max_points']))
        if exists(source,'learning_assistance'):
            assisted=[r[0] for r in source.execute('SELECT DISTINCT kind FROM learning_assistance WHERE student_id=? AND attempt_key=?',(sid,provider+':'+str(a['exam_id'])))]
        topic_count=len({t[0] for i in items for t in i['topics']})
        kind='practice-topic' if topic_count==1 else 'practice-mixed'
        rows.append(_entry(provider+':'+str(a['exam_id']),a['title'],kind,'Luyện chuyên đề' if topic_count==1 else 'Đề tổng hợp',a['grade_level'],
                           a['submitted_at'],round(a['earned_points']/a['total_points']*10,2),not retry,
                           '+'.join(sorted(assisted)) if assisted else 'unknown',items,sequence=a['id']))
    return rows


def progress_entries(handler,db,sid,after=None,before=None,reference=None):
    entries=_exam_entries(db,sid,after=after,before=before,exam_id=reference[1]if reference else None)if not reference or reference[0]=='main'else[]
    provider=getattr(handler.server,'local_pilot',None)
    if provider and (not reference or reference[0]=='pilot'):
        pinned = getattr(handler,'report_pilot_db',None)
        with (nullcontext(pinned) if pinned is not None else api.connect(provider.path)) as native:
            row=native.execute('SELECT pilot_student_id FROM local_principals WHERE main_student_id=?',(sid,)).fetchone()
            if row:entries.extend(_exam_entries(native,row[0],'pilot',db,after,before))
    condition=' AND a.id=?'if reference else''
    params=(sid,after,after,before,before)+((reference[1],)if reference else())+(-1 if after or before else 200,)
    event_rows=db.execute('SELECT a.*,a.rowid sequence,e.title,e.grade,e.kind,e.snapshot_json FROM learning_event_attempts a JOIN learning_events e ON e.id=a.event_id WHERE a.student_id=? AND a.submitted_at IS NOT NULL AND (? IS NULL OR a.submitted_at>=?) AND (? IS NULL OR a.submitted_at<?)'+condition+' ORDER BY a.rowid DESC LIMIT ?',params)if not reference or reference[0]=='event'else[]
    for a,lookup in detail_rows(db,event_rows,'event'):
        spec=json.loads(a['snapshot_json']);items=[]
        for q in spec['questions']:
            t=_tag(lookup,q['sourceKey']);topics=[]
            for key in q['skills']:
                known=getattr(lookup,'journey_skill_titles',None)
                s=(known[key],)if known is not None and key in known else None if known is not None else lookup.execute('SELECT title FROM learning_skills WHERE id=?',(key,)).fetchone()
                if s:topics.append((key,s[0]))
            items.append({'topics':topics,'difficulty':q.get('difficulty') or t.get('difficulty') or None,
                          'mode':q['mode'],'maximum':sum(r['maxPoints'] for r in q['rubric']),
                          'canonical':t.get('canonical_key',q['sourceKey'])})
        cutoff=getattr(handler,'report_as_of',None)
        published=a['earned'] is not None and a['published_at'] and a['published_at']<=(cutoff if cutoff is not None else api.stamp())
        kind='event-'+a['kind'];label={'curriculum':'Kiểm tra tháng','clc':'Kiểm tra CLC','graded':'Thi có chấm'}[a['kind']]
        entries.append(_entry('event:'+a['id'],a['title'],kind,label,a['grade'],a['submitted_at'],
                              round(a['earned']/a['maximum']*10,2) if published else None,a['first_attempt'],
                              'visual' if a['assistance'] else 'none',items,spec.get('equivalenceKey',''),a['sequence']))
    if (not reference or reference[0]=='school')and exists(db,'school_exam_attempts'):
        from .school_exams import visible
        school_condition=' AND id=?'if reference else''
        school_rows=db.execute('SELECT * FROM school_exam_attempts WHERE student_id=? AND submitted_at IS NOT NULL AND (? IS NULL OR submitted_at>=?) AND (? IS NULL OR submitted_at<?)'+school_condition+' ORDER BY created_at DESC LIMIT ?',params)
        for a,lookup in detail_rows(db,school_rows,'school'):
            p=json.loads(a['snapshot']);v=visible(a,db);items=[]
            for q in p['questions']:
                items.append(_item(lookup,'school:'+q['id'],'','',q.get('difficulty'),q.get('responseMode'),1))
            previous=db.execute('SELECT 1 FROM school_exam_attempts WHERE student_id=? AND paper_id=? AND (created_at<? OR created_at=? AND rowid<(SELECT rowid FROM school_exam_attempts WHERE id=?)) LIMIT 1',(sid,a['paper_id'],a['created_at'],a['created_at'],a['id'])).fetchone()
            score=round(v['correct']/v['graded']*10,2) if v['graded'] and v['graded']==len(v['questions']) else None
            entries.append(_entry('school:'+a['id'],p['title'],'school:'+p.get('school','source')+':'+p.get('kind','source'),'Đề theo trường',5,a['submitted_at'],score,not previous,'unknown',items))
    return entries


def compare_progress(entries):
    groups=defaultdict(list)
    for entry in entries:groups[entry['groupKey']].append(entry)
    result=[]
    for key,rows in groups.items():
        firsts=sorted((r for r in rows if r['first']),key=lambda r:(r['finishedAt'],r.get('sequence',0),r['id']))
        if not firsts:continue
        scored=[r for r in firsts if r['score'] is not None];baseline=scored[0] if scored else None;latest=scored[-1] if scored else None
        note='Cần thêm một bài cùng dạng và chuyên đề.';reliable=False;delta=None
        if len(scored)>1:
            delta=round(latest['score']-baseline['score'],2)
            same_matrix=bool(baseline['equivalenceKey'] and baseline['equivalenceKey']==latest['equivalenceKey'] or baseline['matrix'] and baseline['matrix']==latest['matrix'])
            same_help=baseline['assistance']==latest['assistance'] and latest['assistance']!='unknown'
            reused=bool(set(baseline['questionKeys']) & set(latest['questionKeys']))
            reliable=same_matrix and same_help and not reused
            if not same_matrix:note='Cùng dạng/chuyên đề; khác hoặc chưa xác nhận độ khó, thang điểm. Chênh lệch chỉ để tham khảo.'
            elif not same_help:note='Chưa ghi đủ hoặc khác mức trợ giúp; chênh lệch chỉ để tham khảo.'
            elif reused:note='Có câu đã gặp; kết quả có thể chịu ảnh hưởng của việc nhớ bài.'
            else:note='Cùng ma trận và mức trợ giúp, dùng câu khác nhau.'
        ref=firsts[-1]
        result.append({'id':key,'kindTitle':ref['kindTitle'],'topicTitle':ref['topicTitle'] or 'Chưa gắn chuyên đề', 'grade':ref['grade'],
                       'baseline':baseline,'latest':latest,'delta':delta,'reliable':reliable,'note':note,
                       'assessment':('Tiến bộ' if delta>0 else 'Giữ phong độ' if delta==0 else 'Cần ôn thêm') if reliable else 'Chưa kết luận tiến bộ',
                       'points':firsts[-8:],'firstAttemptCount':len(firsts),'retakeCount':sum(not r['first'] for r in rows),
                       'lastAt':ref['finishedAt']})
    return sorted(result,key=lambda g:g['lastAt'],reverse=True)


def notification_counts(db,session):
    sid=session['student_id'];grade=api.grade_for_student(db,sid,session['birth_year']);now=api.stamp()
    row=db.execute("WITH events AS(SELECT id,revision,kind FROM learning_events WHERE grade=?AND status='published'AND closes_at>?ORDER BY created_at DESC LIMIT 200),results AS(SELECT a.id,a.revision,e.results_at FROM learning_event_attempts a JOIN learning_events e ON e.id=a.event_id WHERE a.student_id=?AND a.first_attempt=1 AND a.earned IS NOT NULL AND a.published_at<=?ORDER BY a.published_at DESC LIMIT 200),notices AS(SELECT 'event:'||e.id||':'||e.revision notice_key,'event' kind FROM events e WHERE(e.kind<>'graded'OR EXISTS(SELECT 1 FROM learning_event_roster r WHERE r.event_id=e.id AND r.student_id=?))AND NOT EXISTS(SELECT 1 FROM learning_event_attempts a WHERE a.event_id=e.id AND a.student_id=?AND a.first_attempt=1)UNION ALL SELECT 'result:'||id||':'||revision,'result' FROM results WHERE results_at<=?)SELECT count(*) unreadCount,coalesce(sum(kind='event'),0)newEvents,coalesce(sum(kind='result'),0)newResults FROM notices n WHERE NOT EXISTS(SELECT 1 FROM learning_notice_reads r WHERE r.student_id=?AND r.notice_key=n.notice_key)",(grade,now,sid,now,sid,sid,now,sid)).fetchone()
    return dict(zip(('unreadCount','newEvents','newResults'),row))


def notifications(db,session,read_keys=None,*,finalize_due=True):
    sid=session['student_id'];grade=api.grade_for_student(db,sid,session['birth_year']);now=api.stamp()
    from .learning_journey import finalize
    if finalize_due:
        for a in db.execute('SELECT * FROM learning_event_attempts WHERE student_id=? AND submitted_at IS NULL AND due_at<=?',(sid,now)).fetchall():finalize(db,a,True)
    rows=[]
    for e in db.execute("SELECT e.id,e.revision,e.title,e.opens_at FROM (SELECT id,revision,title,opens_at,kind,created_at FROM learning_events WHERE grade=? AND status='published' AND closes_at>? ORDER BY created_at DESC LIMIT 200)e WHERE (e.kind<>'graded' OR EXISTS(SELECT 1 FROM learning_event_roster r WHERE r.event_id=e.id AND r.student_id=?)) AND NOT EXISTS(SELECT 1 FROM learning_event_attempts a WHERE a.event_id=e.id AND a.student_id=? AND a.first_attempt=1) ORDER BY e.created_at DESC",(grade,now,sid,sid)):
        rows.append({'key':'event:'+e['id']+':'+str(e['revision']),'kind':'event','title':'Đề mới: '+e['title'],
                     'body':'Đang mở làm bài' if e['opens_at']<=now else 'Sắp mở làm bài','date':e['opens_at'],
                     'href':'/kiem-tra-ca-nhan/#event='+e['id'],'action':'Xem đề','eventId':e['id']})
    for a in db.execute('SELECT a.id,a.revision,a.earned,a.maximum,a.published_at,e.title,e.results_at FROM learning_event_attempts a JOIN learning_events e ON e.id=a.event_id WHERE a.student_id=? AND a.first_attempt=1 AND a.earned IS NOT NULL AND a.published_at<=? ORDER BY a.published_at DESC LIMIT 200',(sid,now)):
        if a['results_at']>now:continue
        rows.append({'key':'result:'+a['id']+':'+str(a['revision']),'kind':'result','title':'Đã có kết quả: '+a['title'],
                     'body':'Con đã được chấm '+str(round(a['earned']/a['maximum']*10,2))+'/10 điểm','date':a['published_at'],
                     'href':'/kiem-tra-ca-nhan/#attempt='+a['id'],'action':'Xem kết quả','attemptId':a['id']})
    allowed={r['key'] for r in rows}
    if read_keys is not None:
        if not isinstance(read_keys,list) or not 1<=len(read_keys)<=30 or any(not isinstance(k,str) or len(k)>150 for k in read_keys):raise api.APIError('Danh sách thông báo không hợp lệ.')
        if not set(read_keys)<=allowed:raise api.APIError('Thông báo không thuộc hồ sơ học sinh hoặc chưa được công bố.',403)
        for key in set(read_keys):db.execute('INSERT OR IGNORE INTO learning_notice_reads VALUES(?,?,?)',(sid,key,now))
    read={r[0] for r in db.execute('SELECT notice_key FROM learning_notice_reads WHERE student_id=?',(sid,))}
    for row in rows:row['unread']=row['key'] not in read
    rows.sort(key=lambda r:r['date'],reverse=True)
    rows.sort(key=lambda r:(not r['unread'],r['kind']!='result'))
    return {'rows':rows,'unreadCount':sum(r['unread'] for r in rows),
            'newEvents':sum(r['unread'] and r['kind']=='event' for r in rows),
            'newResults':sum(r['unread'] and r['kind']=='result' for r in rows)}
