"""Question log for the Barangay Bot page. Keeps what staff need (topic, outcome, speed) and as little personal data as possible.

- Phone numbers, emails, long numbers, addresses and people's names are removed before anything is written.
- A message from somebody who may need help (urgent.py finds these) keeps NO text: only its kind and the time.
- A question about crime, death, abuse, health or a complaint keeps no text either: only its topic.
- Everything older than RETENTION_DAYS is deleted.
- Questions are saved in the database (table public.bot_questions), where only officers of the Barangay Bot page can read them.
  The file here only holds the ones still waiting to be sent (.private is not published)."""
import json, os, re, threading, time, uuid
import supa

PATH = os.getenv("INSIGHTS_FILE", os.path.join(os.path.dirname(os.path.abspath(__file__)), ".private", "questions.jsonl"))
RETENTION_DAYS = int(os.getenv("INSIGHTS_DAYS", "90"))
_lock, _sending, _new = threading.Lock(), threading.Lock(), threading.Event()

# What residents ask about. First match wins; the label is what staff see.
TOPICS = [
    ("Community tax (cedula)", r"[cs]edula|community tax|\bctc\b"),
    ("Barangay clearance", r"clearance"),
    ("Barangay certificate", r"certificat|certification|indigency|residency|katibayan|patunay"),
    ("Business permit", r"business|negosyo|tindahan|permit"),
    ("Complaints and blotter", r"complain|reklamo|blotter|\b(?:ka|nag-?|mag-?)?away\b|alitan|mediation|\blupon|\bnois[ey]|ingay"),
    ("Garbage and cleanliness", r"garbage|basura|\bwaste|kalinisan|(?:trash|waste) collection"),
    ("Facility rental", r"\brent(?:al|als|ing|ed)?\b|\breserv|\b(?:mag-?|pag-?|i)?(?:upa|renta|arkila)(?:han)?\b|\b(?:covered|basketball) court|function hall"),
    ("Health and medical", r"\bmedical|\bhealth|\bclinic|\bgamot|\bdoctor|\bbakuna|\bvaccin"),
    ("Officials and office hours", r"captain|kapitan|kagawad|secretary|treasurer|office hours|\bbukas\b|\bopen\b|schedule|\boras\b"),
    ("Fees and payments", r"how much|magkano|\bfees?\b|bayad|\bpayments?\b|\bcosts?\b"),
    ("Senior, PWD, solo parent", r"senior|pwd|solo parent|disab"),
    ("Scholarship and jobs", r"scholar|trabaho|job|employment|livelihood"),
]
# Questions with these words never keep their text, also when nobody is in danger. urgent.py decides who needs help.
SENSITIVE = [
    ("Emergency", r"emergency|sunog|fire\b|nasusunog|ambulance|saklolo|tulong!|nalulunod|aksidente|\baccident|\bpatay\b|namatay|pinatay|\bbaril|binaril|sinaksak|stabbed|\bshot\b|holdap|hold-?up|nakawan|magnanakaw|\bhelp me\b"),
    ("VAWC / abuse", r"vawc|abus|binubugbog|bugbog|pinapalo|sinasaktan|sinaktan|pambubugbog|\brap(?:e|ed|ist)\b|ginahasa|harass|molest|domestic violence|karahasan|asawa ko.*(?:sinasaktan|sinaktan)|child abuse"),
    ("Health case", r"\bhiv\b|\baids\b|\btb\b|tuberculosis|covid|buntis|pregnan|\bmental|depress|suicid|magpakamatay|\bdrugs?\b|droga|shabu"),
]
_SENS = [(n, re.compile(p, re.I)) for n, p in SENSITIVE]
_TOP = [(n, re.compile(p, re.I)) for n, p in TOPICS]
_SCRUB = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"(?:\+?63|0)\s?9\d{2}[\s-]?\d{3}[\s-]?\d{4}|\b\d{3,4}[\s-]\d{3,4}[\s-]?\d{3,4}\b"), "[phone]"),
    (re.compile(r"\b\d[\d\s-]{6,}\d\b"), "[number]"),
    (re.compile(r"\b(?:blk|block|lot|purok|zone|phase|street|kalye|sitio)\b\.?\s*#?\s*\w+(?:\s+\w+){0,2}|\bst\.\s*\w+", re.I), "[address]"),
    (re.compile(r"\b(?:ako si|ako po si|my name is|name ko ay|ako po ay si|i am|i'm|ako ay|si)\s+([A-ZÑ][\wñ.]+(?:\s+[A-ZÑ][\wñ.]+){0,3})"), r"[name]"),
    (re.compile(r"\b(?:Mr|Mrs|Ms|Mang|Aling|Ate|Kuya|Tita|Tito|Sir|Ma'am|Engr|Dr|Atty)\.?\s+[A-ZÑ][\wñ]+(?:\s+[A-ZÑ][\wñ]+)?"), "[name]"),
]


