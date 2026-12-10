-- 1156_public_web_role_lockdown.sql
-- ============================================================================================
-- SECURITY — THE PUBLIC WEB ROLES REACH NOTHING (security audit 2026-12-10, index §CORE-76).
--
-- WHAT WAS MEASURED, NOT ASSUMED. On 2026-12-10, against production, with the PUBLISHABLE key that
-- ships inside the browser bundle and no login at all, these answered 200 with real rows:
--     storeops.salary_expense_config · commcalc.mtd_commission_payout · commcalc.envelope_count
-- and the same grants carry insert / update / delete. THIRTY application tables were reachable that
-- way — commission payouts (rows from more than one tenant in a single response), cash envelope
-- counts, clock punches, pricing, incentive plans, connector registries.
--
-- THE CLASS, not the instance. Migration 722 (2026-08-05) already revoked `anon` / `authenticated`
-- across the app schemas and set ALTER DEFAULT PRIVILEGES so a new table would not inherit them.
-- It repaired LIVE STATE once and nothing failed the build when the next migration wrote
-- `grant ... to anon, authenticated` again: 108 migration files do, the youngest numbered 998, and
-- each explicit grant overrides the default-privilege defence. So the repair is two halves and this
-- file is only the first:
--   · HERE — revoke what is live now, and prove it is gone before committing;
--   · backend/harness_data_api_grant_guard.py §F — the build goes RED the day a migration names a
--     public web role again. Without that half this is migration 722 a second time.
--
-- WHY THIS CANNOT BREAK THE APPLICATION (re-checked 2026-12-10, re-check before running):
--   1. The backend reaches every relation as `service_role` through PostgREST (app/core/database.py);
--      it never authenticates as `anon` or `authenticated`.
--   2. No browser or mobile code makes a PostgREST data call: no `.from(`, no `.rpc(`, no
--      `.schema(` in frontend/src or mobile/src. The publishable key is used for SIGN-IN only,
--      which needs no table privilege.
--   3. No `postgres_changes` realtime subscription exists anywhere (those would need a privilege);
--      every subscription is BROADCAST or PRESENCE, which do not.
--
-- SCOPE. The schemas this repository creates in, and ONLY those. Supabase's own schemas
-- (`auth`, `storage`, `realtime`, `extensions`, …) are left exactly as they are — their grants are
-- the platform's, not ours, and revoking there breaks sign-in and file access.
--
-- IDEMPOTENT · ADDITIVE · RE-RUNNABLE. It takes a snapshot first, then revokes, then REFUSES to
-- commit if a public privilege survives.
--
-- After running, reload PostgREST's schema cache:   NOTIFY pgrst, 'reload schema';
--
-- REVERT: the snapshot table core.public_web_role_snapshot_1156 holds every grant and permissive
-- policy this file removed, one row each, with the exact statement that restores it in
-- `restore_sql`. To put a single one back:
--     select restore_sql from core.public_web_role_snapshot_1156 where relation = 'commcalc.x';
-- then run that statement. There is no reason to restore all of them; if the application breaks,
-- restore the one relation named in the error and report it.
-- ============================================================================================

-- ── 0 · the snapshot, so nothing is removed without a record of what it was ────────────────────
create table if not exists core.public_web_role_snapshot_1156 (
  id            uuid primary key default gen_random_uuid(),
  taken_at      timestamptz not null default now(),
  kind          text not null,          -- 'grant' | 'policy'
  relation      text not null,          -- schema.relation
  role_name     text not null,          -- anon | authenticated
  detail        text,                   -- privilege type, or the policy name
  restore_sql   text not null
);
grant select, insert, update, delete on core.public_web_role_snapshot_1156 to service_role;

do $$
declare
  app_schemas text[] := array['public', 'core', 'commcalc', 'storeops', 'pos', 'notify'];
  r record;
  left_over int;
