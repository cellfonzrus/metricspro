-- 1153_feed_read_index_coverage.sql
--
-- THE INDEXES THE PLATFORM'S OWN FEED READER NEEDS (index §CORE-73.3)
--
-- WHY. On 2026-12-08 at 19:21 ET every screen in the product sat on its loading state for 21
-- minutes. The owner asked whether closing time was the cause. It was not: the access log shows
-- 5-8 people and 20-160 requests a minute through the whole window, a tenth of what the platform
-- serves comfortably, and Postgres never restarted (65 days uptime). What the database's own
-- `pg_stat_statements` showed instead:
--
--   | query                                        | calls   | total db time | mean    | max    |
--   |----------------------------------------------|---------|---------------|---------|--------|
--   | raw_mi      WHERE org_id,period ORDER BY id  | 315,105 |  30,776 s     |    98ms | 17.4 s |
--   | raw_payment_detail WHERE org_id, imei=ANY()  |  15,986 |  23,416 s     | 1,465ms |  5.1 s |
--   | raw_payment_detail WHERE org_id,period       |  57,152 |   7,030 s     |   123ms |  7.4 s |
--   | vip_invoice_devices WHERE org_id, serial=ANY |  17,657 |   4,524 s     |   256ms |  1.1 s |
--   | raw_mi      WHERE org_id ORDER BY id         |  12,242 |   3,576 s     |   292ms |  2.4 s |
--   | raw_payment_detail WHERE org_id ORDER BY id  |   9,286 |   2,367 s     |   255ms |  4.6 s |
--   | asset_ledger WHERE org_id ORDER BY id        |  61,898 |   2,258 s     |    36ms |  6.8 s |
--
-- MEASURED, not inferred — the worst one run against live data on 2026-12-09:
--
--   explain analyze select imei,payment_type,amount,payment_date,period
--     from commcalc.raw_payment_detail
--    where org_id = <house> and imei = any (array[...3 imeis...]) limit 1000;
--
--   Parallel Seq Scan on raw_payment_detail
--     Rows Removed by Filter: 99,029  (x3 workers = the whole 297,086-row table)
--     Buffers: shared read=9602
--   Execution Time: 1452.950 ms        -- to return ZERO rows
--
-- Three CPU cores for a second and a half, 16,000 times, to answer a question an index answers in
-- under a millisecond. The database serves the application through a pool of exactly 31
-- connections (`PostgREST 14.5` in `pg_stat_activity`), so a handful of these in flight occupies
-- the pool and pins the CPU; everything else queues behind them, the gateway gives up, and the
-- edge returns 522. FIVE people can do that, which is why the outage looked like an overload at a
-- tenth of the platform's measured capacity.
--
-- THE CLASS, not the instance (owner directive 2026-09-20). This is not "the IMEI lookup is slow".
-- Every feed in this platform is read through ONE home, `app/core/feed_read`, which pages with
-- `.order("id").range(...)` — so EVERY paged feed read asks for `WHERE org_id [, period] ORDER BY
-- id`, and NOT ONE of these tables had an index whose trailing column was `id`. Postgres therefore
-- sorted the whole filtered set on every page, and a deep `OFFSET` re-walked everything before it.
-- Fixing only the table that happened to surface tonight would leave the mechanism in place for
-- the next feed, which is the patchwork the house rules forbid. So the index set below is derived
-- from the READER's access pattern, and §CORE-73.3's harness fails the build when a new landing
-- table joins the registry without one.
--
-- SAFE TO RUN WHILE THE SYSTEM IS LIVE. Every statement is `CREATE INDEX CONCURRENTLY`, which takes
-- no write lock: closings, the time clock and every report keep working throughout. Two consequences
-- worth knowing BEFORE pasting this anywhere:
--   * `CONCURRENTLY` is REFUSED inside a transaction block, so these cannot be run as one script in
--     a tool that wraps everything in BEGIN/COMMIT. Run them ONE STATEMENT AT A TIME.
--   * each takes a minute or two on a 100-170 MB table and the first fifteen together add roughly
--     300-400 MB of index. Run them in the order given: the first four are the measured outage.
--
-- ADDITIVE AND REVERSIBLE. It creates no table, drops nothing, changes no column, moves no money
-- and rewrites no row. An index is pure read acceleration: the same queries return the same rows.
--
-- IF A STATEMENT IS INTERRUPTED Postgres can leave the index behind marked INVALID; it is then not
-- used and not maintained. The verification query at the bottom lists any such index, and the
-- remedy is to drop that one and re-run its statement.
--
-- REVERT:
--   drop index concurrently if exists commcalc.ix_raw_payment_detail_org_imei;
--   drop index concurrently if exists commcalc.ix_vip_invoice_devices_org_serial;
--   drop index concurrently if exists commcalc.ix_raw_mi_org_period_page;
--   drop index concurrently if exists commcalc.ix_raw_payment_detail_org_period_page;
--   drop index concurrently if exists commcalc.ix_raw_mi_org_id_page;
--   drop index concurrently if exists commcalc.ix_raw_payment_detail_org_id_page;
--   drop index concurrently if exists commcalc.ix_asset_ledger_org_id_page;
--   drop index concurrently if exists commcalc.ix_prospect_feed_row_org_id_page;
--   drop index concurrently if exists commcalc.ix_daily_sales_feed_org_id_page;
--   drop index concurrently if exists commcalc.ix_raw_sales_org_id_page;
--   drop index concurrently if exists commcalc.ix_flags_org_id_page;
--   drop index concurrently if exists commcalc.ix_raw_comp_report_org_id_page;
--   drop index concurrently if exists commcalc.ix_vip_invoice_devices_org_id_page;
--   drop index concurrently if exists commcalc.ix_commission_ledger_org_id_page;
--   drop index concurrently if exists commcalc.ix_raw_sales_invoice_org_id_page;
--   (reverting restores the full-table scans above; nothing else changes)

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- THE SIBLINGS, MEASURED BEFORE SHIPPING. Asked of the live database on 2026-12-09: of the 17
-- tables the shared reader pages, how many have an index that starts at `org_id` and ENDS at `id`?
--
--   ZERO. Seventeen of seventeen.
--
-- So this is the mechanism, confirmed, not a slow table. Below, the ten where it COSTS something —
-- a sequential scan of 64 kB is free and an index on it would only slow the writes down. The seven
-- deliberately left out are named and excused at the bottom rather than quietly omitted.
--
-- TWO SHAPES, and which table gets which is taken from how the database says it is really asked:
--   * `(org_id, id)` — every paged read of a whole feed: `WHERE org_id ORDER BY id`.
--   * `(org_id, period, id)` — only where `pg_stat_statements` PROVES a month-scoped ordered page
--     (`raw_mi`, `raw_payment_detail`). Elsewhere the existing `(org_id, period)` serves the filter
--     and a third column would be an index nobody asked for, paid for on every insert.
-- Plus two LOOKUP indexes for the two columns the reader searches by and nothing indexed at all.

