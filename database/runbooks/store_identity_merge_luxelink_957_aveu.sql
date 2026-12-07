-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- RUNBOOK — LuxeLink: one store, two rows, two spellings (owner ask 2026-12-07)
--
-- Owner, verbatim: *"fix the duplicate row issue"*.
--
-- THE DEFECT, measured read-only on 2026-12-07. Two seedings 47 minutes apart on 2026-08-05 left 19
-- of LuxeLink's 21 stores with TWO `commcalc.store_mapping` rows: one synthetic `LUX-*` code and one
-- short code from the feed. SEVENTEEN of those pairs carry the SAME `store_address`, so
-- `build_store_resolver`'s code step folds both codes onto one canonical address and the money
-- meets — that is the healthy shape and nothing is done to it here.
--
-- TWO pairs spell the address differently as well, and those two stores are SPLIT IN TWO:
--
--    '957 Pennsylvania Avenue'  (code LUX-NY-PENN)    vs  '957 Pennsylvania Ave'  (code 957)
--    '902 Avenue U'             (code LUX-NY-AVENUEU) vs  '902 Ave U'             (code Ave U)
--
-- Step 1 of the resolution chain is EXACT address, so a spelling that is itself a row answers for
-- itself. Every report that joins the sale feed to the books therefore counts those two stores
-- twice — which is the split in 957 Pennsylvania's November profit and loss reported on 2026-12-05.
--
-- AND THE MERGE WAS ALREADY DECLARED. `commcalc.store_aliases` holds four rows written to fold the
-- long spelling and the `LUX-*` code onto the short code's store. They are INERT: step 1 beats step
-- 2, so the duplicate row silently overrules the declaration. The Store-Matching screen accepted it
-- and nothing told anybody it had no effect.
--
-- WHY THE SHORT SPELLING IS THE ONE THAT STAYS. Three independent authorities say so, and they
-- agree:
--
--   1. `database/migrations/511_closing_store_code_twin_repair.sql` carries the OWNER'S OWN RULING
--      on exactly this pair of rows (2026-08-11), verbatim: *"LUX-NY-PENN is actually 957
--      pennsylvania ave, it is a great way to assign but should be mapped so they don't look like a
--      different store."* → *"KEEP the LUX-* scheme. Nothing is deleted. It becomes the ALIAS
--      vocabulary; the canonical code stays the short one, because that is what storeops.stores
--      (the store master) carries."*
--   2. `storeops.stores`, the store master, spells them SHORT — code `957` → '957 Pennsylvania Ave',
--      code `Ave U` → '902 Ave U' — and holds ZERO `LUX-*` codes in any of its 24 rows.
--   3. Both `store_aliases` rows point AT the short code, which is the direction the system itself
--      already suggested.
--
--   And it is the SMALLER change: measured over the real resolver, the short direction moves TWO of
--   86 spellings, the long direction six.
--
-- AND IT IS WHY THESE TWO SURVIVED AN EARLIER REPAIR. Migration 511 fixed this same class in
-- August, but its `_twin_map` CTE joins the phantom to the canonical row on
-- `s.store_address = l.store_address` — EXACTLY. A pair that also disagrees about the spelling never
-- enters `_twin_map` at all, so its 1:1 guard
-- (`select phantom from _twin_map group by phantom having count(*) <> 1`) cannot see it: a phantom
-- that joined ZERO canonical rows is silently absent rather than reported. That is the mechanism
-- hole, recorded in `backend/harness_store_mapping_identity.py` §M so it is not re-derived.
--
-- WHAT IT CHANGES, proven over the REAL resolver in `backend/harness_store_mapping_identity.py`
-- §H–§M: 26 canonical addresses become 24, and exactly TWO spellings move —
-- '957 Pennsylvania Avenue' and '902 Avenue U', the long spellings of these two stores. Every other
-- store resolves byte-identically.
--
-- Both `store_code`s are KEPT, because the code step already folds many codes onto one address, and
-- removing a row would strand whichever side it took away: 139 `daily_closing` rows are filed under
-- '957' and 76 under 'Ave U', and the sale feed and rep commission carry the long spelling.
--
-- NOT A MIGRATION. This is tenant data, not schema, and there is exactly ONE repair path for this
-- defect: this file. The harness pins these statements, so the two cannot drift.
-- ─────────────────────────────────────────────────────────────────────────────────────────────────

-- Both statements are GUARDED on the value being repaired, so re-running them changes nothing.

-- ── step 1 — 957 Pennsylvania: the LUX-* row takes the store master's spelling ──────────────────
update commcalc.store_mapping
   set store_address = '957 Pennsylvania Ave'
 where org_id        = '854f6d7b-6590-4e4d-88ab-646f560d4f4c'
   and id            = '1dae4fb2-b9d9-46cc-bfe3-5e8556e0fa0e'
   and store_code    = 'LUX-NY-PENN'
   and store_address = '957 Pennsylvania Avenue';
-- REVERT: update commcalc.store_mapping set store_address = '957 Pennsylvania Avenue'
--          where id = '1dae4fb2-b9d9-46cc-bfe3-5e8556e0fa0e';

-- ── step 2 — 902 Ave U: the LUX-* row takes the store master's spelling ─────────────────────────
-- This store CLOSED on 29 October 2026 and the short row is already `is_active = false`. The flags
-- are left exactly as they are: closing a store is not the same fact as spelling it, and its
-- history still has to add up (§ACCOUNT-04 — a closed store with no identity dropped $106,617.08
-- once).
update commcalc.store_mapping
   set store_address = '902 Ave U'
 where org_id        = '854f6d7b-6590-4e4d-88ab-646f560d4f4c'
   and id            = '7942639d-d3ca-4670-83b2-2919e83ea670'
   and store_code    = 'LUX-NY-AVENUEU'
   and store_address = '902 Avenue U';
-- REVERT: update commcalc.store_mapping set store_address = '902 Avenue U'
--          where id = '7942639d-d3ca-4670-83b2-2919e83ea670';

-- ── verify — expect TWO rows per store, ONE address, both codes ─────────────────────────────────
select store_code, store_address, is_active
  from commcalc.store_mapping
 where org_id = '854f6d7b-6590-4e4d-88ab-646f560d4f4c'
   and store_code in ('957', 'Ave U', 'LUX-NY-PENN', 'LUX-NY-AVENUEU')
 order by store_address, store_code;

-- ── NOT DONE HERE, and deliberately so ─────────────────────────────────────────────────────────
-- The four `store_aliases` rows are LEFT IN PLACE. After this repair they agree with the mapping
-- instead of fighting it (every spelling lands on the short address either way), so removing them
-- would change nothing and would throw away a record of what the tenant declared.
--
-- The 17 same-address pairs are LEFT ALONE: two codes at one address is the shape that already
-- works, and `ambiguous_identities` already reports them on the Gross Profit report.
--
-- Cellfonz R Us has '1598 Mount Ephraim Ave' under TWO codes (B-1598, B-2778). That is one
-- canonical address, so the store is not split and no money is double-counted. It is REPORTED by
-- `ambiguous_identities` and is not repaired here — B-2778 is the closed store whose succession
-- `store_identity_merge_1800_1115.sql` already records.
