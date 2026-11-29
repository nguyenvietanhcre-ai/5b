"""Four local, version-pinned geometry and measurement practice cores."""
import json
import re
import secrets
from datetime import timedelta
from . import platform_api as api

TITLES = {'perimeter':'Chu vi hình chữ nhật', 'area':'Diện tích hình chữ nhật',
          'length':'Đổi mét sang xăng-ti-mét', 'elapsed':'Khoảng thời gian trong ngày'}
OBJECTS = ('tấm bìa', 'mảnh vườn mô hình', 'tấm thảm đồ chơi', 'mặt bàn mô hình', 'bức tranh')
LENGTH_OBJECTS = ('cuộn dây', 'dải ruy băng', 'đoạn dây trang trí', 'dải giấy màu', 'đoạn dây đo')
ACTIVITIES = ('đọc sách', 'vẽ tranh', 'tập thể dục', 'chăm cây', 'lắp mô hình')

def generate(core, skin, params):
    if core in ('perimeter', 'area'):
        a,b = params
        if not (type(a) is int and type(b) is int and 6 <= a <= 20 and 3 <= b < a): raise ValueError('dimensions')
        answer = 2*(a+b) if core == 'perimeter' else a*b
        unit = 'cm' if core == 'perimeter' else 'cm²'
        operation = f'({a} + {b}) × 2' if core == 'perimeter' else f'{a} × {b}'
        key = 'Chu vi bằng tổng chiều dài và chiều rộng nhân 2. Đơn vị là cm.' if core == 'perimeter' else 'Diện tích bằng chiều dài nhân chiều rộng. Đơn vị là cm².'
        prompt = f'Một {OBJECTS[skin]} hình chữ nhật dài {a} cm, rộng {b} cm. Tính {"chu vi" if core == "perimeter" else "diện tích"} của hình chữ nhật đó.'
        diagram = {'length':a, 'width':b}
        check = f'Thử lại: {a} + {b} + {a} + {b} = {answer} cm.' if core == 'perimeter' else f'Thử lại: {b} × {a} = {answer} cm².'
    elif core == 'length':
        a, = params
        if type(a) is not int or not 1 <= a <= 100: raise ValueError('length')
        answer,unit,operation = a*100,'cm',f'{a} × 100'
        prompt = f'Một {LENGTH_OBJECTS[skin]} dài {a} m. Độ dài đó bằng bao nhiêu xăng-ti-mét?'
        key = 'Vì 1 m = 100 cm, đổi từ mét sang xăng-ti-mét ta nhân với 100.'
        diagram=None; check=f'Thử lại: {answer} : 100 = {a} m.'
    elif core == 'elapsed':
        start,end = params
        if type(start) is not int or type(end) is not int or not 0 <= start < end < 1440: raise ValueError('time')
        answer,unit,operation = end-start,'phút',f'{end} − {start}'
        fmt=lambda t: f'{t//60:02d} giờ {t%60:02d} phút'
        prompt = f'An {ACTIVITIES[skin]} từ {fmt(start)} đến {fmt(end)} cùng ngày. An đã {ACTIVITIES[skin]} trong bao nhiêu phút?'
        key = 'Đổi mỗi mốc giờ ra phút; lấy mốc kết thúc trừ mốc bắt đầu.'
        diagram=None; check=f'Thử lại: {start} + {answer} = {end} phút, đúng mốc kết thúc.'
    else: raise ValueError('core')
    steps = []
    if core == 'elapsed': steps += [f'Mốc bắt đầu: {start//60} × 60 + {start%60} = {start} phút.', f'Mốc kết thúc: {end//60} × 60 + {end%60} = {end} phút.']
    steps += [f'{operation} = {answer} {unit}.', f'Đáp số: {answer} {unit}.', check]
    return {'prompt':prompt,'unit':unit,'diagram':diagram,'answer':str(answer), 'sections':[
        {'title':'Định hướng tư duy','text':'Em thử nghĩ: đề bài cho biết những gì và yêu cầu tìm đại lượng nào?'},
        {'title':'Điểm mấu chốt','text':key}, {'title':'Bài giải chi tiết','steps':steps}]}

def owned(db, sid, identity):
    row=db.execute('SELECT * FROM geometry_questions WHERE id=? AND student_id=?',(identity,sid)).fetchone()
    if not row: raise api.APIError('Không tìm thấy câu hỏi của em.',404)
    return row

def view(row):
    from .solution_presentation import sections
    value=json.loads(row['snapshot'])
    result={k:value[k] for k in ('prompt','unit','diagram')}
    result.update(id=row['id'],core=row['core'],title=TITLES[row['core']],submitted=row['submitted_at'] is not None)
    if result['submitted']: result.update(answer=row['submitted_answer'],correct=bool(row['correct']),correctAnswer=value['answer'],sections=sections(value['sections']))
    return result