-- ── the two full-table scans, in order of what they cost ────────────────────────────────────────
-- 1. raw_payment_detail by IMEI — the 1,465 ms scan of 297,086 rows, 15,986 times (6.5 hours).
--    The table had (org_id, period) only, so a lookup BY DEVICE had nothing to use.
create index concurrently if not exists ix_raw_payment_detail_org_imei
    on commcalc.raw_payment_detail (org_id, imei);

-- 2. vip_invoice_devices by SERIAL (4,524 s). The table is indexed on (org_id, imei); the reader
--    looks the device up by `serial`, a DIFFERENT column, so that index never applied. The kind of
--    near-miss that reads as covered.
create index concurrently if not exists ix_vip_invoice_devices_org_serial
    on commcalc.vip_invoice_devices (org_id, serial);

-- ── the month-scoped ordered pages (proven in pg_stat_statements) ───────────────────────────────
-- 3. raw_mi — the single heaviest query in the platform, 30,776 seconds over 315,105 calls.
--    (org_id, period, created_at) already existed and serves the FILTER but not the ORDER BY, so
--    every page sorted the month's rows afresh and a deep OFFSET re-walked all of them.
create index concurrently if not exists ix_raw_mi_org_period_page
    on commcalc.raw_mi (org_id, period, id);

-- 4. raw_payment_detail within a month — 7,030 s over 57,152 calls.
create index concurrently if not exists ix_raw_payment_detail_org_period_page
    on commcalc.raw_payment_detail (org_id, period, id);

-- ── whole-feed ordered pages: (org_id, id) on every table where a scan costs something ──────────
-- 5. raw_mi across every month — 3,576 s over 12,242 calls.
create index concurrently if not exists ix_raw_mi_org_id_page
    on commcalc.raw_mi (org_id, id);

-- 6. raw_payment_detail across every month — 2,367 s over 9,286 calls.
create index concurrently if not exists ix_raw_payment_detail_org_id_page
    on commcalc.raw_payment_detail (org_id, id);

-- 7. asset_ledger — 2,258 s over 61,898 calls. 146 MB for 37,883 rows: wide rows, so a scan reads
--    far more than the row count suggests.
create index concurrently if not exists ix_asset_ledger_org_id_page
    on commcalc.asset_ledger (org_id, id);

-- 8. prospect_feed_row — 202,865 rows / 150 MB, the second largest table here and read the same
--    way. No measurement of its own in tonight's capture, which means nobody ran it today, NOT
--    that it is cheap: the same page loop on the same shape of table.
create index concurrently if not exists ix_prospect_feed_row_org_id_page
    on commcalc.prospect_feed_row (org_id, id);

