"""Disposable owner/root history, with durable bounded capture and recovery.

Authoritative attempts/jobs are never written here. A score refresh only renders
the existing local score DTO; it cannot enqueue jobs or call an AI provider.
"""
import json,re,time
from . import platform_api as api
from .schema_capabilities import schema_probe

VERSION=2
SOURCES=frozenset(('exam_attempts','school_exam_attempts','practice_ai_jobs','study_retakes',
 'school_exam_retakes_v1','exam_answers','exam_draft_answers','exam_items','exams',
 'practice_essay_drafts','practice_essay_attachments','school_exam_attachments',
 'school_paper_versions','question_versions','local_lesson_pins','local_lesson_versions',
 'accounts','students','access_entitlements','child_referral_periods',
 'family_referral_rewards_v4','family_signup_trials_v1','entitlement_spends_v1',
 'entitlement_issues_v1','signup_trial_issues_v1','question_withdrawals_v1'))

def observes(sql):
    target=re.match(r'(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)\s+["`\[]?(\w+)',sql.lstrip(),re.I)
    return bool(target and target[1].lower()in SOURCES)

def available(db):
    return bool(schema_probe(db,'practice_history_work_v2').fetchone())

def policy_edge(db,sid):
    now=api.stamp()
    # Scalar subqueries avoid compound-SELECT limits of hosted SQLite. Each
    # source still contributes its earliest future edge; old/past edges must
    # not hide a later boundary from the same source.
    return db.execute('''SELECT MIN(value) FROM json_each(json_array(
      (SELECT a.vip_expires_at FROM students s JOIN accounts a ON a.id=s.account_id WHERE s.id=?),
      (SELECT a.vip_plus_expires_at FROM students s JOIN accounts a ON a.id=s.account_id WHERE s.id=?),
      (SELECT MIN(e.starts_at)FROM students s JOIN access_entitlements e ON e.account_id=s.account_id WHERE s.id=?AND e.starts_at>?),
      (SELECT MIN(e.ends_at)FROM students s JOIN access_entitlements e ON e.account_id=s.account_id WHERE s.id=?AND e.ends_at>?),
      (SELECT MIN(p.starts_at)FROM students s JOIN child_referral_periods p ON p.account_id=s.account_id WHERE s.id=?AND p.starts_at>?),
      (SELECT MIN(p.ends_at)FROM students s JOIN child_referral_periods p ON p.account_id=s.account_id WHERE s.id=?AND p.ends_at>?),
      (SELECT MIN(starts_at)FROM family_referral_rewards_v4 WHERE student_id=?AND revoked_at IS NULL AND starts_at>?),
      (SELECT MIN(ends_at)FROM family_referral_rewards_v4 WHERE student_id=?AND revoked_at IS NULL AND ends_at>?),
      (SELECT MIN(starts_at)FROM family_signup_trials_v1 WHERE student_id=?AND starts_at>?),
      (SELECT MIN(ends_at)FROM family_signup_trials_v1 WHERE student_id=?AND ends_at>?)
    ))WHERE value>?''',(sid,sid,*([sid,now]*8),now)).fetchone()[0]

