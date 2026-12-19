-- 1174_projected_receipt_schedule.sql — THE FOUR FACTS a trailing commission ladder needs before a
-- future receipt can be put on a calendar, added to the declaration home that already holds the rate
-- (commcalc.carrier_expected_comp, migration 1165). Index §PAYABLES-04.
--
-- OWNER ASK 2026-12-19: *"i need to know the date of expected commision when we will get paid based
-- on the activation date and also with a date range report what amount im getting paid on a certain
-- days for teh date range selected"*.
--
-- WHY THIS IS FOUR COLUMNS AND NOT A NEW TABLE (the duplicate check is a build gate, owner directive
-- 2026-09-02). `carrier_expected_comp` is already THE one home for "what should the carrier pay us",
-- keyed per org x carrier x product x component x plan category x effective date, and it already
-- carries `duration_months` — which migration 1165's own notes record as declared and read by
-- nobody. A ladder's last rung IS `duration_months`; a second table would have been a second answer
-- to a question this one already asks. What it could not yet say is where the ladder STARTS, which
-- DAY of a month the carrier pays on, and whether the price its rate multiplies is the price the
-- subscriber is billed. Those are properties of the same declaration, so they are columns of it.
--
-- NOTHING MOVES WHEN THIS RUNS. All four columns are nullable with no default, the table holds ZERO
-- rows on every tenant as of 2026-12-19, and the one reader
-- (`backend/app/modules/payables/projected_receipts.py`) refuses to project at all unless every
-- field a projection needs is present. Absence is never a declaration (§STOREOPS-22): a ladder
-- missing any one of these is not a partial ladder to be completed with assumptions, it is no
-- ladder, and the report says so in words instead of printing a figure.
--
-- MONEY POSTURE: this declares. It computes nothing, books nothing and pays nobody. The projection
-- it feeds is a FORECAST shown beside the measured calendar and is never netted into it silently.
--
-- REVERT:
--   alter table commcalc.carrier_expected_comp
--     drop column if exists first_month,
--     drop column if exists payout_day_convention,
--     drop column if exists payout_fixed_day,
--     drop column if exists mrc_gross_up;
--   (The seeded rows at the foot of this file are deleted by the second REVERT note beside them.)

begin;

alter table commcalc.carrier_expected_comp
  -- WHERE THE LADDER STARTS. A first-month commission is rung 1; a trailing residual that begins
  -- only once the first month has been paid some other way is rung 2. The component knows which it
  -- is and nothing else can infer it: a 6-month duration says how LONG, never from WHEN.
  add column if not exists first_month integer,
  -- WHICH DAY OF ITS MONTH a rung is expected on. Measured live over 23,925 rung-bearing payment
  -- rows on the one tenant that has them: every rung settles about 1.4 days after it posts and
  -- posting is spread across ALL 31 days of its month, median day 13 to 14 — there is no payout day
  -- to discover. So the day a projection prints is a CONVENTION, three of which are defensible, and
  -- which one applies is the carrier's to state. Spellings are the reader module's own constants:
  -- 'anniversary' (the subscriber's billing day), 'month_end', 'fixed_day'.
  add column if not exists payout_day_convention text,
  -- The day itself, for 'fixed_day' only. Clamped to a short month by the reader, never rolled into
  -- the next one: rolling would move the money a whole rung up a ladder whose rungs are months.
  add column if not exists payout_fixed_day integer,
  -- WHAT SHARE OF THE LIST PRICE the feed's own MRC column represents, when it is not the list price
  -- itself. A rate is declared against the price the subscriber is billed, because that is the number
  -- the contract is written in; a statement may state something lower because the carrier has already
  -- taken its own cut. Applying a list rate to a net figure is wrong by exactly that cut, in silence.
  -- 0.915 means "the column holds 91.5% of list". NULL with a net-basis feed means the rate CANNOT be
  -- applied and the surface says so, rather than quietly under-projecting.
  add column if not exists mrc_gross_up numeric;

-- The conventions are a closed set, so a typo is refused at the door rather than read as "no
-- convention" months later by a report nobody is watching.
do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'carrier_expected_comp_day_convention_chk') then
    alter table commcalc.carrier_expected_comp
      add constraint carrier_expected_comp_day_convention_chk
      check (payout_day_convention is null
             or payout_day_convention in ('anniversary', 'month_end', 'fixed_day'));
  end if;
  if not exists (select 1 from pg_constraint where conname = 'carrier_expected_comp_ladder_range_chk') then
    alter table commcalc.carrier_expected_comp
      add constraint carrier_expected_comp_ladder_range_chk
      check ((first_month is null or first_month >= 1)
             and (payout_fixed_day is null or payout_fixed_day between 1 and 31)
             and (mrc_gross_up is null or (mrc_gross_up > 0 and mrc_gross_up <= 1))
             and (first_month is null or duration_months is null or duration_months >= first_month));
  end if;
end $$;

comment on column commcalc.carrier_expected_comp.first_month is
  'First month-of-life rung this rate pays (1 = the activation month). NULL = not declared; the projection refuses.';
comment on column commcalc.carrier_expected_comp.payout_day_convention is
  'anniversary | month_end | fixed_day — which day of its month a rung is expected on. A convention, not a date the carrier stated.';
comment on column commcalc.carrier_expected_comp.mrc_gross_up is
  'Share of the subscriber list price that the feed MRC column holds (e.g. 0.915). NULL = the column is already list price.';

-- A migration grants what it creates. Nothing is created here, but the grant is restated so a
-- hand-run of this file on a database whose grant was lost still leaves the backend able to read it.
grant select, insert, update, delete on commcalc.carrier_expected_comp to service_role;

commit;

-- ─────────────────────────────────────────────────────────────────────────────────────────────────
-- THE DECLARATION ITSELF IS *NOT* SEEDED HERE, AND THAT IS DELIBERATE.
--
-- The owner stated one tenant's trailing ladder in words on 2026-12-09 — months 2 to 6 at 75% of the
-- plan's monthly price — and it would be easy to write that in as a seed. It is not written in,
-- because:
--   · a seeded rate is a declaration this platform made on a company's behalf, and the one place
--     this repository already does that (a commission plan's prose notes) went stale in silence and
--     kept claiming thresholds that had not been true for weeks (owner instruction 2026-12-09);
--   · it is one carrier's contract on one tenant, so seeding it is exactly the per-tenant behaviour
--     RULE TWO forbids in code and the house pattern keeps in config rows a person owns;
--   · and the figure interacts with `mrc_gross_up` above in a way the owner should see once, on a
--     screen, rather than inherit from a file.
--
-- The declaration is made on Carrier Expected Comp, or with the statement below after reading it.
-- REVERT for the statement: delete the row it inserts, by its (org_id, component_key, effective_date).
--
--   insert into commcalc.carrier_expected_comp
--     (org_id, carrier_id, product_key, component_key, plan_category, rate_type, value,
--      first_month, duration_months, payout_day_convention, mrc_gross_up, effective_date, notes)
--   values
--     ('<org-uuid>', '<carrier-uuid>', null, '<the statement word for trailing residual>', null,
--      'pct_mrc', 0.75, 2, 6, 'anniversary', 0.915, '<first activation date this applies from>',
--      'OWNER DIRECTIVE 2026-12-09: months 2-6 at 75% of the plan monthly price. mrc_gross_up 0.915 '
--      'because the statement column states the price net of the carrier bill-payment commission.');
