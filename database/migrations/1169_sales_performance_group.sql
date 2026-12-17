-- 1169_sales_performance_group.sql — SALES & PERFORMANCE IS ITS OWN SIDEBAR GROUP (index §CORE-98).
--
-- OWNER DIRECTIVE 2026-12-17: *"move sales and performance to its own tab on the side bar out of the
-- icnentives"*.
--
-- WHAT WAS WRONG. "Sales & Performance" existed only as a master TILE inside the Incentives
-- dashboard's designed layout (mig 947, house `tiles`/`incentives` row): thirteen sales-reporting
-- pages whose rbac.NAV rows all sat in the Incentives group and were every one of them `tileOnly`,
-- so the sidebar offered them nowhere else. Sales reporting is not an incentive, and its only door
-- was two clicks inside a dashboard about pay.
--
-- THE DECLARATION IS THE FIX, AND IT IS IN rbac.ts: the thirteen rows now form their own NAV group,
-- which the sidebar, the /home landing tiles, ⌘K, the Reports directory and /hub/[group] all read.
-- This migration only makes the stored LAYOUTS follow that declaration:
--   a. the house Incentives layout drops the "Sales & Performance" tile (the pages left the group);
--   b. a house layout for the new group's hub, /hub/sales-performance, so its dashboard opens with a
--      designed arrangement instead of the auto-derived default;
--   c. the UPS-store business type also hides the new hub — it already hides all thirteen pages, so
--      without this the franchise tenants would get a tab that opens on an empty dashboard.
--      Mirrored in backend/app/modules/core/verticals.HOUSE_VERTICALS and locked for EVERY business
--      type and EVERY group by harness_nav_reachability.py §G.
--
-- NO MONEY, NO SCHEMA. Three display-config rows; no table, view, column or amount is touched, and
-- RBAC is byte-identical (every moved row kept its module and scopes). Idempotent: each statement is
-- guarded, so running it twice changes nothing.
--
-- REVERT:
--   UPDATE commcalc.ui_label_override SET label = <the mig-947 text> WHERE org_id =
--     '00000000-0000-0000-0000-000000000001' AND scope='tiles' AND key='incentives';
--   DELETE FROM commcalc.ui_label_override WHERE org_id='00000000-0000-0000-0000-000000000001'
--     AND scope='tiles' AND key='sales-performance';
--   UPDATE core.tenant_vertical SET nav_hidden = (the array below MINUS '/hub/sales-performance')
--     WHERE key = 'ups_store';

-- ── a. the Incentives layout loses the tile whose pages left the group ───────────────────────────
-- Guarded by the tile's own presence, so this is a no-op on a tenant-designed layout that never had
-- it and on a second run. Measured 2026-12-17: the house row is the ONLY 'tiles'/'incentives' row in
-- production, so no tenant keeps a private copy of the tile.
UPDATE commcalc.ui_label_override
   SET label = jsonb_build_object(
                 'version', COALESCE((label::jsonb)->'version', '1'::jsonb),
                 'tiles', COALESCE((SELECT jsonb_agg(t ORDER BY ord)
                                      FROM jsonb_array_elements((label::jsonb)->'tiles')
                                           WITH ORDINALITY AS x(t, ord)
                                     WHERE t->>'title' IS DISTINCT FROM 'Sales & Performance'),
                                   '[]'::jsonb))::text,
       updated_at = now()
 WHERE org_id = '00000000-0000-0000-0000-000000000001'
   AND scope = 'tiles' AND key = 'incentives'
   AND (label::jsonb)->'tiles' @> '[{"title":"Sales & Performance"}]'::jsonb;

