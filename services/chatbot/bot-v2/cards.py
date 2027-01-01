"""Up to three documents shown when a new chat opens: the ones staff ranked (Top three in the Web Admin), else the first approved ones.

Each card has a title, one line, and a few topics, all from the approved document. A topic is shown only after the bot answered its question.
Nothing is written for a certain document. The work runs in the background and a card already made is kept, so opening a chat never waits for the model."""
import contextvars, hashlib, json, os, re, threading, time
from pydantic import BaseModel
import answer, chat, config, messages, services, suggest, supa

FILE = os.getenv("CARDS_FILE", os.path.join(os.path.dirname(os.path.abspath(__file__)), ".private", "cards.json"))
SHOWN, TOPICS, PART = 3, 3, 4000
ASK = "Tungkol saan ang {}?"  # what a tap on the card sends
OFFER = "Puwede ninyong itanong:"
_LABELS = {"who": "Para kanino", "ano": "Gagawin", "saan": "Lugar", "paano": "Paraan", "rules": "Patakaran", "documents": "Dokumento", "attendance": "Pagdalo", "next step": "Susunod"}

_made, _running = {}, threading.Lock()  # fingerprint of a document -> its card
_rank = {"at": -1e9, "names": []}
try:
    with open(FILE, encoding="utf-8") as f: _made.update(json.load(f))
except (OSError, ValueError): pass


class Topic(BaseModel):
    label: str
    question: str


class About(BaseModel):
    title: str
    summary: str
    topics: list[Topic]


PROMPT = """Below is the beginning of a document of a Philippine barangay. It will be shown to residents as a card in a chat app.
Write the way people in Quezon City really talk: simple Taglish (Tagalog sentences that keep common English words such as clearance, requirements, fee, schedule). No deep Tagalog.
`title`: the subject, meaning what the document is for, in at most 6 words that an ordinary resident understands at once. Never only the kind of document and its number, and no slogan. When it covers many services, say that it is about barangay services.
`summary`: one short line of at most 10 words saying what it does about that subject. Taglish, never all English. Do not say that anyone must, needs to or is required to do anything unless the text says so.
`topics`: 6 different things a resident affected by it would really ask and that this text fully answers: what it changes or asks for, who it is for, where it applies, what they need or should do, what it costs, what happens next. Not dates, signatures, authors or laws. `label`: 1 to 3 Taglish words naming what is asked about, never "Who", "Rules" or "Next step". `question`: at most 14 words, names the subject so it is understood alone.
Use only what the text says.

Document: {name}

{text}"""


class Overview(BaseModel):
    what: str
    why: str = ""


OVERVIEW = """A resident asks what this document of a Philippine barangay is about. Explain it so they understand it without reading it.
Write the way people in Quezon City really talk: simple, natural Taglish (Tagalog sentences that keep common English words such as clearance, summons, hearing, permit). No deep Tagalog, no legal wording, never capitals for emphasis.
`what`: 2 full sentences, the first one beginning "Tungkol ito sa". What it does or asks for, about what, for whom and where. Take it only from the MAIN PART.
`why`: 1 or 2 full sentences, beginning "Ginawa ito dahil", from the REASONS part only: the problem it answers, and any suspension, fine or refusal it names, with who and how long, said as what the writers think is needed and not as a rule: such a sentence contains \"nakikita ng konseho na kailangang\". Keep who does what the same way round: "in ignoring" is "kapag binalewala". Empty if there is no REASONS part.
Use only what the text says. The document is in English, but you answer in Taglish: never write a sentence that is all English.

Document: {name}

MAIN PART:
{main}

REASONS:
{reasons}"""
_DATE = re.compile(r"(?:adopted|approved)[^\n]{0,30}?(\d{1,2})(?:st|nd|rd|th)?\s+day\s+of\s+([a-z]+)\s*,?\s*(\d{4})", re.I)
_LEAD = re.compile(r"^(?:sa mga dahilan nito|ayon sa (?:mga dahilan|resolusyon|ordinansa))\s*,\s*", re.I)


def _numbers(text): return set(re.findall(r"\d+", text))


def _lower_first(text): return text[:1].lower() + text[1:] if text[1:2].islower() else text


def _sentence(text, source):
    """Starts with a capital, and a barangay the document names keeps its capitals."""
    text = re.sub(r"(?i)\bbarangay ([a-zñ]+)\b", lambda m: f"Barangay {m[1].title()}" if f"Barangay {m[1].title()}" in source else m[0], text)
    return re.sub(r"(^|[.!?] )([a-zñ])", lambda m: m[1] + m[2].upper(), text)


