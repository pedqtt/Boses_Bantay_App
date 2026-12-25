import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import app_update

BOT = 'app/boses-bantay-mobile/services/chatbot/rag-bot/'


def package(version='20261220120000', extra=None, omit_required=False):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        z.writestr('public-config.json', json.dumps({'package_version': version}))
        if not omit_required:
            z.writestr(BOT + 'mobile_api.py', 'NEW API')
        z.writestr(BOT + 'menu_flow.py', 'NEW MENU')
        z.writestr(BOT + '.env', 'SECRET=should-not-be-copied')
        z.writestr(BOT + '.private/key.bin', 'nope')
        for name, text in (extra or {}).items():
            z.writestr(name, text)
    return buffer.getvalue()


def opener_for(data, sha=None):
    files = {app_update.PACKAGE_NAME: data, app_update.PACKAGE_NAME + '.sha256': (sha or hashlib.sha256(data).hexdigest()).encode()}

    class Response:
        def __init__(self, body): self.body = body
        def read(self, n=-1): return self.body[:n] if n >= 0 else self.body
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def opener(request, timeout=0):
        name = request.full_url.rsplit('/', 1)[1]
        return Response(files[name])
    return opener


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        bot = self.root / 'boses-bantay-mobile/services/chatbot/rag-bot'
        (bot / '.private').mkdir(parents=True)
        (bot / 'mobile_api.py').write_text('OLD API'); (bot / 'menu_flow.py').write_text('OLD MENU')
        (bot / '.env').write_text('MY=settings'); (bot / '.private/key.bin').write_text('mine')
        (self.root / '.private').mkdir()
        (self.root / '.private/install-complete.json').write_text(json.dumps({'package_version': '20260101000000'}))
        self.bot = bot

    def test_check_reports_a_newer_version(self):
        result = app_update.check(opener_for(package()), self.root)
        self.assertEqual((result['state'], result['installed'], result['latest']), ('available', '20260101000000', '20261220120000'))

    def test_check_reports_current_when_versions_match(self):
        self.assertEqual(app_update.check(opener_for(package('20260101000000')), self.root)['state'], 'current')

    def test_apply_replaces_program_files_and_keeps_settings(self):
        data = package()
        copied = app_update.apply(data, self.root)
        self.assertGreaterEqual(copied, 2)
        self.assertEqual((self.bot / 'mobile_api.py').read_text(), 'NEW API')
        self.assertEqual((self.bot / '.env').read_text(), 'MY=settings')
        self.assertEqual((self.bot / '.private/key.bin').read_text(), 'mine')
        self.assertEqual(app_update.installed_version(self.root), '20261220120000')
        backups = list((self.root / '.private/update-backups').glob('*.zip'))
        self.assertEqual(len(backups), 1)
        app_update.restore(backups[0], self.root)
        self.assertEqual((self.bot / 'mobile_api.py').read_text(), 'OLD API')

    def test_a_download_that_does_not_match_its_fingerprint_is_refused(self):
        with self.assertRaises(app_update.UpdateError):
            app_update.fetch(opener_for(package(), sha='0' * 64))
        with self.assertRaises(app_update.UpdateError):
            app_update.fetch(opener_for(package(), sha='not-a-hash'))

    def test_unsafe_or_incomplete_packages_are_refused_and_change_nothing(self):
        for bad in (package(extra={'../evil.py': 'x'}), package(omit_required=True)):
            with self.assertRaises(app_update.UpdateError):
                app_update.apply(bad, self.root)
        self.assertEqual((self.bot / 'mobile_api.py').read_text(), 'OLD API')
        self.assertEqual(app_update.installed_version(self.root), '20260101000000')

    def test_no_published_update_says_so(self):
        from urllib.error import HTTPError
        def missing(request, timeout=0): raise HTTPError(request.full_url, 404, 'Not Found', {}, None)
        with self.assertRaises(app_update.NothingPublished) as ctx:
            app_update.check(missing, self.root)
        self.assertIn('latest version', str(ctx.exception))

    def test_network_failure_is_a_plain_message(self):
        def broken(request, timeout=0): raise OSError('offline')
        with self.assertRaises(app_update.UpdateError) as ctx:
            app_update.check(broken, self.root)
        self.assertIn('internet', str(ctx.exception))


class OldChatbotTests(unittest.TestCase):
    def test_old_files_go_to_a_backup_and_everything_else_stays(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, 'boses-bantay-mobile/services/chatbot/rag-bot')
            for name in ('chat.py', 'chat_runtime.py', 'mobile_api.py', 'ingestion/parse.py', '.private/key.bin', 'menu_kb.json'):
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_text(name)
            self.assertEqual(app_update.remove_old_chatbot(tmp), 0)  # the new bot is not here yet
            (folder.parent / 'bot-v2').mkdir()
            (folder.parent / 'bot-v2/start.py').write_text('')
            self.assertEqual(app_update.remove_old_chatbot(tmp), 2)
            left = {path.relative_to(folder).as_posix() for path in folder.rglob('*') if path.is_file()}
            self.assertEqual(left, {'chat_runtime.py', 'mobile_api.py', '.private/key.bin', 'menu_kb.json'})
            with zipfile.ZipFile(Path(tmp, '.private/update-backups/old-chatbot.zip')) as saved:
                self.assertEqual(len(saved.namelist()), 2)

    def test_first_start_is_reported_once_per_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, '.private').mkdir()
            Path(tmp, app_update.MARKER).write_text('{"package_version": "2"}')
            self.assertEqual([app_update.first_start_after_update(tmp) for _ in range(2)], [True, False])


if __name__ == '__main__':
    unittest.main()
