import itertools,json,unittest
from pathlib import Path
from unittest.mock import patch
from backend import sgk_free_bank as bank,question_annotations


class OptionDisplayBindingTests(unittest.TestCase):
    def setUp(self):
        self.meta={'options':['2;4','4;2','2;2','4;4'],'optionDisplay':['a: 2; b: 4','a: 4; b: 2','a: 2; b: 2','a: 4; b: 4']}

    def test_all_exam_permutations_preserve_raw_value_to_display_relationship(self):
        expected=dict(zip(self.meta['options'],self.meta['optionDisplay']))
        for options in itertools.permutations(self.meta['options']):
            with self.subTest(options=options):
                question={'options':list(options)}
                bank.annotate_presentation(question,self.meta)
                self.assertEqual(question['optionDisplay'],[expected[value] for value in options])
                self.assertEqual(question['options'],list(options))
                self.assertNotIn('answer',question)

    def test_shared_annotation_cache_does_not_pin_the_first_exams_option_order(self):
        def annotate(_db,_vid,question,submitted=False):bank.annotate_presentation(question,self.meta)
        with patch.object(question_annotations,'_key',return_value=('option-binding-regression',)),patch('backend.curriculum_samples.annotate'),patch('backend.cdnc_bank.annotate'),patch.object(bank,'annotate',side_effect=annotate):
            snapshot=question_annotations.Snapshot(None)
            for options in [self.meta['options'],list(reversed(self.meta['options'])),self.meta['options'][1:]+self.meta['options'][:1]]:
                question={'options':options}
                snapshot.apply(815901,question)
                self.assertEqual(question['optionDisplay'],bank.aligned_option_display(self.meta,options))

    def test_missing_display_value_falls_back_to_that_raw_value(self):
        self.assertEqual(bank.aligned_option_display(self.meta,['not-in-source']),['not-in-source'])

    def test_invalid_or_duplicate_source_metadata_cannot_bind_an_unrelated_label(self):
        for metadata in ({'options':['a'],'optionDisplay':[]},{'options':['a','a'],'optionDisplay':['left','right']},{'options':['a',2],'optionDisplay':['left','right']}):
            self.assertEqual(bank.option_display_map(metadata),{})
            self.assertEqual(bank.aligned_option_display(metadata,['a']),['a'])

    def test_cached_public_annotation_contains_no_expected_answer_or_grading_rule(self):
        question={}
        bank.annotate_presentation(question,{**self.meta,'answer':'2;4','gradingRule':{'answer':'2;4'}})
        self.assertNotIn('answer',question)
        self.assertNotIn('gradingRule',question)
        roundtrip=json.loads(json.dumps(question));roundtrip['options']=list(reversed(self.meta['options']));bank.align_question_options(roundtrip)
        self.assertEqual(roundtrip['optionDisplay'],list(reversed(self.meta['optionDisplay'])))

    @unittest.skipUnless((Path(bank.__file__).parent/'.dictionary-video-local/catalogue.json').exists(), 'Private video catalogue requires release QA.')
    def test_dictionary_export_labels_support_all_current_video_type_codes(self):
        from backend import practice_exports
        catalogue=json.loads((Path(practice_exports.__file__).parent/'.dictionary-video-local/catalogue.json').read_text(encoding='utf-8'))
        self.assertEqual(len(catalogue['videos']),149)
        self.assertTrue(all(practice_exports.dictionary_topic(row['dictionaryTypeCode']) for row in catalogue['videos']))

    def test_normal_sgk_topics_do_not_get_relabelled_as_dictionary_exercises(self):
        from backend import practice_exports
        for topic in ('g5-sgk-b02','fractions','',None,'CD01','L9_CD01_D01'):
            self.assertFalse(practice_exports.dictionary_topic(topic))
