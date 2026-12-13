import unittest
from unittest import mock

import shared_config
from service_controller import ServiceController

TRAY = {'pid': 10, 'parent': 1, 'name': 'ollama app.exe', 'started': '2026-01-01T00:00:00Z',
        'command': 'C:/Users/u/AppData/Local/Programs/Ollama/ollama app.exe'}
SYSTEM_SERVE = {'pid': 11, 'parent': 10, 'name': 'ollama.exe', 'started': '2026-01-01T00:00:01Z',
                'command': 'C:/Users/u/AppData/Local/Programs/Ollama/ollama.exe serve'}
OWN_SERVE = {'pid': 20, 'parent': 5, 'name': 'ollama.exe', 'started': '2026-01-01T00:01:00Z',
             'command': 'C:/Users/u/AppData/Local/Programs/Ollama/ollama.exe serve'}
OWN_RUNNER = {'pid': 21, 'parent': 20, 'name': 'ollama.exe', 'started': '2026-01-01T00:01:05Z',
              'command': 'C:/Users/u/AppData/Local/Programs/Ollama/ollama.exe runner --port 5000'}


def controller(settings):
    with mock.patch.object(ServiceController, 'settings', lambda self: settings):
        instance = ServiceController()
    instance.settings = lambda: settings
    return instance


def ollama(instance):
    return next(s for s in instance.services() if s.id == 'ollama')


class IsolatedOllamaTests(unittest.TestCase):
    ISOLATED = {'OLLAMA_HOST': 'http://127.0.0.1:11435', 'OLLAMA_MODELS': 'C:/BosesBantay/models/ollama'}

    def snapshot(self, ports):
        return {'processes': [TRAY, SYSTEM_SERVE, OWN_SERVE, OWN_RUNNER],
                'ports': [{'pid': pid, 'port': port} for pid, port in ports]}

    def setUp(self):
        self.patch = mock.patch.object(ServiceController, 'matches', lambda self, s, p: p['name'] in ('ollama app.exe', 'ollama.exe'))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def test_system_ollama_does_not_count_as_this_installs_ollama(self):
        c = controller(self.ISOLATED)
        state = c.status(ollama(c), self.snapshot([(11, 11434)]))
        self.assertFalse(state['running'])  # so Start is allowed
        self.assertEqual(state['targets'], [])

    def test_own_instance_and_its_runner_are_found_and_system_one_is_left_alone(self):
        c = controller(self.ISOLATED)
        snapshot = self.snapshot([(11, 11434), (20, 11435)])
        pids = {p['pid'] for p in c.targets(ollama(c), snapshot)}
        self.assertEqual(pids, {20, 21})
        self.assertTrue(c.status(ollama(c), snapshot)['running'])

    def test_classic_install_behaviour_is_unchanged(self):
        c = controller({'OLLAMA_HOST': 'http://127.0.0.1:11434'})
        self.assertFalse(c.isolated_ollama())
        pids = {p['pid'] for p in c.targets(ollama(c), self.snapshot([(11, 11434)]))}
        self.assertIn(10, pids)


class SettingsPassThroughTests(unittest.TestCase):
    def test_model_folders_reach_the_runtime_config(self):
        values = shared_config.normalize_values({'BB_OLLAMA_MODELS': 'C:/m/ollama', 'BB_HF_HOME': 'C:/m/hf'}, {}, {})
        self.assertEqual(values['OLLAMA_MODELS'], 'C:/m/ollama')
        self.assertEqual(values['HF_HOME'], 'C:/m/hf')
        self.assertNotIn('OLLAMA_MODELS', shared_config.normalize_values({}, {}, {}))


if __name__ == '__main__':
    unittest.main()
