"""Owned companions for visual/persistence tests, separate from unlock policy tests."""
from backend import platform_api as api
def own_all(client):
 state=client.call('session')
 with api.connect(client.server.database_path,True) as db:
  sid=db.execute('SELECT id FROM students WHERE account_id=?',(state['account']['id'],)).fetchone()[0]
  db.execute("INSERT OR IGNORE INTO mascot_unlocks_v2 SELECT ?,id,?,'test-visual-fixture' FROM mascots",(sid,api.stamp()))
