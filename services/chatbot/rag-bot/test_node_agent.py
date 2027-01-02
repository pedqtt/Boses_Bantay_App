"""Phase 2 tests: computer enrollment, bootstrap, heartbeat and revocation.

The fake Supabase mirrors 20261213000400_service_nodes.sql: one-time codes,
hashed secrets, revoked computers get {"status": "revoked"}, and a wrong or
removed secret raises "This computer is not enrolled." (HTTP 401).
"""
import hashlib
import io
import json
import secrets
import tempfile
import threading
import unittest
from unittest import mock
from pathlib import Path
from urllib.error import HTTPError

import node_agent
from node_agent import NodeAgent, NodeError, NodeRevoked, local_health, protect, unprotect, display_id

BASE = 'https://project.supabase.test'


class _Response(io.BytesIO):
    status = 200
    def __enter__(self): return self
    def __exit__(self, *exc): self.close()


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


class FakeSupabase:
    def __init__(self):
        self.codes = {}      # hash -> {'name', 'used'}
        self.nodes = {}      # id -> {'name', 'secret_hash', 'status', 'health', 'last_seen'}
        self.token = None
        self.calls = []
        self.offline = False

    def add_code(self, code, name='Hall PC'):
        self.codes[sha(code.replace('-', '').upper())] = {'name': name, 'used': False}

    def _error(self, request, code, message):
        raise HTTPError(request.full_url, code, 'error', {}, io.BytesIO(json.dumps({'message': message}).encode()))

    def _auth(self, request, args):
        node = self.nodes.get(args['p_node_id'])
        if not node or node['secret_hash'] != sha(args['p_secret']):
            self._error(request, 401, 'This computer is not enrolled.')
        return node

    def __call__(self, request, timeout=None):
        if self.offline:
            raise OSError('network down')
        name = request.full_url.rsplit('/', 1)[-1]
        args = json.loads(request.data)
        self.calls.append(name)
        if name == 'bb_node_enroll':
            entry = self.codes.get(sha(''.join(c for c in args['p_code'] if c.isalnum()).upper()))
            if not entry or entry['used']:
                self._error(request, 400, 'That code is not valid or has expired. Ask an administrator for a new one.')
            entry['used'] = True
            node_id, secret = f'node-{len(self.nodes) + 1}', secrets.token_hex(32)
            self.nodes[node_id] = {'name': args['p_node_name'] or entry['name'], 'secret_hash': sha(secret),
                                   'status': 'active', 'health': {}, 'last_seen': None, 'machine': args['p_machine']}
            return _Response(json.dumps([{'node_id': node_id, 'node_secret': secret, 'node_name': self.nodes[node_id]['name']}]).encode())
        if name == 'bb_node_bootstrap':
            node = self._auth(request, args)
            if node['status'] != 'active':
                return _Response(b'{"status":"revoked"}')
            return _Response(json.dumps({'status': 'active', 'ngrok_authtoken': self.token,
                                         'gateway': {'gateway_url': 'https://pool.ngrok-free.dev'}}).encode())
        if name == 'bb_node_heartbeat':
            node = self._auth(request, args)
            if node['status'] != 'active':
                return _Response(b'{"status":"revoked"}')
            node.update(health=args['p_health'], last_seen='now')
            return _Response(json.dumps({'status': 'active', 'node_name': node['name'], 'node_number': 7, 'heartbeat_seconds': 20}).encode())
        self._error(request, 404, 'unknown')


class NodeAgentTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.fake = FakeSupabase()
        self.agent = NodeAgent(BASE, 'sb_publishable_test', Path(self.directory.name) / 'node-identity.bin', opener=self.fake)

    def tearDown(self):
        self.directory.cleanup()

    def test_enroll_once_then_bootstrap_and_heartbeat(self):
        self.fake.add_code('QLK7A-QLY4Y', 'Barangay Hall PC')
        result = self.agent.enroll('qlk7a qly4y')  # typed loosely
        self.assertEqual(result['node_name'], 'Barangay Hall PC')
        self.assertTrue(self.agent.enrolled)
        # The secret is stored, but never in plain text next to the id on Windows.
        stored = self.agent.identity_path.read_bytes()
        self.assertTrue(stored.startswith((b'DPAPI1', b'PLAIN1')))
        self.fake.token = 'test-ngrok-token'
        self.assertEqual(self.agent.bootstrap()['ngrok_authtoken'], 'test-ngrok-token')
        status = self.agent.heartbeat({'gateway': 'online', 'ready': True}, {'installed': []})
        self.assertEqual(status['status'], 'active')
        node = next(iter(self.fake.nodes.values()))
        self.assertEqual(node['health']['gateway'], 'online')

    def test_code_is_single_use_and_bad_codes_rejected(self):
        self.fake.add_code('AAAAA-BBBBB')
        self.agent.enroll('AAAAA-BBBBB')
        other = NodeAgent(BASE, 'k', Path(self.directory.name) / 'second.bin', opener=self.fake)
        with self.assertRaisesRegex(NodeError, 'not valid or has expired'):
            other.enroll('AAAAA-BBBBB')
        with self.assertRaisesRegex(NodeError, 'already enrolled'):
            self.agent.enroll('ZZZZZ-ZZZZZ')

    def test_revoked_computer_forgets_identity_and_stops(self):
        self.fake.add_code('CCCCC-DDDDD')
        self.agent.enroll('CCCCC-DDDDD')
        next(iter(self.fake.nodes.values()))['status'] = 'revoked'
        with self.assertRaises(NodeRevoked):
            self.agent.heartbeat({'ready': True}, {})
        self.assertFalse(self.agent.enrolled)

    def test_removed_computer_or_wrong_secret_is_treated_as_revoked(self):
        self.fake.add_code('EEEEE-FFFFF')
        self.agent.enroll('EEEEE-FFFFF')
        self.fake.nodes.clear()
        with self.assertRaises(NodeRevoked):
            self.agent.bootstrap()
        self.assertFalse(self.agent.enrolled)

    def test_run_loop_reports_status_survives_outage_and_stops_on_revoke(self):
        self.fake.add_code('GGGGG-HHHHH')
        self.agent.enroll('GGGGG-HHHHH')
        seen, stop = [], threading.Event()
        health_calls = []
        def health():
            health_calls.append(1)
            if len(health_calls) == 2: self.fake.offline = True
            if len(health_calls) == 3:
                self.fake.offline = False
                next(iter(self.fake.nodes.values()))['status'] = 'revoked'
            return {'gateway': 'online', 'whisper': 'online', 'ollama': 'online', 'ready': True}, {}
        self.agent.run(stop, interval=0, on_status=lambda state, detail: seen.append(state), health_source=health, health_seconds=0)
        self.assertEqual(seen, ['online', 'error', 'revoked'])

    def test_rename_in_web_admin_reaches_this_computer(self):
        self.fake.add_code('JJJJJ-KKKKK', 'Old name')
        self.agent.enroll('JJJJJ-KKKKK')
        next(iter(self.fake.nodes.values()))['name'] = 'Hall PC'
        self.agent.heartbeat({'ready': True}, {})
        self.assertEqual(self.agent.identity()['node_name'], 'Hall PC')
        self.assertEqual(display_id(self.agent.identity()['node_number']), 'HOST-0000-0007')
        self.assertTrue(self.agent.identity()['node_secret'])

    def test_run_loop_reports_revocation_found_elsewhere(self):
        self.fake.add_code('LLLLL-MMMMM')
        self.agent.enroll('LLLLL-MMMMM')
        seen = []
        def health():
            self.agent.forget()  # as when bootstrap discovers the revocation
            return {'ready': True}, {}
        self.agent.run(threading.Event(), interval=0, on_status=lambda state, detail: seen.append(state), health_source=health)
        self.assertEqual(seen, ['error', 'revoked'])

    def test_checks_in_often_without_retesting_services_each_time(self):
        self.fake.add_code('NNNNN-PPPPP')
        self.agent.enroll('NNNNN-PPPPP')
        health_calls, seen, stop = [], [], threading.Event()
        def health():
            health_calls.append(1)
            return {'ready': True}, {}
        def on_status(state, detail):
            seen.append(state)
            if len(seen) == 3: stop.set()
        self.agent.run(stop, interval=0, on_status=on_status, health_source=health, health_seconds=60)
        self.assertEqual((len(seen), len(health_calls)), (3, 1))

    def test_not_enrolled_and_unconfigured_errors_are_readable(self):
        with self.assertRaisesRegex(NodeError, 'not enrolled yet'):
            self.agent.heartbeat({}, {})
        with self.assertRaisesRegex(NodeError, 'not configured'):
            NodeAgent('', '', Path(self.directory.name) / 'x.bin').enroll('AAAAA-BBBBB')

    def test_protect_round_trip_and_garbage_rejected(self):
        self.assertEqual(unprotect(protect(b'{"a":1}')), b'{"a":1}')
        with self.assertRaises(NodeError):
            unprotect(b'garbage')

    def test_local_health_reads_services_and_models(self):
        def opener(url, timeout=None):
            if url.endswith('/api/tags'):
                return _Response(json.dumps({'models': [{'name': 'gemma4:e4b'}, {'name': 'bge-m3:latest'}]}).encode())
            if url.endswith(':8000/health'):
                raise OSError('whisper down')
            return _Response(b'{}')
        health, models = local_health({}, opener)
        self.assertEqual(health, {'gateway': 'online', 'whisper': 'offline', 'ollama': 'online', 'bot': 'online', 'ready': False})
        self.assertIn('gemma4:e4b', models['installed'])




class AppVersionTests(unittest.TestCase):
    def test_reports_the_installed_build(self):
        with mock.patch.object(node_agent.app_update, 'installed_version', return_value='20270102172400'):
            self.assertEqual(node_agent.app_version(), 'Build 20270102172400')

    def test_says_so_when_no_build_is_recorded(self):
        with mock.patch.object(node_agent.app_update, 'installed_version', return_value=''):
            self.assertEqual(node_agent.app_version(), 'Unknown build')


if __name__ == '__main__':
    unittest.main()
