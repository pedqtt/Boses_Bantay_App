"""Fixing the one part of a document that a wrong answer came from (Barangay Bot page): a line, or a few lines that staff selected.

Staff type what is right, the model drafts the new line, the bot is tried with it in memory, and the Captain or Administrator approves.
Only then is it stored, as a new version of the document. The file and the earlier versions are never changed, and the history is only added to.
Nothing here knows any particular document."""
import re, threading, uuid
import numpy
from pydantic import BaseModel, Field
import chat, config, fixes, insights, supa

_MONEY = re.compile(r"(?:₱|\bPHP\b|\bPhp\b|\bP)\s?\d|\d\.\d{2}(?!\d)|\d\s?(?:pesos?|piso)\b")
_UNIT = re.compile(r"(?:\bper\b|\bkada\b|\bbawat\b|/)\s*(hour|hr|oras|day|araw|month|buwan|year|taon|minute|minuto)", re.I)
_SAME_UNIT = {"hr": "hour", "oras": "hour", "araw": "day", "buwan": "month", "taon": "year", "minuto": "minute"}
_vectors = {}
_made = {}  # search numbers of changed parts, from the test, so approving the same words does not need the model again
_sending = threading.Lock()


class Stale(Exception):
    """The document no longer has the line this update was made from."""


def lines_with_amounts(rows):
    """Every line that states money. A line that is only the number is joined to the line above, which names it."""
    out, seen = [], set()
    for row in rows:
        lines = row["content"].split("\n")
        for i, line in enumerate(lines):
            if not _MONEY.search(line): continue
            text = f"{lines[i - 1]}\n{line}" if i and len(re.sub(r"[^A-Za-z]", "", line)) < 4 else line
            if (row["source"], text) not in seen and len(text) <= 400:
                seen.add((row["source"], text)); out.append({"name": row["source"], "page": row.get("page") or 1, "line": text})
    return out


def money(text):
    return {float(re.sub(r"[^\d.]", "", amount)) for amount in insights.fees_in(text)}


