-- 1154: allow "Spiff" as a declarable pay category.
--
-- OWNER DIRECTIVE 2026-12-07, of the BLU TAB One MDO types, and again
-- OWNER DIRECTIVE 2026-12-10, of the two BYOD SPIFF types: these are spiffs,
-- and *"spiff category does not earn a rep commission"*.
--
-- WHY A MIGRATION IS NEEDED AT ALL. `commcalc.payment_categories.category` has
-- carried a CHECK since migration 002 allowing exactly four words:
--
--     Commission, Re-imbursement, MDF, Chargeback
--
-- and those four are also exactly the categories `calculator.py` credits to a
-- rep. So TODAY THERE IS NO WAY TO SAY "THIS MONEY IS CLASSIFIED AND NO REP
-- EARNS ON IT". Every word a person can choose pays somebody. The owner's
-- ruling cannot be written down, which is why his first attempt to apply it was
-- refused by this very constraint.
--
-- THE CLASS, stated so nobody re-derives it: this is the same shape as the
-- clawback defect recorded in `commcalc/clawback.py` -- there, the engine TESTED
-- for a category (`Chargeback`) that the table has never been able to hold, so
-- the bucket was always $0. Here it is the mirror image: the owner has a
-- meaning the table cannot hold, so the money stays unclassified and the Gross
-- Profit report counts it as margin.
--     *A VOCABULARY THE OWNER CANNOT SPELL IS A RULING HE CANNOT MAKE.*
--
-- WHAT THIS CHANGES, and what it deliberately does not:
--   · A tenant may now declare a payment type as `Spiff`.
--   · NO REP IS CREDITED on it. `calculator.py`'s per-category chain reads only
--     the four names above, so `Spiff` falls through with no code change --
--     which is the owner's ruling exactly, and is why no code ships with this.
--   · The Gross Profit report places `Spiff` money in its COMMISSION column
--     (measured: `carrier_dollar_class.gp_column_of_declared_category('Spiff')`
--     -> `comm`), so the money stops inflating profit as unclassified revenue.
--   · `pay_data_quality` will report `Spiff` dollars under `unhandled_category`
--     -- "categorised but still goes nowhere". That is TRUE and, under this
--     ruling, INTENDED; but the report cannot yet tell "no bucket by mistake"
--     from "no rep by design". Surfaced, not coded around.
--   · No tenant's existing rows change. No money moves on any tenant by this
--     file alone: it widens what may be declared, and declares nothing.
--
-- IDEMPOTENT: re-running is a no-op. ADDITIVE: the four existing words stay.
-- No relation is created, so no new grant is required.
--
-- REVERT (only safe while no row uses the new word; the delete makes it so):
--   delete from commcalc.payment_categories where category = 'Spiff';
--   alter table commcalc.payment_categories
--     drop constraint if exists payment_categories_category_check;
--   alter table commcalc.payment_categories
--     add constraint payment_categories_category_check
--     check (category in ('Commission','Re-imbursement','MDF','Chargeback'));

do $$
begin
  alter table commcalc.payment_categories
    drop constraint if exists payment_categories_category_check;

  alter table commcalc.payment_categories
    add constraint payment_categories_category_check
    check (category in ('Commission','Re-imbursement','MDF','Chargeback','Spiff'));
exception when others then
  raise notice 'Skipped 1154 (payment_categories category check): %', sqlerrm;
end $$;
