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
