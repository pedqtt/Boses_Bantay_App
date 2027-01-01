import io
import json
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from mobile_api import APIError, MobileChat, Resident
from sessions import SessionAccessDenied
from bot_client import BotClient, BotUnavailable, redact_personal_text

SID = 'a' * 32 + '.' + 'b' * 64
OTHER = 'c' * 32 + '.' + 'd' * 64
BODY = {'text': 'Ang bayad ay **₱50**.\n\n**Mga kailangan:**\n- Valid ID\n\nSource: Charter.pdf p.2', 'language': 'tl',
        'sources': [{'document': 'Charter.pdf', 'page': 2, 'excerpt': '[Charter > Clearance]\nFee: ₱50'}]}


def answering(body, seen):
    def opener(request, timeout=None):
        seen.append(json.loads(request.data))
        return io.BytesIO(json.dumps(body).encode())
    return opener


class BotClientTests(unittest.TestCase):
    def test_reply_has_the_shape_the_app_reads(self):
        reply = BotClient(opener=answering(BODY, [])).ask('s', 'magkano?')
        self.assertEqual(reply['answer'], 'Ang bayad ay ₱50.\n\nMga kailangan:\n- Valid ID')
        self.assertEqual(reply['sources'], [{'id': 1, 'documentTitle': 'Charter.pdf', 'section': 'pahina 2', 'excerpt': 'Fee: ₱50'}])
        self.assertEqual((reply['language'], reply['status']), ('tagalog', 'answer'))

    def test_history_is_per_chat_short_and_expires(self):
        now, seen = [0], []
        client = BotClient(opener=answering(BODY, seen), clock=lambda: now[0])
        for n in range(12):
            client.ask('one', f'q{n}')
        client.ask('two', 'other resident')
        self.assertEqual(seen[-1]['history'], [])
        self.assertEqual(len(client.history('one')), 20)  # the last 10 questions and answers
        self.assertEqual(client.history('one')[0]['content'], 'q2')
        now[0] = 1801
        self.assertEqual(client.history('one'), [])

    def test_off_and_too_slow_are_different(self):
        with self.assertRaises(BotUnavailable):
            BotClient(opener=MagicMock(side_effect=URLError(ConnectionRefusedError()))).ask('s', 'q')
        for slow in (TimeoutError(), URLError(TimeoutError())):
            with self.assertRaises(TimeoutError):
                BotClient(opener=MagicMock(side_effect=slow)).ask('s', 'q')

    def test_the_sign_in_goes_along_and_only_when_there_is_one(self):
        headers = []
        def opener(request, timeout=None):
            headers.append(request.get_header('Authorization'))
            return io.BytesIO(json.dumps(BODY).encode())
        BotClient(opener=opener).ask('s', 'q', 'resident-token')
        BotClient(opener=opener).ask('s', 'q')
        self.assertEqual(headers, ['Bearer resident-token', None])

    def test_an_opened_card_is_remembered_once(self):
        turns = [{'role': 'user', 'content': 'Tungkol saan ang Resolution 355?'}, {'role': 'assistant', 'content': 'Tungkol sa hearings.'}]
        client = BotClient(opener=answering(turns, []))
        client.opened('k', 'a' * 16); client.opened('k', 'a' * 16)
        self.assertEqual(client.history('k'), turns)

    def test_starters_are_optional(self):
        self.assertEqual(BotClient(opener=answering(['a?', 'b?', 1, 'c?', 'd?', 'e?'], [])).starters('t'), ['a?', 'b?', 'c?', 'd?'])
        self.assertEqual(BotClient(opener=MagicMock(side_effect=TimeoutError())).starters('t'), [])

    def test_personal_details_are_removed_but_service_questions_stay(self):
        for question in ('What ID requirements apply?', 'What is the address of the Barangay Hall?'):
            self.assertEqual(redact_personal_text(question), question)
        text = redact_personal_text('My name is Alice Example. Clearance fee? ID: AB123456789; email alice@example.test')
        for value in ('Alice Example', 'AB123456789', 'alice@example.test'):
            self.assertNotIn(value, text)


class MobileChatTests(unittest.TestCase):
    def engine(self, bot, store=None):
        store = store or MagicMock()
        return MobileChat(None, b'', bot, resident_store_factory=lambda token: store), store

    def test_fee_answers_can_be_checked_for_corrections(self):
        seen = []
        bot = BotClient(opener=answering([{'index': 0, 'state': 'checking', 'text': None}], seen))
        engine, store = self.engine(bot)
        item = {'question': 'Clearance fee? call 09171234567', 'fees': ['₱50'], 'at': 1, 'name': 'Ana'}
        self.assertEqual(engine.corrections({'answers': [item]})['corrections'][0]['state'], 'checking')
        self.assertNotIn('09171234567', json.dumps(seen))
        self.assertEqual(set(seen[0]['answers'][0]), {'question', 'fees', 'at'})
        store.save.assert_not_called()
        self.assertEqual(engine.corrections({'answers': []}), {'corrections': []})
        for bad in (None, [item] * 11, [{**item, 'question': ''}], [{**item, 'at': 'now'}], [{**item, 'fees': [1]}], ['x']):
            with self.assertRaises(APIError):
                engine.corrections({'answers': bad})

    def test_personal_details_are_removed_and_session_is_kept_alive(self):
        seen = []
        engine, store = self.engine(BotClient(opener=answering(BODY, seen)))
        reply = engine.reply({'session_id': SID, 'query': 'call me at 09171234567'}, resident=Resident('u', 't'))
        self.assertNotIn('09171234567', json.dumps(seen))
        self.assertEqual(reply['session_id'], SID)
        store.save.assert_called_once()

    def test_someone_elses_session_never_reaches_the_bot(self):
        seen, store = [], MagicMock()
        store.load.side_effect = SessionAccessDenied('no')
        engine, _ = self.engine(BotClient(opener=answering(BODY, seen)), store)
        with self.assertRaises(SessionAccessDenied):
            engine.reply({'session_id': OTHER, 'query': 'magkano?'}, resident=Resident('u', 't'))
        self.assertEqual(seen, [])

    def test_a_bot_that_is_off_says_so_and_can_be_retried(self):
        engine, _ = self.engine(BotClient(opener=MagicMock(side_effect=URLError(ConnectionRefusedError()))))
        with self.assertRaises(APIError) as caught:
            engine.reply({'session_id': SID, 'query': 'magkano?'}, resident=Resident('u', 't'))
        self.assertEqual(caught.exception.status, 503)

    def test_slow_bot_asks_to_retry(self):
        engine, _ = self.engine(BotClient(opener=MagicMock(side_effect=TimeoutError())))
        with self.assertRaises(APIError) as caught:
            engine.reply({'session_id': SID, 'query': 'magkano?'}, resident=Resident('u', 't'))
        self.assertEqual(caught.exception.status, 503)


if __name__ == '__main__':
    unittest.main()
