"""Trusted local authoring import. A response version never edits its core.

Defaults affect future ordinary allocation only. Issued papers pin version IDs;
school snapshots additionally pin the selected response, rule and option order.
"""
import argparse, copy, json, re
from pathlib import Path
from . import cdnc_bank as bank, platform_api as api
from .question_access import version, digest

TYPES={'FILL','ESSAY','MCQ','TRUE_FALSE'}

def default_ids(db):
    return dict(db.execute('SELECT core_id,version_id FROM cdnc_response_defaults_v1')) if bank.exists(db,'cdnc_response_defaults_v1') else {}

def validate(core, variant):
    if not isinstance(variant,dict) or variant.get('type')not in TYPES:raise ValueError('Invalid response type')
    if not re.fullmatch(r'[a-z0-9_-]{1,60}',variant.get('id','')):raise ValueError('Variant ID required')
    if variant.get('level')not in ('0','+1','+2','+3','+3+'):raise ValueError('Unsupported response difficulty')
    if variant.get('status')!='ready' or not variant.get('review_note'):raise ValueError('Explicit review required')
    if variant['level']!=core['practiceLevel'] and not variant.get('difficulty_review'):raise ValueError('Difficulty change requires review')
    kind=variant['type']; groups=variant.get('answer_groups',core['answerGroups'])
    if kind=='MCQ':
        opts=variant.get('options',[])
        if len(opts)!=4 or any(not isinstance(o,dict)or not isinstance(o.get('text'),str)or not o['text'].strip()or not o.get('rationale')for o in opts):raise ValueError('Four explained choices required')
        ids=[o.get('id')for o in opts]
        if any(not isinstance(i,str)or not re.fullmatch(r'[a-z0-9_-]{1,40}',i)for i in ids)or len(set(ids))!=4 or variant.get('correct_option_id')not in ids:raise ValueError('Unique stable option IDs required')
        from .answers import validate_choices
        correct=next(o['text']for o in opts if o['id']==variant['correct_option_id'])
        validate_choices(correct,[o['text']for o in opts],[o['rationale']for o in opts])
        # All choices must carry the complete answer vector; compare equivalent
        # numeric values per component instead of trusting a display string.
        from .cdnc_answers import expected_key, key
        fields=[f for g in core['answerGroups']for f in g['inputs']]
        if any(not isinstance(o.get('values'),list)or len(o['values'])!=len(fields)for o in opts):raise ValueError('Complete answer vectors required')
        vectors=[tuple(key(v,f)for v,f in zip(o['values'],fields))for o in opts]
        if any(None in v for v in vectors)or len(set(vectors))!=4:raise ValueError('Equivalent or invalid answer vectors')
        expected=tuple(expected_key(f)for f in fields)
        if [o['id']for o,v in zip(opts,vectors)if v==expected]!=[variant['correct_option_id']]:raise ValueError('Correct choice must match core answer')
    elif kind=='TRUE_FALSE':
        statements=variant.get('statements',[])
        if len(statements)!=4 or len({s.get('id')for s in statements})!=4 or any(not isinstance(s.get('text'),str)or not s['text'].strip()or type(s.get('correct'))is not bool or not s.get('rationale')for s in statements):raise ValueError('Four reviewed true/false statements required')
    else:
        check=copy.deepcopy(core['rawQuestion']);check.update(question_type=kind,level='+3'if variant['level']=='+3+'else variant['level'],answer_groups=groups,web_practice_mode='short_answer_proxy'if kind=='ESSAY'else'auto_gradable')
        bank.validate_question(check,core['topicKey'])
        if groups!=core['answerGroups']:raise ValueError('A response-only conversion must preserve the canonical answer')
    layout=variant.get('pdf_layout',{})
    if layout and (type(layout.get('answer_lines'))is not int or not 0<=layout['answer_lines']<=24):raise ValueError('Invalid writing space')

