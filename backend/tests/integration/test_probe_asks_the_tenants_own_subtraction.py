"""★ A GRANT IS A MAXIMUM, AND THE CONTROL GRADED AGAINST IT ★ (access probe run 343, 2026-12-08)

Index §CORE-42.11. Found on the `commcalc` rotation, signed in as two real NY LOGISTICS sales reps.

THE DEFECT. `security_probe.expectation` asked `rep_surface.api_allowed(path, method)` — the HOUSE
CEILING — and graded the live answer against it. The live gate asks a bigger question
(`tenant_middleware._rep_surface_refusal`): the ceiling, MINUS the role's own per-function switch
(§CORE-33.6) and MINUS the tenant's business type (§CORE-33.7). Both subtractions are the tenant's
own declaration, and the probe held none of them.

MEASURED, production, 2026-12-08, 40 findings on one module:

    rep (NY LOGISTICS)  GET /api/v1/commcalc/targets/{period}/summary  -> 403  reported `locked_out`

and the role row really does carry `pages["/commcalc/targets/my"] is False` — the owner switched
that screen off himself on 2026-11-27, which is the incident §CORE-33.6 exists for. 36 of the 40
findings were that. A false finding in a security report is not a harmless cost: it trains the
reader to skim, and a real lockout arrives in the same colour.

★ AND THE DIRECTION THAT MATTERS IS THE OTHER ONE ★ Because the expectation was `reach`, a 200 on a
screen the tenant's admin had SWITCHED OFF would have been graded **ok**. The owner's own complaint
— *"i disaables my targets from ny logistics sales reps but it still shows up"* — is exactly that
answer, and the control built to catch its recurrence could not see it.

THE CLASS: a control that asks a SMALLER question than the gate it measures grades the gate against
somebody else's answer key (§CORE-60, §CORE-61, now a third time). The repair is not a narrower
report — it is the complete question, dereferenced from the SAME facts the live gate reads, which
the probe already holds: the signed-in identity payload carries `permissions` and
`tenant.vertical.nav_hidden`.
"""
import json

import pytest

import security_probe as sp
from app.core import rep_surface as rs


# The shape of a real NY LOGISTICS sales rep's `/api/v1/core/me`, measured 2026-12-08. Only the two
# facts the gate subtracts by, nothing identifying. `/commcalc/targets/my` is the owner's own switch.
ME_SWITCHED_OFF = {
    "permissions": {"pages": {"/commcalc/targets": False,
                              "/commcalc/targets/my": False,
                              "/commcalc/targets/action-plan": False,
                              "/storeops/timeclock": True},
                    "scope": "self"},
    "tenant": {"vertical": {"key": "ups_store",
                            "nav_hidden": ["/commcalc/asset$", "/commcalc/device-history"]}},
}
SWITCHED_OFF_API = "/api/v1/commcalc/targets/{period}/summary"
HIDDEN_API = "/api/v1/commcalc/device-history"
STILL_GRANTED_API = "/api/v1/commcalc/rep-tier-targets"


def test_the_ceiling_really_does_grant_these(api_client):
    """THE POSITIVE CONTROL FIRST. If the ceiling refused these anyway the rest of this file would
    pass for the wrong reason — the defect only exists where ceiling and full answer DISAGREE."""
    for path in (SWITCHED_OFF_API, HIDDEN_API, STILL_GRANTED_API):
        assert rs.api_allowed(path, "GET") is True, path
    c = sp.confinement_from_me(ME_SWITCHED_OFF)
    assert rs.api_allowed(SWITCHED_OFF_API, "GET", c["role_perms"], c["nav_hidden"]) is False
    assert rs.api_allowed(HIDDEN_API, "GET", c["role_perms"], c["nav_hidden"]) is False
    assert rs.api_allowed(STILL_GRANTED_API, "GET", c["role_perms"], c["nav_hidden"]) is True


def test_confinement_is_dereferenced_from_the_identity_payload():
    """The two facts come off `/me` — the same payload the live gate's sources are configured from.
    A payload that carries neither is NOT an empty confinement: it is no confinement at all."""
    c = sp.confinement_from_me(ME_SWITCHED_OFF)
    assert c["role_perms"] == ME_SWITCHED_OFF["permissions"]
    assert c["nav_hidden"] == tuple(ME_SWITCHED_OFF["tenant"]["vertical"]["nav_hidden"])
    for junk in (None, {}, "", [], {"user": {"id": "x"}}, {"permissions": "not-a-dict"}):
        assert sp.confinement_from_me(junk) is None, junk


def test_a_switched_off_screen_must_be_expected_to_refuse():
    """★ THE DEFECT, AS A FAILING ASSERTION ★ The 403 production really answered is the gate
    obeying the tenant's own switch, so it is OK — and a 200 would be a LEAK."""
    c = sp.confinement_from_me(ME_SWITCHED_OFF)
    for path in (SWITCHED_OFF_API, HIDDEN_API):
        assert sp.expectation(sp.REP, "GET", path, confinement=c) == sp.EXPECT_REFUSE, path
        probe = {"persona": sp.REP, "method": "GET", "path": path, "probe": sp.DIRECT_PROBE,
                 "expect": sp.expectation(sp.REP, "GET", path, confinement=c)}
        assert sp.verdict(probe, 403, '{"code":"not_your_access"}') == sp.OK
        assert sp.verdict(probe, 200, '{"rows":[1]}') == sp.LEAK


