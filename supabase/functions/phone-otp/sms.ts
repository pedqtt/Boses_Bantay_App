// SMS adapter. To switch provider (or use an Android SIM gateway), add a class and a case in createSender().
export interface SmsSender {
  /** to: digits only with country code, e.g. 639171234567 */
  send(to: string, text: string): Promise<void>;
}

class PhilSmsSender implements SmsSender {
  constructor(private token: string, private senderId: string, private baseUrl = "https://dashboard.philsms.com") {}
  async send(to: string, text: string) {
    const res = await fetch(`${this.baseUrl}/api/v3/sms/send`, {
      method: "POST",
      headers: { Authorization: `Bearer ${this.token}`, Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ recipient: to, sender_id: this.senderId, type: "plain", message: text }),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok || body?.status === "error") {
      // Provider message only (never the token or the code).
      throw new Error(`PhilSMS: ${body?.message ?? res.status}`);
    }
  }
}

/** Dev only: sends nothing, prints the text to the function log. */
class FakeSender implements SmsSender {
  async send(to: string, text: string) { console.log(`[fake-sms] to=${to} text=${text}`); }
}

export function createSender(env: (k: string) => string | undefined): SmsSender {
  const provider = (env("SMS_PROVIDER") ?? "philsms").toLowerCase();
  if (provider === "fake") return new FakeSender();
  if (provider === "philsms") {
    const token = env("PHILSMS_API_TOKEN");
    if (!token) throw new Error("PHILSMS_API_TOKEN is not set");
    return new PhilSmsSender(token, env("PHILSMS_SENDER_ID") ?? "PhilSMS", env("PHILSMS_BASE_URL") ?? undefined);
  }
  throw new Error(`Unknown SMS_PROVIDER: ${provider}`);
}
