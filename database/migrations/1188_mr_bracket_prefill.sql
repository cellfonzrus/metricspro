-- 1188  PREFILL: the bracket rule and grid exactly as the governing manual states them.
--
-- OWNER DIRECTIVE 2027-01-01: "the bracket grid be shown on top of the page for thr user to
-- understand ... the grid could be customizable with admin rights, but prefill now with current
-- data ... use everything from thr manual to build a proper workflow nothing should be random".
--
-- ★ EVERY FIGURE HERE IS QUOTED, NOT DERIVED. The source is the Exclusive Retailer Manual effective
-- 2026-11-20, Schedule 1: Chart 1 for the size bands and the bracket thresholds, Chart 2 for the
-- month 1-3 ladder. Each insert names the chart it came from. Nothing in this file was computed,
-- inferred from a slide, or read off a spreadsheet of ours: a threshold is a contract term and a
-- figure nobody can point at in the agreement has no business being seeded as one.
--
-- ★ WHY A MIGRATION AND NOT THE EDITOR. The editor (index §COMMCALC-147) is how this is changed from
-- here on, and the owner asked for today's values to be there already rather than typed in twenty
-- times. So this is the one prefill, dated, and every row it writes is editable and withdrawable on
-- that screen afterwards.
--
-- ★ SCOPED TO THE ONE ORGANIZATION THIS CARRIER'S MANUAL GOVERNS, AND TO NO OTHER. The house
-- organization is NOT enrolled — owner ruling 2027-01-01: its carrier is implementing a different
-- rule set from 1 February 2027, not yet supplied. Both tables carry `effective_date`, so that rule
-- set lands as rows beside these ones rather than replacing them.
--
-- ★ NO RATE IS SEEDED. `rung_pct` is Chart 2 as the manual prints it, for the grid to DISPLAY and
-- for the planner to price a what-if against. What a payment is actually PRICED at stays on
-- commcalc.carrier_expected_comp, which gained the bracket dimension in migration 1186. Two homes
-- for one rate is the defect the house rules forbid, and this file does not open a second one.
--
-- NO MONEY MOVES. Declaring a threshold changes no payout and no figure on any live report: the
-- screens that read it are reads. What changes is that they stop saying "nothing is declared".
--
-- Idempotent: every insert is guarded by the unique key migrations 1184 and 1185 create, so running
-- this twice writes nothing the second time and overwrites nothing an admin has since edited.
--
-- REVERT:
--   delete from commcalc.mr_bracket_grid
--    where org_id = '854f6d7b-6590-4e4d-88ab-646f560d4f4c' and effective_date = date '2026-11-20';
--   delete from commcalc.mr_bracket_policy
--    where org_id = '854f6d7b-6590-4e4d-88ab-646f560d4f4c' and effective_date = date '2026-11-20';

-- ── the two window rules, in the order the manual falls back through them ─────────────────────────
--
-- Manual §1.26 / §1.27. The deeper ratio is tried first and the shallower one is the ALTERNATIVE
-- ("Alt: 4MR" in Chart 1) — reached only when the first window has too few activations. Chart 1's
-- own minimum is fifteen activations in the window. The 15-day offset is the manual's own worked
-- statement: a bracket earned over a quarter ending 31 December prices activations from 15 January,
-- which is `quarter_end + 15 days`.
insert into commcalc.mr_bracket_policy
  (org_id, carrier_id, metric_key, sort_order, replenishments_required, lookback_months,
   window_months, min_activations, apply_offset_days, counted_until, measured_at, effective_date,
   notes)
select '854f6d7b-6590-4e4d-88ab-646f560d4f4c'::uuid, null, v.metric_key, v.sort_order,
       v.replenishments, v.lookback, 3, 15, 15, 'quarter_end', 'location', date '2026-11-20',
       v.notes
  from (values
    ('7MR', 1, 7, 8, 'Manual Schedule 1 Chart 1 and §1.26. Seven full replenishments inclusive of '
                     'the activation, by the end of the quarter in which the metric is measured; '
                     'the window is the three months starting eight months before the quarter '
                     'commences.'),
    ('4MR', 2, 4, 5, 'Manual Schedule 1 Chart 1 ("Alt: 4MR") and §1.27. The ALTERNATIVE, reached '
                     'only when the deeper window has fewer than fifteen activations; the window is '
                     'the three months starting five months before the quarter commences.')
  ) as v(metric_key, sort_order, replenishments, lookback, notes)
 where not exists (
   select 1 from commcalc.mr_bracket_policy p
    where p.org_id = '854f6d7b-6590-4e4d-88ab-646f560d4f4c'::uuid
      and p.carrier_id is null
      and p.metric_key = v.metric_key
      and p.effective_date = date '2026-11-20');

