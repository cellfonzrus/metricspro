"""Unit tests for the "getting a report emailed in" flow (§COMMCALC-07.8).

THE CROSS-TENANT RULE IS THE POINT OF HALF OF THIS FILE (owner 2026-10-30). The flow judges a
report's columns against the organisation's OWN declared categories, and there is no house list
behind that argument: a caller that has not asked the org cannot reach a verdict, and one tenant's
category words must never decide another tenant's report. Both are asserted here against two
tenants with deliberately different vocabularies.

The DB-free proof harness is `backend/harness_email_feed_flow.py`; these are the same rules in the
test runner, plus the per-tenant pairs.
"""
import pytest

from app.modules.commcalc import email_feed_flow as ff
from app.modules.commcalc import pos_report_feed as feed
from app.modules.core import guided_workflow as gw
from app.modules.core import workflow_index as wi

READER = {"resolve": feed.resolve_metric_columns, "measure_for": feed._measure_for,
          "match": feed.match_metric}

# TWO TENANTS, TWO VOCABULARIES. Neither is a real tenant's words — a tenant's own column names in a
# test file is the hard-coding RULE TWO forbids, and what is proved here is a mechanism.
ORG_A_CATS = [{"key": "margin", "label": "Margin", "value_kind": "amount"},
              {"key": "parcels", "label": "Parcels", "value_kind": "count"}]
ORG_B_CATS = [{"key": "takings", "label": "Takings", "value_kind": "amount"},
              {"key": "signups", "label": "Signups", "value_kind": "count"}]

A_HEADER = ["Worker", "Day", "Margin", "Parcels"]
B_HEADER = ["Worker", "Day", "Takings", "Signups"]


def _facts(header, columns, *, rows=42, days=1):
    return {
        "report_key": "worker_kpi", "report_label": "Employee KPI",
        "mailbox": {"probe": "connected", "host": "imap.example.test",
                    "account": "ops@example.test", "enabled": True,
                    "last_status": "3 attachments", "last_ok": True},
        "source": {"id": "SRC", "label": "Back office", "processor": "pos_report",
                   "report_keys": ["worker_kpi"]},
        "rules": [{"pattern": "*kpi*", "upload_type": "worker_kpi", "auto": True}],
        "calibration": {"column_bindings": {"employee": "Worker", "business_date": "Day"},
                        "metric_columns": columns},
        "header": header,
        "arrival": {"rows": rows, "last_date": "2026-12-02", "last_seen_days": days},
    }


A_COLS = [{"column": "Margin", "measure": "amount"}, {"column": "Parcels", "measure": "units"}]
B_COLS = [{"column": "Takings", "measure": "amount"}, {"column": "Signups", "measure": "units"}]


def status(v):
    return gw.status_of(v)


# ── the shape ────────────────────────────────────────────────────────────────────────────────────
def test_the_flow_declares_seven_steps_in_one_order():
    assert [s["key"] for s in ff.shape()] == list(ff.STEP_ORDER)
    assert len(ff.STEP_ORDER) == 7


def test_shape_answers_without_any_declaration_so_the_way_out_is_never_removed():
    # §CORE-54's rule: navigation is the product's structure, so a tenant that has declared nothing
    # still gets Back and Next.
    assert ff.shape.__code__.co_argcount == 0
    assert len(ff.shape()) == 7


def test_the_one_workflow_index_carries_this_flow_and_places_every_step():
    assert "email_feed_setup" in wi.keys()
    for i, key in enumerate(ff.STEP_ORDER, start=1):
        at = wi.locate("email_feed_setup", key)
        assert at is not None, key
        assert at["position"] == i
    assert wi.locate("email_feed_setup", ff.STEP_ORDER[0])["back"]["is_board"] is True
    assert wi.locate("email_feed_setup", ff.STEP_ORDER[-1])["next"]["is_board"] is True


def test_the_optional_last_step_is_declared_optional():
    assert ff.shape()[-1]["required"] is False


