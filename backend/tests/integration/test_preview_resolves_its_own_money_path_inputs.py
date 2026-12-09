"""Integration: the plan preview resolves its OWN per-org inputs (index §COMMCALC-90.8).

Real routing, real middleware, the real `commission_engine.preview` body and the real
`GET /commcalc/commission-plans/preview` handler — over the in-memory database double, with conftest
blocking every outbound socket. There is no staging Supabase, so "integration" here means the app,
not a real database (docs/TESTING.md).

THE DEFECT, measured in-process against production on 2026-12-04. `preview()` took the two PER-ORG
inputs the money path resolves as OPTIONAL arguments every caller had to remember — `identity_map`
(who a POS salesperson is) and `source_mode` (which sales universe counts). The live Calculate path
passed both; this endpoint passed neither, and nor did ~17 of the ~22 call sites. Consequences on
screen, both of which look exactly like a rep who earned nothing:

  · Vzone (`f4f1c16e…`), September 2025, plan "Flat Comission": shipped **reps=2 $880.00** where the
    configured plan pays **reps=4 $1,855.00**. Vzone's roster stores short names (`Shweta`, `SS`,
    `Mailk`) while the POS feed rings the full ones (`Shweta Singh`, `the owner Singh`, `Jona Sejat`),
    so an employee-scope assignment pinned under the ROSTER name attached to NO plan and the rep was
    silently skipped. Reproduced in Sept 2025, Sept 2026 and Oct 2026.
  · Luxelink (`854f6d7b…`), August 2026: shipped **4,117 lines $2,248.69** against **11,047 lines
    $8,729.67** — understated by **$6,480.98** — because the tenant is configured
    `sales_source='union'` (mig 306) and the endpoint always read `legacy`.

WHAT THIS COVERS THAT THE DB-FREE HARNESS CANNOT
  · that the ENDPOINT — routing, handler, `sb()`, the lot — now answers with the bridge and the
    configured universe applied, with no query parameter and no caller cooperation;
  · that the real `router._sales_rows_union_txn` is the union actually read (the harness substitutes
    a stub for it to stay router-free);
  · that all FOUR live tenants get their OWN answer from their OWN declarations in one database, and
    that no tenant's bridge or universe reaches another tenant's request;
  · that the two tenants measured at $0.00 / 0 reps stay byte-identical.
"""
import pytest

VZONE = "f4f1c16e-2acf-4221-854a-c29a605754a7"
LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
CELLFONZ = "11111111-2222-3333-4444-555555555555"
NYLOG = "66666666-7777-8888-9999-000000000000"

PREVIEW = "/api/v1/commcalc/commission-plans/preview"
PERIOD = "September 2025"

PLAN_ID = "d843f8e7-cf75-44e8-82b3-1656ebc39021"      # Vzone's live "Flat Comission"
LUXE_PLAN = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

#: Vzone's live roster/POS pairs (production, 2026-12-04). The roster name is what the plan's
#: employee-scope assignment is pinned under; the POS feed rings the other one.
VZONE_PAIRS = [("Shweta Singh", "Shweta"), ("the owner Singh", "SS"), ("Jona Sejat", "Mailk")]
#: and the one rep whose two spellings already agree — the control that needs no bridge.
VZONE_EXACT = "Anum Khokhar"


def _plan(org, pid, name):
    return {"id": pid, "org_id": org, "name": name, "carrier_id": None, "is_active": True,
            "notes": None, "commission_basis": "rules", "activation_source": "inherit",
            "base_tier_metric": None}


def _rule(org, pid, rid, amount=10.0):
    return {"id": rid, "org_id": org, "plan_id": pid, "label": "Device", "match_field": "any",
            "match_op": "equals", "match_value": "", "qualifies": True,
            "payout_kind": "flat_per_unit", "amount": amount, "pct": 0.0, "tiered": False,
            "sort": 0}


def _assign(org, pid, roster_name):
    return {"id": f"a-{org[:4]}-{roster_name}", "org_id": org, "plan_id": pid, "scope": "employee",
            "scope_value": roster_name, "priority": 0}


def _sale(org, rep, tid, *, price=100.0):
    return {"id": tid, "org_id": org, "period": PERIOD, "period_month": 9, "period_year": 2025,
            "store": "Ave U", "salesperson": rep, "department": "Android - XP",
            "category": "Handset", "product_desc": "Phone", "contract_type": "New",
            "ext_price": price, "gp": price / 2, "trans_id": tid, "trans_date": "2025-09-04",
            "voided": "", "trans_type": "Sale", "serial_1": "356938035643809", "mdn": ""}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.commcalc import router as commcalc_router
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    for name in ("_ACFG_CACHE", "_CFG_CACHE"):
        cache = getattr(commcalc_router, name, None)
        if isinstance(cache, dict):
            cache.clear()
    return fake_supabase


