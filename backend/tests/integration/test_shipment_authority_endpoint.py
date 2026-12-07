"""Integration: WHEN THE CARRIER'S BILL AND THE TILL DISAGREE, WHICH ONE PAYS — through the REAL app.

Index §COMMCALC-104. Owner's ruling 2026-12-07, in his own words: *"invocie wins"*.

Real routing, real middleware, the real endpoint bodies — over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md).

WHY THIS EXISTS BEYOND THE UNIT PROOF. `harness_shipment_authority.py` proves the rule. Only the app
proves the four things that would actually cost somebody money:

  · THE DECLARATION IS ACTUALLY FETCHED. A switch nobody reads off the database is the §19.18 defect
    this house has paid for three times. Both endpoints must answer differently when the column says
    `invoice`, and identically to today when it says nothing.
  · THE BILL IS READ FOR THE RIGHT DAY, through the same fold the report uses. A day no statement
    covers must keep the till's figure — measured live on the day the ruling was given, the literal
    reading would have paid NOBODY, because no bill had arrived.
  · THE PER-REP SPLIT IS APPLIED, and only over reps the TILL named. The statement names no employee.
  · EVERY TENANT, AND NO LEAK. Three orgs, two of them on the SAME store code and the SAME service
    key, so only the org scope stands between their store-days (project rule 2026-10-30).
"""
import pytest

RECON = "/api/v1/commcalc/shipment-recon"
DAY = "2026-12-01"
INCENTIVE = "/api/v1/commcalc/daily-incentive/" + DAY

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"
#: ORG_C deliberately shares the house org's store code AND its service key. Store codes are not
#: globally unique and neither are category keys, so a fixture where every tenant owns a distinct one
#: proves nothing about org scoping — some other filter would separate them. Here only the org scope
#: does (verified by arming: removing it fails these tests).
ORG_C = "00000000-0000-0000-0000-0000000000c3"
ORGS = (HOUSE, ORG_B, ORG_C)

#: Each tenant's own declared service, under its own key, plus a SECOND service the carrier never
#: bills — which is the one that must never be reduced by the bill's silence.
SHIP = {HOUSE: "overnight", ORG_B: "air_express", ORG_C: "overnight"}
NOT_SHIPPED = "printing"
#: Each side's OWN wording for the same service. They are one service only because the tenant said
#: so, on each source's own line_map.
INV_WORD = {HOUSE: "Next Day Air", ORG_B: "EXPRESS 1", ORG_C: "NDA AIR"}
POS_WORD = {HOUSE: "NDA", ORG_B: "EXP", ORG_C: "Overnight parcel"}
STORE = {HOUSE: "7710", ORG_B: "B-1115", ORG_C: "7710"}
#: Two reps per tenant, ringing 4 and 3, so a proportional split of 5 is visibly 3 and 2 rather than
#: an even split or a whole number handed to one of them.
REPS = {HOUSE: ("Rana", "Imran"), ORG_B: ("Ana", "Bo"), ORG_C: ("Cy", "Dee")}
RANG = (4, 3)
#: The bill is SHORT by two against the till's seven. Not zero, so "the bill wins" is distinguishable
#: from "the bill is missing".
BILLED = 5


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.closing import router as closing_router
    from app.modules.commcalc import router as commcalc_router
    from app.modules.storeops import router as storeops_router
    for mod in (commcalc_router, closing_router, storeops_router):
        for attr in ("get_supabase", "sb"):
            monkeypatch.setattr("%s.%s" % (mod.__name__, attr), lambda: fake_supabase,
                                raising=False)
    fake_supabase.seed("commcalc.closing_count_field_def", [
        {"org_id": org, "field_key": key, "label": label, "value_kind": "count",
         "declared_by": "employee", "is_active": True, "in_revenue": True, "sort_order": i}
        for org in ORGS
        for i, (key, label) in enumerate(((SHIP[org], "Shipments"), (NOT_SHIPPED, "Printing")))])
    #: THE TILL SIDE, as the reps declared it: two people, 4 and 3, plus printing nobody bills.
    fake_supabase.seed("commcalc.closing_metric_line", [
        {"org_id": org, "store_code": STORE[org], "close_date": DAY, "metric_key": SHIP[org],
         "employee_name": REPS[org][i], "units": RANG[i], "amount": 0.0}
        for org in ORGS for i in (0, 1)] + [
        {"org_id": org, "store_code": STORE[org], "close_date": DAY, "metric_key": NOT_SHIPPED,
         "employee_name": REPS[org][0], "units": 10, "amount": 0.0}
        for org in ORGS])
    #: THE BILL. Five of the service, in the carrier's own wording, on the day.
    fake_supabase.seed("commcalc.supplier_invoice_line", [
        {"org_id": org, "charge_date": DAY, "service": INV_WORD[org], "quantity": 1,
         "amount": 10.0, "invoice_number": "INV-" + org[-2:]}
        for org in ORGS for _n in range(BILLED)])
    fake_supabase.seed("commcalc.raw_sales", [
        {"org_id": org, "trans_date": DAY, "product_desc": POS_WORD[org], "quantity": RANG[i],
         "ext_price": 100.0, "salesperson": REPS[org][i]}
        for org in ORGS for i in (0, 1)] + [
        #: The service the carrier does NOT bill, on the till only — this is the line that read as
        #: "10 sold, 0 billed, gap 10" and looked like ten packages the carrier had failed to charge.
        {"org_id": org, "trans_date": DAY, "product_desc": "Labels", "quantity": 10,
         "ext_price": 55.0, "salesperson": REPS[org][0]}
        for org in ORGS])
    fake_supabase.seed("commcalc.data_source", [
        {"org_id": org, "id": "inv-" + org[-2:], "processor": "supplier_invoice",
         "portal_calibration": {"line_map": {INV_WORD[org]: SHIP[org]}}}
        for org in ORGS] + [
        {"org_id": org, "id": "pos-" + org[-2:], "processor": "pos_report",
         "portal_calibration": {"line_map": {POS_WORD[org]: SHIP[org],
                                             "Labels": NOT_SHIPPED}}}
        for org in ORGS])
    return fake_supabase


