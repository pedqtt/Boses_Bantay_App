"""Stage 6: code checks on the model's work. Nothing here trusts the model."""
import re


def norm(text):
    return re.sub(r'\s+', ' ', re.sub(r'[^\w\s]', ' ', text.casefold())).strip()


EMPTY = {'none', 'null', 'n/a', 'na', 'not specified', 'not stated', 'unknown', '-'}


def _value(card, key):
    value = (card.get(key) or '').strip()
    return '' if value.lower().strip('.') in EMPTY else value


def card_errors(card, section_text):
    """Every value in a card must be copied from the section (numbers exactly, words mostly)."""
    if not card:
        return []
    errors = []
    for key in ('fee', 'office_hours', 'processing_time', 'office'):
        value = _value(card, key)
        if value and not claim_supported(value, section_text):
            errors.append(f'{key}: "{value}" is not in the section')
    for key in ('requirements', 'steps'):
        for item in card.get(key) or []:
            if item.strip() and not claim_supported(item, section_text):
                errors.append(f'{key}: "{item[:60]}" is not in the section')
    return errors


NUMBER = re.compile(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.:]\d+)?')


def numbers_in(text):
    """Whole amounts and times as tokens: "PHP 1,500" -> {"1500"}, "10:00 PM" -> {"10:00"}, "50.00" -> {"50"}."""
    out = set()
    for raw in NUMBER.findall(text or ''):
        token = raw.replace(',', '')
        if '.' in token and ':' not in token:
            token = re.sub(r'\.0+$', '', token)
        out.add(token)
    return out


def section_numbers(section_text):
    """The section's tokens, plus the hour of each clock time so "10 PM" matches "10:00 PM"."""
    tokens = numbers_in(section_text)
    return tokens | {t.split(':')[0] for t in tokens if ':' in t}


def claim_supported(value, section_text):
    """A card value is supported when every amount or time in it is in the section and most of its words are section words."""
    if not numbers_in(value) <= section_numbers(section_text):
        return False
    words = [w for w in norm(value).split() if len(w) >= 4 and not w.isdigit()]
    if not words:
        return True
    section_words = set(norm(section_text).split())
    def found(w):
        return w in section_words or w.rstrip('s') in section_words or (w + 's') in section_words
    return sum(found(w) for w in words) / len(words) >= .6


def clean_card(card, section_text):
    """Drop unsupported fields; keep the card only if its name and at least one supported fact remain."""
    if not card:
        return None, []
    errors = card_errors(card, section_text)
    text = section_text
    kept = {'service_name': card.get('service_name', '').strip()}
    for key in ('fee', 'office_hours', 'processing_time', 'office'):
        value = _value(card, key)
        if value and claim_supported(value, text):
            kept[key] = value
    for key in ('requirements', 'steps'):
        items = [i.strip() for i in card.get(key) or [] if i.strip() and claim_supported(i, text)]
        if items:
            kept[key] = items
    return (kept if kept['service_name'] and len(kept) > 1 else None), errors


def numbers_supported(text, section_text):
    """True when every amount or time in `text` is also in the section (stops the AI inventing or garbling figures)."""
    return numbers_in(text) <= section_numbers(section_text)


DAYS = {'monday': 'lunes', 'tuesday': 'martes', 'wednesday': 'miyerkules', 'thursday': 'huwebes',
        'friday': 'biyernes', 'saturday': 'sabado', 'sunday': 'linggo'}
DEEP_WORDS = {'nararapat', 'kinakailangan', 'maaari', 'sapagkat', 'upang', 'nawa', 'itinakda', 'isinasagawa', 'pagpapatupad', 'kasalukuyan', 'naninirahan', 'salapi', 'halaga', 'tanggapan', 'kawani', 'paglabag', 'karampatang', 'nabanggit', 'pagsusumite', 'itataguyod'}
ENGLISH_GLUE = {'the', 'and', 'is', 'are', 'of', 'to', 'for', 'with', 'will', 'must', 'should', 'be', 'on', 'at',
                'from', 'by', 'this', 'that', 'it', 'you', 'your', 'can', 'if', 'or', 'an', 'a', 'in', 'not', 'only'}


# Swaps that keep the sentence grammatical; anything less certain is left for the reviewer.
PLAIN_WORDS = {'maaari': 'puwede', 'maaaring': 'puwedeng', 'kinakailangan': 'kailangan', 'nararapat': 'dapat', 'upang': 'para',
               'sapagkat': 'dahil', 'naninirahan': 'nakatira', 'tanggapan': 'opisina'}