def _seed_all(db):
    """ONE database holding all four live tenants, each with its OWN declarations. The only thing
    separating them is `org_id`, which is the whole point of the cross-tenant assertions."""
    plans = [_plan(VZONE, PLAN_ID, "Flat Comission"), _plan(LUXE, LUXE_PLAN, "Luxe Rules")]
    rules = [_rule(VZONE, PLAN_ID, "r-vz"), _rule(LUXE, LUXE_PLAN, "r-lx")]
    assigns = [_assign(VZONE, PLAN_ID, roster) for _pos, roster in VZONE_PAIRS]
    assigns.append(_assign(VZONE, PLAN_ID, VZONE_EXACT))
    assigns.append(_assign(LUXE, LUXE_PLAN, "Luxe Rep"))

    # Vzone: every rep has exactly one line, rung under the POS spelling.
    vz_lines = [_sale(VZONE, pos, f"VZ{i}") for i, (pos, _r) in enumerate(VZONE_PAIRS)]
    vz_lines.append(_sale(VZONE, VZONE_EXACT, "VZX"))
    # Luxelink: BOTH sales tables hold rows, which is the shape that hides the universe defect —
    # 'legacy' reads raw_sales and only falls back to the feed when raw_sales is EMPTY, so legacy
    # sees 1 line ($10.00) and the union sees 4 ($40.00).
    lx_raw = [_sale(LUXE, "Luxe Rep", "LX1")]
    lx_feed = [_sale(LUXE, "Luxe Rep", f"LX{i}") for i in (2, 3, 4)]

    db.seed("commcalc.commission_plan", plans)
    db.seed("commcalc.commission_rule", rules)
    db.seed("commcalc.commission_tier", [])
    db.seed("commcalc.commission_plan_assignment", assigns)
    db.seed("commcalc.raw_sales", vz_lines + lx_raw)
    db.seed("commcalc.daily_sales_feed", lx_feed)
    # ── each tenant's OWN declarations ────────────────────────────────────────────────────────────
    db.seed("commcalc.name_map", [
        {"org_id": VZONE, "epay_salesperson": pos, "storeops_name": roster}
        for pos, roster in VZONE_PAIRS])
    db.seed("commcalc.rep_aliases", [])
    db.seed("commcalc.commission_org_config", [
        {"org_id": VZONE, "sales_source": "legacy"},
        {"org_id": LUXE, "sales_source": "union"},
        {"org_id": CELLFONZ, "sales_source": "union"},
        {"org_id": NYLOG, "sales_source": "legacy"}])


