"""Terminal RAG chatbot: python chat.py  (or python chat.py "question")"""
import re as _re
from collections import OrderedDict
import contextvars, sys, time
from concurrent.futures import ThreadPoolExecutor
from langchain_ollama import ChatOllama, OllamaEmbeddings
from langchain_core.runnables import RunnableLambda
from langchain_core.prompts import ChatPromptTemplate
import config

_TL = set("""ang ng mga sa ay si ni kay sina nina po opo ba ko mo ka ako ikaw siya kami tayo kayo sila namin natin ninyo nila akin iyo kanya
nang lang din rin daw raw pala naman eh kasi pero kung kapag pag para dahil hanggang tuwing ano anong sino saan kailan kelan paano pano magkano ilan ilang bakit alin
may meron mayroon wala walang hindi di huwag wag oo ito yan iyan iyon yun dito diyan doon dun pwede puwede pwedeng gusto kailangan dapat bawal libre bayad
kumusta kamusta musta salamat magandang bro sis ate kuya yung ung nung isang dalawa at na""".split())
_EN = set("""the a an is are was were do does did can could will would should what who whom where when why how which my your our their his her its i you we they he she it
of in on for to from with by at about if not no any there this that these those have has need get much many long may be and or""".split())


_TL_LIST, _EN_LIST = sorted(w for w in _TL if len(w) >= 5), sorted(w for w in _EN if len(w) >= 5)


def _counts(q):
    """(Tagalog words, English words) of a question. A word one or two letters off a common word still counts ("magkkano"), so a typo does not hide the language."""
    import difflib
    tl = en = 0
    for w in _re.findall(r"[a-zñ']+", q.lower()):
        if w in _TL: tl += 1
        elif w in _EN: en += 1
        elif len(w) >= 5 and (difflib.get_close_matches(w, _TL_LIST, 1, 0.84) or difflib.get_close_matches(w, _EN_LIST, 1, 0.84)):
            if difflib.get_close_matches(w, _TL_LIST, 1, 0.84): tl += 1
            else: en += 1
        elif (full := _texting(w, _TL | _EN)):
            if full in _TL: tl += 1
            else: en += 1
    return tl, en


def off_language(text, tagalog):
    """Is this reply plainly in the other language than the question? Needs several clear words, so names and borrowed terms never decide."""
    tl, en = _counts(_re.sub(r"[\d₱.,:;]+", " ", text))
    return (en >= 3 and tl == 0) if tagalog else (tl >= 3 and en == 0)


def is_tagalog(q, history=None):
    """Counts everyday Tagalog and English words, so a shared spelling (at, may, no) or a borrowed term does not decide alone.
    A very short or misspelled question with no clear words ("ilaw?") takes the language of the chat so far."""
    words = _re.findall(r"[a-zñ']+", q.lower())
    tl, en = _counts(q)
    if tl == en == 0:
        for m in reversed([m["content"] for m in (history or []) if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)]):
            if sum(_counts(m)): return is_tagalog(m)
        return False
    return tl > en or (tl == en and tl > 0 and not (words and words[0] in _EN))


_SMALL = set("""hello hi hey good morning afternoon evening day night kumusta musta po opo magandang umaga hapon gabi araw salamat thank thanks
you very much so who are what can do ka sino ano ang magagawa mo bye paalam ok okay sige ikaw u ako tulungan help me kamusta kumusta kamusta musta hoy uy hii helo halo good evening ingat nice""".split())


def is_smalltalk(q):
    """True only when EVERY word is a greeting / thanks / "who are you" word. Then no document search is needed and the
    model gets no context, so it has nothing to add. A real question that merely starts with "hello" still searches."""
    words = _re.findall(r"[a-z']+", q.lower())
    return 0 < len(words) <= 6 and all(w in _SMALL for w in words)


_OVERVIEW = _re.compile(r"\b(?:what|which|ano|anu|anong|ano-ano|list|ilista|saan)\b.*\b(?:services?|serbisyo|offer\w*|provid\w*|available|magagawa|maitutulong|documents?|dokumento|permits?|topics?|paksa)\b|\b(?:ano|what)\b.*\b(?:makuha|makukuha|get)\b.*\b(?:dito|here)\b|\bwhat (?:can|do) you (?:do|help|offer)\b|\b(?:mga )?(?:services?|serbisyo)\b.*\b(?:meron|mayroon|available|provided|inaalok)\b")
_NOT_OVERVIEW = _re.compile(r"\b(?:magkano|bayad|fee|how much|paano|pano|how do|how to|requirements?|kailangan|steps?|hakbang|gaano katagal|how long)\b")
_SUBJECT = _re.compile(r"\b(?:certificat\w*|sertipik\w*|clearances?|facilit\w*|pasilidad)\b")


def is_overview(q):
    """"What services do you provide?" style questions: answered from the list of all services, not from a few best matches."""
    ql = q.lower()
    # "What certificates are available?" names its own subject, so it needs the text of that section, not a list of titles.
    return bool(_OVERVIEW.search(ql)) and not _NOT_OVERVIEW.search(ql) and not _SUBJECT.search(ql)


_DECISION = _re.compile(r"\b(?:WHEREAS|NOW,? *THEREFORE|BE IT (?:RESOLVED|ORDAINED)|SAPAGKAT)\b")


def service_docs(docs):
    """Without resolutions and ordinances: their titles name a decision, not a service. If nothing else is there, everything stays."""
    decided = {d.metadata.get("source") for d in docs if _DECISION.search(d.page_content)}
    return [d for d in docs if d.metadata.get("source") not in decided] or docs


def catalog(docs, limit=80):
    """Every section title once (no body text), so "what services are there" can name them all."""
    from langchain_core.documents import Document
    docs = service_docs(docs)
    seen, out = set(), []
    for d in docs:
        title = d.metadata.get("heading") or ""
        key = _re.sub(r"[^a-zñ]", "", _re.sub(r"^(?:section|article|sec\.?)\s*\w+", "", title.lower()))
        if key and key not in seen:
            seen.add(key)
            out.append(Document(page_content=title, metadata=dict(d.metadata)))
    return out[:limit]


