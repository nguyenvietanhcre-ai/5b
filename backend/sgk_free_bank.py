"""Explicitly imported Free SGK bank. Does not seed, buy credits, or attest teacher review."""
from .schema_capabilities import schema_probe
import argparse,base64,hashlib,hmac,json,re,secrets,sqlite3
from pathlib import Path
from copy import deepcopy
from . import platform_api as api
from .question_access import digest as pin_digest, version
from .lesson_library import validate_svg
from .sgk_editorial import current as editorial

def packed(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))

def option_display_map(metadata):
    options,displays=metadata.get('options'),metadata.get('optionDisplay')
    if not isinstance(options,list) or not isinstance(displays,list) or len(options)!=len(displays):return {}
    if any(not isinstance(value,str) for value in options+displays) or len(set(options))!=len(options):return {}
    return dict(zip(options,displays))

def aligned_option_display(metadata,options):
    by_value=option_display_map(metadata)
    return [by_value.get(value,value) for value in options]

def align_question_options(question):
    by_value=question.get('optionDisplayByValue')
    if isinstance(by_value,dict) and isinstance(question.get('options'),list):
        question['optionDisplay']=[by_value.get(value,value) for value in question['options']]

def annotate_presentation(question,metadata):
    question.update({k:metadata[k] for k in ('promptLines','dataTable','curriculum') if k in metadata})
    if 'optionDisplay' in metadata:
        question['optionDisplayByValue']=option_display_map(metadata)
        align_question_options(question)
def content_pin(v,metadata,image_sha):return hashlib.sha256((pin_digest(v)+'\n'+metadata+'\n'+(image_sha or '')).encode()).hexdigest()
def exists(db):return bool(schema_probe(db,'sgk_free_questions').fetchone())
def active(db):
    return exists(db) and bool(db.execute('SELECT 1 FROM sgk_free_batches WHERE active=1').fetchone())
def namespace(db):
    if not active(db):return None
    if schema_probe(db,'sgk_editorial_patches').fetchone():
        patch=db.execute('SELECT sha256 FROM sgk_editorial_patches ORDER BY rowid DESC LIMIT 1').fetchone()
        if patch:return 'sgk-free:'+patch[0][:20]
    if edition:=editorial(db):return 'sgk-free:'+edition['sha256'][:20]
    return 'sgk-free:'+db.execute('SELECT sha256 FROM sgk_free_batches WHERE active=1').fetchone()[0][:20]

def info(db,identity):
    if not exists(db):return None
    from .sgk_lesson_supplements import info as supplement_info
    supplement=supplement_info(db,identity)
    if supplement:return supplement
    if editorial(db):
        item=db.execute('SELECT s.* FROM sgk_editorial_versions s JOIN sgk_editorial_batches b ON b.revision=s.edition WHERE s.version_id=? AND b.active=1',(identity,)).fetchone()
        if item:return item
    item=db.execute('SELECT s.* FROM sgk_free_questions s JOIN sgk_free_batches b ON b.revision=s.batch_revision WHERE s.version_id=? AND b.active=1',(identity,)).fetchone()
    return item
def allowed(db,identity,*,session=None,purpose='practice',public_game=False,**_):
    entry=info(db,identity)
    if entry is None:return None
    if db.execute("SELECT 1 FROM question_withdrawals_v1 w WHERE(w.source_kind='native'AND w.source_key=?)OR(w.source_kind='core'AND w.source_key=CAST((SELECT question_id FROM question_versions WHERE id=?)AS TEXT))",(str(identity),identity)).fetchone():return False
    if 'lesson_key' in entry.keys():
        v=version(db,identity)
        valid=bool(v and v['status']=='published' and entry['status']=='ready' and content_pin(v,entry['metadata_json'],entry['image_sha'])==entry['pin_sha256'])
        return bool(valid and (purpose=='self-study' or purpose=='practice' and session and session['student_id']))
    if editorial(db) and 'edition' not in entry.keys():return False
    if editorial(db) and entry['revision']!=db.execute('SELECT max(revision) FROM sgk_editorial_versions WHERE content_key=?',(entry['content_key'],)).fetchone()[0]:return False
    if not json.loads(entry['metadata_json'])['stem'].strip():return False
    v=version(db,identity)
    if entry['status']!='ready' or not v or v['status']!='published' or content_pin(v,entry['metadata_json'],entry['image_sha'])!=entry['pin_sha256']:return False
    if purpose=='self-study':return True
    if purpose in ('arena','group-games'):
        return bool(public_game and 'available_week' in entry.keys() and entry['available_week']<=api.academic()[1])
    return bool(purpose in ('practice','premium') and session and session['student_id'])
