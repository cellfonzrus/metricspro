-- 1138_connector_registry_dlar_carrier_scope.sql
-- THE DLAR CONNECTOR IS SCOPED TO THE CARRIER ITS REPORTS BELONG TO.
--
-- Owner, 2026-11-28: *"onboarding and integration in super admin is meant to gate those carriers
-- which the specific upload does nto belong to so the is less clutter"* — and, earlier the same day,
-- *"dlar is for boost as it is defined right now"*.
--
-- THE DEFECT, and it is a declaration that went stale rather than a bug in code. The `dlar` row of
-- commcalc.connector_registry (mig 1014) carries `applies_to_carrier = '{}'` (= ANY), and its own
-- note says why:
--
--     "Any-scope because its report kinds (dlar_rep / dlar_store) are any-scope;
--      narrow it here, never in code."
--
-- That premise stopped being true on 2026-09-20, when both of those report kinds were given
-- `applies_to_carrier = {boost}`. The documents narrowed; the connector that fetches them did not. So
-- every company has since been offered a Boost KPI portal — host `boostelevatego.com` — including a
-- UPS Store franchise and a Verizon company that can never sign in to it. The note even named the
-- place to fix it, which is this file.
--
-- MEASURED BEFORE AND AFTER, 2026-11-28, against the live rows through the real composer
-- (report_kinds.tenant_declaration -> connector_registry.visible -> tenant_readiness.integrations):
--     Vzone                    12 -> 11 integration rows   (drops Carrier KPI portal (DLAR))
--     NY LOGISTICS             11 -> 10                     (drops it)
--     Luxelink Wireless LLC    12 -> 11                     (drops it)
--     Cellfonz R Us            15 -> 15                     (keeps it — it is the Boost company)
--
-- NOTHING RUNNING IS HIDDEN. Only Cellfonz has a `dlar` connector instance; for the other three the
-- state reads `not_set_up`, so no configured connection disappears from any screen. And a connector a
-- company HAS set up that its declaration no longer justifies is still listed, by
-- tenant_readiness.integrations, as applying = false with the reason — so this narrowing can never
-- make a live connection silently vanish.
--
-- WHY THE DOCUMENTS NEEDED NO CHANGE. Measured the same day: every report kind with no carrier scope
-- is generic by nature ("Commission report from the carrier", "Inventory aging", "X-report"), and no
-- company is offered another carrier's document. The documents side of the board was already right;
-- the connector side was the only carrier gating missing.
--
-- WHY AN UPDATE AND NOT A SEED EDIT. Mig 1014 is applied, and `connector_registry.HOUSE_CONNECTORS`
-- is the byte-equal mirror of the seeds in `MIGRATIONS` — that is its whole contract, pinned by
-- harness_connector_scope_lock §A. So a later migration UPDATES the live row and the mirror keeps
-- showing what 1014 seeded, exactly as mig 1022 and 1028 do to commcalc.report_kind. The live scope
-- is what runs: `visible()` is called with rows read from the database, never from the mirror.
--
-- SCOPED TO THE HOUSE ROW ONLY. A tenant that has declared its own `dlar` row keeps whatever it
-- declared; this file touches org 00000000-0000-0000-0000-000000000001 and `defined_by = 'house'`.
--
-- NOT MONEY-TOUCHING. Nothing here is read by any pay engine, accrual or statement: the registry
-- decides which connectors a company is OFFERED. No figure moves.
--
-- REVERT:
--   update commcalc.connector_registry
--      set applies_to_carrier = '{}',
--          notes = 'Store + rep KPI reports. Any-scope because its report kinds (dlar_rep / '
--                  'dlar_store) are any-scope; narrow it here, never in code.'
--    where org_id = '00000000-0000-0000-0000-000000000001' and key = 'dlar' and defined_by = 'house';

update commcalc.connector_registry
   set applies_to_carrier = '{boost}',
       notes = 'Store + rep KPI reports. Scoped to the carrier its report kinds (dlar_rep / '
               'dlar_store) are scoped to — they were narrowed to {boost} on 2026-09-20 and this row '
               'followed on 2026-11-28 (mig 1138). If those kinds widen, widen this row with them; '
               'never narrow or widen a connector in code.'
 where org_id = '00000000-0000-0000-0000-000000000001'
   and key = 'dlar'
   and defined_by = 'house';

-- Proof: the connector now agrees with the documents it fetches. Expect one row, car = {boost},
-- and the two kinds' scope identical to it.
select 'connector' as what, key, applies_to_carrier
  from commcalc.connector_registry
 where org_id = '00000000-0000-0000-0000-000000000001' and key = 'dlar'
union all
select 'report kind' as what, key, applies_to_carrier
  from commcalc.report_kind
 where key in ('dlar_rep', 'dlar_store')
 order by what desc, key;
