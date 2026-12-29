"""A reply to something the bot itself just asked: "yes please" after "Would you like the requirements too?", "steps lang", "hindi na po",
or "negosyo" after "Which one do you need?". The offer is read from the bot's own last message, so it works for every service in the documents.
No model is used here. A message with a subject of its own is never taken for a reply; it goes on as a normal question."""
import re
import messages

YES = set("""yes yeah yep yup yess yea ya sure ok okay okey okie k sige sge cge ge sigi go game please pls plz oo opo oho g alright absolutely definitely course tuloy
both all lahat pareho pakibigay pakisabi gusto""".split())
NO = set("no nope nah hindi hinde di huwag wag ayoko ayaw dont don't not never".split())
_NO_LINE = re.compile(r"^\W*(?:(?:ok(?:ay)?|sige|cge)\W+(?:na|lang)\b(?!\W*(?:yes|oo|opo))|tama na|saka na|mamaya na|wala na|never ?mind|not now|maybe later|(?:i'?m|that'?s|it'?s) (?:good|all|enough|fine|okay|ok)\b|enough)", re.I)
# Words that carry no subject of their own.
FILLER = set("""po ho lang only just muna na nga naman ba din rin yung yun iyong iyon ung yan iyan ito yon ang ng sa mga at and or the a an of for to me my i i'd would like want need love that this
those these them it also too first then with about give show send tell let's lets see know more info details information thanks thank you salamat maraming pa eh ah oh ay well um hey bro sis ate kuya can could
paki ko ako mo ka sana si se kung be is are im i'm so much very great good nice kindly ahead sounds ill i'll will rest others other iba pang ibang option""".split())
_ASKS = set("what where when why who which ano anong saan kailan bakit sino alin".split())
KINDS = {
    "requirements": r"requirements?|requiremnts?|reqs?|documents?|dokumento|papeles?|kailangan(?:in)?|kelangan|dadalhin|dalhin|bring",
    "steps": r"steps?|hakbang|procedures?|process(?! ?ing)|proseso|paano|pano|how(?! (?:much|long|many))",
    "fee": r"fees?|bayad|magkano|presyo|price|cost|how much|babayaran",
    "time": r"processing ?time|time|oras|gaano katagal|katagal|tagal|how long|duration",
    "who": r"eligibility|eligible|qualified|qualifications?|sino ang (?:puwede|pwede)|who can apply|who",
}
_ORDER = ("who", "requirements", "steps", "fee", "time")
_FIRST = {"1": 0, "one": 0, "first": 0, "una": 0, "unang": 0, "2": 1, "two": 1, "second": 1, "pangalawa": 1, "ikalawa": 1, "3": 2, "three": 2, "third": 2, "pangatlo": 2, "ikatlo": 2, "4": 3, "fourth": 3, "pang-apat": 3}


def _words(text):
    return re.findall(r"[a-zñ0-9][a-zñ0-9'-]*", text.lower().replace("’", "'"))


def _said(history):
    """The bot's last message that was not one of its short lines to a "no" or a bare "yes", with the place of the question it answered."""
    asked = -1
    out = []
    for m in history or []:
        if not isinstance(m, dict) or not isinstance(m.get("content"), str): continue
        if m.get("role") == "user": asked += 1
        elif m.get("role") == "assistant": out.append((m["content"], asked))
    skip = (*messages.DECLINED.values(), *messages.WHAT_ELSE.values())
    return next(((text, n) for text, n in reversed(out) if text.strip() not in skip), ("", -1))


def offered(text):
    """(kinds of fact, language) that the bot offered at the end of this message, or ([], "")."""
    for lang, line in messages.OFFER_LINE.items():
        start, end = line.split("{}")
        found = re.search(re.escape(start) + r"([^?\n]+)" + re.escape(end), text)
        if found:
            names = [n.strip() for n in re.split(r",| at | and ", found[1])]
            return [k for k in _ORDER if messages.OFFER[lang][k] in names], lang
    return [], ""


def choices(text):
    """(the kinds listed, language) when the bot ended with "which one do you need?", or ([], "")."""
    for lang, line in messages.WHICH.items():
        if line in text: return [re.sub(r"\*", "", l[2:]).strip() for l in text.split(line)[0].split("\n") if l.startswith("- ")], lang
    return [], ""


