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

    def test_what_happened_is_logged_and_the_question_is_kept_only_when_nothing_answers_it(self):
        import time
        db = FakeDb([{'section_id': 'weak', 'document_title': 'X', 'heading': 'h', 'context_header': 'X', 'content': 'weak', 'page_start': None, 'best_similarity': 0.01}])
        self.assertEqual(kb_retrieval.retrieve_v2('How do I get a moon permit?', db, models(), 4, 0.2), ())
        good = FakeDb([{'section_id': 'abc', 'document_title': 'D', 'heading': 'h', 'context_header': 'D', 'content': 'text', 'page_start': 1, 'best_similarity': 0.9}])
        kb_retrieval.retrieve_v2('clearance fee', good, models(), 4, 0.2)
        time.sleep(0.4)
        miss = [a for n, a in db.calls if n == 'kb_log_query'][0]
        hit = [a for n, a in good.calls if n == 'kb_log_query'][0]
        self.assertEqual((miss['p_outcome'], 'moon permit' in miss['p_question']), ('not_documented', True))
        self.assertEqual((hit['p_outcome'], hit['p_question'], hit['p_section_ids']), ('answered', '', ['abc']))

    def test_smart_suggestions_are_real_questions_and_never_break_a_chat(self):
        from types import SimpleNamespace as NS
        passage = NS(source_id='sec-abc')

        class Db:
            def __init__(self, table): self.table, self.calls = table, []
            def rpc(self, name, args):
                self.calls.append(name)
                rows = self.table[name]
                if isinstance(rows, Exception): raise rows
                return NS(execute=lambda: NS(data=rows))

        db = Db({'kb_suggest': [{'question': 'Kailan ang koleksyon ng basura?', 'similarity': 0.7},
                                {'question': 'Weak unrelated question here', 'similarity': 0.1},
                                {'question': 'basura', 'similarity': 0.9}],
                 'kb_related': [{'question': 'Magkano ang multa sa pagsunog?'}, {'question': 'Magkano ang multa sa pagsunog?'}],
                 'kb_starters': [{'question': 'Magkano ang barangay clearance?'}]})
        self.assertEqual(kb_retrieval.suggest_for('basura', 'taglish', db, models()), ['Kailan ang koleksyon ng basura?'])
        self.assertEqual(kb_retrieval.related_for([passage], 'taglish', db), ['Magkano ang multa sa pagsunog?'])
        self.assertEqual(kb_retrieval.starters('taglish', db), ['Magkano ang barangay clearance?'])
        self.assertEqual(kb_retrieval.related_for([NS(source_id='12')], 'taglish', db), [])  # no section ids, no call
        broken = Db({'kb_suggest': RuntimeError('down'), 'kb_related': RuntimeError('down'), 'kb_starters': RuntimeError('down')})
        self.assertEqual((kb_retrieval.suggest_for('x', 'english', broken, models()), kb_retrieval.related_for([passage], 'english', broken),
                          kb_retrieval.starters('english', broken)), ([], [], []))
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {'BB_SMART_SUGGESTIONS': '0'}):
            self.assertEqual(kb_retrieval.starters('english', db), [])

    def test_approved_tagalog_wording_rides_along_with_its_section(self):
        db = FakeDb([{'section_id': 'abc', 'document_title': 'D', 'heading': 'Fees', 'context_header': 'D > Fees', 'content': 'Clearance fee is PHP 50.',
                      'page_start': 1, 'best_similarity': 0.9, 'summary_tl': 'PHP 50 po ang bayad sa barangay clearance.'}])
        passage = kb_retrieval.retrieve_v2('Magkano ang clearance?', db, models(), 4, 0.2, log=False)[0]
        self.assertTrue(passage.content.endswith('Approved Tagalog wording: PHP 50 po ang bayad sa barangay clearance.'))
        self.assertIn('Clearance fee is PHP 50.', passage.content)

    def test_default_index_format_is_v2(self):
        self.assertEqual(config.INDEX_FORMAT, 'v2')  # v1 stays available as INDEX_FORMAT=v1


if __name__ == '__main__':
    unittest.main()
