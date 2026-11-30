-- 1141_device_cost_pos_sale_basis.sql — SOLD MEANS SOLD (owner decision 2026-11-30, index §ACCOUNT-08)
--
-- OWNER, on the decision card: "Book it at the POS sale" — the card read: "Matches your own rule
-- (sold = sold). Costs stop lagging, but it restates September, October and November, so past profit
-- figures change." He has seen and accepted that past profit figures move.
--
-- HIS OWN RULE, from 2026-09-29: "cogs will be those phones which are activated and sold". SOLD —
-- which the platform measures every day at the point of sale — not "stamped sold by the
-- distributor", which is what `commcalc.asset_ledger.date_sold` actually means and which lags the
-- sale by one to three weeks.
--
-- WHAT WAS WRONG, MEASURED (house org 00000000-0000-0000-0000-000000000001, read-only 2026-11-30)
-- ----------------------------------------------------------------------------------------------
-- The P&L showed November net income of +$207,645.25 against October's -$28,443.17. Almost the whole
-- swing was ONE PAIR OF LINES pricing the SAME handsets out of TWO feeds that had landed to
-- different depths: the device-financing reimbursement revenue off the carrier statement (swept
-- daily, deep to 11-27) against device cost off the distributor's stamp (11-18, then a clean cliff
-- to zero for twelve consecutive days). Joined by IMEI, 325 of the 340 ledger-known handsets the POS
-- rang out on 11-19..11-30 still had no `date_sold`, against 0 of 554 for the 11-01..11-18 cohort.
--
-- It also mis-states CLOSED months: September's accrual device cost was measured at $274,482.69 on
-- 2026-09-29 and again on 2026-10-03, and the identical derivation now reads $419,348.87.
--
-- THE RESTATEMENT THIS BASIS PRODUCES (measured live, read-only, declared device lines only)
-- -----------------------------------------------------------------------------------------
-- RE-MEASURED after the refund-sign fix (see "A refund is not a negative quantity", below). An
-- EARLIER set of figures stood here and is superseded; it was measured while a refunded handset's
-- cost could book twice. These are the figures the PR body carries, and the two must agree.
--
--   month  units(net) priced  priced COGS   est.  est. COGS    NEW COGS   now (date_sold)     delta
--   2026-09   1,112   1,109    416,878.91     0       0.00    416,878.91     419,348.87   -2,469.96
--   2026-10   1,163   1,154    441,128.46     9   2,609.91    443,738.37     441,638.46   +2,099.91
--   2026-11     895     489    180,355.11   361 146,176.39    326,531.50     169,395.49  +157,136.01
--
-- Read the shape: for the two SETTLED months the restatement is immaterial, and SEPTEMBER'S DEVICE
-- COST FALLS ($2,469.96), so its net income IMPROVES — the two bases agree once the distributor has
-- caught up, and the sign can land either way. The whole effect is the OPEN month, which is exactly
-- the defect. Net income after the change, on the device line alone: November +$207,645.25 ->
-- +$50,509.24, October -$28,443.17 -> -$30,543.08.
--
-- NOT THE WHOLE PICTURE, and nobody should read these as the months' real profit: §ACCOUNT-07.2's
-- labour hole is still open on this org ($127,289.93 salaries + $16,446.01 rep commission =
-- $143,735.94/month unbooked for October and November, a TENANT DATA GAP, not a code defect). With
-- that stated, November reads about -$93,227 and October about -$174,279.
--
-- VALUES
--   device_cost_basis           'pos'          sale-time point-of-sale cost (`ext - gp`).
--                               'asset_ledger' the distributor's per-unit charge recognised at its
--                                              OWN `date_sold` stamp (mig 1041) — today's basis for
--                                              the house org, and the one this adds an answer to.
--                               'pos_sale'     the SAME per-unit charge, recognised when the POINT
--                                              OF SALE sold the handset, net of refunds. Carries the
--                                              same three inseparable consequences as 'asset_ledger'
--                                              (the PayGo cash line leaves COGS; the BS inventory
--                                              line comes from the same ledger), so an org cannot be
--                                              left half-switched.
--                               NULL           NOT DECLARED: resolve from the carrier preset, then
--                                              from the legacy device_cogs_mode. Byte-identical.
--
--   device_cost_estimate_basis  'none'           a handset the distributor has not BILLED yet books
--                                                NOTHING and is REPORTED on the line. Honest, and it
--                                                leaves November reading +$197,485.61.
--                               'model_median'   it is valued at the MEDIAN realised `owed_to_vip`
--                                                of the same `device_model`, booked, and COUNTED
--                                                SEPARATELY so an estimate never passes as a
--                                                measurement on any surface. A model with no priced
--                                                row at all values nothing and is reported.
--                               NULL             NOT DECLARED. Resolved WITH the cost basis, never
--                                                as a switch of its own: 'none' for every basis but
--                                                'pos_sale', and 'model_median' for that one.
--
-- WHY THE ESTIMATE COLUMN IS NOT SEPARATELY SWITCHABLE. Only 'pos_sale' can HAVE unpriced units: on
-- the distributor's stamp the price and the stamp arrive in the same snapshot, and the legacy POS
-- basis reads no ledger at all. So the resolution returns the cost basis and the estimate basis
-- TOGETHER from one home (`account/device_cogs.resolve_device_cost_basis`), the mig-1041 rule applied
-- to one more consequence, and `harness_device_pos_sale_cogs.py` fails the build if they can ever
-- disagree or if a caller branches on either column on its own.
--
-- RULE TWO: no tenant or carrier name anywhere. These are per-org config columns with house
-- defaults, resolved in exactly one place, and the house default for an UNDECLARED org changes
-- nothing on any tenant's books.
--
-- INERT BY CONSTRUCTION. This migration adds one nullable column, widens one CHECK constraint, and
-- does NOTHING else. It books no money, restates no period and sets no org's basis. Declaring the
-- basis is a SEPARATE, owner-approved statement (the UPDATE is in the PR body), and every period
-- computed after it RESTATES.
--
-- MONEY-TOUCHING (the columns are inert; the declaration is not). Surfaced for owner approval,
-- never applied by an agent.
--
-- Idempotent · additive · numbered.
-- REVERT:
--   ALTER TABLE commcalc.account_config DROP COLUMN IF EXISTS device_cost_estimate_basis;
--   ALTER TABLE commcalc.account_config DROP CONSTRAINT IF EXISTS account_config_device_cost_basis_check;
--   ALTER TABLE commcalc.account_config
--     ADD CONSTRAINT account_config_device_cost_basis_check
--       CHECK (device_cost_basis IS NULL OR device_cost_basis IN ('pos', 'asset_ledger'));
--   UPDATE commcalc.account_config SET device_cost_basis = NULL WHERE device_cost_basis = 'pos_sale';
--   -- The UPDATE is part of the revert on purpose: dropping 'pos_sale' from the constraint while a
--   -- row still holds it would leave a value the resolver cannot resolve, and `device_cogs.load_basis`
--   -- would read it as NOT DECLARED and silently restate that org back to its legacy basis. Setting
--   -- it to NULL makes that the same thing, said out loud.

