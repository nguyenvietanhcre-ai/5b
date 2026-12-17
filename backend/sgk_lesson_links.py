"""Explicit content-pinned lesson links, separate from game/week and question revisions."""
import json
from pathlib import Path
from functools import lru_cache
from . import sgk_free_bank as bank
from .sgk_lesson_supplements import versions as supplement_versions

@lru_cache(maxsize=1)
def links():
    path=Path(__file__).with_name('sgk-lesson-links-v1.json')
    return json.loads(path.read_text(encoding='utf-8'))['lessons'] if path.exists() else {}

def versions(db,grade,lesson):
    result={r['version_id']for r in bank.rows(db,grade,lesson=lesson)if lesson in json.loads(r['metadata_json']).get('lessonKeys',[])}
    entry=links().get(lesson)
    if entry and entry['grade']==grade:
        from .question_source_batch import SourceBatch
        source=SourceBatch(db,[pin['versionId']for pin in entry['questions']])if getattr(db,'in_transaction',False)else db
        for pin in entry['questions']:
            row=bank.info(source,pin['versionId'])
            if row and row['content_key']==pin['contentKey'] and row['pin_sha256']==pin['pinSha256'] and bank.allowed(source,pin['versionId'],purpose='self-study'):result.add(pin['versionId'])
    result.update(supplement_versions(db,grade,lesson))
    return sorted(result)
