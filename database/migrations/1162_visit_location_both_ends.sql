-- 1162_visit_location_both_ends.sql — A STORE VISIT HAS TWO ENDS, AND EACH ONE SAYS WHERE IT WAS.
--
-- OWNER DIRECTIVE 2026-12-12, verbatim (OWNER-QUOTE-BEGIN — the owner's own words, kept for
-- provenance; no name is attributed and none is needed, per OWNER DIRECTIVE 2026-12-09):
--   "Add in the dm visit module what time their visit started and what time it ended capturing the
--    physical location at both times and make it mandatory to share the location"
-- (OWNER-QUOTE-END)
--
-- WHAT WAS ALREADY THERE, AND WHAT WAS NOT (the duplicate check — CLAUDE.md build gate, owner
-- 2026-09-02). Searched docs/SYSTEM_DATA_FLOW_INDEX.md and backend/ for a visit start/end time, a
-- location capture, a geofence and a "location required" rule before a line was written:
--
--   · the START time and its fix ALREADY EXIST — storeops.store_visits.check_in_at /
--     check_in_lat / check_in_lng / check_in_accuracy, migration 027. Nothing is re-added here and
--     no stored history moves.
--   · the END TIME already exists too — check_out_at, migration 027. It was never an ACTION,
--     though: it was a free-text field on the edit route, so "when did this visit end" had a
--     writer any PATCH could overrule. That is fixed in code, not here.
--   · the END's LOCATION did not exist anywhere. Three columns, added below, with their OWN names
--     for the same reason the clock-out got its own in migration 1112: a visit's two ends are two
--     facts, and an end fix written over the start fix destroys the only record of where the visit
--     began.
--   · the GEOFENCE DECISION is app/modules/core/geo.evaluate_checkin and has been the platform's
--     only one since migration 986 (index §23); the store PIN and the per-tenant fence come from
--     migration 1112. Nothing here measures a distance, compares a radius or invents a verdict
--     word — the two verdict columns below store what that one decision returned.
--   · the RETENTION PROMISE is migration 1113's geo_purge_after_date, already on this table. The
--     new coordinates are registered against it in core/geo_retention.LOCATION_RELATIONS, so the
--     existing sweep clears them with no second purge path to write.
--
-- SO THE WHOLE SCHEMA CHANGE IS: three coordinate columns and two verdict columns for the END of a
-- visit, and ONE per-tenant switch for the mandate.
--
-- THE MANDATE IS A ROW, NOT A BRANCH (RULE TWO: config, never code). visit_location_required
-- defaults TRUE for every tenant — which is what the owner directed, and what the project's
-- 2026-10-30 rule requires of a feature. A tenant may set it false in its own row; nothing in the
-- code names a tenant, a carrier or a store.
--
-- MANDATORY SHARING IS NOT MANDATORY PROXIMITY, and the distinction is the design:
--   · no location shared at all  -> the visit cannot start or end (HTTP 400, one declared wording)
--   · a location shared, but far from the store, or too coarse to judge, or at a store nobody has
--     pinned -> RECORDED AND FLAGGED, never refused.
-- A DM standing inside a store nobody pinned, or holding a phone with a 300 m fix, must still be
-- able to run their checklist. The flag is what management reviews; the door is not the flag.
--
-- WHERE A PERSON WAS IS PERSONAL DATA (index §23.5). These columns are read back only by a
-- manager/admin — the API strips them for anyone else through core/store_geofence.strip_fix_columns,
-- keeping exactly what a retention purge keeps (the verdict and the distance) — and they are cleared
-- by the 1113 sweep when the tenant's declared window runs out.
--
-- Additive, idempotent, no backfill, no data movement, NO MONEY MOVED and no money read.
--
-- REVERT:
--   ALTER TABLE storeops.store_visits
--     DROP COLUMN IF EXISTS check_out_lat,
--     DROP COLUMN IF EXISTS check_out_lng,
--     DROP COLUMN IF EXISTS check_out_accuracy,
--     DROP COLUMN IF EXISTS check_out_geo_decision,
--     DROP COLUMN IF EXISTS check_out_geo_distance_m;
--   ALTER TABLE storeops.tenants DROP COLUMN IF EXISTS visit_location_required;
--   (Dropping the switch restores the house default in core/store_geofence.REQUIRE_CONFIG, which is
--   the same value: location required. Dropping the five columns puts the backend back in its
--   deploy-window behaviour — the end TIME is still recorded and a locationless visit is still
--   refused; only the end coordinates stop being stored, and the API says so.)

