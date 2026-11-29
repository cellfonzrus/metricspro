"""Integration: the Ready App basis the owner declared reaches the PAY PATH for later months too.

THE MEASURED DEFECT (production, read-only 2026-11-29). `commcalc.payout_config` is keyed
(org_id, period) and `_calc_inputs` handed the engine the ONE row for the period being calculated,
so `kpi_boostapp_basis = 'exec_new_activations'` — the owner's 2026-09-27 ruling, stored on the
September 2026 row — applied to September and to nothing after it. October's row carried NULL,
November has no row at all, and both fell back to `feed_prepaid`, whose denominator
(`raw_dlar_rep.ga_prepaid`) stopped arriving from Elevate Go in July 2026:

    rep_commissions.kpi_values->>'boostapp', house org, live
      September 2026   40 of 44 reps scored (max 90.3%)
      October  2026     0 of 44
      November 2026     0 of 42
    raw_dlar_rep, same org: boost_ready_bounty 426 / 452 / 377 — the numerator arrived every month.

These tests drive the REAL gathering and the REAL engine (`_calc_inputs` → `_calc_rep_rows`) over
seeded rows, for THREE tenants that have declared three different things — because a feature measured
against the house org alone is the 2026-10-30 directive's own failure shape.
"""
import pytest

from app.modules.commcalc import kpi_failing as kf

EXEC = kf.BOOSTAPP_BASIS_EXEC
FEED = kf.BOOSTAPP_BASIS_FEED

# three tenants: one that declared the ruling in September, one that declared nothing ever, one that
# declared the ruling and then deliberately went back to the feed basis.
DECLARED = "00000000-0000-0000-0000-000000000001"
SILENT = "00000000-0000-0000-0000-0000000000aa"
REVERTED = "00000000-0000-0000-0000-0000000000bb"

STORE = "11636 Springfield Blvd"
REP = "WALEED"
SEPT, OCT, NOV = "September 2026", "October 2026", "November 2026"

# four premium activations and one upgrade, so `new_activation_units` is 4 for every tenant
_SALES = [
    {"trans_id": "1001", "contract_type": "New Activation", "salesperson": REP,
     "user_login": "waleed", "store": STORE, "mdn": "9170000001"},
    {"trans_id": "1002", "contract_type": "New Activation", "salesperson": REP,
     "user_login": "waleed", "store": STORE, "mdn": "9170000002"},
    {"trans_id": "1003", "contract_type": "Port In", "salesperson": REP,
     "user_login": "waleed", "store": STORE, "mdn": "9170000003"},
    {"trans_id": "1004", "contract_type": "Port In", "salesperson": REP,
     "user_login": "waleed", "store": STORE, "mdn": "9170000004"},
    {"trans_id": "1005", "contract_type": "Upgrade", "salesperson": REP,
     "user_login": "waleed", "store": STORE, "mdn": "9170000005"},
]
NEW_ACTIVATIONS = 4
BOUNTY = 3                     # 3 of 4 → 75.0%, which clears the 65 target
EXPECTED_EXEC_RATE = BOUNTY / NEW_ACTIVATIONS * 100.0


def _sales_for(org, period):
    return [dict(r, org_id=org, period=period, gp=0, ext_price=0, voided="", trans_type="Sale")
            for r in _SALES]


def _rep_row(org, period):
    """The live November shape: the bounty arrived, the feed's prepaid denominator did NOT, and so the
    ingest-derived `boost_app_pct` is NULL. This row is why the legacy basis has nothing to say."""
    return {"org_id": org, "period": period, "rep_name": REP, "store": STORE,
            "boost_ready_bounty": BOUNTY, "ga_prepaid": None, "boost_app_pct": None,
            "atu_pct": 60.0, "device_insurance_pct": 90.0, "byod_pct": 40.0}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.commcalc import router as commcalc_router
    monkeypatch.setattr("app.modules.commcalc.router.sb", lambda: fake_supabase)
    for name in ("_ACFG_CACHE", "_CFG_CACHE"):
        cache = getattr(commcalc_router, name, None)
        if isinstance(cache, dict):
            cache.clear()

    sales, reps, cfg, carriers = [], [], [], []
    for org in (DECLARED, SILENT, REVERTED):
        for period in (SEPT, OCT, NOV):
            sales += _sales_for(org, period)
            reps.append(_rep_row(org, period))
        carriers.append({"id": f"c-{org[-2:]}", "org_id": org, "name": "Boost", "code": "boost",
                         "is_default": True})
    # THE LIVE DECLARATION SHAPE, per tenant.
    cfg += [{"org_id": DECLARED, "period": SEPT, "kpi_boostapp_basis": EXEC,
             "kpi_boostapp_target": 65},
            {"org_id": DECLARED, "period": OCT, "kpi_boostapp_basis": None,
             "kpi_boostapp_target": 65}]          # …and NO November row at all
    cfg += [{"org_id": SILENT, "period": p, "kpi_boostapp_basis": None, "kpi_boostapp_target": 65}
            for p in (SEPT, OCT, NOV)]
    cfg += [{"org_id": REVERTED, "period": SEPT, "kpi_boostapp_basis": EXEC,
             "kpi_boostapp_target": 65},
            {"org_id": REVERTED, "period": OCT, "kpi_boostapp_basis": FEED,
             "kpi_boostapp_target": 65}]
    fake_supabase.seed("commcalc.raw_sales", sales)
    fake_supabase.seed("commcalc.daily_sales_feed", sales)
    fake_supabase.seed("commcalc.raw_dlar_rep", reps)
    fake_supabase.seed("commcalc.payout_config", cfg)
    fake_supabase.seed("commcalc.carrier", carriers)
    return fake_supabase


