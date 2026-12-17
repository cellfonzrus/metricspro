"""§CORE-100 — "I just added this; what does it still need?", answered per ITEM and for every tenant.

THE DEFECT BEING PINNED (owner 2026-12-17), verbatim: *"all new addtions should have a work flow
assigned to … where ever we have any new item to be introduced the next logical step should be wired
into it and a flow chart shown to tell the user what steps are required to complete the set up of
that feature or kpi or import or employee or store etc"*.

DB-FREE. The registry is pure: the caller reads the rows and hands the facts in, so every assertion
here is about the DECISION, never about a database being reachable.

THE TWO THINGS THAT MUST NOT DRIFT, and which each have a test below:
  · a step the platform CANNOT CHECK must read as open, never as done — "could not tell" and
    "nothing there" must not both render as finished, and of the two only the second is good news;
  · a kind whose setup a guided flow already walks declares NO steps of its own, so the chart shown
    after adding and the flow the person is then walked through cannot disagree.
"""
import pytest

from app.modules.core import guided_workflow as gw
from app.modules.core import item_setup_flow as isf
from app.modules.core import workflow_index as wi


# ── the registry itself ──────────────────────────────────────────────────────────────────────────
def test_every_kind_can_be_found_by_its_own_key_and_nothing_else_can():
    assert isf.kinds(), "a registry with no kinds answers nothing for anybody"
    for k in isf.kinds():
        assert isf.kind(k)["key"] == k
    # An unknown key is an unknown key — never the first entry, which is how a stale link would
    # confidently show somebody another kind's steps.
    for bogus in ("", "   ", "stores", "Store", "kpi", "../store"):
        assert isf.kind(bogus) is None


def test_the_owners_own_examples_are_all_registered():
    """He named kpi, import, employee and store. All four, or this did not answer the ask."""
    for want in ("kpi_metric", "email_import", "employee", "store"):
        assert want in isf.kinds(), f"{want} is not registered"


def test_a_kind_with_a_guided_flow_declares_no_steps_of_its_own():
    """The dedupe rule, as a test. Two step lists for employee setup is the sibling derivation the
    index rules forbid, and the drift would land on the navigation."""
    for key in isf.kinds():
        k = isf.kind(key)
        if not k.get("workflow"):
            continue
        assert not k.get("steps"), f"{key} names a workflow AND declares its own steps"
        flow = wi.workflow(k["workflow"])
        assert flow, f"{key} names workflow {k['workflow']!r}, which the index does not have"
        # Read, not copied: the keys and titles must BE the flow's.
        assert [s["key"] for s in isf.steps_of(key)] == [s["key"] for s in flow["steps"]]
        assert [s["title"] for s in isf.steps_of(key)] == [s["title"] for s in flow["steps"]]


def test_every_probe_names_a_registered_relation_and_a_known_shape():
    for key in isf.kinds():
        for s in isf.steps_of(key):
            p = s.get("probe")
            if p is None:
                continue
            assert p["type"] in isf.PROBE_TYPES
            if p["type"] == isf.RELATED:
                assert (p["schema"], p["table"]) in isf.PROBE_RELATIONS


def test_a_kind_with_no_row_of_its_own_declares_no_own_field_step():
    """A market is a value written on stores, not a row. Asking its own row for a field would read
    nothing and answer "not done" forever, which is a nag nobody can close."""
    for key in isf.kinds():
        if isf.kind(key).get("table"):
            continue
        for s in isf.steps_of(key):
            p = s.get("probe") or {}
            assert p.get("type") != isf.OWN_FIELD, f"{key} has no row but asks one for {s['key']}"


def test_every_step_says_what_is_missing_in_words_a_person_can_act_on():
    for key in isf.kinds():
        for s in isf.steps_of(key):
            assert s["missing"].strip(), f"{key}/{s['key']} says nothing when it is not done"
            assert s["why"].strip(), f"{key}/{s['key']} never says why it matters"


