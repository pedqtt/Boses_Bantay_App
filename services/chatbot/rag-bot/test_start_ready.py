import tempfile
import unittest
from pathlib import Path
from unittest import mock

import model_manager as models
import service_controller as sc


def controller(folder, labels, started='starting'):
    made = sc.ServiceController.__new__(sc.ServiceController)
    made.private = Path(folder)
    made.services = lambda: [sc.Service('api', 'Chatbot API', '', 8503, '')]
    made.snapshot = dict
    states = iter(labels)
    made.status = lambda service, snapshot: (lambda label: {'label': label, 'running': label != 'Stopped'})(next(states))
    made.start = lambda key: started
    return made


class StartReadyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.no_wait = mock.Mock(wait=lambda seconds: False)

    def test_waits_until_the_service_answers(self):
        made = controller(self.tmp.name, ['Stopped', 'Starting / not listening', 'Running'])
        self.assertEqual(made.start_ready('api', cancel=self.no_wait), (True, ''))

    def test_a_service_that_dies_is_reported_with_the_reason(self):
        made = controller(self.tmp.name, ['Stopped'] * 4)
        made._new_log_text = lambda key, offset: "ModuleNotFoundError: No module named 'x'"
        ok, message = made.start_ready('api', cancel=self.no_wait)
        self.assertFalse(ok)
        self.assertIn('setup file', message)

    def test_a_refused_start_is_reported(self):
        made = controller(self.tmp.name, ['Stopped'])
        made.start = mock.Mock(side_effect=RuntimeError('Port 8503 belongs to another process'))
        self.assertEqual(made.start_ready('api', cancel=self.no_wait), (False, 'Port 8503 belongs to another process'))

    def test_download_meter_says_amount_speed_and_time_left(self):
        times = iter([0, 4])
        meter = models.Meter(lambda: next(times))
        meter.text(0, 2e9)
        self.assertEqual(meter.text(40e6, 2e9), '0.0 of 2.0 GB  \u00b7  10.0 MB/s  \u00b7  3 min left')


if __name__ == '__main__':
    unittest.main()