def facts(text):
    """What an answer states, apart from how it is worded: its amounts, numbers, "per ..." and whether it found anything."""
    body = re.sub(r"(?:^|\n)(?:Source|Pinagmulan): [^\n]*", "", text)
    numbers = {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", body) if n.replace(",", "")}
    units = {_SAME_UNIT.get(u.lower(), u.lower()) for u in _UNIT.findall(body)}
    return (frozenset(numbers), frozenset(units), bool(re.search(r"could not find|wala pa po ito", body, re.I)))


def nearest(candidates, text, count=8):
    """The lines closest in meaning to the question and what staff typed, in any of the bot's languages."""
    from langchain_ollama import OllamaEmbeddings
    model = OllamaEmbeddings(model=config.EMBED_MODEL, base_url=config.OLLAMA_HOST, keep_alive=config.EMBED_KEEP)
    new = [c["line"] for c in candidates if c["line"] not in _vectors]
    if new: _vectors.update(zip(new, model.embed_documents(new)))
    ask = numpy.array(model.embed_query(text), dtype=float)
    def score(c):
        v = numpy.array(_vectors[c["line"]], dtype=float)
        return float(v @ ask / (numpy.linalg.norm(v) * numpy.linalg.norm(ask) or 1))
    return sorted(candidates, key=score, reverse=True)[:count]


class _Draft(BaseModel):
    line: int = Field(description="the number of the line that the correction is about, or 0 when none is")
    new: str = Field(description="that line, rewritten so that it says what the correction says")


# An amount as a line prints it, and the numbers staff type. A number of hours, days and so on is not money.
_PRINTED = re.compile(r"(?:(?<=₱)|(?<=PHP )|(?<=Php )|(?<=PHP)|(?<=Php)|(?<=\bP)|(?<=\bP ))\s?(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)(?=\s?(?:pesos?|piso)\b)")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_COUNTS = re.compile(r"\d\s*(?:hours?|hrs?|oras|days?|araw|months?|buwan|years?|taon|minutes?|minuto)\b", re.I)
# Words that change who or what a fee is for, so the line cannot be edited by its numbers alone.
_MORE_THAN_NUMBERS = re.compile(r"\b(?:free|libre|waived|wala nang|no more|except|maliban|only|lamang|discount|senior|pwd|student|estudyante)\b", re.I)
_UNIT_WORDS = {"hour": ("per hour", "kada oras"), "day": ("per day", "kada araw"), "month": ("per month", "kada buwan"), "year": ("per year", "kada taon"), "minute": ("per minute", "kada minuto")}


def _like(printed, value):
    """value written the way the line writes its amount."""
    decimals = len(printed.split(".")[1]) if "." in printed else (0 if value == int(value) else 2)
    return f"{value:,.{decimals}f}" if "," in printed or (value >= 1000 and len(printed.replace(",", "").split(".")[0]) >= 4 and "," in printed) else f"{value:.{decimals}f}"


def by_numbers(old, typed):
    """The line with only its amount and "per ..." changed to what was typed, or None when more than that was said."""
    found = list(_PRINTED.finditer(old))
    if len(found) != 1 or _MORE_THAN_NUMBERS.search(typed) or _COUNTS.search(typed): return None
    group = 1 if found[0].group(1) else 2
    printed, (a, b) = found[0].group(group), found[0].span(group)
    was = float(printed.replace(",", ""))
    said = {float(n.replace(",", "")) for n in _NUMBER.findall(typed)}
    replaced = re.search(rf"\b(?:not|hindi|instead of|from|mula|dati)\b\D{{0,12}}{int(was)}(?!\d|,\d)", typed, re.I)  # "hindi 50, 60"
    if replaced: said = said - {was} or said
    if len(said) > 1: return None
    value = said.pop() if said else was
    units = {_SAME_UNIT.get(u.lower(), u.lower()) for u in _UNIT.findall(typed)}
    if len(units) > 1: return None
    new = old[:a] + (printed if value == was else _like(printed, value)) + old[b:]
    if units:
        unit = units.pop()
        has = _UNIT.search(new)
        words = _UNIT_WORDS[unit][1 if chat.is_tagalog(old) else 0]
        if has:
            if _SAME_UNIT.get(has.group(1).lower(), has.group(1).lower()) != unit: new = new[:has.start()] + words + new[has.end():]
        else:
            end = list(_PRINTED.finditer(new))[0].end()
            end += len(re.match(r"(?:\s?(?:pesos?|piso)\b)?", new[end:]).group(0))
            new = f"{new[:end]} {words}{new[end:]}"
    return new if new != old else None


def _one_fee_line(text):
    """Only a short single line has its amount changed by the numbers alone. In a longer passage a number may be anything."""
    return "\n" not in text and len(text) <= 90


def keep_format(old, new):
    """An amount in the drafted line is written the way the old line wrote its own."""
    printed = [m.group(1) or m.group(2) for m in _PRINTED.finditer(old)]
    if not printed: return new
    def same(m):
        number = m.group(1) or m.group(2)
        value = float(number.replace(",", ""))
        like = next((p for p in printed if float(p.replace(",", "")) == value), printed[0])
        return m.group(0).replace(number, _like(like, value))
    return _PRINTED.sub(same, new)


class _Polished(BaseModel):
    text: str = Field(description="the new line, properly written")


def polish(text, before=""):
    """The officer's rough new wording, written properly in the style of the old line. Refused (returned as typed)
    if it brings a number that neither has, or drops one the officer typed."""
    said = chat._llm(700).with_structured_output(_Polished).invoke([
        ("system", "An officer is replacing a line of an official barangay document and typed the new wording roughly. Write it properly, in the style and language of the old line: "
                   "correct the grammar, spelling, capital letters and punctuation. If the officer typed only the part that changes, put it into the old line and keep everything else. "
                   "Keep every name, number, amount and 'per hour' or 'per day' the officer typed, and any line breaks. Filler words such as 'na' or 'po' are not part of the line. "
                   "Add nothing the officer or the old line did not say. If nothing is wrong, return it exactly.\n\n"
                   "Example. Old line: Parking fee \u20b120.00 per day\nThe officer typed: 30 na per day\nNew line: Parking fee \u20b130.00 per day\n"
                   "Example. Old line: Stall rental \u20b1100.00\nThe officer typed: stall rentals 100 per months\nNew line: Stall rental \u20b1100.00 per month"),
        ("human", f"Old line:\n{before}\n\nThe officer typed:\n{text}")])
    new = said.text.strip()
    numbers = lambda value: {float(n.replace(",", "")) for n in _NUMBER.findall(value) if n.replace(",", "")}
    safe = numbers(text) <= numbers(new) <= numbers(text) | numbers(before) and facts(text)[1] <= facts(new)[1]  # a typed "per ..." stays
    return new if new and safe and len(new) <= max(len(text), len(before)) * 1.3 + 30 else text


def draft(question, typed, name=None, line=None):
    """{'choices': the lines it may be about, 'pick': index, 'new': the drafted line}. line: staff chose it themselves.
    With nothing typed, it only finds the line. A change of amount or "per ..." is made without the model, so no other word moves."""
    pool = [r for r in supa.approved_pool() if not name or r["source"] == name] or supa.approved_pool()
    found = lines_with_amounts(pool)
    if not found and not line: return {"choices": [], "pick": None, "new": ""}
    choices = nearest(found, f"{question}\n{typed}".strip())
    if line:
        chosen = next((c for c in found if c["line"].strip() == line.strip()), None) or next(
            ({"name": r["source"], "page": r.get("page") or 1, "line": line} for r in pool if line in r["content"]), None)
        if not chosen: raise Stale()
        choices = [chosen] + [c for c in choices if c["line"] != chosen["line"]]
    if not typed.strip(): return {"choices": choices, "pick": 0, "new": ""}
    listed = "\n".join(f"{i}. {c['line']}" for i, c in enumerate(choices[:1] if line else choices, 1))
    first = by_numbers(choices[0]["line"], typed) if line and _one_fee_line(choices[0]["line"]) else None
    if first: return {"choices": choices, "pick": 0, "new": first}
    said = chat._llm(700).with_structured_output(_Draft).invoke([
        ("system", "A barangay officer corrects one line of an official document. Pick the line that is about the same thing as the correction, or 0 if no line is about that thing. "
                   "Then copy that line and make the smallest edit that makes it say what the officer typed. Keep every other word, such as 'Additional', in the same order. "
                   "Never add anything the officer did not say, and never copy loose words of the officer's sentence into the line. "
                   "Write amounts the way the line writes them. A line may be a passage of several lines: keep its line breaks and everything the officer did not correct. The officer may write in Tagalog or Taglish; write the line in the language of the line."),
        ("human", f"Lines:\n{listed}\n\nA resident asked: {question}\nThe officer's correction: {typed}")])
    pick = 0 if line else (said.line - 1 if 1 <= said.line <= len(choices) else None)
    if pick is None: return {"choices": choices, "pick": None, "new": ""}
    old = choices[pick]["line"]
    text = said.new.strip()
    if not re.match(r"\d{1,2}\.\s", old): text = re.sub(r"^\d{1,2}\.\s+", "", text)  # the number of the list it was picked from
    new = (by_numbers(old, typed) if _one_fee_line(old) else None) or keep_format(old, text)
    return {"choices": choices, "pick": pick, "new": new}


# Claims about who or when that an answer must not make unless the line makes them.
_CLAIMS = (r"everyone|everybody|all (?:residents|users|people)|anyone|lahat|kahit sino", r"free(?! of)|libre|walang bayad", r"only|lamang|tanging", r"always|anytime|any time|kahit kailan|palagi")


def words(text):
    """The numbers and the longer words of a text, to see which side of a change an answer speaks from."""
    body = re.sub(r"(?:^|\n)(?:Source|Pinagmulan): [^\n]*", "", text).lower()
    return {w.replace(",", "") for w in re.findall(r"\d[\d,]*(?:\.\d+)?|[a-zñ]{4,}", body)}


def judge(answer, section, old, new):
    """What looks wrong in an answer: the old amount or wording, the new one not said, or a claim that its section of the document does not make."""
    out = []
    if money(old) != money(new) or facts(old)[1] != facts(new)[1]:
        wanted = money(new) - money(old) if len(money(new)) > 1 else money(new)  # a passage may list amounts nobody asked about
        if (money(old) - money(new)) & money(answer): out.append("It still gives the old amount.")
        elif not wanted <= money(answer) or not facts(new)[1] - (facts(old)[1] if len(money(new)) > 1 else set()) <= facts(answer)[1]: out.append("It does not say the new line.")
    else:
        gone, added, said = words(old) - words(new), words(new) - words(old), words(answer)
        if gone & said and not added & said: out.append(f"It still says “{sorted(gone & said)[0]}”, which was changed.")
        elif added and not added & said and not chat.is_tagalog(answer): out.append("It does not say the new words.")  # a translated answer uses other words
    body = re.sub(r"(?:^|\n)(?:Source|Pinagmulan): [^\n]*", "", answer)
    for claim in _CLAIMS:
        hit = re.search(rf"\b(?:{claim})\b", body, re.I)
        if hit and not re.search(rf"\b(?:{claim})\b", f"{new}\n{section}", re.I): out.append(f"It says “{hit.group(0)}”, which is not in the document.")
    return out


def changed_rows(rows, old, new):
    """The document with the line replaced in every part that has it, so the old value is nowhere left in it."""
    hit = [r for r in rows if old in r["content"]]
    if not hit: raise Stale()
    contents = [r["content"].replace(old, new) for r in hit]
    fresh = [c for c in dict.fromkeys(contents) if c not in _made]
    vectors = {c: _made[c] for c in contents if c in _made}
    if fresh:
        from langchain_ollama import OllamaEmbeddings
        model = OllamaEmbeddings(model=config.EMBED_MODEL, base_url=config.OLLAMA_HOST, keep_alive=config.EMBED_KEEP)
        vectors.update((c, "[" + ",".join(f"{x:.6f}" for x in v) + "]") for c, v in zip(fresh, model.embed_documents(fresh)))
        _made.update((c, vectors[c]) for c in fresh)
        while len(_made) > 60: _made.pop(next(iter(_made)))
    made = {id(r): (content, vectors[content]) for r, content in zip(hit, contents)}
    return [dict(r, content=made[id(r)][0], embedding=made[id(r)][1]) if id(r) in made else r for r in rows]


class _Asks(BaseModel):
    english: str = Field(description="the same question in plain, natural English, worded differently from the resident's")
    taglish: str = Field(description="the same question the way Filipinos text it, Tagalog mixed with English words, worded differently from the resident's")


def label(line):
    """What a fee line is about, as a person would name it: "Basketball Court, residents \u20b1300.00 per hour" is "Basketball Court for residents"."""
    amount = _MONEY.search(line)
    name = " ".join((line[:amount.start()].rstrip("0123456789,") if amount else line).split())
    name = re.sub(r"^(?:(?:whereas|section|sec\.?|article|\(?[a-z0-9]{1,3}[.)])(?=[\s,.])[\s,.]*(?:\d+[.)]?\s*)?)+", "", name, flags=re.I)
    name = re.sub(r"^(?:a|an|the|ang)\s+", "", name, flags=re.I)
    name = re.sub(r"(?:[\s,:;.\u2013-]+(?:additional|fees?|rates?|is|are|of|at|costs?|shall|be|the|amount|bayad|ay|na|dagdag))*[\s,:;.\u2013-]*$", "", name, flags=re.I)
    head, comma, who = name.rpartition(", ")
    if comma and "," not in head and len(who.split()) <= 3 and not re.match(r"(?:and|or|at|o)\b", who, re.I): name = f"{head} for {who}"
    return name[:80].strip()


def questions_for(question, old):
    """Three ways to ask one thing: [(kind, question)] for the resident's own words, English and Taglish. Never the same words twice."""
    try:
        found = chat._llm(250).with_structured_output(_Asks).invoke([
            ("system", "Reword a resident's question about a barangay in two ways. Keep its meaning exactly: ask for the same thing, add nothing and leave nothing out. The line only shows what the question is about: never put what it says into the question. Write normal sentences, not capitals.\n\n"
                       "Example. The question: tricycle permit how much\nEnglish: What is the fee for a tricycle permit?\nTaglish: Magkano po yung tricycle permit?\n"
                       "Example. The question: Ano ang kailangan sa indigency?\nEnglish: What do I need to get a certificate of indigency?\nTaglish: Ano po requirements para sa indigency?"),
            ("human", f"The question: {question}\nIt is about this line: {old}")])
        made = {"English": found.english, "Taglish": found.taglish}
    except Exception:
        made = {}
    name = label(old) if money(old) else ""
    spare = {"English": [f"What is the fee for the {name}?", f"How much do I pay for the {name}?"] if name else [f"Can you tell me, {question}"],
             "Taglish": [f"Magkano po yung {name}?", f"How much po ang {name}?"] if name else [f"Tanong ko lang po, {question}"]}
    plain = lambda q: re.sub(r"\W+", " ", q).strip().lower()
    out = [("Original", question.strip()[:300])]
    for kind in ("English", "Taglish"):
        options = [q.strip()[:300] for q in (made.get(kind) or "", *spare[kind])]
        out.append((kind, next(q for q in options if len(q) > 2 and plain(q) not in [plain(x) for _, x in out])))
    return out


def may_still_say(question, old, new):
    """Written answers that are used before the documents and may still give the old amount."""
    gone = money(old) - money(new)
    about = fixes.subject(question) | fixes.subject(old)
    return [{"id": f["id"], "question": f["question"], "answer": f["answer"]} for f in fixes.current(0)
            if f["approved"] and f["answer"] and f["status"] != "right" and gone & money(f["answer"]) and about & fixes.subject(f["question"] + " " + f["answer"])]


def test(name, old, new, question):
    """Asks the bot three questions with the line as it would be, each once. Nothing is stored, and residents are answered as before."""
    rows = changed_rows(supa.in_use(name), old, new)
    others = [r for r in supa.approved_pool() if r["source"] != name]
    section = "\n".join(r["content"] for r in rows if new in r["content"])
    bot = chat.build(full=True, store=_memory([*rows, *_embedded(others)]))
    changed = []
    for kind, q in questions_for(question, old):
        answer = bot.invoke({"question": q, "tagalog": chat.is_tagalog(q)})["text"]
        changed.append({"kind": kind, "question": q, "after": answer, "wrong": judge(answer, section, old, new)})
    return {"changed": changed, "asked": len(changed), "elsewhere": sorted({r["source"] for r in others if old in r["content"]}), "written": may_still_say(question, old, new)}


def _embedded(others):
    """The other documents, with their search numbers."""
    names = sorted({r["source"] for r in others})
    return [row for n in names for row in supa.in_use(n)]


def _memory(rows):
    """A store over these rows only, held in memory."""
    import json
    from langchain_core.documents import Document
    from langchain_ollama import OllamaEmbeddings
    docs = [Document(page_content=r["content"], metadata={"source": r["source"], "page": (r.get("page") or 1) - 1, "heading": r.get("heading"), "version": r.get("version")}) for r in rows]
    table = numpy.array([json.loads(r["embedding"]) if isinstance(r["embedding"], str) else r["embedding"] for r in rows], dtype=float)
    table /= numpy.linalg.norm(table, axis=1, keepdims=True)
    model = OllamaEmbeddings(model=config.EMBED_MODEL, base_url=config.OLLAMA_HOST, keep_alive=config.EMBED_KEEP)
    def vector(q, k):
        near = table @ numpy.array(model.embed_query(q), dtype=float)
        return [docs[i] for i in numpy.argsort(-near)[:k]]
    return vector, lambda: docs


# ---- History and approval

STATE = {"sent": "waiting", "returned": "returned", "approved": "approved", "restored": "restored", "closed": "closed"}


def listed(events):
    """Each update once, newest first: its latest state, what it changes, and every step."""
    out = {}
    for e in events:
        item = out.setdefault(e["update_id"], {"id": e["update_id"], "steps": [], "data": {}})
        item["state"] = STATE[e["action"]]
        item["data"].update(e["data"] or {})
        item["steps"].append({"action": e["action"], "at": e["at"], "by": e["by_name"], "comment": (e["data"] or {}).get("comment"), "self": (e["data"] or {}).get("self")})
    return list(out.values())[::-1]


def one(update_id, *states, done=()):
    """The update, when it is in one of these states. None when the step was already done, so sending it again after a lost reply is no error."""
    item = next((i for i in listed(supa.events() or []) if i["id"] == update_id), None)
    if item and item["state"] in done: return None
    if not item or item["state"] not in states: raise Stale()
    return item


def send(by, name, old, new, question, typed, tested):
    asked = insights.scrub(question)[:300]
    with _sending:
        twin = next((i for i in listed(supa.events() or []) if i["state"] == "waiting" and [i["data"].get(k) for k in ("name", "old", "new", "question")] == [name, old, new, asked]), None)
        if twin: return twin["id"]  # pressed twice, or sent again after a lost reply
        update_id = str(uuid.uuid4())
        page = next((r.get("page") for r in supa.in_use(name) if old in r["content"]), None)
        if page is None: raise Stale()
        supa.add_event(update_id, "sent", by, {"name": name, "page": page, "old": old, "new": new, "written_by": by[0],
                                              "question": asked, "said": insights.scrub(typed)[:300], "tested": tested})
    return update_id


def approve(by, update_id):
    item = one(update_id, "waiting", done=("approved", "closed"))
    if not item: return
    data = item["data"]
    rows = supa.in_use(data["name"])
    if not rows: raise Stale()
    before = rows[0].get("version")
    # The new text may already be in use, when only the last step, the history, could not be written. It is never put in twice.
    was = {}
    if any(data["new"] in r["content"] for r in rows):
        for part in supa.versions(data["name"]):
            if part["version"] < before: was.setdefault(part["version"], []).append(part["content"])
    texts = sorted(r["content"] for r in rows)
    applied = next((v for v, parts in sorted(was.items(), reverse=True) if any(data["old"] in c for c in parts) and sorted(c.replace(data["old"], data["new"]) for c in parts) == texts), None)
    if applied is None:
        version = supa.add_version(data["name"], changed_rows(rows, data["old"], data["new"]))
        if not supa.use(data["name"], version, by[0]): raise Stale()
    else: before, version = applied, before
    supa.add_event(update_id, "approved", by, {"version_from": before, "version_to": version, "self": data.get("written_by") == by[0]})


def send_back(by, update_id, comment):
    if one(update_id, "waiting", done=("returned",)): supa.add_event(update_id, "returned", by, {"comment": insights.scrub(comment)[:300]})


def restore(by, update_id):
    """Back to the version before this update. Refused when the document changed again since, so no later change is lost."""
    item = one(update_id, "approved", "closed", done=("restored",))
    if not item: return
    data, rows = item["data"], supa.in_use(item["data"]["name"])
    now = rows[0].get("version") if rows else None
    if now not in (data["version_to"], data["version_from"]): raise Stale()
    if now != data["version_from"] and not supa.use(data["name"], data["version_from"], by[0]): raise Stale()
    supa.add_event(update_id, "restored", by, {})


def close(by, update_id):
    if one(update_id, "approved", done=("closed",)): supa.add_event(update_id, "closed", by, {})
