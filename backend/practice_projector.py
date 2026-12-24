"""Practice-only projection. Reuse the wallet already read in this snapshot."""
from . import platform_api as api,family_accounts as family,learning_update as learning

def snapshot(db,session,catalogue,*,minimal=False):
    from .signup_trials import snapshot as signup_trial_snapshot,benefit_snapshot
    from .system_settings import settings
    from .boss_events import badges
    sid,aid=session['student_id'],session['account_id']
    current=db.execute('SELECT s.full_name,a.login_identifier,a.vip_expires_at,a.vip_plus_expires_at FROM students s JOIN accounts a ON a.id=s.account_id WHERE s.id=?',(sid,)).fetchone()
    preferences=db.execute('SELECT theme,last_lesson FROM learning_preferences WHERE student_id=?',(sid,)).fetchone()
    companion=db.execute('SELECT c.xp,m.name FROM student_companions c JOIN mascots m ON m.id=c.mascot_id WHERE student_id=?',(sid,)).fetchone()
    features=settings(db);membership=learning.membership(db,session)
    counts=dict(db.execute('SELECT category,count(*) FROM daily_usage WHERE student_id=? AND day=? GROUP BY category',(sid,api.now().astimezone(api.VN).date().isoformat())))
    unlimited=learning.unlimited_games();usage={key:{'used':counts.get(key,0),'limit':None if membership!='Free' or unlimited and key in ('human','bot') else features['free_limits'][key]} for key in learning.LIMITS}
    clocks={r['attempt_key']:r for r in db.execute("SELECT * FROM practice_sessions_v3 WHERE student_id=? AND provider='main'",(sid,))}
    from .practice_ai import history_states
    ai_history={} if minimal else history_states(db,sid,'main')
    exams={str(r['exam_id']):api.exam_list_item(db,r,clocks.get(str(r['exam_id'])),ai_history.get(str(r['exam_id']))) for r in db.execute('SELECT a.*,e.title,e.exam_code,e.grade_level,e.response_mode FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.student_id=? AND (a.status=\'in_progress\' OR a.id IN(SELECT id FROM exam_attempts WHERE student_id=? AND status=\'submitted\' ORDER BY id DESC LIMIT 100)) ORDER BY a.id DESC',(sid,-1 if minimal else sid))}
    completed={r['client_key']:{'date':r['first_completed_at'],'grade':r['grade_id']} for r in db.execute('SELECT l.client_key,l.grade_id,p.first_completed_at FROM lesson_progress p JOIN lessons l ON l.id=p.lesson_id WHERE p.student_id=? AND l.client_key IS NOT NULL',(sid,))}
    remaining=catalogue['balances']['mascot']['remaining'];owned=catalogue['unlockedMascots'];boss=badges(db,sid)
    theme=preferences['theme'] if preferences else api.DEFAULT_THEME
    account={'id':aid,'login':current['login_identifier'],'membership':membership,'signupTrial':signup_trial_snapshot(db,sid),'signupBenefit':benefit_snapshot(db,sid),'vipExpiresAt':current['vip_expires_at'],'vipPlusExpiresAt':current['vip_plus_expires_at'],'companionChangesRemaining':remaining,'unlockedMascots':owned,'bossBadges':boss,'classes':[],'usage':usage}
    if isinstance(session,dict) and session.get('family_scope')=='child':
        from .zoom_classroom import unread_summary
        account.update(notifications=[],notificationUnreadCount=0,notificationTotal=0,classroomUnread=unread_summary(db,session))
    else:
        from .notifications import inbox
        from .zoom_classroom import unread_summary
        page=inbox(db,aid);account.update(notifications=page['rows'],notificationUnreadCount=page['unreadCount'],notificationTotal=page['total'],classroomUnread=unread_summary(db,session))
    if membership=='SVip':account['classes']=[dict(r) for r in db.execute("SELECT c.id,c.name,c.meeting_ref,t.full_name teacher FROM class_enrollments e JOIN online_classes c ON c.id=e.class_id JOIN teachers t ON t.id=c.teacher_id WHERE e.student_id=? AND e.left_at IS NULL AND c.status='active'",(sid,))]
    data={'authenticated':True,'csrf':session['csrf_token'],'features':features,'arenaDiscipline':api.arena_discipline(db,sid),'name':api.safe_nickname(current['full_name']),'account':account,'personalSummary':None,'lessons':[],
          'questionBankReady':None if minimal else bool(db.execute("SELECT 1 FROM questions q JOIN question_versions v ON v.question_id=q.id JOIN topics t ON t.id=q.topic_id WHERE q.grade_id=? AND v.status='published' AND t.client_key IS NOT NULL LIMIT 1",(catalogue['sgk']['grade'],)).fetchone()),
          'state':{'birthYear':session['public_birth_year'] if 'public_birth_year' in session.keys() else session['birth_year'],'companionChangesRemaining':remaining,'unlockedMascots':owned,'bossBadges':boss,'grade':catalogue['sgk']['grade'],'week':api.academic()[1],'mascot':api.mascot_code(companion['name'] if companion else None),'points':companion['xp'] if companion else 0,'theme':theme if theme in api.LEARNING_THEMES else api.DEFAULT_THEME,'completed':completed,'exams':exams,'battles':{},'activity':{},'lastLesson':preferences['last_lesson'] if preferences else '','activeExam':next((key for key,item in exams.items() if not item.get('submittedAt')),'')}}
    return family.learning_payload(session,data)
