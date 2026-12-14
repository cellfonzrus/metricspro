"""PROOF — a rep's earnings are laid out EXACTLY AS THE PLAN DECLARES THEM, line by line.

OWNER, 2026-12-09, verbatim: *"Rep Incentive Report does not clearly give how much comm a sales rep
has enerned based on the pdf we geenrated, make it simple exactly as we declared the commission it
should be displayed the same way"*.

★ THE CLASS: the statement was a list of WHAT HAPPENED TO PAY, not a reading of the DECLARATION. ★

`payout_structure.build_doc` already turns a plan's configuration into the document an employee is
handed: one `pay_item` per rule, in the plan's own order, with the condition, the rate and the
frequency in settled English. `commission_statement._plan_line_items` then listed that rep's
earnings — and it

  1. DROPPED every item that paid nothing (`if payout <= 0: continue`), so a declared item the rep
     simply sold none of VANISHED from the page. "I sold none of that" and "that is not in my plan"
     became the same blank, and the two documents could not be read against each other.
  2. listed what remained in the ENGINE's order, which is payout DESCENDING — so item 1 of the
     structure document could be anywhere on the statement, or absent.
  3. never showed the declared items that are TRACKED BUT DO NOT PAY, which the structure document
     prints in a section of its own.

None of that is wrong arithmetic. Every figure was right, and the page still could not answer the
owner's question, because the LAYOUT was the engine's rather than the declaration's.

THE ONE HOME: `earnings_as_declared.lay_out(declared_plan, rule_rows, …)` — PURE.

    THE WORDS ARE THE DECLARATION'S, COPIED NOT RE-DERIVED. The document model already holds the
    condition / rate / frequency sentences; this module does not call `describe_rate` and friends,
    so a rate cannot read one way on the handout and another on the statement.

    THE NUMBERS ARE THE ENGINE'S, JOINED ON `rule_id`. Never on the label — two rules may share a
    label, and a renamed rule must keep its money. (`build_doc` carries the id for exactly this.)

    THE ORDER IS THE DECLARATION'S. Nothing here sorts by amount.

    ★ NOTHING IS DROPPED IN EITHER DIRECTION ★ A declared item with no activity is PRESENT at zero.
    An earned rule the declaration does not describe is reported as `undeclared` — money with no
    declaration is a defect to surface, never to hide, and it is the one thing this layout can
    discover that neither side could see alone.

    AND IT RECONCILES OUT LOUD. The engine pays `base + tiered × multiplier`, so the layout carries
    the subtotals, the multiplier as its own line, and `ties` / `discrepancy`. A total that does not
    add up SAYS SO rather than being rounded into agreement.

WHAT FAILS THE BUILD
  A  the declaration's order, words and ids are not what the layout uses.
  B  a declared item that earned nothing is missing, or an earned rule with no declaration is.
  C  the reconciliation is wrong, or a mismatch is silently absorbed.
  D  the module computes money of its own (it may ADD, never price).
  E  negative controls — every check planted with its own defect.

Stdlib only, no DB, no network:  cd backend && python3 harness_earnings_as_declared.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import earnings_as_declared as EAD  # noqa: E402
from app.modules.commcalc import payout_structure as PS  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
_FAIL: list = []


def check(label, got, want=True):
    ok = (got == want)
    print(("  PASS  " if ok else "  FAIL  ") + label)
    if not ok:
        print(f"          got {got!r}, want {want!r}")
        _FAIL.append(label)


# ── FIXTURES. Every rate, label and threshold is invented here, so these checks prove the mechanism
#    and would keep passing if any tenant re-wrote its plan tomorrow. ────────────────────────────────
def rule(rid, label, *, kind="flat_per_unit", amount=0.0, pct=0.0, tiered=False, qualifies=True,
         field="department", op="equals", value="widgets", sort=0):
    return {"id": rid, "label": label, "payout_kind": kind, "amount": amount, "pct": pct,
            "tiered": tiered, "qualifies": qualifies, "match_field": field, "match_op": op,
            "match_value": value, "sort": sort}


PLAN = {
    "id": "P1", "name": "Example Plan", "is_active": True,
    "assignments": [{"scope": "default", "scope_value": None, "priority": 0}],
    "tiers": [],
    "rules": [
        rule("r-box", "Boxes", amount=8.0, sort=0, value="boxes"),
        rule("r-acc", "Accessories", kind="pct_gp", pct=0.10, tiered=True, sort=1, value="acc"),
        rule("r-home", "Home internet", amount=4.0, sort=2, value="home"),
        rule("r-track", "Trade-ins", amount=0.0, qualifies=False, sort=3, value="trade"),
    ],
}
DOC = PS.build_doc([PLAN], tenant_name="Example", as_of=None)
DECLARED = DOC["plans"][0]

#: the ENGINE's own per-rule rows, in ITS order (payout descending) and missing the item that paid
#: nothing — exactly the shape the statement used to render directly.
ENGINE_ROWS = [
    {"rule_id": "r-acc", "label": "Accessories", "payout_kind": "pct_gp", "tiered": True,
     "qualifies": True, "matched_lines": 30, "qualifying_units": 30, "payout": 150.0},
    {"rule_id": "r-box", "label": "Boxes", "payout_kind": "flat_per_unit", "tiered": False,
     "qualifies": True, "matched_lines": 10, "qualifying_units": 10, "payout": 80.0},
]

print("== A. the declaration decides the order, the words and the join key ==")
check("A1 `build_doc` carries each item's `rule_id` — the join is on the IDENTITY of the rule, never "
      "on its label, because two rules may share a label and a renamed rule must keep its money",
      [i.get("rule_id") for i in DECLARED["pay_items"]], ["r-box", "r-acc", "r-home"])
check("A1b …and so does a declared item that does not pay",
      [i.get("rule_id") for i in DECLARED["no_pay_items"]], ["r-track"])

LAID = EAD.lay_out(DECLARED, ENGINE_ROWS, tier_multiplier=1.15)
check("A2 the layout is in THE DECLARATION'S ORDER — the paying items as the plan lists them, then "
      "the declared items that do not pay. The engine's payout ranking does not reach the page",
      [i["rule_id"] for i in LAID["items"]], ["r-box", "r-acc", "r-home", "r-track"])
check("A3 the words are the DECLARATION'S, copied — identical strings to the handout's own item",
      [LAID["items"][0][k] for k in ("what", "condition", "rate", "frequency")],
      [DECLARED["pay_items"][0][k] for k in ("what", "condition", "rate", "frequency")])
check("A4 …and this module never re-derives them: it calls none of the describe_* helpers",
      [n for n in ("describe_rate(", "describe_condition(", "describe_frequency(")
       if n in open(os.path.join(HERE, "app/modules/commcalc/earnings_as_declared.py"),
                    encoding="utf-8").read()], [])
check("A5 the numbers are the ENGINE'S, joined by id",
      [(i["units"], i["amount"]) for i in LAID["items"] if i["rule_id"] == "r-acc"],
      [(30, 150.0)])

print("\n== B. nothing is dropped, in either direction ==")
check("B1 ★ THE REPORTED DEFECT ★ a declared item the rep earned NOTHING on is PRESENT, at zero — "
      "so 'I sold none of that' is distinguishable from 'that is not in my plan'",
      [(i["rule_id"], i["units"], i["amount"], i["earned"]) for i in LAID["items"]
       if i["rule_id"] == "r-home"], [("r-home", 0, 0.0, False)])
check("B2 a declared item that is TRACKED BUT DOES NOT PAY is on the page too, flagged, with the "
      "declaration's own reason — the handout prints it, so the statement must",
      [(i["pays"], i["why"]) for i in LAID["items"] if i["rule_id"] == "r-track"],
      [(False, "Tracked for reporting only — does not pay.")])
check("B3 every declared item appears exactly once", len(LAID["items"]), 4)
_EXTRA = ENGINE_ROWS + [{"rule_id": "r-ghost", "label": "Ghost rule", "payout_kind": "flat_per_unit",
                         "tiered": False, "qualifies": True, "matched_lines": 2,
                         "qualifying_units": 2, "payout": 25.0}]
_G = EAD.lay_out(DECLARED, _EXTRA, tier_multiplier=1.0)
check("B4 ★ an EARNED rule the declaration does not describe is REPORTED, never dropped. Money with "
      "no declaration is the one defect this layout can find that neither side could see alone",
      [(u["rule_id"], u["amount"]) for u in _G["undeclared"]], [("r-ghost", 25.0)])
check("B4b …and it is NOT quietly folded into the declared items",
      [i["rule_id"] for i in _G["items"]], ["r-box", "r-acc", "r-home", "r-track"])
check("B5 CONTROL — with no such rule the bucket is empty, not absent (a caller must be able to "
      "render 'nothing undeclared' rather than guess)", LAID["undeclared"], [])

print("\n== C. it reconciles OUT LOUD ==")
# the engine pays base + tiered x multiplier: 80.00 + 150.00 x 1.15 = 252.50
check("C1 the subtotals are split exactly as the engine splits them — what the multiplier scales "
      "and what it does not",
      (LAID["totals"]["base"], LAID["totals"]["tiered"]), (80.0, 150.0))
check("C2 the multiplier is its OWN line, so a rep can read 'subtotal x tier = ' rather than being "
      "shown a product with no factors", LAID["totals"]["tier_multiplier"], 1.15)
check("C3 the declared total is base + tiered x multiplier, to the cent",
      LAID["totals"]["declared"], 252.5)
check("C4 handed the engine's own total, it TIES",
      (EAD.lay_out(DECLARED, ENGINE_ROWS, tier_multiplier=1.15,
                   engine_total=252.5)["ties"]), True)
_OFF = EAD.lay_out(DECLARED, ENGINE_ROWS, tier_multiplier=1.15, engine_total=300.0)
check("C5 ★ and a total that does NOT add up says so, with the difference — never rounded into "
      "agreement, because a statement that cannot be checked is worse than one that admits a gap",
      (_OFF["ties"], _OFF["discrepancy"]), (False, 47.5))
check("C6 a SET-UP FEE is carried as its own line and never blended into an item's amount",
      EAD.lay_out(DECLARED, ENGINE_ROWS, tier_multiplier=1.15, setup_fee=12.0,
                  engine_total=264.5)["ties"], True)
check("C7 with no multiplier supplied nothing is scaled — an unmeasured tier is not a tier of 1.0 "
      "quietly applied, it is simply not applied",
      EAD.lay_out(DECLARED, ENGINE_ROWS)["totals"]["declared"], 230.0)
check("C8 `ties` is None, never True, when no engine total was handed over — a check nobody ran is "
      "not a check that passed",
      EAD.lay_out(DECLARED, ENGINE_ROWS, tier_multiplier=1.15)["ties"], None)

print("\n== D. the module narrates money, it does not price it ==")
import ast as _ast  # noqa: E402

_PATH = os.path.join(HERE, "app/modules/commcalc/earnings_as_declared.py")
_SRC = open(_PATH, encoding="utf-8").read()
_TREE = _ast.parse(_SRC)
# Operators counted from the PARSE TREE, not from the text: prose in a docstring must not be able to
# satisfy or break this check, and a `*` inside an explanatory sentence is prose.
_OPS = [type(n.op).__name__ for n in _ast.walk(_TREE) if isinstance(n, _ast.BinOp)]
check("D1 exactly ONE multiplication in the whole module, and it is by the TIER MULTIPLIER the "
      "engine resolved — no rate, percentage or per-unit price is ever recomputed here",
      _OPS.count("Mult"), 1)
check("D2 it divides nothing: no percentage, rate or average is derived in this module",
      _OPS.count("Div") + _OPS.count("FloorDiv"), 0)
check("D2b …and the one multiplication is on the tier line, where the engine's own factor is applied",
      any("tier" in _ast.unparse(n).lower() or "mult" in _ast.unparse(n).lower()
          for n in _ast.walk(_TREE)
          if isinstance(n, _ast.BinOp) and isinstance(n.op, _ast.Mult)))
check("D3 it reads no client and no table — PURE, so it is testable against fixtures",
      [n for n in ("client", ".table(", "schema(", "execute()")
       if n in "\n".join(_ast.unparse(_TREE).split("\n"))], [])
check("D4 no tenant, carrier or market name appears (RULE TWO)",
      [n for n in ("luxelink", "boost", "cellfonz", "vzone", "chicago")
       if n in _SRC.lower()], [])
check("D5 CONTROL — the operator sweep can see a multiplication. Planted as a parse tree rather "
      "than trusted to be catchable",
      [type(n.op).__name__ for n in _ast.walk(_ast.parse("x = rate * units"))
       if isinstance(n, _ast.BinOp)], ["Mult"])

print("\n== E. negative controls — each check above planted with its own defect ==")
check("E1 B1 goes RED under the PRE-FIX rule (`if payout <= 0: continue`): the declared item the rep "
      "earned nothing on disappears, which is the owner's report replayed",
      [i["rule_id"] for i in LAID["items"]
       if i["amount"] > 0 or not i["pays"]], ["r-box", "r-acc", "r-track"])
check("E2 A2 goes RED if the ENGINE's order is used — it is payout descending, so the plan's first "
      "item lands second",
      [r["rule_id"] for r in ENGINE_ROWS], ["r-acc", "r-box"])
check("E3 the join cannot fall back to the label: a renamed rule keeps its money",
      [(i["units"], i["amount"]) for i in EAD.lay_out(
          DECLARED, [{**ENGINE_ROWS[1], "label": "Something else entirely"}],
          tier_multiplier=1.0)["items"] if i["rule_id"] == "r-box"], [(10, 80.0)])
check("E4 …and a rule_id the declaration does not hold cannot be absorbed by a matching label",
      [u["rule_id"] for u in EAD.lay_out(
          DECLARED, [{**ENGINE_ROWS[1], "rule_id": "r-not-declared"}],
          tier_multiplier=1.0)["undeclared"]], ["r-not-declared"])
check("E5 a declaration with NO items yields no items and no false tie — an empty plan is said, "
      "not implied",
      (lambda z: (z["items"], z["undeclared"], z["totals"]["declared"]))(
          EAD.lay_out({"name": "Empty", "pay_items": [], "no_pay_items": []}, [])),
      ([], [], 0.0))
check("E6 CONTROL — these lookups can fail. A key this proof does not expect is absent",
      "fabricated_total" in LAID["totals"], False)

print("\n" + "=" * 78)
print(f"  {'FAILED: ' + str(len(_FAIL)) if _FAIL else 'OK'} — a rep's earnings are laid out exactly as the plan declares them")
print("=" * 78)
for f in _FAIL:
    print("  FAILED:", f)
sys.exit(1 if _FAIL else 0)
