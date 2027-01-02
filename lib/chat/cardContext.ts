// Which document (card) the resident opened on the opening page, and what the chat may still do with it.
//  - `send`: the card's id, sent with the next question only if that question is typed and comes right after opening the card.
//  - `active`: the opened card, whose other questions are offered under the answers about it.
// Tapping any question, opening another card, typing a question of one's own or starting a new chat each change this, so a later
// short question is never tied to a document the resident has already left.

import type { StarterCard } from "@/lib/api/chat";

export type CardContext = { send: string | null; active: StarterCard | null };

export const noCard: CardContext = { send: null, active: null };

/** The resident opened a card (the latest one wins). */
export const openCard = (card: StarterCard): CardContext => ({ send: card.id, active: card });

/** A question is about to be sent. `typed` is false for a tapped question. Returns what to send with it. */
export function beforeSend(context: CardContext, typed: boolean): { card: string | undefined; context: CardContext } {
  if (!typed) return { card: undefined, context: { ...context, send: null } }; // a tapped question is its own context
  return { card: context.send ?? undefined, context };
}

/** A typed question was answered: the resident has moved on from the card. For a failed one this is not called, so a retry still has the card. */
export const afterTyped = (): CardContext => noCard;
