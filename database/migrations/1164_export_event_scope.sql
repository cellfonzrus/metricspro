-- 1164 — AN EXPORTED FILE MUST SAY WHICH FILTERS PRODUCED IT (index §CORE-84).
--
-- THE REPORTED DEFECT, 2026-12-14. The owner exported Executive MTD for December 2026 twice, one
-- minute apart, and read the two files as one report contradicting itself: 16 stores / 466
-- activations / $111,089.06 against 1 store / 4 activations / $656.84. BOTH FILES WERE CORRECT. The
-- first was filtered to markets NYC + NJ + LI, the second to store '1115 Liberty Ave' AND rep
-- 'Mehmood, Kashif' — both reproduced to the cent by running the real `_exec_mtd` read-only against
-- production. Nothing in either file said so: the only thing an export has ever recorded about
-- itself is `Exported by <who> • <when> • MetricsPro`, so two runs under different filters are
-- indistinguishable from a report that changes its mind.
--
-- WHAT THIS FILE ADDS is the AUDITED half. The watermark the reader sees is built in the request
-- (app/core/export_scope.sentence) and does not depend on these columns — the stamped file is
-- correct whether or not this migration has been applied (§POS-01: a feature whose DB support is
-- unapplied DEGRADES rather than misreports; before it lands the insert raises and is swallowed by
-- the audit's existing best-effort except, exactly as every other audit fault already is).
--
-- TWO COLUMNS BECAUSE THEY ANSWER TWO QUESTIONS:
--   * `scope`      — the WHOLE pick, as structured rows [{label, values[]}]. The printed sentence
--                    abbreviates a long pick ("and 6 more (12 total)"); the audit row must not, so
--                    an export can be re-run from its own record.
--   * `scope_text` — the exact sentence that was stamped on the file, kept verbatim so a file a
--                    reader is holding can be matched back to its row without rebuilding the
--                    sentence from a function that may since have been reworded.
--
-- NULL IN `scope` IS A THIRD STATE AND IS LOAD-BEARING. It means the exporting surface does not
-- report its filters at all — which is NOT the same fact as an empty array, "the surface reports its
-- filters and none were active". Collapsing the two would put "everything" in the mouth of a surface
-- nobody has wired, and zero is the plausible-looking answer (owner directive 2026-10-30: nothing
-- declared means nothing identified, and the surface says so). `scope_text` says which of the three
-- in words, so the register below is readable without knowing this note.
--
-- ADDITIVE AND IDEMPOTENT. No existing row is rewritten: every export recorded before today keeps
-- NULL in both columns, which is the honest answer for a file that did not say.
--
-- REVERT:
--   ALTER TABLE core.export_event DROP COLUMN IF EXISTS scope;
--   ALTER TABLE core.export_event DROP COLUMN IF EXISTS scope_text;

ALTER TABLE core.export_event ADD COLUMN IF NOT EXISTS scope      JSONB;
ALTER TABLE core.export_event ADD COLUMN IF NOT EXISTS scope_text TEXT;

COMMENT ON COLUMN core.export_event.scope IS
  'The filters that produced this export, as [{label, values[]}]. NULL = the surface does not report '
  'its filters (NOT the same as [], which means it does and none were active). Index §CORE-84.';
COMMENT ON COLUMN core.export_event.scope_text IS
  'The scope sentence verbatim as stamped into the file watermark, so a file in hand can be matched '
  'back to this row. Built by app/core/export_scope.sentence. Index §CORE-84.';

-- A MIGRATION GRANTS WHAT IT TOUCHES. The table already carries the right grants from mig 862; these
-- are restated because a column added to a granted table inherits the table's privileges and the
-- house gate (harness_data_api_grant_guard) reads the FILE, not the catalogue. service_role only —
-- the browser never reads this table, and an export register naming who exported which report is the
-- last thing to widen (it was one of the two paths §CORE-75 found granted to every confined rep).
REVOKE ALL ON core.export_event FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON core.export_event TO service_role;
