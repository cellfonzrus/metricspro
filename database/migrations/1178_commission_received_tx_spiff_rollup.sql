-- 1178_commission_received_tx_spiff_rollup.sql — the PRE-FOLD the month-of-life rungs need:
-- the master-agent daily-transaction month-spiff rows per (period, processor account, order type,
-- product label), so "how much have we received, by month-of-life rung, per store" does not have to
-- page a six-figure row count into Python (OWNER DIRECTIVE 2026-12-20, index §COMMCALC-139).
--
-- WHY IT EXISTS. The owner, reading the Commission Received report: "as per teh report are we saying
-- that we are not receiving the m2-m6 for any of the stores and the rest of the commssioin we are
-- receiving is for only m1". Measured: no — the carrier pays the trailing rungs as CASH ROWS on this
-- feed, with the rung written into the product label, and the report read only the commission
-- sheet's six spiff columns, which that carrier leaves blank. The fix makes the report read the rows
-- (shipped, read-only, no migration). THIS migration only removes the cost of reading them.
--
-- THE RUNG IS NOT COMPUTED HERE, AND THAT IS THE POINT. "Which month-of-life rung does this label
-- state" has exactly one home — `commcalc/commission_ledger.month_leg_of` — and a second copy of it
-- in SQL is precisely the divergence the whole change exists to prevent. So this function groups by
-- the product LABEL and returns it verbatim; the backend asks the one home. The fold is still worth
-- having: measured live 2026-12-20 on the largest tenant, 134,173 rows collapse to 7,420 distinct
-- (period, account, order type, label) cells — 18x fewer — and the classifier runs once per cell.
--
-- READ-ONLY / REPORTING ONLY. One STABLE aggregate function. NO table, NO column, NO index, NO data
-- change, NO policy, NO backfill. It moves no payout, no rate, no tier and no calc input, and it
-- computes nothing that is not already computed: `commcalc/ma_store_money.group_spiffs` folds
-- exactly these sums in Python today, over exactly these rows, and its `n` is this function's `n`.
--
-- NO TENANT'S VOCABULARY IS FROZEN INTO THIS FILE. `p_order_types` is the caller's parameter, taken
-- from the ORG's own `commission_org_config.pl_ma_spiff_order_types` declaration — and there is NO
-- default: the one place a house default is banned is a vocabulary a tenant declares (owner
-- directive 2026-10-30). An empty or NULL array therefore matches NOTHING, which is the honest
-- answer for an org that has declared none, and the surface says so in words.
--
-- CASE-INSENSITIVE, like the rule it serves. `ma_store_pnl.ma_tx_bookings` compares the family with
-- `lower()`, so this function does too (`lower(t.order_type) = ANY (lower-folded p_order_types)`).
-- A filter stricter than the rule it narrows for would drop rows the rule accepts, in silence.
--
-- THE ACCOUNT COLUMN IS A FACT WITH ONE HOME, AND THAT HOME IS NOT THIS FILE — the same statement
-- migration 1177 makes, for the same reason. SQL cannot dereference
-- `data_lineage_registry.store_account_column('raw_ma_daily_tx')`, so this file necessarily spells
-- `account_id`; the OUTPUT column is the neutral `account`, so the consumer reads a fixed name and
-- keeps asking the registry for the FEED's name.
--
-- SIGNS ARE NOT APPLIED HERE, exactly as in migrations 274, 278 and 1177: RAW sums only. The feed
-- writes `retail_cost` NEGATIVE when money comes in, and the backend's own booking rule flips it, so
-- the rule stays where it already lives.
--
-- PERIOD SPELLING. `p_periods` is the caller's `_pvariants()` list, so 'June 2026' and '2026-06'
-- both match. A `= period` here would silently return zero rows — the recurring bug class in this
-- module, and the reason 278, 1177 and this file all say the same thing.
--
-- DEGRADES GRACEFULLY, AND THAT IS TESTED. Until this runs, `ma_store_money.read_spiffs` pages the
-- rows narrowed to the org's declared families (measured 13,343 of 134,173 rows, 2.2 s for a
-- three-month window) exactly as it does today, and the page merely stays slower;
-- `tests/unit/test_the_trailing_rungs_the_carrier_pays.py` and
-- `tests/integration/test_commission_received_reports_the_trailing_rungs.py` both run on the paged
-- path, so an un-applied 1178 breaks nothing and the fallback stays exercised.
--
-- IDEMPOTENT: CREATE OR REPLACE + an explicit, repeatable GRANT. Safe to run twice.
--
-- REVERT: DROP FUNCTION IF EXISTS commcalc.commission_received_tx_spiff_rollup(uuid, text[], text[]);
--         Nothing else to undo — the function owns no data. The only consequence of dropping it is
--         that `ma_store_money.read_spiffs` returns to paging the rows (see UNDO.sql).

CREATE OR REPLACE FUNCTION commcalc.commission_received_tx_spiff_rollup(
    p_org_id uuid, p_periods text[], p_order_types text[])
RETURNS TABLE (period text,
               account text,
               order_type text,
               product_name text,
               retail_cost numeric,
               n bigint)
LANGUAGE sql STABLE AS $$
  SELECT t.period,
         t.account_id::text,
         t.order_type,
         t.product_name,
         sum(coalesce(t.retail_cost, 0)),
         count(*)
    FROM commcalc.raw_ma_daily_tx t
   WHERE t.org_id = p_org_id
     AND t.period = ANY (p_periods)
     AND lower(coalesce(t.order_type, '')) = ANY (
           SELECT lower(btrim(x)) FROM unnest(coalesce(p_order_types, ARRAY[]::text[])) AS x)
   GROUP BY 1, 2, 3, 4;
$$;

-- A FUNCTION IS NOT A RELATION, so `harness_data_api_grant_guard.py` does not ask for a grant here.
-- It is written anyway, for the same reason that guard exists: this migration states what it needs
-- instead of inheriting it from a default that lives in the Supabase dashboard rather than in this
-- repository. `service_role` ONLY — the browser never calls this.
GRANT EXECUTE ON FUNCTION commcalc.commission_received_tx_spiff_rollup(uuid, text[], text[])
    TO service_role;

COMMENT ON FUNCTION commcalc.commission_received_tx_spiff_rollup(uuid, text[], text[]) IS
  'The master-agent daily-transaction MONTH-SPIFF rows, pre-folded per period, processor account, order type and product label, for the Commission Received breakout''s and the commission leg trend''s month-of-life rungs (index §COMMCALC-139). The RUNG IS DELIBERATELY NOT COMPUTED HERE: "which month-of-life rung does this label state" has one home, commcalc/commission_ledger.month_leg_of, and a second copy in SQL would be free to disagree with it — so the product label is returned verbatim and the backend asks that one home. p_order_types is the ORG''s own commission_org_config.pl_ma_spiff_order_types declaration, matched case-insensitively exactly as ma_store_pnl.ma_tx_bookings matches it, and has NO default: a tenant''s vocabulary is never a house default (owner directive 2026-10-30), so an empty array matches nothing and the surface says so. The account is returned as the neutral column "account" so the backend keeps dereferencing data_lineage_registry.store_account_column for the FEED''s own column name. RAW sums — the backend applies the feed''s sign convention. Reporting only; never an input to a payout. Measured 2026-12-20: 134,173 rows fold to 7,420 cells on the largest tenant.';
