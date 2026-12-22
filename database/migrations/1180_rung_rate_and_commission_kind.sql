-- 1180_rung_rate_and_commission_kind.sql — A LADDER DECLARES A RATE PER RUNG, AND SAYS WHICH RUNGS
-- THE CARRIER IS OBLIGED TO PAY. Index §COMMCALC-141.
--
-- OWNER ASK 2026-12-22: *"Start building the expected commissions so we are ready with the commision
-- when they come in"*, after the Total Wireless Exclusive Retailer Manual effective 11/20/2026 was
-- read against the live feed.
--
-- ── WHY THIS IS COLUMNS ON AN EXISTING TABLE AND NOT A NEW ONE ────────────────────────────────
-- The duplicate check is a build gate (owner directive 2026-09-02). `commcalc.carrier_expected_comp`
-- (migration 1165) is ALREADY the one home for "what should the carrier pay us", keyed per org x
-- carrier x product x component x plan category x effective date, and migration 1174 already added
-- where a ladder starts, which day it pays on and how to gross up its price basis. What it still
-- could not say is what each RUNG of that ladder is worth and whether the carrier is obliged to pay
-- it. Those are properties of the same declaration, so they are columns of it. A second table would
-- have been a second answer to a question this one already asks.
--
-- ── THE CLASS THIS FIXES, NAMED AS A CLASS ────────────────────────────────────────────────────
-- Not "LuxeLink's row says 75% where the chart says 0%". The general fact that was wrong is that A
-- TRAILING COMMISSION LADDER HAD ONE RATE AND ONE PROMISE FOR ALL OF ITS RUNGS:
--
--   · ONE RATE. `duration_months` says how LONG a ladder runs and `first_month` where it starts, so
--     the only ladder expressible was a FLAT one. Every real rate card steps — this manual pays 50%
--     at rung 1, 75% at rungs 2 and 3, and nothing after. A second row per rung would have COLLIDED
--     on the 1165 unique index and silently overwritten its sibling, which is why `rung` joins the
--     KEY and is not merely a column on the row.
--   · ONE PROMISE. Nothing could say whether a rung is money the carrier OWES or money it may stop
--     paying. Measured read-only on 2026-12-22 over the one tenant that has a ladder, 1 Nov to 18
--     Dec: 65,743.68 arrived under the carrier's own words `TBV MONTH 2/3 New Activation Commission`
--     and 70,955.74 under `TBV MONTH 4/5/6 New Activation SPF` — 51.9% of the trailing ladder is
--     special incentive funding, which that manual lets the carrier withdraw on FIVE DAYS' written
--     notice. A forecast that sums the two reports withdrawable money as owed.
--
-- ── NOTHING MOVES WHEN THIS RUNS ──────────────────────────────────────────────────────────────
-- Every column is nullable with no default. `rung` NULL means ANY rung — exactly as carrier_id,
-- product_key and plan_category already mean it — so every row stored today answers every rung with
-- the same float it answers now, which `backend/harness_rung_rate_and_kind.py` §B measures cell by
-- cell over the live house rate card and the live LuxeLink row rather than asserting it. An absent
-- `commission_kind` resolves to UNSTATED, a third state that is reported on its own: reading silence
-- as "contractual" would manufacture the very promise this exists to stop (absence is never a
-- declaration, §STOREOPS-22).
--
-- ⚠ MONEY: this DECLARES. It computes nothing, books nothing and pays nobody. The projection it
-- feeds is a FORECAST shown beside the measured calendar and is never netted into it. No rung rate
-- and no kind is seeded by this file — the rates in the manual are the owner's to enter, because a
-- rate card is a contract and the platform will not type one on a tenant's behalf.
--
-- REVERT:
--   drop index if exists commcalc.carrier_expected_comp_key;
--   create unique index carrier_expected_comp_key
--     on commcalc.carrier_expected_comp
--        (org_id, carrier_id, product_key, component_key, plan_category, effective_date)
--     nulls not distinct;
--   alter table commcalc.carrier_expected_comp
--     drop column if exists rung,
--     drop column if exists commission_kind,
--     drop column if exists spf_notice_days,
--     drop column if exists spf_ends_on;

begin;

