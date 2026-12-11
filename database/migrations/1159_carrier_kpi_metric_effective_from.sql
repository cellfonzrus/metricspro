-- 1159_carrier_kpi_metric_effective_from.sql — a KPI declaration carries a START DATE.
--
-- OWNER DIRECTIVE 2026-12-11: trade-ins become the eighth scored KPI, "measured for payout,
-- effective January". There was nowhere to say "effective January".
--
-- WHY THIS COLUMN EXISTS. commcalc.carrier_kpi_metric (migration 060) says WHICH metrics a tenant is
-- scored on, and said nothing about WHEN each one started counting. So saving a metric made it scored
-- for every period that has ever existed, the instant it was saved — and the commission engine
-- recalculates closed months on demand (a late feed landing queues one). A metric added in December
-- would therefore re-score November and October the next time anything recalculated them, moving pay
-- on months that were already paid, with nobody asking for it.
--
-- THE SAME CLASS, TWICE ALREADY (CLAUDE.md, "name the class, not the instance"): index §COMMCALC-86,
-- a policy stored per period that evaporated the month after it was set; and LuxeLink's clocked-hours
-- switch, which needed a dated floor so September and October stayed untouched. A policy has a start.
--
-- TEXT, not a date, because a period in this platform is a month SPELLED many ways ('January 2027',
-- '2027-01'): commcalc.device_history.period_sort_key is the one home that collapses the spellings,
-- and kpi_failing.metric_in_force compares through it. Storing a date here would invent a second
-- notion of "which month is this" beside the one every other period column already uses.
--
-- NULL = in force for every period, which is what all 36 live rows across three tenants are today,
-- so applying this changes nothing until somebody dates a metric.
--
-- Additive + idempotent. No grant line: the relation and its service_role grant exist since 060.
-- REVERT: alter table commcalc.carrier_kpi_metric drop column if exists effective_from;

ALTER TABLE commcalc.carrier_kpi_metric
  ADD COLUMN IF NOT EXISTS effective_from TEXT;

COMMENT ON COLUMN commcalc.carrier_kpi_metric.effective_from IS
  'The first period this metric is scored in, spelled as a period (''January 2027'' or ''2027-01''). '
  'NULL means in force for every period. Read ONLY through kpi_failing.defs_in_force, which compares '
  'through device_history.period_sort_key — never as a string, because ''January 2027'' sorts before '
  '''December 2026'' as text. A metric dated into the future is not scored, and not paid on, before it.';

-- VERIFICATION (safe to run on its own; expects one row, data_type 'text', is_nullable 'YES'):
SELECT column_name, data_type, is_nullable
  FROM information_schema.columns
 WHERE table_schema = 'commcalc'
   AND table_name   = 'carrier_kpi_metric'
   AND column_name  = 'effective_from';
