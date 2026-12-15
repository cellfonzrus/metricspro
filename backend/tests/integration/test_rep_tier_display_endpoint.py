"""Integration: the REAL /rep-tier-targets endpoint serves the composed tier answer (§COMMCALC-116).

OWNER 2026-12-09: *"teh rep commision is showing 100% as thier tier on luxelink it shoudl show
whioch accessory tier they fall under and which activatiomn tier they fall under till todays date
... and the employee dashboard shoudl show them how far they are from reaching teh top tier"*.

Real routing, real middleware, the real `commission_engine.preview` body, over the in-memory
database double with conftest blocking every outbound socket (docs/TESTING.md).

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT
  · that `tier_display` is actually STAMPED on the rows the endpoint serves, rather than written and
    left unwired — which is §19.18, the defect this repo has shipped four times;
  · that the stored `rep_commissions.tier` / `.tier_source` really are read and really do decide
    which of the three answers comes out — a plan tenant's 1.0 never becoming "100%";
  · that a KPI-tiered tenant's score survives the repair (owner 2026-10-30: every feature, and every
    repair, is for every tenant);
  · that the TOP-band box targets are served beside the next-band ones, and are None exactly where
    `plan_tier_targets` refuses them;
  · that a tenant whose plan declares no bands gets the no-bands sentence and NOT the other tenant's
    ladder;
  · (OWNER DIRECTIVE 2026-12-14) that the COUNT — how many more boxes, and how many in total on this
    rep's own scheduled hours — travels ON THE BAND the employee dashboard and the portal render,
    that the six rep-row fields DEREFERENCE it rather than computing it again, and that every
    refusal survives one layer further out.
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"

TARGETS = "/api/v1/commcalc/rep-tier-targets/October 2026"
PERIOD = "October 2026"

HOUSE_BOX_DEPTS = ["Android - XP", "IPHONE - XP", "TABLET - XP"]
LUXE_BOX_DEPTS = ["Android - XP", "IPHONE - XP", "TABLET - XP", "BrandedHandset", "Handset"]

REP = "Kellie, Mark"
ROSTER = "Kellie Mark"

PLAN_ID = "11111111-1111-1111-1111-111111111111"
BOX_RULE = "22222222-2222-2222-2222-222222222222"
ACC_RULE = "33333333-3333-3333-3333-333333333333"
_IMEI = "356938035643809"


def _sale(rid, *, department, price=0.0, category="KittedBranded", org=LUXE, rep=REP,
          product_desc="Thing", serial_1=_IMEI):
    return {"id": rid, "org_id": org, "period": PERIOD, "period_month": 10, "period_year": 2026,
            "store": "5601 W Belmont Ave", "salesperson": rep, "department": department,
            "category": category, "product_desc": product_desc, "contract_type": "",
            "ext_price": price, "gp": price / 2, "trans_id": rid,
            "trans_date": "2026-10-04", "voided": "", "trans_type": "Sale",
            "serial_1": serial_1, "mdn": ""}


def _metric_rows():
    return [
        {"org_id": HOUSE, "metric_key": "boxes_per_100_hours",
         "label": "Boxes per 100 scheduled hours", "numerator": "boxes",
         "denominator": "scheduled_hours", "scale": 100, "is_active": True},
        {"org_id": HOUSE, "metric_key": "accessory_dollars_per_box",
         "label": "Accessory dollars per box", "numerator": "accessory_dollars",
         "denominator": "boxes", "scale": 1, "is_active": True},
    ]


def _tiers(org, *, ratio=True):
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


def _shifts(hours, *, org, name=ROSTER, days=10):
    per = hours / days
    return [{"id": f"s{i}", "org_id": org, "employee_name": name, "store_code": "Belmont",
             "shift_date": f"2026-10-{i + 1:02d}", "scheduled_hours": per, "actual_hours": None,
             "is_deleted": False} for i in range(days)]


def _stored(org, *, tier, tier_source):
    """What Run Calculation leaves behind. A PLAN tenant's 1.0 is the not-applicable the owner saw
    printed as 100%; a KPI tenant's 0.75 is a real score."""
    return [{"id": f"rc-{org[:8]}", "org_id": org, "period": PERIOD, "period_month": 10,
             "period_year": 2026, "epay_salesperson": REP, "storeops_name": ROSTER,
             "store": "5601 W Belmont Ave", "tier": tier, "tier_source": tier_source,
             "subtotal": 0, "total_payout": 240.0}]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.commcalc import router as commcalc_router
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    for name in ("_ACFG_CACHE", "_CFG_CACHE"):
        cache = getattr(commcalc_router, name, None)
        if isinstance(cache, dict):
            cache.clear()
    for attr in ("_TIER_RATIO_COLS_OK", "_TIER_RATE_COLS_OK", "_PLAN_RATIO_COLS_OK",
                 "_PLAN_BOX_CLASS_COL_OK", "_PLAN_EFFECTIVE_COLS_OK"):
        cache = getattr(commcalc_router, attr, None)
        if isinstance(cache, dict):
            cache.clear()
    return fake_supabase


