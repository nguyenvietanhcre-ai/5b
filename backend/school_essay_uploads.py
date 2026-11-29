"""Owner-scoped handwritten images, independent from answer grading."""
import base64,binascii,hashlib,io,json,re,secrets
from . import platform_api as api
MAX_IMAGE=2*1024*1024
def metadata(db,attempt):
    return [dict(r) for r in db.execute('SELECT id,position,filename,mime,size,sha256 FROM school_exam_attachments WHERE attempt_id=? AND deleted_at IS NULL ORDER BY created_at,id',(attempt,))]
def decode(body):
    if not isinstance(body.get('filename'),str) or not 1<=len(body['filename'])<=180 or any(c in body['filename'] for c in '\\/\r\n\x00'):raise api.APIError('Tên ảnh không hợp lệ.')
    mime=body.get('mime');extensions={'image/png':('.png',),'image/jpeg':('.jpg','.jpeg'),'image/webp':('.webp',),'application/pdf':('.pdf',)}
    if not isinstance(mime,str) or mime not in extensions or not body['filename'].lower().endswith(extensions[mime]):raise api.APIError('Chọn JPG, PNG, WebP hoặc PDF tối đa 2 MB.')
    data=body.get('data')
    if not isinstance(data,str) or len(data)>4*((MAX_IMAGE+2)//3):raise api.APIError('Ảnh tối đa 2 MB.',413)
    try:raw=base64.b64decode(data,validate=True)
    except (ValueError,binascii.Error):raise api.APIError('Dữ liệu ảnh không hợp lệ.')
    if not raw or len(raw)>MAX_IMAGE:raise api.APIError('Ảnh tối đa 2 MB.',413)
    if mime=='application/pdf':
        try:
            from pypdf import PdfReader,PdfWriter
            from pypdf.generic import IndirectObject,DictionaryObject,ArrayObject
            if not raw.startswith(b'%PDF-'):raise ValueError('signature')
            reader=PdfReader(io.BytesIO(raw),strict=True)
            if reader.is_encrypted or not 1<=len(reader.pages)<=8:raise ValueError('pages/encryption')
            forbidden={'/JS','/JavaScript','/OpenAction','/AA','/Launch','/EmbeddedFiles','/EF','/RichMedia','/XFA','/SubmitForm','/ImportData','/URI','/GoToR','/GoToE','/Rendition'}
            visited=set();count=[0]
            def passive(value,depth=0):
                if depth>80:raise ValueError('nesting')
                if isinstance(value,IndirectObject):
                    key=(value.idnum,value.generation)
                    if key in visited:return
                    visited.add(key);value=value.get_object()
                count[0]+=1
                if count[0]>30000:raise ValueError('objects')
                if isinstance(value,DictionaryObject):
                    if forbidden.intersection(value.keys()):raise ValueError('interactive')
                    for child in value.values():passive(child,depth+1)
                elif isinstance(value,ArrayObject):
                    for child in value:passive(child,depth+1)
            passive(reader.trailer['/Root'])
            writer=PdfWriter()
            for page in reader.pages:
                w,h=float(page.mediabox.width),float(page.mediabox.height)
                if not 1<=w<=10000 or not 1<=h<=10000:raise ValueError('page size')
                writer.add_page(page)
            output=io.BytesIO();writer.write(output);raw=output.getvalue()
            if len(raw)>MAX_IMAGE:raise ValueError('size')
        except Exception:raise api.APIError('Không đọc được PDF. Chọn PDF tĩnh, không mật khẩu, tối đa 8 trang và 2 MB.')
        return raw,mime,hashlib.sha256(raw).hexdigest()
    try:
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as image:
            if image.format!={'image/png':'PNG','image/jpeg':'JPEG','image/webp':'WEBP'}[mime] or image.width*image.height>20_000_000:raise ValueError('format/size')
            image.verify()
    except Exception:raise api.APIError('Không đọc được ảnh hoặc kích thước ảnh quá lớn. Hãy chọn lại JPG, PNG hoặc WebP.')
    return raw,mime,hashlib.sha256(raw).hexdigest()
def check_open(row,revision):
    if row['submitted_at']:raise api.APIError('Bài đã nộp; ảnh và lời giải đã được khóa.',409)
    if api.stamp()>row['due_at']:raise api.APIError('Đã hết thời gian làm bài.',409)
    if type(revision) is not int or revision!=row['revision']:raise api.APIError('Bài được sửa ở cửa sổ khác. Hãy tải lại.',409)
def upload(db,row,body):
    if set(body)!={'position','filename','mime','data','revision','requestKey'} or not isinstance(body['requestKey'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',body['requestKey']):raise api.APIError('Yêu cầu tải ảnh không hợp lệ.')
    position=body['position'];p=json.loads(row['snapshot'])
    if type(position) is not int or not 0<=position<len(p['questions']):raise api.APIError('Câu hỏi không hợp lệ.')
    q=p['questions'][position];essay=q.get('responseMode')=='essay' or (not q.get('responseMode') and p['kind']=='official' and position>=8)
    if not essay:raise api.APIError('Ảnh bài làm chỉ dành cho câu tự luận.')
    raw,mime,digest=decode(body)
    old=db.execute('SELECT * FROM school_exam_attachments WHERE attempt_id=? AND request_key=?',(row['id'],body['requestKey'])).fetchone()
    if old:
        if old['deleted_at'] or old['position']!=position or old['sha256']!=digest or old['filename']!=body['filename'] or old['mime']!=mime:raise api.APIError('Mã tải ảnh đã được dùng cho tệp khác.',409)
        return old['id']
    check_open(row,body['revision'])
    if db.execute('SELECT count(*) FROM school_exam_attachments WHERE attempt_id=? AND position=? AND deleted_at IS NULL',(row['id'],position)).fetchone()[0]>=3:raise api.APIError('Mỗi câu tự luận tối đa 3 ảnh.',409)
    count,size=db.execute('SELECT count(*),coalesce(sum(size),0) FROM school_exam_attachments WHERE attempt_id=?',(row['id'],)).fetchone()
    if count>=24 or size+len(raw)>32*1024*1024:raise api.APIError('Bài đã đạt giới hạn lưu ảnh.',413)
    identity=secrets.token_hex(16)
    db.execute('INSERT INTO school_exam_attachments VALUES (?,?,?,?,?,?,?,?,?,?,NULL)',(identity,row['id'],position,body['filename'],mime,raw,digest,len(raw),body['requestKey'],api.stamp()))
    db.execute('UPDATE school_exam_attempts SET revision=revision+1 WHERE id=? AND revision=?',(row['id'],row['revision']))
    return identity
def remove(db,row,id,body):
    if set(body)!={'revision'}:raise api.APIError('Yêu cầu xóa ảnh không hợp lệ.')
    check_open(row,body['revision'])
    r=db.execute('UPDATE school_exam_attachments SET deleted_at=? WHERE id=? AND attempt_id=? AND deleted_at IS NULL',(api.stamp(),id,row['id']))
    if r.rowcount!=1:raise api.APIError('Không tìm thấy ảnh của bài này.',404)
    db.execute('UPDATE school_exam_attempts SET revision=revision+1 WHERE id=? AND revision=?',(row['id'],row['revision']))
def file(db,row,id):
    r=db.execute('SELECT * FROM school_exam_attachments WHERE id=? AND attempt_id=? AND deleted_at IS NULL',(id,row['id'])).fetchone()
    if not r:raise api.APIError('Không tìm thấy ảnh của bài này.',404)
    disposition='attachment; filename="school-answer.pdf"' if r['mime']=='application/pdf' else 'inline; filename="school-answer-image"'
    return {'_binary':bytes(r['payload']),'contentType':r['mime'],'disposition':disposition}
