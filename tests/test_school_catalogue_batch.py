import json,sqlite3,unittest
from backend import school_catalogue

class SchoolCatalogueBatchTests(unittest.TestCase):
    def test_latest_papers_keep_item_order_shared_questions_and_withdrawals_in_four_reads(self):
        db=sqlite3.connect(':memory:');self.addCleanup(db.close);db.row_factory=sqlite3.Row
        db.executescript('''
         CREATE TABLE school_paper_versions(id,paper_key,revision,payload_json);
         CREATE TABLE school_paper_items(paper_version_id,position,question_version_id);
         CREATE TABLE school_question_versions(id,revision,label,prompt_json,solution_json,response_mode,options_json,grading_json,source_json);
         CREATE TABLE question_withdrawals_v1(source_kind,source_key);
         INSERT INTO question_withdrawals_v1 VALUES('school','q2:1');
        ''')
        for number in (1,2):
            db.execute('INSERT INTO school_question_versions VALUES(?,1,?,?,?,\'typed\',\'[]\',\'{}\',\'{}\')',
                ('q'+str(number),'Question'+str(number),json.dumps([{'text':'Prompt'+str(number)}]),json.dumps({'answer':str(number)})))
        for paper in range(40):
            for revision in (1,2):
                key=f'paper-{paper:02}';identity=key+'-r'+str(revision)
                db.execute('INSERT INTO school_paper_versions VALUES(?,?,?,?)',(identity,key,revision,json.dumps({'id':key,'revision':revision})))
                for position,question in enumerate(('q2','q1'),1):db.execute('INSERT INTO school_paper_items VALUES(?,?,?)',(identity,position,question))
        sql=[];db.set_trace_callback(sql.append);result=school_catalogue.load(db);db.set_trace_callback(None)
        self.assertEqual(len(sql),4);self.assertEqual(len(result),40)
        self.assertEqual([p['id']for p in result],[f'paper-{n:02}'for n in range(40)])
        for paper in result:
            self.assertEqual(paper['revision'],2);self.assertEqual(paper['paperVersionId'],paper['id']+'-r2')
            self.assertEqual([q['id']for q in paper['questions']],['q2','q1'])
            self.assertEqual(paper['questions'][0]['problem'],'Prompt2');self.assertEqual(paper['questions'][1]['answer'],'1')
            self.assertTrue(paper['questions'][0]['source']['withdrawn']);self.assertNotIn('withdrawn',paper['questions'][1]['source'])
        result[0]['questions'][0]['source']['changed']=True
        self.assertNotIn('changed',result[1]['questions'][0]['source'])
