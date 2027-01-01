"""Barangay Bot service on http://127.0.0.1:8765 (this computer only). The Services App starts it through start.py.

/api/resident/*  questions from the mobile app, sent by the Chatbot API after it has checked the resident's sign-in
the rest         the Barangay Bot page of the Web Admin; every call needs a signed-in officer with the right role"""
import contextvars, os, re, threading, warnings
warnings.filterwarnings("ignore")
from fastapi import FastAPI, UploadFile, File, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
import time
import answer, cards, config, chat, fixes, followup, groups, ingest, known, services, similar, supa, insights, urgent, suggest
import related
import messages, updates

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
# The same roles as src/config/permissions.js (knowledgeBase) in the Web Admin.
ADMIN, CAPTAIN, SECRETARY = "System Administrator", "Punong Barangay (Barangay Captain)", "Barangay Secretary"
MAY = {"read": {ADMIN, CAPTAIN, SECRETARY}, "add": {ADMIN, SECRETARY}, "approve": {ADMIN, CAPTAIN}, "delete": {ADMIN}}


class Refused(Exception):
    def __init__(self, status, message): self.status, self.message = status, message


@app.exception_handler(Refused)
def refused(_, error): return JSONResponse({"error": error.message}, error.status)

@app.exception_handler(supa.NoAccess)
def no_access(_, error): return JSONResponse({"error": str(error)}, 403)

@app.exception_handler(chat.NothingApproved)
def nothing(_, error): return JSONResponse({"error": "The library has no approved documents yet. Please add and approve a document first."}, 409)

def token_of(request):
    return request.headers.get("authorization", "").removeprefix("Bearer ").strip()

def allow(request, action):
    token = token_of(request)
    role = supa.role_of(token) if token else None
    if role is None: raise Refused(401, "Your session is invalid or expired. Please sign in again.")
    if role not in MAY[action]: raise Refused(403, "Your officer role cannot do this.")
    supa.person.set(token)

chains, lock, adding = {}, threading.Lock(), threading.Lock()
answered = {}  # the latest answers from the documents, by question id, so follow-up questions can be suggested
def chain(full):
    with lock:
        if full not in chains: chains[full] = chat.build(full=full)
        return chains[full]

suggest.setup(lambda: chain(True))
def refresh():  # a document changed: read the library and the dates behind staff answers again
    chains.clear(); fixes._seen["at"] = 0

class Q(BaseModel):
    question: str
    history: list = []


@app.get("/api/config")
def conf(): return {"max_turns": config.MAX_TURNS, "stop": True, "published": config.PUBLISHED_ANSWERS, "buttons": config.SERVICE_BUTTONS}

NOT_FOUND, REMINDER = messages.NOT_IN_DOCUMENTS, messages.REMINDER
# An answer about requirements, steps, time or a schedule (the labels of a full answer, or the same words in a short one).
_PROCESS = re.compile(r"\b(?:requirements?|steps?|schedules?|hours?|open(?:s|ing)?|days?|minutes?|process|procedure|mga kailangan|mga hakbang|gaano katagal|iskedyul|oras|bukas|minuto|araw|kailangan|proseso)\b", re.I)
# The answer itself already sends the person to the Barangay Hall.
_SENDS = re.compile(r"\b(?:ask|check|inquire|visit|contact|confirm|go)\b[^.\n]{0,30}Barangay Hall|\b(?:magtanong|kumpirmahin|tumawag|pumunta|bumisita)\b[^.\n]{0,30}Barangay Hall", re.I)

def remind(text, lang, small=False):
    """An answer about a fee, requirements, steps, time or a schedule ends with one line asking the person to confirm it at the Barangay Hall, as the documents may be incomplete or old. It takes the place of the general "please check" line. Greetings, answers that give no information and answers that already send the person to the Hall are left alone."""
    body, mark, source = text.partition("\n\nSource: ")
    for old in (answer.CONFIRM["tl"], answer.CONFIRM["en"], *messages.OLD_CHECK_LINES, REMINDER["tl"], REMINDER["en"]): body = body.replace(old, "")
    body = body.rstrip()
    if small or not body or answer._DECLINE.search(body) or _SENDS.search(body) or any(body.startswith(x) for x in (*answer.NOT_STATED.values(), *answer.FALLBACK.values(), *fixes.HELD.values(), *NOT_FOUND.values())): return text
    if not (insights.fees_in(body) or _PROCESS.search(re.sub(r"\d+(?:st|nd|rd|th)? day of|ika-\d+ (?:na )?araw ng", "", body, flags=re.I))): return text  # a date is not a processing time
    return f"{body}\n\n{REMINDER[lang]}{mark}{source}"

