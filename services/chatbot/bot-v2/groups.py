"""Residents' questions, grouped by meaning and filed under topics taken from the approved documents.

This is only for counting and ranking. Which saved answer a resident gets is decided elsewhere, and stays strict (fixes.same).
Meaning alone joins "how much" with "what do I need", so what is asked (fixes.kind) and "not" (fixes.subject) are kept apart."""
import datetime, re, threading, time
import requests
import chat, config, fixes, insights, suggest, supa

REPEAT, HALF_LIFE = 10, 14  # minutes within which a repeat counts once; days after which an ask weighs half
SAME, COVERED = 0.75, 0.5  # how alike two questions are to count as one; how close a document part must be to cover a question
_lock = threading.Lock()
_vectors, _names = {}, {}


def embed(texts):
    """One search vector for each text. Each is worked out once."""
    new = [t for t in dict.fromkeys(texts) if t not in _vectors]
    for start in range(0, len(new), 32):
        part = new[start:start + 32]
        r = requests.post(config.OLLAMA_HOST + "/api/embed", json={"model": config.EMBED_MODEL, "input": part, "keep_alive": config.EMBED_KEEP}, timeout=120)
        r.raise_for_status()
        for text, vector in zip(part, r.json()["embeddings"]):
            size = sum(x * x for x in vector) ** 0.5 or 1
            _vectors[text] = [x / size for x in vector]
    return [_vectors[t] for t in texts]


def alike(a, b): return sum(x * y for x, y in zip(a, b))


def _asks(question): return fixes.kind(question), any(word.startswith("not:") for word in fixes.subject(question))


def cluster(questions):
    """Lists of positions in `questions`, one list for each meaning. The most often written wording comes first in each."""
    vectors, groups = embed(questions), []
    asks = [_asks(q) for q in questions]
    for i, (kind, negated) in enumerate(asks):
        best = None
        for group in groups:
            if negated != asks[group[0]][1] or any(kind and asks[j][0] and kind != asks[j][0] for j in group): continue
            score = sum(alike(vectors[i], vectors[j]) for j in group) / len(group)
            if score >= SAME and (not best or score > best[0]): best = (score, group)
        if best: best[1].append(i)
        else: groups.append([i])
    return groups


def name_of(heading, text):
    """A short topic name for one part of a document, written once from its own words."""
    if heading not in _names:
        said = chat._llm(20).invoke("Give a short topic name of 2 to 4 plain English words for this part of a barangay document, as a resident would call it. "
                                    f"Reply with the name only.\n\n{heading}\n{text[:600]}").content.strip().strip('".')
        plain = re.sub(r"^(?:article|section)\s+[\divxlc]+[.:]?\s*", "", heading, flags=re.I)[:40]
        _names[heading] = said if 0 < len(said) <= 40 and "\n" not in said else plain.capitalize()
    return _names[heading]


def _days_ago(at):
    return (datetime.datetime.now(datetime.timezone.utc) - _when(at)).days


def _asks_once(rows):
    """The times a question was asked. Repeats within a few minutes count once: most likely the same person trying again.
    Nobody's name is kept, so this is a close guess and not a count of people."""
    times = []
    for at in sorted(r["asked_at"] for r in rows):
        if not times or _when(at) - _when(times[-1]) >= datetime.timedelta(minutes=REPEAT): times.append(at)
    return times


def _when(at):
    try: then = datetime.datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError: return datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
    return then if then.tzinfo else then.replace(tzinfo=datetime.timezone.utc)


