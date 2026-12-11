-- 1157_dlar_rep_trade_in_columns.sql
-- ============================================================================
-- MetricsPro migration 1157 — the advocate report's three trade-in columns, at
-- EMPLOYEE grain (index §COMMCALC-118)
--
-- Owner, 2026-12-10, verbatim: *"the carrierdlar
-- https://boostelevatego.com/reports/advocate also has 3 more columns for teh
-- trade in , it shoudl be addded as another metric and teh report puled along
-- with other for employee level data"*.
--
-- WHAT WAS MEASURED, not guessed. The sweep's own field-arrival check
-- (`portal_cell.field_arrival`, §COMMCALC-16) has been listing these three as
-- fields the portal sends that no declaration reads, on every run — the last
-- six runs through 2026-12-10 18:31 UTC, 34 rep rows each:
--
--     trade_ins · trade_ins_received · trade_ins_reimbursed
--
-- The STORE grain already stores its own trade-in block (migration 1118) and it
-- carries real figures — November 2026: 95 trade-ins over 913 gross adds; the
-- first ten days of December: 46 over 350. The EMPLOYEE grain had no trade-in
-- column at all, so the per-rep figures the carrier has been sending for months
-- had nowhere to land.
--
-- WHY THREE COLUMNS AND NOT ONE DERIVED NUMBER. They are a funnel, not a split:
-- offered, received, reimbursed. Ingest records what arrived; what it MEANS is
-- derived at read time (the §19.28 ruling — a derived rate baked into a raw_*
-- column is invisible the month its denominator stops arriving).
--
-- THIS MOVES NO MONEY. `commcalc.calculator` and `commission_engine` do not
-- read these columns, and `harness_dlar_metric_catalog.py` fails the build if
-- they start to. Whether a trade-in figure becomes a SCORED KPI is a separate,
-- owner-declared choice: it would change every rep's "x of 7" and the tier
-- thresholds are counts of KPIs met.
--
-- Safe to run more than once. Additive. No existing value is read or rewritten.
--
-- REVERT: alter table commcalc.raw_dlar_rep
--           drop column if exists trade_ins,
--           drop column if exists trade_ins_received,
--           drop column if exists trade_ins_reimbursed;
-- ============================================================================

alter table commcalc.raw_dlar_rep
  add column if not exists trade_ins             numeric(14,4),
  add column if not exists trade_ins_received    numeric(14,4),
  add column if not exists trade_ins_reimbursed  numeric(14,4);

comment on column commcalc.raw_dlar_rep.trade_ins is
  'Advocate report `trade_ins`, as landed. The rep''s trade-ins for the period. Reported, not paid: '
  'which record a trade-in SPIFF counts has one home, commcalc.trade_in_basis, and the owner ruled '
  'on 2026-10-12 that it is the till (§COMMCALC-66).';
comment on column commcalc.raw_dlar_rep.trade_ins_received is
  'Advocate report `trade_ins_received`, as landed — of the rep''s trade-ins, how many the carrier '
  'records as physically received. Reported, never paid on.';
comment on column commcalc.raw_dlar_rep.trade_ins_reimbursed is
  'Advocate report `trade_ins_reimbursed`, as landed — of those received, how many the carrier '
  'records as reimbursed. This is the CARRIER''s reimbursement record, which the 2026-10-12 ruling '
  'says is not the record of what the store did. Reported, never paid on.';

-- (No grant line: `commcalc.raw_dlar_rep` exists since migration 002 and its
-- service_role grant is already in force. The house rule's grant requirement is
-- for a migration that CREATES a relation.)

-- ── CHECK IT WORKED ─────────────────────────────────────────────────────────
-- Run this afterwards. The three columns should be listed.
select column_name, data_type
from information_schema.columns
where table_schema = 'commcalc'
  and table_name = 'raw_dlar_rep'
  and column_name in ('trade_ins', 'trade_ins_received', 'trade_ins_reimbursed')
order by column_name;
