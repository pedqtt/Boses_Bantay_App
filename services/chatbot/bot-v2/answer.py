"""The model fills in facts; THIS file lays them out. That way the look (labels, bold amounts, bullets, numbered steps,
Source line) is the same for every model, and a field the model leaves empty simply does not appear."""
import messages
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
    more: List[str] = Field(default_factory=list, description="Only when told that the person asks about one thing: which of requirements, steps, fee, time, who, where the passages also state for this service. Otherwise empty.")
    confirm: bool = Field(default=False, description="True ONLY when the context lacks part of what was asked.")


class RuleAnswer(BaseModel):
    # For questions about rules and penalties only. The small model answers ordinary questions worse when it has to think about this too.
    penalty: str = Field(default="", description="The exact words of the line that prints the sanction (what is suspended, fined or refused, for whom, how long), copied. If no sanction is asked about, the line that prints the duty. Not general harm. Empty if none is printed.")  # found first, so the reply is built on it; not shown by itself
    answer: str = Field(description="Direct reply in 1-3 short sentences, in the user's language.")
    details: List[str] = Field(default_factory=list, description="Other facts the person needs about a rule or penalty: when it applies, to whom, how long, exceptions. Never repeats `answer`.")
    sources: List[str] = Field(default_factory=list, description="Numbers of the passages the answer came from, for example 2.")
    confirm: bool = Field(default=False, description="True ONLY when the context lacks part of what was asked.")

    def full(self):
        a = Full(answer=self.answer, sources=self.sources, confirm=self.confirm); a.details, a.basis = self.details, self.penalty; return a


class Full(Answer):
    details: List[str] = Field(default_factory=list)
    basis: str = ""  # the printed line the reply is built on


# A resolution or ordinance first gives its reasons, then what was decided. Only the second part is a rule.
_CLAUSE = re.compile(r"(?=\b(?:WHEREAS|SAPAGKAT|NOW,? *THEREFORE|BE IT|KAYA NAMAN|IPINAPASYA)\b|\b(?:RESOLVED|Resolved)\b|^ *(?:SECTION|Section|SEC\.|Sec\.) *\d)", re.M)
_REASON = re.compile(r"(?:WHEREAS|SAPAGKAT)\b")
REWORD = """
(Use this printed line for the penalty: "{line}" It is printed only among the reasons of this document, not in the part that was decided, so it may not be in force. State that penalty in full, not general harm, but do not start with yes or say that there is a penalty. Start `answer` with "According to the resolution, if" and say first what the person did or did not do, then what the barangay may do and for how long. In Tagalog start with "Ayon sa resolusyon, kung hindi" or "Ayon sa resolusyon, kung", and use "puwedeng". Call it an ordinance if it is one.)"""
# The same, said before the first try, so most answers about such a penalty need one try and not two.
EARLY = """
(One passage prints this: "{line}" If it applies to what this person asks, copy it into `penalty` and state it in full, not general harm. It is printed only among the reasons of its document, not in the part that was decided, so it may not be in force: do not start with yes or say that there is a penalty. Start `answer` with "According to the resolution, if" and say first what the person did or did not do, then what the barangay may do and for how long. In Tagalog start with "Ayon sa resolusyon, kung hindi" or "Ayon sa resolusyon, kung", and use "puwedeng". Call it an ordinance if it is one. If that line is about something else than the question, ignore this note.)"""
_FIRM = re.compile(r"^\W*(?:yes|oo|opo)\b|\bthere is a (?:penalty|violation|fine)\b|\bmay (?:parusa|multa|violation)\b", re.I)
LOOK_AGAIN = """
(One of the passages prints this: "{line}" If it applies to what this person asks, state it. If it is about something else, leave it out.)"""
_SANCTION = re.compile(r"\bsuspend|\bfined?\b|\bpenalt|\bshall pay\b|\bmulta|\bparusa|\brevo[ck]|\bimpound", re.I)