def _clean(text):
    for pattern, repl in _SCRUB:
        text = pattern.sub(repl, text)
    return re.sub(r"\s+", " ", text).strip()


def scrub(text):
    return _clean(text)[:300]


def scrub_answer(text):
    """The full answer, with its lines, so staff can compare every step with the document. The table takes up to 8000 characters."""
    return re.sub(r"\n{3,}", "\n\n", "\n".join(_clean(line) for line in text.split("\n"))).strip()[:8000]


_AMOUNT = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_FEE = re.compile(r"(?:₱\s?|\b(?i:php)\.?\s?|\bP)" + _AMOUNT + r"|\b" + _AMOUNT + r"\s?(?i:pesos?|piso)\b")


def fees_in(text):
    """Every amount of money in the text, however it is written, from the lowest: ["₱50.00", "₱1,200"]."""
    found = {}
    for match in _FEE.finditer(text):
        amount = match[1] or match[2]; value = float(amount.replace(",", ""))
        if len(amount) > len(found.get(value, "")): found[value] = amount
    return ["₱" + found[value] for value in sorted(found)][:12]


_GENERIC = re.compile(r"\b(?:how|paano|pano|magkano|ano|what|where|saan|when|kailan|requirements?|kailangan|fee|bayad|puwede|pwede|can|do i|need)\b", re.I)
_STORY = re.compile(r"\b(?:kahapon|kagabi|yesterday|last night|ginawa|ginawan|nagawa|ng kapitbahay|kapitbahay|neighbou?r|boyfriend|girlfriend|asawa|mister|misis|anak ko|pinsan|kamag-anak|nangyari|happened|nakita ko|sinabi)\b", re.I)
_KNOWN = set("I Ako Ang Ano Anong Paano Pano Saan Kailan Magkano Bakit Sino Ilan Pwede Puwede Can Do Does How What Where When Why Who Is Are Barangay Hall Punong Kagawad Secretary Treasurer SK PWD VAWC Lupon Tagapamayapa Tagalog English OK Clearance Certificate Certification Permit Indigency Residency Business Community Tax Cedula Council Court Health Center Senior Citizen ID Solo Parent Fee Fees".split())


def keeps_text(question):
    """Only a plain, general question is kept as text. A complaint story, or anything that may hold a name, keeps the topic only."""
    if _STORY.search(question) or len(question.split()) > 25: return False
    if topic_of(question) == "Complaints and blotter" and not _GENERIC.search(question): return False
    words = re.findall(r"[A-Za-zÑñ'.]+", question)
    for i, w in enumerate(words):  # a capital letter in the middle of the sentence may be somebody's name
        if i and w[0].isupper() and w not in _KNOWN and w.upper() != w and not words[i - 1].endswith("."): return False
    return not re.search(r"\[(?:name|address|number|phone|email|private)\]", scrub(question))


def is_private(question): return any(pattern.search(question) for _, pattern in _SENS)


def topic_of(question):
    for name, pattern in _TOP:
        if pattern.search(question): return name
    return "Other"


_OFF_TOPIC = re.compile(r"can only (?:help|assist|answer)|(?:makakatulong|makatulong|makakasagot)\b[^.]{0,40}\blamang|(?:lamang|lang) (?:po )?(?:ako|akong)\b[^.]{0,20}\b(?:makaka|tumulong|sumagot)", re.I)


