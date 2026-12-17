"""Explicit append-only Free lesson exercises, excluded from games and sale pools."""
from .schema_capabilities import schema_probe
import argparse,hashlib,json
from pathlib import Path
from . import platform_api as api

def exists(db):return bool(schema_probe(db,'sgk_lesson_supplements_v1').fetchone())

def info(db,identity):
    return db.execute('SELECT * FROM sgk_lesson_supplements_v1 WHERE version_id=?',(identity,)).fetchone() if exists(db) else None

def versions(db,grade,lesson):
    if not exists(db):return []
    from .sgk_free_bank import allowed
    ids=[r[0]for r in db.execute('SELECT version_id FROM sgk_lesson_supplements_v1 WHERE grade=? AND lesson_key=? ORDER BY content_key',(grade,lesson))]
    from .question_source_batch import SourceBatch
    source=SourceBatch(db,ids)if ids and db.in_transaction else db
    return[vid for vid in ids if allowed(source,vid,purpose='self-study')]

def import_pack(database,path,expected):
    from .database import initialize
    from .sgk_free_bank import packed,math_blocks,content_pin
    from .question_access import version
    from .lesson_library import validate_svg,validate_document
    raw=Path(path).read_bytes();sha=hashlib.sha256(raw).hexdigest()
    if sha!=expected:raise ValueError('Supplement package hash changed')
    pack=json.loads(raw)
    if pack.get('authorization')!='user-confirmed-localhost' or pack.get('teacherReview')!='pending':raise ValueError('Explicit local authorization required')
    media={key:validate_svg(a['text'].encode()) for key,a in pack['assets'].items()}
    if any(hashlib.sha256(raw).hexdigest()!=key for key,raw in media.items()):raise ValueError('Supplement diagram pin mismatch')
    seen=set()
    for q in pack['questions']:
        if q['id'] in seen or not q['id'].startswith('sgk-supp-') or q['access']!='free' or q['responseMode']!='choice':raise ValueError('Invalid supplement identity or scope')
        seen.add(q['id'])
        if len(q['options'])!=4 or len(set(q['options']))!=4 or q['answer'] not in q['options'] or set(q['choiceRationales'])!=set(q['options']):raise ValueError('Invalid options/rationales')
        validate_document(q['lesson'],media)
        if q['lesson']['grade']!=q['grade'] or q['lesson']['source']['lessonKey']!=q['lessonKey']:raise ValueError('Lesson provenance mismatch')
    initialize(Path(database))
    with api.connect(Path(database),True) as db:
        old=db.execute('SELECT sha256 FROM sgk_lesson_supplement_batches_v1 WHERE batch_key=?',(pack['batchKey'],)).fetchone()
        if old:
            if old[0]!=sha:raise ValueError('Immutable supplement batch conflict')
            return {'alreadyImported':True,'questions':len(seen)}
        if not db.execute('SELECT 1 FROM sgk_free_batches WHERE active=1').fetchone():raise ValueError('Existing SGK bank required')
        db.execute('INSERT INTO sgk_lesson_supplement_batches_v1 VALUES(?,?,?,?,?)',(pack['batchKey'],sha,pack['authorization'],'pending',api.stamp()))
        for key,a in pack['assets'].items():
            db.execute('INSERT OR IGNORE INTO sgk_free_assets VALUES(?,?,?,?,?,?,?)',(key,'image/svg+xml',media[key],a['alt'],a['width'],a['height'],packed(a.get('scene',{}))))
        for q in pack['questions']:
            target=db.execute('SELECT grade_id,presentation_json FROM lessons WHERE client_key=?',(q['lessonKey'],)).fetchone()
            if not target or target[0]!=q['grade'] or json.loads(target[1]).get('learningTrack')!='sgk':raise ValueError('Unknown exact SGK lesson')
            topic=db.execute('SELECT id FROM topics WHERE grade_id=? AND client_key=?',(q['grade'],q['topicKey'])).fetchone()
            if not topic:raise ValueError('Unknown grade/topic')
            if db.execute('SELECT 1 FROM questions WHERE question_code=?',(q['id'],)).fetchone():raise ValueError('Existing question identity')
            qid=db.execute('INSERT INTO questions(grade_id,topic_id,question_code) VALUES(?,?,?)',(q['grade'],topic[0],q['id'])).lastrowid
            rule={'answer':q['answer'],'answerKind':'text','responseType':'choice','choiceRationales':q['choiceRationales']}
            vid=db.execute('INSERT INTO question_versions(question_id,revision,difficulty,curriculum_week,prompt_json,grading_rule_json,solution_steps_json,hints_json,status,options_json) VALUES(?,1,1,35,?,?,?,?,?,?)',(qid,packed(math_blocks(q['stem'])),packed(rule),packed(math_blocks(q['summary'])),'[]','published',packed(q['options']))).lastrowid
            meta=packed(q)
            db.execute('INSERT INTO sgk_lesson_supplements_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?)',(q['id'],vid,q['grade'],q['topicKey'],0,'ready',content_pin(version(db,vid),meta,q['imageSha']),meta,q['imageSha'],q['lessonKey'],pack['batchKey']))
        if db.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('Supplement foreign key failure')
    return {'newFreeLessonQuestions':len(seen),'diagrams':len(media),'teacherReview':'pending'}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('package');p.add_argument('--database',required=True);p.add_argument('--expected-sha256',required=True);a=p.parse_args();print(json.dumps(import_pack(a.database,a.package,a.expected_sha256)))
