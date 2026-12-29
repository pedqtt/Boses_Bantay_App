"""Which questions mean the same? Used by the Web Admin so that two written answers for one question are noticed.
Works with the search model the bot already has (bge-m3): no word lists, so it works for any document and any wording.
Nothing is stored on disk or in the database; the meaning of a question is kept in memory only."""
import math, re, threading
import config

NEAR = float(__import__("os").getenv("SIMILAR_NEAR", "0.85"))  # how close in meaning two questions must be. Measured with bge-m3 on English, Tagalog and Taglish.
MOST_OTHERS, LONGEST = 200, 300
_lock, _model, _vectors = threading.Lock(), None, {}


def _plain(text):
    """Capitals, marks and spacing never change what a question means."""
    return re.sub(r"[^\w']+", " ", text.lower()).strip()


def _load(texts):
    global _model
    with _lock:
        missing = [t for t in dict.fromkeys(texts) if t not in _vectors]
        if not missing: return
        if _model is None:
            from langchain_ollama import OllamaEmbeddings
            _model = OllamaEmbeddings(model=config.EMBED_MODEL, base_url=config.OLLAMA_HOST, keep_alive=config.EMBED_KEEP)
        for start in range(0, len(missing), 64):
            part = missing[start:start + 64]
            for text, found in zip(part, _model.embed_documents(part)):
                size = math.sqrt(sum(x * x for x in found)) or 1
                _vectors[text] = tuple(x / size for x in found)
        while len(_vectors) > 2000: _vectors.pop(next(iter(_vectors)))


def closeness(question, others):
    """How close in meaning each of `others` is to `question`, 0 to 1 (1 = the same words once marks and capitals are ignored)."""
    asked = _plain(question)[:LONGEST]
    texts = [_plain(o)[:LONGEST] for o in others]
    if not asked: return [0.0] * len(others)
    _load([asked, *[t for t in texts if t]])
    base = _vectors[asked]
    return [1.0 if t == asked else sum(x * y for x, y in zip(base, _vectors[t])) if t else 0.0 for t in texts]


def same_meaning(question, others, threshold=None):
    """The strings of `others` that ask the same thing as `question`, in the order given. Only the first MOST_OTHERS are looked at."""
    others = [o for o in others[:MOST_OTHERS] if isinstance(o, str)]
    if not isinstance(question, str) or not others: return []
    try: values = closeness(question, others)
    except Exception as error:  # the search model is busy: only the same words (ignoring capitals and marks) are the same question
        print("questions could not be compared:", type(error).__name__, flush=True)
        values = [1.0 if _plain(o) == _plain(question) else 0.0 for o in others]
    limit = NEAR if threshold is None else threshold
    return [o for o, v in zip(others, values) if v >= limit]
