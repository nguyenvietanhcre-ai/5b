"""Private, immutable SQL catalogue for school paper/question revisions."""
from .schema_capabilities import schema_probe
import hashlib,json
from pathlib import Path
from . import platform_api as api
D=Path(__file__).with_name('school-exam-data')
def initialize(db):
    packs=json.loads((D/'catalogue-all.json').read_text(encoding='utf-8'))
    for p in packs:
        if type(p.get('source',{}).get('originalQuestionCount')) is int:
            expected=p['source']['originalQuestionCount']
            if len(p['questions'])!=expected:raise ValueError('School paper must preserve every source question')
            positions=p['source'].get('expectedSourcePositions')
            if positions is not None and [q['source'].get('position') for q in p['questions']]!=positions:raise ValueError('School source question order mismatch')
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
    blocked=set()
    if schema_probe(db,'question_withdrawals_v1').fetchone():blocked={r[0]for r in db.execute("SELECT source_key FROM question_withdrawals_v1 WHERE source_kind='school'")}
    result=[]
    papers=db.execute('SELECT * FROM school_paper_versions p WHERE revision=(SELECT max(revision) FROM school_paper_versions WHERE paper_key=p.paper_key) ORDER BY paper_key').fetchall()
    questions={}
    if papers:
        for q in db.execute('SELECT i.paper_version_id,q.* FROM school_paper_items i JOIN school_question_versions q ON q.id=i.question_version_id WHERE i.paper_version_id IN(SELECT value FROM json_each(?)) ORDER BY i.paper_version_id,i.position',(api.packed([r['id']for r in papers]),)):
            questions.setdefault(q['paper_version_id'],[]).append(q)
    for row in papers:
        p=json.loads(row['payload_json']);p['paperVersionId']=row['id'];p['questions']=[]
        for q in questions.get(row['id'],[]):
            prompt=json.loads(q['prompt_json']);value=json.loads(q['solution_json'])
            value.update(id=q['id'],revision=q['revision'],label=q['label'],prompt=prompt,problem='\n'.join(b['text'] for b in prompt),responseMode=q['response_mode'],options=json.loads(q['options_json']),grading=json.loads(q['grading_json']),source=json.loads(q['source_json']))
            if str(q['id'])+':'+str(q['revision']) in blocked:value['source']['withdrawn']=True
            p['questions'].append(value)
        result.append(p)
    return result


def source_completeness(paper):
    questions=paper.get('questions',[]);source=paper.get('source') or {}
    expected=source.get('originalQuestionCount',len(questions))
    if type(expected) is not int or expected<1:expected=len(questions)
    problems=[]
    if any(q.get('source',{}).get('withdrawn')for q in questions):problems.append('Có câu đang ngừng cung cấp để kiểm tra; chưa xuất đề.')
    if len(questions)!=expected:problems.append(f'Bản này có {len(questions)}/{expected} vị trí câu nguồn.')
    missing=[q['label'] for q in questions if q.get('source',{}).get('missingSource') or q.get('source',{}).get('missingEssentialFigure')]
    if missing:problems.append('Nguồn thiếu nội dung hoặc hình bắt buộc: '+', '.join(missing)+'.')
    partial=bool(source.get('partial'))
    # The owner explicitly approved opening this excerpt with its limited scope.
    approved_excerpt=paper.get('id')=='ngoi-sao-2025' and partial
    positions=source.get('expectedSourcePositions')
    ordered=questions
    if paper.get('presentation'):
        original=[q.get('originalPosition') for q in questions]
        if sorted(v for v in original if type(v) is int)!=list(range(1,len(questions)+1)):problems.append('Bản luyện chưa giữ đủ vị trí câu gốc.')
        else:
            ordered=sorted(questions,key=lambda q:q['originalPosition'])
            if [q['id'] for q in ordered]!=paper['presentation'].get('sourceIds'):problems.append('Danh sách câu không khớp bản gốc.')
    if positions is not None:
        actual=[q.get('source',{}).get('position') for q in ordered]
        if actual!=positions:problems.append('Số thứ tự câu chưa khớp danh sách nguồn.')
    structural_complete=not problems
    if partial:problems.append('Bản trích, chưa đủ đề: chỉ gồm các câu có trong tài liệu, không phải toàn văn đề gốc.')
    return {'completeSource':not problems,'exportableSource':structural_complete and (not partial or approved_excerpt),
            'sourceScope':'excerpt' if partial else 'full-paper','sourceQuestionCount':expected,
            'availableQuestionCount':len(questions)-len(missing),'sourceCompletenessNote':' '.join(problems)}


def learning_manifest():
    # Materialized and reviewed metadata, separate from immutable source rows.
    return _learning_manifest()

