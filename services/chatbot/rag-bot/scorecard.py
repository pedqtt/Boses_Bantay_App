"""Fixed RAG scorecard: retrieval evidence, answer accuracy, refusals and latency.

Runs the app's own retrieve + stream_passages path on eval_questions.json.
Reads the index only; writes a report to .private/scorecard-<label>.json.
Usage: python scorecard.py --label baseline [--host http://127.0.0.1:11437]
"""
import argparse, json, re, statistics, time
from pathlib import Path

import config, chat
from menu_flow import load_kb, phrase_in
from ollama import Client
from supabase import create_client

REFUSAL_MARKERS = ('hindi nabanggit', 'hindi binanggit', 'not mentioned in the', 'lamang ang maaari kong tulungan', 'lang ang maitutulong', 'I can only help', 'tungkol lamang sa barangay', "I don't know based on the documents", "couldn't verify", 'hindi ko ma-verify', 'Paumanhin po, hindi ko maihanda', "couldn't prepare", 'ma-prepare')


def norm(text):
    return re.sub(r'\s+', ' ', text).strip().casefold()


def fact_hit(evidence, answer):
    """Numbers must all appear; otherwise at least 40% of the evidence's longer words."""
    numbers = re.findall(r'\d+(?:[.,]\d+)?', evidence)
    if numbers:
        return all(n in answer for n in numbers)
    keys = {w for w in re.findall(r'\w{5,}', evidence.casefold())}
    return bool(keys) and sum(w in answer.casefold() for w in keys) / len(keys) >= 0.4


