"""Explicit catalogue namespaces and breadth-first practice allocation."""
import json,re,secrets
from pathlib import Path
from functools import lru_cache

@lru_cache(maxsize=5)
def groups(grade):
    return [g for g in json.loads(Path(__file__).with_name('practice-topic-groups.json').read_text(encoding='utf-8')) if g['grade']==grade]

def normalize(grade,topic):
    if topic.startswith('group:'):
        code=topic[6:];g=next((g for g in groups(grade)if g['code']==code),None)
        if not g:return None
        return 'group',code,g['title']
    if topic.startswith('native:'):
        code=topic[7:]
        from .cdnc_bank import TOPIC_TITLES
        if grade==5 and code in TOPIC_TITLES:return 'native',code,TOPIC_TITLES[code]
        if grade in(1,2,3,4)and re.fullmatch('L'+str(grade)+r'_CD\d{2}_D\d{2}',code):return 'native',code,''
        return None
    return 'legacy',topic,''

def matches(grade,topic,code):
    item=normalize(grade,topic)
    if item is None:return False
    kind,key,_=item
    if kind=='group':return code.startswith(key+('_'if grade==5 else '_D'))
    # Historical CD01_04 means primes in the source, fractions in the dictionary.
    # Only the explicit source namespace or the broad number group can select it.
    return (kind=='native'or key!='CD01_04')and(not key or code==key)

def group_key(grade,code):
    return next(('group:'+g['code']for g in groups(grade)if matches(grade,'group:'+g['code'],code)),'')

def choose(db,versions,count):
    if not versions:return []
    rows={r[0]:(r[1],r[2])for r in db.execute('SELECT m.version_id,t.client_key,m.practice_level FROM json_each(?) selected JOIN member_bank_levels_v1 m ON m.version_id=selected.value JOIN question_versions v ON v.id=m.version_id JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id',(json.dumps(list(versions)),))}
    from .learning_identity import keys_many
    identity=keys_many(db,versions);rng=secrets.SystemRandom();buckets={}
    for vid in versions:
        topic,level=rows.get(vid,('', ''))
        buckets.setdefault((topic,level),[]).append(vid)
    for bucket in buckets.values():rng.shuffle(bucket)
    topics=sorted({k[0]for k in buckets});levels=[x for x in ('0','+1','+2','+3','+3+','')if any(k[1]==x for k in buckets)]
    selected=[];seen=set()
    while len(selected)<count:
        before=len(selected)
        for level in levels:
            for topic in topics:
                bucket=buckets.get((topic,level),[])
                while bucket:
                    vid=bucket.pop();keys=identity.get(vid,set())
                    if keys and not keys&seen:
                        selected.append(vid);seen.update(keys);break
                if len(selected)==count:return selected
        if len(selected)==before:break
    return selected
