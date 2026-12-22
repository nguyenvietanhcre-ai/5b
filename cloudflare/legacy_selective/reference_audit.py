import hashlib,json,re
from backend.platform_api import APIError
TABLE="release_audit_baselines"
def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')

def quote(value):
    return '"' + value.replace('"', '""') + '"'

def valid_id(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{40}', value):
        raise APIError('Release identity is invalid.', 409)
    return value

def get(database, release_id):
    if not list(database.storage.sql.exec("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", TABLE)):
        return None
    values = list(database.storage.sql.exec('SELECT baseline_json,is_open FROM ' + TABLE + ' WHERE release_id=?', valid_id(release_id)))
    return values[0] if values else None
