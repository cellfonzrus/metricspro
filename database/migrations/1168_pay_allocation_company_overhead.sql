-- 1168_pay_allocation_company_overhead.sql — WHERE A SALARY BELONGS IS A DECLARATION
-- (OWNER DIRECTIVE 2026-12-17, index §STOREOPS-22)
--
-- ── WHY ────────────────────────────────────────────────────────────────────────────────────────
-- Asked where a market manager's $8,000 a month should land instead of the single store that was
-- carrying all of it, the owner chose, on a decision card: "Company overhead, no store".
--
-- THE CLASS, NOT THE INSTANCE. The instance is one person on one store. The class is that "does
-- this person's pay belong to a store at all?" had NO home: `payroll_salary.allocate_across_stores`
-- could only infer it from INPUTS — an assignment, hours worked, a home-store pin — so the answer
-- moved whenever an input did. MEASURED on production, read-only, 2026-12-17, the same salary in
-- two consecutive months:
--   · November  all $7,912.09 on one store, which logged NONE of his hours (the home-store rung).
--   · October   split $6,043.00 / $2,132.83 over two other stores, off 23 SCHEDULED hours.
-- Twenty-three hours moved a whole salary between stores, and no screen said which rule had
-- answered. A declaration cannot be inferred from a schedule.
--
-- WHY A COLUMN AND NOT A BLANK HOME STORE. Clearing `home_store` would land the pay in the same
-- company bucket today — and it says the OPPOSITE thing to
-- `overhead_allocation.classify_employee`, whose structural test reads "salaried AND no home store"
-- as *spread this person over the stores*. One word, read in one place, so the two cannot disagree.
--
-- WHAT SHIPS HERE (additive; nothing is backfilled; no existing row's meaning changes):
--   1. storeops.employees.pay_allocation — the per-employee declaration. NULL on every existing
--      row, and NULL means "the platform's own ladder", which is exactly today's behaviour. No
--      employee's pay moves when this runs; a figure only changes once somebody declares a row.
--
-- MONEY-TOUCHING: yes, by design, and ONLY for a row somebody declares after it runs.
--
-- ── REVERT ─────────────────────────────────────────────────────────────────────────────────────
--   1. alter table storeops.employees drop column if exists pay_allocation;
--      (Every row reverts to the ladder: assignment, else hours, else home store.)

alter table storeops.employees add column if not exists pay_allocation text;

comment on column storeops.employees.pay_allocation is
  'OWNER DIRECTIVE 2026-12-17 (index §STOREOPS-22). Where this person''s pay belongs: '
  '''stores'' = the platform''s ladder (assigned stores, else stores worked, else home store); '
  '''company'' = no store carries it — it stays on the wages line and the books carry it '
  'company-wide. NULL = the ladder, i.e. exactly what every row did before this migration. '
  'Read ONLY through app/modules/storeops/payroll_salary.allocation_is_company; written ONLY by '
  'PATCH /storeops/employees/{employee_id}/pay-allocation, which logs every change to '
  'storeops.payroll_change_log with entry_point = ''pay_allocation_change''.';

-- A DECLARATION THIS PLATFORM CANNOT READ IS WORSE THAN NO DECLARATION: at the pay path an unknown
-- word is indistinguishable from an absent one, so the person who typed it would never learn that
-- their instruction had not been followed. The API refuses an unknown word; the database refuses it
-- too, because the API is not the only thing that can write a row.
do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'employees_pay_allocation_check') then
    alter table storeops.employees
      add constraint employees_pay_allocation_check
      check (pay_allocation is null or pay_allocation in ('stores', 'company'));
  end if;
end $$;

-- A MIGRATION GRANTS WHAT IT CREATES (house convention). The table already exists and is already
-- granted; a new COLUMN on it inherits the table grant, so there is nothing to grant here. Stated
-- rather than omitted, so the next reader does not have to re-derive it:
--   grant select, insert, update, delete on storeops.employees to service_role;  -- already held
