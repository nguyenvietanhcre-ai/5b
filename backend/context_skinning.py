"""One explicitly installed, versioned take-away core and ten original skins.

No LLM, eval, bulk question generation or payment/XP ledger. Server-selected
parameters and archived templates reproduce issued work, including after edits.
"""
import hashlib
import json
import re
import secrets
from datetime import timedelta
from functools import lru_cache
from . import platform_api as api
from .answers import matches

CORE_ID = 'subtract-borrow-takeaway-g2'
REVISION = 1
GENERATOR = 'subtract-takeaway-v1'
NOTICE = 'Mẫu tự biên soạn · đã tự kiểm · chờ giáo viên duyệt'
PAIR_WINDOW = 200
SKIN_WINDOW = 3
CORE = {
    'id': CORE_ID, 'revision': 1, 'generatorVersion': GENERATOR, 'grade': 2,
    'title': 'Trừ có nhớ — tìm số còn lại', 'relation': 'take-away-result-unknown',
    'aMin': 21, 'aMax': 98, 'bMin': 10, 'teacherReview': 'pending',
    'thinking': 'Em thử nghĩ: {a} {unit} là số có ban đầu hay số còn lại? Đã bớt {b} {unit}, muốn tìm phần còn lại ta làm phép tính gì?',
    'key': 'Bớt đi thì dùng phép trừ. Hàng đơn vị có {au} nhỏ hơn {bu}, nên đổi 1 chục thành 10 đơn vị trước khi trừ.',
    'steps': [
        '{a} gồm {at} chục và {au} đơn vị. Đổi 1 chục: được {borrowedTens} chục và {borrowedUnits} đơn vị.',
        'Trừ hàng đơn vị: {borrowedUnits} − {bu} = {cu}.',
        'Trừ hàng chục: {borrowedTens} − {bt} = {ct}. Vậy {a} − {b} = {c}.',
        '{answerSentence}', 'Đáp số: {c} {unit}.',
        'Thử lại: {c} + {b} = {a}; số còn lại cộng số đã bớt bằng số ban đầu.'
    ],
    'extension': 'Nếu bớt thêm 1 {singleUnit} thì còn bao nhiêu {unit}? Em hãy lấy kết quả vừa tìm được trừ tiếp 1.',
    'extensionAnswer': 'Còn {extensionResult} {unit}.'
}


def skin(key, title, unit, single, prompt, answer, max_a=98):
    return {'id': key, 'revision': 1, 'title': title, 'unit': unit, 'singleUnit': single,
            'prompt': prompt, 'answerSentence': answer, 'aMax': max_a,
            'relation': CORE['relation'], 'teacherReview': 'pending'}


SKINS = (
    skin('space', 'Vũ trụ', 'viên đá', 'viên đá',
         'Phi hành gia Nam có {a} viên đá mặt trăng. Nam chuyển {b} viên vào kho nghiên cứu. Hỏi Nam còn lại bao nhiêu viên đá?',
         'Nam còn lại số viên đá là: {a} − {b} = {c} (viên đá).'),
    skin('toys', 'Đồ chơi', 'miếng ghép', 'miếng ghép',
         'An có {a} miếng ghép. An dùng {b} miếng để lắp một chiếc xe. Hỏi An còn lại bao nhiêu miếng ghép?',
         'An còn lại số miếng ghép là: {a} − {b} = {c} (miếng ghép).'),
    skin('garden', 'Vườn cây', 'cây con', 'cây con',
         'Vườn ươm có {a} cây con. Các bạn đem trồng {b} cây. Hỏi vườn ươm còn lại bao nhiêu cây con?',
         'Vườn ươm còn lại số cây con là: {a} − {b} = {c} (cây con).'),
    skin('rabbits', 'Chăm thỏ', 'củ cà rốt', 'củ cà rốt',
         'An chuẩn bị {a} củ cà rốt cho đàn thỏ. An đã cho thỏ ăn {b} củ. Hỏi An còn lại bao nhiêu củ cà rốt?',
         'An còn lại số củ cà rốt là: {a} − {b} = {c} (củ cà rốt).'),
    skin('library', 'Thư viện', 'quyển sách', 'quyển sách',
         'Một giá sách có {a} quyển sách. Các bạn mượn {b} quyển. Hỏi trên giá còn lại bao nhiêu quyển sách?',
         'Trên giá còn lại số quyển sách là: {a} − {b} = {c} (quyển sách).'),
    skin('kitchen', 'Bếp bánh', 'chiếc bánh', 'chiếc bánh',
         'Bếp của trường làm được {a} chiếc bánh. Cô đã chia {b} chiếc cho các bạn. Hỏi bếp còn lại bao nhiêu chiếc bánh?',
         'Bếp còn lại số chiếc bánh là: {a} − {b} = {c} (chiếc bánh).', 60),
    skin('art', 'Góc thủ công', 'tờ giấy màu', 'tờ giấy màu',
         'Lớp của Mai có {a} tờ giấy màu. Các bạn dùng {b} tờ để làm thiệp. Hỏi lớp còn lại bao nhiêu tờ giấy màu?',
         'Lớp còn lại số tờ giấy màu là: {a} − {b} = {c} (tờ giấy màu).'),
    skin('sports', 'Sân thể thao', 'quả bóng', 'quả bóng',
         'Kho thể thao có {a} quả bóng. Thầy mang {b} quả ra sân. Hỏi trong kho còn lại bao nhiêu quả bóng?',
         'Trong kho còn lại số quả bóng là: {a} − {b} = {c} (quả bóng).'),
    skin('hero', 'Đội giúp bạn', 'chai nước', 'chai nước',
         'Đội Siêu Nhân Xanh chuẩn bị {a} chai nước cho ngày hội. Đội đã phát {b} chai. Hỏi đội còn lại bao nhiêu chai nước?',
         'Đội còn lại số chai nước là: {a} − {b} = {c} (chai nước).'),
    skin('aquarium', 'Thủy cung', 'chiếc vé', 'chiếc vé',
         'Cô hướng dẫn có {a} chiếc vé vào thủy cung. Cô phát {b} chiếc cho đoàn tham quan. Hỏi cô còn lại bao nhiêu chiếc vé?',
         'Cô còn lại số chiếc vé là: {a} − {b} = {c} (chiếc vé).')
)


