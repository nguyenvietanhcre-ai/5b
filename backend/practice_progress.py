"""Owned continuation cursors, committed with the paper and its wallet debit."""
import bisect,secrets
from . import platform_api as api
from .practice_topics import group_key,choose

LEVELS=('0','+1','+2','+3','+3+','')

def _order(slot):
    level,topic=slot
    return (LEVELS.index(level)if level in LEVELS else len(LEVELS),topic)

def _group(grade,topic):return group_key(grade,topic)or'topic:'+topic

def _history(db,sid,grade,kind,wanted):
    """Bootstrap from committed broad exports, never from a retake/follow-up."""
    sql="""SELECT i.exam_id,t.client_key topic,COALESCE(m.practice_level,'') level,issues.scope
      FROM (SELECT CAST(json_extract(payload_json,'$.examId')AS INTEGER)exam_id,
                   COALESCE(json_extract(payload_json,'$.topic'),'')scope
              FROM entitlement_issues_v1 WHERE student_id=?AND kind=?
            UNION ALL
            SELECT exam_id,COALESCE(json_extract(criteria_json,'$.topic'),'')scope
              FROM signup_trial_issues_v1 WHERE student_id=?AND kind=?)issues
      JOIN exam_items i ON i.exam_id=issues.exam_id
      JOIN question_versions v ON v.id=i.question_version_id
      JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id
      LEFT JOIN member_bank_levels_v1 m ON m.version_id=v.id
      WHERE q.grade_id=?AND(issues.scope=''OR issues.scope LIKE 'group:%')
      ORDER BY i.exam_id DESC,i.position DESC"""
    result={}
    for row in db.execute(sql,(sid,kind,sid,kind,grade)):
        topic=row['topic']or'';key=_group(grade,topic)
        if key in wanted and key not in result:result[key]={'level':row['level'],'topic':topic,'exam':row['exam_id']}
        if '*'in wanted and '*'not in result and not row['scope']:result['*']={'level':'','topic':key,'exam':row['exam_id']}
        if wanted<=result.keys():break
    return result

def select(db,sid,grade,kind,topic,versions,count):
    """Return immutable preparation; no progress write occurs on a preview/read."""
    if topic and not topic.startswith('group:'):return choose(db,versions,count),None
    if not versions:return [],None
    rows=db.execute('SELECT v.id,COALESCE(t.client_key,\'\')topic,COALESCE(m.practice_level,\'\')level FROM question_versions v JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id LEFT JOIN member_bank_levels_v1 m ON m.version_id=v.id WHERE q.grade_id=?AND v.id IN('+','.join('?'for _ in versions)+')',[grade,*versions]).fetchall()
    buckets={}
    for row in rows:buckets.setdefault(_group(grade,row['topic']),{}).setdefault((row['level'],row['topic']),[]).append(row['id'])
    scopes=set(buckets)
    if not topic:scopes.add('*')
    stored={r['group_key']:dict(r)for r in db.execute('SELECT *FROM practice_topic_progress_v1 WHERE student_id=?AND grade=?AND kind=?',(sid,grade,kind))if r['group_key']in scopes}
    missing=scopes-stored.keys();previous=_history(db,sid,grade,kind,missing)if missing else{}
    before={key:stored[key]['revision']if key in stored else None for key in sorted(scopes)}
    after={key:({'level':stored[key]['last_level'],'topic':stored[key]['last_topic'],'exam':stored[key]['last_exam_id']}if key in stored else previous.get(key,{'level':'','topic':'','exam':None})).copy()for key in scopes}
    from .learning_identity import keys_many
    identities=keys_many(db,versions);seen=set();selected=[];touched=set();rng=secrets.SystemRandom()
    for group in buckets.values():
        for values in group.values():rng.shuffle(values)
    keys=sorted(buckets)
    # The all-topics selector has its own group rotation; each group keeps its
    # own type/level cursor shared with an explicit selection of that group.
    while len(selected)<count:
        pivot=bisect.bisect_right(keys,after['*']['topic'])if not topic else 0
        order=keys[pivot:]+keys[:pivot];found=False
        for key in order:
            slots=sorted(buckets[key],key=_order);last=after[key]
            start=bisect.bisect_right([_order(s)for s in slots],_order((last['level'],last['topic'])))if last['topic']else 0
            for slot in slots[start:]+slots[:start]:
                values=buckets[key][slot]
                while values:
                    vid=values.pop();identity=identities.get(vid,set())
                    if not identity or identity&seen:continue
                    selected.append(vid);seen.update(identity);after[key].update(level=slot[0],topic=slot[1]);touched.add(key)
                    if not topic:after['*'].update(level='',topic=key);touched.add('*')
                    found=True;break
                if found:break
            if found:break
        if not found:break
    return selected,{'before':before,'after':after,'touched':sorted(touched)}

def validate(db,sid,grade,kind,plan):
    if plan is None:return
    current=dict(db.execute('SELECT group_key,revision FROM practice_topic_progress_v1 WHERE student_id=?AND grade=?AND kind=?',(sid,grade,kind)))
    if any(current.get(key)!=revision for key,revision in plan['before'].items()):
        from .staged_exports import PreparationChanged
        raise PreparationChanged()

def commit(db,sid,grade,kind,plan,exam_id):
    if plan is None:return
    if not db.in_transaction:raise RuntimeError('Continuation requires the paper transaction')
    validate(db,sid,grade,kind,plan)
    for key,value in plan['after'].items():
        changed=key in plan['touched'];prior=plan['before'][key]
        if prior is not None and not changed:continue
        revision=(prior or 0)+int(changed)
        db.execute('INSERT INTO practice_topic_progress_v1 VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(student_id,grade,kind,group_key)DO UPDATE SET last_level=excluded.last_level,last_topic=excluded.last_topic,last_exam_id=excluded.last_exam_id,revision=excluded.revision',(sid,grade,kind,key,value['level'],value['topic'],exam_id if changed else value['exam'],revision))