def overlay(core, variant):
    value=copy.deepcopy(core);kind=variant['type']
    value.update(coreId=core['sourceQuestionId'],coreVersionId=core['versionId'],responseVariantId=variant['id'],responseVariantRevision=bank.sha(variant),questionType=kind,practiceLevel=variant['level'],webPracticeMode='short_answer_proxy'if kind=='ESSAY'else'auto_gradable',responseVariant=copy.deepcopy(variant))
    value['pdfLayout']=copy.deepcopy(variant.get('pdf_layout',{'show_inline_box':kind!='ESSAY','answer_lines':8 if kind in ('ESSAY','TRUE_FALSE')else 0,'require_drawing_box':False}))
    groups=copy.deepcopy(variant.get('answer_groups',core['answerGroups']))
    if kind=='TRUE_FALSE':
        groups=[{'group_id':s['id'],'label':s['text'],'group_weight_ratio':0.25,'match_mode':'ordered','inputs':[{'input_id':s['id'],'label':s['text'],'input_type':'select','expected_value':'true'if s['correct']else'false','options':[{'value':'true','label':'Đúng'},{'value':'false','label':'Sai'}]}]}for s in variant['statements']]
    if kind=='MCQ':groups=[]
    value.update(answerGroups=groups,nativeGroups=groups,answerFields=bank.flatten_groups(groups))
    if kind=='TRUE_FALSE':value['responseInstruction']='Chọn Đúng hoặc Sai cho từng nhận định.'
    elif kind=='MCQ':value['responseInstruction']='Chọn một phương án đúng.'
    else:value['responseInstruction']='Nhập kết quả vào từng ô.'
    # A task wording can differ; core data and mathematical question stay fixed.
    if variant.get('instruction'):value['responseInstruction']=variant['instruction']
    return value

