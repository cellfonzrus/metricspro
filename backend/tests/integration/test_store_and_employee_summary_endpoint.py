"""Integration (§COMMCALC-126): total boxes reach both tabs of the store / employee summary, and the
"how far from target" columns are served from the homes that own the goal and the subtraction.

OWNER ASK 2026-12-15: *"Need a summary report on the app which gives an overview of total boxes , sum
of new activations , upgrades and accessories sold per store and a tab for employees filtered with
standard filters and how many activations away from target accessories and activations , filters
should have day range"*.

The harness proves the arithmetic with no DB at all. What only the WIRING can prove, and a pure
proof cannot:

  · ★ `boxes` survives the whole endpoint — the roll-up, the pinned TOTAL row and both tabs — for a
    company gating on its POS department AND for one whose devices are named in a `>>` category path,
    which read zero in silence until the cell pass started asking the gate's one home;
  · ★ the report SAYS what the box column rests on, so a company that has declared no box vocabulary
    reads "not declared" rather than a plausible 0 (owner directive 2026-10-30);
  · ★ the targets endpoint is a DEREFERENCE: the person half runs through the REAL
    `_prod_person_targets` fold over a real-shaped targets payload, so the goal this report prints is
    the one the productivity ranker and the Daily Targets page print;
  · ★ a store spelled one way in the feed and another on the roster finds its own goal (§58.10), and
    a person selling under a declared alias finds theirs (§COMMCALC-90.8) — on the SERVER, because a
    page guessing which strings match is the §COMMCALC-76.11 defect;
  · ★ when the targets read FAILS the columns say they could not be measured and the counts beside
    them are untouched — a blank that looks like "nothing to go" is the trap this class keeps setting.
"""
import pytest

HOUSE_ORG = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
SHEET_ORG = "f4f1c16e-2acf-4221-854a-c29a605754a7"
BARE_ORG = "11111111-2222-3333-4444-555555555555"
PERIOD = "July 2026"
TODAY = "2026-08-11"            # a CLOSED month: no MTD cut, so the numbers never drift with the clock

# Fixture data about real feed shapes (the permitted kind, CLAUDE.md) — never a vocabulary code reads.
HOUSE_DEPTS = ["Android - XP", "IPHONE - XP", "TABLET - XP"]
SHEET_DEPT = "Activations (Price Sheet)"
ROSTER_SPELLING = "1 S 60th St, Philadelphia"       # how the roster writes it
FEED_SPELLING = "1 S 60th street"                   # how the sales rows write the same store


def _line(day, store, rep, tid, *, dept, cat="", pd="Phone", ct="New Activation", ext=100.0):
    return {"store": store, "salesperson": rep, "trans_date": f"2026-07-{day:02d}", "trans_id": tid,
            "contract_type": ct, "department": dept, "category": cat, "ext_price": ext, "gp": 40.0,
            "product_desc": pd, "trans_type": "Sale", "voided": ""}


HOUSE_ROWS = [
    _line(2, FEED_SPELLING, "Ana", "T1", dept="IPHONE - XP"),
    _line(3, FEED_SPELLING, "Ana", "T2", dept="Android - XP"),
    _line(4, FEED_SPELLING, "ANA M", "T3", dept="IPHONE - XP"),      # a declared alias of the same person
    _line(9, FEED_SPELLING, "Ana", "T4", dept="Accessories", pd="Case", ct="", ext=50.0),
]
SHEET_ROWS = [
    _line(2, FEED_SPELLING, "Ana", "T1", dept=SHEET_DEPT, pd="APPLE IPHONE 16 PRO MAX",
          cat=">> … >> Cellular Equipment >> SmartPhones >> Apple"),
    _line(3, FEED_SPELLING, "Ana", "T2", dept=SHEET_DEPT, pd="New Activation Rate Plan",
          cat=">> … >> Verizon Wireless >> Rate Plans"),
]

#: Exactly the shape `GET /commcalc/targets/{period}/summary` serves, keyed on the ROSTER spelling.
SUMMARY = {"stores": [{
    "store_code": "B-60TH", "address": ROSTER_SPELLING, "market": "PA",
    "categories": {"activations": {"monthly": 50.0, "achieved_mtd": 3.0, "need": 47.0},
                   "accessories": {"monthly": 5000.0, "achieved_mtd": 50.0, "need": 4950.0}},
    # what `rep_target_breakdown` → `proportional_split` apportioned, under the roster's name
    "rep_targets": {"reps": [{"rep": "Ana Martinez", "targets": {"activations": 30.0,
                                                                 "accessories": 3000.0},
                              "basis": "measured", "reason": None, "scheduled_hours": 96.0},
                             {"rep": "Ben", "targets": {"activations": None, "accessories": None},
                              "basis": "not_measured_no_person_hours",
                              "reason": "no published shifts", "scheduled_hours": None}]},
    # the per-person achieved figures the same payload carries
    "reps": [{"rep": "Ana Martinez", "activations": 12.0, "accessories": 900.0},
             {"rep": "Ben", "activations": 4.0, "accessories": 0.0}],
}], "collective": {"categories": {
    "activations": {"unit": "count", "monthly": 50.0, "achieved_mtd": 3.0, "need": 47.0},
    "accessories": {"unit": "dollars", "monthly": 5000.0, "achieved_mtd": 50.0, "need": 4950.0}}}}

