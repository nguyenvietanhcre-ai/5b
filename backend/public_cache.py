"""Public-only cache policy. Never stores principals, cookies or learner payloads."""
import functools
import secrets
import threading

CONTROL_PATH = '/api/public-cache/state'
PUBLIC_API_PATHS = frozenset(('/api/website/legal',))
PUBLIC_CONTROL = 'public, max-age=0, s-maxage=3600, stale-while-revalidate=86400'


class Control:
    """A cold owner gets a new version, so old edge entries cannot survive restart."""
    def __init__(self):
        self.lock = threading.RLock()
        self.invalidate()

    def invalidate(self):
        with self.lock:
            self.version = secrets.token_hex(20)
            self.open_version = None


_creation_lock = threading.RLock()


def owner_control(owner):
    with _creation_lock:
        if not hasattr(owner, '_public_cache_control'):
            owner._public_cache_control = Control()
        return owner._public_cache_control


def invalidates(method, path):
    return method in ('POST', 'PUT', 'PATCH', 'DELETE') and path.startswith(
        ('/api/staff/', '/api/website/admin/', '/__ops/'))


def invalidates_request(callback):
    @functools.wraps(callback)
    def call(handler, *args, **kwargs):
        from urllib.parse import urlsplit
        control = owner_control(handler.server) if invalidates(handler.command, urlsplit(handler.path).path) else None
        try:
            return callback(handler, *args, **kwargs)
        finally:
            if control and 200 <= getattr(handler, '_public_cache_last_status', 500) < 400:
                control.invalidate()
    return call


def response_headers(request_headers, path, status):
    """Opt in only for a reviewed public response without credentials/query input."""
    if path not in PUBLIC_API_PATHS or status != 200:
        return {}
    if any(request_headers.get(name) for name in ('Cookie', 'Authorization', 'X-Family-Context', 'X-CSRF-Token')):
        return {}
    return {'Cache-Control': PUBLIC_CONTROL, 'X-5BMath-Public-Cache': '1'}
