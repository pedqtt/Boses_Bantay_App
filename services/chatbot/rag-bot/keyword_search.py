"""Bounded keyword/fuzzy candidates before multilingual embedding fallback.

The optional keyword_index.sql trigram index accelerates the ILIKE candidate
query. Without that migration the query works, but may scan a large table.
"""
import re
import time
from functools import lru_cache
from chat_runtime import runtime_logger
from difflib import SequenceMatcher

STOP = set('a an the is are what how much do does of for to in on and or please po ang ng mga sa ano magkano paano ba yung i need want who when where why can could would should me my your our you we they it this that these those about after before then next call tell say give find search terms barangay paano ano anong ba ang sa dito gawin tungkol magreklamo kapitbahay gabi proseso sino tatawagan pang'.split())


def words(text):
    return list(dict.fromkeys(w for w in re.findall(r'[^\W_]+', text.casefold()) if len(w) >= 3 and w not in STOP))[:20]


@lru_cache(maxsize=512)
def chunk_vocabulary(content):
    return frozenset(w for w in re.findall(r'[^\W_]+', content.casefold()) if len(w) >= 3) | frozenset(words(content))


def best_similarity(token, vocabulary):
    if token in vocabulary:
        return 1.0
    best = 0.0
    for word in vocabulary:
        # Length and quick_ratio are upper bounds: pruning preserves exact ranks.
        if 2 * min(len(token), len(word)) / (len(token) + len(word)) <= best:
            continue
        matcher = SequenceMatcher(None, token, word)
        if matcher.quick_ratio() > best:
            best = max(best, matcher.ratio())
    return best


def keyword_rows(question, database, table, top_k=5):
    tokens = list(dict.fromkeys(words(question)))
    if not tokens:
        return []
    # Only alphanumeric tokens enter PostgREST syntax. Prefix candidates allow
    # small spelling errors, while coverage below prevents broad keyword hits.
    patterns = list(dict.fromkeys(t[:4] if len(t) > 5 else t for t in tokens))
    query = ','.join('content.ilike.*' + t + '*' for t in patterns)
    lookup_started = time.perf_counter()
    rows = database.table(table).select('id,content,metadata').or_(query).or_(
        'metadata->>active.is.null,metadata->>active.eq.true').order('id').limit(100).execute().data
    if not isinstance(rows, list):
        raise ValueError('invalid_keyword_records')
    runtime_logger().info('keyword_database_ms=%.1f candidates=%d', (time.perf_counter()-lookup_started)*1000, len(rows))
    rank_started = time.perf_counter()
    ranked = []
    for row in rows:
        metadata = row.get('metadata') or {}
        if metadata.get('active', True) is not True:
            continue
        vocabulary = chunk_vocabulary(row['content'])
        matches = [best_similarity(token, vocabulary) for token in tokens]
        coverage = sum(s >= .86 for s in matches) / len(tokens)
        if coverage >= .8:
            ranked.append({**row, 'similarity': sum(matches) / len(matches)})
    runtime_logger().info('keyword_ranking_ms=%.1f accepted=%d', (time.perf_counter()-rank_started)*1000, len(ranked))
    return sorted(ranked, key=lambda r: (-r['similarity'], r['id']))[:top_k]