CATALOG = [{"metric_key": "activations", "unit": "count"},
           {"metric_key": "accessories", "unit": "dollars"}]


def _cfg_for(org):
    """What `_accessory_config` resolves for each company — the gate's two halves off ONE read."""
    declared = {HOUSE_ORG: HOUSE_DEPTS, SHEET_ORG: ["Cellular Equipment"], BARE_ORG: []}[org]
    field, op = (("category", "contains") if org == SHEET_ORG else ("department", "equals"))

    class _Cfg(dict):
        def __missing__(self, key):
            return [] if key.endswith(("_list", "_raw", "_rules")) else ""

    return _Cfg({
        # lower-cased, which is how `_is_accessory` compares a line's department
        "departments": {"accessories"}, "categories": set(), "products": set(),
        "box_departments": set(declared) or {"Android - XP", "IPHONE - XP", "TABLET - XP"},
        "box_departments_list": declared, "box_departments_declared": list(declared),
        "box_gate_field": field, "box_gate_op": op, "box_gate_refused": "",
        "box_count_buckets": set(), "box_count_buckets_list": [],
        "contract_type_map": {}, "activation_rules": [], "billpay_products": set(),
        "setup_fee_keywords": [],
    })


@pytest.fixture
def wired(monkeypatch):
    """The real endpoints over feeds and a targets payload we control. Every read is faked; every
    fold, bridge and subtraction under test is the real one."""
    from app.modules.account import statement_filter as SF
    from app.modules.commcalc import router as R

    state = {"org": HOUSE_ORG, "summary": SUMMARY, "raise_summary": False}

    def _rows(_client, org_id, _period, cols=None):
        return ([dict(r) for r in (SHEET_ROWS if org_id == SHEET_ORG else HOUSE_ROWS)],
                {"source": "raw_sales", "stores": 1})

    async def _summary(**kw):
        if state["raise_summary"]:
            raise RuntimeError("targets read failed")
        return state["summary"]

    monkeypatch.setattr(R, "sb", lambda: object(), raising=False)
    monkeypatch.setattr(R, "_sales_rows_union", _rows, raising=False)
    monkeypatch.setattr(R, "_accessory_config", lambda _c, org, *a, **k: _cfg_for(org), raising=False)
    monkeypatch.setattr(R, "get_targets_summary", _summary, raising=False)
    monkeypatch.setattr(R, "_target_catalog", lambda *a, **k: list(CATALOG), raising=False)
    # The company's DECLARED same-person links, and the roster's own store spellings.
    monkeypatch.setattr(R, "_rep_canon_map", lambda *a, **k: {"ANA": "Ana Martinez",
                                                              "ANA M": "Ana Martinez"}, raising=False)
    monkeypatch.setattr(SF, "store_filter_keys",
                        lambda *a, **k: {ROSTER_SPELLING.upper(): [ROSTER_SPELLING.upper(),
                                                                   FEED_SPELLING.upper(), "B-60TH"]},
                        raising=False)
    return state


def _mtd(api_client, org=HOUSE_ORG, **q):
    q.update({"org_id": org, "today": TODAY})
    r = api_client.get(f"/api/v1/commcalc/exec-mtd/{PERIOD}", params=q)
    assert r.status_code == 200, r.text
    return r.json()


def _targets(api_client, org=HOUSE_ORG, **q):
    q.update({"org_id": org, "today": TODAY})
    r = api_client.get(f"/api/v1/commcalc/exec-mtd/{PERIOD}/targets", params=q)
    assert r.status_code == 200, r.text
    return r.json()


# ══ ★ total boxes, on both tabs, through the whole endpoint ═════════════════════════════════════
def test_total_boxes_reach_both_tabs_and_both_total_rows(api_client, wired):
    body = _mtd(api_client)
    store = body["by_location"]["rows"][0]
    assert store["boxes"] == 3, "three device lines at one store are three boxes"
    assert body["by_location"]["total"]["boxes"] == 3
    assert body["by_employee"]["total"]["boxes"] == 3, (
        "the two tabs may not disagree about how many boxes were sold")
    assert sum(r["boxes"] for r in body["by_employee"]["rows"]) == 3
    # the figures this report already published are untouched
    assert body["by_location"]["total"]["acc_sales"] == 50.0
    assert body["by_location"]["total"]["total_activation"] == 3


def test_a_category_path_feed_counts_its_own_boxes(api_client, wired):
    """The company that read ZERO on 57,153 live rows. Its rate-plan line is still not a box."""
    body = _mtd(api_client, org=SHEET_ORG)
    assert body["by_location"]["total"]["boxes"] == 1, body["by_location"]["total"]
    assert body["box_vocabulary"]["field"] == "category"
    assert body["box_vocabulary"]["op"] == "contains"
    assert body["box_vocabulary"]["basis"] == "declared"


