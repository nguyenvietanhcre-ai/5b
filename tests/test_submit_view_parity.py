"""Compare full payloads to the frozen, validated pre-optimization renderer."""
import hashlib,json,time,unittest,secrets
from pathlib import Path
from unittest.mock import patch
import test_practice_cursor as fixtures
from backend import platform_api as api,practice_exports,entitlement_ledger
from backend.practice_bootstrap import reader


def reference():
    folder=Path(__file__).with_name('fixtures');code=(folder/'exam_view_before_submit_optimization.txt').read_text(encoding='utf-8')
    receipt=json.loads((folder/'exam_view_before_submit_optimization.json').read_text())
    if hashlib.sha256(code.encode()).hexdigest()!=receipt['sha256']:raise AssertionError('Frozen renderer reference changed')
    namespace=dict(vars(api));exec(compile(code,str(folder/'exam_view_before_submit_optimization.txt'),'exec'),namespace)
    return namespace['exam_view']


class SubmitViewParityTests(unittest.TestCase):
    setUp=fixtures.PracticePersistenceTests.setUp

    def compare(self,summary=False):
        old=reference();instant=api.now();epoch=time.time()
        with patch.object(api,'now',return_value=instant),patch('time.time',return_value=epoch),reader(self.client)as db:
            attempt=api.owned_attempt(db,self.session,int(self.exam['id']))
            before=old(db,attempt,summary);after=api.exam_view(db,attempt,summary)
        self.assertEqual(after,before)
        return after

    def answer(self):
        with api.connect(self.path,True)as db:
            aid=db.execute('SELECT id FROM exam_attempts WHERE exam_id=?',(self.exam['id'],)).fetchone()[0]
            for position,raw in db.execute('SELECT i.position,v.grading_rule_json FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id WHERE i.exam_id=?',(self.exam['id'],)).fetchall():
                answer=str(json.loads(raw)['answer'])if position==1 else'not-a-correct-answer'if position==2 else''
                db.execute('INSERT INTO exam_draft_answers VALUES(?,?,?,?,?)',(aid,self.exam['id'],position,answer,api.stamp()))

    def finish(self):
        self.client.call('exams/'+self.exam['id']+'/submit',{})

    def test_full_draft_payload_matches_reference(self):
        self.answer();shown=self.compare();self.assertEqual(len(shown['questions']),3);self.assertNotIn('submittedAt',shown)

    def test_full_review_correct_incorrect_blank_matches_reference(self):
        self.answer();self.finish();shown=self.compare()
        self.assertEqual([q['correct']for q in shown['questions']],[True,False,False])
        self.assertTrue(all('solution'in q for q in shown['questions']))

    def test_summary_review_matches_reference(self):
        self.answer();self.finish();self.assertEqual(self.compare(summary=True)['questions'],[])

    def visual(self,grade):
        with api.connect(self.path,True)as db:
            db.execute('UPDATE exams SET grade_level=? WHERE id=?',(grade,self.exam['id']))
            version=db.execute('SELECT question_version_id FROM exam_items WHERE exam_id=? AND position=1',(self.exam['id'],)).fetchone()[0]
            visual={'kind':'dots','count':5,'caption':'Hình QA'}
            db.execute('INSERT INTO learning_question_tags(source_key,canonical_key,visual_json,updated_at)VALUES(?,?,?,?)ON CONFLICT(source_key)DO UPDATE SET visual_json=excluded.visual_json',('version:'+str(version),'parity-'+str(version),json.dumps(visual),api.stamp()))
        self.answer();self.finish();shown=self.compare();self.assertEqual(shown['questions'][0]['visual']['count'],5)
        self.assertNotIn('visual',shown['questions'][1])

    def test_grade_one_visual_and_missing_tags_match_reference(self):self.visual(1)
    def test_grade_two_visual_and_missing_tags_match_reference(self):self.visual(2)

    def test_weighted_typed_payload_matches_reference(self):
        with api.connect(self.path,True)as db:
            versions=db.execute("SELECT v.* FROM question_versions v JOIN questions q ON q.id=v.question_id WHERE q.grade_id=5 AND v.status='published'AND v.question_id NOT IN(SELECT x.question_id FROM exam_items i JOIN question_versions x ON x.id=i.question_version_id WHERE i.exam_id=?)ORDER BY v.id LIMIT 3",(self.exam['id'],)).fetchall()
            row=dict(versions[0]);row.pop('id');row['revision']=db.execute('SELECT max(revision)+1 FROM question_versions WHERE question_id=?',(row['question_id'],)).fetchone()[0]
            rule=json.loads(row['grading_rule_json']);rule['maxPoints']='2.5';rule['responseType']='typed';row['grading_rule_json']=json.dumps(rule)
            keys=list(row);vid=db.execute('INSERT INTO question_versions('+','.join(keys)+')VALUES('+','.join('?'for _ in keys)+')',[row[k]for k in keys]).lastrowid
            ids=[vid,*[v['id']for v in versions[1:]]]
        # New immutable version/exam; no integrity trigger is disabled or old pin rewritten.
        self.finish()
        with api.connect(self.path,True)as db:
            entitlement_ledger.grant(db,self.session['student_id'],'question_advanced','typed-parity',3,api.stamp())
        with patch.object(practice_exports,'pool',return_value=ids):
            self.exam=self.client.call('practice-exports',{'kind':'question_advanced','count':3,'requestKey':secrets.token_hex(10)})['exam']
        self.answer()
        self.finish();shown=self.compare()
        weighted=[q for q in shown['questions']if q['assessment']['maxPoints']=='2.5']
        self.assertTrue(shown['aiEligible']);self.assertEqual(len(weighted),1)
        self.assertEqual(weighted[0]['responseMode'],'typed')


if __name__=='__main__':unittest.main()
