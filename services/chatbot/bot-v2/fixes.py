"""Answers that staff wrote or marked wrong (table public.bot_fixes, worked on in the Barangay Bot page).

- While one is being fixed, residents who ask the same thing are sent to the Barangay Hall, so the wrong answer is not repeated.
- When staff wrote the right answer and it was approved, residents get that answer.
- An entry of the FAQ section is a row too (problem "faq"). It is used before the documents, unless it is hidden or not approved yet.
- When the document behind an answer was changed or removed, the answer is not used until staff check it. Same rule as the page.
- When one was closed and the bot makes the same mistake again, it is opened again.
Which questions are "the same" is decided by plain rules, not by the model: same subject and same thing asked. When unsure, it is not the same."""
import config, messages
import datetime, re, threading, time
import chat, insights, supa

# What a question asks for. First match wins.
_KINDS = [(name, re.compile(pattern, re.I)) for name, pattern in [
    ("penalty", r"penalt|multa|\bfine[sd]?\b|\blate\b|\bhuli\b"),
    ("who may", r"\bwho (?:can|may)\b|sino.*\b(?:pwede|puwede|maaari)|\bfree\b|libre|exempt|\bdiscount|eligib|qualif|kwalipikado"),
    ("how long", r"how long|how many (?:days|hours|minutes)|gaano (?:ka)?tagal|ilang (?:araw|oras|minuto)|\bvalid(?:ity)?\b"),
    ("fee", r"how much|magkano|\bfees?\b|\bbayad\b|bayarin|\bprice|presyo|\bcosts?\b|\brates?\b"),
    ("when", r"\bwhen\b|\bkailan\b|what (?:day|time)|anong (?:araw|oras)|schedule|iskedyul"),
    ("where", r"\bwhere\b|\bsaan\b|\bnasaan\b"), ("who", r"\bwho\b|\bsino\b"),
    ("how", r"\bhow (?:do|to|can)\b|\bpaa?no\b|kumuha|makakuha|\bneed(?:ed)?\b|requirements?|kailangan|\bapply\b|mag-?apply|dadalhin")]]
# Words that say what is asked, not about what. They are left out when two subjects are compared.
_ASKING = set("""fee fees price cost costs rate rates bayad bayarin presyo pay need needed get apply applying requirement requirements kumuha makakuha kuha pagkuha makuha mag-apply
gaano katagal araw anong oras multa penalty penalties fine kung dito
collected collection collect collects kinokolekta koleksyon koleksiyon pagkolekta day days time free libre schedule iskedyul long take takes tagal katagal po opo ba an of for to the a in on at our your my
current ngayon now please pls paki per each isang one process proseso step steps processing dadalhin bring kailangan document documents""".split())
_SAME = [(re.compile(pattern, re.I), word) for pattern, word in [
    (r"\b[cs]edula\b|\bctc\b|\bcommunity tax(?: certificate)?\b", "cedula"), (r"\bbasura\b|\btrash\b|\bwaste\b", "garbage"), (r"\bbrgy\b", "barangay"),
    (r"\bcertification\b|\bsertipiko\b", "certificate"), (r"\bnegosyo\b", "business"), (r"\b(?:indigent|indigency)\b", "indigency"),
    (r"\b(?:mag|pag)?-?(?:renta|upa|arkila)(?:han)?\b|\brental\b|\breserve\b|\breservation\b|\bmag-?reserve\b", "rent"), (r"\b(?:kapitan|captain|punong barangay)\b", "captain")]]


def kind(question):
    return next((name for name, pattern in _KINDS if pattern.search(question)), "")


# "non-resident", "not free", "hindi residente": the opposite question, although the short word is not kept as a word. Same rule as the page.
_NEGATED = re.compile(r"(?:\b(?:not|hindi|di|without|walang|wala|cannot)\b[\s-]*|\bnon[\s-]*|n't\s+)(?:(?:ba|po|pa|na|ako|siya|sila|kami|tayo|ka|ng|a|an|the|be|to)\b\s*)*([a-zñ]{4,})")


def subject(question):
    negated = set()
    def keep(found):
        negated.add("not:" + found[1].rstrip("s"))
        return f" {found[1]} "
    text = _NEGATED.sub(keep, question.lower())
    for pattern, word in _SAME: text = pattern.sub(word, text)
    return frozenset(word for word in chat._tokens(text) if word not in _ASKING) | negated


def same(a, b):
    """Would one answer be right for both questions?"""
    plain = lambda q: re.sub(r"\W+", " ", q.lower()).strip()
    if plain(a) == plain(b): return True
    return kind(a) != "" and kind(a) == kind(b) and bool(subject(a)) and subject(a) == subject(b)


