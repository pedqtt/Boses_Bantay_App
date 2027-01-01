"""The services in the approved documents, each with the facts a document states about it, and the question buttons made from them.

A service is a section that has a fee, requirements, steps and so on under it. The facts are the document's own words, read with plain rules, not by the model.
A fact that a document does not state has no button, so a button never asks for something the bot cannot find.
Resolutions and ordinances are not services. Their buttons ask what was decided, why, who proposed it, when it was approved.
Everything is read again when a document changes. Nothing is written down."""
import re, threading
import chat, followup, messages

ORDER = ("requirements", "steps", "fee", "time", "who", "staff")  # the default order of the buttons
_TITLES = [(kind, re.compile(pattern, re.I)) for kind, pattern in [  # the first match wins
    ("covers", r"\b(?:coverage|purposes?|uses?|saklaw)\b"), ("staff", r"\b(?:responsible|in charge|personnel|office)\b"),
    ("requirements", r"\brequirements?\b|\bmga kailangan\b"), ("who", r"\beligib|\bqualif|\bwho (?:can|may)\b|\bapplicants?\b|\bcomplainants?\b"),
    ("time", r"\bduration\b|\bprocessing time\b|\bhow long\b|\bgaano katagal\b"), ("steps", r"\bprocedures?\b|\bsteps?\b|\bprocess\b|\bmga hakbang\b"),
    ("fee", r"\bfees?\b|\brates?\b|\bcharges?\b|\bbayad\b|\bpayment\b"), ("output", r"\boutput\b")]]
_PART = re.compile(r"^Section \d+[A-Za-z]?\. ([A-Z][^.\n]{2,50})\.[ \n](.*?)(?=^Section \d+[A-Za-z]?\. |^Article [IVXLC\d]+\. |\Z)", re.M | re.S)
_LABEL = re.compile(r"^([A-Z][A-Za-z ]{2,40}):[ \n](.*?)(?=^[A-Z][A-Za-z ]{2,40}:[ \n]|\Z)", re.M | re.S)
_ALSO = re.compile(r"Also referred to as: ([^\n]+(?:\n(?!Section )[^\n]+)*)")
_COMMON = {"barangay", "brgy", "other", "others", "filing", "file", "with", "and", "the", "for", "certain", "owned", "local", "upon", "request", "requirement", "area"}
_VAGUE = {"certific", "clearanc", "permit"}  # many services have these words, so they do not say which one
_ASKS_FOR = re.compile(r"\b(?:rent\w*|reserv\w*|renta\w*|upa\w*|arkila\w*|hire|book(?:ing)?|borrow|lend|\w*hiram\w*|get|apply|kumuha|makakuha|kuha|permit|clearance|certificat\w*|sertipiko|licen[cs]e|lisensya|magkano|how much|fee|requirements?|kailangan|p[uw]+ede|can i|meron|mayroon|what about|how about|naman|eh (?:ang|yung|sa)|do(?:es)? (?:you|the|we|it)|is there|are there|offer\w*|available|free|libre|bayad|where|saan|when|kailan)\b|\b(?:mag|pa|i)[- ]?(?:pa[- ]?)?(?:reserve|rent)", re.I)
_RENT = re.compile(r"rent|reserv|renta|upa|arkila|borrow|lend|hiram|\bhire\b|\bbook", re.I)
_RENTAL = re.compile(r"rent|lend|borrow|\bhire\b|pag-?upa|hiram", re.I)  # a service that lets people use something
_lock, _read = threading.Lock(), {"key": None, "found": []}


def _stems(text): return {w[:8] for w in re.findall(r"[a-zñ]{3,}", text.lower()) if w not in _COMMON}


def _shared(a, b):
    """The words of a that are also in b. "rent" and "rental" are the same word."""
    return {x for x in a if any(x == y or min(len(x), len(y)) >= 4 and (x.startswith(y) or y.startswith(x)) for y in b)}


def _title(heading):
    title = re.sub(r"^(?:section|article|sec\.?)\s*\w+[.:]?\s*[-–]?\s*", "", heading or "", flags=re.I)
    return re.sub(r"\s*\([^)]*\)", "", title).strip()


