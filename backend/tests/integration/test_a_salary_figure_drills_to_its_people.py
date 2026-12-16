"""GET /account/labour-breakdown — the drill-down behind every salary figure (§STOREOPS-20).

Owner 2026-12-16: *"the salaries should have a brakdown if it is clicked on it to get the full
details what is making up those salaries on all p&l , gross profit , finance dashboard … only admin
can drill down … gate them out as defualt but add option in roles to change"*.

RED FIRST, every assertion. Asserted over THREE tenant shapes (the 2026-10-30 multi-tenant rule):
a tenant keyed by store CODE, a tenant keyed by store ADDRESS, and a tenant that declared nothing.
"""
import pytest

from app.modules.account import report_gates
from app.modules.account import router as AR


# ── a fake producer: the shape `GET /storeops/payroll-by-store` returns with with_parts=True ─────
def _producer(stores, parts):
    def fn(month=None, start=None, end=None, org_id=None, so=None, authorization="",
           with_parts=False):
        out = {"month": month, "stores": stores}
        if with_parts:
            out["employee_parts"] = parts
            out["parts_foot"] = {"ok": True, "unexplained": {}, "tolerance": 0.01,
                                 "stores": len(stores)}
        return out
    return fn


TENANTS = {
    # (org_id, store key the figure is rendered under, the producer's own store_code)
    "code_keyed": ("org-code", "B-1", "B-1"),
    "address_keyed": ("org-addr", "639 Lincoln Chicago Heights", "Chicago heights"),
}


def _parts_for(code):
    from app.modules.storeops import labour_parts as LP
    parts = {}
    LP.add(parts, code, "e1", hours=174.58, amount=3708.79, basis="clock")
    LP.add(parts, code, "e2", hours=68.43, amount=1864.77, basis="clock")
    LP.add(parts, code, "mgr", hours=0.0, amount=510.99, basis="salary")
    return parts


@pytest.mark.parametrize("shape", sorted(TENANTS))
def test_an_admin_gets_the_people_behind_the_figure_for_every_tenant_shape(shape, monkeypatch):
    org, rendered_key, code = TENANTS[shape]
    stores = [{"store_code": code, "hours": 243.01, "amount": 6084.55}]
    monkeypatch.setattr(AR, "_salary_breakdown_producer", lambda: _producer(stores,
                                                                           _parts_for(code)))
    monkeypatch.setattr(AR, "_salary_breakdown_roster",
                        lambda o, so=None: ({"e1": "A Rep", "e2": "B Rep", "mgr": "A Manager"},
                                            {"e1": 17.05, "e2": 19.0},
                                            {}, {}))
    monkeypatch.setattr(AR, "_salary_breakdown_code_for_key",
                        lambda o, key, so=None: [code])
    monkeypatch.setattr(report_gates, "can_view_salary_drilldown", lambda a: True)

    out = AR.labour_breakdown(period="2026-11", store=rendered_key, authorization="Bearer x",
                              org_id=org)
    assert out["store_code"] == code
    assert out["figure"]["amount"] == pytest.approx(6084.55)
    names = [r["name"] for r in out["rows"]]
    assert names == ["A Rep", "B Rep", "A Manager"]     # biggest contribution first
    assert sum(r["amount"] for r in out["rows"]) == pytest.approx(6084.55)
    assert out["rows"][0]["hours"] == pytest.approx(174.58)
    assert out["foots"]["ok"] is True
    # One tenant's answer must never be reachable from another's request: the org asked for is the
    # org the producer was asked about.
    assert out["org_id"] == org


def test_a_tenant_with_nothing_declared_gets_an_empty_breakdown_not_another_tenants(monkeypatch):
    monkeypatch.setattr(AR, "_salary_breakdown_producer", lambda: _producer([], {}))
    monkeypatch.setattr(AR, "_salary_breakdown_roster", lambda o, so=None: ({}, {}, {}, {}))
    monkeypatch.setattr(AR, "_salary_breakdown_code_for_key", lambda o, key, so=None: ["B-9"])
    monkeypatch.setattr(report_gates, "can_view_salary_drilldown", lambda a: True)
    out = AR.labour_breakdown(period="2026-11", store="B-9", authorization="Bearer x",
                              org_id="org-empty")
    assert out["rows"] == []
    assert out["figure"]["amount"] == pytest.approx(0.0)
    assert out["measured"] is False


