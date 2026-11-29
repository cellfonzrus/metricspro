-- 1139_user_ui_pref.sql
-- A PER-USER UI PREFERENCE — one table for every "what has this person chosen about how their app
-- looks" question this platform will ever ask.
--
-- Owner, 2026-11-29, verbatim: *"make the landing page of the app.metricspro.com as tiled instead of
-- the modules on the left and data on teh right , the modules will stay on the left but priorty
-- tiles will be displayed on the main page, a checkbox against each module on the left will either
-- display that tile or hide that tile to reduce clutter and make the left module bar collapsible so
-- when you click on the button it stays opened when you hiover over it it opes and closes"*.
--
-- WHY A TABLE AT ALL. A checkbox that forgets itself on reload is not a preference. The choice is
-- per PERSON, not per tenant — two admins of one company clutter differently — so it cannot live in
-- the existing per-org `commcalc.ui_label_override` rows the sidebar already reads.
--
-- WHY GENERIC, AND NOT `app_users.hidden_modules`. The next UI choice (a default period, a collapsed
-- section, a chosen theme) is the SAME question, and a column per choice is how a table becomes a
-- changelog. This is ONE row per (tenant, person, declared key), and which keys exist is declared in
-- code at `backend/app/modules/core/user_ui_pref.ALLOWED_KEYS` — an undeclared key is refused by the
-- endpoint and by the normalizer, so the JSONB can only ever hold what that file says a preference
-- is. It is deliberately NOT a free-form per-user bag.
--
-- Index §CORE-56.
-- Money-touching: NO. No ledger, rate, amount, period or commission figure is read or written here,
-- and nothing on this platform's data paths reads this table — it decides only which module tiles a
-- person's own landing page draws and whether their menu starts pinned open.
--
-- APPLYING IT CHANGES NOTHING ON ITS OWN. With no row anywhere, every reader answers with the
-- declared default (every module tile shown, menu pinned open), which is exactly today's behaviour.
-- The feature also works BEFORE this is applied: the read degrades to that same default and the
-- surface says a choice could not be saved, rather than failing.

CREATE TABLE IF NOT EXISTS core.user_ui_pref (
  -- The tenant this choice belongs to. A login that belongs to two companies keeps a SEPARATE
  -- choice in each, which is right: the modules themselves differ per tenant.
  org_id      uuid        NOT NULL,
  -- The person: the auth user id the REQUEST'S OWN TOKEN resolves to. Never a parameter on any
  -- route — there is no endpoint shape here that can read or write somebody else's row.
  user_id     uuid        NOT NULL,
  -- WHICH preference. A value from `user_ui_pref.ALLOWED_KEYS`; anything else is refused upstream.
  -- A VALUE, never a carrier, tenant or product name (CLAUDE.md RULE TWO).
  pref_key    text        NOT NULL,
  -- The choice, in the shape that key declares. Normalized by the server before it is stored, so a
  -- row can hold neither an undeclared field nor an unbounded list.
  value       jsonb       NOT NULL DEFAULT '{}'::jsonb,
  updated_at  timestamptz NOT NULL DEFAULT now(),
  -- One row per person per preference: a second save REPLACES the choice rather than adding a
  -- second answer to the same question.
  PRIMARY KEY (org_id, user_id, pref_key),
  CONSTRAINT user_ui_pref_key_shape CHECK (pref_key ~ '^[a-z][a-z0-9_]{0,59}$')
);

-- Every read is "this person's preferences in this tenant", which the primary key already serves.
-- No second index: there is no other question asked of this table.

-- The backend reaches every relation through PostgREST (CLAUDE.md: a migration grants what it
-- creates). service_role ONLY — the browser never reads this table directly, and an `anon` grant
-- would let any visitor read every person's row.
GRANT SELECT, INSERT, UPDATE, DELETE ON core.user_ui_pref TO service_role;

-- RLS ON, with no policy, which is the house convention every recent table follows (migs 1131, 1132).
-- It grants nothing and blocks nothing the backend does — `service_role` bypasses RLS — but it means
-- that if a future migration ever hands `anon` or `authenticated` a grant on this schema, this table
-- refuses by default instead of serving every person's row to the browser. Belt as well as braces:
-- mig 722 already revokes default privileges from both roles.
ALTER TABLE core.user_ui_pref ENABLE ROW LEVEL SECURITY;

NOTIFY pgrst, 'reload schema';

-- REVERT:
--   DROP TABLE IF EXISTS core.user_ui_pref;   -- drops its RLS and grants with it
--   (Dropping it restores the pre-1139 behaviour exactly: every reader degrades to the declared
--    default — every module tile shown, the left module bar pinned open. No other table is touched
--    and no saved figure anywhere depends on this one.)