# ── the answer for one item ───────────────────────────────────────────────────────────────────────
def test_an_unchecked_step_is_open_and_never_done():
    """THE class this package exists to abolish: a plausible-looking "finished"."""
    # `measure` on a KPI is declared unprobed on purpose — which column measures a metric lives in
    # whichever feed carries it, so one relation cannot answer it.
    p = isf.plan("kpi_metric", item_id="k1", item={"payout_config_col": "kpi_x_target"})
    rows = {r["key"]: r for r in p["steps"]}
    assert rows["measure"]["status"] == gw.NEEDS_INPUT
    assert rows["measure"]["probed"] is False
    assert rows["measure"]["needs_input"], "an open step with nothing named is the dead end itself"
    # The probed one, by contrast, is answered from the row it was handed.
    assert rows["target"]["status"] == gw.DONE
    assert p["complete"] is False, "one unchecked required step means not complete"


def test_a_count_that_could_not_be_taken_is_not_a_zero_and_not_a_done():
    """`None` is "could not tell". It must read exactly like "nothing there" in STATUS but never
    like "finished" — a read that failed must not retire a setup step."""
    unknown = isf.plan("carrier", item_id="c1", item={"id": "c1"},
                       counts={"categories": None, "kpis": None, "plan": None, "source": None})
    for r in unknown["steps"]:
        assert r["status"] == gw.NEEDS_INPUT
    assert unknown["complete"] is False


def test_a_zero_target_is_a_target_nobody_set():
    """`nonzero`, and why it exists: 0.00 reads as a value and is the absence of one. A store with
    no target silently gets a zero gap on every report that offers one."""
    none_set = isf.plan("store", item_id="S1",
                        item={"store_code": "S1", "market": "NYC", "monthly_target": 0},
                        counts={"door": 1, "people": 1})
    rows = {r["key"]: r for r in none_set["steps"]}
    assert rows["target"]["status"] == gw.NEEDS_INPUT
    # ... and it is OPTIONAL, so the required work can still be complete.
    assert none_set["complete"] is True
    assert none_set["required_done"] == none_set["required_total"]
    set_to_something = isf.plan("store", item_id="S1",
                                item={"store_code": "S1", "market": "NYC", "monthly_target": "1500"},
                                counts={"door": 1, "people": 1})
    assert {r["key"]: r["status"] for r in set_to_something["steps"]}["target"] == gw.DONE


def test_the_resume_step_is_the_first_open_one_in_declared_order():
    p = isf.plan("store", item_id="S1", item={"store_code": "S1", "market": "", "monthly_target": 0},
                 counts={"door": 0, "people": 0})
    assert p["resume"] == "market"
    p2 = isf.plan("store", item_id="S1", item={"store_code": "S1", "market": "NYC",
                                              "monthly_target": 0},
                  counts={"door": 0, "people": 0})
    assert p2["resume"] == "door"


def test_an_unknown_kind_paints_nothing_rather_than_an_empty_chart():
    """An empty chart reads as "fully set up". None is the only honest answer."""
    assert isf.plan("not_a_kind", item_id="x") is None
    assert isf.plan("", item_id="x") is None


def test_a_workflow_backed_kind_opens_its_board_on_the_item_just_created():
    """The owner's November complaint, answered at the other end: dropped INTO the flow, not left to
    find it."""
    href = isf.board_href("employee", "E42")
    assert href.startswith(wi.workflow("employee_setup")["board"])
    assert "E42" in href
    # A kind with no flow offers no board, rather than a link to nowhere.
    assert isf.board_href("store", "S1") == ""
    # And no item means the board itself, never a link ending in "=".
    assert isf.board_href("employee", "") == wi.workflow("employee_setup")["board"]
    assert not isf.board_href("employee", "").endswith("=")