alter table commcalc.carrier_expected_comp
  -- WHICH RUNG THIS RATE IS FOR. NULL = any rung inside the row's window, which is what every row
  -- stored before this migration means and why none of them move. Counted from 1 because rung 1 is
  -- the month of the activation itself; a rung below 1 names no month.
  add column if not exists rung integer,
  -- WHETHER THE CARRIER IS OBLIGED TO PAY IT. 'contractual' = the agreement obliges it; 'spf' =
  -- special incentive funding, withdrawable on notice. NULL = nobody has said, which is reported as
  -- UNSTATED and never read as either.
  add column if not exists commission_kind text,
  -- WHAT IT TAKES TO WITHDRAW AN SPF: the notice the carrier's own agreement requires, in days. A
  -- figure a reader can act on — five days is a different exposure from ninety.
  add column if not exists spf_notice_days integer,
  -- WHEN AN SPF IS STATED TO END, where the carrier has named a date. NULL does NOT mean "never
  -- ends": it means no end date is stated, and the notice period still applies. Those are different
  -- facts and the surface says which one it has.
  add column if not exists spf_ends_on date;

alter table commcalc.carrier_expected_comp
  drop constraint if exists carrier_expected_comp_rung_ck;
alter table commcalc.carrier_expected_comp
  add constraint carrier_expected_comp_rung_ck
    check (rung is null or rung >= 1);

-- THE VOCABULARY THE DATABASE ACCEPTS IS THE VOCABULARY THE MODULE SPELLS
-- (commcalc/carrier_expected_comp.py: KIND_CONTRACTUAL / KIND_SPF). A kind the resolver cannot read
-- must not be storable, and a kind the owner must be able to state must not be refused — the mirror
-- of §69.7, where a CHECK that was narrower than the ruling made the ruling unsayable.
alter table commcalc.carrier_expected_comp
  drop constraint if exists carrier_expected_comp_kind_ck;
alter table commcalc.carrier_expected_comp
  add constraint carrier_expected_comp_kind_ck
    check (commission_kind is null or commission_kind in ('contractual', 'spf'));

-- An SPF fact on a rate that is not an SPF is a contradiction, not extra detail.
alter table commcalc.carrier_expected_comp
  drop constraint if exists carrier_expected_comp_spf_facts_ck;
alter table commcalc.carrier_expected_comp
  add constraint carrier_expected_comp_spf_facts_ck
    check (commission_kind = 'spf'
           or (spf_notice_days is null and spf_ends_on is null));

-- ── THE KEY GAINS THE RUNG ────────────────────────────────────────────────────────────────────
-- Without this, two rungs of one component collide and the second overwrites the first in silence.
-- NULLS NOT DISTINCT so that "any rung" stays ONE row rather than an unbounded family of identical
-- ones — the same reason migration 1165 chose it for the other three optional dimensions.
drop index if exists commcalc.carrier_expected_comp_key;
create unique index if not exists carrier_expected_comp_key
  on commcalc.carrier_expected_comp
     (org_id, carrier_id, product_key, component_key, plan_category, rung, effective_date)
  nulls not distinct;

-- The lookup index gains the rung too: a stepped ladder asks this table once per rung, so a forecast
-- over a six-rung ladder is six reads and they should each land on an index.
create index if not exists cec_rung_lookup
  on commcalc.carrier_expected_comp (org_id, carrier_id, component_key, rung, effective_date desc);

-- A MIGRATION GRANTS WHAT IT TOUCHES. The table already exists, so this re-states the grant rather
-- than creating it — harmless, and it keeps the file self-contained if the 1165 grant was ever lost.
grant select, insert, update, delete on commcalc.carrier_expected_comp to service_role;

comment on column commcalc.carrier_expected_comp.rung is
  'WHICH RUNG of the ladder this rate prices. NULL = any rung inside the row''s window, which is what
   every row stored before migration 1180 means — that is why adding this dimension moves no figure.
   A rung-specific row is PREFERRED over a window row that ties with it on effective_date, because a
   rate card that bothered to step at a rung means that step. Counted from 1: rung 1 is the calendar
   month of the activation itself, as every chart in this family numbers it.';

comment on column commcalc.carrier_expected_comp.commission_kind is
  'WHETHER THE CARRIER IS OBLIGED TO PAY THIS RATE. ''contractual'' = the agreement obliges it;
   ''spf'' = special incentive funding, which the carrier may withdraw on the notice its agreement
   states. NULL is a THIRD state, not a default: nobody has said either way, and the reader reports it
   apart from both rather than counting it as owed. Reading silence as contractual would manufacture
   a promise — the money at stake on the one tenant measured is 51.9% of its trailing ladder.';

commit;