_TYPES = _re.compile(r"\b(?:types?|kinds?|uri|klase|klaseng|anong mga|ano-?ano(?:ng)?|list|ilista|available|different)\b", _re.I)
_PLAIN_ASK = set("""barangay brgy get gets getting kumuha makakuha kukuha pagkuha kuha apply applying mag-apply magpa file request process proseso kailangan requirements requirement steps step hakbang
here there dito diyan type types kind kinds uri klase klaseng list ilista available different meron available offer offers please help issue give paraan para kumuha secure obtain""".split())


def service_kinds(q, docs):
    """[(title, what it covers, document)] when the question names a service only by a word that several sections share ("clearance"),
    or asks what kinds of it there are. One answer to all of them would mix their requirements, so the person chooses first. Else []."""
    low, wants_list = q.lower(), bool(_TYPES.search(q))
    if not wants_list and not _HOWTO.search(q): return []
    place = {w for d in docs for w in _re.findall(r"[a-zñ]+", (_re.search(r"\(Barangay ([^)]+)\)", d.page_content) or [""])[0].lower())}
    asked = {w for w in _tokens(low) if w not in _PLAIN_ASK and w not in place and w not in _SMALL and not (len(w) < 4)}
    if not asked: return []
    found, plain = {}, " ".join(_re.findall(r"[a-zñ]+", low))
    for d in service_docs(docs):
        names = _re.search(r"Also referred to as: ([^\n]+)", d.page_content)
        if not wants_list and names and any(name.strip(" .").lower() in plain for name in names[1].split(",")): return []  # the document says which section this name belongs to
        title = _re.sub(r"^(?:section|article|sec\.?)\s*\w+[.:]?\s*[-–]?\s*", "", d.metadata.get("heading") or "", flags=_re.I)
        words = _re.findall(r"[a-zñ]+", title.lower())
        if words and all(any(t[:min(len(w), 7)] == w[:7] for t in words) for w in asked): found.setdefault(title, []).append(d)
    if len(found) < 2 and not (wants_list and found): return []
    out = []
    for title, parts in found.items():
        covers = ""
        for d in parts:
            m = _re.search(r"Section \w+\. (?:Coverage|Purposes?|Uses?)\b\.?(.*?)(?=^Section |\Z)", d.page_content, _re.I | _re.M | _re.S)
            if m:
                items = [i.split(":")[0].strip(" .\n") for i in m[1].split("•") if i.strip()]
                covers = ", ".join(_re.sub(r"\b[A-Z][a-z]+", lambda m: m[0].lower(), " ".join(i.split())) for i in items); break
        out.append((title, covers, parts[0]))
    return out if len(out) > 1 or out[0][1] else []


# Everyday words and the official terms documents use for the same thing. General barangay vocabulary, not tied to any document.
_ALIASES = [
    (r"(?:barangay )?(?:captain|kapitan\w*|chairman|kap)", "Punong Barangay"),
    (r"kagawad|councilor|konsehal", "Barangay Kagawad, Sangguniang Barangay"),
    (r"kalihim", "Barangay Secretary"), (r"ingat-?yaman", "Barangay Treasurer"),
    (r"[cs]edula|ctc", "Community Tax Certificate"),
    (r"(?:mag|i|pa|ma)?[ -]*(?:pa)?[ -]*reserve|(?:pag|mag)?(?:upa(?!ng)|renta|arkila)\w*", "rental, reservation"),
    (r"(?:i|mag|pag)?reklamo\w*", "complaint, blotter"), (r"away|kaaway|alitan", "dispute, mediation, Lupong Tagapamayapa"),
    (r"basura", "garbage, waste collection"), (r"multa", "fine, penalty"), (r"maingay|ingay", "noise"),
    (r"negosyo|tindahan", "business clearance, business permit"), (r"mahirap|walang pera", "indigency"),
    (r"trabaho", "employment, job seeker"), (r"brgy", "barangay"),
]


def aliases(q):
    """Official terms for the everyday words in the question, so the search and the model both recognise them."""
    low = q.lower()
    return [official for pat, official in _ALIASES if _re.search(rf"\b(?:{pat})\b", low) and official.lower() not in low]


_HOWTO = _re.compile(r"\b(?:paano|pano|how (?:do|can|to)|kumuha|makakuha|requirements?|kailangan ko|do i need|what do i need|apply|mag-?apply|dadalhin)\b|\b(?:can|may|could) (?:i|we|(?:non-?)?residents?)\b.{0,20}\b(?:rent|reserve|get|request)\b|\bp[uw]+ede\b.{0,25}\b(?:mag-?renta|mag-?rent|umupa|kumuha|mag-?reserve)\b", _re.I)


def _tokens(text):
    return [w for w in _re.findall(r"\w+", text.lower()) if w not in _TL and w not in _EN]


class NothingApproved(Exception):
    """No approved passage can be read, so any answer would wrongly say "not in the documents"."""


def _store():
    """(meaning search, all passages) for the chosen store. Everything after this point is the same for both."""
    from langchain_core.documents import Document
    emb = OllamaEmbeddings(model=config.EMBED_MODEL, base_url=config.OLLAMA_HOST, keep_alive=config.EMBED_KEEP)
    if config.VECTOR_STORE == "supabase":
        import supa
        def embed(q):
            try: return emb.embed_query(q)
            except Exception:  # Ollama sometimes fails to load the model when the graphics card is busy; the next try works
                time.sleep(2); return emb.embed_query(q)
        doc = lambda r: Document(page_content=r["content"], metadata={"source": r["source"], "page": (r.get("page") or 1) - 1, "heading": r.get("heading"), "version": r.get("version")})
        return (lambda q, k: [doc(r) for r in supa.search(embed(q), "", k)]), (lambda: [doc(r) for r in supa.approved_pool()])
    from langchain_chroma import Chroma
    db = Chroma(persist_directory=config.DB_DIR, embedding_function=emb)
    def pool():
        got = db.get()
        return [Document(page_content=t, metadata=m or {}) for t, m in zip(got["documents"], got["metadatas"])]
    return (lambda q, k: db.similarity_search(q, k=k)), pool