def printed_sanction(texts):
    """The first line that prints a sanction in the passages, best match first."""
    for text in texts:
        for part in re.split(_CLAUSE.pattern + r"|\n(?=[•\-*#])|\n\n", text.split("\n", 1)[-1], flags=re.M):
            if _SANCTION.search(part): return " ".join(part.split())[:400]
    return ""


def basis_of(a, texts):
    """The printed line behind a reply that names a sanction, for when the model did not copy it."""
    line = printed_sanction(texts) if re.search(_SANCTION.pattern + r"|suspin", a.answer, re.I) else ""
    words = {w for w in _plain(line).split() if len(w) > 4}
    return line if words and len(words & set(_plain(a.answer).split())) >= 0.35 * len(words) else ""


NOT_DECIDED = messages.NOT_DECIDED


def only_a_reason(basis, texts):
    """Is this line printed in the reasons and nowhere in what was decided? texts: every passage of the documents that were cited."""
    words = {w for w in _plain(basis).split() if len(w) > 3 or w.isdigit()} - {"whereas", "reason", "only", "that"}
    if len(words) < 3: return False
    best = {True: 0, False: 0}
    for text in texts:
        for part in _CLAUSE.split(text)[1:]:  # what comes before the first mark may be the end of an earlier line
            reason = bool(_REASON.match(part))
            best[reason] = max(best[reason], len(words & set(_plain(part).split())) / len(words))
    return best[True] >= 0.6 and best[False] < 0.6


# Words that make something a punishment. Such a line is checked against the resolutions even when the reply cites another document.
PENALTY = re.compile(r"suspend|suspind|sususpind|penalt|parusa|\bmulta\b|hindi\b[^.\n]{0,25}\b(?:ma|bi)?bigyan|not be (?:issued|given)", re.I)
# Words that make something sound like a duty, a ban or a punishment.
BINDING = re.compile(r"obligad|obligat|\brequired\b|mandator|\bmust\b|kailangan(?:g)?\b[^.\n]{0,40}\b(?:dumalo|pumunta|mag-?attend|sumunod)|hindi\b[^.\n]{0,25}\b(?:ma|bi)?bigyan|not be (?:issued|given)|\bbawal\b|prohibit|suspend|suspind|sususpind|penalt|parusa|\bmulta\b|\bfined?\b", re.I)
REASONS_ONLY = """
(What you said is printed only among the reasons of this document (WHEREAS), not in the part that was decided, so it is not known to be a rule. Do not answer yes, and do not say as a rule that anyone is required, banned or punished. This is what was decided: "{decided}". Start `answer` by saying that in your own everyday words ("Ayon sa resolusyon, ..." in Tagalog, "The resolution ..." in English), never in its legal wording and never in capitals. Then, in at most two short sentences that begin "Sa mga dahilan nito, " or "Its reasons say ", state what those reasons say that answers this person. If they name a suspension, fine or refusal, that comes first: what may be stopped, for whom and for how long. Say it no stronger than printed (for example "nakikita ng konseho na kailangang ..."). Never write only that something is mentioned in the reasons or provisions: say what it is. Put the passage numbers in `sources`.)"""
REASON_PENALTY = """
(The reasons print this, so say it in the "Sa mga dahilan nito" or "Its reasons say" sentence, with who and how long, as what the council thinks is needed and not as a rule. Keep who does what the same way round: "in ignoring" is "kapag binalewala", never "kapag hindi binalewala": "{line}")"""


