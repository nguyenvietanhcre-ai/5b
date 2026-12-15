"""Synthetic-only activation gate, durable call claims and conservative spend reservations."""
import hashlib
import json
import os
import secrets
from pathlib import Path
from . import ai_provider as provider
from . import platform_api as api

SCHEMA='''CREATE TABLE IF NOT EXISTS ai_calls (
 attempt_id TEXT NOT NULL, operation TEXT NOT NULL, claim TEXT NOT NULL,
 digest TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL,
 reservation REAL NOT NULL, result TEXT, PRIMARY KEY(attempt_id,operation));'''
RESERVATION=.25

def enabled():return os.environ.get('MAM_TOAN_AI_ENABLED')=='1'

def author_test(handler):
    # This author-operated test surface exists only on the native local backend.
    return enabled() and provider.configured() and getattr(handler.server,'native_python_backend',False) is True

def metadata(allow_custom=False):
    connected=provider.ready()
    intended=provider.configured()
    return {'available':True,'provider':'openai' if connected else 'unavailable' if intended else 'mock','syntheticOnly':not allow_custom,'localAuthorTest':allow_custom,'maxOriginalImageMB':10,
            'ocrAvailable':connected,'externalCalls':0,
            'notice':('OpenAI API · Tải ảnh hoặc nhập cách làm để chấm theo biểu điểm.' if allow_custom else 'OpenAI API · Bài làm mẫu' if connected else
                      'OpenAI chưa sẵn sàng. Chưa thể chấm bằng API; không chuyển sang mô phỏng.' if intended else
                      'Chưa có API key an toàn. Bản thử dùng mô phỏng, không gửi ra OpenAI.'),
            'callReservationUSD':RESERVATION,'dailyReservationLimitUSD':1,'monthlyReservationLimitUSD':5}

def variants(problem):
    if problem.get('samples'):return problem['samples']
    return [problem['sample'],problem['sample'].splitlines()[0]+'\n'+problem['rubric'][0]['expressions'][0]+' = 0',
            problem['sample'].splitlines()[0]]

def fixture_image(problem):
    return (Path(__file__).parent/'ai_fixtures'/(problem['key']+'.png')).read_bytes()

def normalize_image(value):
    from .ai_feedback import image_payload
    from PIL import Image,ImageOps,UnidentifiedImageError
    import io,warnings
    raw,mime=image_payload(value)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as original:
                if original.width*original.height>16_000_000 or original.format not in ('PNG','JPEG','WEBP'):
                    raise ValueError('image bounds')
                original.load()
                image=ImageOps.exif_transpose(original).convert('RGB')
                image.thumbnail((2200,2200),Image.Resampling.LANCZOS)
                output=io.BytesIO();image.save(output,format='JPEG',quality=90,optimize=True)
        data=output.getvalue()
        if len(data)>2*1024*1024:raise ValueError('image bytes')
    except (OSError,ValueError,UnidentifiedImageError,Image.DecompressionBombWarning,Image.DecompressionBombError) as error:
        raise api.APIError('Ảnh không đọc được hoặc quá lớn. Hãy chọn ảnh JPG, PNG hoặc WebP rõ nét.',400) from error
    import base64
    return {'mime':'image/jpeg','data':base64.b64encode(data).decode()}

def validate_create(body,problem,allow_custom=False):
    """No arbitrary user data enters this pilot, even in offline mode."""
    if not problem:raise api.APIError('Bài mẫu không tồn tại.')
    if allow_custom:
        if body.get('mode')=='image' and body.get('sampleImage') is not True:
            return {**body,'image':normalize_image(body.get('image'))}
        if body.get('mode')=='typed':
            from .ai_feedback import validate_text
            validate_text(body)
            return body
    if body.get('mode')=='image':
        if body.get('sampleImage') is not True or body.get('image') is not None:raise api.APIError('Hãy dùng ảnh mẫu do máy chủ cung cấp.',403)
        import base64
        body={**body,'image':{'mime':'image/png','data':base64.b64encode(fixture_image(problem)).decode()}}
        body.pop('sampleImage',None)
    elif not isinstance(body.get('text'),str) or body['text'].strip() not in variants(problem):
        raise api.APIError('Bản mẫu chỉ nhận bài làm mẫu do máy chủ cung cấp.',403)
    return body

