"""Display metadata only. Never count, pin-check, filter seen questions or match papers."""
import json,hashlib
from . import platform_api as api
SCHOOL_TAG=('school-display',2)


def display_tag(grade):
    from .practice_topics import groups
    revision=hashlib.sha256(api.packed([SCHOOL_TAG,groups(grade)]).encode()).hexdigest()
    return ('practice-display',grade,revision)

def schools(db):
    from .practice_inventory_cache import get
    return get(db,SCHOOL_TAG,lambda:_schools(db))

def _schools(db):
    values={}
    for school,name,year,kind in db.execute("SELECT json_extract(payload_json,'$.school'),CASE WHEN json_type(payload_json,'$.schoolName') IS NULL THEN json_extract(payload_json,'$.school') ELSE json_extract(payload_json,'$.schoolName') END,json_extract(payload_json,'$.year'),json_extract(payload_json,'$.kind') FROM school_paper_versions p WHERE revision=(SELECT max(revision)FROM school_paper_versions WHERE paper_key=p.paper_key) ORDER BY paper_key"):
        entry=values.setdefault(school,{'id':school,'name':name,'years':[]})
        if kind=='official'and year not in entry['years']:entry['years'].append(year)
    for entry in values.values():entry['years'].sort(reverse=True)
    from .practice_schools import project
    return project(list(values.values()))

def display(db,grade):
    """Source-only options; persist this projection before serving learners."""
    from .practice_topics import groups
    topics={}
    for table in ('sgk_free_questions','sgk_editorial_versions'):
        for key,title in db.execute('SELECT DISTINCT topic_key,json_extract(metadata_json,\'$.topicTitle\') FROM '+table+' WHERE grade=? ORDER BY topic_key',(grade,)):
            topics[key]={'id':key,'title':title or key}
    return {'validation':'on-action','sgk':{'grade':grade,'free':True,'responseMode':'choice','topics':list(topics.values())},'advancedTopics':[{'id':'group:'+g['code'],'title':g['title']}for g in groups(grade)],'schools':schools(db)}


def catalogue(db,session,*,reconcile=False):
    from .member_entitlements import snapshot
    from .practice_inventory_cache import get
    grade=api.grade_for_student(db,session['student_id'],session['birth_year']);values=snapshot(db,session['student_id'],reconcile=reconcile)
    from . import signup_trials
    values.update(signup_trials.inventory(db,session['student_id'],grade)if values.get('signupTrial')else get(db,display_tag(grade),lambda:display(db,grade)))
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
