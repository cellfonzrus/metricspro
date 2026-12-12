-- 1161_achievement_bonus.sql — a flat AWARD for reaching a level on a metric, and its record on the
-- pay row (index §COMMCALC-122).
--
-- OWNER DIRECTIVE 2026-12-11, verbatim: *"3 is the minimum to qualify for the spiff of $10 only for
-- the month of December"*, said of trade-ins the day trade-ins became the eighth measured KPI.
--
-- WHAT THIS IS. One column on `commcalc.payout_config` — the table that already holds every rate,
-- spiff and tier threshold, per org and per period — and two on `commcalc.rep_commissions`, which
-- records what a rep was paid. Nothing here names a tenant, a carrier, a metric, a level, an amount
-- or a month: all six are the tenant's own declaration (RULE TWO — config, never code).
--
-- WHY A NEW SHAPE WAS NEEDED, stated so nobody re-derives it (the duplicate check is a build gate).
-- Three mechanisms already pay a rep extra and not one can express "reach three, be paid ten once":
--   · `payout_config.custom_spiffs` — a RATE times the rep's units of a named sales category. A $10
--     entry pays $10 per trade-in, not once at three, and carries no level and no end month.
--   · `trade_in_spiff` / `acima_spiff` / `upgrade_flat` — per-unit rates, same shape. (The house org
--     already pays $5 a trade-in through `trade_in_spiff`; this award is ON TOP and re-pays nothing.)
--   · `commcalc.incentive_rule` (mig 1072, the daily incentive) — the right shape at the wrong grain
--     and off the wrong vocabulary: a DAY's declared closing categories, not a MONTH's KPI metrics,
--     and its threshold kind splits a POOL among those who qualify rather than paying each a flat sum.
-- The comparator and the date arithmetic ARE reused: `management_incentive.qualifier_pass` and
-- `kpi_failing.period_within` / `metric_in_force`.
--
-- AN AWARD STATES ITS OWN LAST MONTH, and that is the point of this migration rather than a detail of
-- it. `boost_terms.config_in_force` (index §COMMCALC-109) deliberately carries a declaration FORWARD
-- into every month nobody re-declared — correct for a rate, which stands until it is changed, and
-- ruinous for "only for the month of December", which would then be paid again in January, February
-- and every month after, forever, with nobody re-declaring anything. `effective_to` is the half of
-- the dated-declaration class that migration 1159 left open. An award with no end is accepted and
-- REPORTED as unbounded, never silently treated as one month.
--
-- IT IS INERT UNTIL A TENANT DECLARES ONE. The column defaults to an empty list, no tenant has a
-- declaration, and the engine stamps nothing on a rep whose tenant declared none — so every stored
-- payout stays byte-identical when this is applied.
--
-- MONEY-TOUCHING: this makes a new kind of payment possible. It is surfaced for owner approval and
-- applied by hand; the code ships able to pay nothing until the declaration exists.
--
-- Additive + idempotent. No grant lines: both relations and their service_role grants already exist.
-- REVERT: alter table commcalc.payout_config   drop column if exists achievement_bonuses;
--         alter table commcalc.rep_commissions drop column if exists bonus_comm;
--         alter table commcalc.rep_commissions drop column if exists bonus_detail;

ALTER TABLE commcalc.payout_config
  ADD COLUMN IF NOT EXISTS achievement_bonuses JSONB DEFAULT '[]'::jsonb;

COMMENT ON COLUMN commcalc.payout_config.achievement_bonuses IS
  'The flat awards this org declares for this period: a JSON array of '
  '{label, metric_key, op, level, amount, effective_from, effective_to}. `metric_key` is one of THIS '
  'tenant''s own measured metrics (commcalc.carrier_kpi_metric, or the built-in set when it has '
  'declared none) — never a house list. `op` is one of gte/gt/lte/lt/eq and defaults to gte. '
  '`amount` is paid ONCE to a rep who reaches `level`, not per unit. `effective_from`/`effective_to` '
  'are periods spelled as months (''December 2026'' or ''2026-12''); an award with no `effective_to` '
  'is UNBOUNDED and keeps paying, because payout_config declarations carry forward (§COMMCALC-109). '
  'Read ONLY through achievement_bonus.resolve_awards, which dates it through '
  'device_history.period_sort_key and judges it with management_incentive.qualifier_pass.';

ALTER TABLE commcalc.rep_commissions
  ADD COLUMN IF NOT EXISTS bonus_comm NUMERIC(12,2);

ALTER TABLE commcalc.rep_commissions
  ADD COLUMN IF NOT EXISTS bonus_detail JSONB;

COMMENT ON COLUMN commcalc.rep_commissions.bonus_comm IS
  'What this rep was paid in achievement awards for the period (§COMMCALC-122). Already included in '
  'total_payout, and added AFTER the KPI tier — a flat award is not multiplied by 0.50 — but scaled '
  'by the KPI qualification gate''s multiplier when the tenant declared one (§COMMCALC-120). NULL on '
  'every row of every tenant that declared no award.';

COMMENT ON COLUMN commcalc.rep_commissions.bonus_detail IS
  'Why: {total, earned, gate_multiplier, withheld, awards[{label, metric_key, op, level, amount, '
  'value, measured, earned, paid}]}. `measured` false means nothing produced a number for that '
  'metric, which pays nothing and is reported as not measured rather than as a failed zero.';

-- VERIFICATION (safe to run on its own; expects three rows — achievement_bonuses jsonb,
-- bonus_comm numeric, bonus_detail jsonb):
SELECT table_name, column_name, data_type, is_nullable
  FROM information_schema.columns
 WHERE table_schema = 'commcalc'
   AND ((table_name = 'payout_config'   AND column_name = 'achievement_bonuses')
     OR (table_name = 'rep_commissions' AND column_name IN ('bonus_comm', 'bonus_detail')))
 ORDER BY table_name, column_name;