def validate_submission(db,row,text,allow_custom=False):
    if allow_custom:
        from .ai_feedback import validate_text
        validate_text({'text':text})
        return
    problem=json.loads(row['snapshot'])
    allowed=variants(problem)
    if row['mode']=='image':
        if bytes(row['image'] or b'')!=fixture_image(problem):raise api.APIError('Ảnh chưa thuộc bản mẫu của máy chủ.',403)
        prior=db.execute("SELECT result FROM ai_calls WHERE attempt_id=? AND operation='ocr' AND state='done'",(row['id'],)).fetchone()
        if prior:allowed.append(json.loads(prior[0])['text'].strip())
    if text not in allowed:raise api.APIError('Nội dung cần khớp bài mẫu hoặc bản đọc từ ảnh mẫu.',403)

def call(db,row,operation,content,action):
    """Claim before network, release SQLite lock, never automatically retry uncertain calls."""
    if not db.in_transaction:db.execute('BEGIN IMMEDIATE')
    digest=hashlib.sha256(content).hexdigest()
    previous=db.execute('SELECT * FROM ai_calls WHERE attempt_id=? AND operation=?',(row['id'],operation)).fetchone()
    if previous:
        if previous['digest']!=digest:raise api.APIError('Nội dung đã thay đổi; hãy tạo bài nộp mới.',409)
        if previous['state']=='done':return json.loads(previous['result'])
        raise api.APIError('Lượt này đang xử lý hoặc đã lỗi. Hãy tải lại; nếu chưa có kết quả, tạo bài mới. Không tự gọi API lặp.',409)
    stamp=api.stamp();day=stamp[:10];month=stamp[:7]
    for prefix,limit in ((day,1),(month,5)):
        spent=db.execute('SELECT coalesce(sum(reservation),0) FROM ai_calls WHERE created_at LIKE ?',(prefix+'%',)).fetchone()[0]
        if spent+RESERVATION>limit:raise api.APIError('Đã chạm hạn mức dự phòng API của bản thử.',429)
    claim=secrets.token_hex(16)
    db.execute('INSERT INTO ai_calls VALUES(?,?,?,?,?,?,?,?)',(row['id'],operation,claim,digest,'running',stamp,RESERVATION,None))
    db.commit()
    try:result=action()
    except Exception as error:
        db.execute('BEGIN IMMEDIATE')
        db.execute("UPDATE ai_calls SET state='failed' WHERE attempt_id=? AND operation=? AND claim=?",(row['id'],operation,claim));db.commit()
        if isinstance(error, provider.ProviderError) and error.code == 'api_quota_exhausted':
            unavailable = api.APIError('OpenAI API đã hết số dư hoặc hạn mức chi tiêu. Bài đã lưu, chưa có điểm AI. Quản trị viên cần kiểm tra Billing của project trước khi tạo lượt chấm mới.',503)
            unavailable.code = 'ai_api_quota_exhausted'
            raise unavailable from error
        raise api.APIError('OpenAI chưa trả kết quả hợp lệ. Bài đã lưu; không tự gọi lại để tránh trùng chi phí.',503) from error
    db.execute('BEGIN IMMEDIATE')
    changed=db.execute("UPDATE ai_calls SET state='done',result=? WHERE attempt_id=? AND operation=? AND claim=? AND state='running'",(api.packed(result),row['id'],operation,claim)).rowcount
    if not changed or not db.execute('SELECT 1 FROM ai_attempts WHERE id=?',(row['id'],)).fetchone():raise api.APIError('Bài đã bị xóa trong khi xử lý.',409)
    db.commit();db.execute('BEGIN IMMEDIATE')
    return result

def transcribe(db,row,allow_custom=False):
    if row['mode']!='image' or row['submitted_at']:raise api.APIError('Chỉ đọc ảnh của bài chưa chấm.',409)
    problem=json.loads(row['snapshot'])
    if not allow_custom and bytes(row['image'] or b'')!=fixture_image(problem):raise api.APIError('Bản mẫu chỉ đọc ảnh mẫu của máy chủ.',403)
    if not provider.ready():
        if provider.configured():raise api.APIError('OpenAI chưa sẵn sàng. Không dùng bản chép mô phỏng thay kết quả API.',503)
        return {'text':problem['sample'],'uncertain':False,'provider':'mock','usage':{'externalCalls':0,'cost':0,'currency':'USD'}}
    return call(db,row,'ocr',bytes(row['image']),lambda:provider.transcribe(row['image'],row['mime']))

def grade(db,row,text,allow_custom=False):
    validate_submission(db,row,text,allow_custom)
    return call(db,row,'grade',text.encode(),lambda:provider.grade(json.loads(row['snapshot']),text))
