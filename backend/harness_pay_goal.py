"""HARNESS — the pay GOAL SEEK (index §COMMCALC-123, owner directive 2026-12-14).

"I want to take home $X; how do I get there?" — the pay simulator read backwards.

What this proves, DB-free and offline:

  A. THE MONEY IS THE ENGINE'S. A pricer that returns a sentinel sees that sentinel surface on every
     route, unaltered. `pay_goal` must contain no pay arithmetic of its own; this leg is what stops a
     browser-side or module-side formula creeping in and quoting last quarter's rates.
  B. ONE DIVISION, ZERO RATE MULTIPLICATIONS — asserted from the SYNTAX TREE, not a text search, so
     docstring prose can neither satisfy nor break it. The single division is a dollar gap by a
     MEASURED dollars-per-unit. A `rate * quantity` anywhere in this module is the duplicate formula.
  C. EVERY ROUTE MOVES ONLY DECLARED ITEMS, and an item that cannot be modelled is REPORTED.
  D. A SHORTFALL IS SAID. A route that lands under the target reports `reaches=False` and the real
     gap — never a figure rounded up to the goal.
  E. THE BUDGET IS BOUNDED, and a plan with more items than the budget still answers.
  F. GROUND TRUTH — against a hand-computed expectation, so "the engine's number" cannot be satisfied
     by two copies of one bug.
  G. ROUNDING UP, NEVER TOWARD THE TARGET: a part-sale is not a sale.

    python3 backend/harness_pay_goal.py
"""
import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def ok(c, w):
    (PASS if c else FAIL).append(w)
    print(("  PASS " if c else "  FAIL ") + w)


from app.modules.commcalc import pay_goal as pg  # noqa: E402

SRC = open(pg.__file__, encoding="utf-8").read()
TREE = ast.parse(SRC)


def lever(key, label, *, rate=10.0, simulatable=True, units=0, amount=0.0, amount_input=False):
    return {"key": key, "rule_id": key.split(":")[-1], "label": label,
            "payout_kind": "pct_price" if amount_input else "flat_per_unit",
            "match_field": "any", "match_value": None, "count_unit": "units",
            "amount_input": amount_input, "amount_meaning": None, "amount_label": "",
            "rate": rate, "rate_kind": "pct" if amount_input else "flat", "tiered": False,
            "qualifies": True, "simulatable": simulatable, "note": None,
            "current": {"units": units, "amount": amount, "month_total": 0.0, "payout": 0.0,
                        "from_actuals": True}}


LEVERS = [lever("rule:a", "Item A", rate=25.0, units=4),
          lever("rule:b", "Item B", rate=10.0, units=6),
          lever("rule:c", "Item C", rate=5.0, units=2)]
PER_UNIT = {"rule:a": 25.0, "rule:b": 10.0, "rule:c": 5.0}
BASE = {"rule:a": {"units": 4, "amount": 0.0}, "rule:b": {"units": 6, "amount": 0.0},
        "rule:c": {"units": 2, "amount": 0.0}}
BASELINE = 4 * 25 + 6 * 10 + 2 * 5          # 170.00


def pricer(per_unit=None, record=None):
    pu = per_unit or PER_UNIT

    def price(inputs):
        if record is not None:
            record.append(inputs)
        return {"pay": round(sum(pu.get(k, 0.0) * float((v or {}).get("units") or 0)
                                 for k, v in (inputs or {}).items()), 2)}
    return price


print("\n§A · THE MONEY IS THE ENGINE'S")
# A CONSTANT pricer cannot be used here and the reason is itself the design: every unit value would
# measure zero, and the seek then correctly refuses to compose a route. So the invariant is checked
# the stronger way — the pricer ANSWERS DIFFERENTLY for the mix each route proposes (a bonus the
# module could not possibly predict), and each route must carry that answer verbatim.
seen = {}


def _odd_pricer(inputs):
    total = sum(PER_UNIT.get(k, 0.0) * float((v or {}).get("units") or 0)
                for k, v in (inputs or {}).items())
    # A bonus that depends on the WHOLE mix, which no per-unit model can reproduce.
    if sum(int((v or {}).get("units") or 0) for v in (inputs or {}).values()) > 14:
        total += 777.0
    key = tuple(sorted((k, int((v or {}).get("units") or 0)) for k, v in (inputs or {}).items()))
    seen[key] = round(total, 2)
    return {"pay": round(total, 2)}


out = pg.seek(LEVERS, BASE, 900.0, _odd_pricer)
ok(bool(out["routes"]), "a reachable target produces routes")
_mismatch = []
for r in out["routes"]:
    key = tuple(sorted((k, int((v or {}).get("units") or 0)) for k, v in (r["inputs"] or {}).items()))
    if key not in seen or abs(seen[key] - r["pay"]) > 0.005:
        _mismatch.append(r["key"])
ok(not _mismatch,
   f"every route's pay is the pricer's own answer for that exact mix, bonus included ({_mismatch})")
ok(any(r["pay"] >= 777.0 for r in out["routes"]),
   "a whole-mix bonus the module cannot model still reaches the answer — proof it did not price")
out2 = pg.seek(LEVERS, BASE, 900.0, pricer({**PER_UNIT, "rule:a": 99.0}))
uv = {u["key"]: u for u in out2["unit_values"]}
ok(abs(uv["rule:a"]["unit_value"] - 99.0) < 0.005,
   "a unit value is MEASURED from the pricer (99), not read off the declared rate (25)")

