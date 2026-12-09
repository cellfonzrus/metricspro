"""A DECLARED GOAL REACHES THE TARGET SCREENS, AND A MEASURED ONE IS NOT TYPED IN.

OWNER REPORT (the owner, 2026-12-03, verbatim): *"im not able to add a target for tablets as a goal in
vzone , im sure that is not avaivle in other tenansta also , need to let the user decide what goals
are tehre rather than have them hard coded"*.

MEASURED LIVE BEFORE THE FIX. `GET /commcalc/targets/{period}/axis` answers "what is targetable for
this tenant". For Vzone it returned exactly four categories — activations, upgrades, byod,
accessories — because Vzone holds ZERO `closing_count_field_def` rows and those four are physical
columns on `commcalc.targets` (mig 006). Across all four tenants fifteen categories are declared and
none is a tablet, so Tablets was unreachable everywhere.

WHAT THIS FILE TESTS, through the REAL handlers reading a seeded double:
  1. the REGRESSION — a tenant that declares nothing still gets exactly the four built-ins
  2. a declared goal with a MEASURE appears on the axis and is `sales_feed`-sourced, so no screen
     asks a rep to type it
  3. the achieved figure is COUNTED from the feed, once per sale and not once per line
  4. a rep's typed figure is NOT added on top of a measured one (§ACCOUNT-03 at the goal grain)
  5. a rep-typed goal still behaves exactly as it did
  6. TWO TENANTS with different declarations, and neither one's vocabulary reaches the other's read

THE TRAPS THIS FILE WAS WRITTEN AROUND, each of which makes an assertion pass against an UNFIXED
server (see `testing-targets-endpoints-two-traps`):
  * `storeops.router.sb()` is the storeops-SCHEMA client and `commcalc.router.sb()` the
    default-schema one. Patch both to one object and RBAC reads as OFF, every scope is unrestricted,
    and every narrowing assertion passes regardless of the handler.
  * `commcalc.targets`' physical columns are `activations_monthly` / `upgrades_monthly` /
    `accessories_monthly`. Seed the short spellings and the store is dropped from the payload and
    every per-category assertion passes over nothing. The names are DEREFERENCED from the engine.
  * `_fetch_actuals` hands its raw union rows back through the `rows_out` OUT-PARAMETER, and the
    goal measure reads THOSE. A stub that ignores `rows_out` measures an empty feed, so every
    measured figure would be 0.0 and §3 would pass against a handler that never counted anything.
    The stub here fills it, keyed by org.
"""
import pytest

from app.modules.commcalc import targets_engine
from app.modules.commcalc import goal_measure as GM

ORG_A = "11111111-1111-1111-1111-111111111111"      # declares a MEASURED tablets goal
ORG_B = "22222222-2222-2222-2222-222222222222"      # declares a REP-TYPED printing goal
ORG_Z = "33333333-3333-3333-3333-333333333333"      # declares NOTHING — the Vzone shape
PERIOD = "November 2026"
DAY = "2026-11-03"

UID = {"admA": "uid-adm-a", "admB": "uid-adm-b", "admZ": "uid-adm-z"}
HDR = {k: f"Bearer {v}" for k, v in UID.items()}
_BY_TOKEN = {v: UID[k] for k, v in HDR.items()}

STORE = {ORG_A: "S1", ORG_B: "T1", ORG_Z: "Z1"}

# ── Each tenant's OWN declarations. A1 is the owner's ask: a tablets goal nobody types in. ───────
DEFS = {
    ORG_A: [{"id": "dA", "org_id": ORG_A, "field_key": "tablets", "label": "Tablets",
             "value_kind": "count", "declared_by": "store", "is_active": True, "sort_order": 40,
             "goal_measure": "device_class:tablet"}],
    ORG_B: [{"id": "dB", "org_id": ORG_B, "field_key": "printing", "label": "Printing",
             "value_kind": "amount", "declared_by": "store", "is_active": True, "sort_order": 50,
             "goal_measure": None}],
    ORG_Z: [],
}