def student(session):
    sid=session['student_id']
    if not sid: raise api.APIError('Hãy chọn hồ sơ con để luyện tập.',403)
    return sid

def create(db, session, body):
    if set(body)!={'core','requestKey'} or not isinstance(body['core'],str) or body['core'] not in TITLES or not isinstance(body['requestKey'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,100}',body['requestKey']): raise api.APIError('Yêu cầu không hợp lệ.')
    sid=student(session); core=body['core']; key=body['requestKey']
    req=db.execute('SELECT question_id FROM geometry_requests WHERE student_id=? AND request_key=?',(sid,key)).fetchone()
    if req:
        row=owned(db,sid,req[0])
        if row['core'] != core: raise api.APIError('Mã yêu cầu đã được sử dụng.',409)
        return view(row)
    row=db.execute('SELECT * FROM geometry_questions WHERE student_id=? AND core=? AND submitted_at IS NULL',(sid,core)).fetchone()
    if not row:
        recent=list(db.execute('SELECT skin,parameters,created_at FROM geometry_questions WHERE student_id=? AND core=? ORDER BY ordinal DESC LIMIT 50',(sid,core)))
        if sum(r['created_at'] > api.stamp(api.now()-timedelta(minutes=1)) for r in recent)>=30: raise api.APIError('Em đang tạo câu quá nhanh.',429)
        skins=[i for i in range(5) if i not in {r['skin'] for r in recent[:3]}]
        used={r['parameters'] for r in recent}
        if core in ('perimeter','area'): choices=[(a,b) for a in range(6,21) for b in range(3,a)]
        elif core=='length': choices=[(a,) for a in range(1,101)]
        else: choices=[(s,s+d) for s in range(8*60,18*60,5) for d in range(5,121,5) if s+d<24*60]
        choices=[p for p in choices if api.packed(p) not in used]
        if not choices: raise api.APIError('Chưa có câu mới phù hợp.',409)
        skin=secrets.choice(skins); params=secrets.choice(choices); value=generate(core,skin,params); identity=secrets.token_hex(16)
        db.execute('INSERT INTO geometry_questions(id,student_id,core,revision,skin,parameters,snapshot,created_at) VALUES (?,?,?,1,?,?,?,?)',
                   (identity,sid,core,skin,api.packed(params),api.packed(value),api.stamp()))
        row=owned(db,sid,identity)
    if db.execute('SELECT count(*) FROM geometry_requests WHERE question_id=?',(row['id'],)).fetchone()[0]>=4: raise api.APIError('Em có câu chưa nộp. Hãy tải lại trang.',409)
    db.execute('INSERT INTO geometry_requests VALUES (?,?,?)',(sid,key,row['id']))
    return view(row)

def submit(db,session,identity,body):
    if set(body)!={'answer'} or not isinstance(body['answer'],str) or not re.fullmatch(r'[0-9]{1,5}',body['answer'].strip()): raise api.APIError('Em hãy nhập một số nguyên không kèm đơn vị.')
    row=owned(db,student(session),identity)
    if row['submitted_at']:
        if row['submitted_answer']!=body['answer']: raise api.APIError('Câu này đã nộp.',409)
        return view(row)
    correct=int(int(body['answer'])==int(json.loads(row['snapshot'])['answer']))
    db.execute('UPDATE geometry_questions SET submitted_at=?,submitted_answer=?,correct=? WHERE id=? AND submitted_at IS NULL',(api.stamp(),body['answer'],correct,identity))
    return view(owned(db,session['student_id'],identity))

def dispatch(handler,db,session,method,path,body):
    from .clean_library import enabled, NOTICE
    if enabled():
        if method=='GET' and path=='/api/v1/geometry-pilot':return {'available':False,'notice':NOTICE,'cores':{},'pending':{}}
        raise api.APIError(NOTICE,503)
    if getattr(handler.server,'native_python_backend',False) is not True: raise api.APIError('Không tìm thấy.',404)
    from .system_settings import require_feature
    require_feature(db,'practice_open'); sid=student(session); base='/api/v1/geometry-pilot'
    if method=='GET' and path==base:
        pending={r['core']:view(r) for r in db.execute('SELECT * FROM geometry_questions WHERE student_id=? AND submitted_at IS NULL',(sid,))}
        return {'cores':TITLES,'pending':pending}
    if method=='POST' and path==base+'/questions': return {'question':create(db,session,body)}
    m=re.fullmatch(re.escape(base)+r'/questions/([a-f0-9]{32})(/submit)?',path)
    if m and method=='GET' and not m[2]: return {'question':view(owned(db,sid,m[1]))}
    if m and method=='POST' and m[2]: return {'question':submit(db,session,m[1],body)}
    raise api.APIError('Không tìm thấy thao tác.',404)
