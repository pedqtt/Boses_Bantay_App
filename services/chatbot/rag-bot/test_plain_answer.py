import types
import unittest

import config
from chat import Passage, UNKNOWN
from citations import UNVERIFIED, REFUSAL
from plain_answer import stream_plain


def part(text, done=False):
    return types.SimpleNamespace(message=types.SimpleNamespace(content=text), done=done, done_reason='stop' if done else None)


class FakeModels:
    def __init__(self, chunks):
        self.chunks = chunks
        self.calls = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        return iter([part(c) for c in self.chunks] + [part('', done=True)])


PASSAGES = (Passage(1, 'The reservation deposit is PHP 200 and is refundable.', 'hall.pdf', 1, 0.9, 'chunk-1'),
            Passage(2, 'Residents pay PHP 500 per 4 hours; non-residents pay PHP 1000.', 'hall.pdf', 2, 0.8, 'chunk-2'))


def run(chunks, language='english'):
    events = []
    models = FakeModels(chunks)
    out = list(stream_plain('How much is the deposit?', PASSAGES, models, language, on_stream_event=lambda k, d: events.append((k, d))))
    return out, events, models


class PlainAnswerTests(unittest.TestCase):
    def test_streams_tokens_and_returns_cited_answer_with_sources(self):
        out, events, models = run(['The reservation ', 'deposit is PHP 200 ', '[1].'])
        self.assertNotIn('format', models.calls[0])
        self.assertTrue(any(k == 'delta' for k, _ in events))
        self.assertNotIn('reset', [k for k, _ in events])
        self.assertIn('PHP 200 [1]', out[0].text)
        self.assertIn('hall.pdf', out[0].text)
        self.assertEqual([p.number for p in out[-1].sources], [1])

    def test_sentinel_is_never_streamed(self):
        out, events, _ = run(['NOT_DOC', 'UMENTED'])
        self.assertEqual(events, [])
        self.assertEqual(out[0].text, UNKNOWN)
        out, events, _ = run(['OUT_OF_SCOPE'], language='tagalog')
        self.assertEqual(events, [])
        self.assertEqual(out[0].text, REFUSAL['tagalog'])

    def test_invented_marker_with_unsupported_sentence_is_reset_and_unverified(self):
        out, events, _ = run(['The mayor will waive every fee for you next month [7].'])
        self.assertIn('reset', [k for k, _ in events])
        self.assertEqual(out[0].text, UNVERIFIED['english'])

    def test_small_citation_slip_is_repaired_not_rejected(self):
        out, events, _ = run(['Non-residents pay PHP 1000 per booking.'])
        self.assertNotIn('reset', [k for k, _ in events])
        self.assertIn('[2]', out[0].text)

    def test_uncited_extra_sentence_is_dropped_and_repeats_removed(self):
        out, events, _ = run(['The deposit is PHP 200 [1]. The deposit is PHP 200 [1]. ', 'Zebras dance quietly.'])
        self.assertEqual(out[0].text.split('\n')[0], 'The deposit is PHP 200 [1].')

    def test_guide_streams_numbered_steps_and_verifies_each(self):
        events, models = [], FakeModels(['Here is how to book [1].\n', '1. Pay the PHP 200 deposit [1].\n2. Non-residents pay PHP 1000 [2].'])
        out = list(stream_plain('How do I book?', PASSAGES, models, 'english', on_stream_event=lambda k, d: events.append(k), guide=True))
        self.assertIn('1. Pay the PHP 200 deposit [1].', out[0].text)
        self.assertIn('2. Non-residents pay PHP 1000 [2].', out[0].text)
        self.assertNotIn('reset', events)

    def test_guide_with_invented_step_is_unverified(self):
        out = list(stream_plain('How do I book?', PASSAGES, FakeModels(['1. Pay the deposit [1].\n2. Bring a goat to the mayor [9].']), 'english', guide=True))
        self.assertEqual(out[0].text, UNVERIFIED['english'])


    def test_blank_placeholders_are_spelled_out_for_the_model(self):
        from plain_answer import readable
        self.assertIn('not stated in the document', readable('Fine of \u20b1(not specified) for repeat offenses.'))


if __name__ == '__main__':
    unittest.main()
