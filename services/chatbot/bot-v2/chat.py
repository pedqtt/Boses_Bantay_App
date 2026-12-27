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


def is_tagalog(q):
    """Counts everyday Tagalog and English words, so a shared spelling (at, may, no) or a borrowed term does not decide alone."""
    words = _re.findall(r"[a-zñ']+", q.lower())
    tl, en = sum(w in _TL for w in words), sum(w in _EN for w in words)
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


def catalog(docs, limit=80):
    """Every section title once (no body text), so "what services are there" can name them all."""
    from langchain_core.documents import Document
    seen, out = set(), []
    for d in docs:
        title = d.metadata.get("heading") or ""
        key = _re.sub(r"[^a-zñ]", "", _re.sub(r"^(?:section|article|sec\.?)\s*\w+", "", title.lower()))
        if key and key not in seen:
            seen.add(key)
            out.append(Document(page_content=title, metadata=dict(d.metadata)))
    return out[:limit]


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
        doc = lambda r: Document(page_content=r["content"], metadata={"source": r["source"], "page": (r.get("page") or 1) - 1, "heading": r.get("heading")})
        return (lambda q, k: [doc(r) for r in supa.search(embed(q), "", k)]), (lambda: [doc(r) for r in supa.approved_pool()])
    from langchain_chroma import Chroma
    db = Chroma(persist_directory=config.DB_DIR, embedding_function=emb)
    def pool():
        got = db.get()
        return [Document(page_content=t, metadata=m or {}) for t, m in zip(got["documents"], got["metadatas"])]
    return (lambda q, k: db.similarity_search(q, k=k)), pool


_pool, _pool2 = ThreadPoolExecutor(4), ThreadPoolExecutor(4)  # two, so a search never waits for a place held by itself


def make_retriever(mode=None, k=None, expand=True):
    """Meaning search + keyword search (BM25), merged by rank (RRF). mode 'vector' = meaning only.
    expand: a best match that is one part of a longer section brings its other parts, so fee, steps and requirements stay together."""
    from rank_bm25 import BM25Okapi
    mode, k = mode or config.RETRIEVAL, k or config.TOP_K
    vector, load = _store()
    cache, ahead = {"at": 0.0}, {}

    def passages():  # re-read every 30 s, so an approval or removal takes effect without a restart
        if time.time() - cache["at"] > 30:
            docs = list({(d.metadata.get("source"), d.page_content): d for d in load()}.values())  # a file sent twice at the same moment is stored twice
            if not docs:
                raise NothingApproved
            toks = [_tokens(d.page_content) for d in docs]
            cache.update(at=time.time(), docs=docs, bm=BM25Okapi(toks) if any(toks) else None)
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
        q = " ".join([q] + [f"({t})" for t in aliases(q)])
        meaning = _pool2.submit(contextvars.copy_context().run, vector, q, 20)  # at the same time as reading the library
        docs, bm = passages()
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