def digest(value):
    return hashlib.sha256(api.packed(value).encode()).hexdigest()


@lru_cache(maxsize=16)
def pairs(a_min=21, a_max=98, b_min=10):
    return tuple((a, b) for a in range(a_min, a_max+1) for b in range(b_min, a)
                 if a % 10 < b % 10)


def render(core, context, a, b):
    if core['generatorVersion'] != GENERATOR or context['relation'] != core['relation']:
        raise api.APIError('Phiên bản bài cần được kiểm tra lại.', 409)
    if type(a) is not int or type(b) is not int or not (
            core['aMin'] <= a <= min(core['aMax'], context['aMax']) and core['bMin'] <= b < a and a % 10 < b % 10):
        raise ValueError('Invalid subtraction parameters')
    c = a-b
    params = dict(a=a, b=b, c=c, at=a//10, au=a%10, bt=b//10, bu=b%10,
                  ct=c//10, cu=c%10, borrowedTens=a//10-1, borrowedUnits=a%10+10,
                  unit=context['unit'], singleUnit=context['singleUnit'], extensionResult=c-1)
    params['answerSentence'] = context['answerSentence'].format(**params)
    sections = [
        {'key': 'thinking', 'title': 'Định hướng tư duy', 'text': core['thinking'].format(**params)},
        {'key': 'key', 'title': 'Điểm mấu chốt', 'text': core['key'].format(**params)},
        {'key': 'detail', 'title': 'Bài giải chi tiết', 'steps': [s.format(**params) for s in core['steps']]}
    ]
    return {'prompt': context['prompt'].format(**params), 'unit': context['unit'],
            'answer': str(c), 'sections': sections,
            'diagram': {'total': a, 'removed': b, 'remaining': c, 'unit': context['unit']},
            'extension': core['extension'].format(**params),
            'extensionAnswer': core['extensionAnswer'].format(**params)}


def install(db):
    """Explicit local release operation, not called by a page view or startup."""
    row = db.execute('SELECT content_hash FROM context_math_cores WHERE core_id=? AND revision=1', (CORE_ID,)).fetchone()
    if row and row[0] != digest(CORE): raise ValueError('Core revision conflict')
    db.execute('INSERT OR IGNORE INTO context_math_cores VALUES (?,1,?,?)', (CORE_ID, api.packed(CORE), digest(CORE)))
    for s in SKINS:
        row = db.execute('SELECT content_hash FROM context_skins WHERE skin_id=? AND revision=1', (s['id'],)).fetchone()
        if row and row[0] != digest(s): raise ValueError('Skin revision conflict')
        db.execute('INSERT OR IGNORE INTO context_skins VALUES (?,1,?,1,?,?)', (s['id'], CORE_ID, api.packed(s), digest(s)))
    return {'cores': 1, 'skins': len(SKINS), 'teacherReview': 'pending'}


