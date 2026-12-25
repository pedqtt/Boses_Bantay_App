import base64
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import build_package as build
import setup_host as setup


def jwt(role):
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip('=')
    return '.'.join([part({'alg': 'HS256'}), part({'role': role, 'ref': 'x' * 20}), 'sig' * 12])


URL = 'https://abcdefghij.supabase.co'
ANON = 'sb_publishable_' + 'a' * 30
PUBLIC = {'supabase_url': URL, 'supabase_anon_key': ANON}


class PublicConfigTests(unittest.TestCase):
    def test_accepts_publishable_and_anon_jwt(self):
        self.assertEqual(setup.validate_public_config(PUBLIC), PUBLIC)
        self.assertTrue(setup.validate_public_config({**PUBLIC, 'supabase_anon_key': jwt('anon')}))

    def test_rejects_server_keys_and_bad_urls(self):
        for key in (jwt('service_role'), 'sb_secret_' + 'b' * 30, 'not-a-key', ''):
            with self.assertRaises(setup.SetupError, msg=key[:12]):
                setup.validate_public_config({**PUBLIC, 'supabase_anon_key': key})
        for url in ('http://abcdefghij.supabase.co', 'https://evil.example.com', '', 'https://abcdefghij.supabase.co.evil.com'):
            with self.assertRaises(setup.SetupError, msg=url):
                setup.validate_public_config({**PUBLIC, 'supabase_url': url})

    def test_build_side_validation_matches(self):
        env = {'BB_SUPABASE_URL': URL, 'BB_SUPABASE_ANON_KEY': ANON}
        self.assertEqual(build.public_config(env), PUBLIC)
        with self.assertRaises(build.BuildError):
            build.public_config({**env, 'BB_SUPABASE_ANON_KEY': jwt('service_role')})


class SettingsTests(unittest.TestCase):
    def test_settings_have_no_server_secrets_and_use_stateless_mode(self):
        values = setup.build_settings(PUBLIC, Path('/r'), gpu=False, local_key='k' * 43)
        self.assertEqual(values['BB_GATEWAY_MODE'], 'stateless')
        self.assertNotIn('BB_SUPABASE_SERVICE_ROLE_KEY', values)
        self.assertNotIn('NGROK_AUTHTOKEN', ' '.join(values))
        self.assertEqual(values['BB_MOBILE_API_KEY'], values['BB_VOICE_UPSTREAM_API_KEY'])
        self.assertGreaterEqual(len(setup.build_settings(PUBLIC, Path('/r'), False)['BB_MOBILE_API_KEY']), 24)

    def test_gpu_decides_speech_model(self):
        self.assertEqual(setup.whisper_choice(True)['WHISPER_DEVICE'], 'cuda')
        cpu = setup.whisper_choice(False)
        self.assertEqual((cpu['WHISPER_DEVICE'], cpu['WHISPER_COMPUTE_TYPE']), ('cpu', 'int8'))

    def test_rerun_keeps_existing_values_including_generated_key(self):
        first = setup.merge_env_text('', setup.build_settings(PUBLIC, Path('/r'), False, local_key='first-key-' + 'x' * 30))
        again = setup.merge_env_text(first, setup.build_settings(PUBLIC, Path('/r'), False))  # new random key offered
        self.assertEqual(again, first)
        self.assertEqual(setup.parse_env(again)['BB_MOBILE_API_KEY'], 'first-key-' + 'x' * 30)

    def test_merge_preserves_user_lines_and_fills_gaps(self):
        existing = '# mine\nBB_OLLAMA_HOST=http://192.168.1.9:11434\nCUSTOM=1\n'
        merged = setup.merge_env_text(existing, setup.build_settings(PUBLIC, Path('/r'), False))
        values = setup.parse_env(merged)
        self.assertEqual(values['BB_OLLAMA_HOST'], 'http://192.168.1.9:11434')
        self.assertEqual(values['CUSTOM'], '1')
        self.assertEqual(values['BB_SUPABASE_URL'], URL)
        self.assertTrue(merged.startswith('# mine'))


