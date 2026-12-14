"""Tests for installing, deleting and switching models (a local stand-in plays Ollama)."""
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import model_manager as models


class FakeOllama(BaseHTTPRequestHandler):
    deleted = []
    pull_lines = []

    def log_message(self, *args):
        pass

    def _send(self, body):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        self._send(json.dumps({'models': [{'name': 'qwen3:4b', 'size': 5}, {'name': 'nomic-embed-text:latest', 'size': 1}]}))

    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']))
        self._send(''.join(json.dumps(line) + '\n' for line in self.pull_lines))

    def do_DELETE(self):
        self.deleted.append(json.loads(self.rfile.read(int(self.headers['Content-Length'])))['model'])
        self._send('')


class OllamaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), FakeOllama)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.host = f'http://127.0.0.1:{cls.server.server_address[1]}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeOllama.deleted.clear()

    def test_list_is_sorted_and_unreachable_is_none(self):
        self.assertEqual([m['name'] for m in models.list_models(self.host)], ['nomic-embed-text:latest', 'qwen3:4b'])
        self.assertIsNone(models.list_models('http://127.0.0.1:1', timeout=1))

    def test_pull_reports_progress(self):
        FakeOllama.pull_lines = [{'status': 'pulling', 'total': 10, 'completed': 5}, {'status': 'success'}]
        seen = []
        models.pull_model(self.host, 'gemma3:4b', lambda status, fraction: seen.append(fraction))
        self.assertEqual(seen, [0.5, None])

    def test_pull_failure_and_unfinished_download_raise(self):
        for lines in ([{'error': 'file does not exist'}], [{'status': 'pulling'}]):
            FakeOllama.pull_lines = lines
            with self.assertRaises(models.ModelError):
                models.pull_model(self.host, 'nope')

    def test_bad_names_are_rejected(self):
        for name in ('', 'a b', '../x', 'x;rm', 'http://x/y'):
            self.assertFalse(models.valid_name(name), name)
        for name in ('qwen3:4b', 'phi4-mini', 'hf.co/org/model:Q4_K_M'):
            self.assertTrue(models.valid_name(name), name)

    def test_models_in_use_cannot_be_deleted(self):
        active = models.active_models({})
        for name in ('qwen3:4b', 'nomic-embed-text:latest'):
            with self.assertRaises(models.ModelError):
                models.delete_model(self.host, name, active)
        models.delete_model(self.host, 'gemma3:4b', active)
        models.delete_model(self.host, 'qwen3:4b', active, force=True)
        self.assertEqual(FakeOllama.deleted, ['gemma3:4b', 'qwen3:4b'])


class SpeechAndSettingsTests(unittest.TestCase):
    def test_speech_presence_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub = models.speech_hub({'HF_HOME': tmp})
            self.assertFalse(models.speech_installed(hub, 'small'))
            snapshot = models.speech_folder(hub, 'small') / 'snapshots' / 'abc'
            snapshot.mkdir(parents=True)
            (snapshot / 'model.bin').write_bytes(b'x')
            self.assertTrue(models.speech_installed(hub, 'small'))
            with self.assertRaises(models.ModelError):
                models.delete_speech(hub, 'small', {'speech': 'small'})
            models.delete_speech(hub, 'small', {'speech': 'tiny'})
            self.assertFalse(models.speech_installed(hub, 'small'))
        with self.assertRaises(models.ModelError):
            models.speech_folder(hub, '../x')

    def test_saving_a_setting_keeps_every_other_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp, '.env')
            env.write_text('# note\nBB_SUPABASE_URL=https://a.supabase.co\nBB_CHAT_MODEL=qwen3:4b\n', encoding='utf-8')
            models.save_setting(env, 'BB_CHAT_MODEL', 'gemma3:4b')
            models.save_setting(env, 'WHISPER_MODEL', 'small')
            self.assertEqual(env.read_text(encoding='utf-8'),
                             '# note\nBB_SUPABASE_URL=https://a.supabase.co\nBB_CHAT_MODEL=gemma3:4b\nWHISPER_MODEL=small\n')
            with self.assertRaises(models.ModelError):
                models.save_setting(env, 'BB_CHAT_MODEL', 'x\nBB_SUPABASE_URL=evil')


if __name__ == '__main__':
    unittest.main()
