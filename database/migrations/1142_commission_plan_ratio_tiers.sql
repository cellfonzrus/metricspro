-- 1142_commission_plan_ratio_tiers.sql
-- A TIER THRESHOLD MAY BE A RATIO, AND A RULE-SCOPED TIER MAY CARRY A PERCENTAGE.
--
-- Owner ask (Sanjot, slide 12 of the LuxeLink Zoom deck, 17 Nov 2026): one commission plan for both
-- markets, paying "$8.00 a device box, $4.00 a BYOD line, $0.00 an upgrade, accessories at 8% below
-- $60 a box / 12% from $60 to $89 / 16% at $90 and above — then a productivity multiplier of x0.75
-- under 15, x1.00 from 15 to 24 and x1.15 at 25 and above boxes per 100 SCHEDULED hours, on
-- everything earned above".
--
-- WHY THE EXISTING CONFIG CANNOT SAY THAT (measured against live schema, 2026-11-30)
-- ─────────────────────────────────────────────────────────────────────────────────
-- `commcalc.commission_tier` has exactly two threshold columns and two payout columns:
--   min_count          INTEGER  — a unit COUNT (mig 059)
--   min_attainment_pct NUMERIC  — a percentage of a store's FINANCING target (mig 273)
--   multiplier         NUMERIC  — what a plan-wide tier multiplies `tiered` rules by (mig 059)
--   unit_rate          NUMERIC  — the per-unit DOLLAR rate a rule-scoped tier substitutes (mig 273)
-- Neither threshold is a ratio of two measured quantities, and neither payout column is a PERCENTAGE,
-- so there was no way to express either half of the ask:
--   · "the rep's own accessory dollars PER BOX" is dollars / boxes, and it re-rates a `pct_price`
--     rule — `financing_tiers.apply_rule_tiers` only ever replaces a `flat_per_unit` amount, and
--     `plan_pay_gate.resolve_unit_basis` refuses to re-rate anything that is not flat_per_unit;
--   · "boxes per 100 SCHEDULED hours" has an hours denominator, and the plan engine read no hours at
--     all (`commission_engine.py` carried zero references to `scheduled_hours` or `shifts`).
--
-- WHY IT EXTENDS commission_tier RATHER THAN ADDING A PARALLEL TIER SYSTEM — the same reasoning
-- migration 273 wrote down, for the same table: the plan engine already loads, resolves, edits and
-- audits tiers, and a second tier table would drift from the first. A ratio tier is simply a tier
-- that answers "what did this rep produce per unit of something" instead of "how many did they sell",
-- and `tier_pct` is the percentage sibling of the `unit_rate` that migration 273 already added.
--
-- RULE TWO (config, never code). No carrier, tenant, market, product, department, month count, rate
-- or threshold appears anywhere in this file except in the HOUSE DEFAULT metric DEFINITIONS, which
-- name only measurable quantities ('boxes', 'accessory_dollars', 'scheduled_hours') and a scale —
-- never a tenant's own words. Every rate and every threshold is a `commission_tier` row the owner
-- types. The departments a box is counted from are NOT in here: they stay in that org's own
-- `commcalc.accessory_config.box_departments` declaration (mig 218), dereferenced through
-- `commcalc/device_vocabulary.declared_device_departments_with_basis` (owner directive 2026-10-30,
-- index §COMMCALC-49.10) — a vocabulary a tenant declares is a REQUIRED argument, never a default.
--
-- ⚠️ MONEY-ADJACENT, AND INERT BY CONSTRUCTION. Every column added here is NULLABLE with NO default
-- and NO backfill, and the code reads a NULL `min_ratio` / NULL `ratio_metric` / NULL
-- `tier_ratio_metric` / NULL `tier_pct` as "this is not a ratio tier". `plan_productivity.active()`
-- returns False for a plan with no such row, the commission engine then never calls anything in that
-- module, and the payout is BYTE-IDENTICAL line for line — asserted by the armed negative control in
-- `backend/harness_plan_ratio_tiers.py` §Z, which fails if a single number moves.
-- NO RATE, THRESHOLD OR DOLLAR AMOUNT IS SEEDED FOR ANY ORG. The metric DEFINITIONS seeded below are
-- measurement vocabulary, not policy: they say what "boxes per 100 hours" MEANS, never that anybody
-- is paid for it. Applying this file moves no money and alters no stored payout. What would move pay
-- is an owner declaring tier rows on a plan and then running Calculate.
--
-- Index §COMMCALC-87.
-- Additive. Idempotent. No column is dropped, renamed or re-typed; no existing row is updated.

