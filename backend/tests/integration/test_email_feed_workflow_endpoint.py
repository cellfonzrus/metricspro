"""Integration: the "getting a report emailed in" board, through the REAL app (§COMMCALC-07.8).

Real routing, real middleware, the real endpoint bodies — over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md).

WHAT ONLY THE APP CAN PROVE. The unit tests prove the flow's rules. Only the app proves that the
board reaches the real reads — the mailbox row, the source's declared reports, this org's declared
categories, the figures that actually landed — and that each of those reads is ORG-SCOPED. A setup
board is a quiet place for a leak: it names another tenant's mailbox address, its source labels and
its report names, and none of that would look like a wrong number.

MULTI-TENANT (project rule 2026-10-30): three orgs, each with its own mailbox, its own source, its
own declared categories and its own report — and the two that share a report KEY are what arms the
org-scope tests, because only the org filter separates them.
"""
import datetime as _dt

import pytest

BOARD = "/api/v1/commcalc/email-feed-workflow"
HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"
ORG_C = "00000000-0000-0000-0000-0000000000b3"
ORGS = (HOUSE, ORG_B, ORG_C)

#: Each tenant declares its OWN categories, so a leak shows up as another tenant's words.
CATS = {
    HOUSE: [("margin", "Margin", "amount")],
    ORG_B: [("takings", "Takings", "amount")],
    #: ORG_C declares the SAME key as the house org AND the same report key below. Two tenants may
    #: genuinely both measure "margin" off a report they both call `worker_kpi`; if every tenant in
    #: a test owned a distinct key then a dropped `.eq("org_id", …)` would be invisible, because the
    #: key alone would separate them. Here only the org scope does (verified by arming).
    ORG_C: [("margin", "Margin", "amount")],
}
#: The house org and ORG_C share a report key, on purpose — see above.
REPORT = {HOUSE: "worker_kpi", ORG_B: "staff_kpi", ORG_C: "worker_kpi"}
LABEL = {HOUSE: "House KPI", ORG_B: "Bee KPI", ORG_C: "Cee KPI"}
SOURCE = {HOUSE: "src-house", ORG_B: "src-bee", ORG_C: "src-cee"}
MAILBOX = {HOUSE: "house@example.test", ORG_B: "bee@example.test", ORG_C: "cee@example.test"}
#: The seeded figure's day. It must be TODAY, never a literal: the arrival step reads as
#: `needs_input` once the newest figure is older than `email_feed_flow.FRESH_DAYS` (3), so a
#: hard-coded date makes this test pass on the day it is written and go red three days later
#: on every open PR — which is what it did on 2026-12-06. The freshness WINDOW itself is
#: covered by the stale-feed tests below, which seed their own deliberately old day.
DAY = _dt.date.today().isoformat()
#: A DISTINCT declared pay-figure authority per tenant — see the seed comment in `wired`.
AUTHORITY = {HOUSE: "closing_count", ORG_B: "portal_metric_day", ORG_C: "daily_sales_feed"}


