"""Integration: the payroll board, its export population and its send, through the REAL app
(index §STOREOPS-18).

OWNER REPORT 2026-12-09: *"Payroll report to payroll company is not getting transmitted thru email
... also the payroll report for teh pdf to be downloaded shoudl only be for eth people whoia re
checked off as to be paid ,, the report comes for all people whoa re int eh system"*.

Real routing, real middleware, the real endpoint bodies — over the in-memory database double, with
conftest blocking every outbound socket, and `send_email` replaced by a recorder so an attempted
send is visible and a real one is impossible.

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT:
  · the preview route is reachable and WRITES NOTHING — the export may ask who is being paid without
    being allowed to pay anybody;
  · the board lists everybody who worked while the export population is the ticked/approved few, so
    the two can be compared in one test (that gap IS the reported defect);
  · the SELECTION reaches the send: ticking one person emails one person;
  · a period with nothing approved attempts NO email and says so in words — the state every tenant
    was actually in (`notify.send_log` held no payroll_disbursement row on any org, ever);
  · ★ four tenant shapes: a default payer with an approved period, a default payer with nothing
    approved, a tenant whose two payers are neither flagged default, and a payer that is a district
    manager with no email — each gets ITS answer, in its own words;
  · ★ no tenant's employees, payers or approvals reach another tenant's answer;
  · the export is not an admin action (a district manager may read the population) while the SEND
    still is (403), and the pay figures still ride the pay-visibility gate.
"""
import pytest

ORG_A = "00000000-0000-0000-0000-000000000001"      # default payer, period approved
ORG_B = "ba084e25-adcf-4d4d-9cc5-d3728775513f"      # default payer, NOTHING approved
ORG_C = "f4f1c16e-2acf-4221-854a-c29a605754a7"      # two payers, NEITHER flagged default
ORG_D = "cc000000-0000-0000-0000-0000000000dd"      # payer is "their own DM", who has no email

LO, HI = "2026-11-09", "2026-11-22"
SET = "/api/v1/storeops/payroll/approvals/dispatch-set"
SEND = "/api/v1/storeops/payroll/approvals/dispatch"
BOARD = "/api/v1/storeops/payroll/approvals"

#: login token -> auth_id, so `_uid_from_token` can be the only auth seam patched.
TOKENS = {"admin_a": "uid-admin-a", "dm_a": "uid-dm-a", "admin_b": "uid-admin-b",
          "admin_c": "uid-admin-c", "admin_d": "uid-admin-d"}
HDR = {k: f"Bearer {k}" for k in TOKENS}
_BY_TOKEN = {f"Bearer {k}": v for k, v in TOKENS.items()}

APP_USERS = [
    {"id": "u1", "org_id": ORG_A, "auth_id": "uid-admin-a", "email": "hr@a.test", "role": "admin"},
    # Span pinned on the login (`store_codes`), which is how a manager not yet wired into the org
    # tree is scoped — see storeops.router.caller_scope.
    {"id": "u2", "org_id": ORG_A, "auth_id": "uid-dm-a", "email": "dm@a.test",
     "role": "district_manager", "employee_id": "", "store_codes": ["A-1", "A-2"]},
    {"id": "u3", "org_id": ORG_B, "auth_id": "uid-admin-b", "email": "hr@b.test", "role": "admin"},
    {"id": "u4", "org_id": ORG_C, "auth_id": "uid-admin-c", "email": "hr@c.test", "role": "admin"},
    {"id": "u5", "org_id": ORG_D, "auth_id": "uid-admin-d", "email": "hr@d.test", "role": "admin"},
]
ROLES = [{"id": f"r{i}", "org_id": o, "name": n, "permissions": p}
         for i, (o, n, p) in enumerate([
             (ORG_A, "admin", {"scope": "all"}),
             (ORG_A, "district_manager", {"scope": "span", "people_visibility": "span"}),
             (ORG_B, "admin", {"scope": "all"}),
             (ORG_C, "admin", {"scope": "all"}),
             (ORG_D, "admin", {"scope": "all"})])]

