import os
from unittest import mock
import unittest
from unittest.mock import MagicMock, patch
from menu_flow import ChatState, handle_message, classify_intent
from menu_chat import stream_menu_answer
from chat import ChatEvent, Passage
from retrieval_pipeline import normalize_message

class IntentRouterTests(unittest.TestCase):
    def test_mixed_greeting_still_routes_question_to_retrieval(self):
        state=ChatState(); decision=handle_message(normalize_message('hello bossing, anong puwedeng gawin kapag maingay dito?'),state)
        self.assertEqual(decision.kind,'answer'); self.assertIn('maingay',decision.query.lower())

    def test_small_talk_skips_lookup(self):
        state=ChatState(); self.assertEqual(classify_intent('who are you?',state),'chitchat')
        self.assertEqual(handle_message('who are you?',state).kind,'chitchat')

    def test_resident_wording_maps_to_topics(self):
        for question,topic in [('What are the quiet hours?','noise'),('How do I report a stray dog?','animal_control'),('Who do I call in an emergency?','contact_details')]:
            with self.subTest(question=question):
                state=ChatState(); decision=handle_message(question,state)
                self.assertEqual(decision.kind,'answer'); self.assertEqual(state.selected_topic,topic)

    def test_typo_taglish_noise_reaches_lookup(self):
        state=ChatState(); decision=handle_message(normalize_message('maengay d2 ano pde gawin?'),state)
        self.assertEqual(decision.kind,'answer'); self.assertEqual(state.selected_topic,'noise')

    def test_number_and_ordinal_follow_current_topics(self):
        state=ChatState(); handle_message('1',state)
        decision=handle_message('what about the second one?',state)
        self.assertEqual(decision.kind,'answer'); self.assertEqual(state.selected_topic,'residency')

    def test_related_topic_followup_rewrites_from_session_context(self):
        state=ChatState(current_step='answer',opened=True,last_related_topics=['What are clearance requirements?','What are the quiet hours?'])
        decision=handle_message('what about the second one?',state)
        self.assertEqual(decision.intent,'follow_up'); self.assertEqual(decision.query,'What are the quiet hours?')

    @mock.patch.dict('os.environ', {'BB_FREE_CHAT': '0'})

    def test_short_detail_question_asks_once_with_clickable_service_choices(self):
        state=ChatState(); decision=handle_message('requirements po?',state)
        self.assertEqual(decision.kind,'clarify'); self.assertEqual(len(decision.suggestions),4)
        self.assertNotIn('requirements po',decision.text.lower())

    def test_obvious_unrelated_request_skips_lookup_and_resets_navigation(self):
        state=ChatState(); handle_message('1',state)
        decision=handle_message('Write a poem about the moon.',state)
        self.assertEqual(decision.intent,'out_of_scope'); self.assertEqual(state.current_step,'categories')
        with patch('menu_chat.stream_answer') as lookup:
            list(stream_menu_answer(decision,state,MagicMock(),MagicMock()))
        lookup.assert_not_called()

    def test_related_questions_are_returned_separately_from_answer_text(self):
        state=ChatState(); decision=handle_message('What are quiet hours?',state)
        source=Passage(1,'Quiet hours are 10 PM to 6 AM.','noise.txt',None,.8,'chunk-1')
        def reply(*args,**kwargs):
            yield ChatEvent('text','Quiet hours are 10 PM to 6 AM. [1]\n\nRelated topics:\n- How are noise complaints handled? [1]\n\nSources:\n[1] noise.txt')
            yield ChatEvent('done',sources=(source,),suggestions=('How are noise complaints handled?', 'How are noise complaints handled?'))
        with patch('menu_chat.stream_answer',side_effect=reply):
            events=list(stream_menu_answer(decision,state,MagicMock(),MagicMock()))
        self.assertEqual(events[-1].suggestions,('How are noise complaints handled?',))
        self.assertNotIn('Related topics:',events[0].text)
        self.assertEqual(state.last_related_topics,['How are noise complaints handled?'])

if __name__=='__main__': unittest.main()
