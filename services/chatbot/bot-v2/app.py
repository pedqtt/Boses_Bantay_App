"""Barangay Bot service on http://127.0.0.1:8765 (this computer only). The Services App starts it through start.py.

/api/resident/*  questions from the mobile app, sent by the Chatbot API after it has checked the resident's sign-in
the rest         the Barangay Bot page of the Web Admin; every call needs a signed-in officer with the right role"""
import os, threading, warnings
warnings.filterwarnings("ignore")
from fastapi import FastAPI, UploadFile, File, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
import time
import answer, config, chat, fixes, ingest, known, supa, insights, urgent, suggest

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
def refresh(): chains.clear()  # a document changed: read the library again

class Q(BaseModel):
    question: str
    history: list = []


@app.get("/api/config")
def conf(): return {"max_turns": config.MAX_TURNS}

REMINDER = {"en": "Please confirm the amount at the Barangay Hall before you pay.", "tl": "Kumpirmahin po muna ang halaga sa Barangay Hall bago magbayad."}

def remind(text, lang):
    """Every answer with an amount asks the person to confirm it before paying, once, above the source. It takes the place of the general "please check" line."""
    if not insights.fees_in(text): return text
    body, mark, source = text.partition("\n\nSource: ")
    return f"{body.replace(answer.CONFIRM[lang], '').rstrip()}\n\n{REMINDER[lang]}{mark}{source}"

# The model sometimes calls a barangay service "not about the barangay" only because no document mentions it.
NOT_FOUND = {"en": "I could not find this in the barangay documents. Please ask at the Barangay Hall.", "tl": "Wala pa po ito sa mga dokumento ng barangay. Magtanong po sa Barangay Hall."}

def said_before(history):
    return next((m["content"] for m in reversed(history) if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)), "")

def logged(q, source, run, history):
    """Answers the question, writes it to the question log, but first looks for somebody who may need help now: they get the emergency contacts and nothing else."""
    began, small, resident = time.time(), chat.is_smalltalk(q.question), source == "resident"
    ready = None if small else known.answer(q.question, chat.is_tagalog(q.question)) if not (q.history and chat.needs_rewrite(q.question)) else suggest.ready(q.question)
    if not q.history and not small and not ready and not urgent.by_rules(q.question):
        try: chain(resident).start(q.question)  # search while the check below runs
        except Exception: pass  # only saves time: the search then runs as usual
    danger = known.danger(q.question, said_before(q.history))
    if danger["kind"]:
        lang = urgent.language(q.question, chat.is_tagalog(q.question)); text = urgent.help_for(danger, lang)
        row_id = insights.record("", text, (time.time() - began) * 1000, source, flag=urgent.KINDS[danger["kind"]])  # the words are not even handed over
        return ({"text": text, "language": lang, "sources": []} if resident else text), row_id
    private = not danger["sure"]  # the model could not check it, so the words are not kept
    # A known answer belongs to a question that stands on its own. Any other one is made complete from the chat first.
    asked = {"question": q.question, "tagalog": chat.is_tagalog(q.question)} if ready else chat.in_context(q.question, urgent.without_urgent(history))
    held = False
    lang = "tl" if asked["tagalog"] else "en"
    reply = lambda text, sources=(): {"text": text, "language": lang, "sources": list(sources)} if resident else text
    try:
        # An answer that staff wrote comes first. While an answer is being fixed, residents are sent to the Barangay Hall; staff still see what the bot says.
        right = None if small else fixes.written(asked["question"])
        if right: out = reply(f"{right}\n\n{fixes.SOURCE}")
        elif resident and not small and fixes.on_hold(asked["question"]): out, held = reply(fixes.HELD[lang]), True
        else:
            out = (ready if resident else ready["text"]) if ready else known.work_out(asked["question"], asked["tagalog"], lambda: run(asked), resident)
            said = out["text"] if isinstance(out, dict) else out
            if not small and insights._OFF_TOPIC.search(said) and insights.topic_of(asked["question"]) != "Other": out = reply(NOT_FOUND[lang])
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
        answered[row_id] = (asked["question"], text, asked["tagalog"])
        while len(answered) > 40: answered.pop(next(iter(answered)))
    shown = text if held else remind(text, lang)  # the log keeps the answer itself, so equal answers stay equal
    if shown != text: out, text = ({**out, "text": shown} if isinstance(out, dict) else shown), shown
    fees = insights.fees_in(text) if resident and not held else []
    # The phone keeps this for answers with a fee, so it can ask later whether the answer was corrected. The question is the full one, also for a follow-up.
    if fees: out = {**out, "about": {"question": asked["question"][:300], "fees": fees, "at": int(time.time() * 1000)}}
    return out, row_id

@app.post("/api/chat")
def ask(q: Q, request: Request):
    allow(request, "read")
    if len(q.history) // 2 >= config.MAX_TURNS:
        return PlainTextResponse("This chat is full. Please start a new chat to continue.")
    with suggest.asking(): text, row_id = logged(q, "admin", lambda asked: chain(False).invoke(asked), q.history)
    return PlainTextResponse(text, headers={"X-Question-Id": row_id or ""})

class Row(BaseModel):
    id: str = Field(max_length=60)

@app.post("/api/next")
def next_questions(row: Row, request: Request):
    """Questions to ask after this answer. Asked for once the answer is on screen, so the answer itself is not slower."""
    allow(request, "read")
    return suggest.after(*answered[row.id]) if row.id in answered else []

class Asked(BaseModel):
    asked: list[str] = Field(default=[], max_length=12)

@app.post("/api/starters")
def starters(sent: Asked, request: Request):
    """Examples for "Test the bot", and which of these questions people asked get a real answer now."""
    allow(request, "read")
    return suggest.examples(asked=[q for q in sent.asked if 5 <= len(q) <= 300])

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

@app.post("/api/resident/chat")
def resident_chat(q: Q, request: Request):
    supa.person.set(token_of(request))
    try:
        with suggest.asking(): return logged(q, "resident", lambda asked: chain(True).invoke(asked), q.history[-6:])[0]
    except chat.NothingApproved: raise Refused(503, "No approved documents can be read.")

@app.post("/api/resident/ready")
def resident_ready(q: Q, request: Request):
    """For a question in line: can it be answered without waiting? True for a call for help and for an answer that is already known. Nothing is written down."""
    supa.person.set(token_of(request))
    with suggest.asking():
        if known.danger(q.question, said_before(q.history[-6:]))["kind"]: return {"ready": True}
        if chat.is_smalltalk(q.question) or (q.history and chat.needs_rewrite(q.question)): return {"ready": False}
        return {"ready": bool(fixes.written(q.question) or fixes.on_hold(q.question) or known.answer(q.question, chat.is_tagalog(q.question)))}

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

@app.post("/api/resident/starters")
def resident_starters(request: Request):
    """Up to four example questions that the bot answered from the approved documents."""
    supa.person.set(token_of(request))
    try: return suggest.examples()["questions"]
    except Exception: return []

@app.post("/api/resident/warm")
def resident_warm():
    chain(True); return {"ready": True}


def warm():
    """Loads the model and the library right after a start, so the first person does not wait for it."""
    try: urgent.check("hello"); [chain(full) for full in (True, False)]; chat.make_retriever()("barangay certificate"); suggest.examples()
    except Exception as error: print("could not get ready early:", type(error).__name__, flush=True)

if __name__ == "__main__":
    insights.start()
    threading.Thread(target=warm, daemon=True).start()
    import uvicorn; uvicorn.run(app, host="127.0.0.1", port=8765, access_log=False)
