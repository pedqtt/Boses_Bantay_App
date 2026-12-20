import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import config
import kb_retrieval


class FakeDb:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def rpc(self, name, args):
        self.calls.append((name, args))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.rows))


def models():
    m = MagicMock()
    m.embed.return_value = SimpleNamespace(embeddings=[[0.1] * config.QUERY_EMBED_DIMENSIONS])
    return m


class KbRetrievalTests(unittest.TestCase):
    def test_sections_become_labelled_passages_with_non_numeric_ids(self):
        db = FakeDb([{'section_id': 'abc', 'document_title': 'Noise Ordinance', 'heading': 'Section 7', 'context_header': 'Noise Ordinance › Section 7. Special Events Permit',
                      'content': 'Apply at least 3 days before.', 'page_start': 2, 'best_similarity': 0.8},
                     {'section_id': 'low', 'document_title': 'X', 'heading': 'h', 'context_header': 'X', 'content': 'weak', 'page_start': None, 'best_similarity': 0.05}])
        passages = kb_retrieval.retrieve_v2('event permit?', db, models(), 4, 0.2)
        self.assertEqual(len(passages), 1)
        self.assertEqual(passages[0].source_id, 'sec-abc')
        self.assertTrue(passages[0].content.startswith('Noise Ordinance › Section 7'))
        self.assertEqual(db.calls[0][0], 'kb_search')
        self.assertEqual(db.calls[0][1]['match_sections'], 4)

    def test_invalid_rows_raise(self):
        with self.assertRaises(ValueError):
            kb_retrieval.retrieve_v2('q', FakeDb([{'section_id': 'a', 'content': '', 'best_similarity': 0.9}]), models(), 4, 0.2)

    def test_default_index_format_is_v2(self):
        self.assertEqual(config.INDEX_FORMAT, 'v2')  # v1 stays available as INDEX_FORMAT=v1


if __name__ == '__main__':
    unittest.main()
