-- 1185  MR BRACKET GRID — the thresholds and the ladder each bracket pays, as DATA.
--
-- OWNER DIRECTIVE 2027-01-01: "the bracket grid be shown on top of the page for thr user to
-- understand, the grid could be customizable with admin rights, but prefill now with current data".
--
-- One row per org x carrier x store-size band x bracket. `min_rate` is the FLOOR of the band for
-- each metric, so the bands cannot overlap or leave a gap by accident; `rung_pct` is the ladder
-- that bracket pays, rung by rung, which the rate home then declares against.
--
-- The carrier whose manual prompted this numbers its own slides in the OPPOSITE order to its
-- contract. Nothing here matches on a bracket LABEL: the importer matches on the threshold.
--
-- Idempotent and additive. SEEDS NO RATES on any tenant and moves no money.
--
-- REVERT: drop table commcalc.mr_bracket_grid;

create table if not exists commcalc.mr_bracket_grid (
  id              uuid primary key default gen_random_uuid(),
  org_id          uuid not null,
  carrier_id      uuid,
  store_size_key  text not null,
  store_size_label text,
  size_min_doors  integer,
  size_max_doors  integer,
  bracket         text not null,
  min_rate        jsonb not null default '{}'::jsonb,
  rung_pct        jsonb not null default '{}'::jsonb,
  ladder_total_pct numeric,
  effective_date  date not null default current_date,
  notes           text,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);

comment on column commcalc.mr_bracket_grid.min_rate is
  'The FLOOR of this band per metric key, e.g. {"7MR": 0.57, "4MR": 0.80}. A metric the row does
   not name is not declared for this bracket, and a read of it refuses rather than defaulting.';
comment on column commcalc.mr_bracket_grid.rung_pct is
  'What this bracket pays per rung, e.g. {"1": 0.50, "2": 0.75}. Presentation and planning only —
   the rate a payment is PRICED at stays on commcalc.carrier_expected_comp, which gains the bracket
   dimension in migration 1186. Two homes for one rate is the defect the house rules forbid.';

create unique index if not exists mr_bracket_grid_key
  on commcalc.mr_bracket_grid (org_id, carrier_id, store_size_key, bracket, effective_date)
  nulls not distinct;
create index if not exists mr_bracket_grid_lookup
  on commcalc.mr_bracket_grid (org_id, carrier_id, store_size_key, effective_date desc);

grant select, insert, update, delete on commcalc.mr_bracket_grid to service_role;
