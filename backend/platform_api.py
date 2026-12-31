"""Same-origin, session-authenticated local learning API backed by SQLite.

Credentials, exam selection, deadlines, marking and referral rewards stay on the
server. The static/offline build deliberately does not enable this API client.
"""
from .schema_capabilities import schema_probe
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from .sql_metrics import connect as measured_connect
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from .mascot_ranks import rank_level
from .nickname_policy import safe_nickname, validate_nickname


VN = timezone(timedelta(hours=7))
COOKIE = '5bmath_session'
ITERATIONS = 600_000
DEFAULT_THEME = 'clay-sprout'
LEARNING_THEMES = frozenset(('garden-adventure', 'morning-garden', 'crayon-workshop',
                            'clay-sprout', 'garden-notebook'))
MASCOT_NAMES = {'voi': 'Voi', 'sprout': 'Mầm Sách', 'fox': 'Cáo Nâu', 'cat': 'Mèo', 'rabbit': 'Thỏ', 'gau': 'Gấu'}
MASCOT_NAMES['sparrow'] = 'Chim sẻ'
MASCOT_NAMES['eagle'] = 'Đại bàng'
MASCOT_NAMES['tiger'] = 'Hổ'
MASCOT_NAMES['lion'] = 'Sư tử'
MASCOT_NAMES['cu-meo'] = 'Cú mèo'
MASCOT_NAMES['ca-map'] = 'Cá mập'
MASCOT_NAMES['butterfly'] = 'Bướm'
MASCOT_NAMES['bee'] = 'Ong'
MASCOT_NAMES['dolphin'] = 'Cá heo'
MASCOT_NAMES['starfish'] = 'Sao biển'
MASCOT_NAMES['octopus'] = 'Bạch tuộc'
MASCOT_NAMES['horse'] = 'Ngựa'
MASCOT_NAMES['dog'] = 'Chó'
MASCOT_CODES = {name: code for code, name in MASCOT_NAMES.items()}
MASCOT_NAMES['crab'] = 'Cua biển'
MASCOT_CODES['Cua biển'] = 'crab'

# Storage names stay stable so existing companion IDs and XP need no migration.
MASCOT_DISPLAY_NAMES = {
    "Mầm Sách": "Mầm Sách Ham Học",
    "Chó": "Chó Vui Vẻ",
    "Mèo": "Mèo Tinh Nghịch",
    "Thỏ": "Thỏ Nhanh Nhẹn",
    "Ngựa": "Ngựa Tung Tăng",
    "Voi": "Voi Tốt Bụng",
    "Hổ": "Hổ Dũng Cảm",
    "Sư tử": "Sư Tử Oai Phong",
    "Gấu": "Gấu Ấm Áp",
    "Chim sẻ": "Chim Sẻ Líu Lo",
    "Đại bàng": "Đại Bàng Tinh Anh",
    "Cú mèo": "Cú Mèo Thông Thái",
    "Bướm": "Bướm Điệu Đà",
    "Ong": "Ong Chăm Chỉ",
    "Cá mập": "Cá Mập Mạnh Mẽ",
    "Cá heo": "Cá Heo Lém Lỉnh",
    "Bạch tuộc": "Bạch Tuộc Khéo Léo",
    "Cua biển": "Cua Biển Vui Tính",
    "Sao biển": "Sao Biển Lấp Lánh",
    "Cáo Nâu": "Cáo Nâu Lanh Lợi",
}
MASCOT_DISPLAY_NAMES = {code: MASCOT_DISPLAY_NAMES.get(name, name)
                        for code, name in MASCOT_NAMES.items()}
_attempts = {}
_auth_lock = threading.Lock()

# The public articles use the same stable keys in account progress and views.
PUBLIC_LESSONS = (
    {'id': 'public-decimal', 'topic': 'decimal', 'title': 'So sánh số thập phân',
     'theory': 'So sánh phần nguyên trước. Nếu phần nguyên bằng nhau, so sánh lần lượt các hàng phần mười, phần trăm, phần nghìn đến hàng đầu tiên khác nhau. Có thể thêm chữ số 0 bên phải phần thập phân mà không đổi giá trị số.',
     'example': {'text': 'Thỏ nhảy 2,45 m, Sóc nhảy 2,5 m. Bạn nào nhảy xa hơn?',
                 'steps': ['Viết 2,5 = 2,50.', 'Hai số có phần nguyên bằng 2; ở hàng phần mười, 5 lớn hơn 4.', 'Vì 2,50 > 2,45 nên Sóc nhảy xa hơn.']}},
    {'id': 'public-percent', 'topic': 'percent', 'title': 'Hai lần thay đổi phần trăm',
     'theory': 'Mỗi tỉ lệ phần trăm được tính trên giá trị tại thời điểm đó. Tăng 20% rồi giảm 20% không đưa giá trở lại ban đầu vì hai lần tính dựa trên hai giá trị khác nhau.',
     'example': {'text': 'Ba lô giá 200.000 đồng, tăng 20% rồi giảm 20% trên giá đã tăng. Tính giá cuối.',
                 'steps': ['Giá sau tăng: 200.000 × 120 : 100 = 240.000 đồng.', 'Số tiền giảm: 240.000 × 20 : 100 = 48.000 đồng.', 'Giá cuối: 240.000 − 48.000 = 192.000 đồng.']}},
)


from .api_errors import APIError


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def stamp(value=None):
    return (value or now()).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def packed(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def public_origin():
    """Explicit website origin; never trust a client-supplied forwarded header."""
    value = os.environ.get('MAM_TOAN_PUBLIC_ORIGIN', '').strip().rstrip('/')
    if not value:
        return ''
    parsed = urlsplit(value)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or
            parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise APIError('Địa chỉ website trên máy chủ chưa hợp lệ.', 503)
    return parsed.scheme + '://' + parsed.netloc.lower()


def same_origin(handler):
    origin = handler.headers.get('Origin')
    if not origin:
        return True  # Authenticated writes also require the session's CSRF token.
    try:
        parsed = urlsplit(origin)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or
                parsed.password or parsed.path or parsed.query or parsed.fragment):
            return False
        expected = public_origin()
        return (parsed.scheme + '://' + parsed.netloc.lower() == expected if expected else
                parsed.netloc.lower() == handler.headers.get('Host', '').lower())
    except ValueError:
        return False


def session_cookie(name, token, max_age):
    secure = '; Secure' if public_origin().startswith('https://') else ''
    return f'{name}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}' + secure


def mascot_code(name):
    return MASCOT_CODES.get(name, 'sprout')


@contextmanager
def connect(path, write=False):
    from .transaction_memo import TransactionMemo
    from .schema_registry import identity
    schema_key,schema_guard=identity(path)
    if hasattr(path, 'connect'):
        with path.connect(write) as db:
            memo=TransactionMemo(db,schema_key=schema_key,schema_guard=schema_guard,read_only=getattr(path,'read_only',False))
            yield memo
            memo.flush_history()
            if memo.learning_changed and not memo.learning_policy_changed and not memo.defer_learning_flush and not getattr(path,'external_journey',False):
                from .student_skill_summary import flush
                flush(memo)
        return
    from .database_concurrency import writer
    guard=writer(path) if write else None
    if guard:guard.acquire()
    try:db = measured_connect(path, timeout=15)
    except BaseException:
        if guard:guard.release()
        raise
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    try:
        if write:
            db.execute('BEGIN IMMEDIATE')
        memo=TransactionMemo(db,schema_key=schema_key,schema_guard=schema_guard)
        yield memo
        memo.flush_history()
        if memo.learning_changed and not memo.learning_policy_changed and not memo.defer_learning_flush:
            from .student_skill_summary import flush
            flush(memo)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
        if guard:guard.release()


