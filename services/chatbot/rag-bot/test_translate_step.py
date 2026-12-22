import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from ingestion import enrich, translate

SECTION = {'heading': 'ID', 'content': 'The Barangay ID fee is PHP 50 and it is released in 3 days.'}


def model(english):
    reply = SimpleNamespace(message=SimpleNamespace(content=json.dumps({'english': english})))
    return SimpleNamespace(chat=lambda **_: reply)


class TranslateStepTests(unittest.TestCase):
    def test_off_unless_switched_on(self):
        with mock.patch.dict(os.environ, {'BB_TL_TRANSLATOR': '', 'TL_TRANSLATOR': ''}):
            self.assertFalse(translate.enabled())

    def test_known_translator_mistakes_are_corrected(self):
        self.assertEqual(translate.fix('Magdala ng mabisang ID at patotoo ng direksiyon.'), 'Magdala ng valid ID at proof of address.')

    def test_translation_is_checked_against_the_section(self):
        text, _ = enrich.translated_tagalog(SECTION, model('The fee is PHP 50.'), 'Guide', lambda _: 'Ang bayad po ay PHP 50.')
        self.assertEqual(text, 'Ang bayad po ay PHP 50.')
        text, warnings = enrich.translated_tagalog(SECTION, model('The fee is PHP 50.'), 'Guide', lambda _: 'Ang bayad ay PHP 500.')
        self.assertEqual((text, bool(warnings)), ('', True))

    def test_a_dropped_amount_is_flagged(self):
        models = SimpleNamespace(chat=lambda **_: SimpleNamespace(message=SimpleNamespace(content=json.dumps({'english': 'The fee is PHP 50.'}))))
        _, warnings = enrich.translated_tagalog(SECTION, models, 'Guide', lambda _: 'May bayad po.')
        self.assertIn('The Tagalog left out: 50', warnings)

    def test_the_upload_model_can_be_the_translator(self):
        replies = iter([{'english': 'The fee is PHP 50.'}, {'summary_tl': 'PHP 50 po ang bayad.'}])
        models = SimpleNamespace(chat=lambda **_: SimpleNamespace(message=SimpleNamespace(content=json.dumps(next(replies)))))
        with mock.patch.dict(os.environ, {'BB_TL_TRANSLATOR': 'gemma'}):
            self.assertTrue(translate.enabled())
            self.assertEqual(enrich.translated_tagalog(SECTION, models, 'Guide')[0], 'PHP 50 po ang bayad.')

    def test_invented_english_is_never_translated(self):
        self.assertEqual(enrich.translated_tagalog(SECTION, model('The fee is PHP 90.'), 'Guide', self.fail), ('', []))


if __name__ == '__main__':
    unittest.main()
