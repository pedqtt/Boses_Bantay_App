"""The questions offered under an answer: only ones the approved documents answer, about what was just said, the closest first.

No model writes them and none is asked about them. They come from the facts of the same service or resolution, and from questions
the bot already answered from that document. The search model only puts them in order, and drops what is not close enough."""
import concurrent.futures, contextvars
import fixes, followup, groups, services, suggest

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


def _candidates(pool, question, body, source, tagalog, verified):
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
    out = [services.question(service, k, lang, thing, example=True) for k in services.ORDER
           if k in service["facts"] and not services._told(service, k, question, body)]
    return out + [q for q in proven if services.about(found, q)[0] is service
                  and not any(k in service["facts"] and services._told(service, k, question, body) for k in followup.kinds_in(q))]


def rows(pool, question, answer, tagalog, history=(), verified=None, limit=2):
    """Up to `limit` questions to offer under this answer. question: the complete one. Fewer, or none, when nothing fits."""
    found = services.current(pool)
    if special := services.unlisted_buttons(found, answer, tagalog): return special
    if followup.choices(answer)[0]: return services.after(found, question, answer, tagalog, history)  # the bot asked which one
    body, mark, source = answer.partition("\n\nSource: ")
    if not mark or followup.offered(answer)[0]: return []  # no document behind it, or it already ends with an offer
    known = dict(verified or {})
    for asked, said in list(suggest._kept["tried"].items()):
        if said: known.setdefault(asked, [str(s.get("document", "")).rsplit(" p.", 1)[0] for s in said.get("sources", [])])
    before = {question.lower()} | {m["content"].lower() for m in history if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)}
    options = [q for q in dict.fromkeys(_candidates(pool, question, body, source, tagalog, known))
               if q.lower() not in before and not fixes.on_hold(q)]
    if not options: return []
    said = f"{question}\n{body[:600]}"
    vectors = groups.embed([said, question, *options])
    groups._vectors.pop(said, None)  # an answer is not asked about twice; the questions are kept
    about, asked = vectors[0], vectors[1]
    scored = sorted(((groups.alike(about, v), q) for q, v in zip(options, vectors[2:]) if groups.alike(asked, v) < REPEAT), reverse=True)
    out, used = [], []
    for score, q in scored:
        v = vectors[2 + options.index(q)]
        if score >= CLOSE and all(groups.alike(v, other) < REPEAT for other in used): out.append(q); used.append(v)  # not two wordings of one
    return out[:limit]
