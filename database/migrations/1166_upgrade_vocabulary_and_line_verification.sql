-- MIGRATION 1166: WHICH FEED LINES BELONG TO WHICH PRODUCT, AND WHO CHECKED THE LINE IN THE PORTAL
-- Band 1000+ (mod-platform-core). Additive + idempotent (safe to re-run).
--
-- OWNER ASK 2026-12-16 (index §COMMCALC-133), the two halves this file serves:
--   "I'm curious to see what total pays for upgrades , is it for upgrades on edge ? Since they don't
--    declare any commission on upgrade - find and make a report for the same in comm discrepancies
--    dashboard ."
--   "... witha checkbox agains it to have somebody annually check these lines in vidapay if thr
--    customer made those payments or not and do we qualify for the commission and residual"
--
-- 💰 MONEY POSTURE: THIS FILE MOVES $0 AND BACKFILLS NOTHING. Every column it adds is NULLABLE with
-- no default, and NULL means "not declared", which every reader treats exactly as it treated the
-- absent column. No payout, ledger, accrual or P&L path reads one byte of what this adds. The new
-- relation holds a HUMAN'S CHECK, never an amount. SURFACED FOR THE OWNER'S APPROVAL — not applied.
--
-- ── 1) THE DECLARATION ALREADY EXISTED, AND IT IS EXTENDED RATHER THAN DUPLICATED ───────────────
-- The duplicate check (build gate) found `commcalc.ma_product_class_map` (mig 254): already one row
-- per OBSERVED product-name on the master-agent daily file, per org, EXACT match after trim(), with
-- a proposed/confirmed lifecycle and `unmapped` loud and never a money bucket. It already declares
-- WHAT KIND of money a line is. What it could not say is WHICH PRODUCT that money is for, whether a
-- line is a SALE or a PAYMENT, and WHICH MONTH of a multi-month ladder a line pays — which is
-- exactly what a "what did the carrier pay us for upgrades" report has to know.
--
-- A new table keyed on (org, product_name) would have been a second store of one fact and would have
-- drifted from the first the next time a carrier renamed a line. So three nullable columns go on the
-- two tables that already hold the fact, and `commcalc/product_pay_vs_event.py` is the ONE reader.
--
-- `product_key` DEREFERENCES `commcalc.carrier_product_catalog` (mig 1165) and is NOT a free-text
-- second vocabulary: the catalog is the pick-list a tenant chooses a product word from. No FK is
-- declared because 1165 may not be applied yet and a hard dependency between two unapplied files is
-- a deadlock; the reader treats an unknown key as undeclared, which is the safe direction.
--
-- ── 2) WHY THE CHECK-OFF IS ITS OWN RELATION AND NOT AN APPEAL STATE ────────────────────────────
-- Two homes were weighed and one was rejected:
--   · commcalc.flags / commcalc.discrepancy_results appeal columns (migs 1060 / 947) — REJECTED.
--     That one state machine answers "what are we DOING about this claim". The owner's checkbox
--     answers "has anybody LOOKED at this line in the carrier portal, and did the customer actually
--     pay" — a PREREQUISITE to there being a claim at all. It carries two answers an appeal state
--     cannot (did the customer pay / do we qualify) and has an ANNUAL cadence that keeps a history
--     rather than a latest value. Recording "the customer never paid, so nothing is owed" as
--     "appeal denied" would say the carrier refused a claim nobody made.
--   · a relation of its own — CHOSEN, below. The appeal machine is untouched by this file.
--
-- The key is (org, line, as-of period) so the ANNUAL check keeps its history: last year's finding
-- stays readable beside this year's, and an upsert refreshes one cycle without erasing another.
--
-- REVERT:
--   ALTER TABLE commcalc.ma_product_class     DROP COLUMN IF EXISTS product_key,
--                                             DROP COLUMN IF EXISTS component_role;
--   ALTER TABLE commcalc.ma_product_class_map DROP COLUMN IF EXISTS ladder_month;
--   DROP TABLE IF EXISTS commcalc.line_payment_verification;
--   DELETE FROM commcalc.carrier_product_catalog
--     WHERE org_id = '00000000-0000-0000-0000-000000000001'
--       AND product_key IN ('activation', 'upgrade');
--   NOTIFY pgrst, 'reload schema';
--   (Dropping the columns returns every surface to "nothing declared, nothing identified", which the
--    report states in words rather than reporting a zero. Dropping the table loses the record of who
--    checked which line, which is evidence behind a claim — export before reverting.)

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- a) WHICH PRODUCT A CLASS OF MONEY IS ABOUT, AND WHETHER IT IS A SALE OR A PAYMENT
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
ALTER TABLE commcalc.ma_product_class
  ADD COLUMN IF NOT EXISTS product_key    TEXT,
  ADD COLUMN IF NOT EXISTS component_role TEXT;

