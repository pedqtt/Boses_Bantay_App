import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import warnings; warnings.filterwarnings("ignore")
import chat, re
chain = chat.build()
flat = lambda t: re.sub(r"\.00","",t.lower()).replace(",","").replace("₱","")
cases = [
 ("Magkano ang basketball court ng residents?", "Eh para sa non-residents?", ["350"]),
 ("Magkano ang cedula?", "Sino ang pipirma o responsable doon?", ["treasurer"]),
 ("What documents do I need for a Community Tax Certificate?", "How much does it cost?", ["50"]),
 ("Who is the Punong Barangay?", "And the secretary?", ["silvestre"]),
 ("Magkano ang rental ng 3rd floor multipurpose hall?", "Ilang oras na yan?", ["3"]),
 ("Magkano ang worker's permit?", "Kung construction permit naman?", ["1000"]),
]
ok = 0
for q1, q2, exp in cases:
    a1 = "".join(chain.stream(q1)); hist = [{"role":"user","content":q1},{"role":"assistant","content":a1}]
    sq = chat.in_context(q2, hist); a2 = "".join(chain.stream(sq)); good = all(e in flat(a2) for e in exp); ok += good
    print("OK  " if good else "MISS", q2, "=>", sq, "\n     ", a2.replace("\n"," ")[:160])
print(f"{ok}/{len(cases)}")

# --- Paul's pasted chat, in order: topic changes must be answered on their own, no scolding, "saan" answered
print("\n== conversation from the page ==")
convo = [
 ("saan ako pupunta para mag pa reserve?", lambda a: "barangay hall" in a or "admin staff" in a or "treasurer" in a),
 ("ang ingay ng kapitbahay ko bro", lambda a: "3rd floor" not in a and "multipurpose" not in a and ("reklamo" in a or "complaint" in a or "blotter" in a or "barangay" in a)),
 ("gusto ko ireklamo maingay ko na kapitbahay", lambda a: "tamang proseso" not in a and "hindi po po" not in a and "3rd floor" not in a and ("blotter" in a or "200" in a)),
]
hist = []; okc = 0
for q, check in convo:
    sq = chat.in_context(q, hist); a = "".join(chain.stream(sq)); g = check(flat(a)); okc += g
    hist += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    print("OK  " if g else "MISS", q, "=>", sq, "\n", a, "\n")
print(f"conversation {okc}/{len(convo)}")

# --- Paul's second pasted chat: clear questions must not inherit the old topic; one service per answer; Tagalog stays Tagalog
print("\n== conversation 2 ==")
EN = ["requirements:", "steps:", "fee:", "how long", " minutes", "where / who"]
convo2 = [
 ("ANG INGAY NG KAPITBAHAY KO GUSTO KO IREKLAMO", lambda a: ("blotter" in a or "200" in a) and "demolition" not in a and not any(w in a for w in EN)),
 ("KAILANGAN KO BA NG PERMIT PARA SA DEMOLITION?", lambda a: "1000" in a and "business clearance" not in a and "5, 5, 3" not in a and "dti" not in a and not any(w in a for w in EN)),
 ("SINO ANG BARANGAY CAPTAIN?", lambda a: "cuizon" in a and "demolition" not in a and "permit" not in a and len(a) < 220),
]
hist = []; ok2 = 0
for q, check in convo2:
    sq = chat.in_context(q, hist); a = "".join(chain.stream(sq)); g = check(flat(a)); ok2 += g
    hist += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    print("OK  " if g else "MISS", q, "=>", sq, "\n", a, "\n")
print(f"conversation2 {ok2}/{len(convo2)}")
