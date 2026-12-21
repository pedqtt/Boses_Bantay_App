import unittest
from types import SimpleNamespace as P
from unittest import mock

import answer_guard

CURFEW = P(number=1, content='Minors may not stay in public places from 10:00 PM to 4:00 AM. Exceptions: a minor accompanied by a parent or legal guardian, or going to school, work or an emergency.')
FEE = P(number=2, content='The fee is PHP 50. Release is the same day.')


class AnswerGuardTests(unittest.TestCase):
    def test_a_wrong_no_exceptions_is_caught_in_english_and_tagalog(self):
        for answer in ('The curfew has no exceptions [1].', 'Wala po ang exceptions sa curfew ng minors [1].',
                       'The document does not specify any exceptions to the curfew [1].'):
            self.assertTrue(answer_guard.problems('Any exceptions to the curfew?', answer, (CURFEW,)), answer)
        self.assertFalse(answer_guard.problems('Any exceptions?', 'Yes, a minor with a parent or guardian is exempt [1].', (CURFEW,)))
        self.assertFalse(answer_guard.problems('Any exceptions?', 'There are no exceptions to the fee [2].', (FEE,)))  # passage lists none

    def test_an_echoed_question_and_missing_amount_or_time_are_caught(self):
        self.assertTrue(answer_guard.problems('May exceptions ba?', 'Mayroon po ba exceptions sa curfew? [1]', (CURFEW,)))
        self.assertTrue(answer_guard.problems('How much is the fee?', 'The fee is free of charge [2].', (FEE,)))
        self.assertFalse(answer_guard.problems('How much is the fee?', 'The fee is PHP 50 [2].', (FEE,)))
        self.assertFalse(answer_guard.problems('When is it released?', 'Release is the same day [2].', (FEE,)))

    def test_fallback_quotes_the_passage_and_the_switch_turns_the_guard_off(self):
        self.assertIn('Exceptions: a minor accompanied by a parent', answer_guard.fallback('', (CURFEW,)))
        with mock.patch.dict('os.environ', {'BB_ANSWER_GUARD': '0'}):
            self.assertEqual(answer_guard.problems('x', 'There are no exceptions [1].', (CURFEW,)), [])


if __name__ == '__main__':
    unittest.main()
