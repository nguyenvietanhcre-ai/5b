import json,sqlite3,threading,unittest
from types import SimpleNamespace
from backend import learning_identity as identity,platform_api as api

class CloudSQLBindLimitTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER,100)
    def test_large_identity_set_keeps_all_source_and_canonical_keys_under_cloud_limit(self):
        self.db.executescript('CREATE TABLE question_versions(id INTEGER PRIMARY KEY,question_id INTEGER,prompt_json TEXT,grading_rule_json TEXT);CREATE TABLE learning_question_tags(source_key TEXT PRIMARY KEY,canonical_key TEXT);CREATE TABLE cdnc_question_versions_v1(version_id INTEGER PRIMARY KEY,source_question_id TEXT);')
        for n in range(1,212):
            self.db.execute('INSERT INTO question_versions VALUES(?,?,?,?)',(n,n,json.dumps([{'text':str(n)}]),json.dumps({'mathIdentity':{'n':n}})))
            self.db.execute('INSERT INTO learning_question_tags VALUES(?,?)',('version:'+str(n),'key-'+str(n)))
            self.db.execute('INSERT INTO cdnc_question_versions_v1 VALUES(?,?)',(n,'source-'+str(n)))
        result=identity.keys_many(self.db,list(range(211,0,-1))+[1,2,9999])
        self.assertEqual(set(result),set(range(1,212)))
        for n,keys in result.items():
            self.assertEqual(len(keys),5)
            self.assertIn('canonical:key-'+str(n),keys);self.assertIn('cdnc-source:source-'+str(n),keys)
            self.assertIn('question:'+str(n),keys);self.assertIn('core:'+identity.digest({'n':n}),keys)
    def test_many_committed_rooms_are_all_pruned_under_cloud_limit(self):
        self.db.execute('CREATE TABLE arena_members(room_id TEXT,result_json TEXT)')
        rooms={str(n):{'id':str(n),'code':str(n),'status':'finished'}for n in range(211)}
        self.db.executemany('INSERT INTO arena_members VALUES(?,?)',[(n,'{}')for n in rooms])
        arena=SimpleNamespace(lock=threading.RLock(),rooms=rooms,retired={})
        api._prune_committed_arena(self.db,arena)
        self.assertEqual(arena.rooms,{})