def _seed(db, *, org=LUXE, ratio=True, boxes=30, acc_price=0.0, hours=100.0,
          tier=1.0, tier_source="plan"):
    depts = LUXE_BOX_DEPTS if org == LUXE else HOUSE_BOX_DEPTS
    db.seed("commcalc.accessory_config", [
        {"org_id": org, "departments": ["Accessories"], "categories": ["Accessory"],
         "product_keywords": [], "apply_to_gp": True, "box_departments": depts}])
    db.seed("commcalc.commission_plan", [
        {"id": PLAN_ID, "org_id": org, "name": "Performance", "carrier_id": None,
         "base_tier_metric": None, "is_active": True, "notes": None,
         "commission_basis": "rules", "activation_source": "inherit",
         "tier_ratio_metric": "boxes_per_100_hours" if ratio else None}])
    db.seed("commcalc.commission_rule", [
        {"id": BOX_RULE, "org_id": org, "plan_id": PLAN_ID, "label": "Device box",
         "match_field": "box_class", "match_op": "in", "match_value": "phone,tablet",
         "qualifies": True, "payout_kind": "flat_per_unit", "amount": 8.00, "pct": 0.0,
         "tiered": True, "sort": 0},
        {"id": ACC_RULE, "org_id": org, "plan_id": PLAN_ID, "label": "Accessories",
         "match_field": "accessory", "match_op": "equals", "match_value": "yes",
         "qualifies": True, "payout_kind": "pct_price", "amount": 0.0, "pct": 0.08,
         "tiered": True, "sort": 1}])
    db.seed("commcalc.commission_tier", _tiers(org, ratio=ratio))
    db.seed("commcalc.commission_plan_assignment", [
        {"id": "a-1", "org_id": org, "plan_id": PLAN_ID, "scope": "default",
         "scope_value": None, "priority": 0}])
    db.seed("commcalc.plan_ratio_metric", _metric_rows())
    db.seed("storeops.shifts", _shifts(hours, org=org) if hours else [])
    db.seed("commcalc.rep_commissions", _stored(org, tier=tier, tier_source=tier_source))
    lines = [_sale(f"b{i}", department=depts[-1], org=org) for i in range(boxes)]
    if acc_price:
        lines.append(_sale("acc", department="Accessories", category="Accessory",
                           price=acc_price, org=org, serial_1="",
                           product_desc="Screen protector"))
    db.seed("commcalc.daily_sales_feed", lines)
    db.seed("commcalc.raw_sales", lines)


def _row(client, org=LUXE):
    r = client.get(TARGETS, params={"org_id": org})
    assert r.status_code == 200, r.text
    body = r.json()
    rows = [x for x in body["reps"] if str(x.get("rep") or "").upper() == REP.upper()]
    assert rows, f"{REP!r} not in {[x.get('rep') for x in body['reps']]}"
    return rows[0], body


