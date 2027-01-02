// The last document cards of the Barangay Bot, kept on this phone so the opening page shows them at once
// while the fresh ones are fetched. They come from approved public documents, so nothing here is personal.
// SecureStore holds 2048 bytes in one value; a list that does not fit is simply not kept.

import * as SecureStore from "expo-secure-store";
import type { StarterCard } from "@/lib/api/chat";

const KEY = "bb_bot_cards_v1";
const MAX_BYTES = 1900;
const bytes = (text: string) => encodeURIComponent(text).replace(/%[0-9A-F]{2}/g, "x").length;

let memory: StarterCard[] = [];

/** What the last visit in this app session fetched. Available on the first render. */
export const cardsInMemory = () => memory;

function valid(list: unknown): StarterCard[] {
  if (!Array.isArray(list)) return [];
  return list.filter((card) => typeof card?.id === "string" && typeof card?.title === "string" && typeof card?.ask === "string" && Array.isArray(card?.topics)).slice(0, 3);
}

export async function loadCachedCards(): Promise<StarterCard[]> {
  if (memory.length) return memory;
  try {
    memory = valid(JSON.parse((await SecureStore.getItemAsync(KEY)) ?? "[]"));
  } catch {
    memory = [];
  }
  return memory;
}

export async function saveCachedCards(cards: StarterCard[]): Promise<void> {
  memory = cards;
  try {
    // The summary is not shown any more, so it is not kept.
    const slim = JSON.stringify(cards.map(({ id, title, ask, topics }) => ({ id, title, ask, topics })));
    if (cards.length && bytes(slim) <= MAX_BYTES) await SecureStore.setItemAsync(KEY, slim);
    else await SecureStore.deleteItemAsync(KEY);
  } catch { /* the next visit fetches them again */ }
}
