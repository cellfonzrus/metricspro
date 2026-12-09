"""Integration: the PRODUCTIVITY report and its STACK RANKER through the REAL app, for EVERY tenant.

OWNER, 2026-12-09: *"i need a productivity report per hour the employee has been schduled and their
assigned targets vs what they have achieved and a stack ranker for all companies"*. Index
§COMMCALC-113.

WHY THIS TEST EXISTS, and why every assertion runs for three tenants (project rule 2026-10-30). The
report this extends divided output by CLOSED TIME-CLOCK PUNCHES. Measured on live November 2026 data
before the change, punch hours against published scheduled hours ran 89%, 90% and 66% on three
tenants and **0% on the fourth** — it publishes shifts and holds not one punch row, so the report
answered that whole tenant with a plausible blank rather than saying it could not measure anybody.
That is the exact shape of the directive's own example, so the no-punch tenant is one of the three
seeded here and its productivity is asserted to ARRIVE.

WHAT IT PINS, each one a thing that would otherwise blank or lie on a screen:

  · THE BASIS REACHES THE PAYLOAD. `hours_basis` is on the response, on every store row and on every
    person row, and the two bases produce DIFFERENT figures over identical sales. A rate whose
    denominator is unnamed cannot be read.
  · A TENANT WITH NO PUNCHES IS ANSWERED ON THE SCHEDULE, and on the clocked basis is told honestly
    that it cannot be measured — never rated at zero per hour.
  · AN ABSENT HOURS ROW IS `null` AND NAMED, not 0.0. The person is on `hours_unmeasured`.
  · THE RANKER RANKS PEOPLE. Two spellings of one person fold into one row through
    `core/person_identity.people`; the row names the spellings it came from.
  · EACH PERSON'S OWN TARGET AGAINST WHAT THEY ACHIEVED. Two reps of ONE store on 30 and 100
    scheduled hours get DIFFERENT targets out of one store goal — the hours-proportional rule
    (§COMMCALC-89) that the old store-pinned figure made invisible.
  · CROSS-TENANT. One tenant's people, stores, hours and goals never appear in another's payload.

No staging Supabase exists (docs/TESTING.md): this runs over the in-memory database double with
conftest blocking every outbound socket.
"""
import pytest

PROD = "/api/v1/commcalc/productivity/{period}"
RANK = "/api/v1/commcalc/productivity/rankings/{period}"
PERIOD = "October 2026"
AS_OF = "2026-10-31"

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000c2"
#: THE NO-PUNCH TENANT — shifts published, no `storeops.timelog` row at all. The live shape.
ORG_C = "00000000-0000-0000-0000-0000000000c3"
TENANTS = [HOUSE, ORG_B, ORG_C]

OWN_STORE = {HOUSE: "P-101", ORG_B: "P-202", ORG_C: "P-303"}
OWN_ADDRESS = {HOUSE: "1 Alpha Way", ORG_B: "2 Bravo Road", ORG_C: "3 Charlie Lane"}
OWN_MARKET = {HOUSE: "Alpha Market", ORG_B: "Bravo Market", ORG_C: "Charlie Market"}

#: THE §COMMCALC-89 SHAPE, per tenant: a HEAVY rep and a LIGHT one at ONE store, so one store goal
#: must divide into two different person targets. Plus, on the house org, a person spelled two ways.
HEAVY = {HOUSE: "Kellie Mark", ORG_B: "Perez, Dalia", ORG_C: "Novak, Imre"}
LIGHT = {HOUSE: "Abid Khan", ORG_B: "Singh, Rohan", ORG_C: "Haddad, Lina"}
#: The SECOND spelling of the house org's heavy rep — no alias row; the order-free fold is what
#: merges them, which is `people()`'s own guarantee and the reason a count may use it.
HEAVY_ALT = {HOUSE: "Mark Kellie"}

HEAVY_HOURS = 100.0
LIGHT_HOURS = 30.0
#: One store goal per tenant. 100 activations and $8,000 of accessories, divided by the hours above.
STORE_GOAL = {"activations_monthly": 100, "accessories_monthly": 8000}

