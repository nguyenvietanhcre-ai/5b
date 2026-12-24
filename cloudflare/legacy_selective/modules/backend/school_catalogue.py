"""Private, immutable SQL catalogue for school paper/question revisions."""
import hashlib,json
from pathlib import Path
from . import platform_api as api
D=Path(__file__).with_name('school-exam-data')
def initialize(db):
    packs=json.loads((D/'catalogue-all.json').read_text(encoding='utf-8'))
    for p in packs:
        identity=p['id']+'-r'+str(p['catalogueRevision']);digest=hashlib.sha256(api.packed(p).encode()).hexdigest()
        old=db.execute('SELECT payload_sha256 FROM school_paper_versions WHERE id=?',(identity,)).fetchone()
        if old:
            if old[0]!=digest:raise ValueError('School catalogue revision conflict: create a new revision')
            continue
        metadata={k:v for k,v in p.items() if k!='questions'}
        db.execute('INSERT INTO school_paper_versions VALUES (?,?,?,?,?,?,?,?)',(identity,p['id'],p['catalogueRevision'],p['kind'],p['school'],p['year'],api.packed(metadata),digest))
        for position,q in enumerate(p['questions'],1):
            mode=q['responseMode'];options=q.get('options',[])
            if mode=='choice' and (len(set(options))!=4 or q['grading']['mode']!='manual' and q['grading']['expected'] not in options):raise ValueError('Invalid school choices')
            solution={k:q.get(k) for k in ('answer','method','steps','check','rationales','status','unit')}
            values=(q['id'],q['revision'],q['label'],api.packed(q['prompt']),mode,api.packed(options),api.packed(q['grading']),api.packed(solution),api.packed(q['source']))
            previous=db.execute('SELECT * FROM school_question_versions WHERE id=?',(q['id'],)).fetchone()
            if previous is not None:
                if tuple(previous)!=values:raise ValueError('School question revision conflict: create a new revision')
            else:db.execute('INSERT INTO school_question_versions VALUES (?,?,?,?,?,?,?,?,?)',values)
            db.execute('INSERT INTO school_paper_items VALUES (?,?,?)',(identity,position,q['id']))
def load(db):
    # The old catalogue already returns every latest paper, including questions.
    # Keep that DTO and ordering; batch only its immutable item/version reads.
    rows=list(db.execute('SELECT * FROM school_paper_versions p WHERE revision=(SELECT max(revision) FROM school_paper_versions WHERE paper_key=p.paper_key) ORDER BY paper_key'))
    result=[];by_version={}
    for row in rows:
        p=json.loads(row['payload_json']);p['paperVersionId']=row['id'];p['questions']=[]
        result.append(p);by_version[row['id']]=p
    # IN materialization adds physical engine reads on this Workerd version.
    # At most five point terms keep the existing primary-key access path.
    for offset in range(0,len(rows),5):
        ids=tuple(row['id'] for row in rows[offset:offset+5])
        term='SELECT q.*,i.paper_version_id f15_paper_version,i.position f15_position FROM school_paper_items i JOIN school_question_versions q ON q.id=i.question_version_id WHERE i.paper_version_id=?'
        sql=' UNION ALL '.join(term for unused in ids)
        for q in db.execute(sql,ids):
            prompt=json.loads(q['prompt_json']);value=json.loads(q['solution_json'])
            value.update(id=q['id'],revision=q['revision'],label=q['label'],prompt=prompt,problem='\n'.join(b['text'] for b in prompt),responseMode=q['response_mode'],options=json.loads(q['options_json']),grading=json.loads(q['grading_json']),source=json.loads(q['source_json']))
            by_version[q['f15_paper_version']]['questions'].append((q['f15_position'],value))
    # Preserve the old per-paper ORDER BY position explicitly. Tests compare
    # untouched full DTOs; this ordering is part of the production algorithm.
    for paper in result:paper['questions']=[value for position,value in sorted(paper['questions'],key=lambda item:item[0])]
    return result
