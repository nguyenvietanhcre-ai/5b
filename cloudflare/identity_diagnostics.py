"""Operator-only, read-only identity check; return counts/digest, never rows."""
import hashlib
from backend import platform_api as api
from backend.cdnc_bank import candidate_metadata
from backend.learning_identity import keys_many
from backend.read_memo import ReadMemo

def check(database):
    with api.connect(database)as db:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        source=ReadMemo(db)
        ids=[r['versionId']for r in candidate_metadata(source,5,all_variants=True)]
        identities=keys_many(source,ids)
        digest=hashlib.sha256(api.packed({str(k):sorted(v)for k,v in identities.items()}).encode()).hexdigest()
    return {'checkedVersions':len(identities),'sha256':digest,'accountRowsDownloaded':False,'sourceBytesDownloaded':False}