def _items(text):
    """The things a coverage names: "Residency", "film shooting", "Basketball Court"."""
    lines = [i.split(":")[0] for i in text.split("•") if i.strip()] if "•" in text else re.split(r",|\band\b", " ".join(text.split()))
    out = []
    for item in lines:
        item = re.sub(r"\s*\([^)]*\)|^\s*and\b|\bProject \d+\b|\b\d+(?:st|nd|rd|th) Floor\b", "", " ".join(item.split())).strip(" .")
        if 3 < len(item) < 45: out.append(item)
    return out


def read(docs):
    """[{title, doc, also, covers, facts: {kind: the words of the document}}] of these passages."""
    sections = {}
    for d in chat.service_docs(docs):
        if d.metadata.get("heading"): sections.setdefault((d.metadata.get("source"), d.metadata["heading"]), []).append(re.sub(r"\A\[[^\n]*\]\n", "", d.page_content))
    out = []
    for (doc, heading), parts in sections.items():
        parts.sort(key=lambda p: int((re.search(r"^Section (\d+)", p, re.M) or [0, 0])[1]))  # the store gives them in no fixed order
        text, facts = "\n".join(parts), {}
        for name, body in [*_PART.findall("\n" + "\n".join(p.strip() for p in parts)), *_LABEL.findall(text)]:
            kind = next((k for k, pattern in _TITLES if pattern.search(name)), None)
            if kind and body.strip() and kind not in facts: facts[kind] = body.strip()
        if "requirements" not in facts and "steps" not in facts or len(facts) < 3: continue  # rules or an introduction, not a service
        also = _ALSO.search(text)
        title = _title(heading)
        out.append({"title": title.capitalize() if title.isupper() else title, "doc": doc, "also": [n.strip(" .") for n in " ".join(also[1].split()).split(",")] if also else [], "covers": _items(facts.get("covers", "")), "facts": facts})
    return out


def current(pool):
    key = hash(tuple(sorted((d.metadata.get("source") or "", d.page_content) for d in pool)))
    with _lock:
        if _read["key"] != key: _read.update(key=key, found=read(pool))
        return _read["found"]


def _named(service, text):
    """(how well this text names the service, the thing of it that is named, or "")"""
    said = _stems(text) | _stems(" ".join(chat.aliases(text)))
    plain, best = f" {' '.join(re.findall(r'[a-zñ]+', text.lower()))} ", (0, "")
    for name in service["also"]:
        if f" {name.lower()} " in plain and name.lower() != "barangay": best = max(best, (3 + len(_stems(name)), name))
    for name in service["covers"]:
        stems = _stems(name)
        if stems - _VAGUE and _shared(stems, said) == stems: best = max(best, (3 + len(stems), name))
    title = _stems(service["title"]); same = _shared(title, said)
    return best if best[0] else (2 * len(same) / len(title) if same - _VAGUE else 0, "")  # "clearance" alone does not say which service


_NUMBER = re.compile(r"\b(RESOLUTION|ORDINANCE)\s+NO\.?\s*([\d-]*\d)", re.I)
# kind: (what the document must have, the words of a question that already asks it)
_DECIDED = {"what": (r"BE IT (?:RESOLVED|ORDAINED)", r"\bdecid|\bresol(?:ve|ution (?:say|about))|napagpasya|napagdesisyun|layunin|tungkol saan|\babout\b"),
            "why": (r"\bWHEREAS\b|\bSAPAGKAT\b", r"\bwhy\b|\bbakit\b|\breason|\bdahilan"),  # the lines that start WHEREAS
            "when": (r"(?i:adopted|approved)[^\n]{0,40}\bday of\b", r"\bwhen\b|\bkailan\b"),
            "who": (r"Introduced by", r"introduc|nagpanukala|nagmungkahi|sino ang (?:may )?akda")}