def math_blocks(text):
    result=[];last=0
    for match in re.finditer(r'(?<![\d/])(\d+(?:[ \u00a0]\d{3})*)/(\d+(?:[ \u00a0]\d{3})*)(?![\d/])',text):
        if match.start()>last:result.append({'type':'text','text':text[last:match.start()]})
        a,b=match[1].replace(' ',''),match[2].replace(' ','')
        result.append({'type':'math','latex':r'\frac{'+a+'}{'+b+'}', 'text':match[0], 'mathml':'<math xmlns="http://www.w3.org/1998/Math/MathML"><mfrac><mn>'+a+'</mn><mn>'+b+'</mn></mfrac></math>'});last=match.end()
    if last<len(text):result.append({'type':'text','text':text[last:]})
    return result or [{'type':'text','text':text}]
def image(db,sha,asset=None):
    if not sha:return None
    row=asset if asset is not None else db.execute('SELECT * FROM sgk_free_assets WHERE sha256=?',(sha,)).fetchone()
    if not row or hashlib.sha256(row['payload']).hexdigest()!=sha:raise api.APIError('Hình minh họa cần được kiểm tra lại.',503)
    from xml.etree import ElementTree as ET
    svg=ET.fromstring(row['payload']);description=svg.find('{http://www.w3.org/2000/svg}desc');title=svg.find('{http://www.w3.org/2000/svg}title')
    caption=''.join((description if description is not None else title).itertext()) if description is not None or title is not None else ''
    return {'dataUrl':'data:image/svg+xml;base64,'+base64.b64encode(row['payload']).decode(),'alt':row['alt'],'width':row['width'],'height':row['height'],'captionMode':'compact','caption':caption[:600]}
def public_question(db,row,review=False,assets=None):
    q=json.loads(row['metadata_json'])
    result={k:q[k] for k in ('id','revision','grade','stem','options','responseMode','topicTitle','sourceLevel')}
    result.update(text=q['stem'],prompt=math_blocks(q['stem']),contentKey=q['id'],solutionMode='summary',reviewStatus=q['reviewStatus'])
    annotate_presentation(result,q)
    if row['image_sha']:
        if assets is not None and row['image_sha']not in assets:raise api.APIError('Hình minh họa cần được kiểm tra lại.',503)
        result['sampleDiagram']=image(db,row['image_sha'],assets.get(row['image_sha'])if assets is not None else None)
    if review:result.update(answer=q['answer'],summary=q['summary'],solution=math_blocks(q['summary']),steps=[q['summary']],choiceRationales=q['choiceRationales'])
    return result
def rows(db,grade,level=None,topic='',*,lesson=None):
    # Published source facts only. The cache is bound to the current content
    # transaction/revision; permissions, ownership and wallets remain live.
    if lesson is not None:return _rows(db,grade,level,topic,lesson=lesson)
    from .practice_inventory_cache import get
    values=get(db,('sgk-rows',grade),lambda:[dict(r)for r in _rows(db,grade)])
    return [r for r in values if(level is None or r['source_level']==level)and(not topic or r['topic_key']==topic)]

