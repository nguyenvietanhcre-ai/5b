"""Public annotation reuse stays bounded, revision-bound and isolated."""
import unittest
from unittest.mock import patch
from backend import question_annotations as cache

class AnnotationCacheTests(unittest.TestCase):
 def setUp(self):
  with cache._lock:cache._cache.clear();cache._bytes=0
  self.addCleanup(self.clear)
  cdnc=patch('backend.cdnc_bank.annotate');cdnc.start();self.addCleanup(cdnc.stop)
 def clear(self):
  with cache._lock:cache._cache.clear();cache._bytes=0
 def source(self,db,vid,value,submitted=False):
  value.update(promptLines=['Nguồn '+str(vid)],optionDisplayByValue={'a':'Một','b':'Hai'})
  if submitted:value['summary']='Lời giải'
 def test_whole_cohort_warm_reuse_and_personal_copy_isolation(self):
  with patch.object(cache,'_key',return_value=('same-source',)),patch('backend.curriculum_samples.annotate'),patch('backend.sgk_free_bank.annotate',side_effect=self.source)as build:
   reader=cache.Snapshot(None)
   for submitted in (False,True):
    for vid in range(5300):reader.apply(vid,{},submitted)
   self.assertEqual(build.call_count,10600)
   for vid in range(5300):
    question={'options':['b','a'],'answers':{'1':'private'}};reader.apply(vid,question,True)
    self.assertEqual(question['optionDisplay'],['Hai','Một'])
    question['promptLines'][0]='changed'
   self.assertEqual(build.call_count,10600)
   fresh={};reader.apply(0,fresh,True);self.assertEqual(fresh['promptLines'],['Nguồn 0']);self.assertNotIn('answers',fresh)
 def test_revision_and_submission_mode_do_not_share_entries(self):
  with patch.object(cache,'_key',side_effect=[('rev1',),('rev2',)]),patch('backend.curriculum_samples.annotate'),patch('backend.sgk_free_bank.annotate',side_effect=self.source)as build:
   first=cache.Snapshot(None);draft={};first.apply(1,draft);review={};first.apply(1,review,True)
   cache.Snapshot(None).apply(1,{})
   self.assertEqual(build.call_count,3);self.assertNotIn('summary',draft);self.assertEqual(review['summary'],'Lời giải')
 def test_entry_and_byte_budgets_evict_without_losing_current_result(self):
  with patch.object(cache,'_key',return_value=('s',)),patch.object(cache,'LIMIT',2),patch.object(cache,'MAX_BYTES',160),patch('backend.curriculum_samples.annotate'),patch('backend.sgk_free_bank.annotate',side_effect=self.source):
   reader=cache.Snapshot(None)
   for vid in range(8):
    question={};reader.apply(vid,question,True);self.assertEqual(question['summary'],'Lời giải')
    self.assertLessEqual(len(cache._cache),2);self.assertLessEqual(cache._bytes,160)
   self.assertEqual(cache._bytes,sum(value[1]for value in cache._cache.values()))
 def test_oversized_public_annotation_is_returned_but_not_retained(self):
  with patch.object(cache,'_key',return_value=('s',)),patch.object(cache,'MAX_BYTES',1),patch('backend.curriculum_samples.annotate'),patch('backend.sgk_free_bank.annotate',side_effect=self.source)as build:
   reader=cache.Snapshot(None);question={};reader.apply(1,question,True);reader.apply(1,{},True)
   self.assertIn('summary',question);self.assertEqual(build.call_count,2);self.assertEqual(cache._bytes,0);self.assertFalse(cache._cache)