_pool, _pool2 = ThreadPoolExecutor(4), ThreadPoolExecutor(4)  # two, so a search never waits for a place held by itself


def trial_store(name, version):
    """A store that reads one document from another version, to try it before residents get it. Nothing is changed."""
    import json, numpy, supa
    from langchain_core.documents import Document
    rows = supa.trial_rows(name, version)
    if not any(r["source"] == name for r in rows): return None
    docs = [Document(page_content=r["content"], metadata={"source": r["source"], "page": (r.get("page") or 1) - 1, "heading": r.get("heading"), "version": r.get("version")}) for r in rows]
    table = numpy.array([json.loads(r["embedding"]) if isinstance(r["embedding"], str) else r["embedding"] for r in rows], dtype=float)
    table /= numpy.linalg.norm(table, axis=1, keepdims=True)
    emb = OllamaEmbeddings(model=config.EMBED_MODEL, base_url=config.OLLAMA_HOST, keep_alive=config.EMBED_KEEP)
    def vector(q, k):
        near = table @ numpy.array(emb.embed_query(q), dtype=float)
        return [docs[i] for i in numpy.argsort(-near)[:k]]
    return vector, lambda: docs


def _skeleton(w):
    """The first letter and the consonants: how people text ("mgkn" for "magkano", "hw mch" for "how much")."""
    return w[0] + _re.sub(r"[aeiouy]", "", w[1:])


_skeletons = {}


def _by_skeleton(known):
    if _skeletons.get("for") is not known:
        index = {}
        for w in known:
            if len(w) >= 3 and w.isalpha(): index.setdefault(_skeleton(w), set()).add(w)
        _skeletons.update({"for": known, "index": index})
    return _skeletons["index"]


def _texting(w, known):
    """The one known word that w is the consonants of, or ''. A word with many vowels is not texting."""
    if len(w) < 3 or sum(c in "aeiou" for c in w) > 0.34 * len(w): return ""
    found = _by_skeleton(known).get(_skeleton(w), set())
    return next(iter(found)) if len(found) == 1 else ""


def repair(q, known):
    """A word that is in no document and no common word list, but one or two letters from one that is, was probably a typo: "magkkano" -> "magkano".
    A word with the consonants of a known word and almost no vowels is texting: "mgkn" -> "magkano".
    The repaired words are added after the question (the typed ones stay), so a wrong guess never takes the person's own word away.
    Short words and anything with a digit are left alone."""
    import difflib
    extra = []
    for w in _re.findall(r"[^\W\d_]+", q.lower()):
        if w in known: continue
        near = [n for n in difflib.get_close_matches(w, known_list(known), 3, 0.86) if n[0] == w[0]] if len(w) >= 5 else []
        if near: extra.append(near[0])
        elif (full := _texting(w, known)): extra.append(full)
    return q + (" " + " ".join(extra) if extra else "")


_lists = {}


def known_list(known):
    """The known words as a sorted list, made once for each set."""
    if _lists.get("for") is not known: _lists.update({"for": known, "list": sorted(known)})
    return _lists["list"]


def calm(q):
    """The question as the search reads it. The meaning search is sensitive to capital letters: a question typed in capitals
    is pulled toward passages that are printed in capitals (resolutions, headings) instead of the passage about the matter.
    So a question that is mostly capitals is read in lower case, by the search and by the model."""
    letters = [c for c in q if c.isalpha()]
    if config.QUERY_CASE == "all" or (config.QUERY_CASE == "shout" and len(letters) >= 2 and sum(c.isupper() for c in letters) > len(letters) / 2):
        return q.lower()
    return q


_NAMED = _re.compile(r"\b(resolution|resolusyon|ordinance|ordinansa)\s*(?:no\.?|number|blg\.?|#)?\s*(\d{1,4}(?:-\d+)*)", _re.I)


def named_paper(q, docs):
    """The documents a question names by number ("Resolution 357"). Their neighbours look alike, so the search must not mix them."""
    found = set()
    for kind, number in _NAMED.findall(q):
        word = "resolution" if kind.lower().startswith("resol") else "ordinance"
        pattern = _re.compile(rf"\b{word}\s+no\.?\s*{_re.escape(number)}\b", _re.I)
        found |= {d.metadata.get("source") for d in docs if pattern.search(d.page_content) or pattern.search(d.metadata.get("source") or "")}
    return found


