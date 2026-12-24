"""Tenant-local structural preservation for the legacy SQL-only release."""
from release_audit import TABLE,canonical,quote,valid_id,get
DERIVED_COLUMNS={}
DERIVED={'group_game_results_v1','group_game_result_work_v1'}
DERIVED_ADDITIONS=set()
RETIRED_EMPTY=set()
ALLOWED_OBJECTS={
 'group_game_results_v1','group_game_results_owner_v1','group_game_result_work_v1',
 'group_results_before_insert_v1','group_results_before_update_v1',
 'group_results_after_insert_v1','group_results_after_update_v1','group_results_after_delete_v1',
 'legacy_school_history_owner_page_v1','legacy_class_assignments_session_v1'}

def exists(database,name):
    return bool(list(database.storage.sql.exec("SELECT 1 FROM sqlite_master WHERE type='table'AND name=?",name)))

def source_proof_complete(database,release_id):
    # This protocol hashes full source BLOB bytes in the ordinary row audit.
    return False

def schema(database):
    return {r['type']+':'+r['name']:{'table':r['tbl_name'],'sql':r['sql']}
            for r in database.storage.sql.exec("SELECT type,name,tbl_name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type,name")
            if r['name']!=TABLE and not r['name'].startswith(('_cf_','__cf_'))}

def compare_schema(database,before):
    current=schema(database);bad={}
    for name,value in before.items():
        if current.get(name)!=value:bad['schema:'+name]='existing SQL object changed or missing'
    for name in current.keys()-before.keys():
        if name.split(':',1)[1]not in ALLOWED_OBJECTS:bad['schema:'+name]='unexpected added SQL object'
    return bad
