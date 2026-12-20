import unittest
from types import SimpleNamespace as NS
from unittest import mock

import menu_chat
from chat import ChatEvent, Passage, UNKNOWN
from menu_flow import ChatState


def decision(query='basura'):
    return NS(kind='answer', query=query, language='taglish', mode='concise', sources=(), suggestions=())


class SmartSuggestionTests(unittest.TestCase):
    def run_chat(self, events, **patches):
        state = ChatState()
        with mock.patch.object(menu_chat, 'stream_answer', lambda *a, **k: iter(events)), \
             mock.patch.object(menu_chat.kb_retrieval, 'suggest_for', patches.get('suggest', lambda *a, **k: [])), \
             mock.patch.object(menu_chat.kb_retrieval, 'related_for', patches.get('related', lambda *a, **k: [])):
            out = list(menu_chat.stream_menu_answer(decision(), state, object(), object()))
        return state, out

    def test_no_match_offers_real_questions_not_the_category_menu(self):
        state, out = self.run_chat([ChatEvent('text', UNKNOWN), ChatEvent('done')], suggest=lambda *a, **k: ['Kailan ang koleksyon ng basura?'])
        text = ''.join(e.text for e in out if e.kind == 'text')
        done = [e for e in out if e.kind == 'done'][0]
        self.assertEqual(done.suggestions, ('Kailan ang koleksyon ng basura?',))
        self.assertIn('Baka isa ito', text)
        self.assertNotIn('1.', text)  # no numbered category menu
        self.assertEqual(state.current_step, 'answer')
        self.assertTrue(any(e.kind == 'unanswered' for e in out))

    def test_no_match_and_no_suggestions_still_falls_back_to_the_menu(self):
        state, out = self.run_chat([ChatEvent('text', UNKNOWN), ChatEvent('done')])
        self.assertEqual(state.current_step, 'categories')

    def test_answers_carry_related_questions_from_the_documents(self):
        passage = Passage(1, 'text', 'Ordinance', 1, 0.9, 'sec-abc')
        _, out = self.run_chat([ChatEvent('text', 'PHP 50 [1].'), ChatEvent('done', sources=(passage,), suggestions=('guessed topic',))],
                               related=lambda *a, **k: ['Ano ang requirements?', 'Gaano katagal?'])
        self.assertEqual([e for e in out if e.kind == 'done'][0].suggestions, ('Ano ang requirements?', 'Gaano katagal?'))

    def test_answers_keep_old_suggestions_when_no_related_questions_exist(self):
        _, out = self.run_chat([ChatEvent('text', 'PHP 50 [1].'), ChatEvent('done', suggestions=('guessed topic',))])
        self.assertEqual([e for e in out if e.kind == 'done'][0].suggestions, ('guessed topic',))


if __name__ == '__main__':
    unittest.main()