def _overview(name, parts, summary):
    """A few full sentences on what the whole document is about. Empty when nothing safe could be written: the one line is shown then."""
    texts = [d.page_content for d in parts]
    clauses = [c for t in texts for c in answer._CLAUSE.split(t.split("\n", 1)[-1] if t.startswith("[") else t)[1:]]
    reasons = list(dict.fromkeys(" ".join(c.split()) for c in clauses if answer._REASON.match(c)))
    decided = services.decisions(parts)
    main = [" ".join(c.split()) for c in clauses if not answer._REASON.match(c)] if decided and reasons else [t.split("\n", 1)[-1] for t in texts]
    main, why = "\n".join(dict.fromkeys(main))[:PART], "\n".join(reasons)[:PART // 2] if decided else ""
    asked = OVERVIEW.format(name=name, main=main, reasons=why or "(none)")
    for again in ("", "\n\n(Your last try was in English. Write it in Taglish: Tagalog sentences, starting \"Tungkol ito sa\" and \"Ginawa ito dahil\".)"):
        said = suggest._patient(lambda: chat._llm(500).with_structured_output(Overview).invoke(asked + again))
        if chat.is_tagalog(said.what) and (not why or not said.why or chat.is_tagalog(said.why)): break
    known = _numbers(name + " " + " ".join(texts))
    what = answer._calm(" ".join(said.what.split()))
    if not what or not _numbers(what) <= known or answer.reason_only(what, texts): what = ""
    source = " ".join(texts)
    what = _sentence(what, source) if what else ""
    out = [f"{decided[0]['name']}: {what}" if decided and what else what or summary]
    because = re.sub(r"(?i)^ginawa ito dahil\s+", "", _LEAD.sub("", answer._calm(" ".join(said.why.split()))))
    if why and because and _numbers(because) <= known:
        out.append("Sa mga dahilan nito, " + _lower_first(_sentence(because, source)))  # only the first letter goes back down
        if answer.PENALTY.search(because) and answer.reason_only(because, texts): out.append(messages.NOT_DECIDED["tl"])
    if decided and (date := _DATE.search("\n".join(texts))): out.append(f"Inaprubahan ito noong {date[2].title()} {int(date[1])}, {date[3]}.")
    if not decided and (titles := [s["title"] for s in services.read(parts)]):
        out.append("Kasama rito ang: " + ", ".join(titles[:5]) + (", at iba pa." if len(titles) > 5 else "."))
    return "\n\n".join(out)


def _fit(text, limit):
    text = " ".join(str(text).split()).strip(' "')
    if len(text) <= limit: return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return re.sub(r"(?:\s+(?:sa|ng|na|at|ang|mga|para|yung|to|the|of|for|and|or|o))+$", "", cut.rstrip(" ,;:")).rstrip(" ,;:")


def _file_title(name): return _fit(re.sub(r"[_\-]+", " ", re.sub(r"\.\w{2,5}$", "", name)), 80)


def ranked():
    """The ranked file names, read at most once a minute. A problem keeps what was read last."""
    if time.time() - _rank["at"] > 60:
        try: _rank.update(names=supa.ranks())
        except Exception as error: print("document ranking could not be read:", type(error).__name__, flush=True)
        _rank["at"] = time.time()
    return _rank["names"]


def _documents(pool):
    """{file name: its passages in reading order}"""
    out = {}
    for d in pool: out.setdefault(d.metadata.get("source"), []).append(d)
    for parts in out.values(): parts.sort(key=lambda d: (d.metadata.get("page", 0), int((re.search(r"Section (\d+)", d.page_content) or [0, 0])[1])))
    return out


def _chosen(documents):
    return ([n for n in ranked() if n in documents] or sorted(documents))[:SHOWN]


def _key(name, parts):
    return hashlib.sha256((config.CHAT_MODEL + PROMPT + OVERVIEW + answer.BINDING.pattern + name + "".join(sorted(d.page_content for d in parts))).encode()).hexdigest()


def _candidates(parts, written):
    """(label, question) to try, the best first: from the facts of its services. Else what a resident would ask, as the model wrote it,
    and only then what can be asked of any decision (its purpose, reasons and date)."""
    served = services.read(parts)
    for s in served:
        kind = next((k for k in services.ORDER if k in s["facts"]), None)
        if kind: yield services._name(s, "", "tl", True).capitalize(), services.question(s, kind, "tl", example=True)
    for t in written: yield t.label, t.question
    labels = {"who": "Nagpanukala"}
    for one in services.decisions(parts):
        for kind in one["kinds"]:
            if kind == "who": yield labels[kind], services.DECIDE["tl"][kind].format(one["name"])  # the overview already tells the rest


def _answers(name, question, told, parts):
    """The bot's answer when it comes from this very document and is worth offering, else None. told: the answers already offered.
    Not offered: a line the document only gives as a reason and never decides, as a resident could take it for a rule."""
    if not suggest._patient(suggest.works, question): return None
    said = suggest.ready(question)
    if not said or not any(name.lower() in str(s.get("document", "")).lower() for s in said["sources"]): return None
    body = said["text"].partition("\n\nSource: ")[0]
    return None if body in told or answer.reason_only(question + " " + body, [d.page_content for d in parts]) or any(note in body for note in messages.NOT_DECIDED.values()) else body


def _build(name, parts):
    text, said = "", None
    for d in parts:
        if text and len(text) + len(d.page_content) > PART: break
        text += d.page_content + "\n\n"
    said = suggest._patient(lambda: chat._llm(600).with_structured_output(About).invoke(PROMPT.format(name=name, text=text[:PART + 1000])))
    known = _numbers(name + " " + " ".join(d.page_content for d in parts))
    title = _fit(said.title, 80) if said.title.strip() and _numbers(said.title) <= known else _file_title(name)
    summary = _fit(said.summary, 90) if _numbers(said.summary) <= known else ""
    title = re.sub(r"^Para sa ", "", title)
    texts = [d.page_content for d in parts]
    if decided := answer.reason_only(summary, texts):  # said again from the decision alone
        line = suggest._patient(suggest._taglish, decided.split(" and for other")[0], 120) or ""
        summary = "" if not line or answer.reason_only(line, texts) or not _numbers(line) <= known else _fit(line, 90)
    if summary and not chat.is_tagalog(summary): summary = _fit(suggest._patient(suggest._taglish, summary, 80) or summary, 90)
    for one in services.decisions(parts):  # staff know a resolution by its number, so the line under the title starts with it
        summary = _fit(f"{one['name']}: {summary}" if summary else one["name"], 90)
    topics, told = [], []
    for label, question in _candidates(parts, said.topics):
        label, question = _LABELS.get(label.strip().lower(), _fit(label, 40)), " ".join(question.split())
        if not label or not 5 <= len(question) <= 160 or any(label.lower() == t["label"].lower() or question == t["ask"] for t in topics): continue
        if services.decisions(parts) and re.search(r"(?i)layunin|\bdahilan|tungkol saan|\bkailan\b", question): continue  # the overview tells it
        body = _answers(name, question, told, parts)
        if body: topics.append({"label": label, "ask": question}); told.append(body)
        if len(topics) == TOPICS: break
    numbered = services.decisions(parts)  # what a short question after a tap is about: a resolution by its number, else the title
    return {"title": title, "summary": summary, "overview": _overview(name, parts, summary), "ask": ASK.format(title)[:160], "topics": topics, "subject": numbered[0]["name"] if numbered else title}


def _work():
    try:
        documents = _documents(suggest.current()[0])
        for name in _chosen(documents):
            key = _key(name, documents[name])
            if key in _made: continue
            _made[key] = _build(name, documents[name])
            while len(_made) > 40: _made.pop(next(iter(_made)))
            try:
                os.makedirs(os.path.dirname(FILE), exist_ok=True)
                with open(FILE + ".new", "w", encoding="utf-8") as f: json.dump(_made, f, ensure_ascii=False)
                os.replace(FILE + ".new", FILE)
            except OSError as error: print("cards could not be saved:", type(error).__name__, flush=True)
    except Exception as error: print("cards could not be prepared:", type(error).__name__, flush=True)
    finally: _running.release()


def prepare():
    """Starts the work in the background, unless it is running."""
    if _running.acquire(blocking=False): threading.Thread(target=contextvars.copy_context().run, args=(_work,), daemon=True).start()


def _ready():
    """[(card, file name, passages)] of the chosen documents that have a card. The others are made meanwhile."""
    documents = _documents(suggest.current()[0])
    out, missing = [], False
    for name in _chosen(documents):
        key = _key(name, documents[name])
        if key in _made: out.append(({"id": key[:16], **_made[key]}, name, documents[name]))
        else: missing = True
    if missing: prepare()
    return out


def current():
    return [{k: v for k, v in card.items() if k not in ("subject", "overview")} for card, _, _ in _ready()]


def context(card_id):
    """The two turns that tell the chat a resident opened this card, so a short "magkano?" next is about its document. [] for an unknown card."""
    for card, _, _ in _ready():
        if card["id"] == card_id:
            return [{"role": "user", "content": ASK.format(card["subject"])}, {"role": "assistant", "content": opened(card["ask"])["text"].partition("\n\nSource: ")[0]}]
    return []


def opened(question):
    """The reply to a tap on a card: what it is about and what can be asked. None for any other question. Needs no model."""
    asked = " ".join(question.split()).lower()
    if not asked.startswith(ASK.split("{}")[0].lower()): return None
    for card, name, parts in _ready():
        if asked not in (card["ask"].lower(), ASK.format(card.get("subject", "")).lower()): continue
        page = parts[0].metadata.get("page", 0) + 1
        lines = [card.get("overview") or card["summary"] or card["title"]]
        if card["topics"]: lines += ["", OFFER, *(f"- {t['ask']}" for t in card["topics"])]
        return {"text": "\n".join(lines) + f"\n\nSource: {name} p.{page}", "language": "tl", "sources": [{"document": name, "page": page, "excerpt": parts[0].page_content}]}
    return None
