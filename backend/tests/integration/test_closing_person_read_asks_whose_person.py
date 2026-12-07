"""Integration: a closing READ keyed on a person named in the REQUEST must ask whose person it is.

FOUND BY THE DAILY ACCESS PROBE, run 342, 2026-12-07, module `closing` (index §CORE-42, §CORE-72).
The probe's own verdict was CLEAN; the blast-radius question found this.

Measured on production as a real confined sales rep in NY LOGISTICS (the Manan shape), signed in
with their own token:

    GET /api/v1/closing/resume?store_code=7710&employee_name=<a COLLEAGUE>&close_date=2026-11-28
    → 200 {"state": "turned_away", "resume": {}, "tries": 0}

    GET /api/v1/closing/entry-quality/me?employee_name=<a COLLEAGUE>
    → 200 {"needs_walkthrough": false, "enabled": true}

Both answered about a person who is NOT the caller, because both filtered on the name in the query
string and neither asked who was holding the token. `/closing/entry-quality/me` did not even take
the `authorization` parameter — the ONE route of the 31 "me / my / mine" routes on the platform that
could not see it.

★ THE CLASS, and it is not "this endpoint leaks". It is: **a person-keyed read must learn WHOSE
person from the caller's token, and when another person may legitimately be named that is a
different question, gated on the caller's authority — never answered because the name was typed.**

The rule already has ONE HOME and the SUBMIT on the very same screen already dereferences it:
`closing/closer_pick.verdict(perms, submitted_name, own_names)` (index §29.7, owner 2026-09-26),
asked by `closing/router._closer_gate`. Two reads on the same screen, about the same person, asked
nobody. One mechanism, one home, and one of its callers not dereferencing it is the §19.18 pattern
the house rules forbid.

SECOND DEFECT IN THE SAME MECHANISM, found while wiring it: `_caller_perms` returns `{}` for a token
it could not resolve, and `closer_pick.may_pick_any({})` is **True** (`is_market_or_wider(default=
"all")`), so the gate's answer for a caller nobody could identify was "may act under anybody's
name". The house already fixed exactly this trap in `_can_mgmt_review` on 2026-07-26 and wrote the
reason in its docstring; the sibling gate still carried it. In production the tenant middleware 401s
an unresolvable token before the route, so nothing was reachable through it — the gate was saved by
another layer rather than answering, which is §CORE-71's class. Fixed in the ROUTER (the pure rule's
contract and its `rbac.ts` mirror are untouched, so nothing is locked out).

WHAT THIS COVERS THAT A UNIT TEST CANNOT: that the ENDPOINTS reach the gate. "Is the read wired to
the declaration" is a fact about the router, not about the pure rule — and it is precisely the fact
that was false.

NO LOCKOUT is asserted as its own claim, both ways: the rep still reads their OWN resume and their
OWN coaching banner, and a district manager (who may pick anyone) still reads either for the
employee they picked, because that is what the submit screen does on a manager's login.

Real routing, the real router body, the real one home, over the in-memory database double, with
conftest blocking every outbound socket.
"""
import pytest

ORG_NYL = "ba084e25-adcf-4d4d-9cc5-d3728775513f"       # NY LOGISTICS — the probe's tenant
ORG_LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"      # Luxelink — the other tenant's shape

STORE = "7710"
DAY = "2026-12-01"

RESUME = "/api/v1/closing/resume"
COACH = "/api/v1/closing/entry-quality/me"

# One token per caller. The rep is the Manan shape (scope 'self'); the DM may pick anyone.
TOK_REP = "Bearer rep-nyl"
TOK_DM = "Bearer dm-nyl"
TOK_OTHER_TENANT = "Bearer rep-luxe"

_BY_TOKEN = {TOK_REP: "uid-rep", TOK_DM: "uid-dm", TOK_OTHER_TENANT: "uid-luxe"}

REP_NAME = "Rep One"
COLLEAGUE = "Colleague Two"


def _app_user(uid, org, role, full_name, employee_id):
    return {"id": uid, "auth_id": uid, "org_id": org, "role": role, "full_name": full_name,
            "employee_id": employee_id, "super_admin": False, "is_active": True}


