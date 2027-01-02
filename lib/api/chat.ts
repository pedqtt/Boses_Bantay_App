import menu from "@/services/chatbot/rag-bot/menu_kb.json";
import { gatewayHeaders, SIGN_IN_AGAIN } from "@/lib/api/gatewayAuth";
import { NO_HOST_ONLINE, RetryableGatewayError, isTunnelFailure, withGatewayRetry } from "@/lib/api/gatewayUrl";

export type ChatMessage = {
  id: string;
  from: "user" | "bot";
  text: string;
  citations?: { id?: number; documentTitle: string; section: string; excerpt?: string; revision?: number }[];
  suggestions?: string[];
  status?: string;
  retryable?: boolean;
  retryQuery?: string;
  language?: "english" | "tagalog" | "taglish";
  currentStep?: "categories" | "topics" | "detail" | "answer";
  about?: FeeAnswer;
  rateId?: string;
};

/** An answer with a fee, kept on this phone so a later correction can be shown (lib/api/feeAnswers.ts). */
export type FeeAnswer = { question: string; fees: string[]; at: number; language: "english" | "tagalog" | "taglish" };
export type Correction = { answer: FeeAnswer; state: "corrected" | "checking" | "changed"; text?: string };

export const CHAT_GREETING = menu.greeting;
export const CHAT_CLOSING = menu.closing.taglish;
export const CHAT_CHOICE_LABELS = menu.choice_labels;
export const CHAT_CATEGORIES = menu.categories.map((category) => ({
  id: category.id,
  label: category.name.taglish || category.name.english,
  prompt: category.name.tagalog || category.name.english,
  example: category.example.taglish || category.example.english,
}));

// Legacy shared key: optional. Stateless hosts authenticate the signed-in resident instead.
// The gateway address itself is read at run time (lib/api/gatewayUrl.ts).
const NO_ANSWER = "Mahina ang connection o hindi sumasagot ang bot. Subukan ulit po.";
const legacyKey = () => process.env.EXPO_PUBLIC_RAG_API_KEY?.trim() || "";

