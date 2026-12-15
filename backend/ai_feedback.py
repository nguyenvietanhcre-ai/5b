"""Local VIP feedback workflow with an optional synthetic-only Responses adapter."""
import ast
import base64
import binascii
import hashlib
import json
import re
import secrets
from fractions import Fraction
from pathlib import Path
from . import platform_api as api

POLICY = 'mock-rubric-v1'
MAX_IMAGE = 2 * 1024 * 1024
DAILY_LIMIT = 10
TOTAL_LIMIT = 100
SCHEMA = '''
CREATE TABLE IF NOT EXISTS ai_attempts (
 id TEXT PRIMARY KEY, student_id INTEGER NOT NULL, request_key TEXT NOT NULL,
 payload_hash TEXT NOT NULL, problem_key TEXT NOT NULL, snapshot TEXT NOT NULL,
 mode TEXT NOT NULL CHECK(mode IN ('typed','image')), text TEXT NOT NULL,
 image BLOB, mime TEXT, created_at TEXT NOT NULL, submitted_at TEXT,
 state TEXT NOT NULL CHECK(state IN ('draft','done','needs_review')),
 result TEXT, policy TEXT NOT NULL, UNIQUE(student_id,request_key)
);
CREATE INDEX IF NOT EXISTS ai_history ON ai_attempts(student_id,created_at DESC,id);
CREATE TABLE IF NOT EXISTS ai_usage (student_id INTEGER NOT NULL,day TEXT NOT NULL,used INTEGER NOT NULL,PRIMARY KEY(student_id,day));
CREATE TRIGGER IF NOT EXISTS ai_final_immutable BEFORE UPDATE ON ai_attempts
 WHEN OLD.submitted_at IS NOT NULL BEGIN SELECT RAISE(ABORT,'Final feedback is immutable'); END;
'''

def criterion(title, expressions, answer, correction):
    return {'title':title, 'expressions':expressions, 'answer':str(answer), 'points':5, 'correction':correction}