def academic():
    local = now().astimezone(VN)
    year = local.year - (local.month < 7)
    week = max(1, min(35, (local.date() - datetime(year, 9, 5).date()).days // 7 + 1))
    return year, week


def initialize_catalog(path):
    """Initialize system reference data without creating or editing learning content."""
    with connect(path, True) as db:
        for name in MASCOT_NAMES.values():
            db.execute('INSERT OR IGNORE INTO mascots(name) VALUES (?)', (name,))
        db.executemany('INSERT OR IGNORE INTO mascot_levels(level,min_xp) VALUES (?,?)', [(n,(n-1)*20) for n in range(1,16)])
        from .signup_trial_pool import install
        install(db)


def seed_catalog(path):
    """Explicit test/demo fixture only. Never call from application startup."""
    initialize_catalog(path)
    catalog = json.loads(Path(__file__).with_name('learning-catalog.json').read_text(encoding='utf-8'))
    with connect(path, True) as db:
        from .content_retirement import retired
        if retired(db,5):raise APIError('Kho lớp5 đã ngừng cấp; không tái sinh mẫu cũ.',409)
        # Three actual reading/revision lessons for next week, reusing the
        # self-authored bank. Stable IDs retain progress as the week changes.
        future=[]
        for g in range(1,6):
            for i,original in enumerate([l for l in catalog['lessons'] if l['grade']==g][:3],1):
                future.append({**original,'id':f'g{g}-w{academic()[0]}-{academic()[1]+1}-{i}',
                               'week':academic()[1]+1,'title':'Ôn tập: '+original['title']})
        for lesson in catalog['lessons']+future:
            db.execute('INSERT INTO topics(grade_id,title,theory_json,client_key) SELECT ?,?,?,? '
                       'WHERE NOT EXISTS(SELECT 1 FROM topics WHERE grade_id=? AND client_key=?)',
                       (lesson['grade'], lesson['title'], packed([{'type':'text','text':lesson['theory']}]),
                        lesson['topic'], lesson['grade'], lesson['topic']))
            topic = db.execute('SELECT id FROM topics WHERE grade_id=? AND client_key=?',
                               (lesson['grade'], lesson['topic'])).fetchone()[0]
            db.execute('INSERT OR IGNORE INTO lessons(grade_id,topic_id,kind,week_no,title,body_json,client_key,presentation_json) '
                       'VALUES (?,?,\'weekly\',?,?,?,?,?)',
                       (lesson['grade'], topic, lesson['week'], lesson['title'],
                        packed([{'type':'text','text':lesson['theory']}]), lesson['id'], packed(lesson)))
        for public in PUBLIC_LESSONS:
            topic = db.execute('SELECT id FROM topics WHERE grade_id=5 AND client_key=?', (public['topic'],)).fetchone()
            presentation = {**public, 'grade': 5, 'week': 1, 'symbol': '<' if public['topic'] == 'decimal' else '%',
                            'description': public['theory'][:160], 'source': 'public-article'}
            db.execute("INSERT OR IGNORE INTO lessons(grade_id,topic_id,kind,week_no,title,body_json,client_key,presentation_json) VALUES (5,?,'topic',1,?,?,?,?)",
                       (topic['id'], public['title'], packed([{'type': 'text', 'text': public['theory']}]),
                        public['id'], packed(presentation)))
        from .question_bank import seed_question_bank
        seed_question_bank(db, catalog)
        # A visible rich-content example on the grade 5 area lesson exercises the
        # same media references and MathML blocks that real questions can store.
        image = Path(__file__).parent.parent/'frontend'/'demo-rectangle.svg'
        db.execute('INSERT OR IGNORE INTO media_assets(storage_key,url,mime_type,width,height,byte_size,alt_text) '
                   'VALUES (\'learning/rectangle.svg\',\'/demo-rectangle.svg\',\'image/svg+xml\',480,240,?,?)',
                   (image.stat().st_size,'Hình chữ nhật dài 18 cm, rộng 9 cm.'))
        asset=db.execute('SELECT id FROM media_assets WHERE storage_key=\'learning/rectangle.svg\'').fetchone()[0]
        lesson=db.execute('SELECT id,body_json FROM lessons WHERE client_key=\'g5-area\'').fetchone()
        if lesson and not db.execute('SELECT 1 FROM lesson_assets WHERE lesson_id=? AND asset_id=?',(lesson['id'],asset)).fetchone():
            blocks=json.loads(lesson['body_json']) + [
                {'type':'text','text':'Ví dụ minh họa: hình chữ nhật dài 18 cm và rộng 9 cm.'},
                {'type':'image','asset_id':asset},
                {'type':'math','latex':r'S=18\times9=162\ \mathrm{cm}^2',
                 'mathml':'<math xmlns="http://www.w3.org/1998/Math/MathML"><mi>S</mi><mo>=</mo><mn>18</mn><mo>×</mo><mn>9</mn><mo>=</mo><mn>162</mn><msup><mi>cm</mi><mn>2</mn></msup></math>'}]
            db.execute('UPDATE lessons SET body_json=? WHERE id=?',(packed(blocks),lesson['id']))
            db.execute('INSERT INTO lesson_assets VALUES (?,?)',(lesson['id'],asset))


def password_hash(password):
    if not isinstance(password, str) or not 6 <= len(password) <= 128:
        raise APIError('Mật khẩu cần từ 6 đến 128 ký tự.')
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, ITERATIONS)
    return f'pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}'


def verify_password(password, encoded):
    # Same work for unknown usernames; never disclose which identifier exists.
    encoded = encoded or f'pbkdf2_sha256${ITERATIONS}${"00"*16}${"00"*32}'
    _, iterations, salt, expected = encoded.split('$')
    result = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(result.hex(), expected)


def limit_auth(handler):
    key = handler.client_address[0]
    clock = time.monotonic()
    with _auth_lock:
        for address in list(_attempts):
            _attempts[address] = [t for t in _attempts[address] if t > clock - 300]
            if not _attempts[address]:
                del _attempts[address]
        attempts = _attempts.setdefault(key, [])
        if len(attempts) >= 30:
            raise APIError('Đã thử nhiều lần. Em hãy đợi 5 phút rồi đăng nhập lại.', 429)
        attempts.append(clock)


def student_cookie_name(handler):
    # Trusted server configuration only. Product startup leaves this unset.
    return getattr(getattr(handler, 'server', None), 'student_cookie_name', COOKIE)


def read_session(handler, db):
    from .family_accounts import family_present, read_learner_session
    if family_present(handler):
        return read_learner_session(handler, db)
    cookie = SimpleCookie()
    try:
        cookie.load(handler.headers.get('Cookie', ''))
        name = student_cookie_name(handler)
        token = cookie[name].value if name in cookie else ''
    except Exception:
        token = ''
    digest = hashlib.sha256(token.encode()).hexdigest()
    return db.execute('SELECT s.*, a.birth_year, a.invite_code, a.vip_expires_at, a.vip_plus_expires_at, '
                      'p.id student_id,p.full_name FROM auth_sessions s JOIN accounts a ON a.id=s.account_id '
                      'JOIN students p ON p.account_id=a.id WHERE s.token_hash=? AND s.expires_at>? '
                      'AND a.status=\'active\' AND p.status=\'active\'', (digest, stamp())).fetchone()


def issue_session(handler, db, account_id):
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    db.execute('DELETE FROM auth_sessions WHERE expires_at<=?', (stamp(),))
    db.execute('INSERT INTO auth_sessions VALUES (?,?,?,?,?)',
               (hashlib.sha256(token.encode()).hexdigest(), account_id, csrf, stamp(), stamp(now()+timedelta(days=7))))
    handler.api_headers = {'Set-Cookie': session_cookie(student_cookie_name(handler), token, 604800)}
    return db.execute('SELECT s.*,a.birth_year,a.invite_code,a.vip_expires_at,p.id student_id,p.full_name '
                      'FROM auth_sessions s JOIN accounts a ON a.id=s.account_id JOIN students p ON p.account_id=a.id '
                      'WHERE s.token_hash=?', (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()


def text_field(body, key, maximum, minimum=1):
    value = body.get(key)
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise APIError(f'Thông tin {key} không hợp lệ.')
    return value.strip()


def nickname_field(body):
    try:
        return validate_nickname(body.get('name'))
    except ValueError as error:
        raise APIError(str(error)) from error


def register(handler, db, body, credential=None):
    from .system_settings import require_feature
    require_feature(db, 'registration_open')
    if getattr(handler.server,'website_readiness_enabled',False) or 'legalConsent' in body:
        from .website_legal import validate_consent
        validate_consent(body)
    login = text_field(body, 'login', 100, 3).lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_.@+\-]{2,99}', login):
        raise APIError('Tên đăng nhập dùng ít nhất 3 chữ cái không dấu, số hoặc . _ @ + -')
    name = nickname_field(body)
    birth = body.get('birthYear')
    year, _ = academic()
    if type(birth) is not int or not 1 <= year-birth-5 <= 5:
        raise APIError('Năm sinh cần tương ứng học sinh khối 1–5 trong năm học hiện tại.')
    if body.get('inviteCode') or body.get('referralCode'):
        raise APIError('Chức năng này đã ngừng sử dụng.', 410)
    credential = credential or password_hash(body.get('password'))
    if (db.execute('SELECT 1 FROM accounts WHERE lower(login_identifier)=?', (login,)).fetchone()
            or db.execute('SELECT 1 FROM staff_users WHERE login=?', (login,)).fetchone()):
        raise APIError('Tên đăng nhập này đã được sử dụng.', 409)
    if (schema_probe(db,'family_accounts').fetchone()
            and db.execute('SELECT 1 FROM family_accounts WHERE email=?', (login,)).fetchone()):
        raise APIError('Tên đăng nhập này đã được sử dụng.', 409)
    code = secrets.token_hex(8).upper()
    aid = db.execute('INSERT INTO accounts(account_code,login_identifier,birth_year,invite_code,created_at,password_hash) '
                     'VALUES (?,?,?,?,?,?)', ('ACC-'+code,login,birth,'5B'+code[:10],stamp(),credential)).lastrowid
    sid = db.execute('INSERT INTO students(student_code,full_name,grade_level,account_id) VALUES (?,?,?,?)',
                     ('HS-'+code,name,year-birth-5,aid)).lastrowid
    ensure_grade(db, sid, birth)
    mascot = db.execute('SELECT id FROM mascots WHERE name=\'Mầm Sách\'').fetchone()[0]
    db.execute('INSERT INTO student_companions(student_id,mascot_id) VALUES (?,?)', (sid,mascot))
    # Historical migration fixtures may register before0017 adds the column.
    # Current initialized databases always write the new default explicitly.
    if any(column['name']=='theme' for column in db.execute('PRAGMA table_info(learning_preferences)')):
        db.execute('INSERT INTO learning_preferences(student_id,theme) VALUES (?,?)', (sid,DEFAULT_THEME))
    else:
        db.execute('INSERT INTO learning_preferences(student_id) VALUES (?)', (sid,))
    if getattr(handler.server,'website_readiness_enabled',False) or 'legalConsent' in body:
        from .website_legal import record_consent
        record_consent(db,aid,body)
    return issue_session(handler,db,aid)


def prepare_login(path, body, staff_only=False):
    """Do expensive verification without reserving SQLite's single writer."""
    login = text_field(body, 'login', 100, 3).lower()
    password = body.get('password', '')
    if not isinstance(password, str) or len(password) > 128:
        raise APIError('Thông tin đăng nhập không đúng.', 401)
    with connect(path) as db:
        account = None if staff_only else db.execute(
            "SELECT a.id,a.password_hash FROM accounts a JOIN students s ON s.account_id=a.id "
            "WHERE a.login_identifier=? AND a.status='active' AND s.status='active'", (login,)).fetchone()
        staff = db.execute("SELECT id,password_hash FROM staff_users WHERE login=? AND status='active'", (login,)).fetchone()
    # One real derivation for a unique active identity, one dummy for unknown names.
    # Retain both candidates for legacy imports with an identifier in both tables.
    candidates = [('student', account)] if account else []
    if staff:
        candidates.append(('staff', staff))
    for principal, candidate in candidates or [('unknown', None)]:
        credential = candidate['password_hash'] if candidate else None
        if verify_password(password, credential) and candidate and credential:
            return principal, candidate['id'], credential, login
    raise APIError('Thông tin đăng nhập không đúng.', 401)


def verified_login(db, proof):
    """Recheck credentials and status after acquiring the write transaction."""
    principal, identity, credential, login = proof
    if principal == 'staff':
        row = db.execute("SELECT * FROM staff_users WHERE id=? AND password_hash=? AND login=? AND status='active'",
                         (identity, credential, login)).fetchone()
    else:
        row = db.execute("SELECT a.* FROM accounts a JOIN students s ON s.account_id=a.id "
                         "WHERE a.id=? AND a.password_hash=? AND a.login_identifier=? AND a.status='active' AND s.status='active'",
                         (identity, credential, login)).fetchone()
    if not row:
        raise APIError('Thông tin đăng nhập vừa thay đổi. Hãy đăng nhập lại.', 401)
    return row


def grade_for_student(db, sid, birth):
    if schema_probe(db,'family_children','table').fetchone():
        child = db.execute('SELECT declared_grade,grade_academic_year FROM family_children WHERE student_id=?', (sid,)).fetchone()
        if child:
            return max(1, min(5, child['declared_grade'] + max(0, academic()[0] - child['grade_academic_year'])))
    if schema_probe(db,'local_pilot_family_grades','table').fetchone():
        child = db.execute('SELECT declared_grade,grade_academic_year FROM local_pilot_family_grades WHERE pilot_student_id=?', (sid,)).fetchone()
        if child:
            return max(1, min(5, child['declared_grade'] + max(0, academic()[0] - child['grade_academic_year'])))
    return max(1, min(5, academic()[0] - birth - 5))


def grades_for_students(db,students):
    """Same declared-grade policy for an already selected set of learners."""
    students=dict(students);year=academic()[0]
    result={sid:max(1,min(5,year-birth-5))for sid,birth in students.items()}
    selected=packed(list(students));found=set()
    if students and schema_probe(db,'family_children','table').fetchone():
        for sid,grade,anchor in db.execute('SELECT student_id,declared_grade,grade_academic_year FROM family_children WHERE student_id IN(SELECT value FROM json_each(?))',(selected,)):
            result[sid]=max(1,min(5,grade+max(0,year-anchor)));found.add(sid)
    remaining=[sid for sid in students if sid not in found]
    if remaining and schema_probe(db,'local_pilot_family_grades','table').fetchone():
        for sid,grade,anchor in db.execute('SELECT pilot_student_id,declared_grade,grade_academic_year FROM local_pilot_family_grades WHERE pilot_student_id IN(SELECT value FROM json_each(?))',(packed(remaining),)):
            result[sid]=max(1,min(5,grade+max(0,year-anchor)))
    return result


def ensure_grade(db, sid, birth):
    year, _ = academic()
    grade = grade_for_student(db, sid, birth)
    label = f'{year}–{year+1}'
    row = db.execute('SELECT id FROM academic_years WHERE label=?', (label,)).fetchone()
    if row:
        ayid = row[0]
    else:
        ayid = db.execute('INSERT INTO academic_years(label,grade_effective_from,instruction_starts_on,ends_on) VALUES (?,?,?,?)',
                         (label,f'{year}-07-01',f'{year}-09-05',f'{year+1}-06-30')).lastrowid
    if not db.execute('SELECT 1 FROM student_grades WHERE student_id=? AND academic_year_id=?', (sid, ayid)).fetchone():
        db.execute('INSERT INTO student_grades VALUES (?,?,?)', (sid,ayid,grade))
    return grade, ayid


def owned_attempt(db, session, exam_id):
    row = db.execute('SELECT a.*,e.title,e.exam_code,e.grade_level,e.response_mode FROM exam_attempts a JOIN exams e ON e.id=a.exam_id '
                     'WHERE a.exam_id=? AND a.student_id=?', (exam_id,session['student_id'])).fetchone()
    if not row:
        raise APIError('Không tìm thấy bài làm của tài khoản này.',404)
    return row


def blocks_text(blocks):
    return ' '.join(b.get('text', b.get('latex', '')) for b in blocks
                    if isinstance(b, dict) and b.get('type') in ('text','math'))


def practice_score(earned,total):
    if not total:return 0
    return min(9.9,round(earned/total*10,1)) if earned<total else 10.0


def exam_list_item(db,attempt,clock,assessment_state=None):
    from .practice_sessions import project
    submitted=attempt['status']=='submitted'
    return {'id':str(attempt['exam_id']),'code':attempt['exam_code'],'title':attempt['title'],
            'grade':attempt['grade_level'],'submittedAt':attempt['submitted_at'] if submitted else None,
            'score':practice_score(attempt['earned_points'],attempt['total_points']) if submitted and attempt['total_points'] else None,
            'summaryOnly':True,**project(clock),**(assessment_state or {})}


def exam_view(db, attempt, summary=False, *, annotations=None):
    submitted = attempt['status'] == 'submitted'
    from .practice_ai import wallet_eligible
    ai_eligible=wallet_eligible(db,'main',attempt['id'],attempt['student_id'])
    from .practice_ai import member_eligible
    writing_available=ai_eligible and (submitted or member_eligible(db,attempt['student_id']))
    explanations={str(r['position']):r['explanation'] for r in db.execute('SELECT position,explanation FROM practice_essay_drafts WHERE attempt_id=?',(attempt['id'],))} if ai_eligible else {}
    from .wallet_essay_uploads import metadata as essay_files
    attached_files=essay_files(db,attempt['id']) if ai_eligible else []
    from .study_retake import root_id, exists, versions_retakable
    lineage = {'rootExamId':str(root_id(db,attempt['exam_id'])) if exists(db,'study_retakes') else str(attempt['exam_id'])}
    if submitted:
        own=db.execute('SELECT owner_student_id,form_id,status FROM exams WHERE id=?',(attempt['exam_id'],)).fetchone()
        lineage['canRetake']=bool(own and own['owner_student_id']==attempt['student_id'] and own['form_id'] is None and own['status']=='published'
            and db.execute("SELECT 1 FROM exams WHERE id=? AND status='published'",(int(lineage['rootExamId']),)).fetchone()
            and versions_retakable(db,attempt['exam_id']))
    if summary and submitted:
        from .practice_ai import history_states
        return {'id':str(attempt['exam_id']),'code':attempt['exam_code'],'title':attempt['title'],
                'grade':attempt['grade_level'],'submittedAt':attempt['submitted_at'],
                  'score':practice_score(attempt['earned_points'],attempt['total_points']),'questions':[],**lineage,**history_states(db,attempt['student_id'],'main').get(str(attempt['exam_id']),{})}
    answers = {str(r['position']):r['answer'] for r in db.execute('SELECT position,answer FROM exam_draft_answers WHERE attempt_id=?', (attempt['id'],))}
    pins={r['position']:r for r in db.execute('SELECT * FROM practice_exam_items WHERE exam_id=?',(attempt['exam_id'],))} if schema_probe(db,'practice_exam_items','table').fetchone() else {}
    questions = []
    writing_policy=bool(submitted and schema_probe(db,'main_submission_policy_v1','table').fetchone()and db.execute('SELECT 1 FROM main_submission_policy_v1 WHERE attempt_id=?',(attempt['id'],)).fetchone())
    awarded_points=dict(db.execute('SELECT position,awarded_points FROM exam_answers WHERE attempt_id=?',(attempt['id'],))) if submitted else {}
    item_rows=db.execute('SELECT i.position,i.max_points AS item_max_points,i.options_json AS exam_options_json,v.*,q.question_code,t.title topic_title FROM exam_items i '
                          'JOIN question_versions v ON v.id=i.question_version_id JOIN questions q ON q.id=v.question_id '
                          'JOIN topics t ON t.id=q.topic_id WHERE i.exam_id=? ORDER BY i.position', (attempt['exam_id'],)).fetchall()
    if annotations is None:
        from .question_annotations import Snapshot
        annotations=Snapshot(db,[r['id']for r in item_rows])
    input_guides=None
    visuals={}
    if attempt['grade_level'] in (1,2) and item_rows:
        sources=tuple('version:'+str(row['id']) for row in item_rows)
        visuals=dict(db.execute('SELECT source_key,visual_json FROM learning_question_tags WHERE source_key IN ('+','.join('?' for _ in sources)+')',sources))
    for row in item_rows:
        prompt = json.loads(row['prompt_json'])
        rule = json.loads(row['grading_rule_json'])
        # options are immutable per exam, not a client-generated shuffle.
        options = json.loads(row['exam_options_json'])
        question = {'id':str(row['position']),'text':blocks_text(prompt),'prompt':prompt,
                    'topicTitle':row['topic_title']}
        from .answers import response_mode
        pin=pins.get(row['position'])
        item_mode=pin['response_mode'] if pin else response_mode(rule,attempt['response_mode'])
        if pin:question.update(contentKey=pin['content_key'],topicTitle=pin['topic_title'])
        from .practice_assessment import main_rule,metadata
        item_mode=main_rule(rule,item_mode)
        question['responseMode']=item_mode
        question['isEssay']=writing_available and item_mode=='essay'
        if question['isEssay']and(not submitted or writing_policy):question['writingOnly']=True
        question['hasFinalAnswer']=__import__('backend.practice_assessment',fromlist=['has_final_answer']).has_final_answer(rule)
        if ai_eligible:question['attachments']=[f for f in attached_files if f['position']==row['position']]
        question['assessment']={'maxPoints':str(rule.get('maxPoints',row['item_max_points'])),'version':'practice-essay-20261210-v1'}
        if item_mode == 'choice':
            question['options'] = options
        else:
            question['answerKind'] = rule.get('answerKind', 'auto')
            if input_guides is None:
                input_guides={}
                if schema_probe(db,'mcq_versions').fetchone():
                    input_guides={r['version_id']:json.loads(r['metadata_json']).get('inputGuide')for r in db.execute('SELECT version_id,metadata_json FROM mcq_versions WHERE version_id IN(SELECT value FROM json_each(?))',(json.dumps([r['id']for r in item_rows]),))}
            guide=input_guides.get(row['id'])
            if guide:question['inputGuide']={k:guide[k] for k in ('instruction','labels','units','separator')}
        if submitted:
            question['questionCode']=row['question_code']
            steps = json.loads(row['solution_steps_json'])
            question.update(answer=rule['answer'],steps=[blocks_text([b]) for b in steps],
                            solution=steps,thinking=blocks_text(json.loads(row['hints_json'])))
            question['correct'] = bool(awarded_points.get(row['position'],0))
        if annotations is not None:annotations.apply(row['id'],question,submitted=submitted)
        else:
            from .curriculum_samples import annotate as annotate_sample
            annotate_sample(db,row['id'],question,submitted=submitted)
            from .sgk_free_bank import annotate as annotate_sgk
            annotate_sgk(db,row['id'],question,submitted=submitted)
            from .cdnc_bank import annotate as annotate_cdnc
            annotate_cdnc(db,row['id'],question,submitted=submitted)
        native_rule=rule
        if native_rule.get('nativeGroups'):
            question['assessment']={'maxPoints':str(row['item_max_points']),'version':'cdnc-groups-20261213-v1'}
            question['originalQuestionType']=native_rule.get('originalQuestionType','ESSAY' if native_rule.get('essay') else 'FILL')
            question['webPracticeMode']=native_rule.get('webPracticeMode','short_answer_proxy')
            if submitted:
                from .cdnc_answers import answer_text,evaluate
                question['answer']=answer_text(native_rule)
                check=evaluate(answers.get(str(row['position']),''),native_rule)
                question['correct']=check['correct']
                question['answerGroupResults']=check['groups']
                question['earnedPoints']=str(awarded_points.get(row['position'],0))
                if question.get('nativeLesson'):question['lesson']=question['nativeLesson']
        if attempt['grade_level'] in (1,2):
            visual=visuals.get('version:'+str(row['id']))
            if visual:question['visual']={**json.loads(visual),'examId':attempt['exam_id'],'position':row['position']}
        if submitted and question.get('writingOnly'):
            question['correct']=False if not explanations.get(str(row['position']),'').strip()and not question.get('attachments')else None
            question['earnedPoints']='0'
        questions.append(question)
    assets = [dict(r) for r in db.execute('SELECT DISTINCT m.* FROM media_assets m JOIN question_assets a ON a.asset_id=m.id '
                                         'JOIN exam_items i ON i.question_version_id=a.question_version_id WHERE i.exam_id=?', (attempt['exam_id'],))]
    start = datetime.fromisoformat(attempt['started_at'].replace('Z','+00:00'))
    due = datetime.fromisoformat(attempt['due_at'].replace('Z','+00:00'))
    result = {**lineage,'id':str(attempt['exam_id']),'code':attempt['exam_code'],'title':attempt['title'],
              'grade':attempt['grade_level'],'responseMode':attempt['response_mode'],'questions':questions,'assets':assets,'answers':answers,'aiEligible':ai_eligible,'explanations':explanations,
              'index':attempt['cursor'],'startedAt':int(start.timestamp()*1000),'expiresAt':int(due.timestamp()*1000)}
    if schema_probe(db,'family_exam_revisions').fetchone():
        revision = db.execute('SELECT revision FROM family_exam_revisions WHERE attempt_id=?', (attempt['id'],)).fetchone()
        result['revision'] = revision[0] if revision else 0
    result['reference']='pilot:'+str(attempt['exam_id']) if schema_probe(db,'pilot_environment').fetchone() else 'main:'+str(attempt['exam_id'])
    from .purchased_credits import receipt as purchased_receipt
    purchased=purchased_receipt(db,attempt['student_id'],attempt['exam_id'])
    if purchased:result['purchasedCredits']=purchased
    from .practice_sessions import projection
    result.update(projection(db,'main',attempt['exam_id']))
    if result.get('runState')=='running':result['expiresAt']=result['serverTime']+result['remainingMs']
    if submitted:
        end = datetime.fromisoformat(attempt['submitted_at'].replace('Z','+00:00'))
        result.update(submittedAt=attempt['submitted_at'],correct=attempt['earned_points'],
                      score=practice_score(attempt['earned_points'],attempt['total_points']),
                      duration=max(0,int((min(end,due)-start).total_seconds())))
    if submitted and ai_eligible:result['correct']=sum(q.get('correct')is True for q in questions)
    if submitted and result.get('totalMs') is not None:result['duration']=max(0,(result['totalMs']-result['remainingMs'])//1000)
    if submitted:
        from .practice_ai import attach
        attach(db,'main',attempt['id'],result)
    return result


def exam_mutation(db,attempt):
    """The runner already owns pinned questions; acknowledge committed draft state."""
    from .practice_sessions import projection
    revision=db.execute('SELECT revision FROM family_exam_revisions WHERE attempt_id=?',(attempt['id'],)).fetchone()
    answers={str(row['position']):row['answer'] for row in db.execute('SELECT position,answer FROM exam_draft_answers WHERE attempt_id=?',(attempt['id'],))}
    return {'id':str(attempt['exam_id']),'index':attempt['cursor'],'answers':answers,'revision':revision[0] if revision else 0,'mutationOnly':True,**projection(db,'main',attempt['exam_id'])}


def submit(db, attempt):
    if attempt['status'] == 'submitted':
        return
    from .practice_sessions import finish
    finish(db,'main',attempt['exam_id'])
    from .practice_ai import wallet_eligible
    weighted=wallet_eligible(db,'main',attempt['id'],attempt['student_id'])
    from .practice_ai import member_eligible
    writing_only=weighted and member_eligible(db,attempt['student_id'])
    if writing_only:db.execute('INSERT OR IGNORE INTO main_submission_policy_v1 VALUES(?,?)',(attempt['id'],stamp()))
    earned = 0;total = 0
    # Pins belong to the whole immutable exam, not a separate schema/read lookup
    # for every question. Answers and clock still come from this writer snapshot.
    pins={r['position']:r['response_mode'] for r in db.execute(
        'SELECT position,response_mode FROM practice_exam_items WHERE exam_id=?',(attempt['exam_id'],))} if schema_probe(db,'practice_exam_items','table').fetchone() else {}
    answer_rows=[]
    from .answers import matches, response_mode
    from .practice_assessment import main_rule,answer_correct,points
    rows = db.execute('SELECT i.position,i.max_points,v.grading_rule_json,d.answer FROM exam_items i '
                       'JOIN question_versions v ON v.id=i.question_version_id LEFT JOIN exam_draft_answers d '
                       'ON d.attempt_id=? AND d.position=i.position WHERE i.exam_id=? ORDER BY i.position',
                       (attempt['id'],attempt['exam_id'])).fetchall()
    for row in rows:
        answer = row['answer'] or ''
        rule = json.loads(row['grading_rule_json'])
        mode=pins[row['position']] if row['position'] in pins else response_mode(rule,attempt['response_mode'])
        mode=main_rule(rule,mode)
        correct = int(answer_correct(rule,answer)) if mode=='essay' else int(matches(answer, rule) if mode == 'typed' else answer == str(rule['answer']))
        maximum=float(points(rule.get('maxPoints',row['max_points']))or row['max_points'])if weighted else 1
        ratio=None
        if rule.get('nativeGroups'):
            from .cdnc_answers import score_ratio
            ratio=score_ratio(answer,rule)
            if weighted:maximum=float(points(row['max_points'])or row['max_points'])
        if writing_only and mode=='essay':correct=0;ratio=None
        award=maximum*(float(ratio) if ratio is not None else correct)
        total+=maximum;earned+=award
        answer_rows.append((attempt['id'],attempt['exam_id'],row['position'],packed({'answer':answer}),award))
    db.executemany('INSERT INTO exam_answers VALUES (?,?,?,?,?)',answer_rows)
    db.execute('UPDATE exam_attempts SET status=\'submitted\',submitted_at=?,earned_points=?,total_points=? WHERE id=?',
               (stamp(),earned,total,attempt['id']))
    from .practice_ai import main_enqueue
    main_enqueue(db,attempt)


def create_exam(db, session, body, *, native_db=None, quote_only=False, free_sgk=False):
    from .learning_update import consume, membership
    from . import purchased_credits as credits
    sku=credits.funding(body)
    if not free_sgk:
        from .signup_trials import current as active_signup_trial
        if active_signup_trial(db,session['student_id']):raise APIError('Ưu đãi tài khoản mới chỉ xuất câu và đề từ kho dùng thử tại mục Luyện tập.',403)
    if not sku and not free_sgk and not quote_only:
        from .sgk_free_bank import active as sgk_bank_active
        if sgk_bank_active(db):
            # Old open tabs cannot bypass the current wallet by calling the old
            # allocator. SGK has its dedicated free endpoint; history is retained.
            category=body.get('category') or ('content' if body.get('topic') or body.get('maxWeek') is not None else 'combined')
            if category=='combined':
                from .practice_exports import create as wallet_export
                return wallet_export(db,session,{'kind':'exam_general','count':body.get('count',10),'requestKey':body.get('requestKey')})['exam']
            raise APIError('Trang luyện tập đã được cập nhật. Em hãy tải lại và chọn SGK hoặc chuyên đề/độ khó trước khi xuất.',409)
    sid=session['student_id']
    selector_fields={'count','difficulty','topic','category','week','maxWeek','school','funding'}
    if sku or quote_only:
        if not sku:raise APIError('Chọn loại lượt đã mua cần xem trước.')
        allowed=selector_fields|(set() if quote_only else {'requestKey','quoteId','confirmPurchased'})
        if set(body)-allowed:raise APIError('Chỉ gửi tiêu chí và xác nhận tạo đề.')
        selector={k:body[k] for k in body if k in selector_fields}
    if not quote_only:
        key = text_field(body,'requestKey',80,8)
        old = db.execute('SELECT exam_id FROM exam_attempts WHERE student_id=? AND request_key=?', (sid,key)).fetchone()
        if old:
            if sku:
                previous=credits.recent_request(db,session,key,body)
                if previous:return previous
                raise APIError('Mã yêu cầu đã dùng cho một bài khác.',409)
            if credits.receipt(db,sid,old[0]):raise APIError('Mã yêu cầu đã dùng với nguồn lượt khác.',409)
            return exam_view(db,owned_attempt(db,session,old[0]))
    if 'family_id' in session:
        active = db.execute("SELECT exam_id FROM exam_attempts WHERE student_id=? AND status='in_progress' AND due_at>? LIMIT 1",
                            (session['student_id'], stamp())).fetchone()
        if active:
            raise APIError('Con còn bài đang làm. Hãy tiếp tục hoặc nộp bài trước khi mở lượt mới.', 409)
    count, difficulty = body.get('count',10), body.get('difficulty',0)
    if type(count) is not int or count not in (3,10) or type(difficulty) is not int or difficulty not in range(4):
        raise APIError('Số câu hoặc độ khó không hợp lệ.')
    if sku==credits.EXAMS and count!=credits.COMPLETE_COUNT:
        raise APIError('Một lượt tạo đề đã mua dùng cho một đề đủ 10 câu.')
    if db.execute('SELECT count(*) FROM exam_attempts WHERE student_id=? AND started_at>?',
                  (session['student_id'],stamp(now()-timedelta(hours=1)))).fetchone()[0] >= 60:
        raise APIError('Em đã tạo nhiều đề. Hãy tiếp tục bài đang làm trước.',429)
    if quote_only:
        grade = grade_for_student(db,sid,session['birth_year'])
    else:
        grade, ayid = ensure_grade(db,sid,session['birth_year'])
    from .content_retirement import retired
    if retired(db,grade) and not free_sgk:raise APIError('Kho lớp5 cũ đã ngừng cấp đề mới; em hãy dùng Luyện tập mới.',503)
    topic = body.get('topic','')
    if not isinstance(topic,str) or len(topic)>60:
        raise APIError('Chuyên đề không hợp lệ.')
    category = body.get('category') or ('content' if topic or body.get('maxWeek') is not None else 'combined')
    if category not in ('content','combined','school'): raise APIError('Loại luyện tập không hợp lệ.')
    if category=='combined' and (topic or body.get('maxWeek') is not None or body.get('week') is not None or count==3):
        raise APIError('Phạm vi này thuộc luyện theo nội dung.')
    if category=='content' and not topic and body.get('maxWeek') is None:
        raise APIError('Chọn chuyên đề hoặc chương trình trên lớp.')
    if category=='combined' and difficulty==3: raise APIError('Đề tổng hợp có ba mức: Cơ bản, Nâng cao, Khó.')
    if category=='school':
        if membership(db,session) not in ('VIP+','SVip'): raise APIError('Đề theo trường dành cho VIP+.',403)
        if grade!=5: raise APIError('Đề theo trường chỉ dành cho khối 5.',403)
        if body.get('school') not in ('cau-giay','ngoai-ngu','ntt'): raise APIError('Trường không hợp lệ.')
        raise APIError('Bộ đề theo trường đang được biên tập; chưa cấp đề hoặc trừ lượt.',503)
    max_week = 35 if free_sgk else academic()[1] if body.get('maxWeek') is not None else 35
    exact_week = body.get('week')
    if exact_week is not None and (type(exact_week) is not int or exact_week not in range(1,academic()[1]+1)):
        raise APIError('Tuần học không hợp lệ.')
    from .question_bank import published_version_ids
    pool = published_version_ids(db, grade, difficulty + 1, max_week, topic, exact_week,
                                 session=session, purpose='practice')
    if free_sgk:
        from .sgk_free_bank import rows as sgk_rows
        allowed_sgk={r['version_id'] for r in sgk_rows(db,grade,difficulty-1,topic)}
        pool=[vid for vid in pool if vid in allowed_sgk]
    from .learning_identity import fresh_versions
    pool = fresh_versions(db, sid, pool)
    if len(pool)<count:
        raise APIError('Chưa đủ câu mới chưa từng cấp trong phạm vi này. Lượt được giữ nguyên; em có thể mở lịch sử để ôn lại.',409)
    if sku:
        from .wallet_qa import QuoteChanged
        balances=credits.balance(db,sid,native_db)
        eligible_versions=set(pool)
        candidates={r['id']:r['question_id'] for r in db.execute(
            'SELECT v.id,v.question_id FROM question_versions v JOIN questions q ON q.id=v.question_id '
            'WHERE q.grade_id=? AND v.status=\'published\'',(grade,)) if r['id'] in eligible_versions}
        seen={r[0] for r in db.execute('SELECT DISTINCT v.question_id FROM exam_attempts a '
            'JOIN exam_items i ON i.exam_id=a.exam_id JOIN question_versions v ON v.id=i.question_version_id '
            'WHERE a.student_id=?',(sid,))} if sku==credits.QUESTIONS else set()
        fresh=[vid for vid in pool if candidates[vid] not in seen]
        if quote_only:
            if sku==credits.QUESTIONS:
                count_new=min(count,len(fresh),credits.amount_left(balances,sku))
                retained=[vid for vid in pool if candidates[vid] in seen]
                if count_new+len(retained)<count:
                    raise APIError('Không đủ lượt câu hỏi đã mua để tạo đề này. Số dư được giữ nguyên.',402)
                rng=secrets.SystemRandom()
                selected=rng.sample(fresh,count_new)+rng.sample(retained,count-count_new)
                rng.shuffle(selected)
            else:
                selected=secrets.SystemRandom().sample(pool,count)
            question_keys=[str(candidates[vid]) for vid in selected if candidates[vid] not in seen] if sku==credits.QUESTIONS else []
            purchased=credits.allocation(sku,balances,question_keys)
            ticket=credits.quote(db,session,sku,selector,{'selected':selected,'grade':grade,'purchased':purchased})
            return {**ticket,'purchased':purchased,'questionCount':count}
        prior=credits.confirm(db,session,sku,selector,body)
        selected=prior['selected']
        from .learning_identity import require_fresh
        require_fresh(db,sid,selected)
        if prior['grade']!=grade or len(selected)!=count or not set(selected)<=eligible_versions:
            raise QuoteChanged({},purchased=True)
        question_keys=[str(candidates[vid]) for vid in selected if candidates[vid] not in seen] if sku==credits.QUESTIONS else []
        purchased=credits.allocation(sku,balances,question_keys)
        if purchased['quantity']!=prior['purchased']['quantity']:
            raise QuoteChanged({'purchased':purchased},purchased=True)
    else:
        if category!='school' and not free_sgk: consume(db,session,category,key)
        previous = db.execute('SELECT exam_id FROM exam_attempts WHERE student_id=? ORDER BY id DESC LIMIT 1', (sid,)).fetchone()
        used = {r[0] for r in db.execute('SELECT question_version_id FROM exam_items WHERE exam_id=?', (previous[0],))} if previous else set()
        fresh = [qid for qid in pool if qid not in used]
        selected = secrets.SystemRandom().sample(fresh if len(fresh)>=count else pool,count)
    minutes = 10 if count==3 else 30
    code = '5B-'+secrets.token_hex(5).upper()
    title = ('Luyện theo trường · '+{'cau-giay':'Cầu Giấy','ngoai-ngu':'Ngoại ngữ','ntt':'Nguyễn Tất Thành'}[body['school']]+' · Mẫu tự biên soạn') if category=='school' else 'Luyện theo nội dung' if category=='content' else 'Luyện đề tổng hợp'
    from .question_bank import SAMPLE_LABEL
    placeholders = ','.join('?' for _ in selected)
    if SAMPLE_LABEL not in title and db.execute(
            'SELECT 1 FROM question_versions v JOIN questions q ON q.id=v.question_id '
            f"WHERE v.id IN ({placeholders}) AND q.question_code LIKE 'BANK2-%' LIMIT 1", selected).fetchone():
        title += ' · ' + SAMPLE_LABEL
    eid = db.execute('INSERT INTO exams(exam_code,title,grade_level,duration_minutes,status,academic_year_id,owner_student_id,mode,week_limit,created_at) '
                     'VALUES (?,?,?,?,\'published\',?,?,\'test\',?,?)',
                     (code,title,grade,minutes,ayid,session['student_id'],max_week,stamp())).lastrowid
    db.execute("UPDATE exams SET response_mode=? WHERE id=?", ('choice' if free_sgk else 'typed',eid))
    for position, qid in enumerate(selected,1):
        options = json.loads(db.execute('SELECT options_json FROM question_versions WHERE id=?',(qid,)).fetchone()[0])
        secrets.SystemRandom().shuffle(options)
        db.execute('INSERT INTO exam_items VALUES (?,?,?,?,?)', (eid,position,qid,1,packed(options)))
    db.execute('INSERT INTO exam_attempts(exam_id,student_id,started_at,due_at,status,request_key) VALUES (?,?,?,?,\'in_progress\',?)',
               (eid,session['student_id'],stamp(),stamp(now()+timedelta(minutes=minutes)),key))
    if sku:credits.debit(db,session,db,sid,eid,body,purchased,question_keys)
    from .practice_sessions import register
    register(db,'main',eid,session['student_id'],owned_attempt(db,session,eid)['due_at'],minutes*60000)
    return exam_view(db,owned_attempt(db,session,eid))


def lesson_payload(row):
    """Normalize legacy/admin lesson records without inventing an example."""
    try:
        presentation = json.loads(row['presentation_json'])
    except (ValueError, TypeError):
        presentation = {}
    lesson = dict(presentation) if isinstance(presentation, dict) else {}
    lesson.update(id=row['client_key'], grade=row['grade_id'], title=row['title'],
                  week=row['week_no'], topic=row['topic_client'])
    try:
        body = json.loads(row['body_json'])
    except (ValueError, TypeError):
        body = []
    lesson['body'] = body if isinstance(body, list) else []
    if not isinstance(lesson.get('theory'), str):
        lesson['theory'] = blocks_text(lesson['body'])
    example = lesson.get('example')
    lesson['example'] = ({'text': example['text'], 'steps': list(example['steps'])}
        if isinstance(example, dict) and isinstance(example.get('text'), str) and example['text'].strip() and
        isinstance(example.get('steps'), list) and all(isinstance(step, str) for step in example['steps']) else None)
    from .lesson_resources import lesson_video, project_materials, public_examples
    lesson['revision'] = row['revision']
    lesson['examples'] = public_examples(lesson)
    lesson['materials'] = project_materials(lesson.get('materials', []), 'main', row['client_key'], row['revision'])
    lesson['videoPreview'] = lesson_video(lesson, row['video_ref'] or '')
    lesson.pop('bunnyVideo', None)
    if lesson['videoPreview'] and lesson['videoPreview']['provider'] == 'bunny':
        lesson['video'] = lesson['videoPreview']
    lesson['videoRef'] = lesson['videoPreview'].get('href', '') if lesson['videoPreview'] else ''
    lesson['video_ref'] = lesson['videoRef']
    from .lesson_content import apply_sgk
    apply_sgk(lesson)
    return lesson


def vietnam_activity(rows):
    """Split recorded intervals at Vietnam midnight without changing UTC data."""
    def local_time(value):
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).astimezone(VN)

    totals = {}
    for row in rows:
        try:
            start = local_time(row['started_at'])
            end = local_time(row['last_seen_at'])
            if row['ended_at']:
                end = min(end, local_time(row['ended_at']))
        except (ValueError, TypeError, AttributeError):
            continue
        if end < start:
            continue
        totals.setdefault(start.date().isoformat(), 0)
        while start < end:
            midnight = start.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            stop = min(end, midnight)
            key = start.date().isoformat()
            totals[key] = totals.get(key, 0) + (stop - start).total_seconds()
            start = stop
    return {day: int(seconds) for day, seconds in totals.items()}


def plan_view(db,session):
    from .learning_update import membership
    from .signup_trials import snapshot as trial,benefit_snapshot
    account=db.execute('SELECT id,login_identifier,vip_expires_at,vip_plus_expires_at FROM accounts WHERE id=?',(session['account_id'],)).fetchone()
    result=identity_view(db,session)
    result['account'].update(membership=membership(db,session),vipExpiresAt=account['vip_expires_at'],vipPlusExpiresAt=account['vip_plus_expires_at'],signupTrial=trial(db,session['student_id']),signupBenefit=benefit_snapshot(db,session['student_id']))
    return result



def identity_view(db, session):
    """Small authenticated public-page snapshot; full learning state stays on demand."""
    sid = session['student_id']
    profile = db.execute('SELECT s.full_name,a.login_identifier FROM students s JOIN accounts a ON a.id=s.account_id WHERE s.id=?', (sid,)).fetchone()
    preferences = db.execute('SELECT * FROM learning_preferences WHERE student_id=?', (sid,)).fetchone()
    companion = db.execute('SELECT c.xp,m.name FROM student_companions c JOIN mascots m ON m.id=c.mascot_id WHERE student_id=?', (sid,)).fetchone()
    completed = {r['client_key']: {'date':r['first_completed_at'],'grade':r['grade_id']} for r in db.execute(
        "SELECT l.client_key,l.grade_id,p.first_completed_at FROM lesson_progress p JOIN lessons l ON l.id=p.lesson_id WHERE p.student_id=? AND l.client_key IN ('public-decimal','public-percent')", (sid,))}
    theme = preferences['theme'] if preferences else DEFAULT_THEME
    from .public_article_progress import merge
    merge(completed,preferences)
    from .family_accounts import learning_payload
    return learning_payload(session, {'authenticated':True,'csrf':session['csrf_token'],'name':safe_nickname(profile['full_name']),
            'account':{'id':session['account_id'],'login':profile['login_identifier']},'partial':True,
            'state':{'birthYear':session['public_birth_year'] if 'public_birth_year' in session.keys() else session['birth_year'],'completed':completed,
                     'mascot':mascot_code(companion['name'] if companion else None),
                     'points':companion['xp'] if companion else 0,
                     'theme':theme if theme in LEARNING_THEMES else DEFAULT_THEME}})


def published_lessons(db,grade):
    lessons = []
    source=db.execute("SELECT l.*,t.client_key topic_client FROM lessons l LEFT JOIN topics t ON t.id=l.topic_id WHERE l.grade_id=? AND l.client_key IS NOT NULL AND l.publication_status='published' AND l.week_no<=? ORDER BY l.week_no,l.id",(grade,academic()[1]+1)).fetchall()
    assets={}
    ids=[r['id']for r in source]
    for start in range(0,len(ids),70):
        chunk=ids[start:start+70]
        for a in db.execute('SELECT a.lesson_id owner_lesson,m.* FROM media_assets m JOIN lesson_assets a ON a.asset_id=m.id WHERE a.lesson_id IN ('+','.join('?'for _ in chunk)+') ORDER BY a.lesson_id,m.id',chunk):
            value=dict(a);owner=value.pop('owner_lesson');assets.setdefault(owner,[]).append(value)
    for row in source:
        from .content_retirement import retired, curriculum_outline_record
        if retired(db,grade) and not curriculum_outline_record(row):continue
        lesson = lesson_payload(row)
        lesson['assets']=assets.get(row['id'],[])
        lessons.append(lesson)
    from .sgk_free_bank import enrich_lessons
    enrich_lessons(db,lessons)
    return lessons


def state_view(db, session, review=False, read_only=False, personal_provider=None, practice_only=False, exam_summaries=False, page_view=None):
    from .signup_trials import snapshot as signup_trial_snapshot,benefit_snapshot
    from .family_features import companion_remaining
    from .mascot_unlocks import owned as owned_mascots
    from .boss_events import badges as boss_badges
    from .family_personal import summary as personal_summary
    if not read_only:
        from .family_personal import activate_held
        activate_held(db,session['account_id'])
    from .zoom_classroom import unread_summary
    from .learning_update import usage, membership as member_label
    from .notifications import inbox
    sid, aid = session['student_id'],session['account_id']
    grade = grade_for_student(db, sid, session['birth_year'])
    if not read_only:
        ensure_grade(db,sid,session['birth_year'])
    current = db.execute('SELECT login_identifier,vip_expires_at,vip_plus_expires_at FROM accounts WHERE id=?',(aid,)).fetchone()
    internal = page_view in(None,'dashboard','classroom')and bool(db.execute('SELECT 1 FROM access_entitlements WHERE account_id=? AND starts_at<=? '
                               'AND (ends_at IS NULL OR ends_at>?)',(aid,stamp(),stamp())).fetchone())
    membership = member_label(db,session)
    lessons=[]
    if not practice_only and page_view in (None,'dashboard','study'):
        from .content_retirement import retired
        from .practice_inventory_cache import get
        lessons=get(db,('lessons',grade,academic()[1],retired(db,grade)),lambda:published_lessons(db,grade))
    completed = {r['client_key']:{'date':r['first_completed_at'],'grade':r['grade_id']} for r in db.execute(
        'SELECT l.client_key,l.grade_id,p.first_completed_at FROM lesson_progress p JOIN lessons l ON l.id=p.lesson_id '
        'WHERE p.student_id=? AND l.client_key IS NOT NULL',(sid,))}if page_view in(None,'dashboard','study')else{}
    from .practice_sessions import paused as practice_paused
    exams = {}
    clocks={r['attempt_key']:r for r in db.execute("SELECT * FROM practice_sessions_v3 WHERE student_id=? AND provider='main'",(sid,))} if (practice_only or exam_summaries) and page_view in (None,'dashboard') else {}
    from .practice_ai import history_states
    include_exams=page_view in (None,'dashboard')
    ai_history=history_states(db,sid,'main') if include_exams else {}
    attempts=db.execute('SELECT a.*,e.title,e.exam_code,e.grade_level,e.response_mode FROM exam_attempts a JOIN exams e ON e.id=a.exam_id '
                          "WHERE a.student_id=? AND (a.status='in_progress' OR a.id IN(SELECT id FROM exam_attempts WHERE student_id=? AND status='submitted' ORDER BY id DESC LIMIT 100)) ORDER BY a.id DESC",(sid,sid)).fetchall() if include_exams else []
    from .exam_summary_batch import SummaryBatch
    summaries=SummaryBatch(db,attempts,ai_history)if not(practice_only or exam_summaries)else None
    for row in attempts:
        if not read_only and row['status']=='in_progress' and row['due_at']<=stamp() and not practice_paused(db,'main',row['exam_id']):
            submit(db,row)
            row = owned_attempt(db,session,row['exam_id'])
            ai_history=history_states(db,sid,'main')
            if summaries:summaries.history=ai_history
        exams[str(row['exam_id'])] = exam_list_item(db,row,clocks.get(str(row['exam_id'])),ai_history.get(str(row['exam_id']))) if practice_only or exam_summaries else summaries.view(row)if row['status']=='submitted'and row['exam_id']in summaries.lineage else exam_view(db,row,summary=True)
    active = next((eid for eid,exam in exams.items() if not exam.get('submittedAt')),'')
    if page_view=='study' and isinstance(session,dict) and 'mascot_name' in session:
        # Family identity already joins the selected child's avatar for the
        # footer. The lesson library needs no separate companion query.
        companion={'name':session['mascot_name'],'xp':session['mascot_xp'] or 0}
    else:
        companion = db.execute('SELECT c.xp,m.name FROM student_companions c JOIN mascots m ON m.id=c.mascot_id WHERE student_id=?',(sid,)).fetchone()
    preferences = db.execute('SELECT * FROM learning_preferences WHERE student_id=?',(sid,)).fetchone()
    from .public_article_progress import merge
    if page_view in(None,'dashboard','study'):merge(completed,preferences)
    theme = preferences['theme'] if preferences and 'theme' in preferences.keys() else DEFAULT_THEME
    activity = {} if practice_only or page_view not in (None,'dashboard') else vietnam_activity(db.execute('SELECT started_at,last_seen_at,ended_at FROM online_intervals WHERE student_id=?', (sid,)))
    notification_page = {'rows':[],'unreadCount':0,'total':0}if page_view is not None or isinstance(session,dict)and session.get('family_scope')=='child'else inbox(db,aid)
    classes = [dict(r) for r in db.execute('SELECT c.id,c.name,c.meeting_ref,t.full_name teacher FROM class_enrollments e '
                   'JOIN online_classes c ON c.id=e.class_id JOIN teachers t ON t.id=c.teacher_id WHERE e.student_id=? AND e.left_at IS NULL AND c.status=\'active\'',(sid,))]if internal else[]
    battles = {str(r['duel_id']):{'id':str(r['duel_id']),'mode':'human','grade':r['grade_id'],'outcome':r['outcome'] or 'left',
                'completed':r['status']=='completed','reason':'completed' if r['status']=='completed' else 'cancelled',
                'correct':0,'rounds':0,'points':r['delta'] or 0,'review':[],'date':r['ended_at'] or r['created_at']} for r in db.execute(
        'SELECT p.duel_id,p.outcome,d.grade_id,d.status,d.ended_at,d.created_at,x.delta FROM duel_players p JOIN duels d ON d.id=p.duel_id '
        'LEFT JOIN xp_events x ON x.duel_player_id=p.id WHERE p.student_id=? AND d.status IN (\'completed\',\'abandoned\') ORDER BY d.id DESC LIMIT 100',(sid,))} if not practice_only and page_view in (None,'dashboard','battle-result') else {}
    for record in (db.execute('SELECT result_json FROM arena_members WHERE student_id=? AND result_json IS NOT NULL',(sid,)) if not practice_only and page_view in (None,'dashboard','battle-result') else ()):
        battle=json.loads(record[0])
        if 'opponent' in battle:
            battle['opponent'] = safe_nickname(battle['opponent'])
        if isinstance(battle.get('players'), list):
            battle['players'] = [safe_nickname(name) for name in battle['players']]
        if battle['id'] in battles:
            battle['date']=battles[battle['id']]['date']
            battles[battle['id']]=battle
    from .system_settings import settings
    from .family_accounts import learning_payload
    remaining=companion_remaining(db,sid)if page_view in(None,'profile')else None
    unlocked=owned_mascots(db,sid)if page_view in(None,'profile')else[]
    badges=boss_badges(db,sid)if page_view in(None,'profile')else[]
    return learning_payload(session, {'authenticated':True,'csrf':session['csrf_token'],'features':settings(db),'arenaDiscipline':arena_discipline(db,sid)if page_view in(None,'arena','battle-result')else None,'name':safe_nickname(db.execute('SELECT full_name FROM students WHERE id=?',(sid,)).fetchone()[0]),
            'account':{'id':aid,'login':current['login_identifier'],'membership':membership,'signupTrial':signup_trial_snapshot(db,sid),'signupBenefit':benefit_snapshot(db,sid),'vipExpiresAt':current['vip_expires_at'],'vipPlusExpiresAt':current['vip_plus_expires_at'],'companionChangesRemaining':remaining,'unlockedMascots':unlocked,'bossBadges':badges,
                       'notifications':notification_page['rows'],'notificationUnreadCount':notification_page['unreadCount'],
                       'notificationTotal':notification_page['total'],'classes':classes if internal else [],'usage':usage(db,session)if page_view in(None,'dashboard','arena')else{},
                       'classroomUnread':unread_summary(db,session)if membership=='SVip'else{'total':0,'assignments':0,'fees':0,'classes':{}}},
            'personalSummary': personal_summary(db,session,personal_provider,grade=grade,include_games=False) if page_view=='profile' else personal_summary(db,session,personal_provider,grade=grade) if not practice_only and page_view in (None,'dashboard') else None,
            'questionBankReady': None if page_view not in (None,'dashboard') else bool(db.execute("SELECT 1 FROM questions q JOIN question_versions v ON v.question_id=q.id JOIN topics t ON t.id=q.topic_id WHERE q.grade_id=? AND v.status='published' AND t.client_key IS NOT NULL LIMIT 1", (grade,)).fetchone()),
            'lessons':lessons,'state':{'birthYear':session['public_birth_year'] if 'public_birth_year' in session.keys() else session['birth_year'],'companionChangesRemaining':remaining,'unlockedMascots':unlocked,'bossBadges':badges,
            'grade':grade,'week':academic()[1],
            'mascot':mascot_code(companion['name'] if companion else None),'points':companion['xp'] if companion else 0,
            'theme':theme if theme in LEARNING_THEMES else DEFAULT_THEME,
            'completed':completed,'exams':exams,'battles':battles,'activity':activity,'lastLesson':preferences['last_lesson'] if preferences else '', 'activeExam':active}})


def leaderboard(db, session, query):
    from .learning_update import membership
    kind, period, scope = (query.get(k,[v])[0] for k,v in [('kind','battle'),('period','all'),('scope','all')])
    if kind not in ('battle','activity','exams') or period not in ('day','week','month','all') or scope not in ('all','grade','class'):
        raise APIError('Bộ lọc xếp hạng không hợp lệ.')
    if scope=='class' and membership(db,session)!='SVip': raise APIError('Xếp hạng lớp Zoom dành cho học sinh nội bộ.',403)
    local = now().astimezone(VN)
    cutoff = local.replace(hour=0,minute=0,second=0,microsecond=0)
    if period=='week': cutoff -= timedelta(days=cutoff.weekday())
    if period=='month': cutoff = cutoff.replace(day=1)
    start = stamp(cutoff) if period!='all' else '1970-01-01T00:00:00Z'
    grade, ayid = ensure_grade(db,session['student_id'],session['birth_year'])
    # Each aggregate is reduced per student before joining the bounded ranking.
    metrics = {
        'battle':('SELECT student_id,sum(delta) value FROM xp_events WHERE awarded_at>=? GROUP BY student_id',),
        'lessons':('SELECT student_id,count(*) value FROM lesson_progress WHERE first_completed_at>=? GROUP BY student_id',),
        'exams':('SELECT student_id,count(*) value FROM exam_attempts WHERE status=\'submitted\' AND submitted_at>=? GROUP BY student_id',),
        'activity':('SELECT student_id,sum(max(0,strftime(\'%s\',last_seen_at)-max(strftime(\'%s\',started_at),strftime(\'%s\',?)))) value FROM online_intervals GROUP BY student_id',),
    }
    value = 'c.xp' if kind=='battle' and period=='all' else 'coalesce(m.value,0)'
    rows = db.execute(f'WITH metric AS ({metrics[kind][0]}) SELECT s.id,s.full_name,g.grade_id,c.xp,ma.name mascot,{value} value, '
                      "(SELECT count(*) FROM duel_players p JOIN duels d ON d.id=p.duel_id WHERE p.student_id=s.id AND p.outcome='win' AND d.status='completed') wins, "
                      "(SELECT count(*) FROM duel_players p JOIN duels d ON d.id=p.duel_id WHERE p.student_id=s.id AND p.outcome='lose' AND d.status='completed') losses, "
                      '(SELECT z.name FROM class_enrollments e JOIN online_classes z ON z.id=e.class_id WHERE e.student_id=s.id AND e.left_at IS NULL LIMIT 1) class_name '
                      'FROM students s JOIN accounts a ON a.id=s.account_id JOIN student_grades g ON g.student_id=s.id '
                      'JOIN student_companions c ON c.student_id=s.id JOIN mascots ma ON ma.id=c.mascot_id LEFT JOIN metric m ON m.student_id=s.id '
                      'WHERE g.academic_year_id=? AND (?<>\'grade\' OR g.grade_id=?) AND a.is_demo=0 AND a.status=\'active\' '
                      'AND (?<>\'class\' OR EXISTS(SELECT 1 FROM class_enrollments e JOIN class_enrollments mine '
                      'ON mine.class_id=e.class_id AND mine.student_id=? AND mine.left_at IS NULL '
                      'WHERE e.student_id=s.id AND e.left_at IS NULL)) ORDER BY value DESC,s.id LIMIT 50',
                      (start,ayid,scope,grade,scope,session['student_id'])).fetchall()
    return {'rows':[{'rank':i+1,'name':safe_nickname(r['full_name']),'value':round(r['value']/3600,2) if kind=='activity' else r['value'],
                     'mine':r['id']==session['student_id'],'class':r['class_name'] if scope=='class' else 'Lớp '+str(r['grade_id']),
                     'mascot':mascot_code(r['mascot']),'level':rank_level(r['xp']),'xp':r['xp'],
                     'wins':r['wins'],'losses':r['losses']} for i,r in enumerate(rows)]}


def arena_discipline(db, student_id):
    clock = time.time()
    row = db.execute('SELECT count(*) abandons,coalesce(sum(is_strike),0) strikes,'
                     'coalesce(max(cooldown_until),0) available FROM arena_discipline_events '
                     'WHERE student_id=? AND occurred_at>?', (student_id, clock - 86400)).fetchone()
    free = not db.execute('SELECT 1 FROM arena_discipline_events WHERE student_id=? '
                          'AND kind=\'disconnect\' AND occurred_at>? LIMIT 1',
                          (student_id, clock - 86400)).fetchone()
    available = row['available'] if row['available'] > clock else 0
    remaining = max(0, int(available - clock + 0.999))
    warning = ('Em đang tạm nghỉ đấu với người. Có thể luyện với máy trong lúc chờ.' if remaining else
               'Hãy chơi trọn trận để cả hai bạn cùng vui nhé.' if row['strikes'] else '')
    return {'availableAt': round(available * 1000), 'remainingSeconds': remaining,
            'recentAbandons': row['abandons'], 'recentStrikes': row['strikes'],
            'warning': warning, 'freeDisconnectAvailable': free}


def _require_arena_available(db, student_id, requester_id=None):
    discipline = arena_discipline(db, student_id)
    if discipline['remainingSeconds']:
        minutes = (discipline['remainingSeconds'] + 59) // 60
        message = (f'Em cần nghỉ đấu với người thêm {minutes} phút vì đã rời trận nhiều lần.'
                   if requester_id in (None, student_id) else
                   'Bạn chơi đang tạm nghỉ đấu với người. Em hãy chọn một phòng khác.')
        error = APIError(message, 429)
        error.arenaDiscipline = arena_discipline(db, requester_id or student_id)
        raise error


def _settle_arena_results(db, arena, *, recover_orphans=True):
    """Settle every terminal room, including one abandoned without a peer poll.

    The caller holds arena.lock and the SQLite write transaction. result_json
    and the event's unique key make all XP, refunds and strikes idempotent.
    """
    changed = False
    rooms = list(arena.rooms.values()) + list(arena.retired.values())
    for room in rooms:
        if room['status'] not in ('finished', 'cancelled'):
            continue
        members = list(db.execute('SELECT * FROM arena_members WHERE room_id=?', (room['id'],)))
        if not members:
            continue
        did = members[0]['duel_id']
        duel = db.execute('SELECT status,ended_at FROM duels WHERE id=?', (did,)).fetchone()
        if room['status'] == 'cancelled':
            if not duel['ended_at']:
                db.execute('UPDATE duels SET status=\'abandoned\',ended_at=? WHERE id=?', (stamp(), did))
                db.execute('DELETE FROM daily_usage WHERE category=\'human\' AND request_key=?', (room['id'],))
                changed = True
            elif room['id'] in arena.retired:
                arena.retired.pop(room['id'], None)
            continue
        if all(record['result_json'] for record in members):
            arena.retired.pop(room['id'], None)
            continue
        incomplete = room['interrupted']
        db.execute('UPDATE duels SET status=?,ended_at=coalesce(ended_at,?) WHERE id=?',
                   ('abandoned' if incomplete else 'completed', stamp(), did))
        for token, player in room['players'].items():
            digest = hashlib.sha256(token.encode()).hexdigest()
            record = next((m for m in members if m['token_hash'] == digest), None)
            if not record or record['result_json']:
                continue
            sid = record['student_id']
            trusted = arena._view(room, token)['result']
            trusted['id'] = str(did)
            abandoned = token in room.get('abandonedTokens', [])
            penalty = {'kind': None, 'strike': 0, 'cooldownSeconds': 0,
                       'xpDelta': 0, 'disconnectForgiven': False}
            refund = incomplete and not abandoned
            if incomplete and abandoned:
                kind = room.get('endReason', 'disconnect')
                clock = time.time()
                forgiven = kind == 'disconnect' and arena_discipline(db, sid)['freeDisconnectAvailable']
                strike = arena_discipline(db, sid)['recentStrikes'] + (not forgiven)
                delay = 0 if forgiven or strike < 2 else 300 if strike == 2 else 900 if strike == 3 else 3600
                db.execute('INSERT INTO arena_discipline_events '
                           '(student_id,duel_id,kind,occurred_at,is_strike,cooldown_until) VALUES (?,?,?,?,?,?)',
                           (sid, did, kind, clock, int(not forgiven), clock + delay if delay else 0))
                trusted.update(outcome='lose', points=0)
                penalty.update(kind=kind, strike=strike, cooldownSeconds=delay,
                               disconnectForgiven=forgiven)
            elif incomplete:
                trusted.update(outcome='win', points=0)
            if refund:
                db.execute('DELETE FROM daily_usage WHERE student_id=? AND category=\'human\' AND request_key=?',
                           (sid, room['id']))
            # A loss never deducts XP, including an interrupted/forfeited game.
            # Discipline and cooldowns remain separate from experience.
            if trusted['outcome'] == 'lose':
                trusted['points'] = 0
            xp = db.execute('SELECT xp FROM student_companions WHERE student_id=?', (sid,)).fetchone()[0]
            delta = max(0, xp + trusted['points']) - xp
            p = db.execute('SELECT id FROM duel_players WHERE duel_id=? AND student_id=?', (did, sid)).fetchone()
            db.execute('INSERT OR IGNORE INTO xp_events(student_id,duel_player_id,delta,awarded_at) VALUES (?,?,?,?)',
                       (sid, p[0], delta, stamp()))
            db.execute('UPDATE student_companions SET xp=? WHERE student_id=?', (xp + delta, sid))
            db.execute('UPDATE duel_players SET outcome=?,hp=? WHERE id=?',
                       (trusted['outcome'], player['hp'], p[0]))
            penalty['xpDelta'] = delta
            trusted.update(points=delta, xpBefore=xp, xpAfter=xp+delta, completed=not incomplete,
                           penalty=penalty, quotaRefunded=refund)
            db.execute('UPDATE arena_members SET result_json=? WHERE token_hash=?', (packed(trusted), digest))
            changed = True
    if not recover_orphans:
        return changed
    # Runtime rooms are deliberately not restored after a server restart. Such
    # cancellation is neither player's fault: return both reserved attempts.
    live_ids = {r['id'] for r in list(arena.rooms.values()) + list(arena.retired.values())}
    orphaned = list(db.execute("SELECT d.id,d.grade_id,m.room_id FROM duels d "
                               "JOIN arena_members m ON m.duel_id=d.id "
                               "WHERE d.status IN ('waiting','active') AND d.ended_at IS NULL "
                               "AND json_extract(d.settings_json,'$.runtime')='local-python' GROUP BY d.id,m.room_id"))
    for duel in orphaned:
        if duel['room_id'] in live_ids:
            continue
        db.execute("UPDATE duels SET status='abandoned',ended_at=? WHERE id=?", (stamp(), duel['id']))
        db.execute("DELETE FROM daily_usage WHERE category='human' AND request_key=?", (duel['room_id'],))
        cancelled = {'id':str(duel['id']), 'grade':duel['grade_id'], 'mode':'player',
                     'outcome':'left', 'points':0, 'correct':0, 'rounds':0, 'review':[],
                     'completed':False, 'reason':'server_restart', 'quotaRefunded':True,
                     'penalty':{'kind':None, 'strike':0, 'cooldownSeconds':0,
                                'xpDelta':0, 'disconnectForgiven':False}}
        db.execute('UPDATE arena_members SET result_json=? WHERE duel_id=? AND result_json IS NULL',
                   (packed(cancelled), duel['id']))
        changed = True
    return changed


def _prune_committed_arena(db,arena):
    # Finished owner views live in arena_members.result_json. Prune RAM only
    # after commit; a failed write must retain the compensating room snapshot.
    try:
        with arena.lock:
            candidates={r['id']:r for r in list(arena.rooms.values())+list(arena.retired.values()) if r['status']=='finished'}
            ids=list(candidates)
            for start in range(0,len(ids),70):
                part=ids[start:start+70]
                done=db.execute('SELECT room_id FROM arena_members WHERE room_id IN ('+','.join('?' for _ in part)+') GROUP BY room_id HAVING count(*)>0 AND sum(result_json IS NULL)=0',part).fetchall()
                for row in done:
                    rid=row[0];room=candidates[rid]
                    arena.rooms.pop(room['code'],None);arena.retired.pop(rid,None)
    except Exception:
        import logging
        logging.exception('Committed room cleanup deferred')


def _arena_preflight(db, arena, session, credentials=None):
    # Only an authenticated member's token may renew presence before cleanup.
    arena.handle({'action': 'list', 'grade': 0, 'accountId': session['account_id'], **(credentials or {})})
    with arena.lock:
        changed = _settle_arena_results(db, arena)
    if changed:
        # Finalizing previous matches is independent of the next admission.
        # A rejected admission must not roll back that completed settlement.
        db.commit()
        if isinstance(getattr(db,'raw_connection',db),sqlite3.Connection):_prune_committed_arena(db,arena)
        db.execute('BEGIN IMMEDIATE')


def qa_arena_source(handler, db):
    """Server-only opt-in; body flags and production/8765/LAN cannot enable it."""
    source=getattr(handler.server,'qa_arena_source',None)
    if source is None or getattr(handler.server,'qa_arena_enabled',False) is not True:return None
    address=getattr(handler.server,'server_address',('',0))
    if not isinstance(address,tuple) or address[0] not in ('127.0.0.1','::1') or type(address[1]) is not int or address[1]==8765 or not 1024<=address[1]<=65535:return None
    if getattr(source,'qa_only',False) is not True or getattr(source,'purpose','')!='arena-duel-QA':return None
    if not schema_probe(db,'group_games_qa_owner','table').fetchone():return None
    marker=db.execute('SELECT label FROM group_games_qa_owner').fetchone()
    return source if marker and marker[0]=='group-games-qa-new-synthetic-only' else None


def with_qa_arena_metadata(handler,db,value):
    from .learning_update import unlimited_games
    from .clean_library import enabled
    value={**value,'gameLimitsUnlimited':unlimited_games(),'cleanLibrary':enabled()}
    if getattr(handler.server,'native_python_backend',False) is True:
        from .practice_export_api import available
        value={**value,'practiceExport':{'enabled':available(handler),'scope':'local-only','websiteLookupPublished':False}}
    provider=getattr(handler.server,'local_pilot',None)
    if hasattr(getattr(provider,'practice',None),'supports_grade'):
        grade=value.get('state',{}).get('grade')
        from .curriculum_samples import active
        if grade in range(1,6) and active(db,grade):
            value={**value,'curriculumSamples':{'enabled':True,'grade':grade,'teacherReview':'pending','responseType':'choice'}}
    native=native_test_games(handler)
    if native is not None:
        return {**value,'arenaQuestionSource':native.metadata('pvp'),'arenaBotQuestionSource':native.metadata('bot')}
    source=qa_arena_source(handler,db)
    if source is not None:
        value={**value,'arenaQuestionSource':source.metadata()}
        bot=qa_arena_bot_source(handler,db)
        if bot is not None:value['arenaBotQuestionSource']=bot.metadata()
    return value


def native_test_games(handler):
    runtime=getattr(handler.server,'local_test_games',None)
    return runtime if runtime is not None and runtime.allowed(handler) else None


def qa_arena_bot_source(handler,db):
    if qa_arena_source(handler,db) is None:return None
    source=getattr(handler.server,'qa_arena_bot_source',None)
    return source if getattr(source,'qa_only',False) is True and getattr(source,'purpose','')=='arena-bot-qa' else None


def arena_request(handler, db, session, body):
    # SQLite owns the writer before this lock. Keep the RAM admission and its
    # durable membership/claims atomic, including exceptional persistence paths.
    from copy import deepcopy
    arena=handler.server.arena
    snapshot={}
    with arena.lock:
        try:
            result=_arena_request_locked(handler,db,session,body,snapshot)
            # Native SQLite must commit while the compensating RAM snapshot and
            # Arena lock still exist. Worker storage owns its transaction callback.
            if isinstance(getattr(db,'raw_connection',db),sqlite3.Connection):
                db.commit();_prune_committed_arena(db,arena)
            return result
        except Exception:
            if snapshot:
                arena.rooms=snapshot['rooms']
                arena.retired=snapshot['retired']
            raise


def _arena_request_locked(handler, db, session, body, snapshot):
    from .arena import ArenaError
    from . import game_claims as claims
    from .learning_update import consume, usage
    arena = handler.server.arena
    action=body.get('action')
    payload={k:v for k,v in body.items() if not k.startswith('_')}
    grade,_=ensure_grade(db,session['student_id'],session['birth_year'])
    payload.update(name=safe_nickname(session['full_name']),grade=grade,
                   accountId=session['account_id'],difficulty=0)
    member = None
    entering = action in ('create', 'quick', 'join', 'challenge')
    native=native_test_games(handler)
    qa_source=native.arena if native is not None else qa_arena_source(handler,db)
    # Source namespace is authoritative server configuration, never body data.
    # LAN keeps the old provider while localhost test rooms stay isolated.
    from .sgk_free_bank import namespace as sgk_namespace
    payload['sourcePool']='local-test' if native is not None else 'qa-separate' if qa_source is not None else sgk_namespace(db) or 'legacy'
    if entering and getattr(handler.server,'qa_arena_enabled',False) is True and qa_source is None:
        raise APIError('Nguồn Đấu trí QA chưa được cấu hình an toàn.',503)
    from .content_retirement import retired
    from .curriculum_samples import active as samples_active
    from .sgk_free_bank import active as sgk_active
    if entering and retired(db,grade) and qa_source is None and not samples_active(db,grade) and not sgk_active(db):raise APIError('Đấu trí lớp5 đang chờ ngân hàng mới; trận đang diễn và lịch sử được giữ.',503)
    if not entering and action != 'list':
        token=body.get('token')
        if not isinstance(token,str): raise APIError('Phiên phòng không hợp lệ.',403)
        member=db.execute('SELECT * FROM arena_members WHERE token_hash=? AND student_id=? AND revoked_at IS NULL',
                          (hashlib.sha256(token.encode()).hexdigest(),session['student_id'])).fetchone()
        if not member: raise APIError('Phòng không thuộc tài khoản đang đăng nhập.',403)
        if action in ('leave','accept'):claims.guard_generation(handler,db,session,body,member['room_id'])
        # Reject wrong-origin active requests before presence renewal/admission
        # or quota consumption. Finished owner history remains readable below.
        with arena.lock:
            active_room=arena.rooms.get(body.get('code'))
            if (active_room and active_room['status'] not in ('finished','cancelled') and action!='leave'
                    and active_room.get('sourcePool','legacy')!=payload['sourcePool']):
                raise APIError('Nguồn câu của phòng không mở ở địa chỉ truy cập này.',403)
    presence_pool=payload['sourcePool']
    if member and action=='leave':
        with arena.lock:
            owned_room=arena.rooms.get(body.get('code'))
            if owned_room and owned_room['id']==member['room_id']:presence_pool=owned_room.get('sourcePool','legacy')
    _arena_preflight(db, arena, session,
                     {'code': body.get('code'), 'token': body.get('token'),'sourcePool':presence_pool} if member else None)
    admission=None
    if entering:
        nonce,fingerprint,replayed=claims.begin(handler,db,session,'duel',action,body)
        if replayed:return replayed
        admission=(nonce,fingerprint)
        from .arena_candidate_reads import candidate_view,select_candidates
        with arena.lock:
            candidates=select_candidates(arena,action,body,grade,payload['sourcePool'])
        candidate_db=candidate_view(db,candidates)
        eligible=[]
        for candidate in candidates:
            students=[candidate_db.execute('SELECT id FROM students WHERE account_id=?',(p['accountId'],)).fetchone() for p in candidate['players'].values()]
            if claims.occupants_available(handler,candidate_db,'duel',candidate['id'],[s[0] for s in students if s]):eligible.append(candidate['id'])
        # Public queues are consent to start. Skip ineligible hosts without
        # changing their room, charging either player, or exposing the reason.
        eligible_public=[]
        for candidate in candidates:
            if candidate['id'] not in eligible:continue
            good=True
            for player in candidate['players'].values():
                record=candidate_db.execute('SELECT id student_id,account_id FROM students WHERE account_id=?',(player['accountId'],)).fetchone()
                if not record:good=False;break
                try:
                    _require_arena_available(candidate_db,record['student_id'])
                    budget=usage(candidate_db,record)['human']
                    already=candidate_db.execute("SELECT 1 FROM daily_usage WHERE student_id=? AND category='human' AND request_key=?",(record['student_id'],candidate['id'])).fetchone()
                    if not already and budget['limit'] is not None and budget['used']>=budget['limit']:good=False
                except APIError:good=False
            if good:eligible_public.append(candidate['id'])
        payload['_eligibleRoomIds']=eligible_public
        payload['_autoStartPublic']=False
        payload['_quickRoomId']=None
        if action=='quick':
            compatible=[r for r in candidates if r['id'] in eligible_public and r['public'] and r['status']=='waiting' and len(r['players'])<2
                        and (r['grade'],r['difficulty'],r['scope'],r.get('sourcePool','legacy'))==(grade,0,payload.get('scope','weekly'),payload['sourcePool'])]
            selected=min(compatible,key=lambda r:(-len(r['players']),r['created'],r['id'])) if compatible else None
            payload['_quickRoomId']=selected['id'] if selected else None
        elif action=='join':
            selected=arena.rooms.get(str(body.get('code','')).upper())
        else:selected=None
        if selected and selected['public'] and selected['status']=='waiting' and len(selected['players'])==1:
            if selected['id'] not in eligible_public:raise APIError('Phòng chưa thể bắt đầu. Em hãy thử phòng khác.',409)
            payload['_autoStartPublic']=True
            # Both consumes roll back together with membership/claims on failure.
            payload['_newPairCharges']=[]
            for player in selected['players'].values():
                record=db.execute('SELECT id student_id,account_id FROM students WHERE account_id=?',(player['accountId'],)).fetchone()
                if not db.execute("SELECT 1 FROM daily_usage WHERE student_id=? AND category='human' AND request_key=?",(record['student_id'],selected['id'])).fetchone():payload['_newPairCharges'].append(record['student_id'])
                consume(db,record,'human',selected['id'])
            if not db.execute("SELECT 1 FROM daily_usage WHERE student_id=? AND category='human' AND request_key=?",(session['student_id'],selected['id'])).fetchone():payload['_newPairCharges'].append(session['student_id'])
            consume(db,session,'human',selected['id'])
            payload['_budgetRoomId']=selected['id']
    if entering:
        # Arena stores these trusted display stats when the player enters.
        # Existing-room actions never consume them; avoid rescanning all prior
        # results while holding the writer on each state/answer/next request.
        pet = db.execute('SELECT c.xp,m.name FROM student_companions c JOIN mascots m ON m.id=c.mascot_id WHERE c.student_id=?',
                         (session['student_id'],)).fetchone()
        outcomes = dict(db.execute("SELECT p.outcome,count(*) FROM duel_players p JOIN duels d ON d.id=p.duel_id "
                                  "WHERE p.student_id=? AND d.status='completed' GROUP BY p.outcome", (session['student_id'],)))
        xp = pet['xp'] if pet else 0
        payload['stats'] = {'xp':xp, 'level':rank_level(xp), 'wins':outcomes.get('win',0),
                            'losses':outcomes.get('lose',0), 'mascot':mascot_code(pet['name'] if pet else None)}
    else:payload.pop('stats',None)
    if action == 'list':
        result = arena.handle({'action': 'list', 'grade': grade, 'accountId': session['account_id'],'sourcePool':payload['sourcePool']})
        return {**result, 'arenaDiscipline': arena_discipline(db, session['student_id'])}
    if entering:
        _require_arena_available(db, session['student_id'])
    if member:
        cached = db.execute('SELECT result_json FROM arena_members WHERE token_hash=?',
                            (member['token_hash'],)).fetchone()[0]
        if cached and action in ('state', 'leave', 'next', 'answer', 'emote'):
            claims.sync_duel(db,arena)
            return {'status': 'finished', 'result': json.loads(cached),
                    'gameClaim':claims.public(handler,db,claims._row(db,session['student_id'])),
                    'arenaDiscipline': arena_discipline(db, session['student_id'])}
        if action=='accept':
            with arena.lock:
                room=arena.rooms.get(body.get('code'))
                valid=room and room['status']=='challenged' and room['host']==token and time.time()<room['challengeUntil']
            if valid:
                records = list(db.execute('SELECT m.student_id,s.account_id FROM arena_members m JOIN students s ON s.id=m.student_id WHERE m.room_id=?',(member['room_id'],)))
                current=claims.current(handler,db,session)
                if current and current['room_id']!=member['room_id']:claims.conflict(handler,db,session,row=current)
                if not claims.occupants_available(handler,db,'duel',member['room_id'],[r['student_id'] for r in records]):raise APIError('Một người chơi đang có phòng khác cần khép lại trước.',409)
                for record in records:
                    _require_arena_available(db, record['student_id'], session['student_id'])
                for record in records:
                    consume(db,record,'human',member['room_id'])
    else:
        remaining=usage(db,session)['human']
        if not payload.get('_budgetRoomId') and remaining['limit'] is not None and remaining['used']>=remaining['limit']:
            raise APIError('Em đã dùng hết 3 lượt đấu với bạn hôm nay. Vào Nâng cấp gói để tiếp tục.',429)
        code=body.get('code','')
        if isinstance(code,str) and action=='join':
            with arena.lock:
                room=arena.rooms.get(code.upper())
                room_id=room['id'] if room else ''
            if db.execute('SELECT 1 FROM arena_members WHERE room_id=? AND student_id=?',(room_id,session['student_id'])).fetchone():
                raise APIError('Một tài khoản không thể tham gia hai bên của cùng trận.')
        if action=='quick':
            # Prevent matching the same account with its own waiting room.
            own={r[0] for r in db.execute('SELECT room_id FROM arena_members WHERE student_id=?',(session['student_id'],))}
            with arena.lock:
                if any(r['id'] in own and r['status']=='waiting' and r['public'] for r in arena.rooms.values()):
                    raise APIError('Em đang có phòng chờ. Hãy quay lại phòng đó hoặc rời phòng trước.')
    from copy import deepcopy
    # The DO's mutation journal owns both SQL and room compensation until its
    # durable commit. Native keeps its existing checkpoint/commit ownership.
    if not getattr(arena,'journal_active',lambda:False)():snapshot.update(arena.checkpoint())
    try:
        from .question_bank import arena_questions
        result=arena.handle(payload, question_provider=(qa_source.questions if qa_source is not None else lambda g,d,s: arena_questions(db,g,d,s,academic()[1])))
    except ArenaError as error:
        raise APIError(str(error),error.status)
    code=result.get('code') or body.get('code')
    with arena.lock:
        room=arena.rooms.get(code)
        if not room: raise APIError('Phòng đã hết hạn.',404)
        if payload.get('_budgetRoomId'):
            if room['id']!=payload['_budgetRoomId']:
                # A candidate can expire at the exact clock boundary inside
                # Arena cleanup. Undo only this attempt's fresh reservations.
                for sid in payload['_newPairCharges']:
                    db.execute("DELETE FROM daily_usage WHERE student_id=? AND category='human' AND request_key=?",(sid,payload['_budgetRoomId']))
        if action in ('create','quick','join'):
            existing=db.execute('SELECT duel_id FROM arena_members WHERE room_id=? LIMIT 1',(room['id'],)).fetchone()
            if existing:
                did=existing[0]
            else:
                did=db.execute('INSERT INTO duels(grade_id,mode,join_code,status,difficulty,curriculum_mode,settings_json,created_at) '
                               'VALUES (?,?,?,\'waiting\',?,?,?,?)',
                               (grade,'public' if room['public'] else 'friends',room['code'],room['difficulty']+1,
                                'weekly' if room['scope']=='weekly' else 'exam',packed({'runtime':'local-python'}),stamp())).lastrowid
            slot=len(room['players'])
            db.execute('INSERT INTO arena_members(room_id,token_hash,student_id,duel_id) VALUES (?,?,?,?)',
                       (room['id'],hashlib.sha256(result['token'].encode()).hexdigest(),session['student_id'],did))
            db.execute('INSERT INTO duel_players(duel_id,student_id,slot) VALUES (?,?,?)',(did,session['student_id'],slot))
        else:
            did=member['duel_id']
        if room['status'] in ('playing','preparing'):
            db.execute('UPDATE duels SET status=\'active\',started_at=coalesce(started_at,?) WHERE id=? AND (status<>\'active\' OR started_at IS NULL)',(stamp(),did))
        _settle_arena_results(db, arena)
        if result.get('result'):
            cached = db.execute('SELECT result_json FROM arena_members WHERE token_hash=?',
                                (member['token_hash'],)).fetchone()[0]
            if cached:
                result['result'] = json.loads(cached)
    result['arenaDiscipline'] = arena_discipline(db, session['student_id'])
    claims.sync_duel(db,arena)
    if admission:
        source=room.get('sourcePool','legacy')
        row=claims.bind(handler,db,session,'duel','human',room['id'],source,{'code':room['code'],'resumeUrl':'/phong-dau/'},int(room['expiresAt']*1000))
        for p in room['players'].values():
            if p['accountId']==session['account_id']:continue
            other=db.execute('SELECT id student_id,account_id FROM students WHERE account_id=?',(p['accountId'],)).fetchone()
            if other and claims._row(db,other['student_id']) is None:claims.bind(handler,db,other,'duel','human',room['id'],source,{'code':room['code'],'resumeUrl':'/phong-dau/'},int(room['expiresAt']*1000))
        return claims.remember(handler,db,session,*admission,row,result)
    result['gameClaim']=claims.public(handler,db,claims._row(db,session['student_id']))
    return result


def read_needs_maintenance(handler, path):
    """Reserve a writer only for due work, rather than every session poll."""
    state_request = path in ('/api/v1/session', '/api/v1/state')
    exam_match = re.fullmatch(r'/api/v1/exams/(\d+)', path)
    if not state_request and not exam_match and path != '/api/v1/leaderboard':
        return False
    with connect(handler.server.database_path) as db:
        session = read_session(handler, db)
        if not session:
            return False
        if state_request or path == '/api/v1/leaderboard':
            year = academic()[0]
            if not db.execute('SELECT 1 FROM student_grades g JOIN academic_years y ON y.id=g.academic_year_id '
                              'WHERE g.student_id=? AND y.label=?',
                              (session['student_id'], f'{year}–{year+1}')).fetchone():
                return True
        if state_request and db.execute("SELECT 1 FROM exam_attempts WHERE student_id=? AND status='in_progress' AND due_at<=? AND NOT EXISTS(SELECT 1 FROM practice_sessions_v3 c WHERE c.provider='main' AND c.attempt_key=CAST(exam_attempts.exam_id AS TEXT) AND (c.state='paused' OR c.state='running' AND c.lease_until<strftime('%s','now'))) LIMIT 1",
                                       (session['student_id'], stamp())).fetchone():
            return True
        if exam_match and db.execute("SELECT 1 FROM exam_attempts WHERE student_id=? AND exam_id=? AND status='in_progress' AND due_at<=? AND NOT EXISTS(SELECT 1 FROM practice_sessions_v3 c WHERE c.provider='main' AND c.attempt_key=CAST(exam_attempts.exam_id AS TEXT) AND (c.state='paused' OR c.state='running' AND c.lease_until<strftime('%s','now')))",
                                    (session['student_id'], int(exam_match[1]), stamp())).fetchone():
            return True
        if not state_request:
            return False
        arena = handler.server.arena
        arena.handle({'action': 'list', 'grade': 0, 'accountId': session['account_id']})
        with arena.lock:
            rooms = list(arena.rooms.values()) + list(arena.retired.values())
            live_ids = {room['id'] for room in rooms}
            for room in rooms:
                if room['status'] not in ('finished', 'cancelled'):
                    continue
                members = list(db.execute('SELECT m.result_json,d.ended_at FROM arena_members m '
                                          'JOIN duels d ON d.id=m.duel_id WHERE m.room_id=?', (room['id'],)))
                if members and (room['status'] == 'cancelled' and not members[0]['ended_at'] or
                                room['status'] == 'finished' and any(not member['result_json'] for member in members)):
                    return True
                if members:
                    arena.retired.pop(room['id'], None)
            return any(row['room_id'] not in live_ids for row in db.execute(
                "SELECT m.room_id FROM duels d JOIN arena_members m ON m.duel_id=d.id "
                "WHERE d.status IN ('waiting','active') AND d.ended_at IS NULL "
                "AND json_extract(d.settings_json,'$.runtime')='local-python'"))


def dispatch(handler, method, path, body=None):
    rooms = getattr(handler.server,'room_service',None)
    if rooms is not None and (path in ('/api/v1/arena','/api/v1/game-claim','/api/v1/bot/start','/api/v1/bot/adopt') or path.startswith(('/api/v1/group-games/','/api/v1/boss/'))):
        isolated = rooms.dispatch(handler,method,path,body)
        if isolated is not None:return isolated
    return dispatch_legacy(handler,method,path,body)


def dispatch_legacy(handler, method, path, body=None):
    if path.endswith('/scratch/beacon'):
        from .draft_beacon import normalize
        path,body=normalize(handler,method,path,body)
    if path.startswith('/api/v1/free-sgk/'):
        from .sgk_free_bank import dispatch as sgk_dispatch
        return sgk_dispatch(handler,method,path,body)
    """Return payload, status. Header mutation is limited to the session cookie."""
    body = body or {}
    if (path == '/api/v1/auth/register' and method == 'POST' and
            getattr(handler.server, 'family_registration_enabled', False)):
        raise APIError('Hãy đăng ký tài khoản gia đình tại /api/family/register, rồi thêm hồ sơ con.', 409)
    if path == '/api/v1/auth/logout' and method == 'POST':
        from .family_accounts import family_present, request as family_request
        if family_present(handler):
            return family_request(handler, method, '/api/family/logout', body)
    if path.startswith('/api/v1/boss/'):
        from .boss_events import dispatch as boss_dispatch
        return boss_dispatch(handler,method,path,body)
    if path in ('/api/v1/game-claim','/api/v1/bot/adopt'):
        from .game_claims import dispatch as claim_dispatch
        return claim_dispatch(handler,method,path,body)
    if path == '/api/v1/game-limits':
        if method != 'GET':
            raise APIError('Phương thức không hợp lệ.', 405)
        from . import game_claims, game_limits
        with connect(handler.server.database_path) as db:
            session = read_session(handler, db)
            if not session:
                raise APIError('Em hãy đăng nhập để tiếp tục.', 401)
            if urlsplit(handler.path).query or body:
                raise APIError('Chỉ xem được lượt chơi của hồ sơ đang mở.')
            # Read caps and admissions in one snapshot, including legacy sessions.
            if not db.in_transaction:
                db.execute('BEGIN')
            return game_limits.student_view(db, session['student_id'], game_claims.now(handler)), 200
    if path in ('/api/v1/practice-export','/api/v1/practice-lookup'):
        if getattr(handler.server,'native_python_backend',False) is not True:
            raise APIError('PDF và tra cứu mã cục bộ chưa mở trên môi trường này.',503)
        from .practice_export_api import dispatch as export_dispatch
        return export_dispatch(handler,method,path,body)
    if path.startswith('/api/v1/group-games'):
        from .group_games import dispatch as group_games_dispatch
        return group_games_dispatch(handler, method, path, body)
    if path.startswith('/api/v1/admissions'):
        from .admissions import dispatch as admissions_dispatch
        return admissions_dispatch(handler, method, path, body)
    if method=='GET' and path=='/api/v1/payments':
        from .payments import order_history
        with connect(handler.server.database_path) as db:
            session=read_session(handler,db)
            if not session:raise APIError('Em hãy đăng nhập để tiếp tục.',401)
            return order_history(db,session,parse_qs(urlsplit(handler.path).query)),200
    payment_match = re.fullmatch(r'/api/v1/payments/(\d+)', path)
    if method == 'GET' and payment_match:
        from .payments import order_status
        with connect(handler.server.database_path) as db:
            session = read_session(handler, db)
            if not session:
                raise APIError('Em hãy đăng nhập để tiếp tục.', 401)
            return order_status(db, session, int(payment_match[1])), 200
    if path == '/api/v1/referrals':
        raise APIError('Chức năng này đã ngừng sử dụng.', 410)
    if method=='GET' and path == '/api/v1/notifications':
        from .notifications import inbox, page_number
        with connect(handler.server.database_path) as db:
            session = read_session(handler,db)
            if not session:
                raise APIError('Em hãy đăng nhập để tiếp tục.',401)
            return inbox(db,session['account_id'],page_number(handler.path)),200
    if method=='POST':
        if not same_origin(handler):
            raise APIError('Yêu cầu phải xuất phát từ website đang mở.',403)
    review = getattr(handler.server,'review_upgrades',False)
    credential = login_proof = None
    if method == 'POST' and path in ('/api/v1/auth/register', '/api/v1/auth/login'):
        limit_auth(handler)
        if path.endswith('/register'):
            credential = password_hash(body.get('password'))
        else:
            login_proof = prepare_login(handler.server.database_path, body)
    practice_view = path=='/api/v1/session' and method=='GET' and parse_qs(urlsplit(handler.path).query).get('view')==['practice']
    study_summaries=path=='/api/v1/session' and method=='GET' and parse_qs(urlsplit(handler.path).query).get('view')==['study']
    compact = path in ('/api/v1/auth/login','/api/v1/auth/register','/api/v1/session') and parse_qs(urlsplit(handler.path).query).get('view') == ['identity']
    if study_summaries and not getattr(handler.server,'local_pilot',None) and not getattr(handler.server,'free_vip_pilot',None):
        from .practice_bootstrap import study
        return study(handler)
    if method=='GET' and path=='/api/v1/school-exams' and parse_qs(urlsplit(handler.path).query).get('view')==['options']:
        from .practice_options import school_view
        return school_view(handler)
    if method=='POST' and path=='/api/v1/practice-export-check':
        from .practice_export_check import request as export_check
        return export_check(handler,body)
    if method=='GET' and path=='/api/v1/practice-options':
        from .practice_bootstrap import read_options
        return read_options(handler)
    if method=='GET' and path=='/api/v1/page-bootstrap':
        from .practice_bootstrap import page_bootstrap
        return page_bootstrap(handler)
    if method=='GET' and (path=='/api/v1/member-entitlements'and parse_qs(urlsplit(handler.path).query).get('view')==['balance']or path=='/api/v1/learning-journey/notification-count'):
        from .practice_bootstrap import display
        return display(handler,'balance'if path=='/api/v1/member-entitlements'else'notification-count')
    if method=='GET' and path=='/api/v1/practice-bootstrap':
        from .practice_bootstrap import bootstrap
        return bootstrap(handler)
    if method=='GET' and (path=='/api/v1/dictionary-videos' or path.startswith('/api/v1/dictionary-videos/')) and not getattr(handler.server,'free_vip_pilot',None):
        from .dictionary_videos import read_request
        return read_request(handler,path)
    if method=='POST' and path=='/api/v1/practice-exports' and not getattr(handler.server,'free_vip_pilot',None):
        from .staged_exports import issue
        return issue(handler,body)
    if method=='POST' and path=='/api/v1/practice-export-receipt':
        from .export_receipt import read
        return read(handler,body)
    if method=='POST' and path=='/api/v1/school-exams/bank-start' and not getattr(handler.server,'free_vip_pilot',None):
        from .school_preparation import issue
        return issue(handler,body)
    if method=='POST' and re.fullmatch(r'/api/v1/exams/\d+/submit',path) and not getattr(handler.server,'free_vip_pilot',None) and not getattr(handler.server,'local_pilot',None):
        from .practice_submission import issue
        return issue(handler,int(path.split('/')[4]),body)
    if method=='GET' and path=='/api/v1/practice-catalogue' and not getattr(handler.server,'free_vip_pilot',None):
        from .practice_exports import read_catalogue
        return read_catalogue(handler)
    if method=='GET' and re.fullmatch(r'/api/v1/exams/\d+',path) and not getattr(handler.server,'free_vip_pilot',None) and not getattr(handler.server,'local_pilot',None):
        from .practice_exam_read import read
        result=read(handler,int(path.split('/')[4]))
        if result is not None:return result
    if method=='POST' and path=='/api/v1/arena' and body.get('action') in ('create','quick','join') and not getattr(handler.server,'local_test_games',None):
        from .game_bank_cache import warm
        warm(handler)
    if method=='POST' and path=='/api/v1/arena' and body.get('action')=='state':
        from .arena_snapshot import read
        snapshot=read(handler,body)
        if snapshot is not None:return snapshot
    journey_read=method=='GET'and path.startswith('/api/v1/learning-journey')
    journey_write=journey_read and bool(re.fullmatch(r'/api/v1/learning-journey/attempts/[a-f0-9]{32}',path))
    write = method == 'POST' or path in ('/api/v1/member-entitlements','/api/v1/practice-catalogue') or journey_write or method == 'GET' and not compact and read_needs_maintenance(handler, path)
    game_database=getattr(handler.server,'game_writes',handler.server.database_path) if path=='/api/v1/arena' and write else handler.server.database_path
    if write and (path.startswith('/api/v1/practice-sessions/') or re.fullmatch(r'/api/v1/exams/\d+/(?:answers|cursor|submit)',path) or path=='/api/v1/heartbeat'):
        game_database=getattr(handler.server,'capacity_writes',game_database)
    with connect(game_database, write) as db:
        if journey_read and not journey_write:
            db.execute('PRAGMA query_only=ON')
            if not db.in_transaction:db.execute('BEGIN')
        session = read_session(handler,db)
        def snapshot(*args, **kwargs):
            kwargs['personal_provider']=getattr(handler.server,'local_pilot',None)
            kwargs['practice_only']=practice_view
            kwargs['exam_summaries']=study_summaries
            if not getattr(handler.server, 'free_vip_pilot', None):
                return with_qa_arena_metadata(handler,db,state_view(*args, **kwargs))
            from .free_vip_pilot import snapshot as pilot_snapshot
            return with_qa_arena_metadata(handler,db,pilot_snapshot(handler, db, session, state_view(*args, **kwargs)))
        if path in ('/api/v1/auth/register','/api/v1/auth/login') and method=='POST':
            if path.endswith('/register'):
                session = register(handler,db,body,credential)
            else:
                account = verified_login(db, login_proof)
                if login_proof[0] == 'staff':
                    # The homepage form is shared; staff still receive their own
                    # cookie and never gain a student session through this route.
                    from .staff_api import issue_session as issue_staff_session
                    return {**issue_staff_session(handler, db, account), 'principal': 'staff'}, 200
                session = issue_session(handler,db,account['id'])
            return (with_qa_arena_metadata(handler,db,identity_view(db,session)) if compact else snapshot(db,session,review)),200
        if path=='/api/v1/session' and method=='GET' and not session:
            return {'authenticated':False},200
        if not session:
            raise APIError('Em hãy đăng nhập để tiếp tục.',401)
        if method == 'GET' and path.startswith('/api/v1/lesson-materials/'):
            from .lesson_resources import material_download
            return material_download(handler, db, session, path), 200
        if method=='POST' and not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),session['csrf_token']):
            raise APIError('Phiên đăng nhập cần được tải lại.',403)
        if method=='POST' and path=='/api/v1/video-exercises':
            from .system_settings import require_feature
            require_feature(db,'practice_open')
            from .video_exercises import create as create_video_exercises
            return create_video_exercises(handler,db,session,body),200
        if method=='POST' and path=='/api/v1/video-exercises':
            from .system_settings import require_feature
            require_feature(db,'practice_open')
            from .video_exercises import create as create_video_exercises
            return create_video_exercises(handler,db,session,body),200
        if path.startswith('/api/v1/question-feedback/'):
            from .question_feedback import learner
            return learner(db,session,method,path,body,urlsplit(handler.path).query),200
        if method=='GET' and path=='/api/v1/practice-history':
            from .practice_history import page as history_page
            query=parse_qs(urlsplit(handler.path).query)
            return history_page(db,session,query.get('status',['completed'])[0],query.get('cursor',[''])[0],order=query.get('order',['priority'])[0],limit=query.get('limit',[12])[0]),200
        if path=='/api/v1/session' and method=='GET' and parse_qs(urlsplit(handler.path).query).get('view')==['plans']:return plan_view(db,session),200
        if path == '/api/v1/learning-journey' or path.startswith('/api/v1/learning-journey/'):
            from .learning_journey import learner
            return learner(db, session, method, path, body), 200
        if path.startswith('/api/v1/practice-ai/'):
            from .practice_ai import dispatch as assessment_dispatch
            return assessment_dispatch(handler,db,session,method,path,body),200
        if path == '/api/v1/ai-feedback' or path.startswith('/api/v1/ai-feedback/'):
            from .ai_feedback import dispatch as ai_dispatch
            return ai_dispatch(handler, db, session, method, path, body), 200
        if path == '/api/v1/context-skinning' or path.startswith('/api/v1/context-skinning/'):
            from .context_skinning import dispatch as context_dispatch
            return context_dispatch(handler, db, session, method, path, body), 200
        if path.startswith('/api/v1/practice-sessions/'):
            from .practice_sessions import dispatch as practice_session_dispatch
            return practice_session_dispatch(db,session,method,path,body),200
        if path == '/api/v1/school-exams' or path.startswith('/api/v1/school-exams/'):
            from .school_exams import dispatch as school_dispatch
            return school_dispatch(handler, db, session, method, path, body), 200
        if path == '/api/v1/geometry-pilot' or path.startswith('/api/v1/geometry-pilot/'):
            from .geometry_pilot import dispatch as geometry_dispatch
            return geometry_dispatch(handler, db, session, method, path, body), 200
        if path in ('/api/v1/lesson-videos/playback', '/api/v1/lesson-videos/progress'):
            if method != 'POST':
                raise APIError('Phương thức không hợp lệ.',405)
            from .bunny_stream import learner_video
            return learner_video(handler, db, session, path.rsplit('/', 1)[1], body), 200
        if method=='POST' and path=='/api/v1/payments/preview':
            from .payments import checkout_preview
            return checkout_preview(db,session,body),200
        if method == 'POST' and re.fullmatch(r'/api/v1/premium/purchases/\d+/start',path):
            from .exam_commerce import start_order
            from .system_settings import require_feature
            require_feature(db,'practice_open')
            return start_order(db,session,int(path.split('/')[5])),200
        if method == 'POST' and path == '/api/v1/premium/start':
            from .premium_content import start_set
            from .system_settings import require_feature
            require_feature(db, 'practice_open')
            return start_set(db, session, body), 200
        if path == '/api/v1/dictionary-videos' or path.startswith('/api/v1/dictionary-videos/'):
            from .dictionary_videos import request as dictionary_video_request
            return dictionary_video_request(handler, db, session, method, path, body)
        if method == 'GET' and path == '/api/v1/premium':
            from .premium_content import catalogue
            return catalogue(db, session), 200
        if method=='GET' and path=='/api/v1/premium/purchases':
            from .premium_content import purchases
            return purchases(db,session),200
        if method == 'GET' and re.fullmatch(r'/api/v1/premium/videos/\d+', path):
            from .premium_content import video
            return video(db, session, int(path.rsplit('/', 1)[1])), 200
        pilot = None
        if getattr(handler.server, 'free_vip_pilot', None):
            from .free_vip_pilot import guard, metadata, create_exam as pilot_exam
            pilot = guard(handler, db, session, path)
        if pilot and method == 'GET' and path == '/api/v1/pilot/sets':
            return metadata(db, session, pilot), 200
        from .system_settings import require_feature
        if method=='GET' and path=='/api/v1/purchased-credits':
            from .purchased_credits import catalogue
            return catalogue(db,session,getattr(handler.server,'local_pilot',None)),200
        if method=='GET' and path=='/api/v1/member-entitlements':
            from .member_entitlements import snapshot as entitlement_snapshot
            from .practice_inventory_cache import get
            from .public_metadata import stock
            values=entitlement_snapshot(db,session['student_id'])
            grade=grade_for_student(db,session['student_id'],session['birth_year'])
            source=get(db,('store-stock',grade),lambda:stock(db,grade))
            values['sourceCounts']={k:source[k] for k in ('question_advanced','question_thinking','exam_general')}
            return values,200
        if method=='POST' and path=='/api/v1/practice-wallet-quote':
            require_feature(db,'practice_open')
            from .practice_wallet_quote import quote
            if set(body)!={'target','criteria'}:raise APIError('Lựa chọn không hợp lệ.')
            return {'quote':quote(db,session,body['target'],body['criteria'])},200
        if method=='GET' and path=='/api/v1/practice-catalogue':
            from .practice_exports import catalogue as practice_catalogue
            return practice_catalogue(db,session),200
        if method=='POST' and path=='/api/v1/practice-exports':
            from .practice_exports import create as practice_export
            return practice_export(db,session,body),200
        if method=='POST' and path=='/api/v1/member-exports':
            from .member_exports import create as member_export
            return member_export(db,session,body),200
        if method=='POST' and path in ('/api/v1/exams','/api/v1/exams/quote'):
            require_feature(db, 'practice_open')
        if method=='POST' and path in ('/api/v1/exams','/api/v1/exams/quote') and (path.endswith('/quote') or 'funding' in body):
            from .purchased_credits import native_connection
            if pilot:raise APIError('Kho mô phỏng này không sử dụng lượt đã mua.',403)
            with native_connection(getattr(handler.server,'local_pilot',None)) as source:
                quote_only=path.endswith('/quote')
                result=create_exam(db,session,body,native_db=source,quote_only=quote_only)
                return (result if quote_only else {'exam':result}),200
        if method=='POST' and path.startswith('/api/v1/lessons/'):
            require_feature(db, 'learning_open')
        if method=='GET' and path=='/api/v1/leaderboard':
            require_feature(db, 'leaderboard_open')
        if method=='POST' and path=='/api/v1/bot/start':
            require_feature(db, 'arena_open')
        if method=='POST' and path=='/api/v1/arena' and body.get('action') in ('create','quick','join','challenge'):
            require_feature(db, 'arena_open')
        if method=='GET' and path in ('/api/v1/session','/api/v1/state'):
            if write:
                _arena_preflight(db, handler.server.arena, session)
            return (with_qa_arena_metadata(handler,db,identity_view(db,session)) if compact else snapshot(db,session,review,read_only=not write)),200
        if path in ('/api/v1/personal/notifications','/api/v1/personal/notifications/read'):
            from .family_personal import safe_notices
            if method=='GET' and path.endswith('/notifications'):
                return safe_notices(db,session),200
            if method=='POST' and path.endswith('/read'):
                return safe_notices(db,session,body.get('ids')),200
            raise APIError('Phương thức không hợp lệ.',405)
        if method=='POST' and path=='/api/v1/auth/logout':
            db.execute('DELETE FROM auth_sessions WHERE token_hash=?',(session['token_hash'],))
            handler.api_headers={'Set-Cookie': session_cookie(student_cookie_name(handler), '', 0)}
            return {'authenticated':False},200
        if method=='POST' and path=='/api/v1/profile':
            if set(body)-{'name'}: raise APIError('Chỉ được đổi tên hiển thị. Năm sinh đã cố định.')
            db.execute('UPDATE students SET full_name=? WHERE id=?',(nickname_field(body),session['student_id']))
            db.execute('UPDATE accounts SET revision=revision+1 WHERE id=?',(session['account_id'],))
        elif method=='POST' and path=='/api/v1/mascot':
            from .family_features import reselect
            reselect(db,session['student_id'],body.get('mascot'))
        elif method=='POST' and path=='/api/v1/preferences':
            if (not isinstance(body,dict) or set(body) != {'theme'} or
                    not isinstance(body['theme'],str) or body['theme'] not in LEARNING_THEMES):
                raise APIError('Em hãy chọn một giao diện có sẵn.')
            db.execute('INSERT INTO learning_preferences(student_id,theme) VALUES (?,?) '
                       'ON CONFLICT(student_id) DO UPDATE SET theme=excluded.theme',
                       (session['student_id'],body['theme']))
        elif method=='POST' and re.fullmatch(r'/api/v1/lessons/[a-z0-9-]+/(complete|open)',path):
            from .public_article_progress import KEYS,mark
            article_key=path.split('/')[4]
            if article_key in KEYS and path.endswith('/complete'):
                completed={article_key:mark(db,session['student_id'],article_key)}
                from .family_personal import summary as personal_summary
                if parse_qs(urlsplit(handler.path).query).get('view')==['mutation']:
                    return {'learningPatch':{'owner':session['account_id'],'state':{'completed':completed},'personalSummary':personal_summary(db,session,getattr(handler.server,'local_pilot',None))}},200
                return snapshot(db,session,review),200
            lesson=db.execute("SELECT id,grade_id,client_key,presentation_json FROM lessons WHERE client_key=? AND publication_status='published'",(path.split('/')[4],)).fetchone()
            grade,_=ensure_grade(db,session['student_id'],session['birth_year'])
            if not lesson or lesson['grade_id']!=grade: raise APIError('Bài học không thuộc khối của em.',404)
            from .content_retirement import retired, curriculum_outline_record
            outline = curriculum_outline_record(lesson)
            if retired(db,grade) and not outline:raise APIError('Bài cũ đã ngừng mở mới; tiến độ và lịch sử đã lưu được giữ.',409)
            presentation = json.loads(lesson['presentation_json'])
            preparing = isinstance(presentation, dict) and presentation.get('contentStatus') == 'outline'
            if preparing and presentation.get('learningTrack')!='sgk' and path.endswith('/complete'):raise APIError('Khung bài đang được chuẩn bị; chưa thể đánh dấu hoàn thành.',409)
            db.execute('INSERT INTO learning_preferences(student_id,last_lesson,theme) VALUES (?,?,?) '
                       'ON CONFLICT(student_id) DO UPDATE SET last_lesson=excluded.last_lesson',(session['student_id'],path.split('/')[4],DEFAULT_THEME))
            if path.endswith('/complete'):
                db.execute('INSERT OR IGNORE INTO lesson_progress VALUES (?,?,?)',(session['student_id'],lesson['id'],stamp()))
            if parse_qs(urlsplit(handler.path).query).get('view')==['mutation']:
                completed={}
                if path.endswith('/complete'):
                    first=db.execute('SELECT first_completed_at FROM lesson_progress WHERE student_id=? AND lesson_id=?',(session['student_id'],lesson['id'])).fetchone()[0]
                    completed[lesson['client_key']]={'date':first,'grade':lesson['grade_id']}
                from .family_personal import summary as personal_summary
                return {'learningPatch':{'owner':session['account_id'],'state':{'lastLesson':lesson['client_key'],'completed':completed},'personalSummary':personal_summary(db,session,getattr(handler.server,'local_pilot',None),grade=grade)}},200
        elif method=='POST' and path=='/api/v1/exams':
            return {'exam':pilot_exam(db,session,body,pilot) if pilot else create_exam(db,session,body)},200
        elif re.fullmatch(r'/api/v1/exams/\d+/scratch',path):
            from .scratchpads import access
            return access(db,session,int(path.split('/')[4]),method,body,parse_qs(urlsplit(handler.path).query)),200
        elif method=='POST' and re.fullmatch(r'/api/v1/exams/\d+/retake',path):
            from .study_retake import retake
            return retake(db,session,int(path.split('/')[4]),body),200
        elif method=='POST' and re.fullmatch(r'/api/v1/exams/\d+/cursor',path):
            attempt=owned_attempt(db,session,int(path.split('/')[4]));position=body.get('position')
            if set(body)!={'position'} or type(position) is not int or not 0<=position<db.execute('SELECT count(*) FROM exam_items WHERE exam_id=?',(attempt['exam_id'],)).fetchone()[0]:raise APIError('Vị trí câu không hợp lệ.')
            if attempt['status']=='submitted':raise APIError('Bài đã nộp.',409)
            db.execute('UPDATE exam_attempts SET cursor=? WHERE id=?',(position,attempt['id']))
            return {'index':position},200
        elif re.fullmatch(r'/api/v1/exams/\d+(/answers|/submit)?',path):
            attempt=owned_attempt(db,session,int(path.split('/')[4]))
            from .practice_sessions import paused
            expired=attempt['due_at']<=stamp() and not paused(db,'main',attempt['exam_id'])
            if method=='POST' and path.endswith('/answers') and attempt['status']!='submitted' and not expired:
                if 'family_id' in session:
                    revision = db.execute('SELECT revision FROM family_exam_revisions WHERE attempt_id=?', (attempt['id'],)).fetchone()
                    current_revision = revision[0] if revision else 0
                    if type(body.get('revision')) is not int or body['revision'] != current_revision:
                        raise APIError('Bài làm vừa được lưu trên thiết bị khác. Hãy tải lại trước khi ghi tiếp.', 409)
                position,answer=body.get('position'),body.get('answer')
                if type(position) is not int or not isinstance(answer,str) or len(answer)>20000:
                    raise APIError('Câu trả lời không hợp lệ.')
                item=db.execute('SELECT options_json FROM exam_items WHERE exam_id=? AND position=?',(attempt['exam_id'],position)).fetchone()
                if not item: raise APIError('Câu hỏi không thuộc bài làm.')
                from .answers import response_mode
                rule_row=db.execute('SELECT v.grading_rule_json FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=? AND i.position=?',(attempt['exam_id'],position)).fetchone()
                from .practice_assessment import main_rule
                answer_mode=main_rule(json.loads(rule_row[0]),response_mode(json.loads(rule_row[0]),attempt['response_mode']))
                native_rule=json.loads(rule_row[0])
                if native_rule.get('nativeGroups'):
                    from .cdnc_answers import values
                    try:values(answer,native_rule['nativeGroups'],partial=True)
                    except ValueError as error:raise APIError(str(error))from error
                elif answer_mode!='essay' and len(answer)>500:raise APIError('Đáp số tối đa 500 ký tự.')
                if answer_mode=='choice' and answer not in json.loads(item[0]):
                    raise APIError('Đáp án không nằm trong lựa chọn của câu hỏi.')
                if 'explanation' in body:
                    from .practice_ai import wallet_eligible
                    explanation=body['explanation']
                    if not wallet_eligible(db,'main',attempt['id'],attempt['student_id']):raise APIError('Chấm tự luận AI chỉ dành cho bài xuất từ ví.',403)
                    if answer_mode!='essay':raise APIError('Chỉ trình bày bài giải cho câu được gắn loại tự luận.',403)
                    if not isinstance(explanation,str) or len(explanation)>20000:raise APIError('Phần trình bày tối đa 20.000 ký tự.')
                    db.execute('INSERT INTO practice_essay_drafts VALUES(?,?,?,?) ON CONFLICT(attempt_id,position)DO UPDATE SET explanation=excluded.explanation,saved_at=excluded.saved_at',(attempt['id'],position,explanation,stamp()))
                db.execute('INSERT INTO exam_draft_answers VALUES (?,?,?,?,?) ON CONFLICT(attempt_id,position) '
                           'DO UPDATE SET answer=excluded.answer,saved_at=excluded.saved_at',
                           (attempt['id'],attempt['exam_id'],position,answer,stamp()))
                if 'family_id' in session:
                    db.execute('INSERT INTO family_exam_revisions(attempt_id,revision) VALUES(?,1) '
                               'ON CONFLICT(attempt_id) DO UPDATE SET revision=revision+1', (attempt['id'],))
            elif method=='POST' and not path.endswith('/submit') and not path.endswith('/answers'):
                raise APIError('Thao tác không hợp lệ.',404)
            if expired or (method=='POST' and path.endswith('/submit')):
                if not write:
                    # The deadline may pass between the read preflight and view.
                    if not getattr(db, 'in_transaction', False):
                        db.execute('BEGIN IMMEDIATE')
                    attempt=owned_attempt(db,session,attempt['exam_id'])
                submit(db,attempt)
            current=owned_attempt(db,session,attempt['exam_id'])
            if method=='POST' and path.endswith('/answers') and current['status']!='submitted' and parse_qs(urlsplit(handler.path).query).get('view')==['mutation']:
                return {'exam':exam_mutation(db,current)},200
            return {'exam':exam_view(db,current)},200
        elif method=='GET' and path=='/api/v1/leaderboard':
            return leaderboard(db,session,parse_qs(urlsplit(handler.path).query)),200
        elif method=='GET' and path=='/api/v1/classes/unread':
            from .zoom_classroom import unread_summary
            from .family_accounts import learning_payload
            return learning_payload(session, {'classroomUnread':unread_summary(db,session)}),200
        elif method=='GET' and re.fullmatch(r'/api/v1/class-submissions/\d+/file',path):
            from .zoom_classroom import file_payload
            return file_payload(db,int(path.split('/')[4]),session=session),200
        elif method=='POST' and re.fullmatch(r'/api/v1/classes/\d+/read',path):
            if isinstance(session,dict) and session.get('family_scope') == 'child' and body.get('section') == 'fees':
                raise APIError('Học phí chỉ mở trong Góc phụ huynh sau xác thực đầy đủ.',403)
            from .zoom_classroom import mark_read
            from .family_accounts import learning_payload
            return learning_payload(session,mark_read(db,session,int(path.split('/')[4]),body)),200
        elif method=='POST' and re.fullmatch(r'/api/v1/classes/\d+/assignments/\d+/submissions',path):
            from .zoom_classroom import submit_file
            return submit_file(db,session,int(path.split('/')[4]),int(path.split('/')[6]),body),200
        elif method=='GET' and re.fullmatch(r'/api/v1/classes/\d+(/ranking)?',path):
            from .learning_update import classroom, class_ranking
            fn=class_ranking if path.endswith('/ranking') else classroom
            from .family_accounts import learning_payload
            return learning_payload(session,fn(db,session,int(path.split('/')[4]),parse_qs(urlsplit(handler.path).query))),200
        elif method=='POST' and path=='/api/v1/payments':
            if getattr(handler.server,'website_readiness_enabled',False):
                from .payments import create_order
                return create_order(db,session,body,require_checkout=True),200
            from .learning_update import payment
            return payment(db,session,body),200
        elif method=='POST' and path=='/api/v1/bot/start':
            from . import game_claims as claims
            from .arena import ArenaError
            from .question_bank import arena_questions
            scope = body.get('scope', 'weekly')
            if scope not in ('weekly', 'all'):
                raise APIError('Phạm vi luyện tập không hợp lệ.')
            grade, _ = ensure_grade(db, session['student_id'], session['birth_year'])
            native=native_test_games(handler)
            qa_bot=native.bot if native is not None else qa_arena_bot_source(handler,db)
            if getattr(handler.server,'qa_arena_enabled',False) is True and qa_bot is None:
                raise APIError('Nguồn câu bot QA riêng chưa được cấu hình an toàn.',503)
            text_field(body,'requestKey',80,8)
            def questions():
                try:return qa_bot.questions(grade,0,scope) if qa_bot is not None else arena_questions(db,grade,0,scope,academic()[1])
                except ArenaError as error:raise APIError(str(error),error.status)
            metadata=native.metadata('bot') if native is not None else qa_bot.metadata() if qa_bot is not None else None
            return claims.bot_start(handler,db,session,body,questions,metadata),200
        elif method=='GET' and path=='/api/v1/materials':
            from .content_retirement import retired
            if retired(db,grade_for_student(db,session['student_id'],session['birth_year'])):raise APIError('Phiếu lớp 5 đang được cập nhật; chưa có nguồn mới đã duyệt.',503)
            from .learning_update import membership
            if membership(db,session)=='Free': raise APIError('Tải tài liệu dành cho VIP và SVip.',403)
            if not db.execute("SELECT 1 FROM questions q JOIN question_versions v ON v.question_id=q.id WHERE q.grade_id=? AND v.status='published' LIMIT 1",
                              (ensure_grade(db, session['student_id'], session['birth_year'])[0],)).fetchone():
                raise APIError('Tài liệu đang được cập nhật.', 404)
            return {'title':'Phiếu luyện tập tự biên soạn','text':'5BMath — Phiếu luyện tập mẫu\n1. Tính 25% của 240.\n2. Hình chữ nhật dài 18 cm, rộng 9 cm. Tính diện tích.\n3. So sánh 2,35 và 2,305.\n\nĐáp án: 60; 162 cm²; 2,35 > 2,305.'},200
        elif method=='POST' and path=='/api/v1/arena':
            return arena_request(handler,db,session,body),200
        elif method=='POST' and path=='/api/v1/heartbeat':
            from .presence import touch
            touch(db,session)
            return {'status':'saved'},200
        elif method=='POST' and re.fullmatch(r'/api/v1/notifications/\d+/read',path):
            from .notifications import read_notice
            selected = read_notice(db,session['account_id'],int(path.split('/')[4]))
            return {**snapshot(db,session,review),'notification':selected},200
        elif method=='POST' and path=='/api/v1/dev/upgrade' and review:
            # Explicit opt-in local review only, never a payment webhook.
            key=text_field(body,'requestKey',80,8)
            db.execute('INSERT OR IGNORE INTO vip_purchases(account_id,payment_ref,months,confirmed_at) VALUES (?,?,1,?)',
                       (session['account_id'],'LOCAL-REVIEW-'+str(session['account_id'])+'-'+key,stamp()))
        else:
            raise APIError('API không tồn tại.',404)
        return snapshot(db,session,review),200