COMMENT ON COLUMN commcalc.ma_product_class.product_key IS
  'Which product of commcalc.carrier_product_catalog (mig 1165) this class of money belongs to — the '
  'pick-list word, dereferenced and never a second vocabulary. NULL = this class says nothing about '
  'any product, which is what every pre-1166 row means and why nothing is backfilled. Read ONLY '
  'through commcalc/product_pay_vs_event.declared_vocabulary (index §COMMCALC-133).';
COMMENT ON COLUMN commcalc.ma_product_class.component_role IS
  'event = lines of this class record that the product was SOLD; payment = lines of this class are '
  'money the carrier PAID for it. NULL = not declared, and a class with no role is not read by the '
  'pay-versus-sold report at all. The two are never netted: a sale line that carries money of its '
  'own is reported as its own figure (measured live 2026-12-16: 53 of 538 such lines on one tenant).';

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ma_product_class_component_role_ck') THEN
    ALTER TABLE commcalc.ma_product_class
      ADD CONSTRAINT ma_product_class_component_role_ck
      CHECK (component_role IS NULL OR component_role IN ('event', 'payment'));
  END IF;
END $$;

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- b) WHICH MONTH OF A MULTI-MONTH LADDER ONE LINE PAYS
--    On the MAP row, not the class row, because the month varies per observed product name while the
--    family does not — "month 1" and "month 5" of one ladder are one class and two names.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
ALTER TABLE commcalc.ma_product_class_map
  ADD COLUMN IF NOT EXISTS ladder_month INT;

COMMENT ON COLUMN commcalc.ma_product_class_map.ladder_month IS
  'Which month of a multi-month payment ladder this product name pays (1 = the first). NULL = this '
  'name is not part of a ladder, which is what every pre-1166 row means. A name in a class that DOES '
  'pay by month and carries no month here is reported as a declaration gap rather than folded into a '
  'total nobody would look in (product_pay_vs_event.build, ladder_gap_amount).';

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ma_product_class_map_ladder_month_ck') THEN
    ALTER TABLE commcalc.ma_product_class_map
      ADD CONSTRAINT ma_product_class_map_ladder_month_ck
      CHECK (ladder_month IS NULL OR (ladder_month >= 1 AND ladder_month <= 60));
  END IF;
END $$;

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- c) TWO PICK-LIST WORDS THE PRODUCT CATALOG WAS ASKED FOR AND DOES NOT HAVE
--    §COMMCALC-130 seeded the catalog from the owner's own list — "activations upgrades , tablet s,
--    home internet , xfinity , starlink" — and shipped the device classes, xfinity and starlink,
--    while ACTIVATION and UPGRADE, the two the owner named FIRST, were not among them. A word to
--    PICK is a POLICY, so the house org holds it and a tenant's own row for the same key wins (the
--    mig 207 report_pull_map inheritance shape). A catalog entry asserts nothing about any carrier.
--    Guarded on the table existing, because mig 1165 is itself surfaced and unapplied.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
DO $$ BEGIN
  IF to_regclass('commcalc.carrier_product_catalog') IS NOT NULL THEN
    INSERT INTO commcalc.carrier_product_catalog (org_id, product_key, label, sort_order, notes)
    VALUES
      ('00000000-0000-0000-0000-000000000001', 'activation', 'New activations', 5,
       'The owner named this product first in the 2026-12-15 ask and the mig 1165 seed did not carry it.'),
      ('00000000-0000-0000-0000-000000000001', 'upgrade', 'Upgrades', 7,
       'An upgrade of an existing line. OWNER ASK 2026-12-16 asked what the carrier total-pays for these; '
       'the answer is commcalc/product_pay_vs_event.py, which needs this word to exist to be asked for it.')
    ON CONFLICT (org_id, product_key) DO NOTHING;
  END IF;
