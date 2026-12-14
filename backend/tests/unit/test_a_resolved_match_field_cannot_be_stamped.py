"""UNIT — a match field the ENGINE resolves cannot be stamped on a simulated line (§COMMCALC-124).

★ THE CLASS. A plan rule can match on a field that is not a column of a sale line: `accessory`,
`activation_bucket` and `box_class` are all STAMPED BY preview() onto every row from the org's own
declaration, so preview OVERWRITES whatever a synthetic line carried. Writing one onto a minted line
therefore does nothing at all, and the rule matches no line.

The SET of such fields had no home: `build_levers`, `build_lines` and the two multi-month builders
each carried a private `elif field == …` ladder that knew about two of them. When `box_class` arrived
(mig 1142) not one of the four learned about it, so three items of the only tenant declaring them —
its device box, its tablet and its home-internet line — matched ZERO simulated lines and were quoted
at $0.00 to all 36 of its reps, in silence. A simulated $0 is indistinguishable from a rule that pays
nothing, which is why it hid.

These tests pin the registry that replaced the four ladders, and in particular that an
UNRESOLVABLE field yields a REASON rather than a line that will quietly pay nothing.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

import pytest  # noqa: E402

from app.modules.commcalc import pay_simulator as ps  # noqa: E402

ORG = "00000000-0000-0000-0000-0000000000aa"


def test_the_set_of_engine_resolved_fields_has_one_home():
    assert isinstance(ps.RESOLVED_MATCH_FIELDS, tuple)
    # All three, named as PLATFORM field names (the engine's own columns), not a tenant's words.
    assert set(ps.RESOLVED_MATCH_FIELDS) >= {"accessory", "activation_bucket", "box_class"}


def test_a_field_outside_the_registry_is_left_to_be_stamped_normally():
    shape, why = ps.resolved_field_shape(None, ORG, "contract_type", "Anything")
    assert shape is None and why is None, \
        "a real sale-line column must be stamped by the caller, not probed"


def test_an_unresolvable_resolved_field_yields_a_reason_and_no_shape(monkeypatch):
    """The whole point: no shape AND a sentence a rep can read. A shape with nothing in it would mint
    a line the engine reclassifies, and the rule would pay $0 with nothing saying why."""
    monkeypatch.setattr(ps, "_accessory_line_hints", lambda *a, **k: {}, raising=True)
    monkeypatch.setattr(ps, "_bucket_contract_types", lambda *a, **k: {}, raising=True)
    monkeypatch.setattr(ps, "_box_class_line_hints", lambda *a, **k: {}, raising=True)
    for field, value in (("accessory", "yes"), ("activation_bucket", "premium"),
                         ("box_class", "phone")):
        shape, why = ps.resolved_field_shape(None, ORG, field, value)
        assert shape is None, f"{field} produced a shape it cannot prove"
        assert why and len(why) > 20, f"{field} gave no reason a rep can read"


def test_a_resolvable_field_yields_the_probed_shape(monkeypatch):
    monkeypatch.setattr(ps, "_accessory_line_hints",
                        lambda *a, **k: {"department": "ACC", "category": "Accessory"}, raising=True)
    monkeypatch.setattr(ps, "_bucket_contract_types",
                        lambda *a, **k: {"premium": "New - Premium"}, raising=True)
    monkeypatch.setattr(ps, "_box_class_line_hints",
                        lambda c, o, want: {"department": "HANDSET", "product_desc": "handset"},
                        raising=True)
    shape, why = ps.resolved_field_shape(None, ORG, "accessory", "yes")
    assert why is None and shape["category"] == "Accessory"
    shape, why = ps.resolved_field_shape(None, ORG, "activation_bucket", "premium")
    assert why is None and shape == {"contract_type": "New - Premium"}
    shape, why = ps.resolved_field_shape(None, ORG, "box_class", "phone")
    assert why is None and shape["department"] == "HANDSET"


def test_the_probe_is_cached_so_a_plan_of_many_rules_asks_once(monkeypatch):
    calls = []
    monkeypatch.setattr(ps, "_accessory_line_hints",
                        lambda *a, **k: (calls.append(1), {"department": "ACC"})[1], raising=True)
    cache = {}
    for _ in range(5):
        ps.resolved_field_shape(None, ORG, "accessory", "yes", cache=cache)
    assert len(calls) == 1, "the probe was repeated — a plan with many rules would pay for each"


def test_box_class_refuses_an_org_that_declared_no_box_departments(monkeypatch):
    """NOTHING DECLARED MEANS NOTHING IDENTIFIED (owner directive 2026-10-30). Measured live
    2026-12-14: the one tenant whose plan prices device boxes has declared none, so the engine stamps
    every line as not-a-box and those rules pay $0 on REAL sales too. The simulator must say that,
    not quote the zero."""
    from app.modules.commcalc import device_vocabulary as dv
    monkeypatch.setattr(dv, "declared_box_gate",
                        lambda *a, **k: {"values": (), "basis": dv.NOT_DECLARED,
                                         "field": "department", "op": "equals", "refused": ""},
                        raising=True)
    assert ps._box_class_line_hints(None, ORG, "phone") == {}


def test_box_class_builds_its_probe_from_the_orgs_own_two_declarations(monkeypatch):
    """The shape is assembled from the org's box gate AND its own category rules — no literal of its
    own. Here the org says its boxes live in department 'DEVICES' and that a 'phone' is anything whose
    product_desc contains 'handset'; the probe must produce exactly that line."""
    from app.modules.commcalc import device_vocabulary as dv
    from app.modules.commcalc import installment_category as ic
    monkeypatch.setattr(dv, "declared_box_gate",
                        lambda *a, **k: {"values": ("DEVICES",), "basis": dv.DECLARED,
                                         "field": "department", "op": "equals", "refused": ""},
                        raising=True)
    monkeypatch.setattr(ic, "load_category_rules",
                        lambda *a, **k: [{"category_key": "phone", "match_field": "product_desc",
                                          "match_op": "contains", "match_value": "handset",
                                          "priority": 10, "source": "tenant"}],
                        raising=True)
    shape = ps._box_class_line_hints(None, ORG, "phone")
    assert shape.get("department") == "DEVICES"
    assert "handset" in str(shape.get("product_desc", "")).lower()
    # and it is VERIFIED through box_class_of itself, so a shape that does not classify is never
    # returned: asking for a class the org names nothing for yields nothing.
    assert ps._box_class_line_hints(None, ORG, "tablet") == {}


def test_the_box_class_field_name_is_dereferenced_not_respelled():
    """★ A FIELD NAME IS A FACT, AND IT HAS A HOME.

    `harness_plan_ratio_tiers_lock` (d1) requires the `box_class` field name to be spelled as a
    literal in exactly ONE module, and `plan_productivity.BOX_CLASS_FIELD` is that module — the plan
    engine's own name for the column its ratio tiers read. The registry here NEEDS the name, and
    typing it again would have been the second spelling the lock exists to prevent: the day the
    engine renames the field, a re-spelled copy keeps matching nothing, in silence, which is exactly
    how this feature's first version quoted $0 to 36 reps.
    """
    import inspect
    from app.modules.commcalc import plan_productivity as pp
    from app.modules.commcalc import pay_simulator as ps
    assert pp.BOX_CLASS_FIELD in ps.RESOLVED_MATCH_FIELDS, "the registry must carry the engine's name"
    src = inspect.getsource(ps)
    code = "\n".join(ln for ln in src.split("\n") if not ln.strip().startswith("#"))
    assert '"box_class"' not in code and "'box_class'" not in code, (
        "pay_simulator must dereference plan_productivity.BOX_CLASS_FIELD, never re-spell the name")
