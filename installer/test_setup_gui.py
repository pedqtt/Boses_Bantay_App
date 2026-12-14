"""Tests for the setup window's logic (no real window is opened)."""
import json
import sys
import tempfile
import threading
import time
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
            fake.StringVar.return_value.get.return_value = 'qwen3:4b'
            fake.BooleanVar.return_value.get.return_value = True
            with tempfile.TemporaryDirectory() as tmp:
                window = gui.Installer(Path(tmp, 'root'), tmp, dry_run=True)
                window.show_models()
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
