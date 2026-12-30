"""§CORE-113 — an unresolved path parameter is a question nobody asked.

Access probe run 365 (2026-12-30, module `chat`). `security_probe` sent every path exactly as the
route table writes it, so `GET /api/v1/chat/channels/{channel_id}/members` went out with the literal
braces and production refused a channel named `{channel_id}` — correctly. Read one way that was 12
false `locked_out` findings; read the other way it was a false PASS on the cross-tenant boundary.

DB-free and network-free, like the probe's pure half.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import security_probe as sp  # noqa: E402

PARAM_REACH = "/api/v1/storeops/timeclock/{punch_id}"
PARAM_REFUSE = "/api/v1/storeops/payroll/drilldown/{employee_id}"
PLAIN = "/api/v1/storeops/timeclock"
SCHEMA = {"paths": {PARAM_REACH: {"get": {}}, PARAM_REFUSE: {"get": {}}, PLAIN: {"get": {}}}}
PROD = "https://api.metricspro.tech"
NOTHING_SUBTRACTED = sp.confinement_from_me({"permissions": {"pages": {}},
                                             "tenant": {"vertical": {"nav_hidden": []}}})


def test_the_one_home_names_every_unfilled_parameter():
    assert sp.unresolved_path_params(PARAM_REACH) == ("punch_id",)
    assert sp.unresolved_path_params(
        "/api/v1/chat/channels/{channel_id}/messages/{message_id}") == ("channel_id", "message_id")


def test_a_path_with_nothing_unfilled_never_raises():
    assert sp.unresolved_path_params(PLAIN) == ()
    assert sp.unresolved_path_params("") == ()
    assert sp.unresolved_path_params(None) == ()


def test_a_resource_judged_expectation_cannot_be_asked_of_a_placeholder():
    assert sp.why_unresolved(sp.EXPECT_REACH, PARAM_REACH) == sp.WHY_UNRESOLVED_PATH_PARAM
    # The half that matters more: "did another tenant's rows come back" graded a 403 as a PASS.
    assert sp.why_unresolved(sp.EXPECT_NO_FOREIGN_ROWS, PARAM_REACH) == sp.WHY_UNRESOLVED_PATH_PARAM


def test_a_pattern_derived_expectation_keeps_its_reach():
    # ★ NO LOCKOUT OF THE CONTROL ITSELF ★ measured live 2026-12-30: a stranger gets a byte-identical
    # 401 for the placeholder, a real id and nonsense alike, because the middleware refuses first.
    assert sp.why_unresolved(sp.EXPECT_REFUSE, PARAM_REFUSE) == ""
    assert sp.why_unresolved(sp.EXPECT_PUBLIC, PARAM_REFUSE) == ""
    assert sp.why_unresolved(sp.EXPECT_REACH, PLAIN) == ""


def test_the_reason_is_in_the_one_declared_set():
    assert sp.WHY_UNRESOLVED_PATH_PARAM in sp.WHY_REASONS


def _rows(plan, persona, path):
    return [r for r in plan if r["persona"] == persona and r["path"] == path]


def test_the_planner_states_the_gap_and_sends_nothing():
    plan = sp.plan_for_module(SCHEMA, "storeops", personas=(sp.ANON, sp.REP, sp.CROSS),
                              base_url=PROD, confinements={sp.REP: NOTHING_SUBTRACTED})
    for persona in (sp.REP, sp.CROSS):
        rows = _rows(plan, persona, PARAM_REACH)
        assert rows
        assert all(r["probe"] == sp.UNPROBED for r in rows)
        assert all(r.get("why") == sp.WHY_UNRESOLVED_PATH_PARAM for r in rows)


def test_the_probe_was_not_narrowed_to_make_its_report_clean():
    plan = sp.plan_for_module(SCHEMA, "storeops", personas=(sp.ANON, sp.REP, sp.CROSS),
                              base_url=PROD, confinements={sp.REP: NOTHING_SUBTRACTED})
    kept = _rows(plan, sp.ANON, PARAM_REACH) + _rows(plan, sp.ANON, PARAM_REFUSE) \
        + _rows(plan, sp.REP, PARAM_REFUSE) + _rows(plan, sp.REP, PLAIN)
    assert kept
    assert all(r["probe"] == sp.DIRECT_PROBE for r in kept)
