"""Accuracy check: python eval.py [vector|hybrid] [questions.json]   (retrieval hit + answer correctness + time)
   Scorer self-check (no model needed):  python eval.py selftest"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import sys, time, re, json, warnings
warnings.filterwarnings("ignore")
import config
mode = sys.argv[1] if len(sys.argv) > 1 else config.RETRIEVAL
if mode != "selftest":
    config.RETRIEVAL = mode


def flat(t):
    return re.sub(r"\.00", "", t.lower()).replace(",", "").replace("₱", "")


REFUSE = ["hindi ko alam", "don't know", "do not know", "not mention", "hindi nabanggit", "hindi nakasaad", "no information",
          "walang","maaari lamang akong","tungkol lamang sa mga serbisyo", "maaari lamang po akong", "can only help", "lang pong tulungan", "hindi po ako pwede", "barangay hall",
          "go to the barangay", "magtanong", "don't have", "wala akong", "nagbibigay", "binanggit", "wala po", "not stated",
          "hindi tinukoy", "not provided", "cannot", "can't", "sa barangay lang", "lang ako makakatulong"]


def has(a, x):
    """Numbers match as whole numbers ("50" must not match "500"); words match as substrings."""
    return bool(re.search(rf"(?<!\d){x}(?!\d)", a)) if x.isdigit() else x in a


def score(c, ans):
    """The ONE scoring rule, used by both the test run and selftest."""
    a = flat(ans)
    if c.get("refuse"):  # must decline / send to the barangay AND must not state a peso amount
        return any(r in a for r in REFUSE) and not re.search(r"(₱|php)\s*\d", ans.lower())
    groups = c["any"] if c.get("all") else [sum(c["any"], [])]
    return all(any(has(a, x) for x in g) for g in groups)


if mode == "selftest":  # score() must FAIL wrong answers and PASS right ones
    C1 = {"any": [["1000"]]}; C2 = {"any": [["50"]]}; C3 = {"any": [["cuizon"]]}; R = {"refuse": True}
    tests = [("Ang bayad ay P1,000.", C1, True), ("Ang bayad ay P500.", C1, False), ("Ang bayad ay P10,000.", C1, False),
             ("Ang cedula ay P50.00 pataas.", C2, True), ("Ang cedula ay P500.", C2, False), ("Wala po.", C2, False),
             ("Ang Punong Barangay ay si Juan.", C3, False), ("Si Alejandro Cuizon po.", C3, True),
             ("Ang bayad ay P1,000 po.", R, False), ("Mas mabuting magtanong sa Barangay Hall.", R, True),
             ("Ang bayad ay ₱500. Magtanong sa Barangay Hall.", R, False), ("The fee is PHP 500, ask the Barangay Hall.", R, False),
             ("Walang ibinigay na sagot.", R, True)]
    bad = [t[0] for t in tests if bool(score(t[1], t[0])) != t[2]]
    print(f"selftest {len(tests) - len(bad)}/{len(tests)}", "PASS" if not bad else f"FAIL {bad}")
    sys.exit(0)

import chat
cases = json.load(open(sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval_set.json"), encoding="utf-8"))
retr = chat.make_retriever(mode)
chain = chat.build()
hit = ok = 0
times = []
for c in cases:
    ctx = flat(" ".join(d.page_content for d in retr(c["q"])))
    if "any" in c:
        groups = c["any"] if c.get("all") else [sum(c["any"], [])]
        h = all(any(has(ctx, a) for a in g) for g in groups)
    else:
        h = True
    t = time.time(); ans = "".join(chain.stream(c["q"])); dt = time.time() - t
    good = bool(score(c, ans))
    hit += h; ok += good; times.append(dt)
    print(("OK  " if good else "MISS"), "ret" if h else "NOret", f"{dt:4.1f}s", c["q"], "" if good else "\n      -> " + ans.replace("\n", " ")[:200])
n = len(cases)
print(f"\n[{mode}] retrieval {hit}/{n}  answers {ok}/{n}  median {sorted(times)[n // 2]:.1f}s")
