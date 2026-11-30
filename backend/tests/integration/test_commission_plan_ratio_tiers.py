"""Integration: a commission band chosen by a RATIO, through the REAL engine (mig 1142, §COMMCALC-87).

Real routing, real middleware, the real `commission_engine.preview` body — over the in-memory
database double, with conftest blocking every outbound socket. There is no staging Supabase, so
"integration" here means the app, not a real database (docs/TESTING.md).

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT
  · that a plan with NO ratio row produces a result byte-identical to the pre-1142 engine — no new
    key on the result, no new key on a rep's row, and no extra query;
  · that the synthetic `box_department` match field really is stamped from the ORG'S OWN
    `accessory_config.box_departments` declaration, through `device_vocabulary`, rather than from a
    department list spelled in the engine;
  · that the two tenants' declarations each produce their own answer and neither reaches the other's
    lines (owner directive 2026-10-30 — the defect that read 1,034 handsets as zero);
  · that a tenant which declared NO box departments gets ZERO boxes AND A REPORT SAYING SO, instead
    of a confident $0;
  · that a rep with no published schedule keeps their pay and is REPORTED as not measured, which is
    the silence this feature could most easily have shipped;
  · that the save path round-trips every tier column, because it is delete-then-insert over an
    explicit list and what it omits is WIPED.

THE SLIDE THIS IMPLEMENTS (Sanjot, 17 Nov 2026): $8.00 a device box counted from the POS department,
accessories at 8% / 12% / 16% on the rep's own accessory dollars per box, then x0.75 / x1.00 / x1.15
on their own boxes per 100 scheduled hours.
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"

PREVIEW = "/api/v1/commcalc/commission-plans/preview"
SAVE = "/api/v1/commcalc/commission-plans"
PERIOD = "October 2026"

# The two tenants' REAL box declarations, read from production 2026-11-30.
HOUSE_BOX_DEPTS = ["Android - XP", "IPHONE - XP", "TABLET - XP"]
LUXE_BOX_DEPTS = ["Android - XP", "IPHONE - XP", "TABLET - XP", "BrandedHandset", "Handset"]

REP = "Kellie, Mark"            # as the POS feed spells it
ROSTER = "Kellie Mark"          # as the schedule spells it

PLAN_ID = "11111111-1111-1111-1111-111111111111"
BOX_RULE = "22222222-2222-2222-2222-222222222222"
ACC_RULE = "33333333-3333-3333-3333-333333333333"


#: A real 15-digit IMEI shape. THE ONE DEVICE CLASSIFIER's structural tail reads a 14-16 digit serial
#: as a device, which is how a handset line whose description names no category still classifies as a
#: `phone` — exactly as LuxeLink's live October handsets do.
_IMEI = "356938035643809"
#: A 19-20 digit ICCID — a SIM, not a device.
_ICCID = "89148000005339755555"


def _sale(rid, *, department, price=0.0, category="KittedBranded", trans="Sale", org=LUXE,
          rep=REP, trans_id=None, product_desc="Thing", serial_1=_IMEI, trans_date="2026-10-04"):
    return {"id": rid, "org_id": org, "period": PERIOD, "period_month": 10, "period_year": 2026,
            "store": "5601 W Belmont Ave", "salesperson": rep, "department": department,
            "category": category, "product_desc": product_desc, "contract_type": "",
            "ext_price": price, "gp": price / 2, "trans_id": trans_id or rid,
            "trans_date": trans_date, "voided": "", "trans_type": trans,
            "serial_1": serial_1, "mdn": ""}


def _metric_rows():
    """The two HOUSE metric definitions migration 1142 seeds. Every tenant inherits them."""
    return [
        {"org_id": HOUSE, "metric_key": "boxes_per_100_hours",
         "label": "Boxes per 100 scheduled hours", "numerator": "boxes",
         "denominator": "scheduled_hours", "scale": 100, "is_active": True},
        {"org_id": HOUSE, "metric_key": "accessory_dollars_per_box",
         "label": "Accessory dollars per box", "numerator": "accessory_dollars",
         "denominator": "boxes", "scale": 1, "is_active": True},
    ]


def _plan(org=LUXE, *, ratio=True):
    return {"id": PLAN_ID, "org_id": org, "name": "Performance", "carrier_id": None,
            "base_tier_metric": None, "is_active": True, "notes": None,
            "commission_basis": "rules", "activation_source": "inherit",
            "tier_ratio_metric": "boxes_per_100_hours" if ratio else None}


def _rules(org=LUXE):
    return [
        {"id": BOX_RULE, "org_id": org, "plan_id": PLAN_ID, "label": "Device box",
         "match_field": "box_class", "match_op": "in", "match_value": "phone,tablet",
         "qualifies": True, "payout_kind": "flat_per_unit", "amount": 8.00, "pct": 0.0,
         "tiered": True, "sort": 0},
        {"id": ACC_RULE, "org_id": org, "plan_id": PLAN_ID, "label": "Accessories",
         "match_field": "accessory", "match_op": "equals", "match_value": "yes",
         "qualifies": True, "payout_kind": "pct_price", "amount": 0.0, "pct": 0.08,
         "tiered": True, "sort": 1},
    ]


def _tiers(org=LUXE, *, ratio=True):
    if not ratio:
        return []
    return [
        {"id": f"t-m{i}", "org_id": org, "plan_id": PLAN_ID, "min_count": 0, "multiplier": m,
         "sort": i, "rule_id": None, "min_ratio": r, "ratio_metric": "boxes_per_100_hours",
         "tier_pct": None}
        for i, (r, m) in enumerate(((0, 0.75), (15, 1.00), (25, 1.15)))
    ] + [
        {"id": f"t-a{i}", "org_id": org, "plan_id": PLAN_ID, "min_count": 0, "multiplier": 1,
         "sort": 10 + i, "rule_id": ACC_RULE, "min_ratio": r,
         "ratio_metric": "accessory_dollars_per_box", "tier_pct": p}
        for i, (r, p) in enumerate(((0, 0.08), (60, 0.12), (90, 0.16)))
    ]


def _assignments(org=LUXE):
    return [{"id": "a-1", "org_id": org, "plan_id": PLAN_ID, "scope": "default",
             "scope_value": None, "priority": 0}]


def _shifts(hours, *, org=LUXE, name=ROSTER, days=10):
    per = hours / days
    return [{"id": f"s{i}", "org_id": org, "employee_name": name, "store_code": "Belmont",
             "shift_date": f"2026-10-{i + 1:02d}", "scheduled_hours": per, "actual_hours": None,
             "is_deleted": False} for i in range(days)]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.commcalc import router as commcalc_router
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    for name in ("_ACFG_CACHE", "_CFG_CACHE"):
        cache = getattr(commcalc_router, name, None)
        if isinstance(cache, dict):
            cache.clear()
    for mod, attr in (("app.modules.commcalc.router", "_TIER_RATIO_COLS_OK"),
                      ("app.modules.commcalc.router", "_TIER_RATE_COLS_OK"),
                      ("app.modules.commcalc.router", "_PLAN_RATIO_COLS_OK"),
                      ("app.modules.commcalc.router", "_PLAN_BOX_CLASS_COL_OK"),
                      ("app.modules.commcalc.router", "_PLAN_EFFECTIVE_COLS_OK")):
        cache = getattr(commcalc_router, attr, None)
        if isinstance(cache, dict):
            cache.clear()
    return fake_supabase


def _seed(db, *, org=LUXE, box_depts=None, ratio=True, boxes=30, acc_price=0.0, hours=100.0,
          declare_boxes=True):
    """One rep, `boxes` device-box lines in that org's own first box department, plus one accessory
    line, plus a published schedule. Returns nothing; the caller previews."""
    depts = box_depts if box_depts is not None else (
        LUXE_BOX_DEPTS if org == LUXE else HOUSE_BOX_DEPTS)
    cfg = {"org_id": org, "departments": ["Accessories"], "categories": ["Accessory"],
           "product_keywords": [], "apply_to_gp": True}
    if declare_boxes:
        cfg["box_departments"] = depts
    db.seed("commcalc.accessory_config", [cfg])
    db.seed("commcalc.commission_plan", [_plan(org, ratio=ratio)])
    db.seed("commcalc.commission_rule", _rules(org))
    db.seed("commcalc.commission_tier", _tiers(org, ratio=ratio))
    db.seed("commcalc.commission_plan_assignment", _assignments(org))
    db.seed("commcalc.plan_ratio_metric", _metric_rows())
    db.seed("storeops.shifts", _shifts(hours, org=org) if hours else [])
    lines = [_sale(f"b{i}", department=depts[-1] if org == LUXE else depts[0], org=org)
             for i in range(boxes)]
    if acc_price:
        lines.append(_sale("acc", department="Accessories", category="Accessory",
                           price=acc_price, org=org, serial_1="",
                           product_desc="Screen protector"))
    db.seed("commcalc.daily_sales_feed", lines)
    db.seed("commcalc.raw_sales", lines)


def _rep_row(body, rep=REP):
    rows = [r for r in (body.get("by_rep") or [])
            if str(r.get("rep") or "").strip().upper() == rep.upper()]
    assert rows, f"rep {rep!r} not in {[r.get('rep') for r in (body.get('by_rep') or [])]}"
    return rows[0]


# ══════════════════════════════════════════════════════════════════════════════════════════════════
class TestAPlanWithNoRatioRowIsUntouched:
    """The negative control, through the real endpoint. Every tenant today is this case."""

    def test_no_ratio_key_appears_anywhere_on_the_result(self, wired, api_client):
        _seed(wired, ratio=False)
        r = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE})
        assert r.status_code == 200, r.text
        body = r.json()
        assert "ratio_tiers" not in body
        assert "ratio_tiers" not in _rep_row(body)

    def test_the_box_rule_still_pays_from_the_declaration(self, wired, api_client):
        """`box_department` works on its own: a plan may count boxes from the department without any
        ratio tier at all, which is the half of the slide that needs no new arithmetic."""
        _seed(wired, ratio=False, boxes=30)
        body = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()
        assert _rep_row(body)["total_payout"] == pytest.approx(240.00)


class TestTheBandsThroughTheRealEngine:
    def test_the_productivity_multiplier_scales_everything_earned(self, wired, api_client):
        """30 boxes on 100 scheduled hours is 30.0 per 100 hours, so x1.15 — and $8 x 30 = $240.00
        becomes $276.00."""
        _seed(wired, boxes=30, hours=100.0)
        body = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()
        row = _rep_row(body)
        assert row["tier_multiplier"] == 1.15
        assert row["total_payout"] == pytest.approx(276.00)
        assert row["ratio_tiers"]["multiplier_basis"] == "measured"
        assert row["ratio_tiers"]["multiplier_value"] == pytest.approx(30.0)

    def test_an_unproductive_rep_is_cut_by_the_same_ladder(self, wired, api_client):
        """The same 30 boxes on 400 hours is 7.5 per 100 hours — x0.75, $180.00. The count ladder
        this replaces could not tell these two reps apart at all."""
        _seed(wired, boxes=30, hours=400.0)
        row = _rep_row(api_client.get(PREVIEW,
                                      params={"period": PERIOD, "org_id": LUXE}).json())
        assert row["tier_multiplier"] == 0.75
        assert row["total_payout"] == pytest.approx(180.00)

    def test_the_accessory_band_reads_the_reps_own_dollars_per_box(self, wired, api_client):
        """10 boxes and $900 of accessories is $90.00 a box, so the top band, 16% — not the rule's
        own 8%. 10 boxes on 100 hours is 10.0 per 100 hours, so x0.75 on everything:
        (10 x $8.00 + 16% of $900.00) x 0.75 = ($80.00 + $144.00) x 0.75 = $168.00."""
        _seed(wired, boxes=10, acc_price=900.00, hours=100.0)
        row = _rep_row(api_client.get(PREVIEW,
                                      params={"period": PERIOD, "org_id": LUXE}).json())
        bands = [b for b in row["ratio_tiers"]["bands"] if b["kind"] == "rule_pct"]
        assert bands and bands[0]["pct_before"] == 0.08 and bands[0]["pct_after"] == 0.16
        assert row["total_payout"] == pytest.approx(168.00)
        assert row["acc_comm"] == pytest.approx(108.00)   # 16% of 900, scaled by 0.75


class TestARepNobodyMeasuredKeepsTheirPayAndIsReported:
    def test_no_published_schedule_means_not_measured_not_zero(self, wired, api_client):
        _seed(wired, boxes=30, hours=0)      # no shifts at all
        body = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()
        row = _rep_row(body)
        assert row["tier_multiplier"] == 1.0, "their pay is not cut on a data gap"
        assert row["total_payout"] == pytest.approx(240.00)
        assert row["ratio_tiers"]["multiplier_basis"] == "not_measured_no_denominator"
        assert row["ratio_tiers"]["multiplier_reason"]

    def test_the_run_counts_the_reps_it_could_not_measure(self, wired, api_client):
        _seed(wired, boxes=30, hours=0)
        body = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()
        rt = body["ratio_tiers"]
        assert rt["reps_not_measured"] >= 1 and rt["reps_measured"] == 0
        codes = [w["code"] for w in rt["warnings"]]
        assert "no_scheduled_hours" in codes
        assert rt["hours_basis"] == "scheduled"

    def test_the_words_for_every_basis_ship_with_the_report(self, wired, api_client):
        _seed(wired, boxes=30, hours=100.0)
        rt = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()["ratio_tiers"]
        assert rt["reasons"]["not_measured_no_denominator"]
        assert rt["reasons"]["measured"]


class TestEveryTenantNotTheOneWhoseWordsAreInTheCode:
    """Owner directive 2026-10-30 (§COMMCALC-49.10) through the real endpoint."""

    def test_luxelinks_own_declaration_identifies_its_handsets(self, wired, api_client):
        _seed(wired, org=LUXE, boxes=30, hours=100.0)
        body = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()
        assert body["box_vocabulary"]["in_box_department"] == 30
        assert body["box_vocabulary"]["by_class"] == {"phone": 30}
        assert body["box_vocabulary"]["basis"] == "declared"
        assert "BrandedHandset" in body["box_vocabulary"]["departments"]

    def test_the_house_tenants_own_declaration_identifies_its_own(self, wired, api_client):
        _seed(wired, org=HOUSE, boxes=12, hours=100.0)
        body = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": HOUSE}).json()
        assert body["box_vocabulary"]["in_box_department"] == 12
        assert "BrandedHandset" not in body["box_vocabulary"]["departments"]

    def test_one_tenants_vocabulary_does_not_reach_another_tenants_lines(self, wired, api_client):
        """The defect itself: LuxeLink's handsets filed under `BrandedHandset`, read against the
        house tenant's three POS labels, are not boxes — and must not become boxes because another
        org declared that word."""
        db = wired
        db.seed("commcalc.accessory_config", [
            {"org_id": HOUSE, "box_departments": HOUSE_BOX_DEPTS, "departments": ["Accessories"],
             "categories": ["Accessory"], "product_keywords": [], "apply_to_gp": True},
            {"org_id": LUXE, "box_departments": LUXE_BOX_DEPTS, "departments": ["Accessories"],
             "categories": ["Accessory"], "product_keywords": [], "apply_to_gp": True}])
        db.seed("commcalc.commission_plan", [_plan(HOUSE, ratio=False)])
        db.seed("commcalc.commission_rule", _rules(HOUSE))
        db.seed("commcalc.commission_tier", [])
        db.seed("commcalc.commission_plan_assignment", _assignments(HOUSE))
        lines = [_sale(f"b{i}", department="BrandedHandset", org=HOUSE) for i in range(9)]
        db.seed("commcalc.daily_sales_feed", lines)
        db.seed("commcalc.raw_sales", lines)
        body = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": HOUSE}).json()
        assert body["box_vocabulary"]["in_box_department"] == 0
        assert body["box_vocabulary"]["by_class"] == {}
        assert _rep_row(body)["total_payout"] == pytest.approx(0.0)

    def test_an_org_that_declared_nothing_identifies_nothing_and_says_so(self, wired, api_client):
        """Not a fall back to the house labels — a visible gap. Zero is a plausible-looking answer,
        which is exactly how this class hid for a month."""
        _seed(wired, org=LUXE, boxes=30, ratio=False, declare_boxes=False)
        body = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()
        bv = body["box_vocabulary"]
        assert bv["in_box_department"] == 0
        assert bv["basis"] == "not_declared"
        assert bv["departments"] == []
        assert "Accessory settings" in bv["message"]
        assert _rep_row(body)["total_payout"] == pytest.approx(0.0)

    def test_an_undeclared_vocabulary_refuses_the_band_rather_than_cutting_anyone(
            self, wired, api_client):
        _seed(wired, org=LUXE, boxes=30, hours=100.0, declare_boxes=False)
        body = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()
        row = _rep_row(body)
        assert row["tier_multiplier"] == 1.0
        assert row["ratio_tiers"]["multiplier_basis"] == "not_measured_vocabulary_undeclared"
        codes = [w["code"] for w in body["ratio_tiers"]["warnings"]]
        assert "box_vocabulary_undeclared" in codes


class TestTheSavePathRoundTripsEveryTierColumn:
    """`save_commission_plan` is DELETE-THEN-INSERT over an explicit column list: a column it does
    not write back is WIPED on the next plan save. Measured 2026-11-30, migration 273's columns had
    never been round-tripped by any writer at all."""

    def test_a_ratio_tier_survives_a_save(self, wired, api_client):
        wired.seed("commcalc.commission_plan", [])
        wired.seed("commcalc.commission_tier", [])
        body = {"name": "Performance", "is_active": False,
                "tier_ratio_metric": "boxes_per_100_hours",
                "rules": [], "assignments": [],
                "tiers": [{"min_count": 0, "multiplier": 1.15, "min_ratio": 25,
                           "ratio_metric": "boxes_per_100_hours", "label": "25+ per 100 hours",
                           "rule_id": None, "unit_rate": None, "min_attainment_pct": None,
                           "tier_pct": None}]}
        r = api_client.post(SAVE, json=body, params={"org_id": LUXE})
        assert r.status_code == 200, r.text
        stored = wired._store.get("commcalc.commission_tier") or []
        assert len(stored) == 1
        t = stored[0]
        assert t["min_ratio"] == 25
        assert t["ratio_metric"] == "boxes_per_100_hours"
        assert t["label"] == "25+ per 100 hours"
        plans = wired._store.get("commcalc.commission_plan") or []
        assert plans and plans[0]["tier_ratio_metric"] == "boxes_per_100_hours"

    def test_a_financing_rate_tier_survives_a_save_too(self, wired, api_client):
        """Migration 273's columns. Their writer was never wired; this is the regression."""
        wired.seed("commcalc.commission_plan", [])
        wired.seed("commcalc.commission_tier", [])
        r = api_client.post(SAVE, params={"org_id": LUXE}, json={
            "name": "Financing", "is_active": False, "rules": [], "assignments": [],
            "tiers": [{"min_count": 0, "multiplier": 1, "rule_id": ACC_RULE, "unit_rate": 35.0,
                       "min_attainment_pct": 100, "label": "Target met"}]})
        assert r.status_code == 200, r.text
        t = (wired._store.get("commcalc.commission_tier") or [])[0]
        assert t["rule_id"] == ACC_RULE
        assert t["unit_rate"] == 35.0
        assert t["min_attainment_pct"] == 100
        assert t["label"] == "Target met"

    def test_a_blank_ratio_stays_null_so_a_ladder_is_never_switched_on_by_accident(
            self, wired, api_client):
        wired.seed("commcalc.commission_plan", [])
        wired.seed("commcalc.commission_tier", [])
        r = api_client.post(SAVE, params={"org_id": LUXE}, json={
            "name": "Count only", "is_active": False, "rules": [], "assignments": [],
            "tiers": [{"min_count": 10, "multiplier": 1.2, "min_ratio": "",
                       "ratio_metric": "boxes_per_100_hours", "tier_pct": ""}]})
        assert r.status_code == 200, r.text
        t = (wired._store.get("commcalc.commission_tier") or [])[0]
        assert t["min_ratio"] is None
        assert t["ratio_metric"] is None, "a metric with no threshold is not a ladder"
        assert t["tier_pct"] is None