DECIDE = {"en": {"what": "What did {} decide?", "why": "What are the reasons given in {}?", "when": "When was {} approved?", "who": "Who introduced {}?"},
          "tl": {"what": "Ano ang layunin ng {}?", "why": "Ano ang mga dahilan sa {}?", "when": "Kailan inaprubahan ang {}?", "who": "Sino ang nag-introduce ng {}?"}}


def decisions(docs):
    """[{name: "Resolution 355", doc, kinds}] of the resolutions and ordinances that have a number."""
    texts = {}
    for d in docs: texts[d.metadata.get("source")] = texts.get(d.metadata.get("source"), "") + d.page_content + "\n"
    out = []
    for doc, text in sorted(texts.items()):
        number = _NUMBER.search(text) or _NUMBER.search(doc or "")
        kinds = [k for k, (has, _) in _DECIDED.items() if re.search(has, text)]
        if number and "what" in kinds: out.append({"name": f"{number[1].title()} {number[2]}", "doc": doc, "kinds": kinds})
    return out


# An answer with these words already told it, so it is not offered again.
_TOLD = {"what": r"hinihikayat|layunin|encourag|\baims?\b|pakiusap|\brequests?\b", "why": r"\bdahilan\b|\breasons\b"}


def _decision_buttons(found, asked, answer, lang, history):
    """The buttons of a resolution, when the answer came from that document alone."""
    source = answer.partition("\n\nSource: ")[2]
    named = [x for x in found if x["doc"] in source]
    if len(named) != 1 or re.search(r"Citizens? Charter", source, re.I): return None
    one = named[0]
    questions = [asked] + [m["content"] for m in history if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)]
    number = one["name"].split()[-1]
    questions = [q for q in questions if q == asked or number in q]
    told = answer.partition("\n\nSource: ")[0]
    return [DECIDE[lang][k].format(one["name"]) for k in one["kinds"] if not any(re.search(_DECIDED[k][1], q, re.I) for q in questions)
            and not (k in _TOLD and re.search(_TOLD[k], told, re.I))]


def about(services, *texts):
    """(service, the thing of it that is named) for the first text that clearly names one service, or (None, "")."""
    for text in texts:
        scored = sorted(((*_named(s, text), n) for n, s in enumerate(services)), reverse=True)
        if scored and scored[0][0] >= 0.6 and (len(scored) == 1 or scored[0][0] > scored[1][0]): return services[scored[0][2]], scored[0][1]
    return None, ""


def _name(service, thing, lang, example=False):
    """What a person calls the service: the thing they asked about, else the other name closest to the title. example: a vague title gives one thing it covers."""
    title = _stems(service["title"])
    if thing in service["also"]: return thing
    if not thing and example and not service["also"] and service["covers"]: thing = next((c for c in service["covers"] if "permit" in c.lower()), service["covers"][0])
    if thing:
        words = thing if thing.isupper() else thing.lower()
        if "certific" in title: return f"certificate of {words}" if len(words.split()) == 1 else words
        extra = next((w for w in ("rental", "permit") if w in title or w + "s" in title), "")
        return words if not extra or extra in words else f"{words} {extra}"
    near = [n for n in service["also"] if _shared(_stems(n), title)]
    if near: return max(near, key=lambda n: len(_shared(_stems(n), title)) / len(_stems(n)))
    if service["also"]: return service["also"][0]
    title = service["title"].split(",")[0].lower()
    if lang == "tl" and title.startswith("filing") and service["also"]: return service["also"][0]
    return title if lang == "tl" else re.sub(r"^(\w+al) of ", r"the \1 of ", title)


ASK = {"en": {"requirements": "What are the requirements for {}?", "steps": "What are the steps for {}?", "fee": "How much is the fee for {}?", "time": "How long is the process for {}?",
              "who": "Who is eligible for {}?", "staff": "Who handles {}?"},
       "tl": {"requirements": "Ano ang requirements sa {}?", "steps": "Ano ang steps sa {}?", "fee": "Magkano ang bayad sa {}?", "time": "Gaano katagal ang process sa {}?",
              "who": "Sino ang pwede sa {}?", "staff": "Sino ang in charge sa {}?"}}