def test_a_caller_without_the_grant_is_refused(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setattr(report_gates, "can_view_salary_drilldown", lambda a: False)
    monkeypatch.setattr(report_gates, "can_view_finance", lambda a: True)
    with pytest.raises(HTTPException) as e:
        AR.labour_breakdown(period="2026-11", store="B-1", authorization="Bearer x", org_id="o")
    assert e.value.status_code == 403
    assert "salary_drilldown" in str(e.value.detail)


def test_the_grant_is_its_own_key_and_is_closed_by_default():
    """`finance_statements` must NOT open the salary drill-down: reading a wages line is not the
    same permission as reading your colleagues' pay."""
    assert report_gates.SALARY_DRILLDOWN == "salary_drilldown"
    assert report_gates.grant_allowed({"perms": {"modules": ["finance_statements"]}},
                                      report_gates.SALARY_DRILLDOWN) is False
    assert report_gates.grant_allowed({"perms": {"scope": "all"}},
                                      report_gates.SALARY_DRILLDOWN) is False
    assert report_gates.grant_allowed({"perms": {"data": {"salary_drilldown": True}}},
                                      report_gates.SALARY_DRILLDOWN) is True
    assert report_gates.grant_allowed({"role": "admin"}, report_gates.SALARY_DRILLDOWN) is True
    assert report_gates.grant_allowed(None, report_gates.SALARY_DRILLDOWN) is False
    # TICKABLE, or closing it locks everyone out with no way back (§CORE-48).
    import pathlib
    rbac = pathlib.Path(__file__).resolve().parents[3] / "frontend/src/lib/rbac.ts"
    assert "salary_drilldown" in rbac.read_text()


def test_an_ungranted_caller_sees_no_affordance_rather_than_a_refusal(monkeypatch):
    """THE WHOLE POINT OF THE DIRECTIVE: the server tells the page whether to offer the click, so an
    ungranted reader is never shown something they cannot use."""
    monkeypatch.setattr(report_gates, "can_view_salary_drilldown", lambda a: False)
    assert AR.salary_drilldown_offered(authorization="Bearer x") is False
    monkeypatch.setattr(report_gates, "can_view_salary_drilldown", lambda a: True)
    assert AR.salary_drilldown_offered(authorization="Bearer x") is True


def test_the_two_key_spaces_resolve_to_the_SAME_store(monkeypatch):
    """THE REGRESSION FOR THE MEASURED DEFECT (2026-12-16): the P&L renders the figure under
    `639 W Lincoln Hwy`, which the books map to `LUX-CHI-LINCOLN`, while every shift of that store
    carries `Chicago heights`. A letter-for-letter drill answered the Gross Profit report and
    returned NOTHING on the P&L — read as "nobody was paid here"."""
    from app.modules.account import coa
    monkeypatch.setattr(coa, "store_code_to_address",
                        lambda c, o: {"LUX-CHI-LINCOLN": "639 W Lincoln Hwy",
                                      "Chicago heights": "639 W Lincoln Hwy",
                                      "Elsewhere": "1 Other St"})
    monkeypatch.setattr(AR, "get_supabase", lambda: None)
    by_address = AR._salary_breakdown_code_for_key("o", "639 W Lincoln Hwy")
    by_code = AR._salary_breakdown_code_for_key("o", "Chicago heights")
    assert set(by_address) >= {"LUX-CHI-LINCOLN", "Chicago heights"}
    assert set(by_code) >= {"LUX-CHI-LINCOLN", "Chicago heights"}
    assert "Elsewhere" not in set(by_address) | set(by_code)
    # A key the books do not know stays its own answer rather than resolving to nothing.
    assert AR._salary_breakdown_code_for_key("o", "B-NEW") == ["B-NEW"]
    assert AR._salary_breakdown_code_for_key("o", "") == []
