"""Dry run: rebuild each indexed document from today's chunks (read-only), run stages 1-4, write a report.

Usage: python -m ingestion.dry_run [--out .private/ingest-dry-run]
Reads rag_documents only. Writes nothing to the database.
"""
import argparse
import json
from pathlib import Path

import config
from .parse import Unit
from .pipeline import build_document, document_rows


def stitch(chunks):
    """Join overlapping chunks (200-char overlap) back into one text."""
    text = ''
    for chunk in chunks:
        if not text:
            text = chunk
            continue
        window = chunk[:400]
        cut = 0
        for size in range(min(len(window), len(text), 400), 20, -1):
            if text.endswith(window[:size]):
                cut = size
                break
        text += chunk[cut:] if cut else '\n' + chunk
    return text


def fetch_sources():
    from supabase import create_client
    config.validate_supabase()
    db = create_client(config.SUPABASE_URL, config.SUPABASE_SERVICE_ROLE_KEY)
    rows = db.table('rag_documents').select('content,metadata').execute().data
    grouped = {}
    for row in rows:
        m = row['metadata'] or {}
        grouped.setdefault(m.get('source', '?'), []).append((m.get('chunk_index', 0), m.get('page'), row['content']))
    out = {}
    for source, items in grouped.items():
        items.sort(key=lambda x: x[0])
        pages = {}
        for _, page, content in items:
            pages.setdefault(page, []).append(content)
        out[source] = [(page, stitch(parts)) for page, parts in pages.items()]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(config.ROOT / '.private' / 'ingest-dry-run'))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = ['# Ingest dry run (read-only)\n']
    for source, pages in sorted(fetch_sources().items()):
        units = [Unit(page, text, scanned=len(text.split()) < 5) for page, text in pages]
        built = build_document(source, units)
        rows = document_rows(built)
        (out / (Path(source).stem + '.json')).write_text(json.dumps(
            {'source': source, 'title': built.title, 'is_sample': built.is_sample, 'warnings': built.warnings,
             'sections': built.sections}, ensure_ascii=False, indent=1), encoding='utf-8')
        report.append(f'\n## {source}\nTitle: **{built.title}** | sample: {built.is_sample} | sections: {len(built.sections)} | '
                      f'pieces: {sum(len(s["pieces"]) for s in built.sections)}\n')
        for w in built.warnings:
            report.append(f'- WARNING: {w}\n')
        for s in built.sections:
            flag = ' (boilerplate)' if s['is_boilerplate'] else ''
            report.append(f'\n### {s["context_header"]}{flag}  [{len(s["content"])} chars, {len(s["pieces"])} pieces]\n\n{s["content"]}\n')
    (out / 'report.md').write_text(''.join(report), encoding='utf-8')
    print('wrote', out / 'report.md')


if __name__ == '__main__':
    main()
