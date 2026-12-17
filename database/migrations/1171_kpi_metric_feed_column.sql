-- 1171 — A KPI CAN NAME THE COLUMN OF THE PULLED REPORT THAT FILLS IT (index §COMMCALC-136)
--
-- OWNER DIRECTIVE 2026-12-17: "if the system pull the trade in report then it shoudl ask teh user to
-- map the new kpi added to data being pulled for the kpi so it is easy and we dont land in to the
-- manual issue".
--
-- WHY. Which column fills a KPI lived only in code (commcalc/kpi_failing.py's REP_DLAR_COLUMNS and
-- STORE_KPI_COLUMNS), so a tenant could declare a metric on KPI Definitions and had no way to say
-- what feeds it. MEASURED, house org, 2026-12-17 16:42:35Z: a Trade-Ins KPI was declared as
-- `trade_in` (the screen normalises a typed name to snake_case) while the house map spells the same
-- metric `tradein`. The declaration matched no column, every rep resolved no_data, and because
-- no_data is excluded from the met-count rather than failing, the category looked like a working KPI
-- while nothing could ever fill it. This column makes the spelling irrelevant: the tenant names the
-- COLUMN, and `dlar_metric_catalog.effective_column_maps` layers it over the house maps.
--
-- RULE TWO: per-org config, never per-tenant code. NULL (every row today) = the house map decides,
-- byte-identical to before. A column this feed does not carry is reported as ignored, never obeyed.
--
-- ADDITIVE and IDEMPOTENT. No grant is needed: `commcalc.carrier_kpi_metric` already exists and is
-- already granted to service_role (migration 060).
--
-- REVERT: alter table commcalc.carrier_kpi_metric drop column if exists feed_column;

alter table commcalc.carrier_kpi_metric
  add column if not exists feed_column text;

comment on column commcalc.carrier_kpi_metric.feed_column is
  'The commcalc.raw_dlar_rep or raw_dlar_store column that fills this KPI for this org. NULL = the '
  'platform house map decides. Validated against dlar_metric_catalog.mappable_columns() on write; a '
  'column the feed does not carry is refused rather than stored (index §COMMCALC-136).';
