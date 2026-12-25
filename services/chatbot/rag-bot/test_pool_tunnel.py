import unittest

import pool_tunnel
from pool_tunnel import PoolError, PoolSupervisor, can_serve, gateway_url, pooled_command

BOOT = {'status': 'active', 'gateway': {'gateway_url': 'https://example-pool.ngrok-free.dev/'},
        'ngrok_authtoken': 'tok_' + 'x' * 40}
GOOD = {'gateway': 'online', 'bot': 'online', 'ollama': 'online', 'whisper': 'offline'}
BAD = {'gateway': 'offline', 'bot': 'online', 'ollama': 'online', 'whisper': 'online'}


class PooledCommandTests(unittest.TestCase):
    def test_command_uses_shared_url_pooling_and_env_token(self):
        args, env, url = pooled_command('ngrok.exe', BOOT, 'agent.log')
        self.assertEqual(url, 'https://example-pool.ngrok-free.dev')
        self.assertEqual(args[:6], ['ngrok.exe', 'http', '8503', '--url', url, '--pooling-enabled'])
        self.assertEqual(env, {'NGROK_AUTHTOKEN': BOOT['ngrok_authtoken']})
        self.assertNotIn(BOOT['ngrok_authtoken'], ' '.join(args))  # never on the command line

    def test_missing_vault_token_falls_back_to_local_login_only(self):
        boot = {**BOOT, 'ngrok_authtoken': None}
        with self.assertRaises(PoolError):
            pooled_command('ngrok.exe', boot, 'agent.log')
        args, env, _ = pooled_command('ngrok.exe', boot, 'agent.log', local_token_available=True)
        self.assertEqual(env, {})
        self.assertIn('--pooling-enabled', args)

    def test_rejects_missing_or_unsafe_address(self):
        for value in ['', 'http://a.ngrok-free.dev', 'https://a.ngrok-free.dev/chat', 'https://a.ngrok-free.dev?x=1', 'ftp://a']:
            with self.assertRaises(PoolError, msg=value):
                gateway_url({'gateway': {'gateway_url': value}})
        with self.assertRaises(PoolError):
            gateway_url({})

    def test_can_serve_needs_gateway_bot_and_ollama_only(self):
        self.assertTrue(can_serve(GOOD))
        self.assertFalse(can_serve(BAD))
        self.assertFalse(can_serve({**GOOD, 'ollama': 'offline'}))
        self.assertFalse(can_serve({**GOOD, 'bot': 'offline'}))
        self.assertFalse(can_serve(None))

    def test_gateway_healthy_handles_errors(self):
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
        self.assertTrue(pool_tunnel.gateway_healthy(lambda url, timeout: Response()))
        def broken(url, timeout): raise OSError('refused')
        self.assertFalse(pool_tunnel.gateway_healthy(broken))


class SupervisorTests(unittest.TestCase):
    def make(self, joined=False, leave_after=3):
        state = {'joined': joined, 'joins': 0, 'leaves': 0}
        def join(): state['joins'] += 1; state['joined'] = True
        def leave(): state['leaves'] += 1; state['joined'] = False
        return PoolSupervisor(join, leave, lambda: state['joined'], leave_after), state

    def test_joins_when_healthy_then_keeps_serving(self):
        sup, state = self.make()
        self.assertEqual(sup.update(GOOD), 'joined')
        self.assertEqual(sup.update(GOOD), 'serving')
        self.assertEqual(state['joins'], 1)

    def test_waits_while_unhealthy_and_never_joins(self):
        sup, state = self.make()
        for _ in range(5):
            self.assertEqual(sup.update(BAD), 'waiting')
        self.assertEqual(state['joins'], 0)

    def test_leaves_only_after_repeated_failures(self):
        sup, state = self.make(joined=True)
        self.assertEqual(sup.update(BAD), 'serving')
        self.assertEqual(sup.update(BAD), 'serving')
        self.assertEqual(sup.update(BAD), 'left')
        self.assertEqual(state['leaves'], 1)
        self.assertEqual(sup.update(GOOD), 'joined')  # rejoins on recovery

    def test_one_good_check_resets_failures(self):
        sup, state = self.make(joined=True)
        sup.update(BAD); sup.update(BAD); sup.update(GOOD); sup.update(BAD); sup.update(BAD)
        self.assertEqual(state['leaves'], 0)

    def test_pause_after_manual_stop_until_resumed(self):
        sup, state = self.make()
        sup.pause()
        self.assertEqual(sup.update(GOOD), 'paused')
        self.assertEqual(state['joins'], 0)
        sup.resume()
        self.assertEqual(sup.update(GOOD), 'joined')

    def test_errors_are_contained(self):
        def boom(): raise RuntimeError('Supabase unreachable')
        sup = PoolSupervisor(boom, boom, lambda: False)
        self.assertEqual(sup.update(GOOD), 'error')
        self.assertIn('unreachable', sup.last_error)


if __name__ == '__main__':
    unittest.main()
