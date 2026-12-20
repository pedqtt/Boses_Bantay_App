"""Stage 1: read a file into page units, in reading order."""
from dataclasses import dataclass
from pathlib import Path


class ParseFailure(Exception):
    pass


@dataclass
class Unit:
    page: int | None
    text: str
    scanned: bool = False  # a PDF page with (almost) no extractable text


def load_units(path):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in {'.txt', '.md'}:
        return [Unit(None, path.read_text(encoding='utf-8-sig'))]
    if suffix != '.pdf':
        raise ParseFailure(f'Unsupported file type {suffix}; upload PDF or TXT.')
    from pypdf import PdfReader
    reader = PdfReader(path)
    if reader.is_encrypted and not reader.decrypt(''):
        raise ParseFailure('Password-protected PDF. Supply an unlocked copy.')
    units = []
    for number, page in enumerate(reader.pages, 1):
        text = _extract(page)
        units.append(Unit(number, text, scanned=len(text.split()) < 5))
    return units


def _extract(page):
    """Prefer pypdf's layout mode (keeps words on their lines); fall back to plain mode."""
    plain = page.extract_text() or ''
    try:
        layout = page.extract_text(extraction_mode='layout') or ''
    except Exception:
        layout = ''
    def broken(text):
        words = len(text.split()) or 1
        return text.count('\n') / words
    # Layout text is better unless it is empty or more fragmented than the plain text.
    if layout.strip() and broken(layout) <= broken(plain):
        return layout
    return plain