# ── the tenant's vocabulary is a required argument ───────────────────────────────────────────────
@pytest.mark.parametrize("declared", [None, {}, {"metric_authority": "feed"}])
def test_a_caller_that_has_not_asked_the_org_for_its_categories_cannot_reach_a_verdict(declared):
    with pytest.raises(ValueError) as e:
        ff.steps(declared)
    assert "categories" in str(e.value)


def test_a_tenant_that_declared_nothing_is_told_so_rather_than_measured_against_other_words():
    v = ff.verdicts({"categories": []}, _facts(A_HEADER, A_COLS), **READER)
    assert status(v["categories"]) == "needs_input"
    assert any("declared any measured categories" in s for s in v["categories"]["needs_input"])


# ── the reader's own rules ───────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("missing", ["resolve", "measure_for", "match"])
def test_the_readers_own_rules_are_required_so_no_second_copy_can_exist(missing):
    args = dict(READER, **{missing: None})
    with pytest.raises(ValueError) as e:
        ff.verdicts({"categories": ORG_A_CATS}, _facts(A_HEADER, A_COLS), **args)
    assert "second copy" in str(e.value)


# ── each tenant's own shape produces its own answer ──────────────────────────────────────────────
@pytest.mark.parametrize("cats,header,cols", [(ORG_A_CATS, A_HEADER, A_COLS),
                                              (ORG_B_CATS, B_HEADER, B_COLS)])
def test_every_tenant_shape_reaches_a_finished_setup_against_its_own_declarations(cats, header,
                                                                                  cols):
    out = ff.describe({"categories": cats, "metric_authority": "feed"},
                      _facts(header, cols), **READER)
    assert out["status"] == "done"
    assert out["progress"]["done"] == 7


@pytest.mark.parametrize("cats,header,cols,other_cols", [
    (ORG_A_CATS, A_HEADER, A_COLS, B_COLS),
    (ORG_B_CATS, B_HEADER, B_COLS, A_COLS),
])
def test_one_tenants_column_vocabulary_cannot_read_anothers_report(cats, header, cols, other_cols):
    """The 2026-10-30 class in the place this flow could hide it: a report judged against the wrong
    tenant's words reads as 'nothing identified' while looking configured."""
    mine = ff.verdicts({"categories": cats}, _facts(header, cols), **READER)["columns"]
    assert status(mine) == "done"
    theirs = ff.verdicts({"categories": cats}, _facts(header, other_cols), **READER)["columns"]
    assert status(theirs) == "needs_input"
    # and it says WHY, naming the columns, rather than rendering an empty success
    assert theirs["detail"]["problems"], theirs


def test_a_column_matching_no_declared_category_is_reported_not_counted():
    v = ff.verdicts({"categories": ORG_A_CATS},
                    _facts(A_HEADER + ["Mystery"], A_COLS + [{"column": "Mystery",
                                                              "measure": "amount"}]),
                    **READER)["columns"]
    assert status(v) == "needs_input"
    assert "Mystery" in v["detail"]["unmapped"]


def test_a_column_that_does_not_say_money_or_count_is_not_read():
    v = ff.verdicts({"categories": ORG_A_CATS},
                    _facts(A_HEADER, [{"column": "Margin"}]), **READER)["columns"]
    assert status(v) == "needs_input"
    assert "Margin" in v["detail"]["measureless"]


@pytest.mark.parametrize("bindings", [{"employee": "Worker"}, {"business_date": "Day"}, {}])
def test_a_wide_report_cannot_be_read_without_the_day_and_the_person(bindings):
    facts = _facts(A_HEADER, A_COLS)
    facts["calibration"]["column_bindings"] = bindings
    v = ff.verdicts({"categories": ORG_A_CATS}, facts, **READER)["columns"]
    assert status(v) == "needs_input"


