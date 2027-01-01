import time, unittest
from unittest.mock import patch
import related


class Related(unittest.TestCase):
    def test_a_slow_or_failing_pick_gives_no_rows_and_does_not_wait(self):
        began = time.time()
        with patch.object(related, "WAIT", 0.05):
            self.assertEqual(related.soon(lambda: time.sleep(1) or ["late"]), [])
        self.assertLess(time.time() - began, 0.5)
        self.assertEqual(related.soon(lambda: 1 / 0), [])
        self.assertEqual(related.soon(lambda: ["Magkano ang bayad sa cedula?"]), ["Magkano ang bayad sa cedula?"])

    def test_what_residents_typed_is_never_offered(self):
        with patch.object(related.services, "current", return_value=[]), patch.object(related.services, "unlisted_buttons", return_value=[]), \
             patch.object(related, "_candidates", return_value=[]) as candidates:
            related.rows([], "pa reserve sa court", "Sagot.\n\nSource: a.pdf p.1", True)
        self.assertEqual(candidates.call_args.args[5], {})

    def test_only_close_questions_are_offered_and_the_closest_first(self):
        vectors = [[1, 0], [0, 1], [0.6, 0.8], [0.9, 0.436], [0.2, 0.98]]  # said, asked, then the options
        with patch.object(related.services, "current", return_value=[]), patch.object(related.services, "unlisted_buttons", return_value=[]), \
             patch.object(related, "_candidates", return_value=["near", "nearest", "far"]), patch.object(related.fixes, "on_hold", return_value=False), \
             patch.object(related.groups, "embed", return_value=vectors):
            self.assertEqual(related.rows([], "q", "Sagot.\n\nSource: a.pdf p.1", True), ["nearest", "near"])
            self.assertEqual(related.rows([], "q", "Sagot na walang source.", True), [])


if __name__ == "__main__": unittest.main()