-- ── 1. a tier threshold may be a RATIO, and a rule-scoped tier may substitute a PERCENTAGE ─────────
ALTER TABLE commcalc.commission_tier
  ADD COLUMN IF NOT EXISTS min_ratio    NUMERIC,
  ADD COLUMN IF NOT EXISTS ratio_metric TEXT,
  ADD COLUMN IF NOT EXISTS tier_pct     NUMERIC;

COMMENT ON COLUMN commcalc.commission_tier.min_ratio IS
  'Tier threshold expressed as a RATIO of two measured quantities (e.g. 25 = 25 boxes per 100 '
  'scheduled hours; 90 = $90 of accessories per box). NULL = this row keeps its count threshold '
  '(min_count) or its attainment threshold (min_attainment_pct, mig 273). The highest min_ratio that '
  'is <= the measured ratio wins, exactly as min_count does.';
COMMENT ON COLUMN commcalc.commission_tier.ratio_metric IS
  'Which commcalc.plan_ratio_metric.metric_key this row''s min_ratio is measured in. NULL on a '
  'plan-wide tier means "the plan''s own commission_plan.tier_ratio_metric"; NULL on a rule-scoped '
  'tier (rule_id set) with a min_ratio means the row is incomplete and is REPORTED, never guessed.';
COMMENT ON COLUMN commcalc.commission_tier.tier_pct IS
  'The PERCENTAGE a rule-scoped tier substitutes for its rule''s own `pct` when this band is reached '
  '(0.12 = 12%). The percentage sibling of mig 273''s `unit_rate`, for the %-of-basis payout kinds '
  '(pct_price / pct_gp / pct_mrc / pct_price_over_cost) that a per-unit dollar rate cannot express. '
  'NULL = this row does not re-rate a percentage.';

-- A ratio threshold is a measurement, so a NEGATIVE one is not a band anybody can reach, and a
-- negative percentage is not a rate. Both are refused here rather than paying a negative dollar.
-- NOT VALID is deliberate: the constraint applies to every INSERT and UPDATE from now on but does
-- NOT scan the existing table, so applying this file cannot fail on historic rows and takes no
-- exclusive lock on a money table.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'commission_tier_ratio_sane') THEN
    ALTER TABLE commcalc.commission_tier
      ADD CONSTRAINT commission_tier_ratio_sane
      CHECK ((min_ratio IS NULL OR min_ratio >= 0) AND (tier_pct IS NULL OR tier_pct >= 0))
      NOT VALID;
  END IF;
END $$;

-- ── 2. which ratio a PLAN's own tier ladder is measured in ────────────────────────────────────────
ALTER TABLE commcalc.commission_plan
  ADD COLUMN IF NOT EXISTS tier_ratio_metric TEXT;

COMMENT ON COLUMN commcalc.commission_plan.tier_ratio_metric IS
  'A commcalc.plan_ratio_metric.metric_key. Set = this plan''s tier ladder is selected by that RATIO '
  'instead of by a unit count, and `base_tier_metric` / `tier_count_basis` are not consulted for the '
  'threshold. NULL (every plan today) = the count ladder of migs 059/232, byte-identical. A plan whose '
  'tier_ratio_metric names a metric the org has not declared pays its multiplier of 1.0 and the run '
  'REPORTS that the metric is undeclared — it never falls back to a count ladder, because a count and '
  'a ratio are different policies and silently swapping them would pay the wrong reps.';

