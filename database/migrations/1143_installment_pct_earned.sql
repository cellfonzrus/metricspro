-- 1143_installment_pct_earned.sql
-- ════════════════════════════════════════════════════════════════════════════════════════════════
-- A MULTI-MONTH INSTALLMENT MAY PAY A PERCENTAGE OF THE **EARNED COMMISSION**
-- Index §COMMCALC-90. Owner ruling 2026-11-30 / clarified 2026-12-02.
-- ════════════════════════════════════════════════════════════════════════════════════════════════
-- Owner 2026-11-30: *"a 2-installment option — 50% in month 1, 50% in month 3"*, on the EARNED
-- COMMISSION, switchable, default OFF. Owner 2026-12-02 on the gate for the second half: *"the split
-- of 50% for the 3rd mnth is basedon the fact that we get paid the 3rd month commission on those
-- lines ... if we dont get paid then teh employee does not get paid thier commission eiher"*, and on
-- a decision card stating the consequence he chose "Require a month-3 carrier residual".
--
-- THAT GATE IS NOT IN THIS FILE, BECAUSE IT ALREADY EXISTS. `plan_installment_schedule.gate_mode`
-- has carried 'paid_residual' as its DEFAULT since migration 201, and `gate_from_month` sets the
-- first gated month. A 50/50 that pays month 1 ungated and month 3 only when the carrier is still
-- paying us is `gate_mode='paid_residual'`, `gate_from_month=2` — config rows, no new mechanism.
--
-- WHAT THIS FILE ADDS: one rate column, and two provenance columns so the money names its basis.
--   plan_installment_line.earned_pct      the rate (0.50 = 50% of the earned commission)
--   sale_installment_ledger.earned_at_pay the earned figure the percentage was taken of
--   sale_installment_ledger.earned_basis  WHERE that figure came from ('plan_engine_deferred') or
--                                         why there isn't one ('earned_unresolved')
--
-- ADDITIVE + IDEMPOTENT + INERT: every column defaults to 0 / NULL and no row anywhere sets
-- payout_kind='pct_earned', so until a tenant configures one the engines read exactly what they read
-- today and no payout figure moves. Proven DB-free by `backend/harness_pct_earned_installments.py`
-- §A (default-off byte-identity).
--
-- NOT A NEW RELATION: both tables already exist (mig 201). The grants below are restated anyway,
-- idempotently and `service_role` ONLY, so the house rule "a migration grants what it creates" can
-- never be satisfied by accident — the browser never reads these tables, so an `anon` grant would
-- widen exposure rather than fix anything (enforced by harness_data_api_grant_guard.py).
--
-- Run in the Supabase SQL editor. MONEY-TOUCHING: owner approval before applying.
-- ════════════════════════════════════════════════════════════════════════════════════════════════

-- ── 1. the rate: what percentage of the earned commission this month pays ────────────────────────
ALTER TABLE commcalc.plan_installment_line
  ADD COLUMN IF NOT EXISTS earned_pct NUMERIC NOT NULL DEFAULT 0;

COMMENT ON COLUMN commcalc.plan_installment_line.earned_pct IS
  'Used when payout_kind=''pct_earned'': the share of the sale''s EARNED plan commission this '
  'installment month pays (0.50 = 50%). The month-1 + month-3 rows of a 50/50 split carry 0.50 '
  'each. Zero (the default) for every flat / pct_mrc month. §COMMCALC-90.';

-- ── 2. the provenance: every installment row says what its earned figure was, and whose ──────────
ALTER TABLE commcalc.sale_installment_ledger
  ADD COLUMN IF NOT EXISTS earned_at_pay NUMERIC;
ALTER TABLE commcalc.sale_installment_ledger
  ADD COLUMN IF NOT EXISTS earned_basis  TEXT;

COMMENT ON COLUMN commcalc.sale_installment_ledger.earned_at_pay IS
  'The EARNED plan commission this chain''s percentage was taken of, as the plan engine reported it '
  '(its own deferred per-line figures, scaled by the rep''s own tier multiplier). NULL for every '
  'flat / pct_mrc row. §COMMCALC-90.';
COMMENT ON COLUMN commcalc.sale_installment_ledger.earned_basis IS
  'WHERE earned_at_pay came from: ''plan_engine_deferred'' = read from the plan engine''s deferred '
  'lines; ''earned_unresolved'' = the plan engine deferred nothing for this chain, so the month was '
  'REFUSED and paid nothing rather than paying a percentage of an unknown number. §COMMCALC-90.';

-- ── 3. grants — service_role only, the backend reaches both through PostgREST ─────────────────────
GRANT SELECT, INSERT, UPDATE, DELETE ON commcalc.plan_installment_line  TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON commcalc.sale_installment_ledger TO service_role;

-- REVERT:
--   ALTER TABLE commcalc.plan_installment_line   DROP COLUMN IF EXISTS earned_pct;
--   ALTER TABLE commcalc.sale_installment_ledger DROP COLUMN IF EXISTS earned_at_pay;
--   ALTER TABLE commcalc.sale_installment_ledger DROP COLUMN IF EXISTS earned_basis;
-- REVERT NOTE: dropping earned_pct deletes the configured split rate. A schedule month still
-- carrying payout_kind='pct_earned' would then read a column that is gone, resolve its rate to 0 and
-- pay $0.00 — so the revert must set those months back to 'flat' / 'pct_mrc' FIRST:
--   UPDATE commcalc.plan_installment_line SET payout_kind='flat' WHERE payout_kind='pct_earned';
-- The already-written ledger rows keep their earned_at_pay / earned_basis until those two columns
-- are dropped, so the audit trail of what was paid survives the revert of the rate.
