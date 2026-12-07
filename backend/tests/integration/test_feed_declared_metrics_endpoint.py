"""Integration: a store-day paid from the store's OWN sales report, through the REAL app.

Real routing, real middleware, the real endpoint bodies — over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md).

WHY THIS EXISTS BEYOND THE UNIT TESTS. The unit tests prove the four pure pieces. Only the app proves
the three things that actually broke a tenant: that the uploaded file reaches the SAME ingest the
portal pull uses (so a delivered file and a pulled one are indistinguishable downstream), that the
daily-incentive endpoint reads the declared authority rather than the declaration table, and that the
read is ORG-SCOPED — a feed is where cross-tenant leakage lives, and this one is keyed on a store-day
that two tenants can both have.

MULTI-TENANT (project rule 2026-10-30): every assertion is made for THREE orgs, each with its own
export shape and its own declared vocabulary, and each org's figures are checked to be its own.
"""
import io

import pytest

INCENTIVE = "/api/v1/commcalc/daily-incentive/2026-10-21"
UPLOAD = "/api/v1/commcalc/pos-report/upload"
HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"
ORG_C = "00000000-0000-0000-0000-0000000000b3"
DAY = "2026-10-21"

#: Three tenants. Each declares its OWN categories, its OWN store and its OWN people — so a leak
#: shows up as another tenant's category or rep, not merely as a wrong total.
CATS = {
    HOUSE: [("overnight", "Next Day Air", "both"), ("printing", "Printing", "amount")],
    ORG_B: [("postpaid_count", "Activations", "both")],
    #: ORG_C declares the SAME category key as the house org, on the SAME store code and the same
    #: day. Two tenants may both sell overnight parcels from a store numbered 7710, and if a test
    #: gives every tenant its own key then a dropped `.eq("org_id", ...)` is invisible — the catalog
    #: would filter the stranger's row out for an unrelated reason. Here only the org scope separates
    #: them, which is what makes the leak test ARMED (verified by removing the filter).
    ORG_C: [("overnight", "Next Day Air", "both")],
}
#: ORG_C deliberately uses the SAME store code as the house org. Store codes are not globally
#: unique, and a test where every tenant owns a distinct code proves nothing about org scoping — the
#: store filter alone would separate them and a dropped `.eq("org_id", ...)` would still pass. With
#: a shared code, ONLY the org scope stands between two tenants' store-days (verified by arming:
#: removing the org filter fails these tests).
STORE = {HOUSE: "7710", ORG_B: "B-1115", ORG_C: "7710"}
WHO = {HOUSE: "295533", ORG_B: "Ana", ORG_C: "Bo"}
#: Each tenant's money is a different, recognisable number.
MONEY = {HOUSE: 300.0, ORG_B: 450.0, ORG_C: 600.0}
ORGS = (HOUSE, ORG_B, ORG_C)


def _portal_row(org, metric, *, basis="line_map", units=2, amount=None):
    return {"org_id": org, "source_id": "src-" + org[-2:], "portal_key": "pos_report",
            "report_key": "item_sales", "business_date": DAY, "store_code": STORE[org],
            "store_key": STORE[org].lower(), "store_label": STORE[org],
            "employee_name": WHO[org], "employee_key": WHO[org].lower(),
            "metric_key": metric, "metric_basis": basis, "line_label": metric,
            "units": units, "amount": MONEY[org] if amount is None else amount, "source_line": 2}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.closing import router as closing_router
    from app.modules.commcalc import router as commcalc_router
    for mod in (commcalc_router, closing_router):
        for attr in ("get_supabase", "sb"):
            monkeypatch.setattr(f"{mod.__name__}.{attr}", lambda: fake_supabase, raising=False)
    fake_supabase.seed("commcalc.closing_count_field_def", [
        {"org_id": org, "field_key": k, "label": label, "value_kind": vk,
         "declared_by": "employee", "is_active": True, "in_revenue": True, "sort_order": i}
        for org in ORGS for i, (k, label, vk) in enumerate(CATS[org])])
    fake_supabase.seed("commcalc.incentive_rule", [
        {"org_id": org, "id": "rule-" + org[-2:], "rule_key": "pool", "label": "Store pool",
         "rule_kind": "threshold_pool", "is_active": True,
         "qualifier": {"scope": "store", "threshold": 100},
         "payout": {"rate": 0.01, "basis": "revenue", "split": "individual_sales",
                    "metric_keys": []}}
        for org in ORGS])
    #: The FEED side: every tenant's own store-day, all on the same date, which is the shape a
    #: cross-tenant leak would hide in.
    fake_supabase.seed("commcalc.portal_metric_day",
                       [_portal_row(org, CATS[org][0][0]) for org in ORGS])
    #: The DECLARATION side, deliberately DIFFERENT, so a test can tell which one answered.
    fake_supabase.seed("commcalc.closing_metric_line", [
        {"org_id": org, "store_code": STORE[org], "close_date": DAY,
         "metric_key": CATS[org][0][0], "employee_name": WHO[org], "units": 1, "amount": 11.0}
        for org in ORGS])
    fake_supabase.seed("commcalc.data_source", [
        {"org_id": org, "id": "src-" + org[-2:], "processor": "pos_report", "label": "Portal",
         "portal_reports": [{"key": "item_sales", "label": "Item Sales"}],
         "portal_calibration": {}}
        for org in ORGS])
    return fake_supabase