-- ── 2b. WHICH CLASSES THIS PLAN CALLS A BOX (owner ruling 2026-11-30) ─────────────────────────────
-- Sanjot, verbatim: *"Home internet routers count as a line."* A router is therefore not a device box
-- and must not take the box rate.
--
-- WHY THERE IS NO DEPARTMENT OR CATEGORY TO EXCLUDE — measured on LuxeLink's live October feed:
-- **149 Home Internet Router lines sit in department `BrandedHandset`, category `KittedBranded`,
-- byte-identical to the 613 real handsets beside them**, and 25 SIM kits plus 6 misfiled earphones sit
-- in `Handset`. The only thing separating a router from a phone in this feed is the PRODUCT
-- DESCRIPTION, and a product-name pattern written in code is exactly what RULE TWO forbids.
--
-- So the `box_class` match field resolves through THE ONE DEVICE CLASSIFIER already in this schema —
-- `commcalc.installment_category_rule` (mig 245) plus its built-in tail — and the owner separates the
-- rates in `match_value`: `box_class in phone,tablet` pays the box rate, `box_class in home_internet`
-- pays the line rate. NO NEW CLASSIFIER AND NO NEW DECLARATION TABLE.
--
-- This column is the one thing that cannot live in a rule: which classes the PRODUCTIVITY RATIO counts
-- as a box. Without it a plan could pay a box rate on home internet while its own multiplier silently
-- did not count those boxes, and no reader could see the disagreement. NULL/blank inherits the house
-- policy in `commcalc/device_vocabulary.DEFAULT_BOX_CLASSES` ('phone', 'tablet') — which is the
-- PERMITTED kind of house default (owner directive 2026-10-30): it is a POLICY over the platform's own
-- closed category vocabulary, not one tenant's own words standing in for another's.
ALTER TABLE commcalc.commission_plan
  ADD COLUMN IF NOT EXISTS box_classes TEXT;

COMMENT ON COLUMN commcalc.commission_plan.box_classes IS
  'Comma list of `box_class` values this plan counts as a device box, from the one device '
  'classifier''s vocabulary (commcalc/installment_category.CATEGORY_KEYS: phone / tablet / watch / '
  'home_internet / sim / accessory / unknown, plus any category_key this org''s own rules name). '
  'NULL or blank inherits the house policy (phone, tablet), which is every plan today. It decides '
  'what the PRODUCTIVITY RATIO counts; what each class is PAID is a commission_rule match_value, so '
  'the two can be set to agree and the run reports both.';

-- ── 2c. WHEN THIS PLAN GOVERNS A SALE (owner ruling 2026-11-30) ───────────────────────────────────
-- Sanjot, verbatim: *"The old payments will still be paid out from the old engine, which means the
-- system will parallelly generate their old commission to be paid out in the 3rd month."*
--
-- THE DEFECT THIS CLOSES, AND IT IS NOT ONLY ABOUT DEACTIVATION. `commission_engine._resolve_plan_for`
-- answers "which plan pays this rep" from TODAY'S plan table and TODAY'S assignments — and the
-- sale-triggered installment engine calls that SAME resolver for a sale made two months ago, then pays
-- only when `schedule.plan_id == plan.id`. So a historic sale's governing plan is re-derived from
-- current config, and BOTH of the obvious cutover moves silently stop money already earned:
--   · deactivating the old plan (`is_active = false`) — the resolver skips it, so the match fails;
--   · moving the assignments to the new plan — the resolver returns the NEW plan, so the match fails.
-- Either way LuxeLink's in-flight 3MR month-2 and month-3 installments (they paid $513.37 of October)
-- would stop, with nothing failing and no row saying why.
--
-- THE CLASS, NAMED: *which plan governed a sale is a question about the SALE'S DATE, and it was being
-- answered with today's configuration.* The fix is the date, in one place, for every caller of that
-- resolver — not a flag that keeps the old plan half-alive.
--
-- NULL = TODAY'S BEHAVIOUR EXACTLY. An undated plan governs every date, so nothing moves on apply.
-- The cutover is then: set `effective_to` on the old plan (it takes no sale after that date and keeps
-- servicing every installment already accrued), and `effective_from` on the new one. `is_active`
-- remains the hard "this plan pays nothing at all" switch and is deliberately NOT repurposed.
ALTER TABLE commcalc.commission_plan
  ADD COLUMN IF NOT EXISTS effective_from DATE,
  ADD COLUMN IF NOT EXISTS effective_to   DATE;

