"""Render actual PDFs and verify native math/page composition regressions."""
import io,unittest
from pathlib import Path
from backend.practice_pdf import render_pdf

class PracticePDFLayoutTests(unittest.TestCase):
    def document(self,detail):
        return {'title':'Native PDF regression','examCode':'QA-PDF','grade':5,'questions':[{'code':'QA-CODE','payload':{
            'topicTitle':'Thể tích','prompt':[{'type':'text','text':'Tính thể tích của bể.'}],'text':'Tính thể tích của bể.','assets':{},'responseMode':'typed','options':[],
            'answer':'Đáp số: 10800 cm³','answerFields':[{'id':'a','label':'Kết quả','kind':'number','unit':'cm³'}],'pdfLayout':{'answer_lines':0},'thinking':[],'steps':[],
            'lesson':{'sections':[{'key':'thinking','title':'Định hướng tư duy','blocks':[{'type':'text','text':'Legacy first paragraph.'},{'type':'text','text':'Legacy second paragraph.'}]},
                                  {'key':'key','title':'Điểm mấu chốt','blocks':[{'type':'text','text':'Giữ đúng ba kích thước.'}]},
                                  {'key':'detail','title':'Bài giải chi tiết','blocks':detail}]}}}]}
    def pages(self,document):
        from pypdf import PdfReader
        frontend=Path(__file__).resolve().parents[1]/'frontend'
        return PdfReader(io.BytesIO(render_pdf(document,include_solutions=True,frontend=frontend))).pages
    def test_native_inline_math_keeps_expression_and_vector_superscript(self):
        detail=[{'type':'text','text':'Thể tích nước trong bể A là:\n\n30 '},{'type':'math','latex':r'\times'},
                {'type':'text','text':' 18 '},{'type':'math','latex':r'\times'},{'type':'text','text':' 20 = 10800 ('},
                {'type':'math','latex':'cm^3'},{'type':'text','text':')\n\nĐáp số: 10800 cm³.'}]
        pages=self.pages(self.document(detail));text='\n'.join(page.extract_text()for page in pages)
        self.assertIn('30 × 18 × 20 = 10800 (cm',text)
        self.assertNotIn('cm^3',text);self.assertNotIn('Đáp án: Đáp số:',text)
        self.assertIn('Legacy first paragraph.\nLegacy second paragraph.',text)
        self.assertEqual(len(pages),2)
        runs=[]
        for page in pages:page.extract_text(visitor_text=lambda text,cm,tm,font,size:runs.append((text,size)))
        self.assertTrue(any(text.strip()=='3'and size<10.5 for text,size in runs))
    def test_long_solution_title_and_section_titles_keep_actual_content(self):
        detail=[{'type':'text','text':'Dòng lời giải '+str(i)+': giữ nguyên dữ kiện và tính đúng kết quả.'}for i in range(45)]
        pages=self.pages(self.document(detail));texts=[page.extract_text()for page in pages]
        self.assertGreaterEqual(len(pages),3)
        heading_page=next(text for text in texts if 'Lời giải chi tiết' in text)
        self.assertIn('Câu 1 · QA-CODE',heading_page)
        self.assertIn('Legacy first paragraph.',heading_page)
        detail_page=next(text for text in texts if '3. Bài giải chi tiết' in text)
        self.assertIn('Dòng lời giải 0:',detail_page)
    def test_single_newline_preserves_line_break_between_inline_fragments(self):
        detail=[{'type':'text','text':'Dòng thứ nhất: 2 '},{'type':'math','latex':'+'},{'type':'text','text':' 3 = 5\r\nDòng thứ hai: 5 '},{'type':'math','latex':'+'},{'type':'text','text':' 5 = 10.'}]
        text='\n'.join(page.extract_text()for page in self.pages(self.document(detail)))
        self.assertIn('Dòng thứ nhất: 2 + 3 = 5\nDòng thứ hai: 5 + 5 = 10.',text)
    def test_mixed_numbers_divisor_groups_overline_and_large_digits_keep_semantics(self):
        detail=[{'type':'text','text':'Hỗn số: '},{'type':'math','latex':r'2\times1\frac{1}{2}+3\times1\frac{1}{3}+4\times1\frac{1}{4}'},
                {'type':'text','text':'\n\nPhép chia: '},{'type':'math','latex':r'17\times(\frac{1313}{5151}+\frac{1111}{3434}):\frac{177}{12}'},
                {'type':'text','text':'\n\nSố có ba chữ số: '},{'type':'math','latex':r'\overline{5a4}'},
                {'type':'text','text':'\n\nHiệu: '},{'type':'math','latex':'100000000-345067'}]
        text='\n'.join(page.extract_text()for page in self.pages(self.document(detail)))
        self.assertIn('2×1 1/2+3×1 1/3+4×1 1/4',text)
        self.assertNotIn('×11/2',text)
        self.assertIn('17×(1313/5151+1111/3434):(177/12)',text)
        self.assertIn('5\u0305a\u03054\u0305',text)
        self.assertRegex(text,r'100000000[−-]345067')

if __name__=='__main__':unittest.main()