def make_retriever(mode=None, k=None, expand=True, store=None):
    """Meaning search + keyword search (BM25), merged by rank (RRF). mode 'vector' = meaning only.
    expand: a best match that is one part of a longer section brings its other parts, so fee, steps and requirements stay together."""
    from rank_bm25 import BM25Okapi
    mode, k = mode or config.RETRIEVAL, k or config.TOP_K
    vector, load = store or _store()
    cache, ahead = {"at": 0.0}, {}

    def passages():  # re-read every 30 s, so an approval or removal takes effect without a restart
        if time.time() - cache["at"] > 30:
            docs = list({(d.metadata.get("source"), d.page_content): d for d in load()}.values())  # a file sent twice at the same moment is stored twice
            if not docs:
                raise NothingApproved
            toks = [_tokens(d.page_content) for d in docs]
            cache.update(at=time.time(), docs=docs, bm=BM25Okapi(toks) if any(toks) else None, words={w for t in toks for w in t if len(w) > 3} | _TL | _EN)
        return cache["docs"], cache["bm"]

    def retrieve(q):
        at, early = ahead.pop(q, (0, None))  # the search may have been started while the question was still being checked
        if early and time.time() - at < 20:
            try: return early.result()
            except Exception: pass
        return find(q)

    def start(q):
        """Begins the search for a question that is about to be asked."""
        while len(ahead) > 20: ahead.pop(next(iter(ahead)), None)
        ahead[q] = (time.time(), _pool.submit(contextvars.copy_context().run, find, q))

    def find(q):
        docs, bm = passages()
        q = repair(calm(q), cache["words"])
        q = " ".join([q] + [f"({t})" for t in aliases(q)])
        meaning = _pool2.submit(contextvars.copy_context().run, vector, q, 20)  # at the same time as reading the library
        ranks = {}
        for r, d in enumerate({d.page_content: d for d in meaning.result()}.values()):  # a part stored twice must not count twice
            ranks.setdefault(d.page_content, [d, 0])[1] += 1 / (20 + r)
        words = _tokens(q)
        if mode != "vector" and bm and words:
            sc = bm.get_scores(words)
            for r, i in enumerate(sorted(range(len(docs)), key=lambda i: -sc[i])[:20]):
                if sc[i] > 0:  # meaning counts a bit more: many questions are Tagalog over English documents
                    ranks.setdefault(docs[i].page_content, [docs[i], 0])[1] += 0.6 / (20 + r)
        hits = [d for d, _ in sorted(ranks.values(), key=lambda x: -x[1])[:k]]
        only = named_paper(q, docs)
        if only:  # that document alone: its parts that match best first, then the rest of it, as far as there is room
            best = [d for d, _ in sorted(ranks.values(), key=lambda x: -x[1]) if d.metadata.get("source") in only]
            used, fit, seen = 0, [], set()
            for p in best + [d for d in docs if d.metadata.get("source") in only]:
                if p.page_content not in seen and used + len(p.page_content) <= config.CTX_CHARS:
                    seen.add(p.page_content); fit.append(p); used += len(p.page_content)
            return fit
        if not expand:
            return hits
        out, seen, extra = [], set(), 0
        for n, d in enumerate(hits):
            group = [d]
            if n < config.EXPAND_TOP and d.metadata.get("heading"):
                same = [p for p in docs if (p.metadata.get("heading"), p.metadata.get("source")) == (d.metadata["heading"], d.metadata.get("source")) and p.page_content != d.page_content]
                group += same[:max(0, config.EXPAND_MAX - extra)]
                extra += len(group) - 1
            for p in group:
                if p.page_content not in seen:
                    seen.add(p.page_content); out.append(p)
        used, fit = 0, []
        for p in out:  # best first, within the space the model has
            if used + len(p.page_content) <= config.CTX_CHARS:
                fit.append(p); used += len(p.page_content)
        return fit
    retrieve.pool, retrieve.start = (lambda: passages()[0]), start
    return retrieve


_CERT = _re.compile(r"certif|sertipik|clearance|indigency|residency|katibayan|patunay|papel", _re.I)
_COVERAGE = _re.compile(r"(^Section \w+\. (?:Coverage|Purposes?|Uses?)\b.*?$)(.*?)(?=^Section |\Z)", _re.I | _re.M | _re.S)
_USE = _re.compile(r"^([•\-*] )(?![^:\n]*certif)([^:\n]{3,60}): (?![^\n]*(?:₱|\d))(.+)$", _re.M)
USES = """
(A line marked USED FOR says why people need that certificate. The barangay gives the certificate only. If this question asks for one of those things itself, `answer` says that the documents do not say the barangay gives it, but it can give the certificate needed for it. In Tagalog: "Walang nakasaad sa mga dokumento na nagbibigay nito ang barangay, pero puwede itong magbigay ng certificate na kailangan para dito." Do not say that the barangay does not give it, as the documents do not say.)"""


# A question about one of these is never about what a certificate is for, even when the certificate section is the nearest one found.
_NOT_USES = {"Garbage and cleanliness", "Facility rental", "Complaints and blotter", "Community tax (cedula)", "Business permit", "Officials and office hours"}


def mark_uses(question, docs):
    """The passages as the model reads them, and whether any was marked.
    A certificate section lists what each certificate is for ("Indigency: burial assistance"), and the model read that as help the barangay gives.
    So those lines are marked, but only when that section is the best match for a question that does not ask for a certificate.
    Every other question reads the document as it is. The source shown to people never changes."""
    texts = [d.page_content for d in docs]
    import insights
    if not docs or insights.topic_of(question) in _NOT_USES or _CERT.search(question) or not _CERT.search(docs[0].metadata.get("heading") or ""): return texts, False
    mark = lambda part: part[1] + _USE.sub(lambda use: f"{use[1]}{use[2]} certificate. USED FOR (not given by the barangay): {use[3]}", part[2])
    marked = [_COVERAGE.sub(mark, text) if _CERT.search(d.metadata.get("heading") or "") else text for d, text in zip(docs, texts)]
    best = docs[0].metadata.get("heading")  # a long section is stored in parts, and any part of it may be the best match
    return (marked, True) if any(new != old and d.metadata.get("heading") == best for d, new, old in zip(docs, marked, texts)) else (texts, False)


recent = OrderedDict()  # what the model read for the latest answers, so follow-up questions need no second search


def next_questions(question, said, tagalog):
    """Questions to ask next, each with the words that answer it. suggest.py tries them on the bot before they are shown."""
    import answer
    kept = recent.get(question)
    if not kept: return []
    messages, context = kept
    try: found = _llm(320).with_structured_output(answer.Nexts).invoke(messages + [("ai", said), ("human", answer.ASK_NEXT.format(lang="Write the questions in simple everyday Tagalog." if tagalog else "Write the questions in English."))])
    except Exception: return []
    return answer.useful_next(found.questions, question, said, context, 4)


