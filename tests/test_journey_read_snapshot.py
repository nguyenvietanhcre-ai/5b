import unittest
from unittest.mock import patch
import test_family_child_limit as fixtures
from backend import platform_api as api,family_accounts as family,student_skill_summary as summaries


class JourneyReadSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.FamilyChildLimitTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.add(1);self.f.unlock();self.client=self.f.client
        with api.connect(self.f.path,True)as db:
            row=family._row(self.client,db);child=family._children(db,row)[0];self.sid=child['student_id'];self.grade=family.child_grade(child)
            summaries.refresh(db,self.sid,self.grade)
        self.path='children/learning-journey?childId='+str(self.sid)
    def test_stable_map_matches_projection_without_writer_or_source_history(self):
        with api.connect(self.f.path,True)as db:expected=summaries.read(self.client,db,self.sid,self.grade)
        from contextlib import contextmanager
        original=api.connect;writers=[];sql=[]
        @contextmanager
        def observe(path,write=False):
            writers.append(write)
            with original(path,write)as db:
                db.set_trace_callback(sql.append)
                try:yield db
                finally:db.set_trace_callback(None)
        with patch.object(api,'connect',observe):actual=self.client.call(self.path)
        self.assertEqual(actual,expected);self.assertNotIn(True,writers)
        self.assertFalse(any(s.upper().lstrip().startswith(('INSERT','UPDATE','DELETE','BEGIN IMMEDIATE'))for s in sql))
        self.assertFalse(any('FROM exam_answers'in s or'FROM exam_items'in s for s in sql))
    def test_dirty_projection_uses_authoritative_refresh_and_revocation_is_live(self):
        with api.connect(self.f.path,True)as db:db.execute("INSERT OR IGNORE INTO student_journey_dirty VALUES(?,'skill','test')",(self.sid,))
        self.assertIn('skills',self.client.call(self.path))
        original=summaries.cached_read
        def revoke(db,sid,grade):
            result=original(db,sid,grade)
            with api.connect(self.f.path,True)as writer:writer.execute('UPDATE family_devices SET revoked_at=?',(api.stamp(),))
            return result
        with patch.object(summaries,'cached_read',side_effect=revoke),self.assertRaises(api.APIError)as error:self.client.call(self.path)
        self.assertEqual(error.exception.status,401)