# ═════ the route exists where it is documented ═══════════════════════════════════════════════════

def test_the_upload_door_is_registered_at_its_documented_path(app_module):
    from app.core.path_redact import route_templates
    assert UPLOAD in set(route_templates(app_module))


# ═════ which source answered, and the answer always says so ══════════════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_declaring_nothing_reads_the_reps_declarations_exactly_as_today(wired, api_client, org):
    body = api_client.get(INCENTIVE, params={"org_id": org, "store_code": STORE[org]}).json()
    assert body["metric_source"] == "declaration"
    assert body["declared"][CATS[org][0][0]]["amount"] == 11.0, "the rep's own figure, not the feed's"
    assert "declaration" in body["metric_source_note"]


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_the_feed_answers_when_it_is_the_declared_authority(wired, api_client, org):
    wired.seed("commcalc.commission_org_config",
               [{"org_id": o, "declared_metric_authority": "feed"} for o in ORGS])
    body = api_client.get(INCENTIVE, params={"org_id": org, "store_code": STORE[org]}).json()
    assert body["metric_source"] == "feed"
    assert body["declared"][CATS[org][0][0]]["amount"] == MONEY[org]
    assert body["metric_source_declaration_pending"] is False


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_an_override_answers_this_call_only_and_says_it_was_overridden(wired, api_client, org):
    body = api_client.get(INCENTIVE, params={"org_id": org, "store_code": STORE[org],
                                             "metric_source": "feed"}).json()
    assert body["metric_source"] == "feed" and body["metric_source_overridden"] is True
    assert body["metric_source_declared"] == "", "nothing was persisted by asking"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_day_the_feed_covers_pays_what_the_declaration_alone_could_not(wired, api_client, org):
    declared = api_client.get(INCENTIVE, params={"org_id": org, "store_code": STORE[org]}).json()
    fed = api_client.get(INCENTIVE, params={"org_id": org, "store_code": STORE[org],
                                            "metric_source": "feed"}).json()
    assert declared["total"] == 0.0, "an $11 day misses a $100 gate — correctly"
    assert fed["total"] > 0.0, "the store's own report shows the day it really had"


# ═════ org scoping — a feed is where cross-tenant leakage lives ══════════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_one_tenants_store_day_is_never_reachable_from_anothers_read(wired, api_client, org):
    """ARMED: the house org and ORG_C share a store code, a day and a category key, so the ONLY
    thing separating their figures is the org scope. Drop it and this tenant's money doubles."""
    body = api_client.get(INCENTIVE, params={"org_id": org, "store_code": STORE[org],
                                             "metric_source": "feed"}).json()
    mine = {c[0] for c in CATS[org]}
    assert set(body["declared"]) <= mine, "a category this tenant never declared is another's"
    got = body["declared"][CATS[org][0][0]]["amount"]
    assert got == MONEY[org], f"expected only this tenant's own money, got {got}"
    strangers = {o for o in ORGS if o != org and STORE[o] == STORE[org]}
    for other in strangers:
        assert got != MONEY[org] + MONEY[other], "a tenant sharing this store code was folded in"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_only_this_tenants_people_are_paid(wired, api_client, org):
    body = api_client.get(INCENTIVE, params={"org_id": org, "store_code": STORE[org],
                                             "metric_source": "feed"}).json()
    others = {WHO[o] for o in ORGS if o != org} - {WHO[org]}
    assert not (set(body.get("by_employee") or {}) & others)


# ═════ a guess never pays ════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_line_matched_only_by_wording_is_reported_and_not_counted(wired, api_client, org):
    wired.seed("commcalc.portal_metric_day",
               [_portal_row(org, CATS[org][0][0], basis="label_part")
                for org in ORGS])
    body = api_client.get(INCENTIVE, params={"org_id": org, "store_code": STORE[org],
                                             "metric_source": "feed"}).json()
    assert body["declared"][CATS[org][0][0]]["declared"] is False
    assert body["metric_source_not_counted"], "it is reported, never silently dropped"
    assert "not counted" in body["metric_source_note"]