def build(full=False):
    """Returns a runnable: question -> finished, laid-out answer text (the model only fills in facts; answer.py lays them out).
    full=True (mobile app): a dict with the text, the language and the cited passages."""
    import answer
    retriever = make_retriever()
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

    def finish(a, lang, docs, passages, q=""):
        if docs and not a.topics: answer.add_fees(a, q, passages, docs)
        note = answer.NOT_DECIDED[lang] if undecided(a, docs, passages) else ""
        if note: a.confirm = False
        text = answer.render(a, lang, passages)
        if note:
            body, mark, source = text.partition("\n\nSource: "); text = f"{body}\n\n{note}{mark}{source}"
        if not full:
            return text
        ids = [] if not docs or a.topics or answer.declines(a) else answer.cited(a, passages)
        return {"text": text, "language": lang, "sources": [{"document": tag(docs[int(n) - 1]).rsplit(" p.", 1)[0], "page": docs[int(n) - 1].metadata.get("page", 0) + 1,
                "excerpt": docs[int(n) - 1].page_content} for n in ids]}

    def run(q):
        q, tagalog = (q["question"], q["tagalog"]) if isinstance(q, dict) else (q, is_tagalog(q))
        lang = "tl" if tagalog else "en"
        small = is_smalltalk(q)
        overview = not small and is_overview(q)
        docs = [] if small else catalog(retriever.pool()) if overview else retriever(q)
        texts, uses = mark_uses(q, [] if overview else docs)
        ctx = "\n\n".join(f"({n}) {text}" for n, text in enumerate(texts or [d.page_content for d in docs], 1)) or "(no documents needed for this message)"
        rule = bool(docs) and not overview and answer.is_rule(q)
        passages = {str(n): (tag(d), d.page_content) for n, d in enumerate(docs, 1)}
        hint = "Answer in simple everyday Tagalog." if lang == "tl" else "Answer in English."
        same = aliases(q)
        prompt, structured = ways[rule]
        firm, looked = None, False
        nudge, best, short = (f"\n(In the documents this may be called: {'; '.join(same)}.)" if same and docs else "") + (USES if uses else ""), None, None
        early = printed_reason(docs) if rule else ""
        if early: nudge += answer.EARLY.format(line=early); looked = True
        for _ in range(4 if rule else 3):
            try:
                a = structured.invoke(prompt.invoke({"context": ctx, "question": q + nudge, "lang": hint}))
                if rule: a = a.full()
            except Exception:
                continue
            if answer.looks_broken(a):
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
                if firm: a.basis = firm.basis
                if docs and not rule and not short and not a.confirm and _HOWTO.search(q) and not answer.has_facts(a) and not answer.declines(a):
                    short = a  # a "how do I" answer without requirements, steps or fee: ask once for the full version
                    nudge += "\n(Also fill who, requirements, steps, fee, time and where with everything the passages state about this.)"
                    continue
                return finish(a, lang, docs, passages, q)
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
                return finish(a, lang, docs, passages, q)
        return {"text": answer.FALLBACK[lang], "language": lang, "sources": []} if full else answer.FALLBACK[lang]
    answers = RunnableLambda(run)
    object.__setattr__(answers, "pool", retriever.pool)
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


_cond = None


def in_context(question, history):
    """What the answer chain takes: the question made complete for the search, and the language to reply in.
    The rewriter often copies the language of the earlier chat, so the language comes from what the person typed."""
    full = standalone(question, history)
    marked = set(_re.findall(r"[a-zñ']+", question.lower())) & (_TL | _EN)
    return {"question": full, "tagalog": is_tagalog(question if marked else full)}


def standalone(question, history):
    """Rewrite a follow-up into a question that can be searched on its own, using the recent chat."""
    global _cond
    if not history or not needs_rewrite(question):
        return question
    if _cond is None:
        _cond = _llm(120)
    h = "\n".join(f"{'User' if m['role'] == 'user' else 'Bot'}: {m['content'].split(chr(10) + 'Source:')[0][:400]}" for m in history[-6:])
    p = ("Decide if the last question can be understood without the chat.\n"
         "- If it names its own subject (a person, position, service, place or thing), repeat it UNCHANGED, even when the chat was about something else.\n"
         "- If its subject is missing or is a word like it, that, yan, iyon, doon, naman, add the subject from the chat and change nothing else.\n"
         "Keep the language of the last question. Output only the question.\n\n"
         "Example chat: User: How much is a library card? -> last question: where do I get it? -> Where do I get a library card?\n"
         "Example chat: User: Magkano ang library card? -> last question: ano ang dadalhin? -> Ano ang dadalhin para sa library card?\n"
         "Example chat: User: Can I bring my cat to the park? -> last question: what is the fine? -> What is the fine for bringing my cat to the park?\n"
         "Example chat: User: How much is a library card? -> last question: Who is the principal? -> Who is the principal?\n\n"
         "Chat:\n" + h + "\n\nLast question: " + question + "\nQuestion:")
    try:
        out = _cond.invoke(p).content.strip().split("\n")[0].strip().strip('"')
        kept = set(_tokens(question)) <= set(_tokens(out))  # a rewrite may add the subject, never drop what the person asked about
        return out if kept and 3 < len(out) < 400 else question
    except Exception:
        return question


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