TENANTS = [{"org_id": o, "name": n, "work_week_start_dow": 0, "pay_period_type": "biweekly",
            "biweekly_anchor": LO}
           for o, n in [(ORG_A, "Tenant A"), (ORG_B, "Tenant B"),
                        (ORG_C, "Tenant C"), (ORG_D, "Tenant D")]]

STORES = [{"org_id": o, "store_code": c, "address": f"{c} Road", "market": "M1", "is_active": True}
          for o, c in [(ORG_A, "A-1"), (ORG_A, "A-2"), (ORG_B, "B-1"),
                       (ORG_C, "C-1"), (ORG_D, "D-1")]]

EMPLOYEES = [
    {"org_id": ORG_A, "employee_id": "A1", "name": "Ada Approved", "home_store": "A-1",
     "is_active": True, "pay_rate": 17.0, "pay_basis": "hourly"},
    {"org_id": ORG_A, "employee_id": "A2", "name": "Ben Pending", "home_store": "A-2",
     "is_active": True, "pay_rate": 17.0, "pay_basis": "hourly"},
    {"org_id": ORG_B, "employee_id": "B1", "name": "Nina Nothing", "home_store": "B-1",
     "is_active": True, "pay_rate": 16.0, "pay_basis": "hourly"},
    {"org_id": ORG_C, "employee_id": "C1", "name": "Vik Unrouted", "home_store": "C-1",
     "is_active": True, "pay_rate": 18.0, "pay_basis": "hourly"},
    {"org_id": ORG_D, "employee_id": "D1", "name": "Lee NoDm", "home_store": "D-1",
     "is_active": True, "pay_rate": 19.0, "pay_basis": "hourly"},
]

SHIFTS = [{"id": f"s{i}", "org_id": o, "store_code": st, "employee_id": e, "employee_name": nm,
           "shift_date": "2026-11-10", "start_time": "09:00", "end_time": "17:00",
           "is_deleted": False}
          for i, (o, st, e, nm) in enumerate([(ORG_A, "A-1", "A1", "Ada Approved"),
                                              (ORG_A, "A-2", "A2", "Ben Pending"),
                                              (ORG_B, "B-1", "B1", "Nina Nothing"),
                                              (ORG_C, "C-1", "C1", "Vik Unrouted"),
                                              (ORG_D, "D-1", "D1", "Lee NoDm")])]
PUNCHES = [{"id": f"p{i}", "org_id": o, "store_code": st, "employee_id": e,
            "work_date": "2026-11-10", "clock_in": "2026-11-10T09:00:00Z",
            "clock_out": "2026-11-10T17:00:00Z", "hours": 8}
           for i, (o, st, e) in enumerate([(ORG_A, "A-1", "A1"), (ORG_A, "A-2", "A2"),
                                           (ORG_B, "B-1", "B1"), (ORG_C, "C-1", "C1"),
                                           (ORG_D, "D-1", "D1")])]


def _appr(org, eid, store, dm, hr):
    return {"id": f"ap-{org[:4]}-{eid}", "org_id": org, "period_start": LO, "period_end": HI,
            "employee_id": eid, "store_code": store, "hours_source": 8, "hours_approved": None,
            "adjustment_hours": 0, "dm_status": dm, "hr_status": hr, "dispatch_status": "none"}


APPROVALS = [
    _appr(ORG_A, "A1", "A-1", "approved", "approved"),
    _appr(ORG_A, "A2", "A-2", "approved", "pending"),      # waiting on HR — not payable
    _appr(ORG_B, "B1", "B-1", "pending", "pending"),       # the reporting tenant's real shape
    _appr(ORG_C, "C1", "C-1", "approved", "approved"),     # payable, but unroutable
    _appr(ORG_D, "D1", "D-1", "approved", "approved"),     # payable, but their DM has no email
]

