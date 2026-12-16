import json,unittest
from backend import platform_api as api,public_article_progress as articles
import test_practice_unlocks_v2 as fixtures

class PublicArticleProgressTests(unittest.TestCase):
    def setUp(self):fixtures.PracticeUnlockTests.setUp(self)
    def counts(self):
        with api.connect(self.path)as db:
            return {table:db.execute('SELECT count(*)FROM '+table).fetchone()[0]for table in ('lessons','lesson_progress','exams','exam_attempts','entitlement_grants_v1','entitlement_spends_v1')}
    def test_public_article_saves_without_restoring_retired_course_or_spending(self):
        from backend.content_retirement import SCHEMA
        with api.connect(self.path,True)as db:
            db.execute(SCHEMA);db.execute("INSERT INTO content_retirement_policy VALUES(5,1,'{}',?)",(api.stamp(),))
            db.execute("DELETE FROM lessons WHERE client_key IN('public-decimal','public-percent')")
        before=self.counts();result=self.client.call('lessons/public-decimal/complete?view=mutation',{})
        self.assertEqual(result['learningPatch']['owner'],self.session['account_id'])
        self.assertIn('public-decimal',result['learningPatch']['state']['completed'])
        self.assertEqual(self.counts(),before)
        self.assertNotIn('lastLesson',result['learningPatch']['state'])
        state=self.client.call('session?view=identity');self.assertIn('public-decimal',state['state']['completed'])
        with api.connect(self.path)as db:self.assertEqual(articles.completed_count(db,self.session['student_id']),1)
    def test_replay_does_not_write_or_double_count_existing_legacy_mark(self):
        sid=self.session['student_id'];first='2026-01-01T00:00:00Z'
        with api.connect(self.path,True)as db:
            lesson=db.execute("SELECT id FROM lessons WHERE client_key='public-decimal'").fetchone()[0]
            db.execute('INSERT INTO lesson_progress VALUES(?,?,?)',(sid,lesson,first))
            self.assertEqual(articles.mark(db,sid,'public-decimal')['date'],first)
            before=db.total_changes;self.assertEqual(articles.mark(db,sid,'public-decimal')['date'],first);self.assertEqual(db.total_changes,before)
            self.assertEqual(articles.completed_count(db,sid),1)
    def test_rollback_and_csrf_failure_do_not_create_a_mark(self):
        sid=self.session['student_id'];self.client.csrf='invalid'
        with self.assertRaises(api.APIError)as error:self.client.call('lessons/public-decimal/complete?view=mutation',{})
        self.assertEqual(error.exception.status,403)
        with self.assertRaises(ValueError):
            with api.connect(self.path,True)as db:articles.mark(db,sid,'public-decimal');raise ValueError('Abort source transaction')
        with api.connect(self.path)as db:self.assertEqual(articles.completed_count(db,sid),0)
    def test_only_known_article_keys_and_current_student_can_change(self):
        sid=self.session['student_id']
        with api.connect(self.path,True)as db:
            other=db.execute("INSERT INTO students(student_code,full_name,grade_level)VALUES('article-other','Other',5)").lastrowid
            with self.assertRaises(api.APIError):articles.mark(db,sid,'not-a-public-article')
        self.client.call('lessons/public-percent/complete?view=mutation',{'studentId':other})
        with api.connect(self.path)as db:
            self.assertEqual(articles.completed_count(db,sid),1);self.assertEqual(articles.completed_count(db,other),0)
