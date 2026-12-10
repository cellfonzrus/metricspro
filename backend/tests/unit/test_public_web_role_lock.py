"""The key that ships in the browser bundle may not be granted anything (index §CORE-76).

THE DEFECT THIS REPRODUCES — measured on production 2026-12-10, not reasoned about.

With the publishable Supabase key that ships inside the frontend bundle, and NO LOGIN of any kind,
PostgREST answered with real rows:

    GET /rest/v1/salary_expense_config      (Accept-Profile: storeops)  → 206, rows
    GET /rest/v1/mtd_commission_payout      (Accept-Profile: commcalc)  → 206, rows, >1 tenant's org_id
    GET /rest/v1/envelope_count             (Accept-Profile: commcalc)  → 200, rows

THIRTY application tables carried `grant ... to anon, authenticated` plus the Supabase-quickstart
policy `open_all ... USING (true) WITH CHECK (true)`, so they were readable AND writable by anyone
on the internet, around the tenant middleware, the RBAC scope, the 2FA gate and the access log.

THE CLASS, not the instance. Migration 722 already revoked those roles across the app schemas in
2026-08. It repaired LIVE STATE once; nothing failed the build when the NEXT migration wrote the
grant again, and 108 migration files do. So the repair is two halves:

  · migration 1156 — revoke what is live, and REFUSE to commit if anything survives;
  · this lock      — the build goes red the day a migration names a public web role again.

These tests are the second half's regression. They are DB-free: the subject is the migration text.
"""
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.abspath(os.path.join(HERE, "..", ".."))
REPO = os.path.abspath(os.path.join(BACKEND, ".."))
MIGRATIONS = os.path.join(REPO, "database", "migrations")
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

import harness_data_api_grant_guard as guard  # noqa: E402

LOCKDOWN = "1156_public_web_role_lockdown.sql"


# ── the detector itself ─────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("sql,expected", [
    ("grant select on core.widget to anon;", ["anon"]),
    ("grant all on all tables in schema core to authenticated;", ["authenticated"]),
    ("grant select, insert on commcalc.x to anon, authenticated;", ["anon", "authenticated"]),
    ("create policy open_all on core.w for all to anon, authenticated using (true);",
     ["anon", "authenticated"]),
])
def test_a_public_grant_is_seen(sql, expected):
    assert guard.names_public_role(sql) == expected


@pytest.mark.parametrize("sql", [
    # The only grant this app needs.
    "grant select, insert, update, delete on core.widget to service_role;",
    # The repair must never read as the defect.
    "revoke all on all tables in schema core from anon, authenticated;",
    "alter default privileges in schema core revoke all on tables from anon, authenticated;",
    # A comment may DESCRIBE what the file must not do.
    "-- grant select on core.widget to anon;",
    # A relation whose NAME contains the word is not the role.
    "create table core.anon_grant_snapshot (id uuid);\n"
    "grant all on core.anon_grant_snapshot to service_role;",
])
def test_what_is_not_a_public_grant(sql):
    assert guard.names_public_role(sql) == []


# ── the gate ────────────────────────────────────────────────────────────────────────────────────

def test_a_new_migration_granting_anon_fails_the_build():
    bad = guard.public_role_violations({"9999_new.sql": "grant select on core.w to anon;"})
    assert bad and "anon" in bad[0]


def test_a_pinned_legacy_migration_does_not_fail_the_build():
    legacy = sorted(guard.ANON_GRANT_LEGACY)[0]
    assert guard.public_role_violations({legacy: "grant select on core.w to anon;"}) == []


def test_the_pin_cannot_go_stale():
    """A pinned file that stopped granting must be reported, or the pin quietly covers new files."""
    legacy = sorted(guard.ANON_GRANT_LEGACY)[0]
    assert guard.stale_public_role_pins({legacy: "select 1;"})


def test_the_repository_as_it_stands_holds_no_unpinned_public_grant():
    files = guard.read_migrations()
    assert guard.public_role_violations(files) == []
    assert guard.stale_public_role_pins(files) == []


# ── the migration that repairs the live rows ────────────────────────────────────────────────────

def test_the_lockdown_migration_exists_and_revokes_both_roles():
    sql = open(os.path.join(MIGRATIONS, LOCKDOWN), encoding="utf-8").read().lower()
    assert "revoke all on all tables" in sql
    assert "anon, authenticated" in sql
    # It must not hand the roles anything back.
    assert guard.names_public_role(sql) == []


def test_the_lockdown_covers_every_schema_this_repo_creates_in():
    """A schema left out of the array is a door left open — and the guard already knows the set."""
    sql = open(os.path.join(MIGRATIONS, LOCKDOWN), encoding="utf-8").read()
    m = re.search(r"app_schemas\s+text\[\]\s*:=\s*array\[([^\]]*)\]", sql, re.I)
    assert m, "the migration must declare its schemas in one array"
    declared = {s.strip().strip("'") for s in m.group(1).split(",") if s.strip()}
    # `assets` is declared by the guard's historical inventory and exists in no environment.
    expected = {s for s in guard.DATA_API_SCHEMAS if s != "assets"}
    assert declared == expected, f"missing: {sorted(expected - declared)}"


def test_the_lockdown_refuses_to_commit_if_a_privilege_survives():
    sql = open(os.path.join(MIGRATIONS, LOCKDOWN), encoding="utf-8").read().lower()
    assert "raise exception" in sql, "a migration that reports success with the door open is how " \
                                     "this came back the first time"


def test_the_lockdown_does_not_touch_supabase_owned_schemas():
    sql = open(os.path.join(MIGRATIONS, LOCKDOWN), encoding="utf-8").read()
    m = re.search(r"app_schemas\s+text\[\]\s*:=\s*array\[([^\]]*)\]", sql, re.I)
    declared = {s.strip().strip("'") for s in m.group(1).split(",") if s.strip()}
    assert not (declared & {"auth", "storage", "realtime", "extensions", "graphql_public", "vault"})
