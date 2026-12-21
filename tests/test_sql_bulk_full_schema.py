"""Synthetic full migration schema parity, including account revision triggers."""
import sqlite3,unittest
from backend import platform_api as api,boss_core,boss_rewards_batch
import test_boss_shared_decks as fixtures
from test_sql_bulk_f14 import rows


class FullSchemaRewardTests(unittest.TestCase):
    def test_full_schema_all_cells_and_schema_match_legacy_at_cap_and_partial_ledger(self):
        fixture=fixtures.SharedDeckApiTests('test_get_state_never_builds_bank_or_writes');fixture.setUp();self.addCleanup(fixture.doCleanups)
        for client in fixture.clients:fixture.join(client,1)
        with api.connect(fixture.path)as db:
            event=db.execute('SELECT event_id FROM boss_members LIMIT 1').fetchone()[0]
        for xp,partial in [(0,False),(999999990,False),(1000000000,False),(0,True)]:
            first=sqlite3.connect(':memory:');second=sqlite3.connect(':memory:')
            self.addCleanup(first.close);self.addCleanup(second.close)
            for db in (first,):
                with sqlite3.connect(fixture.path)as source:source.backup(db)
                db.row_factory=sqlite3.Row;db.execute('PRAGMA foreign_keys=ON')
                sid=db.execute('SELECT student_id FROM boss_members WHERE event_id=? ORDER BY student_id LIMIT 1',(event,)).fetchone()[0]
                db.execute("UPDATE boss_events SET status='defeated',hp=0,final_student=?,settled=0 WHERE id=?",(sid,event))
                db.execute('UPDATE boss_members SET submitted=2,correct=1,answer_seconds=10 WHERE event_id=?',(event,))
                db.execute('UPDATE student_companions SET xp=?',(xp,))
                if partial:db.execute("INSERT INTO boss_rewards VALUES(?,?,'participation',4)",(event,sid))
                db.commit()
            first.backup(second);second.row_factory=sqlite3.Row;second.execute('PRAGMA foreign_keys=ON')
            self.assertEqual(rows(first),rows(second),'Fixture must be cloned after random revision tokens are prepared')
            with self.subTest(xp=xp,partial=partial):
                with first:a=boss_core._settle_legacy(first,event,fixture.now+3600)
                with second:b=boss_rewards_batch.settle(second,event,fixture.now+3600)
                self.assertEqual(a,b)
                left,right=rows(first),rows(second)
                self.assertEqual(set(left),set(right))
                for name in left:self.assertEqual(left[name],right[name],name)
                self.assertEqual(first.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name').fetchall(),
                                 second.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name').fetchall())
                self.assertEqual(second.execute('PRAGMA foreign_key_check').fetchall(),[])


if __name__=='__main__':unittest.main()