def _role(org, name, scope):
    return {"id": f"{org[:4]}-{name}", "org_id": org, "name": name,
            "permissions": {"scope": scope, "people_visibility": scope}}


def _attempt(org, emp, day=DAY, store=STORE):
    """A closing attempt turned back for correction — what `resume` hands the rep back."""
    return {"id": f"att-{org[:4]}-{emp}-{day}", "org_id": org, "close_date": day,
            "store_code": store, "employee_name": emp,
            "created_at": f"{day}T23:10:00+00:00",
            "outcome": "mismatch", "stage": "gate",
            "acc_sale": 123.45, "remarks": "counted twice, short on cash",
            "envelope_picture": "envelopes/nyl-secret.jpg",
            "counts": {"new_line_count": 3}, "payload": {"acc_sale": 123.45}}


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    """The real app, with the closing router's client swapped for the double and three real logins."""
    monkeypatch.setattr("app.modules.closing.router.sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.closing.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: _BY_TOKEN.get((a or "").strip()))

    users = [
        _app_user("uid-rep", ORG_NYL, "sales_rep", REP_NAME, "E297"),
        _app_user("uid-dm", ORG_NYL, "dm", "Dee Em", "E200"),
        _app_user("uid-luxe", ORG_LUXE, "sales_rep", "Luxe Rep", "E900"),
    ]
    fake_supabase.seed("storeops.app_users", users)
    fake_supabase.seed("storeops.roles", [
        _role(ORG_NYL, "sales_rep", "self"),
        _role(ORG_NYL, "dm", "market"),
        _role(ORG_LUXE, "sales_rep", "self"),
    ])
    fake_supabase.seed("storeops.employees", [
        {"id": "e297", "org_id": ORG_NYL, "employee_id": "E297", "name": REP_NAME,
         "home_store": STORE, "is_active": True},
        {"id": "e298", "org_id": ORG_NYL, "employee_id": "E298", "name": COLLEAGUE,
         "home_store": STORE, "is_active": True},
        {"id": "e200", "org_id": ORG_NYL, "employee_id": "E200", "name": "Dee Em",
         "home_store": STORE, "is_active": True},
        {"id": "e900", "org_id": ORG_LUXE, "employee_id": "E900", "name": "Luxe Rep",
         "home_store": "LUX-1", "is_active": True},
    ])

    def _by_auth(uid, cols="*"):
        return next((u for u in users if u["auth_id"] == uid), None)

    monkeypatch.setattr("app.core.tenant_middleware.caller_app_user", _by_auth, raising=False)
    monkeypatch.setattr("app.core.tenant_middleware.caller_app_user_http", _by_auth, raising=False)

    # BOTH employees have an unfinished closing on the same store-day, so "whose" is the only thing
    # that can decide the answer — not "whose row exists".
    fake_supabase.seed("commcalc.closing_attempt", [
        _attempt(ORG_NYL, REP_NAME), _attempt(ORG_NYL, COLLEAGUE),
        _attempt(ORG_LUXE, "Luxe Rep", store="LUX-1"),
    ])
    fake_supabase.seed("commcalc.daily_closing", [])
    return app_module


def _get(client, path, token, **params):
    params.setdefault("org_id", ORG_NYL)
    q = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(f"{path}?{q}" if q else path, headers={"Authorization": token})


# ── 1. THE LEAK, in both reads, as the probe measured it ─────────────────────────────────────────

def test_rep_cannot_resume_a_colleagues_closing(api_client, wired):
    """The measured defect: a confined rep typing a colleague's name read their turned-back entry."""
    r = _get(api_client, RESUME, TOK_REP, store_code=STORE,
             employee_name=COLLEAGUE.replace(" ", "%20"), close_date=DAY)
    assert r.status_code == 403, r.text
    body = r.text
    # The refusal must not become a second leak: no colleague payload in the refusal either.
    assert "counted twice" not in body and "nyl-secret" not in body and "123.45" not in body


def test_rep_cannot_read_a_colleagues_coaching_banner(api_client, wired):
    r = _get(api_client, COACH, TOK_REP, employee_name=COLLEAGUE.replace(" ", "%20"))
    assert r.status_code == 403, r.text


def test_the_coaching_read_can_see_the_authorization_header(wired):
    """The route that could not ask: `/entry-quality/me` took no `authorization` parameter at all."""
    import inspect

    from app.modules.closing import router as cr
    args = inspect.signature(cr.entry_quality_me).parameters
    assert "authorization" in args


# ── 2. NO LOCKOUT, asserted as its own claim — the reason this gate is allowed to exist ──────────

def test_the_rep_still_reads_their_own_resume(api_client, wired):
    r = _get(api_client, RESUME, TOK_REP, store_code=STORE,
             employee_name=REP_NAME.replace(" ", "%20"), close_date=DAY)
    assert r.status_code == 200, r.text
    assert r.json().get("state") == "awaiting_correction"


def test_the_rep_still_reads_their_own_coaching_banner(api_client, wired):
    r = _get(api_client, COACH, TOK_REP, employee_name=REP_NAME.replace(" ", "%20"))
    assert r.status_code == 200, r.text


def test_a_name_is_folded_not_compared_byte_for_byte(api_client, wired):
    """Spacing and case are the rep's own typing, not a different person (closer_pick._fold)."""
    r = _get(api_client, RESUME, TOK_REP, store_code=STORE,
             employee_name="rep%20%20one", close_date=DAY)
    assert r.status_code == 200, r.text


def test_a_manager_who_may_pick_anyone_still_reads_the_person_they_picked(api_client, wired):
    """The submit screen on a DM's login picks an employee; the two reads follow the same one rule."""
    r = _get(api_client, RESUME, TOK_DM, store_code=STORE,
             employee_name=COLLEAGUE.replace(" ", "%20"), close_date=DAY)
    assert r.status_code == 200, r.text
    assert r.json().get("state") == "awaiting_correction"
    c = _get(api_client, COACH, TOK_DM, employee_name=COLLEAGUE.replace(" ", "%20"))
    assert c.status_code == 200, c.text


# ── 3. EVERY TENANT (owner 2026-10-30) — one tenant's rep must not reach the other's person ──────

def test_another_tenants_rep_cannot_read_this_tenants_person(api_client, wired):
    r = _get(api_client, RESUME, TOK_OTHER_TENANT, store_code=STORE,
             employee_name=COLLEAGUE.replace(" ", "%20"), close_date=DAY)
    assert r.status_code == 403, r.text
    assert "counted twice" not in r.text and "nyl-secret" not in r.text


def test_each_tenants_rep_reads_their_own_name_in_their_own_tenant(api_client, wired):
    """Not a vacuous refusal: the SAME request shape succeeds for each tenant's own person."""
    mine = _get(api_client, RESUME, TOK_OTHER_TENANT, store_code="LUX-1",
                employee_name="Luxe%20Rep", close_date=DAY, org_id=ORG_LUXE)
    assert mine.status_code == 200, mine.text


# ── 4. THE SECOND DEFECT: a caller nobody could identify was read as "may pick anyone" ───────────

def test_an_unresolvable_token_is_refused_not_treated_as_company_wide(api_client, wired):
    """`_caller_perms` returns {} for a token it cannot resolve, and `may_pick_any({})` is True.
    The router must refuse an unresolved caller BEFORE asking the pure rule — the same posture
    `_can_mgmt_review` has taken since 2026-07-26."""
    r = _get(api_client, RESUME, "Bearer not-a-real-token", store_code=STORE,
             employee_name=COLLEAGUE.replace(" ", "%20"), close_date=DAY)
    assert r.status_code == 403, r.text
    assert "counted twice" not in r.text


def test_the_submit_gate_refuses_an_unresolvable_token_too(wired):
    """The sibling: the same gate guards the WRITE, and it must not wave through a caller nobody
    could identify either."""
    from app.modules.closing import router as cr
    code = cr._closer_gate(cr.sb(), ORG_NYL, "Bearer not-a-real-token", COLLEAGUE)
    assert code, "an unresolvable token must produce a refusal code, not None"