# One tablet activation as a feed really carries it: the device, its plan and its SIM — THREE lines,
# ONE sale. Plus one phone sale, which must not count. Store spelled as the feed spells it.
def _feed_rows(org):
    store = STORE[org]
    tablet = [
        {"trans_id": "TX1", "trans_date": DAY, "store": store, "salesperson": "AMIR",
         "department": "BrandedHandset", "category": "KittedBranded",
         "product_desc": "Samsung Galaxy Tab A11+ 5G", "serial_1": "356938035643809",
         "ext_price": 279.99, "gp": 80.0},
        {"trans_id": "TX1", "trans_date": DAY, "store": store, "salesperson": "AMIR",
         "department": "RatePlan", "category": "", "product_desc": "Min $50 tablet plan"},
        {"trans_id": "TX1", "trans_date": DAY, "store": store, "salesperson": "AMIR",
         "department": "SimMarketplace", "category": "", "product_desc": "SIM Kit",
         "serial_1": "8901260882909876543"},
    ]
    phone = [
        {"trans_id": "TX2", "trans_date": DAY, "store": store, "salesperson": "AMIR",
         "department": "BrandedHandset", "category": "KittedBranded",
         "product_desc": "Apple iPhone 16 128GB", "serial_1": "356938035643810",
         "ext_price": 899.0, "gp": 120.0},
    ]
    return tablet + phone


def _admin(org, suffix):
    return {"id": f"au-adm-{suffix}", "org_id": org, "auth_id": UID[f"adm{suffix}"],
            "role": "admin", "employee_id": None, "is_active": True}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """RBAC on, three tenants, the REAL axis and summary handlers reading the double."""
    from app.modules.commcalc import router as cr

    # TWO DIFFERENT CLIENTS. Patching both to one object turns RBAC off and makes every scope
    # unrestricted, which is how a narrowing test passes against a server that never narrowed.
    monkeypatch.setattr("app.modules.storeops.router.sb",
                        lambda: fake_supabase.schema("storeops"), raising=False)
    monkeypatch.setattr("app.modules.commcalc.router.sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.closing.router.sb", lambda: fake_supabase, raising=False)
    for mod in ("app.modules.storeops.router", "app.modules.commcalc.router",
                "app.modules.closing.router"):
        monkeypatch.setattr(f"{mod}.get_supabase", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: _BY_TOKEN.get((a or "").strip()))
    monkeypatch.setattr(
        "app.core.tenant_middleware.caller_app_user_http",
        lambda uid, cols="*": next(
            (u for u in (fake_supabase.schema("storeops").table("app_users").select("*")
                         .execute().data or []) if u.get("auth_id") == uid), None))

    # ── The feed. ORG-KEYED, and the stub FILLS `rows_out`, because that out-parameter is what the
    # goal measure reads. A stub that ignored it would hand the measure an empty feed and every
    # "counted from the feed" assertion would pass against a handler that counted nothing.
    aggregated = {}
    for org in (ORG_A, ORG_B, ORG_Z):
        aggregated[org] = [{"store_code": STORE[org], "rep_name": "AMIR", "trans_date": DAY,
                            "prem": 2.0, "byod": 0.0, "upg": 0.0, "acc": 0.0,
                            "setup": 0.0, "box": 2.0, "billpay": 0.0}]

    def _fake_actuals(client, org_id, period, rows_out=None, *a, **k):
        if rows_out is not None:
            rows_out.extend(_feed_rows(org_id))
        return list(aggregated.get(org_id, []))

    monkeypatch.setattr(cr, "_fetch_actuals", _fake_actuals, raising=False)
    monkeypatch.setattr(cr, "_fetch_shifts",
                        lambda client, start, end, org_id, *a, **k: [
                            {"store_code": STORE[org_id], "employee_name": "AMIR",
                             "shift_date": DAY, "hours": 8.0}], raising=False)
    # The feed's store spelling IS the store code in this double, so the real resolver's job is
    # trivial here — but it is still the real one, so a change that stopped resolving would show.
    monkeypatch.setattr(cr, "_store_code_resolver",
                        lambda client, org_id: (lambda s: str(s or "").strip().upper()),
                        raising=False)

    fake_supabase.seed_rpc("storeops.org_span_for_manager", lambda params: [])
    fake_supabase.seed("storeops.app_config", [{"id": 1, "rbac_enabled": True}])
    fake_supabase.seed("storeops.app_users",
                       [_admin(ORG_A, "A"), _admin(ORG_B, "B"), _admin(ORG_Z, "Z")])
    fake_supabase.seed("storeops.employees", [])
    fake_supabase.seed("storeops.roles", [])
    fake_supabase.seed("storeops.stores", [
        {"id": f"s-{org}", "org_id": org, "store_code": STORE[org],
         "address": f"1 {STORE[org]} St", "is_active": True, "monthly_target": 0}
        for org in (ORG_A, ORG_B, ORG_Z)])
    fake_supabase.seed("storeops.shifts", [])
    fake_supabase.seed("storeops.timelog", [])
    # THE DECLARATIONS — each tenant's own rows, in the one registry (mig 1072 + 1144).
    fake_supabase.seed("commcalc.closing_count_field_def",
                       DEFS[ORG_A] + DEFS[ORG_B] + DEFS[ORG_Z])
    fake_supabase.seed("commcalc.closing_tender_def", [])
    fake_supabase.seed("commcalc.daily_closing", [])
    fake_supabase.seed("commcalc.closing_metric_line", [])
    fake_supabase.seed("commcalc.installment_category_rule", [])
    # Targets. The column names are DEREFERENCED from the engine: seeded under the short spellings
    # the monthly sum is 0, the store is dropped, and every assertion passes over an empty payload.
    fake_supabase.seed("commcalc.targets", [
        {"id": f"tg-{org}", "org_id": org, "period": PERIOD, "store_code": STORE[org],
         **{targets_engine.BUILTIN_TARGET_COLUMN[c]: v for c, v in
            (("activations", 100), ("upgrades", 50), ("accessories", 5000))}}
        for org in (ORG_A, ORG_B, ORG_Z)])
    # A target for the DECLARED goals, in the home mig 1074 gave them.
    fake_supabase.seed("commcalc.target_line", [
        {"id": "tl-a", "org_id": ORG_A, "period": PERIOD, "store_code": "S1",
         "metric_key": "tablets", "grain": "month", "target_value": 20},
        {"id": "tl-b", "org_id": ORG_B, "period": PERIOD, "store_code": "T1",
         "metric_key": "printing", "grain": "month", "target_value": 900},
    ])
    return fake_supabase