# ═════ the upload door ═══════════════════════════════════════════════════════════════════════════

def _csv(rows):
    return io.BytesIO("\n".join(",".join(str(c) for c in r) for r in rows).encode())


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_file_lands_through_the_same_ingest_the_pull_uses(wired, api_client, org):
    key = CATS[org][0][0]
    label = CATS[org][0][1]
    body = _csv([["Date", "Employee", "Category", "Quantity", "Net Sales"],
                 [DAY, WHO[org], label, 3, 150.0]])
    # THE COMPANY RIDES THE QUERY STRING, exactly as the browser sends it (§CORE-64). It used to be
    # sent here as a FORM FIELD, which is what the handler took — and a form field is the one place
    # the tenant middleware cannot reach, so the only tenant the real door ever worked for was the
    # one whose org id IS the house default. These tests passed throughout, because they asked the
    # handler the way the handler wanted rather than the way the client asks. Owner hit it on
    # 2026-12-02: "That data source was not found for this company."
    r = api_client.post(UPLOAD + "?org_id=" + org,
                        data={"source_id": "src-" + org[-2:], "report_key": "item_sales"},
                        files={"file": ("export.csv", body, "text/csv")})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["delivered"] is True and out["rows_ingested"] == 1
    assert out["delivered_as"] == "upload"
    landed = [row for row in wired.rows("commcalc.portal_metric_day")
              if row.get("org_id") == org and row.get("metric_key") == key
              and row.get("units") == 3]
    assert landed, "the row did not land under this tenant"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_file_that_is_not_this_report_lands_nothing_and_names_what_it_looked_for(
        wired, api_client, org):
    body = _csv([["Widget", "Sprocket"], ["a", "b"]])
    r = api_client.post(UPLOAD + "?org_id=" + org,
                        data={"source_id": "src-" + org[-2:], "report_key": "item_sales"},
                        files={"file": ("wrong.csv", body, "text/csv")})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["delivered"] is False and out.get("rows_ingested", 0) == 0
    assert out["warnings"], "an empty parse is never a green tick"


@pytest.mark.parametrize("org", [o for o in ORGS if o != HOUSE], ids=["b2", "b3"])
def test_the_company_is_taken_from_the_query_and_a_form_field_cannot_set_it(wired, api_client, org):
    """THE REGRESSION (§CORE-64). Two halves, and the second is the one that matters.

    A tenant's own source must be reachable when the company rides the QUERY STRING — the shape the
    browser sends and the shape the tenant middleware rewrites. And a company named in the FORM BODY
    must NOT be honoured: were it ever read again, this door would once more serve whatever org a
    multipart body claimed, which is both the bug the owner hit and a cross-tenant write vector."""
    body = _csv([["Date", "Employee", "Category", "Quantity", "Net Sales"],
                 [DAY, WHO[org], CATS[org][0][1], 1, 10.0]])
    ok = api_client.post(UPLOAD + "?org_id=" + org,
                         data={"source_id": "src-" + org[-2:], "report_key": "item_sales"},
                         files={"file": ("export.csv", body, "text/csv")})
    assert ok.status_code == 200, ("a tenant cannot reach its OWN mapped report through the query "
                                   "string: " + ok.text)

    # The form field alone names this tenant's source and this tenant's org. The org must be ignored,
    # so the lookup happens under the HOUSE default and the tenant's source is not found there.
    body2 = _csv([["Date", "Employee", "Category", "Quantity", "Net Sales"],
                  [DAY, WHO[org], CATS[org][0][1], 1, 10.0]])
    sneaky = api_client.post(UPLOAD, data={"source_id": "src-" + org[-2:],
                                           "report_key": "item_sales", "org_id": org},
                             files={"file": ("export.csv", body2, "text/csv")})
    assert sneaky.status_code == 404, ("a company named in the multipart BODY was honoured — the "
                                       "§CORE-64 shape is back, and with it a cross-tenant write "
                                       "vector: " + sneaky.text)


def test_an_empty_file_is_refused_in_words(wired, api_client):
    r = api_client.post(UPLOAD, data={"source_id": "src-01", "report_key": "item_sales",
                                      "org_id": HOUSE},
                        files={"file": ("empty.csv", io.BytesIO(b""), "text/csv")})
    assert r.status_code == 400 and "empty" in r.text.lower()


def test_a_source_belonging_to_another_tenant_is_not_found(wired, api_client):
    r = api_client.post(UPLOAD, data={"source_id": "src-b2", "report_key": "item_sales",
                                      "org_id": HOUSE},
                        files={"file": ("x.csv", _csv([["Category"], ["a"]]), "text/csv")})
    assert r.status_code == 404


