"""Phase 1 tests: stateless gateway (resident login + Supabase-backed sessions).

A fake Supabase (Auth + the bb_chat_session_* RPCs) stands in for the real
project, mirroring the SQL in 20261213000100_bb_chat_sessions.sql: rows are
owned by the caller, saves use optimistic locking, other users get 403.
"""
import io
import json
import threading
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from chat import ChatEvent, Passage
from mobile_api import BoundedServer, MobileChat, handler_for
from resident_auth import AuthUnavailable, ResidentAuth, bearer_token
from sessions import SessionAccessDenied, SessionConflict, SupabaseSessionStore

BASE = 'https://project.supabase.test'
TOKENS = {'token-resident-a-0001': '11111111-1111-1111-1111-111111111111',
          'token-resident-b-0002': '22222222-2222-2222-2222-222222222222',
          'token-staff-tanod-003': '33333333-3333-3333-3333-333333333333'}
ROLES = {'token-staff-tanod-003': 'Tanod / BPSO'}


class _Response(io.BytesIO):
    status = 200
    def __enter__(self): return self
    def __exit__(self, *exc): self.close()


class FakeSupabase:
    """In-memory Supabase: shared by several 'host computers' in a test."""
    def __init__(self):
        self.rows = {}
        self.calls = []
        self.offline = False
        self.lock = threading.Lock()

    def _deny(self, request, code=403):
        raise HTTPError(request.full_url, code, 'denied', {}, io.BytesIO(b'{}'))

    def __call__(self, request, timeout=None):
        if self.offline:
            raise URLError('offline')
        token = (request.get_header('Authorization') or '')[7:]
        uid = TOKENS.get(token)
        path = request.full_url[len(BASE):]
        self.calls.append(path)
        if path == '/auth/v1/user':
            if not uid: self._deny(request, 401)
            return _Response(json.dumps({'id': uid}).encode())
        if not uid: self._deny(request, 401)
        args = json.loads(request.data or b'{}')
        with self.lock:
            if path == '/rest/v1/rpc/bb_current_role':
                return _Response(json.dumps(ROLES.get(token, 'Resident')).encode())
            if path == '/rest/v1/rpc/bb_chat_session_load':
                sid = args['p_session_id']
                row = self.rows.setdefault(sid, {'owner': uid, 'version': 0, 'payload': args['p_initial']})
                if row['owner'] != uid: self._deny(request)
                return _Response(json.dumps([{'version': row['version'], 'payload': row['payload']}]).encode())
            if path == '/rest/v1/rpc/bb_chat_session_save':
                row = self.rows.get(args['p_session_id'])
                ok = (row and row['owner'] == uid and row['version'] == args['p_expected_version']
                      and row['payload'].get('generation_id', '') == (args['p_generation_id'] or ''))
                if not ok: return _Response(b'null')
                row['version'] += 1; row['payload'] = args['p_payload']
                return _Response(json.dumps(row['version']).encode())
            if path == '/rest/v1/rpc/bb_chat_session_delete':
                row = self.rows.get(args['p_session_id'])
                if row and row['owner'] == uid: del self.rows[args['p_session_id']]
                return _Response(b'')
        self._deny(request, 404)


def host(fake, db=None, models=None):
    """One 'host computer' running the gateway in stateless mode."""
    return MobileChat(None, b'', None, models or MagicMock(),
        resident_store_factory=lambda token: SupabaseSessionStore(BASE, 'sb_publishable_test', token, opener=fake),
        resident_database_factory=lambda token: db or MagicMock())


class SupabaseSessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSupabase()
        self.store = SupabaseSessionStore(BASE, 'sb_publishable_test', 'token-resident-a-0001', opener=self.fake)
        self.sid = 'a' * 32 + '.' + 'b' * 64

    def test_load_creates_then_save_uses_optimistic_locking(self):
        state = self.store.load(self.sid)
        self.assertEqual(state.store_version, 0)
        state.selected_category = None
        self.store.save(state)
        self.assertEqual(state.store_version, 1)
        stale = self.store.load(self.sid); stale.store_version = 0
        with self.assertRaises(SessionConflict):
            self.store.save(stale)

    def test_other_resident_cannot_load_and_logout_is_denied(self):
        self.store.load(self.sid)
        other = SupabaseSessionStore(BASE, 'sb_publishable_test', 'token-resident-b-0002', opener=self.fake)
        with self.assertRaises(SessionAccessDenied):
            other.load(self.sid)
        with self.assertRaises(SessionAccessDenied):
            SupabaseSessionStore(BASE, 'sb_publishable_test', 'expired-token-xxxxxxxx', opener=self.fake).load(self.sid)
        with self.assertRaises(SessionAccessDenied):
            SupabaseSessionStore(BASE, 'sb_publishable_test', '', opener=self.fake)

    def test_stored_payload_is_compact_schema_without_raw_messages(self):
        state = self.store.load(self.sid)
        self.store.save(state)
        payload = self.fake.rows[self.sid]['payload']
        self.assertEqual(payload['session_id'], self.sid)
        self.assertNotIn('my address is', json.dumps(payload).lower())


