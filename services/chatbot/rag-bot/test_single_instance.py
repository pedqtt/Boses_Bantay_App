import threading
import unittest
from unittest import mock

import desktop_controls
import single_instance


class SingleInstanceTests(unittest.TestCase):
    def test_a_second_start_reaches_the_running_app(self):
        got, arrived = [], threading.Event()
        address = ('127.0.0.1', 0)
        server = single_instance.listen(lambda command: (got.append(command), arrived.set()), address)
        self.addCleanup(server.close)
        self.assertTrue(single_instance.send('show', server.getsockname()))
        self.assertTrue(arrived.wait(5))
        self.assertEqual(got, ['show'])

    def test_nothing_running(self):
        self.assertFalse(single_instance.send('show', ('127.0.0.1', 1)))


class CloseTests(unittest.TestCase):
    def close(self, node_stop, running):
        app = mock.Mock(node_stop=node_stop, current_states={'api': {'running': running}}, told_background=False)
        with mock.patch.object(desktop_controls.messagebox, 'showinfo'):
            desktop_controls.DesktopControls.close(app)
        return app

    def test_closing_while_hosting_only_hides_the_window(self):
        for node_stop, running in ((mock.Mock(), False), (None, True)):
            app = self.close(node_stop, running)
            app.root.withdraw.assert_called_once()
            app.quit.assert_not_called()

    def test_closing_with_nothing_to_host_quits(self):
        app = self.close(None, False)
        app.quit.assert_called_once()
        app.root.withdraw.assert_not_called()