def question(service, kind, lang, thing="", example=False):
    name = _name(service, thing, lang, example)
    if lang == "en" and not re.search(r"^the |^filing\b|s$", name): name = ("an " if name[0] in "aeiou" else "a ") + name
    return ASK[lang][kind].format(name)


_LABELS = {"requirements": r"requirements|mga kailangan", "steps": r"steps|mga hakbang", "fee": r"fees?|bayad", "time": r"how long|gaano katagal", "who": r"who can apply|sino ang p[uw]+ede[^:]*", "staff": r"who is in charge[^:]*"}
_STAFF = re.compile(r"\b(?:in charge|responsible|who handles|nag-?aasikaso|namamahala)\b", re.I)


def _told(service, kind, asked, answer):
    """Was this fact asked for, or is it in the answer already?"""
    if kind == "staff": wanted = bool(_STAFF.search(asked))
    else: wanted = kind in followup.kinds_in(asked) and not (kind == "who" and _STAFF.search(asked))
    if wanted or re.search(rf"^\W*(?:{_LABELS[kind]})\W*$", answer, re.I | re.M): return True
    fact = service["facts"][kind]
    if kind == "fee": return bool(re.search(r"₱", answer))
    if kind == "time": return bool(re.search(r"\d+\W*(?:minutes?|minuto|hours?|oras|days?|araw)\b", re.sub(r"[^\n]*₱[^\n]*", "", answer), re.I))
    lines = [_stems(l) for l in re.split(r"•|^\d+\.|,", fact, flags=re.M) if _stems(l)]
    said = _stems(answer)
    return bool(lines) and sum(len(l & said) >= 0.7 * len(l) for l in lines) >= 0.7 * len(lines)


def unlisted(asked, services, docs, judge, near):
    """(what was asked about, the kind of service or None, the things there are) when somebody asks about a thing no document mentions, else None.
    Works on any document. Both must hold, so an everyday word can never cause it: a word of the thing's name is in no document, and the model,
    reading the passages nearest to the question, finds nothing about it. What is offered instead is the services of that kind, else the headings of those passages.
    near(question): the passages nearest to it, best first.
    judge(question, names, passages, topics): (the thing in the asker's words, do the passages or names cover it?, the topics of the same kind)"""
    if not _ASKS_FOR.search(asked): return None
    known = set(re.findall(r"[a-zñ]+", " ".join(d.page_content for d in docs).lower())) | chat._TL | chat._EN
    def strange(text): return [w for w in re.findall(r"[a-zñ]+", text.lower()) if len(w) >= 3 and w not in known and w.rstrip("s") not in known and w + "s" not in known and not _ASKS_FOR.fullmatch(w)]
    if not strange(asked): return None
    passages = near(asked)
    if not passages: return None
    options = [name for s in services for name in (s["covers"] or [s["title"]])] + [name for s in services for name in s["also"]]
    topics = []
    for d in passages:
        name = " ".join((d.metadata.get("heading") or "").split()).strip(" :")[:70]
        title = d.page_content.lstrip("[").split(" > ")[0].split("]")[0]  # the document's own title is not a topic
        if name and name.lower() != " ".join(title.split()).lower(): name = name.capitalize() if name.isupper() else name
        else: continue
        if name not in topics: topics.append(name)
    thing, offered, related = judge(asked, options, passages, topics)
    thing = re.sub(r"\s+(?:fee|fees|bayad|requirements?|rental)$", "", " ".join(thing.split()).strip(" .?!\"'"), flags=re.I)
    thing = re.sub(r"^(?:the|a|an|ang|yung|(?:upa|renta) (?:ng|sa))\s+|\s+(?:for|para sa|or)\b.*$", "", thing, flags=re.I)
    if offered or not thing or len(thing.split()) > 4 or len(thing) > 40 or not strange(thing): return None
    if not set(re.findall(r"[a-zñ]+", thing.lower())) <= set(re.findall(r"[a-zñ]+", asked.lower())): return None  # its own words, not the model's
    rental = next((s for s in services if _RENTAL.search(s["title"]) and s["covers"]), None)
    if rental and (_RENT.search(asked) or _shared(_stems(thing), _stems(" ".join(rental["covers"])))): return thing, rental, rental["covers"]  # "a badminton court" is a kind of rental
    kind = next((s for s in services if s["covers"] and _shared(_stems(asked), _stems(s["title"])) - {"clearanc"}), None)
    if kind: return thing, kind, kind["covers"]
    nearest = passages[0].metadata.get("source")
    if services and read([d for d in docs if d.metadata.get("source") == nearest]):
        return thing, None, [s["title"].split(",")[0] for s in services]
    return thing, None, [n for n in topics if n in related][:4]  # none of the same kind: only "not mentioned"


