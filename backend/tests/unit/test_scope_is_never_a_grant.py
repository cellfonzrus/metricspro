"""§CORE-83 — a reporting scope is not a permission, for every default-closed data grant.

Written FAILING first (owner directive 2026-12-14, "close the same way"). The claim under test is
not "the one home is correct" but "every gate ASKS it": a correct rule nobody dereferences is the
defect this whole change exists to stop repeating.
"""
import pytest

from app.core import data_grant

pytestmark = pytest.mark.unit


# A role carrying the company-wide REPORTING SPAN and nothing else. This is the caller that used to
# pass every gate in the product; five such logins were live when this was measured.
SCOPE_CALLER = {"role": "executive", "super_admin": False, "perms": {"scope": "all"}}
ADMIN = {"role": "admin", "perms": {}}
SUPER = {"super_admin": True, "perms": {}}


def granted(key, as_dict=False):
    return {"role": "market_manager",
            "perms": {"scope": "store",
                      "modules": {key: True} if as_dict else [key]}}


# ── the one home ────────────────────────────────────────────────────────────────────────────────
def test_a_company_wide_scope_grants_nothing():
    assert data_grant.holds(SCOPE_CALLER, "imei_rebates") is False


def test_an_administrator_passes():
    assert data_grant.holds(ADMIN, "imei_rebates") is True
    assert data_grant.holds(SUPER, "imei_rebates") is True


def test_an_explicit_grant_passes_in_either_shape():
    assert data_grant.holds(granted("imei_rebates"), "imei_rebates") is True
    assert data_grant.holds(granted("imei_rebates", as_dict=True), "imei_rebates") is True
    assert data_grant.holds({"perms": {"data": {"imei_rebates": True}}}, "imei_rebates") is True


def test_an_unticked_box_is_a_refusal_not_an_absence():
    """`key in dict` asked only whether the key was PRESENT, so an explicitly UNTICKED box passed."""
    assert data_grant.holds({"perms": {"modules": {"imei_rebates": False}}}, "imei_rebates") is False
    assert data_grant.holds({"perms": {"data": {"imei_rebates": False}}}, "imei_rebates") is False


def test_a_grant_is_not_a_spelling():
    assert data_grant.holds({"perms": {"modules": [" imei_rebates "]}}, "imei_rebates") is False
    assert data_grant.holds(granted("imei_rebates"), " imei_rebates ") is True


def test_an_unresolvable_caller_is_refused():
    assert data_grant.holds(None, "imei_rebates") is False
    assert data_grant.holds({}, "imei_rebates") is False
    assert data_grant.holds(SCOPE_CALLER, "") is False


def test_garbage_permissions_refuse_rather_than_raise():
    assert data_grant.holds({"perms": "nonsense"}, "imei_rebates") is False
    assert data_grant.holds({"perms": {"modules": 7}}, "imei_rebates") is False


def test_holds_any_needs_only_one():
    c = granted("account_trends")
    assert data_grant.holds_any(c, ["finance_statements", "account_trends"]) is True
    assert data_grant.holds_any(c, ["finance_statements"]) is False
    assert data_grant.holds_any(c, []) is False


# ── every gate asks it ──────────────────────────────────────────────────────────────────────────
# (module path, attribute, the key it gates). One row per default-closed grant in the product.
GATES = [
    ("app.modules.account.report_gates", "grant_allowed", "finance_statements"),
    ("app.modules.account.report_gates", "grant_allowed", "residual_per_sub"),
    ("app.modules.account.report_gates", "grant_allowed", "account_trends"),
    ("app.modules.account.report_gates", "grant_allowed", "company_valuation"),
    ("app.modules.commcalc.device_history", "device_commission_allowed", "device_commission"),
    ("app.modules.commcalc.commission_statement", "statement_held_allowed", "statement_held"),
    ("app.modules.commcalc.imei_rebate_report", "imei_rebates_allowed", "imei_rebates"),
    ("app.modules.commcalc.ma_handset_cogs", "ma_handset_cogs_allowed", "ma_handset_cogs"),
    ("app.modules.commcalc.device_cost_recon", "device_cost_recon_allowed", "device_cost_recon"),
    ("app.modules.asset.invoice_due", "invoice_due_allowed", "asset_invoice_due"),
]
WHATIF = ["whatif_employee_payout", "whatif_byod_residual",
          "whatif_accessory_corr", "whatif_carrier_income"]