COMMENT ON COLUMN commcalc.commission_plan.effective_from IS
  'First SALE DATE this plan governs. NULL = no lower bound (every plan today). Judged against the '
  'sale''s own date, never the pay period, so a month-3 installment on an August sale still resolves '
  'through the plan that governed August.';
COMMENT ON COLUMN commcalc.commission_plan.effective_to IS
  'Last SALE DATE this plan governs, INCLUSIVE. NULL = no upper bound (every plan today). Setting it '
  'is how a plan stops taking new sales while its existing multi-month installments keep paying to '
  'term — the parallel run the owner asked for on 2026-11-30. Deactivating the plan instead would '
  'stop those installments, because the installment engine re-resolves the plan for each historic '
  'sale and `_resolve_plan_for` skips an inactive plan.';

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'commission_plan_effective_sane') THEN
    ALTER TABLE commcalc.commission_plan
      ADD CONSTRAINT commission_plan_effective_sane
      CHECK (effective_from IS NULL OR effective_to IS NULL OR effective_from <= effective_to)
      NOT VALID;
  END IF;
END $$;

-- ── 3. the metric VOCABULARY — per org, with house defaults (the report_pull_map shape, mig 207) ──
-- WHAT A ROW IS: a declaration that a named ratio EXISTS and what it is made of. It is not a rate, not
-- a threshold, and not a statement that anybody is paid for it. `numerator` and `denominator` may only
-- name a quantity the engine knows how to MEASURE — the allowlist lives in exactly one place,
-- `backend/app/modules/commcalc/plan_productivity.RATIO_NUMERATORS` / `RATIO_DENOMINATORS`, and a row
-- naming anything else is refused by the normalizer and reported, never measured as zero.
CREATE TABLE IF NOT EXISTS commcalc.plan_ratio_metric (
  org_id      UUID    NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001',
  -- The key a plan or a tier row refers to. Lower-case, underscored, a MEASUREMENT's name — never a
  -- carrier, tenant, market or product name (RULE TWO).
  metric_key  TEXT    NOT NULL,
  -- What a human is shown. The org may reword its own metric without the key moving under it.
  label       TEXT    NOT NULL,
  -- The measured quantity on top, from plan_productivity.RATIO_NUMERATORS.
  numerator   TEXT    NOT NULL,
  -- The measured quantity underneath, from plan_productivity.RATIO_DENOMINATORS. A ZERO or MISSING
  -- denominator is never divided by: the rep is reported `not_measured` and their multiplier stays
  -- 1.0, which is the same refusal `financing_tiers` makes for a store with no target.
  denominator TEXT    NOT NULL,
  -- What the ratio is expressed PER. 100 = "per 100 hours"; 1 = "per box". A plain multiplier on the
  -- quotient, so the thresholds an owner types are in the units they talk in.
  scale       NUMERIC NOT NULL DEFAULT 1,
  is_active   BOOLEAN NOT NULL DEFAULT true,
  notes       TEXT,
  updated_at  TIMESTAMPTZ DEFAULT NOW(),
  -- Stamped by router._caller_uid: WHO declared this, a uid or NULL, never a sentinel (§19.34).
  updated_by  TEXT,
  PRIMARY KEY (org_id, metric_key)
);

COMMENT ON TABLE commcalc.plan_ratio_metric IS
  'The ratio metrics a commission plan may tier on. Per org, with house-org defaults that a tenant row '
  'overrides on the same metric_key (the report_pull_map inheritance shape, mig 207). Declares what a '
  'ratio IS, never what it pays. Index §COMMCALC-87.';

-- The backend reaches every relation through PostgREST, and from 2026-10-30 Supabase no longer grants
-- new tables automatically (CLAUDE.md: a migration grants what it creates). service_role ONLY — the
-- browser never reads this table directly, so an `anon` grant would widen exposure, not fix anything.
GRANT SELECT, INSERT, UPDATE, DELETE ON commcalc.plan_ratio_metric TO service_role;