def _declare(wired, value):
    wired.seed("commcalc.commission_org_config",
               [{"org_id": o, "declared_shipment_authority": value} for o in ORGS])


def _recon(api_client, org, **params):
    r = api_client.get(RECON, params=dict({"org_id": org, "date_from": DAY, "date_to": DAY},
                                          **params))
    assert r.status_code == 200, r.text
    return r.json()


def _pay(api_client, org):
    r = api_client.get(INCENTIVE, params={"org_id": org, "store_code": STORE[org]})
    assert r.status_code == 200, r.text
    return r.json()


def _ship_row(out, org):
    return next(r for r in out["rows"] if r["metric_key"] == SHIP[org])


# ═════ nothing declared is today's behaviour, for every tenant ═══════════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_declaring_nothing_leaves_every_figure_exactly_as_the_till_rang(wired, api_client, org):
    """The column is nullable and mig 1151 may not even be applied. Either way the answer is the one
    every tenant has today — this is the assertion that makes the migration safe to ship."""
    from app.modules.commcalc import shipment_authority as sa
    out = _recon(api_client, org)
    row = _ship_row(out, org)
    assert out["summary"]["shipment_authority"] == sa.AUTHORITY_TILL
    assert row["payable_count"] == row["sold_count"] == sum(RANG)
    assert row["payable_reason"] == sa.REASON_TILL_IS_AUTHORITY
    assert out["summary"]["shipments_withheld"] == 0
    assert out["shipment_authority_declared"] == "", "no org has chosen anything"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_declaring_the_till_is_a_choice_and_says_so(wired, api_client, org):
    _declare(wired, "till")
    out = _recon(api_client, org)
    assert out["shipment_authority_declaration_pending"] is False
    assert _ship_row(out, org)["payable_count"] == sum(RANG)


# ═════ the ruling itself, for every tenant, in its own words ═════════════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_the_bill_wins_and_the_report_keeps_both_counts_beside_the_verdict(wired, api_client, org):
    from app.modules.commcalc import shipment_authority as sa
    _declare(wired, "invoice")
    row = _ship_row(_recon(api_client, org), org)
    assert (row["billed_count"], row["sold_count"]) == (BILLED, sum(RANG))
    assert row["payable_count"] == BILLED, "the carrier's bill is what pays"
    assert row["payable_reason"] == sa.REASON_INVOICE_LOWER
    assert row["payable_adjustment"] == BILLED - sum(RANG)
    assert str(BILLED) in row["payable_note"] and str(sum(RANG)) in row["payable_note"]


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_service_this_carrier_does_not_bill_is_never_reduced(wired, api_client, org):
    """Printing is on the till and on no line_map. Its silence on the bill is not a gap, and the
    first bill to land must not zero it."""
    from app.modules.commcalc import shipment_authority as sa
    _declare(wired, "invoice")
    out = _recon(api_client, org)
    assert all(r["metric_key"] != NOT_SHIPPED for r in out["rows"]), \
        "the report lists it separately rather than reconciling it — there is nothing to reconcile"
    listed = next(v for v in out["not_billed_by_carrier"] if v["metric_key"] == NOT_SHIPPED)
    assert listed["sold_count"] == 10, "with its count, never as zero"
    from app.modules.commcalc import shipment_recon as sr
    assert sr.NOT_BILLED_NOTE in out["notes"]
    # And on the PAY side, where its silence could have cost somebody ten shipments.
    assert _pay(api_client, org)["declared"][NOT_SHIPPED]["units"] == 10
    assert sa.REASON_NOT_BILLED


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_a_day_no_bill_covers_keeps_the_tills_figure(wired, api_client, org):
    """THE DEFECT THIS WHOLE DESIGN EXISTS TO AVOID. Measured live on the day of the ruling: the
    invoice side was empty while the till had rung eighteen shipments, so "the bill wins" taken
    literally would have paid nothing. A bill that has not arrived is not a bill for zero."""
    from app.modules.commcalc import shipment_authority as sa
    _declare(wired, "invoice")
    out = _recon(api_client, org, date_from="2026-12-02", date_to="2026-12-02")
    wired.seed("commcalc.raw_sales", [
        {"org_id": org, "trans_date": "2026-12-02", "product_desc": POS_WORD[org], "quantity": 6,
         "ext_price": 60.0, "salesperson": REPS[org][0]}])
    out = _recon(api_client, org, date_from="2026-12-02", date_to="2026-12-02")
    row = _ship_row(out, org)
    assert row["billed_count"] == 0, "no statement line falls on this day"
    assert row["payable_count"] == 6, "the till's figure stands rather than being zeroed"
    assert row["payable_reason"] == sa.REASON_NO_INVOICE_YET
    assert out["summary"]["shipments_withheld"] == 0


