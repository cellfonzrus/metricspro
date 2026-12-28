"""Integration: the arrivals board, through the REAL app (§COMMCALC-107).

Real routing, real middleware, the real endpoint body — over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md).

WHAT ONLY THE APP CAN PROVE. The unit tests prove the two verdicts (what a journal row means, and
whether anybody can read what arrived). Only the app proves that the board reaches the REAL reads —
the one ingest journal, this org's report declarations, this org's dataset bindings — that each of
them is ORG-SCOPED, and that the board is gated to the same audience as the mailbox screen whose
filenames it prints.

MULTI-TENANT (project rule 2026-10-30): three orgs, and two of them use the SAME report key on
purpose. A tenant may genuinely call its emailed sheet `kpi_details` while another does too; if
every org in a test owned a distinct key, a dropped `.eq("org_id", …)` would be invisible because
the key alone would separate them. Here only the org scope does — and the arming tests below delete
each filter in turn and require the suite to go red.
"""
import datetime as _dt

import pytest

BOARD = "/api/v1/commcalc/report-arrivals"
HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"
ORG_C = "00000000-0000-0000-0000-0000000000b3"
ORGS = (HOUSE, ORG_B, ORG_C)

#: The house org and ORG_C share the report KEY; only the org filter separates them (see above).
KEY = {HOUSE: "kpi_details", ORG_B: "staff_kpi", ORG_C: "kpi_details"}
#: Each tenant's own WORDS for that report. A leak shows up as another tenant's label.
LABEL = {HOUSE: "House KPI Details", ORG_B: "Bee Staff KPI", ORG_C: "Cee KPI Details"}
FILE = {HOUSE: "House Employee Analysis.pdf", ORG_B: "Bee Staff.xlsx",
        ORG_C: "Cee Employee Analysis.pdf"}
#: ORG_C has BOUND its captured sheet to a dataset; the other two have not. So the same shape of
#: arrival must read "captured only" for two tenants and not for the third — the per-org answer.
#: It is ORG_C deliberately, the org that shares the report KEY with the house org: that way a
#: binding reaching across tenants turns the house org's honest "captured only" into a green tick,
#: which is the leak worth arming for (a wrong answer that looks like a right one).
BOUND = {HOUSE: False, ORG_B: False, ORG_C: True}

NOW = _dt.datetime.now(_dt.timezone.utc)


def _iso(hours_ago):
    return (NOW - _dt.timedelta(hours=hours_ago)).isoformat()


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.commcalc import arrival_api as aa
    from app.modules.commcalc import router as commcalc_router
    for mod in (commcalc_router, aa):
        for attr in ("get_supabase", "sb"):
            monkeypatch.setattr("%s.%s" % (mod.__name__, attr), lambda: fake_supabase, raising=False)
    # The board is gated on the import channel's own gate (§COMMCALC-96). Allowed here; one test
    # below makes it refuse and proves the gate is actually asked.
    monkeypatch.setattr("app.modules.commcalc.router._require_import_admin",
                        lambda *_a, **_k: None)

    fake_supabase.seed("commcalc.report_definitions", [
        {"org_id": org, "report_key": KEY[org], "label": LABEL[org],
         "target_table": "raw_custom_import", "upload_endpoint": "custom"}
        for org in ORGS] + [
        # The Activation Details sheet, as every b2b tenant declares it live: a CUSTOM capture,
        # bound to no dataset — and read out of the capture by the Activations report (§COMMCALC-143).
        {"org_id": org, "report_key": "activation_details", "label": "Activation Details",
         "target_table": "raw_custom_import", "upload_endpoint": "custom"}
        for org in ORGS])
    # The dataset binding lives in column_mapping under the custom key, sentinel row naming the
    # dataset — the platform's one home for that fact (migs 208/923), not a second table.
    from app.modules.commcalc import router as _rtr
    fake_supabase.seed("commcalc.column_mapping", [
        {"org_id": org, "report_key": KEY[org], "target_field": _rtr.CUSTOM_BINDING_SENTINEL,
         "source_header": "sales", "is_active": True}
        for org in ORGS if BOUND[org]])
    fake_supabase.seed("commcalc.upload_trace", [
        # The emailed KPI sheet — captured, and for two tenants bound to nothing.
        {"org_id": org, "created_at": _iso(3), "source": "email_sweep", "filename": FILE[org],
         "upload_type": KEY[org], "target_table": None, "rows_in": 20, "rows_saved": 16,
         "status": "ok"}
        for org in ORGS] + [
        # A landing a report DOES read, so the board can be shown to tell the two apart.
        {"org_id": org, "created_at": _iso(5), "source": "email_sweep",
         "filename": "Sales Transaction Details.xlsx", "upload_type": "daily_sales",
         "target_table": "daily_sales_feed", "rows_in": 900, "rows_saved": 900, "status": "ok"}
        for org in ORGS] + [
        # §COMMCALC-143 — a captured sheet BOUND TO NOTHING that a report nevertheless READS out
        # of the capture. Every tenant gets one: the dataset registry declares that reader in code,
        # so the answer must be the same for all three, and none of them is told to map columns.
        {"org_id": org, "created_at": _iso(4), "source": "email_sweep",
         "filename": "My Activation Details new.xlsx", "upload_type": "activation_details",
         "target_table": None, "rows_in": 1726, "rows_saved": 1726, "status": "ok"}
        for org in ORGS] + [
        # Outside the default look-back: must not appear in a 14-day window.
        {"org_id": org, "created_at": _iso(24 * 40), "source": "manual",
         "filename": "ancient.xlsx", "upload_type": KEY[org], "target_table": None,
         "rows_saved": 1, "status": "ok"}
        for org in ORGS])
    return fake_supabase