def _rows(db,grade,level=None,topic='',*,lesson=None):
    if not active(db):return []
    sql="SELECT s.* FROM sgk_free_questions s JOIN sgk_free_batches b ON b.revision=s.batch_revision JOIN question_versions v ON v.id=s.version_id WHERE s.grade=? AND s.status='ready' AND b.active=1 AND v.status='published'"
    if editorial(db):sql="SELECT s.* FROM sgk_editorial_versions s JOIN sgk_editorial_batches b ON b.revision=s.edition JOIN question_versions v ON v.id=s.version_id WHERE s.grade=? AND s.status='ready' AND b.active=1 AND v.status='published' AND s.revision=(SELECT max(n.revision) FROM sgk_editorial_versions n WHERE n.content_key=s.content_key)"
    args=[grade]
    from .question_feedback import exclusions
    blocked,cores=exclusions(db)
    if blocked:sql+=' AND v.id NOT IN('+','.join('?'for _ in blocked)+')';args.extend(sorted(blocked))
    if cores:sql+=' AND v.question_id NOT IN('+','.join('?'for _ in cores)+')';args.extend(sorted(cores))
    if level is not None:sql+=' AND s.source_level=?';args.append(level)
    if topic:sql+=' AND s.topic_key=?';args.append(topic)
    if lesson is not None:sql+=" AND EXISTS(SELECT 1 FROM json_each(s.metadata_json,'$.lessonKeys')l WHERE l.value=?)";args.append(lesson)
    from .question_access import PIN_KEYS
    columns=','.join(('q.' if k in ('grade_id','topic_id') else 'v.')+k+' AS pin_'+k for k in PIN_KEYS)
    sql=sql.replace('SELECT s.*','SELECT s.*,'+columns,1).replace(' WHERE s.grade=?',' JOIN questions q ON q.id=v.question_id WHERE s.grade=?',1)
    return [r for r in db.execute(sql+' ORDER BY s.content_key',args).fetchall() if json.loads(r['metadata_json'])['stem'].strip() and content_pin({k:r['pin_'+k] for k in PIN_KEYS},r['metadata_json'],r['image_sha'])==r['pin_sha256']]
def catalogue(db,grade,*,available=None):
    if available is None:available=rows(db,grade)
    topics={}
    for r in available:
        if r['topic_key'] not in topics:
            q=json.loads(r['metadata_json']);topics[r['topic_key']]={'id':r['topic_key'],'title':q['topicTitle'],'count':0}
        topics[r['topic_key']]['count']+=1
    return {'enabled':bool(available),'grade':grade,'free':True,'responseMode':'choice','count':len(available),'topics':list(topics.values()),'teacherReview':'pending'}
def annotate(db,identity,q,submitted=False):
    entry=info(db,identity)
    if entry is None:return
    q.update(contentKey=entry['content_key'],solutionMode='summary',sourceLabel='Toán SGK')
    meta=json.loads(entry['metadata_json']);annotate_presentation(q,meta)
    if entry['image_sha']:q['sampleDiagram']=image(db,entry['image_sha'])
    if submitted:
        meta=json.loads(entry['metadata_json']);q.update(summary=meta['summary'],solution=math_blocks(meta['summary']),steps=[meta['summary']])
        if 'lesson_key' in entry.keys():q.update(solutionMode='detailed',sampleBand='sgk-lesson-supplement',thinking=meta['thinking'],keyPoint=meta['keyPoint'],choiceRationales=meta['choiceRationales'])
def game_rows(db,grade,level=None):
    # The client cannot expand the cutoff with scope=all or a forged week.
    # Fail closed on legacy packs without a verified weekly mapping.
    if not editorial(db):return []
    from .game_bank_cache import rows as cached_rows
    return cached_rows(db,grade,level)

