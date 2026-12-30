"""Sealed static CĐNC intake; raw provenance and teacher-pending status are retained.

No AI calls, generated number variants, account grants or trial allowances occur
here. The caller owns the transaction, backups and operational authorization.
"""
from .schema_capabilities import schema_probe
import argparse,base64,copy,hashlib,html,json,re,sqlite3
from pathlib import Path
from . import platform_api as api
from .question_access import digest as pin_digest,version

MEDIA=re.compile(r'!\[([^\]]*)\]\(([^)]+)\)')
PRIVATE={'expected','expected_value','answer','correct','correct_value','solution','rationale'}
SECTION_TITLES=[('thinking','Định hướng tư duy'),('key','Điểm mấu chốt'),('detail','Bài giải chi tiết')]
NORMALIZER_REVISION=2
# Current dictionary labels plus explicit historical-source labels where codes
# have changed meaning. Raw IDs/codes are retained; this is not a code remap.
TOPIC_TITLES={"CD01_01": "Cấu tạo số tự nhiên & số thập phân", "CD01_02": "Dấu hiệu chia hết kết hợp nhiều điều kiện", "CD01_03": "Phép chia có dư & Đồng dư sơ cấp", "CD01_04": "Số nguyên tố, hợp số và phân tích thừa số", "CD01_05": "Điền chữ số thay chữ (Alphabetic Puzzles)", "CD02_00": "Số thập phân và phép tính số thập phân", "CD02_01": "Tính thuận tiện & Tìm x cơ bản – nâng cao", "CD02_02": "Dãy số cách đều & Dãy truy hồi", "CD02_03": "Dãy chữ, dãy số lặp lại theo chu kỳ", "CD02_04": "Đánh số trang sách & Đếm chữ số", "CD02_05": "Tính tổng phân số có quy luật (Khử liên tiếp)", "CD02_06": "So sánh phân số & Biểu thức đặc biệt", "CD03_01": "Trung bình cộng & Tìm hai số (Tổng – Hiệu – Tỉ)", "CD03_02": "Bài toán Hai hiệu số (Thừa – Thiếu)", "CD03_03": "Đại lượng không đổi: Tổng hoặc Hiệu không đổi", "CD03_04": "Đại lượng không đổi: Một đại lượng giữ nguyên", "CD03_05": "Tỉ số kép & Liên hoàn nhiều đại lượng", "CD04_01": "Giả thiết tạm (2 – 3 đối tượng)", "CD04_02": "Phương pháp khử", "CD04_03": "Tính ngược từ cuối", "CD04_04": "Cân thăng bằng & Đong nước", "CD05_01": "Ba bài toán cơ bản về Tỉ số phần trăm", "CD05_02": "Tăng – Giảm phần trăm liên tiếp", "CD05_03": "Bài toán Hạt tươi – Hạt khô & Dung dịch", "CD05_04": "Lãi suất, Thuế VAT & Chiết khấu thương mại", "CD06_01": "Hai hoặc ba người/vòi cùng làm chung", "CD06_02": "Làm chung một thời gian rồi nghỉ / làm thêm", "CD06_03": "Vòi chảy vào và vòi chảy ra hoạt động", "CD07_01": "Chuyển động ngược chiều & cùng chiều", "CD07_02": "Chuyển động trên dòng nước", "CD07_03": "Vật chuyển động có chiều dài đáng kể", "CD07_04": "Chuyển động thay đổi vận tốc & Vận tốc TB", "CD07_05": "Gặp nhau nhiều lần & Chuyển động đường tròn", "CD07_06": "Bài toán đồng hồ", "CD08_00": "Chu vi, diện tích cơ bản & Tính chất tứ giác", "CD08_01": "Ba định lý tỉ số diện tích tam giác", "CD08_02": "Hình thang & Tính chất tam giác cánh bướm", "CD08_03": "Kỹ thuật nối thêm hình & Tính tỉ số đoạn thẳng", "CD08_04": "Phương pháp phần bù diện tích", "CD08_05": "Nguyên lý diện tích phần chồng lấn", "CD08_06": "Cắt ghép hình & Mở rộng/thu hẹp cạnh", "CD09_01": "Chu vi, diện tích hình tròn & Hình vành khăn", "CD09_02": "Hình tròn kết hợp hình vuông / tam giác", "CD09_03": "Bài toán bánh xe lăn trên đường & đa giác", "CD10_01": "Diện tích, thể tích & Mực nước dâng", "CD10_02": "Xếp hình lập phương nhỏ & Sơn mặt", "CD10_03": "Khoét lỗ, cắt góc & Ghép khối không gian", "CD11_01": "Đếm hình có quy luật trên lưới", "CD11_02": "Quy tắc cộng, quy tắc nhân & Đếm đường đi", "CD11_03": "Nguyên lý Dirichlet (Bài toán bốc bi/bốc tất)", "CD12_01": "Suy luận logic bảng đúng/sai", "CD12_02": "Nguyên lý bất biến (Chẵn – Lẻ / Tổng / Hiệu)", "CD12_03": "Tô màu bàn cờ & Lát gạch", "CD12_04": "Trò chơi chiến thuật thắng", "CD13_01": "Đọc và xử lý số liệu Biểu đồ hình quạt tròn", "CD13_02": "Đọc bảng thống kê & Biểu đồ cột", "CD13_03": "Xác suất thực nghiệm của sự kiện", "CD13_04": "Đổi đơn vị đo đại lượng hỗn hợp (Gỡ điểm)"}

