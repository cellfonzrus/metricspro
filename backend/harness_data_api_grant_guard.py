"""BUILD GATE — a relation the Data API must serve is GRANTED by the migration that creates it.

SUPABASE NOTICE, 2026-10-20 (forwarded by the owner): *"On October 30 … Supabase will stop
automatically granting Data API access to new tables in the 'public' schema for existing projects.
Your existing tables are not affected … Any table created in 'public' from that date onwards needs
an explicit GRANT before supabase-js, PostgREST, or GraphQL can reach it."*

WHY THIS IS A BUILD GATE HERE AND NOT A NOTE. This backend does not speak SQL to Postgres. Every
read and every write in `backend/app` goes through PostgREST — `app/core/database.py` builds one
supabase client per schema and the modules chain `.table(...)` on it. So a relation the Data API
cannot serve is not "invisible to the browser": it is invisible to the APPLICATION. The failure
arrives as `42501 permission denied for table <x>` from a route that worked on the author's branch
and dies the first time the migration is applied to a project created under the new default — a
preview branch, a `supabase db reset`, or a new tenant project.

THE CLASS, NOT THE INSTANCE. The instance Supabase names is `public`. The class is **a migration
that leaves a relation's reachability to a default set outside this repository.** Today 366 of the
501 tables this repo creates carry no grant of their own and are reachable only because
`ALTER DEFAULT PRIVILEGES` happens to be set for their schema in the live project — a fact that
lives in the Supabase dashboard, not in `database/migrations/`, and that Supabase is now in the
business of changing. A grant written beside the `create table` is that fact brought home: the
migration states what it needs instead of inheriting it.

WHICH ROLE. `service_role` ONLY. The browser never reads a table here: `@supabase/supabase-js` is
used for auth and realtime channels and nothing else (no `.from()` / `.rpc()` call site exists in
`frontend/src` or `mobile/src`), so every Data API read is the backend's service key. Copying
Supabase's example `grant select … to anon` into this repo would widen exposure, not fix anything,
and this gate deliberately does not ask for it.

WHAT THIS FAILS ON
  A  a migration newer than CUTOFF creates a relation with NO schema qualifier — it lands wherever
     `search_path` points, which on Supabase is `public`.
  B  a migration newer than CUTOFF creates `<schema>.<rel>` in a Data-API schema and the same file
     does not grant it to `service_role` AFTER the create — per relation, or
     `ON ALL TABLES IN SCHEMA <schema>`, which grants only the tables that exist when it runs and so
     is accepted only where it is positioned below the create it has to cover.
  C  DATA_API_SCHEMAS is not exactly the set of schemas the migrations create in. Declared, not
     derived: a brand-new schema has to be written down by a human, who then has to say whether the
     Data API serves it (index §CORE-10 — a guard that derives its own subjects cannot tell a clean
     set from a shrinking one).
  D  CUTOFF was raised. It is a RATCHET and may only go DOWN, as older migrations are given grants.
  E  a migration writes a CHECK constraint that CONTAINS A SUBQUERY. Postgres refuses it outright
     (`0A000 cannot use subquery in check constraint`), so the migration cannot run at all.

WHY E LIVES IN THIS FILE. The same class as A-D: a migration that CANNOT DO ITS JOB, merged green,
because nothing in CI ever asks Postgres to run the SQL in `database/migrations/`. The owner hit it
on 2026-11-27 pasting migration 1132, whose weekday CHECK was written as
`(SELECT bool_and(d BETWEEN 0 AND 6) FROM unnest(open_dows) AS d)` — correct-looking, legal-looking,
and rejected by the server. A whole file rolls back, so the cost is the owner's time and a second
round trip. The rule is narrow and exact rather than a SQL parser: a CHECK expression may never
contain a SELECT, in any migration, old or new (there is nothing to grandfather — a file that cannot
run was never applied). Written as a scalar expression instead: `col <@ ARRAY[...]`.

GRANDFATHERED, DELIBERATELY. Everything numbered <= CUTOFF keeps its current reachability: those
tables exist in the live project and the notice does not touch them. Backfilling 366 grants in one
change is a diff nobody can review, and would be a schema change to production for no live defect.
Measured on 2026-10-20: zero migrations in this repo create anything in `public` and zero create an
unqualified relation, so the gate starts GREEN and nothing in the backlog is at risk.

Stdlib only, no DB, no network:  python3 backend/harness_data_api_grant_guard.py
"""
from __future__ import annotations

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATIONS = os.path.join(HERE, "..", "database", "migrations")