# ── what the caller is told to read ───────────────────────────────────────────────────────────────
def test_the_read_spec_asks_for_the_columns_the_steps_need_and_no_others():
    """A select of everything is how a pay rate reaches a screen that may not show one."""
    spec = isf.own_row_spec("store")
    assert spec["schema"] == "storeops" and spec["table"] == "stores"
    assert spec["id_field"] == "store_code"
    assert set(spec["fields"]) == {"store_code", "market", "monthly_target"}
    assert isf.own_row_spec("market") is None, "a kind with no row has nothing to read"


def test_every_relation_the_caller_will_read_is_declared_by_the_registry():
    """The request may choose a kind and an id. It may never choose a table."""
    for key in isf.kinds():
        for rel in isf.relations(key):
            assert rel in isf.PROBE_RELATIONS, f"{key} would read {rel}, which is not whitelisted"


def test_a_link_value_that_cannot_be_known_is_empty_and_so_is_never_counted():
    """`.eq(column, '')` counts another item's rows, or everybody's. An empty link must stop the
    count, not widen it."""
    spec = [c for c in isf.count_specs("store") if c["step"] == "door"][0]
    assert isf.link_value_for("store", spec, item={"store_code": ""}, item_id="S1") == ""
    assert isf.link_value_for("store", spec, item={"store_code": "S1"}, item_id="S1") == "S1"
    # A kind with no row of its own: the item id IS the value.
    mspec = isf.count_specs("market")[0]
    assert isf.link_value_for("market", mspec, item=None, item_id="NYC") == "NYC"


# ── every tenant, which is the 2026-10-30 rule ────────────────────────────────────────────────────
def test_the_chart_is_answered_for_a_tenant_that_has_declared_nothing():
    """No tenant's vocabulary lives in the registry, so a brand-new company gets the same chart with
    every step open — rather than no chart, which is what a declaration-driven answer would give."""
    for key in isf.kinds():
        p = isf.plan(key, item_id="x", item={}, counts={})
        assert p is not None, f"{key} answers nothing for a tenant with no declarations"
        assert p["steps"], f"{key} answers with no steps"
        assert p["complete"] is False
        assert p["resume"], f"{key} offers nowhere to start"


def test_no_tenant_or_carrier_word_appears_in_anything_a_person_reads():
    """RULE TWO, as a test: these strings reach the screen, and a tenant's own words are read at run
    time, never written here."""
    forbidden = ("boost", "luxelink", "vzone", "cellfonz", "verizon", "metro", "cricket",
                 "total wireless", "epay", "vidapay")
    blob = []
    for key in isf.kinds():
        k = isf.kind(key)
        blob += [k["title"], k["subject"]]
        for s in isf.steps_of(key):
            blob += [s["title"], s["why"], s["missing"]]
    text = " ".join(blob).lower()
    for word in forbidden:
        assert word not in text, f"a tenant or carrier word reached the copy: {word!r}"


def test_a_screen_asks_which_kinds_it_adds_rather_than_hard_coding_one():
    assert "store" in isf.kinds_added_at("/storeops/admin")
    assert "employee" in isf.kinds_added_at("/storeops/admin")
    assert isf.kinds_added_at("/not/a/screen") == ()


# ── the house vocabulary is not re-spelled ────────────────────────────────────────────────────────
def test_every_status_this_module_can_produce_is_one_of_the_houses_five():
    """§CORE-51 owns the status words and `harness_guided_workflow` §L fails the build on a fourth
    copy of them. This module must therefore produce them, never name them."""
    seen = set()
    for key in isf.kinds():
        for r in isf.plan(key, item_id="x", item={}, counts={})["steps"]:
            seen.add(r["status"])
            assert r["label"] == gw.LABELS[r["status"]]
    assert seen <= set(gw.STATUSES)


def test_a_required_step_can_never_be_reported_as_skipped():
    """`guided_workflow._check` refuses it, and a kind that tried would fail loudly here rather than
    rendering a required step as "not needed here"."""
    with pytest.raises(ValueError):
        gw.rail(isf.steps_of("store"),
                {s["key"]: gw.verdict(skipped=True) for s in isf.steps_of("store")})