def _body(api_client, org, **params):
    r = api_client.get(BOARD, params={"org_id": org, **params})
    assert r.status_code == 200, r.text
    return r.json()


# ═════ the route exists where it is documented ═══════════════════════════════════════════════════

def test_the_board_is_registered_at_its_documented_path(app_module):
    from app.core.path_redact import route_templates
    assert BOARD in set(route_templates(app_module))


# ═════ every tenant gets its OWN arrivals ════════════════════════════════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_each_tenant_sees_only_its_own_arrivals(wired, api_client, org):
    body = _body(api_client, org)
    assert [r["filename"] for r in body["rows"] if r["report_key"] == KEY[org]] == [FILE[org]]
    assert all(r["filename"] != FILE[other] for r in body["rows"]
               for other in ORGS if other != org)


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_no_other_tenants_report_name_or_filename_is_reachable(wired, api_client, org):
    seen = str(_body(api_client, org))
    for other in ORGS:
        if other == org:
            continue
        assert LABEL[other] not in seen, "another tenant's report name leaked"
        assert FILE[other] not in seen, "another tenant's attachment name leaked"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_each_arrival_is_labelled_in_this_tenants_own_words(wired, api_client, org):
    row = [r for r in _body(api_client, org)["rows"] if r["report_key"] == KEY[org]][0]
    assert row["report_label"] == LABEL[org]


# ═════ THE QUESTION NOTHING ANSWERED: can anybody read what arrived ══════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_captured_sheet_bound_to_nothing_is_reported_unreadable(wired, api_client, org):
    from app.modules.commcalc import report_arrival as ra
    body = _body(api_client, org)
    row = [r for r in body["rows"] if r["report_key"] == KEY[org]][0]
    if BOUND[org]:
        # BOUND: its rows flow on into a real dataset, so it is NOT reported as captured-only.
        assert row["destination"] != ra.DEST_CAPTURED_ONLY
        assert KEY[org] not in body["unreadable_keys"]
    else:
        assert row["destination"] == ra.DEST_CAPTURED_ONLY, row
        assert KEY[org] in body["unreadable_keys"]
        assert body["unreadable"] >= 1
        assert "map" in row["advice"].lower()
        # The rows ARE visible somewhere, and the link says where.
        assert row["view_href"].startswith("/commcalc/email-imports")


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_landing_a_report_reads_links_to_that_report(wired, api_client, org):
    from app.modules.commcalc import report_arrival as ra
    row = [r for r in _body(api_client, org)["rows"] if r["report_key"] == "daily_sales"][0]
    assert row["destination"] == ra.DEST_REPORT
    assert row["view_href"] == "/commcalc/sales-report"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_captured_sheet_a_report_reads_is_not_reported_unreadable(wired, api_client, org):
    """§COMMCALC-143. The Activation Details sheet is bound to no dataset for any of these tenants,
    and the Activations report reads it out of the capture for all of them. The board used to tell
    every one of them that the figures reached nothing and to go and map columns."""
    body = _body(api_client, org)
    row = [r for r in body["rows"] if r["report_key"] == "activation_details"]
    assert len(row) == 1, "the arrival is this tenant's own, exactly once"
    row = row[0]
    assert row["destination"] == "report", row
    assert row["view_href"] == "/commcalc/activations"
    assert row["advice"] == "", "no setup work is proposed for a sheet already being read"
    assert "activation_details" not in body["unreadable_keys"]


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_the_unread_captured_sheet_is_still_reported_for_the_tenants_that_have_one(
        wired, api_client, org):
    """The §COMMCALC-107 answer is intact: the KPI sheet nothing reads still says so, for the two
    tenants that have not bound it, and the count names it."""
    body = _body(api_client, org)
    row = [r for r in body["rows"] if r["report_key"] == KEY[org]][0]
    if BOUND[org]:
        assert row["destination"] != "captured_only"
    else:
        assert row["destination"] == "captured_only"
        assert KEY[org] in body["unreadable_keys"]
        assert "map" in row["advice"].lower()


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_the_tally_is_the_one_classifiers_and_names_every_state(wired, api_client, org):
    from app.modules.commcalc import report_arrival as ra
    body = _body(api_client, org)
    assert set(body["states"]) == set(ra.STATES)
    # three clean arrivals per tenant in the window: the KPI sheet, the sales landing and the
    # Activation Details capture (§COMMCALC-143).
    assert body["states"][ra.OK] == 3, body["states"]


