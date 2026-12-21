"""Answers straight from staff-approved knowledge cards, for plain service questions (fee, hours, requirements, time, steps).

A card holds facts that code checked against the document when it was uploaded and that staff approved. When a question
clearly asks for ONE of those facts and the card's own section is among the retrieved passages (so it can be cited),
the answer is built from a short template in the resident's language instead of being written by the model.
Anything unclear returns None and the normal answer path runs. Set BB_CARD_ANSWERS=0 to turn this off.
"""
import os
import re
import threading

_LOCK = threading.Lock()
_CARDS = {}  # normalised question -> card row, set by kb_retrieval and used once

ASKS = {
    'fee': re.compile(r'\b(how much|magkano|fee|bayad|price|presyo|cost|gastos|pera)\b', re.I),
    'hours': re.compile(r'\b(office hours|what time|anong oras|open|bukas|oras ng|hours)\b', re.I),
    'requirements': re.compile(r'\b(requirements?|what do i need|what to bring|bring|dalhin|kailangan|ano ang kailangan|documents? needed)\b', re.I),
    'time': re.compile(r'\b(how long|gaano katagal|processing|release|released|ilang araw|how many days|kailan makukuha|makuha)\b', re.I),
    'steps': re.compile(r'\b(how (?:do|can|to) (?:i|we)|paano|steps?|process|procedure|hakbang)\b', re.I),
}


def enabled():
    return os.getenv('BB_CARD_ANSWERS', '1').strip() != '0'


def _key(question):
    return ' '.join(re.sub(r'[^\w\s]', '', question.casefold()).split())


def remember(question, card):
    with _LOCK:
        _CARDS[_key(question)] = card
        while len(_CARDS) > 200:
            _CARDS.pop(next(iter(_CARDS)))


def take(question):
    with _LOCK:
        return _CARDS.pop(_key(question), None)


def _list(value):
    return [str(v).strip().rstrip('.') for v in (value or []) if str(v).strip()]


def _fee(card):
    note = (card.get('fee_note') or '').strip()
    if note:
        return note
    amount = card.get('fee_amount')
    if amount is None:
        return ''
    return 'free of charge' if float(amount) == 0 else f"PHP {float(amount):,.0f}" if float(amount) == int(float(amount)) else f"PHP {float(amount):,.2f}"


GENERIC = {'barangay', 'certificate', 'certification', 'of', 'the', 'and', 'for', 'a', 'an', 'to', 'or', 'ang', 'ng', 'sa', 'service', 'application', 'request'}


def names_the_service(question, name):
    """The question must mention the service itself, not just share the word "barangay" with its card."""
    words = [w for w in re.findall(r'[a-z0-9]+', name.casefold()) if w not in GENERIC]
    return bool(words) and all(w in question.casefold() for w in words if len(w) > 2 or w == 'id') and any(w in question.casefold() for w in words)


def amounts(text):
    return {m.replace(',', '') for m in re.findall(r'(?:PHP|Php|₱)\s*([\d,]+(?:\.\d+)?)', text or '')}


def build(question, card, passages, language):
    """Return (answer text with a passage marker, passage) or None."""
    if not enabled() or not card:
        return None
    asked = [name for name, pattern in ASKS.items() if pattern.search(question)]
    if 'steps' in asked and len(asked) > 1:
        asked.remove('steps')  # "how much is X" and "how do I apply" can share words; a clear fact question wins
    if len(asked) != 1:
        return None
    passage = next((p for p in passages if str(getattr(p, 'source_id', '')) == f"sec-{card.get('section_id')}"), None)
    if passage is None:
        return None
    name, n = (card.get('service_name') or '').strip(), passage.number
    if not name:
        return None
    if not names_the_service(question, name):
        return None
    tl = language in {'tagalog', 'taglish'}
    kind = asked[0]
    if kind == 'fee':
        fee = _fee(card)
        if not fee:
            return None
        if amounts(passage.content) - amounts(fee):
            return None  # the section lists more amounts than the card kept; let the full answer path explain them
        text = f'{fee[0].upper() + fee[1:] if fee.startswith("free") else fee} po ang bayad sa {name} [{n}].' if tl else f'The {name} fee is {fee} [{n}].'
        if tl and fee.lower().startswith('free'):
            text = f'Libre po ang {name} [{n}].'
    elif kind == 'hours':
        hours = (card.get('office_hours') or '').strip()
        if not hours:
            return None
        text = f'{name}: {hours} po [{n}].' if tl else f'{name}: {hours} [{n}].'
    elif kind == 'requirements':
        items = _list(card.get('requirements'))
        if not items:
            return None
        text = (f'Para sa {name}, kailangan po ang: ' if tl else f'For {name}, you need: ') + '; '.join(items) + f' [{n}].'
    elif kind == 'time':
        when = (card.get('processing_time') or '').strip()
        if not when:
            return None
        text = f'{when} po ang processing ng {name} [{n}].' if tl else f'The processing time for {name} is {when} [{n}].'
    else:
        steps = _list(card.get('steps'))
        if len(steps) < 2:
            return None
        text = (f'Mga hakbang po para sa {name}: ' if tl else f'Steps for {name}: ') + ' '.join(f'{i}. {s}.' for i, s in enumerate(steps[:7], 1)) + f' [{n}].'
    source = re.sub(r'\s+', ' ', passage.content).lower()
    for number in re.findall(r'\d[\d,.]*', re.sub(r'\[\d+\]', '', text)):
        if number.rstrip('.,').replace(',', '') not in source.replace(',', ''):
            return None  # every figure must be in the cited section
    return text, passage
