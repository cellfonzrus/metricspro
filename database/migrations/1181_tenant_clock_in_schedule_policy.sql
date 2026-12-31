-- 1181_tenant_clock_in_schedule_policy.sql
-- WHICH QUESTION A TENANT WANTS ASKED IN FRONT OF A PUNCH — index §STOREOPS-23.
--
-- OWNER REPORT 2026-12-30: a rep tried to clock in off the schedule and no approval request
-- reached the owner. Measured read-only the same evening: the gate in front of a punch asked
-- "is this a store the kiosk may offer?" (home union scheduled union floater), and a rep's OWN
-- home store is offered whether or not they are on the schedule — so the block-and-hold of
-- migration 915 could only ever fire for somebody standing in a store that is not theirs.
-- OWNER DIRECTIVE 2026-12-30 (the ruling, on the decision card): hold it and notify me.
--
-- RULE TWO — config, never code: WHICH question is a row, not a branch. No tenant is named here.
-- A house default is right for a POLICY (a switch); the 2026-10-30 ban on house defaults covers a
-- VOCABULARY a tenant declares in its own words, which this is not.
--
-- NOTHING MOVES ON APPLY. The default is 'allowed_stores', which is exactly the gate every tenant
-- already had, so applying this file changes no behaviour for anybody. Declaring 'scheduled_only'
-- for a tenant is a SEPARATE statement, surfaced for the owner's approval on its own (below).
--
-- Idempotent and additive. Money: none — this moves no pay. A held tap accrues NO time until a
-- manager adds the shift, exactly as a held tap at another store already does.
--
-- REVERT: alter table storeops.tenants drop column if exists clock_in_schedule_policy;
--         (dropping the column restores today's gate everywhere: the reader falls back to the
--          house default when the column cannot be read — deploy-order safety, see
--          storeops/router._clock_in_policy_for_org.)

alter table storeops.tenants
  add column if not exists clock_in_schedule_policy text not null default 'allowed_stores';

comment on column storeops.tenants.clock_in_schedule_policy is
  'OWNER DIRECTIVE 2026-12-30. Which question gates a punch: allowed_stores = a tap is held only '
  'at a store the kiosk may not offer (home/scheduled/floater) — the house default and the '
  'behaviour before migration 1181; scheduled_only = a tap is held unless this person has a shift '
  'at THIS store TODAY, their own store included. Read in ONE place, '
  'storeops/clock_in_policy.policy_for_rows (index STOREOPS-23).';

-- The vocabulary is CLOSED, so a typo cannot become a policy nobody declared. The reader falls
-- back to the house default on any unknown word as well (never trap a rep on a config slip), but a
-- word that cannot be WRITTEN cannot go stale in the first place.
do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'tenants_clock_in_schedule_policy_check') then
    alter table storeops.tenants
      add constraint tenants_clock_in_schedule_policy_check
      check (clock_in_schedule_policy in ('allowed_stores', 'scheduled_only'));
  end if;
end $$;

-- A migration grants what it creates. The backend reaches every relation through PostgREST, and
-- service_role only: the browser never reads this table.
grant select, insert, update, delete on storeops.tenants to service_role;

-- ─────────────────────────────────────────────────────────────────────────────────────────────
-- SEPARATE, OWNER-APPROVED STEP — turning it on for one tenant. Not run by applying the file
-- above; paste it only for the tenant that asked for it.
--
--   update storeops.tenants set clock_in_schedule_policy = 'scheduled_only'
--    where org_id = '<the tenant that asked>';
--
-- To put a tenant back:
--   update storeops.tenants set clock_in_schedule_policy = 'allowed_stores'
--    where org_id = '<that tenant>';
-- ─────────────────────────────────────────────────────────────────────────────────────────────