CRM = ["customer_360", "customer_360_financial"]


def _fold(mod_path, attr):
    import importlib
    return getattr(importlib.import_module(mod_path), attr)


@pytest.mark.parametrize("mod_path,attr,key", GATES)
def test_the_gate_refuses_a_company_wide_scope(mod_path, attr, key):
    fold = _fold(mod_path, attr)
    args = (SCOPE_CALLER, key) if attr == "grant_allowed" else (SCOPE_CALLER,)
    assert fold(*args) is False, f"{attr} still reads a reporting scope as a grant for {key}"


@pytest.mark.parametrize("mod_path,attr,key", GATES)
def test_the_gate_still_admits_an_admin_and_a_grantee(mod_path, attr, key):
    fold = _fold(mod_path, attr)
    mk = (lambda c: (c, key)) if attr == "grant_allowed" else (lambda c: (c,))
    assert fold(*mk(ADMIN)) is True
    assert fold(*mk(granted(key))) is True
    assert fold(*mk(granted(key, as_dict=True))) is True


@pytest.mark.parametrize("key", WHATIF)
def test_each_what_if_tab_refuses_a_company_wide_scope(key):
    from app.modules.commcalc import whatif_gates
    assert whatif_gates.whatif_report_allowed(SCOPE_CALLER, key) is False
    assert whatif_gates.whatif_report_allowed(ADMIN, key) is True
    assert whatif_gates.whatif_report_allowed(granted(key), key) is True


@pytest.mark.parametrize("key", CRM)
def test_customer_360_refuses_a_company_wide_scope(key):
    from app.modules.crm import customer360
    fold = (customer360.customer_360_allowed if key == "customer_360"
            else customer360.customer_360_financial_allowed)
    assert fold(SCOPE_CALLER) is False
    assert fold(ADMIN) is True
    assert fold(granted(key)) is True


def test_the_tenant_may_still_open_the_lookup_to_its_whole_floor():
    """`crm_config.lookup_requires_grant = false` is a declared tenant choice, not this defect."""
    from app.modules.crm import customer360
    assert customer360.customer_360_allowed(SCOPE_CALLER, {"lookup_requires_grant": False}) is True
    assert customer360.customer_360_allowed(None, {"lookup_requires_grant": False}) is False


def test_asset_invoice_due_keeps_its_declared_open_degrade():
    """Its unresolvable-caller posture is a SEPARATE declared decision (so RBAC being off never locks
    the house org out of its own report) and is deliberately not changed by this fix."""
    from app.modules.asset import invoice_due
    assert invoice_due.invoice_due_allowed(None) is True


# ── one spelling of "administrator" ─────────────────────────────────────────────────────────────
TICKED_BOX = {"role": "executive", "perms": {"scope": "all", "modules": {"admin": True}}}


def test_the_ticked_admin_box_is_an_administrator():
    """The Roles screen writes `modules.admin` and `rbac.ts`'s isSuperAdmin reads it, so a server test
    of the ROLE NAME alone made the browser and the server disagree about the same person."""
    assert data_grant.is_administrator(TICKED_BOX) is True
    assert data_grant.holds(TICKED_BOX, "imei_rebates") is True


def test_an_unticked_admin_box_is_not_an_administrator():
    assert data_grant.is_administrator(
        {"role": "executive", "perms": {"scope": "all", "modules": {"admin": False}}}) is False
    assert data_grant.is_administrator(SCOPE_CALLER) is False


@pytest.mark.parametrize("mod_path,attr,key", GATES)
def test_every_gate_admits_the_ticked_admin_box(mod_path, attr, key):
    fold = _fold(mod_path, attr)
    args = (TICKED_BOX, key) if attr == "grant_allowed" else (TICKED_BOX,)
    assert fold(*args) is True, f"{attr} locks out a role the Roles screen marks as an administrator"
