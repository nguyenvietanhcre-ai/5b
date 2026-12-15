"""Display metadata only. Never count, pin-check, filter seen questions or match papers."""
import json
from . import platform_api as api

def schools(db):
    values={}
    for row in db.execute('SELECT payload_json FROM school_paper_versions p WHERE revision=(SELECT max(revision)FROM school_paper_versions WHERE paper_key=p.paper_key) ORDER BY paper_key'):
        meta=json.loads(row['payload_json']);school=meta['school'];year=meta.get('year');entry=values.setdefault(school,{'id':school,'name':meta.get('schoolName',school),'years':[]})
        if meta['kind']=='official'and year not in entry['years']:entry['years'].append(year)
    for entry in values.values():entry['years'].sort(reverse=True)
    from .practice_schools import project
    return project(list(values.values()))

def catalogue(db,session,*,reconcile=False):
    from .member_entitlements import snapshot
    from .practice_topics import groups
    grade=api.grade_for_student(db,session['student_id'],session['birth_year']);values=snapshot(db,session['student_id'],reconcile=reconcile)
    topics={}
    for table in ('sgk_free_questions','sgk_editorial_versions'):
        for key,title in db.execute('SELECT DISTINCT topic_key,json_extract(metadata_json,\'$.topicTitle\') FROM '+table+' WHERE grade=? ORDER BY topic_key',(grade,)):
            topics[key]={'id':key,'title':title or key}
    values.update({'validation':'on-action','sgk':{'grade':grade,'free':True,'responseMode':'choice','topics':list(topics.values())},'advancedTopics':[{'id':'group:'+g['code'],'title':g['title']}for g in groups(grade)],'schools':schools(db)})
    return values

def school_view(handler):
    from .practice_bootstrap import reader,principal
    with reader(handler)as db:
        _,session=principal(handler,db)
        if not session:raise api.APIError('Em hãy đăng nhập để tiếp tục.',401)
        from .system_settings import require_feature
        require_feature(db,'practice_open')
        history=[{'id':r[0],'title':r[1],'submitted':bool(r[2])}for r in db.execute("SELECT id,json_extract(snapshot,'$.title'),submitted_at FROM school_exam_attempts WHERE student_id=?ORDER BY created_at DESC,id DESC LIMIT 30",(session['student_id'],))]
        from .school_exams import D
        return {'schools':schools(db),'history':history,'profile':json.loads((D/'profile.json').read_text(encoding='utf-8'))},200