def test_a_source_whose_kind_has_no_ingest_is_refused_with_the_reason(wired, api_client):
    """UPDATED 2026-12-07 (§COMMCALC-102): this door was POS-report-ONLY, and the refusal said so.
    It is now the DELIVERY REGISTRY's door — three connectors answer the same ingest contract and
    all three may be landed from a file — so the sentence names the kinds it accepts, derived from
    the registry rather than written out, and cannot go stale when a fourth feed is added.

    The BEHAVIOUR under test is unchanged and is what matters: a source of a kind with no ingest
    behind it is refused with 400 and told why, rather than having its file landed through some
    other feed's parser."""
    from app.modules.commcalc import router as _r
    wired.seed("commcalc.data_source",
               [{"org_id": HOUSE, "id": "src-other", "processor": "supply_vendor",
                 "label": "Vendor", "portal_reports": [], "portal_calibration": {}}])
    r = api_client.post(UPLOAD, data={"source_id": "src-other", "org_id": HOUSE},
                        files={"file": ("x.csv", _csv([["Category"], ["a"]]), "text/csv")})
    assert r.status_code == 400
    assert "not a kind whose reports can be landed from a file" in r.text
    for kind in _r._DELIVERY_INGESTS:
        assert kind in r.text, "the refusal names what it DOES accept, from the registry itself"
    assert "supply_vendor" not in r.text


# ═════ A MEASURE IN A COLUMN, AND A WORKBOOK ON THE WIRE (§COMMCALC-07.7) ════════════════════════
# The export a back-office portal emails is WIDE (one row per worker, each measure in its own column)
# and arrives as .xlsx. Before this, the first shape produced no rows at all and the second raised
# `_csv.Error` out of the csv reader — an uncaught 500 on this very door. Both are proved here
# THROUGH THE APP, for three tenants, because the pure tests cannot see either: one is the container
# the client puts on the wire, and the other is a declaration the ROUTER has to pass down.
#
# EACH TENANT DECLARES ITS OWN COLUMN NAMES, which is what makes the leak test armed. A default list
# of column names would be one tenant's vocabulary behind a house default — the 2026-10-30 class —
# so the test asserts that a tenant's file is unreadable under another tenant's declaration.
KPI_REPORT = "worker_kpi"
#: Per tenant: (money column, count column). Deliberately different words in each, and ORG_C's are
#: the house org's words with different capitalisation — so normalisation is proved not to be leakage.
KPI_COLS = {HOUSE: ("Margin", "Parcels"), ORG_B: ("Gross Profit", "Boxes"), ORG_C: ("margin", "parcels")}
KPI_MONEY = {HOUSE: 321.45, ORG_B: 654.32, ORG_C: 987.65}


def _kpi_calibration(org):
    money_col, count_col = KPI_COLS[org]
    return {KPI_REPORT: {
        "column_bindings": {"employee": "Worker", "business_date": "Day", "store_code": "Shop"},
        "metric_columns": [{"column": money_col, "measure": "amount", "label": CATS[org][0][1]},
                           {"column": count_col, "measure": "units", "label": CATS[org][0][1]}]}}


def _kpi_rows(org, *, day=DAY):
    money_col, count_col = KPI_COLS[org]
    return [["Worker", "Shop", "Day", money_col, count_col],
            [WHO[org], STORE[org], day, KPI_MONEY[org], 4],
            ["Total", "", day, KPI_MONEY[org], 4]]