def reason_only(said, texts):
    """The words of what was decided, when `said` sounds like a rule that only the reasons of these resolutions or ordinances mention. Else "".
    texts: every passage of the documents that were cited."""
    if not BINDING.search(said): return ""
    clauses = [c for t in texts for c in _CLAUSE.split(t.split("\n", 1)[-1] if t.startswith("[") else t)[1:]]
    reasons = [c for c in clauses if _REASON.match(c)]
    decided = [c for c in clauses if not _REASON.match(c)]
    if not decided or not any(BINDING.search(c) for c in reasons) or any(BINDING.search(c) for c in decided): return ""
    at = next((i for i, c in enumerate(decided) if re.search(r"RESOLVED|ORDAINED|IPINAPASYA", c)), 0)
    words = " ".join(" ".join(decided[at:at + 3]).split())  # "BE IT RESOLVED AS IT IS HEREBY RESOLVED, to ..." is cut at each of its marks
    plain = re.sub(r"^(?:(?:NOW,? *THEREFORE|BE IT|AS IT IS|HEREBY|RESOLVED|ORDAINED|IPINAPASYA)\W+)+", "", words, flags=re.I)
    plain = re.sub(r"^.{0,250}?\b(?:RESOLVED|ORDAINED)\b(?: AS IT IS HEREBY (?:RESOLVED|ORDAINED)\b)?\W+", "", plain) or words
    return re.split(r"(?i)\band for other purposes|\bresolved further\b", plain)[0].strip(" ,;.").lower()[:300]


_PRICE = re.compile(r"(?:₱|\bPHP|\bP) ?\d[\d,]*(?:\.\d+)?")


def add_fees(a, question, passages, docs):
    """"How do I get a barangay certificate?" names the whole service, so every fee printed for that service applies. The model sometimes leaves one out.
    A question that names one kind ("certificate of residency") keeps what the model chose."""
    if not a.fee: return
    asked = [w for w in _plain(question).split() if len(w) > 3 and w not in _ASKING]
    for heading in dict.fromkeys(docs[int(n) - 1].metadata.get("heading") or "" for n in cited(a, passages)):
        title = _plain(heading).split()
        if not asked or not all(any(t[:len(w[:7])] == w[:7] for t in title) for w in asked): continue
        given = {re.sub(r"[^\d.]", "", p).removesuffix(".00") for i in a.fee + [a.answer] for p in _PRICE.findall(i)}
        for line in (l for d in docs if d.metadata.get("heading") == heading for l in d.page_content.split("\n")):
            new = {re.sub(r"[^\d.]", "", p).removesuffix(".00") for p in _PRICE.findall(line)} - given
            if new and len(line) <= 140 and len(a.fee) < 8:
                a.fee.append(re.sub(r"^\s*(?:[•\-*]|(?:Section|Sec\.?) *\w+\. *[^.\d]{3,30}\.)\s*", "", line, flags=re.I).strip()); given |= new


_ASKING = set("paano pano kumuha makakuha kukuha mag-apply apply magapply need needed what where when does much magkano requirements requirement kailangan kelangan para sana gusto want have should bring dalhin dadalhin process steps hakbang file with from your there this that".split())


_RULE = re.compile(r"violat|penalt|suspend|suspinde|\bstop (?:giving|issuing)\b|\b(?:deny|denied|withhold)\b|punish|sanction|consequence|prohibit|illegal|\b(?:fined|fines|offen[sc]e|obliged|obligat\w+|mandatory|allowed)\b|(?<!what )\bdo (?:i|we) have to\b|\bmust (?:i|we)\b"
                   r"|what (?:happens|will happen|if)\b|\bif (?:i|we|someone|a person|they) (?:do not|don'?t|did not|didn'?t|ignore|refuse|skip|miss|fail)"
                   r"|multa|parusa|labag|bawal|obligad|kaso ba|ipinagbabawal|\bmangyayari\b|\b(?:pag|kapag|kung) (?:di|hindi)\b", re.I)


def is_rule(q):
    return bool(_RULE.search(q))


