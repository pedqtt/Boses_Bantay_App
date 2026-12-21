import unittest
from types import SimpleNamespace as P
from unittest import mock

import card_answer

CARD = {'service_name': 'Barangay Clearance', 'section_id': 'abc', 'fee_amount': 50, 'fee_note': 'PHP 50 for residents and PHP 100 for non-residents',
        'office_hours': None, 'processing_time': 'same day', 'requirements': ['one valid ID', 'community tax certificate'], 'steps': []}
SECTION = P(number=2, source_id='sec-abc', content='Fee: PHP 50 for residents and PHP 100 for non-residents. Release: same day. Requirements: one valid ID and a community tax certificate.')
OTHER = P(number=1, source_id='sec-zzz', content='Unrelated text.')


class CardAnswerTests(unittest.TestCase):
    def test_one_clear_fact_is_answered_from_the_card_in_the_residents_language(self):
        text, passage = card_answer.build('How much is the barangay clearance?', CARD, (OTHER, SECTION), 'english')
        self.assertEqual((text, passage.number), ('The Barangay Clearance fee is PHP 50 for residents and PHP 100 for non-residents [2].', 2))
        self.assertEqual(card_answer.build('Magkano ang barangay clearance?', CARD, (SECTION,), 'tagalog')[0],
                         'PHP 50 for residents and PHP 100 for non-residents po ang bayad sa Barangay Clearance [2].')
        self.assertIn('one valid ID; community tax certificate', card_answer.build('What are the requirements for clearance?', CARD, (SECTION,), 'english')[0])
        self.assertIn('same day', card_answer.build('How long does the clearance take?', CARD, (SECTION,), 'english')[0])

    def test_unclear_or_uncitable_questions_fall_back_to_the_normal_path(self):
        self.assertIsNone(card_answer.build('How much is it and what are the requirements?', CARD, (SECTION,), 'english'))
        self.assertIsNone(card_answer.build('How much is the barangay clearance?', CARD, (OTHER,), 'english'))  # card section not retrieved
        self.assertIsNone(card_answer.build('What are the office hours?', CARD, (SECTION,), 'english'))  # card has no hours
        self.assertIsNone(card_answer.build('Tell me about clearance', CARD, (SECTION,), 'english'))
        partial = P(number=2, source_id='sec-abc', content='Fee: PHP 50 for residents and PHP 100 for non-residents, PHP 500 for rush.')
        self.assertIsNone(card_answer.build('How much is the barangay clearance?', CARD, (partial,), 'english'))  # section lists amounts the card lacks
        self.assertIsNone(card_answer.build('How much is the filing fee of a complaint?', CARD, (SECTION,), 'english'))  # different service
        wrong = dict(CARD, fee_note='PHP 60')
        self.assertIsNone(card_answer.build('How much is the barangay clearance?', wrong, (SECTION,), 'english'))  # figure not in the section
        with mock.patch.dict('os.environ', {'BB_CARD_ANSWERS': '0'}):
            self.assertIsNone(card_answer.build('How much is the barangay clearance?', CARD, (SECTION,), 'english'))

    def test_a_remembered_card_is_used_once(self):
        card_answer.remember('How much is it?', CARD)
        self.assertEqual(card_answer.take('how much is it'), CARD)
        self.assertIsNone(card_answer.take('how much is it'))


if __name__ == '__main__':
    unittest.main()