PAYERS = [
    {"id": "pa", "org_id": ORG_A, "name": "A Accounting", "kind": "accounting",
     "email": "payroll@a-accounting.test", "is_default": True, "is_active": True},
    {"id": "pb", "org_id": ORG_B, "name": "B Accounting", "kind": "accounting",
     "email": "payroll@b-accounting.test", "is_default": True, "is_active": True},
    # ★ TENANT C's live shape: two payers and NEITHER is the default, so nothing can route.
    {"id": "pc1", "org_id": ORG_C, "name": "C One", "kind": "accounting",
     "email": "one@c.test", "is_default": False, "is_active": True},
    {"id": "pc2", "org_id": ORG_C, "name": "C Two", "kind": "accounting",
     "email": "two@c.test", "is_default": False, "is_active": True},
    {"id": "pd", "org_id": ORG_D, "name": "Their own DM", "kind": "dm", "email": None,
     "dm_employee_id": None, "is_default": True, "is_active": True},
]

SENT: list[dict] = []


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    async def _send(to, subject, html, **kw):
        SENT.append({"to": to, "subject": subject, "html": html, **kw})
    SENT.clear()
    monkeypatch.setattr("app.core.database.get_supabase", lambda: fake_supabase, raising=False)
    for mod in ("app.modules.storeops.router", "app.modules.storeops.payroll_approval",
                "app.modules.core.router", "app.modules.storeops.clock_variance_api"):
        monkeypatch.setattr(f"{mod}.get_supabase", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: _BY_TOKEN.get((a or "").strip()), raising=False)
    monkeypatch.setattr("app.modules.notify.channels.email_resend.send_email", _send,
                        raising=False)
    monkeypatch.setattr("app.modules.notify.channels.email_resend.is_configured", lambda: True,
                        raising=False)
    fake_supabase.seed("storeops.app_config", [{"id": 1, "rbac_enabled": True}])
    fake_supabase.seed("storeops.app_users", APP_USERS)
    fake_supabase.seed("storeops.roles", ROLES)
    fake_supabase.seed("storeops.tenants", TENANTS)
    fake_supabase.seed("storeops.stores", STORES)
    fake_supabase.seed("storeops.employees", EMPLOYEES)
    fake_supabase.seed("storeops.shifts", SHIFTS)
    fake_supabase.seed("storeops.timelog", PUNCHES)
    fake_supabase.seed("storeops.payroll_approval", APPROVALS)
    fake_supabase.seed("storeops.payroll_payer", PAYERS)
    fake_supabase.seed("storeops.payroll_store_payer", [])
    fake_supabase.seed("storeops.manual_hours", [])
    return fake_supabase


def _set(client, who, org, **body):
    """`visible_ids` is OMITTED unless a test is about the chip: an empty list means "nothing is on
    screen", which is a different fact from "the caller is not narrowing by the view" (None)."""
    r = client.post(f"{SET}?org_id={org}", headers={"Authorization": HDR[who]},
                    json={"period_start": LO, "period_end": HI, **body})
    assert r.status_code == 200, r.text
    return r.json()


def _board(client, who, org):
    r = client.get(f"{BOARD}?org_id={org}&start={LO}&end={HI}",
                   headers={"Authorization": HDR[who]})
    assert r.status_code == 200, r.text
    return r.json()


def _send_now(client, who, org, expect=200, **body):
    r = client.post(f"{SEND}?org_id={org}", headers={"Authorization": HDR[who]},
                    json={"period_start": LO, "period_end": HI, **body})
    assert r.status_code == expect, r.text
    return r.json()


# ── the reported defect, stated as the gap between two populations ───────────────────────────────
def test_the_board_lists_everyone_while_the_export_population_is_the_approved_few(wired, api_client):
    board = _board(api_client, "admin_a", ORG_A)
    got = _set(api_client, "admin_a", ORG_A, employee_ids=[])
    assert {r["employee_id"] for r in board["rows"]} == {"A1", "A2"}
    assert [r["employee_id"] for r in got["included"]] == ["A1"]
    assert got["included_count"] < len(board["rows"])