def archived(db, row):
    core = db.execute('SELECT payload_json,content_hash FROM context_math_cores WHERE core_id=? AND revision=?',
                      (row['core_id'], row['core_revision'])).fetchone()
    context = db.execute('SELECT payload_json,content_hash FROM context_skins WHERE skin_id=? AND revision=? AND core_id=? AND core_revision=?',
                         (row['skin_id'], row['skin_revision'], row['core_id'], row['core_revision'])).fetchone()
    if not core or not context: raise api.APIError('Không tìm thấy phiên bản bài.', 409)
    result = []
    for entry in (core, context):
        value = json.loads(entry[0])
        if digest(value) != entry[1]: raise api.APIError('Nội dung bài cần được kiểm tra lại.', 409)
        result.append(value)
    return result


def view(db, row):
    from .solution_presentation import sections
    core, context = archived(db, row)
    full = render(core, context, row['a'], row['b'])
    result = {'id': row['id'], 'title': core['title'], 'theme': context['title'],
              'prompt': full['prompt'], 'unit': full['unit'], 'responseMode': 'typed',
              'submitted': row['submitted_at'] is not None, 'sampleLabel': NOTICE,
              'coreRevision': row['core_revision'], 'skinRevision': row['skin_revision'],
              'visual':{'type':'sticks','a':row['a'],'b':row['b'],'operation':'-','unit':full['unit']}}
    if result['submitted']:
        result.update(answer=row['submitted_answer'], correct=bool(row['correct']), correctAnswer=full['answer'],
                      sections=sections(full['sections']), diagram=full['diagram'], extension=full['extension'],
                      extensionAnswer=full['extensionAnswer'])
    return result


def owned(db, sid, identity):
    row = db.execute('SELECT * FROM context_questions WHERE id=? AND student_id=?', (identity, sid)).fetchone()
    if not row: raise api.APIError('Không tìm thấy câu hỏi của em.', 404)
    return row


def metadata(db, session):
    current = db.execute('SELECT * FROM context_questions WHERE student_id=? AND core_id=? AND submitted_at IS NULL',
                         (session['student_id'], CORE_ID)).fetchone()
    grade = api.grade_for_student(db, session['student_id'], session['birth_year'])
    installed = db.execute('SELECT 1 FROM context_math_cores WHERE core_id=? AND revision=1', (CORE_ID,)).fetchone()
    history = [{'id':r['id'],'theme':r['theme'],'correct':bool(r['correct'])}
               for r in db.execute("SELECT q.id,q.correct,json_extract(s.payload_json,'$.title') theme FROM context_questions q JOIN context_skins s ON s.skin_id=q.skin_id AND s.revision=q.skin_revision WHERE q.student_id=? AND q.core_id=? AND q.submitted_at IS NOT NULL ORDER BY q.ordinal DESC LIMIT 20", (session['student_id'], CORE_ID))]
    return {'title': CORE['title'], 'grade': 2, 'learnerGrade': grade, 'available': bool(installed and grade == 2),
            'notice': NOTICE, 'contextCount': 10, 'numberRange': 'Số bị trừ 21–98; số trừ hai chữ số.',
            'current': view(db, current) if current else None, 'history':history}


