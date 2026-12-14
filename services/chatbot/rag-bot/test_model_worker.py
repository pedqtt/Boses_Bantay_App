import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import model_worker as worker
import models_page
import service_controller as sc


class ModelWorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.private = self.tmp.name

    def test_a_second_download_is_refused(self):
        with mock.patch.object(worker, 'launch') as launch:
            self.assertTrue(worker.start_job(self.private, [('language', 'qwen3:4b')]))
            self.assertFalse(worker.start_job(self.private, [('language', 'qwen3:4b')]))
        launch.assert_called_once()

    def test_only_one_worker_can_hold_the_lock(self):
        first = worker.take_lock(self.private)
        try:
            self.assertIsNone(worker.take_lock(self.private))
        finally:
            first.close()

    def test_a_dead_worker_is_reported_as_interrupted(self):
        with mock.patch.object(worker, 'launch'):
            worker.start_job(self.private, [('speech', 'small')])
        later = time.time() + worker.START_GRACE + 5
        with mock.patch.object(worker.time, 'time', lambda: later):
            self.assertEqual(worker.status(self.private)['state'], 'interrupted')

    def test_the_worker_records_the_result(self):
        with mock.patch.object(worker, 'launch'):
            worker.start_job(self.private, [('speech', 'small')])
        job = worker.Worker(self.private, controller=None)
        job.speech = lambda name: job.report('half', 0.5, force=True)
        job.run()
        self.assertEqual(worker.status(self.private)['state'], 'done')

    def test_cancel_is_seen_by_the_worker(self):
        with mock.patch.object(worker, 'launch'):
            worker.start_job(self.private, [('speech', 'small')])
        worker.request_cancel(self.private)
        job = worker.Worker(self.private, controller=None)
        job.run()
        self.assertEqual(worker.status(self.private)['state'], 'cancelled')


class StallTests(unittest.TestCase):
    def test_a_download_that_receives_nothing_is_stopped_for_a_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub = Path(tmp) / 'hub'
            controller = mock.Mock(settings=lambda: {'HF_HOME': tmp}, snapshot=lambda: {})
            job = worker.Worker(tmp, controller)
            job.stop = mock.Mock()
            clock = iter(range(0, 100000, worker.STALL_SECONDS))
            process = mock.Mock(poll=lambda: None)
            with mock.patch('start_all.voice_settings', return_value=(tmp, 'python')), \
                    mock.patch.object(worker.subprocess, 'Popen', return_value=process), \
                    mock.patch.object(worker.models, 'speech_hub', return_value=hub), \
                    mock.patch.object(worker.time, 'monotonic', lambda: next(clock)), \
                    mock.patch.object(worker.Cancel, 'wait', return_value=False):
                with self.assertRaisesRegex(worker.models.ModelNetworkError, 'stopped receiving'):
                    job.speech_once('small')
            job.stop.assert_called_once_with(process)


class FollowTests(unittest.TestCase):
    def test_one_unreadable_moment_does_not_freeze_the_progress(self):
        page = mock.Mock(downloading=True, follow_job=None)
        with mock.patch.object(models_page.worker, 'status', return_value={}):
            models_page.ModelsPage._follow(page)
        page.window.after.assert_called_once_with(500, page._follow)


class NgrokUpdateTests(unittest.TestCase):
    def controller(self, version, processes=()):
        made = sc.ServiceController.__new__(sc.ServiceController)
        made.private = Path(self.tmp.name)
        made.snapshot = lambda: {'processes': list(processes)}
        made.stop_targets = mock.Mock()
        made.record_event = lambda *_: None
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(sc, 'ngrok_version', return_value=version).start()
        self.launch = mock.patch.object(sc.subprocess, 'Popen').start()
        return made

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def updater(self, started):
        return {'name': 'ngrok.exe', 'command': 'C:/x/ngrok.exe update', 'started': started}

    def test_a_current_agent_is_left_alone(self):
        self.assertTrue(self.controller((3, 39, 0)).ngrok_current('C:/x/ngrok.exe'))
        self.launch.assert_not_called()

    def test_an_old_agent_starts_one_update(self):
        self.assertFalse(self.controller((3, 3, 1)).ngrok_current('C:/x/ngrok.exe'))
        self.launch.assert_called_once()

    def test_a_running_update_is_waited_for(self):
        now = sc.datetime.now(sc.timezone.utc).isoformat()
        self.assertFalse(self.controller((3, 3, 1), [self.updater(now)]).ngrok_current('C:/x/ngrok.exe'))
        self.launch.assert_not_called()

    def test_a_stalled_update_is_replaced(self):
        made = self.controller((3, 3, 1), [self.updater('2020-01-01T00:00:00.0000000Z')])
        self.assertFalse(made.ngrok_current('C:/x/ngrok.exe'))
        made.stop_targets.assert_called_once()
        self.launch.assert_called_once()

    def test_a_failed_update_is_explained(self):
        made = self.controller((3, 3, 1))
        made._ngrok_updater = mock.Mock(poll=lambda: 1)
        with self.assertRaisesRegex(RuntimeError, 'too old'):
            made.ngrok_current('C:/x/ngrok.exe')


if __name__ == '__main__':
    unittest.main()
