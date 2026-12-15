import test from "node:test";
import assert from "node:assert/strict";
import * as c from "./otp-core.ts";

test("normalizes PH numbers", () => {
  for (const s of ["09171234567", "+639171234567", "639171234567", "0917 123 4567"]) assert.equal(c.normalizePhPhone(s), "+639171234567");
  for (const s of ["08171234567", "0917123456", "+15551234567", "", "abc"]) assert.equal(c.normalizePhPhone(s), null);
});
test("code is 6 digits and hash is stable and phone-bound", async () => {
  assert.match(c.generateCode(), /^\d{6}$/);
  const a = await c.hashCode("123456", "+639171234567", "pepper");
  assert.equal(a, await c.hashCode("123456", "+639171234567", "pepper"));
  assert.notEqual(a, await c.hashCode("123456", "+639171234568", "pepper"));
  assert.ok(c.safeEqual(a, a) && !c.safeEqual(a, "x"));
});
test("message has no link", () => assert.doesNotMatch(c.otpMessage("123456"), /https?:|www\.|\.com|\.ph/i));
test("rate limits", () => {
  const now = 1_000_000_000;
  assert.equal(c.canSend([], now).ok, true);
  assert.equal(c.canSend([now - 30_000], now).reason, "cooldown");
  const three = [now - 3_000_000, now - 2_000_000, now - 100_000];
  assert.equal(c.canSend(three, now).reason, "hourly_limit");
  assert.equal(c.canSend([now - 4_000_000, now - 2_000_000, now - 100_000], now).ok, true);
});
