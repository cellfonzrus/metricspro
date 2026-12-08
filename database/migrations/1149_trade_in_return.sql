-- 1149_trade_in_return.sql
-- WHICH TRADED-IN HANDSETS A STORE MUST SEND BACK, AND BY WHEN.
--
-- Owner, 2026-12-07, verbatim: "we also need to create a Trade in module which will derive its data
-- from the trade in portal … and download the unified report, with our standard filters and then
-- update the employee dashboard with the required phones they need to send back as per teh due date
-- or teh fololwig friday if tehre is no due date, the dm will get the report for all stores under
-- them and the regional manager will get the report for the entore company like the admins, we need
-- to create a headless login like we download teh commission from the oweners portal".
--
-- WHAT THIS IS. The LANDING table of a pull feed: one row per device-return the portal knows about,
-- upserted on (org, source, reference) so a re-pull RESTATES a return instead of duplicating it. A
-- portal re-prints a return when its status changes, so the row that was outstanding last week and
-- received this week must stay ONE row.
--
-- WHAT IT IS NOT. It books nothing. No P&L, GP, payout, commission or balance-sheet path reads it,
-- and nothing here is money-touching. The MONEY side of a trade-in already has a home — index
-- §COMMCALC-01 ("which record says a trade-in happened": the till, declared, one home at
-- commcalc/trade_in_basis.py) — and the till/P&L treatment of the trade-in tender is being handled
-- separately. This table is the DEVICE side: a physical handset a store owes somebody, which nothing
-- in this platform could see until now.
--
-- NOTHING DERIVED IS STORED, AND THAT IS THE DESIGN. The columns hold what the portal SAID
-- (due_date, trade_date, status). The owner's "or the following Friday" is applied on every READ by
-- commcalc/trade_in_return_board.py through the one home trade_in_return_feed.return_due. A stored
-- due_effective would keep answering with the cut-off that was in force the day the row landed, and a
-- tenant changing their policy would need a hand backfill — the copied-fact defect this house has
-- lost three times (index §19.18). There is deliberately NO due_effective column, and the lock fails
-- the build if one appears in the lander's column list.
--
-- DUPLICATE CHECK (build gate — index §16/§17, the §COMMCALC-07 adapter register and the lineage
-- registry were all searched before anything was built):
--   · THE PULL LOOP: commcalc/portal_report_pull.py (§COMMCALC-07) — EXTENDED by one adapter entry.
--     No second scraper, no second login, no second cron, no second session store. The owner's "like
--     we download the commission from the owners portal" is literally that loop.
--   · THE COLUMN VOCABULARY: commcalc/report_columns.py (§COMMCALC-38) — REUSED. The feed declares
--     its own axes and borrows the normalizer, header mapper, header scorer and money parser. A
--     second normalizer is the phantom-store defect (a store code compared under one rule here and
--     another there) waiting for its second chance.
--   · THE STORE RESOLVER: account/store_identity via coa.store_resolver (§64) — REUSED, not re-derived.
--   · THE SCOPING: app/core/scope.visible_store_codes — REUSED for the rep / DM / company tiers the
--     owner asked for. A new tier enum here would be a second answer to "which stores may this login
--     see", which is the §COMMCALC-103.4 bound-vs-filter class.
--   · commcalc.trade_in_basis config + accessory_config trade_in_* columns (mig 1075, §COMMCALC-01) —
--     EXTENDED with ONE nullable column for the return cut-off weekday, in the table that already
--     holds this tenant's trade-in declarations. No new config table.
--   · commcalc.supplier_invoice_line (mig 1098) — what a SUPPLIER billed US, per invoice line. Not
--     reused: that is a charge to reconcile against a sale, this is a device to ship back. Different
--     question, different grain, no column in common beyond the store.
--   · commcalc.portal_metric_day (mig 1078) — the portal's account of what was SOLD per declared
--     category per day. Not reused: a figure, not a device.
--   · commcalc.inventory_aging_device / asset_ledger — devices we OWN and may sell. A traded-in
--     handset is the opposite: a device we hold and owe. Untouched.
--   · commcalc.shipment_recon / vip_invoice_* — distributor-specific, keyed on one portal's internal
--     ids, read by money paths. Untouched.
--   REUSED with no new column anywhere: commcalc.data_source (portal_url, portal_reports,
--   portal_calibration, portal_window_days, session_state all already exist), commcalc.report_pull_map
--   (mig 207 — how a consumer finds this feed's table), commcalc.connector_route_policy (mig 998 — no
--   row reads as OPEN, so nothing is added and no route is opened), and the mig-956 cron.
--
-- RULE TWO. No vendor, portal, tenant, carrier, menu wording or column header is named in this file
-- or in the code that writes it. The connector KIND is 'trade_in_return'; everything specific to one
-- portal is a value on the tenant's own data_source row. The cut-off WEEKDAY is a POLICY with a house
-- default (Friday) and a per-org override — which RULE TWO permits and which the 2026-10-30
-- vocabulary rule does not touch, because a shipping deadline is not a word a tenant uses for their
-- own things.
--
-- A BLANK IS NOT A ZERO AND NOT A DATE. due_date is nullable precisely because its absence is the
-- owner's own case, and value is nullable because a blank credit asserts nothing while 0.00 asserts
-- the device is worth nothing.
--
-- NOT MONEY-TOUCHING AS APPLIED: creates one empty table, one config row, one nullable config column.
-- Nothing is recomputed, no existing row is read or rewritten, and until an operator declares a
-- portal and a report on a source row the feed pulls nothing at all. The report and the dashboard
-- widget degrade to an empty list that SAYS it is not a measurement until this is applied.
--
-- REVERT: DROP TABLE IF EXISTS commcalc.trade_in_return;
--         ALTER TABLE commcalc.accessory_config DROP COLUMN IF EXISTS trade_in_return_due_weekday;
--         DELETE FROM commcalc.report_pull_map
--           WHERE report_key = 'trade_in_return'
--             AND org_id = '00000000-0000-0000-0000-000000000001';
--         NOTIFY pgrst, 'reload schema';

