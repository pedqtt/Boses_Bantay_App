// Supabase Edge Function: phone-otp. Actions: "send" and "verify" (registration).
// Secrets (set with `supabase secrets set`, never committed): PHILSMS_API_TOKEN, PHILSMS_SENDER_ID,
// OTP_PEPPER (long random string). Optional: SMS_PROVIDER=fake|philsms. SUPABASE_URL and
// SUPABASE_SERVICE_ROLE_KEY are provided by Supabase automatically.
import { createClient } from "npm:@supabase/supabase-js@2";
import {
  CODE_TTL_MS, MAX_ATTEMPTS, canSend, generateCode, hashCode, maskPhone, normalizePhPhone, otpMessage, safeEqual,
} from "./otp-core.ts";
import { createSender } from "./sms.ts";

const env = (k: string) => Deno.env.get(k);
const admin = createClient(env("SUPABASE_URL")!, env("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
};
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { ...CORS, "Content-Type": "application/json" } });

async function audit(action: string, phone: string, severity: "normal" | "warning", details: string, req: Request) {
  // Never log the code, the password or the full number.
  const { error } = await admin.from("audit_logs").insert({
    action_type: action, target_table: "phone_otps", target_key: maskPhone(phone),
    source: "phone-otp", severity, details,
    ip_address: req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || null,
  });
  if (error) console.error("audit failed:", error.message);
}

async function handleSend(req: Request, body: any) {
  const phone = normalizePhPhone(body.phone);
  if (!phone) return json(400, { ok: false, error: "invalid_phone" });

  const { data: existing } = await admin.from("users").select("id").eq("mobile_number", phone).limit(1);
  if (existing?.length) return json(409, { ok: false, error: "already_registered" });

  const { data: recent } = await admin.from("phone_otps").select("created_at").eq("phone", phone)
    .gte("created_at", new Date(Date.now() - 3_600_000).toISOString());
  const decision = canSend((recent ?? []).map((r) => Date.parse(r.created_at)), Date.now());
  if (!decision.ok) {
    await audit("otp_send_blocked", phone, "warning", decision.reason, req);
    return json(429, { ok: false, error: decision.reason, retryAfterSec: decision.retryAfterSec });
  }

  const code = generateCode();
  const codeHash = await hashCode(code, phone, env("OTP_PEPPER")!);
  const { data: row, error } = await admin.from("phone_otps")
    .insert({ phone, code_hash: codeHash, expires_at: new Date(Date.now() + CODE_TTL_MS).toISOString() })
    .select("id").single();
  if (error) return json(500, { ok: false, error: "server_error" });

  try {
    await createSender(env).send(phone.slice(1), otpMessage(code));
  } catch (e) {
    console.error("sms send failed:", (e as Error).message);
    await admin.from("phone_otps").delete().eq("id", row.id); // failed sends don't use up the hourly allowance
    await audit("otp_send_failed", phone, "warning", "provider error", req);
    return json(502, { ok: false, error: "sms_failed" });
  }
  await audit("otp_sent", phone, "normal", "OTP sent", req);
  return json(200, { ok: true, cooldownSec: 60, expiresInSec: CODE_TTL_MS / 1000 });
}

async function handleVerify(req: Request, body: any) {
  const phone = normalizePhPhone(body.phone);
  const code = String(body.code ?? "");
  const reg = body.registration ?? {};
  if (!phone || !/^\d{6}$/.test(code)) return json(400, { ok: false, error: "invalid_input" });
  if (typeof reg.password !== "string" || reg.password.length < 8 || !reg.firstName || !reg.lastName) {
    return json(400, { ok: false, error: "invalid_registration" });
  }

  const { data: row } = await admin.from("phone_otps").select("*").eq("phone", phone)
    .order("created_at", { ascending: false }).limit(1).maybeSingle();
  if (!row || row.verified_at || Date.parse(row.expires_at) < Date.now()) {
    return json(400, { ok: false, error: "expired" });
  }
  if (row.attempts >= MAX_ATTEMPTS) return json(429, { ok: false, error: "too_many_attempts" });

  // Count the try before comparing so parallel guesses can't skip the limit.
  const { data: claimed } = await admin.from("phone_otps").update({ attempts: row.attempts + 1 })
    .eq("id", row.id).eq("attempts", row.attempts).select("id");
  if (!claimed?.length) return json(429, { ok: false, error: "try_again" });

  const expected = await hashCode(code, phone, env("OTP_PEPPER")!);
  if (!safeEqual(expected, row.code_hash)) {
    await audit("otp_failed", phone, "warning", `wrong code (${row.attempts + 1}/${MAX_ATTEMPTS})`, req);
    return json(400, { ok: false, error: "wrong_code", attemptsLeft: MAX_ATTEMPTS - row.attempts - 1 });
  }
  await admin.from("phone_otps").update({ verified_at: new Date().toISOString() }).eq("id", row.id);

  // Create the account here (service role) so it cannot exist without a verified number.
  const email = `${phone.slice(1)}@mobile.user`;
  const { data: created, error: createErr } = await admin.auth.admin.createUser({
    email, password: reg.password, email_confirm: true,
    user_metadata: { first_name: reg.firstName, middle_name: reg.middleName || null, last_name: reg.lastName, phone, purok: reg.purok },
  });
  if (createErr || !created.user) {
    const taken = /already|registered|exists/i.test(createErr?.message ?? "");
    return json(taken ? 409 : 500, { ok: false, error: taken ? "already_registered" : "server_error" });
  }
  const { error: upErr } = await admin.from("users").upsert({
    id: created.user.id, first_name: reg.firstName, middle_name: reg.middleName || null, last_name: reg.lastName, suffix: reg.suffix ? String(reg.suffix).slice(0, 10) : null,
    mobile_number: phone, email, address: reg.purok ?? "Purok 1",
    verification_status: "Pending", approval_status: "Pending", // admin approval still required
    phone_verified_at: new Date().toISOString(),
  });
  if (upErr) {
    await admin.auth.admin.deleteUser(created.user.id); // undo, so the resident can retry cleanly
    return json(500, { ok: false, error: "server_error" });
  }
  await audit("otp_verified", phone, "normal", "phone verified, account created (pending approval)", req);
  return json(200, { ok: true, userId: created.user.id });
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  if (req.method !== "POST") return json(405, { ok: false, error: "method" });
  try {
    const body = await req.json();
    if (body.action === "send") return await handleSend(req, body);
    if (body.action === "verify") return await handleVerify(req, body);
    return json(400, { ok: false, error: "unknown_action" });
  } catch (e) {
    console.error(e);
    return json(500, { ok: false, error: "server_error" });
  }
});
