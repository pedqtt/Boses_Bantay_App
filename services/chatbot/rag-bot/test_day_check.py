import unittest
from types import SimpleNamespace as P

from day_check import fix_answer, fix_sentence, days_in


class DayCheckTests(unittest.TestCase):
    def test_wrong_tagalog_days_are_corrected_from_the_passage(self):
        src = 'The records desk accepts requests Monday to Friday, 9 AM to 4 PM.'
        self.assertEqual(fix_sentence('Tumatanggap ang records desk ng request Linggo hanggang Biyernes, 9 AM hanggang 4 PM [1].', src),
                         'Tumatanggap ang records desk ng request Lunes hanggang Biyernes, 9 AM hanggang 4 PM [1].')
        self.assertEqual(fix_sentence('Kinokolekta ang nabubulok sa Linggo ng 7 AM at ang recyclables sa Biyernes [2].',
                                      'Biodegradable: Tuesday 7 AM. Recyclables: Friday 7 AM.'),
                         'Kinokolekta ang nabubulok sa Martes ng 7 AM at ang recyclables sa Biyernes [2].')

    def test_correct_days_in_either_language_are_untouched(self):
        src = 'Open Tuesdays and Fridays.'
        for s in ('Bukas tuwing Martes at Biyernes [1].', 'Open every Tuesday and Friday [1].'):
            self.assertEqual(fix_sentence(s, src), s)

    def test_week_is_not_sunday_and_unfixable_sentences_are_dropped(self):
        self.assertEqual(days_in('Isang linggo po ang processing.'), [])
        self.assertEqual(days_in('2 linggo bago ang event.'), [])
        self.assertEqual(days_in('Dalawang Linggo bago ang event.'), [])
        self.assertEqual([d[2] for d in days_in('Sarado tuwing Linggo.')], [6])
        answer, changed, dropped = fix_answer('Bukas tuwing Sabado [1]. PHP 50 ang bayad [1].', (P(number=1, content='Open Monday to Friday. Fee PHP 50.'),))
        self.assertEqual((answer, changed, dropped), ('PHP 50 ang bayad [1].', 0, 1))


if __name__ == '__main__':
    unittest.main()
