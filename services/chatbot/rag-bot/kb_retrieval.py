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
        tagalog = re.sub(r'\s+', ' ', str(row.get('summary_tl') or '')).strip()
        if tagalog:  # staff-approved Tagalog wording of this same section
            text = text[:2500 - len(tagalog) - 40] + '\nApproved Tagalog wording: ' + tagalog
        page = row.get('page_start')
        passages.append(Passage(len(passages) + 1, text, row.get('document_title') or 'Barangay document',
                                page if isinstance(page, int) and page >= 1 else None, similarity, f"sec-{row['section_id']}"))
        if len(passages) == top_k:
            break
    if log and passages:  # an approved service card for this question, used by card_answer when it can be cited
        try:
            import card_answer
            if card_answer.enabled():
                cards = database.rpc('kb_match_card', {'query_embedding': vector, 'query_text': question.strip().split('\nSearch terms:', 1)[0]}).execute().data
                if isinstance(cards, list) and cards:
                    card_answer.remember(question.strip().split('\nSearch terms:', 1)[0], cards[0])
        except Exception:
            pass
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


# ---- Smart suggestions: real example questions from published documents (never a fixed menu) ----
_LANG = {'english': 'en', 'tagalog': 'tl', 'taglish': 'taglish'}


def suggestions_enabled():
    import os
    return os.getenv('BB_SMART_SUGGESTIONS', '1').strip() != '0' and config.INDEX_FORMAT == 'v2'


def _norm(text):
    return ' '.join(re.sub(r'[^\w\s]', '', str(text).casefold()).split())


def _questions(rows, key, skip=(), limit=3):
    skipped = {_norm(item) for item in skip}
    out, seen = [], set(skipped)
    for row in rows or []:
        text = re.sub(r'\s+', ' ', str(row.get(key) or '')).strip()
        if 8 <= len(text) <= 160 and _norm(text) not in seen:
            seen.add(_norm(text))
            out.append(text)
        if len(out) >= limit:
            break
    return out


def suggest_for(question, language, database, models, limit=3):
    """Closest published example questions to what the resident typed. Empty when anything goes wrong."""
    if not suggestions_enabled():
        return []
    try:
        text = question.strip().split('\nSearch terms:', 1)[0]
        vector = models.embed(model=config.QUERY_EMBED_MODEL, input='search_query: ' + text, truncate=False,
                              keep_alive=config.EMBED_KEEP_ALIVE).embeddings[0]
        rows = database.rpc('kb_suggest', {'query_embedding': vector, 'want_language': _LANG.get(language), 'max_items': limit}).execute().data
        rows = sorted((r for r in rows if float(r.get('similarity') or 0) >= 0.3), key=lambda r: -float(r['similarity']))
        return _questions(rows, 'question', skip=(text,), limit=limit)
    except Exception:
        return []


def related_for(passages, language, database, skip=(), limit=3):
    """Example questions from the other sections of the documents just used."""
    if not suggestions_enabled():
        return []
    try:
        ids = [p.source_id.removeprefix('sec-') for p in passages if str(getattr(p, 'source_id', '')).startswith('sec-')]
        if not ids:
            return []
        rows = database.rpc('kb_related', {'from_sections': ids, 'want_language': _LANG.get(language), 'max_items': limit}).execute().data
        return _questions(rows, 'question', skip=skip, limit=limit)
    except Exception:
        return []


def starters(language, database, limit=4):
    """Starter questions for a new chat, rotated daily across documents."""
    if not suggestions_enabled():
        return []
    try:
        rows = database.rpc('kb_starters', {'want_language': _LANG.get(language), 'max_items': limit}).execute().data
        return _questions(rows, 'question', limit=limit)
    except Exception:
        return []
