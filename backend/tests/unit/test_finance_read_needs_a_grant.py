"""§CORE-80 — A FINANCE READ ASKS FOR A FINANCE PERMISSION, AND A REPORTING SCOPE IS NOT ONE.

OWNER DIRECTIVE 2026-12-13: *"The access to finance should be limited to the people who are allowed
for the role access. Nobody else can see that. Also, this is only limited to the admin right now for
all companies. If there is anybody else, get them out of it right away."*

Two measured defects behind it (read-only, four tenants, 2026-12-13):
  1. 31 of the 35 Account-module endpoints — the P&L, balance sheet, cash flow, journal, chart of
     accounts, overview — asked only `require_org`, which checks that an org id is non-empty. 24
     active non-admin logins could read the books through them.
  2. On the 4 that WERE gated, `grant_allowed` passed any role carrying `perms.scope == 'all'`.
     That is the REPORTING SPAN (whose stores you may see), not a permission (which numbers you may
     see), and 5 active non-admin logins passed the finance gate having never been granted it.

A SCOPE SAYS WHOSE NUMBERS; A GRANT SAYS WHICH NUMBERS. One standing in for the other is the class.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest  # noqa: E402

from app.modules.account import report_gates as rg  # noqa: E402


# ── the fold itself ──────────────────────────────────────────────────────────────────────────────
def test_the_finance_statements_key_exists_and_is_labelled():
    """The books have a key of their own, and the 403 can name it."""
    assert rg.FINANCE_STATEMENTS == "finance_statements"
    assert rg.REPORT_LABELS.get(rg.FINANCE_STATEMENTS)


def test_a_company_wide_scope_is_not_a_finance_grant():
    """THE DEFECT. `scope: 'all'` is a reporting span, and spans do not grant the books."""
    caller = {"role": "executive", "perms": {"scope": "all"}}
    assert rg.grant_allowed(caller, rg.FINANCE_STATEMENTS) is False
    for key in (rg.RESIDUAL_PER_SUB, rg.ACCOUNT_TRENDS, rg.COMPANY_VALUATION):
        assert rg.grant_allowed(caller, key) is False, key


def test_no_finance_key_is_granted_by_scope():
    """Stated over the whole declared key set, so a key added later cannot slip the rule."""
    caller = {"role": "market_manager", "perms": {"scope": "all"}}
    for key in rg.REPORT_LABELS:
        assert rg.grant_allowed(caller, key) is False, key


def test_an_admin_passes():
    """OWNER DIRECTIVE: admin-only, for all companies, until a grant is ticked."""
    assert rg.grant_allowed({"role": "admin", "perms": {}}, rg.FINANCE_STATEMENTS) is True
    assert rg.grant_allowed({"role": "Admin", "perms": {"scope": "store"}},
                            rg.FINANCE_STATEMENTS) is True


def test_a_super_admin_passes():
    assert rg.grant_allowed({"super_admin": True, "perms": {}}, rg.FINANCE_STATEMENTS) is True


def test_an_explicit_grant_passes_without_any_scope():
    """The whole point of the key: an admin ticks it on a role and that role reads the books."""
    caller = {"role": "accountant", "perms": {"scope": "store",
                                              "data": {"finance_statements": True}}}
    assert rg.grant_allowed(caller, rg.FINANCE_STATEMENTS) is True


def test_an_explicit_grant_in_modules_passes():
    """`perms.modules` may be a list (backend seeds) or a dict (the Roles screen writes)."""
    assert rg.grant_allowed({"role": "x", "perms": {"modules": ["finance_statements"]}},
                            rg.FINANCE_STATEMENTS) is True
    assert rg.grant_allowed({"role": "x", "perms": {"modules": {"finance_statements": True}}},
                            rg.FINANCE_STATEMENTS) is True


def test_the_accounts_module_entitlement_is_not_the_finance_grant():
    """`modules.accounts` says the hub may OPEN; it never says the books may be READ."""
    caller = {"role": "accountant", "perms": {"scope": "market", "modules": {"accounts": True}}}
    assert rg.grant_allowed(caller, rg.FINANCE_STATEMENTS) is False


def test_an_unresolved_caller_is_refused():
    """DEGRADES CLOSED — the gate can only ever hide the books, never leak them."""
    assert rg.grant_allowed(None, rg.FINANCE_STATEMENTS) is False
    assert rg.grant_allowed({}, rg.FINANCE_STATEMENTS) is False
    assert rg.grant_allowed({"role": "admin"}, "") is False


def test_a_falsy_explicit_grant_is_a_refusal_not_a_silence():
    """An admin who UNTICKS the key on a role means it; untick must not fall through to a pass."""
    caller = {"role": "accountant", "perms": {"scope": "all",
                                              "data": {"finance_statements": False}}}
    assert rg.grant_allowed(caller, rg.FINANCE_STATEMENTS) is False


# ── the gate over a header ───────────────────────────────────────────────────────────────────────
def test_require_finance_raises_403_naming_the_permission(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setattr(rg, "_resolve_caller_safe",
                        lambda _a: {"role": "executive", "perms": {"scope": "all"}})
    with pytest.raises(HTTPException) as e:
        rg.require_finance("Bearer t", "The P&L")
    assert e.value.status_code == 403
    assert "finance_statements" in str(e.value.detail)
    assert "The P&L" in str(e.value.detail)


def test_require_finance_is_silent_for_an_admin(monkeypatch):
    monkeypatch.setattr(rg, "_resolve_caller_safe", lambda _a: {"role": "admin", "perms": {}})
    assert rg.require_finance("Bearer t", "The P&L") is None


def test_can_view_finance_degrades_closed_when_core_cannot_answer(monkeypatch):
    def _boom(_a):
        raise RuntimeError("core unavailable")
    monkeypatch.setattr(rg, "_resolve_caller_safe", _boom)
    assert rg.can_view_finance("Bearer t") is False


# ── the books' figure quoted on a COMMISSION report (§58.9) is still a finance read ──────────────
# The Gross Profit page and the exec dashboard quote the books' net income beside their own figure.
# The report itself is a sales/commission surface a store manager legitimately uses, so the GATE
# BELONGS ON THE FIGURE, NOT ON THE REPORT: an ungranted caller keeps the whole report and is told
# the one number is withheld. A WITHHELD FIGURE IS NOT AN ABSENT ONE, and neither is a zero.
from app.modules.commcalc import gp_report as gr  # noqa: E402


def test_a_withheld_net_income_is_not_published():
    basis, by_store = gr.net_income_basis(
        -10757.30,
        {"consolidated": {"net_income": -28442.30, "computed_at": "2026-12-10T23:19:14Z"},
         "by_store": {"1 S 60TH STREET": {"net_income": 6568.73}}},
        ["1 S 60TH STREET"], finance_permitted=False)
    assert basis["withheld"] is True
    assert basis["pl_basis"] is None
    assert basis["difference"] is None
    assert basis["pl_computed_at"] is None
    assert by_store == {}
    assert basis["stores_quoted"] == 0


def test_a_withheld_figure_says_so_and_names_the_permission():
    basis, _ = gr.net_income_basis(-10757.30, {"consolidated": {"net_income": -28442.30},
                                               "by_store": {}}, [], finance_permitted=False)
    assert "finance_statements" in basis["note"]
    assert "0.00" not in basis["note"]


def test_the_report_itself_is_unchanged_for_an_ungranted_caller():
    """Only the quoted figure is withheld: the report's own gross-profit basis still stands."""
    basis, _ = gr.net_income_basis(-10757.30, None, [], finance_permitted=False)
    assert basis["gp_basis"] == -10757.30


