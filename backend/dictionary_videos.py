"""Private local dictionary-video playback. No public asset or filesystem URL."""
import base64
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import time
from urllib.parse import parse_qs, urlsplit

from . import platform_api as api

PREFIX = '/api/v1/dictionary-videos'
IDENTITY = re.compile(r'g[1-5]-[a-z0-9]+(?:-[a-z0-9]+){1,16}')
ROUTE = re.compile(PREFIX + r'/(g[1-5]-[a-z0-9]+(?:-[a-z0-9]+){1,16})/(playback|stream|complete)')
KEY = secrets.token_bytes(32)
TTL = 1800
CHUNK = 128 * 1024
_hash_cache = {}
_metadata_cache = {}


class NotReady(Exception):
    pass


def read_request(handler,path):
    """Read-only video verification never holds SQLite's writer while hashing files."""
    from .practice_bootstrap import identity
    from . import family_accounts as family
    from contextlib import contextmanager
    @contextmanager
    def reader():
        target=getattr(handler.server,'media_reads',handler.server.database_path)
        from .practice_bootstrap import reader as shared_reader
        with shared_reader(handler,pool=target) as db:yield db
    def principal(db):
        # Reuse the central guard's exact signed-media exception: HTML video
        # cannot send the SPA context header; the ticket still binds its value.
        return (family._row(handler,db) if family.family_present(handler) else None),api.read_session(handler,db)
    with reader() as db:
        row,session=principal(db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        owner=identity(row,session);grade,role=_permissions(handler,db,session,paid=path!=PREFIX)
        result,status=request(handler,db,session,'GET',path,{})
    # Do not release a stream/catalogue after a profile change, downgrade or revoke.
    try:
        with reader() as db:
            row,session=principal(db)
            if not session or identity(row,session)!=owner:raise api.APIError('Phiên học vừa thay đổi.',403)
            current=_permissions(handler,db,session,paid=path!=PREFIX)
            if current!=(grade,role):raise api.APIError('Quyền học vừa thay đổi. Hãy tải lại.',403)
    except BaseException:
        if isinstance(result,Stream):result.source.close()
        raise
    return result,status


def _sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for data in iter(lambda: source.read(CHUNK), b''):
            digest.update(data)
    return digest.hexdigest()


def _root(handler):
    configured = (getattr(handler.server, 'dictionary_video_root', None)
                  or os.environ.get('MAM_TOAN_DICTIONARY_VIDEO_ROOT')
                  or Path(__file__).resolve().parent / '.dictionary-video-local')
    root = Path(configured).resolve()
    if not root.is_dir():
        raise NotReady()
    return root


def _artifact(root, relative):
    # Only internally constructed paths reach here; still reject a bad sealed store.
    if not relative or '\\' in relative or any(p in ('', '.', '..') for p in relative.split('/')):
        raise NotReady()
    original = root / relative
    try:
        if original.is_symlink() or not original.resolve(strict=True).is_relative_to(root):
            raise NotReady()
        if not stat.S_ISREG(original.lstat().st_mode):
            raise NotReady()
    except OSError:
        raise NotReady() from None
    return original


def _read(path):
    try:
        if path.stat().st_size > 8 * 1024 * 1024:
            raise NotReady()
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        raise NotReady() from None


def _catalogue(root):
    value = _read(_artifact(root, 'catalogue.json'))
    if not isinstance(value, dict) or value.get('schemaVersion') != 1 or not isinstance(value.get('videos'), list) or len(value['videos']) != 149:
        raise NotReady()
    if not all(isinstance(row, dict) and type(row.get('grade')) is int and row['grade'] in (1, 2, 3, 4, 5)
               and isinstance(row.get('dictionaryTypeCode'), str) and isinstance(row.get('title'), str)
               and row.get('status') in ('preparing', 'ready') for row in value['videos']):
        raise NotReady()
    ids = [r.get('id') for r in value['videos']]
    if not all(isinstance(i, str) and IDENTITY.fullmatch(i) for i in ids) or len(set(ids)) != len(ids):
        raise NotReady()
    return value


def _binding(session):
    return [session['account_id'], session['student_id'], session['token_hash'], session.get('family_context', '') if isinstance(session, dict) else '']


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def _unb64(data):
    return base64.urlsafe_b64decode(data + '=' * (-len(data) % 4))


def _issue(identity, session):
    payload = {'v': 1, 'id': identity, 'binding': _binding(session), 'expires': int(time.time()) + TTL}
    raw = _b64(json.dumps(payload, separators=(',', ':')).encode())
    signature = _b64(hmac.new(KEY, raw.encode('ascii'), hashlib.sha256).digest())
    return raw + '.' + signature


def _verify(token, identity, session):
    try:
        if not isinstance(token, str) or len(token) > 1800 or not re.fullmatch(r'[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', token):
            raise ValueError()
        raw, signature = token.split('.')
        expected = _b64(hmac.new(KEY, raw.encode('ascii'), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError()
        payload = json.loads(_unb64(raw))
        if (set(payload) != {'v', 'id', 'binding', 'expires'} or payload['v'] != 1
                or payload['id'] != identity or payload['binding'] != _binding(session)
                or type(payload['expires']) is not int or not int(time.time()) < payload['expires'] <= int(time.time()) + TTL):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        raise api.APIError('Phiên xem video đã hết hạn. Hãy mở lại video.', 403) from None


def _permissions(handler, db, session, *, paid=False):
    from .system_settings import require_feature
    from .admin_catalogue import require_open
    from .learning_update import membership
    from .free_vip_pilot import guard
    require_feature(db, 'learning_open')
    require_open(db, 'videos_open')
    # Preserve the isolated-pilot restrictions used by existing lesson playback.
    guard(handler, db, session, '/api/v1/lessons/video')
    role = membership(db, session)
    if paid and role == 'Free':
        raise api.APIError('Video bài giảng này dành cho gói VIP còn hiệu lực.', 403)
    return api.grade_for_student(db, session['student_id'], session['birth_year']), role


def _validate_metadata(root, catalogue, row):
    identity = row['id']
    if row.get('status') != 'ready' or not IDENTITY.fullmatch(identity):
        raise NotReady()
    script = _artifact(root, 'scripts/' + identity + '.json')
    qa_path = _artifact(root, 'receipts/' + identity + '.json')
    if _sha(script) != row.get('scriptSha256') or _sha(qa_path) != row.get('qaSha256'):
        raise NotReady()
    recipe = catalogue.get('recipe', {})
    if set(recipe) != {'render.py', 'qa.py', 'pipeline.py'}:
        raise NotReady()
    for name, expected in recipe.items():
        if _sha(_artifact(root, 'recipes/' + name)) != expected:
            raise NotReady()
    recipe_hash = hashlib.sha256(json.dumps(recipe, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if row.get('recipeSha256') != recipe_hash:
        raise NotReady()
    lesson, qa = _read(script), _read(qa_path)
    if not isinstance(lesson, dict) or not isinstance(qa, dict):
        raise NotReady()
    fmt = qa.get('encodedFormat', {})
    if not isinstance(fmt, dict) or not isinstance(lesson.get('examples'), list) or not isinstance(qa.get('examples'), list):
        raise NotReady()
    duration = qa.get('encodedDurationSeconds')
    if (qa.get('status') != 'machine_checked' or type(duration) not in (int, float) or not math.isfinite(duration) or duration < 180
            or fmt.get('width') != 1280 or fmt.get('height') != 720 or fmt.get('fps') not in (30, 30.0, '30/1')
            or qa.get('scriptSha256') != row['scriptSha256'] or qa.get('renderWrapperSha256') != recipe['render.py']
            or qa.get('sha256') != row.get('sha256') or qa.get('minimumDurationPassed') is not True
            or qa.get('dictionaryTypeCode') != row.get('dictionaryTypeCode') or qa.get('methodSummaryPresent') is not True
            or lesson.get('grade') != row.get('grade') or lesson.get('id') != identity
            or lesson.get('dictionaryTypeCode') != row.get('dictionaryTypeCode')
            or len(lesson.get('examples', [])) < 2 or len(qa.get('examples', [])) != len(lesson['examples'])):
        raise NotReady()
    if not all(isinstance(x, dict) and isinstance(x.get('id'), str) and x['id'] for x in lesson['examples'] + qa['examples']):
        raise NotReady()
    lesson_ids = {x['id'] for x in lesson['examples']}
    qa_ids = {x['id'] for x in qa['examples']}
    if len(lesson_ids) != len(lesson['examples']) or len(qa_ids) != len(qa['examples']) or lesson_ids != qa_ids:
        raise NotReady()
    for example in qa['examples']:
        if (example.get('promptBeforeQuestion') is not True or example.get('workedStepsAfterStudent') is not True
                or type(example.get('pauseSeconds')) not in (int, float) or not math.isfinite(example['pauseSeconds'])
                or abs(example['pauseSeconds'] - 3) > 1 / 30):
            raise NotReady()
    return duration


def _ready(root, catalogue, row):
    identity=row['id']
    if row.get('status')!='ready' or not IDENTITY.fullmatch(identity):raise NotReady()
    # Cache only verified content, never membership, progress or playback tokens.
    # Every participating file is checked on each use; replacing/removing any of
    # script, receipt or recipes invalidates the entry without a TTL.
    names=['scripts/'+identity+'.json','receipts/'+identity+'.json',
           'recipes/render.py','recipes/qa.py','recipes/pipeline.py']
    signatures=[]
    for relative in names:
        file=_artifact(root,relative);st=file.stat()
        signatures.append((str(file),st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns))
    key=(json.dumps(row,sort_keys=True,separators=(',',':')),
         json.dumps(catalogue.get('recipe',{}),sort_keys=True,separators=(',',':')),tuple(signatures))
    duration=_metadata_cache.get(key)
    if duration is None:
        duration=_validate_metadata(root,catalogue,row)
        if len(_metadata_cache)>=512:_metadata_cache.clear()
        _metadata_cache[key]=duration
    path = _artifact(root, 'media/' + identity + '.mp4')
    before = path.lstat()
    if before.st_size < 1024:
        raise NotReady()
    source = path.open('rb')
    try:
        actual = os.fstat(source.fileno())
    except OSError:
        source.close()
        raise
    if (before.st_dev, before.st_ino, before.st_size) != (actual.st_dev, actual.st_ino, actual.st_size):
        source.close()
        raise NotReady()
    signature = (str(path), actual.st_dev, actual.st_ino, actual.st_size, actual.st_mtime_ns, actual.st_ctime_ns)
    known = _hash_cache.get(signature)
    if known is None:
        digest = hashlib.sha256()
        try:
            for data in iter(lambda: source.read(CHUNK), b''):
                digest.update(data)
        except OSError:
            source.close()
            raise
        known = digest.hexdigest()
        if len(_hash_cache) > 300:
            _hash_cache.clear()
        _hash_cache[signature] = known
    if not hmac.compare_digest(known, row.get('sha256', '')):
        source.close()
        raise NotReady()
    source.seek(0)
    return source, actual.st_size, duration


def _range(value, size):
    if value is None:
        return 200, 0, size - 1
    if not isinstance(value, str) or len(value) > 100 or not re.fullmatch(r'bytes=[0-9]*-[0-9]*', value):
        return 416, 0, -1
    begin, end = value[6:].split('-')
    if not begin and not end:
        return 416, 0, -1
    if not begin:
        length = int(end)
        return (206, max(0, size - length), size - 1) if length > 0 else (416, 0, -1)
    start = int(begin)
    finish = min(int(end), size - 1) if end else size - 1
    return (206, start, finish) if start < size and start <= finish else (416, 0, -1)


class Stream:
    def __init__(self, source, size, range_value):
        self.source, self.size = source, size
        self.status, self.start, self.end = _range(range_value, size)

    def send(self, handler):
        try:
            handler.send_response(self.status)
            handler.send_header('Content-Type', 'video/mp4')
            handler.send_header('Cache-Control', 'private, no-store')
            handler.send_header('X-Content-Type-Options', 'nosniff')
            handler.send_header('Accept-Ranges', 'bytes')
            handler.send_header('Content-Disposition', 'inline; filename="lesson-video.mp4"')
            handler.send_header('Referrer-Policy', 'no-referrer')
            length = max(0, self.end - self.start + 1)
            handler.send_header('Content-Length', str(length))
            if self.status == 206:
                handler.send_header('Content-Range', f'bytes {self.start}-{self.end}/{self.size}')
            elif self.status == 416:
                handler.send_header('Content-Range', f'bytes */{self.size}')
            for key, value in getattr(handler, 'api_headers', {}).items():
                handler.send_header(key, value)
            handler.api_headers = {}
            handler.end_headers()
            if handler.command != 'HEAD' and self.status != 416:
                self.source.seek(self.start)
                while length:
                    data = self.source.read(min(length, CHUNK))
                    if not data:
                        break
                    handler.wfile.write(data)
                    length -= len(data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            self.source.close()


def request(handler, db, session, method, path, body):
    from . import youtube_lessons
    from . import lesson_content
    grade, role = _permissions(handler, db, session)
    try:
        root = _root(handler)
        catalogue = _catalogue(root)
    except NotReady:
        # Public references are bundled on both runtimes; no local MP4 or
        # authoring directory is required on the production Python Worker.
        root, catalogue = None, youtube_lessons.dictionary_catalogue()
    if path == PREFIX and method == 'GET':
        rows = []
        completed = {(r[0],r[1]) for r in db.execute('SELECT video_id,video_sha256 FROM dictionary_video_progress_v1 WHERE student_id=?',(session['student_id'],))}
        for row in catalogue['videos']:
            if row.get('grade') != grade:
                continue
            published = youtube_lessons.dictionary_video(row)
            ready, duration = bool(published), published['durationSeconds'] if published else None
            if not published:
                try:
                    source, _, duration = _ready(root, catalogue, row)
                    source.close()
                    ready = True
                except (NotReady, OSError, KeyError, TypeError, ValueError):
                    pass
            content = lesson_content.get(row['id'], grade, 'CDNC')
            rows.append({'id': row['id'], 'dictionaryTypeCode': row['dictionaryTypeCode'],
                         **({'title': content['title'], 'description': content['description']} if content else {}),
                         'status': 'ready' if ready else 'preparing',
                         'accessible': ready and role != 'Free', 'durationSeconds': duration,
                         'requiresMembership': 'VIP', 'completed': (row['id'],row.get('sha256')) in completed,
                         'provider': 'youtube' if published else 'file'})
        return {'videos': rows, 'grade': grade}, 200
    match = ROUTE.fullmatch(path)
    if not match or method != ('POST' if match[2] in ('playback','complete') else 'GET'):
        raise api.APIError('Không tìm thấy video.', 404)
    identity, action = match.groups()
    _permissions(handler, db, session, paid=True)
    row = next((r for r in catalogue['videos'] if r.get('id') == identity and r.get('grade') == grade), None)
    if not row:
        raise api.APIError('Không tìm thấy video của khối lớp này.', 404)
    published = youtube_lessons.dictionary_video(row)
    if published:
        if body != {}:
            raise api.APIError('Yêu cầu mở video không hợp lệ.')
        if action == 'complete':
            db.execute('INSERT OR IGNORE INTO dictionary_video_progress_v1 VALUES (?,?,?,?)',
                       (session['student_id'], identity, row['sha256'], api.stamp()))
            return {'progress': {'id': identity, 'completed': True}}, 200
        if action == 'playback':
            return {'playback': {'provider': 'youtube', 'url': youtube_lessons.href(published),
                                 'durationSeconds': published['durationSeconds']}}, 200
        raise api.APIError('Video bài giảng được xem trên YouTube.', 404)
    if action == 'stream':
        query = parse_qs(urlsplit(handler.path).query, keep_blank_values=True)
        if set(query) != {'token'} or len(query['token']) != 1:
            raise api.APIError('Phiên xem video không hợp lệ.', 403)
        _verify(query['token'][0], identity, session)
    elif body != {}:
        raise api.APIError('Yêu cầu mở video không hợp lệ.')
    try:
        source, size, duration = _ready(root, catalogue, row)
    except (NotReady, OSError, KeyError, TypeError, ValueError):
        raise api.APIError('Bài giảng đang chuẩn bị.', 404) from None
    if action == 'complete':
        source.close()
        db.execute('INSERT OR IGNORE INTO dictionary_video_progress_v1 VALUES (?,?,?,?)',
                   (session['student_id'],identity,row['sha256'],api.stamp()))
        return {'progress': {'id': identity, 'completed': True}}, 200
    if action == 'playback':
        source.close()
        token = _issue(identity, session)
        return {'playback': {'url': PREFIX + '/' + identity + '/stream?token=' + token,
                             'durationSeconds': duration, 'expiresIn': TTL}}, 200
    # No ETag is advertised: an If-Range condition cannot match this response.
    range_value = None if handler.headers.get('If-Range') else handler.headers.get('Range')
    return Stream(source, size, range_value), 200
