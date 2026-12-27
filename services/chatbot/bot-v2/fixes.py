"""Answers that staff wrote or marked wrong (table public.bot_fixes, worked on in the Barangay Bot page).

- While one is being fixed, residents who ask the same thing are sent to the Barangay Hall, so the wrong answer is not repeated.
- When staff wrote the right answer and it was approved, residents get that answer.
- An entry of the FAQ section is a row too (problem "faq"). It is used before the documents, unless it is hidden or not approved yet.
- When one was closed and the bot makes the same mistake again, it is opened again.
Which questions are "the same" is decided by plain rules, not by the model: same subject and same thing asked. When unsure, it is not the same."""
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


def subject(question):
    text = question.lower()
    for pattern, word in _SAME: text = pattern.sub(word, text)
    return frozenset(word for word in chat._tokens(text) if word not in _ASKING)


def same(a, b):
    """Would one answer be right for both questions?"""
    plain = lambda q: re.sub(r"\W+", " ", q.lower()).strip()
    if plain(a) == plain(b): return True
    return kind(a) != "" and kind(a) == kind(b) and bool(subject(a)) and subject(a) == subject(b)


HELD = {"en": "The barangay is checking this information right now. For the correct details, please ask at the Barangay Hall.",
        "tl": "Tinitingnan pa po ng barangay ang impormasyong ito. Para sa tamang detalye, magtanong po sa Barangay Hall."}
SOURCE = "Source: Barangay staff"  # always "Source:", as the Chatbot API takes that line off for the app
_lock, _seen = threading.Lock(), {"at": 0.0, "rows": []}


def current(wait=15):
    """All fixes, read again every few seconds. When the database cannot be reached, the last ones read stay in force."""
    with _lock:
        if time.time() - _seen["at"] > wait:
            _seen["at"] = time.time()
            try: _seen["rows"] = supa.fixes()
            except Exception as error: print("fixes could not be read:", type(error).__name__, flush=True)
        return _seen["rows"]


def written(question):
    """The approved answer staff wrote for this question, or None."""
    plain = lambda q: re.sub(r"\W+", " ", q.lower()).strip()
    # A hidden FAQ entry is not used. A hidden correction is, as without it the bot would give the wrong answer again.
    found = [f for f in current() if f["approved"] and f["answer"] and f["status"] != "right" and not (f["problem"] == "faq" and f.get("faq_hidden")) and same(f["question"], question)]
    return next((f["answer"] for f in found if plain(f["question"]) == plain(question)), found[0]["answer"] if found else None)  # the question in the same words first


def _values(amounts):
    """₱50 and ₱50.00 are the same amount."""
    return {float(re.sub(r"[^\d.]", "", amount)) for amount in amounts or []}


def instead(question, text):
    """A corrected fee is also wrong in the answer to "how do I get it", as the document may still have the old amount.
    When this answer gives an amount that staff replaced, about the same subject, the corrected answer is given in its place."""
    given = _values(insights.fees_in(text))
    for f in current():
        if not (f["approved"] and f["answer"] and f["problem"] == "fee" and f["status"] != "right"): continue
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
            ready = bool(f["approved"] and f["answer"])
            if (ready or f["status"] == "fixed") and was["at"] >= _since(f): continue  # it was given after the correction
            states.append(("corrected", f["answer"]) if ready else ("checking", None) if f["status"] == "open" else ("changed", None))
        if states:
            state, text = min(states, key=lambda item: rank[item[0]])
            found.append({"index": index, "state": state, "text": text})
    return found
