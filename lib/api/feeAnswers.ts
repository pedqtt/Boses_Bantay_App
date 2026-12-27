// Answers with a fee that this phone received from the Barangay Bot.
//
// When staff later correct one of them, the resident should hear about it. Staff cannot see who asked, so the phone
// itself remembers its last fee answers (the question, the amounts and the time; not the whole answer) and asks the
// Barangay Bot if any of them were corrected. The list stays in SecureStore, per resident, and signing out deletes it.

import * as SecureStore from "expo-secure-store";
import type { FeeAnswer } from "@/lib/api/chat";

const KEEP_MS = 30 * 24 * 60 * 60 * 1000;
const KEEP_COUNT = 10; // the server accepts at most 10
const MAX_BYTES = 1900; // SecureStore holds 2048 bytes in one value

const keyFor = (userId: string) => `bb_fee_answers_u_${userId.replace(/[^a-zA-Z0-9._-]/g, "_")}`;
const bytes = (text: string) => encodeURIComponent(text).replace(/%[0-9A-F]{2}/g, "x").length;
const sameAnswer = (a: FeeAnswer, b: FeeAnswer) => a.at === b.at && a.question === b.question;

// One change at a time, so two quick answers cannot overwrite each other.
let queue: Promise<unknown> = Promise.resolve();
function inTurn<T>(work: () => Promise<T>): Promise<T> {
  const next = queue.then(work, work);
  queue = next.catch(() => {});
  return next;
}

async function read(userId: string): Promise<FeeAnswer[]> {
  try {
    const list = JSON.parse((await SecureStore.getItemAsync(keyFor(userId))) ?? "[]");
    return Array.isArray(list) ? list.filter((item) => typeof item?.at === "number" && Date.now() - item.at < KEEP_MS) : [];
  } catch {
    return [];
  }
}

async function write(userId: string, list: FeeAnswer[]): Promise<void> {
  const kept = list.slice(0, KEEP_COUNT);
  while (kept.length && bytes(JSON.stringify(kept)) > MAX_BYTES) kept.pop(); // the oldest goes first
  if (kept.length) await SecureStore.setItemAsync(keyFor(userId), JSON.stringify(kept));
  else await SecureStore.deleteItemAsync(keyFor(userId));
}

export const loadFeeAnswers = (userId: string) => inTurn(() => read(userId));

/** Keeps the newest answer first. The same question asked again replaces the earlier one. */
export const rememberFeeAnswer = (userId: string, answer: FeeAnswer) => inTurn(async () => {
  const others = (await read(userId)).filter((item) => item.question.toLowerCase() !== answer.question.toLowerCase());
  await write(userId, [answer, ...others]);
});

export const forgetFeeAnswer = (userId: string, answer: FeeAnswer) => inTurn(async () => {
  await write(userId, (await read(userId)).filter((item) => !sameAnswer(item, answer)));
});

export const clearFeeAnswers = (userId: string) => inTurn(() => SecureStore.deleteItemAsync(keyFor(userId)));