# The highest migration number on origin/main when this gate shipped (2026-10-20). A migration
# numbered at or below this keeps whatever reachability it already has; a newer one must say.
CUTOFF = 1089
CUTOFF_CEILING = 1089   # check D: CUTOFF may only ever be LOWERED, never raised past this.

# Declared, not derived (check C). Every schema this repo creates relations in; all of them are
# served by the Data API — `app/core/database.py` reaches each one through PostgREST.
DATA_API_SCHEMAS = {"public", "core", "commcalc", "storeops", "pos", "notify", "assets"}

# The one role that must be able to reach a new relation: the backend's key. See WHICH ROLE above.
REQUIRED_ROLE = "service_role"

_CREATE = re.compile(
    r"\bcreate\s+(?:or\s+replace\s+)?(?:unlogged\s+)?(?:materialized\s+)?(?:table|view)\s+"
    r"(?:if\s+not\s+exists\s+)?([a-z_][a-z_0-9]*)\s*(\.\s*([a-z_][a-z_0-9]*))?",
    re.I,
)
_GRANT_ONE = re.compile(
    r"\bgrant\b[^;]*?\bon\s+(?:table\s+)?([a-z_][a-z_0-9]*)\s*\.\s*([a-z_][a-z_0-9]*)\b[^;]*?;",
    re.I | re.S,
)
_GRANT_ALL = re.compile(
    r"\bgrant\b[^;]*?\bon\s+all\s+tables\s+in\s+schema\s+([a-z_][a-z_0-9]*)\b[^;]*?;",
    re.I | re.S,
)

PASS = 0
FAIL = 0


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  ✗ {msg}")



def check_expressions(sql: str):
    """[(offset, expression)] for every `CHECK (...)` in this SQL, parens balanced.

    Scanning for the matching paren rather than regexing to the next `)` is the whole point: a real
    CHECK is full of nested calls, and a lazy match would read only `(open_dows IS NULL OR (`.
    """
    body = code(sql)
    out = []
    for m in re.finditer(r"\bcheck\s*\(", body, re.I):
        i = m.end() - 1
        depth = 0
        for j in range(i, len(body)):
            if body[j] == "(":
                depth += 1
            elif body[j] == ")":
                depth -= 1
                if depth == 0:
                    out.append((m.start(), body[i:j + 1]))
                    break
    return out


def _unquoted(expr: str) -> str:
    """The expression with single-quoted literals blanked. `field_type IN ('select','date')` is a
    legal CHECK whose VALUE happens to be the word select — the literals have to go before the
    keyword is looked for, or this gate fails a migration that has been applied since 2026."""
    return re.sub(r"'(?:[^']|'')*'", "''", expr)


def subquery_checks(files):
    """E — every CHECK constraint holding a SELECT. Postgres refuses each one, so the file is dead."""
    bad = []
    for name in sorted(files):
        for _off, expr in check_expressions(files[name]):
            if re.search(r"\bselect\b", _unquoted(expr), re.I):
                flat = " ".join(expr.split())
                bad.append(f"{name}: a CHECK constraint contains a subquery, which Postgres refuses "
                           f"(0A000) — the whole migration cannot run. Write it as a scalar "
                           f"expression (e.g. `col <@ ARRAY[0,1,2]`): {flat[:160]}")
    return bad


def code(sql: str) -> str:
    """The SQL with `--` comments removed — a migration header may DESCRIBE what it must not do."""
    return "\n".join(line.split("--", 1)[0] for line in sql.splitlines())


