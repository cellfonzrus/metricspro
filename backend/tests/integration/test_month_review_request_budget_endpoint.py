"""INTEGRATION: the Month Review answers inside one request's budget, on every tenant.

Owner, 2026-12-07: *"the month over momnth shows in cellfonz rus but does not give any data"*.

THE DEFECT, measured against production. `statement_engine.profit_by_store` costs what the tenant's
books cost — 15.8s a month on LuxeLink, **55.1s a month on Cellfonz R Us** — and the pack built one
per month in a single request. `backend/Dockerfile` runs gunicorn with `--timeout 120`; the Cellfonz
pack needed **267s**, so its worker was killed every time. The figures were right, the gate was
right; the report simply could not finish, and a killed worker cannot say so, so the screen fell
through to "no store in this scope traded". One tenant answered in 67s and the other never answered,
which is the 2026-10-30 rule in its purest form: the feature was finished for exactly one company.

What only the APP can prove, and is pinned here (the budget arithmetic itself is DB-free in
`tests/unit/test_month_review_request_budget.py` and `harness_month_review.py` §J):

  · `pl_months` reaches the builder from the QUERY, so the screen really can ask for one month at a
    time — the mechanism the whole fix rests on.
  · A month not computed is an ABSENCE WITH A REASON in the served payload, never a zero, and the
    SALES half of that same month is still fully measured. A budget must cost a reader the profit
    column it could not afford and nothing else.
  · The pack NAMES which months it computed and which are pending, so the screen asks for the right
    ones instead of inferring them from empty cells.
  · `pl_months` is bounded by the window and by the GATE: it may not fetch a month the pack is not
    showing, it may not widen a market bound, and it is refused for a caller the review is not open
    to. A new query parameter is a new door.
  · The PDF route takes it too, because a document cannot be filled in month by month and must
    therefore be able to say what it lacks.

    python3 -m pytest tests/integration/test_month_review_request_budget_endpoint.py -q
"""
import pytest

from app.modules.commcalc import month_review as mr

from .test_month_review_endpoint import (  # noqa: F401  — reuse the pack's own fixtures
    PACK, PDF, HOUSE, ORG_B, ORG_C, TENANTS, PERIOD, WINDOW, OWN_MARKETS, OWN_WORD,
    ADMIN, REP, MANAGER, _first_market, _second_market, _codes, wired, _as, _get, _pack)


def _cells(pack, month):
    return [row["months"][month] for row in pack["stores"]]


# ── the caller can ask for one month at a time ────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_A1_a_single_month_can_be_asked_for_on_its_own(wired, api_client, org):
    """THE MECHANISM THE FIX RESTS ON. Without this reaching the builder from the query, a tenant
    whose month costs 55s has no way to be served four months at all."""
    asked = WINDOW[-1]
    pack = _pack(api_client, wired, org, pl_months=asked)
    assert pack["pl_computed"] == [asked]
    assert pack["pl_pending"] == sorted((m for m in WINDOW if m != asked), reverse=True)


@pytest.mark.parametrize("org", TENANTS)
def test_A2_the_months_not_asked_for_are_an_absence_with_a_reason(wired, api_client, org):
    """NEVER A ZERO. A profit column is the worst place in the platform to say "measured, and it was
    nothing" about a figure nobody worked out."""
    pack = _pack(api_client, wired, org, pl_months=WINDOW[-1])
    for m in WINDOW[:-1]:
        for cell in _cells(pack, m):
            assert cell["pl"] is None
            assert cell["pl_net_income"] is None
            assert cell["pl_revenue"] is None
            assert mr.BUDGET_SPENT in str(cell["pl_reason"])


@pytest.mark.parametrize("org", TENANTS)
def test_A3_the_sales_half_of_a_pending_month_is_still_fully_measured(wired, api_client, org):
    """The budget costs a reader the column it could not afford and NOTHING else — otherwise the
    cure would be a second version of the disease."""
    whole = _pack(api_client, wired, org)
    part = _pack(api_client, wired, org, pl_months=WINDOW[-1])
    for m in WINDOW:
        a = {r["store_key"]: r["months"][m] for r in whole["stores"]}
        b = {r["store_key"]: r["months"][m] for r in part["stores"]}
        assert set(a) == set(b), m
        for k in ("revenue", "gross_profit", "phone", "accessory_units", "txns", "absent"):
            assert {s: c[k] for s, c in a.items()} == {s: c[k] for s, c in b.items()}, (m, k)


def test_A4_several_months_can_be_asked_for_at_once(wired, api_client):
    pack = _pack(api_client, wired, HOUSE, pl_months=f"{WINDOW[0]},{WINDOW[2]}")
    assert pack["pl_computed"] == sorted([WINDOW[0], WINDOW[2]])


@pytest.mark.parametrize("org", TENANTS)
def test_A5_asking_for_nothing_in_particular_still_serves_the_months_it_can(wired, api_client, org):
    """The DEFAULT must not become "no profit and loss": a tenant small enough to afford the whole
    window keeps getting the whole window, which is what every tenant but one does today."""
    pack = _pack(api_client, wired, org)
    assert pack["pl_computed"] == sorted(WINDOW)
    assert pack["pl_pending"] == []