def _axis(client, who, org):
    return client.get(f"/api/v1/commcalc/targets/{PERIOD}/axis?org_id={org}",
                      headers={"Authorization": HDR[who]})


def _drill(client, who, org):
    return client.get(f"/api/v1/commcalc/targets/{PERIOD}/calendar"
                      f"?store_code={STORE[org]}&org_id={org}&scope=store",
                      headers={"Authorization": HDR[who]})


# ── §1  THE REGRESSION — a tenant that declares nothing is byte-for-byte unmoved ─────────────────

def test_a_tenant_that_declares_nothing_gets_exactly_the_four_builtins(api_client, wired):
    """Vzone's live shape on 2026-12-03. No tenant's existing figure may move on apply."""
    r = _axis(api_client, "admZ", ORG_Z)
    assert r.status_code == 200, r.text
    body = r.json()
    assert [a["key"] for a in body["axis"]] == ["activations", "upgrades", "byod", "accessories"]
    assert all(a["source"] == "sales_feed" for a in body["axis"])
    assert body["has_declared"] is False


# ── §2  THE OWNER'S ASK — a declared tablets goal is on the axis, and it is MEASURED ─────────────

def test_a_declared_tablets_goal_is_targetable(api_client, wired):
    r = _axis(api_client, "admA", ORG_A)
    assert r.status_code == 200, r.text
    body = r.json()
    tab = [a for a in body["axis"] if a["key"] == "tablets"]
    assert tab, f"THE DEFECT: tablets is still not targetable — {[a['key'] for a in body['axis']]}"
    assert tab[0]["label"] == "Tablets"
    assert tab[0]["store"] == "line", "no new table: a declared target lives in commcalc.target_line"
    assert body["has_declared"] is True


def test_a_measured_goal_is_feed_sourced_so_no_screen_asks_a_rep_for_it(api_client, wired):
    axis = {a["key"]: a for a in _axis(api_client, "admA", ORG_A).json()["axis"]}
    assert axis["tablets"]["source"] == "sales_feed", axis["tablets"]


def test_a_rep_typed_goal_is_still_declared_sourced(api_client, wired):
    axis = {a["key"]: a for a in _axis(api_client, "admB", ORG_B).json()["axis"]}
    assert axis["printing"]["source"] == "declared", axis["printing"]


# ── §3/§4  THE ACHIEVED FIGURE — counted once per SALE, and never added to a typed one ──────────

