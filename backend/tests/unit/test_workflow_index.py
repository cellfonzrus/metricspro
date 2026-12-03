"""§CORE-54 — "which workflow is this screen a step of, and what is the step either side of it".

DB-FREE, and tenant-independent BY CONSTRUCTION, which is the point being pinned. A step's identity,
its order and the screen it is done on are the PRODUCT's structure, not a tenant's vocabulary, so
this index answers for every tenant without being handed any declarations. If it needed them, a
tenant that has not declared its roles yet would get no Back and no Next — the exact dead end the
owner reported.

THE DEFECT BEING PINNED (owner 2026-11-28), verbatim: *"when you leave one step to go the next it
does not let you go anywhere and yth euser has to search what next, the whole idea of the work flow
is lost"*.
"""
import pytest

from app.modules.core import workflow_index as wi

EMP = "employee_setup"
SCH = "schedule_week"
PAY = "payroll_run"
#: §COMMCALC-07.8 (2026-12-03) — the fourth flow, and the first one outside `storeops`. It is named
#: here rather than derived from the index, so a flow that stops being indexed is a failure instead
#: of a silently shorter set.
FEED = "email_feed_setup"


# ── the index names every workflow, once ─────────────────────────────────────────────────────────
def test_the_catalog_holds_every_workflow_and_each_has_a_board_and_steps():
    cat = wi.catalog()
    assert {w["key"] for w in cat} == {EMP, SCH, PAY, FEED}
    for w in cat:
        assert w["title"] and w["board"].startswith("/"), w["key"]
        assert w["steps"], w["key"]
        for s in w["steps"]:
            assert s["key"] and s["title"] and s["screen"].startswith("/"), (w["key"], s)


def test_the_catalog_needs_no_tenant_declarations():
    """THE RULE THIS PINS: navigation is the product's shape. A tenant that has declared nothing
    still gets Back and Next, because an absent declaration must never remove the way out."""
    assert wi.catalog() == wi.catalog()  # callable twice, no arguments, same answer


def test_every_workflow_reads_its_own_flows_declared_steps_not_a_copy():
    """The order here is the flow module's own `shape()`. Asserted by identity of the KEYS, so a
    step renamed or reordered in the flow and not here is a failure, not a silent disagreement."""
    from app.modules.commcalc import email_feed_flow as feed
    from app.modules.storeops import (employee_setup_flow as emp, payroll_run_flow as pay,
                                      schedule_week_flow as sch)
    want = {EMP: emp, SCH: sch, PAY: pay, FEED: feed}
    for w in wi.catalog():
        declared = tuple(s["key"] for s in want[w["key"]].shape())
        assert tuple(s["key"] for s in w["steps"]) == declared, w["key"]


# ── locating one step, which is the whole answer a screen needs ──────────────────────────────────
def test_the_first_step_offers_the_board_as_its_way_back_and_the_second_step_as_next():
    cat = {w["key"]: w for w in wi.catalog()}
    first, second = (s["key"] for s in cat[SCH]["steps"][:2])
    got = wi.locate(SCH, first)
    assert got["back"]["href"] == cat[SCH]["board"]
    assert got["back"]["is_board"] is True
    assert got["next"]["step"] == second
    assert got["position"] == 1 and got["total"] == len(cat[SCH]["steps"])


def test_a_middle_step_offers_the_step_before_it_and_the_step_after_it():
    cat = {w["key"]: w for w in wi.catalog()}
    keys = [s["key"] for s in cat[PAY]["steps"]]
    got = wi.locate(PAY, keys[2])
    assert (got["back"]["step"], got["next"]["step"]) == (keys[1], keys[3])
    assert got["back"]["is_board"] is False


def test_the_last_step_has_no_next_step_and_is_sent_to_the_board_instead():
    """A flow has to END somewhere. Offering a next step that does not exist would be the dead end
    wearing the opposite hat, so the last step's forward link is the workflow itself."""
    cat = {w["key"]: w for w in wi.catalog()}
    keys = [s["key"] for s in cat[EMP]["steps"]]
    got = wi.locate(EMP, keys[-1])
    assert got["next"]["is_board"] is True
    assert got["next"]["href"] == cat[EMP]["board"]
    assert got["back"]["step"] == keys[-2]


def test_every_step_of_every_workflow_can_be_located_and_names_its_workflow():
    for w in wi.catalog():
        for i, s in enumerate(w["steps"], start=1):
            got = wi.locate(w["key"], s["key"])
            assert got["workflow"] == w["key"]
            assert got["workflow_title"] == w["title"]
            assert got["step_title"] == s["title"]
            assert got["href"] == s["screen"]
            assert got["position"] == i


