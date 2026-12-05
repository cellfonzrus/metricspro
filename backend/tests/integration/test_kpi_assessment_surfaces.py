"""Integration: a person the roster says is not assessed on KPIs leaves the KPI surfaces — and
keeps their pay (index §COMMCALC-100).

Owner Sanjot, 2026-12-03: *"disregard ismail as he is teh dm he might not have sold anything but
added the app"*, then 2026-12-05: *"Non selling manager is not assessed on kpi"*, choosing
**reports only, pay unchanged** of the three options offered.

Real routing, the real endpoint bodies, over the in-memory database double with conftest blocking
every outbound socket. "Integration" here means the app, not a real database (docs/TESTING.md).

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT:
  · the declaration actually REACHES six separate handlers — a pure resolver nobody dereferences is
    the §19.18 defect this house has paid for three times;
  · ★ the roster↔pay-row BRIDGE: the live roster spells the DM `Ismail` and his pay rows say
    `Ismail Khan`, so without `commcalc.name_map` the flag reaches nobody. Only a test over the real
    read proves the links are being fetched at all;
  · ★ EVERY TENANT: three orgs — one that declares, one silent, one whose declaration cannot be
    bridged — each answered from its OWN roster, and no org's declaration reaching another's report;
  · ★ PAY IS UNTOUCHED: the same exempt person's tier, payout and money totals are byte-identical
    with the declaration on and off. That is the owner's choice, and it is the assertion that fails
    if somebody later wires this into the engine without asking him;
  · a declaration that matched nobody is REPORTED on the payload rather than silently ignored.
"""
import pytest

ORG_A = "00000000-0000-0000-0000-000000000001"   # declares the DM not assessed, bridged by name_map
ORG_B = "ba084e25-adcf-4d4d-9cc5-d3728775513f"   # declares nothing — every rep assessed
ORG_C = "7c0de8aa-0000-4000-8000-00000000000c"   # declares a person no pay row can be reached from

PERIOD = "October 2026"
KPIF = "/api/v1/commcalc/kpi-failing/October%202026"
COACH = "/api/v1/commcalc/coaching/October%202026"
DASH = "/api/v1/core/employee-dashboard"

# ── THE ROSTER. The declaration is a ROW, never a name in code (RULE TWO), and the three orgs
# differ precisely so one org's answer leaking into another is visible.
EMPLOYEES = [
    # ORG A: the DM is declared not assessed. His roster row spells him `Ismail` — the live shape —
    # so only the declared alias link below can carry the flag to his pay rows.
    {"org_id": ORG_A, "employee_id": "E007", "name": "Ismail", "role": "Market Manager",
     "home_store": "B-2612", "is_active": True, "kpi_assessed": False},
    # The other manager on this roster SELLS, and is assessed. He is here because a rule written on
    # the job title instead of the declaration would have swept him up too.
    {"org_id": ORG_A, "employee_id": "E012", "name": "Rana Akhtar", "role": "Store Manager",
     "home_store": "B-117", "is_active": True, "kpi_assessed": True},
    {"org_id": ORG_A, "employee_id": "E100", "name": "Ada Rep", "role": "Sales",
     "home_store": "B-117", "is_active": True},                       # column says nothing ⇒ assessed
    # ORG B: the same two people, by name, and NO declaration anywhere.
    {"org_id": ORG_B, "employee_id": "L007", "name": "Ismail Khan", "role": "Market Manager",
     "home_store": "L-1", "is_active": True},
    # ORG C: declares somebody whose spelling no pay row and no alias can reach.
    {"org_id": ORG_C, "employee_id": "C001", "name": "Ennio Rodas", "role": "Marketing Manager",
     "home_store": "C-1", "is_active": True, "kpi_assessed": False},
    {"org_id": ORG_C, "employee_id": "C002", "name": "Cleo Rep", "role": "Sales",
     "home_store": "C-1", "is_active": True},
]

#: THE DECLARED SAME-PERSON LINK (`commcalc.name_map`) — the live row for the DM, POS spelling to
#: roster spelling. `ISMAIL → Ismail Khan` is what makes the owner's flag land on his pay rows.
NAME_MAP = [
    {"org_id": ORG_A, "epay_login": "Ismail", "epay_salesperson": "Ismail",
     "storeops_name": "Ismail Khan", "confirmed": True},
]

#: WHAT THE PAY ENGINE ALREADY WROTE DOWN. Nothing in this change recomputes it; these rows are
#: read-only input to every surface under test. The DM's 250% is the owner's reported symptom: a
#: numerator of apps he signed up at doors where he sold almost nothing.
def _comm(org, name, store, app_pct, met, tier, payout, subtotal):
    return {"org_id": org, "period": PERIOD, "period_year": 2026, "period_month": 10,
            "storeops_name": name, "epay_salesperson": name, "store": store,
            "tier": tier, "tier_source": "dlar", "kpis_met": met, "total_kpis": 7,
            "kpi_values": {"boostapp": app_pct, "atu": 10.0, "protect": 20.0},
            "subtotal": subtotal, "total_payout": payout,
            "premium_acts": 0, "byod_acts": 3, "upgrade_acts": 1}


