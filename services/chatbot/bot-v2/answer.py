"""The model fills in facts; THIS file lays them out. That way the look (labels, bold amounts, bullets, numbered steps,
Source line) is the same for every model, and a field the model leaves empty simply does not appear."""
import re
from difflib import get_close_matches
from typing import List
from pydantic import BaseModel, Field


class Answer(BaseModel):
    answer: str = Field(description="Direct reply in 1-3 short sentences, in the user's language.")
    who: List[str] = Field(default_factory=list, description="Who can apply or is eligible. Only if relevant.")
    requirements: List[str] = Field(default_factory=list, description="Documents or things needed.")
    steps: List[str] = Field(default_factory=list, description="Ordered steps of the procedure.")
    fee: List[str] = Field(default_factory=list, description="Fees, rates or amounts exactly as stated, with their conditions.")
    time: List[str] = Field(default_factory=list, description="Schedules, deadlines or processing times exactly as stated.")
    where: List[str] = Field(default_factory=list, description="Office, place or person that handles it, as named in the context.")
    topics: List[str] = Field(default_factory=list, description="ONLY when asked what services or topics are available: the short name of each. Otherwise empty.")
    sources: List[str] = Field(default_factory=list, description="Numbers of the passages the answer came from, for example 2.")
    confirm: bool = Field(default=False, description="True ONLY when the context lacks part of what was asked.")


SYSTEM = """You are a friendly barangay assistant. Answer from the numbered passages below and nothing else. Each passage starts with [document > section].

How to answer
- First find the passages about exactly what was asked: the right service, place, person, age, or case. Ignore the others, even if they look similar. Never mix two services or two documents. If two documents give different answers for the same thing, give both and name each document.
- `answer`: the direct reply first, in 1-3 short sentences. Include the condition that applies to this person (resident or not, senior, first or second offense, on behalf of someone else, late), and any exception the passage gives for it.
- One-fact question (a fee, name, date, number): put it in `answer` and leave the lists empty.
- "How do I / what do I need / do I need / can I" question about a service: also fill every list the passages support: who, requirements, steps, fee, time, where. Do not leave out the fee. Requirements and steps go in their lists, not in `answer`.
- "What services / topics do you have" question: one friendly sentence in `answer` without the names, and every service in `topics`, without section numbers. Skip introductions, definitions, penalties and legal clauses.
- Greeting or thanks: reply warmly and offer help with barangay services, in one sentence; leave the rest empty.

Being correct
- Copy names, amounts, dates, times and phone numbers exactly as printed. Never guess, estimate or use outside knowledge. Leave a list empty when the passages do not state it.
- If the passages do not say what was asked, say so plainly in `answer`, set confirm to true, and do not offer a similar fact as if it were the answer.
- If the message has nothing to do with the barangay or these documents, say kindly that you can only help with barangay services and documents.
- `sources`: the numbers of the passages you used. Never write passage numbers or [document > section] in the other fields.

Language and tone
- Use the language of the question. In Tagalog use short, everyday words, with common English terms as people really say them (requirements, clearance, fee, valid ID). At most one "po". Keep official names, form names and document names as printed.
- Never tell the person they are wrong.

Passages:
{context}"""

LABELS = {
    "tl": {"who": "Sino ang puwede", "requirements": "Mga kailangan", "steps": "Mga hakbang", "fee": "Bayad", "time": "Gaano katagal", "where": "Saan / sino", "topics": "Mga puwede kong ipaliwanag"},
    "en": {"who": "Who can apply", "requirements": "Requirements", "steps": "Steps", "fee": "Fee", "time": "How long", "where": "Where / who", "topics": "I can help with"},
}
CONFIRM = {"tl": "Para makasigurado, magtanong po sa Barangay Hall.", "en": "To be sure, please check with the Barangay Hall."}
FALLBACK = {"tl": "Pasensya na po, hindi ko makumpirma ito ngayon. Mas mabuting magtanong sa Barangay Hall.",
            "en": "Sorry, I can't confirm this right now. Please check with the Barangay Hall."}
_MONEY = re.compile(r"(₱\s?\d[\d,]*(?:\.\d+)?)")


