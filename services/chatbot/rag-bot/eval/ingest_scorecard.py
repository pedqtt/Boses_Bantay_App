"""Ingest quality scorecard: scores what an upload stores against hand-written gold (eval/ingest_gold.json).

Run from rag-bot:  ./.venv/Scripts/python.exe eval/ingest_scorecard.py --label baseline [--docs-dir PATH]
Writes .private/ingest-score-<label>.json and prints the summary. Uses the local AI (OLLAMA_HOST) and no database.
Metrics: heading accuracy, card detection, card amount recall and precision, time recall, summaries kept,
Tagalog summaries kept and flagged, AI-step failures, retrieval (gold question finds its section in the top 3), seconds per section.
"""
import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from ollama import Client  # noqa: E402

import config  # noqa: E402
from ingestion import enrich as enrich_mod, index_local, verify  # noqa: E402
from ingestion.parse import load_units  # noqa: E402
from ingestion.pipeline import build_document  # noqa: E402
from ingestion.publish import enrich_section_with_facts  # noqa: E402


def card_text(card):
    if not card:
        return ''
    parts = [card.get(k) or '' for k in ('service_name', 'fee', 'office_hours', 'processing_time', 'office')]
    parts += list(card.get('requirements') or []) + list(card.get('steps') or [])
    return ' '.join(parts)