def game_candidates(db,grade,levels):
    # game_rows is bound to this transaction's source revision and week. Its
    # rows already passed the active/latest/published/ready/stem/content-pin
    # checks in rows(); repeating allowed() for every selected Free question
    # adds about twelve SQL round trips per item while holding the writer.
    # Supplements take precedence in info() and never belong to game pools.
    # Read that exclusion live: supplement edits need no cached permission.
    from .sgk_lesson_supplements import exists as supplements_exist
    excluded={r[0] for r in db.execute('SELECT version_id FROM sgk_lesson_supplements_v1')} if supplements_exist(db) else set()
    return [r for level in levels for r in game_rows(db,grade,level) if r['version_id'] not in excluded]

def game_questions(db,grade,difficulty=0,scope='weekly',count=20):
    if not active(db):return None
    levels=(-1,0) if difficulty==0 else (min(1,difficulty-1),)
    pool=game_candidates(db,grade,levels)
    candidates=[];seen=set();secrets.SystemRandom().shuffle(pool)
    for r in pool:
        meta=json.loads(r['metadata_json']);signature=packed([meta['stem'],sorted(meta['options'])])
        if signature in seen:continue
        seen.add(signature);q=public_question(db,r,False)
        # Rationale/solutions are never included in the engine's public projection.
        q.pop('prompt',None);q.update(answer=meta['answer'],answerKind='text',difficulty=meta['difficulty']-1,steps=[meta['summary']],gradingRule={'answer':meta['answer'],'answerKind':'text','responseType':'choice'},questionVersionId=r['version_id'])
        candidates.append(q)
        if len(candidates)==count:return candidates
    raise api.APIError('Chưa đủ câu SGK đã học đến tuần '+str(api.academic()[1])+' trong phạm vi này. Lượt được giữ nguyên.',503)
def enrich_lessons(db,lessons):
    if not lessons or not active(db):return
    grade=lessons[0].get('grade');mapping={}
    for r in rows(db,grade):
        meta=json.loads(r['metadata_json'])
        for key in meta.get('lessonKeys',[]):
            if len(mapping.setdefault(key,[]))<3:mapping[key].append(r)
    chosen=[r for lesson in lessons if lesson.get('learningTrack')=='sgk'for r in mapping.get(lesson['id'],[])]
    assets=load_assets(db,chosen)
    for lesson in lessons:
        if lesson.get('learningTrack')!='sgk':continue
        lesson['freeSgkUrl']='/ngan-hang-toan-sgk/?lop='+str(grade)
        lesson['freeSgkExamples']=[public_question(db,r,True,assets) for r in mapping.get(lesson['id'],[])]

def load_assets(db,questions):
    shas=sorted({r['image_sha']for r in questions if r['image_sha']});assets={}
    for start in range(0,len(shas),70):
        chunk=shas[start:start+70]
        assets.update((r['sha256'],r)for r in db.execute('SELECT * FROM sgk_free_assets WHERE sha256 IN ('+','.join('?'for _ in chunk)+')',chunk))
    return assets
class GroupSource:
    approved=True;qa_only=False
    public_status='source-checked-teacher-pending';policy_status='user-authorized-localhost'
    @property
    def curriculum_week(self):return api.academic()[1]
    def __init__(self,path):
        self.path=path
        with api.connect(path) as db:
            self.revision=namespace(db)
    @property
    def questions(self):
        with api.connect(self.path) as db:
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            result=[]
            for g in range(1,6):
                pool=[r for r in game_rows(db,g) if r['source_level'] in (-1,0)]
                if len(pool)>=20:result.extend({'grade':g,'modes':['animal_race','capture_flag']} for _ in pool)
            return result
    def select(self,grade,mode):
        with api.connect(self.path) as db:
            db.execute('BEGIN')
            count=min(80,sum(r['source_level'] in (-1,0) for r in game_rows(db,grade)))
            if count<20:raise api.APIError('Chưa đủ câu SGK đã học đến tuần '+str(api.academic()[1])+'.',503)
            return game_questions(db,grade,0,'weekly',count)