PROBLEMS = {
 'g1-add': {'grade':1,'title':'Thêm những bông hoa','prompt':'Có 8 bông hoa, thêm 5 bông hoa. Có tất cả bao nhiêu bông hoa?',
  'thinking':'Em thử nghĩ: thêm hoa thì số bông hoa tăng hay giảm?', 'insight':'Gộp hai nhóm hoa bằng phép cộng.',
  'detail':['Có tất cả: 8 + 5 = 13 (bông hoa).','Đáp số: 13 bông hoa.','Thử lại: 13 − 5 = 8, đúng số hoa ban đầu.'],
  'sample':'Có tất cả số bông hoa là:\n8 + 5 = 13 (bông hoa)\nĐáp số: 13 bông hoa.',
  'rubric':[criterion('Phép cộng số hoa',['8+5','5+8'],13,'Gộp 8 bông với 5 bông: 8 + 5 = 13 bông hoa.')]},
 'g2-books': {'grade':2,'title':'Góc sách của lớp','prompt':'Giá có 52 quyển sách. Các bạn mượn 18 quyển, rồi trả lại 7 quyển. Lúc này giá có bao nhiêu quyển sách?',
  'thinking':'Em thử nghĩ: sau khi mượn, số sách thay đổi thế nào? Sau khi trả thì sao?', 'insight':'Thực hiện lần lượt: bớt số sách mượn, thêm số sách trả.',
  'detail':['Sau khi mượn, giá còn: 52 − 18 = 34 (quyển).','Sau khi trả, giá có: 34 + 7 = 41 (quyển).','Đáp số: 41 quyển sách.','Thử lại: 41 − 7 + 18 = 52, đúng số ban đầu.'],
  'sample':'Sau khi mượn còn:\n52 - 18 = 34 (quyển)\nSau khi trả có:\n34 + 7 = 41 (quyển)\nĐáp số: 41 quyển sách.',
  'rubric':[criterion('Số sách sau khi mượn',['52-18'],34,'Lấy số sách ban đầu trừ số sách đã mượn: 52 − 18 = 34.'),criterion('Số sách sau khi trả',['34+7','7+34','52-18+7'],41,'Thêm 7 quyển được trả: 34 + 7 = 41.')]},
 'g3-perimeter': {'grade':3,'title':'Viền khung tranh','prompt':'Một khung tranh hình chữ nhật dài 12 cm, rộng 8 cm. Tính chu vi khung tranh.',
  'thinking':'Em thử nghĩ: chu vi là độ dài những cạnh nào cộng lại?', 'insight':'Chu vi bằng tổng chiều dài và chiều rộng nhân 2, hoặc cộng đủ bốn cạnh.',
  'detail':['Chu vi khung tranh là: (12 + 8) × 2 = 40 (cm).','Đáp số: 40 cm.','Thử lại: 12 + 8 + 12 + 8 = 40 (cm).'],
  'sample':'Chu vi khung tranh là:\n(12 + 8) × 2 = 40 (cm)\nĐáp số: 40 cm.',
  'rubric':[criterion('Tính đủ độ dài bốn cạnh',['(12+8)*2','(8+12)*2','2*(12+8)','12+8+12+8','12*2+8*2','2*12+2*8'],40,'Chu vi gồm đủ bốn cạnh: (12 + 8) × 2 = 40 cm.')]},
 'g4-sum-diff': {'grade':4,'title':'Hai giỏ cam','prompt':'Hai giỏ có tổng cộng 48 quả cam. Giỏ lớn nhiều hơn giỏ nhỏ 12 quả. Hỏi mỗi giỏ có bao nhiêu quả?',
  'thinking':'Em thử nghĩ: bớt phần nhiều hơn ở giỏ lớn thì hai giỏ còn lại thế nào?', 'insight':'Bớt hiệu khỏi tổng, chia 2 để tìm số bé; lấy số bé cộng hiệu để tìm số lớn.',
  'detail':['Giỏ nhỏ có: (48 − 12) : 2 = 18 (quả).','Giỏ lớn có: 18 + 12 = 30 (quả).','Đáp số: giỏ nhỏ 18 quả, giỏ lớn 30 quả.','Thử lại: 18 + 30 = 48; 30 − 18 = 12, đúng cả tổng và hiệu.'],
  'sample':'Giỏ nhỏ có:\n(48 - 12) : 2 = 18 (quả)\nGiỏ lớn có:\n18 + 12 = 30 (quả)\nĐáp số: giỏ nhỏ 18 quả, giỏ lớn 30 quả.',
  'rubric':[criterion('Tìm giỏ nhỏ',['(48-12)/2','48-30'],18,'Bớt phần hơn rồi chia đều: (48 − 12) : 2 = 18.'),criterion('Tìm giỏ lớn',['18+12','12+18','48-18','(48+12)/2'],30,'Giỏ lớn có 18 + 12 = 30 quả.')]},
 'g5-fraction': {'grade':5,'title':'Phần vườn trồng hoa','prompt':'Một khu vườn có 3/4 diện tích trồng hoa hồng và 1/8 diện tích trồng hoa cúc, hai phần không chồng nhau. Hỏi phần diện tích còn lại chiếm bao nhiêu diện tích khu vườn?',
  'thinking':'Em thử nghĩ: cả khu vườn là mấy phần? Cần tìm phần đã trồng trước hay phần còn lại trước?', 'insight':'Quy đồng để cộng hai phần đã trồng, rồi lấy 1 trừ phần đó.',
  'detail':['Phần đã trồng là: 3/4 + 1/8 = 7/8 (diện tích vườn).','Phần còn lại là: 1 − 7/8 = 1/8 (diện tích vườn).','Đáp số: 1/8 diện tích khu vườn.','Thử lại: 3/4 + 1/8 + 1/8 = 1, đúng cả khu vườn.'],
  'sample':'Phần đã trồng là:\n3/4 + 1/8 = 7/8\nPhần còn lại là:\n1 - 7/8 = 1/8\nĐáp số: 1/8 diện tích khu vườn.',
  'rubric':[criterion('Tìm phần đã trồng',['3/4+1/8','1/8+3/4','6/8+1/8'], '7/8','Quy đồng: 3/4 = 6/8; 6/8 + 1/8 = 7/8.'),criterion('Tìm phần còn lại',['1-7/8','1-(3/4+1/8)','1-3/4-1/8','8/8-7/8'], '1/8','Cả vườn là 1; phần còn lại là 1 − 7/8 = 1/8.')]}
}
from .ai_problem_remainders import PROBLEM as REMAINDERS_TEST
PROBLEMS[REMAINDERS_TEST['key']] = REMAINDERS_TEST

