"""INTEGRATION: a rep pick reaches the rows however the till spells that person, and a pick nothing
names is REPORTED — §COMMCALC-137.

OWNER REPORT 2026-12-20: *"wht cant we see rosa amata accesspry sales in luxelinlk"*.

Measured on production that day. The roster spells her **Rosa Mata** and both sales feeds carry zero
rows under any spelling containing "rosa" or "mata", in every month. Measuring that found the
mechanism under it: a rep filter compared the pick LETTER-FOR-LETTER, the options come from the
roster, and of LuxeLink's 49 active roster names **not one** equals a December feed spelling (9 of
the house org's 54 do) — so an administrator filtering the accessory report by a productive rep got
an empty report under that person's own name.

WHAT THIS PINS, each one otherwise a live defect:
  · A ROSTER PICK REACHES THE TILL'S OWN SPELLING (A1 IS the defect — equality finds nothing).
  · A PICK NOTHING NAMES EMPTIES AND SAYS SO, and never widens back to everybody.
  · AN UNFILTERED REPORT IS UNCHANGED, row for row.
  · ONE TENANT'S SPELLING NEVER REACHES ANOTHER'S ROWS, each tenant measured against its OWN
    vocabulary rather than the house org's (project rule 2026-10-30).
  · THE MERGE SCREEN OFFERS THE SPELLINGS ITS OWN NOTICE SENDS PEOPLE TO FIND — it read the
    schedule and the advocate report and never the sales feed, so on LuxeLink (advocate report
    empty) it offered not one of the nine POS spellings that needed merging.
  · AND IT NAMES THE PEOPLE NO SALES VOCABULARY NAMES, which is the owner's question: a person the
    SCHEDULE names is named, and still has no sales figure anywhere.
  · A BOUNDED READ STATES ITS OWN HORIZON rather than asserting "never named" past it.
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
ORG_C = "11111111-2222-3333-4444-555555555555"
TENANTS = (HOUSE, ORG_B, ORG_C)

#: Each tenant's OWN vocabulary: (roster spelling, the till's spelling). Never the house org's words.
PAIRS = {
    HOUSE: ("Diana Antunez", "Antunez, Diana"),
    ORG_B: ("Cartos Vega", "Vega, Carlos"),            # a real misspelling, settled by a link below
    ORG_C: ("Nivas Sri ram", "Sri ram, Nivas"),
}
#: Rostered, scheduled, and in NO sales vocabulary — the Rosa Mata shape, one per tenant.
NO_SALES = {HOUSE: "Ennio Rodas", ORG_B: "Rosa Mata", ORG_C: "Parth Patel"}
STORE = {HOUSE: "B-1115", ORG_B: "104-08 Lefferts Blvd", ORG_C: "VZ-1"}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    import app.modules.commcalc.router as cc

    for mod in ("app.modules.commcalc.router.get_supabase", "app.modules.commcalc.router.sb"):
        monkeypatch.setattr(mod, lambda: fake_supabase, raising=False)
    monkeypatch.setattr(cc, "sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr(cc, "require_org", lambda *a, **k: None, raising=False)

    sales, shifts, roster = [], [], []
    for i, org in enumerate(TENANTS):
        rost, till = PAIRS[org]
        for n in range(3):
            sales.append({"id": f"{i}-{n}", "org_id": org, "salesperson": till,
                          "store": STORE[org], "trans_id": f"T{i}{n}", "trans_date": "2026-12-05",
                          "period": "December 2026", "period_month": 12, "period_year": 2026,
                          "ext_price": 10.0 + n, "category": "Accessories", "department": "Acc",
                          "product_desc": "Case"})
        # A colleague, so "empty" can never be mistaken for "this tenant has no rows at all".
        sales.append({"id": f"{i}-x", "org_id": org, "salesperson": "Other, Person",
                      "store": STORE[org], "trans_id": f"T{i}x", "trans_date": "2026-12-05",
                      "period": "December 2026", "period_month": 12, "period_year": 2026,
                      "ext_price": 99.0, "category": "Accessories", "department": "Acc",
                      "product_desc": "Case"})
        roster += [{"id": 10 * i + 1, "org_id": org, "employee_id": f"E{i}a", "name": rost,
                    "is_active": True, "home_store": STORE[org]},
                   {"id": 10 * i + 2, "org_id": org, "employee_id": f"E{i}b", "name": NO_SALES[org],
                    "is_active": True, "home_store": STORE[org]}]
        # The schedule NAMES the no-sales person: being named is not having sold.
        shifts.append({"id": f"s{i}", "org_id": org, "employee_id": f"E{i}b",
                       "employee_name": NO_SALES[org], "store_code": STORE[org],
                       "shift_date": "2026-12-10", "is_deleted": False})

    fake_supabase.seed("commcalc.daily_sales_feed", sales)
    fake_supabase.seed("commcalc.raw_sales", [])
    fake_supabase.seed("commcalc.raw_dlar_rep", [])
    fake_supabase.seed("commcalc.daily_closing", [])
    fake_supabase.seed("storeops.shifts", shifts)
    fake_supabase.seed("storeops.employees", roster)
    # ORG_B's pair differs by real letters, so only a DECLARED link can join it. One tenant declares,
    # the others do not — the fold must carry those two on its own.
    fake_supabase.seed("commcalc.rep_aliases",
                       [{"org_id": ORG_B, "alias": "CARTOS VEGA", "canonical": "Vega, Carlos"}])
    fake_supabase.seed("commcalc.name_map", [])
    return fake_supabase


def _sales(cc, org, rep=""):
    return cc._ad_sales(cc.sb(), org, period="2026-12", rep=rep)


# ── A1: ★ THE DEFECT ★ a roster pick reaches the till's own spelling, on every tenant ────────────
@pytest.mark.parametrize("org", TENANTS)
def test_a_roster_pick_reaches_the_tills_own_spelling(wired, org):
    import app.modules.commcalc.router as cc
    rost, till = PAIRS[org]
    rows, meta = _sales(cc, org, rep=rost)
    assert [r["salesperson"] for r in rows] == [till] * 3, "equality found none of these"
    assert meta["scope"]["matched_as"] == [till]
    assert meta["scope"]["rep_unmatched"] is False


# ── A2: the till's own spelling still works, so nothing that matched stops matching ──────────────
@pytest.mark.parametrize("org", TENANTS)
def test_the_tills_own_spelling_still_matches(wired, org):
    import app.modules.commcalc.router as cc
    _, till = PAIRS[org]
    rows, _m = _sales(cc, org, rep=till)
    assert len(rows) == 3


# ── A3: AN UNFILTERED REPORT IS UNCHANGED, row for row ───────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_an_unfiltered_report_is_untouched(wired, org):
    import app.modules.commcalc.router as cc
    rows, meta = _sales(cc, org)
    assert len(rows) == 4
    assert meta["scope"] == {"rep": None, "matched_as": [], "rep_unmatched": False, "note": None}


# ── B1: a pick nothing names EMPTIES the report and reports it, never widens ─────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_a_pick_no_row_names_is_reported_not_widened(wired, org):
    import app.modules.commcalc.router as cc
    rows, meta = _sales(cc, org, rep=NO_SALES[org])
    assert rows == [], "a bound is not a filter — never widen back to everybody"
    assert meta["scope"]["rep_unmatched"] is True
    assert NO_SALES[org] in meta["scope"]["note"]


# ── B2: ONE TENANT'S SPELLING NEVER REACHES ANOTHER'S ROWS ───────────────────────────────────────
def test_one_tenants_spelling_never_reaches_anothers_rows(wired):
    import app.modules.commcalc.router as cc
    for org in TENANTS:
        for other in TENANTS:
            if other == org:
                continue
            rows, meta = _sales(cc, org, rep=PAIRS[other][0])
            assert rows == [], f"{PAIRS[other][0]!r} must name nobody in {org[:8]}"
            assert meta["scope"]["rep_unmatched"] is True


# ── B3: a tenant's own DECLARED link settles what the fold cannot ────────────────────────────────
def test_a_declared_link_settles_a_real_misspelling(wired):
    import app.modules.commcalc.router as cc
    rows, meta = _sales(cc, ORG_B, rep="Cartos Vega")
    assert len(rows) == 3 and meta["scope"]["matched_as"] == ["Vega, Carlos"]


# ── C1: THE MERGE SCREEN OFFERS THE SPELLINGS ITS OWN NOTICE SENDS PEOPLE TO FIND ────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_the_merge_screen_offers_the_sales_feeds_spellings(wired, org):
    import app.modules.commcalc.router as cc
    out = cc.get_rep_aliases(org_id=org)
    assert PAIRS[org][1] in out["names"], "the vocabulary the reports key on must be offered"
    assert "the live sales feed" in out["name_sources"]


# ── C2: AND IT NAMES THE PEOPLE NO SALES VOCABULARY NAMES — the owner's question ─────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_the_screen_names_the_people_no_sales_vocabulary_names(wired, org):
    import app.modules.commcalc.router as cc
    out = cc.get_rep_aliases(org_id=org)
    assert NO_SALES[org] in out["roster_no_sales_name"]
    assert NO_SALES[org] not in out["roster_unnamed"], "the schedule names them; selling is another"


# ── C3: a bounded read states its horizon instead of asserting "never" past it ───────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_a_complete_read_claims_no_horizon(wired, org):
    import app.modules.commcalc.router as cc
    out = cc.get_rep_aliases(org_id=org)
    assert out["seen_back_to"] is None, "nothing was truncated, so the answer spans everything"
    assert all(not v["truncated"] for v in out["name_sources"].values())