HELD = messages.HELD
SOURCE = "Source: Barangay staff"  # always "Source:", as the Chatbot API takes that line off for the app
_lock, _seen = threading.Lock(), {"at": 0.0, "rows": [], "times": None}  # times: None until the library was read


def current(wait=15):
    """All fixes, read again every few seconds. When the database cannot be reached, the last ones read stay in force."""
    with _lock:
        if time.time() - _seen["at"] > wait:
            _seen["at"] = time.time()
            try:
                rows = supa.fixes()
                if any(f["approved"] and f["answer"] and documents(f) for f in rows):
                    try: _seen["times"] = supa.document_times()
                    except Exception as error: print("document dates could not be read:", type(error).__name__, flush=True)  # the last ones read stay in force
                _seen["rows"] = marked(rows, _seen["times"])
            except Exception as error: print("fixes could not be read:", type(error).__name__, flush=True)
        return _seen["rows"]


def documents(fix):
    """The documents an answer rests on: the one chosen in the FAQ, else those the wrong answer named. None once staff published it without one."""
    if fix.get("faq_doc"): return [fix["faq_doc"]]
    if fix.get("checked_at"): return []
    lines = re.findall(r"(?:^|\n)(?:Source|Pinagmulan): ([^\n]*)", fix.get("bad_answer") or "")
    return [name.strip() for line in lines for name in re.findall(r"[^,;]+?\.(?:pdf|txt|md)\b", line, re.I)]


def outdated(fix, times):
    """Was a document behind this answer changed or removed after staff last approved or checked it? times: {name: last change}."""
    if times is None or not (fix["approved"] and fix["answer"]): return False  # not read yet, so nothing is known
    return any(name not in times or _ms(times[name]) > checked_at(fix) for name in documents(fix))


def checked_at(fix):
    seen = [_ms(note["at"]) for note in fix["history"] or [] if "approved" in str(note.get("did")).lower()]
    if fix.get("checked_at"): seen.append(_ms(fix["checked_at"]))
    return max(seen) if seen else _ms(fix["changed_at"]) if fix.get("changed_at") else 0


_COMMON = {"barangay", "resident", "residents", "shall", "whereas", "section", "article", "hall", "amount", "with", "from", "this", "that", "will", "must", "each", "every", "your", "have", "been", "they", "their", "pesos", "para", "lang", "kung", "mula", "hindi"}


def _plain(text): return {w for w in re.findall(r"[a-zñ]{4,}", text.lower())}
def _numbers(text): return {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text) if n.strip(",")}


def touches(change, fix):
    """Could this changed line matter to this answer? Yes unless they clearly have nothing to do with each other, so a doubtful answer is always checked again."""
    old, new, text = change["old"], change["new"], f"{fix['question']} {fix['answer']}"
    if same(change["question"], fix["question"]) or (_numbers(old) | _numbers(new)) & _numbers(text): return True
    if (_plain(old) | _plain(new) | _plain(change["question"])) & _plain(text) - _COMMON: return True
    return chat.is_tagalog(fix["answer"]) and _plain(old) != _plain(new)  # its words are not those of the line, so they cannot tell


def only_lines(fix, name, updates, versions):
    """Was the document changed since this answer was checked only by single lines that have nothing to do with it?"""
    put, now = {}, None  # when each version was last put in use
    for part in versions:
        put[part["version"]] = max(put.get(part["version"], 0), _ms(part["approved_at"]) if part.get("approved_at") else 0)
        if part["approval"] == "approved": now = part["version"]
    since = checked_at(fix)
    while now is not None and put.get(now, 0) > since:
        change = next((u["data"] for u in updates if u["data"].get("name") == name and u["data"].get("version_to") == now and any(s["action"] == "approved" and _ms(s["at"]) > since for s in u["steps"])), None)
        if not change or touches(change, fix) or change["version_from"] >= now: return False
        now = change["version_from"]
    return now is not None and bool(put.get(now))


_versions = {}
def marked(rows, times):
    """Each answer with stale: its document changed in a way that may matter, so it is not used. kept: it changed only in lines about something else."""
    out, updates = [], None
    for fix in rows:
        stale = outdated(fix, times); kept = False
        if stale:
            try:
                import updates as lines
                if updates is None: updates = lines.listed(supa.events() or [])
                late = [name for name in documents(fix) if name not in times or _ms(times[name]) > checked_at(fix)]
                for name in late:
                    if name in times and _versions.get(name, ("",))[0] != times[name]: _versions[name] = (times[name], supa.versions(name))  # read again only after it changed
                kept = all(name in times and only_lines(fix, name, updates, _versions[name][1]) for name in late)
            except Exception as error: print("line changes could not be compared:", type(error).__name__, flush=True)  # then it is checked again, as before
        out.append(dict(fix, stale=stale and not kept, kept=kept))
    return out