def number(name: str):
    m = re.match(r"(\d+)_", name)
    return int(m.group(1)) if m else None


def created(sql: str):
    """[(schema|None, relation, offset)] created by this SQL. None schema = unqualified (check A)."""
    out = []
    for m in _CREATE.finditer(code(sql)):
        if m.group(3):
            out.append((m.group(1).lower(), m.group(3).lower(), m.start()))
        else:
            out.append((None, m.group(1).lower(), m.start()))
    return out


def granted(sql: str):
    """({(schema, relation): offset}, {schema: offset}) granted to REQUIRED_ROLE by this SQL.

    The offset is where the grant sits: `GRANT ON ALL TABLES IN SCHEMA` covers only the tables that
    already exist when it runs, so a create BELOW it is not covered by it.
    """
    body = code(sql)
    one, whole = {}, {}
    for m in _GRANT_ONE.finditer(body):
        if REQUIRED_ROLE in m.group(0).lower():
            key = (m.group(1).lower(), m.group(2).lower())
            one[key] = min(one.get(key, m.end()), m.end())
    for m in _GRANT_ALL.finditer(body):
        if REQUIRED_ROLE in m.group(0).lower():
            s_ = m.group(1).lower()
            whole[s_] = min(whole.get(s_, m.end()), m.end())
    return one, whole


def violations(files):
    """files: {name: sql} -> [plain sentences]; [] means the gate holds."""
    out = []
    for name in sorted(files):
        n = number(name)
        if n is None or n <= CUTOFF:
            continue
        one, whole = granted(files[name])
        for schema, rel, at in created(files[name]):
            if schema is None:
                out.append(
                    f"{name}: `create … {rel}` has no schema — on Supabase it lands in `public`, "
                    f"where from 2026-10-30 a new table carries no Data API grant. Qualify it "
                    f"(`create table core.{rel}`) and grant it to {REQUIRED_ROLE}."
                )
                continue
            if schema not in DATA_API_SCHEMAS:
                continue
            if one.get((schema, rel), -1) > at or whole.get(schema, -1) > at:
                continue
            out.append(
                f"{name}: creates {schema}.{rel} and does not grant it. Add, in this same file:\n"
                f"        grant select, insert, update, delete on {schema}.{rel} to {REQUIRED_ROLE};"
            )
    return out


# ── F · THE PUBLIC WEB ROLES MAY NOT BE GRANTED ANYTHING (security audit 2026-12-10) ────────────
#
# WHAT WENT WRONG, STATED AS A CLASS. Migration 722 (2026-08-05) revoked `anon` / `authenticated`
# across the app schemas and set ALTER DEFAULT PRIVILEGES so a future table would not inherit them.
# It was a one-shot repair of live state, and nothing failed the build when the NEXT migration wrote
# `grant ... to anon, authenticated` again — 108 files do, the youngest numbered 998. Measured
# against production on 2026-12-10, THIRTY application tables were still readable and writable with
# the publishable key that ships inside the browser bundle: commission payouts, cash envelope
# counts, clock punches, salary expense configuration, connector registries. Proved by reading rows
# over PostgREST with that key and no login.
#
# The repair for the live rows is migration 1156. THIS is the part that stops it coming back: one
# fact — "the public web roles reach nothing in this database" — with a build that goes red when a
# migration disagrees.
#
# `anon` is the role behind the publishable key; `authenticated` is any signed-in Supabase user,
# which on this platform is every employee of every tenant with no org scoping whatsoever. The
# backend reaches every relation as `service_role` (app/core/database.py) and the browser never
# issues a PostgREST data call (no `.from(` / `.rpc(` / `postgres_changes` anywhere in frontend/src
# or mobile/src), so neither role needs a single privilege.
#
# A GRANT and a permissive POLICY are one question, not two: a policy `TO anon USING (true)` is what
# makes the grant live, so both are refused here.
PUBLIC_WEB_ROLES = ("anon", "authenticated")

