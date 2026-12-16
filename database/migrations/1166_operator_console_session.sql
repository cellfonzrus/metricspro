-- 1166_operator_console_session.sql
-- THE OPERATOR CONSOLE'S OWN DOOR — index §CORE-93.
--
-- OWNER DIRECTIVE 2026-12-16:
--   "may be be built a super admin dashboard with its own login rather than a part of main
--    functioning platform and a link from there to log in to whichever tenant is required"
--
-- The console itself has existed since migration 980 (OWNER DIRECTIVE 2026-09-05, index §22): its own
-- shell, its own tenant directory, its own audited way INTO a company. What it never had is a LOGIN
-- OF ITS OWN — being signed into the tenant application was enough to open it. This migration adds
-- the record of that sign-in, and the switch that makes it a precondition.
--
-- WHAT THIS IS NOT. It is not a second credential: an operator re-types the password they already
-- have, at a door of its own, and that act is recorded here. A second password would be a second
-- thing to lose, and losing it would lock the platform's only operator out of the platform.
--
-- ★ NO LOCKOUT ★ `require_console_session` defaults to FALSE and the flip below is COMMENTED OUT.
-- Deploying this file changes no answer any surface gives. When the owner does turn it on, the door
-- itself, the session read, the identity bootstrap and THE POLICY ENDPOINT THAT TURNS IT OFF are all
-- exempt (operator.CONSOLE_EXEMPT_PREFIXES), so the switch can always be reached and reversed.
--
-- Idempotent, additive. No money, no tenant data.
-- REVERT: drop table core.operator_console_session;
--         alter table core.platform_operator_policy drop column require_console_session,
--           drop column console_session_minutes, drop column console_max_attempts,
--           drop column console_attempt_window_minutes;

begin;

-- ── THE RECORD OF A CONSOLE SIGN-IN ─────────────────────────────────────────────────────────────
-- Keyed by AUTH ID and belonging to NO organisation, exactly like core.platform_operator: an
-- operator's authority is not a property of any company, so neither is their sign-in to the console.
create table if not exists core.operator_console_session (
  id               uuid primary key default gen_random_uuid(),
  actor_auth_id    text        not null,
  actor_email      text        not null,
  started_at       timestamptz not null default now(),
  -- A hard time box. There is no "until further notice" console session: operator.console_signin_decision
  -- clamps every length into [5, 720] minutes whatever policy or the caller asks for.
  expires_at       timestamptz not null,
  ended_at         timestamptz,
  -- Recorded for the anomaly surface (§22) — who signed in from where. Never a credential.
  ip               text,
  user_agent       text,
  created_at       timestamptz not null default now()
);

comment on table core.operator_console_session is
  'OWNER DIRECTIVE 2026-12-16 (index §CORE-93): one row per sign-in at the operator console''s own '
  'door. Never holds a credential. An operator entering a COMPANY is a different act with a '
  'different record (core.operator_entry_session, migration 980).';

-- The read path the per-request precondition uses: this operator's most recent session.
create index if not exists operator_console_session_current_idx
  on core.operator_console_session (actor_auth_id, started_at desc);

-- A migration grants what it creates (house convention): the backend reaches every relation through
-- PostgREST. service_role ONLY — the browser never reads this table.
grant select, insert, update, delete on core.operator_console_session to service_role;

-- ── THE SWITCH, AND ITS BAND ────────────────────────────────────────────────────────────────────
-- RULE TWO: behaviour is a config row, never a code branch. These mirror operator.POLICY_DEFAULTS,
-- which is what an ABSENT or unparseable value falls back to — so a half-applied migration behaves
-- exactly like no migration at all.
alter table core.platform_operator_policy
  add column if not exists require_console_session        boolean not null default false,
  add column if not exists console_session_minutes        integer not null default 60,
  add column if not exists console_max_attempts           integer not null default 5,
  add column if not exists console_attempt_window_minutes integer not null default 15;

comment on column core.platform_operator_policy.require_console_session is
  'THE CONSOLE DOOR SWITCH (§CORE-93). false (default) = being signed into the tenant application '
  'opens the console, as today. true = an operator must sign in at the console''s own door first. '
  'ACCESS-CUTTING, so it ships OFF and is flipped deliberately by the owner.';

-- ★ THE FLIP ITSELF IS COMMENTED OUT ON PURPOSE ★
-- Turning this on takes effect for every operator immediately. It is the owner's decision, made
-- once the console door has been used at least once, and it is reversible from the same control
-- (Operator Console → Policy) or by re-running this statement with false.
--
--   update core.platform_operator_policy set require_console_session = true where id is not null;

commit;
