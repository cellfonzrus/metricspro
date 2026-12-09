-- 1152_month_review_pack_run.sql
-- A PACK TOO EXPENSIVE TO BUILD INSIDE A REQUEST IS BUILT OFF IT, ONCE, AND READ BACK.
--
-- OWNER'S CHOICE (the owner, 2026-12-07). Shown three ways to get a complete four-month Month Review
-- PDF for a tenant whose books cost nearly a minute a month, he chose **"Build it in the
-- background"**: *"You press Download, it is prepared and then delivered. Nothing is held up."*
--
-- WHAT THIS IS FOR, measured. `account.statement_engine.profit_by_store` costs ~2s per store:
-- 15.8s a month on a 25-store tenant, **55.1s a month on a 30-store one**. `backend/Dockerfile`
-- runs gunicorn with `--timeout 120` and `-w 2`, so the four-month pack for the bigger tenant
-- (267s) was killed every time, and a killed worker cannot say why — the screen showed the owner an
-- empty report (§COMMCALC-103.7, PR #847, which bounded the READ and let the screen fill its
-- columns in month by month). A DOCUMENT cannot be filled in month by month, so the PDF needs the
-- whole pack at once, and the only honest place to build it is off the request.
--
-- IT STORES THE PACK, NOT THE BYTES, and that is the point of the design rather than an economy:
-- rendering the PDF from a finished pack takes milliseconds (`notify/render.build_pack_pdf`), so
-- the expensive thing is the four statements and nothing else. Storing the JSON means the same
-- stored work can serve the PDF, a re-download and the screen, and the renderer stays free to
-- change without invalidating anything. Storing bytes would also put a megabyte of PDF in a row
-- that something would eventually be tempted to read figures out of.
--
-- READ-ONLY EVIDENCE, like its weekly sibling (mig 1123): no money, pay or target is derived from a
-- row here, nothing reconciles against it, and the live report never consults it — the screen always
-- recomputes from the one homes. A stale pack can therefore only ever disappoint a download, never
-- restate a figure.
--
-- ── THE SCOPE IS PART OF THE KEY, AND THAT IS A SECURITY PROPERTY ────────────────────────────────
-- A stored pack is a scoped document at rest, which is where the 2026-12-07 leak
-- (§COMMCALC-103.4) would reach furthest: a covered manager's pack holds their markets' stores, and
-- two managers of one tenant must never be able to collect each other's. So the row is keyed on the
-- EFFECTIVE SCOPE the server resolved — the bound-and-pick intersection, the store pick, the
-- window, the carrier lens and whether the P&L was asked for — hashed into `job_key` by
-- `commcalc/month_review_build.job_key`. The key is NOT sufficient on its own and is not treated as
-- a capability: the download re-resolves the caller's own bound and refuses a stored pack whose
-- `effective_markets` are not inside it. A guessed key therefore buys nothing, which is the only
-- safe way to let a key travel in a URL.
--
-- DUPLICATE CHECK (build gate — index SS16/SS17 searched):
--   - commcalc.weekly_review_run (mig 1123) — the nearest relative, and deliberately NOT extended.
--     It stores THE TENANT'S whole pack for a week, one row per (org, week ending), written by an
--     administrator or by the standing weekly run; it has no notion of a requester's scope, no
--     status and no queue, because nothing waits for it. This table answers a different question:
--     "has this particular caller's document been built yet". Widening 1123's primary key to carry
--     a scope and a status would change what the Monday meeting's snapshot means.
--   - commcalc.calc_status.auto_calc_requested_at / auto_calc_landings (mig 1030) — the house's
--     QUEUE-AND-CLAIM precedent, and its shape is copied rather than its table: a requested-at
--     timestamp, a claim by conditional UPDATE so exactly one worker runs the job across gunicorn
--     processes, and an outcome recorded where the screen reads it. Its columns live on the
--     calculation's own status row and are about (org, month); this is about (org, document).
--   - core.import_batches, commcalc.upload_trace — ingest records, not build requests.
--   - No generic job queue exists in this platform. One is not invented here either: this table is
--     this report's, and the poller is `month_review_build`'s, following `auto_calc`'s pattern.
--
-- THE CODE DEGRADES WHILE THIS WAITS. Every read and write of this table is wrapped, and
-- `month_review_build.unavailable()` turns a missing relation into the sentence *"the background
-- build is not switched on for this company yet"* with the live budgeted PDF still served. So the
-- merge is safe before the migration is applied (the §POS-01 rule), and nothing 500s.
--
-- REVERT: drop table if exists commcalc.month_review_pack_run;
--         NOTIFY pgrst, 'reload schema';

