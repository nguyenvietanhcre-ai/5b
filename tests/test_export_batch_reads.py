import unittest,json
from pathlib import Path
from unittest.mock import patch
from backend import platform_api as api,practice_export as export,cdnc_bank
import test_sgk_free_bank as fixtures


@unittest.skipIf(getattr(fixtures.FreeSgkBankTests,'__unittest_skip__',False), 'Private SGK export fixtures are exercised in authorized release QA.')
class ExportBatchReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):fixtures.FreeSgkBankTests.setUpClass()
    @classmethod
    def tearDownClass(cls):fixtures.FreeSgkBankTests.tearDownClass()
    def setUp(self):
        self.f=fixtures.FreeSgkBankTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.frontend=Path(export.__file__).parents[1]/'frontend'
    def test_selected_snapshot_parity_and_constant_read_count_for_one_and_ten(self):
        with api.connect(self.f.path,True)as db:
            rows=list(db.execute('SELECT v.*,v.options_json canonical_options,q.grade_id,q.topic_id,q.question_code,t.title topic_title,1 position FROM question_versions v JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id JOIN sgk_free_questions s ON s.version_id=v.id WHERE q.grade_id=5 AND s.image_sha IS NOT NULL ORDER BY v.id LIMIT 10'))
            self.assertEqual(len(rows),10);attempt={'exam_id':0,'grade_level':5,'response_mode':'choice'}
            expected=[export.snapshot_item(db,attempt,r,'main',self.frontend)for r in rows];counts=[]
            for selected in(rows[:1],rows):
                sql=[];db.set_trace_callback(sql.append)
                source=export.SnapshotBatch(db,attempt,selected)
                actual=[export.snapshot_item(source,attempt,r,'main',self.frontend,with_assets=False)for r in selected]
                hashes=set().union(*(export.media_keys([p['prompt'],p['steps'],p['thinking'],p['lesson']])for p in actual))
                encoded=source.encoded_assets(hashes)
                for row,payload in zip(selected,actual):export.attach_assets(source,payload,row,self.frontend,encoded=encoded)
                db.set_trace_callback(None);self.assertEqual(actual,expected[:len(selected)])
                counts.append(len(sql))
                self.assertFalse(any('PRAGMA table_list' in s for s in sql))
            self.assertEqual(counts[0],counts[1],counts)
    def test_owned_export_preserves_codes_and_additive_rights(self):
        client=self.f.learner(1)
        with api.connect(self.f.path)as db:topic=__import__('backend.sgk_free_bank',fromlist=['rows']).rows(db,1)[0]['topic_key']
        exam=client.call('free-sgk/exams',{'topic':topic,'difficulty':0,'count':3,'requestKey':'export-batch-test'})['exam']
        with api.connect(self.f.path,True)as db:
            session=api.read_session(client,db);attempt=api.owned_attempt(db,session,int(exam['id']))
            rows=list(db.execute('SELECT i.position,i.options_json,v.*,q.question_code,t.title topic_title FROM exam_items i JOIN question_versions v ON v.id=i.question_version_id JOIN questions q ON q.id=v.question_id JOIN topics t ON t.id=q.topic_id WHERE i.exam_id=? ORDER BY i.position',(attempt['exam_id'],)))
            codes={r['position']:export.identity(export.snapshot_item(db,attempt,r,'main',self.frontend))[0]for r in rows}
            with patch('backend.practice_pdf.render_pdf',return_value=b'%PDF-test'):
                result=export.export_pdf(db,session,{'provider':'main','attemptId':int(exam['id'])},provider='main',frontend=self.frontend)
                repeat=export.export_pdf(db,session,{'provider':'main','attemptId':int(exam['id'])},provider='main',frontend=self.frontend)
            self.assertEqual({r['position']:r['code']for r in result['codes']},codes);self.assertEqual(result,repeat)
            self.assertEqual(db.execute('SELECT count(*)FROM practice_export_rights WHERE student_id=?',(session['student_id'],)).fetchone()[0],len(rows))
    def test_metadata_annotation_does_not_load_discarded_diagrams(self):
        value={'validPin':True,'contentKey':'x','topicKey':'x','practiceLevel':1,'questionType':'ESSAY','webPracticeMode':'fields','answerGroups':[],'answerFields':[],'prompt':[],'assetRefs':[{'role':'prompt','sha256':'x','alt':'test'}],'pdfLayout':{},'sourceQuestionId':'x','responseVariantRevision':'pinned'}
        with patch.object(cdnc_bank,'info',return_value=value),patch.object(cdnc_bank,'row_sha',return_value='pinned'),patch.object(cdnc_bank,'export_asset',side_effect=AssertionError('Unused image loaded')):
            result=cdnc_bank.annotate(None,1,{},include_diagrams=False)
        self.assertEqual(result['nativeDiagrams'],[])
