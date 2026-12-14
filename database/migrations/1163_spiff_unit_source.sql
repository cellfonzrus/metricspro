-- 1163_spiff_unit_source.sql — WHICH RECORD counts a per-unit spiff's units, and the record of which
-- one answered (index §COMMCALC-123).
--
-- OWNER ASK 2026-12-14: two new things join the commission mix at a flat rate a unit, their
-- per-person counts join the daily closing sheet, and one sentence decides this migration —
-- *"if tehre is no dataa vaialel in repporting then use teh one entered by the sales rep to
-- calculate commision"*.
--
-- WHAT THIS IS. No new table and no new vocabulary table: ONE optional field inside the JSON a
-- `commcalc.payout_config.custom_spiffs` entry already is, and ONE column on
-- `commcalc.rep_commissions` recording which record answered. Nothing here names a tenant, a
-- carrier, a product, a plan or a rate — all of them are the tenant's own declaration
-- (RULE TWO — config, never code).
--
-- WHY A NEW FACT WAS NEEDED, stated so nobody re-derives it (the duplicate check is a build gate).
-- Four mechanisms already answer "how much of this did this person do" and not one could be told
-- WHERE to look:
--   · `payout_config.custom_spiffs` — rate x the rep's units of a named sales category, monthly, and
--     the only per-unit shape that reaches `rep_commissions.custom_comm`. It could count from
--     exactly one record: a sale LINE whose category or department EQUALS the spiff's own name.
--   · `closing/metric_catalog` (mig 1072) — what a business declares at the end of a day, including
--     per-EMPLOYEE categories. The reps' own counts live here, and no spiff could read them.
--   · `commcalc.metric_authority` (mig 1078) — declaration vs the store's own report, as a
--     tenant-wide either/or SWITCH. A tenant with one payable thing its report covers and one it
--     does not cannot be served: one setting pays nobody for the second, the other throws away a
--     record it holds for the first.
--   · `declared_feed_recon.feed_counterpart` (mig 1102) and `goal_measure` (mig 1144) — the two
--     existing pointers from a declared category to another record. One COMPARES the two, the other
--     REPLACES a typed figure for a GOAL. Neither pays, and neither falls back.
-- Measured live on 2026-12-14, both halves of the gap are real on one tenant: one new payable has
-- 524 sales in the feed spread across TWO different categories (so a category match misses 15% of
-- them) with more lines than transactions (so a line count over-pays by 6%), and the other has never
-- had a single line in either sales feed, so only a rep's own closing entry can pay anybody for it.
--
-- THE SHAPE. `unit_sources` is an ORDERED list of `kind:ref` strings on a spiff entry; the first
-- source that can ANSWER wins outright and the others are not read. An answer of ZERO is an answer —
-- a rep the sales report knows, who sold none of the thing, is paid nothing and the ladder stops, so
-- a fallback can never pay a rep's own typed number over a record that contradicts it. A record
-- falls through only when it has no opinion at all: the report holds no row for that person, or the
-- tenant does not declare the category. Nothing answering pays nothing and is REPORTED as not
-- measured, never as a silent zero.
--
-- IT IS INERT UNTIL A TENANT DECLARES A SOURCE. A spiff with no `unit_sources` resolves to
-- `name:<its own name>`, which is the identical legacy count — proved byte-for-byte against the old
-- loop in `backend/harness_spiff_units.py` §B — so every stored payout stays unchanged when this is
-- applied. Measured 2026-12-14: every `payout_config` row on every live org holds an EMPTY
-- `custom_spiffs` list, so no declaration exists to move.
--
-- MONEY-TOUCHING: it makes a new kind of payment possible. Surfaced for owner approval and applied
-- by hand; the code ships able to pay nothing until a declaration exists.
--
-- Additive + idempotent. No grant lines: the relation and its service_role grants already exist, and
-- this file creates no relation.
-- REVERT: alter table commcalc.rep_commissions drop column if exists custom_spiff_detail;
--         (the `unit_sources` key lives inside existing JSON and is ignored by the old engine.)

ALTER TABLE commcalc.rep_commissions
  ADD COLUMN IF NOT EXISTS custom_spiff_detail JSONB;

COMMENT ON COLUMN commcalc.rep_commissions.custom_spiff_detail IS
  'WHICH RECORD counted each per-unit spiff for this rep and period (§COMMCALC-123): a JSON array of '
  '{name, rate, units, record, source, answered, why, amount}. `record` is one of feed / declaration '
  '/ none — feed = the store''s own sales report, declaration = what the rep typed at closing, none = '
  'nothing could answer, which pays 0.00 and is REPORTED rather than shown as a measured zero. '
  '`source` is the declared `kind:ref` that answered. The money is already in custom_comm and '
  'total_payout; this is the record of where the units came from. NULL on every row of every tenant '
  'that declares no custom spiff. Written ONLY by commcalc/spiff_units.py.';

COMMENT ON COLUMN commcalc.payout_config.custom_spiffs IS
  'The per-unit spiffs this org declares for this period: a JSON array of {name, rate} and, since '
  '§COMMCALC-123, an optional ORDERED `unit_sources` of `kind:ref` strings naming WHICH RECORD counts '
  'the units. The kinds are: `name:<text>` (a sale LINE whose category or department equals the '
  'text — the legacy count, kept byte-identical), `product:<token>` (DISTINCT TRANSACTIONS whose '
  'product description contains the token, because one sale is one payment), and `metric:<key>` (what '
  'the rep declared at closing against one of THIS tenant''s own closing_count_field_def keys). '
  'Absent `unit_sources` means `name:<name>`, so an existing declaration is unmoved. The first source '
  'that can ANSWER wins and the rest are not read; an answer of zero IS an answer. Read ONLY through '
  'commcalc/spiff_units.py — a second reader of this field is the duplicate defect.';

-- VERIFICATION (safe to run on its own; expects one row — custom_spiff_detail jsonb):
SELECT table_name, column_name, data_type, is_nullable
  FROM information_schema.columns
 WHERE table_schema = 'commcalc'
   AND table_name = 'rep_commissions'
   AND column_name = 'custom_spiff_detail';
