-- 1144_goal_measure.sql
-- A GOAL TYPE NAMES WHAT MEASURES IT — so a tenant's own goal is not one a rep has to type in.
--
-- Owner ask 2026-12-03 (Sanjot, verbatim): "im not able to add a target for tablets as a goal in
-- vzone , im sure that is not avaivle in other tenansta also , need to let the user decide what
-- goals are tehre rather than have them hard coded, add a page to define goals also unless it is
-- already there m, then make it visible in taregts and coaching page".
--
-- MEASURED FIRST, LIVE, 2026-12-03 — and the report was right and wider than it read.
-- `targets_engine.target_axis([])` is Vzone's axis, because Vzone holds ZERO
-- `closing_count_field_def` rows, and it returns exactly four categories: activations, upgrades,
-- byod, accessories. Those are physical columns on `commcalc.targets` (mig 006) spelling ONE
-- tenant's wireless vocabulary. Across all four tenants fifteen categories are declared — house 4,
-- Luxelink 4, NY Logistics 7, Vzone 0 — and not one of them is a tablet. Tablets was unreachable
-- everywhere.
--
-- THE HALF THAT ALREADY EXISTED, AND IS THEREFORE NOT BUILT AGAIN (the duplicate-check gate). A
-- tenant has declared its own categories since mig 1072; those categories have been TARGETABLE
-- since mig 1074 (`commcalc.target_line`); `targets_engine.target_axis` has been the ONE answer to
-- "what is targetable" since then; and `closing/metric_catalog` has been the ONE home for the
-- vocabulary. This migration creates NO goal table, NO second axis and NO second editor. It adds
-- ONE FACT to the registry that already exists.
--
-- THE CLASS THIS FIXES. "What answers this goal's ACHIEVED figure" had exactly TWO answers, both
-- written in code. `targets_engine.source_of` read, in full:
--
--     return SOURCE_SALES_FEED if cat in BUILTIN_UNITS else SOURCE_DECLARED
--
-- — the four built-in wireless words come from the sales feed, and EVERYTHING ELSE comes from a rep
-- typing it at closing. So a tenant could add a goal type, but only one somebody hand-enters every
-- day. Meanwhile the platform has known since 2026-09-28 which sales are tablets: the ONE device
-- classifier (`commcalc/installment_category`, mig 245) resolves a sale to phone / tablet / watch /
-- home_internet / sim / accessory from each org's OWN `installment_category_rule` rows ahead of a
-- built-in tail. A goal type had no way to point at it. This column is that pointer.
--
-- IT DEREFERENCES, IT DOES NOT RESTATE. No product name, no department and no carrier word is
-- created here or in `commcalc/goal_measure.py`: the class vocabulary IS
-- `installment_category.CATEGORY_KEYS`, and the classification itself is `resolve_chain_category`.
-- RULE TWO holds — a tenant that wants tablets recognised differently adds an
-- `installment_category_rule` row, which already works for every tenant.
--
-- WHY `unknown` IS NOT ALLOWED. The classifier answers `unknown` when it could not name the sale —
-- a mapping a human fixes. A goal measured by it would count every unclassifiable sale and could
-- never be hit on purpose, so the CHECK refuses it rather than leaving it to a screen to remember.
--
-- ONE AUTHORITY PER GOAL TYPE, NEVER A SUM. Where a goal names a measure the feed answers and the
-- rep's typed figure is DROPPED, not added (`goal_measure.merge_authorities`). This is §ACCOUNT-03's
-- defect at the goal grain: the GP report added MEASURED payroll on top of the sheet's APPROVED
-- salary rows and counted $86,369.22 of LuxeLink October twice.
--
-- DOCTRINE: additive / idempotent / REVERT-noted. The column is NULLABLE with no default, and NULL
-- means "a rep declares this one", which is EVERY existing row in every tenant. Nothing moves and
-- no surface changes until an admin picks a measure.
--
-- NOT MONEY-TOUCHING AS APPLIED: one nullable config column. A goal is a target to hit — it pays
-- nobody, books nothing and blocks no close. `commcalc/daily_incentive.py` is the only thing that
-- turns a declaration into money and it does not read this column.
--
-- REVERT:
--   alter table commcalc.closing_count_field_def
--     drop constraint if exists closing_count_field_def_goal_measure_ck;
--   alter table commcalc.closing_count_field_def drop column if exists goal_measure;

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- 1) The pointer.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
alter table commcalc.closing_count_field_def
  add column if not exists goal_measure text;

comment on column commcalc.closing_count_field_def.goal_measure is
  'WHAT MEASURES THIS GOAL TYPE, as ''<kind>:<ref>''. ''device_class:<class>'' dereferences the ONE
   device classifier (commcalc/installment_category, mig 245) and counts the SALES — one per
   transaction chain, not per line, because a tablet sale carries a tablet line, a tablet-plan line
   and a SIM line. NULL = a rep declares this category at closing, which is every existing row and
   is NOT an error: a mailbox rental or a printing dollar has nothing in a sales feed that answers
   it. Parsed in ONE place — commcalc/goal_measure.parse_measure — which REFUSES an unknown kind or
   class rather than guessing, because a measure against nothing would read as "the store sold
   none", and a plausible-looking zero is the worst possible answer.';

-- A value the platform cannot parse must be impossible to STORE, not merely ignored on read: a goal
-- silently measured by nothing is a target an owner believes is tracked and is not. The class list
-- mirrors installment_category.CATEGORY_KEYS minus ''unknown''; harness_goal_measure.py §H fails the
-- build if the two ever drift, so this is a lock and not a second copy.
do $$ begin
  alter table commcalc.closing_count_field_def
    add constraint closing_count_field_def_goal_measure_ck
    check (goal_measure is null
           or goal_measure in ('device_class:phone',
                               'device_class:tablet',
                               'device_class:watch',
                               'device_class:home_internet',
                               'device_class:sim',
                               'device_class:accessory'));
exception when duplicate_object then null; end $$;

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- 2) A migration grants what it touches (house rule, index §CORE-13). Restated idempotently;
--    service_role ONLY — the browser never reads this table, so an anon grant would widen exposure
--    rather than fix anything.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────
grant select, insert, update, delete on commcalc.closing_count_field_def to service_role;
