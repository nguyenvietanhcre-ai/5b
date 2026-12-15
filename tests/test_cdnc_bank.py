import base64,copy,json,sqlite3,tempfile,unittest
from pathlib import Path
from backend import cdnc_bank as bank
from backend.database import initialize

class CDNCBankTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.path=self.root/'qa.sqlite3';initialize(self.path)
        self.db=sqlite3.connect(self.path);self.db.row_factory=sqlite3.Row;self.db.execute('PRAGMA foreign_keys=ON');self.addCleanup(self.db.close)
        self.q={'question_id':'CD04_02_test_01','grade':5,'sub_topic_code':'CD04_02','question_type':'ESSAY','level':'+3','thinking_tag':'trick','web_practice_mode':'short_answer_proxy',
                'stem_markdown':'Tính tổng tiền phải trả.','image_file':'De.png','answer_groups':[{'group_id':'G1','label':'Đáp số','match_mode':'ordered','group_weight_ratio':1,'inputs':[{'input_id':'G1_I1','input_type':'number','label':'Tổng tiền','expected_value':180000,'suffix_unit':'đồng','default_value':None,'min':0}]}],
                'solution_markdown':'Tìm phần chênh lệch trước.\n\n$87000-56000=31000$\n\nTổng tiền là:\n\n$56000+4\\times31000=180000$\n\n**Đáp số: 180000 đồng.**\n\n![Hình giải](Hinh_Anh/Giai.png)\n\n**Điểm mấu chốt và lỗi thường gặp:** Phí giao hàng ở hai đơn triệt tiêu khi lấy hiệu.',
                'pdf_layout':{'show_inline_box':False,'answer_lines':8,'require_drawing_box':False}}

    def bundle(self,q=None,index=None,batch='test-cdnc-v1',folder='bundle'):
        root=self.root/folder;root.mkdir();p=root/'sources/CD04_02';(p/'Hinh_Anh').mkdir(parents=True)
        (p/'questions_v2.1.json').write_text(bank.packed([q or self.q]),encoding='utf-8')
        (p/'index.json').write_text(bank.packed(index if index is not None else {'samples':[{'original_id':self.q['question_id'],'family_id':'CD04_02_CM01','essential_decision':'So sánh hai đơn để khử phí.'}]}),encoding='utf-8')
        png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
        (p/'Hinh_Anh/De.png').write_bytes(png);(p/'Hinh_Anh/Giai.png').write_bytes(png+b'\0')
        files=[{'path':x.relative_to(root).as_posix(),'sha256':bank.sha(x.read_bytes()),'bytes':x.stat().st_size}for x in root.rglob('*')if x.is_file()]
        manifest={'schemaVersion':1,'batchId':batch,'authorization':'user_authorized_import','independentTeacherReview':'pending','topics':[{'code':'CD04_02','question_file':'sources/CD04_02/questions_v2.1.json','index_file':'sources/CD04_02/index.json','question_count':1}],'files':files}
        (root/'manifest.json').write_text(bank.packed(manifest),encoding='utf-8');return root

    def test_idempotent_import_and_private_views(self):
        root=self.bundle()
        with self.db:result=bank.import_bundle(self.db,root)
        self.assertEqual(result['inserted'],1);vid=bank.candidate_ids(self.db,5,'+3+','CD04_02')[0]
        public=bank.annotate(self.db,vid,{'answer':'private','steps':['private'],'nativeLesson':{'private':True}})
        self.assertNotIn('expected_value',bank.packed(public));self.assertNotIn('nativeLesson',public);self.assertEqual(len(public['nativeDiagrams']),1)
        self.assertNotIn('answer',public);self.assertNotIn('steps',public)
        review=bank.annotate(self.db,vid,{},True)
        self.assertEqual(review['answerFields'][0]['expected'],180000)
        self.assertEqual([s['key']for s in review['nativeLesson']['sections']],['thinking','key','detail'])
        self.assertEqual(len(review['nativeSolutionDiagrams']),1)
        self.assertEqual(bank.info(self.db,vid)['teacherReviewStatus'],'independent_teacher_pending')
        with self.db:again=bank.import_bundle(self.db,root)
        self.assertEqual(again['inserted'],0);self.assertEqual(again['unchanged'],1)

    def test_manual_and_inactive_are_archived(self):
        q=copy.deepcopy(self.q);q['answer_groups']=[];q['web_practice_mode']='teacher_review_only'
        with self.db:bank.import_bundle(self.db,self.bundle(q,index={'active_question_ids':[]}))
        self.assertEqual(bank.candidate_ids(self.db,5),[])
        row=self.db.execute('SELECT c.*,v.status FROM cdnc_question_versions_v1 c JOIN question_versions v ON v.id=c.version_id').fetchone()
        self.assertEqual(row['status'],'draft');self.assertFalse(row['eligible']);self.assertEqual(json.loads(row['raw_json']),q)

    def test_preserves_figures_after_removed_check_text(self):
        q=copy.deepcopy(self.q)
        q['solution_markdown']='Tính phần cần tìm.\n\n$180000$\n\n**Thử lại:** Nội dung kiểm tra không hiển thị.\n\n![Sơ đồ lời giải](Hinh_Anh/Giai.png)'
        with self.db:bank.import_bundle(self.db,self.bundle(q))
        value=bank.info(self.db,bank.candidate_ids(self.db,5)[0])
        self.assertEqual(len([x for x in value['assetRefs']if x['role']=='solution']),1)
        self.assertTrue(any(x.get('type')=='media'for x in value['lesson']['sections'][-1]['blocks']))
        self.assertNotIn('Thử lại',bank.packed(value['lesson']))
        self.assertNotIn('Nội dung kiểm tra',bank.packed(value['lesson']))
        self.assertEqual(value['normalizerRevision'],2)

    def test_key_section_renders_source_figure_as_media(self):
        q=copy.deepcopy(self.q);q['solution_markdown']='Tính tổng tiền.\n\n$180000$\n\n**Điểm mấu chốt:** Giữ cùng thang đo.\n\n![Sơ đồ](Hinh_Anh/Giai.png)'
        with self.db:bank.import_bundle(self.db,self.bundle(q))
        value=bank.info(self.db,bank.candidate_ids(self.db,5)[0])
        key=value['lesson']['sections'][1]['blocks']
        self.assertTrue(any(x.get('type')=='media'for x in key))
        self.assertFalse(any('!['in x.get('text','')for x in key))

    def test_topic_titles_preserve_user_edits(self):
        root=self.bundle()
        with self.db:bank.import_bundle(self.db,root)
        title=self.db.execute("SELECT title FROM topics WHERE client_key='CD04_02'").fetchone()[0]
        self.assertEqual(title,'Phương pháp khử')
        with self.db:self.db.execute("UPDATE topics SET title='Tên giáo viên đã chỉnh'WHERE client_key='CD04_02'")
        with self.db:bank.import_bundle(self.db,root)
        self.assertEqual(self.db.execute("SELECT title FROM topics WHERE client_key='CD04_02'").fetchone()[0],'Tên giáo viên đã chỉnh')
        self.assertNotIn('Rút gọn',bank.TOPIC_TITLES['CD01_04'])

    def test_bulk_metadata_checks_live_pins_without_lesson_reads(self):
        with self.db:bank.import_bundle(self.db,self.bundle())
        queries=[];self.db.set_trace_callback(queries.append)
        rows=bank.candidate_metadata(self.db,5)
        self.db.set_trace_callback(None)
        self.assertEqual(len(queries),2);self.assertEqual(rows[0]['thinkingTag'],'trick')
        self.assertEqual(rows[0]['topicTitle'],'Phương pháp khử')
        self.assertNotIn('expected_value',bank.packed(rows));self.assertNotIn('lesson',bank.packed(rows))
        self.db.execute("UPDATE question_versions SET prompt_json='[]'WHERE id=?",(rows[0]['versionId'],))
        self.assertEqual(bank.candidate_metadata(self.db,5),[])

    def test_tamper_and_bad_weights_rejected(self):
        root=self.bundle();(root/'sources/CD04_02/questions_v2.1.json').write_text('[]')
        with self.assertRaisesRegex(ValueError,'Sealed file changed'):bank.import_bundle(self.db,root)
        q=copy.deepcopy(self.q);q['answer_groups'][0]['group_weight_ratio']=0.5
        with self.assertRaisesRegex(ValueError,'weights'):
            with self.db:bank.import_bundle(self.db,self.bundle(q,batch='bad',folder='bad'))

    def test_new_revision_preserves_old_snapshot(self):
        with self.db:bank.import_bundle(self.db,self.bundle())
        old=bank.candidate_ids(self.db,5)[0];q=copy.deepcopy(self.q);q['stem_markdown']+=' Theo dữ kiện đã cho.'
        with self.db:bank.import_bundle(self.db,self.bundle(q,batch='v2',folder='second'))
        new=bank.candidate_ids(self.db,5)[0]
        self.assertNotEqual(old,new);self.assertEqual(bank.info(self.db,old)['status'],'retired');self.assertTrue(bank.info(self.db,old)['validPin'])
        self.assertEqual(bank.info(self.db,old)['rawQuestion']['stem_markdown'],self.q['stem_markdown']);self.assertEqual(bank.info(self.db,new)['revision'],2)

    def test_asset_scope_and_metadata_immutable(self):
        with self.db:bank.import_bundle(self.db,self.bundle())
        vid=bank.candidate_ids(self.db,5)[0];value=bank.info(self.db,vid)
        self.assertIsNone(bank.export_asset(self.db,vid,'a'*64));self.assertIsNotNone(bank.export_asset(self.db,vid,value['assetRefs'][0]['sha256']))
        with self.assertRaises(sqlite3.IntegrityError):self.db.execute('UPDATE cdnc_question_versions_v1 SET eligible=0 WHERE version_id=?',(vid,))
        authored=bank.authoring_bundle(self.db)
        self.assertEqual(authored['assets'],[]);self.assertTrue(authored['lessons'][0]['source']['runtimeAssets']);self.assertFalse(any(x.get('type')=='media'for x in authored['lessons'][0]['prompt']))

if __name__=='__main__':unittest.main()
