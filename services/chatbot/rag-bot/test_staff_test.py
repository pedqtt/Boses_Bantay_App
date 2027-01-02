"""The staff test route: one question through the public address, for signed-in Web Admin staff only.

It must be staff only, one at a time and rate limited, and it must reach the bot by the staff path
(the bot logs that as a staff test, which stays out of residents' numbers), never by the resident path.
"""
import json
import threading
import unittest
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import mobile_api
from bot_client import BotClient, BotUnavailable
from mobile_api import BoundedServer, handler_for

ORIGIN = 'https://admin.test'
STAFF, RESIDENT = 'staff-token-aaaaaaaaaaaa', 'resident-token-bbbbbbbb'


class FakeAuth:
    def staff_role(self, token):
        return 'Barangay Secretary' if token == STAFF else None
    def user_id(self, token):
        return '11111111-1111-1111-1111-111111111111' if token in {STAFF, RESIDENT} else None


class FakeBot:
    def __init__(self):
        self.asked, self.hold, self.started = [], None, threading.Event()
    def staff_ask(self, question, token):
        self.asked.append((question, token))
        self.started.set()
        if self.hold: self.hold.wait(5)
        return 'Ang bayad ay ₱50.', 'Charter.pdf page 5'
    def staff_examples(self, token):
        return ['Magkano ang cedula?', 'Paano kumuha ng clearance?']


class StaffTestRoute(unittest.TestCase):
    def setUp(self):
        self.bot = FakeBot()
        self.gap = mobile_api.STAFF_TEST_GAP
        mobile_api.STAFF_TEST_GAP = 0.3
        engine = SimpleNamespace(bot=self.bot)
        self.server = BoundedServer(('127.0.0.1', 0), handler_for(engine, '', None, [ORIGIN], resident_auth=FakeAuth(), mode='stateless'))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=5)
        mobile_api.STAFF_TEST_GAP = self.gap

    def post(self, payload, token=STAFF, origin=ORIGIN):
        headers = {'Content-Type': 'application/json'}
        if token: headers['Authorization'] = 'Bearer ' + token
        if origin: headers['Origin'] = origin
        try:
            with urlopen(Request(self.base + '/api/staff-test', data=json.dumps(payload).encode(), headers=headers), timeout=8) as response:
                return response.status, json.load(response), response.headers
        except HTTPError as error:
            return error.code, json.load(error), error.headers

    def test_only_signed_in_staff_from_the_admin_site(self):
        ask = {'action': 'ask', 'question': 'Magkano ang cedula?'}
        self.assertEqual(self.post(ask, origin=None)[0], 403)                     # not from a web page
        self.assertEqual(self.post(ask, origin='https://evil.test')[0], 403)      # not from another site
        self.assertEqual(self.post(ask, token=None)[0], 401)                      # no sign-in
        self.assertEqual(self.post(ask, token=RESIDENT)[0], 403)                  # a resident is not staff
        self.assertEqual(self.bot.asked, [])                                      # the bot was never asked

    def test_staff_get_the_answer_its_document_and_the_time(self):
        status, body, headers = self.post({'action': 'ask', 'question': 'Magkano ang cedula?'})
        self.assertEqual(status, 200)
        self.assertEqual((body['answer'], body['source'], body['marked']), ('Ang bayad ay ₱50.', 'Charter.pdf page 5', 'staff test'))
        self.assertIn('ms', body); self.assertIn('checked_at', body)
        self.assertEqual(headers['Access-Control-Allow-Origin'], ORIGIN)
        self.assertEqual(self.bot.asked, [('Magkano ang cedula?', STAFF)])        # with the staff member's own sign-in

    def test_personal_details_are_removed_before_the_bot_sees_them(self):
        self.post({'action': 'ask', 'question': 'Ang email ko ay juan@example.com, magkano ang cedula?'})
        self.assertNotIn('juan@example.com', self.bot.asked[0][0])

    def test_examples_come_from_the_bot_not_from_the_page(self):
        status, body, _ = self.post({'action': 'examples'})
        self.assertEqual((status, body['questions'][0]), (200, 'Magkano ang cedula?'))

    def test_one_at_a_time_and_not_too_often(self):
        ask = {'action': 'ask', 'question': 'Magkano ang cedula?'}
        self.assertEqual(self.post(ask)[0], 200)
        status, body, _ = self.post(ask)                                          # straight away again
        self.assertEqual(status, 429); self.assertIn('wait', body['error'])
        self.assertEqual(len(self.bot.asked), 1)                                  # the second never reached the bot
        self.bot.hold = threading.Event()
        import time; time.sleep(0.4)
        self.bot.started.clear()
        first = threading.Thread(target=lambda: self.post(ask)); first.start()
        self.assertTrue(self.bot.started.wait(3))                                  # it is running now
        self.assertEqual(self.post(ask)[0], 429)                                  # while one is running
        self.bot.hold.set(); first.join(5)

    def test_bad_questions_are_refused(self):
        self.assertEqual(self.post({'action': 'ask', 'question': 'hi'})[0], 400)
        self.assertEqual(self.post({'action': 'ask', 'question': 'x' * 400})[0], 400)
        self.assertEqual(self.post({'action': 'other'})[0], 400)

    def test_the_browser_may_ask_before_posting(self):
        request = Request(self.base + '/api/staff-test', method='OPTIONS', headers={'Origin': ORIGIN, 'Access-Control-Request-Method': 'POST'})
        with urlopen(request, timeout=5) as response:
            self.assertEqual(response.status, 204)
            self.assertIn('POST', response.headers['Access-Control-Allow-Methods'])
            self.assertIn('Authorization', response.headers['Access-Control-Allow-Headers'])


class Opened:
    def __init__(self, body): self.body, self.headers = body, {}
    def read(self, n=-1): return self.body
    def __enter__(self): return self
    def __exit__(self, *a): pass


class StaffPathTests(unittest.TestCase):
    def test_it_uses_the_staff_path_of_the_bot_never_the_resident_one(self):
        seen = []
        def opener(request, timeout=None):
            seen.append((request.full_url, request.get_header('Authorization'), json.loads(request.data)))
            return Opened('Ang bayad ay ₱50.\n\nSource: Charter.pdf page 5'.encode())
        answer, source = BotClient(opener=opener).staff_ask('Magkano ang cedula?', STAFF)
        self.assertEqual((answer, source), ('Ang bayad ay ₱50.', 'Charter.pdf page 5'))
        url, auth, sent = seen[0]
        self.assertTrue(url.endswith('/api/chat') and '/resident/' not in url)   # the bot logs /api/chat as an "admin" (staff) question
        self.assertEqual(auth, 'Bearer ' + STAFF)
        self.assertEqual(sent['history'], [])

    def test_an_off_bot_is_reported_not_guessed(self):
        def opener(request, timeout=None): raise OSError('refused')
        with self.assertRaises(BotUnavailable):
            BotClient(opener=opener).staff_ask('Magkano ang cedula?', STAFF)


if __name__ == '__main__':
    unittest.main()
