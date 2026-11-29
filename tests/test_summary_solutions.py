import unittest
from backend import lesson_library as library

class SummarySolutions(unittest.TestCase):
    def document(self, mode='summary'):
        return {'schemaVersion':1,'id':'free-summary-check','revision':1,'grade':1,
                'status':'draft','reviewerType':'assistant','title':'Bai ngan',
                'eyebrow':'Lop 1','sourceLabel':'Mau tu bien soan','source':{'kind':'original-authored'},
                'solutionMode':mode,'prompt':[{'type':'text','text':'2 + 3 = ?'}],
                'sections':[{'key':'summary','title':'Giải tóm tắt','blocks':[{'type':'text','text':'2 + 3 = 5.'}]}]}
    def test_summary_renders_one_solution_without_three_step_navigation(self):
        doc=self.document();library.validate_document(doc,{})
        value=library.render_articles({'lessons':[doc],'assets':[]})
        self.assertEqual(value.count('<section class="summary block">'),1)
        self.assertNotIn('Định hướng tư duy',value)
        self.assertNotIn('Điểm mấu chốt',value)
    def test_existing_detailed_mode_remains_default(self):
        doc=self.document();doc.pop('solutionMode')
        doc['sections']=[{'key':key,'title':title,'blocks':[{'type':'text','text':'Noi dung'}]} for key,title in library.SECTIONS]
        library.validate_document(doc,{})
        self.assertEqual(library.render_articles({'lessons':[doc],'assets':[]}).count('class="section-number"'),3)
    def test_mixed_or_unknown_modes_are_rejected(self):
        for mode in ['detailed','unknown']:
            with self.assertRaises(ValueError):library.validate_document(self.document(mode),{})