def test_a_company_that_declared_nothing_says_so_instead_of_reading_zero(api_client, wired):
    body = _mtd(api_client, org=BARE_ORG)
    assert body["box_vocabulary"]["basis"] == "not_declared"
    assert body["box_vocabulary"]["message"], "the surface needs words to print in place of a count"
    assert body["box_vocabulary"]["values"] == [], "it declared none, and that is what is reported"


# ══ ★ how far from target — the goal is the platform's, the subtraction is one home's ═══════════
def test_a_store_carries_its_own_goal_and_what_is_left_of_it(api_client, wired):
    body = _targets(api_client)
    cell = body["by_store"][ROSTER_SPELLING.upper()]
    assert cell["activations"] == {"goal": 50.0, "achieved": 3.0, "need": 47.0}
    assert cell["accessories"]["need"] == 4950.0, "in the unit that goal is declared in"
    # THE COMPANY'S WHOLE DECLARED AXIS, in its own words and units — the four built-ins here, and
    # a fifth category a company declares would travel the same way with no edit to this report.
    assert {"activations", "accessories"} <= set(body["categories"])
    assert body["units"]["activations"] == "count"
    assert body["units"]["accessories"] == "dollars"
    assert body["degraded"] is False
    assert "month" in body["basis"].lower(), "the column must state that a target is monthly"


def test_the_total_row_s_goal_is_the_roll_up_the_targets_report_already_publishes(api_client, wired):
    """The column has to add up to the figure at the bottom of it, so the bottom figure is the
    targets report's own `collective` roll-up rather than a second sum taken here."""
    body = _targets(api_client)
    assert body["totals"]["activations"]["goal"] == 50.0
    assert body["totals"]["activations"]["need"] == 47.0


def test_a_person_carries_their_own_apportioned_goal_and_how_far_they_are_from_it(api_client, wired):
    body = _targets(api_client)
    ana = body["by_employee"]["ANA MARTINEZ"]
    assert ana["activations"]["goal"] == 30.0, "their share of the store's goal, not the store's goal"
    assert ana["activations"]["achieved"] == 12.0
    assert ana["activations"]["need"] == 18.0, "30 − 12, subtracted by rate_to_close"
    assert ana["accessories"]["need"] == 2100.0
    assert ana["basis"] == "measured"


def test_a_person_nobody_scheduled_has_no_goal_and_no_gap_rather_than_zero(api_client, wired):
    body = _targets(api_client)
    ben = body["by_employee"]["BEN"]
    assert ben["activations"]["goal"] is None, "no apportioned goal — and 0 would read as 'no target'"
    assert ben["activations"]["need"] is None, "no gap can be stated towards a goal nobody holds"
    assert ben["basis"] == "not_measured_no_person_hours"
    assert ben["reason"], "the blank says why it is blank"


# ══ ★ the spelling bridges, applied on the server ═══════════════════════════════════════════════
def test_the_feed_spelling_of_a_store_finds_the_roster_spelling_s_goal(api_client, wired):
    """Live, house org: the roster says "1 S 60th St, Philadelphia" and the rows say
    "1 S 60th street". The report's row is keyed on the feed's words, so without the bridge the
    store's goal column is blank for a store that has one."""
    body = _targets(api_client)
    row_label = _mtd(api_client)["by_location"]["rows"][0]["store"].upper()
    assert row_label == FEED_SPELLING.upper()
    assert body["by_store"][row_label]["activations"]["need"] == 47.0
    assert body["by_store"][row_label] is body["by_store"][ROSTER_SPELLING.upper()] or \
        body["by_store"][row_label] == body["by_store"][ROSTER_SPELLING.upper()], (
        "an alias must reach the same cell, never a second copy of it")


def test_a_declared_alias_of_a_person_finds_their_goal(api_client, wired):
    body = _targets(api_client)
    for spelling in ("ANA", "ANA M"):
        assert body["by_employee"][spelling]["activations"]["goal"] == 30.0, (
            f"{spelling} is a declared spelling of the same person")


def test_an_alias_never_overwrites_a_measured_row(api_client, wired):
    """A real cell always beats an alias of one — otherwise a bridge could blank a measured person."""
    body = _targets(api_client)
    assert body["by_employee"]["ANA MARTINEZ"]["activations"]["achieved"] == 12.0


# ══ ★ a failed targets read says so; it never reads as "nothing to go" ══════════════════════════
def test_a_failed_targets_read_is_reported_and_leaves_the_counts_alone(api_client, wired):
    wired["raise_summary"] = True
    body = _targets(api_client)
    assert body["degraded"] is True
    assert body["degraded_reason"], "the columns must say they could not be measured"
    assert body["by_store"] == {} and body["by_employee"] == {}, (
        "no invented rows: an absent measurement is absent, not zero")
    # the counts are a different read and are unaffected
    assert _mtd(api_client)["by_location"]["total"]["boxes"] == 3


def test_the_endpoint_refuses_a_request_with_no_company(api_client, wired):
    r = api_client.get(f"/api/v1/commcalc/exec-mtd/{PERIOD}/targets", params={"org_id": ""})
    assert r.status_code >= 400, "a read without a company may not be answered"
