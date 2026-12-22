import unittest

from ingestion.verify import plain_tagalog


class PlainTagalogTests(unittest.TestCase):
    def test_one_po_and_none_at_the_start(self):
        self.assertEqual(plain_tagalog('Puwede po po kayo. Bayad po ay PHP 50 at makukuha po ngayon.'),
                         'Puwede po kayo. Bayad ay PHP 50 at makukuha ngayon.')
        self.assertEqual(plain_tagalog('Po, kailangan mo ng ID.'), 'Kailangan mo ng ID.')
        self.assertEqual(plain_tagalog('Opo, sa P.O. Box.'), 'Opo, sa P.O. Box.')

    def test_deep_words_become_everyday_ones(self):
        self.assertEqual(plain_tagalog('Maaari kayong pumunta upang magtanong.'), 'Puwede kayong pumunta para magtanong.')
        self.assertEqual(plain_tagalog(None), '')


if __name__ == '__main__':
    unittest.main()