async function request(url: string, key: string, path: string, payload: object, timeoutMs = 180_000): Promise<any> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${url}${path}`, {
      method: "POST", headers: { "Content-Type": "application/json", ...(await gatewayHeaders(key)) },
      body: JSON.stringify(payload), signal: controller.signal,
    });
    if (isTunnelFailure(response.status, response.headers.get("ngrok-error-code"))) throw new RetryableGatewayError(NO_HOST_ONLINE);
    const body = await response.json().catch(() => null);
    if (!response.ok && !(response.status === 503 && typeof body?.answer === "string")) {
      if (response.status === 401) throw new Error(typeof body?.answer === "string" ? body.answer : SIGN_IN_AGAIN);
      if (response.status === 404) throw new Error("Hindi available ang chat ngayon. Subukan ulit po.");
      throw new Error(typeof body?.answer === "string" ? body.answer : "Hindi available ang bot ngayon. Subukan ulit po.");
    }
    return body;
  } catch (error) {
    // Opening a chat session is safe to repeat, so a stuck connection gets a second try.
    if (controller.signal.aborted) throw new RetryableGatewayError(NO_ANSWER);
    if (error instanceof TypeError) throw new RetryableGatewayError("Hindi makakonekta sa bot. I-check po ang internet.");
    throw error;
  } finally { clearTimeout(timer); }
}

/** One approved document on the opening screen. `ask` is what is sent as the resident's message when the card is tapped;
 *  each topic does the same with its own `ask`. An older bot sends no cards, and then nothing is shown for them. */
export type StarterCard = { id: string; title: string; summary?: string; ask: string; topics: { label: string; ask: string }[] };

function readCards(value: unknown): StarterCard[] {
  if (!Array.isArray(value)) return [];
  const text = (item: unknown, max: number) => typeof item === "string" && item.trim() && item.length <= max ? item.trim() : null;
  return value.flatMap((raw: any): StarterCard[] => {
    const id = text(raw?.id, 80), title = text(raw?.title, 80), ask = text(raw?.ask, 160);
    if (!id || !title || !ask) return [];
    const topics = (Array.isArray(raw.topics) ? raw.topics : []).flatMap((topic: any) => {
      const label = text(topic?.label, 40), topicAsk = text(topic?.ask, 160);
      return label && topicAsk ? [{ label, ask: topicAsk }] : [];
    }).slice(0, 3);
    return [{ id, title, summary: text(raw.summary, 90) ?? undefined, ask, topics }];
  }).slice(0, 3);
}

export async function openBotSession(): Promise<{ sessionId: string; starters: string[]; cards: StarterCard[] }> {
  const body = await withGatewayRetry((url) => request(url, legacyKey(), "/api/session", {}, 20_000));
  if (typeof body?.session_id !== "string" || !/^[a-f0-9]{32}\.[a-f0-9]{64}$/.test(body.session_id)) {
    throw new Error("Hindi makapagsimula ng chat. Subukan ulit po.");
  }
  // Real example questions taken from the published documents. Older servers send none; the app then shows its built-in list.
  const starters: string[] = Array.isArray(body.starters) ? [...new Set<string>(body.starters.filter(
    (item: unknown): item is string => typeof item === "string" && item.trim().length > 0 && item.length <= 160
  ))].slice(0, 4) : [];
  return { sessionId: body.session_id, starters, cards: readCards(body.cards) };
}

/** Which of these earlier answers did the barangay correct? An older server does not know this, and then nothing is shown. */
export async function findCorrections(answers: FeeAnswer[]): Promise<Correction[]> {
  if (!answers.length) return [];
  const payload = { answers: answers.map(({ question, fees, at }) => ({ question, fees, at })) };
  const body = await withGatewayRetry((url) => request(url, legacyKey(), "/api/corrections", payload, 20_000));
  return (Array.isArray(body?.corrections) ? body.corrections : []).flatMap((item: any): Correction[] => {
    const answer = answers[item?.index];
    const text = typeof item?.text === "string" && item.text.trim() ? item.text.trim() : undefined;
    if (!answer || !["corrected", "checking", "changed"].includes(item.state) || (item.state === "corrected" && !text)) return [];
    return [{ answer, state: item.state, text }];
  });
}

export type Rating = "up" | "down" | null;

/** Like or Dislike on an answer of this chat, or taking it back. The barangay sees the question, never who asked. */
export async function rateAnswer(sessionId: string, id: string, rating: Rating, reason?: string): Promise<void> {
  const body = await withGatewayRetry((url) => request(url, legacyKey(), "/api/rate", { session_id: sessionId, id, not_helpful: rating === "down", helpful: rating === "up", reason }, 20_000));
  if (!body?.ok) throw new Error("Hindi naipadala. Subukan ulit po.");
}

export async function createBotSession(): Promise<string> {
  return (await openBotSession()).sessionId;
}

const FIRST_SIGNAL_MS = 30_000; // connecting and signing in on a slow network
const SILENCE_MS = 20_000;

export type ChatStreamEvent = { type: "delta"; text: string } | { type: "reset" };

function parseBotMessage(text: string, body: any): ChatMessage {
  if (typeof body?.answer !== "string" || !body.answer.trim()) throw new Error("Walang sagot na natanggap. Subukan ulit po.");
  const sourceList = body.sources ?? body.citations;
  const citations = Array.isArray(sourceList) ? sourceList.filter(
    (item: any) => typeof item?.documentTitle === "string" && typeof item?.section === "string"
  ) : [];
  const suggestions: string[] = Array.isArray(body.suggestions) ? [...new Set<string>(body.suggestions.filter(
    (item: unknown): item is string => typeof item === "string" && item.trim().length > 0 && item.length <= 160
  ))].slice(0, 6) : [];
  const menuAnswer = body.status === "menu" && suggestions.length
    ? body.answer.split(/\r?\n/).filter((line: string) =>
        !/^\s*\d+[.)]\s+/.test(line) &&
        !/^\s*(?:quick options|mga puwedeng itanong|mga maaaring itanong)\s*:.*$/i.test(line)
      ).join("\n").replace(/\n{3,}/g, "\n\n").trim()
    : body.answer;
  const replyText = suggestions.length && typeof body.displayAnswer === "string" && body.displayAnswer.trim()
    ? body.displayAnswer
    : menuAnswer || body.answer;
  const language: FeeAnswer["language"] = body.language === "english" || body.language === "tagalog" ? body.language : "taglish";
  const about = typeof body.about?.question === "string" && typeof body.about.at === "number" && Array.isArray(body.about.fees)
    ? { question: body.about.question, fees: body.about.fees.filter((fee: unknown) => typeof fee === "string"), at: body.about.at, language } : undefined;
  const rateId = typeof body.rate_id === "string" && /^[0-9a-f]{12}$/.test(body.rate_id) ? body.rate_id : undefined;
  return { id: `bot-${Date.now()}`, from: "bot", text: replyText, citations, suggestions, about, rateId,
    status: body.status, retryable: body.retryable === true,
    retryQuery: body.retryable === true ? text : undefined,
    language,
    currentStep: ["categories", "topics", "detail", "answer"].includes(body.current_step) ? body.current_step : undefined };
}

export async function sendBotMessage(
  text: string,
  sessionId: string,
  onStreamEvent?: (event: ChatStreamEvent) => void,
  card?: string, // the document the resident opened on the opening page; sent with the first typed question only
): Promise<ChatMessage> {
  const authHeaders = await gatewayHeaders(legacyKey());
  // Both tries carry the same id, so the server continues the first question instead of answering it twice.
  const requestId = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12).padEnd(10, "0")}`;
  return withGatewayRetry((url) => streamOnce(url, authHeaders, text, sessionId, requestId, onStreamEvent, card));
}