# ══════════════════════════════════════════════════════════════════════════════════════════════════
class TestTheComposedAnswerIsActuallyServed:
    """A registry written and its callers left unwired is not a fix at all (CLAUDE.md §19.18)."""

    def test_every_served_row_carries_the_block(self, wired, api_client):
        _seed(wired, boxes=30, hours=100.0, acc_price=900.0)
        _, body = _row(api_client)
        assert body["reps"]
        assert all("tier_display" in r for r in body["reps"])

    def test_the_two_bands_the_owner_asked_for_are_both_named(self, wired, api_client):
        """30 boxes on 100 hours is 30.0 per 100 — the top productivity band. $900 over 30 boxes is
        $30 a box — the LOWEST accessory band. Two different bands, so a single number could not
        have said this."""
        _seed(wired, boxes=30, hours=100.0, acc_price=900.0)
        row, _ = _row(api_client)
        td = row["tier_display"]
        assert td["kind"] == "bands"
        assert [(b["what"], b["tier"], b["of"]) for b in td["bands"]] == [
            ("Boxes per 100 scheduled hours", 3, 3), ("Accessories", 1, 3)]
        assert td["bands"][0]["pays"] == 1.15 and td["bands"][0]["pays_with"] == "multiplier"
        assert td["bands"][1]["pays"] == 0.08 and td["bands"][1]["pays_with"] == "tier_pct"

    def test_the_stored_plan_tier_is_never_served_as_a_percentage(self, wired, api_client):
        """THE REPORTED DEFECT, through the endpoint."""
        _seed(wired, boxes=30, hours=100.0, tier=1.0, tier_source="plan")
        row, _ = _row(api_client)
        td = row["tier_display"]
        assert td["stored_tier"] == 1.0, "the column is read…"
        assert "100%" not in (td["badge"] + td["headline"]), "…and never printed as a score"

    def test_a_kpi_tiered_tenant_keeps_its_score(self, wired, api_client):
        """Same endpoint, same plan shape, a tenant whose stored tier IS a score."""
        _seed(wired, boxes=30, hours=100.0, tier=0.75, tier_source="dlar")
        row, _ = _row(api_client)
        assert row["tier_display"]["kind"] == "kpi"
        assert row["tier_display"]["badge"] == "75%"


class TestTheTopBandAndTheDistanceToIt:
    def test_the_top_band_box_target_is_served_beside_the_next_one(self, wired, api_client):
        """15 boxes on 100 hours is 15.0 — band 2 of 3. The top band is 25 per 100, so 25 boxes,
        and 10 more than they have."""
        _seed(wired, boxes=15, hours=100.0)
        row, _ = _row(api_client)
        assert row["standing"]["tier"] == 2
        assert row["boxes_for_top_tier"] == 25
        assert row["more_boxes_to_top"] == 10
        assert row["standing"]["at_top"] is False

    def test_a_rep_on_the_top_band_is_given_no_distance(self, wired, api_client):
        _seed(wired, boxes=30, hours=100.0)
        row, _ = _row(api_client)
        assert row["standing"]["at_top"] is True
        assert row["more_boxes_to_top"] is None, "0 would read as a target they have yet to hit"
        assert row["tier_display"]["bands"][0]["at_top"] is True

    def test_a_rep_with_no_schedule_gets_no_box_target_at_all(self, wired, api_client):
        """§COMMCALC-87.4: nothing is estimated in place of a measurement. A fabricated 'you need 7
        more boxes' off hours nobody recorded is worse than none."""
        _seed(wired, boxes=30, hours=0)
        row, _ = _row(api_client)
        assert row["boxes_for_top_tier"] is None
        assert row["more_boxes_to_top"] is None
        td = row["tier_display"]
        assert td["bands"][0]["measured"] is False and td["bands"][0]["tier"] is None
        assert "%" not in td["badge"]