create table if not exists commcalc.trade_in_return (
  id              uuid primary key default gen_random_uuid(),
  org_id          uuid        not null,
  -- NOT NULL, and that is the UNIQUE INDEX's requirement rather than a style choice. In Postgres a
  -- unique index over a nullable column does not dedupe a NULL: an upsert whose source_id is null can
  -- never conflict, so every pull would land a fresh copy of every device and nothing would ever say
  -- so. Both doors resolve a real data_source row today, so `_project` is handed a real id and this
  -- cannot happen — but the harness that compares ON CONFLICT to this index reads column NAMES and
  -- cannot see nullability, which is exactly the kind of gap that waits for the next caller.
  source_id       uuid not null,               -- commcalc.data_source.id (which login pulled it)
  portal_key      text,                        -- the connector KIND ('trade_in_return'), never a name
  report_key      text,                        -- the report as the TENANT declared it on the source row
  -- WHICH RETURN. reference is the portal's own per-trade identifier, kept verbatim; reference_key is
  -- its normalized spelling (report_columns.norm) and is what the upsert keys on, because a portal
  -- that prints its reference spaced differently on the next pull must restate the row rather than
  -- put the same phone on a rep's list twice. A row with neither a reference nor an IMEI never lands:
  -- it is skipped and REPORTED, because it names no device.
  reference       text,
  reference_key   text        not null,
  imei            text,
  imei_key        text        not null default '',
  device_label    text,
  -- WHOSE SHELF. The portal's own spelling is kept AND the canonical resolution, because a device we
  -- cannot place is still a device we owe. An unplaced row is REPORTED and reaches the company-wide
  -- read where somebody can map the spelling; it is never attributed to a store that did not take it.
  store_code      text,
  store_key       text        not null default '',
  store_label     text,
  employee_name   text,                        -- who took it in; shown, never used to pay or dock
  employee_key    text        not null default '',
  -- THE TWO DATES THE DEADLINE IS DERIVED FROM, and nothing else.
  trade_date      date,                        -- when the device was taken in (the cut-off counts from here)
  due_date        date,                        -- the portal's OWN deadline; NULL is the owner's case
  received_date   date,                        -- when the far end got it; set => off the send-back list
  status          text,                        -- the portal's word, verbatim
  status_key      text        not null default '',
  tracking        text,
  value           numeric,                     -- null = the export said nothing, NOT zero
  source_line     jsonb,                       -- the export's own row, so nothing is lost
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);

-- THE NATURAL KEY. Matches trade_in_return_sweep.ON_CONFLICT exactly, in the same order (the harness
-- reads both files and fails the build if they drift).
create unique index if not exists trade_in_return_key
  on commcalc.trade_in_return (org_id, source_id, reference_key);

-- The send-back list's own read: this org's rows, soonest deadline first, outstanding only.
create index if not exists trade_in_return_due
  on commcalc.trade_in_return (org_id, due_date)
  where received_date is null;
create index if not exists trade_in_return_store
  on commcalc.trade_in_return (org_id, store_key, due_date);
create index if not exists trade_in_return_trade_day
  on commcalc.trade_in_return (org_id, trade_date);
create index if not exists trade_in_return_imei
  on commcalc.trade_in_return (org_id, imei_key)
  where imei_key <> '';
create index if not exists trade_in_return_unplaced
  on commcalc.trade_in_return (org_id, store_label)
  where store_code is null;

