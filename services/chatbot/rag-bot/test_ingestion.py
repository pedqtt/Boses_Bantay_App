import unittest

from ingestion import build_document
from ingestion.clean import clean_page, mark_blanks
from ingestion.parse import Unit
from ingestion.chunk import pieces, split_long


class CleanTests(unittest.TestCase):
    def test_one_word_per_line_text_is_joined_and_numbered_headings_split(self):
        words = 'SAMPLE RULES Barangay San Isidro Only 1. CURFEW POLICY Residents below 18 are home by 10:00 PM 2. NOISE CONTROL Avoid loud noise at night'.split()
        text = clean_page('\n \n'.join(words))
        self.assertIn('1. CURFEW POLICY Residents below 18 are home by 10:00 PM', text)
        self.assertIn('\n\n2. NOISE CONTROL Avoid loud noise', text)

    def test_blanks_become_not_specified(self):
        self.assertEqual(mark_blanks('Fee: ₱[___] for [] hours'), 'Fee: ₱(not specified) for (not specified) hours')

    def test_hyphenated_line_breaks_are_joined(self):
        self.assertEqual(clean_page('The ordi-\nnance applies.'), 'The ordinance applies.')


class StructureTests(unittest.TestCase):
    def build(self, text, title=None):
        return build_document('Sample_Ordinance.txt', [Unit(None, text)], title=title)

    def test_sections_keep_their_own_headings_and_labels(self):
        text = ('Section 1. Title\nThis is the Noise Regulation Ordinance of the barangay.\n'
                'Section 7. Special Events Permit\nApply at least 3 days before any event with amplified sound. The permit states the date and venue.\n'
                'Section 17. Repealing Clause\nAll inconsistent barangay issuances are repealed.')
        built = self.build(text, title='Noise Ordinance')
        headings = [s['heading'] for s in built.sections]
        self.assertEqual(headings, ['Section 1. Title', 'Section 7. Special Events Permit', 'Section 17. Repealing Clause'])
        permit = built.sections[1]
        self.assertEqual(permit['context_header'], 'Noise Ordinance › Section 7. Special Events Permit')
        self.assertIn('3 days', permit['content'])
        self.assertTrue(built.sections[2]['is_boilerplate'])
        self.assertEqual(built.sections[2]['search_weight'], 0.3)

    def test_no_chunk_starts_mid_word_and_pieces_stay_inside_their_section(self):
        body = ' '.join(f'Sentence number {i} says something useful about the permit.' for i in range(60))
        built = self.build('Section 5. Rules\n' + body)
        for section in built.sections:
            self.assertLessEqual(len(section['content']), 2500)
            self.assertTrue(section['content'][0].isupper() or section['content'][0].isdigit())
            for piece in section['pieces']:
                self.assertIn(piece.split(' ')[0], section['content'])

    def test_sample_documents_are_flagged_and_labelled(self):
        built = build_document('guide.txt', [Unit(None, 'SYNTHETIC TEST DATA: Fictional Barangay Halimbawa.\n\nStudy room\nThe study room opens Tuesday to Saturday from 10 AM to 6 PM every week.')])
        self.assertTrue(built.is_sample)
        self.assertIn('[sample document]', built.sections[-1]['context_header'])

    def test_scanned_pages_are_reported(self):
        built = build_document('scan.pdf', [Unit(1, '', scanned=True)])
        self.assertTrue(any('no readable text' in w for w in built.warnings))
        self.assertEqual(built.sections, [])

    def test_split_long_never_cuts_mid_sentence(self):
        text = ' '.join(f'This is sentence {i} of a very long section.' for i in range(120))
        for part in split_long(text, 500):
            self.assertTrue(part.endswith('.'))
            self.assertLessEqual(len(part), 560)
        self.assertTrue(all(len(p) > 0 for p in pieces(text)))


class VerifyTests(unittest.TestCase):
    def test_invented_or_garbled_numbers_are_caught(self):
        from ingestion.verify import numbers_supported, clean_card
        text = 'The fee is PHP 300 for sari-sari stores and PHP 500 for other businesses.'
        self.assertTrue(numbers_supported('Fee of PHP 300 or PHP 500', text))
        self.assertFalse(numbers_supported('Fee of PHP 5:00 for other businesses', text))
        card, errors = clean_card({'service_name': 'Business Clearance', 'fee': 'PHP 999'}, text)
        self.assertIsNone(card)
        self.assertTrue(errors)


if __name__ == '__main__':
    unittest.main()


class TagalogCheckTests(unittest.TestCase):
    def test_wrong_days_and_numbers_are_dropped_and_odd_wording_is_flagged(self):
        from ingestion.verify import check_tagalog
        section = 'Biodegradable waste is collected every Tuesday at 7:00 AM. The fee is PHP 50.'
        self.assertEqual(check_tagalog('Tuwing Martes po kinokolekta ang nabubulok, 7:00 AM.', section), ('Tuwing Martes po kinokolekta ang nabubulok, 7:00 AM.', []))
        self.assertEqual(check_tagalog('Tuwing Lunes po kinokolekta.', section)[0], '')
        self.assertEqual(check_tagalog('PHP 60 po ang bayad.', section)[0], '')
        self.assertTrue(check_tagalog('The fee is for the collection and it is on Tuesday.', section)[1])
        self.assertTrue(check_tagalog('Isang linggo po ang processing.', section)[1])