SYSTEM = """You are a friendly barangay assistant. Answer from the numbered passages below and nothing else. Each passage starts with [document > section].

How to answer
- First find the passages about exactly what was asked: the right service, place, person, age, or case. Ignore the others, even if they look similar. Never mix two services or two documents. If two documents give different answers for the same thing, give both and name each document.
- `answer`: the direct reply first, in 1-3 short sentences. Include the condition that applies to this person (resident or not, senior, first or second offense, on behalf of someone else, late), and any exception the passage gives for it. Only use a condition the passage prints for that very item: a line that names no case applies to everyone, so never split it into residents and non-residents, and never call one case "not stated" when the line names no case.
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
- Use the language of the question, in every field, including a reply that something is not stated. In Tagalog use short, everyday words, with common English terms as people really say them (requirements, clearance, fee, valid ID). At most one "po". Keep official names, form names, ID names and amounts as printed.
- In Tagalog, write each requirement and each step as a short everyday Tagalog phrase (translate or paraphrase it, never copy an English sentence), and keep names such as the Request Form, Valid ID or Official Receipt as printed. In English, keep the printed wording.
- Never tell the person they are wrong.

Passages:
{context}"""
RULES = """
This question is about a rule, duty, violation or penalty
- First read all the passages of that document and copy the line that prints the penalty into `penalty`.
- `answer`: say yes or no when the question asks that, then state that penalty: what is imposed, on whom and for how long. When there are several amounts, give each one. General harm, reasons and aims are not the answer.
- `details`: the other facts the person needs: what they are obliged to do, when the penalty applies, who else it covers, exceptions. One short fact each, at most 3, only what is printed. Leave out aims, reasons, general harm, and who approved the rule or when. Often one or none is enough.
- Say legal text in plain, everyday words. Do not copy long clauses.
- If no penalty is printed, say that the documents do not state one.
"""
SYSTEM_RULE = SYSTEM.replace("\nBeing correct", RULES + "\nBeing correct", 1)

LABELS = {
    "tl": {"details": "Dapat malaman", "who": "Sino ang puwede", "requirements": "Mga kailangan", "steps": "Mga hakbang", "fee": "Bayad", "time": "Gaano katagal", "where": "Saan / sino", "topics": "Mga puwede kong ipaliwanag"},
    "en": {"details": "Good to know", "who": "Who can apply", "requirements": "Requirements", "steps": "Steps", "fee": "Fee", "time": "How long", "where": "Where / who", "topics": "I can help with"},
}
CONFIRM = messages.CONFIRM
FALLBACK = messages.FALLBACK
_MONEY = re.compile(r"(₱\s?\d[\d,]*(?:\.\d+)?)")


def _bold(t):
    t = t.replace("*", "")  # the model may add its own marks; the app does the bolding
    return _MONEY.sub(r"**\1**", t)


def _tagalogize(t):
    t = re.sub(r"(?<=\d) and (?=\d)", " at ", t)  # "5 and 3 minutes"; a sentence is never touched
    t = re.sub(r"\bminutes?\b", "minuto", t)
    t = re.sub(r"\bhours?\b", "oras", t)
    t = re.sub(r"\bper\b", "bawat", t)
    t = re.sub(r"\bminimum of\b", "minimum na", t)
    return t


_WORDNUM = {w: str(n) for n, ws in enumerate(["zero", "one isa isang", "two dalawa dalawang", "three tatlo tatlong", "four apat", "five lima limang", "six anim",
            "seven pito pitong", "eight walo walong", "nine siyam", "ten sampu sampung"]) for w in ws.split()}
_WORDNUM.update(first="1", second="2", third="3", fourth="4", una="1", unang="1", ikalawa="2", ikalawang="2", pangalawa="2", pangalawang="2", ikatlo="3", ikatlong="3", pangatlo="3", pangatlong="3", half="50", kalahati="50")
_LISTS = ("details", "who", "requirements", "steps", "fee", "time", "where")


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
    text = " ".join([a.answer] + [re.sub(r"^\s*\d+[.)]\s*", "", i) for k in _LISTS for i in getattr(a, k, [])])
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
        if getattr(a, k, []): setattr(a, k, [i for i in getattr(a, k) if not bad(i)])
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
    return any(getattr(a, k, []) for k in _LISTS if k != "details")


