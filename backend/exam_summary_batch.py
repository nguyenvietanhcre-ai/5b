"""Exact legacy summary payloads with one owned set of source reads.

Only the caller's selected attempts enter this request-local batch. Ownership
and debit/retake authorization continue to be checked by their writer routes.
"""
import json
from . import platform_api as api

class SummaryBatch:
    def __init__(self,db,attempts,history):
        from .schema_capabilities import schema_probe
        from .question_feedback import exclusions
        from .free_vip_pilot import version_allowed
        submitted=[a for a in attempts if a['status']=='submitted']
        self.history=history;self.lineage={}
        if not submitted:return
        identities=json.dumps(sorted({a['exam_id']for a in submitted}))
        retakes=bool(schema_probe(db,'study_retakes','table').fetchone())
        root='coalesce(s.root_exam_id,e.id)'if retakes else'e.id'
        metadata={r['id']:r for r in db.execute('SELECT e.id,e.owner_student_id,e.form_id,e.status,'+root+' root_id,r.status root_status FROM exams e '+('LEFT JOIN study_retakes s ON s.exam_id=e.id 'if retakes else'')+'LEFT JOIN exams r ON r.id='+root+' WHERE e.id IN(SELECT value FROM json_each(?))',(identities,))}
        eligible={a['exam_id']for a in submitted if(a['exam_id']in metadata and metadata[a['exam_id']]['owner_student_id']==a['student_id']and metadata[a['exam_id']]['form_id']is None and metadata[a['exam_id']]['status']=='published'and metadata[a['exam_id']]['root_status']=='published')}
        versions={};allowed={}
        if eligible:
            for r in db.execute('SELECT i.exam_id,v.id,v.status,v.question_id FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id IN(SELECT value FROM json_each(?))',(json.dumps(sorted(eligible)),)):versions.setdefault(r['exam_id'],[]).append(r)
            withdrawn,cores=exclusions(db)
            drafts={r['id']for rows in versions.values()for r in rows if r['status']=='draft'}
            source=db
            if drafts and db.in_transaction:
                from .question_source_batch import SourceBatch
                source=SourceBatch(db,drafts)
            for rows in versions.values():
                for row in rows:
                    key=(row['id'],row['status'])
                    if key not in allowed:allowed[key]=row['id']not in withdrawn and row['question_id']not in cores and version_allowed(source,row['id'],row['status'])
        for attempt in submitted:
            eid=attempt['exam_id'];meta=metadata.get(eid);items=versions.get(eid,[])
            self.lineage[eid]={'rootExamId':str(meta['root_id']if meta else eid),'canRetake':eid in eligible and bool(items)and all(allowed[(r['id'],r['status'])]for r in items)}

    def view(self,attempt):
        eid=attempt['exam_id']
        return {'id':str(eid),'code':attempt['exam_code'],'title':attempt['title'],'grade':attempt['grade_level'],
                'submittedAt':attempt['submitted_at'],'score':api.practice_score(attempt['earned_points'],attempt['total_points']),
                'questions':[],**self.lineage[eid],**self.history.get(str(eid),{})}
