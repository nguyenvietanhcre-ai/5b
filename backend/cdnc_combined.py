"""Seal a supplied combined core/response file, then import it transactionally.

The source file is data. No commands or instructions from review notes run.
This adapter does not change old defaults, wallet balances or AI authorization.
"""
import argparse,copy,json,re,shutil
from collections import defaultdict
from pathlib import Path
from . import cdnc_bank as bank,cdnc_variants as responses,platform_api as api

def prepare(source,destination,*,review_exclusions=None):
    source=Path(source).resolve();root=Path(destination).resolve()
    raw=source.read_bytes();items=json.loads(raw.decode('utf-8-sig'))
    if isinstance(items,dict):items=[items]
    if not isinstance(items,list)or not items:raise ValueError('Combined question list required')
    topics=defaultdict(list);specs=[];seen=set();assets={}
    for item in items:
        q=item['question'];code=q['sub_topic_code'];bank.validate_question(q,code)
        if not re.fullmatch(r'CD\d{2}_\d{2}',code):raise ValueError('Invalid topic code')
        if q['question_id']in seen:raise ValueError('Duplicate core ID')
        seen.add(q['question_id']);cat=item['response_catalog']
        if cat.get('schema_version')!=1 or len(cat.get('cores',[]))!=1:raise ValueError('One response config required per core')
        config=cat['cores'][0]
        if config['core_id']!=q['question_id']:raise ValueError('Core/response reference mismatch')
        ids=set();core={'practiceLevel':'+3+'if q['level']=='+3'and q.get('thinking_tag')=='trick'else q['level'],'rawQuestion':q,'answerGroups':q['answer_groups'],'topicKey':code}
        for variant in config['variants']:
            if variant['id']in ids or variant['id']=='source':raise ValueError('Duplicate or reserved response ID')
            responses.validate(core,variant);ids.add(variant['id'])
        if config.get('default_variant_id','source')not in {'source',*ids}:raise ValueError('Unknown default response')
        topics[code].append(copy.deepcopy(q));specs.append(copy.deepcopy(config))
        refs=[q.get('image_file'),q.get('solution_image_file')]+[m[2]for field in ('stem_markdown','solution_markdown')for m in bank.MEDIA.finditer(q[field])]
        for ref in filter(None,refs):
            if not isinstance(ref,str)or '\\'in ref or '://'in ref:raise ValueError('Invalid source asset reference')
            resolved=next((p.resolve()for p in [source.parent/ref,source.parent/'Hinh_Anh'/ref]if p.is_file()),None)
            if not resolved or not resolved.is_relative_to(source.parent):raise ValueError('Missing/unsafe asset: '+ref)
            relative=resolved.relative_to(source.parent)
            data=resolved.read_bytes()
            if not data.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('PNG source required')
            if str(relative)in assets and assets[str(relative)]!=data:raise ValueError('Asset collision')
            assets[str(relative)]=data
    if root.exists():raise ValueError('Use a new destination to preserve a sealed bundle')
    root.mkdir(parents=True);(root/'original').mkdir();(root/'original/question-core-and-variants.json').write_bytes(raw)
    for name,data in assets.items():
        target=root/'sources'/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    topic_manifest=[]
    for code,questions in sorted(topics.items()):
        folder=root/'sources';folder.mkdir(exist_ok=True)
        qfile=folder/(code+'-questions.json');index=folder/(code+'-index.json')
        qfile.write_text(bank.packed(questions),encoding='utf-8')
        index.write_text(bank.packed({'samples':[{'original_id':q['question_id'],'active_core':q['question_id']not in(review_exclusions or{}),'family_id':q['question_id'],'difficulty_status':(review_exclusions or{}).get(q['question_id'],'user_assigned_level0')}for q in questions]}),encoding='utf-8')
        topic_manifest.append({'code':code,'title':bank.TOPIC_TITLES.get(code,code),'question_file':qfile.relative_to(root).as_posix(),'index_file':index.relative_to(root).as_posix(),'question_count':len(questions)})
    catalogue={'schema_version':1,'authorization':'user_authorized_response_variants','independent_teacher_review':'pending','cores':specs}
    (root/'responses.json').write_text(bank.packed(catalogue),encoding='utf-8')
    files=[{'path':p.relative_to(root).as_posix(),'bytes':p.stat().st_size,'sha256':bank.sha(p.read_bytes())}for p in sorted(root.rglob('*'))if p.is_file()]
    manifest={'schemaVersion':1,'authorization':'user_authorized_import','independentTeacherReview':'pending','batchId':'combined-'+bank.sha(raw)[:24],'sourceSha256':bank.sha(raw),'files':files,'topics':topic_manifest}
    (root/'manifest.json').write_text(bank.packed(manifest),encoding='utf-8')
    return {'cores':len(seen),'variants':sum(len(s['variants'])for s in specs),'assets':len(assets),'sourceSha256':bank.sha(raw),'batchId':manifest['batchId'],'bundle':str(root)}

def import_bundle(db,root):
    root=Path(root).resolve()
    # Verify the entire sealed bundle including responses before any inserts.
    bank.load_bundle(root)
    source=bank.import_bundle(db,root)
    catalogue=json.loads((root/'responses.json').read_text(encoding='utf-8'))
    ready={r['versionId']for r in bank.candidate_metadata(db,5,all_variants=True)}
    known={r['source_question_id']:r['version_id']for r in db.execute('SELECT source_question_id,version_id FROM cdnc_question_versions_v1 WHERE batch_id=?ORDER BY version_id',(source['batchId'],))}
    deferred=[c for c in catalogue['cores']if known[c['core_id']]not in ready]
    selected={**catalogue,'cores':[c for c in catalogue['cores']if known[c['core_id']]in ready]}
    # The filtered catalogue remains in memory; the sealed source is untouched.
    variants=responses.import_catalog(db,catalogue=selected)
    return {'source':source,'responses':variants,'deferredCoreIds':[c['core_id']for c in deferred],'deferredVariants':sum(len(c['variants'])for c in deferred)}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source');p.add_argument('--prepare');p.add_argument('--database');p.add_argument('--bundle');args=p.parse_args()
    if args.prepare:
        if not args.source:raise ValueError('--source required')
        print(json.dumps(prepare(args.source,args.prepare)))
    elif args.database and args.bundle:
        with api.connect(args.database,True)as db:print(json.dumps(import_bundle(db,args.bundle)))
    else:p.error('Use --source/--prepare or --database/--bundle')