CREATE TABLE IF NOT EXISTS commcalc.month_review_pack_run (
  org_id        UUID        NOT NULL,
  job_key       TEXT        NOT NULL,
  -- WHAT WAS ASKED FOR, in full, so a row can be read without the request that made it: the window,
  -- the effective scope the server resolved, and the parameters the renderer needs.
  period        TEXT,
  months        TEXT[],
  scope         JSONB       NOT NULL DEFAULT '{}'::jsonb,
  -- queued -> building -> ready | failed. No other value is written; `month_review_build.view`
  -- is the one reader and refuses to invent a fourth.
  status        TEXT        NOT NULL DEFAULT 'queued',
  requested_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  requested_by  TEXT,
  claimed_at    TIMESTAMPTZ,
  built_at      TIMESTAMPTZ,
  build_seconds NUMERIC,
  error         TEXT,
  pack          JSONB,
  PRIMARY KEY (org_id, job_key)
);

-- The poller's scan: the oldest unfinished request first, so a queue cannot starve its tail.
CREATE INDEX IF NOT EXISTS month_review_pack_run_pending_idx
  ON commcalc.month_review_pack_run (status, requested_at)
  WHERE status IN ('queued', 'building');

CREATE INDEX IF NOT EXISTS month_review_pack_run_org_built_idx
  ON commcalc.month_review_pack_run (org_id, built_at DESC);

COMMENT ON TABLE commcalc.month_review_pack_run IS
  'THE MONTH REVIEW PACK, BUILT OFF THE REQUEST (owner choice 2026-12-07, index §COMMCALC-103.8). One row per (tenant, job_key), where job_key is a hash of the EFFECTIVE SCOPE the server resolved for the caller who asked — the window, the bounded markets, the store pick, the carrier lens and whether the profit and loss was wanted. Written by POST /commcalc/month-review/pdf/request (queued) and by the month-review-build poller (building -> ready | failed). It stores the PACK and not the PDF, because rendering from a finished pack is milliseconds and the four statements are the whole cost. READ-ONLY EVIDENCE: no money, pay or target is derived from it, nothing reconciles against it, and the live screen never reads it — so a stale row can only disappoint a download, never restate a figure. job_key is NOT a capability: the download re-resolves the caller''s own market bound and refuses a stored pack whose effective_markets fall outside it.';

-- GRANTS — the backend reaches every relation through PostgREST, and since 2026-10-30 Supabase no
-- longer grants new tables automatically. service_role ONLY: the browser never reads this table
-- (harness_data_api_grant_guard.py, index §CORE-13).
GRANT SELECT, INSERT, UPDATE, DELETE ON commcalc.month_review_pack_run TO service_role;

-- Post-flight: the table must exist with the shape the poller claims rows by. A half-applied queue
-- is a download that waits for ever, so this refuses rather than leaving one.
DO $$
DECLARE cols INT;
BEGIN
  SELECT count(*) INTO cols
    FROM information_schema.columns
   WHERE table_schema = 'commcalc'
     AND table_name   = 'month_review_pack_run'
     AND column_name IN ('org_id', 'job_key', 'status', 'requested_at', 'claimed_at', 'pack');
  IF cols <> 6 THEN
    RAISE EXCEPTION 'ABORT: month_review_pack_run is missing one of the columns the poller claims rows by (found %)', cols;
  END IF;
END $$;

NOTIFY pgrst, 'reload schema';
