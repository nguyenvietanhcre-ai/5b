import unittest
from contextlib import contextmanager
from unittest.mock import patch
from backend import platform_api as api,practice_bootstrap as bootstrap
import test_family_child_limit as fixtures

class PlanBootstrapSessionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.FamilyChildLimitTests('test_first_three_allowed_fourth_rejected_without_orphan_rows')
        self.addCleanup(self.f.doCleanups);self.f.setUp();self.f.add(1);self.f.unlock()
        with api.connect(self.f.path)as db:self.sid=db.execute('SELECT student_id FROM family_children WHERE family_id=?',(self.f.fid,)).fetchone()[0]
        self.f.client.call('parent/select',{'childId':self.sid})
    def load(self,view='plans',context=None):
        c=self.f.client;c.path='/api/v1/page-bootstrap?view='+view;c.command='GET'
        c.headers.pop('X-Family-Context',None)
        if context is not None:c.headers['X-Family-Context']=context
        return bootstrap.page_bootstrap(c)[0]
    def test_parent_initial_navigation_without_context_keeps_session_and_selected_child(self):
        result=self.load();self.assertTrue(result['family']['authenticated'])
        self.assertEqual(result['family']['activeProfile']['type'],'parent')
        self.assertEqual(result['family']['selectedChildId'],self.sid)
        self.assertTrue(result['snapshot']['authenticated']);self.assertIn(result['snapshot']['account']['membership'],('Free','VIP','VIP+','SVip'))
        self.assertIsNone(result['practice'])
        self.assertNotIn('initialReads',result)
    def test_child_initial_navigation_without_context_keeps_selected_profile(self):
        self.f.client.call('select',{'childId':self.sid})
        result=self.load();self.assertEqual(result['family']['activeProfile']['type'],'child')
        self.assertTrue(result['snapshot']['authenticated']);self.assertIn(result['snapshot']['account']['membership'],('Free','VIP','VIP+','SVip'))
    def test_parent_must_unlock_again_when_password_verification_is_lost(self):
        with api.connect(self.f.path,True)as db:db.execute('UPDATE family_devices SET parent_password_verified=0 WHERE family_id=?',(self.f.fid,))
        result=self.load();self.assertTrue(result['family']['authenticated']);self.assertTrue(result['family']['parentLocked']);self.assertIsNone(result['snapshot']['account'])
    def test_foreign_child_query_is_not_an_authority(self):
        self.f.client.path='/api/v1/page-bootstrap?view=plans&childId=999999';self.f.client.command='GET'
        with self.assertRaises(api.APIError):bootstrap.page_bootstrap(self.f.client)
    def test_plan_display_has_no_writes_or_unrelated_learning_reads(self):
        real=api.connect;queries=[]
        @contextmanager
        def observe(*args,**kwargs):
            with real(*args,**kwargs)as db:
                db.set_trace_callback(queries.append)
                try:yield db
                finally:db.set_trace_callback(None)
        with patch.object(api,'connect',observe),patch.object(bootstrap,'_common_reads',side_effect=AssertionError('Other-page notices not needed for plans')):
            self.load()
        self.assertFalse(any(q.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','BEGIN IMMEDIATE'))for q in queries))
    def test_explicit_stale_context_is_rejected(self):
        with self.assertRaises(api.APIError)as e:self.load(context='stale-context')
        self.assertEqual(e.exception.status,403)
    def test_parent_identity_cannot_bootstrap_child_learning_views(self):
        result=self.load('profile');self.assertTrue(result['family']['authenticated'])
        self.assertTrue(result['snapshot']['familyParent']);self.assertIsNone(result['snapshot']['account'])
    def test_missing_selection_keeps_parent_and_picker_without_child_account(self):
        with api.connect(self.f.path,True)as db:db.execute('UPDATE family_devices SET selected_student_id=NULL WHERE family_id=?',(self.f.fid,))
        result=self.load();self.assertTrue(result['family']['authenticated']);self.assertTrue(result['snapshot']['familyParent']);self.assertIsNone(result['snapshot']['account'])
    def test_revocation_during_display_is_rejected(self):
        real=bootstrap.reader;count=0
        @contextmanager
        def reader(*args,**kwargs):
            nonlocal count
            with real(*args,**kwargs)as db:yield db
            count+=1
            if count==1:
                with api.connect(self.f.path,True)as db:db.execute('UPDATE family_devices SET revoked_at=?WHERE family_id=?',(api.stamp(),self.f.fid))
        with patch.object(bootstrap,'reader',reader):
            with self.assertRaises(api.APIError)as e:self.load()
        self.assertEqual(e.exception.status,403)

if __name__=='__main__':unittest.main(verbosity=2)
