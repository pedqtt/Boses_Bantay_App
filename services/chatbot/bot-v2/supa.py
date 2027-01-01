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


def trial_rows(name, version):
    """What the bot would search if this version of the document were in use: the other documents as now. Needs the server key."""
    base = {"barangay": "eq." + config.BARANGAY, "select": "source,page,heading,content,version,embedding", "order": "source,page,id", "limit": "1000"}
    out = []
    for more in ({"approval": "eq.approved", "source": "neq." + name}, {"source": "eq." + name, "version": "eq." + str(version), "approval": "neq.hidden"}):
        offset = 0
        while True:
            r = http.get(URL + "/rag_v2_chunks", headers=_server(), timeout=30, params={**base, **more, "offset": str(offset)})
            r.raise_for_status()
            out += r.json(); offset += len(r.json())
            if len(r.json()) < 1000: break
    return out


def approved_pool():
    """All approved passages, read in pages because the API returns at most 1000 rows at a time."""
    out, columns = [], "source,page,heading,content,version"
    while True:
        r = http.get(URL + "/rag_v2_chunks", headers=_reader(), timeout=30, params={"select": columns, "barangay": "eq." + config.BARANGAY,
                         "approval": "eq.approved", "order": "source,page,id", "limit": "1000", "offset": str(len(out))})
        if r.status_code == 400 and columns.endswith(",version"):  # a database without versions yet
            columns = columns.removesuffix(",version")
            continue
        r.raise_for_status()
        out += r.json()
        if len(r.json()) < 1000:
            return out


def statuses():
    """{file name: 'approved' or 'pending'}. 'approved': one version of it is in use. Parts that are hidden or of an old version do not count."""
    out, seen = {}, 0
    while True:
        r = http.get(URL + "/rag_v2_chunks", headers=_reader(), timeout=30, params={"select": "source,approval", "barangay": "eq." + config.BARANGAY,
                         "approval": "in.(pending,approved)", "order": "id", "limit": "1000", "offset": str(seen)})
        r.raise_for_status()
        rows = r.json()
        for x in rows:
            out[x["source"]] = "approved" if x["approval"] == "approved" or out.get(x["source"]) == "approved" else "pending"
        seen += len(rows)
        if len(rows) < 1000:
            return out


def _newest(name, more):
    """The highest version number of a document, or 0."""
    r = http.get(URL + "/rag_v2_chunks", headers=_server(), timeout=30,
                     params={"barangay": "eq." + config.BARANGAY, "source": "eq." + name, "select": "version", "order": "version.desc", "limit": "1", **more})
    r.raise_for_status()
    return r.json()[0]["version"] if r.json() else 0


def use(name, version, by=None):
    """Puts one version of a document in use; the others are kept but never searched. Returns how many parts are now in use."""
    r = requests.post(URL + "/rpc/rag_v2_use", headers=_server(), timeout=30,
                      json={"p_barangay": config.BARANGAY, "p_source": name, "p_version": version, "p_by": by})
    r.raise_for_status()
    return r.json()


def approve(name):
    """Puts the version that waits for approval in use. Returns how many parts changed."""
    version = _newest(name, {"approval": "eq.pending"})
    return use(name, version) if version else 0


def stop(name):
    """Takes a document out of use. Its versions are kept, so it can be turned back on. Returns how many parts changed."""
    r = requests.patch(URL + "/rag_v2_chunks", headers={**_server(), "Prefer": "return=representation"}, timeout=30,
                       params={"barangay": "eq." + config.BARANGAY, "source": "eq." + name, "approval": "eq.approved", "select": "id"}, json={"approval": "old"})
    r.raise_for_status()
    return len(r.json())


