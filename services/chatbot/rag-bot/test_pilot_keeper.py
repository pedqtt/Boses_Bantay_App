import unittest
from unittest.mock import MagicMock, patch
import pilot_keeper


class Keeper(unittest.TestCase):
    def test_a_service_is_started_only_after_two_looks_found_it_stopped(self):
        controller = MagicMock(); controller.start_ready.return_value = (True, '')
        up = {key: True for key in pilot_keeper.SERVICES}
        with patch.object(pilot_keeper, 'running', return_value={**up, 'api': False}), patch.object(pilot_keeper, 'say'):
            missed = pilot_keeper.check(controller, set())
            controller.start_ready.assert_not_called()
            self.assertEqual(pilot_keeper.check(controller, missed), set())
        controller.start_ready.assert_called_once_with('api')


if __name__ == '__main__':
    unittest.main()
