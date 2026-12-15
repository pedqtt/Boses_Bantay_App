-- Phone OTP for resident registration. NOT applied yet: review, then run in the Supabase SQL editor.
-- Only the phone-otp Edge Function (service role) touches phone_otps; RLS is on with no policies,
-- so the app's anon/authenticated keys cannot read or write it.
create table if not exists public.phone_otps (
  id          bigint generated always as identity primary key,
  phone       text        not null,            -- normalized +639XXXXXXXXX
  code_hash   text        not null,            -- HMAC-SHA256 hex, never the code itself
  created_at  timestamptz not null default now(),
  expires_at  timestamptz not null,
  attempts    integer     not null default 0,
  verified_at timestamptz
);
create index if not exists phone_otps_phone_created_idx on public.phone_otps (phone, created_at desc);
alter table public.phone_otps enable row level security;

alter table public.users add column if not exists phone_verified_at timestamptz;
