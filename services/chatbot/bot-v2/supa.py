"""The bot's documents in Supabase (table public.rag_v2_chunks). Keys and sign-in tokens are never printed or saved.

Reading: with the server key when this computer has it (the administrator's computer), otherwise as the signed-in person,
who may read approved sections only. Adding, approving and removing documents always need the server key."""
import contextvars
import datetime
import os
import requests
import config

# Reads share open connections: a new one for every question cost about half a second. Only for reads, as a read may safely be sent again.
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
http = requests.Session()
http.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=16, max_retries=Retry(total=2, backoff_factor=0.1, allowed_methods=None, raise_on_status=False)))

person = contextvars.ContextVar("person", default="")  # sign-in token of the request being answered


class NoAccess(Exception):
    """This computer or this sign-in cannot do what was asked."""


def _env():
    """The shared .env: the file the Services App names, or the nearest one above this folder. Real environment values win."""
    out, folder = {}, os.path.dirname(os.path.abspath(__file__))
    path = os.getenv("BOSES_BANTAY_ENV_FILE") or ""
    while not path and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
        near = os.path.join(folder, ".env")
        if os.path.isfile(near) and "BB_SUPABASE_URL" in open(near, encoding="utf-8", errors="ignore").read():
            path = near
    if path and os.path.isfile(path):
        for line in open(path, encoding="utf-8-sig"):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    names = ("BB_SUPABASE_URL", "BB_SUPABASE_ANON_KEY", "BB_SUPABASE_SERVICE_ROLE_KEY")
    return {n: os.getenv(n) or out.get(n, "") for n in names}


_e = _env()
ROOT = _e["BB_SUPABASE_URL"].rstrip("/")
URL = ROOT + "/rest/v1"
ANON, SERVER = _e["BB_SUPABASE_ANON_KEY"], _e["BB_SUPABASE_SERVICE_ROLE_KEY"]


def _server():
    if not SERVER:
        raise NoAccess("Documents cannot be changed on this computer. Please use the administrator's computer.")
    return {"apikey": SERVER, "Authorization": "Bearer " + SERVER, "Content-Type": "application/json"}


def _reader():
    if SERVER:
        return _server()
    if not person.get():
        raise NoAccess("Please sign in first.")
    return {"apikey": ANON, "Authorization": "Bearer " + person.get(), "Content-Type": "application/json"}


def search(embedding, text, k):
    r = http.post(URL + "/rpc/rag_v2_search", headers=_reader(), timeout=30,
                      json={"query_embedding": "[" + ",".join(f"{x:.6f}" for x in embedding) + "]", "query_text": text, "p_barangay": config.BARANGAY, "match_count": k})
    r.raise_for_status()
    return r.json()


def approved_pool():
    """All approved passages, read in pages because the API returns at most 1000 rows at a time."""
    out = []
    while True:
        r = http.get(URL + "/rag_v2_chunks", headers=_reader(), timeout=30, params={"select": "source,page,heading,content", "barangay": "eq." + config.BARANGAY,
                         "approval": "eq.approved", "order": "source,page,id", "limit": "1000", "offset": str(len(out))})
        r.raise_for_status()
        out += r.json()
        if len(r.json()) < 1000:
            return out


def statuses():
    """{file name: 'approved' or 'pending'}: a file counts as approved only when every visible section is. Hidden sections are left out."""
    out, seen = {}, 0
    while True:
        r = requests.get(URL + "/rag_v2_chunks", headers=_reader(), timeout=30, params={"select": "source,approval", "barangay": "eq." + config.BARANGAY,
                         "approval": "neq.hidden", "order": "id", "limit": "1000", "offset": str(seen)})
        r.raise_for_status()
        rows = r.json()
        for x in rows:
            out[x["source"]] = "pending" if x["approval"] == "pending" or out.get(x["source"]) == "pending" else "approved"
        seen += len(rows)
        if len(rows) < 1000:
            return out


def approve(name):
    """Make a document's pending sections searchable. Hidden sections stay hidden. Returns how many changed."""
    r = requests.patch(URL + "/rag_v2_chunks", headers={**_server(), "Prefer": "return=representation"}, timeout=30,
                       params={"barangay": "eq." + config.BARANGAY, "source": "eq." + name, "approval": "eq.pending", "select": "id"},
                       json={"approval": "approved", "approved_at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    r.raise_for_status()
    return len(r.json())


def replace(name, rows):
    """Store a document's sections as 'pending' (staff approve them later). A document with the same name is replaced."""
    delete(name)
    for i in range(0, len(rows), 50):
        requests.post(URL + "/rag_v2_chunks", headers=_server(), timeout=60, json=rows[i:i + 50]).raise_for_status()


def delete(name):
    requests.delete(URL + "/rag_v2_chunks", headers=_server(), timeout=30, params={"barangay": "eq." + config.BARANGAY, "source": "eq." + name}).raise_for_status()


def save_questions(rows):
    """Adds questions to the log the Web Admin page reads. Sending one twice changes nothing."""
    when = lambda ts: datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat()
    body = [{"id": r["id"], "barangay": config.BARANGAY, "asked_at": when(r["ts"]), "topic": r["topic"], "flag": r.get("flag"), "question": r.get("q"), "outcome": r["outcome"],
             "got": r.get("got"), "ms": r.get("ms"), "source": r.get("src") or "resident", "fees": r.get("fees") or None, "answer": r.get("a")} for r in rows]
    def put(part):
        answer = requests.post(URL + "/bot_questions", headers={**_server(), "Prefer": "resolution=ignore-duplicates"}, timeout=30, params={"on_conflict": "id"}, json=part)
        if answer.status_code != 400: return answer.raise_for_status()
        # The table refused a row. The others must not wait behind it.
        if len(part) == 1: return print("one question was not accepted by the database", flush=True)
        for row in part: put([row])
    for i in range(0, len(body), 200): put(body[i:i + 200])


def fixes():
    """Answers staff wrote: corrections and FAQ entries. Needs the server key, as residents may not read them. Before the table exists there are none."""
    if not SERVER: return []
    read = lambda more: http.get(URL + "/bot_fixes", headers=_server(), timeout=8, params={"select": "id,question,bad_answer,amounts,problem,status,answer,approved,history,changed_at" + more, "barangay": "eq." + config.BARANGAY,
                                     "status": "neq.right", "order": "changed_at.desc", "limit": "1000"})
    r = read(",faq_hidden")
    if r.status_code == 400: r = read("")  # the database does not have the FAQ yet
    if r.status_code == 404: return []
    r.raise_for_status()
    return r.json()


def reopen_fix(fix, history):
    requests.patch(URL + "/bot_fixes", headers=_server(), timeout=15, params={"id": "eq." + fix, "status": "eq.fixed"},
                   json={"status": "open", "history": history, "changed_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}).raise_for_status()


def delete_questions(days):
    limit = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    requests.delete(URL + "/bot_questions", headers=_server(), timeout=30, params={"asked_at": "lt." + limit.isoformat()}).raise_for_status()


def role_of(token):
    """The signed-in officer's role, checked with Supabase as that person. '' for a resident, None when the sign-in is not valid."""
    r = http.post(URL + "/rpc/bb_current_role", headers={"apikey": ANON, "Authorization": "Bearer " + token}, json={}, timeout=15)
    if r.status_code in (401, 403):
        return None
    r.raise_for_status()
    return r.json() if isinstance(r.json(), str) else ""