function streamOnce(
  url: string,
  authHeaders: Record<string, string>,
  text: string,
  sessionId: string,
  requestId: string,
  onStreamEvent?: (event: ChatStreamEvent) => void,
  card?: string,
): Promise<ChatMessage> {
  const xhr = new XMLHttpRequest();
  const timeoutMs = 180_000;
  let cursor = 0;
  let pending = "";
  let result: any = null;
  let streamFailure: string | null = null;
  let shown = false; // part of the answer is already on screen
  let watch: ReturnType<typeof setTimeout> | undefined;

  return new Promise<ChatMessage>((resolve, reject) => {
    const fail = (message: string) => { clearTimeout(watch); reject(new Error(message)); };
    const failConnection = (message: string) => {
      clearTimeout(watch);
      reject(shown ? new Error(message) : new RetryableGatewayError(message));
    };
    // The server signals every 5 seconds while a question waits or is being answered. Silence means the connection
    // is lost, so try again soon instead of after the full time limit.
    const expectSignal = (ms: number) => {
      clearTimeout(watch);
      watch = setTimeout(() => { failConnection(NO_ANSWER); xhr.abort(); }, ms);
    };
    const consume = () => {
      const responseText = xhr.responseText || "";
      pending += responseText.slice(cursor);
      cursor = responseText.length;
      let boundary: number;
      while ((boundary = pending.indexOf("\n\n")) >= 0) {
        const frame = pending.slice(0, boundary);
        pending = pending.slice(boundary + 2);
        if (frame.startsWith(":")) { expectSignal(SILENCE_MS); continue; }
        const dataLine = frame.split(/\r?\n/).find((line) => line.startsWith("data:"));
        if (!dataLine) continue;
        try {
          const event = JSON.parse(dataLine.slice(5).trim());
          if (event.type === "delta" && typeof event.text === "string") {
            shown = true;
            onStreamEvent?.({ type: "delta", text: event.text });
          } else if (event.type === "reset") {
            onStreamEvent?.({ type: "reset" });
          } else if (event.type === "done") {
            result = event.result;
          } else if (event.type === "error") {
            streamFailure = typeof event.result?.answer === "string" ? event.result.answer : "Hindi available ang bot ngayon. Subukan ulit po.";
          }
        } catch {
          // Ignore an incomplete or malformed frame; a complete final frame is required.
        }
      }
    };

    xhr.open("POST", `${url}/api/chat/stream`);
    xhr.timeout = timeoutMs;
    xhr.setRequestHeader("Content-Type", "application/json");
    for (const [name, value] of Object.entries(authHeaders)) xhr.setRequestHeader(name, value);
    xhr.onprogress = consume;
    // Older servers send no signals: once their headers arrive, only the full time limit applies.
    xhr.onreadystatechange = () => { if (xhr.readyState === 2) clearTimeout(watch); };
    xhr.onload = () => {
      clearTimeout(watch);
      if (isTunnelFailure(xhr.status, xhr.getResponseHeader("ngrok-error-code"))) {
        return reject(new RetryableGatewayError(NO_HOST_ONLINE));
      }
      consume();
      if (xhr.status === 401) return fail(streamFailure || SIGN_IN_AGAIN);
      if (xhr.status === 404) return fail("Hindi available ang chat ngayon. Subukan ulit po.");
      if (xhr.status < 200 || xhr.status >= 300) return fail(streamFailure || "Hindi available ang bot ngayon. Subukan ulit po.");
      if (streamFailure) return fail(streamFailure);
      if (!result && !shown) return failConnection(NO_ANSWER); // cut off before the answer
      if (!result) return fail("Walang sagot na natanggap. Subukan ulit po.");
      try { resolve(parseBotMessage(text, result)); }
      catch (error) { reject(error); }
    };
    xhr.onerror = () => {
      const message = "Hindi makakonekta sa bot. I-check po ang internet.";
      failConnection(message);
    };
    xhr.ontimeout = () => fail("Matagal sumagot ang bot. Subukan ulit po.");
    xhr.onabort = () => fail("Hindi natapos ang tanong. Subukan ulit po.");
    expectSignal(FIRST_SIGNAL_MS);
    xhr.send(JSON.stringify({ query: text.trim(), session_id: sessionId, request_id: requestId, ...(card ? { card } : {}) }));
  });
}