class CopyTests(unittest.TestCase):
    def test_copy_overwrites_code_but_never_touches_user_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            package, root = Path(tmp, 'pkg'), Path(tmp, 'root')
            (package / 'app/boses-bantay-mobile/services').mkdir(parents=True)
            (package / 'app/whisper-server').mkdir(parents=True)
            (package / 'app/boses-bantay-mobile/services/a.py').write_text('new')
            (package / 'app/whisper-server/app.py').write_text('w')
            (package / 'app/whisper-server/recordings').mkdir()
            (package / 'app/whisper-server/recordings/x.m4a').write_text('audio')
            (root / 'boses-bantay-mobile/services/.private').mkdir(parents=True)
            (root / 'boses-bantay-mobile/services/.private/node-identity.bin').write_text('identity')
            (root / 'boses-bantay-mobile/services/a.py').write_text('old')
            count = setup.copy_package(package, root, say=lambda *_: None)
            self.assertEqual(count, 2)
            self.assertEqual((root / 'boses-bantay-mobile/services/a.py').read_text(), 'new')
            self.assertEqual((root / 'boses-bantay-mobile/services/.private/node-identity.bin').read_text(), 'identity')
            self.assertFalse((root / 'whisper-server/recordings').exists())

    def test_incomplete_package_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(setup.SetupError):
                setup.copy_package(Path(tmp), Path(tmp, 'root'), say=lambda *_: None)


class DryRunTests(unittest.TestCase):
    def test_dry_run_changes_nothing_and_prints_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            package, root = Path(tmp, 'pkg'), Path(tmp, 'root')
            package.mkdir()
            (package / 'public-config.json').write_text(json.dumps(PUBLIC))
            lines = []
            code = setup.run_setup(root, package, dry_run=True, say=lines.append)
            self.assertEqual(code, 0)
            self.assertFalse(root.exists())
            self.assertTrue(any('winget' in line or 'ollama' in line for line in lines))

    def test_missing_public_config_stops_with_a_readable_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(setup.main(['--dry-run', '--root', tmp, '--package', tmp]), 1)


def make_repo(tmp, env_lines, extra_py=''):
    mobile = Path(tmp, 'boses-bantay-mobile')
    backend = mobile / 'services/chatbot/rag-bot'
    backend.mkdir(parents=True)
    (mobile / 'Boses Bantay Controls.cmd').write_text('@echo off\n')
    for name in ('mobile_api.py', 'node_agent.py', 'test_node_agent.py', 'verify_model.py', 'eval.py'):
        (backend / name).write_text('# ok\n' + (extra_py if name == 'node_agent.py' else ''))
    (backend / 'menu_kb.json').write_text('{}')
    (backend / 'requirements.txt').write_text('supabase\n')
    (backend / 'README.md').write_text('docs')
    (backend / '.env').write_text('SECRET=1')
    (backend / '.venv').mkdir()
    (backend / '.venv/x.py').write_text('x')
    bot = mobile / 'services/chatbot/bot-v2'
    (bot / 'evals').mkdir(parents=True)
    for name in ('app.py', 'start.py', 'requirements.txt', 'README.md', 'evals/eval.py', 'evals/sample.txt'):
        (bot / name).write_text('# ok\n')
    whisper = Path(tmp, 'whisper-server')
    whisper.mkdir()
    for name in build.WHISPER_FILES:
        (whisper / name).write_text('# w\n')
    (whisper / 'RUNNING.md').write_text('bb-abcdefghijklmnop')
    (whisper / 'recordings').mkdir()
    env = Path(tmp, '.env')
    env.write_text('\n'.join(env_lines))
    return mobile, whisper, env