ALTER TABLE commcalc.plan_ratio_metric ENABLE ROW LEVEL SECURITY;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'commcalc'
                   AND tablename = 'plan_ratio_metric' AND policyname = 'open_all') THEN
    CREATE POLICY open_all ON commcalc.plan_ratio_metric FOR ALL USING (true) WITH CHECK (true);
  END IF;
END $$;

-- ── 4. HOUSE DEFAULTS — vocabulary for every tenant, policy for none ──────────────────────────────
-- These two rows are seeded on the HOUSE org only. Every tenant inherits them and may override either
-- one with its own row on the same metric_key. Seeding them pays nobody anything: a metric with no
-- commission_tier row referring to it is never measured, and `plan_productivity.active()` stays False.
-- ON CONFLICT DO NOTHING so a re-run cannot overwrite an owner's edited label or scale.
INSERT INTO commcalc.plan_ratio_metric
  (org_id, metric_key, label, numerator, denominator, scale, is_active, notes)
VALUES
  ('00000000-0000-0000-0000-000000000001', 'boxes_per_100_hours',
   'Boxes per 100 scheduled hours', 'boxes', 'scheduled_hours', 100, true,
   'Device boxes sold divided by the rep''s own SCHEDULED hours, times 100. Boxes are counted from '
   'the org''s own accessory_config.box_departments declaration; scheduled hours from storeops.shifts. '
   'A rep with no schedule is reported not_measured, never scored as zero.'),
  ('00000000-0000-0000-0000-000000000001', 'accessory_dollars_per_box',
   'Accessory dollars per box', 'accessory_dollars', 'boxes', 1, true,
   'The rep''s OWN accessory revenue divided by their OWN device boxes. Accessory dollars come from '
   'the same accessory classification the pay path already uses for an `accessory` rule, so the ratio '
   'and the dollars it re-rates can never be classified differently. A rep with no boxes is reported '
   'not_measured.')
ON CONFLICT (org_id, metric_key) DO NOTHING;

NOTIFY pgrst, 'reload schema';

SELECT 'Migration 1142 complete — commission_tier.min_ratio/ratio_metric/tier_pct, '
       'commission_plan.tier_ratio_metric + box_classes + effective_from/effective_to, '
       'commcalc.plan_ratio_metric (+2 house metric definitions). '
       'INERT: no tier row references a metric, no plan is dated and no plan names its box classes, '
       'so every payout is byte-identical.' AS result;

-- REVERT
-- ──────
-- The BEHAVIOUR reverts with no DDL at all, because every column is inert while NULL:
--   UPDATE commcalc.commission_tier
--      SET min_ratio = NULL, ratio_metric = NULL, tier_pct = NULL
--    WHERE org_id = '<org>';                       -- then re-run Calculate for the affected periods
--   UPDATE commcalc.commission_plan SET tier_ratio_metric = NULL WHERE org_id = '<org>';
-- To revert the SCHEMA as well (only safe once no row above carries a value):
--   ALTER TABLE commcalc.commission_tier DROP CONSTRAINT IF EXISTS commission_tier_ratio_sane;
--   ALTER TABLE commcalc.commission_tier DROP COLUMN IF EXISTS min_ratio;
--   ALTER TABLE commcalc.commission_tier DROP COLUMN IF EXISTS ratio_metric;
--   ALTER TABLE commcalc.commission_tier DROP COLUMN IF EXISTS tier_pct;
--   ALTER TABLE commcalc.commission_plan DROP COLUMN IF EXISTS tier_ratio_metric;
--   ALTER TABLE commcalc.commission_plan DROP COLUMN IF EXISTS box_classes;
--   ALTER TABLE commcalc.commission_plan DROP CONSTRAINT IF EXISTS commission_plan_effective_sane;
--   ALTER TABLE commcalc.commission_plan DROP COLUMN IF EXISTS effective_from;
--   ALTER TABLE commcalc.commission_plan DROP COLUMN IF EXISTS effective_to;
--   DROP TABLE IF EXISTS commcalc.plan_ratio_metric;   -- drops its RLS policy and grants with it
-- ⚠️ Reverting the config is NOT enough once a period has been calculated under a ratio tier: the
-- stored commcalc.rep_commissions rows for that period must be RECALCULATED, which is a money action
-- for the owner to approve and run.
