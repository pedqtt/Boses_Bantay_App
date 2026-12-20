"""Stage 2: normalise extracted text without changing its meaning."""
import re
import unicodedata
from collections import Counter

BLANK = '(not specified)'
# Inline numbered capital headings that PDF extraction runs into the text: "... Only 1. CURFEW POLICY Residents ..."
INLINE_HEADING = re.compile(r'(?<=\S)\s+(?=(?:\d{1,2}\.\s+[A-Z][A-Z/&\-]+(?:\s+[A-Z][A-Z/&\-]+){0,4}(?:\s+[A-Z][a-z]|\s*$))|IMPORTANT NOTICE\b)')


def fragmented(text):
    words = len(text.split()) or 1
    return text.count('\n') / words > .5


def clean_page(text):
    text = unicodedata.normalize('NFC', text).replace('\x00', '').replace('\r\n', '\n').replace('\r', '\n')
    text = text.replace(' ', ' ').replace(' ', ' ')
    text = re.sub(r'(\w)-\n(\w)', r'\1\2', text)  # word-\nbreak -> wordbreak
    if fragmented(text):
        # One word per line: join everything, then restore heading breaks.
        text = re.sub(r'\s+', ' ', text).strip()
        text = INLINE_HEADING.sub('\n\n', text)
    lines = [re.sub(r'[ \t]{2,}(?=\S)', '\t', line.rstrip()) if '\t' in line or re.search(r'\S {3,}\S', line) else line.rstrip()
             for line in text.split('\n')]
    text = '\n'.join(lines)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def strip_repeated_lines(pages):
    """Drop header/footer lines that repeat on most pages, and bare page numbers."""
    if len(pages) < 3:
        return [re.sub(r'(?m)^\s*(?:page\s*)?\d{1,3}\s*(?:of\s*\d{1,3})?\s*$', '', p, flags=re.I).strip() for p in pages]
    counts = Counter(line.strip() for p in pages for line in set(p.split('\n')) if 0 < len(line.strip()) <= 80)
    repeated = {line for line, n in counts.items() if n >= max(3, int(len(pages) * .6))}
    out = []
    for p in pages:
        kept = [line for line in p.split('\n') if line.strip() not in repeated
                and not re.fullmatch(r'\s*(?:page\s*)?\d{1,3}\s*(?:of\s*\d{1,3})?\s*', line, flags=re.I)]
        out.append('\n'.join(kept).strip())
    return out


def mark_blanks(text):
    """Template blanks ([___], [], ₱[_], ______) become an explicit 'not specified'."""
    text = re.sub(r'₱\s*\[\s*_*\s*\]', '₱' + BLANK, text)
    text = re.sub(r'\[\s*_*\s*\](?!\()', BLANK, text)
    text = re.sub(r'_{3,}', BLANK, text)
    return text


def tab_rows(text):
    """Table rows extracted with tabs read as 'cell: cell'."""
    return '\n'.join(re.sub(r'\t+', ': ', line.strip(), count=1).replace('\t', '; ') if '\t' in line else line
                     for line in text.split('\n'))
