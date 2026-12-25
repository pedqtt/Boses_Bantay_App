"""Barangay Bot service on http://127.0.0.1:8765 (this computer only). The Services App starts it through start.py.

/api/resident/*  questions from the mobile app, sent by the Chatbot API after it has checked the resident's sign-in
the rest         the Barangay Bot page of the Web Admin; every call needs a signed-in officer with the right role"""
import os, threading, warnings
warnings.filterwarnings("ignore")
from fastapi import FastAPI, UploadFile, File, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel
import config, chat, ingest, supa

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

chains, lock = {}, threading.Lock()
def chain(full):
    with lock:
        if full not in chains: chains[full] = chat.build(full=full)
        return chains[full]

def refresh(): chains.clear()  # a document changed: read the library again

class Q(BaseModel):
    question: str
    history: list = []


@app.get("/api/config")
def conf(): return {"max_turns": config.MAX_TURNS}

@app.post("/api/chat")
def ask(q: Q, request: Request):
    allow(request, "read")
    if len(q.history) // 2 >= config.MAX_TURNS:
        return PlainTextResponse("This chat is full. Please start a new chat to continue.")
    return PlainTextResponse(chain(False).invoke(chat.in_context(q.question, q.history)))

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
    try: count = ingest.add(path)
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


@app.post("/api/resident/chat")
def resident_chat(q: Q, request: Request):
    supa.person.set(token_of(request))
    try: return chain(True).invoke(chat.in_context(q.question, q.history[-6:]))
    except chat.NothingApproved: raise Refused(503, "No approved documents can be read.")

@app.post("/api/resident/starters")
def resident_starters(request: Request):
    """Up to four example questions, only about services that the approved documents have."""
    supa.person.set(token_of(request))
    try: return chat.starters(supa.approved_pool())
    except Exception: return []

@app.post("/api/resident/warm")
def resident_warm():
    chain(True); return {"ready": True}


if __name__ == "__main__":
    import uvicorn; uvicorn.run(app, host="127.0.0.1", port=8765, access_log=False)