print("\n§B · ONE DIVISION, NO RATE MULTIPLICATION (from the syntax tree)")
divs = [n for n in ast.walk(TREE) if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Div, ast.FloorDiv))]
mults = [n for n in ast.walk(TREE) if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mult)]
ok(len(divs) >= 1, f"the module divides at least once ({len(divs)}) — the gap by a measured unit value")


def _names(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)} | \
           {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)} | \
           {c.value for c in ast.walk(node) if isinstance(c, ast.Constant) and isinstance(c.value, str)}


rate_mults = [m for m in mults if {"rate", "pct", "amount"} & _names(m)]
ok(not rate_mults,
   f"no multiplication touches a declared rate/pct/amount ({len(rate_mults)} found) — pricing is the engine's")

print("\n§C · ONLY DECLARED ITEMS MOVE, AND AN UNMODELLABLE ITEM IS REPORTED")
levers = LEVERS + [lever("rule:z", "Item Z", simulatable=False)]
out = pg.seek(levers, BASE, 900.0, pricer())
declared = {l["key"] for l in levers}
ok(all(set(r["adds"]) <= declared for r in out["routes"]), "no route invents an item")
ok(all("rule:z" not in r["adds"] for r in out["routes"]), "an unsimulatable item is never moved")
ok(any(e["key"] == "rule:z" for e in out["excluded"]),
   "the unsimulatable item is REPORTED under `excluded`, not silently dropped")
empty = pg.seek([lever("rule:z", "Item Z", simulatable=False)], {}, 500.0, pricer())
ok(empty["routes"] == [] and bool(empty["reason"]) and empty["ok"] is False,
   "nothing declared means nothing identified: no routes AND a reason")

print("\n§D · A SHORTFALL IS SAID, NEVER ROUNDED AWAY")
short = pg.seek(LEVERS, BASE, 10_000_000.0, pricer())
ok(bool(short["routes"]), "an unreachable target still shows the best it can do")
ok(all(r["reaches"] is False and r["shortfall"] > 0 for r in short["routes"]),
   "every short route says it is short, with the real gap")
ok(all(r["pay"] < 10_000_000.0 for r in short["routes"]), "no route claims the target it missed")
met = pg.seek(LEVERS, BASE, 100.0, pricer())
ok(met["already_there"] is True and abs(met["baseline"] - BASELINE) < 0.005,
   f"a target already met is said plainly, against the measured baseline ({BASELINE})")

print("\n§E · THE BUDGET IS BOUNDED")
many = [lever(f"rule:{i}", f"Item {i}", rate=float(i + 1), units=1) for i in range(40)]
base = {f"rule:{i}": {"units": 1, "amount": 0.0} for i in range(40)}
rec = []
out = pg.seek(many, base, 5000.0, pricer({f"rule:{i}": float(i + 1) for i in range(40)}, record=rec))
ok(len(rec) <= pg.MAX_ENGINE_CALLS, f"engine calls {len(rec)} <= cap {pg.MAX_ENGINE_CALLS}")
ok(len(out["unit_values"]) <= pg.MAX_PROBES, f"probes {len(out['unit_values'])} <= {pg.MAX_PROBES}")
ok(out["engine_calls"] == len(rec), "the number of engine calls is reported out loud")
ok(bool(out["routes"]), "a plan with more items than the budget still answers")

print("\n§F · GROUND TRUTH (a hand-computed expectation, not just parity)")
# Baseline 170. Target 320 ⇒ gap 150. Item A is measured at $25/unit, so the fewest-sales route is
# 150/25 = 6 extra A, paying 170 + 150 = 320 exactly.
g = pg.seek(LEVERS, BASE, 320.0, pricer())
fewest = [r for r in g["routes"] if r["key"] == "fewest_sales"]
ok(bool(fewest), "the fewest-sales route exists")
if fewest:
    r = fewest[0]
    ok(r["adds"].get("rule:a") == 6, f"6 extra of the $25 item closes a $150 gap (got {r['adds'].get('rule:a')})")
    ok(abs(r["pay"] - 320.0) < 0.005, f"and the engine prices it at 320.00 (got {r['pay']})")
    ok(r["reaches"] is True and r["shortfall"] == 0.0, "it is reported as reaching the goal")

print("\n§G · A PART-SALE IS NOT A SALE (round up, never toward the target)")
# gap 10 at $4/unit = 2.5 ⇒ 3, not 2. Rounding down would quote a route that misses by $2.
g2 = pg.seek([lever("rule:a", "Item A", rate=4.0, units=0)], {"rule:a": {"units": 0, "amount": 0.0}},
             10.0, pricer({"rule:a": 4.0}))
got = (g2["routes"][0]["adds"].get("rule:a") if g2["routes"] else None)
ok(got == 3, f"a $10 gap at $4 each asks for 3, not 2 (got {got})")
ok(g2["routes"][0]["reaches"] is True, "and 3 reaches it")

print("\n§H · THE PRICER'S SHAPE IS TOLERATED (a bare number as well as a dict)")
bare = pg.seek(LEVERS, BASE, 320.0, lambda i: sum(25.0 * float((v or {}).get("units") or 0)
                                                  for v in (i or {}).values()))
ok(bare["ok"] is True, "a pricer returning a bare float still produces routes")

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    print("FAILURES:")
    for f in FAIL:
        print("  - " + f)
sys.exit(1 if FAIL else 0)
