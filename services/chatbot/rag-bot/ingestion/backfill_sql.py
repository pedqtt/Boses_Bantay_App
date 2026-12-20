"""Write SQL that loads the dry-run documents into the kb_ tables (one .sql file per document).

No database access: run the files in the Supabase SQL editor (as owner). Ids are deterministic, so re-running is safe.
Usage: python -m ingestion.backfill_sql --host http://127.0.0.1:11435 [--out .private/kb-sql]
"""
import argparse
import json
import uuid
from pathlib import Path

import config
from ollama import Client
from .dry_run import fetch_sources
from .parse import Unit
from .pipeline import build_document, PIPELINE_VERSION
from .index_local import embed, PREFIX_DOC

NS = uuid.UUID('6f1c2b1e-0d7e-4a53-9a0e-b05e5b4a7c11')
LANG = {'english': 'en', 'tagalog': 'tl', 'taglish': 'taglish'}


def q(text):
    return "'" + str(text).replace("'", "''") + "'" if text is not None else 'null'


def vec(v):
    return "'[" + ','.join(f'{x:.6f}' for x in v) + "]'::vector"


def uid(*parts):
    return str(uuid.uuid5(NS, '|'.join(map(str, parts))))


def fee_number(text):
    import re
    m = re.search(r'(\d[\d,]*(?:\.\d+)?)', text or '')
    return m.group(1).replace(',', '') if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default=config.OLLAMA_HOST)
    ap.add_argument('--out', default=str(config.ROOT / '.private' / 'kb-sql'))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    models = Client(host=args.host, timeout=300)
    for source, pages in sorted(fetch_sources().items()):
        if source.startswith('GROUP5'):
            continue
        stem = Path(source).stem
        enrich = json.loads((config.ROOT / '.private' / 'kb-temp' / f'{stem}.enrich.json').read_text(encoding='utf-8'))
        built = build_document(source, [Unit(p, t, scanned=len(t.split()) < 5) for p, t in pages])
        doc, ver = uid('doc', source), uid('ver', source, 1)
        lines = [f'-- {source}: {len(built.sections)} sections (loaded as ready; publish is a separate step)',
                 'begin;',
                 f"insert into public.kb_documents (id, title, doc_type, is_sample, status) values ({q(doc)}, {q(built.title)}, {q(Path(source).suffix.lstrip('.'))}, {str(built.is_sample).lower()}, 'draft') on conflict (id) do nothing;",
                 f"insert into public.kb_document_versions (id, document_id, version_no, mime_type, page_count, pipeline_version, embedding_model, health_score, parse_report, status) values ({q(ver)}, {q(doc)}, 1, null, {len(pages)}, {q(PIPELINE_VERSION)}, {q(config.EMBED_MODEL)}, null, {q(json.dumps({'warnings': built.warnings, 'backfilled_from': 'rag_documents'}))}::jsonb, 'ready') on conflict (id) do nothing;"]
        texts, meta = [], []
        for s in built.sections:
            sid = uid('sec', source, s['ord'])
            first = (s['pages'] or [None])[0]
            e = enrich.get(str(s['ord'])) or {}
            lines.append(f"insert into public.kb_sections (id, version_id, ord, heading, heading_path, content, context_header, summary, page_start, page_end, is_boilerplate, search_weight, content_hash) values ({q(sid)}, {q(ver)}, {s['ord']}, {q(s['heading'])}, array[{q(s['heading'])}], {q(s['content'])}, {q(s['context_header'])}, {q(e.get('summary') or None)}, {first if first is not None else 'null'}, {first if first is not None else 'null'}, {str(s['is_boilerplate']).lower()}, {s['search_weight']}, {q(s['content_hash'])}) on conflict (id) do nothing;")
            for i, piece in enumerate(s['pieces']):
                texts.append(s['context_header'] + '\n' + piece)
                meta.append((uid('unit', source, s['ord'], 'piece', i), sid, 'piece', None, s['context_header'] + '\n' + piece, s['search_weight']))
            if e.get('summary'):
                texts.append(e['summary'])
                meta.append((uid('unit', source, s['ord'], 'summary'), sid, 'summary', None, e['summary'], s['search_weight']))
            for i, qu in enumerate(e.get('questions', [])):
                texts.append(qu['text'])
                meta.append((uid('unit', source, s['ord'], 'question', i), sid, 'question', LANG.get(qu['language']), qu['text'], s['search_weight']))
        vectors = embed(models, texts, PREFIX_DOC)
        for (unit_id, sid, kind, lang, content, weight), v in zip(meta, vectors):
            lines.append(f"insert into public.kb_search_units (id, section_id, version_id, kind, language, content, embedding, search_weight, is_live) values ({q(unit_id)}, {q(sid)}, {q(ver)}, {q(kind)}, {q(lang)}, {q(content)}, {vec(v)}, {weight}, false) on conflict (id) do nothing;")
        cards = [(s['ord'], enrich[str(s['ord'])]['card']) for s in built.sections if (enrich.get(str(s['ord'])) or {}).get('card')]
        card_vectors = embed(models, [c['service_name'] for _, c in cards], PREFIX_DOC) if cards else []
        for (ordn, c), v in zip(cards, card_vectors):
            fee = fee_number(c.get('fee'))
            lines.append(f"insert into public.kb_cards (id, document_id, version_id, section_id, service_name, fee_amount, fee_note, office_hours, processing_time, requirements, steps, office, status, embedding) values ({q(uid('card', source, ordn))}, {q(doc)}, {q(ver)}, {q(uid('sec', source, ordn))}, {q(c['service_name'])}, {fee or 'null'}, {q(c.get('fee'))}, {q(c.get('office_hours'))}, {q(c.get('processing_time'))}, {q(json.dumps(c.get('requirements') or [], ensure_ascii=False))}::jsonb, {q(json.dumps(c.get('steps') or [], ensure_ascii=False))}::jsonb, {q(c.get('office'))}, 'draft', {vec(v)}) on conflict (id) do nothing;")
        lines += ['commit;', '']
        (out / f'{stem}.sql').write_text('\n'.join(lines), encoding='utf-8')
        print(stem, len(texts), 'units', len(cards), 'cards', round(sum(map(len, lines)) / 1e6, 2), 'MB')