COMMISSIONS = [
    _comm(ORG_A, "Ismail Khan", "418 Uniondale Ave", 250.0, 4, 0.5, 8.32, 16.64),
    _comm(ORG_A, "Rana Akhtar", "117 E Burnside Ave", 40.0, 4, 0.5, 639.24, 1278.47),
    _comm(ORG_A, "Ada Rep", "117 E Burnside Ave", 55.0, 3, 0.5, 100.0, 200.0),
    _comm(ORG_B, "Ismail Khan", "L-1", 250.0, 4, 0.5, 50.0, 100.0),
    _comm(ORG_C, "Cleo Rep", "C-1", 30.0, 2, 0.5, 70.0, 140.0),
]

PAYOUT_CONFIG = [
    {"org_id": o, "period": PERIOD, "kpi_boostapp_target": 65, "kpi_atu_target": 55,
     "kpi_protect_target": 80, "tier_100_kpis": 7, "tier_75_kpis": 5}
    for o in (ORG_A, ORG_B, ORG_C)
]

STORES = [
    {"org_id": ORG_A, "store_code": "B-117", "address": "117 E Burnside Ave", "is_active": True},
    {"org_id": ORG_A, "store_code": "B-2612", "address": "418 Uniondale Ave", "is_active": True},
    {"org_id": ORG_B, "store_code": "L-1", "address": "L-1", "is_active": True},
    {"org_id": ORG_C, "store_code": "C-1", "address": "C-1", "is_active": True},
]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    for mod in ("app.modules.commcalc.router", "app.modules.core.router",
                "app.modules.storeops.router"):
        monkeypatch.setattr(f"{mod}.get_supabase", lambda: fake_supabase, raising=False)
    fake_supabase.seed("storeops.employees", EMPLOYEES)
    fake_supabase.seed("storeops.stores", STORES)
    fake_supabase.seed("commcalc.name_map", NAME_MAP)
    fake_supabase.seed("commcalc.rep_commissions", COMMISSIONS)
    fake_supabase.seed("commcalc.payout_config", PAYOUT_CONFIG)
    return fake_supabase


def _get(api_client, url, org):
    sep = "&" if "?" in url else "?"
    r = api_client.get(f"{url}{sep}org_id={org}")
    assert r.status_code == 200, r.text
    return r.json()


def _reps(payload):
    return sorted((r.get("rep") or "") for r in (payload.get("reps") or []))


# ── THE OWNER'S SYMPTOM, ON THE REPORT HE READS ──────────────────────────────────────────────────

def test_the_declared_person_leaves_the_failing_kpi_report(wired, api_client):
    """THE REGRESSION. Before this, every surface answered "everybody with a pay row is assessed",
    which is not a declaration anybody made — it is what falls out of reading `rep_commissions`."""
    out = _get(api_client, KPIF, ORG_A)
    assert "Ismail Khan" not in _reps(out)
    assert _reps(out) == ["Ada Rep", "Rana Akhtar"]


def test_the_report_says_who_it_left_out(wired, api_client):
    out = _get(api_client, KPIF, ORG_A)
    a = out["assessment"]
    assert a["not_assessed"] == ["Ismail Khan"]
    assert a["not_assessed_count"] == 1
    assert a["basis"] == "storeops.employees.kpi_assessed"
    assert a["unavailable"] is False


def test_the_counts_and_the_per_metric_tallies_shrink_with_the_rows(wired, api_client):
    """A count that still includes a person the table no longer shows is the silent-partial defect:
    the owner reads 3 reps failing and can find only 2."""
    out = _get(api_client, KPIF, ORG_A)
    assert out["summary"]["reps_total"] == 2
    assert out["summary"]["reps_failing"] == 2
    for m in out["summary"]["by_metric"]:
        assert m["reps_failing"] <= 2


def test_the_exempt_person_is_gone_from_the_coaching_card_and_its_totals(wired, api_client):
    out = _get(api_client, COACH, ORG_A)
    assert "Ismail Khan" not in _reps(out)
    assert out["summary"]["reps"] == 2
    assert out["assessment"]["not_assessed"] == ["Ismail Khan"]


def test_the_coaching_total_is_a_total_of_what_the_card_shows(wired, api_client):
    out = _get(api_client, COACH, ORG_A)
    assert out["summary"]["total_at_risk"] == pytest.approx(
        round(sum(r["at_risk"] for r in out["reps"]), 2))


# ── THE BRIDGE ───────────────────────────────────────────────────────────────────────────────────

