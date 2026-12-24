"""Explicit small beacon envelope; regular API CSRF rules remain unchanged."""
import re
from . import platform_api as api
ROUTE=re.compile(r'/api/v1/(?:exams/[0-9]+|school-exams/attempts/[a-f0-9]{32})/scratch/beacon')
def normalize(handler,method,path,body):
    if not ROUTE.fullmatch(path):return path,body
    if method!='POST' or not api.same_origin(handler) or not handler.headers.get('Origin'):
        raise api.APIError('Phiên lưu nháp chưa hợp lệ.',403)
    if not isinstance(body,dict) or set(body)!={'csrf','context','payload'}:
        raise api.APIError('Gói lưu nháp chưa hợp lệ.',400)
    if any(not isinstance(body[k],str) or len(body[k])>512 or '\r' in body[k] or '\n' in body[k] for k in ('csrf','context')) or not body['csrf'] or not isinstance(body['payload'],dict):
        raise api.APIError('Phiên lưu nháp chưa hợp lệ.',403)
    for name,key in [('X-CSRF-Token','csrf'),('X-Family-Context','context')]:
        old=handler.headers.get(name)
        if old and old!=body[key]:raise api.APIError('Phiên lưu nháp đã đổi.',403)
        if old:del handler.headers[name]
        handler.headers[name]=body[key]
    return path[:-7],body['payload']