def replace(name, rows):
    """Stores a document's sections as a new version that waits for approval. The version in use stays in use until then."""
    version = _newest(name, {"approval": "neq.pending"}) + 1  # fails before anything is removed when the database has no versions
    requests.delete(URL + "/rag_v2_chunks", headers=_server(), timeout=30,
                    params={"barangay": "eq." + config.BARANGAY, "source": "eq." + name, "approval": "eq.pending"}).raise_for_status()  # only one waits at a time
    for i in range(0, len(rows), 50):
        requests.post(URL + "/rag_v2_chunks", headers=_server(), timeout=60, json=[{**row, "version": version} for row in rows[i:i + 50]]).raise_for_status()


def delete(name):
    requests.delete(URL + "/rag_v2_chunks", headers=_server(), timeout=30, params={"barangay": "eq." + config.BARANGAY, "source": "eq." + name}).raise_for_status()


def save_questions(rows):
    """Adds questions to the log the Web Admin page reads. Sending one twice changes nothing."""
    when = lambda ts: datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat()
    body = [{"id": r["id"], "barangay": config.BARANGAY, "asked_at": when(r["ts"]), "topic": r["topic"], "flag": r.get("flag"), "question": r.get("q"), "outcome": r["outcome"],
             "got": r.get("got"), "ms": r.get("ms"), "source": r.get("src") or "resident", "fees": r.get("fees") or None, "answer": r.get("a"), "feedback": r.get("fb")} for r in rows]
    if any(r.get("why") for r in rows):  # every row of one request needs the same columns
        for row, r in zip(body, rows): row["reason"] = r.get("why")
    def put(part):
        answer = requests.post(URL + "/bot_questions", headers={**_server(), "Prefer": "resolution=ignore-duplicates"}, timeout=30, params={"on_conflict": "id"}, json=part)
        if answer.status_code != 400: return answer.raise_for_status()
        if "reason" in part[0]:  # a database without the reason column yet
            return put([{k: v for k, v in row.items() if k != "reason"} for row in part])
        # The table refused a row. The others must not wait behind it.
        if len(part) == 1: return print("one question was not accepted by the database", flush=True)
        for row in part: put([row])
    for i in range(0, len(body), 200): put(body[i:i + 200])


def fixes():
    """Answers staff wrote: corrections and FAQ entries. Needs the server key, as residents may not read them. Before the table exists there are none."""
    if not SERVER: return []
    read = lambda more: http.get(URL + "/bot_fixes", headers=_server(), timeout=8, params={"select": "id,question,bad_answer,amounts,problem,status,answer,approved,history,changed_at" + more, "barangay": "eq." + config.BARANGAY,
                                     "status": "neq.right", "order": "changed_at.desc", "limit": "1000"})
    r = read(",faq_hidden,faq_doc,checked_at")
    if r.status_code == 400: r = read("")  # the database does not have the FAQ yet
    if r.status_code == 404: return []
    r.raise_for_status()
    return r.json()


def topic_rows():
    """The logged questions and the approved document parts, for grouping what residents ask."""
    base = {"barangay": "eq." + config.BARANGAY}
    def get(table, params):
        r = http.get(URL + "/" + table, headers=_server(), timeout=20, params={**base, **params})
        r.raise_for_status()
        return r.json()
    return (get("bot_questions", {"select": "question,outcome,asked_at,feedback,checked_at,source,answer", "question": "not.is.null", "order": "asked_at.desc", "limit": "1000"}),
            get("rag_v2_chunks", {"select": "source,heading,content", "approval": "eq.approved", "order": "id", "limit": "1000"}))


def document_times():
    """{file name: when it was last added or approved}, for the answers staff based on a document."""
    out, seen = {}, 0
    while True:
        r = http.get(URL + "/rag_v2_chunks", headers=_server(), timeout=8, params={"select": "source,created_at,approved_at", "barangay": "eq." + config.BARANGAY,
                     "approval": "eq.approved", "order": "id", "limit": "1000", "offset": str(seen)})
        r.raise_for_status()
        rows = r.json()
        for x in rows:
            for when in (x["created_at"], x["approved_at"]):
                if when: out[x["source"]] = max(out.get(x["source"], when), when)  # the database writes them all the same way
        seen += len(rows)
        if len(rows) < 1000:
            return out


