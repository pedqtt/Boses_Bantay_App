import unittest
from types import SimpleNamespace

import answer_cache
from chat import ChatEvent, UNKNOWN


def passage(pid, content):
    return SimpleNamespace(source_id=pid, content=content)


class AnswerCacheTests(unittest.TestCase):
    def setUp(self):
        answer_cache.clear()

    def test_same_question_and_documents_hit_but_changed_document_misses(self):
        docs = [passage('chunk-1', 'Deposit is PHP 200.')]
        key = answer_cache.make_key('m', 'How much is the deposit?', 'english', 'concise', docs)
        events = [ChatEvent('text', 'PHP 200 [1]'), ChatEvent('done', sources=(docs[0],))]
        answer_cache.put(key, events)
        self.assertEqual(answer_cache.get(answer_cache.make_key('m', 'how much is the deposit', 'english', 'concise', docs)), events)
        edited = [passage('chunk-1', 'Deposit is PHP 300.')]
        self.assertIsNone(answer_cache.get(answer_cache.make_key('m', 'How much is the deposit?', 'english', 'concise', edited)))
        self.assertIsNone(answer_cache.get(answer_cache.make_key('m', 'How much is the deposit?', 'tagalog', 'concise', docs)))

    def test_only_verified_cited_answers_are_cacheable(self):
        docs = [passage('chunk-1', 'x')]
        self.assertTrue(answer_cache.is_verified([ChatEvent('text', 'Fact [1]'), ChatEvent('done', sources=(docs[0],))], docs))
        self.assertFalse(answer_cache.is_verified([ChatEvent('text', UNKNOWN), ChatEvent('done')], docs))
        self.assertFalse(answer_cache.is_verified([ChatEvent('text', 'Fact'), ChatEvent('done')], docs))


if __name__ == '__main__':
    unittest.main()