def plain_tagalog(text):
    """For wording the AI wrote, never for what staff typed: one "po" per summary, and everyday words for deep ones."""
    def swap(match):
        word = PLAIN_WORDS[match.group().lower()]
        return word.capitalize() if match.group()[0].isupper() else word
    text = re.sub(r'\b(' + '|'.join(PLAIN_WORDS) + r')\b', swap, text or '', flags=re.I)
    opened = re.sub(r'^\s*po\b[\s,.!]*', '', text, flags=re.I)  # a sentence never starts with "Po"
    if opened != text:
        text = opened[:1].upper() + opened[1:]
    first = re.search(r'\bpo\b', text, re.I)
    if first:
        text = text[:first.end()] + re.sub(r'\s*\bpo\b', '', text[first.end():], flags=re.I)
    return text


def word_list():
    import json
    from pathlib import Path
    path = Path(__file__).with_name('tagalog_words.json')
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return {'entries': [], 'never': []}


def word_problems(text, section_text):
    """Avoided words (only when the section has the English term), phrases that never belong, a stray "Po," opener and doubled words."""
    low = ' ' + ' '.join(re.findall(r"[a-zñ'-]+", (text or '').lower())) + ' '
    section = ' ' + norm(section_text) + ' '
    found = []
    data = word_list()
    for entry in data.get('entries', []):
        if (' ' + entry['en'].lower()) not in section:
            continue
        for bad in entry.get('avoid', []):
            if ' ' + bad.lower() + ' ' in low:
                found.append(f'"{bad}" for {entry["en"]}: use "{entry["use"]}"')
    for item in data.get('never', []):
        if ' ' + item['text'] + ' ' in low:
            found.append(f'"{item["text"]}" ({item["why"]})')
    if re.match(r'\s*po\b', (text or ''), re.I):
        found.append('starts with "Po"')
    doubled = re.findall(r'\b(\w{3,})\s+\1\b', (text or '').lower())
    if doubled:
        found.append('repeated word "' + doubled[0] + '"')
    return found


def relevant_words(section_text):
    """Word list entries that apply to this section, for the writing prompt."""
    section = ' ' + norm(section_text) + ' '
    return [e for e in word_list().get('entries', []) if (' ' + e['en'].lower()) in section]


def whole_sentences(text, limit=600):
    """A long summary is cut after its last full sentence, never mid-sentence."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(mark) for mark in ('. ', '! ', '? '))
    return cut[:end + 1] if end > 0 else cut


NUMBER_WORDS = ('one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten')


def check_tagalog(text, section_text, english_summary=''):
    """Code-only checks for an AI-written Tagalog summary.

    Returns (text, warnings). text is '' when it must not be used (a figure or a day that is not in the section).
    Warnings are shown to staff in the review screen; they do not block saving.
    """
    text = whole_sentences(' '.join((text or '').split()), 900)
    if not text:
        return '', []
    spelled = ' '.join(str(n) for n, word in enumerate(NUMBER_WORDS, 1) if re.search(rf'\b{word}\b', section_text, re.I))
    if not numbers_supported(text, f'{section_text}\n{spelled}'):  # "one valid ID" may come back as "1 valid ID"
        return '', ['Dropped: it had a number that is not in the section.']
    words = re.findall(r"[a-zñ]+", text.lower())
    section_words = set(re.findall(r"[a-zñ]+", norm(section_text)))
    for english, tagalog in DAYS.items():
        said = english in words or (tagalog in words and tagalog != 'linggo')
        if said and english not in section_words and tagalog not in section_words:
            return '', [f'Dropped: it names a day ({english.title()}) that the section does not mention.']
    warnings = []
    if 'linggo' in words and 'sunday' not in section_words and 'linggo' not in section_words:
        warnings.append('Check "linggo": it can mean Sunday or week.')
    if re.match(r'\s*puwede\b', text, re.I) and not re.search(r'\b(can|may|allowed|apply|get|request)\b', section_text.lower() + ' ' + (english_summary or '').lower()):
        warnings.append('Starts with "Puwede" but the English does not say something is allowed; check the opening.')
    problems = word_problems(text, section_text)
    if problems:
        warnings.append('Word list: ' + '; '.join(problems) + '.')
    deep = sorted({w for w in words if w in DEEP_WORDS})
    if deep:
        warnings.append('Uses formal words (' + ', '.join(deep) + '); consider simpler ones.')
    if words and sum(w in ENGLISH_GLUE for w in words) / len(words) > 0.2:
        warnings.append('Has a lot of English; check it reads as Tagalog.')
    base = len((english_summary or '').split())
    if base >= 5 and not (0.5 <= len(words) / base <= 4):
        warnings.append('Length is unusual compared with the English summary; check nothing is missing or added.')
    return text, warnings