def test_a_screen_still_granted_keeps_its_no_lockout_standard():
    """★ NO LOCKOUT ★ is not weakened by this: a surface the switch left alone must still reach, and
    a 403 on it is still a finding."""
    c = sp.confinement_from_me(ME_SWITCHED_OFF)
    assert sp.expectation(sp.REP, "GET", STILL_GRANTED_API, confinement=c) == sp.EXPECT_REACH
    probe = {"persona": sp.REP, "method": "GET", "path": STILL_GRANTED_API,
             "probe": sp.DIRECT_PROBE, "question": sp.Q_CROSS_TENANT,
             "expect": sp.EXPECT_REACH}
    assert sp.verdict(probe, 403, "{}") == sp.LOCKED_OUT


def test_no_confinement_is_a_stated_gap_never_the_ceiling():
    """NOTHING DECLARED MEANS NOTHING IDENTIFIED (owner 2026-10-30). A rep whose confinement could
    not be read is reported as unmeasured WITH A REASON — never graded against the house ceiling,
    because a house default standing in for a tenant's own declaration is the banned pattern."""
    for path in (SWITCHED_OFF_API, STILL_GRANTED_API):
        e = sp.expectation(sp.REP, "GET", path, confinement=None)
        assert e == sp.EXPECT_NO_CONFINEMENT, (path, e)
        probe = {"persona": sp.REP, "method": "GET", "path": path, "expect": e}
        assert sp.verdict(probe, 200, '{"rows":[1]}') == sp.NOT_MEASURED
        assert sp.not_measured_why(probe) == sp.WHY_NO_CONFINEMENT
        assert sp.WHY_NO_CONFINEMENT in sp.WHY_REASONS


def test_the_stranger_and_the_admin_are_untouched():
    """The subtraction is a CONFINED EMPLOYEE's fact. Nothing about the other two personas moves."""
    assert sp.expectation(sp.ANON, "GET", STILL_GRANTED_API) == sp.EXPECT_REFUSE
    assert sp.expectation(sp.CROSS, "GET", STILL_GRANTED_API) == sp.EXPECT_NO_FOREIGN_ROWS


def test_the_plan_carries_each_account_its_own_confinement(api_client):
    """A plan built for two accounts in two tenants must grade each against ITS OWN declaration —
    one tenant's switch must never decide another tenant's expectation."""
    schema = api_client.app.openapi()
    a, b = "rep:A#1", "rep:B#1"
    conf = {a: sp.confinement_from_me(ME_SWITCHED_OFF), b: sp.confinement_from_me(
        {"permissions": {"pages": {}}, "tenant": {"vertical": {"nav_hidden": []}}})}
    plan = sp.plan_for_module(schema, "commcalc", personas=(a, b),
                              base_url="https://api.metricspro.tech",
                              confinements=conf)
    def expect_for(label, path):
        return [p["expect"] for p in plan
                if p["persona"] == label and p["path"] == path and p["probe"] == sp.DIRECT_PROBE]

    def rows_for(label, path):
        return [p for p in plan if p["persona"] == label and p["path"] == path]

    # ★ The tenant that switched this screen OFF is still PROBED — its expectation comes from the
    # path PATTERN, which `{period}` does not change (§CORE-114's no-lockout half).
    assert expect_for(a, SWITCHED_OFF_API) == [sp.EXPECT_REFUSE]
    # ★ The tenant that still GRANTS it asks "may I reach my own surface", which is a question about
    # the RESOURCE `{period}` names — and the probe never resolved one, so it is a STATED GAP rather
    # than a graded answer (§CORE-114). The two accounts still differ, which is this test's subject;
    # they now differ as refuse-and-probed vs cannot-be-asked, and the difference is still the
    # tenant's own declaration. Asserting `reach` here would assert the very defect §CORE-114 fixed.
    assert expect_for(b, SWITCHED_OFF_API) == []
    gap = rows_for(b, SWITCHED_OFF_API)
    assert gap and all(g["probe"] == sp.UNPROBED for g in gap)
    assert all(g["why"] == sp.WHY_UNRESOLVED_PATH_PARAM for g in gap)
    # … while on a path with NOTHING unfilled the same two confinements are still graded, and still
    # graded differently — so the gap above is the parameter's doing and not a confinement the probe
    # stopped reading. (`STILL_GRANTED_API` is deliberately not used here: the route table serves it
    # only as `/rep-tier-targets/{period}`, so the bare spelling names no operation at all.)
    assert expect_for(b, HIDDEN_API) == [sp.EXPECT_REACH]
    assert expect_for(a, HIDDEN_API) == [sp.EXPECT_REFUSE]
    assert json.dumps(plan)  # the plan stays serialisable: no credential, no client, no object