def test_the_measured_goal_is_counted_from_the_feed_once_per_sale(api_client, wired):
    """One tablet sale of three lines, beside a phone sale. The answer is 1 — not 3, and not 2."""
    r = _drill(api_client, "admA", ORG_A)
    assert r.status_code == 200, r.text
    cats = r.json()["categories"]
    assert "tablets" in cats, f"the goal has no column at all: {list(cats)}"
    assert cats["tablets"]["achieved_mtd"] == 1.0, cats["tablets"]


def test_a_typed_figure_is_not_added_on_top_of_a_measured_one(api_client, wired, monkeypatch):
    """§ACCOUNT-03 at the goal grain: measured labour added ON TOP of approved salary counted
    $86,369.22 of LuxeLink October twice. Here a rep ALSO typed 9 tablets at closing; the measure
    is the authority and the typed number must be DROPPED, so the answer stays 1 and never 10."""
    from app.modules.closing import router as clr
    monkeypatch.setattr(
        clr, "_declared_by_store_day",
        lambda client, org_id, dfrom, dto, catalog=None: {"S1": {DAY: {"tablets": 9.0}}},
        raising=False)
    cats = _drill(api_client, "admA", ORG_A).json()["categories"]
    assert cats["tablets"]["achieved_mtd"] == 1.0, \
        f"two authorities were summed: {cats['tablets']}"


def test_a_rep_typed_goal_still_takes_the_typed_figure(api_client, wired, monkeypatch):
    """The other half of the same rule: where no measure is named, nothing changed."""
    from app.modules.closing import router as clr
    monkeypatch.setattr(
        clr, "_declared_by_store_day",
        lambda client, org_id, dfrom, dto, catalog=None: {"T1": {DAY: {"printing": 125.0}}},
        raising=False)
    cats = _drill(api_client, "admB", ORG_B).json()["categories"]
    assert cats["printing"]["achieved_mtd"] == 125.0, cats.get("printing")


# ── §5  THE BUILT-INS DO NOT MOVE WHEN A MEASURED GOAL IS DECLARED BESIDE THEM ──────────────────

def test_declaring_a_measured_goal_does_not_move_the_builtin_figures(api_client, wired):
    a = _drill(api_client, "admA", ORG_A).json()["categories"]
    z = _drill(api_client, "admZ", ORG_Z).json()["categories"]
    for c in ("activations", "upgrades", "accessories"):
        assert a[c]["achieved_mtd"] == z[c]["achieved_mtd"], \
            f"{c} moved for the tenant that declared a tablets goal: {a[c]} vs {z[c]}"


# ── §6  EVERY TENANT, AND NO TENANT'S VOCABULARY REACHES ANOTHER'S READ ─────────────────────────

@pytest.mark.parametrize("who,org,expected", [
    ("admA", ORG_A, ["tablets"]),
    ("admB", ORG_B, ["printing"]),
    ("admZ", ORG_Z, []),
])
def test_each_tenant_sees_only_its_own_declared_goals(api_client, wired, who, org, expected):
    """The 2026-10-30 directive's security half: a tenant-scoped read is where cross-tenant leakage
    lives, and a vocabulary is data. One tenant's goal words must not appear in another's axis."""
    axis = _axis(api_client, who, org).json()["axis"]
    declared = [a["key"] for a in axis if a["store"] == "line"]
    assert declared == expected, f"{org} saw {declared}"


def test_a_measured_goal_of_another_tenant_is_not_measured_into_this_one(api_client, wired):
    """ORG_B's feed carries the same tablet sale, but ORG_B declares no tablets goal — so its
    achieved figures must carry no tablet count under any key."""
    cats = _drill(api_client, "admB", ORG_B).json()["categories"]
    assert "tablets" not in cats, cats