-- ── b. the new group's house tile layout ─────────────────────────────────────────────────────────
-- Same canonical shape as mig 947 (tile_layout.sanitize_tile_layout: {version:1, tiles:[{title, icon?,
-- desc?, items:[{href}]}]}). Items carry NO label override, so each link renders its NAV label and a
-- tenant nickname still works; a page a tenant's RBAC hides drops from the tile at render, and a page
-- shipped later auto-appends to a trailing 'More' tile (mergeUnplacedItems).
INSERT INTO commcalc.ui_label_override (org_id, scope, key, label)
VALUES ('00000000-0000-0000-0000-000000000001', 'tiles', 'sales-performance', '{"version":1,"tiles":[
  {"title":"Sales Reporting","icon":"🧾",
   "desc":"What was sold - the daily dashboard, the sales report, comparisons and your own columns",
   "items":[{"href":"/commcalc"},{"href":"/commcalc/sales-report"},{"href":"/commcalc/sales-comparison"},
            {"href":"/commcalc/custom-report"},{"href":"/commcalc/activations"}]},
  {"title":"Executive View","icon":"🏆",
   "desc":"The owner-level read - month to date, the overview and the KPI metrics behind them",
   "items":[{"href":"/commcalc/exec"},{"href":"/commcalc/exec/mtd"},{"href":"/commcalc/kpi"}]},
  {"title":"Performance & Analysis","icon":"🏅",
   "desc":"How people and products performed - productivity, retention, device history and what-if",
   "items":[{"href":"/commcalc/productivity"},{"href":"/commcalc/productivity-insights"},
            {"href":"/commcalc/sales-analyzer"},{"href":"/commcalc/whatif"},
            {"href":"/commcalc/device-history"}]}
]}')
ON CONFLICT (org_id, scope, key) DO NOTHING;

-- ── c. the franchise business type hides the new hub too ─────────────────────────────────────────
-- The whole list is restated (the statement shape harness_tenant_vertical §A folds back into the code
-- mirror); the only change from mig 1134 is the trailing '/hub/sales-performance'.
UPDATE core.tenant_vertical
   SET nav_hidden = '{/pos/activations,/pos/activation-report,/hub/management-overview,/commcalc/sales-report,/commcalc/exec,/commcalc/sales-comparison,/commcalc/kpi-failing,/commcalc/zero-sales,/commcalc/flags,/commcalc/accessory-flags,/commcalc/chargebacks,/commcalc/commission-discrepancy,/commcalc/discrepancy,/commcalc/recovery,/commcalc/ingest-guard,/commcalc/pay-simulator,/commcalc$,/commcalc/custom-report,/commcalc/activations,/commcalc/schematic,/commcalc/reports-index,/commcalc/reports,/commcalc/kpi,/commcalc/device-history,/commcalc/ma-handsets,/commcalc/device-cost-recon,/commcalc/inventory-sold-recon,/commcalc/bill-payments,/commcalc/productivity,/commcalc/productivity-insights,/commcalc/coaching,/commcalc/sales-analyzer,/commcalc/whatif,/commcalc/comp-trend,/commcalc/commission-ledger,/commcalc/ma-commission,/commcalc/ma-overview-recon,/commcalc/commission-legs,/commcalc/accessory-cost-audit,/commcalc/expected-commission,/commcalc/daily-commission,/commcalc/imei-rebates,/commcalc/carrier-vs-pay,/commcalc/vendor-rebates,/commcalc/sales-recon,/commcalc/epay-fee-recon,/commcalc/imei-recon,/commcalc/carrier-recon,/commcalc/agency,/commcalc/commission-structure,/commcalc/payout-plans,/commcalc/commission-plans,/commcalc/management-incentive,/commcalc/plan-installments,/commcalc/payout-schedules,/commcalc/settings,/commcalc/carrier-mapping,/commcalc/commission-category-map,/commcalc/ma-product-class,/commcalc/accessory-definition,/commcalc/commission-import,/commcalc/targets$,/commcalc/financing,/commcalc/atu-opportunity,/commcalc/gp,/accounts/device-purchases,/accounts/device-payable,/accounts/residual-per-sub,/hub/assets,/commcalc/asset$,/commcalc/asset/marketplace-purchases,/commcalc/asset/dashboard,/commcalc/asset/owed-weekly,/commcalc/asset/aging,/commcalc/asset/missing-phones,/commcalc/asset/aging-rebate,/commcalc/asset/on-inventory,/commcalc/processor-ledger,/commcalc/asset/borrowed,/commcalc/asset/lending,/commcalc/asset/charges,/commcalc/asset/inventory-recon,/commcalc/asset/hotsheet-recon,/hub/distributors,/commcalc/distributors,/commcalc/vip,/closing/accessory-recon,/closing/billpay-pickup,/closing/epay-recon,/onboarding/intake,/commcalc/carrier-comm-file,/commcalc/epay,/commcalc/dlar,/commcalc/gp-category-map,/commcalc/asset/my-shelf,/hub/sales-performance}'
 WHERE key = 'ups_store';

NOTIFY pgrst, 'reload schema';
SELECT 'Migration 1169 complete — Sales & Performance is its own sidebar group: Incentives layout trimmed, new hub layout seeded, franchise hub hidden' AS status;