def test_with_no_sample_file_that_is_reported_rather_than_treated_as_agreement():
    facts = _facts(A_HEADER, A_COLS)
    facts["header"] = None
    v = ff.verdicts({"categories": ORG_A_CATS}, facts, **READER)["columns"]
    assert v["detail"]["header_seen"] is False
    assert status(v) == "done"


# ── the two states a green tick must never hide ──────────────────────────────────────────────────
def test_nothing_landed_is_not_a_finished_step():
    facts = _facts(A_HEADER, A_COLS)
    facts["arrival"] = {"rows": 0}
    v = ff.verdicts({"categories": ORG_A_CATS}, facts, **READER)
    assert status(v["arrival"]) == "needs_input"


def test_a_feed_that_stopped_is_not_a_finished_step_either():
    facts = _facts(A_HEADER, A_COLS, rows=900, days=ff.FRESH_DAYS + 20)
    v = ff.verdicts({"categories": ORG_A_CATS}, facts, **READER)
    assert status(v["arrival"]) == "needs_input"
    assert any("days old" in s for s in v["arrival"]["needs_input"])


@pytest.mark.parametrize("days,want", [(ff.FRESH_DAYS, "done"), (ff.FRESH_DAYS + 1, "needs_input")])
def test_the_freshness_boundary_is_inclusive_and_pinned(days, want):
    facts = _facts(A_HEADER, A_COLS, days=days)
    assert status(ff.verdicts({"categories": ORG_A_CATS}, facts, **READER)["arrival"]) == want


def test_a_mailbox_saved_but_switched_off_is_not_connected():
    facts = _facts(A_HEADER, A_COLS)
    facts["mailbox"] = dict(facts["mailbox"], enabled=False)
    v = ff.verdicts({"categories": ORG_A_CATS}, facts, **READER)
    assert status(v["mailbox"]) == "needs_input"


def test_a_failing_fetch_repeats_the_sweeps_own_sentence():
    facts = _facts(A_HEADER, A_COLS)
    facts["mailbox"] = dict(facts["mailbox"], last_ok=False,
                            last_status="login rejected: app password required")
    v = ff.verdicts({"categories": ORG_A_CATS}, facts, **READER)
    assert any("app password required" in s for s in v["mailbox"]["needs_input"])


def test_a_source_that_does_not_declare_this_report_is_not_finished():
    facts = _facts(A_HEADER, A_COLS)
    facts["source"] = dict(facts["source"], report_keys=["something_else"])
    v = ff.verdicts({"categories": ORG_A_CATS}, facts, **READER)
    assert status(v["source"]) == "needs_input"
    assert any("something_else" in s for s in v["source"]["needs_input"])


def test_no_filename_rule_means_the_attachment_is_never_routed():
    facts = _facts(A_HEADER, A_COLS)
    facts["rules"] = []
    v = ff.verdicts({"categories": ORG_A_CATS}, facts, **READER)
    assert status(v["rule"]) == "needs_input"


# ── the optional step ────────────────────────────────────────────────────────────────────────────
def test_keeping_the_reps_declarations_is_skipped_not_nagged():
    v = ff.verdicts({"categories": ORG_A_CATS, "metric_authority": "declaration"},
                    _facts(A_HEADER, A_COLS), **READER)
    assert status(v["authority"]) == "skipped"
    assert gw.is_finished(ff.steps({"categories": ORG_A_CATS}), v)


def test_before_anything_lands_the_optional_step_is_simply_not_started():
    facts = _facts(A_HEADER, A_COLS)
    facts["arrival"] = {"rows": 0}
    v = ff.verdicts({"categories": ORG_A_CATS}, facts, **READER)
    assert status(v["authority"]) == "not_started"


def test_an_untouched_flow_resumes_at_the_first_step_not_the_first_failing_one():
    out = ff.describe({"categories": ORG_A_CATS}, {"report_key": "worker_kpi"}, **READER)
    assert out["resume"] == ff.STEP_ORDER[0]