-- 9. daily_sales_feed — 209,658 rows / 126 MB. THE live sales source, so this one is on the path
--    of the closing screens the owner reported.
create index concurrently if not exists ix_daily_sales_feed_org_id_page
    on commcalc.daily_sales_feed (org_id, id);

-- 10. raw_sales — 219,375 rows / 119 MB.
create index concurrently if not exists ix_raw_sales_org_id_page
    on commcalc.raw_sales (org_id, id);

-- 11. flags — 121,086 rows / 85 MB.
create index concurrently if not exists ix_flags_org_id_page
    on commcalc.flags (org_id, id);

-- 12. raw_comp_report — 96,387 rows / 38 MB.
create index concurrently if not exists ix_raw_comp_report_org_id_page
    on commcalc.raw_comp_report (org_id, id);

-- 13. vip_invoice_devices paged — 47,380 rows / 18 MB.
create index concurrently if not exists ix_vip_invoice_devices_org_id_page
    on commcalc.vip_invoice_devices (org_id, id);

-- 14. commission_ledger — 14,710 rows. Smaller, but it is a MONEY table read on every pay path, so
--     it is the one place a page loop is run most often per request.
create index concurrently if not exists ix_commission_ledger_org_id_page
    on commcalc.commission_ledger (org_id, id);

-- 15. raw_sales_invoice — 10,823 rows / 9.6 MB.
create index concurrently if not exists ix_raw_sales_invoice_org_id_page
    on commcalc.raw_sales_invoice (org_id, id);

-- ── DELIBERATELY NOT INDEXED, named rather than omitted ─────────────────────────────────────────
-- These six are paged by the same reader and have the same missing index, and they are left alone
-- ON PURPOSE: each is small enough that Postgres reads the WHOLE table in less time than it would
-- take to descend an index, and every index costs something on every insert forever. Indexing them
-- would be cargo-culting the shape instead of fixing the cost.
--
--   account_statements      2,199 rows
--   store_expenses          4,268 rows / 1.3 MB
--   raw_dlar_rep              646 rows / 352 kB
--   raw_dlar_store            248 rows / 224 kB
--   payment_categories        154 rows / 128 kB
--   carrier_category_map       19 rows /  64 kB
--
-- If any of them grows past ~10,000 rows the answer changes. §CORE-73.3's harness carries that
-- threshold and names the table, so the day one of them grows the build says so instead of
-- somebody re-measuring this by hand after the next outage.

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- NO GRANT NEEDED, deliberately, and said so rather than left unsaid: the house rule that every
-- migration grants what it creates (`harness_data_api_grant_guard`) is about RELATIONS the backend
-- reaches through PostgREST. An index is not a relation, is never selected from, and inherits the
-- privileges of the table it sits on. These six tables are already granted.

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- VERIFY (run after the six statements above; read-only, safe any time).
--
--   -- a. all six exist and are VALID (an interrupted CONCURRENTLY build leaves an invalid index,
--   --    which Postgres neither uses nor maintains — drop and re-run that one statement)
--   select i.indexrelid::regclass as index, idx.indisvalid as valid
--     from pg_index idx
--     join pg_class i on i.oid = idx.indexrelid
--     join pg_class t on t.oid = idx.indrelid
--     join pg_namespace n on n.oid = t.relnamespace
--    where n.nspname = 'commcalc'
--      and (i.relname like 'ix_%_org_id_page' or i.relname like 'ix_%_org_period_page'
--           or i.relname in ('ix_raw_payment_detail_org_imei','ix_vip_invoice_devices_org_serial'))
--    order by 1;
--   -- expect 15 rows, every `valid` true.
--
--   -- b. the scan is gone. Before: "Parallel Seq Scan ... Rows Removed by Filter: 99029 ...
--   --    Execution Time: 1452.950 ms". After: an Index Scan, single digit milliseconds.
--   explain analyze
--   select imei, payment_type, amount, payment_date, period
--     from commcalc.raw_payment_detail
--    where org_id = '00000000-0000-0000-0000-000000000001'
--      and imei = any (array['351234567890123','352345678901234','353456789012345'])
--    limit 1000;
--
--   -- c. and the database agrees it is using them, a day later
--   select relname, indexrelname, idx_scan
--     from pg_stat_user_indexes
--    where schemaname = 'commcalc' and indexrelname like 'ix_%_page'
--       or indexrelname in ('ix_raw_payment_detail_org_imei','ix_vip_invoice_devices_org_serial')
--    order by idx_scan desc;
--   -- expect idx_scan climbing; a zero after a full day means the reader is not asking the way
--   -- this migration assumed, which is worth knowing rather than leaving the index to rot.