for _key,_problem in PROBLEMS.items():
    _problem.update(key=_key,review='pending',synthetic=True)
    _problem.setdefault('revision',2)
    _problem.setdefault('source','Bài tự biên soạn phục vụ kiểm thử')
    _problem['detail']=[line for line in _problem['detail'] if not line.startswith('Thử lại:')]
    if len(_problem['rubric'])==1:_problem['rubric'][0]['points']=10

def normalized(value):
    return re.sub(r'\s+', '', value).translate(str.maketrans({'×':'*','x':'*','÷':'/',':':'/','−':'-','–':'-',',':'.'}))

def arithmetic(value):
    """Bounded arithmetic only. Never eval/execute submitted expressions."""
    if len(value)>100 or not re.fullmatch(r'[0-9+*/().\- ]+',value):raise ValueError('expression')
    tree=ast.parse(value,mode='eval')
    if sum(1 for _ in ast.walk(tree))>40:raise ValueError('complexity')
    def read(node):
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):result=Fraction(str(node.value))
        elif isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):result=read(node.operand)*(1 if isinstance(node.op,ast.UAdd) else -1)
        elif isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Add,ast.Sub,ast.Mult,ast.Div)):
            a,b=read(node.left),read(node.right)
            result=a+b if isinstance(node.op,ast.Add) else a-b if isinstance(node.op,ast.Sub) else a*b if isinstance(node.op,ast.Mult) else a/b
        else:raise ValueError('operator')
        if abs(result)>10**9 or result.denominator>10**9:raise ValueError('range')
        return result
    return read(tree.body)

def mock_feedback(problem, text):
    evidence=[]
    # Each source line must contain a single, recognizable arithmetic equality.
    for line_number,line in enumerate(text.splitlines(),1):
        if line.count('=')!=1:continue
        m=re.search(r'([0-9()+*/×x÷:.,\s−–\-]+)=\s*([0-9]+(?:[.,][0-9]+)?(?:\s*/\s*[0-9]+)?)',line)
        if not m:continue
        if re.search(r'[0-9=+*/×÷−–\-]',line[m.end():]):continue
        left,right=normalized(m[1]),normalized(m[2])
        try:actual=arithmetic(left);written=arithmetic(right)
        except (ValueError,SyntaxError,ZeroDivisionError,OverflowError):continue
        evidence.append({'line':line_number,'quote':line[:500], 'left':left,'value':written,'valid':actual==written})
    marks=[]
    for item in problem['rubric']:
        matches=[e for e in evidence if e['left'] in item['expressions']]
        good=bool(matches) and all(e['valid'] and e['value']==Fraction(item['answer']) for e in matches)
        status='correct' if good else 'incorrect' if matches else 'unrecognized'
        marks.append({'title':item['title'],'status':status,'earned':item['points'] if good else 0 if matches else None,
                      'possible':item['points'],'evidence':[{'line':e['line'],'quote':e['quote']} for e in matches],
                      'comment':('Phép tính này khớp tiêu chí thử nghiệm.' if good else item['correction'] if matches else 'Bộ mô phỏng chưa nhận diện được bước này. Chưa kết luận đúng/sai.')})
    complete=all(m['status']!='unrecognized' for m in marks)
    return {'provider':'mock','policy':POLICY,'score':sum(m['earned'] for m in marks) if complete else None,'total':10,
            'status':'done' if complete else 'needs_review','criteria':marks,
            'summary':'Đã đối chiếu các phép tính nhận diện được.' if complete else 'Chưa đủ bằng chứng để chấm điểm toàn bài.',
            'limitations':['Kết quả mô phỏng, không phải AI thật hoặc điểm chính thức.','Chỉ kiểm các phép tính mẫu; chưa đánh giá đầy đủ lập luận, đơn vị, cách trình bày hoặc nét chữ.','Cách giải chưa được nhận diện không bị kết luận là sai.'],
            'sections':[{'title':'Định hướng tư duy','text':problem['thinking']},{'title':'Điểm mấu chốt','text':problem['insight']},{'title':'Bài giải chi tiết','steps':problem['detail']}],
            'usage':{'externalCalls':0,'cost':0,'currency':'USD'}}

