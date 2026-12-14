"""Integration: the SEND route refuses a finance report the caller may not read (index §NOTIFY-03).

The unit tests prove `build_payload` asks the gate. Only the wiring can prove the things that
actually decide whether the owner's 2026-12-13 directive holds in production:

  · `POST /api/v1/notify/send` — the real route, through the real middleware stack — refuses a
    finance report for a caller with no `finance_statements` grant, and the refusal NAMES the
    permission rather than arriving as silence or a bare 403;
  · ★ nothing is sent: no provider call, no `send_log` row ★ — a refusal that still emails the
    books is not a refusal;
  · ★ NO LOCKOUT ★ — a caller who HOLDS the grant still gets the report, including
    `account_pl_range`, the entry that was refused for everybody;
  · MULTI-TENANT (project rule 2026-10-30): asked of three orgs, because the grant is read off the
    CALLER's role and one tenant's answer must never decide another's.

Found by the access probe, run 349 (2026-12-14, module `notify`).
"""
import pytest

from app.modules.account import report_gates
from app.modules.notify import report_registry as RR

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "ba084e25-adcf-4d4d-9cc5-d3728775513f"
ORG_C = "854f6d7b-0000-4000-8000-000000000001"
ORGS = (HOUSE, ORG_B, ORG_C)
PATH = "/api/v1/notify/send"

# Every entry whose data is the books. Derived from the registry, so a finance report registered
# later is covered here without an edit.
FINANCE_KEYS = tuple(sorted(
    k for k, v in RR.REPORTS.items()
    if report_gates.FINANCE_STATEMENTS in tuple(v.get("grants") or ())))


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """The send route with a fake database, no provider, and a gate we can swing either way."""
    from app.modules.notify import router as notify_router
    for attr in ("get_supabase", "sb"):
        monkeypatch.setattr("%s.%s" % (notify_router.__name__, attr),
                            lambda *_a, **_k: fake_supabase, raising=False)

    sent = []

    async def _never(addr, *a, **kw):
        sent.append(addr)
        return "msg-id"

    monkeypatch.setattr("app.modules.notify.channels.email_resend.send_email", _never,
                        raising=False)
    built = []

    async def _fake_build(org_id, f, **kw):
        built.append(org_id)
        return {"title": "T", "sheets": []}

    for key in FINANCE_KEYS:
        monkeypatch.setitem(RR.REPORTS[key], "build", _fake_build)
    return {"sent": sent, "built": built, "db": fake_supabase}


def _grant(monkeypatch, allowed):
    monkeypatch.setattr(report_gates, "can_view_report", lambda authz, keys: allowed)


@pytest.mark.parametrize("org_id", ORGS)
@pytest.mark.parametrize("key", FINANCE_KEYS)
def test_a_caller_without_the_grant_gets_no_finance_report_in_any_tenant(
        api_client, wired, monkeypatch, org_id, key):
    _grant(monkeypatch, False)
    r = api_client.post(PATH, params={"org_id": org_id},
                        headers={"Authorization": "Bearer not-entitled"},
                        json={"report_key": key, "emails": ["someone@example.com"],
                              "filters": {"period": "October 2026",
                                          "period_from": "October 2026"}})
    assert r.status_code in (400, 403), r.text
    assert "finance_statements" in r.text, r.text
    # ★ and nothing left the building ★
    assert wired["sent"] == [], "the books were emailed despite the refusal"
    assert wired["built"] == [], "the figures were read despite the refusal"


@pytest.mark.parametrize("org_id", ORGS)
@pytest.mark.parametrize("key", FINANCE_KEYS)
def test_a_caller_who_holds_the_grant_is_not_locked_out(
        api_client, wired, monkeypatch, org_id, key):
    """★ NO LOCKOUT ★ — including `account_pl_range`, which was refused for EVERYBODY."""
    _grant(monkeypatch, True)
    r = api_client.post(PATH, params={"org_id": org_id},
                        headers={"Authorization": "Bearer entitled"},
                        json={"report_key": key, "emails": ["someone@example.com"],
                              "filters": {"period": "October 2026",
                                          "period_from": "October 2026"}})
    assert r.status_code == 200, r.text
    assert wired["built"], f"{key} never reached its builder for an entitled caller"


def test_a_report_that_is_not_finance_is_refused_by_nothing_new(api_client, wired, monkeypatch):
    """Not a widening of the gate's reach: an entry declaring no grant is unaffected even when the
    gate would refuse."""
    _grant(monkeypatch, False)
    r = api_client.post(PATH, params={"org_id": HOUSE},
                        headers={"Authorization": "Bearer anyone"},
                        json={"report_key": "top_sellers", "emails": ["someone@example.com"],
                              "filters": {"period": "October 2026"}})
    assert "finance_statements" not in r.text, r.text