class ResidentAuthTests(unittest.TestCase):
    def test_valid_token_is_cached_invalid_rejected_outage_raises(self):
        fake = FakeSupabase()
        clock = [100.0]
        auth = ResidentAuth(BASE, 'sb_publishable_test', clock=lambda: clock[0], opener=fake)
        self.assertEqual(auth.user_id('token-resident-a-0001'), TOKENS['token-resident-a-0001'])
        self.assertEqual(auth.user_id('token-resident-a-0001'), TOKENS['token-resident-a-0001'])
        self.assertEqual(fake.calls.count('/auth/v1/user'), 1)  # second call came from the cache
        clock[0] += 61
        auth.user_id('token-resident-a-0001')
        self.assertEqual(fake.calls.count('/auth/v1/user'), 2)  # cache expired
        self.assertIsNone(auth.user_id('not-a-real-token-123'))
        fake.offline = True
        with self.assertRaises(AuthUnavailable):
            auth.user_id('token-resident-b-0002')

    def test_staff_role_and_bearer_parsing(self):
        auth = ResidentAuth(BASE, 'sb_publishable_test', opener=FakeSupabase())
        self.assertTrue(auth.is_staff('token-staff-tanod-003'))
        self.assertFalse(auth.is_staff('token-resident-a-0001'))
        self.assertEqual(bearer_token('Bearer token-resident-a-0001'), 'token-resident-a-0001')
        self.assertEqual(bearer_token('Basic abc'), '')
        self.assertEqual(bearer_token('Bearer short'), '')


class StatelessGatewayTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSupabase()
        self.servers = []

    def tearDown(self):
        for server, thread in self.servers:
            server.shutdown(); server.server_close(); thread.join(timeout=5)

    def start(self, engine):
        auth = ResidentAuth(BASE, 'sb_publishable_test', opener=self.fake)
        server = BoundedServer(('127.0.0.1', 0), handler_for(engine, '', None, [], resident_auth=auth, mode='stateless'))
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.servers.append((server, thread))
        return f'http://127.0.0.1:{server.server_port}'

    def send(self, base, path, payload, token=None, api_key=None):
        headers = {'Content-Type': 'application/json'}
        if token: headers['Authorization'] = 'Bearer ' + token
        if api_key: headers['X-API-Key'] = api_key
        with urlopen(Request(base + path, data=json.dumps(payload).encode(), headers=headers), timeout=5) as response:
            return json.load(response)

    def test_any_host_continues_the_same_conversation(self):
        """The core Phase 1 goal: host A goes down, host B carries on."""
        host_a, host_b = self.start(host(self.fake)), self.start(host(self.fake))
        resident = 'token-resident-a-0001'
        session = self.send(host_a, '/api/session', {}, resident)
        first = self.send(host_a, '/api/chat', {'session_id': session['session_id'], 'query': '1'}, resident)
        self.assertEqual(first['current_step'], 'topics')
        # Host A shuts down; the next message lands on host B.
        self.servers[0][0].shutdown()
        second = self.send(host_b, '/api/chat', {'session_id': session['session_id'], 'query': 'Back'}, resident)
        self.assertEqual(second['current_step'], 'categories')  # B knew where the resident was

    def test_login_required_and_sessions_are_private(self):
        base = self.start(host(self.fake))
        for token, api_key in [(None, None), (None, 'legacy-shared-key'), ('expired-token-xxxxxxxx', None)]:
            with self.assertRaises(HTTPError) as caught:
                self.send(base, '/api/session', {}, token, api_key)
            self.assertEqual(caught.exception.code, 401)
        session = self.send(base, '/api/session', {}, 'token-resident-a-0001')['session_id']
        with self.assertRaises(HTTPError) as caught:
            self.send(base, '/api/chat', {'session_id': session, 'query': '1'}, 'token-resident-b-0002')
        self.assertEqual(caught.exception.code, 401)

    def test_auth_outage_is_retryable_503(self):
        base = self.start(host(self.fake))
        self.fake.offline = True
        with self.assertRaises(HTTPError) as caught:
            self.send(base, '/api/session', {}, 'token-resident-a-0001')
        self.assertEqual(caught.exception.code, 503)

    def test_answers_retrieve_as_the_resident(self):
        seen = []
        engine = host(self.fake)
        engine.resident_database_factory = lambda token: seen.append(token) or MagicMock()
        base = self.start(engine)
        token = 'token-resident-a-0001'
        session = self.send(base, '/api/session', {}, token)['session_id']
        def answer(query, *args, **kwargs):
            return iter([ChatEvent('text', 'Fictional answer [1].'), ChatEvent('done', sources=(Passage(1, 'x', 'guide.pdf', 1, .9),))])
        with patch('menu_chat.stream_answer', side_effect=answer):
            result = self.send(base, '/api/chat', {'session_id': session, 'query': 'Barangay clearance'}, token)
        self.assertEqual(result['sources'][0]['documentTitle'], 'guide.pdf')
        self.assertEqual(seen, [token])  # database client was created with the resident's token


if __name__ == '__main__':
    unittest.main()