# The model sometimes calls a barangay service "not about the barangay" only because no document mentions it.

class Wanted(BaseModel):
    thing: str
    in_english: str
    offered: bool
    related: list[str]

WANTED = ("A resident asks a barangay something. Read the TEXT and the LIST, then fill in:\n"
          "`thing` = the thing they are asking about (an item, service, place or document), copied from their own words, 1 to 4 words.\n"
          "`in_english` = that thing in English.\n"
          "`offered` = true if the TEXT or the LIST says anything about that very thing, under any name or in any language. false only if neither does; "
          "something merely similar (another sport, place, vehicle, animal, test or document) does not count.\n"
          "`related` = the TOPICS that are about the same kind of thing as the one asked for, copied exactly; empty if none is.\n\nLIST:\n{}\n\nTOPICS:\n{}\n\nTEXT:\n{}\n\nQuestion: {}")

class Found(BaseModel):
    question_in_english: str
    quote: str

LOOK = ("Translate the question to English. Then copy the one line of the TEXT that tells the person something about \"{}\": the thing itself by any name, or a rule for a wider group it belongs to. "
        "A line about a different thing of the same kind (another sport, animal, vehicle or document) does not count. Leave `quote` empty if there is no such line.\n\nTEXT:\n{}\n\nQuestion: {}")

def sibling(thing, line):
    """True when the line names another thing of the same kind: it has the last word of `thing` ("court") but none of the words that tell which one ("volleyball")."""
    *which, kind = [w.rstrip("s") for w in re.findall(r"[a-z]+", thing.lower())] or [""]
    found = {w.rstrip("s") for w in re.findall(r"[a-z]+", line.lower())}
    return bool(which) and kind in found and not found & set(which)

def judge(asked, options, passages, topics):
    listed = lambda x: "\n".join(f"- {o}" for o in x) or "(none)"
    passages_text = [d.page_content for d in passages]
    try:
        found = chat._llm(160).with_structured_output(Wanted).invoke(WANTED.format(listed(options), listed(topics), "\n\n".join(d.page_content for d in passages), asked))
        offered = found.offered
        if not offered:  # said to be missing: look once more for a line about it, so what a document does say is never denied
            text = "\n".join([*passages_text, *options])
            quote = " ".join(chat._llm(160).with_structured_output(Found).invoke(LOOK.format(found.thing, text, asked)).quote.split())
            offered = len(quote) > 8 and quote.lower() in " ".join(text.split()).lower() and not sibling(found.in_english, quote)
            if offered: print("not-mentioned answer dropped, a document line covers it:", quote[:80], flush=True)
        return found.thing, offered, found.related
    except chat.GiveWay: raise
    except Exception as error:
        print("the thing asked for could not be named:", type(error).__name__, flush=True)
        return "", True, []

def not_offered(asked, full):
    """The fixed answer for a thing no document mentions ("pickleball court"), or None."""
    try:
        search = chain(full).search
        pool = search.pool()
    except (chat.NothingApproved, supa.NoAccess): raise
    except Exception: return None
    return services.unlisted(asked, services.current(pool), pool, judge, search)

def said_before(history):
    return next((m["content"] for m in reversed(history) if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)), "")