def kinds_in(text):
    low = text.lower()
    return [k for k in _ORDER if re.search(rf"\b(?:{KINDS[k]})\b", low)]


def _split(text):
    """(kinds asked for, kinds refused, the words left that may be a subject)."""
    low = " ".join(_words(text))
    refused = []
    for m in re.finditer(r"\b(?:not|hindi|huwag|wag|except|maliban|di)\b((?: (?:the|yung|ang|sa|na|po|kasama))* )(\w+(?: \w+)?)", low): refused += kinds_in(m[2])
    kinds = [k for k in kinds_in(low) if k not in refused]
    for pattern in KINDS.values(): low = re.sub(rf"\b(?:{pattern})\b", " ", low)
    return kinds, refused, [w for w in low.split() if w not in YES and w not in NO and w not in FILLER]


def read(text, history):
    """What this message is, when it answers the bot. None: a normal question. Otherwise one of
    {"do": "give", "want": [...], "rest": [...], "turn": n}   the person takes the offer, or part of it, about their question number n
    {"do": "pick", "choice": title, "turn": n}                one of the listed kinds
    {"do": "again" | "no" | "what"}                           asks which kind again, accepts a no, or a "yes" to nothing
    {"do": "ask", "text": ...}                                 a yes or no, and then a question of its own"""
    words = _words(text)
    if not words or len(words) > 14: return None
    said, turn = _said(history)
    offer, lang = offered(said)
    listed, list_lang = choices(said)
    kinds, refused, left = _split(_NO_LINE.sub(" ", text))
    if listed:
        plain = [w for w in words if w not in FILLER and w not in YES]
        if len(plain) <= 5 and not kinds:
            place = [_FIRST[w] for w in plain if w in _FIRST]
            if len(place) == 1 and len(plain) == 1 and place[0] < len(listed): return {"do": "pick", "choice": listed[place[0]].split(":")[0], "turn": turn, "lang": list_lang}
            hit = [t for t in listed if plain and all(w[:6] in t.lower() for w in plain)]
            if len(hit) == 1:
                title, _, inside = hit[0].partition(":")
                exact = [part.strip() for part in re.split(r"[,;]", inside) if all(w[:6] in part.lower() for w in plain)]
                return {"do": "pick", "choice": title if all(w[:6] in title.lower() for w in plain) or not exact else exact[0], "turn": turn, "lang": list_lang}
    asks = any(w in _ASKS for w in words) and not kinds
    yes, no = any(w in YES for w in words), any(w in NO for w in words) or bool(_NO_LINE.match(text))
    if left or asks:  # "no, how much is a cedula?": the yes or no goes, the question stays
        cut = re.sub(r"^\W*(?:(?:yes|yeah|yep|yup|no|nope|nah|sige|ok|okay|oo|opo|hindi na|hindi)\b(?:\s+(?:po|please|pls|na|naman|thanks|thank you|salamat))*)\s*[,.!;:]+\s*", "", text, flags=re.I)
        return {"do": "ask", "text": cut} if cut != text and len(_words(cut)) > 1 else None
    if kinds or (refused and offer):
        want = kinds or [k for k in offer if k not in refused]
        # Without an offer only "steps lang" or "yung requirements" is a reply; "magkano?" is completed from the chat as always.
        if want and turn >= 0 and (offer or re.search(r"\b(?:lang|only|just|yung|iyong)\b", text, re.I)):
            return {"do": "give", "want": want, "rest": [k for k in offer if k not in want and k not in refused], "turn": turn, "lang": lang}
        return None
    if no: return {"do": "no", "lang": lang or list_lang}
    if yes:
        if offer: return {"do": "give", "want": offer, "rest": [], "turn": turn, "lang": lang}
        if listed: return {"do": "again", "lang": list_lang}
        if set(words) & {"yes", "yeah", "yep", "yup", "yess", "yea", "sure", "please", "pls", "plz", "oo", "opo", "go", "all", "both", "lahat"} and not set(words) & {"salamat", "thanks", "thank"}: return {"do": "what", "lang": ""}
    return None