_DECLINE = re.compile(r"wala po ito sa documents|isn't in our documents|can only (?:help|assist)|maaari lamang|lamang (?:po )?ako|lang (?:po )?ako"
                      r"|\b(?:wala\w*|hindi)\b[^.]{0,40}\b(?:nakasaad|nakalagay|nabanggit|binanggit|nakalista|impormasyon|tinukoy)"
                      r"|\b(?:not|no|don't|doesn't)\b[^.]{0,25}\b(?:mention\w*|stated?|specif\w*|information|say|list(?:ed)?|found)\b", re.I)


def declines(a):
    """The documents do not have it, or it is off topic."""
    # An answer that prints an amount gave a fact: a "not stated" clause beside it is not a refusal of the whole question.
    return not has_facts(a) and not getattr(a, "details", []) and (a.confirm or (bool(_DECLINE.search(a.answer)) and not _MONEY.search(a.answer)))


_CASE = re.compile(r"\b(?:non-?\s?residents?|di-?\s?residente\w*|residents?|residente\w*)\b", re.I)


def false_split(a, question, texts):
    """The printed line that a reply wrongly splits by case. A fee line that names no case (resident or not) applies to everyone,
    but the model sometimes says "for residents ₱50, for non-residents not stated" because the rows beside it name a case.
    Returns that line, or "" when the reply is fine: the question names a case itself, or one of the sentence's amounts is on a line that names one."""
    if _CASE.search(question): return ""
    lines = [" ".join(l.split()) for t in texts for l in t.split("\n") if _PRICE.search(l)]
    nums = lambda t: {re.sub(r"[^\d.]", "", p).removesuffix(".00") for p in _PRICE.findall(t)}
    for sentence in re.split(r"(?<=[.!?])\s+", a.answer):
        if not _CASE.search(sentence): continue
        amounts = nums(sentence)
        if not amounts: continue
        on = lambda n: [l for l in lines if n in nums(l)]
        if all(on(n) and not any(_CASE.search(l) for l in on(n)) for n in amounts):
            return on(sorted(amounts)[0])[0][:200]
    return ""


NO_SPLIT = """
(The printed line "{line}" names no resident or non-resident case, so it applies to everyone. State it once, without splitting it by case, and do not say that any case is not stated.)"""


def cited(a, passages):
    """Numbers of the passages the model used. If it named none, the one that shares the most specific words with the answer."""
    ids = [n for s in a.sources for n in re.findall(r"\d+", str(s)) if n in passages]
    if not ids or isinstance(a, Full):
        words = set(re.findall(r"[a-zñ]{4,}|\d[\d,.:]*\d|\d", " ".join([a.answer] + [i for k in _LISTS for i in getattr(a, k, [])]).lower()))
        low = {n: t.lower() for n, (_, t) in passages.items()}
        df = {w: sum(w in t for t in low.values()) for w in words}
        score = {n: sum(1 / df[w] for w in words if w in t) for n, t in low.items()}
        top = max(score, key=score.get, default=None)
        if ids:  # a rule often has the same words as a service (summons, hearing), and the model then named the wrong document
            ids = [n for n in ids if score[n] >= 0.5 * score[top]] or [top]
        else: ids = [top] if top and score[top] >= 1 else []
    return list(dict.fromkeys(ids))


def _cite(a, passages):
    """File and page of the cited passages."""
    files = {}
    for n in cited(a, passages):
        name, page = passages[n][0].rsplit(" p.", 1)
        files.setdefault(name, set()).add(int(page))
    return "; ".join(f"{f} " + ", ".join(f"p.{p}" for p in sorted(ps)) for f, ps in files.items())


_AIM = re.compile(r"\b(?:is|are|was) (?:meant |intended |made |issued )?to (?:encourage|promote|ensure|preserve)|\baims? to\b|\bpurpose\b|\b(?:resolution|ordinance|measure|resolusyon|ordinansa) (?:was|ay)\b|\bpara hikayatin|\bnaglalayon|\blayunin", re.I)


