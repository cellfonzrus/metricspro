-- 1183  THE RATE HOME GAINS ONE DIMENSION: which bracket a rate prices.
--
-- The bracket decides WHICH rate card applies. That makes it a dimension of the existing rate home,
-- exactly as migration 1180 made the rung one — not a second table of rates.
--
-- NULLS NOT DISTINCT, so a row naming no bracket still means "any bracket in this window" and every
-- declaration already live keeps its meaning. No tenant's figures move on the day this applies.
-- A bracket-specific row beats a bracket-agnostic one through carrier_expected_comp._precedence
-- and nowhere else.
--
-- SEEDS NO RATES. A rate card is a contract and the platform does not type one on a tenant's
-- behalf. Nothing moves until a bracket row is declared.
--
-- REVERT:
--   drop index if exists commcalc.cec_bracket_lookup;
--   drop index if exists commcalc.carrier_expected_comp_key;
--   create unique index carrier_expected_comp_key on commcalc.carrier_expected_comp
--     (org_id, carrier_id, product_key, component_key, plan_category, rung, effective_date)
--     nulls not distinct;
--   alter table commcalc.carrier_expected_comp drop column if exists bracket;

alter table commcalc.carrier_expected_comp
  add column if not exists bracket text;

comment on column commcalc.carrier_expected_comp.bracket is
  'Which replenishment bracket this rate prices. NULL means any bracket. Resolved by
   commcalc.mr_bracket and passed to rung_expectation_detail as a REQUIRED argument — a caller that
   has not asked the org which bracket a location is in must not be able to answer.';

drop index if exists commcalc.carrier_expected_comp_key;
create unique index carrier_expected_comp_key
  on commcalc.carrier_expected_comp
  (org_id, carrier_id, product_key, component_key, plan_category, rung, bracket, effective_date)
  nulls not distinct;

create index if not exists cec_bracket_lookup
  on commcalc.carrier_expected_comp (org_id, carrier_id, component_key, bracket, effective_date desc);

grant select, insert, update, delete on commcalc.carrier_expected_comp to service_role;