def append(db, core_vid, variant):
    core=bank.info(db,core_vid)
    if not core or not core['validPin']or not core['eligible']or core.get('responseVariant'):raise ValueError('An eligible, pinned source core is required')
    validate(core,variant);sha=bank.sha(variant)
    old=db.execute('SELECT version_id FROM cdnc_response_variants_v1 WHERE core_version_id=? AND variant_id=? AND variant_sha256=?',(core_vid,variant['id'],sha)).fetchone()
    if old:return old[0]
    source=db.execute('SELECT * FROM cdnc_question_versions_v1 WHERE version_id=?',(core_vid,)).fetchone();original=version(db,core_vid);qid=original['question_id']
    payload=overlay(core,variant);kind=variant['type'];groups=payload['answerGroups']
    options=[o['text']for o in variant.get('options',[])]
    if kind=='MCQ':answer=next(o['text']for o in variant['options']if o['id']==variant['correct_option_id'])
    else:
        values={f['id']:str(f['expected'])for f in payload['answerFields']};answer=next(iter(values.values()))if len(values)==1 else bank.packed(values)
    rule={'responseType':'choice'if kind=='MCQ'else'typed','answer':answer,'essay':kind=='ESSAY','originalQuestionType':kind,'practiceLevel':variant['level'],'webPracticeMode':payload['webPracticeMode'],'contentKey':core['contentKey'],'coreId':core['sourceQuestionId'],'responseVariantId':variant['id'],'responseVariantRevision':sha}
    if groups:rule.update(nativeGroups=groups,answerFields=payload['answerFields'])
    revision=db.execute('SELECT max(revision)+1 FROM question_versions WHERE question_id=?',(qid,)).fetchone()[0]
    vid=db.execute('INSERT INTO question_versions(question_id,revision,difficulty,curriculum_week,prompt_json,grading_rule_json,solution_steps_json,hints_json,status,options_json)VALUES(?,?,?,NULL,?,?,?,?,?,?)',(qid,revision,original['difficulty'],original['prompt_json'],bank.packed(rule),original['solution_steps_json'],original['hints_json'],'published',bank.packed(options))).lastrowid
    pin=digest(version(db,vid));source_sha=bank.sha({'core':source['source_sha256'],'variant':variant})
    raw={'question_id':core['sourceQuestionId'],'thinking_tag':core.get('thinkingTag'),'core_version_id':core_vid}
    db.execute('INSERT INTO cdnc_question_versions_v1 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(vid,source['source_question_id'],source_sha,source['batch_id'],source['sub_topic_code'],variant['level'],kind,payload['webPracticeMode'],1,1,source['family_id'],bank.packed(raw),bank.packed({'coreVersionId':core_vid,'responseVariant':variant}),pin))
    db.execute('INSERT INTO cdnc_response_variants_v1 VALUES(?,?,?,?)',(vid,core_vid,variant['id'],sha))
    db.execute('INSERT INTO cdnc_question_assets_v1 SELECT ?,sha256,role,alt FROM cdnc_question_assets_v1 WHERE version_id=?',(vid,core_vid))
    db.execute('INSERT INTO local_lesson_pins SELECT ?,content_key,lesson_revision FROM local_lesson_pins WHERE version_id=?',(vid,core_vid))
    # Copy exact access boundaries from core; variants never grant new rights.
    db.execute('INSERT INTO member_bank_levels_v1(version_id,level,approved,reviewed_by,source,content_sha256,practice_level) SELECT ?,level,approved,reviewed_by,source,?,practice_level FROM member_bank_levels_v1 WHERE version_id=?',(vid,pin,core_vid))
    db.execute('INSERT INTO question_access_labels(version_id,tier,purposes_json,review_status,source_note,content_sha256,revision,staff_id,updated_at) SELECT ?,tier,purposes_json,review_status,source_note,?,revision,staff_id,updated_at FROM question_access_labels WHERE version_id=?',(vid,pin,core_vid))
    return vid

def set_default(db,core_id,vid):
    value=bank.info(db,vid)
    if not value or not value['validPin']or value['sourceQuestionId']!=core_id or not value['eligible']or value['status']!='published':raise ValueError('Default must be a ready version of this core')
    db.execute('INSERT INTO cdnc_response_defaults_v1 VALUES(?,?) ON CONFLICT(core_id) DO UPDATE SET version_id=excluded.version_id',(core_id,vid))

def school_points(question,answer):
    """Score the rule pinned in this paper, never the latest school catalogue."""
    from decimal import Decimal
    from .school_catalogue import response_result
    rule=question.get('scoringRule')
    if not rule:return None
    maximum=Decimal(str(rule['points_per_question']));mode=rule['grading_mode']
    if mode=='auto_exact_option':return maximum if answer==question['grading']['expected']else Decimal(0)
    if mode=='auto_tf_progressive':
        _,checks=response_result(question,answer)
        count=sum(g.get('correct')is True for g in checks)
        return Decimal(str(rule['sub_rules'][str(count)+'_correct']))
    if mode=='auto_pipeline_exact':
        ok,_=response_result(question,answer)
        return maximum if ok else Decimal(0)
    # A final answer proxy is not a proof grade. Existing AI authorization and
    # pending-teacher workflow remain authoritative for full essay assessment.
    return None

def authoring_view(db,question_id):
    from .cdnc_school import school_question
    rows=db.execute("SELECT c.version_id,c.source_question_id FROM cdnc_question_versions_v1 c JOIN question_versions v ON v.id=c.version_id WHERE v.question_id=? AND v.status='published' AND c.eligible=1 ORDER BY c.version_id",(question_id,)).fetchall()
    if not rows:raise api.APIError('Câu hỏi chưa có biến thể sẵn sàng.',404)
    core_id=rows[0]['source_question_id'];default=default_ids(db).get(core_id,rows[0]['version_id']);items=[]
    for row in rows:
        m=bank.info(db,row['version_id'])
        if not m or not m['validPin']:continue
        q=school_question(db,row['version_id'],1,1)
        items.append({'versionId':row['version_id'],'id':m.get('responseVariantId','source'),'type':m['questionType'],'level':m['practiceLevel'],'question':q})
    return {'coreId':core_id,'defaultVersionId':default,'availableResponseTypes':sorted({v['type']for v in items}),'variants':items}

def import_catalog(db,path=None,*,catalogue=None):
    catalogue=copy.deepcopy(catalogue)if catalogue is not None else json.loads(Path(path or Path(__file__).with_name('cdnc-response-variants.json')).read_text(encoding='utf-8'))
    if catalogue.get('schema_version')!=1:raise ValueError('Unsupported response catalogue')
    cores=bank.candidate_metadata(db,5,all_variants=True);cores=[m for m in cores if not m.get('isResponseVariant')]
    specs={x['core_id']:x for x in catalogue['cores']};seen=set();counts={'FILL':0,'MCQ':0,'TRUE_FALSE':0};before=db.total_changes
    defaults=default_ids(db)
    for meta in cores:
        core=bank.info(db,meta['versionId']);seen.add(core['sourceQuestionId']);variants={};item=specs.get(core['sourceQuestionId'],{})
        if core['questionType']=='ESSAY'and core['webPracticeMode']=='short_answer_proxy'and core['answerGroups']:
            value={'id':'fill-v1','type':'FILL','level':core['practiceLevel'],'status':'ready','review_note':'Exact answer-only presentation of the source short_answer_proxy; mathematical data and answer groups unchanged.'}
            variants['fill-v1']=append(db,meta['versionId'],value);counts['FILL']+=1
        for value in item.get('variants',[]):
            variants[value['id']]=append(db,meta['versionId'],value);counts[value['type']]=counts.get(value['type'],0)+1
        default=item.get('default_variant_id','source')
        # An omitted authoring default preserves an earlier explicit selection.
        if core['sourceQuestionId']not in defaults:
            set_default(db,core['sourceQuestionId'],meta['versionId']if default=='source'else variants[default])
    if set(specs)-seen:raise ValueError('Unknown core IDs in response catalogue')
    return {'coreCount':len(cores),'variants':counts,'changes':db.total_changes-before,'independentTeacherReview':'pending'}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--database',required=True);parser.add_argument('--catalog');args=parser.parse_args()
    with api.connect(args.database,True)as db:print(json.dumps(import_catalog(db,args.catalog)))
