"""The questions offered under an answer: only ones the approved documents answer, about what was just said, the closest first.

No model writes them and none is asked about them. They come from the facts of the same service or resolution, and from the questions
of the document cards, which the bot wrote and answered itself. What residents typed is never offered. The search model only puts them in order, and drops what is not close enough."""
import concurrent.futures, contextvars
import fixes, followup, groups, services

CLOSE = 0.55      # less alike than this to what was just said: not offered, even if that leaves none
REPEAT = 0.90     # this alike to the question just asked: it is that question again
WAIT = 0.4        # seconds the answer may wait for its rows (measured: 0.04 to 0.15). Later than that, it goes without them
_workers = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="rows")


def soon(work):
    """work()'s rows if they are ready within WAIT, else none: a slow or failed pick never holds an answer or the line behind it."""
    try: return _workers.submit(contextvars.copy_context().run, work).result(WAIT)
    except Exception as error:
        print("question rows left out:", type(error).__name__, flush=True)
        return []


def _candidates(pool, question, body, source, tagalog, verified, earlier=()):
    """The questions worth offering about what was just answered. verified: {question: file names it was answered from}"""
    lang = "tl" if tagalog else "en"
    found = services.current(pool)
    proven = [q for q, files in verified.items() if any(name and name in source for name in files)]
    decided = [one for one in services.decisions(pool) if one["doc"] in source]
    if len(decided) == 1 and "charter" not in source.lower():
        kinds = [k for k in decided[0]["kinds"] if not (k in services._TOLD and services.re.search(services._TOLD[k], body, services.re.I))]
        return [services.DECIDE[lang][k].format(decided[0]["name"]) for k in kinds] + proven
    service, thing = services.about(found, question, body)
    if not service: return []
    # what this chat already asked about this service, in any language, is not offered again
    asked = {k for m in earlier if services.about(found, m)[0] is service for k in followup.kinds_in(m)}
    done = lambda k: k in asked or (k in service["facts"] and services._told(service, k, question, body))
    out = [services.question(service, k, lang, thing, example=True) for k in services.ORDER if k in service["facts"] and not done(k)]
    return out + [q for q in proven if services.about(found, q)[0] is service and not any(done(k) for k in followup.kinds_in(q))]


def rows(pool, question, answer, tagalog, history=(), verified=None, limit=2):
    """Up to `limit` questions to offer under this answer. question: the complete one. Fewer, or none, when nothing fits."""
    found = services.current(pool)
    if special := services.unlisted_buttons(found, answer, tagalog): return special
    if followup.choices(answer)[0]: return services.after(found, question, answer, tagalog, history)  # the bot asked which one
    body, mark, source = answer.partition("\n\nSource: ")
    if not mark or followup.offered(answer)[0]: return []  # no document behind it, or it already ends with an offer
    known = verified or {}  # only questions the bot wrote itself: never another resident's words
    earlier = [m["content"] for m in history if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)]
    before = {q.lower() for q in (question, *earlier)}
    options = [q for q in dict.fromkeys(_candidates(pool, question, body, source, tagalog, known, earlier))
               if q.lower() not in before and not fixes.on_hold(q)]
    if not options: return []
    said = f"{question}\n{body[:600]}"
    askings = [question, *earlier[-4:]]
    vectors = groups.embed([said, *askings, *options])
    groups._vectors.pop(said, None)  # an answer is not asked about twice; the questions are kept
    about, asked, rest = vectors[0], vectors[1:1 + len(askings)], vectors[1 + len(askings):]
    scored = sorted(((groups.alike(about, v), q) for q, v in zip(options, rest) if all(groups.alike(a, v) < REPEAT for a in asked)), reverse=True)
    out, used = [], []
    for score, q in scored:
        v = rest[options.index(q)]
        if score >= CLOSE and all(groups.alike(v, other) < REPEAT for other in used): out.append(q); used.append(v)  # not two wordings of one
    return out[:limit]
