"""Dependency-free HTTP demo; explicitly serve frontend assets only."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
from functools import lru_cache
from .sql_metrics import native_request
from .public_cache import invalidates_request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as StandardThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs, quote
from .content import grade
from .database import count_published_exams, demo_samples, initialize
from .arena import Arena, ArenaError
from .platform_api import APIError, dispatch, initialize_catalog
from .staff_api import dispatch as staff_dispatch
from .dictionary_videos import Stream as DictionaryVideoStream

@lru_cache(maxsize=32)
def static_bytes(path,mtime,size):
    body=Path(path).read_bytes()
    return body,'"'+hashlib.sha256(body).hexdigest()+'"'


class ThreadingHTTPServer(StandardThreadingHTTPServer):
    # Browsers fetch the game scripts/art concurrently; retain pending sockets
    # while the local machine is busy exporting animations in other chats.
    request_queue_size = 64


ARENA = Arena()

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
DEFAULT_DATABASE = FRONTEND.parent / "work" / "database" / "5bmath-demo.sqlite3"
from .assets import public_assets
ASSETS = public_assets()
PAGES = {
    "/bai-hoc-toan-lop-5/": "courses",
    "/so-sanh-so-thap-phan/": "lesson-decimal",
    "/hai-lan-thay-doi-phan-tram/": "lesson-percent",
    "/luyen-tap-so-thap-phan/": "practice",
    "/de-thi-thu-toan-vao-lop-6/": "exam",
    "/tro-choi-xep-so-thap-phan/": "game",
    "/goc-hoc-tap/": "dashboard",
    "/dang-ky-kiem-tra-dau-vao/": "entrance",
}
MAX_BODY = 16384
LEARNING_ROUTES = {
    "hoc-theo-tuan": "weekly", "chuyen-de": "topics", "bai-giang": "lesson",
    "bai-chuyen-de": "advanced", "thi-thu": "exams", "lam-de": "testing",
    "ket-qua-thi": "results", "dau-tri": "arena", "phong-dau": "room",
    "tran-dau": "battle", "ket-qua-tran": "battleResult",
    "xep-hang": "rank", "tai-khoan": "profile", "lop-zoom": "classroom",
    "dang-ky-hoc-zoom": "zoomRegistration", "nang-cap": "upgrade", "thanh-toan": "payment",
    "tra-cuu-cau-hoi": "lookup",
}
PAGES.update({"/" + path + "/": "learn-" + name for path, name in LEARNING_ROUTES.items()})
WEBSITE_PAGES = {**{'/'+slug+'/':'legal/'+slug+'/index.html' for slug in
    ('phap-ly','lien-he','dieu-khoan','bao-ve-du-lieu','thanh-toan-va-cung-cap','huy-va-hoan-tien','khieu-nai')},
    '/ho-tro/':'support-center/index.html', '/quan-tri/website/':'support-center/index.html',
    '/gia-dinh/':'family/index.html',
    '/quan-tri/phan-loai-cau/':'question-access-admin/index.html',
    '/luyen-tru-co-nho/':'context-skinning/index.html',
    '/de-theo-truong/':'school-exams/index.html',
    '/kiem-tra-ca-nhan/':'learning-journey/student.html',
    '/quan-tri/hanh-trinh/':'learning-journey/staff.html'}
WEBSITE_PAGES['/demo-cau-hoi-free/'] = 'free-sgk-demo/index.html'
WEBSITE_PAGES['/bao-cao-tuan/'] = 'weekly-reports/index.html'
WEBSITE_PAGES['/quan-tri/email/'] = 'email-center/index.html'
WEBSITE_PAGES['/ngan-hang-toan-sgk/'] = 'free-sgk-bank/index.html'
WEBSITE_CUTOVER_STATE = Path(os.environ.get('MAM_TOAN_CUTOVER_STATE',str(Path(__file__).resolve().parent/'website-cutover-state.json')))

def website_cutover_frozen():
    if not WEBSITE_CUTOVER_STATE.exists():return False
    try:return json.loads(WEBSITE_CUTOVER_STATE.read_text(encoding='utf-8')).get('frozen') is not False
    except (OSError,ValueError,AttributeError):return True

def home_session_hint(cookie):
    # Presence is only a hint; identity is still validated by the existing APIs.
    for name,kind in (('5bmath_family','family'),('5bmath_session','legacy'),('5bmath_staff','staff')):
        if re.search(r'(?:^|;\s*)'+name+r'=',cookie or ''):return kind
    return 'none'

def website_html(body):
    if b'data-landing-home=' in body:return body
    if b'</body>' not in body:return body
    body=re.sub(rb'''\s*<link\b(?=[^>]*\brel=["'](?:shortcut )?icon["'])[^>]*>''',b'',body,flags=re.I)
    body=body.replace(b'</head>',b'<link rel="icon" type="image/png" sizes="192x192" href="/5bmath-app-192.png">\n    <link rel="icon" type="image/svg+xml" href="/5bmath-icon.svg">'+b'</head>',1)
    if b'family-profiles.js' not in body:
        body=body.replace(b'<head>',b'<head><link rel="stylesheet" href="/family-profiles.css"><script src="/family-profiles.js" defer></script>',1)
    if b'shared-requests.js' not in body:
        body=body.replace(b'<head>',b'<head><script src="/shared-requests.js" defer></script>',1)
    if b'website-shell.css' not in body:
        body=body.replace(b'</head>',b'<link rel="stylesheet" href="/website-shell.css"></head>',1)
    if b'learning-journey.js' not in body:
        body=body.replace(b'</head>',b'<link rel="stylesheet" href="/learning-journey.css"><script src="/visual-manipulatives.js" defer></script><script src="/learning-journey.js" defer></script></head>',1)
    if b'practice-ai.js' not in body:
        body=body.replace(b'</head>',b'<script src="/practice-ai.js" defer></script></head>',1)
    if b'app-shell.js' not in body:
        body=body.replace(b'</head>',b'<link rel="stylesheet" href="/app-shell.css"><script src="/app-shell.js" defer></script></head>',1)
    if b'legal-footer' not in body and b'data-website-footer' not in body:
        footer='<div class="website-footer" data-website-footer><nav aria-label="Thông tin dịch vụ"><a href="/phap-ly/">Thông tin pháp lý</a><a href="/lien-he/">Liên hệ</a><a href="/dieu-khoan/">Điều khoản</a><a href="/bao-ve-du-lieu/">Bảo vệ dữ liệu</a><a href="/thanh-toan-va-cung-cap/">Thanh toán và cung cấp</a><a href="/huy-va-hoan-tien/">Hủy và hoàn tiền</a><a href="/khieu-nai/">Khiếu nại</a><a href="/ho-tro/">Hỗ trợ và đơn hàng</a></nav></div>'.encode()
        if b'data-page="staff-admin"' in body:
            footer=footer.replace(b'</nav>', '<a href="/quan-tri/website/">Quản trị thông tin và hỗ trợ</a></nav>'.encode(),1)
        body=body.replace(b'</body>',footer+b'</body>',1)
    return body

def website_dispatch(handler,method,path,body=None):
    if method=='GET' and path=='/api/website/legal':
        from .website_legal import public_info
        from .platform_api import connect
        with connect(handler.server.database_path) as db:return public_info(db),200
    from .website_support import dispatch as support_dispatch
    return support_dispatch(handler,method,path,body)

PRIVATE_PAGES = {"dashboard", *("learn-" + name for name in LEARNING_ROUTES.values())}
PAGES.update({"/giao-vien/": "staff-teacher", "/quan-tri/": "staff-admin"})
PRIVATE_PAGES.update({"staff-teacher", "staff-admin"})

def safe_log_route(route):
    # Never reflect arbitrary URL segments into access/error logs.
    if route == '/api/health' or route in ASSETS or route in PAGES or route in WEBSITE_PAGES:
        return route
    for prefix in ('/api/trial/','/api/family/','/api/v1/','/api/staff/','/api/website/','/api/local-pilot/'):
        if route.startswith(prefix):return prefix+'[request]'
    return '[unrecognized path]'

class Handler(BaseHTTPRequestHandler):
    server_version = "MamToan"
    def log_request(self, code='-', size='-'):
        # Contact searches and other private query parameters do not belong in access logs.
        self.log_message('"%s %s %s" %s %s', self.command, safe_log_route(urlsplit(self.path).path),
                         self.request_version, str(code), str(size))

    def respond(self, status, body, content_type, cache_control="no-store", etag=None):
        self._public_cache_last_status=status
        if status >= 400:
            from .sql_metrics import NATIVE, label_for, safe_add
            safe_add(NATIVE, label_for(NATIVE), httpErrors=1)
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", cache_control)
        if etag:
            self.send_header("ETag", etag)
        for key, value in getattr(self, 'api_headers', {}).items():
            self.send_header(key, value)
        self.api_headers = {}
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
    def json_response(self, status, payload):
        from .public_cache import response_headers
        url=urlsplit(self.path)
        policy=response_headers(self.headers,url.path if not url.query else '',status)
        if getattr(self,'api_headers',{}).get('Set-Cookie'):policy={}
        cache_control=policy.pop('Cache-Control','no-store')
        self.api_headers={**getattr(self,'api_headers',{}),**policy}
        self.respond(status, json.dumps(payload, ensure_ascii=False).encode(),
                     "application/json; charset=utf-8",cache_control=cache_control)
    def visibility_gate(self):
        from . import site_visibility as visibility
        route=unquote(urlsplit(self.path).path)
        # Public frontend assets remain available during maintenance. Private
        # media/files use authenticated /api routes and never enter this branch.
        if self.command in ('GET','HEAD') and not route.startswith('/api/') and Path(route).suffix.lower() in ('.css','.js','.svg','.png','.jpg','.jpeg','.webp','.ico','.woff','.woff2','.ttf'):
            return False
        admin=route in (visibility.PORTAL,visibility.PORTAL.rstrip('/')) and self.command in ('GET','HEAD')
        if admin:
            status=200
        elif visibility.exempt(self.command,route):return False
        else:
            try:hidden=visibility.read(getattr(self.server,'capacity_reads',None) or (getattr(self.server,'game_reads',self.server.database_path) if route.startswith(('/api/v1/boss/','/api/v1/games/live','/api/v1/group-games/','/api/v1/arena')) else self.server.database_path))['hidden'] if hasattr(self.server,'database_path') else False
            except (sqlite3.Error,ValueError,APIError):hidden=True
            if not hidden:
                if route=='/api/site-visibility/check':self.respond(204,b'','text/plain');return True
                return False
            status=503
        self.api_headers={k:v for k,v in visibility.headers(admin).items() if k not in ('Cache-Control','Content-Type')}
        self.respond(status,visibility.page(admin),'text/html; charset=utf-8')
        return True
    @native_request
    def do_GET(self):
        if urlsplit(self.path).path == '/__ops/sql-metrics':
            # Authenticate from configuration only: no visibility or account SQL.
            import hmac
            from .sql_metrics import NATIVE
            expected = os.environ.get('MAM_TOAN_SQL_METRICS_TOKEN','')
            supplied = self.headers.get('Authorization','')
            if len(expected)<32 or not supplied.startswith('Bearer ') or not hmac.compare_digest(supplied[7:].encode(),expected.encode()):
                self.json_response(404, {'error':'API không tồn tại.'})
            else:
                from .native_process_metrics import snapshot_for
                self.json_response(200, snapshot_for(getattr(self,'server',None)))
            return
        if self.visibility_gate():return
        url = urlsplit(self.path)
        route = unquote(url.path)
        from .assets import legacy_redirect
        destination=legacy_redirect(route)
        if destination:
            self.send_response(308);self.send_header('Location',destination);self.send_header('Content-Length','0');self.end_headers();return
        if route.startswith('/api/') and route!='/api/health' and website_cutover_frozen():
            self.api_headers={'Retry-After':'2'}
            self.json_response(503,{'error':'Bản cập nhật cục bộ đang được xác minh. Vui lòng thử lại sau giây lát.'});return
        if route=='/api/public-cache/state':
            from .public_cache import owner_control
            self.json_response(200,{'version':owner_control(self.server).version});return
        if route=='/api/v1/games/capabilities':
            from .game_transport import capabilities
            self.json_response(200,capabilities(websocket=True));return
        if route=='/api/v1/games/live':
            try:
                from .game_live import serve
                serve(self)
            except APIError as error:self.json_response(error.status,{'error':str(error)})
            return
        if route in WEBSITE_PAGES:
            body=website_html((FRONTEND/WEBSITE_PAGES[route]).read_bytes())
            if b'data-legal=' in body:
                from html import escape
                from .website_legal import public_info
                from .platform_api import connect
                with connect(self.server.database_path) as db:info=public_info(db)
                text=body.decode('utf-8')
                text=re.sub(r'(<(span|strong) data-legal="([A-Za-z]+)">)[^<]*(</\2>)',lambda m:m[1]+escape(str(info.get(m[3]) or 'Chờ chủ quản cập nhật'))+m[4],text)
                body=text.encode('utf-8')
            if route in ('/ho-tro/','/quan-tri/website/'):
                body=body.replace(b'</head>',b'<meta name="robots" content="noindex"></head>',1)
            self.respond(200,body,'text/html; charset=utf-8');return
        if route+'/' in WEBSITE_PAGES:
            self.send_response(308);self.send_header('Location',route+'/');self.send_header('Content-Length','0');self.end_headers();return
        if route.startswith('/api/staff/question-access'):
            from .question_access import dispatch as access_dispatch
            if access_dispatch(self,self.server.database_path):return
        if route == '/api/family/google/callback':
            if self.command != 'GET':self.json_response(405, {'error':'Method not allowed'})
            else:
                from .family_google import callback
                callback(self)
            return
        if route.startswith(('/api/family/', '/api/trial/')):
            self.platform_request('GET',route);return
        if route.startswith('/api/website/'):
            self.platform_request('GET',route);return
        if route.startswith('/api/local-pilot/'):
            self.local_pilot_request('GET',route)
            return
        if route.startswith(('/api/v1/', '/api/staff/')):
            self.platform_request('GET', route)
        elif route == "/api/health":
            self.json_response(200, {"status": "ok", "backend": "python", "mode": "demo"})
        elif route == "/api/database-demo":
            try:
                published_exams = count_published_exams(self.server.database_path)
            except sqlite3.Error:
                self.json_response(503, {"status": "unavailable"})
            else:
                self.json_response(200, {"status": "ok", "published_exams": published_exams})
        elif route == "/api/database-demo/samples":
            try:
                payload = demo_samples(self.server.database_path)
            except sqlite3.Error:
                self.json_response(503, {"status": "unavailable"})
            else:
                self.json_response(200, payload)
        elif route in ASSETS or route in PAGES or route in ('/robots.txt', '/sitemap.xml'):
            page = "home" if route in ("/", "/index.html") else PAGES.get(route)
            file = FRONTEND / ("landing-home.html" if page == "home" else "admissions.html" if page == "entrance" else "index.html" if page else ASSETS.get(route, 'index.html'))
            if route in ('/robots.txt', '/sitemap.xml'):
                file = FRONTEND / 'public-pages' / route[1:]
            built = FRONTEND / 'public-pages' / route.strip('/') / 'index.html'
            if route == '/index.html':
                built = FRONTEND / 'public-pages' / 'index.html'
            if page and built.is_file():
                file = built
            prerendered = file.is_relative_to(FRONTEND / 'public-pages')
            try:
                mime = {".js":"text/javascript", ".css":"text/css", ".html":"text/html",
                        ".svg":"image/svg+xml", ".webp":"image/webp", ".png":"image/png", ".json":"application/json", ".webmanifest":"application/manifest+json",
                        ".txt":"text/plain", ".xml":"application/xml", ".woff2":"font/woff2"}[file.suffix]
                stat=file.stat()
                body,asset_etag=static_bytes(str(file),stat.st_mtime_ns,stat.st_size)
                if file.suffix == '.html' and page != 'entrance' and not prerendered and b'data-backend=' not in body:
                    body = body.replace(b'<html lang="vi"', b'<html lang="vi" data-backend="database"', 1)
                if page and page != "entrance" and not prerendered:
                    body = body.replace(b'    <link rel="canonical" href="https://5bmath.vn/">', b'')
                    body = body.replace(b'<html lang="vi"', f'<html lang="vi" data-page="{page}"'.encode(), 1)
                    body = body.replace(b"<head>", b'<head>\n    <base href="../">', 1)
                    if page == "dashboard":
                        body = body.replace(b'<html lang="vi"', b'<html lang="vi" data-database="enabled"', 1)
                    if page in PRIVATE_PAGES:
                        body = body.replace(b"</head>", b'    <meta name="robots" content="noindex">\n</head>', 1)
                if file.suffix == '.html':
                    body=website_html(body)
                    if b'data-landing-home=' in body:
                        body=body.replace(b'data-home-session="unknown"',('data-home-session="'+home_session_hint(self.headers.get('Cookie',''))+'"').encode(),1)
                etag = asset_etag if file.suffix!='.html' else '"'+hashlib.sha256(body).hexdigest()+'"'
                cache = 'no-store' if page in PRIVATE_PAGES or page=='home' and self.headers.get('Cookie') else 'public, max-age=0, must-revalidate'
                if file.suffix=='.woff2' and re.fullmatch(r'/fonts/be-vietnam-pro-[0-9a-f]{16}\.woff2',route):cache='public, max-age=31536000, immutable'
                if file.suffix in ('.webp','.png') and parse_qs(url.query).get('v')==[etag.strip(chr(34))[:16]]:
                    cache='public, max-age=31536000, immutable'
                if cache != 'no-store' and self.headers.get('If-None-Match') == etag:
                    self.respond(304, b'', mime, cache, etag)
                else:
                    self.respond(200, body, mime if file.suffix in ('.webp', '.png', '.woff2') else mime + '; charset=utf-8', cache, etag)
            except OSError:
                self.json_response(500, {"error":"Frontend unavailable"})
        elif route + "/" in PAGES:
            self.send_response(308)
            self.send_header("Location", route + "/" + ("?" + url.query if url.query else ""))
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif not route.startswith('/api/') and 'text/html' in self.headers.get('Accept',''):
            self.respond(404,website_html((FRONTEND/'public-pages/404.html').read_bytes()),'text/html; charset=utf-8','no-store')
        else:
            self.json_response(404, {"error":"Not found"})
    @native_request
    def do_HEAD(self):
        self.do_GET()
    def do_other(self):
        if not self.visibility_gate():self.json_response(405,{'error':'Method not allowed'})
    do_PUT=do_PATCH=do_DELETE=do_OPTIONS=do_other
    @invalidates_request
    @native_request
    def do_POST(self):
        if website_cutover_frozen():
            self.api_headers={'Retry-After':'2'}
            self.json_response(503,{'error':'Bản cập nhật cục bộ đang được xác minh. Vui lòng thử lại sau giây lát.'});return
        if self.visibility_gate():return
        endpoint = urlsplit(self.path).path
        if endpoint=='/api/v1/games/capabilities':
            self.json_response(405,{'error':'Method not allowed'});return
        if endpoint.startswith('/api/staff/question-access'):
            from .question_access import dispatch as access_dispatch
            if access_dispatch(self,self.server.database_path):return
        if endpoint.startswith(('/api/family/', '/api/trial/')):
            self.platform_request('POST',endpoint);return
        if endpoint.startswith('/api/website/'):
            self.platform_request('POST',endpoint);return
        if endpoint.startswith('/api/local-pilot/'):
            self.local_pilot_request('POST',endpoint)
            return
        if endpoint == '/api/webhooks/resend':
            from .mail_webhook import handle
            handle(self);return
        if endpoint == '/api/webhooks/sepay':
            self.sepay_request()
            return
        if endpoint.startswith(('/api/v1/', '/api/staff/')):
            self.platform_request('POST', endpoint)
            return
        if endpoint == '/api/arena' and getattr(self.server, 'real_accounts', False):
            self.json_response(403, {'error': 'Đăng nhập và sử dụng API tài khoản để vào phòng.'})
            return
        if endpoint not in ("/api/grade", "/api/arena"):
            self.json_response(404, {"error":"Not found"})
            return
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            self.json_response(415, {"error":"Use application/json"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.json_response(400, {"error":"Invalid content length"})
            return
        if not 0 < length <= MAX_BODY:
            self.json_response(413, {"error":"Invalid request size"})
            return
        try:
            body = json.loads(self.rfile.read(length).decode())
            if not isinstance(body, dict):
                raise ValueError("Invalid body")
            if endpoint == "/api/arena":
                result = ARENA.handle(body)
            else:
                if not isinstance(body.get("kind"), str):
                    raise ValueError("Invalid body")
                result = grade(body["kind"], body.get("answers"))
        except ArenaError as error:
            self.json_response(error.status, {"error": str(error)})
            return
        except (ValueError, UnicodeError, TypeError, RecursionError):
            self.json_response(400, {"error":"Invalid quiz or answers"})
            return
        self.json_response(200, result)
    def sepay_request(self):
        """Keep signed request bytes intact; bank events do not use student cookies."""
        self.api_headers = {}
        try:
            if self.headers.get('Content-Type', '').split(';')[0].strip().lower() != 'application/json':
                raise APIError('Use application/json', 415)
            lengths = self.headers.get_all('Content-Length', [])
            if self.headers.get('Transfer-Encoding') or len(lengths) != 1 or not re.fullmatch(r'[0-9]+', lengths[0]):
                raise APIError('Invalid content length', 400)
            length = int(lengths[0])
            if not 0 < length <= MAX_BODY:
                raise APIError('Invalid request size', 413)
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise APIError('Incomplete request body', 400)
            for name in ('X-SePay-Signature', 'X-SePay-Timestamp'):
                if len(self.headers.get_all(name, [])) != 1:
                    raise APIError('Invalid webhook authentication', 401)
            from .payments import receive_webhook
            payload, status = receive_webhook(self.server.database_path, self.headers, raw)
        except APIError as error:
            self.json_response(error.status, {'success': False, 'error': str(error)})
        except (ValueError, UnicodeError, TypeError, RecursionError):
            self.json_response(400, {'success': False, 'error': 'Invalid webhook data'})
        except sqlite3.Error:
            self.log_error('Payment database operation failed')
            self.json_response(503, {'success': False, 'error': 'Payment storage unavailable'})
        else:
            self.json_response(status, payload)

    def local_pilot_request(self,method,endpoint):
        self.api_headers={}
        provider=getattr(self.server,'local_pilot',None)
        if provider is None:self.json_response(404,{'error':'Thí điểm cục bộ chưa bật.'});return
        try:
            body=None
            if method=='POST':
                if self.headers.get('Content-Type','').split(';')[0].strip()!='application/json':raise APIError('Use application/json',415)
                length=int(self.headers.get('Content-Length','0'))
                limit=1048576+2048 if re.fullmatch(r'/api/local-pilot/exams/\d+/scratch',endpoint) else MAX_BODY
                if not 0<length<=limit:raise APIError('Invalid request size',413)
                body=json.loads(self.rfile.read(length).decode())
                if not isinstance(body,dict):raise APIError('Invalid body')
                stack=[(body,0)];nodes=0
                while stack:
                    item,depth=stack.pop();nodes+=1
                    if depth>16 or nodes>(100000 if re.fullmatch(r'/api/local-pilot/exams/\d+/scratch',endpoint) else 4096):raise APIError('JSON thí điểm quá sâu hoặc quá nhiều phần tử.')
                    if isinstance(item,dict):stack.extend((v,depth+1) for v in item.values())
                    elif isinstance(item,list):stack.extend((v,depth+1) for v in item)
            result=provider.request(self,method,endpoint.removeprefix('/api/local-pilot/'),body,parse_qs(urlsplit(self.path).query))
            if '_local_binary' in result:
                self.api_headers['Content-Security-Policy']="sandbox; default-src 'none'; style-src 'none'"
                self.respond(200,result['_local_binary'],result['mime']);return
            self.json_response(200,result)
        except APIError as error:
            from .wallet_qa import QuoteChanged
            payload={'error':str(error)}
            if getattr(error,'familyAccessChanged',False):payload['familyAccessChanged']=True
            if isinstance(error,QuoteChanged):payload.update(reconfirm=True,allocation=error.allocation)
            self.json_response(error.status,payload)
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):self.json_response(400,{'error':'Dữ liệu thí điểm không hợp lệ.'})
        except sqlite3.Error:self.json_response(503,{'error':'Chưa thể lưu dữ liệu thí điểm; gửi lại cùng yêu cầu.'})

    def platform_request(self, method, endpoint):
        self.api_headers = {}
        try:
            body = None
            if method == 'POST':
                if self.headers.get('Content-Type', '').split(';')[0].strip() != 'application/json':
                    raise APIError('Use application/json', 415)
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                except ValueError:
                    raise APIError('Invalid content length')
                school_image_upload = bool(re.fullmatch(r'/api/v1/school-exams/attempts/[a-f0-9]{32}/attachments',endpoint))
                lesson_upload = endpoint in ('/api/staff/lessons', '/api/staff/native-lessons')
                if lesson_upload or school_image_upload or endpoint.startswith(('/api/trial/','/api/family/')):
                    lengths=self.headers.get_all('Content-Length',[])
                    if self.headers.get('Transfer-Encoding') or len(lengths)!=1 or not re.fullmatch(r'[0-9]+',lengths[0]):
                        raise APIError('Invalid content length')
                limit = 32768 if endpoint.startswith(('/api/trial/','/api/family/')) else 262144 if endpoint.startswith(('/api/staff/', '/api/website/admin/')) else MAX_BODY
                if endpoint.startswith('/api/v1/learning-journey/'):limit=1024*1024
                if re.fullmatch(r'/api/v1/learning-journey/attempts/[a-f0-9]{32}/files',endpoint):limit=3*1024*1024
                if lesson_upload:limit = 8 * 1024 * 1024
                if school_image_upload or re.fullmatch(r'/api/v1/practice-ai/exams/\d+/files',endpoint):limit=3*1024*1024
                if re.fullmatch(r'/api/v1/school-exams/attempts/[a-f0-9]{32}/(?:answers|save|submit)',endpoint):limit=512*1024
                if re.fullmatch(r'/api/v1/school-exams/attempts/[a-f0-9]{32}/scratch',endpoint):limit=1048576+2048
                if re.fullmatch(r'/api/v1/(?:exams/[0-9]+|school-exams/attempts/[a-f0-9]{32})/scratch/beacon',endpoint):limit=60000
                if re.fullmatch(r'/api/v1/exams/\d+/scratch',endpoint):limit=1048576+2048
                if endpoint=='/api/v1/ai-feedback/attempts':limit=3*1024*1024
                if re.fullmatch(r'/api/v1/practice-ai/jobs/[a-f0-9]{32}/repair',endpoint):limit=3*1024*1024
                if re.fullmatch(r'/api/v1/practice-ai/jobs/[a-f0-9]{32}/confirm',endpoint) or re.fullmatch(r'/api/v1/exams/\d+/answers',endpoint):limit=128*1024
                if re.fullmatch(r'/api/v1/classes/\d+/assignments/\d+/submissions', endpoint):
                    limit = 4 * ((10 * 1024 * 1024 + 2) // 3) + 2048
                if not 0 < length <= limit:
                    raise APIError('Invalid request size', 413)
                body = json.loads(self.rfile.read(length).decode())
                if not isinstance(body, dict):
                    raise APIError('Invalid body')
            if endpoint.startswith('/api/family/'):
                from .family_accounts import request as api
            elif endpoint.startswith('/api/trial/'):
                from .trial_experience import route as api
            else:
                api = website_dispatch if endpoint.startswith('/api/website/') else staff_dispatch if endpoint.startswith('/api/staff/') else dispatch
            payload, status = api(self, method, endpoint, body)
            from .practice_ai import complete_request
            payload,status=complete_request(self,method,endpoint,payload,status)
            if isinstance(payload,dict) and 'authenticated' in payload and getattr(self.server,'local_pilot',None):payload['localPilotEnabled']=True
        except APIError as error:
            self.api_headers = {}
            payload = {'error': str(error)}
            allocation = getattr(error, 'allocation', None)
            if allocation is not None:payload.update(reconfirm=True,allocation=allocation)
            if getattr(error,'familyAccessChanged',False):payload['familyAccessChanged']=True
            if isinstance(getattr(error,'code',None),str):payload['code']=error.code
            discipline = getattr(error, 'arenaDiscipline', None)
            if discipline is not None:
                payload['arenaDiscipline'] = discipline
            for key in ('gameClaim','gameConflicts'):
                if hasattr(error,key):payload[key]=getattr(error,key)
            self.json_response(error.status, payload)
        except (ValueError, UnicodeError, TypeError, RecursionError):
            self.api_headers = {}
            self.json_response(400, {'error': 'Dữ liệu gửi lên không hợp lệ.'})
        except sqlite3.Error:
            self.api_headers = {}
            self.log_error('Database operation failed for %s', safe_log_route(endpoint))
            self.json_response(503, {'error': 'Chưa thể lưu dữ liệu. Em hãy thử lại.'})
        else:
            if isinstance(payload, DictionaryVideoStream):
                payload.send(self)
            elif isinstance(payload, dict) and isinstance(payload.get('_lesson_binary'), bytes):
                self.api_headers['Content-Disposition'] = "attachment; filename=\"lesson-material.pdf\"; filename*=UTF-8''" + quote(payload['filename'], safe='')
                self.api_headers['Content-Security-Policy'] = "sandbox; default-src 'none'"
                self.respond(status, payload['_lesson_binary'], payload['mime'], cache_control='private, no-store')
            elif isinstance(payload, dict) and isinstance(payload.get('_binary'), bytes):
                self.api_headers['Content-Disposition'] = payload['disposition']
                self.api_headers['Content-Security-Policy'] = "sandbox; default-src 'none'"
                self.respond(status, payload['_binary'], payload['contentType'])
            else:
                self.json_response(status, payload)
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

def configure_runtime(server,args):
    server.database_path = args.database
    from .game_read_pool import GameReadPool,GameWritePool
    server.game_reads=GameReadPool(args.database)
    server.game_writes=GameWritePool(args.database)
    server.review_upgrades = os.environ.get('MAM_TOAN_REVIEW_UPGRADES') == '1'
    server.arena = ARENA
    server.real_accounts = True
    server.family_registration_enabled = True
    server.website_readiness_enabled = True
    server.native_python_backend = True
    from .clean_library import enabled as clean_library_enabled
    server.clean_library = clean_library_enabled()
    server.practice_export_enabled=os.environ.get('MAM_TOAN_PRACTICE_EXPORT')=='1'
    server.practice_export_ports=frozenset(int(p) for p in os.environ.get('MAM_TOAN_PRACTICE_EXPORT_PORTS','8765').split(','))
    if any(not 1024<=p<=65535 for p in server.practice_export_ports):raise ValueError('Trusted native export external port required')
    if not server.clean_library and os.environ.get('MAM_TOAN_LOCAL_TEST_GAMES')=='1':
        from .local_test_games import NativeLocalTestGames
        ports={int(value) for value in os.environ.get('MAM_TOAN_LOCAL_TEST_GAMES_PORTS','8765').split(',')}
        server.local_test_games=NativeLocalTestGames(ports)
    if not server.clean_library and os.environ.get('MAM_TOAN_LOCAL_PILOT')=='1':
        from .local_pilot import LocalPilot
        server.local_pilot_ports={int(v) for v in os.environ.get('MAM_TOAN_LOCAL_PILOT_PORTS',str(args.port)).split(',')}
        if not server.local_pilot_ports or any(not 1024<=v<=65535 for v in server.local_pilot_ports):raise ValueError('Trusted local pilot external port required')
        server.local_pilot=LocalPilot(args.database,os.environ.get('MAM_TOAN_LOCAL_PILOT_DATABASE','/pilot/local-pilot.sqlite3'),os.environ.get('MAM_TOAN_LOCAL_PILOT_INPUTS',str(FRONTEND.parent/'pilot-inputs')),restructure_inputs=(os.environ.get('MAM_TOAN_RESTRUCTURE_INPUTS',str(FRONTEND.parent/'restructure-inputs')) if os.environ.get('MAM_TOAN_RESTRUCTURE')=='1' else None))
        if hasattr(server.local_pilot.practice,'supports_grade') and getattr(server,'local_test_games',None):
            from .curriculum_samples import install_game_sources
            install_game_sources(server.local_test_games,server.local_pilot.practice.package)
    from .sgk_free_bank import attach_server
    attach_server(server)
    if os.environ.get('MAM_TOAN_ROOM_ROUTING_V1')=='1':
        from .room_service import NativeRoomService
        directory = os.environ.get('MAM_TOAN_ROOM_DIRECTORY')
        if not directory:raise ValueError('A durable native room directory is required')
        games = set(os.environ.get('MAM_TOAN_ROOM_NEW_GAMES_V1','').split(','))
        if games-{'','duel','capture_flag','duel_bot','boss'}:raise ValueError('Unsupported room creation flag')
        server.room_service = NativeRoomService(server,directory,new_duels='duel' in games,new_groups='capture_flag' in games,new_bots='duel_bot' in games,new_boss='boss' in games,start=True)
    server.daemon_threads = True
    from .practice_export_api import configure_native_export
    configure_native_export(server)


def main():
    parser = argparse.ArgumentParser(description="Run Mam Toan Python demo")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--database", type=Path, default=os.environ.get("MAM_TOAN_DATABASE", DEFAULT_DATABASE))
    args = parser.parse_args()
    initialize(args.database)
    initialize_catalog(args.database)
    from .platform_api import connect as school_connect
    from .school_catalogue import initialize as initialize_school_catalogue
    with school_connect(args.database, True) as school_db:
        initialize_school_catalogue(school_db)
    if os.environ.get('MAM_TOAN_ASGI','1')!='0':
        from .asgi_server import run
        run(args)
        return
    # A cold arena page can request many CSS/JS files at once.
    # Keep local browser bursts queued instead of refusing core scripts.
    ThreadingHTTPServer.request_queue_size = 128
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    configure_runtime(server,args)
    from .trial_experience import start_cleanup_worker
    trial_worker,trial_stop=start_cleanup_worker(args.database,interval_seconds=60,frozen=website_cutover_frozen)
    from .boss_events import start_cleanup_worker as start_boss_cleanup
    boss_worker,boss_stop=start_boss_cleanup(args.database,frozen=website_cutover_frozen)
    from .practice_ai import start_worker as start_ai_worker
    ai_worker,ai_stop=start_ai_worker(args.database,frozen=website_cutover_frozen)
    from .mail_delivery import start_worker as start_mail_worker
    mail_worker,mail_stop=start_mail_worker(args.database,frozen=website_cutover_frozen,runtime=server)
    from .public_metadata import start_worker as start_metadata_worker
    metadata_worker,metadata_stop=start_metadata_worker(args.database,frozen=website_cutover_frozen)
    from .student_skill_summary import start_worker as start_journey_worker
    journey_worker,journey_stop=start_journey_worker(args.database,frozen=website_cutover_frozen)
    from .history_index import start_worker as start_history_worker
    history_worker,history_stop=start_history_worker(args.database,frozen=website_cutover_frozen)
    print(f"Mam Toan (Python): http://{args.host}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        rooms=getattr(server,'room_service',None)
        if rooms:rooms.close()
        history_stop.set();history_worker.join(timeout=2)
        journey_stop.set();journey_worker.join(timeout=2)
        metadata_stop.set();metadata_worker.join(timeout=2)
        mail_stop.set();mail_worker.join(timeout=20)
        ai_stop.set();ai_worker.join(timeout=2)
        trial_stop.set()
        trial_worker.join(timeout=2)
        boss_stop.set()
        boss_worker.join(timeout=2)
        if hasattr(server,'game_live_hub'):server.game_live_hub.stop.set();server.game_live_hub.worker.join(timeout=2)
        server.server_close()
        server.game_reads.close()
        server.game_writes.close()

if __name__ == "__main__":
    main()