def attach_server(server):
    with api.connect(server.database_path) as db:
        if not active(db):return
    from .group_game_bots import BotGroupGames
    server.group_games=BotGroupGames(GroupSource(server.database_path),policy_approved=True)

def dispatch(handler,method,path,body):
    """Browse/self-study are public; scored attempts use native auth, CSRF and quotas."""
    from urllib.parse import urlsplit,parse_qs
    if method=='POST' and not api.same_origin(handler):raise api.APIError('Nguồn yêu cầu không hợp lệ.',403)
    body=body or {};query=parse_qs(urlsplit(handler.path).query)
    with api.connect(handler.server.database_path,method=='POST' and path.endswith('/exams')) as db:
        if not active(db):raise api.APIError('Kho SGK đang được chuẩn bị.',503)
        if method=='GET' and path in ('/api/v1/free-sgk/catalogue','/api/v1/free-sgk/questions'):
            try:grade=int(query.get('grade',['1'])[0]);offset=int(query.get('offset',['0'])[0])
            except (ValueError,TypeError):raise api.APIError('Lớp hoặc trang không hợp lệ.')
            if grade not in range(1,6) or offset<0 or offset>10000:raise api.APIError('Lớp hoặc trang không hợp lệ.')
            if path.endswith('/catalogue'):return catalogue(db,grade),200
            topic=query.get('topic',[''])[0];level=query.get('level',[''])[0]
            if level not in ('','-1','0','1'):raise api.APIError('Mức câu hỏi không hợp lệ.')
            values=rows(db,grade,int(level) if level else None,topic)
            page=values[offset:offset+10];assets=load_assets(db,page)
            return {'questions':[public_question(db,r,assets=assets) for r in page],'total':len(values),'offset':offset,'limit':10},200
        if method=='POST' and path.endswith('/check'):
            if set(body)!={'id','answer'} or not isinstance(body['id'],str) or not isinstance(body['answer'],str):raise api.APIError('Chọn một đáp án hợp lệ.')
            r=db.execute('SELECT * FROM sgk_free_questions WHERE content_key=?',(body['id'],)).fetchone()
            if editorial(db):r=db.execute('SELECT s.* FROM sgk_editorial_versions s JOIN sgk_editorial_batches b ON b.revision=s.edition WHERE s.content_key=? AND b.active=1 ORDER BY s.revision DESC LIMIT 1',(body['id'],)).fetchone()
            if r is None or not allowed(db,r['version_id'],purpose='self-study'):raise api.APIError('Câu hỏi hiện chưa sẵn sàng.',404)
            meta=json.loads(r['metadata_json'])
            if body['answer'] not in meta['options']:raise api.APIError('Chọn một đáp án của câu hỏi.')
            return {'correct':body['answer']==meta['answer'],'review':public_question(db,r,True)},200
        if method=='POST' and path.endswith('/exams'):
            session=api.read_session(handler,db)
            if not session:raise api.APIError('Em hãy đăng nhập và chọn hồ sơ con để lưu bài luyện.',401)
            if not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):raise api.APIError('Phiên đăng nhập cần tải lại.',403)
            if set(body)-{'topic','difficulty','count','requestKey'}:raise api.APIError('Chỉ gửi phạm vi luyện SGK.')
            grade=api.grade_for_student(db,session['student_id'],session['birth_year'])
            topic=body.get('topic','')
            if topic not in {r['topic_key'] for r in rows(db,grade)}:raise api.APIError('Chọn chủ đề SGK thuộc lớp của em.')
            if body.get('difficulty',0) not in (0,1,2):raise api.APIError('Mức câu hỏi không hợp lệ.')
            from .system_settings import require_feature
            require_feature(db,'practice_open')
            exam=api.create_exam(db,session,{**body,'category':'content'},free_sgk=True)
            return {'exam':exam},200
        raise api.APIError('Không tìm thấy chức năng.',404)

