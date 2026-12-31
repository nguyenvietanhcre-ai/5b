"""Synthetic plans: freshness across variants, local repair and resumable CAS."""
import contextlib, copy, json, random, sqlite3, unittest
from unittest.mock import patch
from backend import school_paper_pool as pool, cdnc_school, cdnc_assembly as a, export_selection_index as ix


class SchoolPoolTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE practice_inventory_revision_v1(id INTEGER PRIMARY KEY,identity TEXT,generation INTEGER);INSERT INTO practice_inventory_revision_v1 VALUES(1,"synthetic",1);CREATE TABLE public_metadata_snapshots_v1(source_identity TEXT,generation INTEGER,tag TEXT,payload_json TEXT,created_at TEXT,PRIMARY KEY(source_identity,generation,tag));')
        self.bp={'school_code':'CG','slots':[{'pos':1,'type':'FILL','level':'+1','sub_topics':['CD04_02']},{'pos':2,'type':'FILL','level':'+1','sub_topics':['CD04_02']},{'pos':3,'type':'FILL','level':'+1','sub_topics':['CD04_02']}]}
        self.infos={i:{'versionId':i,'coreId':f'core-{i}','sourceQuestionId':f'core-{i}','topicKey':'CD04_02','questionType':'FILL','practiceLevel':'+1'}for i in range(1,121)}
        self.identities={i:frozenset({f'cdnc-source:core-{i}'})for i in self.infos}
        self.index={'infos':self.infos,'identities':self.identities,'semantic':{},'defaults':()}
        self.policy={'version':'synthetic-v1','minimumIndependentYears':3,'presenceThreshold':.8,'schools':{}}
        for p in [patch.object(ix,'get',return_value=self.index),patch.object(cdnc_school,'configuration',return_value=({'blueprints':[self.bp]},None,'config-1')),patch.object(a,'policy',return_value=self.policy),patch('backend.practice_schools.SCHOOLS',(('CG','cau-giay','cau-giay','Cầu Giấy'),)),patch('backend.signup_trial_pool.reserved_identities',return_value=set())]:
            p.start();self.addCleanup(p.stop)
    def plan(self,values):
        state={'version':pool.VERSION,'school':'CG','configuration':'config-1','source':['synthetic',1],'papers':[{'id':'synthetic-paper','versions':values}]}
        self.db.execute('INSERT OR REPLACE INTO public_metadata_snapshots_v1 VALUES(?,?,?,?,?)',(*pool._key(('synthetic',1),'CG'),json.dumps(state),'synthetic-time'));self.db.commit()
    def pick(self,infos=None):return pool.pick(self.db,self.bp,self.infos if infos is None else infos,{},rng=random.Random(11))
    def test_clean_plan_is_read_only_and_exact(self):
        self.plan([1,2,3]);before=self.db.total_changes
        selected,audit=self.pick();self.assertEqual(selected,{1:1,2:2,3:3});self.assertEqual(audit['mode'],'prebuilt');self.assertEqual(audit['fallbackCount'],0);self.assertEqual(self.db.total_changes,before)
    def test_one_and_two_conflicts_patch_only_the_conflicts(self):
        self.plan([1,2,3])
        for blocked in ({1},{1,2}):
            fresh={i:m for i,m in self.infos.items()if i not in blocked}
            selected,audit=self.pick(fresh)
            self.assertEqual(audit['mode'],'prebuilt-repaired');self.assertEqual(set(audit['repairedPositions']),blocked)
            for p in {1,2,3}-blocked:self.assertEqual(selected[p],p)
            self.assertFalse(blocked & set(selected.values()))
    def test_three_conflicts_use_dynamic_fallback(self):
        self.plan([1,2,3]);self.assertIsNone(self.pick({i:m for i,m in self.infos.items()if i>3}))
    def test_repair_never_swaps_to_seen_variant_of_the_same_core(self):
        self.plan([1,2,3]);self.infos[4]['coreId']='core-2';self.identities[4]=self.identities[2]
        selected,audit=self.pick({i:m for i,m in self.infos.items()if i!=1})
        self.assertNotIn(4,selected.values());self.assertEqual(len({self.infos[v]['coreId']for v in selected.values()}),3)
    def test_duplicate_canonical_aliases_in_plan_are_rejected(self):
        self.plan([1,2,3]);self.identities[3]=self.identities[1];self.assertIsNone(self.pick())
    def test_wrong_type_or_level_and_withdrawn_source_never_serve(self):
        self.plan([1,2,3]);self.infos[1]['questionType']='MCQ';self.assertIsNone(self.pick())
        self.infos[1]['questionType']='FILL';self.infos[1]['practiceLevel']='+3';self.assertIsNone(self.pick())
        self.infos.pop(1);self.assertIsNone(self.pick())
    def test_missing_exact_level_in_repair_delegates_to_global_allocator(self):
        self.plan([1,2,3]);fresh={2:self.infos[2],3:self.infos[3],4:{**self.infos[4],'practiceLevel':'+3+'}}
        self.assertIsNone(self.pick(fresh))
    def test_required_triangle_survives_repair_or_plan_is_rejected(self):
        self.policy['schools']={'CG':{'featurePresence':{'triangle':{'independentYears':3,'observedRate':1}}}}
        self.plan([1,2,3]);semantic={'core-1':{'major':'CD04','features':{'triangle'},'skills':set()}}
        self.index['semantic']=semantic
        # No replacement can keep this feature, so patch is rejected safely.
        self.assertIsNone(pool.pick(self.db,self.bp,{i:m for i,m in self.infos.items()if i!=1},semantic))
        semantic['core-4']={'major':'CD04','features':{'triangle'},'skills':set()}
        selected,_=pool.pick(self.db,self.bp,{i:m for i,m in self.infos.items()if i!=1},semantic,rng=random.Random(4));self.assertEqual(selected[1],4)
    def test_source_additions_keep_unaffected_plan_and_revision_changes_are_checked(self):
        self.plan([1,2,3]);self.db.execute('UPDATE practice_inventory_revision_v1 SET generation=1000');self.db.commit();self.assertEqual(self.pick()[1]['mode'],'prebuilt')
        pending=pool.prepare(self.db);self.db.execute('UPDATE practice_inventory_revision_v1 SET generation=1001');self.db.commit();self.assertFalse(pool.commit(self.db,pending))
    def test_configuration_version_change_rebuilds_and_never_serves_old_plan(self):
        self.plan([1,2,3])
        with patch.object(cdnc_school,'configuration',return_value=({'blueprints':[self.bp]},None,'config-2')):
            self.assertIsNone(self.pick());p=pool.prepare(self.db);self.assertEqual(p['state']['configuration'],'config-2');self.assertEqual(len(p['state']['papers']),1)
    def test_resumable_twenty_unique_plans_and_no_source_writes(self):
        for _ in range(25):
            pending=pool.prepare(self.db)
            if pending is None:break
            self.assertTrue(pool.commit(self.db,pending));self.db.commit()
        status=pool.status(self.db);self.assertTrue(status['complete']);self.assertEqual(status['schools'][0]['count'],20)
        state=json.loads(pool._read(self.db,('synthetic',1),'CG'));self.assertEqual(len({p['id']for p in state['papers']}),20)
        before=self.db.total_changes;self.assertIsNone(pool.prepare(self.db));self.assertEqual(before,self.db.total_changes)
        self.assertEqual(self.db.execute('SELECT generation FROM practice_inventory_revision_v1').fetchone()[0],1)
    def test_compare_and_swap_prevents_two_writers_overwriting(self):
        p=pool.prepare(self.db);self.assertTrue(pool.commit(self.db,p));self.assertFalse(pool.commit(self.db,p))
    def test_unprepared_index_falls_back_without_writes(self):
        self.plan([1,2,3]);before=self.db.total_changes
        with patch.object(ix,'get',return_value=None):self.assertIsNone(self.pick());self.assertIsNone(pool.prepare(self.db))
        self.assertEqual(self.db.total_changes,before)


if __name__=='__main__':unittest.main()