def unlisted_answer(found, lang):
    thing, kind, names = found
    if not names: return messages.UNLISTED_NONE[lang].format(thing) + " " + messages.UNLISTED_END[lang]
    services_list = any(re.search(r"clearance|certif|permit|complaint|rental", n, re.I) for n in names)
    if kind: what = "rental" if re.search("rental", kind["title"], re.I) else kind["title"].split(",")[0].lower()
    else: what = "services" if lang == "en" else "serbisyo"
    if what == "rental" and lang == "en": what = "rentals"
    head = messages.UNLISTED[lang].format(thing, what) if kind or services_list else messages.UNLISTED_NEAR[lang].format(thing)
    return head + "\n\n" + "\n".join(f"- **{n}**" for n in names) + "\n\n" + messages.UNLISTED_END[lang]


def unlisted_buttons(services, answer, tagalog, limit=3):
    """After "our documents don't mention that": the fee of what there is, else the nearest topics."""
    lang = "tl" if tagalog else "en"
    if not answer.startswith(messages.UNLISTED[lang].split("{}")[0]): return []
    listed = re.findall(r"^- \*\*(.+?)\*\*$", answer, re.M)
    rental = next((s for s in services if _RENTAL.search(s["title"]) and set(listed) <= set(s["covers"])), None)
    return [question(rental, "fee", lang, n) for n in listed[:limit]] if rental else listed[:limit]


def after(services, asked, answer, tagalog, history=(), limit=3, decided=()):
    """Up to three questions to ask next. asked: the complete question. history: the chat before it."""
    lang = "tl" if tagalog else "en"
    kinds, _ = followup.choices(answer)
    if kinds: return [k.split(":")[0].strip() for k in kinds][:limit]  # the bot asked which one: the choices are the buttons
    body = answer.partition("\n\nSource: ")[0]
    if not body or body == answer: return []  # no document behind it, so nothing to go on with
    of_decision = _decision_buttons(decided, asked, answer, lang, history)
    if of_decision is not None: return of_decision[:limit]
    offer = messages.OFFER_LINE[lang].split("{}")[0]
    body = "\n".join(l for l in body.split("\n") if not l.startswith(offer) and l.strip() not in messages.REMINDER.values())
    service, thing = about(services, asked, body)
    if not service: return []
    chat_so_far = [m for m in history if isinstance(m, dict) and isinstance(m.get("content"), str)]
    turns = [(asked, body)]
    for i, m in enumerate(chat_so_far[:-1]):
        if m.get("role") == "user" and about(services, m["content"], chat_so_far[i + 1]["content"])[0] is service: turns.append((m["content"], chat_so_far[i + 1]["content"]))
    left = [k for k in ORDER if k in service["facts"] and not any(_told(service, k, q, a) for q, a in turns)]
    return [question(service, k, lang, thing) for k in left[:limit]]


def starters(services, lang="en", limit=3, day=0, decided=()):
    """The first questions of a new chat: one of each service, others every day, and one of a resolution in the last place."""
    if not services: return []
    first = ("requirements", "fee", "steps")
    turned = services[day % len(services):] + services[:day % len(services)]
    out = []
    for n, s in enumerate(turned[:limit]):
        kind = next((k for k in (first[n % 3], *ORDER) if k in s["facts"]), None)
        if kind: out.append(question(s, kind, lang, example=True))
    if decided: out = out[:limit - 1] + [DECIDE[lang]["what"].format(decided[day % len(decided)]["name"])]
    return out
