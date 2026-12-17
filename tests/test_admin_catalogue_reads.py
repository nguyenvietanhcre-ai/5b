import json,sqlite3,unittest
from backend import admin_catalogue as c

class AdminCatalogueReadTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
        self.db.executescript('''CREATE TABLE questions(id INTEGER PRIMARY KEY,grade_id INTEGER,question_code TEXT);
CREATE TABLE question_versions(id INTEGER PRIMARY KEY,question_id INTEGER,status TEXT,difficulty INTEGER,prompt_json TEXT,options_json TEXT,revision INTEGER);
CREATE TABLE video_series(slug TEXT PRIMARY KEY,title TEXT,archived INTEGER,position INTEGER);
CREATE TABLE exam_products(slug TEXT PRIMARY KEY,title TEXT,question_version_ids_json TEXT);''')
        for n in range(1,101):
            self.db.execute('INSERT INTO questions VALUES(?,5,?)',(n,f'Q{n:03}'))
            self.db.execute('INSERT INTO question_versions VALUES(?,?,?,2,?,?,1)',(n,n,'published',json.dumps([{'text':f'Câu {n}'}]),'[]'))
            self.db.execute('INSERT INTO video_series VALUES(?,?,0,?)',(f's{n}',f'Tên {n:03}',n))
        self.sql=[];self.db.set_trace_callback(self.sql.append)
    def tearDown(self):self.db.close()
    def reads(self):return [s for s in self.sql if s.lstrip().upper().startswith('SELECT')]
    def test_question_page_is_two_reads_for_one_or_twenty_five_results(self):
        for query,expected in [('Q001',1),('',25)]:
            self.sql.clear();result=c.question_list(self.db,{'q':[query]})
            self.assertEqual(len(result['rows']),expected);self.assertEqual(len(self.reads()),2)
            self.assertEqual(result['rows'][0]['code'],'Q001');self.assertNotIn('grading_rule_json',result['rows'][0])
    def test_detail_batch_preserves_selection_order_and_missing_rows(self):
        ids=[25,2,99,888,2];expected=[c.question(self.db,n)for n in ids]
        self.db.execute('INSERT INTO exam_products VALUES(?,?,?)',('p','Đề',json.dumps(ids)))
        self.sql.clear();item=c.get_item(self.db,'products','p')
        self.assertEqual(item['questions'],expected);self.assertEqual(len(self.reads()),2)
    def test_full_hundred_question_detail_has_constant_query_count(self):
        self.db.execute('INSERT INTO exam_products VALUES(?,?,?)',('p','Đề',json.dumps(list(range(1,101)))))
        self.sql.clear();item=c.get_item(self.db,'products','p')
        self.assertEqual(len(item['questions']),100);self.assertEqual(len(self.reads()),2)
    def test_search_has_one_page_fetch_and_keeps_accent_matching(self):
        for query,expected in [('ten 001',1),('ten',25)]:
            self.sql.clear();result=c.listing(self.db,'series',{'q':[query]})
            self.assertEqual(len(result['rows']),expected);self.assertEqual(len(self.reads()),3)
            self.assertEqual(result['rows'][0]['slug'],'s1')

if __name__=='__main__':unittest.main()
