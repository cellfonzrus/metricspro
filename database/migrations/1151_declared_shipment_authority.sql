-- 1151_declared_shipment_authority.sql
-- WHEN THE CARRIER'S BILL AND THE TILL DISAGREE ABOUT A DAY'S SHIPMENTS, WHICH ONE PAYS — declared
-- per org.
--
-- OWNER'S ANSWER (Sanjot, 2026-12-07), in his own words: *"invocie wins"*. Said of the weekly
-- carrier billing invoice he asked to have reconciled "and also tied in to teh employee commission
-- bnased on the shipments for next day . 2day etc and also for payment purposes". The carrier's bill
-- is what books and what pays.
--
-- THE CLASS THIS FIXES, not the instance. The general fact that was missing is this: a
-- reconciliation that reports a difference has not said which side is TRUE. §COMMCALC-102 shipped
-- the day x service reconciliation with three verdicts and NO winner, so every surface downstream
-- was free to decide for itself which count was real. Two sides answering one question with no
-- declared authority between them is the duplicate defect the index rules forbid, in the place it
-- costs the most: the question is somebody's pay.
--
-- THE THREE ZEROS, stated here because this column is what arms them. "The bill wins" taken
-- literally would, on the one day of live data measured when the ruling was given, have paid NOBODY:
-- the invoice side held zero lines while the till had rung eighteen shipments, because no invoice had
-- arrived yet. A billed count of zero means three different things:
--
--     the bill COVERED the day and billed none of this service   a real zero. It wins.
--     no bill has landed covering this day at all                an ABSENCE. The till stands.
--     this carrier does not bill this service at all             not its question. The till stands.
--
-- Conflating any two of them is a wage theft or a free lunch. commcalc/shipment_authority holds that
-- distinction, requires both facts from its caller, and defaults neither.
--
-- WHY A COLUMN AND NOT A CODE CHANGE. Reading the carrier's bill into pay house-wide would restate
-- every tenant's shipment counts, and those counts feed per-unit payouts and the qualifier gates
-- above them. That is a money move nobody approved. So this is a per-org DECLARATION whose absence
-- reads as today's behaviour, and the code that reads it degrades to NULL while this migration waits
-- (the surface answers "nothing declared" rather than 500 — the same shape migs 1124 and 1126 use).
--
-- RULE TWO. This names no tenant, carrier, service or product. It is a POLICY switch, which is the
-- one thing a house default is still right for; which services a carrier bills, and what each side's
-- wording means, stay the tenant's own declarations on each feed's own line_map and are never
-- defaulted (owner directive 2026-10-30).
--
-- DUPLICATE CHECK (build gate — index SS16/SS17 searched, and the lineage registry):
--   - commcalc.commission_org_config (mig 1059+) - REUSED, and this is a new column on it rather
--     than a new table. It is already the home of every per-org commission POLICY, including
--     declared_metric_authority (mig 1124, "WHICH source answers this store-day: the reps or the
--     POS feed") and declared_revenue_scope (mig 1126). This column is the THIRD question of that
--     family and belongs beside them; a second config table for one switch would be the sibling
--     derivation the index rules forbid.
--   - commcalc.commission_org_config.declared_metric_authority (mig 1124) - read, NOT extended, and
--     the distinction is worth stating because the two look alike. 1124 chooses between two accounts
--     of the SAME event inside the store: what a rep typed, or what the store's own POS export says.
--     This column chooses between the store's account and an OUTSIDE party's bill, for the subset of
--     services that party bills. They compose: 1124 picks the till's own figure, this one then rules
--     on it against the carrier.
--   - commcalc.supplier_invoice / supplier_invoice_line (migs 1148 / 1091) - read. They carry what
--     the carrier billed. "Which of the two sides pays" is not a property of either feed's rows.
--   - commcalc.data_source.portal_calibration.line_map - read, not extended: per SOURCE, it is what
--     makes the bill's wording and the till's wording one service, and its values on the INVOICE
--     source are also what answers "does this carrier bill this service at all". That is already the
--     tenant's declaration and is not duplicated here.
--   - commcalc.incentive_rule (mig 1084) - read. A rule says WHAT pays and HOW MUCH; this says which
--     side's count it measures.
--
-- NOT MONEY-TOUCHING AS APPLIED. It adds one nullable column and writes no value. NULL resolves to
-- 'till' in shipment_authority.resolve, which is byte-for-byte today's behaviour for every tenant
-- including this one. No figure moves until an operator declares 'invoice' for an org.
--
-- REVERT: alter table commcalc.commission_org_config drop column if exists declared_shipment_authority;
--         NOTIFY pgrst, 'reload schema';

alter table commcalc.commission_org_config
  add column if not exists declared_shipment_authority text;

do $$ begin
  execute 'alter table commcalc.commission_org_config
             add constraint commission_org_config_shipment_authority_chk
             check (declared_shipment_authority is null
                    or declared_shipment_authority in (''till'', ''invoice''))';
exception when others then null; end $$;

comment on column commcalc.commission_org_config.declared_shipment_authority is
  'When the carrier''s billing invoice and the point-of-sale till disagree about how many of a service a store shipped on a day, which side is the one that pays? till (the house default, and what NULL means) = what the store rang pays, and the carrier''s bill is reconciled against it without changing a figure. invoice = the carrier''s bill is the authority, so a shipment the store rang that is not on a bill covering that day does not pay, and a shipment on the bill that the till never rang does. Read ONLY through commcalc/shipment_authority.resolve; a caller that compares this string itself is the second copy the house rules forbid. Three things the switch deliberately does NOT do, because each would be a different kind of theft: it never treats a day no invoice has reached yet as a bill for zero; it never reduces a service this carrier does not bill at all; and it never picks which rep lost a shipment, because the invoice names no employee — a moved count is spread over the reps the till named, in proportion to what each of them rang.';

-- The backend reaches every relation through PostgREST, and this table is already granted; a column
-- inherits the table's grants, so nothing further is needed. Stated rather than assumed, because the
-- house rule is that a migration grants what it CREATES and the next reader should not have to check.

NOTIFY pgrst, 'reload schema';
