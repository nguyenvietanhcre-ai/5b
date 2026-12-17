import unittest
from types import SimpleNamespace
from unittest.mock import patch
from test_storage import Connection
from bounded_public_metadata import cache_tag,cache_parameters,compact_rows,TAG


class PublicMetadataAdapterTests(unittest.TestCase):
    def test_physical_tag_mapping_is_shared_by_presence_and_parameter_adapter(self):
        logical='["sgk-rows",5]';physical='["'+TAG+'",5]'
        self.assertEqual(cache_tag(logical),physical)
        self.assertEqual(Connection(SimpleNamespace()).public_metadata_tag(logical),physical)
        self.assertEqual(cache_parameters('SELECT payload_json FROM public_metadata_snapshots_v1 WHERE tag=?',(logical,)),(physical,))
        self.assertEqual(cache_tag(physical),physical)
        self.assertEqual(cache_tag('["lessons",5]'),'["lessons",5]')
    def test_compact_sgk_queries_accept_and_scope_the_selected_lesson(self):
        from backend import sgk_free_bank as bank
        calls=[]
        class Reader:
            def execute(self,sql,parameters=()):calls.append((sql,parameters));return[]
        with patch.object(bank,'active',return_value=True),patch.object(bank,'editorial',return_value=False),patch('backend.question_feedback.exclusions',return_value=(set(),set())):
            self.assertEqual(compact_rows(Reader(),5,lesson='g5-sgk-b12'),[])
        self.assertEqual(len(calls),1);self.assertIn("json_each(s.metadata_json,'$.lessonKeys')",calls[0][0]);self.assertEqual(calls[0][1][-1],'g5-sgk-b12')
