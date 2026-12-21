"""Code-only checks on a written answer, run before it is shown. No model is called here.

problems() returns plain-language hints when the answer
  - says there are no exceptions / conditions although a cited passage lists some,
  - only repeats the question,
  - leaves out the amount or time a how-much / when / how-long question asks for although the passage has one.
plain_answer asks the model once more with those hints. If a denial of exceptions still remains, fallback()
shows the passage's own sentences instead of a wrong "no".
Set BB_ANSWER_GUARD=0 to turn this off.
"""
import os
import re

SENTENCES = r'(?<=[.!?])\s+(?!\[\d+\])'
PASSAGE_CONDITIONS = re.compile(r'\b(exceptions?|except|unless|only if|provided that|accompanied|maliban|eksepsiyon|eksepsyon)\b', re.I)
DENIES_EXCEPTIONS = re.compile(
    r"\b(?:no|not any|without|zero|walang|wala(?:\s+po)?(?:\s+ang)?(?:\s+mga)?|hindi\s+(?:po\s+)?(?:nabanggit|binanggit))\s+(?:specific\s+|known\s+|mentioned\s+|ibang\s+)?"
    r"(?:exceptions?|eksepsiyon|eksepsyon|conditions?|kondisyon)\b|does not (?:have|list|mention|specify) (?:any )?(?:specific )?exceptions?|"
    r"(?:exceptions?|eksepsiyon).{0,40}(?:not (?:specified|mentioned)|walang)", re.I)
ASKS_AMOUNT = re.compile(r'\b(how much|magkano|fee|bayad|price|presyo|cost|multa|fine|rate)\b', re.I)
ASKS_TIME = re.compile(r'\b(what time|anong oras|when|kailan|how long|gaano katagal|how many days|ilang (?:araw|days?)|how early|gaano kaaga|deadline)\b', re.I)
MONTHS_DAYS = re.compile(r'\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|lunes|martes|miyerkules|huwebes|biyernes|sabado|linggo|january|enero|february|pebrero|march|marso|april|abril|may|mayo|june|hunyo|july|hulyo|august|agosto|september|setyembre|october|oktubre|november|nobyembre|december|disyembre|same day|next working day|agad)\b', re.I)


def enabled():
    return os.getenv('BB_ANSWER_GUARD', '1').strip() != '0'


def _cited(answer_sentence, passages):
    numbers = set(re.findall(r'\[(\d+)\]', answer_sentence))
    chosen = [p for p in passages if str(p.number) in numbers]
    return chosen or list(passages)


def problems(question, answer, passages):
    """Return a list of hint strings. Empty when the answer passes."""
    if not enabled():
        return []
    hints = []
    sentences = [s for s in re.split(SENTENCES, answer.strip()) if s.strip()]
    plain = re.sub(r'\[\d+\]', '', answer).strip()
    if plain.endswith('?') and all(s.rstrip().rstrip('0123456789[]').strip().endswith('?') for s in sentences):
        hints.append('Your answer only repeats a question. Answer it directly from the passages.')
    for sentence in sentences:
        if DENIES_EXCEPTIONS.search(sentence) and any(PASSAGE_CONDITIONS.search(p.content) for p in _cited(sentence, passages)):
            hints.append('A passage lists exceptions or conditions, but your answer says there are none. State every exception or condition the passage gives, and do not say there are none.')
            break
    body = ' '.join(p.content for p in passages)
    has_digit = re.search(r'\d', plain) is not None
    if ASKS_AMOUNT.search(question) and not has_digit and re.search(r'(?:PHP|₱|Php)\s*\d|\d+\s*pesos', body):
        hints.append('The question asks for an amount. State the exact amount from the passage.')
    if ASKS_TIME.search(question) and not has_digit and not MONTHS_DAYS.search(plain) and re.search(r'\d', body):
        hints.append('The question asks for a time, day or length of time. State it exactly as the passage gives it.')
    return hints


def fallback(answer, passages):
    """Passage sentences about exceptions, cited, to use when the model keeps denying them. Returns '' when none are found."""
    out = []
    for p in passages:
        for sentence in re.split(SENTENCES, re.sub(r'\s+', ' ', p.content)):
            if PASSAGE_CONDITIONS.search(sentence) and len(sentence) < 400:
                out.append(sentence.strip().rstrip('.') + f'. [{p.number}]')
            if len(out) == 2:
                return ' '.join(out)
    return ' '.join(out)


def still_denies(answer, passages):
    return any(h.startswith('A passage lists exceptions') for h in problems('', answer, passages))
