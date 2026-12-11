"""Integration: a helpdesk ticket read must learn WHOSE ticket from the caller's token.

FOUND BY THE DAILY ACCESS PROBE, run 346, 2026-12-11, module `helpdesk` (index §CORE-42, §CORE-78).
The probe's own verdict was CLEAN (115 probes, 0 findings); the blast-radius question found this.

Measured on production as a real confined sales rep in NY LOGISTICS (the Manan shape), signed in
with their own token:

    GET /api/v1/helpdesk/tickets?agent=true          -> 200  (the agent view, no requester bound)
    GET /api/v1/helpdesk/tickets/<a uuid>            -> 404 "ticket not found"
    GET /api/v1/helpdesk/tickets/<uuid>/attachments/<uuid>/url -> 404 "attachment not found"

The 404s are the finding, not a refusal: they are the by-id handlers ANSWERING — the row simply did
not exist. NY LOGISTICS holds no tickets, so nothing leaked there; every other read on the module
was refused at the door by `rep_surface` with `not_your_access`. These three were not.

★ THE CLASS, and it is the one §CORE-72 named four days ago on the closing module: **a person-keyed
read must learn whose person it is from the TOKEN, and "is this caller a manager" is a question for
the server, never a parameter the caller sends.** Helpdesk asked the browser both facts:

    def list_tickets(org_id=ORG_ID, agent: bool = False, requester: str = "", ...)
    def ticket_detail(tid, org_id=ORG_ID, agent: bool = False)

`agent` decided whether the `requester_email` bound was applied AT ALL, and `requester` decided
whose rows to bind to. Both arrive in the query string. The frontend computes the first in the
browser — `const isAgent = (permissions?.scope || 'all') !== 'self'` — and sends it, which is
security-checklist item 3 ("never trust the frontend") inverted: the browser was the only thing
asking. The module's own docstring conceded it ("Caller identity ... is supplied by the frontend ...
hardening to server-verified identity plugs into the RBAC-enforcement work later").

THE BOUND AND THE FILTER ARE TWO FACTS. The server decides the BOUND (whose rows exist for this
caller); the client's `requester`/`view` may only NARROW inside it. A caller's own word can shrink
what they see and can never widen it.

NO LOCKOUT is asserted as its own claim, both ways: an agent still reads the whole tenant and still
sees internal notes, and a rep still reads their own tickets — including, newly, when the browser
sends no `requester` at all, which used to return [] and hide the rep's own tickets from them.

Real routing, the real router body, the real one home, over the in-memory database double, with
conftest blocking every outbound socket.
"""
import inspect

import pytest

ORG_NYL = "ba084e25-adcf-4d4d-9cc5-d3728775513f"       # NY LOGISTICS — the probe's tenant
ORG_LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"      # Luxelink — the other tenant's shape

TICKETS = "/api/v1/helpdesk/tickets"

# Real UUIDs: `stored_id.can_name_a_stored_row` (§CORE-71) refuses an id the column cannot hold
# BEFORE any gate runs, so a made-up string would make these tests pass for the wrong reason.
T_OWN = "11111111-1111-4111-8111-111111111111"
T_COLL = "22222222-2222-4222-8222-222222222222"
T_LUXE = "33333333-3333-4333-8333-333333333333"
A_COLL = "44444444-4444-4444-8444-444444444444"

TOK_REP = "Bearer rep-nyl"
TOK_MGR = "Bearer mgr-nyl"
TOK_OTHER_TENANT = "Bearer rep-luxe"

_BY_TOKEN = {TOK_REP: "uid-rep", TOK_MGR: "uid-mgr", TOK_OTHER_TENANT: "uid-luxe"}

REP_EMAIL = "rep.one@example.test"
COLLEAGUE_EMAIL = "colleague.two@example.test"
MGR_EMAIL = "manager@example.test"
LUXE_EMAIL = "luxe.rep@example.test"

# What a leak would have to carry to be a leak. Checked as substrings of the raw body, so a
# refusal that quietly embeds the row is caught too.
SECRET_SUBJECT = "payroll dispute escalation"
SECRET_INTERNAL = "internal note the employee must not read"


def _app_user(uid, org, role, email):
    return {"id": uid, "auth_id": uid, "org_id": org, "role": role, "email": email,
            "full_name": email.split("@")[0], "employee_id": uid.upper(),
            "super_admin": False, "is_active": True}


def _role(org, name, scope):
    return {"id": f"{org[:4]}-{name}", "org_id": org, "name": name,
            "permissions": {"scope": scope, "people_visibility": scope}}