def build_payloads(host=None):
    """Yield (document name, JSON payload for kb_bulk_load) using the same data as the .sql files."""
    models = Client(host=host or config.OLLAMA_HOST, timeout=300)
    for source, pages in sorted(fetch_sources().items()):
        if source.startswith('GROUP5'):
            continue
        stem = Path(source).stem
        enrich = json.loads((config.ROOT / '.private' / 'kb-temp' / f'{stem}.enrich.json').read_text(encoding='utf-8'))
        built = build_document(source, [Unit(p, t, scanned=len(t.split()) < 5) for p, t in pages])
        doc, ver = uid('doc', source), uid('ver', source, 1)
        pay = {'documents': [{'id': doc, 'title': built.title, 'doc_type': Path(source).suffix.lstrip('.'), 'is_sample': built.is_sample}],
               'versions': [{'id': ver, 'document_id': doc, 'version_no': 1, 'page_count': len(pages), 'pipeline_version': PIPELINE_VERSION,
                             'embedding_model': config.EMBED_MODEL, 'parse_report': {'warnings': built.warnings, 'backfilled_from': 'rag_documents'}}],
               'sections': [], 'units': [], 'cards': []}
        texts, meta = [], []
        for s in built.sections:
            sid = uid('sec', source, s['ord'])
            first = (s['pages'] or [None])[0]
            e = enrich.get(str(s['ord'])) or {}
            pay['sections'].append({'id': sid, 'version_id': ver, 'ord': s['ord'], 'heading': s['heading'], 'content': s['content'],
                                    'context_header': s['context_header'], 'summary': e.get('summary') or None, 'page_start': first,
                                    'is_boilerplate': s['is_boilerplate'], 'search_weight': s['search_weight'], 'content_hash': s['content_hash']})
            for i, piece in enumerate(s['pieces']):
                texts.append(s['context_header'] + '\n' + piece)
                meta.append((uid('unit', source, s['ord'], 'piece', i), sid, 'piece', None, texts[-1], s['search_weight']))
            if e.get('summary'):
                texts.append(e['summary'])
                meta.append((uid('unit', source, s['ord'], 'summary'), sid, 'summary', None, e['summary'], s['search_weight']))
            for i, qu in enumerate(e.get('questions', [])):
                texts.append(qu['text'])
                meta.append((uid('unit', source, s['ord'], 'question', i), sid, 'question', LANG.get(qu['language']), qu['text'], s['search_weight']))
        for (unit_id, sid, kind, lang, content, weight), v in zip(meta, embed(models, texts, PREFIX_DOC)):
            pay['units'].append({'id': unit_id, 'section_id': sid, 'version_id': ver, 'kind': kind, 'language': lang, 'content': content,
                                 'embedding': '[' + ','.join(f'{x:.6f}' for x in v) + ']', 'search_weight': weight})
        cards = [(s['ord'], enrich[str(s['ord'])]['card']) for s in built.sections if (enrich.get(str(s['ord'])) or {}).get('card')]
        for (ordn, c), v in zip(cards, embed(models, [c['service_name'] for _, c in cards], PREFIX_DOC) if cards else []):
            fee = fee_number(c.get('fee'))
            pay['cards'].append({'id': uid('card', source, ordn), 'document_id': doc, 'version_id': ver, 'section_id': uid('sec', source, ordn),
                                 'service_name': c['service_name'], 'fee_amount': float(fee) if fee else None, 'fee_note': c.get('fee'),
                                 'office_hours': c.get('office_hours'), 'processing_time': c.get('processing_time'),
                                 'requirements': c.get('requirements') or [], 'steps': c.get('steps') or [], 'office': c.get('office'),
                                 'embedding': '[' + ','.join(f'{x:.6f}' for x in v) + ']'})
        yield stem, pay


if __name__ == '__main__':
    main()
