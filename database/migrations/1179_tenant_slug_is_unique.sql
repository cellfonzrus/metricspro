-- 1179_tenant_slug_is_unique.sql — a tenant's SLUG is an identity, so the database enforces that
-- exactly one company answers to it (OWNER DIRECTIVE 2026-12-22, index §CORE-107).
--
-- WHY IT EXISTS. The owner renamed the house tenant `Cellfonz R Us` -> `Cellular Services` so that
-- the old name could be given to a NEW, separate multi-carrier company in January 2027. Two
-- companies one typo apart made a latent defect reachable: `commcalc/agency.lookup_sub_tenant`
-- resolves a company BY its slug -- the anti-enumeration lookup that links one company as another's
-- sub-agency, and so the door to a cross-org roster pull once consent is accepted -- and it took the
-- FIRST active row matching. Measured on production 2026-12-22: `storeops.tenants` carried
-- `tenants_pkey` on `org_id` AND NOTHING ELSE, so two rows answering to one slug was reachable and
-- resolved to whichever row Postgres handed back first.
--
-- The application half shipped with this (`core/tenant_identity.slug_taken_by` / `resolve_slug`,
-- wired into create, rename and the lookup). THIS is the half that cannot be bypassed: a direct SQL
-- insert, a future endpoint and a race between two concurrent signups all go through the index.
--
-- CASE-FOLDED, because `CellfonzRUs` and `cellfonzrus` are the same identity to every reader of it
-- (the one home folds case) and a unique index on the raw column would let the second one in.
-- PARTIAL, because a NULL / blank slug is "not addressed yet", not a collision: rows predating the
-- slug column must not be made un-saveable by this.
--
-- NO DATA CHANGE, NO MONEY, NO POLICY. One index. Verified before writing it that production holds
-- no duplicate to break the CREATE (query below -- 4 tenants, 4 distinct slugs). Idempotent and
-- additive; it adds no table, so there is no grant to make.
--
-- REVERT: drop index if exists storeops.tenants_slug_unique_idx;

-- Proof that nothing is in the way. The CREATE below fails loudly rather than quietly if a
-- duplicate appears between this file being written and being run -- which is the correct outcome:
-- two companies sharing an identity is a thing to look at, not to index around.
do $$
declare dupes int;
begin
  select count(*) into dupes from (
    select lower(btrim(slug)) as s
      from storeops.tenants
     where slug is not null and btrim(slug) <> ''
     group by 1 having count(*) > 1
  ) d;
  if dupes > 0 then
    raise exception 'refusing: % slug(s) are held by more than one company -- resolve them first', dupes;
  end if;
end $$;

create unique index if not exists tenants_slug_unique_idx
    on storeops.tenants (lower(btrim(slug)))
 where slug is not null and btrim(slug) <> '';

-- verify
-- select indexname from pg_indexes
--  where schemaname = 'storeops' and tablename = 'tenants' and indexname = 'tenants_slug_unique_idx';
