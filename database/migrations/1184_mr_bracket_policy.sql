-- 1184  MR BRACKET POLICY — the window arithmetic as DATA, never as code.
--
-- OWNER DIRECTIVE 2027-01-01: "keep the months for payout predefined it changeable from the
-- dashboard ... use everything from thr manual to build a proper workflow nothing should be random".
--
-- A carrier can make our rate depend on how long our customers keep paying, measured over a window
-- it defines. Every number in that definition — how far back the window starts, how long it runs,
-- how many replenishments count, the activation floor, and how long after the quarter the new rate
-- switches on — is a row here, so a second carrier with different numbers needs no code.
--
-- House defaults live on org 00000000-0000-0000-0000-000000000001. A tenant overrides by writing
-- its own row; nothing here is read unless a row exists, and a caller handed no row REFUSES.
--
-- Idempotent and additive. SEEDS NO RATES and moves no money: a bracket decides which declared
-- card applies, and the cards live on commcalc.carrier_expected_comp.
--
-- REVERT: drop table commcalc.mr_bracket_policy;

create table if not exists commcalc.mr_bracket_policy (
  id                       uuid primary key default gen_random_uuid(),
  org_id                   uuid not null,
  carrier_id               uuid,
  metric_key               text not null,
  sort_order               integer not null default 0,
  replenishments_required  integer not null,
  lookback_months          integer not null,
  window_months            integer not null default 3,
  min_activations          integer not null default 0,
  apply_offset_days        integer not null default 0,
  counted_until            text not null default 'quarter_end',
  measured_at              text not null default 'location',
  ratio_excluded_categories text[] not null default '{}',
  effective_date           date not null default current_date,
  notes                    text,
  created_at               timestamptz not null default now(),
  updated_at               timestamptz not null default now()
);

comment on column commcalc.mr_bracket_policy.sort_order is
  'The fallback ORDER. Policies are tried lowest first; a location must not be able to be measured
   on whichever window pays it best.';
comment on column commcalc.mr_bracket_policy.measured_at is
  'location | subagent_id — whether the bracket is set per door or per the carrier''s sub-agent
   identifier. An OPEN question on the current manual, which is why it is a row.';
comment on column commcalc.mr_bracket_policy.ratio_excluded_categories is
  'Plan categories that count towards the activation floor but not towards the ratio. The tenant''s
   own vocabulary; there is no house list behind it.';

create unique index if not exists mr_bracket_policy_key
  on commcalc.mr_bracket_policy (org_id, carrier_id, metric_key, effective_date) nulls not distinct;
create index if not exists mr_bracket_policy_lookup
  on commcalc.mr_bracket_policy (org_id, carrier_id, sort_order, effective_date desc);

-- Postgres has no `add constraint if not exists` for a check constraint, and the house rule is that
-- a migration is idempotent: re-running this file must not error. So each one is guarded on
-- pg_constraint by name.
do $$
begin
  if not exists (select 1 from pg_constraint
                 where conname = 'mr_bracket_policy_window_ck'
                   and conrelid = 'commcalc.mr_bracket_policy'::regclass) then
    alter table commcalc.mr_bracket_policy
      add constraint mr_bracket_policy_window_ck check (window_months >= 1) not valid;
  end if;
  if not exists (select 1 from pg_constraint
                 where conname = 'mr_bracket_policy_measured_at_ck'
                   and conrelid = 'commcalc.mr_bracket_policy'::regclass) then
    alter table commcalc.mr_bracket_policy
      add constraint mr_bracket_policy_measured_at_ck
      check (measured_at in ('location', 'subagent_id')) not valid;
  end if;
end $$;

grant select, insert, update, delete on commcalc.mr_bracket_policy to service_role;