def _calm(t):
    """'ONE(1) YEAR' -> 'one (1) year': legal capitals are hard to read."""
    t = re.sub(r"\b([A-Z]{3,}) ?\((\d+)\) ([A-Z]{3,})\b", lambda m: f"{m[1].lower()} ({m[2]}) {m[3].lower()}", t)
    return re.sub(r"(?<![A-Z.] )\b[A-Z]{7,}\b(?! [A-Z])", lambda m: m[0].lower(), t)


def _new_facts(a):
    """Details that add something: not what the reply already says, and not each other."""
    told, out = set(_plain(a.answer).split()), []
    for item in a.details:
        words = {w for w in _plain(item).split() if len(w) > 3 or w.isdigit()}
        if words and len(item) <= 180 and not _AIM.search(item) and len(words & told) < 0.75 * len(words): out.append(item); told |= words
    return out[:3]


# What a question asks about, from its everyday words in Tagalog, Taglish and English. Not tied to any document.
_ASPECTS = {
    "fee": r"magkano|how much|bayad|fees?|costs?|price|presyo|rates?|halaga|mahal|gastos|singil",
    "requirements": r"kailangan|kelangan|requirements?|dala|dalhin|dadalhin|bring|documents?|dokumento|papeles?|needs?|needed|required",
    "steps": r"paano|pano|how (?:do|can|to|should)|hakbang|steps?|procedure|process|proseso|mag-?apply|apply",
    "time": r"gaano katagal|how long|katagal|tagal|processing time|kailan|when|anong oras|ano oras|what time|opening hours|bukas",
    "who": r"sino ang (?:puwede|pwede|maaari)|who (?:can|may|is eligible)|eligible|qualif\w+|puwede ba|pwede ba|maaari ba",
    "where": r"saan|where|nasaan|lokasyon|location|address",
}
_SHOWN_ORDER = ("who", "requirements", "steps", "fee", "time", "where")
_OFFER, _OFFER_LINE = messages.OFFER, messages.OFFER_LINE
NOT_STATED = messages.NOT_IN_DOCUMENTS


def aspects(question):
    """The kinds of fact a question asks for: fee, requirements, steps, time, who, where. Empty when it asks for none in particular."""
    low = question.lower()
    return [k for k, pat in _ASPECTS.items() if re.search(rf"\b(?:{pat})\b", low)]


def narrow(question):
    """The kinds of fact when the question asks for some of them but not for how to do the whole thing, else []. Then the reply is only that."""
    found = aspects(question)
    return [] if not found or "steps" in found else found


ASK_ONLY = """
(The person asks only about {what}. State it in `answer` with the condition that applies to this person. Leave the other lists empty, and name in `more` which of requirements, steps, fee, time, who, where the passages also state for this.)"""


ASK_WANTED = """
(The person asks for exactly these: {what}. Fill these lists with everything the passages state for this one service: {fields}. Leave the other lists empty. `answer` is one short sentence that names the service, without repeating the lists.)"""


def ask_wanted(want):
    return ASK_WANTED.format(what=", ".join(messages.OFFER["en"][k] for k in want), fields=", ".join(want))


def only_asked(question):
    """The note to the model for a question about one kind of fact, or ''."""
    found = narrow(question)
    return ASK_ONLY.format(what=" and ".join(found)) if found else ""


def _prices(text):
    return {re.sub(r"[^\d.]", "", p).removesuffix(".00") for p in _PRICE.findall(text)}


def _in_titles(item, passages):
    """Is this item only the name of the barangay or the document, as printed above the passages?"""
    mine = _plain(item)
    return bool(mine) and any(mine in _plain(text.split("\n", 1)[0]) for _, text in (passages or {}).values())


