import copy,random,unittest
from unittest.mock import patch
from backend import cdnc_assembly as assembly,cdnc_semantics as sem

class FlexibleAssemblyTests(unittest.TestCase):
 def bp(self,slots):return {'school_code':'QA','slots':[{'pos':i+1,'type':typ,'level':level,'sub_topics':['CD02_01']}for i,(typ,level)in enumerate(slots)]}
 def item(self,vid,topic,level,typ='FILL',core=None):return {'versionId':vid,'coreId':core or str(vid),'sourceQuestionId':core or str(vid),'topicKey':topic,'practiceLevel':level,'questionType':typ,'thinkingTag':None}
 def run_selection(self,b,items,profile=None,seed=3):
  infos={x['versionId']:x for x in items};semantic={x['coreId']:sem.native(x['topicKey'])for x in items}
  with patch.object(assembly,'policy',return_value={'version':'qa','presenceThreshold':.8,'minimumIndependentYears':3,'schools':{'QA':profile or{}}}):
   return assembly.allocate(b,infos,semantic,rng=random.Random(seed))
 def test_unseen_topic_is_eligible_and_slot_keeps_response_type(self):
  b=self.bp([('FILL','+1')]);m=self.item(1,'CD06_03','+1');selected,audit=self.run_selection(b,[m]);self.assertEqual(selected,{1:1});self.assertEqual(audit['fallbackCount'],0)
  self.assertIsNone(self.run_selection(b,[self.item(2,'CD06_03','+1','MCQ')])[0])
 def test_prioritizes_exact_plus3plus_then_falls_back_without_relabel(self):
  b=self.bp([('ESSAY','+3+')]);b['slots'][0]['thinking_tag']='trick'
  hard=self.item(1,'CD12_01','+3+','ESSAY');hard['thinkingTag']='trick';easy=self.item(2,'CD08_01','+3','ESSAY')
  chosen,audit=self.run_selection(b,[hard,easy]);self.assertEqual(chosen,{1:1});self.assertEqual(audit['fallbackCount'],0)
  chosen,audit=self.run_selection(b,[easy]);self.assertEqual(chosen,{1:2});self.assertEqual(audit['levels'],[{'position':1,'preferred':'+3+','selected':'+3'}]);self.assertEqual(easy['practiceLevel'],'+3')
  self.assertIsNone(self.run_selection(b,[self.item(3,'CD08_01','+2','ESSAY')])[0])
 def test_variants_are_one_original_and_global_selection_reserves_rare_core(self):
  b=self.bp([('FILL','+3+'),('ESSAY','+3+')]);items=[self.item(1,'CD08_01','+3+','FILL','shared'),self.item(2,'CD08_01','+3+','ESSAY','shared'),self.item(3,'CD07_01','+3+','FILL','second'),self.item(4,'CD04_01','+3','ESSAY','fallback')]
  selected,audit=self.run_selection(b,items);self.assertEqual(selected[2],2);self.assertEqual(selected[1],3);self.assertEqual(audit['fallbackCount'],0)
 def test_preserves_high_frequency_triangle_and_motion_despite_skewed_stock(self):
  b=self.bp([('FILL','+1')]*5);items=[self.item(i,'CD02_01','+1')for i in range(1,45)]+[self.item(60,'CD08_01','+1'),self.item(61,'CD07_01','+1')]
  profile={'featurePresence':{f:{'independentYears':5,'observedRate':1.0}for f in ['geometry','triangle','motion']}}
  selected,audit=self.run_selection(b,items,profile);self.assertIn(60,selected.values());self.assertIn(61,selected.values());self.assertEqual(audit['unavailablePresence'],[])
  selected,audit=self.run_selection(b,items[:-1],profile);self.assertEqual(len(selected),5);self.assertIn('motion',audit['unavailablePresence'])
 def test_conditional_response_level_preferences_affect_where_topics_appear(self):
  b=self.bp([('ESSAY','+2'),('FILL','+2')]);items=[self.item(1,'CD08_01','+2','ESSAY','geo'),self.item(2,'CD08_01','+2','FILL','geo'),self.item(3,'CD02_01','+2','ESSAY','number'),self.item(4,'CD02_01','+2','FILL','number')]
  profile={'conditionalMajorCounts':{'ESSAY|+2':{'CD08':100},'FILL|+2':{'CD02':100}}}
  for seed in range(10):self.assertEqual(self.run_selection(b,items,profile,seed)[0],{1:1,2:4})
 def test_sparse_source_does_not_invent_a_universal_eighty_percent_rule(self):
  b=self.bp([('FILL','0')]);profile={'featurePresence':{'motion':{'independentYears':1,'observedRate':1.0}}}
  chosen,audit=self.run_selection(b,[self.item(1,'CD02_01','0')],profile);self.assertEqual(audit['requestedPresence'],[])
 def test_recent_topic_use_rotates_next_paper_without_lowering_level(self):
  b=self.bp([('FILL','+1')]);items=[self.item(1,'CD02_01','+1'),self.item(2,'CD06_01','+1')];infos={m['versionId']:m for m in items};semantic={m['coreId']:sem.native(m['topicKey'])for m in items}
  with patch.object(assembly,'policy',return_value={'version':'qa','presenceThreshold':.8,'minimumIndependentYears':3,'schools':{}}):
   chosen,_=assembly.allocate(b,infos,semantic,rng=random.Random(0),usage={'FILL|+1|CD02_01':4});self.assertEqual(chosen,{1:2})

class SemanticSafetyTests(unittest.TestCase):
 def test_unsupported_number_line_and_year_leap_are_not_matched_by_broad_codes(self):
  source=sem.source({'problem':'Hỗn số ở điểm D trên trục số là bao nhiêu?'},['clc-ps'])
  self.assertFalse(sem.compatible(source,'CD02_06',sem.native('CD02_06','So sánh hai phân số')['features']))
  source=sem.source({'problem':'Sinh nhật năm 2020 là thứ Ba; năm nhuận có bao nhiêu ngày?'},['clc-dd'])
  self.assertFalse(sem.compatible(source,'CD02_03',sem.native('CD02_03','Dãy hình lặp lại')['features']))
 def test_historical_prime_namespace_is_not_fraction_remediation(self):
  spec=sem.source({'problem':'Rút gọn một phân số.'},['clc-ps']);self.assertNotIn('CD01_04',spec['topics'])
 def test_known_triangle_and_motion_concepts_are_not_dependent_on_stem_wording(self):
  self.assertIn('triangle',sem.native('CD08_01')['features']);self.assertIn('motion',sem.native('CD07_01')['features'])
 def test_map_scale_and_surface_area_do_not_recommend_unrelated_same_group_items(self):
  source=sem.source({'problem':'Bản đồ tỉ lệ 1:20000, tính khoảng cách.'},['clc-dd'])
  self.assertFalse(sem.compatible(source,'CD13_04',sem.native('CD13_04','Đổi 2 giờ ra phút')['features']))
  source=sem.source({'problem':'Tính diện tích toàn phần hình lập phương.'},['clc-hk'])
  self.assertFalse(sem.compatible(source,'CD10_01',sem.native('CD10_01','Tính thể tích hộp')['features']))
