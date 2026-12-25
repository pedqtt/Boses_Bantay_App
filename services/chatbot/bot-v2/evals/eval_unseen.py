"""Test on documents the bot was not tuned on: python eval_unseen.py dev|blind [-v]
Index first: DOCS_DIR=evals/unseen/<set> DB_DIR=chroma_unseen_<set> python ingest.py (same env vars for this script).
'blind' is only for a final check: do not tune against it."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import json, re, sys, time, warnings
warnings.filterwarnings("ignore")
sys.stdout.reconfigure(encoding="utf-8")
import chat
name = sys.argv[1]
DECLINE = re.compile(r"\b(?:not|n't|cannot|no)\b|only (?:help|assist)|sorry|\bwala|\bhindi\b|pasensya|lang ako|lamang", re.I)
flat = lambda t: re.sub(r"\.00\b", "", t.lower()).replace(",", "").replace("*", "")

def has(a, x):
    return bool(re.search(rf"(?<!\d){re.escape(x)}(?!\d)", a)) if x[0].isdigit() else x in a

def good(c, ans):
    a = flat(ans.split("\nSource:")[0])
    if c.get("refuse"):
        return bool(DECLINE.search(a)) and not re.search(r"(?:₱|php|\bp)\s*\d", a)
    return all(any(has(a, x) for x in g) for g in c["all"]) and not any(has(a, x) for x in c.get("not", []))

chain, ok, times = chat.build(), 0, []
cases = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "unseen", name + ".json"), encoding="utf-8"))
for c in cases:
    hist = []
    if c.get("prev"):
        hist = [{"role": "user", "content": c["prev"]}, {"role": "assistant", "content": chain.invoke(c["prev"])}]
    t = time.time(); sq = chat.in_context(c["q"], hist); ans = chain.invoke(sq); times.append(time.time() - t)
    g = good(c, ans); ok += g
    if not g or "-v" in sys.argv:
        print("OK  " if g else "MISS", c["q"], f"=> {sq}" if sq != c["q"] else "", "\n     ", ans.replace("\n", " | ")[:420])
print(f"[{name}] {ok}/{len(cases)}  median {sorted(times)[len(times)//2]:.1f}s")
