"""Run stages 1-4 on a document and produce section and piece records (no database access)."""
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import clean, structure, chunk
from .parse import Unit, load_units

PIPELINE_VERSION = 'ingest-2.0'


@dataclass
class BuiltDocument:
    source: str
    title: str
    is_sample: bool
    sections: list = field(default_factory=list)  # dicts
    warnings: list = field(default_factory=list)


def pretty_name(source):
    stem = Path(source).stem.replace('_', ' ').replace('-', ' ')
    return re.sub(r'\s+', ' ', stem).strip()


def build_document(source, units, title=None):
    """units: list of parse.Unit. title: what staff typed in the Web Admin, if any."""
    warnings = [f'Page {u.page} has no readable text (a scan?). It needs OCR or a text copy.' for u in units if u.scanned]
    cleaned = clean.strip_repeated_lines([clean.clean_page(u.text) for u in units])
    pages = [(u.page, clean.tab_rows(clean.mark_blanks(text))) for u, text in zip(units, cleaned) if text]
    found_title, sections = structure.split_sections(pages, pretty_name(source))
    doc_title = (title or found_title or pretty_name(source)).strip()
    whole = '\n'.join(text for _, text in pages)
    is_sample = bool(structure.SAMPLE.search(whole[:600]) or structure.SAMPLE.search(source))
    built = BuiltDocument(source, doc_title, is_sample, warnings=warnings)
    order = 0
    for section in sections:
        parts = chunk.split_long(section.text)
        for part_no, text in enumerate(parts, 1):
            heading = section.title if len(parts) == 1 else f'{section.title} (part {part_no})'
            header = f'{doc_title} \u203a {heading}' + (' [sample document]' if is_sample else '')
            built.sections.append({
                'ord': order, 'heading': heading, 'context_header': header, 'content': text,
                'pages': section.pages, 'is_boilerplate': section.boilerplate,
                'search_weight': 0.3 if section.boilerplate else 1.0,
                'content_hash': chunk.sha(header + '\n' + text),
                'pieces': chunk.pieces(text),
            })
            order += 1
    if not built.sections:
        built.warnings.append('No text could be read from this file.')
    return built


def build_file(path, title=None):
    return build_document(Path(path).name, load_units(path), title=title)


def document_rows(built):
    """Flat records for later stages: one 'section' and several 'piece' records per section."""
    rows = []
    for s in built.sections:
        base = {'source': built.source, 'document_title': built.title, 'is_sample': built.is_sample,
                'section_ord': s['ord'], 'heading': s['heading'], 'pages': s['pages'],
                'is_boilerplate': s['is_boilerplate'], 'search_weight': s['search_weight'],
                'pipeline_version': PIPELINE_VERSION}
        rows.append({'kind': 'section', 'content': s['context_header'] + '\n' + s['content'], **base})
        for piece in s['pieces']:
            rows.append({'kind': 'piece', 'content': s['context_header'] + '\n' + piece, **base})
    return rows