def build(full=False, store=None):
    """Returns a runnable: question -> finished, laid-out answer text (the model only fills in facts; answer.py lays them out).
    full=True (mobile app): a dict with the text, the language and the cited passages."""
    import answer
    retriever = make_retriever(store=store)
    llm = _llm(900)
    for _ in range(3):  # a model sometimes fails its first load on this GPU; a retry works
        try:
            llm.invoke("hi")
            break
        except Exception:
            time.sleep(2)
    ways = {rule: (ChatPromptTemplate.from_messages([("system", system), ("human", "{question}\n\n({lang})")]), llm.with_structured_output(shape))
            for rule, system, shape in ((False, answer.SYSTEM, answer.Answer), (True, answer.SYSTEM_RULE, answer.RuleAnswer))}

    def tag(d):
        return f"{_re.split(r'[\\/]', d.metadata.get('source', '?'))[-1]} p.{d.metadata.get('page', 0) + 1}"

    def close_to(a, docs, passages, rule):
        """The text of the sections the answer came from. For a rule: the whole resolution or ordinance, as its parts belong together."""
        place = lambda d: (d.metadata.get("source"), "" if rule else d.metadata.get("heading"))
        used = {place(docs[int(n) - 1]) for n in answer.cited(a, passages)}
        return "\n\n".join(f"({n}) {d.page_content}" for n, d in enumerate([d for d in docs if place(d) in used] or docs, 1))

    def printed_reason(docs):
        """The penalty line of these passages, when its document prints it only as a reason."""
        for d in docs:
            line = answer.printed_sanction([d.page_content])
            if line: return line if answer.only_a_reason(line, [p.page_content for p in retriever.pool() if p.metadata.get("source") == d.metadata.get("source")]) else ""
        return ""

    def undecided(a, docs, passages):
        """The penalty in this reply is printed only among the reasons of its document."""
        if not getattr(a, "basis", "") or answer.declines(a): return False
        files = {docs[int(n) - 1].metadata.get("source") for n in answer.cited(a, passages)}
        return answer.only_a_reason(a.basis, [d.page_content for d in retriever.pool() if d.metadata.get("source") in files])

    def as_rule(a, docs, passages):
        """What was decided, when this reply states as a rule something its document only gives as a reason."""
        if not docs or answer.declines(a): return ""
        files = {docs[int(n) - 1].metadata.get("source") for n in answer.cited(a, passages)}
        said = " ".join([a.answer, *getattr(a, "details", []), *a.who, *a.requirements, *a.steps, *a.where])
        text_of = lambda names: [d.page_content for d in retriever.pool() if d.metadata.get("source") in names]
        decided = answer.reason_only(said, text_of(files))
        if decided or not answer.PENALTY.search(said) or any(answer.PENALTY.search(t) for t in text_of(files)): return decided
        # a punishment that the cited document never prints came from another passage: look at each of the others
        return next((found for name in {d.metadata.get("source") for d in docs} - files if (found := answer.reason_only(said, text_of({name})))), "")

    def list_kinds(found, lang):
        """The kinds of one service, each with what it covers, and a question which one is needed. Needs no model."""
        import messages
        files = {}
        for _, _, d in found: name, page = tag(d).rsplit(" p.", 1); files.setdefault(name, set()).add(int(page))
        text = "\n".join([messages.KINDS[lang], "", *(f"- **{title}**" + (f": {covers}" if covers else "") for title, covers, _ in found), "",
                          f"{messages.WHICH[lang]} {messages.NOT_LISTED[lang]}", "", "Source: " + "; ".join(f"{f} " + ", ".join(f"p.{p}" for p in sorted(ps)) for f, ps in files.items())])
        if not full: return text
        return {"text": text, "language": lang, "sources": [{"document": tag(d).rsplit(" p.", 1)[0], "page": d.metadata.get("page", 0) + 1, "excerpt": d.page_content} for _, _, d in found]}

    def finish(a, lang, docs, passages, q="", want=(), rest=()):
        if docs and not answer.declines(a) and lookup_person(q) and not grounded_person(" ".join([a.answer, *a.who, *a.where]), q, retriever.pool()):
            a = answer.Answer(answer=answer.NOT_STATED[lang])  # no document prints this person next to this role: never a guess
        if docs and answer.declines(a) and off_language(a.answer, lang == "tl"):
            a.answer, a.confirm = answer.NOT_STATED[lang], False  # "not stated" in the language of the question, whatever the model wrote
        if docs and not a.topics: answer.add_fees(a, q, passages, docs)
        note = answer.NOT_DECIDED[lang] if undecided(a, docs, passages) or as_rule(a, docs, passages) else ""
        if note: a.confirm = False
        text = answer.render(a, lang, passages, q, want, rest)
        if note:
            body, mark, source = text.partition("\n\nSource: "); text = f"{body}\n\n{note}{mark}{source}"
        if not full:
            return text
        ids = [] if not docs or a.topics or answer.declines(a) else answer.cited(a, passages)
        return {"text": text, "language": lang, "sources": [{"document": tag(docs[int(n) - 1]).rsplit(" p.", 1)[0], "page": docs[int(n) - 1].metadata.get("page", 0) + 1,
                "excerpt": docs[int(n) - 1].page_content} for n in ids]}

    def run(q):
        want, rest = (q.get("want") or (), q.get("rest") or ()) if isinstance(q, dict) else ((), ())
        q, tagalog = (q["question"], q["tagalog"]) if isinstance(q, dict) else (q, is_tagalog(q))
        q = calm(q)  # a question typed in capitals reads (and is searched) as normal text
        lang = "tl" if tagalog else "en"
        small = is_smalltalk(q)
        found = [] if small or want else service_kinds(q, retriever.pool())
        if found: return list_kinds(found, lang)
        overview = not small and not want and is_overview(q)
        docs = [] if small else catalog(retriever.pool()) if overview else retriever(q)
        texts, uses = mark_uses(q, [] if overview else docs)
        ctx = "\n\n".join(f"({n}) {text}" for n, text in enumerate(texts or [d.page_content for d in docs], 1)) or "(no documents needed for this message)"
        rule = bool(docs) and not overview and not want and answer.is_rule(q)
        passages = {str(n): (tag(d), d.page_content) for n, d in enumerate(docs, 1)}
        hint = "Answer in simple everyday Tagalog." if lang == "tl" else "Answer in English."
        same = aliases(q)
        prompt, structured = ways[rule]
        firm, looked, split, wrong_tongue = None, False, False, False
        nudge, best, short = (f"\n(In the documents this may be called: {'; '.join(same)}.)" if same and docs else "") + (USES if uses else ""), None, None
        if docs and not overview and not rule: nudge += answer.ask_wanted(want) if want else answer.only_asked(q)
        early = printed_reason(docs) if rule else ""
        if early: nudge += answer.EARLY.format(line=early); looked = True
        for _ in range(4 if rule else 3):
            try:
                a = structured.invoke(prompt.invoke({"context": ctx, "question": q + nudge, "lang": hint}))
                if rule: a = a.full()
            except Exception:
                continue
            if answer.looks_broken(a):
                if answer.too_long(a): nudge += answer.SHORTER
                continue
            if docs and not wrong_tongue and off_language(a.answer, lang == "tl") and not answer.declines(a):
                wrong_tongue = True; nudge += f"\n(Write the whole reply in {'Tagalog' if lang == 'tl' else 'English'}, in every field.)"
                continue
            if not overview:
                a.topics = []  # a list of services is only for "what services do you have" questions
            if not docs:
                a.confirm, a.sources = False, []  # small talk: nothing to confirm or cite
            wrong = answer.ungrounded(a, ctx + "\n" + q) if docs else []
            if docs and not overview and not answer.declines(a):
                near = close_to(a, docs, passages, rule)  # follow-up questions come only from the part the answer used, so they stay on the matter
                recent[q] = (prompt.invoke({"context": near, "question": q, "lang": hint}).to_messages(), near)
                while len(recent) > 40: recent.popitem(last=False)
            if not wrong:
                if rule and not looked and not a.basis and (answer.declines(a) or answer._DECLINE.search(a.answer)) and (line := answer.printed_sanction([d.page_content for d in docs])):
                    looked = True; nudge += answer.LOOK_AGAIN.format(line=line)
                    continue
                if rule and not a.basis and not answer.declines(a): a.basis = answer.basis_of(a, [d.page_content for d in docs])
                if not firm and undecided(a, docs, passages) and not (early and not answer._FIRM.search(a.answer)):
                    firm = a; nudge += answer.REWORD.format(line=" ".join(a.basis.split())[:400])  # said as a rule in force: ask once for careful words
                    continue
                if firm and getattr(firm, "basis", ""): a.basis = firm.basis
                if not firm and (decided := as_rule(a, docs, passages)):
                    firm = a; nudge += answer.REASONS_ONLY.format(decided=decided)
                    if line := answer.printed_sanction([d.page_content for d in docs if answer._REASON.search(d.page_content)]): nudge += answer.REASON_PENALTY.format(line=answer._calm(line))  # a reason said as a rule: ask once for what was decided
                    continue
                if docs and not overview and not split and (line := answer.false_split(a, q, [d.page_content for d in docs])):
                    split = True; nudge += answer.NO_SPLIT.format(line=line)  # one more try, only when a fee is split by a case the line does not name
                    continue
                if docs and not rule and not want and not short and not a.confirm and _HOWTO.search(q) and not answer.has_facts(a) and not answer.declines(a):
                    short = a  # a "how do I" answer without requirements, steps or fee: ask once for the full version
                    nudge += "\n(Also fill who, requirements, steps, fee, time and where with everything the passages state about this.)"
                    continue
                return finish(a, lang, docs, passages, q, want, rest)
            if short:
                break
            best = best or (a, wrong)
            nudge += "\n(Use only numbers, amounts, dates and times that are printed in the context.)"
        if firm: return finish(firm, lang, docs, passages, q)
        if short:
            return finish(short, lang, docs, passages, q)
        if best:  # still a number the documents do not contain: leave that part out and say to confirm
            a = answer.drop_ungrounded(*best)
            if a:
                return finish(a, lang, docs, passages, q, want, rest)
        if docs and lookup_person(q): return finish(answer.Answer(answer=answer.NOT_STATED[lang]), lang, docs, passages, q)
        return {"text": answer.FALLBACK[lang], "language": lang, "sources": []} if full else answer.FALLBACK[lang]
    answers = RunnableLambda(run)
    object.__setattr__(answers, "pool", retriever.pool)
    object.__setattr__(answers, "search", retriever)
    object.__setattr__(answers, "start", lambda q: None if is_smalltalk(q) or is_overview(q) else retriever.start(q))
    return answers