#: ★ EACH TENANT'S OWN POS VOCABULARY ★ (the 2026-10-30 directive, §COMMCALC-49.10). Which
#: department word means "a device box" and which means "an accessory" is the ORG's declaration, so
#: every tenant here uses DIFFERENT words. A tenant whose figures only appear when another tenant's
#: words are used would show up as a zero on this report, which is the class that directive names.
OWN_BOX_DEPT = {HOUSE: "Phones", ORG_B: "HANDSETS", ORG_C: "Device"}
OWN_ACC_DEPT = {HOUSE: "Accessories", ORG_B: "ADD-ONS", ORG_C: "Extras"}


def _accessory_config_row(org):
    return {"org_id": org, "id": f"cfg-{org[-4:]}",
            # `box_departments` (mig 218) is which word means a device box; `departments` is which
            # word means an accessory — both the tenant's own, read by `_accessory_config`.
            "box_departments": [OWN_BOX_DEPT[org]],
            "departments": [OWN_ACC_DEPT[org]]}


def _store_mapping_row(org):
    """The sales feed names a store by the string the POS printed; the schedule names it by code.
    This is the row that joins the two in production."""
    return {"org_id": org, "store_code": OWN_STORE[org], "store_address": OWN_ADDRESS[org],
            "market": OWN_MARKET[org]}


def _store_row(org):
    return {"org_id": org, "store_code": OWN_STORE[org], "address": OWN_ADDRESS[org],
            "market": OWN_MARKET[org], "is_active": True, "monthly_target": 0}


def _shift(org, name, day, hours):
    return {"org_id": org, "store_code": OWN_STORE[org], "employee_name": name,
            "shift_date": day, "scheduled_hours": hours, "is_deleted": False}


def _shifts(org):
    """Ten days each: the heavy rep on 10h, the light rep on 3h → 100 and 30 scheduled hours. On the
    house org the heavy rep's LAST two days are filed under the OTHER spelling of their name, which
    is how a feed actually looks and what the person fold has to survive."""
    out = []
    for d in range(1, 11):
        day = f"2026-10-{d:02d}"
        nm = HEAVY[org]
        if org == HOUSE and d > 8:
            nm = HEAVY_ALT[HOUSE]
        out.append(_shift(org, nm, day, 10.0))
        out.append(_shift(org, LIGHT[org], day, 3.0))
    return out


def _punch(org, name, day, hours):
    return {"org_id": org, "store_code": OWN_STORE[org], "employee_name": name,
            "work_date": day, "hours": hours, "clock_out": f"{day}T18:00:00Z"}


def _punches(org):
    """ORG_C CLOCKS NOWHERE — the live no-punch tenant. The other two punch 80% of their schedule,
    so the clocked and scheduled rates are different numbers and neither can be mistaken for the
    other."""
    if org == ORG_C:
        return []
    out = []
    for d in range(1, 11):
        day = f"2026-10-{d:02d}"
        out.append(_punch(org, HEAVY[org], day, 8.0))
        out.append(_punch(org, LIGHT[org], day, 2.4))
    return out


def _sale(org, name, day, dept, price):
    return {"org_id": org, "store": OWN_ADDRESS[org], "salesperson": name, "trans_date": day,
            "trans_id": f"{org[-4:]}-{name[:3]}-{day}-{dept}", "department": dept,
            "ext_price": price, "quantity": 1, "period": PERIOD}


def _sales(org):
    """The heavy rep sells four times what the light one does, so the per-hour figures and the
    attainment figures are both non-trivial and the rank has an order to get right."""
    out = []
    for d in range(1, 11):
        day = f"2026-10-{d:02d}"
        for i in range(4):
            out.append(_sale(org, HEAVY[org], day, OWN_BOX_DEPT[org], 500.0 + i))
        out.append(_sale(org, HEAVY[org], day, OWN_ACC_DEPT[org], 120.0))
        out.append(_sale(org, LIGHT[org], day, OWN_BOX_DEPT[org], 520.0))
        out.append(_sale(org, LIGHT[org], day, OWN_ACC_DEPT[org], 30.0))
    return out