def shape(a, question, passages, want=(), rest=()):
    """Cuts the reply down to what was asked: no list that repeats the answer, no place or person that is only the barangay's own name,
    and for a question about one kind of fact, only that kind plus an offer of the rest."""
    for k in ("requirements", "steps", "fee", "time", "who"): setattr(a, k, [i for i in getattr(a, k) if not _in_titles(i, passages)])
    if want:  # the person took the bot's offer: exactly those, and what is still left of the offer
        for k in _SHOWN_ORDER:
            if k not in want: setattr(a, k, [])
        a.more = [k for k in _SHOWN_ORDER if k in rest]
        return a
    only = narrow(question)
    extra = []
    if only:
        for k in ("requirements", "steps", "fee", "time", "who"):
            if k not in only and getattr(a, k, []): extra.append(k)
        for k in _SHOWN_ORDER:
            if k not in only: setattr(a, k, [])
        extra += [m for m in (a.more or []) if m in _OFFER["en"] and m not in only and m not in extra]
    else:  # the whole thing, or nothing in particular: without the barangay's own name as a place
        a.where = [i for i in a.where if not _in_titles(i, passages)]
    told = _prices(a.answer)
    if told and a.fee:  # a fee line whose amounts the reply already says is a repeat
        a.fee = [i for i in a.fee if not _prices(i) or not _prices(i) <= told]
    a.more = [k for k in _SHOWN_ORDER if k in extra][:3]
    return a


def told_in(text):
    """Kinds of fact that a sentence itself states."""
    return ["fee"] * bool(_PRICE.search(text)) + ["time"] * bool(re.search(r"\d+ ?(?:minutes?|minuto|hours?|oras|days?|araw)", text, re.I))


def joined(kinds, lang):
    """requirements, steps at processing time"""
    names = [_OFFER[lang][k] for k in kinds]
    return ", ".join(names[:-1]) + (" at " if lang == "tl" else " and ") + names[-1] if len(names) > 1 else names[0]


def _duration(item):
    return bool(re.fullmatch(r"[\d\s,.]*(?:(?:and|at|to|-|–)\s*)*[\d\s,.]*\s*(?:minutes?|minuto|hours?|oras|days?|araw|seconds?|segundo)\.?", item.strip(), re.I))


_DURATION_LABEL = {"tl": "Tagal ng mga hakbang: ", "en": "Time for the steps: "}


def render(a: Answer, lang: str, passages=None, asked="", want=(), rest=()) -> str:
    """passages: {"1": ("file.pdf p.2", text), ...}; asked: the question, so the reply holds only what it asks for."""
    L = LABELS[lang]
    names = {t.lower(): t for _, text in (passages or {}).values() if (t := re.sub(r"^(?:section|article|sec\.?)\s*\w+[.:]?\s*[-–]?\s*", "", text, flags=re.I))} if a.topics else {}
    fix = (lambda x: x if re.search(r"\b(?:for|the|of|first|an?|to|is|are|shall|be)\b", x) else _tagalogize(x)) if lang == "tl" else (lambda x: x)  # only short labels; an English sentence is never half-translated
    a.answer = _clean(a.answer)
    if isinstance(a, Full): a.answer, a.details = _calm(a.answer), [_calm(i) for i in _new_facts(a)]
    elif not a.topics and passages: shape(a, asked, passages, want, rest)
    out = [_bold(a.answer)]
    for key in ("topics",) + _LISTS:
        items = [_TAG.sub("", i).strip() for i in getattr(a, key, []) if i and i.strip()]
        if not items:
            continue
        out += ["", f"**{L[key]}:**"]
        for n, it in enumerate(items, 1):
            it = re.sub(r"^\s*(?:\d+[.)]\s|[-*•])\s*", "", it)  # the model sometimes numbers items itself
            if key == "topics":  # spell service names exactly as the documents do
                near = get_close_matches(it.lower(), names, 1, 0.8)
                out.append(f"- {names[near[0]] if near else it}")
                continue
            if key == "time" and _duration(it): it = _DURATION_LABEL[lang] + it  # a bare "5 and 3 minutes" says nothing alone
            out.append(f"{n}. {_bold(fix(it))}" if key == "steps" else f"- {_bold(fix(it))}")
    declined = declines(a)
    if gone := [k for k in want if not getattr(a, k, []) and not declined and k not in told_in(a.answer)]:
        out += ["", messages.NO_DETAIL[lang].format(joined(gone, lang))]
    if a.confirm:
        out += ["", CONFIRM[lang]]
    elif getattr(a, "more", None) and not declined:
        out += ["", _OFFER_LINE[lang].format(joined(a.more, lang))]
    if passages and not a.topics and not declined:  # a list of services has no single source, and a decline cites nothing
        if src := _cite(a, passages):
            out += ["", "Source: " + src]
    return "\n".join(out)