def presentation_version():
    from .school_native_text import revision
    return learning_manifest()['version']+'-source-order-v3-'+revision()

from functools import lru_cache
@lru_cache(maxsize=1)
def _learning_manifest():
    return json.loads((D/'learning-policy.json').read_text(encoding='utf-8'))

def learning_paper(source):
    import copy
    manifest=learning_manifest();p=copy.deepcopy(source);groups={}
    for position,q in enumerate(p['questions'],1):
        profile=manifest['questions'][q['id']]
        signature={k:q.get(k,[] if k=='options' else None) for k in ('id','label','prompt','responseMode','options','grading','answer','method','steps','source')}
        digest=hashlib.sha256(json.dumps(signature,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        if digest!=profile['sourceDigest'] or profile['originalPosition']!=position:raise api.APIError('Thông tin phân loại cần được cập nhật đúng bản đề nguồn.',503)
        q.update(originalLabel=q['label'],originalPosition=position,difficulty=profile['difficulty'],difficultyLabel=profile['difficultyLabel'],requiresExplanation=profile['requiresExplanation'],answerFields=copy.deepcopy(profile['fields']),answerInstruction=profile['instruction'],unorderedAnswers=profile['unorderedAnswers'])
        if q.get('responseMode')=='choice' and len(q.get('options',[]))==4:
            q.pop('answerFields',None)
            q.update(requiresExplanation=False,answerInstruction='Chọn một phương án trong đề.',unorderedAnswers=False)
        else:
            q['options']=[];q['responseMode']='essay' if q['requiresExplanation'] else 'typed'
            q['grading']={'mode':'manual' if q['requiresExplanation'] or any(not f['auto'] for f in q['answerFields']) else 'fields'}
        from .school_native_text import apply as native_text
        native_text(q,digest)
        groups.setdefault(profile['group'],[]).append(q)
    ranked=[]
    for group in groups.values():
        written=any(q['requiresExplanation'] for q in group);difficulty=max(q['difficulty'] for q in group)
        for q in group:
            q['section']='written' if written else 'answers';q['difficulty']=difficulty;q['difficultyLabel']={1:'Nhận biết',2:'Cơ bản',3:'Vận dụng',4:'Nâng cao',5:'Tư duy'}[difficulty]
        ranked.append((written,difficulty,min(q['originalPosition'] for q in group),group))
    p['questions']=sorted((q for group in groups.values() for q in group),key=lambda q:q['originalPosition'])
    for i,q in enumerate(p['questions'],1):q['label']='Câu '+str(i)
    p['presentation']={'version':presentation_version(),'sourceIds':[q['id'] for q in source['questions']],'sourceOrder':[q['originalPosition'] for q in p['questions']],'review':manifest['review']}
    p['title']+=' · Bản luyện'
    p['review']=p['review'].replace('đúng thứ tự và các ý','giữ các ý và nhãn câu gốc')
    p['review']+=' Các câu giữ thứ tự đề gốc và được đánh số liên tục. Nhãn câu gốc được giữ để đối chiếu.'
    if not source_completeness(p)['exportableSource']:raise api.APIError('Bản luyện chưa giữ đủ nguồn.',409)
    return p

@lru_cache(maxsize=1)
def original_choices():
 """Read immutable native source once; public builds may omit this archive."""
 result={};source=D/'catalogue-all.json'
 if not source.exists():return result
 for p in json.loads(source.read_text(encoding='utf-8')):
  for q in p['questions']:
   if q.get('responseMode')=='choice'and len(q.get('options',[]))==4:result[q['id']]=q
 return result

def restore_choices(paper):
 import copy
 p=copy.deepcopy(paper)
 # Existing submitted snapshots remain unchanged unless this submission opted
 # into source choices. Old unfinished typed answers stay recoverable.
 source=original_choices()
 for q in p['questions']:
  original=source.get(q.get('id'))
  if not original or original.get('revision')!=q.get('revision')or q.get('responseMode')=='choice':continue
  q['legacyAnswerFields']=q.get('answerFields')
  q.pop('answerFields',None)
  q.update(responseMode='choice',options=copy.deepcopy(original['options']),grading=copy.deepcopy(original['grading']),requiresExplanation=False,answerInstruction='Chọn một phương án trong đề.')
 return p

def response_values(question,answer):
    fields=question.get('answerFields')
    if fields is None:return None
    if not isinstance(answer,str):raise api.APIError('Đáp án không hợp lệ.')
    if not answer:return {f['id']:'' for f in fields}
    # An older attempt can store its single short answer as plain text before
    # the AI overlay adds an explanation field. Preserve that exact answer;
    # the explanation defaults to blank below, without rewriting the snapshot.
    short=[f for f in fields if f['kind']!='explanation']
    if len(short)==1 and not answer.lstrip().startswith('{'):values={short[0]['id']:answer}
    else:
        try:values=json.loads(answer)
        except (ValueError,TypeError):raise api.APIError('Hãy nhập bài làm đúng các ô trả lời.')
    if isinstance(values,dict):
        # Preserve old saved text from the short-lived AI overlay, while grading
        # the original free fields. The submitted JSON is never rewritten here.
        if 'explanation' not in {f['id'] for f in fields} and set(values)-{f['id'] for f in fields}=={'explanation'}:
            values={k:v for k,v in values.items() if k!='explanation'}
        values={**{f['id']:'' for f in fields if f['kind']=='explanation'},**values}
    if not isinstance(values,dict) or set(values)!={f['id'] for f in fields}:raise api.APIError('Thiếu ô trả lời hoặc có ô không hợp lệ.')
    for f in fields:
        value=values[f['id']]
        if not isinstance(value,str) or len(value)>(20000 if f['kind']=='explanation' else 2000):raise api.APIError('Nội dung ô trả lời quá dài.')
    return values

def response_limit(question):
    fields=question.get('answerFields')
    if fields is None:return 20000 if question.get('responseMode')=='essay' else 2000
    return sum(20000 if f['kind']=='explanation' else 2000 for f in fields)+80*len(fields)

def answer_key(value):
    import re
    from fractions import Fraction
    value=str(value).strip().casefold().replace('−','-').replace('–','-').replace('×','*').replace('÷','/').replace(':','/').replace('pi','π')
    # Only parse bounded numeric forms, never execute a student's expression.
    mixed=re.fullmatch(r'(\d+)\s+(?:và\s+)?(\d+)\s*/\s*(\d+)',value)
    try:
        if mixed and int(mixed[3]):return Fraction(mixed[1])+Fraction(int(mixed[2]),int(mixed[3]))
        compact=value.replace(' ','')
        if re.fullmatch(r'\d{1,3}(?:\.\d{3}){2,}',compact):compact=compact.replace('.','')
        numeric=compact.replace(',','.')
        if re.fullmatch(r'[+-]?(?:\d{1,40}(?:\.\d{1,25})?|\d{1,40}/[+-]?\d{1,40})',numeric):return Fraction(numeric)
        pi=re.fullmatch(r'([+-]?(?:\d+(?:\.\d+)?)?)\*?π(?:/(\d+))?',numeric)
        if pi:return Fraction(pi[1] if pi[1] not in ('','+','-') else pi[1]+'1')*Fraction(314,100)/int(pi[2] or 1)
    except (ValueError,ZeroDivisionError,OverflowError):pass
    compact=re.sub(r'\s+','',value).rstrip('.')
    return {'bằngnhau':'=','nhỏhơn':'<','béhơn':'<','lớnhơn':'>'}.get(compact,compact)

def response_result(question,answer):
    if question.get('responseMode')=='choice':
        if question.get('grading',{}).get('mode')=='manual':return None,[]
        if answer in question.get('options',[])or not answer:return (answer==question.get('grading',{}).get('expected')if question.get('grading',{}).get('mode')!='manual'else None),[]
        if question.get('legacyAnswerFields'):
            return response_result({**question,'responseMode':'typed','answerFields':question['legacyAnswerFields'],'grading':{'mode':'fields'}},answer)
        return False,[]
    if question.get('nativeGroups') or question.get('grading',{}).get('nativeGroups'):
        from .cdnc_answers import evaluate
        try:
            values=json.loads(answer)
            if isinstance(values,dict):
                values.pop('explanation',None);answer=json.dumps(values,ensure_ascii=False)
        except (ValueError,TypeError):pass
        result=evaluate(answer,{'nativeGroups':question.get('nativeGroups')or question['grading']['nativeGroups']})
        return result['correct'],result['groups']
    values=response_values(question,answer);fields=question['answerFields'];details=[]
    short=[f for f in fields if f['kind']!='explanation']
    if question.get('unorderedAnswers') and all(f['auto'] for f in short):
        from collections import Counter
        valid=Counter(answer_key(values[f['id']]) for f in short)==Counter(answer_key(f['expected']) for f in short)
        details=[{'id':f['id'],'correct':valid} for f in short]
    else:
        for f in fields:
            correct=any(answer_key(values[f['id']])==answer_key(v) for v in [f['expected'],*f.get('aliases',[])]) if f['auto'] else None
            details.append({'id':f['id'],'correct':correct})
    overall=None if question['grading']['mode']=='manual' else all(d['correct'] is True for d in details)
    return overall,details