-- ── the grid: four size bands x four brackets, plus New Dealer ────────────────────────────────────
--
-- Chart 1 states the thresholds once and they are the same in every size band; Chart 2 states the
-- month 1-3 ladder, which is also the same in every size band. The size bands differ in what the
-- store subsidy pays (Chart 5), which is not this table's business.
--
-- ★ THE FLOOR IS THE BOTTOM OF THE BAND, NOT ITS LABEL. Chart 1 prints ranges ("44%-56%"); only the
-- floor is stored, because a reading is matched by falling at or above a floor and storing both ends
-- would be two statements of one boundary. The bottom band's floor is 0, which is a DECLARED floor
-- and not an absence: every reading falls somewhere.
--
-- ★ THE CARRIER'S SLIDES NUMBER THESE BACKWARDS TO ITS OWN MANUAL. Nothing here is matched on a
-- label; the thresholds are what identify a band.
insert into commcalc.mr_bracket_grid
  (org_id, carrier_id, store_size_key, store_size_label, size_min_doors, size_max_doors,
   bracket, min_rate, rung_pct, effective_date, notes)
select '854f6d7b-6590-4e4d-88ab-646f560d4f4c'::uuid, null, s.size_key, s.size_label,
       s.min_doors, s.max_doors, b.bracket, b.min_rate::jsonb, b.rung_pct::jsonb,
       date '2026-11-20',
       'Manual Schedule 1, Chart 1 (thresholds and size band) and Chart 2 (months 1-3).'
  from (values
    ('size-1', 'Size 1', 1, 3),
    ('size-2', 'Size 2', 4, 6),
    ('size-3', 'Size 3', 7, 20),
    ('size-4', 'Size 4', 21, null::integer)
  ) as s(size_key, size_label, min_doors, max_doors)
 cross join (values
    -- Chart 1: 7MR 57%+, Alt 4MR 80%+        Chart 2: 50% / 75% / 75%
    ('Bracket 1',   '{"7MR": 0.57, "4MR": 0.80}', '{"1": 0.50, "2": 0.75, "3": 0.75}'),
    -- Chart 1: 7MR 44%-56%, Alt 4MR 69%-79%  Chart 2: 50% / 75% / 75%
    ('Bracket 2',   '{"7MR": 0.44, "4MR": 0.69}', '{"1": 0.50, "2": 0.75, "3": 0.75}'),
    -- Chart 1: 7MR 31%-43%, Alt 4MR 55%-68%  Chart 2: 50% / 70% / 70%
    ('Bracket 3',   '{"7MR": 0.31, "4MR": 0.55}', '{"1": 0.50, "2": 0.70, "3": 0.70}'),
    -- Chart 1: 7MR <31%, Alt 4MR <55%        Chart 2: 50% / 50% / 50%
    ('Bracket 4',   '{"7MR": 0.00, "4MR": 0.00}', '{"1": 0.50, "2": 0.50, "3": 0.50}')
  ) as b(bracket, min_rate, rung_pct)
 where not exists (
   select 1 from commcalc.mr_bracket_grid g
    where g.org_id = '854f6d7b-6590-4e4d-88ab-646f560d4f4c'::uuid
      and g.carrier_id is null
      and g.store_size_key = s.size_key
      and g.bracket = b.bracket
      and g.effective_date = date '2026-11-20');

-- ── New Dealer ───────────────────────────────────────────────────────────────────────────────────
--
-- Manual §1.27 and Chart 2's last row: a retailer that cannot be measured for EITHER window in the
-- quarter is a New Dealer. It is a band of the grid so that the screens can name it, and it carries
-- NO FLOOR ON PURPOSE — it is not reached by a reading clearing a threshold but by there being no
-- reading at all, which is why `mr_bracket` resolves it as the end of the fallback ORDER and never
-- as a band a rate falls in.
insert into commcalc.mr_bracket_grid
  (org_id, carrier_id, store_size_key, store_size_label, size_min_doors, size_max_doors,
   bracket, min_rate, rung_pct, effective_date, notes)
select '854f6d7b-6590-4e4d-88ab-646f560d4f4c'::uuid, null, s.size_key, s.size_label,
       s.min_doors, s.max_doors, 'New Dealer', '{}'::jsonb,
       '{"1": 0.50, "2": 0.75, "3": 0.75}'::jsonb, date '2026-11-20',
       'Manual §1.27 and Chart 2. Reached when NEITHER window can be measured, so it carries no '
       'threshold: it is the end of the fallback order, not a band a reading falls in.'
  from (values
    ('size-1', 'Size 1', 1, 3),
    ('size-2', 'Size 2', 4, 6),
    ('size-3', 'Size 3', 7, 20),
    ('size-4', 'Size 4', 21, null::integer)
  ) as s(size_key, size_label, min_doors, max_doors)
 where not exists (
   select 1 from commcalc.mr_bracket_grid g
    where g.org_id = '854f6d7b-6590-4e4d-88ab-646f560d4f4c'::uuid
      and g.carrier_id is null
      and g.store_size_key = s.size_key
      and g.bracket = 'New Dealer'
      and g.effective_date = date '2026-11-20');

grant select, insert, update, delete on commcalc.mr_bracket_policy to service_role;
grant select, insert, update, delete on commcalc.mr_bracket_grid to service_role;