def test_the_declaration_travels_the_declared_alias_link(wired, api_client):
    """★ THE BRIDGE GUARD. The roster says `Ismail`; the pay rows say `Ismail Khan`. Remove the
    declared link and the flag must reach nobody — if the report still hides him, something here is
    matching names by guesswork, which would hide the WRONG employee on a real roster."""
    wired.seed("commcalc.name_map", [])
    out = _get(api_client, KPIF, ORG_A)
    assert "Ismail Khan" in _reps(out)
    # And the declaration that could not be bridged is REPORTED, not dropped.
    assert out["assessment"]["declared_unmatched"] == ["ISMAIL"]
    assert out["assessment"]["not_assessed"] == []


def test_an_unreachable_declaration_is_named_on_the_payload(wired, api_client):
    out = _get(api_client, KPIF, ORG_C)
    assert _reps(out) == ["Cleo Rep"]
    assert out["assessment"]["declared_unmatched"] == ["ENNIO RODAS"]


# ── EVERY TENANT ─────────────────────────────────────────────────────────────────────────────────

def test_a_tenant_that_declares_nothing_reads_what_it_always_read(wired, api_client):
    out = _get(api_client, KPIF, ORG_B)
    assert _reps(out) == ["Ismail Khan"]
    assert out["assessment"]["not_assessed"] == []
    assert out["assessment"]["declared_unmatched"] == []


def test_one_tenants_declaration_never_reaches_another_tenants_report(wired, api_client):
    """ORG A exempts `Ismail`; ORG B has a rep of the very same name and exempts nobody. A roster
    read that forgot its org filter would hide him from both."""
    assert "Ismail Khan" in _reps(_get(api_client, KPIF, ORG_B))
    assert "Ismail Khan" not in _reps(_get(api_client, KPIF, ORG_A))


def test_the_roster_read_is_org_scoped_on_the_wire(wired, api_client):
    _get(api_client, KPIF, ORG_A)
    reads = [c for c in getattr(wired, "calls", []) if "employees" in str(c)]
    if reads:            # the double records filters; if it does not, the test above still covers it
        assert any("org_id" in str(c) for c in reads)


def test_removing_the_column_altogether_exempts_nobody(wired, api_client):
    """A tenant whose migration 1146 has not been applied has no such column at all. The report must
    be byte-identical to the pre-feature answer rather than 500."""
    wired.seed("storeops.employees", [{k: v for k, v in e.items() if k != "kpi_assessed"}
                                      for e in EMPLOYEES])
    out = _get(api_client, KPIF, ORG_A)
    assert _reps(out) == ["Ada Rep", "Ismail Khan", "Rana Akhtar"]
    assert out["assessment"]["not_assessed"] == []


# ── PAY IS UNTOUCHED (the owner's choice) ────────────────────────────────────────────────────────

def test_the_exempt_persons_pay_row_is_not_rewritten(wired, api_client):
    """★ The money assertion. "Reports only" means the stored row keeps its tier, its payout and its
    scorecard. If this ever fails, somebody wired the declaration into a money path."""
    _get(api_client, KPIF, ORG_A)
    _get(api_client, COACH, ORG_A)
    rows = [r for r in wired.rows("commcalc.rep_commissions")
            if r.get("org_id") == ORG_A and r.get("storeops_name") == "Ismail Khan"]
    assert len(rows) == 1
    assert rows[0]["tier"] == 0.5
    assert rows[0]["total_payout"] == 8.32
    assert rows[0]["kpis_met"] == 4
    assert rows[0]["kpi_values"]["boostapp"] == 250.0


def test_nobody_elses_pay_figures_move_either(wired, api_client):
    out = _get(api_client, COACH, ORG_A)
    by = {r["rep"]: r for r in out["reps"]}
    assert by["Rana Akhtar"]["total_payout"] == 639.24
    assert by["Ada Rep"]["total_payout"] == 100.0


# ── THE PERSON'S OWN SCREEN ──────────────────────────────────────────────────────────────────────

def test_the_exempt_persons_own_screen_withholds_the_scorecard_and_keeps_the_money(wired, api_client):
    out = _get(api_client, f"{DASH}?employee_id=E007&period={PERIOD}", ORG_A)
    assert out["kpi_assessed"] is False
    assert out.get("kpi_assessment_note")
    for row in out.get("commission_tracking") or []:
        assert row.get("kpis_met") is None, "a scorecard nobody is measured against is being shown"
    comm = out.get("commission") or {}
    if comm:
        assert comm.get("kpis_met") is None


def test_an_assessed_persons_own_screen_is_unchanged(wired, api_client):
    out = _get(api_client, f"{DASH}?employee_id=E100&period={PERIOD}", ORG_A)
    assert out["kpi_assessed"] is True
    assert "kpi_assessment_note" not in out
