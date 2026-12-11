-- 1160_management_overview_stack_ranker_tile.sql
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- OWNER DIRECTIVE 2026-12-11 (verbatim):
--   "Where is the stack ranker , put it in thr management dashboard also"
--
-- THE FIRST HALF OF THAT ASK IS THE ANSWER TO THE SECOND. The stack ranker shipped on 2026-12-09
-- (index COMMCALC-114) as the Stack Ranking TAB of /commcalc/productivity, and a tab held in
-- browser state is reachable only by loading the page and then pressing it: no tile, menu row or
-- shared link could open it, which is why it read as missing. So there are two halves and only the
-- second is here:
--   1. The tab now lives in the URL through the ONE reader lib/useUrlTab.ts (index 19.40), so
--      /commcalc/productivity?tab=ranking opens the ranking. That is CODE and ships with the deploy.
--   2. The Management Overview tile is CONFIG, and this is it.
--
-- NO NEW PAGE, NO NEW TABLE, NO NEW ENDPOINT, NO SECOND RANKING. The tile points at the report that
-- already exists. Dashboard tiles are D1 CONFIG (mig 068 commcalc.ui_label_override, scope='tiles'),
-- house rows every tenant inherits and may override in the Dashboard Designer (tenant row > house
-- row, tile_layout.resolve_tile_layout), so this is a config row, not a build.
--
-- WHY AN UPDATE AND NOT AN INSERT: mig 948 already seeded key='management-overview' for the house
-- org with `ON CONFLICT DO NOTHING`, so that row exists. This appends one tile to its `tiles` array,
-- the mig 1002 "All Flags" precedent verbatim.
--
-- IDEMPOTENT: the WHERE clause refuses to append when a tile titled "Stack Ranker" is already
-- present, so re-running is a no-op rather than a second copy.
--
-- HOUSE ROW ONLY. A tenant that has already DESIGNED its own Management Overview holds its own row,
-- which wins wholesale — this deliberately does not reach into it. Injecting a tile into somebody's
-- hand-arranged dashboard would be editing their work without asking; they add it in the Dashboard
-- Designer, where /commcalc/productivity is already offered (layoutToHubGroups resolves a designed
-- href against EVERY nav group, and it strips the query before resolving, so the ?tab= survives as
-- the link while the GATE is asked on the path).
--
-- ADDITIVE, AND NO MONEY. No column, table, constraint or existing tile is changed, and nothing
-- about who may see a figure changes: the nav row carries module + scopes byte-identical to the
-- Productivity & Reviews original in Targets & Coaching, the same zero-RBAC-change duplicate rule
-- the rest of this group uses. The ranking is display-only and no pay path reads it.
--
-- REVERT:
--   UPDATE commcalc.ui_label_override
--      SET label = jsonb_set(label::jsonb, '{tiles}',
--                    (SELECT COALESCE(jsonb_agg(t), '[]'::jsonb)
--                       FROM jsonb_array_elements(label::jsonb -> 'tiles') t
--                      WHERE t ->> 'title' <> 'Stack Ranker'))::text,
--          updated_at = now()
--    WHERE org_id = '00000000-0000-0000-0000-000000000001'
--      AND scope = 'tiles' AND key = 'management-overview';
-- ─────────────────────────────────────────────────────────────────────────────────────────────────

BEGIN;

UPDATE commcalc.ui_label_override
   SET label = jsonb_set(
         label::jsonb,
         '{tiles}',
         (label::jsonb -> 'tiles') || '[
           {"title":"Stack Ranker","icon":"🏅",
            "desc":"Every person ranked on what they produced per hour they were scheduled, beside their own share of their store target and what they actually achieved - with store, market and employee filters",
            "items":[{"href":"/commcalc/productivity?tab=ranking","label":"Stack Ranker"},
                     {"href":"/commcalc/productivity","label":"Productivity & Reviews"}]}
         ]'::jsonb
       )::text,
       updated_at = now()
 WHERE org_id = '00000000-0000-0000-0000-000000000001'
   AND scope   = 'tiles'
   AND key     = 'management-overview'
   AND NOT (label::jsonb -> 'tiles') @> '[{"title":"Stack Ranker"}]'::jsonb;

-- Post-flight: the tile must be present exactly once, and the layout must still parse as the shape
-- the hub reads (version + tiles array). A half-applied dashboard is a blank screen for every
-- manager, so this rolls back rather than leaving one.
DO $$
DECLARE n INT; v INT;
BEGIN
  SELECT count(*), max((label::jsonb ->> 'version')::int)
    INTO n, v
    FROM commcalc.ui_label_override,
         LATERAL jsonb_array_elements(label::jsonb -> 'tiles') t
   WHERE org_id = '00000000-0000-0000-0000-000000000001'
     AND scope = 'tiles' AND key = 'management-overview'
     AND t ->> 'title' = 'Stack Ranker';
  IF n <> 1 THEN
    RAISE EXCEPTION 'expected exactly 1 "Stack Ranker" tile on the house management-overview layout, found %', n;
  END IF;
  IF v IS NULL THEN
    RAISE EXCEPTION 'house management-overview layout lost its version key';
  END IF;
END $$;

COMMIT;
