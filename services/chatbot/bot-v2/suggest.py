"""Questions the bot may suggest: the examples for an empty chat and the follow-ups after an answer.

One rule for all of them: a question is shown only after the bot itself answered it from the documents that are approved NOW.
No question is written in the code. The model writes them from the documents, each is tried on the bot, and what does not get a real answer
is never shown. When a document is added, replaced or removed, the list is tried again by itself. The work waits while somebody is asking."""
import contextvars, hashlib, json, os, re, threading, time
import answer, chat, config, fixes, insights

FILE = os.getenv("SUGGEST_FILE", os.path.join(os.path.dirname(os.path.abspath(__file__)), ".private", "suggested.json"))
WANTED, PER_DOCUMENT, PART = 16, 6, 5000  # tried questions to keep, the most of one document, characters read at a time
ASK = """You prepare example questions for the chatbot of a Philippine barangay. Below is a part of one of its documents.
Write up to 4 questions that an ordinary resident would really ask and that this text fully answers: what a service needs, costs or takes, who may get it, what is allowed, required or planned, what happens if.
Each question must be understood alone, so name the subject in it. Use short everyday English, at most 12 words. For each, copy the exact words that answer it.
Skip questions about persons, signatures, dates, document numbers, laws, the reasons for a document or its wording. When the text has nothing a resident would ask, return an empty list.

Document text:
{text}"""

_lock, _running = threading.Lock(), threading.Lock()
_kept = {"version": "", "written": {}, "tried": {}}  # written: part of a document -> its questions. tried: question -> its answer, or None when it had no real one
_chain, _asking, _last = None, 0, 0.0
_wanted = []  # questions people asked, waiting to be tried


def setup(chain):
    """chain: gives the answer chain the residents use, always of the latest documents."""
    global _chain
    _chain = chain
    try: _kept.update(json.load(open(FILE, encoding="utf-8")))
    except (OSError, ValueError): pass


def _save():
    try:
        os.makedirs(os.path.dirname(FILE), exist_ok=True)
        with open(FILE + ".new", "w", encoding="utf-8") as f: json.dump(_kept, f, ensure_ascii=False)
        os.replace(FILE + ".new", FILE)
    except OSError as error: print("suggestions could not be saved:", type(error).__name__, flush=True)


class asking:
    """Somebody is waiting for an answer: the work in the background waits."""
    def __enter__(self):
        global _asking
        with _lock: _asking += 1
    def __exit__(self, *_):
        global _asking, _last
        with _lock: _asking -= 1; _last = time.time()


def _quiet(rest=1.5):
    while _asking or time.time() - _last < rest: time.sleep(0.2)


def _people_wait(): return _asking > 0


def _aside(work, *args):
    """Runs work that uses the model for suggestions. A person's question interrupts it."""
    kept = chat.give_way.set(_people_wait)
    try: return work(*args)
    finally: chat.give_way.reset(kept)


def _patient(work, *args):
    """The same, but starts again once nobody waits."""
    while True:
        _quiet()
        try: return _aside(work, *args)
        except chat.GiveWay: pass


def _version(pool):
    parts = sorted(f"{d.metadata.get('source')}|{d.page_content}" for d in pool)
    return hashlib.sha256((config.CHAT_MODEL + answer.BINDING.pattern + answer.REASONS_ONLY + answer.REASON_PENALTY + "\n".join(parts)).encode()).hexdigest()


def current():
    """The documents as they are now. What was tried on other documents is forgotten, as its answer may have changed."""
    pool = _chain().pool(); version = _version(pool)
    with _lock:
        if _kept["version"] != version: _kept.update(version=version, tried={})
    return pool, version


def _real(out, proof, said):
    """Is this a real answer, with a source, that has what the question was about and is not only what was just said?"""
    body = out["text"].partition("\n\nSource: ")[0]
    if not out["sources"] or answer._DECLINE.search(body) or insights._OFF_TOPIC.search(body) or any(line in body for line in (*answer.CONFIRM.values(), *answer.FALLBACK.values())): return False
    if not answer._numbers(proof) <= answer._numbers(body): return False
    if not said: return True
    told = set(answer._plain(said).split()); words = {w for w in answer._plain(body).split() if len(w) > 3 or w.isdigit()}
    return sum(w not in told for w in words) >= max(3, 0.3 * len(words))