def ranks():
    """The documents staff ranked for the opening screen, first place first. Before the table exists there are none."""
    r = http.get(URL + "/bot_doc_rank", headers=_reader(), timeout=8, params={"barangay": "eq." + config.BARANGAY, "select": "source", "order": "place"})
    if r.status_code == 404: return []
    r.raise_for_status()
    return [x["source"] for x in r.json()]


def rate_question(row_id, value, reason=None):
    """A resident's Like or Dislike on the answer they got, or taking it back. Only answers residents got."""
    put = lambda body: requests.patch(URL + "/bot_questions", headers=_server(), timeout=15, json=body,
                                      params={"id": "eq." + row_id, "barangay": "eq." + config.BARANGAY, "source": "eq.resident"})
    answer = put({"feedback": value, "reason": reason})  # no reason clears an earlier one
    if answer.status_code == 400: answer = put({"feedback": value})  # a database without the reason column yet
    answer.raise_for_status()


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


# ---- Updates of single document lines (updates.py). Their history is a table only the bot writes to, and nothing changes or removes its rows.

def who(token):
    """(id, name) of the signed-in officer, for the history."""
    r = http.get(ROOT + "/auth/v1/user", timeout=15, headers={"apikey": ANON, "Authorization": "Bearer " + token})
    r.raise_for_status()
    uid = r.json()["id"]
    found = http.get(URL + "/users", headers=_server(), timeout=15, params={"id": "eq." + uid, "select": "first_name,last_name"})
    person = found.json()[0] if found.ok and found.json() else {}
    return uid, " ".join(x for x in (person.get("first_name"), person.get("last_name")) if x) or "Staff"


def events():
    """The history of updates, oldest first. None while the database does not have the table."""
    r = http.get(URL + "/bot_updates", headers=_server(), timeout=20, params={"barangay": "eq." + config.BARANGAY, "select": "*", "order": "id", "limit": "1000"})
    if r.status_code == 404: return None
    r.raise_for_status()
    return r.json()


def add_event(update_id, action, by, data):
    requests.post(URL + "/bot_updates", headers=_server(), timeout=20,
                  json={"barangay": config.BARANGAY, "update_id": update_id, "action": action, "by_id": by[0], "by_name": by[1], "data": data}).raise_for_status()


def in_use(name):
    """The parts of the version of a document that residents are answered from, with their search numbers."""
    out = []
    while True:
        r = http.get(URL + "/rag_v2_chunks", headers=_server(), timeout=30, params={"barangay": "eq." + config.BARANGAY, "source": "eq." + name, "approval": "eq.approved",
                         "select": "barangay,source,page,heading,content,embedding,is_sample,version", "order": "page,id", "limit": "1000", "offset": str(len(out))})
        r.raise_for_status()
        out += r.json()
        if len(r.json()) < 1000: return out


def versions(name):
    """The parts of every version of a document that was in use: version, state, text, and when it was last put in use."""
    out = []
    while True:
        r = http.get(URL + "/rag_v2_chunks", headers=_server(), timeout=30, params={"barangay": "eq." + config.BARANGAY, "source": "eq." + name, "approval": "in.(approved,old)",
                     "select": "version,approval,content,approved_at", "order": "version.desc,id", "limit": "1000", "offset": str(len(out))})
        r.raise_for_status()
        out += r.json()
        if len(r.json()) < 1000: return out


def add_version(name, rows):
    """Stores the rows as a new version that is not in use yet, and returns its number. A file that waits for approval is left alone."""
    version = _newest(name, {}) + 1
    for i in range(0, len(rows), 50):
        requests.post(URL + "/rag_v2_chunks", headers=_server(), timeout=60, json=[{**row, "version": version, "approval": "old"} for row in rows[i:i + 50]]).raise_for_status()
    return version
