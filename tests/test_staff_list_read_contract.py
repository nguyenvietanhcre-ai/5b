import json,sqlite3,unittest
from types import SimpleNamespace
from backend import staff_api,admin_native,lesson_resources


class StaffListReadContractTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.addCleanup(self.db.close)
        self.db.executescript('''CREATE TABLE topics(id INTEGER PRIMARY KEY,grade_id INTEGER,title TEXT,client_key TEXT);
CREATE TABLE questions(id INTEGER PRIMARY KEY,grade_id INTEGER,topic_id INTEGER,question_code TEXT);
CREATE TABLE question_versions(id INTEGER PRIMARY KEY,question_id INTEGER,revision INTEGER,status TEXT,difficulty INTEGER,prompt_json TEXT);
CREATE TABLE cdnc_question_versions_v1(version_id INTEGER PRIMARY KEY);
CREATE TABLE lessons(id INTEGER PRIMARY KEY,title TEXT,grade_id INTEGER,week_no INTEGER,kind TEXT,publication_status TEXT,revision INTEGER);
CREATE TABLE bunny_stream_uploads(id TEXT PRIMARY KEY,provider TEXT,lesson_key TEXT,state TEXT,duration_seconds INTEGER,video_guid TEXT);''')
        self.sql=[];self.db.set_trace_callback(self.sql.append)
        for i in range(1,26):
            self.db.execute('INSERT INTO questions VALUES(?,5,1,?)',(i,f'Q{i:03}'))
            self.db.execute('INSERT INTO question_versions VALUES(?,?,1,\'published\',2,?)',(i,i,json.dumps([{'type':'text','text':f'Câu {i}'}])))
            self.db.execute('INSERT INTO lessons VALUES(?,?,5,1,\'weekly\',\'published\',1)',(i,f'Bài {i}'))
        self.db.execute('INSERT INTO cdnc_question_versions_v1 VALUES(1)')

    def test_question_list_is_three_reads_for_one_or_twenty_five_rows_and_no_answers(self):
        for search,count in(('Q001',1),('',25)):
            self.sql.clear();data=staff_api.content_list(self.db,SimpleNamespace(path='/api/staff/content?kind=questions&view=list&q='+search))
            self.assertEqual(len(data['rows']),count);self.assertEqual(len(self.sql),3)
            self.assertTrue(all(row['hasResponseVariants']==(row['id']==1)for row in data['rows']));self.assertFalse(data['topics'])
            self.assertTrue(all('answer'not in row and'options'not in row and'prompt_json'not in row for row in data['rows']))
            self.assertFalse(any('solution_steps_json'in s or'grading_rule_json'in s for s in self.sql))

    def test_lesson_list_reads_only_display_columns_and_no_video_or_editor_payload(self):
        self.sql.clear();data=staff_api.content_list(self.db,SimpleNamespace(path='/api/staff/content?kind=lessons&view=list'))
        self.assertEqual(len(data['rows']),25);self.assertEqual(len(self.sql),2)
        self.assertFalse(any('bunny_stream_uploads'in s or'presentation_json'in s or'body_json'in s for s in self.sql))

    def test_video_batch_preserves_binding_and_missing_upload_semantics(self):
        key='a'*32;missing='b'*32
        self.db.execute('INSERT INTO bunny_stream_uploads VALUES(?,\'main\',\'one\',\'ready\',90,\'guid\')',(key,))
        entries=[('main','one',{'bunnyVideo':{'uploadId':key}}),('main','foreign',{'bunnyVideo':{'uploadId':key}}),('main','missing',{'bunnyVideo':{'uploadId':missing}})]
        expected={(p,k):lesson_resources.staff_bunny_video(self.db,v,p,k)for p,k,v in entries}
        self.sql.clear();self.assertEqual(lesson_resources.staff_bunny_videos(self.db,entries),expected);self.assertEqual(len(self.sql),1)