def capture_batch(db,limit=64):
    """Installed triggers precede this keyset scan; never overwrite newer capture."""
    state=db.execute('SELECT * FROM practice_history_work_v2 WHERE id=1').fetchone()
    if state['phase']==2:return False
    main=state['phase']==0
    table='exam_attempts'if main else'school_exam_attempts'
    key='id'if main else'rowid'
    cursor='main_cursor'if main else'school_cursor'
    rows=db.execute(f'SELECT {key} AS sequence,id FROM {table} WHERE {key}>? ORDER BY {key} LIMIT ?',(state[cursor],limit)).fetchall()
    for row in rows:
        if main:
            sql="""SELECT a.student_id,'main',CAST(a.id AS TEXT),CAST(COALESCE(r.root_exam_id,a.exam_id)AS TEXT),CAST(a.exam_id AS TEXT),a.id
              FROM exam_attempts a LEFT JOIN study_retakes r ON r.exam_id=a.exam_id AND r.student_id=a.student_id WHERE a.id=?"""
        else:
            sql="""SELECT a.student_id,'school',a.id,COALESCE(r.root_id,a.id),a.id,a.rowid
              FROM school_exam_attempts a LEFT JOIN school_exam_retakes_v1 r ON r.attempt_id=a.id AND r.student_id=a.student_id WHERE a.id=?"""
        db.execute('INSERT INTO practice_history_sources_v2 '+sql+' ON CONFLICT(provider,attempt_key)DO NOTHING',(row['id'],))
    if rows:db.execute(f'UPDATE practice_history_work_v2 SET {cursor}=? WHERE id=1',(rows[-1]['sequence'],))
    if len(rows)<limit:db.execute('UPDATE practice_history_work_v2 SET phase=phase+1 WHERE id=1')
    return True

def refresh(db,sid,provider,root):
    """Select the latest integer sequence BEFORE choosing pending/completed."""
    head=db.execute('''SELECT * FROM practice_history_sources_v2
      WHERE student_id=? AND provider=? AND root_key=? ORDER BY sequence DESC LIMIT 1''',(sid,provider,root)).fetchone()
    if not head:
        db.execute('DELETE FROM practice_history_index_v2 WHERE student_id=?AND provider=?AND root_key=?',(sid,provider,root))
    else:
        aid=head['attempt_key']
        if provider=='main':
            row=db.execute('''SELECT CAST(a.exam_id AS TEXT)id,'main'provider,e.title,a.id attemptId,
              a.submitted_at submittedAt,a.started_at startedAt,a.status,
              CASE WHEN a.total_points>0 THEN 10.0*a.earned_points/a.total_points ELSE NULL END score,
              COALESCE(a.submitted_at,a.started_at)time,printf('%020d',a.id)tie,
              COALESCE(a.submitted_at,'')||':'||COALESCE(a.earned_points,'')||':'||COALESCE(a.total_points,'')revision
              FROM exam_attempts a JOIN exams e ON e.id=a.exam_id WHERE a.id=?AND a.student_id=?''',(aid,sid)).fetchone()
        else:
            row=db.execute('''SELECT a.id,'school'provider,json_extract(a.snapshot,'$.title')title,a.id attemptId,
              a.submitted_at submittedAt,a.created_at startedAt,NULL score,
              COALESCE(a.submitted_at,a.created_at)time,printf('%020d',a.rowid)tie,
              CAST(a.revision AS TEXT)||':school-matrix-20261221-v2'revision,json_extract(a.snapshot,'$.kind')paperKind FROM school_exam_attempts a WHERE a.id=?AND a.student_id=?''',(aid,sid)).fetchone()
        if row is None:raise RuntimeError('History capture points to missing owned attempt')
        done=bool(row['submittedAt']);score=None;perfect=False;jobs=[]
        # Capture the next boundary before rendering. If time crosses it while
        # rendering, the stored head remains due instead of losing that edge.
        edge=policy_edge(db,sid)if done and provider=='school'and row['paperKind']=='official'else None
        if done:
            jobs=db.execute('SELECT id,state,generation,updated_at FROM practice_ai_jobs WHERE student_id=?AND provider=?AND attempt_id=? ORDER BY id',(sid,provider,aid)).fetchall()
            from .history_projection import _score
            # Source capture includes more than a job timestamp. Reuse no stale
            # score cache after a changed rubric/result/answer/policy edge.
            score,perfect=_score(db,sid,row,{},jobs)
        db.execute('''INSERT INTO practice_history_index_v2 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(student_id,provider,root_key)DO UPDATE SET
          attempt_key=excluded.attempt_key,display_exam_id=excluded.display_exam_id,title=excluded.title,
          completed=excluded.completed,submitted_at=excluded.submitted_at,started_at=excluded.started_at,
          score=excluded.score,priority=excluded.priority,sort_time=excluded.sort_time,tie=excluded.tie,
          source_revision=excluded.source_revision,jobs_revision=excluded.jobs_revision,
          projection_version=excluded.projection_version,policy_due_at=excluded.policy_due_at''',
          (sid,provider,root,aid,row['id'],row['title'],int(done),row['submittedAt'],row['startedAt'],score,int(perfect),row['time'],row['tie'],row['revision'],api.packed([list(j)for j in jobs]),VERSION,edge))
    db.execute('DELETE FROM practice_history_dirty_v2 WHERE student_id=?AND provider=?AND root_key=?',(sid,provider,root))
    # Seal generation also covers a time-driven score change without a source
    # write (for example membership expiry during release parity).
    db.execute('UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1')