def outcome_of(question, text, smalltalk):
    """answered / not_in_documents / failed / smalltalk, from what the bot wrote (no extra model call). text None: no answer could be made."""
    if smalltalk: return "smalltalk"
    if text is None: return "failed"
    if _OFF_TOPIC.search(text): return "smalltalk"  # not about the barangay, so no document is missing
    if any(text.strip() == s for s in (config_fallbacks())): return "failed"
    if re.search(r"(?:^|\n)(?:Source|Pinagmulan):", text, re.I) or "I can help with" in text or "Mga puwede kong ipaliwanag" in text: return "answered"
    return "not_in_documents"


def config_fallbacks():
    import answer
    return list(answer.FALLBACK.values())


def record(question, text, ms, source, smalltalk=False, typed="", held=False, flag=None, private=False):
    """question: made complete from the chat, so "how much is that?" is logged under its topic. typed: the person's own words.
    Writes one line and returns its id. Never raises: a logging problem must not stop an answer."""
    try:
        private = private or is_private(typed) or is_private(question)
        outcome = "held" if held else outcome_of(question, text, smalltalk)
        row = {"id": uuid.uuid4().hex[:12], "ts": int(time.time()), "topic": "Sensitive" if flag else topic_of(question), "flag": flag,
               "q": scrub(question) if not flag and not private and keeps_text(question) and keeps_text(typed) else None, "outcome": "urgent" if flag else outcome, "got": outcome, "ms": int(ms), "src": source}
        if outcome in ("answered", "not_in_documents") and not flag:
            if outcome == "answered": row["fees"] = fees_in(text)
            # An answer to a private question is kept only when it gives a fee, as staff must check those.
            row["a"] = scrub_answer(text) if row["q"] or row.get("fees") else None
        with _lock:
            os.makedirs(os.path.dirname(PATH), exist_ok=True)
            with open(PATH, "a", encoding="utf-8") as f: f.write(json.dumps(row, ensure_ascii=False) + "\n")
        _new.set()
        return row["id"]
    except Exception as error:
        print("insights failed:", type(error).__name__, flush=True)
        return None


def _read():
    if not os.path.isfile(PATH): return []
    cutoff, rows = time.time() - RETENTION_DAYS * 86400, []
    with open(PATH, encoding="utf-8") as f:
        for line in f:
            try: r = json.loads(line)
            except ValueError: continue
            if r.get("ts", 0) >= cutoff: rows.append(r)
    return rows


def _write(rows):
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows: f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, PATH)


def rate(row_id, value, reason=None):
    """Marks the logged question, which is still waiting here or already in the database. No name goes with it."""
    with _sending:  # so it is not sent between the two
        with _lock:
            rows = _read(); own = [r for r in rows if r["id"] == row_id and r.get("src") in (None, "resident")]
            if own:
                for r in own: r.update(fb=value, why=reason)
                _write(rows)
        if not own: supa.rate_question(row_id, value, reason)


def prune():
    with _lock:
        if os.path.isfile(PATH): _write(_read())


def send():
    """Moves the waiting questions to the database. They stay in the file when the database cannot be reached."""
    with _sending:
        with _lock: rows = _read()
        if not rows: return 0
        supa.save_questions(rows)
        done = {r["id"] for r in rows}
        with _lock: _write([r for r in _read() if r["id"] not in done])
        return len(rows)


def keep_sending(wait=60):
    """Runs beside the bot: sends each new question at once, tries again every minute when the internet is down, and deletes old ones daily."""
    cleaned = 0
    while True:
        _new.wait(wait); _new.clear()
        try:
            send()
            if time.time() - cleaned > 86400: supa.delete_questions(RETENTION_DAYS); cleaned = time.time()
        except supa.NoAccess: return  # only the administrator's computer may write to the database
        except Exception as error: print("questions wait for the database:", type(error).__name__, flush=True)


def start():
    prune(); _new.set()
    threading.Thread(target=keep_sending, daemon=True).start()
