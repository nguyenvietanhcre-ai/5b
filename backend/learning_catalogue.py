"""Explicit import of existing editorial classifications, never sample questions."""
from pathlib import Path
import hashlib,json,sys
from . import platform_api as api
from .learning_identity import digest,normalized_prompt


def bootstrap(path):
    home=Path(__file__).resolve().parent
    payload=json.loads((home/'learning-skill-catalogue.json').read_text(encoding='utf-8'))
    assert hashlib.sha256((home/'school-exam-data/catalogue-all.json').read_bytes()).hexdigest()==payload['sourceSha256'],'Editorial metadata source changed'
    with api.connect(Path(path),True) as db:
        for s in payload['skills']:
            db.execute('INSERT OR IGNORE INTO learning_skills VALUES(?,?,?,?,?,?,?,?,?)',(s['id'],s['title'],s['grade'],'[]','',3,80,1,api.stamp()))
        count=0
        for q in payload['questions']:
            source=db.execute('SELECT prompt_json FROM school_question_versions WHERE id=?',(q['sourceKey'][7:],)).fetchone()
            if not source:raise ValueError('Mapped source question missing')
            canonical='school-content:'+digest(normalized_prompt(source[0]))
            db.execute('INSERT OR IGNORE INTO learning_question_tags VALUES(?,?,?,?,?,?,?)',(q['sourceKey'],canonical,api.packed(q['skills']),'','',None,api.stamp()));count+=1
    return {'skills':len(payload['skills']),'mappedPositions':count,'review':payload['review']}

if __name__=='__main__':print(json.dumps(bootstrap(sys.argv[1]),ensure_ascii=False))