def logged(q, source, run, history):
    """Answers the question, writes it to the question log, but first looks for somebody who may need help now: they get the emergency contacts and nothing else."""
    began, resident = time.time(), source == "resident"
    calm = urgent.without_urgent(history)
    answers_bot = followup.read(q.question, calm)  # "yes please", "steps lang", "hindi na po": about what the bot itself just asked
    if answers_bot and calm[-1:] != list(history)[-1:]: calm = []  # the bot just gave emergency contacts, so a "yes" is not about an older offer
    small = not answers_bot and chat.is_smalltalk(q.question)
    ready = None if small or answers_bot else known.answer(q.question, chat.is_tagalog(q.question)) if not (q.history and chat.needs_rewrite(q.question)) else suggest.ready(q.question)
    if not q.history and not small and not answers_bot and not ready and not urgent.by_rules(q.question):
        try: chain(resident).start(q.question)  # search while the check below runs
        except Exception: pass  # only saves time: the search then runs as usual
    danger = known.danger(q.question, said_before(q.history))
    if danger["kind"]:
        lang = urgent.language(q.question, chat.is_tagalog(q.question)); text = urgent.help_for(danger, lang)
        row_id = insights.record("", text, (time.time() - began) * 1000, source, flag=urgent.KINDS[danger["kind"]])  # the words are not even handed over
        return ({"text": text, "language": lang, "sources": []} if resident else text), row_id
    private = not danger["sure"]  # the model could not check it, so the words are not kept
    card = cards.opened(q.question)  # a tap on a document card: what it is about and what can be asked
    if card: return (card if resident else card["text"]), insights.record(q.question, card["text"], (time.time() - began) * 1000, source, smalltalk=True, typed=q.question, private=private)
    # A known answer belongs to a question that stands on its own. Any other one is made complete from the chat first.
    asked = {"question": q.question, "tagalog": chat.is_tagalog(q.question)} if ready else chat.in_context(q.question, calm)
    held = False
    lang = "tl" if asked["tagalog"] else "en"
    if asked.get("say"):  # a plain yes or no: a short line, without the documents
        return ({"text": asked["say"], "language": lang, "sources": []} if resident else asked["say"]), insights.record(q.question, asked["say"], (time.time() - began) * 1000, source, smalltalk=True, typed=q.question, private=private)
    reply = lambda text, sources=(): {"text": text, "language": lang, "sources": list(sources)} if resident else text
    try:
        # An answer that staff wrote comes first. While an answer is being fixed, residents are sent to the Barangay Hall; staff still see what the bot says.
        right = None if small else fixes.written(asked["question"])
        missing = None if small or right or ready else not_offered(asked["question"], resident)
        if right: out = reply(f"{right}\n\n{fixes.SOURCE}")
        elif missing: out = reply(services.unlisted_answer(missing, lang))
        elif resident and not small and fixes.on_hold(asked["question"]): out, held = reply(fixes.HELD[lang]), True
        else:
            out = (ready if resident else ready["text"]) if ready else known.work_out(asked["question"], asked["tagalog"], lambda: run(asked), resident)
            said = out["text"] if isinstance(out, dict) else out
            if not small and not missing and insights._OFF_TOPIC.search(said) and insights.topic_of(asked["question"]) != "Other": out = reply(NOT_FOUND[lang])
            right = None if small else fixes.instead(asked["question"], out["text"] if isinstance(out, dict) else out)
            if right: out = reply(f"{right}\n\n{fixes.SOURCE}")
            elif resident and not small and fixes.repeats(asked["question"], out["text"]): out, held = reply(fixes.HELD[lang]), True
    except (chat.NothingApproved, supa.NoAccess): raise  # a setup problem, not a question without an answer
    except Exception:
        insights.record(asked["question"], None, (time.time() - began) * 1000, source, smalltalk=small, typed=q.question, private=private)
        raise
    text = out["text"] if isinstance(out, dict) else out
    row_id = insights.record(asked["question"], text, (time.time() - began) * 1000, source, smalltalk=small, typed=q.question, held=held, private=private)
    if row_id and not small and not held and not right:
        answered[row_id] = (asked["question"], text, asked["tagalog"], list(history))
        while len(answered) > 40: answered.pop(next(iter(answered)))
    shown = text if held else remind(text, lang, small)  # the log keeps the answer itself, so equal answers stay equal
    if shown != text: out, text = ({**out, "text": shown} if isinstance(out, dict) else shown), shown
    fees = insights.fees_in(text) if resident and not held else []
    # The phone keeps this for answers with a fee, so it can ask later whether the answer was corrected. The question is the full one, also for a follow-up.
    if fees: out = {**out, "about": {"question": asked["question"][:300], "fees": fees, "at": int(time.time() * 1000)}}
    return out, row_id

