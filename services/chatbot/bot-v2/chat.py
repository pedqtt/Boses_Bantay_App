"""Terminal RAG chatbot: python chat.py  (or python chat.py "question")"""
import re as _re
import sys, time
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


def is_overview(q):
    """"What services do you provide?" style questions: answered from the list of all services, not from a few best matches."""
    ql = q.lower()
    return bool(_OVERVIEW.search(ql)) and not _NOT_OVERVIEW.search(ql)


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


# Example questions for an empty chat, each with a word its section title must have.
_STARTERS = [("How do I get a barangay certificate?", "certification"), ("How do I apply for a business clearance?", "business"),
             ("How much is a cedula?", "community tax"), ("How do I file a complaint?", "complaint"),
             ("How do I rent a barangay facility?", "rental"), ("How do I get a building or construction permit?", "other clearances"),
             ("How do I ask for medical help?", "medical"), ("When is garbage collected?", "garbage")]


def starters(rows, limit=4):
    """The examples the documents can answer. They rotate every day, so different services are seen."""
    titles = " | ".join({(r.get("heading") or "").lower() for r in rows})
    found = [q for q, word in _STARTERS if word in titles]
    day = int(time.time() // 86400) % max(1, len(found))
    return (found[day:] + found[:day])[:limit]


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


_HOWTO = _re.compile(r"\b(?:paano|pano|how (?:do|can|to)|kumuha|makakuha|requirements?|kailangan ko|do i need|what do i need|apply|mag-?apply|dadalhin)\b", _re.I)


def _tokens(text):
    return [w for w in _re.findall(r"\w+", text.lower()) if w not in _TL and w not in _EN]


class NothingApproved(Exception):
    """No approved passage can be read, so any answer would wrongly say "not in the documents"."""


def _store():
    """(meaning search, all passages) for the chosen store. Everything after this point is the same for both."""
    from langchain_core.documents import Document
    emb = OllamaEmbeddings(model=config.EMBED_MODEL, base_url=config.OLLAMA_HOST)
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


def make_retriever(mode=None, k=None, expand=True):
    """Meaning search + keyword search (BM25), merged by rank (RRF). mode 'vector' = meaning only.
    expand: a best match that is one part of a longer section brings its other parts, so fee, steps and requirements stay together."""
    from rank_bm25 import BM25Okapi
    mode, k = mode or config.RETRIEVAL, k or config.TOP_K
    vector, load = _store()
    cache = {"at": 0.0}

    def passages():  # re-read every 30 s, so an approval or removal takes effect without a restart
        if time.time() - cache["at"] > 30:
            docs = load()
            if not docs:
                raise NothingApproved
            toks = [_tokens(d.page_content) for d in docs]
            cache.update(at=time.time(), docs=docs, bm=BM25Okapi(toks) if any(toks) else None)
        return cache["docs"], cache["bm"]

    def retrieve(q):
        docs, bm = passages()
        q = " ".join([q] + [f"({t})" for t in aliases(q)])
        ranks = {}
        for r, d in enumerate(vector(q, 20)):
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
    retrieve.pool = lambda: passages()[0]
    return retrieve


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
    structured = llm.with_structured_output(answer.Answer)
    prompt = ChatPromptTemplate.from_messages([("system", answer.SYSTEM), ("human", "{question}\n\n({lang})")])

    def tag(d):
        return f"{_re.split(r'[\\/]', d.metadata.get('source', '?'))[-1]} p.{d.metadata.get('page', 0) + 1}"

    def finish(a, lang, docs, passages):
        text = answer.render(a, lang, passages)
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
        ctx = "\n\n".join(f"({n}) {d.page_content}" for n, d in enumerate(docs, 1)) or "(no documents needed for this message)"
        passages = {str(n): (tag(d), d.page_content) for n, d in enumerate(docs, 1)}
        hint = "Answer in simple everyday Tagalog." if lang == "tl" else "Answer in English."
        same = aliases(q)
        nudge, best, short = (f"\n(In the documents this may be called: {'; '.join(same)}.)" if same and docs else ""), None, None
        for _ in range(3):
            try:
                a = structured.invoke(prompt.invoke({"context": ctx, "question": q + nudge, "lang": hint}))
            except Exception:
                continue
            if answer.looks_broken(a):
                continue
            if not overview:
                a.topics = []  # a list of services is only for "what services do you have" questions
            if not docs:
                a.confirm, a.sources = False, []  # small talk: nothing to confirm or cite
            wrong = answer.ungrounded(a, ctx + "\n" + q) if docs else []
            if not wrong:
                if docs and not short and not a.confirm and _HOWTO.search(q) and not answer.has_facts(a) and not answer.declines(a):
                    short = a  # a "how do I" answer without requirements, steps or fee: ask once for the full version
                    nudge += "\n(Also fill who, requirements, steps, fee, time and where with everything the passages state about this.)"
                    continue
                return finish(a, lang, docs, passages)
            if short:
                break
            best = best or (a, wrong)
            nudge += "\n(Use only numbers, amounts, dates and times that are printed in the context.)"
        if short:
            return finish(short, lang, docs, passages)
        if best:  # still a number the documents do not contain: leave that part out and say to confirm
            a = answer.drop_ungrounded(*best)
            if a:
                return finish(a, lang, docs, passages)
        return {"text": answer.FALLBACK[lang], "language": lang, "sources": []} if full else answer.FALLBACK[lang]
    return RunnableLambda(run)


def _llm(limit):
    return ChatOllama(model=config.CHAT_MODEL, base_url=config.OLLAMA_HOST, temperature=0, reasoning=config.think(), num_predict=limit,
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