-- ── 1. WHERE the visit ended ──────────────────────────────────────────────────────────────────────
ALTER TABLE storeops.store_visits
  ADD COLUMN IF NOT EXISTS check_out_lat            numeric,
  ADD COLUMN IF NOT EXISTS check_out_lng            numeric,
  ADD COLUMN IF NOT EXISTS check_out_accuracy       numeric,
  -- The verdict of the ONE shared decision, stored so it is auditable: inside | outside |
  -- unverified_no_fix | unverified_no_target | unverified_accuracy. Every `unverified_*` means
  -- "this data cannot answer the question", which is NEVER "they were not there".
  ADD COLUMN IF NOT EXISTS check_out_geo_decision   text,
  ADD COLUMN IF NOT EXISTS check_out_geo_distance_m integer;

COMMENT ON COLUMN storeops.store_visits.check_out_lat IS
  'Latitude the device reported at the moment the DM ENDED the visit (OWNER DIRECTIVE 2026-12-12). '
  'Its own column, never the check-in''s: a visit started at the store and ended somewhere else must '
  'still show both. Single-shot — one position at the start, one at the end, and nothing in between: '
  'no path, no dwell time, no heading (index §23.5). Cleared by the migration-1113 retention sweep '
  'when the tenant''s declared window runs out; the verdict and the distance survive it.';

COMMENT ON COLUMN storeops.store_visits.check_out_geo_decision IS
  'What the ONE shared presence decision (core/geo.evaluate_checkin, via core/store_geofence) made of '
  'the end-of-visit fix against this store''s pin. A visit is NEVER refused over this value — only a '
  'visit that shared NO location at all is refused. ''outside'' is the only value that accuses '
  'anybody, by an allowlist, so a word a later version invents reads as "not a violation".';

-- ── 2. The mandate, as a per-tenant row ───────────────────────────────────────────────────────────
ALTER TABLE storeops.tenants
  ADD COLUMN IF NOT EXISTS visit_location_required boolean NOT NULL DEFAULT true;

COMMENT ON COLUMN storeops.tenants.visit_location_required IS
  'TRUE (the default, and what the owner directed on 2026-12-12): a DM cannot START or END a store '
  'visit unless the device shares a location. FALSE lets this tenant''s visits proceed without one, '
  'and those visits then record ''unverified_no_fix'' — the honest record of what was shared. This is '
  'about SHARING only: a shared location that is coarse, far from the store, or at a store nobody '
  'pinned is recorded and flagged, never refused. Read on its own (not with the punch-geofence policy '
  'columns) so that a database on which this migration has not run yet still resolves the fence for '
  'every tenant; an unreadable value falls back to TRUE, which is the owner''s instruction.';

-- ── 3. Reading the two ends together ──────────────────────────────────────────────────────────────
-- The visit board's question is "which visits were not made where they were supposed to be", asked
-- per org over a date window. The existing (org_id, market, check_in_at) and (org_id, store_code,
-- check_in_at) indexes already serve the window; this one serves the FLAG read without scanning
-- visits nobody flagged — partial, so it costs almost nothing.
CREATE INDEX IF NOT EXISTS store_visits_geo_flagged
  ON storeops.store_visits (org_id, check_in_at DESC)
  WHERE check_in_geo_decision = 'outside' OR check_out_geo_decision = 'outside';

-- A migration grants what it creates (house convention). Nothing is CREATED here but an index, and
-- storeops.store_visits / storeops.tenants already carry their service_role grants from migrations
-- 027 and 076 — a column inherits its table's grant, so re-granting would be noise. The grant is
-- restated rather than widened: the browser never reads these tables directly, so there is no anon
-- grant to add and adding one would widen exposure of exactly the personal data this change is
-- careful with.
GRANT SELECT, INSERT, UPDATE, DELETE ON storeops.store_visits TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON storeops.tenants TO service_role;

NOTIFY pgrst, 'reload schema';

SELECT 'Migration 1162 complete — a store visit now records WHERE it ended as well as where it '
       'started, and location sharing is required at both moments (per-tenant switch '
       'visit_location_required, default true).' AS status;