def _rate(wired, org, period):
    from app.modules.commcalc.router import _calc_inputs, _calc_rep_rows
    inp = _calc_inputs(wired, org, period)
    rows = _calc_rep_rows(inp, period)["commissions"]
    row = next(r for r in rows if str(r.get("epay_salesperson", "")).upper() == REP)
    return row["kpi_values"]["boostapp"]


# ── the tenant that declared the ruling: it must hold for every later month ──────────────────────
def test_the_month_the_ruling_was_declared_in_scores(wired):
    assert _rate(wired, DECLARED, SEPT) == pytest.approx(EXPECTED_EXEC_RATE)


@pytest.mark.parametrize("period", [OCT, NOV])
def test_the_later_months_score_instead_of_going_blank(wired, period):
    """THE DEFECT: October's row is NULL and November has no row — both read None before this."""
    assert _rate(wired, DECLARED, period) == pytest.approx(EXPECTED_EXEC_RATE)


def test_the_declaration_is_what_the_gathering_hands_the_engine(wired):
    from app.modules.commcalc.router import _calc_inputs
    inp = _calc_inputs(wired, DECLARED, NOV)
    decls = inp["cfg"]["boostapp_basis_declarations"]
    assert {str(r.get("period")) for r in decls} == {SEPT, OCT}
    assert kf.basis_in_force(decls, NOV) == {"basis": EXEC, "declared_in": SEPT, "ignored": ()}


# ── the tenant that declared nothing: byte-identical to before, which is the money pin ──────────
@pytest.mark.parametrize("period", [SEPT, OCT, NOV])
def test_a_tenant_that_declared_nothing_is_untouched(wired, period):
    """`None` — no basis and no stored column — is the honest answer and never a 0% failure."""
    assert _rate(wired, SILENT, period) is None


# ── the tenant that went back to the feed basis: a declaration both ways ────────────────────────
def test_going_back_to_the_feed_basis_is_honoured_and_also_carries_forward(wired):
    assert _rate(wired, REVERTED, SEPT) == pytest.approx(EXPECTED_EXEC_RATE)
    assert _rate(wired, REVERTED, OCT) is None     # the feed basis, whose denominator is gone
    assert _rate(wired, REVERTED, NOV) is None     # …and it stands for November too


# ── no tenant's declaration may reach another tenant's calculation ──────────────────────────────
def test_no_tenants_declaration_reaches_another_tenants_pay(wired):
    assert _rate(wired, DECLARED, NOV) is not None
    assert _rate(wired, SILENT, NOV) is None
    assert _rate(wired, REVERTED, NOV) is None


def test_the_declaration_read_is_org_scoped(wired):
    from app.modules.commcalc.router import _calc_inputs
    _calc_inputs(wired, SILENT, NOV)
    reads = [f for key, f in wired.reads if key == "commcalc.payout_config"]
    assert reads, "payout_config was not read at all"
    for filters in reads:
        assert ("eq", "org_id", SILENT) in filters


def test_the_declarations_handed_over_are_only_this_tenants(wired):
    from app.modules.commcalc.router import _calc_inputs
    inp = _calc_inputs(wired, SILENT, NOV)
    orgs = {str(r.get("org_id")) for r in inp["cfg"]["boostapp_basis_declarations"]}
    assert orgs == {SILENT}