#: The migrations that ALREADY name a public web role, pinned by name on 2026-12-10. A RATCHET: a
#: file not on this list may not name one (that is the gate), and a file ON the list that has
#: stopped naming one is reported so the pin can never go stale and silently cover a new file.
#: Migration history is immutable here, so these stay; migration 1156 is what makes them inert, and
#: re-running any of them without 1156 after it would re-open the door this records.
ANON_GRANT_LEGACY = frozenset({
    "001_core.sql", "002_commcalc.sql", "003_storeops.sql", "004_module_template.sql",
    "006_targets.sql", "008_vip_invoices.sql", "009_asset_selling_price.sql", "010_notify.sql",
    "013_conversion.sql", "014_vip_paygo.sql", "016_rep_aliases.sql",
    "018_store_borrowings.sql", "019_b2b_inventory.sql", "021_account_module.sql",
    "023_store_aliases.sql", "026_inventory_value.sql", "027_store_visits.sql",
    "028_visit_action.sql", "029_daily_closing.sql", "032_mi_atu_by_period_rpc.sql",
    "033_closing_sweep.sql", "034_cash_pickup.sql", "036_chargeback_review.sql",
    "038_carrier_category_map.sql", "039_connector_model.sql", "040_shift_templates.sql",
    "041_item_mapping_accessory_flags.sql", "042_column_mapping.sql",
    "043_device_model_registry.sql", "044_report_recipients.sql", "045_timeclock.sql",
    "046_ftp_sweep.sql", "047_sales_feed_recon.sql", "048_daily_sales_feed_actuals.sql",
    "049_email_sweep.sql", "050_org_hierarchy.sql", "052_portal_reports.sql",
    "053_helpdesk.sql", "055_tenants.sql", "064_billing.sql", "086_shift_extension.sql",
    "087_hours_budget.sql", "089_cash_management.sql", "090_platform_billing.sql",
    "1014_connector_registry.sql", "101_residual_per_sub_rpc.sql", "102_gp_snapshot.sql",
    "1071_cash_count_revision.sql", "1072_declared_metric_catalog.sql",
    "1073_payroll_clocked_hours_basis.sql", "1078_portal_metric_day.sql",
    "108_asset_investigation.sql", "110_closing_mgmt_review.sql",
    "111_closing_tender_config.sql", "112_failure_log.sql",
    "200_commission_b2bsoft_pos_profile.sql", "202_commission_upload_trace.sql",
    "204_commission_sales_selfheal_execcfg.sql", "205_commission_expense_apply_config.sql",
    "208_commission_accessory_config.sql", "212_commission_manual_report_mapping.sql",
    "216_commission_inventory_aging_device.sql", "230_commission_catalog_total_variant.sql",
    "232_commission_plan_tier_and_gate_lookup.sql", "240_commission_plan_field_options.sql",
    "297_commission_plan_activation_source.sql", "298_commission_plan_exec_mtd_basis.sql",
    "299_mtd_commission_payout.sql", "300_asset_ledger_staging_swap.sql",
    "301_asset_purchase_orders.sql", "302_asset_market_gap_rpc.sql",
    "304_asset_charges_summary_rpc.sql", "305_store_manager_map.sql",
    "310_asset_oninv_3way_recon_rpc.sql", "403_pto_accrual.sql",
    "404_payroll_tax_and_expenses.sql", "405_storeops_payroll_gross_ledger.sql",
    "407_payroll_month_rpc.sql", "408_hr_letters.sql", "411_storeops_google_reviews_config.sql",
    "412_storeops_google_reviews_data.sql", "413_storeops_action_plan.sql",
    "432_storeops_timeclock_permission.sql", "435_storeops_salary_expense_three_state.sql",
    "501_closing_count_field_registry.sql", "502_closing_dupe_release_deposit_ocr.sql",
    "503_storevisit_accessory_order_link.sql", "504_ops_chargebacks.sql",
    "611_finance_account_config.sql", "700_core_module_catalog.sql", "701_core_job_run.sql",
    "707_core_account_link_invite.sql", "710_core_auth_otp.sql", "711_core_auth_2fa.sql",
    "715_tech_support.sql", "716_core_failure_triage.sql", "717_core_import_feed.sql",
    "852_commcalc_management_incentive_plan.sql", "908_pricing_and_trial.sql",
    "913_payroll_zero_hour_shift_no_suppress.sql", "914_payroll_punch_driven_pay.sql",
    "915_storeops_pending_clockin.sql", "924_data_lineage.sql", "935_dm_verification_audit.sql",
    "936_envelope_count.sql", "937_closing_entry_quality.sql", "942_billpay_pickup.sql",
    "998_connector_route_policy.sql",
})