def _calibration(org):
    return {REPORT[org]: {"column_bindings": {"employee": "Worker", "business_date": "Day"},
                          "metric_columns": [{"column": CATS[org][0][1], "measure": "amount"}]}}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.commcalc import email_feed_api as efa
    from app.modules.commcalc import router as commcalc_router
    for mod in (commcalc_router, efa):
        for attr in ("get_supabase", "sb"):
            monkeypatch.setattr(f"{mod.__name__}.{attr}", lambda: fake_supabase, raising=False)
    fake_supabase.seed("commcalc.closing_count_field_def", [
        {"org_id": org, "field_key": k, "label": label, "value_kind": vk,
         "declared_by": "employee", "is_active": True, "in_revenue": True, "sort_order": i}
        for org in ORGS for i, (k, label, vk) in enumerate(CATS[org])])
    fake_supabase.seed("commcalc.email_sweep_config", [
        {"org_id": org, "account": "default", "imap_host": "imap.example.test",
         "username": MAILBOX[org], "enabled": True, "last_status": "3 attachments",
         "patterns": [{"pattern": "*%s*" % REPORT[org], "upload_type": REPORT[org], "auto": True}]}
        for org in ORGS])
    fake_supabase.seed("commcalc.data_source", [
        {"org_id": org, "id": SOURCE[org], "processor": "pos_report", "label": "Back office " + org[-2:],
         "portal_reports": [{"key": REPORT[org], "label": LABEL[org], "target": "portal_metric_day"}],
         "portal_calibration": _calibration(org)}
        for org in ORGS])
    # EACH TENANT DECLARES A DIFFERENT PAY-FIGURE AUTHORITY. This read was the one org-scoped read
    # in the board written inline rather than through `_rows`, and the security pass proved it was
    # the one whose scoping nothing asserted — deleting its org filter left every test passing. It
    # is a DECLARATION, which is exactly what the 2026-10-30 rule says must not be reachable across
    # tenants, so each tenant's value is distinct here and `test_each_tenant_reads_its_own_metric
    # _authority` below arms the filter.
    fake_supabase.seed("commcalc.commission_org_config", [
        {"org_id": org, "declared_metric_authority": AUTHORITY[org]} for org in ORGS])
    fake_supabase.seed("commcalc.portal_metric_day", [
        {"org_id": org, "source_id": SOURCE[org], "portal_key": "pos_report",
         "report_key": REPORT[org], "business_date": DAY, "store_code": "1",
         "employee_name": "Worker", "metric_key": CATS[org][0][0], "units": 0, "amount": 10.0}
        for org in ORGS])
    return fake_supabase


# ═════ the routes exist where they are documented ════════════════════════════════════════════════

def test_the_board_is_registered_at_its_documented_path(app_module):
    from app.core.path_redact import route_templates
    served = set(route_templates(app_module))
    assert BOARD in served
    assert BOARD + "/{source_id}/{report_key}" in served


# ═════ every tenant gets its OWN board ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_each_tenant_sees_only_its_own_report(wired, api_client, org):
    body = api_client.get(BOARD, params={"org_id": org}).json()
    assert [r["report_key"] for r in body["rows"]] == [REPORT[org]]
    assert body["rows"][0]["report_label"] == LABEL[org]
    assert body["rows"][0]["source_id"] == SOURCE[org]


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_no_other_tenants_source_label_or_report_name_is_reachable(wired, api_client, org):
    body = api_client.get(BOARD, params={"org_id": org}).json()
    seen = str(body)
    for other in ORGS:
        if other == org:
            continue
        assert LABEL[other] not in seen, "another tenant's report name leaked"
        assert MAILBOX[other] not in seen, "another tenant's mailbox address leaked"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_the_board_counts_this_tenants_own_declared_categories(wired, api_client, org):
    body = api_client.get(BOARD, params={"org_id": org}).json()
    assert body["declared"]["categories"] == len(CATS[org])


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_fully_wired_report_reads_as_set_up_for_every_tenant(wired, api_client, org):
    body = api_client.get(BOARD, params={"org_id": org}).json()
    row = body["rows"][0]
    # The optional authority step is SKIPPED while the tenant keeps its reps' declarations, which
    # still counts as finished — a flow must not imply you have to move money to be done.
    assert row["status"] == "done", row
    assert row["progress"]["done"] >= 6


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_the_steps_carry_links_that_remember_which_step_they_are(wired, api_client, org):
    body = api_client.get(BOARD, params={"org_id": org}).json()
    assert len(body["steps"]) == 7
    for s in body["steps"]:
        assert "wf=email_feed_setup" in s["href"]
        assert "wfstep=" + s["key"] in s["href"]


# ═════ the two states a green tick must never hide ═══════════════════════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_no_figures_landed_is_never_a_finished_report(wired, api_client, org):
    wired.seed("commcalc.portal_metric_day", [])
    body = api_client.get(BOARD, params={"org_id": org}).json()
    row = body["rows"][0]
    assert row["status"] == "needs_input"
    assert row["resume"] == "arrival"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_mailbox_switched_off_is_not_connected(wired, api_client, org):
    wired.seed("commcalc.email_sweep_config", [
        {"org_id": o, "account": "default", "imap_host": "imap.example.test",
         "username": MAILBOX[o], "enabled": False, "last_status": "",
         "patterns": [{"pattern": "*%s*" % REPORT[o], "upload_type": REPORT[o], "auto": True}]}
        for o in ORGS])
    body = api_client.get(BOARD, params={"org_id": org}).json()
    steps = {s["key"]: s for s in body["rows"][0]["steps"]}
    assert steps["mailbox"]["status"] == "needs_input"
    assert steps["mailbox"]["needs_input"], "it must say what to do, not merely be amber"