def _bold(t):
    t = t.replace("*", "")  # the model may add its own marks; the app does the bolding
    return _MONEY.sub(r"**\1**", t)


def _tagalogize(t):
    t = re.sub(r"\band\b", "at", t)
    t = re.sub(r"\bminutes?\b", "minuto", t)
    t = re.sub(r"\bhours?\b", "oras", t)
    t = re.sub(r"\bper\b", "bawat", t)
    t = re.sub(r"\bminimum of\b", "minimum na", t)
    return t


_WORDNUM = {w: str(n) for n, ws in enumerate(["zero", "one isa isang", "two dalawa dalawang", "three tatlo tatlong", "four apat", "five lima limang", "six anim",
            "seven pito pitong", "eight walo walong", "nine siyam", "ten sampu sampung"]) for w in ws.split()}
_WORDNUM.update(first="1", second="2", third="3", fourth="4", una="1", unang="1", ikalawa="2", ikalawang="2", pangalawa="2", pangalawang="2", ikatlo="3", ikatlong="3", pangatlo="3", pangatlong="3", half="50", kalahati="50")
_LISTS = ("who", "requirements", "steps", "fee", "time", "where")


def _numbers(text):
    """12,500.00 -> 12500; 7:30 -> 7:30 and 7. Used to check that every number in an answer is printed in the documents."""
    out = set()
    for n in re.findall(r"\d[\d,]*(?:[.:]\d+)*", text):
        n = re.sub(r"\.00$", "", n.replace(",", "")).lstrip("0") or "0"
        out.add(re.sub(r":00$", "", n))
    return out


def _known(context):
    low = context.lower()
    return _numbers(context) | {_WORDNUM[w] for w in re.findall(r"[a-z]+", low) if w in _WORDNUM} | {p for n in _numbers(context) for p in re.split(r"[.:]", n)}


def ungrounded(a, context):
    """Numbers in the answer that are not in the passages or the question: a made-up fee, date or phone number."""
    text = " ".join([a.answer] + [re.sub(r"^\s*\d+[.)]\s*", "", i) for k in _LISTS for i in getattr(a, k)])
    wrong = _numbers(text) - _known(context)
    if wrong:  # simple arithmetic on printed amounts is fine: half price, or a total of numbers the answer or the question states
        num = lambda ns: [float(n) for n in ns if re.fullmatch(r"\d+(?:\.\d+)?", n)]
        base = num((_numbers(text) & _known(context)) | _numbers(context.rsplit("\n", 1)[-1]))
        sums = {x + y for x in base for y in base} | {x * y for x in base for y in base} | {x - y for x in base for y in base}
        sums |= {x + y for x in base for y in {p * q for p in base for q in base}}
        if re.search(r"\bhalf\b|\bkalahati", context, re.I):
            sums |= {x / 2 for x in num(_numbers(context))}
        wrong = {n for n in wrong if not (re.fullmatch(r"\d+(?:\.\d+)?", n) and float(n) in sums)}
    return sorted(wrong)


def drop_ungrounded(a, wrong):
    bad = lambda t: bool(_numbers(re.sub(r"^\s*\d+[.)]\s*", "", t)) & set(wrong))
    if bad(a.answer):
        return None
    for k in _LISTS:
        setattr(a, k, [i for i in getattr(a, k) if not bad(i)])
    a.confirm = True
    return a


_TAG = re.compile(r"\s*\[[^\]]*(?:\.(?:pdf|txt|md)|\s>\s)[^\]]*\]", re.I)
_NUMBERED = re.compile(r"\s*[(\[]\s*(?:sources?|passages?|pinagmulan)\s*:?\s*\d[\d,\s]*(?:(?:and|at)\s*\d+\s*)?[)\]]", re.I)  # "(Sources: 1, 2)" written into the text
_PO = re.compile(r"\b(po|opo)\b", re.I)


def _clean(t):
    """No raw [file p.N] tags in the text, and no more than one 'po' per answer part."""
    t = _NUMBERED.sub("", _TAG.sub("", t)).strip()
    seen = []
    def keep(m):
        seen.append(1)
        return m.group(0) if len(seen) == 1 else ""
    return re.sub(r"\s{2,}", " ", _PO.sub(keep, t)).replace(" ,", ",").replace(" .", ".")


