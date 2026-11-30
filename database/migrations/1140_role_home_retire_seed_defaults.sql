-- 1140 — A ROLE'S LANDING THAT THE SETUP WROTE IS NOT A DECISION (index §CORE-56.10)
--
-- Owner 2026-11-30: the tiled module landing shipped in §CORE-56 reached nobody, because every role
-- row carried a landing the SETUP had written (migration 015 / _BASE_ROLES / _level_role_perms) and a
-- stored landing wins over a default. Measured live on 2026-11-30: 34 of 35 rows held one —
-- 16x '/commcalc', 13x '/commcalc/targets', 5x '/commcalc/targets/my' — and only two rows named a page
-- anyone had actually chosen ('/admin/support' from mig 715, '/hr/people').
--
-- THIS MIGRATION IS NOT REQUIRED FOR THE FIX. `core/role_home.landing()` already resolves a retired
-- value to the house default on every read, so the landing is correct with this file unapplied. What it
-- does is clear the dead values out of the data, so the retirement list can shrink one day instead of
-- growing: a default living in a row cannot be changed by changing the default.
--
-- Additive in spirit and reversible in practice: it only REMOVES the "home" key from permissions rows
-- that still hold one of the three retired values. A row that names anything else — '/my' (the rep
-- landing, §CORE-33), '/admin/support', '/hr/people', or any page an admin picks on the Roles screen —
-- is left exactly as it is. No table, view, column or grant is created, so there is nothing to grant.
--
-- Idempotent: running it twice changes nothing the second time (the key is already gone).
--
-- REVERT: there is no single value to restore — the rows held three different ones. To put the old
-- behaviour back for one tenant, set the key again on the rows you want, e.g.
--   update storeops.roles set permissions = jsonb_set(permissions, '{home}', '"/commcalc"')
--    where org_id = '<org>' and name = 'admin';
-- Or leave the data alone and change the one home instead: core/role_home.DEFAULT.

update storeops.roles
   set permissions = permissions - 'home'
 where permissions ? 'home'
   and permissions->>'home' in ('/commcalc', '/commcalc/targets', '/commcalc/targets/my');

-- What is left holding a landing, for the record the owner reads after running it.
do $$
declare kept int;
begin
  select count(*) into kept from storeops.roles where permissions ? 'home';
  raise notice 'roles still naming a landing of their own: %', kept;
end $$;

notify pgrst, 'reload schema';