def boss_questions(db,revision=None,count=100):
    """Local user-authorized adapter; never manufactures a teacher attestation."""
    if not active(db):return None,()
    if not editorial(db):return None,()
    key=namespace(db).replace('sgk-free:','sgk-free-')
    if revision and revision!=key:return None,()
    from .question_access import PIN_KEYS
    from .boss_decks import balanced
    # Read and verify version pins in one join rather than one query per row.
    columns=','.join(('q.' if k in ('grade_id','topic_id') else 'v.')+k+' AS pin_'+k for k in PIN_KEYS)
    candidates=db.execute('SELECT s.*,'+columns+''' FROM sgk_editorial_versions s
        JOIN sgk_editorial_batches b ON b.revision=s.edition
        JOIN question_versions v ON v.id=s.version_id JOIN questions q ON q.id=v.question_id
        WHERE b.active=1 AND s.status='ready' AND v.status='published' AND s.available_week<=?
        AND s.revision=(SELECT max(n.revision) FROM sgk_editorial_versions n WHERE n.content_key=s.content_key)
        ORDER BY s.content_key''',(api.academic()[1],)).fetchall()
    valid=[]
    for r in candidates:
        meta=json.loads(r['metadata_json'])
        pin={k:r['pin_'+k] for k in PIN_KEYS}
        if meta['stem'].strip() and content_pin(pin,r['metadata_json'],r['image_sha'])==r['pin_sha256']:
            valid.append((r,meta))
    selected=[]
    for grade in range(1,6):
        subset=[dict(meta,text=meta['stem']) for r,meta in valid if r['grade']==grade]
        chosen={q['id'] for q in balanced(subset,count)}
        selected.extend((r,meta) for r,meta in valid if r['grade']==grade and meta['id'] in chosen)
    shas=tuple({r['image_sha'] for r,_ in selected if r['image_sha']})
    assets={r['sha256']:r for r in db.execute('SELECT * FROM sgk_free_assets WHERE sha256 IN ('+','.join('?' for _ in shas)+')',shas)} if shas else {}
    result=[]
    for r,meta in selected:
        q=public_question(db,r,assets=assets)
        q.update(answer=meta['answer'],purpose='boss',tier='free',answerKind='text',questionVersionId=r['version_id'])
        result.append(q)
    return key,tuple(result)

def export_lesson(db,identity):
    r=info(db,identity)
    if r is None:return None
    if content_pin(version(db,identity),r['metadata_json'],r['image_sha'])!=r['pin_sha256']:raise api.APIError('Phiên bản SGK cần kiểm tra lại.',503)
    q=json.loads(r['metadata_json'])
    if 'lesson_key' in r.keys():return q['lesson']
    return {'solutionMode':'summary','overview':[],'sections':[{'key':'summary','title':'Giải tóm tắt','blocks':[{'tag':'p','children':math_blocks(q['summary'])}]}]}

def export_asset(db,identity,sha):
    r=info(db,identity)
    if r is None or r['image_sha']!=sha:return None
    image(db,sha)
    return db.execute('SELECT mime,payload FROM sgk_free_assets WHERE sha256=?',(sha,)).fetchone()

