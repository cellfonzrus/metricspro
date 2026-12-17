-- 1169_report_kind_ma_kpi_mtd_email.sql — THE MTD PERFORMANCE EMAIL IS ONE CARRIER'S REPORT, declared
-- (index §COMMCALC-135).
--
-- OWNER DIRECTIVE 2026-12-17, verbatim: "it shoudl not say import paramount email in cellfonz ru s,
-- paramaount is total not boost under the kpi metrics".
--
-- WHAT WAS WRONG. The KPI metrics page carried a paste-the-email-body import for the master agent's
-- month-to-date store performance report, and rendered it for EVERY tenant: a company on one carrier
-- was invited to import a report that belongs to another carrier's master agent, and the route behind
-- it took anybody's paste — so those door numbers would have landed as that company's own KPI values.
--
-- THE CLASS, not the instance (CLAUDE.md "A fix is a DESIGN fix"): the registry that answers "which
-- tenants is this feed for" (mig 1010 `commcalc.report_kind.applies_to_carrier`) had NO ROW for this
-- feed, because it arrives as an email BODY rather than as a file — so the question could not be asked
-- of it, and a surface holding one door answered it by opening. The fix is the missing declaration plus
-- one single-key reader of the existing visibility function (`report_kinds.offer` / `offer_for_org`),
-- which both the page and the route now dereference, so the door drawn and the door opened are one
-- answer. Every other paste / email import route is checked in the same change.
--
-- RULE TWO: no carrier, master agent, tenant or portal is named. The key and the label describe *a
-- master agent's* MTD report; `applies_to_carrier` carries the carrier CODE as DATA, the same code the
-- master-agent family's other rows carry in mig 1010 (ma_commission / ma_daily_tx / ma_fulfillment).
--
-- DUPLICATE CHECK (build gate). Searched the index for an existing mechanism for "which tenants may be
-- offered this feed": §16–18 report_kind / report_signature (mig 1010), §CORE-69 carrier-as-a-tenant-type,
-- §COMMCALC-98 the business-type axis, the connector registry's `applies_to_carrier` (mig 1014), and
-- `implementation_spine.carrier_visible`. REUSED, all of it: `visible_kinds` / `hidden_kinds` stay THE
-- one visibility function and the new single-key reader is defined in terms of them. NEW: this one
-- declaration row. No second table, no second predicate, no per-tenant branch.
--
-- 💰 MONEY: none moved and none recomputed. This inserts one declaration row and updates its own
-- setup-wizard columns. The KPI values already imported are untouched; what changes is who may import
-- more of them.
--
-- REVERT: DELETE FROM commcalc.report_kind
--           WHERE org_id = '00000000-0000-0000-0000-000000000001' AND key = 'ma_kpi_mtd_email';

-- ── THE HOUSE REGISTRY ROW (mig 1010's table; the code mirror is report_kinds.HOUSE_KINDS — byte-equal,
--    parsed back by harness_report_kinds.py §A over report_kinds.SEED_MIGRATIONS). Same VALUES block
--    shape as 1010 so the one parser reads both. Sorted after the franchise royalty card. NO recognisable
--    columns: the report is pasted, never detected by its headers, and those spellings have one home in
--    the parser (locked by harness_paramount_kpi_lock) — a fingerprint here would be a second copy.
INSERT INTO commcalc.report_kind (org_id, key, label, what_in_it, recognisable_columns, source_hint, applies_to_pos,
  applies_to_carrier, defined_by, statement_type, landing, layout, signature_fields, requires_columns, excludes_columns,
  upload_types, sort_order, custom_sheet_label) VALUES
  ('00000000-0000-0000-0000-000000000001', 'ma_kpi_mtd_email', 'Master-agent MTD store performance report (email body)', 'The master agent''s month-to-date performance report for each door: the activation, attach, loyalty and quality percentages the KPI gates read. It comes as the body of an email, so it is pasted rather than uploaded.', '{}', 'paste the body of the master agent''s MTD performance email', '{}', '{"total"}', 'house', NULL, 'module', NULL, '{}', '{}', '{}', '{}', 410, NULL)
ON CONFLICT (org_id, key) DO NOTHING;

-- ── ITS OWN PAGE (mig 1028's setup columns). The report has no upload route — it is pasted on the KPI
--    metrics page — so the document catalogue must link THERE and not at the wizard, or the one report a
--    company is asked for is the one it cannot find (owner 2026-11-28, setup_documents.upload_link).
--    Monthly, and NOT required: a company on this carrier that never pastes it is not failing setup.
UPDATE commcalc.report_kind
   SET upload_path = '/commcalc/kpi', default_cadence = 'monthly', required = false
 WHERE org_id = '00000000-0000-0000-0000-000000000001' AND key = 'ma_kpi_mtd_email';

SELECT 'Migration 1169 complete — report_kind ma_kpi_mtd_email seeded (carrier-scoped). No existing row touched, no money moved.' AS status;