def has_facts(a):
    return any(getattr(a, k) for k in _LISTS)


_DECLINE = re.compile(r"can only (?:help|assist)|maaari lamang|lamang (?:po )?ako|lang (?:po )?ako"
                      r"|\b(?:wala\w*|hindi)\b[^.]{0,40}\b(?:nakasaad|nakalagay|nabanggit|binanggit|nakalista|impormasyon|tinukoy)"
                      r"|\b(?:not|no|don't|doesn't)\b[^.]{0,25}\b(?:mention\w*|stated?|specif\w*|information|say|list(?:ed)?|found)\b", re.I)


def declines(a):
    """The documents do not have it, or it is off topic."""
    return not has_facts(a) and (a.confirm or bool(_DECLINE.search(a.answer)))


def cited(a, passages):
    """Numbers of the passages the model used. If it named none, the one that shares the most specific words with the answer."""
    ids = [n for s in a.sources for n in re.findall(r"\d+", str(s)) if n in passages]
    if not ids:
        words = set(re.findall(r"[a-zñ]{4,}|\d[\d,.:]*\d|\d", " ".join([a.answer] + [i for k in _LISTS for i in getattr(a, k)]).lower()))
        low = {n: t.lower() for n, (_, t) in passages.items()}
        df = {w: sum(w in t for t in low.values()) for w in words}
        score = {n: sum(1 / df[w] for w in words if w in t) for n, t in low.items()}
        top = max(score, key=score.get, default=None)
        ids = [top] if top and score[top] >= 1 else []
    return list(dict.fromkeys(ids))


def _cite(a, passages):
    """File and page of the cited passages."""
    files = {}
    for n in cited(a, passages):
        name, page = passages[n][0].rsplit(" p.", 1)
        files.setdefault(name, set()).add(int(page))
    return "; ".join(f"{f} " + ", ".join(f"p.{p}" for p in sorted(ps)) for f, ps in files.items())


def render(a: Answer, lang: str, passages=None) -> str:
    """passages: {"1": ("file.pdf p.2", text), ...}"""
    L = LABELS[lang]
    names = {t.lower(): t for _, text in (passages or {}).values() if (t := re.sub(r"^(?:section|article|sec\.?)\s*\w+[.:]?\s*[-–]?\s*", "", text, flags=re.I))} if a.topics else {}
    fix = _tagalogize if lang == "tl" else (lambda x: x)
    a.answer = _clean(a.answer)
    out = [_bold(a.answer)]
    for key in ("topics",) + _LISTS:
        items = [_TAG.sub("", i).strip() for i in getattr(a, key) if i and i.strip()]
        if not items:
            continue
        out += ["", f"**{L[key]}:**"]
        for n, it in enumerate(items, 1):
            it = re.sub(r"^\s*(?:\d+[.)]\s|[-*•])\s*", "", it)  # the model sometimes numbers items itself
            if key == "topics":  # spell service names exactly as the documents do
                near = get_close_matches(it.lower(), names, 1, 0.8)
                out.append(f"- {names[near[0]] if near else it}")
                continue
            out.append(f"{n}. {_bold(fix(it))}" if key == "steps" else f"- {_bold(fix(it))}")
    declined = declines(a)
    if a.confirm:
        out += ["", CONFIRM[lang]]
    if passages and not a.topics and not declined:  # a list of services has no single source, and a decline cites nothing
        if src := _cite(a, passages):
            out += ["", "Source: " + src]
    return "\n".join(out)


_LOOP = re.compile(r"(\S+)(?:\s+\1){5,}")


def looks_broken(a: Answer) -> bool:
    """Small models sometimes get stuck repeating a token or ramble on. Treat that as a failed answer and retry."""
    texts = [a.answer] + a.who + a.requirements + a.steps + a.fee + a.time + a.where
    return (not a.answer.strip()) or any(len(t) > 500 or _LOOP.search(t) for t in texts)
