"""Search the versioned kb_ tables (INDEX_FORMAT=v2). One database call returns whole, labelled sections."""
import math
import re
import threading
import time

import config


def retrieve_v2(question, database, models, top_k, threshold, embed_cache=None, log=True):
    started = time.perf_counter()
    prompt = 'search_query: ' + question.strip()
    response = models.embed(model=config.QUERY_EMBED_MODEL, input=prompt, truncate=False, keep_alive=config.EMBED_KEEP_ALIVE)
    vector = response.embeddings[0]
    if len(vector) != config.QUERY_EMBED_DIMENSIONS or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in vector) or not any(vector):
        raise ValueError('invalid_embedding')
    rows = database.rpc('kb_search', {'query_embedding': vector, 'query_text': question.strip().split('\nSearch terms:', 1)[0],
                                      'match_sections': min(max(top_k, 4), 8)}).execute().data
    if not isinstance(rows, list):
        raise ValueError('invalid_kb_search_response')
    from chat import Passage
    passages = []
    for row in rows:
        similarity = float(row.get('best_similarity') or 0.0)
        content = row.get('content')
        if not isinstance(content, str) or not content.strip() or not math.isfinite(similarity):
            raise ValueError('invalid_content')
        if similarity < threshold:
            continue
        header = row.get('context_header') or row.get('heading') or ''
        text = re.sub(r'\s+', ' ', (header + '\n' + content) if header else content).strip()[:2500]
        page = row.get('page_start')
        passages.append(Passage(len(passages) + 1, text, row.get('document_title') or 'Barangay document',
                                page if isinstance(page, int) and page >= 1 else None, similarity, f"sec-{row['section_id']}"))
        if len(passages) == top_k:
            break
    if log:  # staff test searches are not resident questions
        _record(database, question, passages, int((time.perf_counter() - started) * 1000))
    try:
        from chat import runtime_logger
        runtime_logger().info('kb_v2 rows=%d passages=%d top_similarity=%.3f threshold=%.2f sections=%s', len(rows), len(passages),
                              max([float(r.get('best_similarity') or 0) for r in rows] or [0]), threshold,
                              '; '.join(str(r.get('heading'))[:40] for r in rows[:3]))
    except Exception:
        pass  # logging must never break an answer
    return tuple(passages)


def _record(database, question, passages, milliseconds):
    """Note what happened (never who asked) so staff can see what the documents do not answer. Best effort, in the background."""
    def work():
        try:
            text = ''
            if not passages:
                try:
                    from session_chat import redact_personal_text
                    text = redact_personal_text(question.strip().split('\nSearch terms:', 1)[0])[:300]
                except Exception:
                    text = ''
            database.rpc('kb_log_query', {
                'p_outcome': 'answered' if passages else 'not_documented', 'p_language': None,
                'p_section_ids': [p.source_id.removeprefix('sec-') for p in passages], 'p_latency_ms': milliseconds,
                'p_question': text}).execute()
        except Exception:
            pass  # the log is optional; an answer must never depend on it
    threading.Thread(target=work, daemon=True).start()
