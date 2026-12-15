# phone-otp (SMS verification at registration)

Setup (run once, from this repo, after logging in to the Supabase CLI):

1. Run `supabase/migrations/20261215000100_phone_otp.sql` in the Supabase SQL editor.
2. Secrets are already in the gitignored file `supabase/.env.secrets` (token, generated OTP_PEPPER, SMS_PROVIDER=fake). Fill in PHILSMS_SENDER_ID, then run
   `supabase secrets set --env-file supabase/.env.secrets --project-ref biaqsosjorxklbtptdqy`.
   Keep `SMS_PROVIDER=fake` first to test without sending SMS (the code appears in the function logs).
3. `supabase functions deploy phone-otp --project-ref biaqsosjorxklbtptdqy`
4. In Supabase Auth settings, turn off "Allow new users to sign up" so accounts can only be created through this function.

Swap provider: add a class in `sms.ts` and a case in `createSender()`.
Tests: `node --test supabase/functions/phone-otp/`
