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
};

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
      if (response.status === 404) throw new Error("Hindi available ang chat endpoint. Pakisuri ang server URL.");
      throw new Error(typeof body?.answer === "string" ? body.answer : "Hindi available ang Barangay-Bot ngayon. Subukan muli.");
    }
    return body;
  } catch (error) {
    if (controller.signal.aborted) throw new Error("Matagal sumagot ang Barangay-Bot. Subukan muli.");
    if (error instanceof TypeError) throw new RetryableGatewayError("Hindi makakonekta sa Barangay-Bot. Pakisuri ang internet at server.");
    throw error;
  } finally { clearTimeout(timer); }
}

export async function openBotSession(): Promise<{ sessionId: string; starters: string[] }> {
  const body = await withGatewayRetry((url) => request(url, legacyKey(), "/api/session", {}, 15_000));
  if (typeof body?.session_id !== "string" || !/^[a-f0-9]{32}\.[a-f0-9]{64}$/.test(body.session_id)) {
    throw new Error("Hindi makagawa ng chat session. Subukan muli.");
  }
  // Real example questions taken from the published documents. Older servers send none; the app then shows its built-in list.
  const starters: string[] = Array.isArray(body.starters) ? [...new Set<string>(body.starters.filter(
    (item: unknown): item is string => typeof item === "string" && item.trim().length > 0 && item.length <= 160
  ))].slice(0, 4) : [];
  return { sessionId: body.session_id, starters };
}

export async function createBotSession(): Promise<string> {
  return (await openBotSession()).sessionId;
}

export type ChatStreamEvent = { type: "delta"; text: string } | { type: "reset" };

function parseBotMessage(text: string, body: any): ChatMessage {
  if (typeof body?.answer !== "string" || !body.answer.trim()) throw new Error("Walang valid na sagot mula sa Barangay-Bot server. Subukan muli.");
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
  return { id: `bot-${Date.now()}`, from: "bot", text: replyText, citations, suggestions,
    status: body.status, retryable: body.retryable === true,
    retryQuery: body.retryable === true ? text : undefined,
    language: body.language === "english" || body.language === "tagalog" ? body.language : "taglish",
    currentStep: ["categories", "topics", "detail", "answer"].includes(body.current_step) ? body.current_step : undefined };
}

export async function sendBotMessage(
  text: string,
  sessionId: string,
  onStreamEvent?: (event: ChatStreamEvent) => void,
): Promise<ChatMessage> {
  const authHeaders = await gatewayHeaders(legacyKey());
  // Retried once only when nothing was streamed yet (no host answered), so a
  // question is never answered twice.
  return withGatewayRetry((url) => streamOnce(url, authHeaders, text, sessionId, onStreamEvent));
}

function streamOnce(
  url: string,
  authHeaders: Record<string, string>,
  text: string,
  sessionId: string,
  onStreamEvent?: (event: ChatStreamEvent) => void,
): Promise<ChatMessage> {
  const xhr = new XMLHttpRequest();
  const timeoutMs = 180_000;
  let cursor = 0;
  let pending = "";
  let result: any = null;
  let streamFailure: string | null = null;

  return new Promise<ChatMessage>((resolve, reject) => {
    const fail = (message: string) => reject(new Error(message));
    const consume = () => {
      const responseText = xhr.responseText || "";
      pending += responseText.slice(cursor);
      cursor = responseText.length;
      let boundary: number;
      while ((boundary = pending.indexOf("\n\n")) >= 0) {
        const frame = pending.slice(0, boundary);
        pending = pending.slice(boundary + 2);
        const dataLine = frame.split(/\r?\n/).find((line) => line.startsWith("data:"));
        if (!dataLine) continue;
        try {
          const event = JSON.parse(dataLine.slice(5).trim());
          if (event.type === "delta" && typeof event.text === "string") {
            onStreamEvent?.({ type: "delta", text: event.text });
          } else if (event.type === "reset") {
            onStreamEvent?.({ type: "reset" });
          } else if (event.type === "done") {
            result = event.result;
          } else if (event.type === "error") {
            streamFailure = typeof event.result?.answer === "string" ? event.result.answer : "Hindi available ang Barangay-Bot ngayon. Subukan muli.";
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
    xhr.onload = () => {
      if (cursor === 0 && isTunnelFailure(xhr.status, xhr.getResponseHeader("ngrok-error-code"))) {
        return reject(new RetryableGatewayError(NO_HOST_ONLINE));
      }
      consume();
      if (xhr.status === 401) return fail(streamFailure || SIGN_IN_AGAIN);
      if (xhr.status === 404) return fail("Hindi available ang chat endpoint. Pakisuri ang server URL.");
      if (xhr.status < 200 || xhr.status >= 300) return fail(streamFailure || "Hindi available ang Barangay-Bot ngayon. Subukan muli.");
      if (streamFailure) return fail(streamFailure);
      if (!result) return fail("Walang valid na sagot mula sa Barangay-Bot server. Subukan muli.");
      try { resolve(parseBotMessage(text, result)); }
      catch (error) { reject(error); }
    };
    xhr.onerror = () => {
      const message = "Hindi makakonekta sa Barangay-Bot. Pakisuri ang internet at server.";
      reject(cursor === 0 ? new RetryableGatewayError(message) : new Error(message));
    };
    xhr.ontimeout = () => fail("Matagal sumagot ang Barangay-Bot. Subukan muli.");
    xhr.onabort = () => fail("Hindi natapos ang request sa Barangay-Bot. Subukan muli.");
    xhr.send(JSON.stringify({ query: text.trim(), session_id: sessionId }));
  });
}