def norm_time(text):
    return ' '.join(text.lower().replace('one ', '1 ').split())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--label', required=True)
    ap.add_argument('--docs-dir', default='C:/Users/paulb/Downloads/BOSES_BANTAY')
    ap.add_argument('--gold', default=str(HERE / 'ingest_gold.json'))
    args = ap.parse_args()
    gold = json.loads(Path(args.gold).read_text(encoding='utf-8'))
    models = Client(host=config.OLLAMA_HOST, timeout=900)
    totals = {'headings_expected': 0, 'headings_found': 0, 'extra_sections': 0, 'card_right': 0, 'card_total': 0,
              'amount_hits': 0, 'amount_gold': 0, 'amount_card': 0, 'amount_card_ok': 0, 'time_hits': 0, 'time_gold': 0,
              'summaries': 0, 'tl_kept': 0, 'tl_flags': 0, 'body_sections': 0, 'ai_failures': 0, 'card_rejected_fields': 0,
              'questions': 0, 'retrieved_top3': 0, 'seconds': 0.0, 'uncovered_figures': 0, 'tl_amounts': 0, 'tl_amount_hits': 0, 'tl_wordlist': 0}
    rows, documents, lookups = [], [], []
    for doc in gold['documents']:
        built = build_document(doc['file'], load_units(Path(args.docs_dir) / doc['file']))
        heads = [s['heading'] for s in built.sections]
        totals['headings_expected'] += len(doc['headings'])
        totals['headings_found'] += sum(sum(h.startswith(e + ' ') or h == e for h in heads) == 1 for e in doc['headings'])
        totals['extra_sections'] += sum(1 for s in built.sections if not s['is_boilerplate'] and not any(s['heading'].startswith(e) for e in doc['headings'])
                                        and s['heading'] != 'Introduction')
        enrichments = {}
        for s in built.sections:
            if s['is_boilerplate']:
                continue
            totals['body_sections'] += 1
            started = time.perf_counter()
            try:
                e = enrich_section_with_facts(s, models, built.title)
            except Exception as error:
                e = {'error': type(error).__name__, 'card': None, 'card_errors': []}
            totals['seconds'] += time.perf_counter() - started
            if e.get('error'):
                totals['ai_failures'] += 1
            errors = e.get('card_errors') or []
            totals['uncovered_figures'] += len(e.get('uncovered') or [])
            totals['card_rejected_fields'] += len(errors)
            totals['summaries'] += bool(e.get('summary'))
            totals['tl_kept'] += bool(e.get('summary_tl'))
            totals['tl_flags'] += len(e.get('tl_warnings') or [])
            totals['tl_wordlist'] += len(verify.word_problems(e.get('summary_tl') or '', s['content'])) if e.get('summary_tl') else 0
            enrichments[s['ord']] = e
            g = next((x for x in doc['sections'] if s['heading'].startswith(x['heading'] + ' ') or s['heading'] == x['heading']), None)
            if not g:
                continue
            text = card_text(e['card'])
            got = verify.numbers_in(text)
            # hours and deadlines live in the checked facts and summaries too, not only in a service card
            found_text = ' '.join([text] + [f['value'] for f in e.get('facts') or []] + [e.get('summary') or '', e.get('summary_tl') or ''])
            want = set(g['amounts'])
            amounts_in_card = {n for n in verify.numbers_in(e['card'].get('fee') or '')} if e['card'] else set()
            row = {'doc': doc['file'], 'heading': s['heading'], 'card_expected': g['card'], 'card': bool(e['card']),
                   'missing_amounts': sorted(want - got), 'wrong_amounts': sorted(amounts_in_card - want - verify.section_numbers(s['content'])),
                   'fee': (e['card'] or {}).get('fee'), 'missing_times': [t for t in g['times'] if norm_time(t) not in norm_time(found_text)],
                   'summary_tl': e.get('summary_tl'), 'tl_warnings': e.get('tl_warnings'), 'rejected': errors}
            totals['card_total'] += 1
            totals['card_right'] += row['card'] == g['card']
            totals['amount_gold'] += len(want)
            if e.get('summary_tl'):
                totals['tl_amounts'] += len(want)
                totals['tl_amount_hits'] += len(want & verify.numbers_in(e['summary_tl']))
            totals['amount_hits'] += len(want & got)
            totals['amount_card'] += len(amounts_in_card)
            totals['amount_card_ok'] += len(amounts_in_card & want)
            totals['time_gold'] += len(g['times'])
            totals['time_hits'] += len(g['times']) - len(row['missing_times'])
            rows.append(row)
            for q in g['questions']:
                lookups.append((q, doc['file'], g['heading']))
        documents.append((built, enrichments))
    path = Path('.private') / f'ingest-index-{args.label}.json'
    index_local.build(documents, models, path)
    index = index_local.LocalIndex(path)
    misses = []
    for q, source, heading in lookups:
        top = index.search(models, q, sections=3)
        hit = any(sec['source'] == source and (sec['heading'].startswith(heading + ' ') or sec['heading'] == heading) for sec, _ in top)
        totals['questions'] += 1
        totals['retrieved_top3'] += hit
        if not hit:
            misses.append({'question': q, 'want': heading, 'got': [sec['heading'][:40] for sec, _ in top]})

    def pct(a, b):
        return round(100 * a / b, 1) if b else None
    summary = {
        'label': args.label, 'model': config.INGEST_MODEL,
        'heading_accuracy_%': pct(totals['headings_found'], totals['headings_expected']), 'extra_sections': totals['extra_sections'],
        'card_detection_%': pct(totals['card_right'], totals['card_total']),
        'amount_recall_%': pct(totals['amount_hits'], totals['amount_gold']),
        'fee_amount_precision_%': pct(totals['amount_card_ok'], totals['amount_card']),
        'time_recall_%': pct(totals['time_hits'], totals['time_gold']),
        'card_fields_rejected': totals['card_rejected_fields'],
        'summaries_kept_%': pct(totals['summaries'], totals['body_sections']),
        'tagalog_kept_%': pct(totals['tl_kept'], totals['body_sections']),
        'tagalog_flags_per_summary': round(totals['tl_flags'] / max(1, totals['tl_kept']), 2),
        'tagalog_word_problems': totals['tl_wordlist'], 'tagalog_amount_coverage_%': pct(totals['tl_amount_hits'], totals['tl_amounts']),
        'ai_failures': totals['ai_failures'], 'uncovered_figures': totals['uncovered_figures'],
        'retrieval_top3_%': pct(totals['retrieved_top3'], totals['questions']),
        'seconds_per_section': round(totals['seconds'] / max(1, totals['body_sections']), 1),
        'gold_sections': totals['card_total'], 'gold_questions': totals['questions'],
    }
    out = Path('.private') / f'ingest-score-{args.label}.json'
    out.write_text(json.dumps({'summary': summary, 'rows': rows, 'retrieval_misses': misses}, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