def _workbook(rows):
    """A REAL .xlsx on the wire — the container the mail sweep and the browser actually deliver."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["Worker Scorecard"])          # the banner every back-office export prints
    for r in rows:
        ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


@pytest.fixture
def wired_kpi(wired):
    wired.seed("commcalc.data_source", [
        {"org_id": org, "id": "src-" + org[-2:], "processor": "pos_report", "label": "Portal",
         "portal_reports": [{"key": "item_sales", "label": "Item Sales"},
                            {"key": KPI_REPORT, "label": "Worker KPI"}],
         "portal_calibration": _kpi_calibration(org)}
        for org in ORGS])
    return wired


def _post_kpi(api_client, org, payload, *, source_org=None, name="Employee KPI.xlsx"):
    src = "src-" + (source_org or org)[-2:]
    return api_client.post(UPLOAD + "?org_id=" + org,
                           data={"source_id": src, "report_key": KPI_REPORT},
                           files={"file": (name, payload,
                                           "application/vnd.openxmlformats-officedocument."
                                           "spreadsheetml.sheet")})


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_workbook_whose_measures_are_columns_lands_for_every_tenant(wired_kpi, api_client, org):
    r = _post_kpi(api_client, org, _workbook(_kpi_rows(org)))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["delivered"] is True, out
    key = CATS[org][0][0]
    mine = [row for row in wired_kpi.rows("commcalc.portal_metric_day")
            if row.get("org_id") == org and row.get("report_key") == KPI_REPORT]
    assert {row["metric_key"] for row in mine} == {key}, mine
    assert sum(row["amount"] or 0 for row in mine) == KPI_MONEY[org], "the money column is money"
    assert sum(row["units"] or 0 for row in mine) == 4, "the count column is a count"
    assert {row["business_date"] for row in mine} == {DAY}
    assert {row["store_code"] for row in mine} == {STORE[org]}


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_the_exports_own_total_row_is_never_landed_as_a_worker(wired_kpi, api_client, org):
    """A WIDE total row carries the same date and every measure filled in, so landing it doubles the
    store's day. The long shape never had to refuse one: there, a total row has no date."""
    r = _post_kpi(api_client, org, _workbook(_kpi_rows(org)))
    assert r.status_code == 200, r.text
    mine = [row for row in wired_kpi.rows("commcalc.portal_metric_day")
            if row.get("org_id") == org and row.get("report_key") == KPI_REPORT]
    assert not any((row.get("employee_name") or "").strip().lower() == "total" for row in mine)
    assert sum(row["amount"] or 0 for row in mine) != KPI_MONEY[org] * 2, "the day was doubled"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_one_tenants_column_vocabulary_cannot_read_anothers_file(wired_kpi, api_client, org):
    """ARMED against the 2026-10-30 class. Each tenant's columns are its own words; a file written in
    a DIFFERENT tenant's words must read as nothing identified and SAY so — never fall back to
    another tenant's declaration, and never land a figure under this tenant."""
    stranger = next(o for o in ORGS if KPI_COLS[o][0] != KPI_COLS[org][0]
                    and KPI_COLS[o][0].lower() != KPI_COLS[org][0].lower())
    r = _post_kpi(api_client, org, _workbook(_kpi_rows(stranger)))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["delivered"] is False, "a file in another tenant's words must land nothing"
    assert out["warnings"], "and it must say so, rather than report a quiet zero"
    assert any(KPI_COLS[org][0] in w for w in out["warnings"]), \
        "the warning names the column THIS tenant declared and this file does not carry"
    landed = [row for row in wired_kpi.rows("commcalc.portal_metric_day")
              if row.get("org_id") == org and row.get("report_key") == KPI_REPORT]
    assert not landed


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_declaring_no_columns_leaves_the_long_shape_exactly_as_it_was(wired_kpi, api_client, org):
    """The declaration decides the shape, so a tenant that has declared none keeps today's reader."""
    wired_kpi.seed("commcalc.data_source", [
        {"org_id": o, "id": "src-" + o[-2:], "processor": "pos_report", "label": "Portal",
         "portal_reports": [{"key": "item_sales", "label": "Item Sales"}],
         "portal_calibration": {}} for o in ORGS])
    body = _csv([["Date", "Employee", "Category", "Quantity", "Net Sales"],
                 [DAY, WHO[org], CATS[org][0][1], 3, 150.0]])
    r = api_client.post(UPLOAD + "?org_id=" + org,
                        data={"source_id": "src-" + org[-2:], "report_key": "item_sales"},
                        files={"file": ("export.csv", body, "text/csv")})
    assert r.status_code == 200, r.text
    assert r.json()["rows_ingested"] == 1


def test_a_workbook_is_read_by_its_bytes_and_not_by_the_name_the_mail_client_gave_it(
        wired_kpi, api_client):
    """The attachment's filename is a label an exporter chose and a mail client may have rewritten;
    the first four bytes are what the reader will meet. `core/upload_format` (§CORE-20.10) is the
    same defect on the vision path — guessed from the name, 400 every time."""
    r = _post_kpi(api_client, HOUSE, _workbook(_kpi_rows(HOUSE)), name="attachment.dat")
    assert r.status_code == 200, r.text
    assert r.json()["delivered"] is True


# ═════ THE SAME REPORT, DELIVERED AS A PDF (owner 2026-12-03: "the email will come as a pdf") ═════
# A back-office report emailed as a PDF is an ordinary feed. Before §COMMCALC-07.7 the platform could
# read a PDF table in exactly ONE place — inline in the carrier-statement preview, keyed on the
# FILENAME — so no feed could read one. Proved here through the app, for every tenant, because what
# the client puts on the wire is precisely what a pure test cannot see.