def test_an_admin_asking_for_another_tenants_axis_gets_their_own(api_client, wired, monkeypatch):
    """A GOAL VOCABULARY IS TENANT DATA, so asking for someone else's `org_id` must not answer with
    their declarations.

    ★ WHAT ENFORCES IT, measured rather than assumed ★ `/targets/{period}/axis` takes `org_id` as a
    plain query parameter and its `require_org` only checks that the value is non-empty — as every
    commcalc route's does. The scoping is the TENANT MIDDLEWARE's: with `MULTI_TENANT_ENFORCE=1` it
    derives the acting org from the verified token and REWRITES the parameter, so a caller cannot
    reach another tenant by passing a different id.

    That flag is UNSET in this test process by default, and without it this assertion passes
    vacuously on a handler that honours whatever id it is handed — which is exactly what the first
    run of this file showed: ORG_Z's admin read ORG_A's `tablets`. Pre-existing and not widened by
    mig 1144 (a declared category has been returned by this route since mig 1074), but a vocabulary
    is one more thing the parameter reaches, so the enforcement is turned ON here and asserted."""
    monkeypatch.setenv("MULTI_TENANT_ENFORCE", "1")
    r = _axis(api_client, "admZ", ORG_A)
    if r.status_code == 200:
        declared = [a["key"] for a in r.json()["axis"] if a["store"] == "line"]
        assert declared == [], f"ORG_A's goal vocabulary leaked to ORG_Z's admin: {declared}"
    else:
        assert r.status_code in (400, 401, 403, 404), r.status_code


# ── §7  THE ONE PARSER GUARDS WHAT CAN BE STORED ────────────────────────────────────────────────

def test_an_unserved_measure_is_refused_at_save_not_stored(api_client, wired):
    """A measure the platform cannot parse must never reach the column: a goal measured by nothing
    would read as "the store sold none", and a plausible-looking zero is the worst answer. Proven
    against the one parser the save routes through."""
    assert GM.parse_measure("device_class:iphone") is None
    assert GM.measure_key(GM.parse_measure("device_class:iphone")) == ""


# ── §8  THE SAVE STILL WORKS BEFORE THE MIGRATION LANDS ─────────────────────────────────────────

def test_saving_a_goal_type_works_on_a_database_where_mig_1144_is_not_applied(monkeypatch,
                                                                              fake_supabase):
    """MERGING THE CODE MUST NOT BREAK THE EDITOR WHILE THE MIGRATION WAITS.

    `PUT /closing/count-config` is a DELETE-THEN-INSERT full replace, and the insert names
    `goal_measure`. PostgREST REFUSES an insert naming a column the table does not have — so on a
    database where mig 1144 has not been applied (which is production as at 2026-12-03: checked, the
    column does not exist) the save would fail AFTER the delete, losing the tenant's whole count
    config. This is the house pattern `commcalc/router._write_installment_schedule` already uses for
    mig 210/245, asserted here rather than assumed.

    A measure cannot be SET until the column exists, which is the honest behaviour; everything else
    about the save is unaffected.
    """
    from app.modules.closing import router as clr

    seen = {"n": 0, "keys": None}
    real_table = fake_supabase.schema("commcalc").table

    class _Refusing:
        """The unmigrated table: it refuses any insert naming `goal_measure`, as PostgREST does."""
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def insert(self, rows):
            seen["n"] += 1
            seen["keys"] = set((rows or [{}])[0].keys())
            if any("goal_measure" in (r or {}) for r in (rows or [])):
                raise RuntimeError(
                    "PGRST204: Could not find the 'goal_measure' column of "
                    "'closing_count_field_def' in the schema cache")
            return self._inner.insert(rows)

    class _Schema:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def table(self, name):
            t = self._inner.table(name)
            return _Refusing(t) if name == "closing_count_field_def" else t

    class _Client:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def schema(self, name):
            sc = self._inner.schema(name)
            return _Schema(sc) if name == "commcalc" else sc

    monkeypatch.setattr(clr, "sb", lambda: _Client(fake_supabase), raising=False)
    monkeypatch.setattr(clr, "_can_edit_closing_setting", lambda perms: True, raising=False)
    monkeypatch.setattr(clr, "_caller_perms", lambda client, auth: {}, raising=False)
    monkeypatch.setattr(clr, "require_org", lambda org_id: None, raising=False)

    body = clr.PutCountConfigIn(defs=[{"field_key": "tablets", "label": "Tablets",
                                       "value_kind": "count",
                                       "goal_measure": "device_class:tablet"}])
    out = clr.put_count_config(body, org_id=ORG_A, authorization="Bearer x")

    assert out["ok"] is True and out["defs"] == 1, out
    assert seen["n"] == 2, f"the refused insert was not retried: {seen}"
    assert "goal_measure" not in (seen["keys"] or set()), \
        f"the retry still named the missing column: {seen['keys']}"