def _ticket(tid, org, requester_email, subject):
    return {"id": tid, "org_id": org, "subject": subject, "description": "body text",
            "requester_email": requester_email, "requester_name": requester_email.split("@")[0],
            "requester_id": None, "store_code": "7710", "assignee": None,
            "status_id": None, "priority_id": None, "category_id": None, "team_id": None,
            "created_at": "2026-12-01T10:00:00+00:00", "updated_at": "2026-12-01T10:00:00+00:00"}


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    """The real app, with helpdesk's client swapped for the double and three real logins."""
    monkeypatch.setattr("app.modules.helpdesk.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    # `role_is_self_scoped` (§6j, the one home this fix dereferences) reads `app_config.rbac_enabled`
    # through storeops' own client, and answers "nobody is self-scoped" when enforcement is OFF.
    # That is the platform's posture, not helpdesk's, so the double has to carry it: with RBAC off
    # every caller is an agent and these tests would pass vacuously.
    # `storeops.router.sb()` is the storeops-SCHEMA client; patching it to the bare double makes
    # RBAC read as OFF and every one of these tests pass vacuously.
    monkeypatch.setattr("app.modules.storeops.router.sb",
                        lambda: fake_supabase.schema("storeops"), raising=False)
    monkeypatch.setattr("app.modules.storeops.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    fake_supabase.seed("storeops.app_config", [{"id": 1, "rbac_enabled": True}])
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: _BY_TOKEN.get((a or "").strip()))
    # The module gate is a separate question (entitlement, not identity) — on for both tenants.
    monkeypatch.setattr("app.modules.helpdesk.router._require_module", lambda *a, **k: None,
                        raising=False)
    monkeypatch.setattr("app.modules.helpdesk.router._seed_defaults", lambda *a, **k: None,
                        raising=False)

    users = [
        _app_user("uid-rep", ORG_NYL, "sales_rep", REP_EMAIL),
        _app_user("uid-mgr", ORG_NYL, "dm", MGR_EMAIL),
        _app_user("uid-luxe", ORG_LUXE, "sales_rep", LUXE_EMAIL),
    ]
    fake_supabase.seed("storeops.app_users", users)
    fake_supabase.seed("storeops.roles", [
        _role(ORG_NYL, "sales_rep", "self"),
        _role(ORG_NYL, "dm", "market"),
        _role(ORG_LUXE, "sales_rep", "self"),
    ])
    fake_supabase.seed("storeops.tickets", [
        _ticket(T_OWN, ORG_NYL, REP_EMAIL, "my own broken scanner"),
        _ticket(T_COLL, ORG_NYL, COLLEAGUE_EMAIL, SECRET_SUBJECT),
        _ticket(T_LUXE, ORG_LUXE, LUXE_EMAIL, "another tenant's ticket"),
    ])
    fake_supabase.seed("storeops.ticket_comments", [
        {"id": "c1", "org_id": ORG_NYL, "ticket_id": T_COLL, "body": SECRET_INTERNAL,
         "is_internal": True, "author": MGR_EMAIL, "created_at": "2026-12-01T11:00:00+00:00"},
        {"id": "c2", "org_id": ORG_NYL, "ticket_id": T_OWN, "body": SECRET_INTERNAL,
         "is_internal": True, "author": MGR_EMAIL, "created_at": "2026-12-01T11:00:00+00:00"},
    ])
    for t in ("ticket_events", "ticket_attachments", "ticket_statuses", "ticket_priorities",
              "ticket_categories", "ticket_teams", "ticket_team_members", "ticket_custom_fields",
              "ticket_settings", "support_cases", "ticket_escalations"):
        fake_supabase.seed(f"storeops.{t}", [])
    fake_supabase.seed("storeops.ticket_attachments", [
        {"id": A_COLL, "org_id": ORG_NYL, "ticket_id": T_COLL,
         "file_name": "payslip.pdf", "storage_path": f"{ORG_NYL}/{T_COLL}/payslip.pdf",
         "created_at": "2026-12-01T11:00:00+00:00"},
    ])

    def _by_auth(uid, cols="*"):
        return next((u for u in users if u["auth_id"] == uid), None)

    monkeypatch.setattr("app.core.tenant_middleware.caller_app_user", _by_auth, raising=False)
    monkeypatch.setattr("app.core.tenant_middleware.caller_app_user_http", _by_auth, raising=False)
    return app_module


def _get(client, path, token, **params):
    params.setdefault("org_id", ORG_NYL)
    q = "&".join(f"{k}={v}" for k, v in params.items() if v != "")
    return client.get(f"{path}?{q}" if q else path, headers={"Authorization": token})


def _clean(resp):
    """No colleague row anywhere in the body — a refusal must not become a second leak."""
    body = resp.text
    assert SECRET_SUBJECT not in body, body[:400]
    assert SECRET_INTERNAL not in body, body[:400]
    assert COLLEAGUE_EMAIL not in body, body[:400]


# ── 1. THE LEAK, as the probe's blast-radius question found it ───────────────────────────────────

def test_a_rep_claiming_to_be_an_agent_is_not_an_agent(api_client, wired):
    """The measured shape: `agent=true` in the query string removed the requester bound outright."""
    r = _get(api_client, TICKETS, TOK_REP, agent="true")
    assert r.status_code == 200, r.text
    _clean(r)
    assert [t["id"] for t in r.json()] == [T_OWN]


def test_a_rep_cannot_bind_the_list_to_a_colleague(api_client, wired):
    """`requester` is the CLIENT's word about whose rows these are — it may narrow, never widen."""
    r = _get(api_client, TICKETS, TOK_REP, requester=COLLEAGUE_EMAIL)
    assert r.status_code == 200, r.text
    _clean(r)
    assert [t["id"] for t in r.json()] == [T_OWN]


def test_a_rep_cannot_read_a_colleagues_ticket_by_id(api_client, wired):
    r = _get(api_client, f"{TICKETS}/{T_COLL}", TOK_REP)
    assert r.status_code == 404, r.text
    _clean(r)


def test_a_rep_cannot_read_a_colleagues_ticket_by_id_claiming_to_be_an_agent(api_client, wired):
    r = _get(api_client, f"{TICKETS}/{T_COLL}", TOK_REP, agent="true")
    assert r.status_code == 404, r.text
    _clean(r)


def test_a_rep_cannot_see_an_internal_note_on_their_own_ticket(api_client, wired):
    """`agent` also decided whether MANAGERS' internal notes were handed back."""
    r = _get(api_client, f"{TICKETS}/{T_OWN}", TOK_REP, agent="true")
    assert r.status_code == 200, r.text
    assert SECRET_INTERNAL not in r.text, r.text[:400]


def test_a_rep_cannot_sign_a_url_for_a_colleagues_attachment(api_client, wired):
    r = _get(api_client, f"{TICKETS}/{T_COLL}/attachments/{A_COLL}/url", TOK_REP)
    assert r.status_code == 404, r.text
    _clean(r)


def test_a_rep_cannot_patch_a_colleagues_ticket(api_client, wired):
    r = api_client.patch(f"{TICKETS}/{T_COLL}?org_id={ORG_NYL}",
                         json={"assignee": REP_EMAIL}, headers={"Authorization": TOK_REP})
    assert r.status_code == 404, r.text
    _clean(r)


def test_a_rep_cannot_delete_a_colleagues_ticket(api_client, wired):
    r = api_client.request("DELETE", f"{TICKETS}/{T_COLL}?org_id={ORG_NYL}",
                           headers={"Authorization": TOK_REP})
    assert r.status_code == 404, r.text
    assert any(t["id"] == T_COLL
               for t in wired and _rows(api_client, wired)), "the colleague's ticket was deleted"


def _rows(_client, _app):
    from app.modules.helpdesk import router as hr
    return hr.db("tickets").select("*").eq("org_id", ORG_NYL).execute().data or []


def test_a_rep_cannot_comment_on_a_colleagues_ticket(api_client, wired):
    r = api_client.post(f"{TICKETS}/{T_COLL}/comments?org_id={ORG_NYL}",
                        json={"body": "hello", "author": REP_EMAIL},
                        headers={"Authorization": TOK_REP})
    assert r.status_code == 404, r.text
    _clean(r)


# ── 2. THE ROUTES CAN SEE THE HEADER — the fact a unit test cannot establish ─────────────────────

@pytest.mark.parametrize("fn_name", [
    "list_tickets", "ticket_detail", "update_ticket", "delete_ticket", "add_comment",
    "attachment_url", "upload_attachment",
])
def test_every_ticket_keyed_handler_can_see_the_authorization_header(fn_name):
    from app.modules.helpdesk import router as hr
    fn = getattr(hr, fn_name)
    assert "authorization" in inspect.signature(fn).parameters, (
        f"{fn_name} cannot ask whose ticket this is")


# ── 3. NO LOCKOUT, asserted as its own claim ─────────────────────────────────────────────────────

def test_a_rep_still_reads_their_own_tickets(api_client, wired):
    r = _get(api_client, TICKETS, TOK_REP, requester=REP_EMAIL)
    assert r.status_code == 200, r.text
    assert [t["id"] for t in r.json()] == [T_OWN]


def test_a_rep_with_no_requester_param_still_reads_their_own_tickets(api_client, wired):
    """Was [] — the browser omitting its own word hid the rep's tickets from the rep."""
    r = _get(api_client, TICKETS, TOK_REP)
    assert r.status_code == 200, r.text
    assert [t["id"] for t in r.json()] == [T_OWN]


def test_a_rep_still_reads_their_own_ticket_by_id(api_client, wired):
    r = _get(api_client, f"{TICKETS}/{T_OWN}", TOK_REP)
    assert r.status_code == 200, r.text
    assert r.json()["ticket"]["id"] == T_OWN


def test_a_manager_still_reads_the_whole_tenant(api_client, wired):
    r = _get(api_client, TICKETS, TOK_MGR, agent="true")
    assert r.status_code == 200, r.text
    assert {t["id"] for t in r.json()} == {T_OWN, T_COLL}


def test_a_manager_still_reads_a_colleagues_ticket_and_its_internal_notes(api_client, wired):
    r = _get(api_client, f"{TICKETS}/{T_COLL}", TOK_MGR, agent="true")
    assert r.status_code == 200, r.text
    assert SECRET_INTERNAL in r.text


def test_a_manager_may_still_narrow_the_list_to_their_own(api_client, wired):
    """The client's word NARROWS inside the server's bound — `view=mine` keeps working."""
    r = _get(api_client, TICKETS, TOK_MGR, agent="true", view="mine", requester=MGR_EMAIL)
    assert r.status_code == 200, r.text
    assert r.json() == []        # nothing is assigned to the manager


# ── 4. EVERY TENANT — one tenant's ticket is never reachable from another's request ──────────────

def test_another_tenants_rep_cannot_read_this_tenants_tickets(api_client, wired):
    r = _get(api_client, TICKETS, TOK_OTHER_TENANT, agent="true")
    _clean(r)
    assert not any(t.get('id') in (T_OWN, T_COLL) for t in (r.json() if r.status_code == 200 else []))


def test_another_tenants_rep_cannot_read_this_tenants_ticket_by_id(api_client, wired):
    r = _get(api_client, f"{TICKETS}/{T_COLL}", TOK_OTHER_TENANT)
    assert r.status_code == 404, r.text
    _clean(r)


def test_a_luxelink_rep_still_reads_their_own_ticket(api_client, wired):
    r = _get(api_client, TICKETS, TOK_OTHER_TENANT, org_id=ORG_LUXE, requester=LUXE_EMAIL)
    assert r.status_code == 200, r.text
    assert [t["id"] for t in r.json()] == [T_LUXE]




# ── 5. THE WRITES the lock caught that the author had missed (harness §F1) ──────────────────────

def test_a_rep_cannot_file_a_ticket_under_a_colleagues_name(api_client, wired):
    """`requester_email/name/id` were request-BODY fields, so an employee could raise a ticket as
    somebody else and the tenant's notify list would be told it came from them."""
    r = api_client.post(f"{TICKETS}?org_id={ORG_NYL}", json={
        "subject": "filed as someone else", "description": "x",
        "requester_email": COLLEAGUE_EMAIL, "requester_name": "colleague.two"},
        headers={"Authorization": TOK_REP})
    assert r.status_code == 200, r.text
    assert r.json()["requester_email"] == REP_EMAIL, r.text
    assert COLLEAGUE_EMAIL not in r.text


def test_a_manager_may_still_file_a_ticket_on_somebodys_behalf(api_client, wired):
    """★ NO LOCKOUT ★ — a manager taking a phone call raises it for the person who rang."""
    r = api_client.post(f"{TICKETS}?org_id={ORG_NYL}", json={
        "subject": "raised on the phone", "description": "x",
        "requester_email": COLLEAGUE_EMAIL, "requester_name": "colleague.two"},
        headers={"Authorization": TOK_MGR})
    assert r.status_code == 200, r.text
    assert r.json()["requester_email"] == COLLEAGUE_EMAIL, r.text


def test_a_rep_cannot_escalate_a_colleagues_ticket(api_client, wired):
    r = api_client.post(f"{TICKETS}/{T_COLL}/escalate?org_id={ORG_NYL}", json={},
                        headers={"Authorization": TOK_REP})
    assert r.status_code == 404, r.text
    _clean(r)


def test_a_rep_cannot_upload_into_a_colleagues_thread(api_client, wired):
    r = api_client.post(f"{TICKETS}/{T_COLL}/attachments?org_id={ORG_NYL}",
                        files={"file": ("x.txt", b"hello", "text/plain")},
                        headers={"Authorization": TOK_REP})
    assert r.status_code == 404, r.text
    _clean(r)
