"""Tests for the setup window's logic (no real window is opened)."""
import json
import sys
import tempfile
import threading
import time
import zipfile
import hashlib
import io
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import setup_gui as gui  # noqa: E402
import setup_host as setup  # noqa: E402

PUBLIC = {'supabase_url': 'https://abc.supabase.co', 'supabase_anon_key': 'sb_publishable_abc'}


def drain(worker, timeout=5):
    events, end = [], time.time() + timeout
    while time.time() < end:
        try:
            event = worker.events.get(timeout=0.1)
        except Exception:
            continue
        events.append(event)
        if event[0] == 'done':
            break
    return events


class HelperTests(unittest.TestCase):
    def test_clean_strips_colour_codes(self):
        self.assertEqual(gui.clean('\x1b[?25l\x1b[1mpulling 49%\x1b[0m  '), 'pulling 49%')

    def test_progress_lines_are_recognised(self):
        for line in ('pulling abc: 49% ▕████  ▏ 1.2 GB/2.5 GB', '  25.7 MB / 25.7 MB', 'Downloading 12 %'):
            self.assertTrue(gui.is_progress(line), line)
        self.assertFalse(gui.is_progress('Successfully verified installer hash'))


class WorkerTests(unittest.TestCase):
    def test_dry_run_reports_all_steps_then_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp, 'pkg')
            package.mkdir()
            (package / 'public-config.json').write_text(json.dumps(PUBLIC))
            worker = gui.SetupWorker(Path(tmp, 'root'), package, dry_run=True)
            worker.start()
            events = drain(worker)
            self.assertEqual([v for k, v in events if k == 'step'], [1, 2, 3, 4, 5, 6, 7])
            self.assertEqual(events[-1], ('done', 0))
            self.assertFalse(Path(tmp, 'root').exists())

    def test_failure_is_reported_and_done_is_always_sent(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = gui.SetupWorker(Path(tmp, 'root'), Path(tmp), dry_run=True)  # no public-config.json
            worker.start()
            events = drain(worker)
            self.assertEqual(events[-1], ('done', 1))
            self.assertTrue(any(k == 'say' and 'Setup stopped' in v for k, v in events))

    def test_unexpected_crash_still_finishes(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(setup, 'run_setup', side_effect=RuntimeError('boom')):
            worker = gui.SetupWorker(tmp, tmp)
            worker.start()
            events = drain(worker)
            self.assertEqual(events[-1], ('done', 1))

    def test_enrollment_handshake_and_retry(self):
        calls = []

        def fake_run_setup(root, package, say, detail, cancel, step, enrollment, **flags):
            calls.append(enrollment(None))
            calls.append(enrollment('wrong code'))
            return 0

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(setup, 'run_setup', fake_run_setup):
            worker = gui.SetupWorker(tmp, tmp)
            worker.start()
            first = worker.events.get(timeout=3)
            self.assertEqual(first, ('ask', None))
            worker.answer(('ABC123', 'Laptop'))
            second = worker.events.get(timeout=3)
            self.assertEqual(second, ('ask', 'wrong code'))
            worker.answer(None)
            self.assertEqual(drain(worker)[-1], ('done', 0))
            self.assertEqual(calls, [('ABC123', 'Laptop'), None])

    def test_cancel_releases_a_waiting_enrollment(self):
        def fake_run_setup(root, package, say, detail, cancel, step, enrollment, **flags):
            return 0 if enrollment(None) is None else 1

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(setup, 'run_setup', fake_run_setup):
            worker = gui.SetupWorker(tmp, tmp)
            worker.start()
            self.assertEqual(worker.events.get(timeout=3), ('ask', None))
            worker.stop()
            self.assertEqual(drain(worker)[-1], ('done', 0))


class RunnerTests(unittest.TestCase):
    def test_streams_output_lines_and_logs_them(self):
        lines = []
        runner = setup.Runner(say=lambda *_: None, detail=lines.append)
        result = runner.run([sys.executable, '-c', 'print("one"); print("two")'])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(lines, ['one', 'two'])

    def test_failed_command_raises_a_readable_error(self):
        runner = setup.Runner(say=lambda *_: None, detail=lambda *_: None)
        with self.assertRaises(setup.SetupError):
            runner.run([sys.executable, '-c', 'import sys; sys.exit(3)'])

    def test_cancel_stops_a_running_command(self):
        cancel = threading.Event()
        runner = setup.Runner(say=lambda *_: None, detail=lambda line: cancel.set(), cancel=cancel)
        code = 'import time\nprint("start", flush=True)\ntime.sleep(60)'
        started = time.time()
        with self.assertRaises(setup.SetupError):
            runner.run([sys.executable, '-c', code])
        self.assertLess(time.time() - started, 20)



class WindowFlowTests(unittest.TestCase):
    """Drives the real Installer class against a stand-in for tkinter, to catch wiring mistakes
    (a real window cannot be opened in this environment)."""

    def test_pages_flow_from_welcome_to_done(self):
        fake = mock.MagicMock()
        with mock.patch.object(gui, 'tk', fake), mock.patch.object(gui, 'ttk', fake), \
                mock.patch.object(gui, 'scrolledtext', fake), mock.patch.object(gui, 'messagebox', fake), \
                mock.patch.object(gui, 'filedialog', fake), mock.patch.object(gui, 'kit', fake):
            fake.TclError = Exception
            fake.panel.return_value = (fake.head, fake.body)
            fake.StringVar.return_value.get.return_value = 'qwen3:4b'
            fake.BooleanVar.return_value.get.return_value = True
            with tempfile.TemporaryDirectory() as tmp:
                window = gui.Installer(Path(tmp, 'root'), tmp, dry_run=True)
                window.begin()
                window.worker.events.put(('step', 3))
                window.worker.events.put(('say', 'hello'))
                window.worker.events.put(('detail', 'pulling 10%'))
                window.worker.events.put(('ask', None))
                window.worker.events.put(('done', 0))
                time.sleep(0.3)
                window.worker.stop()
                window.poll()
                window.finish_enrollment(None)
                window.show_done(True)
                window.show_done(False)
                window.on_close()
                self.assertTrue(fake.Tk.called)


class SpaceTests(unittest.TestCase):
    def test_a_new_computer_counts_tools_libraries_models_and_caches(self):
        need = gui.space_needed({'ollama', 'ngrok', 'ffmpeg', 'packages'}, True, ['qwen3:4b', 'nomic-embed-text', 'large-v3'])
        self.assertEqual(need['total'], need['system'] + need['folder'])
        self.assertEqual(need['folder'], 2660 + 2382 + 262 + 2948)
        self.assertEqual(need['system'], 3472 + 24 + 674 + 1950 + 10 + 252 + 1450)
        self.assertLess(need['total'] / 1024, 16)  # the figure the agreement promises

    def test_what_is_already_installed_is_not_counted(self):
        need = gui.space_needed({'packages'}, False, [])
        self.assertEqual((need['total'], need['download']), (710 + 184, 184))
        self.assertEqual(list(need['rows']), ['packages'])


class SpeechDownloadTests(unittest.TestCase):
    DATA = bytes(range(256)) * 40

    def server(self, drop_first=False):
        data, dropped = self.DATA, []

        class Reply(io.BytesIO):
            status = 206

        def urlopen(request, timeout=None):
            first, last = map(int, request.get_header('Range')[6:].split('-'))
            self.asked.append((first, last))
            piece = data[first:last + 1]
            if drop_first and not dropped:
                dropped.append(1)
                piece = piece[:100]
            return Reply(piece)

        return mock.patch.object(setup.urllib.request, 'urlopen', urlopen)

    def fetch(self, sha256=None, **server):
        with self.server(**server), mock.patch.object(setup, 'SPLIT_ABOVE', 1000):
            setup.fetch_file(setup.Runner(say=lambda *_: None), 'https://x', self.target, len(self.DATA),
                             sha256 or hashlib.sha256(self.DATA).hexdigest(), lambda *_: None)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target, self.asked = Path(tmp.name) / 'model.bin', []

    def test_pieces_are_joined_into_the_whole_file(self):
        self.fetch(drop_first=True)
        self.assertEqual(self.target.read_bytes(), self.DATA)

    def test_a_half_finished_piece_is_continued(self):
        self.target.with_name('model.bin.part0').write_bytes(self.DATA[:500])
        self.fetch()
        self.assertIn(500, [first for first, _ in self.asked])
        self.assertEqual(self.target.read_bytes(), self.DATA)

    def test_a_damaged_file_is_not_kept(self):
        with self.assertRaisesRegex(OSError, 'damaged'):
            self.fetch(sha256='0' * 64)
        self.assertFalse(self.target.exists())


class NgrokInstallTests(unittest.TestCase):
    def install(self, ready):
        ran = []
        runner = setup.Runner(say=lambda *_: None)
        runner.run = lambda command, **_: ran.append([str(part) for part in command])
        runner.pause = lambda *_: None
        with mock.patch.object(setup, 'ngrok_ready', return_value=ready):
            setup.install_ngrok(runner)
        return ran

    def test_the_old_package_is_removed_before_the_store_one(self):
        first, second = self.install(True)
        self.assertIn('uninstall', first)
        self.assertIn('msstore', second)

    def test_a_failed_install_is_explained(self):
        with self.assertRaisesRegex(setup.SetupError, 'Microsoft Store'):
            self.install(False)

    def test_an_old_agent_is_not_counted_as_installed(self):
        with mock.patch.object(setup, 'find_tool', return_value='ngrok.exe'), \
                mock.patch.object(setup, 'ngrok_version', return_value=(3, 3, 1)):
            self.assertFalse(setup.ngrok_ready())


class SafetyTests(unittest.TestCase):
    def test_failures_are_explained(self):
        self.assertIn('internet', setup.explain(['ReadTimeoutError: Read timed out.']))
        self.assertIn('disk is full', setup.explain(['OSError: [Errno 28] No space left on device']))
        self.assertIn('in use', setup.explain(['PermissionError: [WinError 32] being used by another process']))
        self.assertIn('log folder', setup.explain(['something else']))

    def test_winget_lines_become_progress(self):
        self.assertAlmostEqual(setup.winget_fraction('  512 MB /  1.00 GB'), 0.4)
        self.assertAlmostEqual(setup.winget_fraction('   50%'), 0.4)
        self.assertEqual(setup.winget_fraction('Successfully installed'), 1.0)
        self.assertIsNone(setup.winget_fraction('Found Ollama'))

    def test_a_failed_command_is_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / 'tried'
            code = f"import pathlib,sys; p=pathlib.Path(r'{flag}'); ok=p.exists(); p.write_text('x'); sys.exit(0 if ok else 1)"
            said = []
            runner = setup.Runner(say=said.append, detail=lambda *_: None)
            runner.pause = lambda seconds: None
            self.assertEqual(runner.run([sys.executable, '-c', code], attempts=3).returncode, 0)
            self.assertEqual(len(said), 1)

    def test_a_quiet_command_can_still_be_cancelled(self):
        cancel = threading.Event()
        runner = setup.Runner(say=lambda *_: None, detail=lambda *_: None, cancel=cancel)
        threading.Timer(0.5, cancel.set).start()
        started = time.time()
        with self.assertRaises(setup.SetupError):
            runner.run([sys.executable, '-c', 'import time; time.sleep(60)'])
        self.assertLess(time.time() - started, 15)

    def test_only_one_setup_at_a_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / '.private').mkdir()
            first = setup.lock_setup(tmp)
            try:
                with self.assertRaises(setup.SetupError):
                    setup.lock_setup(tmp)
            finally:
                first.close()
            setup.lock_setup(tmp).close()

    def test_a_half_made_environment_is_not_trusted(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / 'python.exe'
            broken.write_bytes(b'')
            self.assertFalse(setup.venv_works(broken))


class ModelChoiceTests(unittest.TestCase):
    def test_model_picked_in_setup_is_saved_and_can_be_changed(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(setup.subprocess, 'run'):
            runner = setup.Runner(say=lambda *_: None)
            for model in ('gemma3:4b', 'qwen3:8b'):
                setup.write_settings(runner, tmp, PUBLIC, False, model)
                self.assertEqual(setup.chosen_models(tmp)['chat'], model)
                self.assertEqual(setup.required_ollama_models(model)[0], model)
            setup.write_settings(runner, tmp, PUBLIC, False, speech_model='medium')
            self.assertEqual(setup.chosen_models(tmp)['speech'], 'medium')
            setup.write_settings(runner, tmp, PUBLIC, False)  # no choice made: the earlier one stays
            self.assertEqual(setup.chosen_models(tmp)['chat'], 'qwen3:8b')


class OneProgramTests(unittest.TestCase):
    def installed(self, tmp, version='v1'):
        root = Path(tmp, 'root')
        python = setup.rag_bot_dir(root) / '.venv' / 'Scripts' / 'python.exe'
        python.parent.mkdir(parents=True)
        python.write_text('')
        setup.write_marker(root, version)
        package = Path(tmp, 'pkg')
        package.mkdir()
        (package / 'public-config.json').write_text(json.dumps({**PUBLIC, 'package_version': version}))
        return root, package

    def test_fresh_computer_shows_setup(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(gui.startup_action(Path(tmp, 'root'), tmp), 'setup')

    def test_installed_computer_opens_the_app_directly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, package = self.installed(tmp)
            self.assertEqual(gui.startup_action(root, package), 'app')
            self.assertEqual(gui.startup_action(root, package, force_setup=True), 'setup')

    def test_newer_package_runs_setup_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, package = self.installed(tmp, 'v1')
            (package / 'public-config.json').write_text(json.dumps({**PUBLIC, 'package_version': 'v2'}))
            self.assertEqual(gui.startup_action(root, package), 'setup')

    def test_missing_environment_means_not_installed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, 'root')
            setup.write_marker(root, 'v1')
            self.assertFalse(setup.is_installed(root))

    def test_successful_dry_free_run_writes_no_marker_but_real_marker_roundtrips(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(setup.installed_version(tmp))
            setup.write_marker(tmp, '20261213')
            self.assertEqual(setup.installed_version(tmp), '20261213')

    def test_launch_uses_pythonw_in_the_app_folder_without_a_console(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = self.installed(tmp)
            scripts = setup.rag_bot_dir(root) / '.venv' / 'Scripts'
            (scripts / 'pythonw.exe').write_text('')
            with mock.patch.object(setup.subprocess, 'Popen') as popen:
                setup.launch_services_app(root)
            command = popen.call_args[0][0]
            self.assertTrue(command[0].endswith('pythonw.exe'))
            self.assertTrue(command[1].endswith('open_controls.py'))
            self.assertEqual(popen.call_args[1]['cwd'], str(setup.rag_bot_dir(root)))

    def test_shortcut_opens_the_app_directly(self):
        lines = []
        runner = setup.Runner(dry_run=True, say=lines.append)
        setup.create_shortcut(runner, Path('C:/x'))
        text = ' '.join(lines)
        self.assertIn('pythonw.exe', text)
        self.assertIn('open_controls.py', text)
        self.assertNotIn('Controls.cmd', text)


if __name__ == '__main__':
    unittest.main()