def _pdf(rows):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
    t = Table([list(r) for r in rows])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=landscape(letter)).build([t])
    buf.seek(0)
    return buf


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_the_same_report_lands_when_it_arrives_as_a_pdf(wired_kpi, api_client, org):
    r = api_client.post(UPLOAD + "?org_id=" + org,
                        data={"source_id": "src-" + org[-2:], "report_key": KPI_REPORT},
                        files={"file": ("Employee KPI.pdf", _pdf(_kpi_rows(org)),
                                        "application/pdf")})
    assert r.status_code == 200, r.text
    assert r.json()["delivered"] is True, r.json()
    mine = [row for row in wired_kpi.rows("commcalc.portal_metric_day")
            if row.get("org_id") == org and row.get("report_key") == KPI_REPORT]
    assert {row["metric_key"] for row in mine} == {CATS[org][0][0]}, mine
    assert sum(row["amount"] or 0 for row in mine) == KPI_MONEY[org]
    assert sum(row["units"] or 0 for row in mine) == 4
    assert not any((row.get("employee_name") or "").strip().lower() == "total" for row in mine), \
        "the PDF's own total row would double the day"


def test_a_pdf_with_no_readable_table_lands_nothing_and_says_what_to_do_instead(
        wired_kpi, api_client):
    """A scan, or a table with no ruling lines, must read as NO TABLE — in words. An empty parse
    that looked like a quiet day is the one outcome a feed must never produce."""
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "An image of a report, with no table a reader can see.")
    c.save()
    buf.seek(0)
    r = api_client.post(UPLOAD + "?org_id=" + HOUSE,
                        data={"source_id": "src-01", "report_key": KPI_REPORT},
                        files={"file": ("scan.pdf", buf, "application/pdf")})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["delivered"] is False and out.get("rows_ingested", 0) == 0
    assert out["warnings"], "an empty parse is never a green tick"


# ═════ THE PLATFORM FETCHES IT FROM THE EMAIL (owner 2026-12-03) ═════════════════════════════════
# *"the platform will fecth from the email"*. The sweeps could deliver a fetched file only to a
# BUILT-IN upload type or a registered custom sheet; a report declared on a POS-report login is
# neither, so an emailed back-office report either matched no rule and sat in the inbox or was
# captured as rows nothing measures. The transport was the only thing missing — the §COMMCALC-77
# finding in the other direction — so these tests drive `_run_email_sweep` itself with a fake
# mailbox and assert the figures land through the SAME ingest the pull and the upload door use.
SWEEP_DAY = "2026-10-22"


@pytest.fixture
def mailbox(monkeypatch, wired_kpi):
    """A mailbox that hands the sweep one attachment per tenant. The IMAP layer is replaced — not
    the routing, the dedup, the journal or the ingest, which is what is under test."""
    from app.modules.commcalc import router as commcalc_router
    wired_kpi.seed("commcalc.email_sweep_config", [
        {"org_id": org, "account": "default", "imap_host": "imap.example.test",
         "username": "feeds@example.test", "password": "x", "mailbox": "INBOX",
         "enabled": True, "since_days": 7, "patterns": []}
        for org in ORGS])
    wired_kpi.seed("commcalc.email_processed", [])
    delivered = {}

    def _fetch(cfg, already, unrouted=None, superseded=None):
        from app.modules.commcalc.ftp_sweep import match_upload_type
        payload, org = delivered["bytes"], delivered["org"]
        name = delivered["name"]
        ut = match_upload_type(name, cfg.get("patterns") or [])
        if not ut:
            if unrouted is not None:
                unrouted.append({"name": name})
            return []
        return [{"name": name, "size": len(payload), "bytes": payload, "upload_type": ut,
                 "message_id": "<msg-%s>" % org}]

    monkeypatch.setattr("app.modules.commcalc.email_sweep.fetch_new_attachments", _fetch)
    monkeypatch.setattr(commcalc_router, "sb", lambda: wired_kpi, raising=False)
    return wired_kpi, delivered, commcalc_router