-- The CHECK is replaced rather than added to: a second CHECK on one column is two places to look.
ALTER TABLE commcalc.account_config
  DROP CONSTRAINT IF EXISTS account_config_device_cost_basis_check;

ALTER TABLE commcalc.account_config
  ADD CONSTRAINT account_config_device_cost_basis_check
    CHECK (device_cost_basis IS NULL
           OR device_cost_basis IN ('pos', 'asset_ledger', 'pos_sale'));

ALTER TABLE commcalc.account_config
  ADD COLUMN IF NOT EXISTS device_cost_estimate_basis TEXT
    CHECK (device_cost_estimate_basis IS NULL
           OR device_cost_estimate_basis IN ('none', 'model_median'));

COMMENT ON COLUMN commcalc.account_config.device_cost_basis IS
  'migs 1041 + 1141 — THE ONE device-cost basis for this org. ''pos'' = sale-time point-of-sale cost '
  '(ext - gp). ''asset_ledger'' = the distributor''s per-unit charge recognised at its own date_sold '
  'stamp. ''pos_sale'' = the SAME charge recognised when the POINT OF SALE sold the handset, net of '
  'refunds (owner decision 2026-11-30: "sold means sold"); the distributor''s stamp lags the sale by '
  'one to three weeks, which read as a $207,645.25 November profit. Both ledger bases ALSO suppress '
  'the vip_device_pay cash line from COGS and force the BS inventory line to the same ledger''s '
  'as-of unsold value. NULL = NOT DECLARED: resolve from the carrier preset, then from the legacy '
  'device_cogs_mode (pre-1041 behaviour, byte-identical). Resolved in exactly one place: '
  'backend/app/modules/account/device_cogs.resolve_device_cost_basis. Never branch on this in code '
  'anywhere else (RULE TWO; harness_device_inventory_cogs.py section G and '
  'harness_device_pos_sale_cogs.py fail the build).';

COMMENT ON COLUMN commcalc.account_config.device_cost_estimate_basis IS
  'mig 1141 — how a handset the POINT OF SALE has sold but the distributor has NOT YET BILLED is '
  'valued, under device_cost_basis = ''pos_sale'' only. ''none'' = it books nothing and is REPORTED '
  'on the line (never valued at $0.00). ''model_median'' = the median realised owed_to_vip of the '
  'same device_model, booked and counted SEPARATELY so an estimate never passes as a measurement. '
  'NULL = NOT DECLARED. Resolved WITH the cost basis and never as a switch of its own — only '
  '''pos_sale'' can have unpriced units — by '
  'backend/app/modules/account/device_cogs.resolve_device_cost_basis / '
  'resolve_device_cost_estimate_basis.';
