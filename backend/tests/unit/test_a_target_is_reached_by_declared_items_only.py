"""UNIT — the pay GOAL seek: "I want to take home $X, how do I get there?"

The inverse of the pay simulator. The simulator asks *what do these units pay*; this asks *what must
I sell to be paid this*. It is the SAME declaration and the SAME engine read backwards, which is why
it extends `pay_simulator` rather than becoming a second screen that answers one question twice.

What these tests pin, and why each one is the defect it prevents:

  A. EVERY ITEM A ROUTE MOVES IS A DECLARED ITEM. A route may only ever name a lever the tenant's
     own plan produced. A route that invents "sell more tablets" for a tenant whose plan has no
     tablet rule is the per-tenant-vocabulary defect OWNER DIRECTIVE 2026-10-30 bans.
  B. NOTHING DECLARED MEANS NOTHING IDENTIFIED — zero simulatable levers yields zero routes AND a
     reason, never an empty list that reads as "you are already there".
  C. EVERY DOLLAR IS THE PRICER'S. `seek` performs no pay arithmetic: a pricer that returns a
     sentinel must see that sentinel surface unaltered. This is the one invariant that stops the
     screen quoting last quarter's rates after a plan change.
  D. A TARGET THAT IS NOT REACHED SAYS SO. Short of the target the route reports `reaches=False`
     and the real shortfall — a projection that rounds itself up to the target is a lie a rep acts
     on.
  E. A ZERO-VALUE ITEM IS NEVER A DENOMINATOR. An item the engine pays nothing more for is reported,
     not divided by.
  F. THE PROBE BUDGET IS BOUNDED. One request is one rep's month, not a load test: the number of
     engine calls is capped and the cap is reported.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

import pytest  # noqa: E402

from app.modules.commcalc import pay_goal  # noqa: E402


# ── a plan's levers, in exactly the shape `pay_simulator.build_levers` emits ───────────────────────
def _lever(key, label, *, kind="flat_per_unit", rate=10.0, amount_input=False, simulatable=True,
           units=0, amount=0.0):
    return {
        "key": key, "rule_id": key.split(":")[-1], "label": label, "payout_kind": kind,
        "match_field": "activation_bucket", "match_value": label.lower(), "count_unit": "units",
        "amount_input": amount_input, "amount_meaning": "ext_price" if amount_input else None,
        "amount_label": "$ each" if amount_input else "", "rate": rate,
        "rate_kind": "pct" if amount_input else "flat", "tiered": False, "qualifies": True,
        "simulatable": simulatable, "note": None,
        "current": {"units": units, "amount": amount, "month_total": units * amount,
                    "payout": 0.0, "from_actuals": True},
    }


LEVERS = [
    _lever("rule:a", "Premium activation", rate=25.0, units=4),
    _lever("rule:b", "Upgrade", rate=10.0, units=6),
    _lever("rule:c", "Accessories", kind="pct_price", rate=0.175, amount_input=True,
           units=20, amount=30.0),
]


def _linear_pricer(per_unit):
    """A stand-in for the real engine: pays `per_unit[key]` for every unit asked for. Records every
    call so a test can count the round trips the seek spent."""
    calls = []

    def price(inputs):
        calls.append({k: dict(v) for k, v in (inputs or {}).items()})
        total = 0.0
        for k, v in (inputs or {}).items():
            total += float(per_unit.get(k, 0.0)) * float((v or {}).get("units") or 0)
        return {"pay": round(total, 2)}

    price.calls = calls
    return price


PER_UNIT = {"rule:a": 25.0, "rule:b": 10.0, "rule:c": 5.25}
BASE_INPUTS = {"rule:a": {"units": 4, "amount": 0.0},
               "rule:b": {"units": 6, "amount": 0.0},
               "rule:c": {"units": 20, "amount": 30.0}}
# 4*25 + 6*10 + 20*5.25 = 100 + 60 + 105 = 265
BASELINE = 265.0


# ── A. every item a route moves is a declared item ─────────────────────────────────────────────────
def test_a_route_only_ever_moves_a_declared_lever():
    out = pay_goal.seek(LEVERS, BASE_INPUTS, 800.0, _linear_pricer(PER_UNIT))
    declared = {l["key"] for l in LEVERS}
    assert out["routes"], "a reachable target must produce at least one route"
    for r in out["routes"]:
        assert r["adds"], f"route {r['key']} moves nothing"
        for key in r["adds"]:
            assert key in declared, f"route {r['key']} invented the item {key!r}"
        for item in r["items"]:
            assert item["label"] in {l["label"] for l in LEVERS}


def test_an_unsimulatable_lever_is_never_moved():
    levers = LEVERS + [_lever("rule:z", "Trade-in bonus", simulatable=False)]
    out = pay_goal.seek(levers, BASE_INPUTS, 800.0, _linear_pricer(PER_UNIT))
    for r in out["routes"]:
        assert "rule:z" not in r["adds"]
    assert any(e["key"] == "rule:z" for e in out["excluded"]), \
        "an item that cannot be modelled must be REPORTED, not silently dropped"


# ── B. nothing declared means nothing identified ───────────────────────────────────────────────────
def test_no_simulatable_levers_yields_no_routes_and_a_reason():
    out = pay_goal.seek([_lever("rule:z", "Anything", simulatable=False)], {}, 500.0,
                        _linear_pricer(PER_UNIT))
    assert out["routes"] == []
    assert out["reason"], "silence is not an answer — say why there is no route"
    assert out["ok"] is False


def test_an_empty_plan_is_not_an_achieved_target():
    out = pay_goal.seek([], {}, 500.0, _linear_pricer(PER_UNIT))
    assert out["ok"] is False
    assert out["routes"] == []
    assert not out.get("reached")


# ── C. every dollar is the pricer's ────────────────────────────────────────────────────────────────
def test_the_reported_pay_is_the_pricers_number_not_a_local_formula():
    SENTINEL = 1234.56

    def sentinel_pricer(inputs):
        return {"pay": SENTINEL}

    out = pay_goal.seek(LEVERS, BASE_INPUTS, 800.0, sentinel_pricer, baseline=BASELINE)
    for r in out["routes"]:
        assert r["pay"] == SENTINEL, "a route's pay must be exactly what the engine returned"


def test_unit_value_is_measured_from_the_pricer_not_from_the_rate():
    """The lever's declared `rate` is 25.0, but an engine that pays 99 for the unit (a tier, a gate,
    a qualifier) must win. Reading the rate instead of asking the engine is the duplicate formula."""
    # No `baseline` is handed in: the seek must MEASURE this pricer's own month. Handing it a
    # baseline computed under different rates is exactly the stale-number bug this pins.
    out = pay_goal.seek(LEVERS, BASE_INPUTS, 800.0,
                        _linear_pricer({**PER_UNIT, "rule:a": 99.0}))
    uv = {u["key"]: u for u in out["unit_values"]}
    assert uv["rule:a"]["unit_value"] == pytest.approx(99.0)
    assert uv["rule:a"]["measured"] is True


# ── D. a target that is not reached says so ────────────────────────────────────────────────────────
def test_an_unreachable_target_is_reported_short_never_rounded_up():
    out = pay_goal.seek(LEVERS, BASE_INPUTS, 10_000_000.0, _linear_pricer(PER_UNIT),
                        baseline=BASELINE)
    assert out["routes"], "an unreachable target still shows the best it can do"
    for r in out["routes"]:
        assert r["reaches"] is False
        assert r["shortfall"] > 0
        assert r["pay"] < 10_000_000.0


def test_a_target_already_met_is_said_plainly():
    out = pay_goal.seek(LEVERS, BASE_INPUTS, 100.0, _linear_pricer(PER_UNIT), baseline=BASELINE)
    assert out["already_there"] is True
    assert out["baseline"] == pytest.approx(BASELINE)


# ── E. a zero-value item is never a denominator ────────────────────────────────────────────────────
def test_an_item_the_engine_pays_nothing_for_is_reported_not_divided_by():
    per_unit = {**PER_UNIT, "rule:b": 0.0}
    out = pay_goal.seek(LEVERS, BASE_INPUTS, 800.0, _linear_pricer(per_unit))
    uv = {u["key"]: u for u in out["unit_values"]}
    assert uv["rule:b"]["unit_value"] == pytest.approx(0.0)
    assert uv["rule:b"]["note"], "a zero-value item must say why it is not in a route"
    for r in out["routes"]:
        assert r["adds"].get("rule:b", 0) == 0


def test_a_target_of_zero_or_less_is_refused():
    for bad in (0.0, -5.0, None):
        out = pay_goal.seek(LEVERS, BASE_INPUTS, bad, _linear_pricer(PER_UNIT), baseline=BASELINE)
        assert out["ok"] is False
        assert out["reason"]


# ── F. the probe budget is bounded ─────────────────────────────────────────────────────────────────
def test_the_engine_round_trips_are_capped_and_the_cap_is_reported():
    many = [_lever(f"rule:{i}", f"Item {i}", rate=float(i + 1)) for i in range(40)]
    base = {f"rule:{i}": {"units": 1, "amount": 0.0} for i in range(40)}
    pricer = _linear_pricer({f"rule:{i}": float(i + 1) for i in range(40)})
    out = pay_goal.seek(many, base, 5000.0, pricer)
    assert len(pricer.calls) <= pay_goal.MAX_ENGINE_CALLS
    assert out["engine_calls"] == len(pricer.calls)
    assert out["probe_budget"] == pay_goal.MAX_PROBES
    assert len(out["unit_values"]) <= pay_goal.MAX_PROBES


def test_routes_are_distinct_and_named_from_the_declaration():
    out = pay_goal.seek(LEVERS, BASE_INPUTS, 800.0, _linear_pricer(PER_UNIT), baseline=BASELINE)
    keys = [r["key"] for r in out["routes"]]
    assert len(keys) == len(set(keys)), "two routes with one key is one route shown twice"
    assert len(out["routes"]) >= 2, "a single path is not a choice"
    mixes = [tuple(sorted(r["adds"].items())) for r in out["routes"]]
    assert len(mixes) == len(set(mixes)), "two routes proposing the same mix is one route"


# ── the house vocabulary rule, asserted on this module's own source ────────────────────────────────
def test_this_module_names_no_tenant_product_or_carrier():
    """READS THE CODE AND THE COPY, BUT NOT THE QUOTED DIRECTIVE.

    The module docstring quotes the owner's own directive verbatim, and that directive names the
    products a rep sells. Quoting the person who asked is right; BRANCHING on their words, or
    PRINTING them at a rep, is the RULE TWO defect. So this removes exactly the DOCSTRINGS — the
    module's and every function's, found through the syntax tree rather than by regex ordering — and
    searches everything else: the identifiers, the branches AND the user-facing message strings. A
    lock that strips every string literal would let `"sell more tablets"` through in copy; a lock
    that greps raw source cannot tell a quote from a branch. This one tells all three apart.
    """
    import ast
    path = os.path.join(os.path.dirname(pay_goal.__file__), "pay_goal.py")
    raw = open(path, encoding="utf-8").read()
    tree = ast.parse(raw)
    doc_nodes = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None) or []
            first = body[0] if body else None
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                doc_nodes.add(id(first.value))
    pieces = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            pieces.append(node.id)
        elif isinstance(node, ast.Attribute):
            pieces.append(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            pieces.append("def " + node.name)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in doc_nodes:
                pieces.append(node.value)
    src = " ".join(pieces).lower()
    assert "def seek" in src, "the strip removed the code itself — the lock would pass vacuously"
    assert "more of the same" in src, "user-facing copy must still be inside the lock's reach"
    for needle in ("boost", "starlink", "xfinity", "luxelink", "cellfonz", "vzone", "tablet",
                   "byod", "upgrade", "premium"):
        assert needle not in src, (
            f"{needle!r} appears in pay_goal.py — a route's vocabulary is the tenant's declaration, "
            "never a literal here (RULE TWO)")


# ── I. EARNED-BUT-DEFERRED IS NOT EARNED-NOTHING ──────────────────────────────────────────────────
# ★ THE CORRECTION THAT MATTERS MOST. A plan whose instalment schedule triggers on `any` suppresses
# every matching line at the sale (`suppressed_by: 'deferred_installments'`) and pays it across the
# schedule instead. MEASURED LIVE 2026-12-14 on the one tenant that has such a schedule: 659 December
# lines suppressed carrying $3,494.00 of `would_have_paid`. The engine reports that per rule; a
# screen that renders only `payout` turns "earned, paid later" into "earned nothing", which is the
# single most misleading thing this screen could say. So the pricer's deferred figure must reach the
# item row, as its OWN named value with the engine's OWN reason, and never be folded into the pay.
def _deferring_pricer(per_unit, defer_per_unit, reason):
    """Pays nothing at the sale for a deferring item, and reports what it deferred — the shape
    `pay_simulator.goal`'s pricer produces from the engine's per-rule detail."""
    def price(inputs):
        pay, deferred = 0.0, {}
        for k, v in (inputs or {}).items():
            units = float((v or {}).get("units") or 0)
            pay += float(per_unit.get(k, 0.0)) * units
            if k in defer_per_unit:
                deferred[k] = {"amount": round(float(defer_per_unit[k]) * units, 2),
                               "reason": reason}
        return {"pay": round(pay, 2), "deferred_by_item": deferred}
    return price


DEFER_REASON = "Paid across a multi-month schedule instead of at activation"


def test_a_deferred_item_reports_what_it_earns_and_the_engines_own_reason():
    pricer = _deferring_pricer({"rule:a": 25.0, "rule:b": 0.0, "rule:c": 5.25},
                               {"rule:b": 8.0}, DEFER_REASON)
    out = pay_goal.seek(LEVERS, BASE_INPUTS, 800.0, pricer)
    uv = {u["key"]: u for u in out["unit_values"]}
    b = uv["rule:b"]
    assert b["unit_value"] == pytest.approx(0.0), "it really does pay nothing at the sale"
    assert b["deferred_value"] == pytest.approx(8.0), \
        "what the engine deferred must reach the row as its own figure"
    assert b["deferred_reason"] == DEFER_REASON
    assert b["note"] == DEFER_REASON, \
        "the note must say 'paid later', in the engine's words — not 'did not change your pay'"


def test_a_deferred_figure_is_never_folded_into_the_pay():
    pricer = _deferring_pricer({"rule:a": 25.0, "rule:b": 0.0, "rule:c": 5.25},
                               {"rule:b": 8.0}, DEFER_REASON)
    out = pay_goal.seek(LEVERS, BASE_INPUTS, 800.0, pricer)
    # The baseline and every route pay the SALE figure alone. A rep's cheque this month and what a
    # sale is worth over time are two questions, and adding them would overstate the cheque.
    assert out["baseline"] == pytest.approx(4 * 25.0 + 20 * 5.25)
    for r in out["routes"]:
        assert r["adds"].get("rule:b", 0) == 0, \
            "a route cannot close a cash gap with money that is not paid this month"


def test_an_absent_deferred_figure_is_unknown_and_not_zero():
    """A pricer that says nothing about deferral must leave the field None. 0.00 would read as
    'nothing is deferred', which is a claim the engine never made."""
    out = pay_goal.seek(LEVERS, BASE_INPUTS, 800.0, _linear_pricer(PER_UNIT))
    for u in out["unit_values"]:
        assert u["deferred_value"] is None
        assert u["deferred_reason"] is None