# ═════ the window, and the honesty of a failed read ══════════════════════════════════════════════

def test_the_default_window_excludes_an_older_arrival_and_a_wider_one_includes_it(wired, api_client):
    assert all(r["filename"] != "ancient.xlsx" for r in _body(api_client, HOUSE)["rows"])
    wide = _body(api_client, HOUSE, days=90)
    assert any(r["filename"] == "ancient.xlsx" for r in wide["rows"])


def test_a_failed_read_is_reported_not_served_as_an_empty_board(wired, api_client, monkeypatch):
    from app.modules.commcalc import arrival_api as aa

    class Boom:
        def schema(self, *_a, **_k):
            raise RuntimeError("journal unavailable")

    monkeypatch.setattr(aa, "sb", lambda: Boom())
    body = _body(api_client, HOUSE)
    assert body["ok"] is False
    assert body["rows"] == []
    assert body["problems"], "a read that did not happen must not print as 'nothing arrived'"


# ═════ the gate — the same audience as the mailbox screen this board prints filenames from ═══════

def test_the_board_refuses_a_caller_the_import_gate_refuses(wired, api_client, monkeypatch):
    from fastapi import HTTPException

    def refuse(*_a, **_k):
        raise HTTPException(403, "not an import admin")

    monkeypatch.setattr("app.modules.commcalc.router._require_import_admin", refuse)
    assert api_client.get(BOARD, params={"org_id": HOUSE}).status_code == 403


# ═════ ARMING: delete a filter and this file must go red ═════════════════════════════════════════

@pytest.mark.parametrize("victim", ["upload_trace", "report_definitions", "column_mapping"])
def test_dropping_an_org_filter_is_caught(wired, api_client, monkeypatch, victim):
    """Every org-scoped read is held in place by an assertion — proved by removing it.

    `_rows` is the one door every read in the module goes through, so this patches the door to
    ignore the org filter for ONE table at a time and requires that at least one of this file's
    own expectations would fail. A filter no test holds in place is a filter a refactor removes.
    """
    from app.modules.commcalc import arrival_api as aa
    real = aa._rows

    def leaky(table, select, org_id, problems, **kw):
        if table != victim:
            return real(table, select, org_id, problems, **kw)
        seen = []
        for org in ORGS:
            seen.extend(real(table, select, org, problems, **kw))
        return seen

    monkeypatch.setattr(aa, "_rows", leaky)
    body = _body(api_client, HOUSE)
    leaked = str(body)
    broke = (any(FILE[o] in leaked for o in (ORG_B, ORG_C))
             or any(LABEL[o] in leaked for o in (ORG_B, ORG_C))
             # ORG_B's binding reaching the house org would turn its captured-only verdict green.
             or all(r["destination"] != "captured_only" for r in body["rows"]
                    if r["report_key"] == KEY[HOUSE]))
    assert broke, "removing the %s org filter changed nothing a test can see" % victim
