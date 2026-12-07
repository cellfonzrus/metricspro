-- 1148_supplier_invoice.sql
-- THE INVOICE ITSELF, AS OPPOSED TO ITS LINES — what a supplier is actually going to take.
--
-- Owner, 2026-12-07: "create a way of reconciling these in the system so they can be reviewed and
-- also tied in to teh employee commission bnased on the shipments for next day . 2day etc and also
-- for payment purposes".
--
-- WHY THIS IS NOT A VIEW OVER mig 1098'S LINES. A statement states three money facts about ITSELF —
-- what this period bills, what earlier periods still owe, and the total it will debit — and not one
-- of them is a line. Summing the lines answers a DIFFERENT question, and making the sum stand in for
-- the statement's own figure is how a line the reader could not read quietly reduces the amount
-- somebody pays. So the supplier's own figures are stored AS WRITTEN, the measured sum is stored
-- BESIDE them, and `crosscheck_ok` says whether the two agree. A screen can then say "the supplier
-- is taking $2,253.77 and every cent of it is accounted for", or say plainly that it cannot.
-- That is the §ACCOUNT-08 lesson in the place it would cost the most: there, both arithmetic
-- identities held and the one that mattered was never asked.
--
-- THE CROSSCHECK IS THE CONTROL THAT IS NOT A JUDGEMENT. Every rule the statement reader applies —
-- which lines are charges, which are roll-ups, which column is the money — is a reading of a layout
-- nobody has promised will not change. The document's own total was computed by the supplier, so it
-- is the one fact in this table that the reader cannot have got wrong in the same direction.
-- `crosscheck_ok = false` is therefore not a defect in the data: it is the data telling a human to
-- look, and the lines are kept rather than thrown away so that there is something to look AT.
--
-- SUPPLIER-NEUTRAL, exactly as mig 1098 is. No supplier, tenant, portal or service name appears in
-- this file. `supplier_key` holds the connector KIND; the portal, its reports and its column
-- vocabulary are all values on the tenant's own data_source row (RULE TWO).
--
-- NOTHING BOOKS FROM THIS TABLE. It is the supplier's claim, kept beside what the POS says was sold
-- and collected. No P&L, GP, payout or commission path reads it; a disagreement is REPORTED.
--
-- DUPLICATE CHECK (the build gate — index §16/§17, the §COMMCALC-07 register and
-- data_lineage_registry were searched):
--   · commcalc.supplier_invoice_line (mig 1098) — the LINES. One row per charge; it carries no
--     invoice-level figure at all, and widening it to hold one would repeat that figure on every
--     line of the invoice, which is a restatement waiting to disagree with itself. EXTENDED by
--     being given its header, not reshaped.
--   · commcalc.vip_invoices / vip_invoice_lines (mig 008) — DISTRIBUTOR invoices, keyed on one
--     portal's internal id, with no supplier or source column, and read by the P&L, the balance
--     sheet, device COGS and the Distributor Invoices report (§15v). Still the EXCUSED SIBLING that
--     should fold into the supplier-neutral pair later, for the same reason mig 1098 recorded.
--   · commcalc.chargeback_items, commcalc.store_expenses, commcalc.asset_ledger — a carrier's
--     clawback, a declared monthly expense matrix and a per-unit distributor payable. Three
--     different questions; untouched.
--   · commcalc.payables / owed_price_table — what WE are owed, the other direction.
--   REUSED with no new column anywhere: commcalc.data_source (the login registry),
--   commcalc.report_pull_map (mig 207 — how a consumer finds this feed's table and spelling),
--   commcalc.connector_registry (mig 1099 already declares the `supplier_invoice` connector), the
--   one store resolver (§64) and the one pull loop (§COMMCALC-07).
--
-- NOT MONEY-TOUCHING AS APPLIED: creates one empty table. Nothing is recomputed and no existing row
-- is read or rewritten.
--
-- REVERT: DROP TABLE IF EXISTS commcalc.supplier_invoice;
--         DELETE FROM commcalc.report_pull_map
--           WHERE report_key = 'supplier_invoice'
--             AND org_id = '00000000-0000-0000-0000-000000000001';
--         NOTIFY pgrst, 'reload schema';

create table if not exists commcalc.supplier_invoice (
  id                  uuid primary key default gen_random_uuid(),
  org_id              uuid        not null,
  source_id           uuid,                    -- commcalc.data_source.id (which feed delivered it)
  supplier_key        text,                    -- the connector KIND, never a supplier's name
  report_key          text,                    -- the report as the TENANT declared it
  invoice_number      text        not null,
  invoice_date        date,
  due_date            date,
  -- The supplier's own identifier for the account billed, kept so a statement can be matched to the
  -- right account when a tenant holds several with one supplier.
  account_ref         text,
  -- ── THE SUPPLIER'S OWN FIGURES, STORED AS WRITTEN ────────────────────────────────────────────
  -- Parsed from what the document prints, never recomputed. These are what a payment is made from.
  -- They are kept APART from each other because paying the wrong one is either a short payment or
  -- paying an old invoice for a second time.
  charges_this_period numeric,                 -- what THIS statement bills
  amount_outstanding  numeric,                 -- what EARLIER statements still owe
  total_outstanding   numeric,                 -- the total the supplier will take
  incentive_savings   numeric,                 -- what the negotiated rates saved on this statement
  -- ── WHAT WAS READ, BESIDE THEM ───────────────────────────────────────────────────────────────
  lines_read          integer     not null default 0,
  lines_amount        numeric,                 -- the sum of the lines this platform could read
  crosscheck_ok       boolean     not null default false,
  crosscheck_gap      numeric,                 -- lines_amount - the statement's own total
  note                text,                    -- the sentence a person acts on when it does not tie
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);

-- THE NATURAL KEY. Matches supplier_invoice_sweep.INVOICE_ON_CONFLICT exactly (the harness reads
-- both and fails if they drift): one record per invoice per source, so a RE-DELIVERY of the same
-- statement — the same email swept twice, or a correction resent — RESTATES it rather than landing
-- a second copy that a payment screen would show as a second bill.
create unique index if not exists supplier_invoice_key
  on commcalc.supplier_invoice (org_id, source_id, invoice_number);

create index if not exists supplier_invoice_org_date
  on commcalc.supplier_invoice (org_id, invoice_date desc);
-- The two reads a person actually makes: what is owed, and what did not tie out.
create index if not exists supplier_invoice_untied
  on commcalc.supplier_invoice (org_id, invoice_date desc)
  where crosscheck_ok = false;

comment on table commcalc.supplier_invoice is
  'One row per supplier statement: the invoice-level figures the supplier states about itself (what this period bills, what earlier ones owe, the total it will take, what the negotiated rates saved) stored AS WRITTEN, beside what this platform could actually read from its lines. Written only by the supplier_invoice feed (supplier_invoice_sweep.store_invoice); read-only for every consumer. Nothing books from it — it is the supplier''s claim, and a disagreement with mig 1098''s lines is reported to a human through crosscheck_ok, never reconciled silently.';
comment on column commcalc.supplier_invoice.charges_this_period is
  'What THIS statement bills, as the statement prints it — parsed, never summed from the lines. Summing the lines answers a different question, and letting the sum stand in for this figure is how an unreadable line quietly reduces the amount somebody pays.';
comment on column commcalc.supplier_invoice.crosscheck_ok is
  'Whether the lines this platform read add up to the total the statement prints for itself. FALSE is not a defect in the data: it is the data saying the reading of the layout cannot be trusted on this document, with the lines kept so a human has something to look at. It is also false when the statement states no total at all — a crosscheck that passes because it could not be performed is the §CORE-53 defect.';
comment on column commcalc.supplier_invoice.lines_amount is
  'The sum of the lines that were read. A MEASUREMENT, which is a different kind of fact from the supplier''s own figure beside it, which is why both are stored.';

do $$ begin
  execute 'alter table commcalc.supplier_invoice enable row level security';
exception when others then null; end $$;
do $$ begin
  execute 'create policy supplier_invoice_all on commcalc.supplier_invoice for all using (true) with check (true)';
exception when others then null; end $$;
-- A MIGRATION GRANTS WHAT IT CREATES (house convention): the backend reaches every relation through
-- PostgREST, and from 2026-10-30 Supabase no longer grants new public tables automatically. The
-- browser never reads a supplier's billing detail, so service_role only.
grant select, insert, update, delete on commcalc.supplier_invoice to service_role;

-- commcalc.report_pull_map (mig 207) is how a consumer finds a pulled feed's table and column
-- spelling WITHOUT hardcoding either — the same contract mig 1098 wrote for this feed's lines. One
-- HOUSE row, inherited by every tenant; a tenant row for the same report_key overrides it.
-- sort_order 64 — 63 is this feed's line table.
insert into commcalc.report_pull_map
  (org_id, report_key, display_name, target_table, column_map, param_spec, export_pref, enabled,
   sort_order, processor)
values
  ('00000000-0000-0000-0000-000000000001', 'supplier_invoice',
   'Supplier invoices (one row per statement, with what it will debit)',
   'commcalc.supplier_invoice',
   '{"invoice":"invoice_number","invoice_date":"invoice_date","due":"due_date",'
   '"account":"account_ref","charges":"charges_this_period","outstanding":"amount_outstanding",'
   '"total_due":"total_outstanding","savings":"incentive_savings","lines":"lines_read",'
   '"lines_amount":"lines_amount","ties_out":"crosscheck_ok"}'::jsonb,
   '{}'::jsonb, 'csv', true, 64, 'supplier_invoice')
on conflict (org_id, report_key) do update
  set target_table = excluded.target_table,
      column_map   = excluded.column_map,
      display_name = excluded.display_name,
      processor    = excluded.processor,
      updated_at   = now();

notify pgrst, 'reload schema';
select '1148 complete — a supplier statement has its own record, with what it will debit beside what we could read'
       as status;