class GiveWay(BaseException):
    """Work in the background stops at once, because a person is waiting. Not an Exception, so no retry swallows it."""


give_way = contextvars.ContextVar("give_way", default=None)  # set for work in the background: says whether it must stop now


class _Model(ChatOllama):
    """Closing the stream makes Ollama stop writing, so the graphics card is free for the person's question."""
    def _create_chat_stream(self, *args, **kwargs):
        stop, stream = give_way.get(), super()._create_chat_stream(*args, **kwargs)
        try:
            for part in stream:
                if stop and stop(): raise GiveWay
                yield part
        finally: stream.close()


def _llm(limit):
    return _Model(model=config.CHAT_MODEL, base_url=config.OLLAMA_HOST, temperature=0, reasoning=config.think(), num_predict=limit,
                      num_ctx=config.NUM_CTX, keep_alive=config.KEEP_ALIVE, **config.extra_options())


_REF = set("yan iyan iyon iyun yun yon doon dun dito nito niyan niya noon that it those them this there then eh edi".split())
_STARTS = ("and ", "eh ", "how about", "what about", "kung ", "paano naman", "pano naman", "e ", "tapos", "at ")




def needs_rewrite(q):
    """Clear, complete questions are answered on their own, so an earlier topic never leaks in. Short or pointing ones
    ("how much is that?", "what should I bring?", "eh sa non-residents?") go to the rewriter, which may leave them unchanged."""
    words = _re.findall(r"[a-zñ']+", q.lower())
    if is_smalltalk(q) or is_overview(q):
        return False
    if words and words[0] in ("sino", "who") and _tokens(q) and not set(words) & _REF:
        return False  # "Who is the doctor?" names a role, so it stands on its own
    return bool(set(words) & _REF) or q.lower().strip().startswith(_STARTS) or len(words) <= 3 or (len(_tokens(q)) <= 2 and len(words) <= 9)


