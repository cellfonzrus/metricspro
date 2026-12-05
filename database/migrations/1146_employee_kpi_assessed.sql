-- 1146_employee_kpi_assessed.sql
-- WHETHER A PERSON IS ASSESSED ON REP KPIs — one declaration, on the person's own record.
-- Index §COMMCALC-100. Owner ruling 2026-12-05: "Non selling manager is not assessed on kpi",
-- said of the district manager whose Carrier App % read 250% because he signs customers up for the
-- app at doors where he makes no activations of his own.
--
-- REPORTS ONLY (the owner's own choice on 2026-12-05, of three options offered): the six surfaces
-- that JUDGE a person's KPI performance dereference this flag — the failing-KPI report, the
-- coaching card, the targets action plan, the HR KPI letter (including the automatic two-month
-- miss letter), the rep's own commission screen and the productivity KPI standards. The commission
-- ENGINE does not read it: an exempt person's tier, payout and stored kpi_values are untouched and
-- no period is re-scored. Changing that is a money decision and a separate migration.
--
-- DEFAULT TRUE, so every tenant reads exactly what it read before this column existed and the
-- feature can only ever take someone OUT of a report. NULL is read as assessed too (the backend's
-- `kpi_assessment.declares_exempt` treats only an explicit false as a declaration), so an
-- existing row needs no backfill and none is done here.
--
-- Additive and idempotent. No grant statement: storeops.employees already exists and its
-- service_role grants cover a new column (the house grant rule is for a new relation).
--
-- REVERT: alter table storeops.employees drop column if exists kpi_assessed;

alter table if exists storeops.employees
  add column if not exists kpi_assessed boolean not null default true;

comment on column storeops.employees.kpi_assessed is
  'Is this person assessed on the rep KPI scorecard? false exempts them from the KPI reports, the '
  'coaching card, the action plan, the HR KPI letters and the productivity KPI standards. Read by '
  'commcalc.kpi_assessment (index §COMMCALC-100); NOT read by the commission engine, so it moves '
  'nobody''s pay. Default true — silence means assessed.';
