-- 1145_carrier_tenant_types.sql
-- A CARRIER IS A KIND OF TENANT YOU CAN DECIDE ABOUT — modules and pages, not only reports (§CORE-69).
--
-- Owner ask 2026-12-04 (Sanjot, verbatim): "in teh super admin when setting up teh tenants
-- individually for the specifica carrier, we should have perminssions liekwe set up 2 categories as
-- wireless and ups it shoudl also have verizon , boost cricket, total and whatever the user adds to
-- allow them the reports or uploads they need or even reporting , make it like we did for roles /
-- config and ups and wireless". Asked afterwards whether a carrier should decide only reports and
-- uploads or modules and pages as well, the owner chose modules and pages as well.
--
-- MEASURED FIRST, LIVE, 2026-12-04. Four companies, and every one of them declares EXACTLY ONE
-- carrier row: boost, verizon, upsstore, and one with a NULL code whose NAME reads as total. So the
-- question "which carrier is this company" has a single answer today on every tenant — which is why
-- the single-carrier rule below is the honest one and a multi-carrier guess is not needed yet.
--
-- THE HALF THAT ALREADY EXISTED, AND IS THEREFORE NOT BUILT AGAIN (the duplicate-check gate):
--   · REPORTS AND UPLOADS by carrier — `commcalc.report_kind.applies_to_carrier` (mig 1010) and
--     `.applies_to_vertical` (mig 1022), read by `report_kinds.applies` and its TS twin
--     `carrier-scope.kindApplies`, projected by `setup_documents.applicable_documents`
--     (§COMMCALC-98), written by `PUT /commcalc/report-kinds/house/{key}`. UNTOUCHED by this file.
--   · MODULES AND PAGES by business type — `core.module_catalog.applies_to_vertical` and
--     `core.tenant_vertical.nav_hidden` (mig 1020/1024), folded for the super admin's grid by
--     `frontend/src/lib/tenant-type-surface.ts` (§CORE-65). EXTENDED here, not replaced.
--   · the CARRIER VOCABULARY — `commcalc.carrier`, the rows `report_kinds.tenant_declaration`
--     already reads. NO new vocabulary table: a carrier the super admin adds to any company becomes
--     a subject by being declared, which is what "whatever the user adds" asks for.
--
-- SO THIS FILE ADDS TWO FACTS AND NOTHING ELSE: a carrier scope on the module registry, and a place
-- for the pages a carrier does not see. Both are the carrier twins of columns that already exist, so
-- the gates ask ONE more question of the same shape rather than a second question of a new shape.
--
-- ONE RULE, ONE HOME. "An empty applies-to means every subject" is `core/verticals.scope_applies`
-- (TS twin `carrier-scope.scopedTo`), and `module_applies` now dereferences it instead of restating
-- it. Both new facts are read through that one rule, so the carrier axis cannot drift from the
-- business-type axis.
--
-- WHY A PAGE LIST AND NOT A FLAG. `nav_hidden` is a list of page addresses with the exact-vs-subtree
-- distinction `href_hidden` already reads ('/x$' is that page, '/x' is that page and its children).
-- The carrier's list is the same shape, read by the same function, so no second matcher exists.
--
-- THE SINGLE-CARRIER RULE, STATED SO NOBODY RE-DERIVES IT. The page grain subtracts a carrier's
-- hidden pages ONLY when the company declares exactly one carrier. With several declared there is no
-- honest answer — an exact entry on one carrier and a subtree entry on another do not combine — so
-- the platform subtracts NOTHING and says why (`verticals.carrier_surface_for` returns its source as
-- 'ambiguous'). The MODULE grain has no such problem and needs no such rule: a module shows when its
-- scope names ANY carrier the company declares, the same clause `kindApplies` has always used.
--
-- NOTHING MOVES WHEN THIS IS APPLIED. `applies_to_carrier` defaults to '{}' on every existing row,
-- which means every carrier; `core.carrier_surface` is created EMPTY, and a carrier with no row
-- hides no page. Every tenant's modules and pages are byte-identical the moment after this runs.
--
-- NOT MONEY-TOUCHING: two config facts about which screens a kind of company sees. Nothing here
-- books, pays, rates or closes anything, and no earnings column is read or written.
--
-- A MIGRATION GRANTS WHAT IT CREATES (CLAUDE.md, enforced by harness_data_api_grant_guard.py):
-- `service_role` only. The browser never reads these rows — the backend serves them through the
-- super-admin endpoints — so an `anon` grant would widen exposure rather than fix anything.
--
-- REVERT:
--   drop table if exists core.carrier_surface;
--   alter table core.module_catalog drop column if exists applies_to_carrier;

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- 1) The module grain's carrier axis — the twin of applies_to_vertical (mig 1020).
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
alter table core.module_catalog
  add column if not exists applies_to_carrier text[] not null default '{}';

comment on column core.module_catalog.applies_to_carrier is
  'WHICH CARRIERS GET THIS MODULE. ''{}'' (the default, and every row the moment mig 1145 is applied)
   means EVERY carrier, so a carrier declared LATER inherits the module rather than silently losing
   it. Else the module shows when the scope names ANY carrier the company declares — the same clause
   commcalc/report_kinds.applies has used for report kinds since mig 1010, asked through the ONE rule
   core/verticals.scope_applies (TS twin carrier-scope.scopedTo). Carrier codes are compared as the
   canonical squash writes them (report_labels.normalize_carrier_code / rbac.carrierCode); this column
   holds no second spelling. Written by PUT /core/module-carriers/{module_key}; the business-type axis
   is applies_to_vertical and the two subtract independently.';

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- 2) The page grain's carrier axis — the twin of core.tenant_vertical.nav_hidden (mig 1020/1024).
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
create table if not exists core.carrier_surface (
  key         text primary key,
  label       text        not null default '',
  nav_hidden  text[]      not null default '{}',
  is_active   boolean     not null default true,
  sort_order  integer     not null default 100,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);

comment on table core.carrier_surface is
  'THE PAGES A CARRIER DOES NOT SEE (§CORE-69) — the carrier twin of core.tenant_vertical, keyed by the
   canonical carrier code. Created EMPTY on purpose: a carrier with no row here hides no page, so
   applying mig 1145 changes nothing for any tenant. The vocabulary of carriers is NOT here — it is
   commcalc.carrier, the rows each company declares, so a carrier the super admin adds becomes a
   subject without a seed. A row whose key no company declares is kept, not deleted: the super admin
   may configure a carrier before the first company runs it.';

comment on column core.carrier_surface.nav_hidden is
  'Page addresses this carrier does not see, in the SAME shape as core.tenant_vertical.nav_hidden and
   read by the SAME function (core/verticals.href_hidden): ''/x$'' hides exactly that page, ''/x''
   hides it and everything under it. A tenant''s hidden set is its BUSINESS TYPE''s list plus this
   one; with more than one carrier declared this list is not applied at all and the payload says so
   (the single-carrier rule, core/verticals.carrier_surface_for).';

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- 3) The grant. From 2026-10-30 Supabase no longer grants new tables to service_role automatically.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
grant select, insert, update, delete on core.carrier_surface to service_role;
