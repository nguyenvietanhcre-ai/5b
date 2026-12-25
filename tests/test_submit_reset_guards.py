"""Recovery preserves submissions; explicit logout and profile guards still apply."""
import secrets,unittest
from unittest.mock import patch
import test_reset_owned_exam_read as fixtures
from backend import platform_api as api,practice_submission as submit,mail_delivery as mail
from test_family_referrals_v4 import FamilyClient
from test_google_password_onboarding import CapturingTransport
from test_platform_api import Client


class SubmitResetGuardsTests(unittest.TestCase):
    setUp=fixtures.ResetOwnedExamReadTests.setUp

    def prepare(self):
        self.client.headers['X-CSRF-Token']=self.client.csrf
        return submit.prepare(self.client,int(self.exam['id']),{})

    def state(self):
        with api.connect(self.path)as db:
            row=db.execute('SELECT id,status,submitted_at,earned_points,total_points FROM exam_attempts WHERE exam_id=?',(self.exam['id'],)).fetchone()
            return tuple(row),db.execute('SELECT count(*)FROM exam_answers WHERE attempt_id=?',(row['id'],)).fetchone()[0]

    def resetter(self):
        with api.connect(self.path,True)as db:
            mail.enqueue_reset(db,db.execute('SELECT *FROM family_accounts WHERE id=?',(self.family_id,)).fetchone())
        transport=CapturingTransport();self.assertTrue(mail.run_once(self.path,transport=transport))
        self.assertEqual(len(transport.sent),1)
        token=transport.sent[0]['text'].split('#token=')[1]
        recovery=FamilyClient(self.server)
        def reset():
            recovery.call('password/reset/confirm',{'token':token,'newPassword':'owned-reset-new-password','confirmPassword':'owned-reset-new-password'})
            return recovery
        return reset

    def child(self,parent):
        state=parent.call('select',{'childId':self.session['student_id']})
        client=Client(self.server);client.headers['Cookie']=parent.headers['Cookie']
        client.headers['X-Family-Context']=state['context'];client.csrf=state['csrf']
        return client

    def test_real_password_reset_between_prepare_and_commit_keeps_child_writer(self):
        owner=self.prepare();recovery=self.resetter()()
        submit.commit(self.client,int(self.exam['id']),owner,{})
        self.assertEqual(self.state()[0][1],'submitted');self.assertEqual(self.state()[1],3)
        fresh=self.child(recovery)
        shown=fresh.call('exams/'+self.exam['id'])['exam']
        self.assertEqual(shown['id'],self.exam['id']);self.assertIn('submittedAt',shown)

    def test_real_password_reset_during_render_keeps_commit_and_child_response(self):
        owner=self.prepare();submit.commit(self.client,int(self.exam['id']),owner,{})
        before=self.state();reset=self.resetter();real_view=api.exam_view;recovery=[]
        def render_then_reset(*args,**kwargs):
            result=real_view(*args,**kwargs);recovery.append(reset());return result
        with patch.object(api,'exam_view',side_effect=render_then_reset):
            shown=submit.render(self.client,owner,int(self.exam['id']))[0]['exam']
        self.assertEqual(shown['id'],self.exam['id']);self.assertEqual(self.state(),before)
        fresh=self.child(recovery[0]);shown=fresh.call('exams/'+self.exam['id'])['exam']
        replay=fresh.call('exams/'+self.exam['id']+'/submit',{})['exam']
        self.assertEqual(replay['submittedAt'],shown['submittedAt']);self.assertEqual(self.state(),before);self.assertEqual(before[1],3)

    def test_explicit_logout_all_between_prepare_and_commit_still_blocks_writer(self):
        owner=self.prepare();parent=self.resetter()()
        parent.call('devices/logout-all',{})
        with self.assertRaises(api.APIError)as denied:submit.commit(self.client,int(self.exam['id']),owner,{})
        self.assertIn(denied.exception.status,(401,403));self.assertEqual(self.state()[0][1],'in_progress');self.assertEqual(self.state()[1],0)

    def test_other_device_profile_selection_does_not_steal_first_device_exam(self):
        owner=self.prepare();other=FamilyClient(self.server)
        other.call('login',{'email':self.email,'password':'owned-reset-old-password'})
        other.call('parent/unlock',{'password':'owned-reset-old-password'})
        added=other.call('children/add',{'name':'Con QA khác','age':10,'requestKey':secrets.token_hex(16)})
        other_state=other.call('select',{'childId':added['addedChildId']})
        stranger=Client(self.server);stranger.headers['Cookie']=other.headers['Cookie']
        stranger.headers['X-Family-Context']=other_state['context'];stranger.csrf=other_state['csrf']
        stranger.headers['X-CSRF-Token']=stranger.csrf
        with self.assertRaises(api.APIError)as denied:submit.commit(stranger,int(self.exam['id']),owner,{})
        self.assertIn(denied.exception.status,(403,404));self.assertEqual(self.state()[1],0)
        submit.commit(self.client,int(self.exam['id']),owner,{})
        self.assertEqual(self.state()[0][1],'submitted');self.assertEqual(self.state()[1],3)


if __name__=='__main__':unittest.main()
