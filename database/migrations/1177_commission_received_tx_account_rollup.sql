-- 1177_commission_received_tx_account_rollup.sql — migration 278's roll-up, ONE GRAIN FINER:
-- per (period, processor account), so "how much has THIS STORE received" does not have to page a
-- six-figure row count into Python (OWNER DIRECTIVE 2026-12-20, index §COMMCALC-138c).
--
-- OWNER DIRECTIVE 2026-12-20 (verbatim, in-chat): "Prepare the new migration".
-- It answers the cost §COMMCALC-138 stated and did not pay:
--   "the daily-tx feed is the one feed with no account-grained aggregate in the database (mig 278
--    groups by period), so the grain pages its rows — measured 2.3s -> 23.7s on a 12-month window
--    for the largest tenant … A per-account roll-up would remove the cost and is NOT applied: it is
--    a migration."
--
-- READ-ONLY / REPORTING ONLY. One STABLE aggregate function. NO table, NO column, NO index, NO data
-- change, NO policy, NO backfill. It moves no payout, no rate, no tier and no calc input, and it
-- computes nothing that is not already computed — `commcalc/ma_store_money.group_tx` folds exactly
-- these sums in Python today, over exactly these rows.
--
-- MEASURED BEFORE IT WAS WRITTEN (live, 2026-12-20, the 12 months to November 2026):
--   • largest tenant on this feed — 118,580 rows in the window, 24 accounts, 11 periods;
--     `ma_store_money.read_tx` pages them in 19.45 s.
--   • the house org has NO rows on this feed in that window (its master-agent money is on
--     `raw_ma_commission`), which is why the grain's cost shows on one tenant and not the other.
--
-- WHY A SECOND FUNCTION AND NOT A WIDER 278. `commission_received_tx_rollup`'s signature and return
-- shape are consumed by `router._breakout_tx_rows` today; adding a column to its RETURNS TABLE would
-- change that contract for a caller that does not want the account dimension (`by_store=0` is the
-- whole point of being able to switch the axis off). The two functions compute the same sums over
-- the same rows at two grains, and Σ(per-account) == the per-period row BY CONSTRUCTION — the
-- aggregate expressions below are character-for-character 278's. This is not a second derivation of
-- a figure: it is the same derivation with one more GROUP BY column, which is the only honest way to
-- have both without one drifting from the other.
--
-- THE ACCOUNT COLUMN IS A FACT WITH ONE HOME, AND THAT HOME IS NOT THIS FILE.
-- `data_lineage_registry.store_account_column('raw_ma_daily_tx')` is where the backend learns which
-- column this feed names the dealer's processor account in — it has already changed once. SQL cannot
-- dereference that registry, so this file necessarily spells `account_id`; what it does NOT do is
-- hand that spelling to the backend. The output column is the neutral `account`, so the consumer
-- reads a fixed name and keeps asking the registry for the FEED's name. A rename of the feed column
-- therefore touches this one file (and the RPC starts erroring, which the consumer's fallback
-- already handles by paging the rows — slower, never wrong). `harness_ma_tx_account_rollup.py` §S
-- fails the build if this file and the registry stop agreeing.
--
-- SIGNS ARE NOT APPLIED HERE, exactly as in 278 and in mig 274: RAW sums only. The tenant's
-- configured residual sign (`whatif_source_config.residual_sign`) is applied in the backend so the
-- rule stays CONFIG, not SQL. The residual ORDER TYPE is likewise the caller's parameter with the
-- same house default 278 carries — no tenant's vocabulary is frozen into this file.
--
-- PERIOD SPELLING. `p_periods` is the caller's `_pvariants()` list, so 'June 2026' and '2026-06'
-- both match. A `= period` here would silently return zero rows — the recurring bug class in this
-- module, and the reason 278 says the same thing.
--
-- DEGRADES GRACEFULLY, AND THAT IS TESTED. Until this runs, `ma_store_money.read_tx` pages the raw
-- rows exactly as it does today and the page merely stays slow; `tests/unit/
-- test_the_account_rollup_degrades_to_the_paged_read.py` asserts the fallback, so an un-applied 1177
-- breaks nothing. No other surface reads this function.
--
-- IDEMPOTENT: CREATE OR REPLACE + an explicit, repeatable GRANT. Safe to run twice.
--
-- REVERT: DROP FUNCTION IF EXISTS commcalc.commission_received_tx_account_rollup(uuid, text[], text);
--         Nothing else to undo — the function owns no data. The only consequence of dropping it is
--         that `ma_store_money.read_tx` returns to paging the rows (see UNDO.sql).

CREATE OR REPLACE FUNCTION commcalc.commission_received_tx_account_rollup(
    p_org_id uuid, p_periods text[], p_residual_pattern text DEFAULT 'Postpaid Residual Order')
RETURNS TABLE (period text,
               account text,
               airtime_all numeric,
               airtime_residual_orders numeric,
               residual_orders numeric,
               n bigint,
               n_residual bigint)
LANGUAGE sql STABLE AS $$
  SELECT t.period,
         t.account_id::text,
         sum(coalesce(t.merchant_discount, 0)),
         sum(CASE WHEN t.order_type ILIKE '%' || coalesce(p_residual_pattern, 'Postpaid Residual Order') || '%'
                  THEN coalesce(t.merchant_discount, 0) ELSE 0 END),
         sum(CASE WHEN t.order_type ILIKE '%' || coalesce(p_residual_pattern, 'Postpaid Residual Order') || '%'
                  THEN coalesce(t.retail_cost, 0) ELSE 0 END),
         count(*),
         count(*) FILTER (WHERE t.order_type ILIKE '%' || coalesce(p_residual_pattern, 'Postpaid Residual Order') || '%')
    FROM commcalc.raw_ma_daily_tx t
   WHERE t.org_id = p_org_id
     AND t.period = ANY (p_periods)
   GROUP BY 1, 2;
$$;

-- A FUNCTION IS NOT A RELATION, so `harness_data_api_grant_guard.py` does not ask for a grant here
-- (migration 278's RPC is reachable in production today with none of its own). The grant is written
-- anyway, for the same reason that guard exists: this migration states what it needs instead of
-- inheriting it from a default that lives in the Supabase dashboard rather than in this repository.
-- `service_role` ONLY — the browser never calls this; every Data API read here is the backend's
-- service key.
GRANT EXECUTE ON FUNCTION commcalc.commission_received_tx_account_rollup(uuid, text[], text)
    TO service_role;

COMMENT ON FUNCTION commcalc.commission_received_tx_account_rollup(uuid, text[], text) IS
  'Migration 278''s VidaPay/master-agent daily-transaction roll-up at one finer grain: per period AND per processor account, for the Commission Received breakout''s PER-STORE axis (the account -> store answer is account/ma_store_pnl.canonical_store_index, mig 314, and is applied in the backend). airtime_all = SUM(merchant_discount) over every row; residual_orders = SUM(retail_cost) over rows whose Order Type matches the tenant''s residual order type; airtime_residual_orders = the overlap between the two readings. The account is returned as the neutral column "account" so the backend keeps dereferencing data_lineage_registry.store_account_column for the FEED''s own column name. RAW sums — the backend applies the tenant''s configured sign. Reporting only; never an input to a payout. Sum over accounts == commission_received_tx_rollup''s row for the same period, by construction.';
