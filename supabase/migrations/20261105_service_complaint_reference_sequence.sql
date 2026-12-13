-- Allocate human-readable service complaint IDs in Supabase so multiple
-- devices receive one unique, increasing series. Existing report rows stay
-- unchanged; existing SRV numbers, if any, are used to seed the counter.
create sequence if not exists public.service_complaint_reference_seq
  as bigint
  minvalue 0
  start with 0
  increment by 1
  no cycle;

do $$
declare
  latest_reference bigint;
begin
  select max(substring(reference_no from '^SRV-([0-9]+)$')::bigint)
    into latest_reference
    from public.reports
   where full_details ->> 'type' = 'service_complaint'
     and reference_no ~ '^SRV-[0-9]+$';

  if latest_reference is null then
    perform setval('public.service_complaint_reference_seq', 0, false);
  else
    perform setval('public.service_complaint_reference_seq', latest_reference, true);
  end if;
end;
$$;

create or replace function public.next_service_complaint_reference()
returns text
language plpgsql
volatile
security definer
set search_path = pg_catalog, public
as $$
declare
  next_number bigint;
  number_text text;
begin
  next_number := nextval('public.service_complaint_reference_seq'::regclass);
  number_text := next_number::text;
  return 'SRV-' || lpad(number_text, greatest(3, length(number_text)), '0');
end;
$$;

revoke all on sequence public.service_complaint_reference_seq from public, anon, authenticated;
revoke all on function public.next_service_complaint_reference() from public, anon;
grant execute on function public.next_service_complaint_reference() to authenticated;
