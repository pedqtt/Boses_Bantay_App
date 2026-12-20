"""Stage 6: code checks on the model's work. Nothing here trusts the model."""
import re


def norm(text):
    return re.sub(r'\s+', ' ', re.sub(r'[^\w\s]', ' ', text.casefold())).strip()


def card_errors(card, section_text):
    """Every value in a card must be copied from the section (numbers exactly, words mostly)."""
    if not card:
        return []
    text = norm(section_text)
    errors = []
    for key in ('fee', 'office_hours', 'processing_time', 'office'):
        value = (card.get(key) or '').strip()
        if value and not claim_supported(value, text):
            errors.append(f'{key}: "{value}" is not in the section')
    for key in ('requirements', 'steps'):
        for item in card.get(key) or []:
            if item.strip() and not claim_supported(item, text):
                errors.append(f'{key}: "{item[:60]}" is not in the section')
    return errors


def claim_supported(value, normalized_section):
    numbers = re.findall(r'\d+', value)
    if any(not re.search(r'(?<!\d)' + n + r'(?!\d)', normalized_section) for n in numbers):
        return False
    words = [w for w in norm(value).split() if len(w) >= 4]
    if not words:
        return True
    hits = sum(w in normalized_section for w in words)
    return hits / len(words) >= .6


def clean_card(card, section_text):
    """Drop unsupported fields; keep the card only if its name and at least one supported fact remain."""
    if not card:
        return None, []
    errors = card_errors(card, section_text)
    text = norm(section_text)
    kept = {'service_name': card.get('service_name', '').strip()}
    for key in ('fee', 'office_hours', 'processing_time', 'office'):
        value = (card.get(key) or '').strip()
        if value and claim_supported(value, text):
            kept[key] = value
    for key in ('requirements', 'steps'):
        items = [i.strip() for i in card.get(key) or [] if i.strip() and claim_supported(i, text)]
        if items:
            kept[key] = items
    return (kept if kept['service_name'] and len(kept) > 1 else None), errors


def numbers_supported(text, section_text):
    """True when every number in `text` also appears in the section (stops the AI inventing or garbling figures)."""
    section = norm(section_text)
    return all(re.search(r'(?<!\d)' + n + r'(?!\d)', section) for n in re.findall(r'\d+', text or ''))


DAYS = {'monday': 'lunes', 'tuesday': 'martes', 'wednesday': 'miyerkules', 'thursday': 'huwebes',
        'friday': 'biyernes', 'saturday': 'sabado', 'sunday': 'linggo'}
DEEP_WORDS = {'nararapat', 'kinakailangan', 'maaari', 'sapagkat', 'upang', 'nawa', 'itinakda', 'isinasagawa', 'pagpapatupad', 'kasalukuyan', 'naninirahan', 'salapi', 'halaga', 'tanggapan', 'kawani', 'paglabag', 'karampatang', 'nabanggit', 'pagsusumite', 'itataguyod'}
ENGLISH_GLUE = {'the', 'and', 'is', 'are', 'of', 'to', 'for', 'with', 'will', 'must', 'should', 'be', 'on', 'at',
                'from', 'by', 'this', 'that', 'it', 'you', 'your', 'can', 'if', 'or', 'an', 'a', 'in', 'not', 'only'}


def check_tagalog(text, section_text, english_summary=''):
    """Code-only checks for an AI-written Tagalog summary.

    Returns (text, warnings). text is '' when it must not be used (a figure or a day that is not in the section).
    Warnings are shown to staff in the review screen; they do not block saving.
    """
    text = ' '.join((text or '').split())[:600]
    if not text:
        return '', []
    if not numbers_supported(text, section_text):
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
    deep = sorted({w for w in words if w in DEEP_WORDS})
    if deep:
        warnings.append('Uses formal words (' + ', '.join(deep) + '); consider simpler ones.')
    if words and sum(w in ENGLISH_GLUE for w in words) / len(words) > 0.2:
        warnings.append('Has a lot of English; check it reads as Tagalog.')
    base = len((english_summary or '').split())
    if base >= 5 and not (0.5 <= len(words) / base <= 4):
        warnings.append('Length is unusual compared with the English summary; check nothing is missing or added.')
    return text, warnings
