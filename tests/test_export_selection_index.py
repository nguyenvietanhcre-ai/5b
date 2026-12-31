"""Source-only fixtures: index parity, invalidation, isolation and bounded work."""
import contextlib,random,unittest
from unittest.mock import patch
from backend import cdnc_bank,cdnc_variants,learning_identity,cdnc_school,cdnc_semantics
from backend import export_selection_index as index
from test_cdnc_bank import CDNCBankTests

class SelectionIndexTests(unittest.TestCase):
    def setUp(self):
        self.f=CDNCBankTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        with self.f.db:
            cdnc_bank.import_bundle(self.f.db,self.f.bundle())
            self.core=cdnc_bank.candidate_ids(self.f.db,5)[0]
            self.variant=cdnc_variants.append(self.f.db,self.core,{'id':'qa-fill','type':'FILL','level':'+3+','status':'ready','review_note':'Synthetic response fixture'})
            cdnc_variants.set_default(self.f.db,cdnc_bank.info(self.f.db,self.core)['sourceQuestionId'],self.variant)
        self.db=self.f.db
        with index._lock:index._cache.clear();index._bytes=0
    def build(self):
        while True:
            with self.db:status=index.step(self.db,5)
            if status['complete']:return
    @contextlib.contextmanager
    def read(self):
        self.db.execute('PRAGMA query_only=ON');self.db.execute('BEGIN')
        try:yield self.db
        finally:self.db.rollback();self.db.execute('PRAGMA query_only=OFF')
    def test_partial_pages_are_not_visible_and_restart_resumes(self):
        with self.db:first=index.step(self.db,5)
        self.assertFalse(first['complete'])
        with self.read()as db:self.assertIsNone(index.get(db,5))
        self.build()
        with self.read()as db:
            self.assertEqual(index.get(db,5)['defaults'],(self.variant,))
        with self.db:self.assertFalse(index.step(self.db,5)['made'])
    def test_exact_pins_default_identities_semantics_and_no_prompt_reparse(self):
        expected=cdnc_bank.candidate_metadata(self.db,5,all_variants=True)
        keys=learning_identity.keys_many(self.db,[m['versionId']for m in expected])
        with patch.object(index,'get',return_value=None):semantic=cdnc_semantics.records(self.db)
        self.build()
        with self.read()as db:
            data=index.get(db,5)
            self.assertEqual(set(data['infos']),{m['versionId']for m in expected})
            self.assertEqual(dict(data['identities']),keys)
            self.assertEqual(dict(data['semantic']),semantic)
            with patch.object(learning_identity,'normalized_prompt',side_effect=AssertionError('Full prompt was reparsed')):
                self.assertEqual(learning_identity.fresh_versions(db,-999999,[self.variant]),[self.variant])
                self.assertEqual(set(cdnc_school.candidate_infos(db,-999999)),set(data['infos']))
            with self.assertRaises(TypeError):data['infos'][self.core]['practiceLevel']='0'
    def test_source_update_invalidates_but_wallet_update_does_not(self):
        self.build()
        with self.read()as db:prior=index.get(db,5)
        with self.db:self.db.execute('UPDATE accounts SET vip_expires_at=vip_expires_at')
        with self.read()as db:self.assertIs(index.get(db,5),prior)
        with self.db:self.db.execute("UPDATE topics SET title=title||' QA' WHERE id=(SELECT topic_id FROM questions WHERE id=(SELECT question_id FROM question_versions WHERE id=?))",(self.core,))
        with self.read()as db:self.assertIsNone(index.get(db,5))
    def test_writer_cannot_publish_and_size_cap_is_enforced(self):
        self.build()
        self.db.execute('BEGIN')
        try:self.assertIsNotNone(index.get(self.db,5));self.assertEqual(index._bytes,0)
        finally:self.db.rollback()
        with patch.object(index,'CACHE_BYTES',1):
            with self.read()as db:self.assertIsNotNone(index.get(db,5));self.assertEqual(index._bytes,0)
    def test_index_does_not_store_answers_or_private_principals(self):
        self.build()
        with self.read()as db:
            data=index.get(db,5)
            self.assertEqual(set(data),{'infos','identities','semantic','defaults'})
            self.assertFalse(any(k in repr(data)for k in ('expected_value','student_id','grading_rule_json','solution_markdown')))

class SymmetricFallbackTests(unittest.TestCase):
    def item(self,i,level,typ='ESSAY',core=None):return {'versionId':i,'coreId':core or str(i),'sourceQuestionId':core or str(i),'topicKey':'CD04_02','questionType':typ,'practiceLevel':level,'thinkingTag':'trick'}
    def bp(self,levels):return {'school_code':'QA','slots':[{'pos':i+1,'type':'ESSAY','level':level,'sub_topics':['CD04_02']}for i,level in enumerate(levels)]}
    def test_exact_plus3_is_kept_and_plus3plus_only_replaces_when_needed(self):
        from backend import cdnc_assembly as a
        data={i:self.item(i,l)for i,l in enumerate(['+3','+3+'],1)}
        chosen,audit=a.allocate(self.bp(['+3']),data,{},rng=random.Random(1))
        self.assertEqual(chosen,{1:1});self.assertEqual(audit['fallbackCount'],0)
        chosen,audit=a.allocate(self.bp(['+3']),{2:data[2]}, {},rng=random.Random(1))
        self.assertEqual(chosen,{1:2});self.assertEqual(audit['fallbackCount'],1)
        self.assertEqual(audit['levels'][0]['selected'],'+3+')
    def test_mixed_exact_assignment_does_not_consume_other_slots_only_core(self):
        from backend import cdnc_assembly as a
        infos={1:self.item(1,'+3'),2:self.item(2,'+3+')}
        chosen,audit=a.allocate(self.bp(['+3','+3+']),infos,{},rng=random.Random(7))
        self.assertEqual(chosen,{1:1,2:2});self.assertEqual(audit['fallbackCount'],0)
    def test_compaction_keeps_feasibility_and_rare_variant_capabilities(self):
        from backend import cdnc_assembly as a
        infos={i:self.item(i,'+3')for i in range(1,301)}
        infos[1000]=self.item(1000,'+3+','FILL','rare');infos[1001]=self.item(1001,'+3+','ESSAY','rare')
        b=self.bp(['+3']*8+['+3+']);b['slots'][-1]['type']='FILL'
        compact=a.compact_candidates(b,infos,{},random.Random(2))
        self.assertLessEqual(len(compact),11);self.assertIn(1000,compact);self.assertIn(1001,compact)
        chosen,audit=a.allocate(b,infos,{},rng=random.Random(2));self.assertEqual(len(chosen),9);self.assertEqual(audit['fallbackCount'],0)

if __name__=='__main__':unittest.main()