def facts_hit(facts, answer):
    """Every fact needs one of its accepted spellings (English, Tagalog or digits)."""
    text = answer.casefold()
    def found(option):
        option = option.casefold()
        tail = r'(?!\d)' if option.isdigit() else ''
        return re.search(r'(?<![\w])' + re.escape(option) + tail, text) is not None
    return all(any(found(o) for o in options) for options in facts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--label', required=True)
    ap.add_argument('--host', default=config.OLLAMA_HOST)
    ap.add_argument('--questions', default='eval_questions.json')
    ap.add_argument('--index', help='score a temporary local index (ingestion.index_local) instead of Supabase rag_documents')
    ap.add_argument('--variants', action='store_true', help='with --index: also use the query planner variants')
    ap.add_argument('--cards', help='with --index: a JSON list of approved cards to answer from (tests card_answer)')
    ap.add_argument('--repeat', type=int, default=1, help='ask every question this many times in one process (measures the answer cache)')
    args = ap.parse_args()
    config.validate_supabase()
    db = create_client(config.SUPABASE_URL, config.SUPABASE_SERVICE_ROLE_KEY)
    models = Client(host=args.host, timeout=180)
    kb = load_kb()
    local = None
    if args.index:
        from ingestion.index_local import LocalIndex
        local = LocalIndex(args.index)
    cases = json.loads(Path(args.questions).read_text(encoding='utf-8')) * max(1, args.repeat)
    rows = []
    for case in cases:
        q = case['question']
        mode = 'guide' if any(phrase_in(x, q) for x in kb['step_triggers']) else 'concise'
        started = time.perf_counter(); first = None
        def on_event(kind, data):
            nonlocal first
            if kind == 'delta' and first is None:
                first = time.perf_counter() - started
        error = None; answer = ''; passages = ()
        try:
            if local:
                hits = local.search_variants(models, q, sections=4) if args.variants else local.search(models, q, sections=4)
                passages = tuple(chat.Passage(i + 1, sec['header'] + '\n' + sec['content'], sec['source'], (sec['pages'] or [None])[0], sim, f"sec-{sec['id']}")
                                 for i, (sec, sim) in enumerate(hits) if sim >= config.SIMILARITY_THRESHOLD)
            else:
                passages = chat.retrieve(q, db, models, config.TOP_K, config.SIMILARITY_THRESHOLD)
            if args.cards:
                import card_answer
                from ingestion.index_local import embed, PREFIX_DOC
                import numpy as np
                cards = json.loads(Path(args.cards).read_text(encoding='utf-8'))
                qv = embed(models, [q], 'search_query: ')[0]; qv = qv / np.linalg.norm(qv)
                cv = embed(models, [c['service_name'] for c in cards], PREFIX_DOC); cv = cv / np.linalg.norm(cv, axis=1, keepdims=True)
                sims = cv @ qv
                best = int(sims.argmax())
                words = {w for w in re.findall(r'\w{4,}', cards[best]['service_name'].casefold())}
                if sims[best] >= 0.6 and any(w in q.casefold() for w in words):
                    card_answer.remember(q, dict(cards[best], section_id=str(cards[best]['section_id']).removeprefix('sec-')))
            retrieval_s = time.perf_counter() - started
            if passages:
                answer = ''.join(e.text for e in chat.stream_passages(q, passages, models, language=case.get('language'), response_mode=mode, on_stream_event=on_event) if e.kind == 'text')
            else:
                answer = chat.UNKNOWN
        except Exception as exc:
            error = type(exc).__name__; retrieval_s = time.perf_counter() - started
        total = time.perf_counter() - started
        body = answer.split('\nSources:')[0].split('\nPinagmulan:')[0]
        refused = bool(error) or any(m.casefold() in answer.casefold() for m in REFUSAL_MARKERS)
        expected = case.get('expected', [])
        evidence_seen = bool(expected) and all(any(norm(t['evidence']) in norm(p.content) for p in passages) for t in expected)
        if case['kind'] != 'supported':
            correct = refused
        elif case.get('facts'):
            correct = not refused and facts_hit(case['facts'], body)
        else:
            correct = not refused and bool(expected) and all(fact_hit(t['evidence'], body) for t in expected)
        rows.append({'id': case['id'], 'kind': case['kind'], 'language': case.get('language'), 'mode': mode,
                     'passages': len(passages), 'evidence_seen': evidence_seen, 'refused': refused, 'correct': correct,
                     'error': error, 'retrieval_s': round(retrieval_s, 2), 'first_text_s': round(first if first is not None else total, 2),
                     'total_s': round(total, 2), 'answer': body[:300]})
        print(f"{case['id']:<28} seen={evidence_seen!s:<5} refused={refused!s:<5} correct={correct!s:<5} first={rows[-1]['first_text_s']:>5}s total={total:5.1f}s", flush=True)
    sup = [r for r in rows if r['kind'] == 'supported']; uns = [r for r in rows if r['kind'] != 'supported']
    firsts = sorted(r['first_text_s'] for r in rows if not r['error']); totals = sorted(r['total_s'] for r in rows if not r['error'])
    summary = {
        'evidence_recall': f"{sum(r['evidence_seen'] for r in sup)}/{len(sup)}",
        'answer_accuracy': f"{sum(r['correct'] for r in sup)}/{len(sup)}",
        'wrong_refusals': f"{sum(r['refused'] for r in sup)}/{len(sup)}",
        'correct_refusals': f"{sum(r['correct'] for r in uns)}/{len(uns)}",
        'errors': sum(bool(r['error']) for r in rows),
        'first_text_median_s': round(statistics.median(firsts), 2) if firsts else None,
        'first_text_max_s': max(firsts) if firsts else None,
        'total_median_s': round(statistics.median(totals), 2) if totals else None,
        'total_max_s': max(totals) if totals else None,
        'accuracy_by_language': {lang: f"{sum(r['correct'] for r in sup if r['language'] == lang)}/{sum(r['language'] == lang for r in sup)}" for lang in ('english', 'tagalog', 'taglish')},
    }
    print(json.dumps(summary, indent=1))
    out = config.ROOT / '.private' / f'scorecard-{args.label}.json'
    out.write_text(json.dumps({'label': args.label, 'model': config.CHAT_MODEL, 'summary': summary, 'rows': rows}, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
