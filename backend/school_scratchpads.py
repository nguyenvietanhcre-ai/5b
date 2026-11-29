"""Use the common vector/text validation and sync contract for school attempts."""
import json,re
from urllib.parse import parse_qs,urlsplit
from . import platform_api as api
from .scratchpads import validate
def access(db,row,handler,method,body):
    raw=parse_qs(urlsplit(handler.path).query).get('position',[''])[0] if method=='GET' else body.get('position')
    if method=='GET':
        if not isinstance(raw,str) or not re.fullmatch(r'[1-9][0-9]{0,3}',raw):raise api.APIError('Câu hỏi không hợp lệ.')
        position=int(raw)
    else:position=raw
    if type(position) is not int or not 1<=position<=len(json.loads(row['snapshot'])['questions']):raise api.APIError('Câu hỏi không hợp lệ.')
    item=db.execute('SELECT * FROM school_exam_scratchpads WHERE attempt_id=? AND position=?',(row['id'],position)).fetchone()
    def public(v):return {'position':position,'revision':v['revision'] if v else 0,'note':json.loads(v['note_json']) if v else None,'updatedAt':v['updated_at'] if v else None}
    if method=='GET':return {'scratch':public(item)}
    if method!='POST':raise api.APIError('Phương thức không hợp lệ.',405)
    if set(body)!={'position','revision','requestKey','note'} or type(body['revision']) is not int or body['revision']<0 or not isinstance(body['requestKey'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',body['requestKey']):raise api.APIError('Yêu cầu lưu nháp không hợp lệ.')
    packed=validate(body['note'])
    if item and item['request_key']==body['requestKey']:
        if item['note_json']!=packed:raise api.APIError('Mã lưu nháp đã được sử dụng.',409)
        return {'scratch':public(item)}
    if body['revision']!=(item['revision'] if item else 0):return {'conflict':True,'scratch':public(item)}
    db.execute('INSERT INTO school_exam_scratchpads VALUES (?,?,?,?,?,?) ON CONFLICT(attempt_id,position) DO UPDATE SET revision=excluded.revision,note_json=excluded.note_json,request_key=excluded.request_key,updated_at=excluded.updated_at',(row['id'],position,body['revision']+1,packed,body['requestKey'],api.stamp()))
    return {'scratch':public(db.execute('SELECT * FROM school_exam_scratchpads WHERE attempt_id=? AND position=?',(row['id'],position)).fetchone())}
