"""Files for explicitly authored essay questions in a wallet-owned main exam."""
import json,re,secrets
from . import platform_api as api
from .school_essay_uploads import decode

def metadata(db,attempt):
 return [dict(r)for r in db.execute('SELECT id,position,filename,mime,size,sha256 FROM practice_essay_attachments WHERE attempt_id=?AND deleted_at IS NULL ORDER BY created_at,id',(attempt,))]

def dispatch(handler,db,session,method,path,body):
 from .practice_ai import wallet_eligible
 from .practice_assessment import main_rule
 m=re.fullmatch(r'/api/v1/practice-ai/exams/(\d+)/files(?:/([a-f0-9]{32})(/remove)?)?',path)
 if not m:raise api.APIError('Không tìm thấy.',404)
 row=api.owned_attempt(db,session,int(m[1]))
 if not wallet_eligible(db,'main',row['id'],row['student_id']):raise api.APIError('Tệp tự luận chỉ dành cho bài xuất từ ví.',403)
 if method=='GET'and m[2]and not m[3]:
  f=db.execute('SELECT * FROM practice_essay_attachments WHERE id=?AND attempt_id=?AND deleted_at IS NULL',(m[2],row['id'])).fetchone()
  if not f:raise api.APIError('Không tìm thấy tệp của em.',404)
  return {'_binary':bytes(f['payload']),'contentType':f['mime'],'disposition':'attachment; filename="answer'+('.pdf'if f['mime']=='application/pdf'else'.png'if f['mime']=='image/png'else'.webp'if f['mime']=='image/webp'else'.jpg')+'"'}
 if method!='POST':raise api.APIError('Phương thức không hợp lệ.',405)
 current=db.execute('SELECT revision FROM family_exam_revisions WHERE attempt_id=?',(row['id'],)).fetchone();revision=current[0]if current else 0
 if row['status']=='submitted':raise api.APIError('Bài đã nộp; tệp được giữ nguyên.',409)
 from .practice_sessions import paused
 if row['due_at']<=api.stamp()and not paused(db,'main',row['exam_id']):raise api.APIError('Đã hết thời gian làm bài.',409)
 if type(body.get('revision'))is not int or body['revision']!=revision:raise api.APIError('Bài vừa được sửa ở cửa sổ khác. Hãy tải lại.',409)
 if m[2]and m[3]:
  if set(body)!={'revision'}:raise api.APIError('Yêu cầu không hợp lệ.')
  f=db.execute('SELECT id FROM practice_essay_attachments WHERE id=?AND attempt_id=?',(m[2],row['id'])).fetchone()
  if not f:raise api.APIError('Không tìm thấy tệp của em.',404)
  db.execute('UPDATE practice_essay_attachments SET deleted_at=?WHERE id=?AND deleted_at IS NULL',(api.stamp(),m[2]))
 elif not m[2]:
  if set(body)!={'position','filename','mime','data','revision','requestKey'}or not isinstance(body['requestKey'],str)or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',body['requestKey']):raise api.APIError('Yêu cầu tải tệp không hợp lệ.')
  position=body['position'];q=db.execute('SELECT v.grading_rule_json FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=?AND i.position=?',(row['exam_id'],position)).fetchone()if type(position)is int else None
  if not q or main_rule(json.loads(q[0]),'typed')!='essay':raise api.APIError('Chỉ nộp tệp cho câu được gắn loại tự luận.',403)
  raw,mime,digest=decode(body);old=db.execute('SELECT * FROM practice_essay_attachments WHERE attempt_id=?AND request_key=?',(row['id'],body['requestKey'])).fetchone()
  if old:
   if old['sha256']!=digest or old['position']!=position or old['deleted_at']or old['filename']!=body['filename']:raise api.APIError('Mã tải đã dùng cho tệp khác.',409)
   return {'exam':api.exam_view(db,row)}
  if db.execute('SELECT count(*)FROM practice_essay_attachments WHERE attempt_id=?AND position=?AND deleted_at IS NULL',(row['id'],position)).fetchone()[0]>=3:raise api.APIError('Mỗi câu tối đa 3 tệp.',409)
  count,size=db.execute('SELECT count(*),coalesce(sum(size),0)FROM practice_essay_attachments WHERE attempt_id=?',(row['id'],)).fetchone()
  if count>=24 or size+len(raw)>32*1024*1024:raise api.APIError('Bài đã đạt giới hạn lưu tệp.',413)
  db.execute('INSERT INTO practice_essay_attachments VALUES(?,?,?,?,?,?,?,?,?,?,NULL)',(secrets.token_hex(16),row['id'],position,body['requestKey'],body['filename'],mime,raw,len(raw),digest,api.stamp()))
 else:raise api.APIError('Thao tác không hợp lệ.',404)
 db.execute('INSERT INTO family_exam_revisions VALUES(?,1)ON CONFLICT(attempt_id)DO UPDATE SET revision=revision+1',(row['id'],))
 return {'exam':api.exam_view(db,api.owned_attempt(db,session,row['exam_id']))}