class BuildTests(unittest.TestCase):
    ENV = [f'BB_SUPABASE_URL={URL}', f'BB_SUPABASE_ANON_KEY={ANON}', 'BB_MOBILE_API_KEY=local-private-key-123456']

    def test_package_contains_runtime_files_only_and_public_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            mobile, whisper, env = make_repo(tmp, self.ENV)
            out, _ = build.build(mobile, whisper, env, Path(tmp, 'out.zip'))
            with zipfile.ZipFile(out) as package:
                names = set(package.namelist())
                config = json.loads(package.read('public-config.json'))
            self.assertTrue(config.pop('package_version'))
            self.assertEqual(config, PUBLIC)
            self.assertIn('app/boses-bantay-mobile/services/chatbot/rag-bot/mobile_api.py', names)
            self.assertIn('app/boses-bantay-mobile/services/chatbot/rag-bot/menu_kb.json', names)
            for name in ('app.py', 'start.py', 'requirements.txt'):
                self.assertIn('app/boses-bantay-mobile/services/chatbot/bot-v2/' + name, names)
            self.assertFalse(any('evals' in name for name in names))
            self.assertIn('app/whisper-server/app.py', names)
            for banned in ('test_node_agent', 'verify_model', 'eval.py', 'README.md', '.env', '.venv', 'RUNNING.md', 'recordings'):
                self.assertFalse(any(banned in name for name in names), banned)
            self.assertIn('setup_host.py', names)
            self.assertIn('Setup-BosesBantay.cmd', names)

    def test_server_key_in_anon_slot_stops_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = [f'BB_SUPABASE_URL={URL}', f'BB_SUPABASE_ANON_KEY={jwt("service_role")}']
            mobile, whisper, path = make_repo(tmp, env)
            with self.assertRaises(build.BuildError):
                build.build(mobile, whisper, path, Path(tmp, 'out.zip'))
            self.assertFalse(Path(tmp, 'out.zip').exists())

    def test_private_value_in_a_staged_file_stops_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            mobile, whisper, env = make_repo(tmp, self.ENV, extra_py='KEY = "local-private-key-123456"\n')
            with self.assertRaises(build.BuildError) as raised:
                build.build(mobile, whisper, env, Path(tmp, 'out.zip'))
            self.assertNotIn('local-private-key-123456', str(raised.exception))

    def test_secret_looking_value_stops_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            mobile, whisper, env = make_repo(tmp, self.ENV, extra_py='T = "' + jwt('service_role') + '"\n')
            with self.assertRaises(build.BuildError):
                build.build(mobile, whisper, env, Path(tmp, 'out.zip'))


# ---------------------------------------------------------------- models
def make_ollama_models(folder, name='gemma4:e4b', blobs=('aaa', 'bbb'), missing=()):
    repo, _, tag = name.partition(':')
    manifest = Path(folder) / 'manifests/registry.ollama.ai/library' / repo / tag
    manifest.parent.mkdir(parents=True, exist_ok=True)
    digests = [f'sha256:{b}' for b in blobs]
    manifest.write_text(json.dumps({'config': {'digest': digests[0]}, 'layers': [{'digest': d} for d in digests[1:]]}))
    for digest in digests:
        if digest.split(':')[1] in missing:
            continue
        blob = Path(folder) / 'blobs' / digest.replace(':', '-')
        blob.parent.mkdir(parents=True, exist_ok=True)
        blob.write_bytes(b'x' * 10)


