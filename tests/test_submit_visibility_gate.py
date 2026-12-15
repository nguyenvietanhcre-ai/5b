"""Staged submit preserves the HTTP visibility gate at every trusted boundary."""
import json,sqlite3,unittest
from unittest.mock import patch
import test_practice_cursor as fixture
from backend import platform_api as api,practice_submission as submit
from backend.asgi_server import RequestHandler


class SubmitVisibilityGateTests(unittest.TestCase):
    setUp=fixture.PracticePersistenceTests.setUp

    def handler(self):
        self.client.headers['X-CSRF-Token']=self.client.csrf
        return self.client

    def hidden(self):
        with api.connect(self.path,True)as db:
            db.execute("INSERT INTO system_settings(name,value_json,updated_at)VALUES('website_visibility',?,?)ON CONFLICT(name)DO UPDATE SET value_json=excluded.value_json",(json.dumps({'hidden':True}),api.stamp()))

    def state(self):
        with api.connect(self.path)as db:
            row=db.execute('SELECT id,status,submitted_at FROM exam_attempts WHERE exam_id=?',(self.exam['id'],)).fetchone()
            return tuple(row),db.execute('SELECT count(*)FROM exam_answers WHERE attempt_id=?',(row['id'],)).fetchone()[0]

    def test_hidden_prepare_and_commit_match_existing_http_503(self):
        h=self.handler();eid=int(self.exam['id']);self.hidden();before=self.state()
        scope={'method':'POST','path':'/api/v1/exams/'+self.exam['id']+'/submit','headers':[(k.lower().encode(),v.encode())for k,v in h.headers.items()]}
        original=RequestHandler(h.server,scope,b'{}');self.assertTrue(original.visibility_gate());self.assertEqual(original.status,503)
        for fn in (lambda:submit.prepare(h,eid,{}),lambda:submit.commit(h,eid,body={})):
            with self.assertRaises(api.APIError)as denied:fn()
            self.assertEqual(denied.exception.status,503)
        self.assertEqual(self.state(),before)

    def test_hide_after_prepare_prevents_writer_even_with_valid_owner(self):
        h=self.handler();eid=int(self.exam['id']);owner=submit.prepare(h,eid,{});before=self.state();self.hidden()
        with self.assertRaises(api.APIError)as denied:submit.commit(h,eid,owner,{})
        self.assertEqual(denied.exception.status,503);self.assertEqual(self.state(),before)

    def test_hide_during_render_rejects_response_and_keeps_committed_exam(self):
        h=self.handler();eid=int(self.exam['id']);owner=submit.commit(h,eid)['owner'];before=self.state();view=api.exam_view
        def hide_after_snapshot(*args,**kwargs):
            result=view(*args,**kwargs);self.hidden();return result
        with patch.object(api,'exam_view',side_effect=hide_after_snapshot):
            with self.assertRaises(api.APIError)as denied:submit.render(h,owner,eid)
        self.assertEqual(denied.exception.status,503);self.assertEqual(self.state(),before);self.assertEqual(before[1],3)

    def test_missing_table_and_invalid_visibility_fail_closed(self):
        with sqlite3.connect(':memory:')as db:
            db.row_factory=sqlite3.Row
            with self.assertRaises(api.APIError)as missing:submit._visible(db)
            self.assertEqual(missing.exception.status,503)
        with api.connect(self.path,True)as db:
            db.execute("INSERT INTO system_settings(name,value_json,updated_at)VALUES('website_visibility','null',?)",(api.stamp(),))
        with self.assertRaises(api.APIError)as malformed:submit.prepare(self.handler(),int(self.exam['id']),{})
        self.assertEqual(malformed.exception.status,503)


if __name__=='__main__':unittest.main()
