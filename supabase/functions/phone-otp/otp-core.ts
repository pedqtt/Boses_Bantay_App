// Pure helpers for the phone-otp function (no network, no Deno APIs) so they can be unit tested in Node.
export const CODE_TTL_MS = 5 * 60_000;
export const MAX_ATTEMPTS = 5;
export const MAX_SENDS_PER_HOUR = 3;
export const RESEND_COOLDOWN_MS = 60_000;

/** Accepts 09XXXXXXXXX, +639XXXXXXXXX, 639XXXXXXXXX. Returns +639XXXXXXXXX or null. */
export function normalizePhPhone(input: string): string | null {
  const s = String(input ?? "").replace(/[\s-]/g, "");
  const m = /^(?:\+63|63|0)(9\d{9})$/.exec(s);
  return m ? `+63${m[1]}` : null;
}

export function maskPhone(p: string): string {
  return p.length > 7 ? `${p.slice(0, 5)}****${p.slice(-3)}` : "***";
}

export function generateCode(): string {
  const buf = new Uint32Array(1);
  const limit = 4_294_000_000; // reject the biased tail so codes are uniform
  do crypto.getRandomValues(buf); while (buf[0] >= limit);
  return String(buf[0] % 1_000_000).padStart(6, "0");
}

export async function hashCode(code: string, phone: string, pepper: string): Promise<string> {
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(pepper), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`${phone}:${code}`));
  return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export function safeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

/** No links in OTP texts (carriers filter them and it avoids phishing look-alikes). */
export function otpMessage(code: string): string {
  return `Boses Bantay: Ang inyong verification code ay ${code}. Valid ito sa loob ng 5 minuto. Huwag ibahagi sa kahit sino.`;
}

export type SendDecision = { ok: true } | { ok: false; reason: "cooldown" | "hourly_limit"; retryAfterSec: number };

/** createdAts: timestamps (ms) of previous sends to this number. */
export function canSend(createdAts: number[], now: number): SendDecision {
  const last = Math.max(0, ...createdAts);
  if (last && now - last < RESEND_COOLDOWN_MS) {
    return { ok: false, reason: "cooldown", retryAfterSec: Math.ceil((RESEND_COOLDOWN_MS - (now - last)) / 1000) };
  }
  const hour = createdAts.filter((t) => now - t < 3_600_000).sort((a, b) => a - b);
  if (hour.length >= MAX_SENDS_PER_HOUR) {
    return { ok: false, reason: "hourly_limit", retryAfterSec: Math.ceil((hour[0] + 3_600_000 - now) / 1000) };
  }
  return { ok: true };
}