comment on table commcalc.trade_in_return is
  'Which traded-in handsets a store must send back, at org x source x return reference (owner ask 2026-12-07). Written only by the trade_in_return feed (trade_in_return_sweep.ingest_report), read only through commcalc/trade_in_return_board.py — the ONE reader both the report and the employee dashboard go through, so a rep''s list and a DM''s report cannot drift. No money books from this table; the MONEY side of a trade-in is index §COMMCALC-01 (the till, declared). There is deliberately no stored effective due date: the "due date, or the following Friday" rule is derived on every read by trade_in_return_feed.return_due, so a tenant changing their cut-off restates every row at once.';
comment on column commcalc.trade_in_return.due_date is
  'The deadline the PORTAL gave, or NULL when it gave none — which is the owner''s own case and the reason this column is nullable. The EFFECTIVE deadline (this date, else the following cut-off weekday after trade_date, else none at all) is never stored: it is derived by trade_in_return_feed.return_due and travels with a basis saying which of the three it was. A surface handed only a date prints a house guess as the portal''s word.';
comment on column commcalc.trade_in_return.reference_key is
  'Normalized return reference (report_columns.norm), falling back to the normalized IMEI. The upsert key. Empty is impossible: a row with neither is skipped and reported, because it names no device.';
comment on column commcalc.trade_in_return.value is
  'Null means the export said nothing on this row. Deliberately NOT zero: 0.00 asserts the device is worth nothing, which is a fact the blank does not carry.';
comment on column commcalc.trade_in_return.received_date is
  'When the far end confirmed arrival. Set (or a status word in trade_in_return_feed.RECEIVED_STATUS) takes the device OFF the send-back list, and that is the only thing that does. An unrecognized status leaves the row ON the list on purpose: a phone wrongly shown costs a question, a phone wrongly hidden costs a chargeback.';

do $$ begin
  execute 'alter table commcalc.trade_in_return enable row level security';
exception when others then null; end $$;
do $$ begin
  execute 'create policy trade_in_return_all on commcalc.trade_in_return for all using (true) with check (true)';
exception when others then null; end $$;
-- A MIGRATION GRANTS WHAT IT CREATES (house convention): the backend reaches every relation through
-- PostgREST, and from 2026-10-30 Supabase no longer grants new public tables automatically. The
-- browser never reads this table — every read goes through the org-scoped, RBAC-bounded route — so
-- service_role only. An anon grant would expose one tenant's device liabilities to anybody with the
-- publishable key rather than fix anything.
grant select, insert, update, delete on commcalc.trade_in_return to service_role;

-- ── THE RETURN CUT-OFF WEEKDAY: a POLICY, declared per org, with a house default ────────────────
-- Added to the table that ALREADY holds this tenant's trade-in declarations (mig 1075,
-- §COMMCALC-01), not to a new config table. Nullable with NO default, so applying this changes
-- nothing by itself: commcalc/trade_in_return_board.due_weekday reads the house default (Friday,
-- Monday=0) for every org until one declares otherwise. An out-of-range value falls back to the
-- default rather than leaving a tenant with no derivable deadline at all.
alter table commcalc.accessory_config
  add column if not exists trade_in_return_due_weekday smallint;
comment on column commcalc.accessory_config.trade_in_return_due_weekday is
  'This org''s trade-in return cut-off weekday, Monday=0 .. Sunday=6. NULL means the house default (Friday, trade_in_return_feed.RETURN_WEEKDAY_DEFAULT). A POLICY, not a vocabulary: it says when we ship, so a house default is correct here and a per-tenant branch in code would not be (RULE TWO).';

-- commcalc.report_pull_map (mig 207) is how a consumer finds a pulled feed's table and column
-- spelling WITHOUT hardcoding either — the same contract migs 955, 1078 and 1098 wrote for the three
-- feeds before this one. One HOUSE row, inherited by every tenant; a tenant row for the same
-- report_key overrides it. sort_order 64 — 63 is the supplier-invoice feed's.
insert into commcalc.report_pull_map
  (org_id, report_key, display_name, target_table, column_map, param_spec, export_pref, enabled,
   sort_order, processor)
values
  ('00000000-0000-0000-0000-000000000001', 'trade_in_return',
   'Trade-in returns (devices to send back)',
   'commcalc.trade_in_return',
   '{"reference":"reference","imei":"imei","device":"device_label","store_code":"store_code",'
   '"employee":"employee_name","traded":"trade_date","due":"due_date","received":"received_date",'
   '"status":"status","tracking":"tracking","value":"value"}'::jsonb,
   '{}'::jsonb, 'csv', true, 64, 'trade_in_return')
on conflict (org_id, report_key) do update
  set target_table = excluded.target_table,
      column_map   = excluded.column_map,
      display_name = excluded.display_name,
      processor    = excluded.processor,
      updated_at   = now();

notify pgrst, 'reload schema';
select '1149 complete — traded-in devices have a landing table and a declared cut-off weekday; nothing pulls until a source declares a portal and a report, and no money path reads any of it'
       as status;