def test_the_board_link_is_always_offered_separately_from_back():
    """Back may be the previous STEP, so "out of this workflow" has to be its own link, or somebody
    three steps in has no way to the board except the browser's history."""
    cat = {w["key"]: w for w in wi.catalog()}
    for w in cat.values():
        for s in w["steps"]:
            got = wi.locate(w["key"], s["key"])
            assert got["board"] == w["board"]
            assert got["board_title"] == w["title"]


# ── nothing is invented ──────────────────────────────────────────────────────────────────────────
def test_an_unknown_workflow_or_step_locates_to_nothing_rather_than_guessing():
    assert wi.locate("not_a_workflow", "punches") is None
    assert wi.locate(PAY, "not_a_step") is None
    assert wi.locate("", "") is None
    assert wi.locate(None, None) is None


def test_a_screen_shared_by_two_steps_keeps_two_identities():
    """`/storeops/setup/employees` is a step of employee setup AND a step of the payroll run, and
    twice over within employee setup. Which step you are on cannot be derived from the path, which
    is why the workflow passes it — pinned so nobody "simplifies" this to a path lookup."""
    by_screen = {}
    for w in wi.catalog():
        for s in w["steps"]:
            by_screen.setdefault(s["screen"], []).append((w["key"], s["key"]))
    shared = {k: v for k, v in by_screen.items() if len(v) > 1}
    assert shared, "a shared screen is the whole reason the step is named in the link"
    for screen, owners in shared.items():
        assert len({o for o in owners}) == len(owners), screen


def test_step_keys_are_unique_within_a_workflow():
    for w in wi.catalog():
        keys = [s["key"] for s in w["steps"]]
        assert len(keys) == len(set(keys)), w["key"]


def test_a_workflows_board_is_not_also_one_of_its_steps_screens():
    """A step whose screen is the board would loop a person back to where they already are."""
    for w in wi.catalog():
        assert w["board"] not in {s["screen"] for s in w["steps"]}, w["key"]


# ── the link a board hands out ───────────────────────────────────────────────────────────────────
def test_step_href_carries_the_workflow_and_the_step_so_the_screen_can_say_where_it_is():
    cat = {w["key"]: w for w in wi.catalog()}
    s = cat[SCH]["steps"][0]
    href = wi.step_href(SCH, s["key"])
    assert href.startswith(s["screen"] + "?")
    assert f"{wi.PARAM_WORKFLOW}={SCH}" in href and f"{wi.PARAM_STEP}={s['key']}" in href


def test_step_href_keeps_a_screens_own_query_string():
    """A step screen may already take parameters; appending must not replace them."""
    href = wi.step_href_for("/storeops/schedule?week=2026-11-23", SCH, "shifts")
    assert href.startswith("/storeops/schedule?week=2026-11-23&")
    assert f"{wi.PARAM_WORKFLOW}={SCH}" in href


def test_step_href_refuses_an_unknown_step():
    with pytest.raises(ValueError):
        wi.step_href(SCH, "not_a_step")


# ── a step never names ONE transport as the requirement (§COMMCALC-07.8b, owner 2026-12-03) ───────
#: THE DEFECT, verbatim: *"i dont have the app password how else can we get this pdf from the email
#: imported in the app"*. The first step's own words said the setup needed "its app password", so a
#: tenant whose mailbox cannot mint one read the flow as closed. It never was: the platform has
#: THREE doors a report's file can come through (the mail sweep, the FTP sweep, and the file door
#: `/commcalc/pos-report/upload`, which lands through the SAME ingest), and only the first needs a
#: credential at all. A step that names one transport as THE requirement is the class — the copy
#: must say what the step ACHIEVES and leave the door open.
_CREDENTIAL_WORDS = ("app password", "app-password")


def test_no_step_in_any_workflow_names_a_credential_as_the_requirement():
    """Not the feed flow alone: any step whose words demand one credential closes the same door."""
    offenders = []
    for w in wi.catalog():
        for s in (w.get("steps") or []):
            said = ((s.get("title") or "") + " " + (s.get("why") or "")).casefold()
            for bad in _CREDENTIAL_WORDS:
                if bad in said:
                    offenders.append("%s/%s" % (w.get("key"), s.get("key")))
    assert offenders == [], (
        "these steps name a credential as the requirement, which reads as 'no password, no feed': %s"
        % ", ".join(offenders))


def test_the_feed_flows_first_step_offers_a_door_that_needs_no_credential():
    steps = (wi.workflow(FEED) or {}).get("steps") or []
    assert steps, "the feed flow is not indexed"
    said = ((steps[0].get("title") or "") + " " + (steps[0].get("why") or "")).casefold()
    assert "upload" in said, (
        "the first step must name the file door, so a tenant that cannot sign a mailbox in still has "
        "a way to land the report: %r" % said)