END $$;

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- d) WHO CHECKED THIS LINE IN THE CARRIER PORTAL, WHEN, AND WHAT THEY FOUND
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS commcalc.line_payment_verification (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id        UUID NOT NULL,
  line_key      TEXT NOT NULL,              -- the phone line this check is about
  as_of_period  TEXT NOT NULL,              -- the cycle the check belongs to (the ANNUAL cadence)
  checked       BOOLEAN NOT NULL DEFAULT false,
  customer_paid TEXT,                       -- yes | no | unknown  (NULL reads as unknown)
  qualifies     TEXT,                       -- yes | no | unknown  (NULL reads as unknown)
  note          TEXT,
  checked_by    TEXT,                       -- app.core.acting_actor.caller_uid — a uid or NULL
  checked_at    TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ONE check per line per cycle. An upsert refreshes this year's answer; last year's row stays.
CREATE UNIQUE INDEX IF NOT EXISTS line_payment_verification_uq
  ON commcalc.line_payment_verification (org_id, line_key, as_of_period);
CREATE INDEX IF NOT EXISTS line_payment_verification_org_checked
  ON commcalc.line_payment_verification (org_id, checked);

COMMENT ON TABLE commcalc.line_payment_verification IS
  'THE ANNUAL PORTAL CHECK on one phone line (OWNER ASK 2026-12-16, index §COMMCALC-133): has '
  'somebody looked this line up in the carrier portal, did the customer make the payments, and do we '
  'qualify for the commission and the residual. It is a PREREQUISITE to a claim, NOT an appeal state '
  '— commcalc/discrepancy_appeals.py remains the one home for what we are DOING about a claim, and '
  'this file does not touch it. Holds no amount: the claim is priced from the declared expected '
  'commission (commcalc/carrier_expected_comp.resolve) at read time, and a month nothing is declared '
  'for prices as NULL and never as 0.00. Read and written ONLY through '
  'commcalc/never_paid_months.py + the /commcalc/never-paid-months endpoints.';
COMMENT ON COLUMN commcalc.line_payment_verification.customer_paid IS
  'yes | no | unknown. NULL and an unrecognised value both read as unknown — "nobody has looked" and '
  '"we looked and the customer did not pay" are different statements and must never collapse.';
COMMENT ON COLUMN commcalc.line_payment_verification.qualifies IS
  'yes | no | unknown — do we qualify for the commission and residual on this line. A recorded NO '
  'produces NO claim, with the note as the evidence for that, rather than a claim priced at zero.';
COMMENT ON COLUMN commcalc.line_payment_verification.checked_by IS
  'The audited actor, from app.core.acting_actor (index §CORE-79) — a uid or NULL, never a sentinel '
  'and never a name typed by the client.';

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint
                 WHERE conname = 'line_payment_verification_answers_ck') THEN
    ALTER TABLE commcalc.line_payment_verification
      ADD CONSTRAINT line_payment_verification_answers_ck
      CHECK ((customer_paid IS NULL OR customer_paid IN ('yes', 'no', 'unknown'))
         AND (qualifies     IS NULL OR qualifies     IN ('yes', 'no', 'unknown')));
  END IF;
END $$;

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- e) A MIGRATION GRANTS WHAT IT CREATES (house rule, index §CORE-13). service_role ONLY — the
--    browser never reads this table, so an anon grant would widen exposure rather than fix anything.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
ALTER TABLE commcalc.line_payment_verification ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE, DELETE ON commcalc.line_payment_verification TO service_role;

NOTIFY pgrst, 'reload schema';
SELECT 'Migration 1166 complete — product/role/ladder declarations added (0 rows backfilled), '
       || (SELECT count(*) FROM commcalc.line_payment_verification)
       || ' portal check(s) on file' AS status;