class Next(BaseModel):
    question: str = Field(description="A short question the person may ask next, complete on its own, in the user's language.")
    proof: str = Field(description="The exact words of one passage that answer it, copied, at most 15 words.")


class Nexts(BaseModel):
    questions: List[Next] = Field(default_factory=list, description="At most 4.")


ASK_NEXT = """Now suggest up to 4 different questions this person would most likely ask next. Stay with what happened to this person: what they must do, bring or pay, who it applies to, how long, where to go. The copied words must answer the question by themselves; if they only touch on it, leave the question out. Use the everyday words of the person, not legal words like "condition" or "parties". Do not move on to another service only because it is in the passages.
Each must be fully answered by the passages above, and must not ask what your reply already said. Name the subject in each question, so it can be understood alone. At most 12 words. Skip questions about the purpose of a document, its date, or who wrote, proposed or signed it. For each, copy the exact words that answer it. If there are none, return an empty list. {lang}"""


def _plain(t):
    return " ".join(re.findall(r"[a-zñ0-9]+", t.lower()))


def useful_next(found, asked, said, context, limit=3):
    """[(question, the words that answer it)]: only questions whose answer is really printed in the passages and was not given yet."""
    text, told, out = _plain(context), set(_plain(said).split()), []
    seen = [set(_plain(asked).split())]
    sanctioned = bool(re.search(_SANCTION.pattern + r"|suspin", said, re.I))
    for item in found:
        q = re.sub(r"^[^:?]{3,40}:\s*", "", item.question.strip())  # "Court rental: How much is it?"
        proof, words = _plain(item.proof), set(_plain(q).split())
        if re.fullmatch(r"(?:\d+ (?:and |at )?)+(?:minutes?|minuto)", proof): continue  # "5 3 and 5 minutes" helps nobody by itself
        if sanctioned and is_rule(q): continue  # "what happens if ..." again, when the reply just said it
        if len(proof) < 8 or proof not in text or not 8 < len(q) <= 110 or not q.endswith("?"): continue
        fresh = [w for w in proof.split() if len(w) > 3 or w.isdigit()]
        if not fresh or sum(w in told for w in fresh) > 0.7 * len(fresh): continue  # the reply already said it
        if any(len(words & old) >= 0.7 * min(len(words), len(old)) for old in seen if old): continue
        seen.append(words); out.append((q, item.proof))
    return out[:limit]


_LOOP = re.compile(r"(\S+)(?:\s+\1){5,}")


SHORTER = """
(Keep `answer` to at most 2 short sentences. Put requirements, steps, fee and time in their lists, not in `answer`.)"""


def too_long(a):
    """Good text that does not stop: asked again, shorter. The same question asked the same way would give the same text."""
    return len(a.answer) > 500 and not _LOOP.search(a.answer)


def looks_broken(a: Answer) -> bool:
    """Small models sometimes get stuck repeating a token or ramble on. Treat that as a failed answer and retry."""
    texts = [a.answer] + getattr(a, "details", []) + a.who + a.requirements + a.steps + a.fee + a.time + a.where
    return (not a.answer.strip()) or any(len(t) > 500 or _LOOP.search(t) for t in texts)
