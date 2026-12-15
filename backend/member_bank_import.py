"""Attach reviewed five-level metadata to already published bank versions.

Usage: python -m backend.member_bank_import --database PATH --manifest PATH
Input is {"versions":[{"versionId":123,"level":4,"reviewedBy":"...","source":"..."}]}.
This tool does not publish drafts, relabel SGK Free, or create synthetic questions.
"""
import argparse
import json
from . import platform_api as api


def apply(db,manifest):
    if not isinstance(manifest,dict) or set(manifest)!={'versions'} or not isinstance(manifest['versions'],list) or not manifest['versions']:
        raise ValueError('Expected a nonempty versions manifest')
    seen=set()
    for item in manifest['versions']:
        if not isinstance(item,dict) or set(item)-{'versionId','level','reviewedBy','source','practiceLevel'} or not {'versionId','level','reviewedBy','source'}<=set(item):
            raise ValueError('Invalid metadata fields')
        vid=item['versionId'];level=item['level']
        if type(vid) is not int or vid<=0 or vid in seen or type(level) is not int or level not in range(1,6):
            raise ValueError('Invalid or duplicate version/level')
        practice=item.get('practiceLevel')
        if practice is not None and (not isinstance(practice,str) or practice not in ('+1','+2','+3','+3+') or level!=(4 if practice in ('+1','+2') else 5)):
            raise ValueError('Practice level must match the Nâng Cao/Tư Duy wallet')
        seen.add(vid)
        if any(not isinstance(item[k],str) or not item[k].strip() or len(item[k])>1000 for k in ('reviewedBy','source')):
            raise ValueError('A real reviewer and source are required')
        if not db.execute("SELECT 1 FROM question_versions WHERE id=? AND status='published'",(vid,)).fetchone():
            raise ValueError('Only already published versions can be connected')
        if db.execute('SELECT 1 FROM sgk_free_questions WHERE version_id=?',(vid,)).fetchone() or db.execute('SELECT 1 FROM sgk_editorial_versions WHERE version_id=?',(vid,)).fetchone():
            raise ValueError('SGK Free content cannot become a premium question')
        prior=db.execute('SELECT level,reviewed_by,source FROM member_bank_levels_v1 WHERE version_id=?',(vid,)).fetchone()
        if prior and tuple(prior)!=(level,item['reviewedBy'],item['source']):
            raise ValueError('Metadata is already pinned; create a new content version for revisions')
        previous_practice=db.execute('SELECT practice_level FROM member_bank_levels_v1 WHERE version_id=?',(vid,)).fetchone()
        if previous_practice and previous_practice[0] is not None and previous_practice[0]!=practice:raise ValueError('Practice level is pinned; create a new version')
        from .question_access import version,digest
        content_sha=digest(version(db,vid))
        previous=db.execute('SELECT content_sha256 FROM member_bank_levels_v1 WHERE version_id=?',(vid,)).fetchone()
        if previous and previous[0] and previous[0]!=content_sha:
            raise ValueError('Approved content changed; a new reviewed version is required')
        db.execute('INSERT INTO member_bank_levels_v1(version_id,level,approved,reviewed_by,source,content_sha256) VALUES(?,?,1,?,?,?) ON CONFLICT(version_id) DO UPDATE SET content_sha256=excluded.content_sha256',
                   (vid,level,item['reviewedBy'],item['source'],content_sha))
        if practice is not None:db.execute('UPDATE member_bank_levels_v1 SET practice_level=? WHERE version_id=?',(practice,vid))
    return {'connected':len(seen)}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--database',required=True);p.add_argument('--manifest',required=True);args=p.parse_args()
    with open(args.manifest,encoding='utf-8') as source:manifest=json.load(source)
    with api.connect(args.database,True) as db:print(json.dumps(apply(db,manifest)))