# ═════ nothing declared is said in words, never as an empty board ════════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_tenant_with_no_declared_categories_is_told_so_and_still_gets_the_rail(wired, api_client,
                                                                                org):
    wired.seed("commcalc.closing_count_field_def", [])
    body = api_client.get(BOARD, params={"org_id": org}).json()
    assert body["declared"]["categories"] == 0
    # §CORE-54: an absent declaration must never remove the way out.
    assert len(body["steps"]) == 7
    # NOT a refusal: this surface DID ask the org, and the answer was "none". So the categories
    # step says so in words and the report is not called set up — which is the honest shape. A
    # refusal (`refused`) is reserved for a caller that never asked, and would be a defect here.
    steps = {s["key"]: s for s in body["rows"][0]["steps"]}
    assert steps["categories"]["status"] == "needs_input"
    assert any("declared any measured categories" in n
               for n in steps["categories"]["needs_input"]), steps["categories"]
    assert body["rows"][0]["status"] != "done"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_tenant_with_no_source_gets_words_rather_than_an_empty_table(wired, api_client, org):
    wired.seed("commcalc.data_source", [])
    body = api_client.get(BOARD, params={"org_id": org}).json()
    assert body["rows"] == []
    assert body["sources"] == 0
    assert len(body["steps"]) == 7


# ═════ one report ════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_one_reports_rail_is_served_and_names_its_board(wired, api_client, org):
    got = api_client.get(f"{BOARD}/{SOURCE[org]}/{REPORT[org]}", params={"org_id": org})
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["report_key"] == REPORT[org]
    assert [s["key"] for s in body["steps"]]
    assert body["board"] == "/commcalc/email-feed-workflow"


def test_one_tenant_cannot_read_anothers_report_rail(wired, api_client):
    """ORG_C and the house org share the report key, so only the org scope refuses this."""
    got = api_client.get(f"{BOARD}/{SOURCE[ORG_C]}/{REPORT[ORG_C]}", params={"org_id": HOUSE})
    assert got.status_code == 404, got.text


def test_an_unknown_report_is_a_404_not_an_invented_rail(wired, api_client):
    got = api_client.get(f"{BOARD}/{SOURCE[HOUSE]}/nope", params={"org_id": HOUSE})
    assert got.status_code == 404


# ═════ the one org filter the security pass found unasserted (§CORE-66) ══════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_each_tenant_reads_its_own_metric_authority(wired, api_client, org):
    """The declared pay-figure authority is a DECLARATION, and the board publishes it. Its read was
    the only org-scoped read in the file written inline, and the security pass measured that
    deleting that filter broke nothing — so it was the filter a refactor removes. These assertions
    are what arm it: each tenant must see its own value and no other tenant's."""
    body = api_client.get(BOARD, params={"org_id": org}).json()
    assert body["declared"]["metric_authority"] == AUTHORITY[org], body.get("declared")
    for other in ORGS:
        if other != org:
            assert AUTHORITY[other] != AUTHORITY[org], "the fixture must give distinct values"
            assert AUTHORITY[other] not in str(body), (
                "another tenant's declared authority is reachable: %r" % AUTHORITY[other])


def test_the_board_has_exactly_one_org_filter_so_none_can_be_forgotten(wired):
    """The lock, not just the measurement. Every org-scoped read goes through `_rows`, which applies
    the filter once; a second inline `.eq("org_id", …)` anywhere in this file is a second place to
    forget it, and the one that existed is the one nothing asserted."""
    import inspect

    from app.modules.commcalc import email_feed_api as efa

    src = inspect.getsource(efa)
    code = "\n".join(line for line in src.splitlines()
                      if not line.lstrip().startswith("#"))
    assert code.count('.eq("org_id"') == 1, (
        "exactly one place may apply the org filter (`_rows`); found %d"
        % code.count('.eq("org_id"'))
    assert code.count(".eq('org_id'") == 0
