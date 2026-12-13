import { isSupabaseConfigured, supabase } from "@/lib/supabase";

/** Shown when a gateway rejects the request because the login is missing or expired. */
export const SIGN_IN_AGAIN = "Mag-sign in muli para magamit ang Barangay-Bot.";

/**
 * Headers for the Barangay-Bot chat and speech gateway.
 *
 * Sends the signed-in resident's Supabase login token, so any approved host
 * computer can verify who is asking and continue their chat (stateless hosts,
 * BB_GATEWAY_MODE=stateless). The legacy shared key is still sent while older
 * hosts need it; stateless hosts ignore it.
 */
export async function gatewayHeaders(legacyKey?: string): Promise<Record<string, string>> {
  const headers: Record<string, string> = {};
  if (legacyKey) headers["X-API-Key"] = legacyKey;
  if (isSupabaseConfigured) {
    try {
      const { data } = await supabase.auth.getSession();
      const token = data.session?.access_token;
      if (token) headers.Authorization = `Bearer ${token}`;
    } catch {
      // No session available: a stateless gateway will ask the resident to sign in again.
    }
  }
  return headers;
}