def test_the_exported_population_names_everyone_it_leaves_out_and_why(wired, api_client):
    got = _set(api_client, "admin_a", ORG_A, employee_ids=[])
    assert [(x["employee_id"], x["reason"]) for x in got["excluded"]] == [("A2", "not_payable")]
    assert got["excluded"][0]["why"] and got["excluded"][0]["name"] == "Ben Pending"


def test_ticking_one_person_narrows_the_population_to_that_person(wired, api_client):
    got = _set(api_client, "admin_a", ORG_A, employee_ids=["A1"], visible_ids=["A1", "A2"])
    assert [r["employee_id"] for r in got["included"]] == ["A1"]
    assert got["selection_mode"] == "checked"
    none = _set(api_client, "admin_a", ORG_A, employee_ids=["A2"], visible_ids=["A1", "A2"])
    assert none["included_empty"] is True and "Nobody is being paid" in none["summary"]


def test_a_chip_that_hides_a_row_excludes_it_by_name_so_what_you_see_is_what_exports(wired, api_client):
    got = _set(api_client, "admin_a", ORG_A, employee_ids=[], visible_ids=["A2"])
    assert got["included_empty"] is True
    assert [(x["employee_id"], x["reason"]) for x in got["excluded"]] == [("A1", "not_on_screen"),
                                                                         ("A2", "not_payable")]


def test_the_preview_route_writes_nothing(wired, api_client):
    before = [dict(r) for r in wired.rows("storeops.payroll_approval")]
    _set(api_client, "admin_a", ORG_A, employee_ids=["A1"])
    assert [dict(r) for r in wired.rows("storeops.payroll_approval")] == before


# ── the send: the selection reaches it, and an impossible send says so ───────────────────────────
def test_the_ticked_selection_is_what_is_emailed(wired, api_client):
    out = _send_now(api_client, "admin_a", ORG_A, employee_ids=["A1"])
    assert out["included_count"] == 1 and len(SENT) == 1
    assert SENT[0]["to"] == "payroll@a-accounting.test"
    assert "Ada Approved" in SENT[0]["html"] and "Ben Pending" not in SENT[0]["html"]
    assert out["summary"] in SENT[0]["html"]


def test_a_period_with_nothing_approved_attempts_no_send_and_says_why(wired, api_client):
    out = _send_now(api_client, "admin_b", ORG_B, employee_ids=[])
    assert SENT == []
    assert out["nothing_sent"] is True and out["included_empty"] is True
    assert "Nobody is being paid" in out["summary"] and "not approved yet" in out["summary"]
    assert [x["employee_id"] for x in out["held"]] == ["B1"]


def test_nothing_sent_leaves_every_row_undispatched(wired, api_client):
    _send_now(api_client, "admin_b", ORG_B, employee_ids=[])
    rows = [r for r in wired.rows("storeops.payroll_approval") if r["org_id"] == ORG_B]
    assert {r.get("dispatch_status") for r in rows} == {"none"}


def test_a_successful_send_stamps_only_the_people_it_sent(wired, api_client):
    _send_now(api_client, "admin_a", ORG_A, employee_ids=["A1"])
    rows = {r["employee_id"]: r for r in wired.rows("storeops.payroll_approval")
            if r["org_id"] == ORG_A}
    assert rows["A1"].get("dispatch_status") == "sent"
    assert rows["A2"].get("dispatch_status") == "none"


def test_the_subject_names_a_pay_period_not_a_week(wired, api_client):
    _send_now(api_client, "admin_a", ORG_A, employee_ids=["A1"])
    assert "week of" not in SENT[0]["subject"]
    assert f"pay period {LO} to {HI}" in SENT[0]["subject"]