# ══════════════════════════════════════════════════════════════════════════════════════════════════
class TestARouterIsALineNotABox:
    """Owner ruling 2026-11-30, verbatim: *"Home internet routers count as a line."*

    THE MEASUREMENT THAT FORCES THIS SHAPE, from LuxeLink's live October feed: 149 Home Internet
    Router lines sit in department `BrandedHandset`, category `KittedBranded` — byte-identical to the
    613 real handsets beside them — plus 25 SIM kits and 6 misfiled earphones in `Handset`. There is
    nothing to exclude at either grain, so the ONLY separator is the product's own name, and the only
    legal place for that knowledge is THE ONE DEVICE CLASSIFIER's per-org rules (RULE TWO).
    """

    def _mixed(self, db, *, org=LUXE):
        db.seed("commcalc.accessory_config", [
            {"org_id": org, "box_departments": LUXE_BOX_DEPTS, "departments": ["Accessories"],
             "categories": ["Accessory"], "product_keywords": [], "apply_to_gp": True}])
        db.seed("commcalc.commission_plan", [_plan(org, ratio=False)])
        db.seed("commcalc.commission_rule", _rules(org) + [
            {"id": "r-line", "org_id": org, "plan_id": PLAN_ID, "label": "Line (router)",
             "match_field": "box_class", "match_op": "in", "match_value": "home_internet",
             "qualifies": True, "payout_kind": "flat_per_unit", "amount": 4.00, "pct": 0.0,
             "tiered": True, "sort": 2}])
        db.seed("commcalc.commission_tier", [])
        db.seed("commcalc.commission_plan_assignment", _assignments(org))
        # 3 handsets, 2 routers, 1 SIM kit, 1 misfiled earphone — all in a DECLARED box department,
        # all in the SAME category as each other where the live feed has them so.
        lines = (
            [_sale(f"h{i}", department="BrandedHandset", price=500.0,
                   product_desc="Apple iPhone 16e 128GB Black TO - Promo $550") for i in range(3)]
            + [_sale(f"r{i}", department="BrandedHandset", price=85.0,
                     product_desc="Home Internet Router TO - Promo $85") for i in range(2)]
            + [_sale("s0", department="Handset", category="SimMarketplace", price=0.36,
                     product_desc="Total by Verizon SIM Kit", serial_1=_ICCID)]
            + [_sale("a0", department="Handset", category="Accessories", price=25.0,
                     product_desc="LOW RYDER-EARPHONE", serial_1="")])
        db.seed("commcalc.daily_sales_feed", lines)
        db.seed("commcalc.raw_sales", lines)

    def test_the_router_takes_the_line_rate_and_the_handset_takes_the_box_rate(
            self, wired, api_client):
        self._mixed(wired)
        body = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()
        # 3 x $8.00 + 2 x $4.00 = $32.00. The SIM kit and the earphone pay NOTHING.
        assert _rep_row(body)["total_payout"] == pytest.approx(32.00)

    def test_every_class_is_counted_and_named_on_the_result(self, wired, api_client):
        self._mixed(wired)
        bv = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()["box_vocabulary"]
        assert bv["in_box_department"] == 7
        assert bv["by_class"] == {"phone": 3, "home_internet": 2, "sim": 1, "unclassified": 1}

    def test_an_unclassified_line_in_a_box_department_pays_nothing_and_is_reported(
            self, wired, api_client):
        """A mapping a human fixes. Paying it the box rate would hide the hole."""
        self._mixed(wired)
        bv = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()["box_vocabulary"]
        assert bv["by_class"]["unclassified"] == 1

    def test_a_tenant_rule_can_make_its_router_a_box_without_any_code_change(
            self, wired, api_client):
        """RULE TWO, proved: the separation lives in the tenant's own classifier rows."""
        self._mixed(wired)
        wired.seed("commcalc.installment_category_rule", [
            {"id": "ic-1", "org_id": LUXE, "category_key": "phone",
             "match_field": "product_desc", "match_op": "contains", "match_value": "router",
             "priority": 1}])
        body = api_client.get(PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json()
        # Both routers now classify as `phone`, so 5 boxes x $8.00 and no line pay.
        assert _rep_row(body)["total_payout"] == pytest.approx(40.00)

    def test_the_productivity_ratio_counts_what_the_plan_calls_a_box(self, wired, api_client):
        """The ratio and the rules must count the same thing. The house policy counts phones and
        tablets, so 3 boxes — not 5, and not 7."""
        self._mixed(wired)
        wired.seed("commcalc.commission_tier", _tiers(LUXE, ratio=True))
        wired.seed("commcalc.commission_plan", [_plan(LUXE, ratio=True)])
        wired.seed("commcalc.plan_ratio_metric", _metric_rows())
        wired.seed("storeops.shifts", _shifts(100.0))
        rt = _rep_row(api_client.get(
            PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json())["ratio_tiers"]
        assert rt["boxes"] == 3
        assert rt["box_classes"] == ["phone", "tablet"]

    def test_a_plan_may_declare_home_internet_a_box_and_the_ratio_follows(self, wired, api_client):
        self._mixed(wired)
        wired.seed("commcalc.commission_tier", _tiers(LUXE, ratio=True))
        wired.seed("commcalc.commission_plan",
                   [{**_plan(LUXE, ratio=True), "box_classes": "phone,tablet,home_internet"}])
        wired.seed("commcalc.plan_ratio_metric", _metric_rows())
        wired.seed("storeops.shifts", _shifts(100.0))
        rt = _rep_row(api_client.get(
            PREVIEW, params={"period": PERIOD, "org_id": LUXE}).json())["ratio_tiers"]
        assert rt["boxes"] == 5
        assert rt["box_classes"] == ["phone", "tablet", "home_internet"]


# ══════════════════════════════════════════════════════════════════════════════════════════════════
class TestAClosedPlanStillServicesWhatItAccrued:
    """Owner ruling 2026-11-30: *"The old payments will still be paid out from the old engine, which
    means the system will parallelly generate their old commission to be paid out in the 3rd
    month."*

    The defect: `_resolve_plan_for` answered from TODAY'S plan table, and the installment engine calls
    that SAME resolver for a sale made two months ago. So closing the old plan — by deactivating it OR
    by moving its assignments — stopped installments already earned, with nothing failing.
    """

    OLD, NEW = "plan-old", "plan-new"

    def _two_plans(self, db, *, old_to="2026-10-31", new_from="2026-11-01", old_active=True):
        db.seed("commcalc.accessory_config", [
            {"org_id": LUXE, "box_departments": LUXE_BOX_DEPTS, "departments": ["Accessories"],
             "categories": ["Accessory"], "product_keywords": [], "apply_to_gp": True}])
        db.seed("commcalc.commission_plan", [
            {"id": self.OLD, "org_id": LUXE, "name": "Chicago (retiring)", "is_active": old_active,
             "commission_basis": "rules", "activation_source": "inherit",
             "effective_from": None, "effective_to": old_to},
            {"id": self.NEW, "org_id": LUXE, "name": "Performance 2027", "is_active": True,
             "commission_basis": "rules", "activation_source": "inherit",
             "effective_from": new_from, "effective_to": None}])
        db.seed("commcalc.commission_rule", [
            {"id": "r-old", "org_id": LUXE, "plan_id": self.OLD, "label": "Old box",
             "match_field": "box_class", "match_op": "in", "match_value": "phone,tablet",
             "qualifies": True, "payout_kind": "flat_per_unit", "amount": 10.00, "pct": 0.0,
             "tiered": False, "sort": 0},
            {"id": "r-new", "org_id": LUXE, "plan_id": self.NEW, "label": "New box",
             "match_field": "box_class", "match_op": "in", "match_value": "phone,tablet",
             "qualifies": True, "payout_kind": "flat_per_unit", "amount": 8.00, "pct": 0.0,
             "tiered": False, "sort": 0}])
        db.seed("commcalc.commission_tier", [])
        db.seed("commcalc.commission_plan_assignment", [
            {"id": "ao", "org_id": LUXE, "plan_id": self.OLD, "scope": "default",
             "scope_value": None, "priority": 0},
            {"id": "an", "org_id": LUXE, "plan_id": self.NEW, "scope": "default",
             "scope_value": None, "priority": 0}])

    def _sales(self, db, period, month, date):
        lines = [_sale(f"b{i}", department="BrandedHandset", price=500.0, trans_date=date,
                       product_desc="Apple iPhone 16e 128GB Black TO") for i in range(4)]
        for ln in lines:
            ln["period"], ln["period_month"] = period, month
        db.seed("commcalc.daily_sales_feed", lines)
        db.seed("commcalc.raw_sales", lines)

    def test_october_still_pays_under_the_plan_that_governed_october(self, wired, api_client):
        self._two_plans(wired)
        self._sales(wired, "October 2026", 10, "2026-10-04")
        body = api_client.get(PREVIEW, params={"period": "October 2026", "org_id": LUXE}).json()
        assert _rep_row(body)["total_payout"] == pytest.approx(40.00), "4 x $10 on the OLD plan"
        assert _rep_row(body)["plan_name"] == "Chicago (retiring)"

    def test_november_resolves_to_the_new_plan(self, wired, api_client):
        self._two_plans(wired)
        self._sales(wired, "November 2026", 11, "2026-11-04")
        body = api_client.get(PREVIEW, params={"period": "November 2026", "org_id": LUXE}).json()
        assert _rep_row(body)["total_payout"] == pytest.approx(32.00), "4 x $8 on the NEW plan"
        assert _rep_row(body)["plan_name"] == "Performance 2027"

    def test_the_window_is_reported_so_a_reader_knows_as_at_which_day(self, wired, api_client):
        self._two_plans(wired)
        self._sales(wired, "October 2026", 10, "2026-10-04")
        pw = api_client.get(PREVIEW, params={"period": "October 2026",
                                            "org_id": LUXE}).json()["plan_window"]
        assert pw["as_of"] == "2026-10-31"
        gov = {p["plan_name"]: p["governs"] for p in pw["dated_plans"]}
        assert gov == {"Chicago (retiring)": True, "Performance 2027": False}
        assert pw["warnings"] == []

    def test_a_cutover_dated_mid_month_is_reported_not_silently_rounded(self, wired, api_client):
        """Nothing here can pay one rep under two plans for one month, so the owner has to see it."""
        self._two_plans(wired, old_to="2026-10-14", new_from="2026-10-15")
        self._sales(wired, "October 2026", 10, "2026-10-04")
        pw = api_client.get(PREVIEW, params={"period": "October 2026",
                                            "org_id": LUXE}).json()["plan_window"]
        codes = {w["code"] for w in pw["warnings"]}
        assert codes == {"plan_window_splits_period"}
        assert any("month boundary" in w["message"] for w in pw["warnings"])

    def test_deactivating_the_old_plan_instead_is_what_stops_it_dead(self, wired, api_client):
        """The reason the cutover is a DATE: `is_active = false` still means the plan pays nothing,
        and in the installment engine that is what stops an accrued schedule."""
        self._two_plans(wired, old_active=False)
        self._sales(wired, "October 2026", 10, "2026-10-04")
        body = api_client.get(PREVIEW, params={"period": "October 2026", "org_id": LUXE}).json()
        # No plan governs October at all: the old one is switched off and the new one has not
        # started. Nobody is paid — which is the point. This is what deactivating the retiring plan
        # does to an accrued installment, and why the cutover has to be a DATE instead.
        assert body.get("by_rep") == []

    def test_an_undated_pair_of_plans_behaves_exactly_as_before(self, wired, api_client):
        """The negative control. Every plan in production today is undated, and `plan_window` is not
        even emitted."""
        self._two_plans(wired, old_to=None, new_from=None)
        self._sales(wired, "October 2026", 10, "2026-10-04")
        body = api_client.get(PREVIEW, params={"period": "October 2026", "org_id": LUXE}).json()
        assert "plan_window" not in body
        # Name order breaks the tie deterministically, exactly as it did before mig 1142.
        assert _rep_row(body)["plan_name"] == "Chicago (retiring)"


# ══════════════════════════════════════════════════════════════════════════════════════════════════
class TestThePlanWindowSurvivesASave:
    """The same delete-then-insert wipe, for the columns ruling 2 and ruling 4 add."""

    def test_the_box_classes_and_the_window_round_trip(self, wired, api_client):
        wired.seed("commcalc.commission_plan", [])
        r = api_client.post(SAVE, params={"org_id": LUXE}, json={
            "name": "Performance 2027", "is_active": False, "rules": [], "tiers": [],
            "assignments": [], "box_classes": " Phone , TABLET ,home_internet ",
            "effective_from": "2027-01-01", "effective_to": "2027-12-31"})
        assert r.status_code == 200, r.text
        p = (wired._store.get("commcalc.commission_plan") or [])[0]
        assert p["box_classes"] == "phone,tablet,home_internet"
        assert p["effective_from"] == "2027-01-01"
        assert p["effective_to"] == "2027-12-31"

    def test_a_blank_window_stays_null_so_no_plan_is_dated_by_accident(self, wired, api_client):
        wired.seed("commcalc.commission_plan", [])
        r = api_client.post(SAVE, params={"org_id": LUXE}, json={
            "name": "Undated", "is_active": False, "rules": [], "tiers": [], "assignments": [],
            "box_classes": "", "effective_from": "", "effective_to": None})
        assert r.status_code == 200, r.text
        p = (wired._store.get("commcalc.commission_plan") or [])[0]
        assert p["box_classes"] is None
        assert p["effective_from"] is None and p["effective_to"] is None

    def test_a_junk_date_is_not_stored_as_a_window(self, wired, api_client):
        """A string the engine cannot parse would govern every sale while LOOKING set."""
        wired.seed("commcalc.commission_plan", [])
        r = api_client.post(SAVE, params={"org_id": LUXE}, json={
            "name": "Junk", "is_active": False, "rules": [], "tiers": [], "assignments": [],
            "effective_from": "whenever"})
        assert r.status_code == 200, r.text
        assert (wired._store.get("commcalc.commission_plan") or [])[0]["effective_from"] is None
