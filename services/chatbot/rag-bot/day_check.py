"""Code-only check that an answer names the same days of the week as its cited passages.

The local model sometimes translates day names wrongly (Monday -> "Linggo"). A wrong day is a wrong fact,
so each sentence is compared with the passages it cites:
- same number of days, some different: the wrong ones are replaced, in order, with the passage's days
  (kept in the sentence's own language, English or Tagalog);
- otherwise the sentence is dropped. Nothing here calls a model.
"""
import re

EN = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
TL = ['lunes', 'martes', 'miyerkules', 'huwebes', 'biyernes', 'sabado', 'linggo']
_ALL = {w: i for i, w in enumerate(EN)} | {w: i for i, w in enumerate(TL)} | {'miyerkoles': 2}
_WORD = re.compile(r'\b(' + '|'.join(sorted(_ALL, key=len, reverse=True)) + r')s?\b', re.I)
_WEEK_BEFORE = re.compile(r'(?:\bisang|\bilang|\bkada|\bbawat|\bloob ng|\d+|\bdalawang|\btatlong|\bapat na|\blimang|\banim na)\s*$', re.I)


def days_in(text):
    """[(start, end, day_index, word)] in order. "linggo" counts as Sunday only when written "Linggo" and not "isang linggo" (one week)."""
    found = []
    for m in _WORD.finditer(text or ''):
        word = m.group(1)
        if word.lower() == 'linggo' and (word[0] != 'L' or _WEEK_BEFORE.search(text[:m.start()])):
            continue
        found.append((m.start(1), m.end(1), _ALL[word.lower()], word))
    return found


def _ordered(indices):
    seen, out = set(), []
    for i in indices:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def fix_sentence(sentence, passage_text):
    """Return the sentence with corrected days, or None when it cannot be trusted."""
    said = days_in(sentence)
    if not said:
        return sentence
    source = _ordered(d for _, _, d, _ in days_in(passage_text))
    if all(d in source for _, _, d, _ in said):
        return sentence
    if len(said) != len(source):
        return None
    out, last = [], 0
    for (start, end, _, word), right in zip(said, source):
        tagalog = word.lower() in TL or word.lower() == 'miyerkoles'
        name = (TL if tagalog else EN)[right]
        name = name.capitalize() if word[0].isupper() else name
        out += [sentence[last:start], name]
        last = end
    return ''.join(out) + sentence[last:]


def fix_answer(answer, passages):
    """Check every cited sentence. Returns (answer, changed_count, dropped_count)."""
    by_number = {str(p.number): p.content for p in passages}
    kept, changed, dropped = [], 0, 0
    for sentence in re.split(r'(?<=[.!?])\s+(?!\[\d+\])', answer):
        cited = re.findall(r'\[(\d+)\]', sentence)
        source = ' '.join(by_number.get(n, '') for n in cited) if cited else ' '.join(by_number.values())
        fixed = fix_sentence(sentence, source)
        if fixed is None:
            dropped += 1
            continue
        changed += fixed != sentence
        kept.append(fixed)
    return ' '.join(kept), changed, dropped