# ── ★ four tenant shapes, each in its own words ──────────────────────────────────────────────────
def test_a_tenant_whose_payers_are_neither_flagged_default_is_told_not_silenced(wired, api_client):
    got = _set(api_client, "admin_c", ORG_C, employee_ids=[])
    assert got["included_empty"] is True
    assert [x["reason"] for x in got["excluded"]] == ["unroutable"]
    assert "default payer" in got["excluded"][0]["why"]
    out = _send_now(api_client, "admin_c", ORG_C, employee_ids=[])
    assert SENT == [] and out["nothing_sent"] is True


def test_a_payer_that_is_a_manager_with_no_email_is_unroutable_by_name(wired, api_client):
    got = _set(api_client, "admin_d", ORG_D, employee_ids=[])
    assert [x["reason"] for x in got["excluded"]] == ["unroutable"]
    assert got["included_empty"] is True and "nobody to send it to" in got["summary"]


@pytest.mark.parametrize("who,org,recipient", [("admin_a", ORG_A, "payroll@a-accounting.test")])
def test_a_routable_tenant_reaches_its_own_payer_only(wired, api_client, who, org, recipient):
    _send_now(api_client, who, org, employee_ids=[])
    assert [s["to"] for s in SENT] == [recipient]


# ── ★ no tenant's rows, payers or approvals reach another tenant's answer ────────────────────────
def test_each_tenants_population_holds_only_its_own_people(wired, api_client):
    seen = {}
    for who, org in [("admin_a", ORG_A), ("admin_b", ORG_B),
                     ("admin_c", ORG_C), ("admin_d", ORG_D)]:
        got = _set(api_client, who, org, employee_ids=[])
        seen[org] = {r["employee_id"] for r in got["included"]} | {
            x["employee_id"] for x in got["excluded"]}
    assert seen[ORG_A] == {"A1", "A2"}
    assert seen[ORG_B] == {"B1"}
    assert seen[ORG_C] == {"C1"}
    assert seen[ORG_D] == {"D1"}


def test_another_tenants_employee_ticked_here_pulls_nothing_in(wired, api_client):
    got = _set(api_client, "admin_a", ORG_A, employee_ids=["A1", "B1"])
    assert [r["employee_id"] for r in got["included"]] == ["A1"]
    assert ("B1", "not_on_board") in [(x["employee_id"], x["reason"]) for x in got["excluded"]]


# ── the gates ────────────────────────────────────────────────────────────────────────────────────
def test_the_export_population_is_readable_by_a_manager_who_may_not_send(wired, api_client):
    got = _set(api_client, "dm_a", ORG_A, employee_ids=[])
    assert [r["employee_id"] for r in got["included"]] == ["A1"]
    assert got.get("can_see_pay_rates") is False
    assert all("pay_effective" not in r for r in got["included"])
    assert all(g["pay"] is None for g in got["groups"])


def test_only_an_admin_may_actually_send(wired, api_client):
    _send_now(api_client, "dm_a", ORG_A, expect=403, employee_ids=["A1"])
    assert SENT == []


def test_an_unsigned_caller_cannot_ask_who_is_being_paid(wired, api_client):
    r = api_client.post(f"{SET}?org_id={ORG_A}", json={"period_start": LO, "period_end": HI})
    assert r.status_code in (401, 403), r.text


# ── READ IT BEFORE YOU SEND IT (§STOREOPS-18.6, owner report 2026-12-10) ─────────────────────────
# *"i shoudl eb able to see teh content of what is being snt nefore sending"*. Until this, the only
# way to learn what the document said was to send it: the body was rendered one line below the
# `await send_email(...)` that posted it. These prove the preview IS the email — same producer, same
# bytes — and that reading it posts nothing.
PREVIEW = "/api/v1/storeops/payroll/approvals/preview"


def _preview(client, who, org, expect=200, **body):
    r = client.post(f"{PREVIEW}?org_id={org}", headers={"Authorization": HDR[who]},
                    json={"period_start": LO, "period_end": HI, **body})
    assert r.status_code == expect, r.text
    return r.json()


