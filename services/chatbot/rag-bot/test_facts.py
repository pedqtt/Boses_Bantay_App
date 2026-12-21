import unittest

from ingestion import facts

SECTION = {'heading': 'Section 4. Barangay Clearance',
           'content': 'Requirements: one valid ID and a cedula. Fee: PHP 50 for residents and PHP 100 for non-residents. Release: same day if requested before 3:00 PM.'}


class FactTests(unittest.TestCase):
    def test_quotes_must_be_in_the_section_and_values_inside_their_quote(self):
        ok = {'type': 'fee', 'value': 'PHP 100', 'quote': 'PHP 100 for non-residents'}
        self.assertEqual(facts.check(ok, SECTION['content']), '')
        invented = {'type': 'fee', 'value': 'PHP 150', 'quote': 'PHP 150 for tourists'}
        self.assertEqual(facts.check(invented, SECTION['content']), 'quote not in section')
        wrong_value = {'type': 'fee', 'value': 'PHP 500', 'quote': 'PHP 100 for non-residents'}
        self.assertEqual(facts.check(wrong_value, SECTION['content']), 'value has a number not in its quote')
        self.assertEqual(facts.check({'type': 'gossip', 'value': 'x', 'quote': 'Fee'}, SECTION['content']), 'incomplete')

    def test_a_paraphrased_quote_is_replaced_by_the_sections_own_sentence(self):
        fact = {'type': 'fee', 'value': 'PHP 100', 'quote': 'non-residents pay PHP 100'}
        self.assertEqual(facts.check(fact, SECTION['content']), '')
        self.assertEqual(fact['quote'], 'Fee: PHP 50 for residents and PHP 100 for non-residents.')
        self.assertTrue(fact['quote_repaired'])

    def test_cards_are_completed_with_every_fee_tier_and_rules_never_become_fees(self):
        accepted = [{'type': 'fee', 'value': 'PHP 50', 'quote': 'Fee: PHP 50 for residents and PHP 100 for non-residents.'},
                    {'type': 'fee', 'value': 'PHP 100', 'quote': 'Fee: PHP 50 for residents and PHP 100 for non-residents.'},
                    {'type': 'processing_time', 'value': 'same day if requested before 3:00 PM', 'quote': 'Release: same day if requested before 3:00 PM.'}]
        card = facts.complete_card({'service_name': 'Barangay Clearance', 'fee': 'PHP 50'}, accepted, SECTION)
        self.assertEqual(card['fee'], 'Fee: PHP 50 for residents and PHP 100 for non-residents.')
        self.assertEqual(card['processing_time'], 'same day if requested before 3:00 PM')
        penalty_only = [{'type': 'penalty', 'value': 'PHP 500', 'quote': 'PHP 500 for the second offense'}]
        self.assertIsNone(facts.complete_card(None, penalty_only, {'heading': 'Section 13. Parking', 'content': ''}))
        made = facts.complete_card(None, accepted[:1], SECTION)
        self.assertEqual(made['service_name'], 'Barangay Clearance')


if __name__ == '__main__':
    unittest.main()
