import { afterTyped, beforeSend, noCard, openCard } from "./cardContext";
import type { StarterCard } from "@/lib/api/chat";

const card = (id: string): StarterCard => ({ id, title: id, ask: `ask ${id}`, topics: [] });
const eq = (a: unknown, b: unknown, name: string) => { if (JSON.stringify(a) !== JSON.stringify(b)) { console.error("FAIL", name, JSON.stringify(a), "!=", JSON.stringify(b)); process.exitCode = 1; } else console.log("ok  ", name); };

// card, then type: the card id goes with the question, then the card is left behind
let c = openCard(card("A")); let r = beforeSend(c, true); eq(r.card, "A", "card then type sends A"); c = afterTyped(); eq(c, noCard, "after the answer the card is gone");
// card, tap, type: the typed question carries nothing
c = openCard(card("A")); r = beforeSend(c, false); eq(r.card, undefined, "tap sends no card"); c = r.context; eq(c.active?.id, "A", "tap keeps the card for its other questions");
r = beforeSend(c, true); eq(r.card, undefined, "card, tap, type sends no card"); c = afterTyped(); eq(c, noCard, "a typed question after a tap ends the card");
// card A, card B, type
c = openCard(card("B")); eq(beforeSend(openCard(card("A")), true).card, "A", "A alone sends A"); eq(beforeSend(c, true).card, "B", "card A then card B then type sends B");
// type on an unrelated topic after a card: the card is sent once, then nothing more
c = openCard(card("A")); r = beforeSend(c, true); c = afterTyped(); r = beforeSend(c, true); eq(r.card, undefined, "a second typed question sends no card");
// a failed typed question keeps the card for the retry
c = openCard(card("A")); r = beforeSend(c, true); eq(r.context.send, "A", "a failed typed question keeps the card for a retry"); eq(beforeSend(r.context, true).card, "A", "the retry sends it again");
// new chat
eq(beforeSend(noCard, true).card, undefined, "a new chat starts clean");