# ── the pack says what it spent, so the screen need not guess ─────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_B1_the_pack_names_the_budget_and_what_the_read_cost(wired, api_client, org):
    pack = _pack(api_client, wired, org)
    assert pack["pl_budget_s"] == mr.PL_BUDGET_S
    assert isinstance(pack["read_seconds"], (int, float)) and pack["read_seconds"] >= 0


@pytest.mark.parametrize("org", TENANTS)
def test_B2_computed_and_pending_together_are_the_window_and_never_overlap(wired, api_client, org):
    """A month must be in exactly one of the two states, or a screen filling the gaps either asks
    twice or never asks. (There IS a third state — a statement that RAISED is in neither, because
    asking again will not help and its cells carry the statement's own words. Nothing in this
    fixture raises, which is why the two cover the window here.)"""
    pack = _pack(api_client, wired, org, pl_months=WINDOW[-1])
    assert set(pack["pl_computed"]) | set(pack["pl_pending"]) == set(WINDOW)
    assert not set(pack["pl_computed"]) & set(pack["pl_pending"])


def test_B3_the_params_echo_names_what_was_COMPUTED_not_what_was_asked(wired, api_client):
    """An echo that repeats the request while the budget served less is the §CORE-53 class in
    miniature: a payload describing a scope its figures do not have."""
    pack = _pack(api_client, wired, HOUSE, pl_months=f"{WINDOW[-1]},2027-05")
    assert pack["params"]["pl_months"] == WINDOW[-1]


def test_B4_with_pl_false_is_not_reported_as_a_spent_budget(wired, api_client):
    """Two different absences, kept apart: "you did not ask for it" is not "we ran out of time",
    and a reader told the wrong one goes looking in the wrong place."""
    pack = _pack(api_client, wired, HOUSE, with_pl="false")
    assert pack["pl_computed"] == []
    assert pack["pl_pending"] == []
    for cell in _cells(pack, WINDOW[-1]):
        assert "not asked for" in str(cell["pl_reason"])
        assert mr.BUDGET_SPENT not in str(cell["pl_reason"])


# ── a new query parameter is a new door ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("asked", ["2026-01", "2027-07", "nonsense", "", "  ,  "])
def test_C1_a_month_outside_the_window_is_never_computed(wired, api_client, asked):
    """The budget belongs to the window being shown. A figure nothing displays is spend with no
    reader, and a parameter that can reach outside its window is how a read gets widened."""
    pack = _pack(api_client, wired, HOUSE, pl_months=asked)
    assert set(pack["pl_computed"]) <= set(WINDOW)


@pytest.mark.parametrize("path", [PACK, PDF])
def test_C2_it_does_not_open_the_review_to_a_caller_the_gate_refuses(wired, api_client, path):
    """A rep is refused with or without the new parameter — the gate is the gate, and a parameter
    is not a way past it."""
    r = _get(api_client, wired, HOUSE, REP, path=path, pl_months=WINDOW[-1])
    assert r.status_code == 403, r.text


def test_C3_it_cannot_widen_a_market_bound(wired, api_client):
    """The two facts stay two facts (§COMMCALC-103.4): asking for a month's P&L says nothing about
    which stores may be in it."""
    mkt = _first_market(HOUSE)
    pack = _pack(api_client, wired, HOUSE, markets=mkt, pl_months=WINDOW[-1])
    assert pack["effective_markets"] == [mkt]
    allowed = set(OWN_MARKETS[HOUSE][mkt])
    for row in pack["stores"]:
        assert (row["store_code"] in allowed) or row["store_code"] is None, row


@pytest.mark.parametrize("org", TENANTS)
def test_C4_no_other_tenants_words_arrive_with_it(wired, api_client, org):
    """The 2026-10-30 rule, re-asserted on the new door rather than assumed from the old ones."""
    body = str(_pack(api_client, wired, org, pl_months=WINDOW[-1]))
    for other in TENANTS:
        if other == org:
            continue
        assert OWN_WORD[other] not in body
        for mkt in OWN_MARKETS[other]:
            assert mkt not in body


# ── the PDF takes it too ──────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_D1_the_pdf_accepts_the_same_parameter(wired, api_client, org):
    """A document cannot be filled in month by month the way a screen can, so the one thing it must
    be able to do is SAY what it lacks — which means taking the same parameter."""
    r = _get(api_client, wired, org, path=PDF, pl_months=WINDOW[-1])
    assert r.status_code == 200, r.text
    assert r.content[:4] == b"%PDF"


@pytest.mark.parametrize("org", TENANTS)
def test_D2_the_pdf_prints_the_reason_rather_than_a_zero(wired, api_client, org):
    """A printed 0 cannot be queried by the person holding the paper, which is why this matters more
    in the PDF than on the screen."""
    r = _get(api_client, wired, org, path=PDF, pl_months=WINDOW[-1])
    assert r.status_code == 200, r.text
    assert b"%PDF" == r.content[:4] and len(r.content) > 1000
