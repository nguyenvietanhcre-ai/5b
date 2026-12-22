"""Authenticated, fixed-identity SQL cutover controls; never a data importer."""
from backend.platform_api import APIError
from sqlite_storage import Connection
import legacy_sql_bounded_audit as audit
import legacy_sql_game_release as games

def dispatch(database,release_id,body):
    audit.audit.valid_id(release_id)
    if not isinstance(body,dict)or set(body)!={'releaseId','action'}or body['releaseId']!=release_id:
        raise APIError('SQL release identity mismatch.',409)
    action=body['action']
    current=audit.audit.get(database,release_id)
    if current and current['is_open']:
        if action=='open':return {'alreadyOpen':True,'accountRowsDownloaded':False}
        raise APIError('SQL release is already open; start a new locked release.',409)
    if action=='baseline':return audit.begin(database,release_id)
    if action=='migrate':
        audit.require_complete(database,release_id)
        database.initialize()
        return {'migrated':True,'accountRowsDownloaded':False}
    if action=='audit-original':return audit.compare(database,release_id)
    if action=='prepare-games':return games.prepare(database,release_id)
    if action=='audit-games':return audit.compare(database,release_id,scope='games-v1')
    if action=='activate-games':return games.activate(database,release_id)
    if action=='disable-games':
        from backend import group_game_results as facts
        def disable():
            db=Connection(database)
            if not facts.available(db):return {'present':False,'sourceChanged':False}
            return facts.disable(db)
        return database.transaction(disable).get('result')
    if action=='open':return audit.finalize(database,release_id)
    raise APIError('Unknown SQL release action.',404)