def works(question, proof="", said=""):
    """Tries the question on the bot, once for these documents."""
    if fixes.written(question): return True
    if fixes.on_hold(question): return False
    _, version = current()
    if question not in _kept["tried"]:
        try: out = _chain().invoke({"question": question, "tagalog": chat.is_tagalog(question)})
        except chat.NothingApproved: return False
        with _lock:
            if _kept["version"] != version: return False  # the documents changed meanwhile
            _kept["tried"][question] = out if _real(out, proof, "") else None
            while len(_kept["tried"]) > 300: _kept["tried"].pop(next(iter(_kept["tried"])))
    out = _kept["tried"].get(question)
    return bool(out) and _real(out, proof, said) and not fixes.repeats(question, out["text"])


def ready(question):
    """The answer of a question that was tried on these documents, so a tapped suggestion gets exactly that answer, at once."""
    if question not in _kept["tried"]: return None
    shown = [q for _, q in (_kept.get("shown") or {}).get("questions", [])]
    # Prepared for being asked often: given only when the barangay allows that, and never one staff did not want.
    if question in _kept.get("top", []) and question not in shown and (not config.AUTO_ANSWERS or question in _kept.get("dismissed", [])): return None
    current()
    return _kept["tried"].get(question)


def top(questions):
    """The most asked questions. Their answers are tried from the documents of now, when nobody is waiting."""
    current()
    with _lock: _kept["top"] = list(questions)
    new = [q for q in questions if q not in _kept["tried"] and not fixes.written(q) and not fixes.on_hold(q)]
    _wanted[:] = list(dict.fromkeys(_wanted + new))[:24]
    if new: prepare()


def after(question, said, tagalog, limit=3, longest=9):
    """Follow-up questions for this answer, each one tried. Stops when the person asks something else."""
    began, good = time.time(), []
    try:
        for q, proof in _aside(chat.next_questions, question, said, tagalog):
            if _asking or time.time() - began > longest or len(good) == limit: break
            if _aside(works, q, proof, said): good.append(q)
    except chat.GiveWay: pass
    return good