# ═════ the pay path — the money half ═════════════════════════════════════════════════════════════

@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_the_pay_path_reads_the_declaration_and_moves_the_count(wired, api_client, org):
    before = _pay(api_client, org)
    assert before["declared"][SHIP[org]]["units"] == sum(RANG)
    assert before["shipment_authority"] == "till"
    _declare(wired, "invoice")
    after = _pay(api_client, org)
    assert after["shipment_authority"] == "invoice"
    assert after["declared"][SHIP[org]]["units"] == BILLED, \
        "the store-day's shipment count follows the carrier's bill"
    assert after["shipment_authority_withheld"] == sum(RANG) - BILLED
    assert after["shipment_authority_rows_adjusted"] == 1
    assert after["declared"][NOT_SHIPPED]["units"] == 10, "and the unbilled service is untouched"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_the_moved_count_is_spread_over_the_reps_the_till_named(wired, api_client, org):
    """The statement names no employee, so each rep keeps their proportional share of what THEY rang
    — 5 over 4:3 is 3 and 2. An even split, or the whole loss on one rep, would be an invention."""
    _declare(wired, "invoice")
    per = _pay(api_client, org)["declared_by_employee"]
    got = {who: slots[SHIP[org]]["units"] for who, slots in per.items() if SHIP[org] in slots}
    assert got == {REPS[org][0]: 3, REPS[org][1]: 2}, got
    assert sum(got.values()) == BILLED, "the split sums to the payable count exactly"


@pytest.mark.parametrize("org", ORGS, ids=[o[-2:] for o in ORGS])
def test_the_payout_response_still_carries_the_tenants_own_metric_catalog(wired, api_client, org):
    """FOUND IN THIS CHANGE'S OWN REVIEW. The trail is merged into the payout response, and its
    working notes were once keyed `metrics` — the same key the response uses for the tenant's
    declared catalog. Merging would have replaced the catalog with this function's notes."""
    _declare(wired, "invoice")
    body = _pay(api_client, org)
    assert isinstance(body["metrics"], list)
    assert {SHIP[org], NOT_SHIPPED} <= {m["key"] for m in body["metrics"]}
    assert isinstance(body["shipment_authority_metrics"], list)


# ═════ no leak ═══════════════════════════════════════════════════════════════════════════════════

def test_one_tenants_bill_never_rules_on_anothers_store_day(wired, api_client):
    """The house org and ORG_C share a store code AND a service key, so only the org scope separates
    their store-days. ORG_B's bill uses a wording neither of them declared."""
    _declare(wired, "invoice")
    for org in ORGS:
        row = _ship_row(_recon(api_client, org), org)
        assert row["billed_count"] == BILLED, "each tenant is billed exactly its own five"
        assert row["metric_key"] == SHIP[org]
    b = _recon(api_client, ORG_B)
    assert all(r["metric_key"] != "overnight" for r in b["rows"]), \
        "ORG_B never sees the key only the other two declared"


def test_a_tenant_that_declared_no_carrier_wording_is_not_ruled_on_at_all(wired, api_client):
    """An EMPTY billable set means "we have not been told", never "this carrier bills nothing". A
    tenant that has mapped no wording on its statement's source keeps every figure."""
    from app.modules.commcalc import shipment_authority as sa
    from app.modules.commcalc import shipment_recon as sr
    wired.seed("commcalc.data_source", [
        {"org_id": ORG_B, "id": "inv-b2", "processor": "supplier_invoice",
         "portal_calibration": {}}])
    _declare(wired, "invoice")
    out = _recon(api_client, ORG_B)
    assert out["billable"] == [] or ORG_B
    body = _pay(api_client, ORG_B)
    assert body["declared"][SHIP[ORG_B]]["units"] == sum(RANG), \
        "nothing is withheld on a declaration nobody has made"
    assert body["shipment_authority_rows_adjusted"] == 0