def _kpi_pdf_rows(org):
    money_col, count_col = KPI_COLS[org]
    return [["Worker", "Shop", "Day", money_col, count_col],
            [WHO[org], STORE[org], SWEEP_DAY, KPI_MONEY[org], 4],
            ["Total", "", SWEEP_DAY, KPI_MONEY[org], 4]]


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_an_emailed_report_lands_measured_without_anybody_uploading_it(mailbox, org):
    """THE OWNER'S ACTUAL ASK, end to end: the sweep fetches it, the filename is matched by a glob
    DERIVED from the declared report (no hand-written rule), and the figures land in the measured
    table — not in the generic capture table."""
    import asyncio

    db, delivered, rtr = mailbox
    delivered.update({"bytes": _pdf(_kpi_pdf_rows(org)).getvalue(), "org": org,
                      "name": "Worker KPI 2026-10-22.pdf"})
    out = asyncio.get_event_loop().run_until_complete(rtr._run_email_sweep(org))
    assert out.get("ok") is not False, out
    files = out.get("files") or []
    assert files, out
    assert files[0]["status"] == "ok", files
    assert files[0]["rows_saved"] > 0, files
    mine = [row for row in db.rows("commcalc.portal_metric_day")
            if row.get("org_id") == org and row.get("report_key") == KPI_REPORT]
    assert {row["metric_key"] for row in mine} == {CATS[org][0][0]}, mine
    assert sum(row["amount"] or 0 for row in mine) == KPI_MONEY[org]
    assert not any((row.get("employee_name") or "").strip().lower() == "total" for row in mine)
    assert not [r for r in db.rows("commcalc.raw_custom_import") or []
                if r.get("org_id") == org], "it must be MEASURED, not merely captured"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_swept_file_whose_columns_do_not_match_is_journalled_as_empty_and_retried(mailbox, org):
    """An empty parse is never a green tick AND never terminal: a mapping corrected tomorrow must
    ingest on the next sweep rather than be skipped forever as already seen."""
    import asyncio

    db, delivered, rtr = mailbox
    stranger = next(o for o in ORGS if KPI_COLS[o][0].lower() != KPI_COLS[org][0].lower())
    delivered.update({"bytes": _pdf(_kpi_pdf_rows(stranger)).getvalue(), "org": org,
                      "name": "Worker KPI 2026-10-22.pdf"})
    out = asyncio.get_event_loop().run_until_complete(rtr._run_email_sweep(org))
    files = out.get("files") or []
    assert files and files[0]["status"] == "empty", out
    assert files[0]["terminal"] is False, "it must be retried once the mapping is fixed"
    assert files[0]["detail"], "and it must say what was wrong"
    assert not [row for row in db.rows("commcalc.portal_metric_day")
                if row.get("org_id") == org and row.get("report_key") == KPI_REPORT]


def test_two_sources_declaring_one_report_name_are_refused_rather_than_guessed(mailbox):
    """"Which source does this attachment belong to" has no answer then, and landing it under
    whichever row came back first would attribute one store's figures to another."""
    import asyncio

    db, delivered, rtr = mailbox
    db.seed("commcalc.data_source", [
        {"org_id": HOUSE, "id": "src-01", "processor": "pos_report", "label": "Portal A",
         "portal_reports": [{"key": KPI_REPORT, "label": "Worker KPI"}],
         "portal_calibration": _kpi_calibration(HOUSE)},
        {"org_id": HOUSE, "id": "src-01b", "processor": "pos_report", "label": "Portal B",
         "portal_reports": [{"key": KPI_REPORT, "label": "Worker KPI"}],
         "portal_calibration": _kpi_calibration(HOUSE)}])
    delivered.update({"bytes": _pdf(_kpi_pdf_rows(HOUSE)).getvalue(), "org": HOUSE,
                      "name": "Worker KPI 2026-10-22.pdf"})
    out = asyncio.get_event_loop().run_until_complete(rtr._run_email_sweep(HOUSE))
    files = out.get("files") or []
    assert files and files[0]["status"] == "error", out
    assert "Two sources declare" in (files[0]["detail"] or ""), files
    assert not [row for row in db.rows("commcalc.portal_metric_day")
                if row.get("report_key") == KPI_REPORT]


# ════════════════════════════════════════════════════════════════════════════════════════════════
# WHAT A DECLARED REPORT MAY CAPTURE (security pass 2026-12-03, §CORE-67)
#
# The three tests above are about a declaration being MEASURED. These are about it not quietly
# taking somebody else's file, which became possible the moment a declaration started deriving
# filename rules. Each one is driven through the REAL `_run_email_sweep` with the real matcher, so
# it measures routing rather than restating it.


def test_a_report_named_like_a_core_feed_cannot_take_that_feeds_file(mailbox):
    """A report LABELLED 'Sales' derived the glob '*sales*', and derived rules used to be tried
    before the built-in core-feed fallbacks — so `My Sales Transaction Details.xlsx` stopped
    reaching `daily_sales`. The feed answers 'empty'/non-terminal, is re-attempted every sweep
    forever, and nothing reads as a failure: a money feed dark behind a configuration niggle."""
    import asyncio

    db, delivered, rtr = mailbox
    db.seed("commcalc.data_source", [
        {"org_id": HOUSE, "id": "src-sales", "processor": "pos_report", "label": "Portal A",
         "portal_reports": [{"key": "sales_kpi", "label": "Sales"}],
         "portal_calibration": _kpi_calibration(HOUSE)}])
    delivered.update({"bytes": b"Date,Rep\n2026-10-22,A\n", "org": HOUSE,
                      "name": "My Sales Transaction Details.xlsx"})
    out = asyncio.get_event_loop().run_until_complete(rtr._run_email_sweep(HOUSE))
    routed = [(f.get("name"), f.get("upload_type")) for f in (out.get("files") or [])]
    assert not [u for _n, u in routed if u == "sales_kpi"], (
        "the declared report must not have captured the sales feed's file: %r" % (routed,))
    assert rtr._report_name_glob("Sales") == "", (
        "and the cause is fixed at the one home: a name this weak derives no rule at all")


