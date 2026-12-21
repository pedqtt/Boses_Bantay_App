"""Stage 3: find the document title and its sections."""
import re
from dataclasses import dataclass, field

HEADING_PATTERNS = (
    re.compile(r'^(Section\s+\d+[A-Za-z]?\.?\s*[^\n]{0,80})$', re.I),
    re.compile(r'^(\d{1,2}\.\s+[A-Z][A-Z0-9/&,\- ]{2,60})(?:\s+(?=[A-Z][a-z])|$)'),
    re.compile(r'^(Annex\s+[A-Z0-9]+\.?\s*[^\n]{0,80})$', re.I),
    re.compile(r'^(IMPORTANT NOTICE|Process Flow at a Glance|NOW, THEREFORE[^\n]{0,80})$', re.I),
    re.compile(r'^(Article\s+[IVXLC\d]+\.?\s*[^\n]{0,80})$', re.I),
    re.compile(r'^((?:QC |City |Barangay )?(?:Ordinance|Resolution)\s+No\.?\s*[\w-]+)$', re.I),
)
BOILERPLATE = re.compile(r'\b(office of the sangguniang|republic of the philippines|separability|repealing clause|effectivity|certified correct|attested|enacted this|whereas|'
                         r'signature|received by|approved by|members.? contribution)\b', re.I)
SAMPLE = re.compile(r'\b(synthetic|fictional|sample|for (?:rag )?testing|test data|not real)\b', re.I)


@dataclass
class Section:
    title: str
    text: str
    pages: list = field(default_factory=list)
    boilerplate: bool = False


LETTERHEAD = re.compile(r'^(BARANGAY|REPUBLIC OF|PROVINCE OF|CITY OF|MUNICIPALITY OF|OFFICE OF)\b')


def ends_sentence(text):
    return text.rstrip().endswith(('.', ':', ';', '?', '!', ','))


def short_heading(line, next_line, prev_line=''):
    """A short title-like line on its own, followed by body text (plain-text guides).
    Real posters add two traps this must not fall for: list items ("Uminom ng maraming tubig" followed by more short items)
    and letterhead lines (the barangay name above its address)."""
    words = line.split()
    if not (1 <= len(words) <= 6 and not re.search(r'[.:;,!?]$', line) and line[:1].isupper()
            and not re.search(r'[:?\u2610(]|not specified', line) and bool(next_line)):
        return False
    if line.isupper():
        return not LETTERHEAD.match(line) and len(next_line.split()) >= 2
    if prev_line and len(prev_line.split()) <= 8 and not ends_sentence(prev_line) and prev_line[:1].isupper():
        return False  # the last item of a list
    # sentence-case line: needs a real paragraph line after it, not another short unpunctuated list item
    return len(next_line.split()) > 6 and (len(next_line.split()) > 10 or ends_sentence(next_line))


def heading_of(line, next_line, prev_line=''):
    for pattern in HEADING_PATTERNS:
        match = pattern.match(line)
        if match:
            return match.group(1).strip(), line[match.end(1):].strip()
    if short_heading(line, next_line, prev_line):
        return line.strip(), ''
    left, sep, right = line.partition(':')
    if (sep and len(left.split()) >= 3 and 1 <= len(right.split()) <= 5 and len(line.split()) <= 9
            and not line.endswith(('.', '?')) and 'not specified' not in line and len(next_line.split()) > 6
            and not re.search(r'\d|\||@', right)):  # "Police Station 8: 0998-598-7956" is a contact line, not a title
        return line.strip(), ''  # "Fictional Barangay Halimbawa: Facility Booking"
    return None


def split_sections(pages, fallback_title):
    """pages: list of (page_number, cleaned_text). Returns (doc_title, sections)."""
    sections, current = [], Section('Introduction', '', [])
    doc_title = None
    for page, text in pages:
        lines = [l.strip() for l in text.split('\n')]
        for i, line in enumerate(lines):
            if not line:
                current.text += '\n'
                continue
            nxt = next((l for l in lines[i + 1:] if l), '')
            prev = next((l for l in reversed(lines[:i]) if l), '')
            found = heading_of(line, nxt, prev)
            if found:
                title, rest = found
                if current.text.strip():
                    sections.append(current)
                current = Section(title, rest + ('\n' if rest else ''), [page] if page else [])
                continue
            if page and page not in current.pages:
                current.pages.append(page)
            current.text += line + '\n'
    if current.text.strip():
        sections.append(current)
    for s in sections:
        s.text = re.sub(r'\n{3,}', '\n\n', s.text).strip()
        s.boilerplate = (s.title == 'Introduction' and len(s.text) < 200) or bool(BOILERPLATE.search(s.title)) or (s.title.lower().startswith('annex') and s.text.count('(not specified)') >= 3)
    if sections and sections[0].title == 'Introduction':
        intro = sections[0].text.split('\n')
        doc_title = next((l for l in intro if 3 <= len(l.split()) <= 18 and not SAMPLE.fullmatch(l)), None)
    return usable_title(doc_title, fallback_title), merge_small(sections)


def merge_small(sections, minimum=30):
    """Fold a heading that has almost no text of its own into the next section; keep both titles."""
    out, carry = [], None
    for s in sections:
        if carry:
            s = Section(carry.title + ' / ' + s.title, (carry.text + '\n' + s.text).strip(),
                        sorted(set(carry.pages + s.pages)), s.boilerplate and carry.boilerplate)
            carry = None
        if len(s.text) < minimum and s is not sections[-1]:
            carry = s
            continue
        out.append(s)
    if carry:
        out.append(carry)
    if len(out) >= 2 and len(out[-1].text) < minimum:  # a tiny last section (two phone numbers) belongs with the one before it
        last = out.pop()
        prev = out[-1]
        out[-1] = Section(prev.title + ' / ' + last.title, (prev.text + '\n' + last.title + '\n' + last.text).strip(), sorted(set(prev.pages + last.pages)),
                          prev.boilerplate and last.boilerplate)
    return out


GENERIC_TITLE = re.compile(r'^(synthetic test data|sample\b|test data|republic of the philippines|province of|city of|office of the)', re.I)


def usable_title(found, fallback):
    """A short, real title from the text; otherwise the (prettified) file name."""
    if found and 2 <= len(found.split()) <= 10 and not GENERIC_TITLE.match(found) and not re.search(r'\d.*,|,.*\d', found):
        return found
    return fallback