def packed(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha(value):return hashlib.sha256(value if isinstance(value,bytes)else packed(value).encode()).hexdigest()
def exists(db,name):return bool(schema_probe(db,name,'table').fetchone())
def key_for(identity):
    key='cdnc-'+re.sub(r'[^a-z0-9]+','-',identity.lower()).strip('-')
    return key if len(key)<=98 else key[:77]+'-'+sha(identity)[:20]

def safe_file(root,path):
    if not isinstance(path,str)or '\\'in path or '://'in path:raise ValueError('Invalid bundle path')
    result=(root/path).resolve()
    if not result.is_relative_to(root)or not result.is_file():raise ValueError('Missing/unsafe sealed file: '+path)
    return result

def load_bundle(root):
    root=Path(root).resolve();raw=(root/'manifest.json').read_bytes();manifest=json.loads(raw.decode('utf-8-sig'))
    if manifest.get('schemaVersion')!=1 or manifest.get('authorization')!='user_authorized_import' or manifest.get('independentTeacherReview')!='pending':raise ValueError('Explicit import authorization and honest review status required')
    if not isinstance(manifest.get('batchId'),str)or not manifest['batchId']:raise ValueError('Batch ID required')
    files={}
    for item in manifest.get('files',[]):
        if item['path']in files:raise ValueError('Duplicate sealed file')
        path=safe_file(root,item['path']);data=path.read_bytes()
        if sha(data)!=item['sha256']or len(data)!=item['bytes']:raise ValueError('Sealed file changed: '+item['path'])
        files[item['path']]=item
    if not files or not manifest.get('topics'):raise ValueError('Empty source bundle')
    seen=set()
    for topic in manifest['topics']:
        if topic['code']in seen or topic['question_file']not in files or topic['index_file']not in files:raise ValueError('Invalid topic manifest')
        seen.add(topic['code'])
    return root,manifest,sha(raw),files

def index_metadata(index,questions):
    """Companion indexes have five historical shapes; do not assume samples[]."""
    known={q['question_id']for q in questions};result={x:{}for x in known}
    keep={'family_id','branch_id','group_id','primary_group_id','chain_id','structure_id','role','active_core','display_level','mechanism','mechanism_name','essential_decision','learning_key','required_new_inference','representative_question_id','sample_question_id','source_ids','source_refs','origin','difficulty_status','automatic_generation_enabled'}
    def walk(node):
        if isinstance(node,list):
            for child in node:walk(child)
        elif isinstance(node,dict):
            question=node.get('question',{})
            identity=node.get('question_id',node.get('original_id',question.get('question_id')if isinstance(question,dict)else None))
            if identity in known:
                result[identity].update({k:copy.deepcopy(v)for k,v in node.items()if k in keep})
            for k,child in node.items():
                if k!='question'and isinstance(child,(dict,list)):walk(child)
    walk(index)
    # CD01_01 explicitly distinguishes 118 active cores from archived practice.
    if isinstance(index,dict)and isinstance(index.get('active_question_ids'),list):
        active=set(index['active_question_ids'])
        for identity in known:result[identity]['active_core']=identity in active
    return result

def source_choice(field):
    """Keep supplied value/text choices; normalize their display without inventing options."""
    options=field.get('options',[]);expected=str(field.get('expected_value',''))
    if not isinstance(options,list)or len(options)!=4 or field.get('input_type')!='select':raise ValueError('Source MCQ requires four distinct supplied choices and a matching answer')
    if all(isinstance(o,str)and o.strip()for o in options):
        if len(set(options))==4 and expected in options:return {'options':copy.deepcopy(options),'expected':expected}
    elif all(isinstance(o,dict)and isinstance(o.get('value'),str)and o['value'].strip()and isinstance(o.get('text'),str)and o['text'].strip()for o in options):
        values=[o['value']for o in options];texts=[o['text']for o in options]
        if len(set(values))==4 and len(set(texts))==4 and expected in values:return {'options':texts,'expected':texts[values.index(expected)]}
    raise ValueError('Source MCQ requires four distinct supplied choices and a matching answer')

def validate_question(q,code):
    required={'question_id','grade','sub_topic_code','question_type','level','thinking_tag','web_practice_mode','stem_markdown','answer_groups','solution_markdown','pdf_layout'}
    if not isinstance(q,dict)or not required<=set(q)or type(q['grade'])is not int or q['grade']not in range(1,6) or q['sub_topic_code']!=code:raise ValueError('Invalid source question identity')
    if not isinstance(q['question_id'],str)or not q['question_id']or q['level']not in ('0','+1','+2','+3')or q['question_type']not in ('FILL','ESSAY','MCQ'):raise ValueError('Unsupported static question category')
    if q['thinking_tag']not in (None,'trick')or q['web_practice_mode']not in ('short_answer_proxy','auto_gradable','teacher_review_only'):raise ValueError('Unsupported practice mode')
    if not all(isinstance(q[k],str)and q[k].strip()and '...'!=q[k].strip()for k in ('stem_markdown','solution_markdown')):raise ValueError('Missing source stem/solution')
    groups=q['answer_groups']
    if not isinstance(groups,list)or (not groups and q['web_practice_mode']!='teacher_review_only'):raise ValueError('Answer groups required for automatic grading')
    gids=set();iids=set();weight=0
    for g in groups:
        if not isinstance(g,dict)or not isinstance(g.get('group_id'),str)or g['group_id']in gids or g.get('match_mode')not in ('ordered','unordered','unordered_set'):raise ValueError('Invalid answer group')
        gids.add(g['group_id']);w=g.get('group_weight_ratio',1)
        if isinstance(w,bool)or not isinstance(w,(int,float))or not 0<w<=1:raise ValueError('Invalid group weight')
        weight+=w
        if not isinstance(g.get('inputs'),list)or not g['inputs']:raise ValueError('Empty answer group')
        for field in g['inputs']:
            identity=field.get('input_id');kind=field.get('input_type');value=field.get('expected_value')
            if not isinstance(identity,str)or not identity or identity in iids or kind not in ('number','select','text')or value is None:raise ValueError('Invalid answer field')
            iids.add(identity)
            if isinstance(value,bool)or not isinstance(value,(str,int,float)):raise ValueError('Invalid expected value')
            if kind=='select'and not isinstance(field.get('options'),list):raise ValueError('Select choices required')
            if field.get('default_value')is not None:raise ValueError('No preselected student answers permitted')
    if groups and abs(weight-1)>1e-7:raise ValueError('Group weights must sum to one')
    if q['question_type']=='MCQ':
        if len(groups)!=1 or len(groups[0]['inputs'])!=1:raise ValueError('Source MCQ requires one choice field')
        source_choice(groups[0]['inputs'][0])
    layout=q['pdf_layout']
    if not isinstance(layout,dict)or type(layout.get('answer_lines'))is not int or not 0<=layout['answer_lines']<=100:raise ValueError('Invalid PDF answer space')

def plain_markdown(text):
    value=html.unescape(str(text)).replace('\u00a0',' ')
    value=re.sub(r'(?i)<br\s*/?>','\n',value)
    return re.sub(r'\*\*([^*]+)\*\*',r'\1',value).strip()

def source_blocks(text):
    from .school_native_text import formula
    value=plain_markdown(text)
    value=re.sub(r'\\\((.*?)\\\)',lambda m:'$'+m[1]+'$',value,flags=re.S).replace('$$','$')
    if value.count('$')%2:raise ValueError('Unclosed source math delimiter')
    result=[];last=0
    for match in re.finditer(r'\$([^$]+)\$',value):
        if match.start()>last:result.append({'type':'text','text':value[last:match.start()]})
        result.append(formula(match[1]));last=match.end()
    if last<len(value):result.append({'type':'text','text':value[last:]})
    return result or [{'type':'text','text':value}]

def markdown_blocks(text,resolve_media,role):
    """Convert source math to the existing safe native MathML AST."""
    result=[];last=0
    for match in MEDIA.finditer(text):
        if match.start()>last:
            value=plain_markdown(text[last:match.start()])
            if value:result.extend(source_blocks(value))
        result.append(resolve_media(match[2],role,match[1]or('Hình đề bài'if role=='prompt'else'Hình minh họa lời giải')))
        last=match.end()
    if last<len(text):
        value=plain_markdown(text[last:])
        if value:result.extend(source_blocks(value))
    return result

def solution_parts(q,meta,resolve_media):
    raw=q['solution_markdown'].replace('\r\n','\n')
    # Remove only explicitly titled disallowed teaching sections, retaining raw.
    raw=re.split(r'(?im)^\s*(?:\*\*)?(?:Thử lại|Em thử vận dụng)(?:\*\*)?\s*[:：]',raw)[0].strip()
    marker=re.search(r'(?is)\*\*Điểm mấu chốt(?: và lỗi thường gặp)?\s*:?\*\*\s*:?(.*)$',raw)
    key=plain_markdown(marker[1])if marker else str(meta.get('essential_decision')or meta.get('learning_key')or meta.get('mechanism')or '')
    body=raw[:marker.start()].rstrip()if marker else raw
    detail=markdown_blocks(body,resolve_media,'solution')
    prose=[plain_markdown(x)for x in re.split(r'\n\s*\n',MEDIA.sub('',body))if x.strip()]
    prose=[x for x in prose if not re.match(r'^Đáp\s*(số|án)',x,re.I)]
    lead=str(meta.get('essential_decision')or meta.get('learning_key')or meta.get('mechanism')or next((x for x in prose if not x.startswith('$')),''))
    thinking='Em thử nghĩ: Dữ kiện nào giúp em bắt đầu tìm đại lượng được hỏi?'
    if lead:thinking+='\n\n'+lead
    if not key:key=lead or 'Đối chiếu kết quả với đúng đại lượng và đơn vị được hỏi trong đề.'
    # Extract only actual source calculations and their adjacent explanation.
    summary=[]
    paragraphs=[plain_markdown(x)for x in re.split(r'\n\s*\n',MEDIA.sub('',body))if x.strip()]
    for i,paragraph in enumerate(paragraphs):
        if '$'in paragraph or re.match(r'^Đáp\s*(số|án)',paragraph,re.I):
            if i and not paragraphs[i-1].startswith('$')and not re.match(r'^Đáp\s*(số|án)',paragraphs[i-1],re.I):
                if not summary or summary[-1].get('text')!=paragraphs[i-1]:summary.append({'type':'text','text':paragraphs[i-1]})
            summary.append({'type':'text','text':paragraph})
    if not summary:summary=[{'type':'text','text':x}for x in paragraphs]
    summary=[b for item in summary for b in source_blocks(item['text'])]
    return [{'key':'thinking','title':'Định hướng tư duy','blocks':source_blocks(thinking)},{'key':'key','title':'Điểm mấu chốt','blocks':markdown_blocks(key,resolve_media,'solution')},{'key':'detail','title':'Bài giải chi tiết','blocks':detail}],summary

def flatten_groups(groups):
    result=[]
    for group in groups:
        for field in group['inputs']:
            item={'id':field['input_id'],'groupId':group['group_id'],'label':field.get('label')or group.get('label','Đáp số'),'kind':field['input_type'],'unit':field.get('suffix_unit')or'','expected':field['expected_value'],'auto':True}
            for name in ('min','max','options','step'):
                if name in field:item[name]=copy.deepcopy(field[name])
            result.append(item)
    return result

def prepare_question(q,meta,root,qfile,files):
    asset_data={};asset_refs=[];folder=qfile.parent
    def media(ref,role,alt):
        if not isinstance(ref,str)or '://'in ref or '\\'in ref:raise ValueError('Unsafe source asset reference')
        candidates=[folder/ref,folder/'Hinh_Anh'/ref]
        path=next((p.resolve()for p in candidates if p.is_file()),None)
        if path is None or not path.is_relative_to(folder):raise ValueError('Missing/unsafe question asset: '+ref)
        key=path.relative_to(root).as_posix()
        if key not in files:raise ValueError('Unsealed question asset')
        data=path.read_bytes();identity=sha(data)
        if not data.startswith(b'\x89PNG\r\n\x1a\n')or identity!=files[key]['sha256']:raise ValueError('Invalid source PNG')
        asset_data[identity]={'mime':'image/png','payload':data}
        item={'sha256':identity,'role':role,'alt':alt}
        if item not in asset_refs:asset_refs.append(item)
        return {'type':'media','sha256':identity,'alt':alt}
    prompt=markdown_blocks(q['stem_markdown'],media,'prompt')
    if q.get('image_file'):
        node=media(q['image_file'],'prompt','Hình minh họa theo dữ kiện đề bài')
        if not any(x.get('sha256')==node['sha256']for x in prompt):prompt.append(node)
    sections,summary=solution_parts(q,meta,media)
    # Source checks may be omitted from display, but their original figures must
    # remain available in the teacher's solution and private AI reference.
    for match in MEDIA.finditer(q['solution_markdown']):
        node=media(match[2],'solution',match[1]or'Hình minh họa lời giải')
        if not any(x.get('type')=='media'and x.get('sha256')==node['sha256']for section in sections for x in section['blocks']):
            sections[-1]['blocks'].append(node)
    if q.get('solution_image_file'):
        node=media(q['solution_image_file'],'solution','Hình minh họa lời giải')
        if not any(x.get('sha256')==node['sha256']for x in sections[-1]['blocks']):sections[-1]['blocks'].append(node)
    level='+3+'if q['level']=='+3'and q.get('thinking_tag')=='trick'else q['level']
    active=meta.get('active_core',meta.get('role','sample')not in ('variant','practice','retired'))is not False
    eligible=bool(active and q['web_practice_mode']!='teacher_review_only')
    family=str(meta.get('primary_group_id')or meta.get('family_id')or meta.get('structure_id')or meta.get('chain_id')or meta.get('group_id')or q['question_id'])
    ck=key_for(q['question_id'])
    lesson={'schemaVersion':1,'id':ck,'revision':1,'grade':q['grade'],'title':'Lời giải bài toán','status':'draft','reviewerType':'assistant','sourceLabel':'Học liệu do chủ dự án cung cấp',
            'source':{'kind':'user-provided','contentKey':ck,'questionId':q['question_id'],'authorization':'user_authorized_import','independentTeacherReview':'pending','rawSolutionPreserved':True,'normalizerRevision':NORMALIZER_REVISION},'prompt':prompt,'overview':[],'sections':sections,'summary':summary}
    payload={'sourceQuestionId':q['question_id'],'contentKey':ck,'topicKey':q['sub_topic_code'],'grade':q['grade'],'questionType':q['question_type'],'practiceLevel':level,'thinkingTag':q.get('thinking_tag'),
             'webPracticeMode':q['web_practice_mode'],'eligible':eligible,'activeCore':bool(active),'familyId':family,'sourceApproval':'user_authorized_import','teacherReviewStatus':'independent_teacher_pending',
             'answerGroups':copy.deepcopy(q['answer_groups']),'nativeGroups':copy.deepcopy(q['answer_groups']),'answerFields':flatten_groups(q['answer_groups']),'lesson':lesson,'pdfLayout':copy.deepcopy(q['pdf_layout']),
             'prompt':prompt,'assetRefs':asset_refs,'sourceIndexMetadata':meta,'rawQuestion':q,'normalizerRevision':NORMALIZER_REVISION}
    if q['question_type']=='MCQ':
        field=q['answer_groups'][0]['inputs'][0]
        payload['nativeChoice']=source_choice(field)
    return payload,asset_data

def import_bundle(db,root):
    """Append immutable source/lesson versions; caller supplies a transaction."""
    if not exists(db,'cdnc_question_versions_v1'):raise ValueError('Apply migration0081 before importing CĐNC')
    root,manifest,msha,files=load_bundle(root)
    prior=db.execute('SELECT manifest_sha256 FROM cdnc_bank_batches_v1 WHERE batch_id=?',(manifest['batchId'],)).fetchone()
    if prior and prior[0]!=msha:raise ValueError('Immutable CDNC batch conflict')
    db.execute('INSERT OR IGNORE INTO cdnc_bank_batches_v1 VALUES (?,?,\'user_authorized_import\',\'pending\',?,?)',(manifest['batchId'],msha,packed(manifest),api.stamp()))
    inserted=0;unchanged=0;eligible_count=0;seen=set();authoring=[]
    for topic in manifest['topics']:
        qfile=safe_file(root,topic['question_file']);questions=json.loads(qfile.read_text(encoding='utf-8-sig'));index=json.loads(safe_file(root,topic['index_file']).read_text(encoding='utf-8-sig'))
        if not isinstance(questions,list)or len(questions)!=topic['question_count']:raise ValueError('Canonical question count changed')
        metadata=index_metadata(index,questions)
        grades={q.get('grade')for q in questions}
        if len(grades)!=1 or next(iter(grades))not in range(1,6):raise ValueError('A topic bundle must contain exactly one grade')
        grade=next(iter(grades))
        t=db.execute('SELECT id,title FROM topics WHERE grade_id=? AND client_key=?',(grade,topic['code'])).fetchone()
        title=topic.get('title')or TOPIC_TITLES.get(topic['code'],topic['code'])
        if not t:
            tid=db.execute('INSERT INTO topics(grade_id,title,theory_json,client_key)VALUES(?,?,\'[]\',?)',(grade,title,topic['code'])).lastrowid
        else:
            tid=t['id']
            owned=db.execute('SELECT 1 FROM cdnc_question_versions_v1 c JOIN question_versions v ON v.id=c.version_id JOIN questions q ON q.id=v.question_id WHERE q.topic_id=? LIMIT 1',(tid,)).fetchone()
            if t['title']==topic['code']and owned:db.execute('UPDATE topics SET title=? WHERE id=?',(title,tid))
        for q in questions:
            validate_question(q,topic['code'])
            if q['question_id']in seen:raise ValueError('Duplicate source question ID')
            seen.add(q['question_id']);payload,assets=prepare_question(q,metadata[q['question_id']],root,qfile,files)
            payload['topicTitle']=title
            source_sha=sha({'question':q,'indexMetadata':metadata[q['question_id']],'assets':payload['assetRefs'],'normalizedLesson':payload['lesson'],'normalizerRevision':NORMALIZER_REVISION})
            old=db.execute('SELECT version_id,payload_json FROM cdnc_question_versions_v1 WHERE source_question_id=? AND source_sha256=?',(q['question_id'],source_sha)).fetchone()
            if old:
                unchanged+=1;eligible_count+=int(json.loads(old['payload_json'])['eligible']);continue
            question_code='CDNC-'+q['question_id'];item=db.execute('SELECT id,grade_id,topic_id FROM questions WHERE question_code=?',(question_code,)).fetchone()
            if item and (item['grade_id']!=grade or item['topic_id']!=tid):raise ValueError('Immutable source question topic changed')
            qid=item['id']if item else db.execute('INSERT INTO questions(grade_id,topic_id,question_code)VALUES(?,?,?)',(grade,tid,question_code)).lastrowid
            revision=db.execute('SELECT COALESCE(max(revision),0)+1 FROM question_versions WHERE question_id=?',(qid,)).fetchone()[0]
            payload['lesson']['revision']=revision
            values={f['id']:str(f['expected'])for f in payload['answerFields']};answer=next(iter(values.values()))if len(values)==1 else packed(values)
            rule={'responseType':'typed','nativeGroups':payload['nativeGroups'],'answerFields':payload['answerFields'],'answer':answer,'essay':q['question_type']=='ESSAY','originalQuestionType':q['question_type'],'practiceLevel':payload['practiceLevel'],'webPracticeMode':q['web_practice_mode'],'gradingMode':'native_groups'if payload['eligible']else'manual','contentKey':payload['contentKey']}
            options=[]
            if payload.get('nativeChoice'):
                rule.update(responseType='choice',answer=payload['nativeChoice']['expected']);rule.pop('nativeGroups',None);rule.pop('answerFields',None)
                options=payload['nativeChoice']['options']
            status='published'if payload['eligible']else'draft'
            vid=db.execute('INSERT INTO question_versions(question_id,revision,difficulty,curriculum_week,prompt_json,grading_rule_json,solution_steps_json,hints_json,status,options_json)VALUES(?,?,?,NULL,?,?,?,?,?,?)',
                           (qid,revision,{'0':1,'+1':2,'+2':3,'+3':4}[q['level']],packed(payload['prompt']),packed(rule),packed(payload['lesson']['sections'][-1]['blocks']),packed(payload['lesson']['sections'][0]['blocks']),status,packed(options))).lastrowid
            content_sha=pin_digest(version(db,vid))
            db.execute('INSERT INTO cdnc_question_versions_v1 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(vid,q['question_id'],source_sha,manifest['batchId'],q['sub_topic_code'],payload['practiceLevel'],q['question_type'],q['web_practice_mode'],int(payload['activeCore']),int(payload['eligible']),payload['familyId'],packed(q),packed(payload),content_sha))
            for identity,data in assets.items():
                old_asset=db.execute('SELECT mime,payload FROM local_lesson_assets WHERE sha256=?',(identity,)).fetchone()
                if old_asset and (old_asset['mime']!=data['mime']or sha(bytes(old_asset['payload']))!=identity):raise ValueError('Stored asset pin mismatch')
                db.execute('INSERT OR IGNORE INTO local_lesson_assets VALUES (?,?,?)',(identity,data['mime'],data['payload']))
            for asset in payload['assetRefs']:db.execute('INSERT OR IGNORE INTO cdnc_question_assets_v1 VALUES (?,?,?,?)',(vid,asset['sha256'],asset['role'],asset['alt']))
            lesson=payload['lesson'];ck=payload['contentKey']
            db.execute('INSERT INTO local_lesson_versions VALUES (?,?,?,?)',(ck,revision,sha(lesson),packed(lesson)))
            db.execute('INSERT INTO local_lesson_pins VALUES (?,?,?)',(vid,ck,revision))
            source_note='user_authorized_import; independent_teacher_pending; '+manifest['batchId']
            db.execute('INSERT INTO member_bank_levels_v1(version_id,level,approved,reviewed_by,source,content_sha256,practice_level)VALUES(?,?,?,?,?,?,?)',(vid,4 if payload['practiceLevel']in ('0','+1','+2')else 5,int(payload['eligible']),'user-authorized import',source_note,content_sha,payload['practiceLevel']))
            db.execute('INSERT INTO question_access_labels(version_id,tier,purposes_json,review_status,source_note,content_sha256,revision,updated_at)VALUES(?,?,?,?,?,?,1,?)',(vid,'vip'if payload['practiceLevel']in ('0','+1','+2')else'vip_plus',packed(['practice','premium','exam-sale']),'approved'if payload['eligible']else'draft',source_note,content_sha,api.stamp()))
            # Issued attempts keep their immutable old revisions; only future selection retires.
            db.execute("UPDATE question_versions SET status='retired' WHERE question_id=? AND id<>? AND status='published'",(qid,vid))
            inserted+=1;eligible_count+=int(payload['eligible']);authoring.append(lesson)
    return {'batchId':manifest['batchId'],'manifestSha256':msha,'inserted':inserted,'unchanged':unchanged,'total':len(seen),'eligible':eligible_count,'teacherReview':'pending','sourceApproval':'user_authorized_import'}

def info(db,vid):
    if not exists(db,'cdnc_question_versions_v1'):return None
    row=db.execute('SELECT * FROM cdnc_question_versions_v1 WHERE version_id=?',(vid,)).fetchone()
    if not row:return None
    payload=json.loads(row['payload_json']);v=version(db,vid)
    if payload.get('responseVariant'):
        from .cdnc_variants import overlay
        core=info(db,payload['coreVersionId'])
        if not core or not core['validPin']:return None
        payload=overlay(core,payload['responseVariant'])
    payload.update(versionId=row['version_id'],revision=v['revision']if v else None,validPin=bool(v and pin_digest(v)==row['content_sha256']),status=v['status']if v else None,summary='\n\n'.join(b.get('text','')for b in payload['lesson']['summary']))
    return payload

def candidate_metadata(db,grade,level=None,topic='',*,all_variants=False):
    """One joined read with exact live pin checks; no payload/lesson parsing/cache."""
    if not exists(db,'cdnc_question_versions_v1'):return []
    sql="SELECT v.*,q.grade_id,q.topic_id,c.version_id,c.content_sha256,c.source_question_id,c.sub_topic_code,c.practice_level,c.question_type,c.web_mode,c.family_id,rv.version_id response_version,json_extract(c.raw_json,'$.thinking_tag') thinking_tag FROM cdnc_question_versions_v1 c JOIN question_versions v ON v.id=c.version_id JOIN questions q ON q.id=v.question_id LEFT JOIN cdnc_response_variants_v1 rv ON rv.version_id=c.version_id LEFT JOIN cdnc_response_defaults_v1 d ON d.core_id=c.source_question_id WHERE q.grade_id=? AND c.eligible=1 AND c.active_core=1 AND v.status='published'";args=[grade]
    from .question_access import PIN_KEYS
    parent_fields=','.join(('cq.'if k in ('grade_id','topic_id')else'cv.')+k+' AS core_'+k for k in PIN_KEYS)
    sql=sql.replace('SELECT v.*,','SELECT '+parent_fields+',cs.content_sha256 AS core_sha,cv.status AS core_status,v.*,').replace(' WHERE q.grade_id=', ' LEFT JOIN question_versions cv ON cv.id=rv.core_version_id LEFT JOIN questions cq ON cq.id=cv.question_id LEFT JOIN cdnc_question_versions_v1 cs ON cs.version_id=cv.id WHERE q.grade_id=')
    sql=sql.replace('SELECT '+parent_fields+',','SELECT ct.title AS intake_topic_title,'+parent_fields+',').replace('JOIN questions q ON q.id=v.question_id','JOIN questions q ON q.id=v.question_id JOIN topics ct ON ct.id=q.topic_id')
    sql+=" AND NOT EXISTS(SELECT 1 FROM question_withdrawals_v1 w WHERE(w.source_kind='native'AND w.source_key=CAST(v.id AS TEXT))OR(w.source_kind='core'AND w.source_key=CAST(q.id AS TEXT)))"
    if not all_variants:sql+=' AND (d.version_id=c.version_id OR (d.version_id IS NULL AND rv.version_id IS NULL))'
    if level:sql+=' AND c.practice_level=?';args.append(level)
    if topic:sql+=' AND c.sub_topic_code=?';args.append(topic)
    return [dict(versionId=r['version_id'],coreId=r['source_question_id'],isResponseVariant=r['response_version']is not None,sourceQuestionId=r['source_question_id'],topicKey=r['sub_topic_code'],topicTitle=r['intake_topic_title']if r['grade_id']!=5 else TOPIC_TITLES.get(r['sub_topic_code'],r['sub_topic_code']),practiceLevel=r['practice_level'],thinkingTag=r['thinking_tag'],questionType=r['question_type'],webPracticeMode=r['web_mode'],familyId=r['family_id'],grade=r['grade_id'],eligible=True,activeCore=True,validPin=True,revision=r['revision'],status=r['status'])for r in db.execute(sql,args)if pin_digest(r)==r['content_sha256']and(r['response_version']is None or r['core_status']=='published'and pin_digest({k:r['core_'+k]for k in PIN_KEYS})==r['core_sha'])]

def candidate_ids(db,grade,level=None,topic=''):
    return [r['versionId']for r in candidate_metadata(db,grade,level,topic)]

def export_lesson(db,vid):
    value=info(db,vid)
    return copy.deepcopy(value['lesson'])if value and value['validPin']else None

def export_asset(db,vid,identity):
    if not exists(db,'cdnc_question_assets_v1'):return None
    value=info(db,vid)
    if not value or not value['validPin']:return None
    row=db.execute('SELECT a.mime,a.payload FROM cdnc_question_assets_v1 l JOIN local_lesson_assets a ON a.sha256=l.sha256 WHERE l.version_id=? AND l.sha256=?',(vid,identity)).fetchone()
    if row and sha(bytes(row['payload']))==identity:return {'mime':row['mime'],'payload':bytes(row['payload'])}
    return None

def sanitize(value):
    if isinstance(value,list):return [sanitize(x)for x in value]
    if isinstance(value,dict):return {k:sanitize(v)for k,v in value.items()if k not in PRIVATE}
    return value

def annotate(db,vid,question,submitted=False,*,include_diagrams=True,_source=None):
    value=_source.info(vid)if _source is not None else info(db,vid)
    if not value:return question
    if not value['validPin']:raise api.APIError('Phiên bản câu hỏi cần được kiểm tra lại.',503)
    if not submitted:
        for name in ('answer','solution','steps','thinking','lesson','nativeLesson','nativeSummary','nativeSolutionDiagrams'):
            question.pop(name,None)
    def diagrams(role):
        if not include_diagrams:return []
        result=[]
        for ref in value['assetRefs']:
            if ref['role']!=role:continue
            asset=_source.asset(vid,ref['sha256'])if _source is not None else export_asset(db,vid,ref['sha256'])
            if not asset:raise api.APIError('Chưa tải được hình của bài này.',503)
            url=asset.get('dataUrl')or 'data:'+asset['mime']+';base64,'+base64.b64encode(asset['payload']).decode()
            result.append({'sha256':ref['sha256'],'mime':asset['mime'],'dataUrl':url,'src':url,'alt':ref['alt']})
        return result
    question.update(contentKey=value['contentKey'],dictionaryTypeCode=value['topicKey'],topicTitle=value.get('topicTitle',TOPIC_TITLES.get(value['topicKey'],value['topicKey'])),practiceLevel=value['practiceLevel'],questionType=value['questionType'],essay=value['questionType']=='ESSAY',webPracticeMode=value['webPracticeMode'],responseMode='typed',
                    answerGroups=copy.deepcopy(value['answerGroups'])if submitted else sanitize(value['answerGroups']),answerFields=copy.deepcopy(value['answerFields'])if submitted else sanitize(value['answerFields']),nativePrompt=copy.deepcopy(value['prompt']),nativeDiagrams=diagrams('prompt'),pdfLayout=copy.deepcopy(value['pdfLayout'])if _source is not None else value['pdfLayout'])
    # Keep flagOFF's original path; scoped readers already validated this
    # source. Do not eagerly evaluate a point query hidden in dict.get's default.
    revision=value.get('responseVariantRevision',row_sha(db,vid))if _source is None else value['responseVariantRevision']if 'responseVariantRevision'in value else _source.revision(vid)
    question.update(coreId=value['sourceQuestionId'],coreVersionId=value.get('coreVersionId',vid),responseVariantId=value.get('responseVariantId','source'),responseVariantRevision=revision)
    variant=value.get('responseVariant')
    if value.get('nativeChoice')and not variant:
        question.pop('answerFields',None);question.pop('answerGroups',None)
        question.update(responseMode='choice',options=copy.deepcopy(value['nativeChoice']['options']),answerInstruction='Chọn một đáp án.')
    if variant:
        question['answerInstruction']=value['responseInstruction']
        if value['questionType']=='MCQ':
            question.pop('answerFields',None);question.pop('answerGroups',None)
            question['responseMode']='choice'
            if submitted:question['responseRationales']=copy.deepcopy(variant['options'])
    if submitted:question.update(nativeLesson=copy.deepcopy(value['lesson']),nativeSummary=copy.deepcopy(value['lesson']['summary']),nativeSolutionDiagrams=diagrams('solution'))
    if submitted and variant and value['questionType']=='TRUE_FALSE':
        question['responseRationales']=copy.deepcopy(variant['statements'])
        extra=[{'type':'text','text':s['id']+') '+s['text']+' — '+('Đúng'if s['correct']else'Sai')+'. '+s['rationale']}for s in variant['statements']]
        question['nativeLesson']['sections'][-1]['blocks'].extend(extra)
        question['nativeSummary'].extend(copy.deepcopy(extra))
    return question

def row_sha(db,vid):
    return db.execute('SELECT source_sha256 FROM cdnc_question_versions_v1 WHERE version_id=?',(vid,)).fetchone()[0]

def authoring_bundle(db):
    """PNG stays in runtime SQLite; do not forge SVGs to satisfy authoring schema."""
    docs=[];refs=[]
    for row in db.execute('SELECT version_id FROM cdnc_question_versions_v1 ORDER BY version_id'):
        value=info(db,row[0]);lesson=copy.deepcopy(value['lesson'])
        lesson.setdefault('eyebrow','Toán lớp '+str(value['grade']))
        lesson['source']['runtimeAssets']=copy.deepcopy(value['assetRefs'])
        def portable(blocks):
            return [{'type':'text','text':b['text']}if b.get('type')=='math'and any(tag in b.get('mathml','')for tag in ('<mover>','<munder>'))else b for b in blocks if b.get('type')!='media']
        lesson['prompt']=portable(lesson['prompt'])
        for part in lesson['sections']:part['blocks']=portable(part['blocks'])
        docs.append(lesson);refs.extend(value['assetRefs'])
    return {'schemaVersion':1,'lessons':docs,'assets':[],'runtimeAssets':refs,'note':'PNG originals retained in cdnc_question_assets_v1/local_lesson_assets; no fabricated SVG conversion.'}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--database',required=True);parser.add_argument('--bundle',required=True);parser.add_argument('--authoring-output');args=parser.parse_args()
    with api.connect(args.database,True)as db:
        result=import_bundle(db,args.bundle)
        if args.authoring_output:Path(args.authoring_output).write_text(json.dumps(authoring_bundle(db),ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(result,ensure_ascii=False))