#: The ONLY statements that may name a public web role in a new migration, spelled out in full. Each is
#: EXECUTE on one function that refuses every caller without a 256-bit key, for another SYSTEM that
#: holds no login here (index §CORE-127). Never a table, never a policy, never `authenticated`.
KEYED_FUNCTION_GRANTS = {
    "1189_northstar_store_link.sql": (
        "grant execute on function public.northstar_store_feed(text) to anon;",
        "grant execute on function public.northstar_store_pins(text, jsonb) to anon;",
    ),
}

_GRANT_STMT = re.compile(r"\bgrant\b[^;]*?;", re.I | re.S)
_POLICY_STMT = re.compile(r"\bcreate\s+policy\b[^;]*?;", re.I | re.S)


def names_public_role(sql: str):
    """The public web roles this migration GRANTs to or writes a POLICY for. [] when it names none.

    Only what comes after the statement's `TO` counts: `revoke ... from anon` is the repair, and a
    relation called `anon_grant_snapshot` is a table name, not a role.
    """
    body = code(sql)
    found = set()
    for m in _GRANT_STMT.finditer(body):
        parts = re.split(r"\bto\b", m.group(0), flags=re.I)
        if len(parts) > 1:
            for role in PUBLIC_WEB_ROLES:
                if re.search(rf"\b{role}\b", parts[-1], re.I):
                    found.add(role)
    for m in _POLICY_STMT.finditer(body):
        parts = re.split(r"\bto\b", m.group(0), flags=re.I)
        if len(parts) > 1:
            for role in PUBLIC_WEB_ROLES:
                if re.search(rf"\b{role}\b", parts[-1], re.I):
                    found.add(role)
    return sorted(found)


def public_role_violations(files):
    """files: {name: sql} -> [plain sentences]; [] means no migration opens a public door."""
    out = []
    for name in sorted(files):
        sql = code(files[name])
        for allowed in KEYED_FUNCTION_GRANTS.get(name, ()):
            sql = sql.replace(allowed, "")
        roles = names_public_role(sql)
        if roles and name not in ANON_GRANT_LEGACY:
            out.append(
                f"{name}: grants `{', '.join(roles)}` — the role(s) behind the key that ships in "
                f"the browser bundle. Nothing in this app authenticates as them (the backend is "
                f"`{REQUIRED_ROLE}`; no browser code makes a PostgREST data call), so this opens "
                f"the table to anyone on the internet. Grant `{REQUIRED_ROLE}` and nothing else."
            )
    return out


def stale_public_role_pins(files):
    """A pinned legacy file that no longer names a public role — the ratchet, re-pin it."""
    return [f"{name}: pinned in ANON_GRANT_LEGACY but it no longer grants a public web role — "
            f"remove it from the pin so the list stays an honest inventory."
            for name in sorted(ANON_GRANT_LEGACY)
            if name in files and not names_public_role(files[name])]


def read_migrations():
    return {f: open(os.path.join(MIGRATIONS, f), encoding="utf-8", errors="replace").read()
            for f in os.listdir(MIGRATIONS) if f.endswith(".sql")}


