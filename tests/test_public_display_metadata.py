import unittest
from unittest.mock import patch
import test_practice_unlocks_v2 as fixtures
from backend import platform_api as api,public_metadata,practice_options,practice_inventory_cache as cache


class PublicDisplayMetadataTests(unittest.TestCase):
    def setUp(self):fixtures.PracticeUnlockTests.setUp(self)

    def test_evicted_ram_uses_durable_display_without_scanning_the_bank(self):
        public_metadata.warm(self.path,grades=(5,))
        with api.connect(self.path)as db:
            expected=public_metadata.lookup(db,practice_options.display_tag(5))
            self.assertIsNotNone(public_metadata.lookup(db,practice_options.SCHOOL_TAG))
        self.assertIsNotNone(expected)
        with cache._lock:cache._cache.clear()
        with patch.object(practice_options,'display',side_effect=AssertionError('No source scan after RAM eviction')),patch.object(practice_options,'_schools',side_effect=AssertionError('No paper scan after RAM eviction')):
            result=self.client.call('practice-options')
        for field in ('sgk','schools','advancedTopics','validation'):self.assertEqual(result[field],expected[field])

    def test_new_source_epoch_does_not_reuse_old_durable_display(self):
        public_metadata.warm(self.path,grades=(5,))
        with api.connect(self.path,True)as db:db.execute('UPDATE practice_inventory_revision_v1 SET generation=generation+1 WHERE id=1')
        with cache._lock:cache._cache.clear()
        replacement={'validation':'on-action','sgk':{'grade':5},'schools':[],'advancedTopics':[]}
        with patch.object(practice_options,'display',return_value=replacement)as build:
            result=self.client.call('practice-options')
        build.assert_called_once()
        self.assertEqual(result['sgk'],replacement['sgk'])
