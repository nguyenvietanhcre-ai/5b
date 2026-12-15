import sqlite3
import unittest
from backend.game_claims import sync_duel


class GameClaimSyncTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.addCleanup(self.db.close)
        self.db.executescript('''
        CREATE TABLE game_claims(student_id,claim_id,game,play_mode,room_id);
        CREATE TABLE game_claim_requests(student_id,claim_id,status);
        CREATE TABLE arena_members(room_id,student_id,duel_id);
        CREATE TABLE duels(id,status);
        ''')

    def claim(self,sid,game='duel',mode='human'):
        self.db.execute('INSERT INTO game_claims VALUES(?,?,?,?,?)',(sid,str(sid),game,mode,'r'+str(sid)))
        self.db.execute('INSERT INTO game_claim_requests VALUES(?,?,?)',(sid,str(sid),'active'))

    def member(self,sid,status,owner=None):
        self.db.execute('INSERT INTO duels VALUES(?,?)',(sid,status))
        self.db.execute('INSERT INTO arena_members VALUES(?,?,?)',('r'+str(sid),sid if owner is None else owner,sid))

    def test_batch_sync_preserves_live_claims_and_closes_only_terminal_or_unowned(self):
        for sid in range(1,6):self.claim(sid)
        self.member(1,'waiting');self.member(2,'active');self.member(3,'completed');self.member(4,'active',owner=99)
        self.claim(6,mode='bot');self.claim(7,game='boss')
        sync_duel(self.db,None)
        self.assertEqual([r[0] for r in self.db.execute('SELECT student_id FROM game_claims ORDER BY student_id')],[1,2,6,7])
        self.assertEqual([r[0] for r in self.db.execute("SELECT student_id FROM game_claim_requests WHERE status='finished' ORDER BY student_id")],[3,4,5])

    def test_live_cohort_uses_one_query_without_progress_writes(self):
        for sid in range(100):self.claim(sid);self.member(sid,'active')
        statements=[];self.db.set_trace_callback(statements.append);sync_duel(self.db,None)
        self.assertEqual(len(statements),1)
        self.assertTrue(statements[0].startswith('SELECT'))
