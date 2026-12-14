"""A report that is EMAILED asks the same permission as the page that shows it (index §NOTIFY-03).

★ Found by the access probe, run 349 (2026-12-14, module `notify`). ★

§CORE-80 (2026-12-13) gave the Account module ONE gate — `require_finance_access` —
on the owner's directive that finance is admin-only. That gate sits on the HANDLER.
`notify` is a SECOND DOOR to the same figures: a report-registry builder calls the
account code IN-PROCESS, so whether the gate is asked at all was decided by a
per-entry opt-in (`wants_auth`) that DEFAULTS TO NO CALLER. Two faults fell out, one
in each direction, and both live in `finance_reports.py`:

  · `account_pl_range` asks the gate (through `AC.get_pl_range`) but is never handed a
    caller, so EVERY send of it is refused 403 — including the finance admin whose
    report it is. ★ NO LOCKOUT ★ is a defect of equal weight to a leak.
  · `financial_statement` calls `account.statement_engine.statement` DIRECTLY and asks
    the gate NOWHERE, so the whole P&L + Balance Sheet + Cash Flow can be built by a
    caller the page would have refused.

THE CLASS: "may this caller read these figures" has one home; a builder is a caller of
it, and an OPT-IN that defaults to "no caller" cannot keep a gate honest. The grant a
report's DATA needs is DECLARED ON THE ENTRY and asked at `build_payload` — the one
chokepoint every send (on-demand, designated, scheduled, in-process) passes through —
so a builder cannot forget it and a new finance report cannot be registered without it.
"""
import asyncio

import pytest
from fastapi import HTTPException

from app.modules.account import report_gates
from app.modules.notify import report_registry as RR

HOUSE = "00000000-0000-0000-0000-000000000001"

# Every registry entry whose data is the books. Named here because the LOCK
# (harness_notify_failure_leads §E) derives the same set from the code and fails the
# build if this list and the code ever disagree.
FINANCE_ENTRIES = ("account_pl", "account_balance_sheet", "account_pl_range",
                   "financial_statement")


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


@pytest.mark.parametrize("key", FINANCE_ENTRIES)
def test_every_finance_report_declares_the_grant_its_data_needs(key):
    """The entry DECLARES the permission, so the gate is a property of the report and
    not of whichever builder happened to be written last."""
    spec = RR.REPORTS[key]
    assert report_gates.FINANCE_STATEMENTS in tuple(spec.get("grants") or ()), (
        f"{key} carries finance figures and declares no grant")


@pytest.mark.parametrize("key", FINANCE_ENTRIES)
def test_a_caller_with_no_grant_is_refused_before_a_single_figure_is_read(key, monkeypatch):
    """Asked at the CHOKEPOINT: build_payload refuses before the builder runs, so no
    finance read happens for a caller who may not see the answer."""
    monkeypatch.setattr(report_gates, "can_view_report", lambda authz, keys: False)
    reached = {"builder": False}
    orig = RR.REPORTS[key]["build"]

    async def _spy(*a, **kw):
        reached["builder"] = True
        return await orig(*a, **kw)

    monkeypatch.setitem(RR.REPORTS[key], "build", _spy)
    with pytest.raises((HTTPException, ValueError)):
        run(RR.build_payload(key, HOUSE, {"period": "October 2026",
                                          "period_from": "October 2026"},
                             authorization="Bearer not-entitled"))
    assert reached["builder"] is False, f"{key} read the books before the gate answered"


def test_the_refusal_names_the_permission_rather_than_failing_silently(monkeypatch):
    """A send that cannot happen says WHY, in the words the Send box shows — a report
    that silently stops arriving is the worst shape of a lockout."""
    monkeypatch.setattr(report_gates, "can_view_report", lambda authz, keys: False)
    with pytest.raises((HTTPException, ValueError)) as e:
        run(RR.build_payload("financial_statement", HOUSE, {"period": "October 2026"},
                             authorization=""))
    assert "finance_statements" in str(getattr(e.value, "detail", e.value))


def test_an_entitled_caller_is_not_locked_out(monkeypatch):
    """★ NO LOCKOUT ★ — the gate standing open must let the builder run. Asserted on
    `account_pl_range`, the entry that was refused for EVERYBODY."""
    monkeypatch.setattr(report_gates, "can_view_report", lambda authz, keys: True)
    seen = {}

    async def _fake(org_id, f, **kw):
        seen.update(kw)
        return {"title": "T", "sheets": []}

    monkeypatch.setitem(RR.REPORTS["account_pl_range"], "build", _fake)
    run(RR.build_payload("account_pl_range", HOUSE, {"period_from": "October 2026"},
                         authorization="Bearer entitled"))
    assert seen.get("authorization") == "Bearer entitled", (
        "account_pl_range must carry the caller's header, or AC.get_pl_range's own "
        "gate refuses the very admin who asked for the report")


def test_a_report_that_is_not_finance_is_untouched(monkeypatch):
    """Not a widening and not a narrowing of anything else: an entry declaring no grant
    is built exactly as before, with no gate call at all."""
    calls = []
    monkeypatch.setattr(report_gates, "can_view_report",
                        lambda authz, keys: calls.append(keys) or True)

    async def _fake(org_id, f, **kw):
        return {"title": "T", "sheets": []}

    RR.REPORTS["_probe_ungated"] = {"label": "p", "filters": [],
                                    "live_path": lambda f: "/x", "build": _fake}
    try:
        run(RR.build_payload("_probe_ungated", HOUSE, {}, authorization="Bearer x"))
        assert calls == []
    finally:
        RR.REPORTS.pop("_probe_ungated")
