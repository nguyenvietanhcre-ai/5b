"""Action/pool/grade filtering preserves admission, nonce, rollback and races."""
import os,unittest
from types import SimpleNamespace
from unittest.mock import patch
from backend.arena_candidate_reads import select_candidates
import test_arena_batch_admission as admission
from backend import arena_candidate_reads as batch

class Selection(unittest.TestCase):
 def rooms(self):
  good={'id':'good','code':'GOOD','status':'waiting','grade':5,'difficulty':0,'scope':'weekly','public':True,'players':{1:{}}}
  rows=[good,{**good,'id':'grade','code':'GRADE','grade':4},{**good,'id':'pool','code':'POOL','sourcePool':'local-test'},
   {**good,'id':'scope','code':'SCOPE','scope':'all'},{**good,'id':'private','code':'PRIV','public':False},
   {**good,'id':'full','code':'FULL','players':{1:{},2:{}}},{**good,'id':'active','code':'LIVE','status':'playing'}]
  return SimpleNamespace(rooms={r['code']:r for r in rows})
 def test_quick_filters_before_metadata_and_preserves_order(self):
  with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'1'}):
   self.assertEqual([r['id']for r in select_candidates(self.rooms(),'quick',{},5,'legacy')],['good'])
 def test_private_join_keeps_target_even_if_grade_pool_or_scope_incompatible(self):
  with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'1'}):
   for code in('priv','pool','grade','scope'):
    with self.subTest(code=code):self.assertEqual(len(select_candidates(self.rooms(),'join',{'code':code},5,'legacy')),1)
 def test_create_needs_no_candidate_policy_reads(self):
  with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'1'}):self.assertEqual(select_candidates(self.rooms(),'create',{},5,'legacy'),[])
 def test_flag_rollback_and_unknown_action_keep_all_waiting_rooms(self):
  with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'0'}):self.assertEqual(len(select_candidates(self.rooms(),'quick',{},5,'legacy')),6)
  with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'1'}):self.assertEqual(len(select_candidates(self.rooms(),'challenge',{},5,'legacy')),6)
 def test_legacy_malformed_metadata_selects_original_reader(self):
  arena=self.rooms();del arena.rooms['GRADE']['scope']
  with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'1'}):self.assertEqual(len(select_candidates(arena,'quick',{},5,'legacy')),6)
 def test_invalid_join_code_preserves_authoritative_later_validation(self):
  with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'1'}):self.assertEqual(select_candidates(self.rooms(),'join',{'code':4},5,'legacy'),[])
 def test_create_and_join_do_not_enumerate_other_rooms(self):
  class PointLookupOnly(dict):
   def values(self):raise AssertionError('Unrelated rooms enumerated')
  arena=self.rooms();arena.rooms=PointLookupOnly(arena.rooms)
  with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'1'}):
   self.assertEqual(select_candidates(arena,'create',{},5,'legacy'),[])
   self.assertEqual(select_candidates(arena,'join',{'code':'priv'},5,'legacy')[0]['code'],'PRIV')
 def test_request_source_pool_cannot_override_server_pool(self):
  with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'1'}):
   self.assertEqual([r['id']for r in select_candidates(self.rooms(),'quick',{'sourcePool':'local-test','grade':4,'difficulty':3},5,'legacy')],['good'])

class SelectedAdmission(admission.ArenaBatchAdmissionTests):
 def setUp(self):
  super().setUp();p=patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'1'});p.start();self.addCleanup(p.stop)
 def test_incompatible_waiting_room_never_reaches_candidate_metadata(self):
  first,second=self.lobby();self.server.arena.rooms[second['code']]['grade']=4
  original=batch.candidate_view;seen=[]
  def observed(db,rooms):seen.append([r['code']for r in rooms]);return original(db,rooms)
  with patch.object(batch,'candidate_view',observed):result=self.clients[2].call('arena',{'action':'quick','scope':'weekly','requestKey':'qa-filter-foreign-grade'})
  self.assertEqual(result['code'],first['code']);self.assertTrue(seen)
  self.assertTrue(all(second['code']not in values for values in seen))
  self.assertIn(second['code'],self.server.arena.rooms)
 def test_v2_flag_rollback_preserves_live_claim_and_replay(self):
  first,_=self.lobby()
  body={'action':'quick','scope':'weekly','requestKey':'qa-v2-rollback'}
  result=self.clients[2].call('arena',body);before=self.counts()
  with patch.dict(os.environ,{'MAM_TOAN_ARENA_CANDIDATES_V2':'0'}):
   replay=self.clients[2].call('arena',body)
   self.assertEqual(replay['code'],first['code'])
   self.assertEqual(replay['gameClaim']['claimId'],result['gameClaim']['claimId'])
   self.assertEqual(self.counts(),before)
   self.assertIn('status',self.clients[0].call('arena',{'action':'state',**first}))

if __name__=='__main__':unittest.main()