def test_a_report_key_that_shadows_a_platform_feed_never_intercepts_it(mailbox):
    """A report key is a free-form slug, so a report labelled 'Daily Sales' has key `daily_sales` —
    which IS a built-in upload type. `_deliver_to_portal_report` is asked BEFORE `upload_file`, so
    without the guard every attachment the tenant's OWN explicit rule sends to the sales feed would
    be diverted away from the sales ingest."""
    routes = {"daily_sales": {"src": {"id": "s1", "processor": "pos_report"},
                              "spec": {"key": "daily_sales", "label": "Daily Sales"}}}
    _db, _delivered, rtr = mailbox
    assert rtr._deliver_to_portal_report(None, HOUSE, "daily_sales", b"x", routes) is None
    for builtin in rtr.BUILTIN_UPLOAD_TYPES:
        one = {builtin: {"src": {"id": "s1"}, "spec": {"key": builtin}}}
        assert rtr._deliver_to_portal_report(None, HOUSE, builtin, b"x", one) is None, builtin
    # ...and a key that is NOT the platform's still routes exactly as before.
    kpi = {KPI_REPORT: {"src": {"id": "s1", "processor": "pos_report"},
                        "spec": {"key": KPI_REPORT, "label": "Worker KPI"}}}
    assert rtr._deliver_to_portal_report(None, HOUSE, KPI_REPORT, b"", kpi) is not None


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_one_report_key_declared_twice_on_one_source_books_under_what_the_screen_shows(mailbox, org):
    """The clash test above refuses a key declared across TWO sources. Within ONE source the
    duplicate fell through: the editor and the workflow board showed the FIRST declaration while
    `report_specs` returned both, so the sweep ingested under the LAST. One category's money read as
    another's, on every tenant, with nothing to see.

    Measured per tenant, against each tenant's OWN categories, because the whole point is that the
    first declaration wins whatever the tenant's vocabulary happens to be."""
    import asyncio

    from app.modules.commcalc import pos_report_sweep as sweep
    from app.modules.commcalc import report_declaration as rd

    db, delivered, rtr = mailbox
    mine = CATS[org][0][0]
    # The SECOND declaration maps to a category this tenant has NOT declared. Every tenant here
    # declares at least one category and some declare only one, so a second DECLARED category is not
    # available on all three — and an undeclared one is the sharper fixture anyway: if the last
    # declaration won, the money would be booked under a word the tenant never chose.
    other = mine + "_not_declared"
    first = {"key": KPI_REPORT, "label": "KPI A", "line_map": {"GP": mine}}
    second = {"key": KPI_REPORT, "label": "KPI B", "line_map": {"GP": other}}
    db.seed("commcalc.data_source", [
        {"org_id": org, "id": "src-dup", "processor": "pos_report", "label": "Portal A",
         "portal_reports": [first, second],
         "portal_calibration": _kpi_calibration(org)}])
    src = next(r for r in db.rows("commcalc.data_source") if r.get("id") == "src-dup")
    shown = rd.rows(src)
    specs = sweep.report_specs("pos_report", src_row=src)
    assert len(shown) == 1 and len(specs) == 1, (shown, specs)
    assert specs[0]["label"] == shown[0]["label"] == "KPI A", (
        "the sweep must read the declaration a person was actually shown")
    assert specs[0].get("line_map") == {"GP": mine}, (
        "...so the mapping that books the money is the first one, not the last: %r"
        % (specs[0].get("line_map"),))
    # And the whole sweep still runs and measures, rather than refusing: one source declaring a key
    # twice is an editing slip, not the unanswerable "which source does this belong to".
    delivered.update({"bytes": _pdf(_kpi_pdf_rows(org)).getvalue(), "org": org,
                      "name": "Worker KPI 2026-10-22.pdf"})
    out = asyncio.get_event_loop().run_until_complete(rtr._run_email_sweep(org))
    files = out.get("files") or []
    assert files and files[0]["status"] == "ok", out
    landed = {row["metric_key"] for row in db.rows("commcalc.portal_metric_day")
              if row.get("org_id") == org and row.get("report_key") == KPI_REPORT}
    assert landed == {CATS[org][0][0]}, landed
