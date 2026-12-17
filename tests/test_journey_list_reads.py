import unittest,json
from unittest.mock import patch
import test_student_skill_summary as fixtures
from backend import platform_api as api,learning_journey as journey


class JourneyListReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):fixtures.StudentSkillSummaryTests.setUpClass()
    @classmethod
    def tearDownClass(cls):fixtures.StudentSkillSummaryTests.tearDownClass()
    def setUp(self):
        self.f=fixtures.StudentSkillSummaryTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def test_student_list_reads_only_card_fields_with_constant_queries(self):
        counts=[]
        for size in(1,10):
            if size==1:self.f.event(api.stamp(),submitted=False)
            else:
                for i in range(9):self.f.event(api.stamp(),submitted=False)
            with api.connect(self.f.path,True)as db:
                sql=[];db.set_trace_callback(sql.append)
                result=journey.learner(db,{'student_id':1,'birth_year':api.academic()[0]-10},'GET',journey.BASE,{})
                db.set_trace_callback(None);counts.append(len(sql));self.assertEqual(len(result['events']),size)
                for e in result['events']:
                    self.assertEqual(set(e['attempt']),{'id','submittedAt','released','first'})
                    self.assertNotIn('snapshot_json',e)
                self.assertFalse(any('learning_event_files'in q or'project_event'in q or'snapshot_json'in q for q in sql))
        self.assertEqual(counts[0],counts[1],counts)
    def test_staff_list_does_not_read_editor_metadata_or_private_snapshots(self):
        self.f.event(api.stamp())
        with api.connect(self.f.path,True)as db:
            sql=[];db.set_trace_callback(sql.append)
            result=journey.staff(db,{'role':'admin'},'GET',journey.STAFF+'/list',{})
            db.set_trace_callback(None)
            self.assertEqual(len(sql),1);self.assertNotIn('skills',result);self.assertNotIn('staff',result)
            self.assertNotIn('snapshot_json',result['events'][0]);self.assertNotIn('snapshot_json',sql[0])
            with self.assertRaises(api.APIError):journey.staff(db,{'role':'teacher'},'GET',journey.STAFF+'/editor-metadata',{})
    def test_attempt_file_metadata_is_batched_and_never_loads_blob(self):
        aid=self.f.event(api.stamp(),submitted=False)
        with api.connect(self.f.path,True)as db:
            attempt=journey.owned(db,1,aid);event=journey.event(db,attempt['event_id']);spec=json.loads(event['snapshot_json']);spec['questions']*=10
            event=dict(event);event.update(id='b'*32,snapshot_json=api.packed(spec))
            db.execute('INSERT INTO learning_events('+','.join(event)+')VALUES('+','.join('?'for _ in event)+')',tuple(event.values()))
            new=dict(attempt);new.update(id='c'*32,event_id=event['id'])
            db.execute('INSERT INTO learning_event_attempts('+','.join(new)+')VALUES('+','.join('?'for _ in new)+')',tuple(new.values()))
            aid=new['id'];attempt=journey.owned(db,1,aid)
            db.execute('INSERT INTO learning_event_files VALUES(?,?,?,?,?,?,?,?)',('a'*32,aid,3,'qa.pdf','application/pdf','0'*64,b'%PDF-test',api.stamp()))
            sql=[];db.set_trace_callback(sql.append);value=journey.attempt_view(db,attempt);db.set_trace_callback(None)
            self.assertEqual(len(value['questions'][3]['files']),1)
            reads=[s for s in sql if 'FROM learning_event_files'in s]
            self.assertEqual(len(reads),1);self.assertNotIn('*',reads[0]);self.assertNotIn('payload',reads[0])
    def test_editor_modes_fetch_only_visible_options_and_keep_admin_guard(self):
        with api.connect(self.f.path,True)as db:
            for mode in ('skills','tag','event'):
                with self.assertRaises(api.APIError):journey.staff(db,{'role':'teacher'},'GET',journey.STAFF+'/editor-data/'+mode,{})
            with patch.object(journey,'editor_sources',return_value={'versions':[]})as sources:
                skills=journey.staff(db,{'role':'admin'},'GET',journey.STAFF+'/editor-data/skills',{})
                sources.assert_not_called();self.assertEqual(set(skills),{'skills'})
                tag=journey.staff(db,{'role':'admin'},'GET',journey.STAFF+'/editor-data/tag',{})
                sources.assert_called_once_with(db,papers=False);self.assertNotIn('staff',tag);self.assertNotIn('papers',tag)
                sources.reset_mock()
                event=journey.staff(db,{'role':'admin'},'GET',journey.STAFF+'/editor-data/event',{})
                sources.assert_called_once_with(db,papers=True);self.assertIn('staff',event)
            for row in skills['skills']:self.assertEqual(set(row),{'id','title','grade'})