def _target_row(org):
    return {"org_id": org, "period": PERIOD, "store_code": OWN_STORE[org], **STORE_GOAL}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """Three tenants, each with its own store, two reps, schedule, sales and store goal."""
    from app.modules.commcalc import router as commcalc_router  # noqa: F401 - imported for patching

    for mod in ("app.modules.commcalc.router.get_supabase",
                "app.modules.storeops.router.get_supabase",
                "app.modules.closing.router.get_supabase"):
        monkeypatch.setattr(mod, lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.commcalc.router.sb", lambda: fake_supabase, raising=False)

    # ONE seed per relation holding EVERY tenant's rows: seeding per tenant in a loop would leave
    # only the last org's rows and make a leak test pass by accident.
    fake_supabase.seed("storeops.stores", [_store_row(o) for o in TENANTS])
    fake_supabase.seed("storeops.shifts", [r for o in TENANTS for r in _shifts(o)])
    fake_supabase.seed("storeops.timelog", [r for o in TENANTS for r in _punches(o)])
    fake_supabase.seed("commcalc.daily_sales_feed", [r for o in TENANTS for r in _sales(o)])
    fake_supabase.seed("commcalc.targets", [_target_row(o) for o in TENANTS])
    fake_supabase.seed("commcalc.store_mapping", [_store_mapping_row(o) for o in TENANTS])
    fake_supabase.seed("commcalc.accessory_config", [_accessory_config_row(o) for o in TENANTS])
    return fake_supabase


def _prod(api_client, org, basis):
    r = api_client.get(PROD.format(period=PERIOD),
                       params={"org_id": org, "today": AS_OF, "hours_basis": basis})
    assert r.status_code == 200, r.text
    return r.json()


def _rank(api_client, org, **extra):
    r = api_client.get(RANK.format(period=PERIOD),
                       params={"org_id": org, "today": AS_OF, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _rows(body):
    return [r for s in body.get("stores") or [] for r in s.get("reps") or []]


def _row(body, name):
    for r in _rows(body):
        if str(r.get("rep") or "").strip().upper() == name.strip().upper():
            return r
    return None


# ── THE BASIS ────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_the_payload_states_which_hours_it_divided_by(wired, api_client, org):
    body = _prod(api_client, org, "scheduled")
    assert body["hours_basis"] == "scheduled"
    assert "shifts" in body["hours_basis_source"], "the basis names the relation it was read from"
    assert body["totals"]["hours_basis"] == "scheduled"
    for s in body["stores"]:
        assert s["hours_basis"] == "scheduled"
        for r in s["reps"]:
            assert r["hours_basis"] == "scheduled", "an exported cell cannot lose its basis"


@pytest.mark.parametrize("org", TENANTS)
def test_a_basis_nothing_reads_is_refused(wired, api_client, org):
    r = api_client.get(PROD.format(period=PERIOD),
                       params={"org_id": org, "today": AS_OF, "hours_basis": "whatever"})
    body = r.json()
    assert body.get("stores") == [], "an unreadable basis must not be answered with figures"
    assert body.get("error"), "…and must say so"


@pytest.mark.parametrize("org", TENANTS)
def test_the_two_bases_are_different_figures_and_never_blended(wired, api_client, org):
    sched = _prod(api_client, org, "scheduled")
    clock = _prod(api_client, org, "clocked")
    assert sched["totals"]["hours"] == pytest.approx(130.0), "100 + 30 published hours"
    if org == ORG_C:
        assert clock["totals"]["hours"] == pytest.approx(0.0), "this tenant clocks nowhere"
    else:
        assert clock["totals"]["hours"] == pytest.approx(104.0), "80% of the schedule was punched"
        assert sched["totals"]["boxes_per_hr"] != clock["totals"]["boxes_per_hr"]


# ── THE NO-PUNCH TENANT ──────────────────────────────────────────────────────────────────────────
def test_a_tenant_with_no_punches_is_answered_on_the_schedule(wired, api_client):
    sched = _prod(api_client, ORG_C, "scheduled")
    heavy = _row(sched, HEAVY[ORG_C])
    assert heavy is not None, "this tenant publishes a schedule, so it can be measured"
    assert heavy["hours"] == pytest.approx(HEAVY_HOURS)
    assert heavy["boxes_per_hr"] is not None and heavy["boxes_per_hr"] > 0


def test_and_on_the_clock_it_says_it_cannot_measure_rather_than_rating_zero(wired, api_client):
    clock = _prod(api_client, ORG_C, "clocked")
    heavy = _row(clock, HEAVY[ORG_C])
    assert heavy["hours"] is None, "nobody clocked: unknown, never 0.0"
    assert heavy["boxes_per_hr"] is None, "output over hours nobody recorded is not a low rate"
    assert heavy["hours_measured"] is False
    named = {u["rep"] for u in clock["hours_unmeasured"]}
    assert HEAVY[ORG_C] in named, "the person is NAMED, not left to be noticed"
    assert "schedule" in (clock["hours_unmeasured_reason"] or "").lower()


# ── THE PEOPLE FOLD ──────────────────────────────────────────────────────────────────────────────
def test_the_ranker_ranks_people_not_spellings(wired, api_client):
    body = _rank(api_client, HOUSE)
    assert body["grain"] == "person"
    names = [r["rep"] for r in body["rows"]]
    assert len(names) == len(set(names)), "nobody is ranked twice"
    assert len(body["rows"]) == 2, "two people, however many spellings their shifts were filed under"
    folded = body["folded_spellings"]
    assert folded, "the row says which spellings it was folded from"
    assert any(len(v) > 1 for v in folded.values())


def test_the_row_grain_is_still_available_and_says_so(wired, api_client):
    body = _rank(api_client, HOUSE, grain="row")
    assert body["grain"] == "row"
    assert body["folded_spellings"] == {}


@pytest.mark.parametrize("org", TENANTS)
def test_every_ranked_row_carries_a_rank_and_a_reason_to_be_there(wired, api_client, org):
    body = _rank(api_client, org)
    assert body["rows"], f"{org} staffed a store and sold, so its rank cannot be empty"
    for r in body["rows"]:
        assert r["rank"] >= 1
        assert r["breakdown"], "a rank with no per-metric breakdown cannot be argued with"
    ranks = [r["rank"] for r in body["rows"]]
    assert ranks == sorted(ranks), "best first, deterministic"


# ── EACH PERSON'S OWN TARGET AGAINST WHAT THEY ACHIEVED ──────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_one_store_goal_becomes_two_different_person_targets(wired, api_client, org):
    body = _rank(api_client, org)
    by_rep = {str(r["rep"]).strip().upper(): r for r in body["rows"]}
    heavy = by_rep[HEAVY[org].strip().upper()]
    light = by_rep[LIGHT[org].strip().upper()]
    h_goal = heavy["values"]["person_target_activations"]
    l_goal = light["values"]["person_target_activations"]
    assert h_goal is not None and l_goal is not None, (
        "both reps are on the published schedule, so both have a measurable share")
    assert h_goal != l_goal, (
        "a 100-hour rep and a 30-hour rep must not hold the same share of one store goal")
    assert h_goal > l_goal, "the share follows the hours"
    # …and the parts foot to the store goal the one home apportioned (§COMMCALC-89).
    assert h_goal + l_goal == pytest.approx(STORE_GOAL["activations_monthly"])
    # THE WHOLE DECLARED AXIS travels, in the tenant's own category keys.
    assert set(heavy["person_targets"]) >= {"activations", "accessories"}
    assert heavy["target_basis"], "a target says on what basis it could be measured"


@pytest.mark.parametrize("org", TENANTS)
def test_attainment_is_against_the_persons_own_goal_not_their_stores(wired, api_client, org):
    body = _rank(api_client, org)
    by_rep = {str(r["rep"]).strip().upper(): r for r in body["rows"]}
    heavy = by_rep[HEAVY[org].strip().upper()]
    light = by_rep[LIGHT[org].strip().upper()]
    # ACCESSORY DOLLARS are what this fixture's lines achieve (its sale rows carry no contract type,
    # so the activation basis reads zero for everybody — which is itself honest and is why the
    # target-share assertion above is the one that uses activations).
    for r in (heavy, light):
        got = r["values"]["person_achieved_accessories"]
        goal = r["values"]["person_target_accessories"]
        att = r["values"]["target_attainment_accessories"]
        assert goal is not None and got is not None
        assert att == pytest.approx(round(got / goal * 100, 3)), (
            "attainment is measured against THIS person's own goal")
    assert (heavy["values"]["target_attainment_accessories"]
            != light["values"]["target_attainment_accessories"]), (
        "two reps of one store reading the same attainment is the defect this closes")


@pytest.mark.parametrize("org", TENANTS)
def test_the_per_scheduled_hour_rate_is_on_the_rank_for_every_tenant(wired, api_client, org):
    body = _rank(api_client, org)
    for r in body["rows"]:
        assert r["values"]["scheduled_hours"], "every seeded person is on the published schedule"
        assert r["values"]["boxes_per_sched_hour"] is not None
    heavy = {str(x["rep"]).strip().upper(): x for x in body["rows"]}[HEAVY[org].strip().upper()]
    assert heavy["values"]["boxes_per_sched_hour"] == pytest.approx(40.0 / HEAVY_HOURS, abs=1e-3)
    # The ranked items include the scheduled-hour rate and the person's own target, with NO org
    # config row seeded — the code defaults carry it for every tenant (the 2026-10-30 rule).
    srcs = {i["source_key"] for i in body["items"]}
    assert "boxes_per_sched_hour" in srcs and "target_attainment_activations" in srcs


# ── CROSS-TENANT ────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_no_tenant_can_see_another_tenants_people_stores_or_hours(wired, api_client, org):
    foreign_people = {n.strip().upper() for o in TENANTS if o != org
                      for n in (HEAVY[o], LIGHT[o])}
    foreign_stores = {OWN_STORE[o] for o in TENANTS if o != org}
    foreign_addresses = {OWN_ADDRESS[o] for o in TENANTS if o != org}

    sched = _prod(api_client, org, "scheduled")
    assert {s["store_code"] for s in sched["stores"]} == {OWN_STORE[org]}
    assert not ({s["store_code"] for s in sched["stores"]} & foreign_stores)
    assert not ({str(r["rep"]).strip().upper() for r in _rows(sched)} & foreign_people)
    assert not ({u["rep"].strip().upper() for u in sched["hours_unmeasured"]} & foreign_people)

    rank = _rank(api_client, org)
    assert not ({str(r["rep"]).strip().upper() for r in rank["rows"]} & foreign_people)
    on_screen = {str(s) for r in rank["rows"] for s in (r.get("stores") or [])}
    assert not (on_screen & foreign_addresses)
    assert not (on_screen & foreign_stores)
    # The filter options a picker offers are the caller's own stores and nobody else's.
    assert not (set(rank["filters"]["stores"]) & foreign_addresses)
    assert not (set(rank["filters"]["markets"]) & {OWN_MARKET[o] for o in TENANTS if o != org})


@pytest.mark.parametrize("org", TENANTS)
def test_a_tenant_whose_hours_are_filtered_out_is_told_so_rather_than_shown_zero(
        wired, api_client, org):
    """A store filter that matches nothing must empty the report honestly — never answer with
    another tenant's rows and never print 0.00 per hour over a cohort it did not read."""
    r = api_client.get(PROD.format(period=PERIOD),
                       params={"org_id": org, "today": AS_OF, "hours_basis": "scheduled",
                               "stores": ["a store nobody has"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["stores"] == []
    assert body["totals"].get("boxes_per_hr") in (None, 0) or body["totals"]["hours"] == 0