def controls():
    """Z — each check planted with its own defect. A check that cannot fail is not a check."""
    after = f"{CUTOFF + 1}_x.sql"
    before = f"{CUTOFF}_x.sql"

    ok(violations({after: "create table core.widget (id uuid);"}),
       "Z1: a new migration creating an ungranted table passes the gate")
    ok(not violations({after: "create table core.widget (id uuid);\n"
                              "grant select, insert, update, delete on core.widget to service_role;"}),
       "Z2: a new migration that DOES grant its table is reported")
    ok(not violations({before: "create table core.widget (id uuid);"}),
       "Z3: a grandfathered migration (<= CUTOFF) is reported")
    ok(violations({after: "create table widget (id uuid);"}),
       "Z4: an unqualified create passes the gate")
    ok(not violations({after: "create table core.widget (id uuid);\n"
                              "grant all on all tables in schema core to service_role;"}),
       "Z5: a schema-wide grant BELOW the create does not satisfy it")
    ok(violations({after: "grant all on all tables in schema core to service_role;\n"
                          "create table core.widget (id uuid);"}),
       "Z5b: a schema-wide grant ABOVE the create satisfies it — but it runs before the table "
       "exists, so it grants nothing")
    ok(violations({after: "grant select, insert, update, delete on core.widget to service_role;\n"
                          "create table core.widget (id uuid);"}),
       "Z5c: a per-relation grant ABOVE its own create satisfies the gate")
    ok(violations({after: "create table core.widget (id uuid);\n"
                          "grant select on core.widget to anon, authenticated;"}),
       "Z6: a grant that omits service_role satisfies the gate")
    ok(not violations({after: "-- create table core.widget (id uuid);"}),
       "Z7: a create inside a `--` comment is treated as real SQL")
    ok(not violations({after: "create table audit_private.widget (id uuid);"}),
       "Z8: a schema the Data API does not serve is required to grant")
    ok(violations({after: "create materialized view commcalc.widget_mv as select 1;"}),
       "Z9: a materialized view passes the gate")
    ok(len(violations({after: "create table core.a (id uuid);\ncreate table core.b (id uuid);\n"
                              "grant all on core.a to service_role;"})) == 1,
       "Z10: only the ungranted one of two tables is named")

    # E's controls — the shape the owner actually hit, and the shape that replaced it.
    ok(subquery_checks({"9999_x.sql": "alter table s.t add constraint c check (d is null or "
                                      "(select bool_and(x between 0 and 6) from unnest(d) as x));"}),
       "Z11: a CHECK holding a subquery is caught")
    ok(not subquery_checks({"9999_x.sql": "alter table s.t add constraint c check "
                                          "(d is null or d <@ array[0,1,2,3,4,5,6]);"}),
       "Z12: the same rule as a scalar expression is fine")
    ok(not subquery_checks({"9999_x.sql": "-- check (select 1) in a comment\n"
                                          "create table s.t (id uuid);"}),
       "Z13: a CHECK described in a comment is not a constraint")
    ok(not subquery_checks({"9999_x.sql": "create table s.t (id uuid, "
                                          "d int check (d between 0 and 6));\n"
                                          "insert into s.t select 1;"}),
       "Z14: a SELECT elsewhere in the file is not inside the CHECK")
    ok(not subquery_checks({"9999_x.sql": "create table s.t (k text check "
                                          "(k in ('text','select','date')));"}),
       "Z16: the WORD select as a declared VALUE is not a subquery (migration 053's real shape)")
    ok(len(check_expressions("alter table s.t add constraint c check (a is null or (b and c));")) == 1
       and check_expressions("alter table s.t add constraint c check (a is null or (b and c));"
                             )[0][1].endswith("))"),
       "Z15: the expression is read to its MATCHING paren, not the first one")

    # F's controls — the public-web-role lock, each planted with its own defect.
    ok(public_role_violations({"9999_x.sql": "grant select on core.widget to anon;"}),
       "Z17: a new migration granting `anon` passes the gate")
    ok(public_role_violations({"9999_x.sql": "grant all on all tables in schema core to "
                                             "authenticated;"}),
       "Z18: a schema-wide grant to `authenticated` passes the gate")
    ok(public_role_violations({"9999_x.sql": "create policy open_all on core.widget for all "
                                             "to anon, authenticated using (true);"}),
       "Z19: a permissive policy for the public roles passes the gate")
    ok(not public_role_violations({"9999_x.sql": "grant select on core.widget to service_role;"}),
       "Z20: a service_role grant — the only one this app needs — is reported")
    ok(not public_role_violations({"9999_x.sql": "revoke all on all tables in schema core "
                                                 "from anon, authenticated;"}),
       "Z21: the REVOKE that repairs this is reported as a violation")
    ok(not public_role_violations({"9999_x.sql": "-- grant select on core.widget to anon;"}),
       "Z22: a grant inside a `--` comment is treated as real SQL")
    ok(not public_role_violations({"9999_x.sql": "create table core.anon_grant_snapshot (id uuid);"
                                                 "\ngrant all on core.anon_grant_snapshot "
                                                 "to service_role;"}),
       "Z23: a TABLE whose name contains the word anon is read as a role")
    ok(not public_role_violations({sorted(ANON_GRANT_LEGACY)[0]: "grant select on core.w to anon;"}),
       "Z24: a pinned legacy migration is reported")
    keyed, allowed = next(iter(KEYED_FUNCTION_GRANTS.items()))
    ok(not public_role_violations({keyed: allowed[0]}), "Z26: a declared keyed-function grant is reported")
    ok(public_role_violations({keyed: allowed[0] + " grant select on core.widget to anon;"}),
       "Z27: the keyed-function exception lets another grant in the same file through")
    ok(public_role_violations({"9999_x.sql": allowed[0]}), "Z28: the exception covers a file it does not name")
    ok(stale_public_role_pins({sorted(ANON_GRANT_LEGACY)[0]: "select 1;"}),
       "Z25: a pin that has gone stale is reported")