def _atomic(db,callback):
    raw=getattr(db,'raw_connection',db);atomic=getattr(raw,'atomic',None)
    if callable(atomic):return atomic(callback)
    db.execute('SAVEPOINT history_projection_v2')
    try:result=callback()
    except BaseException:
        db.execute('ROLLBACK TO history_projection_v2');db.execute('RELEASE history_projection_v2');raise
    db.execute('RELEASE history_projection_v2');return result

def _control_flow(error):
    return type(error).__name__ in ('NeedsTransaction','NeedsExternal','CommitBoundary','CommitRejection')

def flush(db,limit=4,sid=None,since=None):
    args=()if sid is None else(sid,)
    where=''if sid is None else'WHERE student_id=?'
    if since is not None:
        where+=(' AND 'if where else'WHERE ')+'ticket>?';args=(*args,since)
    rows=db.execute('SELECT student_id,provider,root_key FROM practice_history_dirty_v2 '+where+' ORDER BY ticket,student_id,provider,root_key LIMIT ?',(*args,limit)).fetchall()
    remaining=limit-len(rows)
    if remaining and since is None:
        rows+=db.execute('SELECT student_id,provider,root_key FROM practice_history_index_v2 WHERE policy_due_at<=?'+(' AND student_id=?'if sid is not None else'')+' ORDER BY policy_due_at LIMIT ?',(api.stamp(),*args,remaining)).fetchall()
    failed=0
    for row in rows:
        try:_atomic(db,lambda:refresh(db,*row))
        except Exception as error:
            if _control_flow(error):raise
            # A bad snapshot must not starve another owner's pending history.
            # Retain the exact root, rotate it behind other work, and back off.
            import logging
            logging.error('History root deferred: %s',type(error).__name__)
            db.execute('UPDATE practice_history_work_v2 SET capture_revision=capture_revision+1 WHERE id=1')
            db.execute('''INSERT INTO practice_history_dirty_v2(student_id,provider,root_key,ticket)
              VALUES(?,?,?,(SELECT capture_revision FROM practice_history_work_v2 WHERE id=1))
              ON CONFLICT(student_id,provider,root_key)DO UPDATE SET ticket=excluded.ticket''',tuple(row))
            failed+=1
    return failed

def flush_transaction(db,*,since,limit=2):
    """A derived refresh failure never rolls back the pupil's authoritative work."""
    def run():return flush(db,limit=limit,since=since)
    try:
        return not _atomic(db,run)
    except Exception as error:
        # StorageDatabase uses exceptions to replay outside a read snapshot.
        if _control_flow(error):raise
        import logging
        logging.error('History refresh deferred: %s',type(error).__name__)
        return False

def tick(db,limit=4):
    if not available(db):return
    capture_batch(db)
    failures=flush(db,limit)
    work=db.execute('SELECT phase FROM practice_history_work_v2 WHERE id=1').fetchone()
    pending=work[0]!=2 or db.execute('SELECT 1 FROM practice_history_dirty_v2 LIMIT 1').fetchone()is not None
    edge=db.execute('SELECT MIN(policy_due_at) FROM practice_history_index_v2 WHERE policy_due_at IS NOT NULL').fetchone()[0]
    due=int(time.time()*1000)+(10000 if failures else 1000)if pending else int(__import__('datetime').datetime.fromisoformat(edge.replace('Z','+00:00')).timestamp()*1000)if edge else None
    db.execute('UPDATE practice_history_work_v2 SET next_due_ms=?,ready=CASE WHEN ready=1 THEN 1 ELSE ? END WHERE id=1',(due,int(not pending)))
    return {'failures':failures,'pending':pending}