def import_pack(database,path,expected):
    from .database import initialize
    raw=Path(path).read_bytes();sha=hashlib.sha256(raw).hexdigest()
    if sha!=expected:raise ValueError('Package hash changed after validation')
    pack=json.loads(raw)
    if pack['authorization']!='user-confirmed-localhost' or pack['teacherReview']!='pending':raise ValueError('Explicit local-use authorization required')
    if len(pack['rows'])!=5595 or len(pack['questions'])!=5295:raise ValueError('Incomplete source package')
    for q in pack['questions']:
        if not 2<=len(q['options'])<=4 or len(set(q['options']))!=len(q['options']) or q['answer'] not in q['options']:raise ValueError('Invalid MCQ '+q['id'])
        if q['access']!='free' or q['responseMode']!='choice':raise ValueError('Only Free MCQ supported')
        from .rich_content import validate_blocks
        validate_blocks(math_blocks(q['stem']));validate_blocks(math_blocks(q['summary']))
    for sha_key,asset in pack['assets'].items():
        value=asset['text'].encode();validate_svg(value)
        if hashlib.sha256(value).hexdigest()!=sha_key:raise ValueError('Diagram checksum mismatch')
    initialize(Path(database))
    with api.connect(Path(database),True) as db:
        previous=db.execute('SELECT sha256 FROM sgk_free_batches WHERE revision=?',(pack['revision'],)).fetchone()
        if previous:
            if previous[0]!=sha:raise ValueError('Immutable batch conflict: create a new revision')
            return {'alreadyImported':True,'sourceRows':5595}
        if db.execute('SELECT 1 FROM sgk_free_batches WHERE active=1').fetchone():raise ValueError('Existing active source requires an explicit revision update')
        db.execute('INSERT INTO sgk_free_batches VALUES(?,?,?,?,1,?)',(pack['revision'],sha,pack['authorization'],'pending',api.stamp()))
        for key,asset in pack['assets'].items():db.execute('INSERT INTO sgk_free_assets VALUES(?,?,?,?,?,?,?)',(key,'image/svg+xml',asset['text'].encode(),asset['alt'],asset['width'],asset['height'],packed(asset.get('scene',{}))))
        for source in pack['rows']:db.execute('INSERT INTO sgk_free_source_rows VALUES(?,?,?,?,?,?,?,?)',(source['id'],pack['revision'],source['grade'],source['row'],source['canonicalId'],source['status'],source.get('reason',''),packed(source)))
        for q in pack['questions']:
            topic=db.execute('SELECT id FROM topics WHERE grade_id=? AND client_key=?',(q['grade'],q['topicKey'])).fetchone()
            tid=topic[0] if topic else db.execute('INSERT INTO topics(grade_id,title,client_key) VALUES(?,?,?)',(q['grade'],q['topicTitle'],q['topicKey'])).lastrowid
            if db.execute('SELECT 1 FROM questions WHERE question_code=?',(q['id'],)).fetchone():raise ValueError('Question identity already exists')
            qid=db.execute('INSERT INTO questions(grade_id,topic_id,question_code) VALUES(?,?,?)',(q['grade'],tid,q['id'])).lastrowid
            rule={'answer':q['answer'],'answerKind':'text','responseType':'choice','choiceRationales':q['choiceRationales']}
            vid=db.execute('INSERT INTO question_versions(question_id,revision,difficulty,curriculum_week,prompt_json,grading_rule_json,solution_steps_json,hints_json,status,options_json) VALUES(?,1,?,35,?,?,?,?,?,?)',(qid,q['difficulty'],packed(math_blocks(q['stem'])),packed(rule),packed(math_blocks(q['summary'])),'[]','published' if q['status']=='ready' else 'draft',packed(q['options']))).lastrowid
            db.execute('INSERT INTO sgk_free_questions VALUES(?,?,?,?,?,?,?,?,?,?)',(q['id'],pack['revision'],vid,q['grade'],q['topicKey'],q['sourceLevel'],q['status'],content_pin(version(db,vid),packed(q),q['imageSha']),packed(q),q['imageSha']))
        if db.execute('PRAGMA foreign_key_check').fetchall():raise ValueError('Foreign-key failure')
        return {'sourceRows':5595,'canonicalMcq':5295,'ready':sum(q['status']=='ready' for q in pack['questions']),'pending':sum(q['status']!='ready' for q in pack['questions']),'aliases':300,'assets':len(pack['assets'])}
def main():
    p=argparse.ArgumentParser();p.add_argument('package');p.add_argument('--database',required=True);p.add_argument('--expected-sha256',required=True);p.add_argument('--local-only',action='store_true',required=True);a=p.parse_args()
    print(json.dumps(import_pack(a.database,a.package,a.expected_sha256)))
if __name__=='__main__':main()