@app.post("/api/chat")
def ask(q: Q, request: Request):
    allow(request, "read")
    if len(q.history) // 2 >= config.MAX_TURNS:
        return PlainTextResponse(messages.CHAT_FULL["tl" if chat.is_tagalog(q.question) else "en"])
    with suggest.asking(): text, row_id = logged(q, "admin", lambda asked: chain(False).invoke(asked), q.history)
    return PlainTextResponse(text, headers={"X-Question-Id": row_id or ""})

class Row(BaseModel):
    id: str = Field(max_length=60)

@app.post("/api/next")
def next_questions(row: Row, request: Request):
    """Questions to ask after this answer. Asked for once the answer is on screen, so the answer itself is not slower."""
    allow(request, "read")
    if row.id not in answered: return []
    question, text, tagalog, history = answered[row.id]
    if config.SERVICE_BUTTONS: return related.soon(lambda: rows_for(question, text, tagalog, history))
    return suggest.after(question, text, tagalog)

@app.get("/api/buttons")
def first_buttons(request: Request):
    """The first questions of a new chat, one for each of three services."""
    allow(request, "read")
    pool = chain(False).pool()
    return services.starters(services.current(pool), day=int(time.time() // 86400), decided=services.decisions(pool))

class Asked(BaseModel):
    asked: list[str] = Field(default=[], max_length=12)

@app.post("/api/starters")
def starters(sent: Asked, request: Request):
    """Examples for "Test the bot", and which of these questions people asked get a real answer now."""
    allow(request, "read")
    return suggest.examples(asked=[q for q in sent.asked if 5 <= len(q) <= 300])

@app.get("/api/topics")
def topics(request: Request, tests: bool = False):
    """What residents ask, grouped by meaning under topics from the documents."""
    allow(request, "read")
    with suggest.asking(): return groups.current(tests)

@app.get("/api/drafts")
def drafts(request: Request):
    """Answers staff may publish, written from the approved documents."""
    allow(request, "read")
    return suggest.drafts()

class Text(BaseModel):
    question: str = Field(min_length=3, max_length=300)
    answer: str = Field(default="", max_length=2000)

@app.post("/api/drafts/dismiss")
def dismiss_draft(sent: Text, request: Request):
    allow(request, "read")
    suggest.dismiss(sent.question)
    return {"ok": True}

@app.post("/api/tagalog")
def tagalog_version(sent: Text, request: Request):
    allow(request, "read")
    with suggest.asking():
        found = suggest.tagalog(sent.question, sent.answer)
    if not found: raise Refused(422, "The bot could not write a Tagalog version from the documents. Please write it yourself.")
    return found

def shown():
    found = supa.statuses()
    return [{"name": name, "status": found[name]} for name in sorted(found)]

@app.get("/api/library")
def library(request: Request):
    allow(request, "read")
    return shown()

@app.post("/api/upload")
def upload(request: Request, file: UploadFile = File(...)):
    allow(request, "add")
    name = os.path.basename((file.filename or "").replace("\\", "/"))
    if os.path.splitext(name)[1].lower() not in (".pdf", ".txt", ".md"):
        raise Refused(400, "Only PDF, TXT or MD files can be added.")
    data = file.file.read(config.MAX_UPLOAD + 1)
    if len(data) > config.MAX_UPLOAD: raise Refused(413, "The file is too large. The limit is 25 MB.")
    os.makedirs(config.DOCS_DIR, exist_ok=True)
    path = os.path.join(config.DOCS_DIR, name)
    with open(path, "wb") as f: f.write(data)
    try:
        with adding: count = ingest.add(path)  # one at a time: the same file sent twice at once was stored twice
    except supa.NoAccess: raise
    except Exception as error:
        print("upload failed:", type(error).__name__, flush=True)
        raise Refused(422, "The document could not be read. Please check the file, then try again.")
    if not count: raise Refused(422, "No text was found in this file. A scanned document needs readable text first.")
    refresh()
    return shown()

@app.delete("/api/docs/{name}")
def delete(name: str, request: Request):
    allow(request, "delete")
    supa.delete(name)
    path = os.path.join(config.DOCS_DIR, os.path.basename(name))
    if os.path.isfile(path): os.remove(path)
    refresh()
    return shown()

class Version(BaseModel):
    version: int = Field(ge=1)

@app.post("/api/docs/{name}/use")
def use_version(name: str, sent: Version, request: Request):
    """Chooses which version of a document residents are answered from. The same officers who approve."""
    allow(request, "approve")
    if not supa.use(name, sent.version): raise Refused(404, "That version was not found.")
    refresh()
    return shown()

@app.get("/api/knowledge")
def knowledge(request: Request):
    """{file name: versions}, read from the passages the bot itself searches now. The page compares this with the version chosen."""
    allow(request, "read")
    refresh()
    used = {}
    try:
        for part in chain(True).pool(): used.setdefault(part.metadata.get("source"), set()).add(part.metadata.get("version"))
    except chat.NothingApproved: pass
    return {name: sorted(v for v in versions if v) for name, versions in used.items()}

@app.post("/api/docs/{name}/stop")
def stop_document(name: str, request: Request):
    """Residents are no longer answered from this document. The same officers who approve."""
    allow(request, "approve")
    if not supa.stop(name): raise Refused(404, "This document is not in use.")
    refresh()
    return shown()

class Trial(BaseModel):
    question: str = Field(min_length=3, max_length=300)
    name: str = Field(max_length=200)
    version: int = Field(ge=1)

@app.post("/api/try")
def try_version(sent: Trial, request: Request):
    """Asks a question as if this version of a document were in use. For staff only: residents see nothing, and nothing is logged or kept."""
    allow(request, "read")
    with suggest.asking():
        store = chat.trial_store(sent.name, sent.version)
        if not store: raise Refused(404, "That version was not found.")
        try: out = chat.build(full=True, store=store).invoke({"question": sent.question, "tagalog": chat.is_tagalog(sent.question)})
        except chat.NothingApproved: raise Refused(409, "The library has no approved documents yet.")
    return {"text": out["text"], "documents": [s.get("document") for s in out.get("sources") or []]}

class Similar(BaseModel):
    question: str = Field(min_length=1, max_length=similar.LONGEST)
    others: list[str] = Field(default=[], max_length=similar.MOST_OTHERS)

@app.post("/api/similar")
def similar_questions(sent: Similar, request: Request):
    """Which of these questions ask the same thing as this one? By meaning, so the wording, the language and capitals do not matter. For staff only; nothing is stored."""
    allow(request, "read")
    with suggest.asking(): return similar.same_meaning(sent.question, [o[:similar.LONGEST] for o in sent.others])

class Draft(BaseModel):
    question: str = Field(min_length=3, max_length=300)
    typed: str = Field(default="", max_length=300)  # nothing typed: only find the line
    name: str = Field(default="", max_length=200)
    line: str = Field(default="", max_length=1200)

class Wording(BaseModel):
    text: str = Field(min_length=3, max_length=1200)
    before: str = Field(default="", max_length=1200)

class Line(BaseModel):
    name: str = Field(max_length=200)
    old: str = Field(min_length=3, max_length=1200)
    new: str = Field(min_length=3, max_length=1500)
    question: str = Field(min_length=3, max_length=300)

class Update(Line):
    typed: str = Field(default="", max_length=300)
    tested: list = Field(default=[], max_length=8)

class Comment(BaseModel):
    comment: str = Field(min_length=1, max_length=300)

def officer(request, action):
    allow(request, action)
    return supa.who(token_of(request))

def step(work):
    """Runs one step of an update, with plain words when it cannot be done."""
    try: return work()
    except updates.Stale: raise Refused(409, "The document or this update changed since. Please open it again.")

def history():
    events = supa.events()
    if events is None: raise Refused(503, "Updating a line is not turned on yet. The database needs one new table.")
    return updates.listed(events)

@app.get("/api/kept")
def kept_answers(request: Request):
    """Written answers that are still used although their document changed, as only lines about something else did."""
    allow(request, "read")
    return [f["id"] for f in fixes.current(0) if f.get("kept")]

@app.get("/api/updates")
def list_updates(request: Request):
    allow(request, "read")
    return history()

@app.post("/api/updates/draft")
def draft_line(sent: Draft, request: Request):
    allow(request, "read")
    with suggest.asking(): return step(lambda: updates.draft(sent.question, sent.typed, sent.name or None, sent.line or None))

@app.post("/api/updates/polish")
def polish_line(sent: Wording, request: Request):
    """What an officer typed, written properly. Nothing is stored."""
    allow(request, "read")
    with suggest.asking(): return step(lambda: {"text": updates.polish(sent.text, sent.before)})

@app.post("/api/updates/test")
def test_line(sent: Line, request: Request):
    """The bot is tried with the new line in memory. Residents are answered as before."""
    allow(request, "read")
    with suggest.asking(): return step(lambda: updates.test(sent.name, sent.old, sent.new, sent.question))

@app.post("/api/updates")
def send_update(sent: Update, request: Request):
    by = officer(request, "read"); history()
    step(lambda: updates.send(by, sent.name, sent.old, sent.new, sent.question, sent.typed, sent.tested))
    return history()

@app.post("/api/updates/{update_id}/approve")
def approve_update(update_id: str, request: Request):
    by = officer(request, "approve")
    with adding: step(lambda: updates.approve(by, update_id))
    refresh()
    return history()

@app.post("/api/updates/{update_id}/return")
def return_update(update_id: str, sent: Comment, request: Request):
    by = officer(request, "approve")
    step(lambda: updates.send_back(by, update_id, sent.comment))
    return history()

@app.post("/api/updates/{update_id}/restore")
def restore_update(update_id: str, request: Request):
    by = officer(request, "approve")
    with adding: step(lambda: updates.restore(by, update_id))
    refresh()
    return history()

@app.post("/api/updates/{update_id}/close")
def close_update(update_id: str, request: Request):
    by = officer(request, "read")
    step(lambda: updates.close(by, update_id))
    return history()


@app.post("/api/docs/{name}/approve")
def approve(name: str, request: Request):
    allow(request, "approve")
    if not supa.approve(name): raise Refused(404, "This document has nothing waiting for approval.")
    refresh()
    return shown()


@app.post("/api/after-fix")
def after_fix(q: Q, request: Request):
    """What residents get for this question from the corrections, read fresh. Used right after staff save one. Nothing is written to the question log."""
    allow(request, "read"); fixes.current(0)
    right = fixes.written(q.question)
    return {"text": remind(f"{right}\n\n{fixes.SOURCE}", "tl" if chat.is_tagalog(q.question) else "en") if right else None}

def next_rows(q, text, row_id):
    """The question rows under a resident's answer: the same ones Test the bot shows. Never holds the answer up: see related.soon."""
    if not config.SERVICE_BUTTONS or row_id not in answered: return []
    question, _, tagalog, _ = answered[row_id]
    return related.soon(lambda: rows_for(question, text, tagalog, q.history))

def rows_for(question, text, tagalog, history):
    verified = {t["ask"]: [name] for card, name, _ in cards._ready() for t in card["topics"]}
    return related.rows(chain(True).pool(), question, text, tagalog, history, verified)

@app.post("/api/resident/chat")
def resident_chat(q: Q, request: Request):
    supa.person.set(token_of(request))
    try:
        with suggest.asking(): out, row_id = logged(q, "resident", lambda asked: chain(True).invoke(asked), q.history[-2 * chat.FOLLOW_UP_TURNS:])
        rows = next_rows(q, out["text"], row_id)
        return {**out, **({"id": row_id} if row_id else {}), **({"suggestions": rows} if rows else {})}  # the id lets the app say "not helpful"
    except chat.NothingApproved: raise Refused(503, "No approved documents can be read.")

class Mark(BaseModel):
    id: str = Field(pattern="^[0-9a-f]{12}$")
    not_helpful: bool = True
    helpful: bool = False
    reason: str | None = Field(default=None, pattern="^(wrong|incomplete|off_topic|unclear|outdated|tagalog|other)$")

@app.post("/api/resident/rate")
def resident_rate(mark: Mark, request: Request):
    value = "down" if mark.not_helpful else "up" if mark.helpful else None
    insights.rate(mark.id, value, mark.reason if value == "down" else None)
    return {"ok": True}

@app.post("/api/resident/ready")
def resident_ready(q: Q, request: Request):
    """For a question in line: can it be answered without waiting? True for a call for help and for an answer that is already known. Nothing is written down."""
    supa.person.set(token_of(request))
    with suggest.asking():
        if known.danger(q.question, said_before(q.history[-2 * chat.FOLLOW_UP_TURNS:]))["kind"]: return {"ready": True}
        if chat.is_smalltalk(q.question) or followup.read(q.question, q.history) or (q.history and chat.needs_rewrite(q.question)): return {"ready": False}
        return {"ready": bool(cards.opened(q.question) or fixes.written(q.question) or fixes.on_hold(q.question) or known.answer(q.question, chat.is_tagalog(q.question)))}

class Received(BaseModel):
    question: str = Field(max_length=300)
    fees: list[str] = Field(max_length=12)
    at: float

class Answers(BaseModel):
    answers: list[Received] = Field(max_length=10)

@app.post("/api/resident/corrections")
def resident_corrections(sent: Answers):
    """Which of these earlier answers were corrected by staff? Nothing is written down."""
    return fixes.corrections([item.model_dump() for item in sent.answers])

_opening, _refreshing = {}, set()  # what a new chat shows -> (when it was read, what was read)

def at_once(name, make):
    """What a new chat shows, without waiting: the list read last, read again in the background when it is older than 30 seconds.
    Only the first time, or after an empty list, does anybody wait."""
    def read():
        try:
            found = make()
            if found: _opening[name] = (time.time(), found)
            else: _opening.pop(name, None)
            return found
        finally: _refreshing.discard(name)
    at, found = _opening.get(name, (0, None))
    if not found: return read()
    if time.time() - at > 30 and name not in _refreshing:
        _refreshing.add(name); threading.Thread(target=contextvars.copy_context().run, args=(read,), daemon=True).start()
    return found

@app.post("/api/resident/starters")
def resident_starters(request: Request):
    """Up to four example questions that the bot answered from the approved documents."""
    supa.person.set(token_of(request))
    try: return at_once("starters", lambda: suggest.examples()["questions"])
    except Exception: return []

@app.post("/api/resident/cards")
def resident_cards(request: Request):
    """Up to three document cards for the opening screen. The ones not made yet are made in the background."""
    supa.person.set(token_of(request))
    try: return at_once("cards", cards.current)
    except Exception: return []

class Opened(BaseModel):
    id: str = Field(pattern="^[a-f0-9]{16}$")

@app.post("/api/resident/card")
def resident_card(sent: Opened, request: Request):
    """A resident opened a card: what the chat should remember of it. Nothing is written down."""
    supa.person.set(token_of(request))
    try: return cards.context(sent.id)
    except Exception: return []

@app.post("/api/resident/warm")
def resident_warm():
    chain(True); return {"ready": True}


TEST_COPY = config.PORT != 8765  # a copy on another port leaves the work in the background to the live bot

def warm():
    """Loads the model and the library right after a start, so the first person does not wait for it."""
    try:
        urgent.check("hello"); [chain(full) for full in (True, False)]; chat.make_retriever()("barangay certificate")
        if not TEST_COPY: suggest.examples(); cards.current()
    except Exception as error: print("could not get ready early:", type(error).__name__, flush=True)

if __name__ == "__main__":
    insights.start()
    if not TEST_COPY: groups.keep()  # the test copy leaves the work in the background to the live bot
    threading.Thread(target=warm, daemon=True).start()
    import uvicorn; uvicorn.run(app, host="127.0.0.1", port=config.PORT, access_log=False)
