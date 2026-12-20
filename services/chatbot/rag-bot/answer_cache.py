"""Small in-memory cache of verified answers (Phase 4).

Keys are SHA-256 hashes of the model, normalized question, language, answer mode
and the exact retrieved passages (ids + content). Nothing is written to disk and
no question text is kept; entries expire after ANSWER_CACHE_TTL seconds.
"""
import hashlib
import os
import re
import threading
import time
from collections import OrderedDict

_lock = threading.Lock()
_entries = OrderedDict()


def _size():
    return max(0, min(2048, int(os.getenv('ANSWER_CACHE_SIZE', '256'))))


def _ttl():
    return max(0, min(86400, int(os.getenv('ANSWER_CACHE_TTL', '3600'))))


def make_key(model, question, language, mode, passages):
    if _size() == 0 or _ttl() == 0:
        return None
    normalized = ' '.join(re.sub(r'[^\w\s]', ' ', question.casefold()).split())
    digest = hashlib.sha256()
    for part in (model, normalized, language or '', mode or ''):
        digest.update(str(part).encode('utf-8') + b'\x00')
    for p in passages:
        digest.update(str(p.source_id).encode('utf-8') + b'\x00' + hashlib.sha256(p.content.encode('utf-8')).digest())
    return digest.hexdigest()


def is_verified(events, passages):
    """Cache only a final answer that cites at least one retrieved passage."""
    from chat import UNKNOWN
    from citations import UNVERIFIED, REFUSAL
    from guide_schema import FRIENDLY_ERROR
    done = next((e for e in reversed(events) if e.kind == 'done'), None)
    text = ''.join(e.text for e in events if e.kind == 'text')
    failures = {UNKNOWN, *UNVERIFIED.values(), *REFUSAL.values(), *FRIENDLY_ERROR.values()}
    return bool(done and done.sources and text and not any(text.startswith(f) for f in failures)
                and not any(e.kind in ('unanswered', 'error') for e in events))


def get(key):
    if key is None:
        return None
    with _lock:
        item = _entries.get(key)
        if item is None:
            return None
        stored_at, events = item
        if time.monotonic() - stored_at > _ttl():
            _entries.pop(key, None)
            return None
        _entries.move_to_end(key)
        return list(events)


def put(key, events):
    if key is None:
        return
    with _lock:
        _entries[key] = (time.monotonic(), tuple(events))
        _entries.move_to_end(key)
        while len(_entries) > _size():
            _entries.popitem(last=False)


def clear():
    with _lock:
        _entries.clear()