class TestEveryTenantGetsItsOwnAnswer:
    def test_a_plan_with_no_bands_says_so_and_borrows_nobodys_ladder(self, wired, api_client):
        """Owner directive 2026-10-30: nothing declared means nothing identified, and the surface
        says so — never the other tenant's 15/25."""
        _seed(wired, ratio=False, boxes=30, hours=100.0)
        row, body = _row(api_client)
        td = row["tier_display"]
        assert td["kind"] == "no_ladder"
        assert td["bands"] == [] and "%" not in td["badge"]
        assert body["ladders"][0]["message"]

    def test_the_house_org_declaration_produces_the_house_orgs_own_bands(self, wired, api_client):
        """The same feature, measured against the OTHER tenant's own box departments."""
        _seed(wired, org=HOUSE, boxes=30, hours=100.0)
        row, _ = _row(api_client, org=HOUSE)
        assert row["tier_display"]["kind"] == "bands"
        assert row["tier_display"]["bands"][0]["tier"] == 3

    def test_one_tenants_stored_tier_cannot_be_read_from_the_others_request(self, wired,
                                                                           api_client):
        """The stored-tier read is org-scoped: LuxeLink's row must not answer a HOUSE request."""
        _seed(wired, org=LUXE, boxes=30, hours=100.0, tier=0.75, tier_source="dlar")
        _seed(wired, org=HOUSE, boxes=30, hours=100.0, tier=1.0, tier_source="plan")
        row, _ = _row(api_client, org=HOUSE)
        td = row["tier_display"]
        # NOT VACUOUS: the HOUSE row really was found and read, so "no 75%" is a statement about a
        # read that happened and not about one that silently returned nothing.
        assert td["stored_tier"] == 1.0 and td["tier_source"] == "plan"
        assert td["kind"] == "bands", "HOUSE must not inherit LuxeLink's 'dlar'"
        assert "75%" not in td["badge"]


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE COUNT IS ON THE BAND (OWNER DIRECTIVE 2026-12-14)
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# *"these targets should be shown in employee dashboards also"*, after *"how does the productivity
# per hour calculated in terms of numbers for easy understanding of sales reps rather than doing per
# hour"*. `/employee` and `/portal` render `tier_display.bands`, which carried RATIOS only, so a rep
# read "14.78 more to the top tier" while `/my/targets` — reading the rep ROW — told the same rep
# "21 more boxes". One question, two surfaces, two answers.
class TestTheBandCarriesTheCountNotJustTheRatio:
    def test_the_band_the_dashboard_renders_carries_how_many_more_boxes(self, wired, api_client):
        """15 boxes on 100 hours is 15.0 per 100 — band 2 of 3. The next band is 25 per 100, which
        on 100 scheduled hours is 25 boxes, 10 more than they have."""
        _seed(wired, boxes=15, hours=100.0)
        row, _ = _row(api_client)
        band = row["tier_display"]["bands"][0]
        assert band["units_for_next"] == 25
        assert band["more_units_needed"] == 10
        assert band["unit_kind"] == "boxes" and band["unit_noun"] == "boxes"
        assert band["denominator_kind"] == "scheduled_hours"
        assert band["denominator_value"] == 100.0

    def test_the_sentence_is_composed_by_the_server_so_no_surface_composes_one(self, wired,
                                                                              api_client):
        _seed(wired, boxes=15, hours=100.0)
        row, _ = _row(api_client)
        td = row["tier_display"]
        assert ("You need 10 more boxes (25 in total on 100 scheduled hours) to reach tier 3 of 3."
                == td["bands"][0]["count_sentence"])
        # …and the HEADLINE carries it, because the browser is not allowed to assemble it.
        assert "10 more boxes (25 in total on 100 scheduled hours)" in td["headline"]

    def test_the_rep_row_fields_dereference_the_band_rather_than_computing_it_again(self, wired,
                                                                                   api_client):
        """ONE FACT, ONE HOME, DEREFERENCED. If these ever disagree, two answers exist again."""
        _seed(wired, boxes=15, hours=100.0, acc_price=900.0)
        row, _ = _row(api_client)
        bands = {b.get("rule_id"): b for b in row["tier_display"]["bands"]}
        pw = bands[None]
        assert (row["boxes_for_next_tier"], row["more_boxes_needed"]) == (
            pw["units_for_next"], pw["more_units_needed"])
        assert (row["boxes_for_top_tier"], row["more_boxes_to_top"]) == (
            pw["units_for_top"], pw["more_units_to_top"])
        for rs in row["rule_standings"]:
            rb = bands[str(rs["rule_id"])]
            assert (rs["target_for_next"], rs["more_needed"]) == (
                rb["units_for_next"], rb["more_units_needed"])

    def test_the_rule_band_counts_accessory_dollars_and_never_calls_them_boxes(self, wired,
                                                                              api_client):
        """$900 over 15 boxes is $60 a box — band 2 of 3. The top band is $90 a box, which over 15
        boxes is $1,350, so $450 more. A field named `boxes_*` on this band would be a lie."""
        _seed(wired, boxes=15, hours=100.0, acc_price=900.0)
        row, _ = _row(api_client)
        acc = [b for b in row["tier_display"]["bands"] if b["kind"] == "rule_scoped"][0]
        assert acc["unit_kind"] == "accessory_dollars"
        assert acc["unit_noun"] == "accessory dollars"
        assert acc["denominator_kind"] == "boxes" and acc["denominator_value"] == 15
        assert acc["units_for_top"] == 1350 and acc["more_units_to_top"] == 450
        assert "more boxes" not in str(acc["count_sentence"])

    def test_a_rep_with_no_schedule_is_given_no_count_and_no_sentence(self, wired, api_client):
        """§COMMCALC-87.4 one layer further out: never a fabricated count, never a 0."""
        _seed(wired, boxes=30, hours=0)
        row, _ = _row(api_client)
        band = row["tier_display"]["bands"][0]
        assert all(band[k] is None for k in ("units_for_next", "more_units_needed",
                                            "units_for_top", "more_units_to_top"))
        assert band["count_sentence"] is None
        assert "more boxes" not in row["tier_display"]["headline"]

    def test_a_rep_on_the_top_band_has_no_distance_to_it(self, wired, api_client):
        _seed(wired, boxes=30, hours=100.0)
        row, _ = _row(api_client)
        band = row["tier_display"]["bands"][0]
        assert band["at_top"] is True
        assert band["more_units_to_top"] is None, "0 would read as a target they have yet to hit"
        assert band["count_sentence"] is None

    def test_a_tenant_with_no_ladder_is_given_no_count_from_anybody_elses_rows(self, wired,
                                                                              api_client):
        """Owner directive 2026-10-30. LuxeLink HAS the 15/25 ladder here; the house org declares
        none, and must be told so rather than handed LuxeLink's box targets."""
        _seed(wired, org=LUXE, boxes=30, hours=100.0)
        _seed(wired, org=HOUSE, ratio=False, boxes=30, hours=100.0)
        row, body = _row(api_client, org=HOUSE)
        td = row["tier_display"]
        assert td["kind"] == "no_ladder" and td["bands"] == []
        assert "more boxes" not in td["headline"] and "25" not in td["headline"]
        assert row["boxes_for_next_tier"] is None and row["more_boxes_needed"] is None
        assert body["ladders"][0]["message"]

    def test_each_tenants_count_comes_from_its_own_scheduled_hours(self, wired, api_client):
        """Same ladder, the OTHER tenant, different hours — so one tenant's count can never be the
        other's. The house rep works 200 hours; 25 per 100 is then 50 boxes, not the 25 LuxeLink's
        100-hour rep is asked for in the test above. (The two orgs are seeded one per test because
        the fixture shares a plan id; the cross-tenant NON-LEAK is asserted in the no-ladder test
        above and in `test_one_tenants_stored_tier_cannot_be_read_from_the_others_request`.)"""
        _seed(wired, org=HOUSE, boxes=15, hours=200.0)
        row, _ = _row(api_client, org=HOUSE)
        band = row["tier_display"]["bands"][0]
        assert band["denominator_value"] == 200.0
        assert band["units_for_next"] == 30, "15 per 100 over 200 scheduled hours"
        assert band["units_for_next"] != 25, "never the other tenant's answer at other hours"
        assert "200 scheduled hours" in str(band["count_sentence"])
        assert "100 scheduled hours" not in str(band["count_sentence"])

    def test_the_served_count_does_not_depend_on_the_request_text(self, wired, api_client):
        """IDOR-adjacent: narrowing the roster with `?rep=` is a manager's legitimate filter, and it
        must not change the ANSWER composed for that rep. For a SELF-scoped caller the argument is
        not consulted at all — the selector is the roster's own name for that login (§CORE-33.5),
        proved in `test_my_targets_is_the_viewers_own.py`."""
        _seed(wired, boxes=15, hours=100.0)
        plain, _ = _row(api_client)
        r = api_client.get(TARGETS, params={"org_id": LUXE, "rep": REP})
        assert r.status_code == 200, r.text
        rows = [x for x in r.json()["reps"] if str(x.get("rep") or "").upper() == REP.upper()]
        assert rows and rows[0]["tier_display"] == plain["tier_display"]