def problem_view(problem):
    return {k:problem[k] for k in ('key','revision','grade','title','prompt','source','review','synthetic')}

def validate_text(body,key='text'):
    if not isinstance(body,dict):raise api.APIError('Dữ liệu bài nộp không hợp lệ.')
    value=body.get(key)
    if not isinstance(value,str) or not 1<=len(value.strip())<=6000 or '\x00' in value:raise api.APIError('Lời giải cần từ 1 đến 6.000 ký tự.')
    return value.strip()

def image_payload(value):
    if not isinstance(value,dict) or set(value)!={'mime','data'}:raise api.APIError('Ảnh không hợp lệ.')
    mime=value['mime'];encoded=value['data']
    if mime not in ('image/png','image/jpeg','image/webp') or not isinstance(encoded,str) or len(encoded)>4*((MAX_IMAGE+2)//3):raise api.APIError('Chọn JPG, PNG hoặc WebP tối đa 2 MB.',413)
    try:raw=base64.b64decode(encoded,validate=True)
    except (binascii.Error,ValueError):raise api.APIError('Dữ liệu ảnh không hợp lệ.')
    ok=raw.startswith(b'\x89PNG\r\n\x1a\n') if mime=='image/png' else raw.startswith(b'\xff\xd8\xff') if mime=='image/jpeg' else raw.startswith(b'RIFF') and raw[8:12]==b'WEBP'
    if not raw or len(raw)>MAX_IMAGE or not ok:raise api.APIError('Nội dung ảnh không khớp định dạng hoặc quá 2 MB.')
    return raw,mime

def owned(db,sid,identity):
    row=db.execute('SELECT * FROM ai_attempts WHERE id=? AND student_id=?',(identity,sid)).fetchone()
    if not row:raise api.APIError('Không tìm thấy bài nộp của em.',404)
    return row

def view(row):
    from .solution_presentation import sections
    result=json.loads(row['result']) if row['result'] else None
    if result:result={**result,'sections':sections(result.get('sections',[]))}
    return {'id':row['id'],'problem':problem_view(json.loads(row['snapshot'])),'mode':row['mode'],'text':row['text'],
            'hasImage':row['image'] is not None,'createdAt':row['created_at'],'submittedAt':row['submitted_at'],
            'state':row['state'],'result':result,'provider':result['provider'] if result else 'pending',
            'ocrStatus':'manual_required' if row['mode']=='image' else None}

def create(db,sid,grade,body):
    if not isinstance(body,dict) or set(body)-{'problemKey','mode','text','image','requestKey'}:raise api.APIError('Trường dữ liệu không hợp lệ.')
    key=body.get('requestKey');problem=PROBLEMS.get(body.get('problemKey')) if isinstance(body.get('problemKey'),str) else None
    if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,100}',key):raise api.APIError('Mã yêu cầu không hợp lệ.')
    if not problem or problem['grade']!=grade and not problem.get('sharedTest'):raise api.APIError('Bài thử chưa phù hợp với khối của em.',404)
    mode=body.get('mode');raw=mime=None
    if mode=='typed':
        if 'image' in body:raise api.APIError('Lời giải gõ không nhận ảnh.')
        text=validate_text(body)
    elif mode=='image':
        raw,mime=image_payload(body.get('image'));text=body.get('text','')
        if text!='':raise api.APIError('Hãy kiểm tra và nhập nội dung ảnh ở bước tiếp theo.')
    else:raise api.APIError('Chọn ảnh hoặc lời giải gõ.')
    digest=hashlib.sha256(api.packed({'problem':problem,'mode':mode,'text':text,'imageHash':hashlib.sha256(raw).hexdigest() if raw else None}).encode()).hexdigest()
    previous=db.execute('SELECT * FROM ai_attempts WHERE student_id=? AND request_key=?',(sid,key)).fetchone()
    if previous:
        if previous['payload_hash']!=digest:raise api.APIError('Mã yêu cầu đã dùng cho nội dung khác.',409)
        return view(previous)
    day=api.stamp(api.now().astimezone(api.VN).replace(hour=0,minute=0,second=0,microsecond=0))
    used=db.execute('SELECT used FROM ai_usage WHERE student_id=? AND day=?',(sid,day)).fetchone()
    if used and used[0]>=DAILY_LIMIT:raise api.APIError('Bản thử giới hạn 10 bài mỗi ngày.',429)
    if db.execute('SELECT count(*) FROM ai_attempts WHERE student_id=?',(sid,)).fetchone()[0]>=TOTAL_LIMIT:raise api.APIError('Bản thử đã đủ 100 bài lưu. Hãy xóa bài cũ để tiếp tục.',429)
    identity=secrets.token_hex(16)
    db.execute('INSERT INTO ai_attempts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(identity,sid,key,digest,problem['key'],api.packed(problem),mode,text,raw,mime,api.stamp(),None,'draft',None,POLICY))
    db.execute('INSERT INTO ai_usage VALUES(?,?,1) ON CONFLICT(student_id,day) DO UPDATE SET used=used+1',(sid,day))
    return view(owned(db,sid,identity))

def submit(db,sid,identity,body,provider=mock_feedback):
    if not isinstance(body,dict) or set(body)!={'text','confirmed'} or body['confirmed'] is not True:raise api.APIError('Hãy xác nhận lời giải trước khi chấm.')
    text=validate_text(body);row=owned(db,sid,identity)
    if row['submitted_at']:
        if row['text']!=text:raise api.APIError('Bài đã chấm; hãy tạo lần nộp mới nếu muốn sửa.',409)
        return view(row)
    # Store the confirmed transcription before calling the provider. Provider
    # failure must leave a recoverable draft with exactly the submitted text.
    db.execute('UPDATE ai_attempts SET text=? WHERE id=?',(text,identity));db.commit();db.execute('BEGIN IMMEDIATE')
    row=owned(db,sid,identity)
    if row['text']!=text:raise api.APIError('Nội dung bài đã thay đổi. Hãy mở lại bài trước khi chấm.',409)
    if row['submitted_at']:return view(row)
    # Never hold a DB write lock while a provider runs.
    db.commit()
    try:result=provider(json.loads(row['snapshot']),row['text'])
    except api.APIError:
        raise
    except Exception as error:
        raise api.APIError('Chưa thể chấm. Bài đã lưu; em có thể thử lại cùng bài.',503) from error
    db.execute('BEGIN IMMEDIATE') if not db.in_transaction else None
    row=owned(db,sid,identity)
    if row['text']!=text:raise api.APIError('Nội dung đã thay đổi trong lúc chấm; hãy mở lại bài.',409)
    if row['submitted_at']:
        if row['text']!=text:raise api.APIError('Bài đã được chấm với nội dung khác.',409)
        return view(row)
    if result.get('provider') not in ('mock','openai') or result.get('status') not in ('done','needs_review'):raise api.APIError('Kết quả chấm chưa hợp lệ; bài vẫn được giữ.',503)
    db.execute('UPDATE ai_attempts SET submitted_at=?,state=?,result=? WHERE id=?',(api.stamp(),result['status'],api.packed(result),identity))
    return view(owned(db,sid,identity))

def dispatch(handler,main_db,session,method,path,body):
    from .clean_library import enabled, NOTICE
    from . import ai_runtime as runtime
    if enabled() and not runtime.enabled():
        if method=='GET' and path=='/api/v1/ai-feedback':return {'available':False,'notice':NOTICE,'provider':'disabled','externalCalls':0,'problems':[],'history':[]}
        raise api.APIError(NOTICE,503)
    if getattr(handler.server,'native_python_backend',False) is not True:raise api.APIError('Bản thử chỉ chạy cục bộ.',404)
    allow_custom=runtime.author_test(handler)
    sid=session['student_id']
    if not sid:raise api.APIError('Hãy chọn hồ sơ con.',403)
    from .learning_update import membership
    if membership(main_db,session)=='Free':raise api.APIError('Bản thử chấm chữa dành cho hồ sơ có VIP hoặc VIP+.',403)
    grade=api.grade_for_student(main_db,sid,session['birth_year'])
    # Release the main learning DB lock before any network call.
    main_db.commit()
    # Dedicated local storage; never modifies official scores or study tables.
    store=Path(handler.server.database_path).parent/'ai-feedback-pilot.sqlite3'
    with api.connect(store,True) as db:
        # executescript would end the transaction; install once before locking.
        db.executescript(SCHEMA+runtime.SCHEMA);db.execute('BEGIN IMMEDIATE')
        base='/api/v1/ai-feedback'
        if method=='GET' and path.startswith(base+'/samples/'):
            sample_key=path.removeprefix(base+'/samples/')
            problem=PROBLEMS.get(sample_key)
            if not runtime.enabled() or not problem or problem['grade']!=grade and not problem.get('sharedTest'):raise api.APIError('Không có ảnh mẫu cho khối này.',404)
            return {'image':{'mime':'image/png','data':base64.b64encode(runtime.fixture_image(problem)).decode()}}
        if method=='GET' and path==base:
            return {**runtime.metadata(allow_custom),'problems':[{**problem_view(p),'sample':p['sample'],'samples':runtime.variants(p)} for p in PROBLEMS.values() if p['grade']==grade or p.get('sharedTest')],
                    'dailyLimit':DAILY_LIMIT,'history':[view(r) for r in db.execute('SELECT * FROM ai_attempts WHERE student_id=? ORDER BY created_at DESC,id DESC LIMIT 100',(sid,))]}
        if method=='POST' and path==base+'/attempts':
            if runtime.enabled():body=runtime.validate_create(body,PROBLEMS.get(body.get('problemKey')) if isinstance(body,dict) else None,allow_custom)
            return {'attempt':create(db,sid,grade,body)}
        m=re.fullmatch(re.escape(base)+r'/attempts/([a-f0-9]{32})(?:/(submit|image|delete|transcribe))?',path)
        if m:
            row=owned(db,sid,m[1])
            if method=='GET' and not m[2]:return {'attempt':view(row)}
            if method=='GET' and m[2]=='image':
                if row['image'] is None:raise api.APIError('Bài không có ảnh.',404)
                return {'image':{'mime':row['mime'],'data':base64.b64encode(row['image']).decode()}}
            if method=='POST' and m[2]=='transcribe':
                if not runtime.enabled():raise api.APIError('Chưa bật đọc ảnh.',503)
                if body!={}:raise api.APIError('Thao tác đọc ảnh không nhận trường bổ sung.')
                return {'transcription':runtime.transcribe(db,row,allow_custom)}
            if method=='POST' and m[2]=='submit':
                if runtime.enabled():runtime.validate_submission(db,row,validate_text(body),allow_custom)
                if runtime.enabled() and runtime.provider.configured() and not runtime.provider.ready():
                    raise api.APIError('OpenAI chưa sẵn sàng. Không chấm mô phỏng thay kết quả API.',503)
                if runtime.enabled() and runtime.provider.ready():
                    result_provider=lambda problem,text: runtime.grade(db,owned(db,sid,m[1]),text,allow_custom)
                else:result_provider=mock_feedback
                return {'attempt':submit(db,sid,m[1],body,result_provider)}
            if method=='POST' and m[2]=='delete':
                if not isinstance(body,dict) or set(body)!={'confirmed'} or body['confirmed'] is not True:raise api.APIError('Hãy xác nhận xóa bài.')
                db.execute('UPDATE ai_calls SET result=NULL WHERE attempt_id=?',(m[1],))
                db.execute('DELETE FROM ai_attempts WHERE id=? AND student_id=?',(m[1],sid));return {'deleted':True}
        raise api.APIError('Không tìm thấy thao tác.',404)
