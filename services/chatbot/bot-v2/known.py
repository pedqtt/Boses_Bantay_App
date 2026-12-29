"""What the bot already worked out, so the same question does not use the model twice. Only in memory: nothing here is written to the disk.

Answers: kept only when they came from the documents with a source, and forgotten as soon as a document is added, replaced or removed.
FAQ answers and corrections of staff are looked up again for every question (app.py), so a kept answer never hides them.
"The same" means the same words in the same order and language. Only capitals, marks around words and polite words may differ, never a word like "non"."""
import hashlib, re, threading, time
from collections import OrderedDict
from concurrent.futures import Future
import insights, suggest, urgent

_POLITE = {"po", "opo", "ba", "please", "pls", "plz", "paki"}
_GREETING = re.compile(r"^(?:hi|hello|hey|good (?:morning|afternoon|evening|day)|magandang (?:umaga|tanghali|hapon|gabi|araw))\b[\s,.!]*(?:po\b[\s,.!]*)?", re.I)
_SPELLING = {"sedula": "cedula", "brgy": "barangay", "brgy.": "barangay"}
_lock = threading.Lock()
_answers, _version = OrderedDict(), [""]
_checked = OrderedDict()  # fingerprint of a message -> (time, result of the emergency check)
_busy = {}  # what is being worked out right now -> Future
_one_check = threading.Semaphore(1)  # one check at a time beside the answers, so a crowd does not hold up the first answer


def key(question, tagalog):
    words = (w.strip("?!.,;:\"'()¿…") if w not in _SPELLING else w for w in _GREETING.sub("", question.strip()).lower().split())
    return ("tl" if tagalog else "en", " ".join(_SPELLING.get(w, w) for w in words if w and w not in _POLITE))


def _once(name, work):
    """When two people need the same thing at the same moment, it is done once and both get it."""
    with _lock:
        waiting = _busy.get(name)
        if waiting is None: mine = _busy[name] = Future()
    if waiting is not None:
        try: return waiting.result(120)
        except BaseException: return work()  # the other one failed or was stopped
    try: out = work()
    except BaseException as error: mine.set_exception(error); raise
    else: mine.set_result(out); return out
    finally:
        with _lock: _busy.pop(name, None)


def forget():
    """After a guide note changed: kept answers were made without it."""
    with _lock: _answers.clear()


def answer(question, tagalog):
    """The answer the bot already has for this question from the documents of now, or None."""
    k = key(question, tagalog)
    if not k[1]: return None
    out = suggest.ready(question)
    if out: return out
    if k not in _answers: return None
    _, version = suggest.current()
    with _lock:
        if _version[0] != version: _answers.clear(); _version[0] = version
        if k in _answers: _answers.move_to_end(k)
        return _answers.get(k)


def work_out(question, tagalog, run, full):
    """Answers a new question, and keeps a real answer (full: the form the residents get)."""
    def work():
        _, before = suggest.current(); out = run(); _, after = suggest.current()
        if full and before == after and not insights.is_private(question) and "[" not in insights.scrub(question) and suggest._real(out, "", ""):
            with _lock:
                if _version[0] != after: _answers.clear(); _version[0] = after
                _answers[k] = out
                while len(_answers) > 500: _answers.popitem(last=False)
        return out
    k = key(question, tagalog)
    return _once((full, *k), work) if k[1] else work()


def danger(question, before=""):
    """urgent.check, once for the same words. The words are kept only as a fingerprint. Words that clearly call for help never wait for others."""
    rule = urgent.by_rules(question)
    name = hashlib.sha256(repr((key(question, False)[1], before)).encode()).hexdigest()
    def work():
        if rule: out = urgent.check(question, before)
        else:
            with _one_check: out = urgent.check(question, before)
        if out["sure"]:
            with _lock:
                _checked[name] = (time.time(), out)
                while len(_checked) > 1000: _checked.popitem(last=False)
        return out
    at, out = _checked.get(name, (0, None))
    if out and not (rule and not out["kind"]) and (not out["kind"] or time.time() - at < 300): return out
    return _once(name, work)
