"""Search the versioned kb_ tables (INDEX_FORMAT=v2). One database call returns whole, labelled sections."""
import math
import re

import config


def retrieve_v2(question, database, models, top_k, threshold, embed_cache=None):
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
    try:
        from chat import runtime_logger
        runtime_logger().info('kb_v2 rows=%d passages=%d top_similarity=%.3f threshold=%.2f sections=%s', len(rows), len(passages),
                              max([float(r.get('best_similarity') or 0) for r in rows] or [0]), threshold,
                              '; '.join(str(r.get('heading'))[:40] for r in rows[:3]))
    except Exception:
        pass  # logging must never break an answer
    return tuple(passages)