def test_a_granted_caller_still_gets_the_books_figure():
    basis, by_store = gr.net_income_basis(
        -10757.30,
        {"consolidated": {"net_income": -28442.30, "computed_at": "2026-12-10T23:19:14Z"},
         "by_store": {"1 S 60TH STREET": {"net_income": 6568.73}}},
        ["1 S 60TH STREET"], finance_permitted=True)
    assert basis["withheld"] is False
    assert basis["pl_basis"] == -28442.30
    assert basis["difference"] == 17685.00
    assert by_store == {"1 S 60TH STREET": 6568.73}


def test_finance_permitted_defaults_true_so_every_existing_caller_is_unchanged():
    basis, _ = gr.net_income_basis(-10757.30, {"consolidated": {"net_income": -28442.30},
                                               "by_store": {}}, [])
    assert basis["pl_basis"] == -28442.30


# ── withholding it from an already-computed report (the snapshot stays complete) ─────────────────
# `_compute_gp` always reads the books, because its result is also written to the GP snapshot and a
# snapshot must not depend on who happened to open the page. So the withholding is a fold over the
# finished payload, applied on the way out.
def test_withhold_net_income_strips_every_books_figure_from_a_finished_report():
    result = {"totals": {"net_profit": -10757.30, "net_income_pl_basis": -28442.30,
                         "net_income_basis": {"pl_basis": -28442.30, "difference": 17685.00,
                                              "gp_basis": -10757.30, "withheld": False,
                                              "stores_quoted": 29, "note": "Net income ..."}},
              "store_rows": [{"store": "A", "net_profit": 1.0, "net_income_pl_basis": 6568.73},
                             {"store": "B", "net_profit": 2.0, "net_income_pl_basis": None}]}
    out = gr.withhold_net_income(result)
    assert out["totals"]["net_income_pl_basis"] is None
    assert out["totals"]["net_income_basis"]["withheld"] is True
    assert out["totals"]["net_income_basis"]["pl_basis"] is None
    assert out["totals"]["net_income_basis"]["difference"] is None
    assert out["totals"]["net_income_basis"]["stores_quoted"] == 0
    assert "finance_statements" in out["totals"]["net_income_basis"]["note"]
    assert all(r["net_income_pl_basis"] is None for r in out["store_rows"])


def test_withhold_net_income_leaves_the_reports_own_figures_alone():
    result = {"totals": {"net_profit": -10757.30, "net_income_pl_basis": -28442.30,
                         "net_income_basis": {"gp_basis": -10757.30}},
              "store_rows": [{"store": "A", "net_profit": 1.0, "net_income_pl_basis": 6568.73}]}
    out = gr.withhold_net_income(result)
    assert out["totals"]["net_profit"] == -10757.30
    assert out["totals"]["net_income_basis"]["gp_basis"] == -10757.30
    assert out["store_rows"][0]["net_profit"] == 1.0
    assert out["store_rows"][0]["store"] == "A"


def test_withhold_net_income_is_safe_on_a_payload_that_never_carried_the_figure():
    assert gr.withhold_net_income({}) == {}
    assert gr.withhold_net_income(None) is None
    assert gr.withhold_net_income({"totals": {}, "store_rows": []})["store_rows"] == []