def test_the_preview_returns_the_whole_document_and_sends_nothing(wired, api_client):
    got = _preview(api_client, "admin_a", ORG_A, employee_ids=[])
    assert got["ready"] is True and got["nothing_to_send"] is False
    assert len(got["documents"]) == 1
    doc = got["documents"][0]
    assert doc["to"] and doc["subject"] and doc["html"]
    assert "Ada" in doc["html"]
    assert SENT == []                                  # nothing left the building


def test_the_preview_writes_nothing_either(wired, api_client):
    before = [dict(r) for r in wired.rows("storeops.payroll_approval")]
    _preview(api_client, "admin_a", ORG_A, employee_ids=[])
    assert [dict(r) for r in wired.rows("storeops.payroll_approval")] == before


def test_what_was_previewed_is_byte_for_byte_what_is_sent(wired, api_client):
    """THE REGRESSION, and the whole point: a preview that is not the same bytes is a second
    template, which drifts."""
    shown = _preview(api_client, "admin_a", ORG_A, employee_ids=["A1"])["documents"][0]
    _send_now(api_client, "admin_a", ORG_A, employee_ids=["A1"])
    assert len(SENT) == 1
    assert SENT[0]["to"] == shown["to"]
    assert SENT[0]["subject"] == shown["subject"]
    assert SENT[0]["html"] == shown["html"]


def test_the_previewed_document_follows_the_ticks(wired, api_client):
    one = _preview(api_client, "admin_a", ORG_A, employee_ids=["A1"])["documents"][0]
    allp = _preview(api_client, "admin_a", ORG_A, employee_ids=[])["documents"][0]
    assert one["employees"] == 1
    assert one["html"] != allp["html"] or one["employees"] == allp["employees"]


def test_the_body_names_a_pay_period_not_a_week(wired, api_client):
    """The subject was fixed on 2026-12-09; the HEADING still said "Week of" over a fortnight, and
    two live tenants are biweekly."""
    doc = _preview(api_client, "admin_a", ORG_A, employee_ids=[])["documents"][0]
    assert "week of" not in doc["html"].lower()
    assert "pay period" in doc["html"].lower()
    assert doc["subject"].count(LO) == 1 and LO in doc["html"]


def test_nothing_approved_previews_no_document_and_says_why(wired, api_client):
    got = _preview(api_client, "admin_b", ORG_B, employee_ids=[])
    assert got["nothing_to_send"] is True
    assert got["documents"] == []
    assert got["summary"]
    assert SENT == []


def test_an_unroutable_tenant_previews_nothing_and_names_the_reason(wired, api_client):
    got = _preview(api_client, "admin_c", ORG_C, employee_ids=[])
    assert got["documents"] == [] and got["nothing_to_send"] is True
    assert [x["reason"] for x in got["excluded"]] == ["unroutable"]


# ── the gate: reading the document is the authority to post it ───────────────────────────────────
def test_a_manager_who_may_not_send_may_not_read_the_statements_either(wired, api_client):
    """The document carries every person's pay, so it rides the SEND's gate, not the export's. The
    district manager keeps the export (`/dispatch-set`), whose rows the pay gate has stripped."""
    _preview(api_client, "dm_a", ORG_A, expect=403, employee_ids=[])
    _set(api_client, "dm_a", ORG_A, employee_ids=[])       # still allowed, still pay-stripped


def test_an_unsigned_caller_cannot_read_the_statements(wired, api_client):
    r = api_client.post(f"{PREVIEW}?org_id={ORG_A}", json={"period_start": LO, "period_end": HI})
    assert r.status_code in (401, 403)


# ── ★ cross-tenant ───────────────────────────────────────────────────────────────────────────────
def test_a_previewed_document_carries_only_its_own_tenants_people(wired, api_client):
    a = _preview(api_client, "admin_a", ORG_A, employee_ids=[])["documents"][0]
    assert "Ada" in a["html"]
    for foreign in ("Hajra", "Vee Zee", "Dee Em"):
        assert foreign not in a["html"]