def create(db, session, body):
    if set(body) != {'requestKey'} or not isinstance(body['requestKey'], str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,100}', body['requestKey']):
        raise api.APIError('Yêu cầu tạo câu không hợp lệ.')
    sid = session['student_id']
    previous = db.execute('SELECT question_id FROM context_requests WHERE student_id=? AND request_key=?', (sid, body['requestKey'])).fetchone()
    if previous: return view(db, owned(db, sid, previous[0]))
    if api.grade_for_student(db, sid, session['birth_year']) != 2:
        raise api.APIError('Bộ luyện thử này dành cho hồ sơ lớp 2.', 403)
    row = db.execute('SELECT * FROM context_questions WHERE student_id=? AND core_id=? AND submitted_at IS NULL', (sid, CORE_ID)).fetchone()
    if row and db.execute('SELECT count(*) FROM context_requests WHERE question_id=?', (row['id'],)).fetchone()[0] >= 4:
        raise api.APIError('Em đang có câu chưa nộp. Hãy tải lại trang để tiếp tục câu đó.', 409)
    if not row:
        core_row = db.execute('SELECT payload_json,content_hash FROM context_math_cores WHERE core_id=? AND revision=1', (CORE_ID,)).fetchone()
        if not core_row: raise api.APIError('Bộ luyện thử chưa được cài đặt.', 503)
        core = json.loads(core_row[0])
        if digest(core) != core_row[1]: raise api.APIError('Lõi toán cần được kiểm tra lại.', 409)
        recent = list(db.execute('SELECT a,b,skin_id,created_at FROM context_questions WHERE student_id=? AND core_id=? ORDER BY ordinal DESC LIMIT ?', (sid, CORE_ID, PAIR_WINDOW)))
        if sum(r['created_at'] > api.stamp(api.now()-timedelta(minutes=1)) for r in recent) >= 30:
            raise api.APIError('Em đang tạo câu quá nhanh. Hãy nghỉ một chút rồi thử lại.', 429)
        used = {(r[0],r[1]) for r in db.execute('SELECT a,b FROM context_questions WHERE student_id=? AND core_id=?',(sid,CORE_ID))}
        used_skins = {r['skin_id'] for r in recent[:SKIN_WINDOW]}
        contexts = []
        for r in db.execute('SELECT payload_json,content_hash FROM context_skins WHERE core_id=? AND core_revision=1', (CORE_ID,)):
            s = json.loads(r[0])
            if digest(s) != r[1]: raise api.APIError('Bối cảnh cần được kiểm tra lại.', 409)
            candidates = [p for p in pairs(core['aMin'], min(core['aMax'], s['aMax']), core['bMin']) if p not in used]
            if candidates and s['id'] not in used_skins: contexts.append((s, candidates))
        if not contexts: raise api.APIError('Đã hết câu mới phù hợp trong kho này. Em có thể xem lại bài đã làm; không cấp trùng hoặc trừ lượt.', 409)
        context, candidates = secrets.choice(contexts)
        a, b = secrets.choice(candidates)
        render(core, context, a, b)
        identity = secrets.token_hex(16)
        db.execute('INSERT INTO context_questions(id,student_id,core_id,core_revision,skin_id,skin_revision,a,b,created_at) VALUES (?,?,?,1,?,1,?,?,?)',
                   (identity, sid, CORE_ID, context['id'], a, b, api.stamp()))
        row = owned(db, sid, identity)
    db.execute('INSERT INTO context_requests VALUES (?,?,?)', (sid, body['requestKey'], row['id']))
    return view(db, row)


def submit(db, session, identity, body):
    if set(body) != {'answer'} or not isinstance(body['answer'], str) or not body['answer'].strip() or len(body['answer']) > 100:
        raise api.APIError('Em hãy nhập một đáp số, tối đa 100 ký tự.')
    row = owned(db, session['student_id'], identity)
    if row['submitted_at'] is not None:
        if row['submitted_answer'] != body['answer']: raise api.APIError('Câu này đã nộp; em chỉ được nộp một lần.', 409)
        return view(db, row)
    core, context = archived(db, row)
    answer = render(core, context, row['a'], row['b'])['answer']
    # This grade-2 pilot asks for an integer; reject expression/exponent payloads
    # before calling the shared exact-number comparator.
    if not re.fullmatch(r'[+-]?[0-9]{1,3}(?:[,.]0{1,2})?', body['answer'].strip()):
        raise api.APIError('Em hãy nhập một số, ví dụ 24; không nhập phép tính hoặc đơn vị.')
    correct = matches(body['answer'], {'answer': answer, 'answerKind': 'number'})
    db.execute('UPDATE context_questions SET submitted_at=?,submitted_answer=?,correct=? WHERE id=? AND submitted_at IS NULL',
               (api.stamp(), body['answer'], int(correct), identity))
    return view(db, owned(db, session['student_id'], identity))


def dispatch(handler, db, session, method, path, body):
    from .clean_library import enabled, NOTICE
    if enabled():
        if method=='GET' and path=='/api/v1/context-skinning':return {'available':False,'notice':NOTICE,'history':[],'current':None,'learnerGrade':api.grade_for_student(db,session['student_id'],session['birth_year'])}
        raise api.APIError(NOTICE,503)
    if getattr(handler.server, 'native_python_backend', False) is not True:
        raise api.APIError('Bộ luyện thử chỉ mở trên bản Python cục bộ.', 404)
    from .system_settings import require_feature
    require_feature(db, 'practice_open')
    base = '/api/v1/context-skinning'
    if path == base and method == 'GET': return metadata(db, session)
    if path == base+'/questions' and method == 'POST': return {'question': create(db, session, body)}
    match = re.fullmatch(re.escape(base)+r'/questions/([a-f0-9]{32})(/submit)?', path)
    if match:
        if not match[2] and method == 'GET': return {'question': view(db, owned(db, session['student_id'], match[1]))}
        if match[2] and method == 'POST': return {'question': submit(db, session, match[1], body)}
    raise api.APIError('Không tìm thấy thao tác luyện tập.', 404)