_LOOKUP = _re.compile(r"^\W*(?:who(?: is| are|'s)|sino(?: po)?(?: ang| si| sina)?)\s+(?:the |ang |si |sina |mga )?(?:current |kasalukuyang )?((?:[\w'.-]+\s*){1,3})\??\s*$", _re.I)


def lookup_person(q):
    """"Who is the treasurer?" / "sino ang kagawad?": asks for the person who holds a role, in a few words. A longer question ("who signs the clearance?") is not this."""
    m = _LOOKUP.match(q.strip())
    return bool(m) and not _re.match(r"(?:can|may|should|must|do|does|puwede|pwede|maaari|ba|you|ka)\b", m.group(1).strip(), _re.I)


def grounded_person(text, q, passages):
    """Does a document print the person this reply names next to the role that was asked for? A name is a capitalised word that is rare in the documents
    and never written in lower case there. Used so that "who is the treasurer?" is never answered with somebody else's name, or with a list of roles."""
    texts = [p.page_content for p in passages]
    low = {w for t in texts for w in _re.findall(r"\b[a-zñ]{3,}\b", t)} | _TL | _EN
    df = lambda w: sum(w.lower() in t.lower() for t in texts)
    asked = {w for w in _re.findall(r"[a-zñ]{4,}", q.lower()) } - _TL - _EN - {"current", "kasalukuyang"}
    asked |= {w for a in aliases(q) for w in _re.findall(r"[a-zñ]{4,}", a.lower())}
    roles = {w for w in asked if df(w) <= max(3, len(texts) * 0.4)}
    runs = _re.findall(r"(?:[A-ZÑ][a-zñ]{2,}\.?\s+(?:[A-Z]\.\s+)*)+[A-ZÑ][a-zñ]{3,}", text)  # two or more capitalised words together, as a person's name is written
    names = {w for run in runs for w in _re.findall(r"[A-ZÑ][a-zñ]{3,}", run) if w.lower() not in low and w.lower() not in asked and 1 <= df(w) <= 3}
    if not names or not roles: return False
    for t in texts:
        # a line goes on in the next one only when that starts in lower case ("The Barangay Secretary" / "is Raul H. Silvestre.")
        t = _re.sub(r"\n(?=[a-zñ])", " ", t)
        for line in t.split("\n"):
            for part in _re.split(r"(?<!\s[A-Z])\.\s+|[;•]", line):  # a full stop after an initial is not the end of a sentence
                lp = part.lower()
                if any(r[:6] in lp for r in roles) and any(n in part for n in names): return True
    return False


_cond = None


def tidy(q):
    """The question with typos and texting spellings of everyday words put right ("magkkano" -> "magkano", "mgkn" -> "magkano"),
    so the language, the follow-up check and the rewriter see words they know. Only words close to the common word lists are changed."""
    import difflib
    def fix(m):
        w = m.group(0); low = w.lower()
        if low in _TL or low in _EN: return w
        near = [n for n in difflib.get_close_matches(low, _TL_LIST + _EN_LIST, 2, 0.88) if n[0] == low[0]] if len(low) >= 5 else []
        return near[0] if near else (_texting(low, _TL | _EN) or w)
    return _re.sub(r"[^\W\d_]+", fix, q)


def in_context(question, history):
    """What the answer chain takes: the question made complete for the search, and the language to reply in.
    The rewriter often copies the language of the earlier chat, so the language comes from what the person typed."""
    import followup, messages
    turn = followup.read(question, history)
    if turn and turn["do"] == "ask": question, turn = turn["text"], None
    if turn:
        tagalog = is_tagalog(question, history) if not turn["lang"] or (len(question.split()) > 2 and sum(_counts(question))) else turn["lang"] == "tl"
        lang = "tl" if tagalog else "en"
        line = {"no": messages.DECLINED, "what": messages.WHAT_ELSE, "again": messages.WHICH}.get(turn["do"])
        if line: return {"question": question, "tagalog": tagalog, "say": line[lang]}
        subject = completed(history, turn["turn"])
        if subject:
            full = picked(subject, turn["choice"], tagalog) if turn["do"] == "pick" else asking_for(subject, turn["want"], lang)
            _keep_resolved(history, question, full)
            if turn["do"] == "pick":  # the choice also completes the question that was asked, so "how much is it?" later means this kind
                places = [i for i, m in enumerate(history) if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)]
                _keep_resolved(history[:places[turn["turn"]]], history[places[turn["turn"]]]["content"], full)
            return {"question": full, "tagalog": tagalog, **({"want": turn["want"], "rest": turn["rest"]} if turn["do"] == "give" else {})}
    question = tidy(question)
    full = standalone(question, history)
    return {"question": full, "tagalog": is_tagalog(question, history)}


def completed(history, n):
    """Question number n of this chat, made complete. Worked out again when this computer did not answer it itself."""
    places = [i for i, m in enumerate(history) if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)]
    if not 0 <= n < len(places): return ""
    typed = history[places[n]]["content"]
    return _resolved.get(_chat_key([history[i]["content"] for i in places[:n]], typed)) or in_context(typed, history[:places[n]])["question"]


def picked(subject, choice, tagalog):
    """The first question, about the kind the person chose."""
    import answer
    word = next((w for w in _tokens(subject) if w not in _PLAIN_ASK and w not in _SMALL and len(w) >= 4), "")
    whole = not word or word[:7] in choice.lower()  # "Business clearances and permits" says it all; "construction" needs "clearance"
    name = choice.lower() if whole else f"{word} para sa {choice}" if tagalog else f"a {word} for {choice}"
    facts = answer.narrow(subject)
    if facts and not _TYPES.search(subject):
        facts = answer.joined(facts, "tl" if tagalog else "en") if all(k in answer._OFFER["en"] for k in facts) else ""
        if facts: return f"Ano ang {facts} para sa {name}?" if tagalog else f"What are {facts} for {name}?"
    return f"Paano kumuha ng {name}?" if tagalog else f"How do I get {name}?"