def main():
    files = read_migrations()

    # C — the declared schema set is exactly the one the migrations create in, BOTH ways.
    derived = {s for sql in files.values() for s, _r, _at in created(sql) if s}
    missing = sorted(derived - DATA_API_SCHEMAS)
    stale = sorted(DATA_API_SCHEMAS - derived)
    for s in missing:
        ok(False, f"schema `{s}` is created in by a migration and is not in DATA_API_SCHEMAS — "
                  f"declare it (and say whether the Data API serves it) in "
                  f"harness_data_api_grant_guard.py")
    # `public` is declared and nothing creates in it: that is the point of the gate, not drift.
    for s in stale:
        ok(s == "public", f"DATA_API_SCHEMAS declares `{s}`, which no migration creates in — "
                          f"prune it so the declaration stays an honest inventory")
    ok(not missing, f"{len(missing)} undeclared schema(s)")

    # D — the ratchet.
    ok(CUTOFF <= CUTOFF_CEILING,
       f"CUTOFF was raised to {CUTOFF}: it may only be LOWERED (ceiling {CUTOFF_CEILING}). "
       f"Grandfathering a migration you are writing is not what this is for.")

    # E — a CHECK Postgres refuses. Every migration, nothing grandfathered: a file that cannot run
    # was never applied, so there is no live state to protect by excusing it.
    dead = subquery_checks(files)
    for v in dead:
        ok(False, v)
    ok(not dead, f"{len(dead)} migration(s) write a CHECK constraint Postgres refuses")

    # A + B — the gate itself.
    bad = violations(files)
    for v in bad:
        ok(False, v)
    ok(not bad, f"{len(bad)} migration(s) create a Data API relation without granting it")

    # F — no migration may hand a privilege to the key that ships in the browser bundle.
    doors = public_role_violations(files)
    for v in doors:
        ok(False, v)
    ok(not doors, f"{len(doors)} migration(s) grant a public web role")
    stale_pins = stale_public_role_pins(files)
    for v in stale_pins:
        ok(False, v)
    ok(not stale_pins, f"{len(stale_pins)} stale pin(s) in ANON_GRANT_LEGACY")

    controls()

    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