def _body(api_client, org, period=PERIOD, **params):
    r = api_client.get(PREVIEW, params={"period": period, "org_id": org, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _reps(body):
    return sorted(str(r.get("rep") or "") for r in (body.get("by_rep") or []))


def _payout(body):
    return float((body.get("totals") or {}).get("payout") or 0.0)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
class TestVzoneTheBridgedRepsAreNoLongerSkipped:
    """The reported defect: reps=2 where the configured plan pays reps=4."""

    def test_every_rep_whose_roster_name_differs_is_paid(self, wired, api_client):
        _seed_all(wired)
        body = _body(api_client, VZONE)
        assert _reps(body) == sorted([pos for pos, _r in VZONE_PAIRS] + [VZONE_EXACT])
        assert _payout(body) == pytest.approx(40.00)

    def test_each_bridged_rep_attaches_the_plan_by_name(self, wired, api_client):
        _seed_all(wired)
        rows = {r["rep"]: r for r in _body(api_client, VZONE)["by_rep"]}
        for pos, _roster in VZONE_PAIRS:
            assert rows[pos]["plan_name"] == "Flat Comission", pos
            assert float(rows[pos]["total_payout"]) > 0, pos

    def test_the_un_bridged_rep_is_untouched(self, wired, api_client):
        """The control: a rep whose two spellings already agree matched before and still matches."""
        _seed_all(wired)
        rows = {r["rep"]: r for r in _body(api_client, VZONE)["by_rep"]}
        assert rows[VZONE_EXACT]["plan_name"] == "Flat Comission"

    def test_a_tenant_that_declares_no_bridge_gets_none(self, wired, api_client):
        """Nothing declared means nothing identified — never another tenant's pairs. With Vzone's
        name_map rows removed, the three bridged reps drop back out and ONLY the exact match pays,
        which is precisely the shipped figure this change replaces."""
        _seed_all(wired)
        wired.seed("commcalc.name_map", [])
        body = _body(api_client, VZONE)
        assert _reps(body) == [VZONE_EXACT]
        assert _payout(body) == pytest.approx(10.00)


class TestLuxelinkTheConfiguredSalesUniverseIsRead:
    """The second half of the same class: a per-org input nobody passed."""

    def test_the_union_universe_is_read_with_no_query_parameter(self, wired, api_client):
        _seed_all(wired)
        body = _body(api_client, LUXE)
        assert _reps(body) == ["Luxe Rep"]
        # 4 transactions across the two tables, deduped by trans_id — not raw_sales' 1.
        assert _payout(body) == pytest.approx(40.00)

    def test_a_tenant_configured_legacy_still_reads_legacy(self, wired, api_client):
        """The config row is the only thing that decides this, so flipping it flips the read back —
        an instant revert, and proof the universe is not hardcoded on."""
        _seed_all(wired)
        wired.seed("commcalc.commission_org_config", [
            {"org_id": VZONE, "sales_source": "legacy"},
            {"org_id": LUXE, "sales_source": "legacy"}])
        assert _payout(_body(api_client, LUXE)) == pytest.approx(10.00)

    def test_an_absent_config_row_is_the_house_answer(self, wired, api_client):
        _seed_all(wired)
        wired.seed("commcalc.commission_org_config", [])
        assert _payout(_body(api_client, LUXE)) == pytest.approx(10.00)
        # …and Vzone, whose own answer IS legacy, is unmoved by the row going away.
        assert _payout(_body(api_client, VZONE)) == pytest.approx(40.00)


class TestCrossTenantNoDeclarationLeaks:
    """Owner directive 2026-10-30 — a vocabulary a tenant declares is that tenant's alone."""

    def test_vzones_bridge_never_reaches_luxelinks_read(self, wired, api_client):
        _seed_all(wired)
        # Pin a Luxelink assignment under a VZONE roster name and ring the matching VZONE POS name
        # in Luxelink's feed. Only Vzone declares that pair, so Luxelink must NOT attach it.
        wired.seed("commcalc.commission_plan_assignment",
                   wired.rows("commcalc.commission_plan_assignment")
                   + [_assign(LUXE, LUXE_PLAN, "Shweta")])
        wired.seed("commcalc.daily_sales_feed",
                   wired.rows("commcalc.daily_sales_feed") + [_sale(LUXE, "Shweta Singh", "LXS")])
        rows = {r["rep"]: r for r in _body(api_client, LUXE)["by_rep"]}
        assert "Shweta Singh" not in rows, rows
        # and Vzone's own read is unchanged by Luxelink's row existing
        assert _payout(_body(api_client, VZONE)) == pytest.approx(40.00)

    def test_the_two_zero_tenants_stay_byte_identical(self, wired, api_client):
        """Cellfonz R Us and NY LOGISTICS measured $0.00 / 0 reps on every month checked: neither
        has a commission plan here, so neither input can move their answer."""
        _seed_all(wired)
        for org in (CELLFONZ, NYLOG):
            body = _body(api_client, org)
            assert (body.get("by_rep") or []) == [], (org, body)
            assert _payout(body) == pytest.approx(0.00), org

    def test_each_tenant_resolves_its_own_universe_from_one_database(self, wired, api_client):
        from app.modules.commcalc import money_path_inputs as mpi
        _seed_all(wired)
        for org, want in ((VZONE, "legacy"), (LUXE, "union"),
                          (CELLFONZ, "union"), (NYLOG, "legacy")):
            assert mpi.sales_source_mode(wired, org) == want, org
        assert len(mpi.rep_canon_map(wired, VZONE)) == len(VZONE_PAIRS)
        for org in (LUXE, CELLFONZ, NYLOG):
            assert mpi.rep_canon_map(wired, org) == {}, org


class TestTheRouterNamesStillDelegate:
    """Every existing caller binds to the router names (dozens of call sites, several locks and two
    monkeypatching test suites). They keep their names and signatures and read the one home."""

    def test_rep_canon_map_and_sales_source_mode_agree_with_the_one_home(self, wired):
        from app.modules.commcalc import money_path_inputs as mpi
        from app.modules.commcalc import router as r
        _seed_all(wired)
        assert r._rep_canon_map(wired, VZONE) == mpi.rep_canon_map(wired, VZONE)
        assert r._sales_source_mode(wired, LUXE) == mpi.sales_source_mode(wired, LUXE) == "union"
        assert r._commission_org_config(wired, LUXE)["sales_source"] == "union"
        assert r._commission_org_config(wired, VZONE)["sales_source"] == "legacy"

    def test_the_calculate_paths_explicit_inputs_are_the_same_values(self, wired):
        """What makes this a CONVERGENCE and not a new behaviour: the values the read side now
        resolves are the ones the Calculate path has always passed."""
        from app.modules.commcalc import money_path_inputs as mpi
        from app.modules.commcalc import router as r
        _seed_all(wired)
        for org in (VZONE, LUXE, CELLFONZ, NYLOG):
            assert mpi.resolve(wired, org) == (r._rep_canon_map(wired, org),
                                               r._sales_source_mode(wired, org)), org