begin
  -- ── 1 · record every table privilege the public web roles hold in OUR schemas ───────────────
  insert into core.public_web_role_snapshot_1156 (kind, relation, role_name, detail, restore_sql)
  select 'grant',
         g.table_schema || '.' || g.table_name,
         g.grantee,
         g.privilege_type,
         format('grant %s on %I.%I to %I;', g.privilege_type, g.table_schema, g.table_name, g.grantee)
    from information_schema.role_table_grants g
   where g.grantee = any (array['anon', 'authenticated'])
     and g.table_schema = any (app_schemas);

  -- ── 2 · record every policy written FOR those roles, with the statement that restores it ────
  insert into core.public_web_role_snapshot_1156 (kind, relation, role_name, detail, restore_sql)
  select 'policy',
         n.nspname || '.' || c.relname,
         rol.rolname,
         p.polname,
         format('create policy %I on %I.%I as %s for %s to %I using (%s)%s;',
                p.polname, n.nspname, c.relname,
                case p.polpermissive when true then 'permissive' else 'restrictive' end,
                case p.polcmd when 'r' then 'select' when 'a' then 'insert'
                              when 'w' then 'update' when 'd' then 'delete' else 'all' end,
                rol.rolname,
                coalesce(pg_get_expr(p.polqual, p.polrelid), 'true'),
                coalesce(' with check (' || pg_get_expr(p.polwithcheck, p.polrelid) || ')', ''))
    from pg_policy p
    join pg_class c on c.oid = p.polrelid
    join pg_namespace n on n.oid = c.relnamespace
    join lateral unnest(p.polroles) as pr(oid) on true
    join pg_roles rol on rol.oid = pr.oid
   where rol.rolname = any (array['anon', 'authenticated'])
     and n.nspname = any (app_schemas);

  -- ── 3 · revoke, schema by schema (a schema absent from this environment is skipped) ─────────
  for r in select unnest(app_schemas) as sch loop
    if not exists (select 1 from information_schema.schemata where schema_name = r.sch) then
      continue;
    end if;
    execute format('revoke all on all tables    in schema %I from anon, authenticated', r.sch);
    execute format('revoke all on all sequences in schema %I from anon, authenticated', r.sch);
    execute format('revoke all on all functions in schema %I from anon, authenticated', r.sch);
    -- SCHEMA-LEVEL `usage` IS DELIBERATELY LEFT ALONE. Removing every table/sequence/function
    -- privilege is what closes the door, and it is verifiable from here; revoking `usage on schema
    -- public` additionally is a change whose blast radius on a managed Supabase project could not
    -- be measured from this container, and an unverified extra is how a security fix becomes an
    -- outage. With no object privilege, usage grants the right to reach nothing.
    -- the backend's own role must keep everything it had
    execute format('grant usage on schema %I to service_role', r.sch);
    execute format('grant all on all tables    in schema %I to service_role', r.sch);
    execute format('grant all on all sequences in schema %I to service_role', r.sch);
    execute format('grant all on all functions in schema %I to service_role', r.sch);
    -- and a table created tomorrow must not inherit a public grant, whoever creates it
    execute format('alter default privileges in schema %I revoke all on tables    from anon, authenticated', r.sch);
    execute format('alter default privileges in schema %I revoke all on sequences from anon, authenticated', r.sch);
    execute format('alter default privileges in schema %I revoke all on functions from anon, authenticated', r.sch);
  end loop;

  -- ── 4 · drop the policies written for those roles (inert once the grant is gone; removed so
  --        that a future re-grant cannot revive an open door it did not have to write itself) ──
  for r in
    select distinct n.nspname as sch, c.relname as rel, p.polname as pol
      from pg_policy p
      join pg_class c on c.oid = p.polrelid
      join pg_namespace n on n.oid = c.relnamespace
      join lateral unnest(p.polroles) as pr(oid) on true
      join pg_roles rol on rol.oid = pr.oid
     where rol.rolname = any (array['anon', 'authenticated'])
       and n.nspname = any (app_schemas)
  loop
    execute format('drop policy if exists %I on %I.%I', r.pol, r.sch, r.rel);
  end loop;

  -- ── 5 · REFUSE TO COMMIT if a public privilege survived. A migration that reports success
  --        while the door is open is how this came back the first time. ──────────────────────
  select count(*) into left_over
    from information_schema.role_table_grants
   where grantee = any (array['anon', 'authenticated'])
     and table_schema = any (app_schemas);
  if left_over > 0 then
    raise exception 'public web roles still hold % table privilege(s) in the app schemas — '
                    'nothing has been changed (this migration rolled back). Run it as the owner '
                    'of those objects, or as postgres.', left_over;
  end if;
end $$;

notify pgrst, 'reload schema';

-- ── VERIFY (run on its own afterwards; expect zero rows) ──────────────────────────────────────
-- select table_schema, table_name, grantee, privilege_type
--   from information_schema.role_table_grants
--  where grantee in ('anon','authenticated')
--    and table_schema in ('public','core','commcalc','storeops','pos','notify');
