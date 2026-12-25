import Constants from "expo-constants";
import { isSupabaseConfigured, supabase } from "@/lib/supabase";

/**
 * Where the Barangay-Bot gateway lives (Phase 3).
 *
 * Every approved host computer joins ONE shared public address. The address is
 * stored in Supabase (Web Admin > Services > Computers) and read here at run
 * time, so it can change without building a new app. The address built into
 * the app (EXPO_PUBLIC_RAG_API_URL) is only a fallback for older setups.
 */
const BUILT_IN = (process.env.EXPO_PUBLIC_RAG_API_URL?.trim() || process.env.EXPO_PUBLIC_WHISPER_API_URL?.trim() || "")
  .replace(/\/+$/, "");
const CACHE_MS = 5 * 60_000;
const RETRY_DELAY_MS = 1_500;

export const NO_HOST_ONLINE = "Walang naka-online na server ng Barangay-Bot ngayon. Subukan muli mamaya.";
export const isGatewayConfigured = Boolean(BUILT_IN || isSupabaseConfigured);

let cached: { url: string; at: number } | null = null;
let pending: Promise<string> | null = null;

function safeUrl(value: unknown): string {
  if (typeof value !== "string") return "";
  const url = value.trim().replace(/\/+$/, "");
  return /^https:\/\/[A-Za-z0-9.-]+(:\d+)?$/.test(url) ? url : "";
}

async function sharedAddress(): Promise<string> {
  if (!isSupabaseConfigured) return "";
  try {
    const { data, error } = await supabase.rpc("bb_gateway_public_config");
    return error ? "" : safeUrl((data as { gateway_url?: unknown } | null)?.gateway_url);
  } catch {
    return "";
  }
}

/**
 * Testing with Expo only: the laptop that serves the app over Wi-Fi also runs the chatbot, so use it directly.
 * Some Wi-Fi networks have a broken IPv6 connection. Android tries IPv6 first for the public (Ngrok) address and
 * waits there until the request times out. Installed apps never use this; they always use the shared address.
 */
async function expoComputer(): Promise<string> {
  const host = __DEV__ ? Constants.expoConfig?.hostUri?.split(":")[0] ?? "" : "";
  if (!/^(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}$/.test(host)) return "";
  const url = `http://${host}:8503`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 2_500);
  try {
    const response = await fetch(`${url}/health`, { signal: controller.signal });
    return response.ok && (await response.json())?.service === "boses-rag-mobile" ? url : "";
  } catch {
    return "";
  } finally { clearTimeout(timer); }
}

/** The shared gateway address (cached for a few minutes). Empty when none is configured. */
export async function gatewayUrl(options?: { refresh?: boolean }): Promise<string> {
  if (!options?.refresh && cached && Date.now() - cached.at < CACHE_MS) return cached.url;
  if (!pending) {
    pending = expoComputer()
      .then((nearby) => nearby || sharedAddress())
      .then((url) => {
        if (url) cached = { url, at: Date.now() };
        return url || cached?.url || BUILT_IN;
      })
      .finally(() => { pending = null; });
  }
  return pending;
}

/** A failure worth one retry: no connection, or the tunnel had no computer ready. */
export class RetryableGatewayError extends Error {}

/** True when Ngrok (not the chatbot) answered: the shared address had no computer ready. */
export function isTunnelFailure(status: number, ngrokErrorCode: string | null | undefined): boolean {
  return Boolean(ngrokErrorCode) || status === 502 || status === 504;
}

/**
 * Run a gateway call; if it fails because no host answered, wait briefly,
 * re-read the address and try once more (another approved computer may be up).
 */
export async function withGatewayRetry<T>(attempt: (url: string) => Promise<T>): Promise<T> {
  const first = await gatewayUrl();
  if (!first) throw new Error("Hindi naka-configure ang Barangay-Bot server. Kontakin po ang admin ng app.");
  try {
    return await attempt(first);
  } catch (error) {
    if (!(error instanceof RetryableGatewayError)) throw error;
  }
  await new Promise((resolve) => setTimeout(resolve, RETRY_DELAY_MS));
  const second = (await gatewayUrl({ refresh: true })) || first;
  try {
    return await attempt(second);
  } catch (error) {
    if (error instanceof RetryableGatewayError) throw new Error(error.message || NO_HOST_ONLINE);
    throw error;
  }
}