def written(question):
    """The approved answer staff wrote for this question, or None."""
    plain = lambda q: re.sub(r"\W+", " ", q.lower()).strip()
    # A hidden FAQ entry is not used. A hidden correction is, as without it the bot would give the wrong answer again.
    found = [f for f in current() if f["approved"] and f["answer"] and not f.get("stale") and f["status"] != "right" and not (f["problem"] == "faq" and (f.get("faq_hidden") or not config.PUBLISHED_ANSWERS)) and same(f["question"], question)]
    # Each language has its own FAQ entry: the asker's first. A Tagalog entry is not for an English question; the documents answer that.
    tagalog = chat.is_tagalog(question)
    found = sorted((f for f in found if tagalog or f["problem"] != "faq" or not chat.is_tagalog(f["question"])), key=lambda f: chat.is_tagalog(f["question"]) is not tagalog)
    return next((f["answer"] for f in found if plain(f["question"]) == plain(question)), found[0]["answer"] if found else None)  # the question in the same words first


def _values(amounts):
    """₱50 and ₱50.00 are the same amount."""
    return {float(re.sub(r"[^\d.]", "", amount)) for amount in amounts or []}


def instead(question, text):
    """A corrected fee is also wrong in the answer to "how do I get it", as the document may still have the old amount.
    When this answer gives an amount that staff replaced, about the same subject, the corrected answer is given in its place."""
    given = _values(insights.fees_in(text))
    for f in current():
        if not (f["approved"] and f["answer"] and not f.get("stale") and f["problem"] == "fee" and f["status"] != "right"): continue
        wrong = _values(f["amounts"]) - _values(insights.fees_in(f["answer"]))
        if given & wrong and subject(question) and subject(question) == subject(f["question"]): return f["answer"]
    return None


def on_hold(question):
    return any(f["status"] == "open" and same(f["question"], question) for f in current())


def repeats(question, text):
    """Does this new answer make a mistake staff already marked? A closed fix is opened again, so staff see it came back."""
    said, amounts = insights.scrub_answer(text), _values(insights.fees_in(text))
    for f in current():
        if f["status"] == "right" or not f["bad_answer"]: continue
        # "The documents do not mention this" may be the reply to many questions, so it counts only for the same question.
        copy = said == f["bad_answer"] and (insights.outcome_of(question, f["bad_answer"], False) == "answered" or same(f["question"], question))
        # A wrong fee is also wrong in the answer to "how do I get it", so it is held for the whole subject while it is open.
        fee = f["status"] == "open" and f["problem"] == "fee" and bool(amounts & _values(f["amounts"])) and bool(subject(question)) and subject(question) == subject(f["question"])
        if not copy and not fee: continue
        if f["status"] == "fixed":
            try:
                note = {"at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "who": "Barangay Bot", "did": "Gave the same wrong answer again"}
                supa.reopen_fix(f["id"], f["history"] + [note]); f["status"] = "open"
            except Exception as error: print("a fix could not be opened again:", type(error).__name__, flush=True)
        return True
    return False


def _ms(text): return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000


def _since(fix):
    """When the right information was in place: the approval of the written answer, or the closing of the fix."""
    if fix["approved"] and fix["answer"]:
        done = [note["at"] for note in fix["history"] or [] if "approved" in str(note.get("did")).lower()]
        if done: return _ms(done[-1])
    return _ms(fix["changed_at"])


def corrections(answers):
    """For answers with a fee that a phone received earlier: which ones did staff mark wrong since? Nothing about the phone or the person is saved.
    state: corrected (text has the right answer), checking (staff are working on it) or changed (ask again, the documents were corrected)."""
    found, rank = [], {"corrected": 0, "checking": 1, "changed": 2}
    for index, was in enumerate(answers):
        states = []
        for f in current():
            if f["problem"] == "faq": continue  # nobody said the earlier answer was wrong
            wrong_fee = f["problem"] == "fee" and f["amounts"]
            if wrong_fee and not _values(was["fees"]) & _values(f["amounts"]): continue  # another amount was given, so this mistake was not in it
            if not same(f["question"], was["question"]) and not (wrong_fee and subject(was["question"]) and subject(was["question"]) == subject(f["question"])): continue
            ready = bool(f["approved"] and f["answer"] and not f.get("stale"))
            if (ready or f["status"] == "fixed") and was["at"] >= _since(f): continue  # it was given after the correction
            states.append(("corrected", f["answer"]) if ready else ("checking", None) if f["status"] == "open" else ("changed", None))
        if states:
            state, text = min(states, key=lambda item: rank[item[0]])
            found.append({"index": index, "state": state, "text": text})
    return found
