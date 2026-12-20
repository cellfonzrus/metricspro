-- ============================================================================================
-- 1176 — THE CLOSING MAY READ THIS PLATFORM'S OWN REGISTER (index §POS-27)
-- ============================================================================================
-- OWNER ASK 2026-12-19: *"for any other tenant who is unning as the promary pos the closing report
-- should be reconsiled with the pos sales and a proper x report and a z report be generated with
-- tender couns etc as a regular pos system does"*.
--
-- THE CLASS. `storeops.tenants.closing_tender_basis` declares where a store-day's tender split comes
-- from, and its CHECK allowed exactly three values — `x_report`, `invoice`, `x_report_else_invoice`.
-- Every one of them is A FILE SOMEBODY UPLOADS, and the house default is `x_report`. So a tenant
-- running this platform as its primary till had no value to declare: its closing reconciled against
-- an X-report that would never arrive and answered `no_pos_data` for ever.
--
-- This migration widens that CHECK by one value, `pos`, meaning "the register itself is the source".
-- It adds no column, no table, no index and no row. It changes NO existing tenant: the default does
-- not move, and the three values already allowed keep their meaning exactly.
--
-- MEASURED 2026-12-19 before writing it: four tenant rows, of which ONE declares a basis
-- (`f4f1c16e-…` = `invoice`) and three are NULL (the house default). No row holds `pos`, so nothing
-- is being legalised after the fact.
--
-- The backend degrades honestly WITHOUT this file: `closing.router.put_tender_basis` catches the
-- 23514 and answers "migration 1176 widens the allowed bases and has not been applied" instead of a
-- constraint name. Reading is unaffected — `tender_basis_from_row` only has to recognise the value,
-- and no row can hold it until this runs.
--
-- IDEMPOTENT: the constraint is dropped by name if present and recreated.
-- ADDITIVE: strictly widening. No data is read, written, moved or deleted.
--
-- REVERT:
--   alter table storeops.tenants drop constraint if exists tenants_closing_tender_basis_check;
--   alter table storeops.tenants add constraint tenants_closing_tender_basis_check
--     check (closing_tender_basis is null or closing_tender_basis = any
--            (array['x_report'::text, 'invoice'::text, 'x_report_else_invoice'::text]));
--   -- Reverting while a tenant holds 'pos' would fail. Set such a tenant back to NULL first:
--   --   update storeops.tenants set closing_tender_basis = null where closing_tender_basis = 'pos';
-- ============================================================================================

alter table storeops.tenants
  drop constraint if exists tenants_closing_tender_basis_check;

alter table storeops.tenants
  add constraint tenants_closing_tender_basis_check
  check (
    closing_tender_basis is null
    or closing_tender_basis = any (array[
      'x_report'::text,
      'invoice'::text,
      'x_report_else_invoice'::text,
      -- NEW: this platform's own till. There is no upload behind it, which is the point.
      'pos'::text
    ])
  );

comment on column storeops.tenants.closing_tender_basis is
  'Where this company''s closing reads a store-day''s tender split: x_report / invoice / '
  'x_report_else_invoice (each an uploaded file) or pos (this platform''s own register, §POS-27). '
  'NULL = the house default, x_report.';

-- The backend reaches every relation through PostgREST; storeops.tenants is already granted, and no
-- relation is created here, so there is nothing new to grant.
