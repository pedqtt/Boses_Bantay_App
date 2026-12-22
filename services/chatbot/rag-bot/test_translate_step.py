import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from ingestion import verify, enrich, translate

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

    def test_a_spelled_out_number_may_come_back_as_a_digit(self):
        self.assertTrue(verify.check_tagalog('Magdala ng 1 valid ID.', 'Bring one valid ID.')[0])
        self.assertEqual(verify.check_tagalog('Magdala ng 2 valid ID.', 'Bring one valid ID.')[0], '')

    def test_the_upload_model_can_be_the_translator(self):
        seen = []
        def chat(**kwargs):
            if kwargs.get('format'):
                return SimpleNamespace(message=SimpleNamespace(content='{"wrong": [], "missing": []}'))
            seen.append(kwargs['messages'][1]['content'])
            return SimpleNamespace(message=SimpleNamespace(content='"PHP 50 po ang bayad."'))
        models = SimpleNamespace(chat=chat)
        with mock.patch.dict(os.environ, {'BB_TL_TRANSLATOR': 'gemma'}):
            self.assertTrue(translate.enabled())
            self.assertEqual(enrich.translated_tagalog(SECTION, models, 'Guide', summary='The fee is PHP 50.')[0], 'PHP 50 po ang bayad.')
        self.assertEqual(seen, ['English summary:\nThe fee is PHP 50.\n\nSection text:\n' + SECTION['content']])

    def test_a_left_out_fact_gets_one_rewrite_then_a_note(self):
        drafts = []
        def chat(**kwargs):
            if kwargs.get('format'):
                return SimpleNamespace(message=SimpleNamespace(content='{"wrong": [], "missing": ["Released in 3 days."]}'))
            drafts.append(kwargs['messages'][1]['content'])
            return SimpleNamespace(message=SimpleNamespace(content='PHP 50 ang bayad.'))
        with mock.patch.dict(os.environ, {'BB_TL_TRANSLATOR': 'gemma'}):
            _, warnings = enrich.translated_tagalog(SECTION, SimpleNamespace(chat=chat), 'Guide', summary='The fee is PHP 50.')
        self.assertEqual(len(drafts), 2)
        self.assertIn('- Released in 3 days.', drafts[1])
        self.assertIn('Not mentioned: Released in 3 days.', warnings)

    def test_long_summaries_end_on_a_full_sentence(self):
        self.assertEqual(verify.whole_sentences('One two. Three four five.', 15), 'One two.')

    def test_invented_english_is_never_translated(self):
        self.assertEqual(enrich.translated_tagalog(SECTION, model('The fee is PHP 90.'), 'Guide', self.fail), ('', []))


if __name__ == '__main__':
    unittest.main()
