-- 1187  RAW MR RETENTION — the carrier's per-location retention file, landed as DATA.
--
-- OWNER DIRECTIVE 2027-01-01: "a report linking the 7mr and 4 Mr for each of the previous quarters
-- as defined in the manual to asses the projected commision for a given month".
--
-- WHAT THIS IS AND WHY IT HAS TO EXIST. The bracket rule (migs 1184/1185) measures how many of a
-- month's activations kept paying. MEASURED 2027-01-01 against production, read-only: no feed in
-- this platform can answer that for the MA-fed tenants. The residual feed mints a fresh reference
-- every month and names no subscriber (55,079 rows, 55,079 distinct order numbers, none repeating
-- across months, none matching an activation order), and the cash feed carries no MDN, SIM, IMEI or
-- subscriber column at all. The carrier states the ratio itself, in a file it sends per account per
-- activation month. THAT FILE IS THE ONLY RECORD, so it is landed rather than re-derived.
--
-- NO SECOND INGEST PATH. This is a landing table for the EXISTING mapped upload
-- (`POST /commcalc/upload-mapped`, report_key -> `column_mapping.TABLE_MAP`), not a new route: the
-- tenant declares its own column names as `commcalc.column_mapping` rows exactly as for every other
-- feed. Registered in `data_lineage_registry` and mig 925's seed in the same change.
--
-- ★ THE SHARES ARE SHARES, AND THAT IS THE DEFECT THIS TABLE'S SHAPE EXISTS TO NAME.
-- The carrier gives a PERCENTAGE per replenishment depth, rounded to four decimals; the contract's
-- rule is a COUNT of customer accounts. 48 activations x 0.7083 = 33.9984, where the true count is
-- 34. Truncating instead of rounding reported a live location as "cannot be reached in time"
-- against a gap of four lines it actually held. So each share is stored AS THE CARRIER SENT IT,
-- as fractions, and exactly one function turns a share into a count
-- (`commcalc/mr_retention_feed.count_at`) — never this table, never a view, never a caller.
--
-- ★ AN ABSENT DEPTH IS NOT A ZERO. A month whose seventh replenishment has not happened yet has no
-- 7MR figure, and that is not a month of zero retention — it is a month that has not got there. The
-- share columns are therefore NULLABLE and NULL means exactly that. Reading a maturity NULL as 0.0
-- is the trap that twice made this account's newest cohorts look like churn.
--
-- ★ WHY A COLUMN PER DEPTH RATHER THAN ONE jsonb, stated because the first draft of this file said
-- the opposite. The existing mapped upload maps a declared HEADER to a declared FIELD; a jsonb would
-- have required teaching that shared ingest a fold it performs for no other feed, and changing the
-- path every feed in the platform lands through, to suit one of them, is a bigger risk than a wide
-- table. A carrier reporting an unusual depth needs one additive column and one registry line — not
-- a new ingest. The first draft's jsonb argument was also simply wrong: it claimed a column "would
-- have to store something", and a NULL column stores nothing.
--
-- Idempotent and additive. Seeds nothing, books nothing, moves no money.
--
-- REVERT: drop table commcalc.raw_mr_retention;

create table if not exists commcalc.raw_mr_retention (
  id                 uuid primary key default gen_random_uuid(),
  org_id             uuid not null,
  carrier_id         uuid,
  -- The carrier's own id for the selling location. It is the key its file arrives under and the key
  -- the cash feed already uses, so the two join without a second mapping.
  account_id         text not null,
  location_label     text,
  activation_year    integer not null,
  activation_month   integer not null,
  -- Already a COUNT in the file. Never multiplied by anything.
  total_activations  integer not null default 0,
  -- The share of that month's activations still paying at each replenishment depth, AS FRACTIONS
  -- (0.7083, never 70.83). NULL means the month has not reached that depth yet — never zero.
  mr_02              numeric,
  mr_03              numeric,
  mr_04              numeric,
  mr_05              numeric,
  mr_06              numeric,
  mr_07              numeric,
  mr_08              numeric,
  mr_09              numeric,
  mr_10              numeric,
  mr_11              numeric,
  mr_12              numeric,
  port_in_share      numeric,
  -- Which file and which row this came from, so a figure on a screen can be traced to a line of a
  -- spreadsheet the owner can open. An unattributable number is one nobody can check.
  source_file        text,
  source_sheet       text,
  source_row         integer,
  statement_date     date,
  -- TEXT, not uuid, and the §CORE-79 lock is what caught it: the shared upload writer records the
  -- ROUTE a file arrived by -- 'manual', the FTP sweep, the email sweep -- and not a person. Declared
  -- uuid, this column forced that writer to put a word into a uuid column on every upload of this
  -- feed, which is exactly the class that lock exists to fail. Every sibling landing table declares
  -- it TEXT for the same reason, and the one table that really stores a person uses a separate
  -- `uploaded_by_auth_id uuid` (migration 1077) rather than overloading this one.
  uploaded_by        text,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now()
);

comment on table commcalc.raw_mr_retention is
  'The carrier''s own statement of how many of each month''s activations kept paying, per selling location. Landed as sent: the mr_NN columns hold FRACTIONS and NULL means "not reached yet", and exactly one function (commcalc/mr_retention_feed.count_at) turns a share into a count of accounts, because a share rounded two different ways once made a reachable location read as unreachable.';

comment on column commcalc.raw_mr_retention.mr_07 is
  'Share of that month''s activations still paying at seven replenishments, as a FRACTION (0.7083, never 70.83). NULL means the month has not reached the seventh yet — NOT a measured zero; reading a maturity NULL as churn is the trap this nullability exists to prevent. Turn a share into a count ONLY through commcalc/mr_retention_feed.count_at: 48 x 0.7083 = 33.9984 and the count is 34, and truncating it once made a reachable location read as unreachable.';

comment on column commcalc.raw_mr_retention.total_activations is
  'The month''s activation count, as the file states it. Already a count — never multiplied by a share.';

-- One row per org x location x activation month, per carrier. `nulls not distinct` so a feed that
-- names no carrier still collides with itself on re-upload instead of doubling the denominator.
create unique index if not exists raw_mr_retention_key
  on commcalc.raw_mr_retention (org_id, carrier_id, account_id, activation_year, activation_month)
  nulls not distinct;

create index if not exists raw_mr_retention_window
  on commcalc.raw_mr_retention (org_id, activation_year, activation_month);

grant select, insert, update, delete on commcalc.raw_mr_retention to service_role;