class ModelTests(unittest.TestCase):
    def test_fixed_model_folders_and_independent_ollama(self):
        dirs = setup.model_dirs(Path('/r'))
        self.assertEqual(dirs['ollama'], Path('/r/models/ollama'))
        self.assertEqual(dirs['hf'], Path('/r/models/huggingface'))
        values = setup.build_settings(PUBLIC, Path('/r'), False, local_key='k' * 43)
        self.assertEqual(values['BB_OLLAMA_MODELS'], '/r/models/ollama')
        self.assertEqual(values['BB_HF_HOME'], '/r/models/huggingface')
        self.assertTrue(values['BB_OLLAMA_HOST'].endswith(':11435'))  # own port, not the system Ollama's 11434

    def test_complete_vs_incomplete_ollama_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_ollama_models(Path(tmp, 'ok'))
            make_ollama_models(Path(tmp, 'partial'), missing=('bbb',))
            self.assertTrue(setup.ollama_model_complete(Path(tmp, 'ok'), 'gemma4:e4b'))
            self.assertFalse(setup.ollama_model_complete(Path(tmp, 'partial'), 'gemma4:e4b'))
            self.assertFalse(setup.ollama_model_complete(Path(tmp, 'none'), 'gemma4:e4b'))
            make_ollama_models(Path(tmp, 'latest'), name='bge-m3:latest')
            self.assertTrue(setup.ollama_model_complete(Path(tmp, 'latest'), 'bge-m3'))

    def test_copy_brings_only_what_is_missing_and_lists_the_model_last(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, destination = Path(tmp, 'src'), Path(tmp, 'dst')
            make_ollama_models(source, blobs=('aaa', 'bbb', 'ccc'))
            make_ollama_models(destination, name='other:1b', blobs=('ccc',))  # one shared blob already there
            setup.copy_ollama_model(source, destination, 'gemma4:e4b')
            self.assertTrue(setup.ollama_model_complete(destination, 'gemma4:e4b'))
            self.assertTrue(setup.ollama_model_complete(destination, 'other:1b'))

    def test_source_dirs_exclude_the_installs_own_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, 'root')
            setup.model_dirs(root)['ollama'].mkdir(parents=True)
            import os
            os.environ['OLLAMA_MODELS'] = str(setup.model_dirs(root)['ollama'])
            try:
                self.assertNotIn(setup.model_dirs(root)['ollama'], setup.ollama_source_dirs(root))
            finally:
                del os.environ['OLLAMA_MODELS']

    def test_whisper_model_detection_and_copy_resolves_cache_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub = Path(tmp, 'oldhub')
            repo = hub / setup.whisper_repo_name('small')
            (repo / 'blobs').mkdir(parents=True)
            (repo / 'refs').mkdir()
            (repo / 'refs/main').write_text('abc123')
            (repo / 'blobs/blob1').write_bytes(b'model-bytes')
            snap = repo / 'snapshots/abc123'
            snap.mkdir(parents=True)
            try:
                (snap / 'model.bin').symlink_to(repo / 'blobs/blob1')   # how the HF cache stores files
            except OSError:
                (snap / 'model.bin').write_bytes(b'model-bytes')
            hf_home = Path(tmp, 'new/huggingface')
            self.assertFalse(setup.whisper_model_present(hf_home, 'small'))
            self.assertTrue(setup.copy_whisper_model(hub, hf_home, 'small'))
            self.assertTrue(setup.whisper_model_present(hf_home, 'small'))
            copied = hf_home / 'hub' / setup.whisper_repo_name('small') / 'snapshots/abc123/model.bin'
            self.assertFalse(copied.is_symlink())
            self.assertEqual(copied.read_bytes(), b'model-bytes')
            self.assertFalse(setup.copy_whisper_model(hub, hf_home, 'large-v3'))  # not in the source

    def test_status_report_and_check_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertFalse(any(setup.model_status(root, False).values()))
            make_ollama_models(setup.model_dirs(root)['ollama'], 'gemma4:e4b')
            make_ollama_models(setup.model_dirs(root)['ollama'], 'bge-m3:latest')
            status = setup.model_status(root, False)
            self.assertTrue(status['gemma4:e4b'] and status['bge-m3'])
            self.assertFalse(status['speech model "small"'])
            self.assertEqual(setup.main(['--check', '--root', tmp]), 1)  # speech model still missing


class ExeRecipeTests(unittest.TestCase):
    def test_recipe_lists_both_files_and_launches_the_installer(self):
        import build_exe
        with tempfile.TemporaryDirectory() as tmp:
            recipe = build_exe.write_recipe(tmp, r'C:\out\BosesBantay-Setup.exe')
            text = recipe.read_bytes().decode()
            self.assertIn('AppLaunched=cmd /c Install.cmd', text)
            self.assertIn('FILE1="BosesBantay-Host-Setup.zip"', text)
            self.assertIn(r'TargetName=C:\out\BosesBantay-Setup.exe', text)
            self.assertIn('\r\n', text)
            launcher = Path(tmp, 'Install.cmd').read_text()
            self.assertIn('Expand-Archive', launcher)
            self.assertIn(r'%LOCALAPPDATA%\BosesBantay\setup-files', launcher)


if __name__ == '__main__':
    unittest.main()
