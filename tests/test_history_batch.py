import unittest,secrets
from unittest.mock import patch
import test_practice_cursor as fixture
from backend import platform_api as api,practice_exports,history_projection as history


class HistoryBatchTests(unittest.TestCase):
    setUp=fixture.PracticePersistenceTests.setUp

    def test_owned_pending_page_matches_reference_and_uses_one_clock_query(self):
        with api.connect(self.path)as db:
            ids=[r[0]for r in db.execute("SELECT v.id FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published' LIMIT 40")]
        for _ in range(3):
            with patch.object(practice_exports,'pool',return_value=ids):self.client.call('practice-exports',{'kind':'sgk','count':3,'requestKey':secrets.token_hex(12)})
        self.client.call('exams/'+self.exam['id']+'/answers',{'position':1,'answer':self.exam['questions'][0]['options'][0]})
        sql=[]
        with api.connect(self.path)as db:
            owned=[dict(r)for r in db.execute(history._candidates(False),(self.session['student_id'],self.session['student_id']))]
            expected={(r['provider'],str(r['attemptId'])):history._progress(db,self.session['student_id'],r)for r in owned}
            self.assertEqual(history._progress_many(db,self.session['student_id'],owned),expected)
            denied=history._progress_many(db,-999,owned)
            self.assertTrue(all(value=={'answeredCount':0,'totalQuestions':0}for value in denied.values()))
            db.set_trace_callback(sql.append);page=history.page(db,self.session,'pending');db.set_trace_callback(None)
        self.assertEqual(len(page['items']),4)
        self.assertEqual(sum('JOIN practice_sessions_v3 c' in statement for statement in sql),1)
        self.assertEqual(sum('JOIN exam_items i' in statement for statement in sql),1)
        self.assertEqual(sum(item['answeredCount']for item in page['items']),1)