def _parts(pool):
    """The documents in parts the model can read, one part of each document in turn."""
    documents = {}
    for d in pool:
        parts = documents.setdefault(d.metadata.get("source"), [""])
        same = d.metadata.get("heading") and d.metadata.get("heading") in parts[-1]
        if parts[-1] and len(parts[-1]) + len(d.page_content) > (PART if same else PART // 2): parts.append("")
        parts[-1] += d.page_content + "\n\n"
    for n in range(max(map(len, documents.values()), default=0)):
        for name, parts in documents.items():
            if n < len(parts): yield name, parts[n]


def _write(text):
    key = hashlib.sha256(text.encode()).hexdigest()
    if key not in _kept["written"]:
        found = chat._llm(420).with_structured_output(answer.Nexts).invoke(ASK.format(text=text))
        _kept["written"][key] = answer.useful_next(found.questions, "", "", text, 4)
        while len(_kept["written"]) > 400: _kept["written"].pop(next(iter(_kept["written"])))
    return _kept["written"][key]


def _work():
    try:
        pool, version = current(); count, lists = {}, []
        def people():
            while _wanted: _patient(works, _wanted.pop(0))
        people()
        if (_kept.get("shown") or {}).get("version") == version and _kept["shown"].get("done"): return _save()
        for name, text in _parts(pool):
            if sum(count.values()) >= WANTED: break
            if count.get(name, 0) >= PER_DOCUMENT: continue
            people()
            for q, proof in _patient(_write, text):
                if count.get(name, 0) < PER_DOCUMENT and _patient(works, q, proof): lists.append([name, q]); count[name] = count.get(name, 0) + 1
                if current()[1] != version: return  # start again with the new documents
                with _lock: _kept["shown"] = {"version": version, "done": False, "questions": list(lists)}
        with _lock: _kept["shown"] = {"version": version, "done": True, "questions": lists}
        _save()
    except Exception as error: print("examples could not be prepared:", type(error).__name__, flush=True)
    finally: _running.release()


def drafts():
    """Questions and answers from the documents that staff may publish in the FAQ. Nothing here is used by itself.
    These are the tried examples, so they cost no extra work. {drafts, ready: is the list complete?}"""
    ready = examples()["ready"]
    shown = _kept.get("shown") or {}
    out = []
    asked = [((said.get("sources") or [{}])[0].get("document", ""), q) for q in _kept.get("top", []) if (said := _kept["tried"].get(q))]
    for name, question in asked + (shown.get("questions", []) if shown.get("version") == _kept["version"] else []):
        said = _kept["tried"].get(question)
        if not said or question in _kept.get("dismissed", []) or fixes.written(question) or fixes.on_hold(question) or insights.is_private(question): continue
        out.append({"question": question, "answer": said["text"].partition("\n\nSource: ")[0], "doc": name, "topic": insights.topic_of(question)})
    return {"drafts": out, "ready": ready}


def dismiss(question):
    """Staff do not want this draft. It is not offered again."""
    with _lock: _kept["dismissed"] = [*[q for q in _kept.get("dismissed", []) if q != question], question][-200:]
    _save()


_TAGLISH = ("Say this the way people in Quezon City really talk: Taglish. Use simple Tagalog sentences and keep the common English words, "
            "such as summons, hearing, clearance, certificate, requirements, fee, office hours, complaint, valid ID. No deep or formal Tagalog, and never whole clauses in English. "
            "Example: 'Paano kumuha ng barangay clearance? Magdala ng valid ID.' "
            "Keep every number, amount, date and name exactly. Add nothing and leave nothing out. Reply with the text only.")


def _taglish(text, limit):
    """None when a number got lost or changed, as a fee or a period must stay what the documents say."""
    said = chat._llm(limit).invoke(f"{_TAGLISH}\n\n{text}").content.strip().strip('"')
    numbers = lambda words: set(re.findall(r"\d+(?:[.,]\d+)*", words))
    return said if said and numbers(text) <= numbers(said) else None


def tagalog(question, answer=""):
    """The same question and answer in everyday Taglish, shown to staff as Tagalog to check and publish.
    The answer is the approved one when it is given, else the bot's own from the documents. None when there is no real answer."""
    if not answer:
        try: said = _chain().invoke({"question": question, "tagalog": False})
        except chat.NothingApproved: return None
        if not _real(said, "", ""): return None
        answer = said["text"].partition("\n\nSource: ")[0]
    asked, told = _taglish(question, 80), _taglish(answer, 700)
    if not asked or not told or len(asked) > 300: return None
    return {"question": asked, "answer": told}


def prepare():
    """Starts the work in the background, unless it is running."""
    if _running.acquire(blocking=False): threading.Thread(target=contextvars.copy_context().run, args=(_work,), daemon=True).start()


def examples(limit=4, asked=()):
    """{questions: tried ones, of different documents, other ones every day; good: which of `asked` work; ready: is the list complete?}"""
    _, version = current(); shown = _kept.get("shown") or {}
    fresh = shown.get("version") == version
    new = [q for q in dict.fromkeys(asked) if q not in _kept["tried"] and not fixes.written(q) and not fixes.on_hold(q)]
    _wanted[:] = list(dict.fromkeys(_wanted + new))[:12]
    if new or not fresh or not shown.get("done"): prepare()
    names = {}
    for name, q in (shown["questions"] if fresh else []):
        if not fixes.on_hold(q): names.setdefault(name, []).append(q)
    day = int(time.time() // 86400)
    turned = [qs[day % len(qs):] + qs[:day % len(qs)] for qs in names.values()]
    mixed = [qs[n] for n in range(max(map(len, turned), default=0)) for qs in turned if n < len(qs)]
    return {"questions": mixed[:limit], "good": [q for q in asked if q not in new and works(q)], "ready": bool(fresh and shown.get("done") and not new)}