def usable(db,sid):
    if not available(db):return False
    state=db.execute('''SELECT ready,enabled,
      NOT EXISTS(SELECT 1 FROM practice_history_dirty_v2 WHERE student_id=?)clean,
      NOT EXISTS(SELECT 1 FROM practice_history_index_v2 WHERE student_id=?AND policy_due_at<=?)current
      FROM practice_history_work_v2 WHERE id=1''',(sid,sid,api.stamp())).fetchone()
    return bool(state and state['ready']and state['enabled']and state['clean']and state['current'])

def stale_attempts(db,sid):
    """Fallback must not trust an old signature after a same-timestamp AI edit."""
    if not available(db):return []
    return [(r[0],('attempt:'+r[1])if r[0]=='main'else r[1])for r in db.execute('''
      SELECT s.provider,s.attempt_key FROM practice_history_dirty_v2 d
      JOIN practice_history_sources_v2 s ON s.student_id=d.student_id AND s.provider=d.provider AND s.root_key=d.root_key
      WHERE d.student_id=? AND s.sequence=(SELECT MAX(x.sequence)FROM practice_history_sources_v2 x
        WHERE x.student_id=d.student_id AND x.provider=d.provider AND x.root_key=d.root_key)
      UNION SELECT provider,attempt_key FROM practice_history_index_v2
      WHERE student_id=?AND policy_due_at<=?''',(sid,sid,api.stamp()))]

def page_rows(db,sid,done,cursor,*,recent=False,limit=12):
    # Separate priority branches preserve the composite index's order and avoid
    # scanning skipped cursor pages through an OR predicate.
    result=[];priorities=(0,1)if done else(0,)
    for priority in priorities:
        if cursor and not recent and priority<cursor[0]:continue
        condition='';args=[sid,int(done),priority]
        if cursor and (recent or priority==cursor[0]):
            condition=' AND(sort_time,provider,tie)<(?,?,?)';args.extend(cursor[1:])
        args.append(limit+1 if recent else limit+1-len(result))
        result.extend(dict(r)for r in db.execute('''SELECT display_exam_id id,provider,title,
          CASE WHEN provider='main'THEN CAST(attempt_key AS INTEGER)ELSE attempt_key END attemptId,
          submitted_at submittedAt,started_at startedAt,score,sort_time time,tie,source_revision revision,
          priority perfect,priority,completed submitted FROM practice_history_index_v2
          WHERE student_id=?AND completed=?AND priority=?'''+condition+' ORDER BY sort_time DESC,provider DESC,tie DESC LIMIT ?',args))
        if not recent and len(result)==limit+1:break
    if recent:result.sort(key=lambda row:(row['time'],row['provider'],row['tie']),reverse=True)
    for r in result:r['perfect']=bool(r['perfect']);r['submitted']=bool(r['submitted'])
    return result[:limit],len(result)>limit

def start_worker(path,*,frozen=lambda:False):
    from .background_workers import selected, start_history
    if selected(path):return start_history(path, frozen)
    import threading,logging
    stop=threading.Event()
    def loop():
        while not stop.wait(5):
            if frozen():continue
            try:
                with api.connect(path,True)as db:
                    if available(db):
                        due=db.execute('SELECT next_due_ms FROM practice_history_work_v2 WHERE id=1').fetchone()[0]
                        if due is not None and due<=int(time.time()*1000):tick(db)
            except Exception:logging.exception('History projection preparation failed')
    worker=threading.Thread(target=loop,name='history-projection',daemon=True);worker.start()
    return worker,stop