def asking_for(subject, want, lang):
    """The earlier question, now for the facts that were offered: "Magkano ang business permit?" -> "Ano ang requirements at steps para sa business permit?" """
    global _cond
    import answer, followup, difflib
    facts = answer.joined(want, lang)
    plain = f"{facts[0].upper()}{facts[1:]}{' para sa' if lang == 'tl' else ' for'}: {subject}"
    core = [w for w in followup._split(subject)[2] if w in _tokens(subject)]  # what the question is about, without the words for the facts
    try:
        if _cond is None: _cond = _llm(120)
        out = _cond.invoke("Rewrite the question so that it asks only for the wanted facts, about the same service. Keep every word that says which service, item or person it is about. "
                           f"Write it in {'simple Tagalog' if lang == 'tl' else 'English'}. Output only the question.\n\n"
                           "Example: question: How much is a library card for kids? | wanted: the requirements and the steps -> What are the requirements and the steps for a library card for kids?\n"
                           "Example: question: Magkano ang library card? | wanted: requirements at steps -> Ano ang requirements at steps para sa library card?\n\n"
                           f"question: {subject} | wanted: {facts} ->").content.strip().split("\n")[0].strip().strip('"')
        have = set(_tokens(out))
        if 5 < len(out) < 300 and set(want) <= set(followup.kinds_in(out)) and all(w in have or difflib.get_close_matches(w, have, 1, 0.8) for w in core): return out
    except Exception: pass
    return plain


_resolved = OrderedDict()  # (the chat so far, a question as typed) -> that question made complete, so a later follow-up sees the subject, not just "magkano?"
FOLLOW_UP_TURNS = 10  # the chat keeps up to this many earlier questions (the phone sends at most this many)


def _chat_key(before, question):
    """Names a question together with the questions before it, so the same two words in another chat never find this one."""
    import hashlib
    return hashlib.sha256("\x00".join([*before, question]).encode()).hexdigest()


def earlier_questions(question, history, keep=FOLLOW_UP_TURNS):
    """The earlier questions of this chat that can matter for this one, oldest first, each made complete.
    The last 3 always (a follow-up nearly always points there), and of the older ones up to 2 that share a word with it.
    The bot's own answers are not sent: they only invite the rewriter to borrow a name or an item from the answer instead of the topic."""
    raw = [m["content"] for m in history if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)]
    import followup
    asked = [_resolved.get(_chat_key(raw[:i], a)) or a for i, a in enumerate(raw)]
    asked = [a for a in asked if followup._split(a)[2] or followup.kinds_in(a)][-keep:]  # a bare "yes" or "hindi na po" has no subject to give
    if len(asked) > 1 and not followup._split(question)[2]: return asked[-1:]  # only "magkano?": about the last thing asked, never an older one
    mine = set(_tokens(question))
    older = [a for a in asked[:-3] if mine & set(_tokens(a))][-2:]
    return older + asked[-3:]


def standalone(question, history):
    """Rewrite a follow-up into a question that can be searched on its own, using the recent chat."""
    global _cond
    if not history or not needs_rewrite(question):
        return question
    if _cond is None:
        _cond = _llm(120)
    h = "\n".join(f"- {a[:300]}" for a in earlier_questions(question, history))
    if not h:
        return question
    p = ("Earlier questions of the same chat are listed first (oldest first), then the last question.\n"
         "Decide if the last question can be understood without them.\n"
         "- If it names its own subject (a person, position, service, place or thing), repeat it UNCHANGED, even when the chat was about something else.\n"
         "- If its subject is missing or is a word like it, that, yan, iyon, doon, naman, add the subject of the most recent earlier question that has one. Keep what the last question asks for (price, steps, requirements, time) and change nothing else.\n"
         "- Add the main thing the chat is about (the service or item), not a case or option that a later question only added (renewal, senior, resident, kids).\n"
         "Keep the language of the last question. Output only the question.\n\n"
         "Example: earlier: How much is a library card? -> last question: where do I get it? -> Where do I get a library card?\n"
         "Example: earlier: Magkano ang library card? / ano ang dadalhin? -> last question: magkano? -> Magkano ang library card?\n"
         "Example: earlier: Can I bring my cat to the park? -> last question: what is the fine? -> What is the fine for bringing my cat to the park?\n"
         "Example: earlier: How much is a library card? / and for seniors? -> last question: what do I need? -> What do I need for a library card?\n"
         "Example: earlier: How much is the museum ticket? -> last question: and for students? -> How much is the museum ticket for students?\n"
         "Example: earlier: Magkano ang library card? -> last question: e para sa bata? -> Magkano ang library card para sa bata?\n"
         "Example: earlier: How much is a library card? / Who is the principal? -> last question: how much is the pool pass? -> how much is the pool pass?\n\n"
         "Earlier questions:\n" + h + "\n\nLast question: " + question + "\nQuestion:")
    try:
        out = _cond.invoke(p).content.strip().split("\n")[0].strip().strip('"')
        have = set(_tokens(out))
        import difflib
        kept = all(w in have or difflib.get_close_matches(w, have, 1, 0.8) for w in _tokens(question))  # a rewrite may add the subject or repair a typo, never drop what the person asked about
        done = out if kept and 3 < len(out) < 400 else question
    except Exception:
        return question
    _keep_resolved(history, question, done)
    return done


def _keep_resolved(history, question, done):
    _resolved[_chat_key([m["content"] for m in history if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)], question)] = done
    while len(_resolved) > 300: _resolved.popitem(last=False)


if __name__ == "__main__":
    chain = build()
    hist = []

    def ask(q):
        sq = in_context(q, hist)
        out = ""
        for tok in chain.stream(sq):
            out += tok
            print(tok, end="", flush=True)
        print("\n")
        hist.extend([{"role": "user", "content": q}, {"role": "assistant", "content": out}])
    if len(sys.argv) > 1:
        ask(" ".join(sys.argv[1:]))
    else:
        while (q := input("Tanong> ").strip()) not in ("", "exit", "quit"):
            ask(q)
