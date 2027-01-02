"""OWNER DIRECTIVE 2027-01-02: *"No employee see import health"*.

`GET /api/v1/commcalc/setup-documents/gate` was on the universal list — the operations EVERY
signed-in person may reach — described there as "the setup confinement the shell asks about". It was
not the shell's: the shell asks it only when `setupGateApplies` answers true, which needs a company
admin, and the handler asks the import-health gate, which refuses everyone else. The declaration and
the handler disagreed, and nothing compared them; the access probe reported the disagreement on every
`commcalc` run from 2026-12-08 (index §CORE-42.11) and it took a ruling to close it.

These tests are the regression for the instance AND for the class (index §CORE-125).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.core import rep_surface as rs                                    # noqa: E402
from app.core import route_authority as ra                                # noqa: E402

GATE = "/api/v1/commcalc/setup-documents/gate"
MODULES = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "app", "modules")
# The gate vocabulary is a REQUIRED argument everywhere in this repo (owner directive 2026-10-30):
# a module that has not declared its own gate words gets no answer rather than another module's.
ADMIN_GATES = {
    "commcalc": ("_gate", "_require_import_admin", "_require_super_admin"),
    "core": ("_require_super_admin",),
    "storeops": ("_require_super_admin",),
}


def _universal_ops():
    return {(m, rs._norm(o["path"]))
            for o in rs.UNIVERSAL_OPS
            for m in (("GET", "POST", "PUT", "PATCH", "DELETE")
                      if rs.ANY_METHOD in o["methods"] else o["methods"])}


def test_import_health_is_not_on_the_universal_list():
    assert rs.universal_for(GATE, "GET") is None


def test_a_confined_employee_is_refused_the_import_health_gate():
    assert rs.api_allowed(GATE, "GET") is False
    assert rs.api_allowed(GATE, "HEAD") is False


def test_no_surface_grant_quietly_reaches_it_either():
    """Withdrawing it from the universal list must not leave a per-surface grant serving it."""
    assert rs.surface_for_api(GATE, "GET") in (None, ())


# Anti-vacuity in NAMES, never a count: a bare lower bound on a derived set goes quietly blind when
# the set shrinks (`harness_subject_set_lock.py` §B1 fails the build for exactly this).
MUST_JUDGE = {
    ("GET", "/api/v1/core/me"),
    ("GET", "/api/v1/core/bootstrap"),
    ("GET", "/api/v1/commcalc/nav-config"),
    ("GET", "/api/v1/storeops/payroll/clock-gate"),
}


def test_the_universal_list_still_holds_the_shell_the_rules_below_must_judge():
    missing = MUST_JUDGE - _universal_ops()
    assert not missing, missing


def test_no_universal_grant_is_served_by_an_admin_gated_handler():
    """THE CLASS. A universal grant says every signed-in person must reach this, so an operation
    whose own handler asks an administrator-only gate can never be one."""
    offenders = []
    swept = 0
    for mod, gates in sorted(ADMIN_GATES.items()):
        mdir = os.path.join(MODULES, mod)
        if not os.path.isdir(mdir):
            continue
        rows = ra.classify_routes(mdir, gates=gates, secret_gates=())
        swept += len(rows)
        for r in rows:
            full = rs._norm(f"/api/v1/{mod}{r['path']}")
            if (r["method"], full) in _universal_ops() and r["gates"]:
                offenders.append(f"{r['method']} {full} asks {','.join(r['gates'])}")
    assert swept and not MUST_JUDGE - _universal_ops()   # the sweep really read handlers
    assert offenders == [], offenders


def test_the_handler_really_does_ask_an_admin_gate_so_the_rule_above_can_bite():
    """The negative control: if the handler stopped asking its gate this rule would pass for the
    wrong reason, and the grant could come back unnoticed."""
    rows = ra.classify_routes(os.path.join(MODULES, "commcalc"),
                              gates=ADMIN_GATES["commcalc"], secret_gates=())
    mine = [r for r in rows if rs._norm(f"/api/v1/commcalc{r['path']}") == GATE]
    assert mine, "the import-health gate route was not found at all"
    assert any(r["gates"] for r in mine), mine


def test_no_lockout_the_rest_of_the_shell_still_answers():
    for method, path in (("GET", "/api/v1/commcalc/nav-config"),
                         ("GET", "/api/v1/core/me"),
                         ("GET", "/api/v1/core/bootstrap"),
                         ("GET", "/api/v1/storeops/payroll/clock-gate")):
        assert rs.api_allowed(path, method) is True, (method, path)


def test_the_page_behind_it_is_a_company_admins_and_says_so():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))))
    with open(os.path.join(root, "frontend", "src", "lib", "setup-gate.ts"), encoding="utf-8") as fh:
        src = fh.read()
    assert "isCompanyAdmin && !isPlatformAdmin" in src.replace("\n", " ")