def build(rows, parts):
    """rows: logged questions, newest first ({question, outcome, asked_at, feedback}). parts: approved document parts ({source, heading, content}).
    Gives topics, the most asked first, each with its questions, the most asked first."""
    rows = [r for r in rows if r.get("question") and r.get("outcome") in ("answered", "not_in_documents", "failed", "held") and not insights.is_private(r["question"])]
    if not rows: return []
    plain = lambda q: re.sub(r"\W+", " ", q.lower()).strip()
    same = {}
    for r in rows: same.setdefault(plain(r["question"]), []).append(r)
    wordings = sorted(same, key=lambda k: -len(same[k]))
    texts = [same[k][0]["question"] for k in wordings]
    sections = {}
    for p in parts: sections.setdefault((p["source"], p.get("heading") or ""), p.get("content") or "")
    keys = list(sections)
    covering = embed([f"{heading}\n{sections[(source, heading)][:600]}" for source, heading in keys]) if keys else []
    vectors = embed(texts)
    topics = {}
    for group in cluster(texts):
        asked = [r for i in group for r in same[wordings[i]]]
        # What the bot answered says more about where it comes from than a few typed words do.
        told = next((r["answer"] for r in asked if r.get("answer") and r["outcome"] == "answered"), "")
        near = embed([f"{texts[group[0]]}\n{told[:400]}"])[0] if told else vectors[group[0]]
        score, at = max(((alike(near, c), n) for n, c in enumerate(covering)), default=(0, 0))
        answered = sum(r["outcome"] == "answered" for r in asked)
        covered = score >= COVERED or answered > len(asked) / 2
        source, heading = keys[at] if covered and keys else ("", "")
        name = name_of(heading or source, sections[(source, heading)]) if source else "Not in the documents"
        topic = topics.setdefault(name, {"topic": name, "doc": source, "count": 0, "week": 0, "before": 0, "score": 0, "questions": []})
        times = _asks_once(asked)
        ages = [_days_ago(at) for at in times]
        week, before = sum(age < 7 for age in ages), sum(7 <= age < 14 for age in ages)
        score = round(sum(0.5 ** (max(age, 0) / HALF_LIFE) for age in ages), 3)  # an ask loses half its weight every two weeks
        topic["count"] += len(times); topic["week"] += week; topic["before"] += before; topic["score"] += score
        latest = max(asked, key=lambda r: r["asked_at"])
        down = any(r.get("feedback") == "down" and not r.get("checked_at") for r in asked)
        status = "not_helpful" if down else "answered" if latest["outcome"] == "answered" else "no_answer"
        topic["questions"].append({"question": texts[group[0]], "count": len(times), "status": status, "score": score, "rising": week >= 3 and week > before, "also": [texts[i] for i in group[1:4]], "all": [texts[i] for i in group][:30], "answered": answered,
                                   "not_helpful": sum(r.get("feedback") == "down" for r in asked), "last": max(r["asked_at"] for r in asked)})
    for topic in topics.values(): topic["questions"].sort(key=lambda q: (-q["score"], q["question"]))
    return sorted(topics.values(), key=lambda t: (-t["score"], -t["count"], t["topic"]))


OFTEN = 3  # times, before a question gets an answer prepared ahead
_last = {}  # tests counted or not -> (what it was worked out from, topics)


def current(tests=False):
    """{topics, tests: only staff have asked so far, auto}. tests: count staff tests also after residents have asked.
    Worked out again only when a question, a rating or a document changed."""
    rows, parts = supa.topic_rows()
    residents = [r for r in rows if r.get("source") == "resident"]
    used = rows if tests or not residents else residents
    sign = (len(used), used[0]["asked_at"] if used else "", len(parts), sum(r.get("feedback") == "down" for r in used), sum(bool(r.get("checked_at")) for r in used), datetime.date.today().toordinal())
    with _lock:
        if _last.get(tests, (None,))[0] != sign: _last[tests] = (sign, build(used, parts))
        return {"topics": _last[tests][1], "tests": not residents, "auto": config.AUTO_ANSWERS}


def often(found):
    """The wordings residents used most for questions the documents answer. Each is answered by itself; none borrows another's answer."""
    if found["tests"]: return []
    top = [q for t in found["topics"] if t["doc"] for q in t["questions"] if q["count"] >= OFTEN and q["answered"] and not q["not_helpful"]]
    return [text for q in sorted(top, key=lambda q: -q["count"])[:8] for text in [q["question"], *q["also"]]][:16]


def keep(every=600):
    """Runs beside the bot: has the answers to the most asked questions ready, also after a document changed."""
    def work():
        while True:
            time.sleep(60)
            try: suggest.top(often(current()))
            except supa.NoAccess: return  # only the administrator's computer reads the log
            except Exception as error: print("top questions wait:", type(error).__name__, flush=True)
            time.sleep(every)
    threading.Thread(target=work, daemon=True).start()
