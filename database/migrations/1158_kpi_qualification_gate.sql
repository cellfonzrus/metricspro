-- 1158_kpi_qualification_gate.sql
-- ============================================================================
-- MetricsPro migration 1158 — the KPI QUALIFICATION GATE: the per-tenant
-- declaration of which KPIs a rep must reach to qualify for commission at all,
-- and the record of that verdict on the pay row (index §COMMCALC-120)
--
-- OWNER DIRECTIVE 2026-12-11, verbatim: *"a new performance structure will be
-- created which will ale selected kpis to be achieved at a certain level to even
-- qualify to get paid the commission , and once they qualify they will get their
-- 50% 75% or 100% - this is applicable to Cellfonz r us as kpi but the gate to
-- qualify will apply to all as an option if any tenant wants to use it"*.
--
-- WHAT THIS IS. Four columns on `commcalc.payout_config` — the table that
-- already holds every rate, spiff and tier threshold, per org and per period —
-- and three on `commcalc.rep_commissions`, which records what a rep was paid.
-- Nothing here names a tenant, a carrier or a KPI: the gate names KPIs by the
-- tenant's OWN metric keys (`commcalc.carrier_kpi_metric`, or the built-in set
-- for a tenant that has declared none), which is RULE TWO — config, never code.
--
-- IT IS INERT UNTIL A TENANT DECLARES IT. `kpi_gate_enabled` defaults FALSE, so
-- every existing row keeps every existing payout: the engine's `kpi_gate.policy`
-- reads a missing or false flag as "the gate does not apply" and returns the
-- tier the ladder already produced. A month EARLIER than the first declaration
-- is never gated either — the gate is read off the row that GOVERNS the month
-- (`boost_terms.config_in_force`, §COMMCALC-109), which only ever carries a
-- declaration FORWARD.
--
-- MONEY-TOUCHING, SO IT IS NOT APPLIED BY AN AGENT. This file is surfaced for
-- the owner to run, per the house rule. Applying it changes no payout on its
-- own; it only makes the declaration storable and the verdict recordable.
--
-- THE SHAPE OF `kpi_gate_metrics`, stated here because the editor and the engine
-- both read it:
--
--     [{"metric_key": "atu",          "op": "gte", "threshold": 60},
--      {"metric_key": "trade_in",     "op": "gte", "threshold": 5},
--      {"metric_key": "unlock_health"}]
--
--   · `metric_key` is one of the tenant's own scored metrics. One it does not
--     score on is an UNFINISHED declaration: it is named back on the surface and
--     pays in full. It never silently passes and never silently withholds.
--   · `op` is the same operator set as the management-incentive qualifier gate
--     (`lt lte gt gte eq`), defaulting to `gte` — "reach this level".
--   · `threshold` is optional: with none, the qualifier means "clear this KPI's
--     own target for the month", resolved from the target columns on this same
--     row. The gate never stores a second copy of a target.
--
-- REVERT:
--   alter table commcalc.payout_config
--     drop column if exists kpi_gate_enabled,
--     drop column if exists kpi_gate_metrics,
--     drop column if exists kpi_gate_unmeasured,
--     drop column if exists kpi_gate_floor_pct;
--   alter table commcalc.rep_commissions
--     drop column if exists kpi_gate_qualified,
--     drop column if exists kpi_gate_multiplier,
--     drop column if exists kpi_gate_detail;
-- ============================================================================

-- ── THE DECLARATION ─────────────────────────────────────────────────────────
alter table commcalc.payout_config
  add column if not exists kpi_gate_enabled    boolean not null default false,
  add column if not exists kpi_gate_metrics    jsonb,
  add column if not exists kpi_gate_unmeasured text,
  add column if not exists kpi_gate_floor_pct  numeric(6,4);

comment on column commcalc.payout_config.kpi_gate_enabled is
  'Does this org gate commission on KPI qualification for this period? FALSE (the default, and every '
  'row before migration 1158) means the gate does not apply and the tier ladder decides pay exactly '
  'as before. Carried forward to later months by boost_terms.config_in_force.';
comment on column commcalc.payout_config.kpi_gate_metrics is
  'The qualifiers: [{metric_key, op?, threshold?, label?}]. metric_key is one of THIS org''s own '
  'scored KPIs; op defaults to gte; threshold omitted means "clear that KPI''s own target for the '
  'month". Read only through commcalc/kpi_gate.policy — no caller parses this column itself.';
comment on column commcalc.payout_config.kpi_gate_unmeasured is
  'What an unmeasured qualifier means: ''block'' (the default and the house posture everywhere else — '
  'a gate that cannot be verified fails CLOSED) or ''skip'' (an unmeasured qualifier is nothing to '
  'fail). Either way the metric is reported as not measured, never as a zero the rep failed.';
comment on column commcalc.payout_config.kpi_gate_floor_pct is
  'The multiplier a rep who does NOT qualify is paid at. NULL means the house default 0.0 — the plain '
  'reading of OWNER DIRECTIVE 2026-12-11 ("to even qualify to get paid the commission"). A tenant that '
  'wants the gate to block only the upper tiers declares 0.5000 here. Never pays above the tier the '
  'ladder already gave the rep.';

-- ── THE VERDICT, ON THE ROW THAT RECORDS THE PAY ────────────────────────────
alter table commcalc.rep_commissions
  add column if not exists kpi_gate_qualified  boolean,
  add column if not exists kpi_gate_multiplier numeric(6,4),
  add column if not exists kpi_gate_detail     jsonb;

comment on column commcalc.rep_commissions.kpi_gate_qualified is
  'Did this rep clear the qualification gate? NULL = the gate did not apply to them (no declaration) '
  'OR the declaration was unfinished, in which case nothing was withheld and kpi_gate_detail.incomplete '
  'is true. Written by commcalc/kpi_gate.stamp; nobody else writes it.';
comment on column commcalc.rep_commissions.kpi_gate_multiplier is
  'The multiplier the gate applied: 1.0000 when the rep qualified (or the declaration was unfinished), '
  'else the declared floor. tier already carries the gated multiplier, so total_payout = subtotal x '
  'tier still holds; this column says how much of that was the GATE''s doing.';
comment on column commcalc.rep_commissions.kpi_gate_detail is
  'The why-trail: {qualified, incomplete, reason, floor, unmeasured_posture, failed[], unmeasured[], '
  'metrics[{metric_key,label,op,threshold,threshold_source,value,measured,passed}]}. The one place a '
  'surface reads the gate''s reasoning from, so no screen composes its own wording. A rep is entitled '
  'to read it: it is why their month paid what it paid.';

-- (No grant line: both tables exist since migration 002/006 and their
-- service_role grants are already in force. The house rule's grant requirement
-- is for a migration that CREATES a relation.)

-- ── CHECK IT WORKED ─────────────────────────────────────────────────────────
-- Run this afterwards. Seven rows, and every existing payout row still reads
-- NULL for the three verdict columns (the gate has been declared nowhere).
select table_name, column_name, data_type, column_default
from information_schema.columns
where table_schema = 'commcalc'
  and (   (table_name = 'payout_config'
           and column_name in ('kpi_gate_enabled', 'kpi_gate_metrics',
                               'kpi_gate_unmeasured', 'kpi_gate_floor_pct'))
       or (table_name = 'rep_commissions'
           and column_name in ('kpi_gate_qualified', 'kpi_gate_multiplier',
                               'kpi_gate_detail')))
order by table_name, column_name;
