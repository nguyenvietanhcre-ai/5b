"""One canonical, bounded metadata lookup for retained question versions.

Editorial tags take precedence over derived CĐNC semantics. No payload or
permission result is shared across connections or retained after a transaction.
"""
import json
from . import platform_api as api


def tags(db, sources):
    keys=sorted(set(sources)); result={}
    if not keys:return result
    packed=api.packed(keys)
    for row in db.execute('SELECT t.* FROM learning_question_tags t JOIN json_each(?) k ON t.source_key=k.value',(packed,)):
        result[row['source_key']]=dict(row)
    ids=[int(k[8:]) for k in keys if k not in result and k.startswith('version:') and k[8:].isdigit()]
    if ids:
        from .cdnc_semantics import native
        for row in db.execute("SELECT c.version_id,c.source_question_id,c.sub_topic_code,c.practice_level,json_extract(c.raw_json,'$.stem_markdown') stem FROM cdnc_question_versions_v1 c JOIN json_each(?) k ON c.version_id=k.value",(api.packed(ids),)):
            value=native(row['sub_topic_code'],row['stem']or'')
            result['version:'+str(row['version_id'])]={'canonical_key':'cdnc-core:'+row['source_question_id'],
                'skills_json':json.dumps(sorted(value['skills'])),'equivalence_key':'',
                'difficulty':row['practice_level'],'visual_json':None}
    for key in keys:
        result.setdefault(key,{'skills_json':'[]','equivalence_key':'','difficulty':'','visual_json':None})
    return result


class Batch:
    def __init__(self,db,sources=()):
        self.db=db
        self.journey_tags=tags(db,sources)
        self.journey_skill_titles={r['id']:r['title'] for r in db.execute('SELECT id,title FROM learning_skills')}

    def __getattr__(self,name):return getattr(self.db,name)

    def add(self,sources):
        self.journey_tags.update(tags(self.db,set(sources)-self.journey_tags.keys()))
        return self
