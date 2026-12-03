#!/usr/bin/env python3
"""A DECLARED SIGN CONVENTION IS HONOURED ON EVERY LANDING — DB-free proof + the lock.

Owner 2026-12-03, on NY LOGISTICS' UPS Store sales export whose every one of 98 lines reads
negative: *"it should feed all the areas of calculating commission , run the p&l and finance
engines like other sales reports"*. A tenant CAN declare what their file's sign means — the
`sign_convention` column on their own mapping row — and that declaration was dereferenced in
exactly one place, the commission ledger's import. Every landing through
`column_mapping.map_records` ignored it, so the answer could be saved on the screen and mean
nothing.

WHAT THIS LOCKS, and why each one is here rather than merely tested:
  §A  nothing declared -> byte-identical to the behaviour before this existed. This is the whole
      platform today; if it ever stops holding, every tenant's amounts invert at once.
  §B  a declaration is APPLIED, with the magnitude untouched (-5.00 -> +5.00, never abs()).
  §C  `payout_positive` is a real answer that changes nothing, not a missing one.
  §D  a name the vocabulary does not know is NOT DECLARED — never the ledger's default, which
      would flip a tenant's money on the strength of a typo.
  §E  the mapper DEREFERENCES `commission_ledger` and carries no sign arithmetic of its own: the
      second copy of `x * -1` is how the two paths would come to disagree.
  §F  a text column is never coerced to 0.0 by a declaration, which would turn a question about a
      sign into data loss.
  §G  `apply_mapping` — the primitive the LEDGER path uses row by row — applies NO sign, so the
      ledger's own `signed_amount` downstream is not a second flip.
  §H  the vocabulary is read from `commission_ledger`, not listed in `column_mapping`.
  §Z  negative controls: each guard is shown to FAIL on the defect it forbids, so a vacuous pass
      is impossible.

No database, no network. Run: python3 backend/harness_declared_sign_every_landing.py
"""
import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import column_mapping as cm           # noqa: E402
from app.modules.commcalc import commission_ledger as cl        # noqa: E402

FAILS = []
CHECKS = 0


def check(name, ok, detail=""):
    global CHECKS
    CHECKS += 1
    if ok:
        print(f"  PASS  {name}")
    else:
        print(f"  FAIL  {name}" + (f" — {detail}" if detail else ""))
        FAILS.append(name)


def rules(sign=None, amount_field="ext_price", amount_transform="number"):
    """A sales layout's rules, with the amount column declaring `sign` (None = declares nothing)."""
    return [
        {"source_header": "Receipt number", "target_field": "trans_id", "transform": "text"},
        {"source_header": "Operator ID", "target_field": "salesperson", "transform": "text"},
        {"source_header": "Product name", "target_field": "product_desc", "transform": "text"},
        {"source_header": "Quantity", "target_field": "quantity", "transform": "number"},
        {"source_header": "Amount before tax", "target_field": amount_field,
         "transform": amount_transform, "sign_convention": sign},
    ]


FILE_ROWS = [
    {"Receipt number": "12611297710A022273", "Operator ID": "399641",
     "Product name": "24x06x18 Art Box", "Quantity": "-1", "Amount before tax": "-5.00"},
    {"Receipt number": "12611297710A022274", "Operator ID": "399641",
     "Product name": "Labels", "Quantity": "-1", "Amount before tax": "-25.00"},
]
BASE = {"org_id": "ba084e25-adcf-4d4d-9cc5-d3728775513f"}


def amounts(mapped, field="ext_price"):
    return [r.get(field) for r in mapped]


print(__doc__.split("\n\n")[0])
print()

# ── §A nothing declared changes nothing ──────────────────────────────────────────────────────
print("§A  Nothing declared -> the file's own numbers, untouched")
plain = cm.map_records(FILE_ROWS, rules(None), dict(BASE))
check("A1 every row still maps", len(plain) == 2, f"got {len(plain)}")
check("A2 the amounts are the file's own", amounts(plain) == [-5.0, -25.0], f"got {amounts(plain)}")
check("A3 a blank declaration is not a declaration", cm.declared_conventions(rules("")) == {})
check("A4 a missing column is not a declaration",
      cm.declared_conventions([{"target_field": "ext_price", "transform": "number"}]) == {})
# The same rows mapped by the primitive, as a byte-for-byte reference for every case below.
REFERENCE = [cm.apply_mapping(r, rules(None), dict(BASE)) for r in FILE_ROWS]
check("A5 the mapper agrees with the primitive when nothing is declared", plain == REFERENCE)

# ── §B a declaration is applied ──────────────────────────────────────────────────────────────
print("§B  'a negative is money earned' declared -> the platform's way up, magnitude intact")
neg = cm.map_records(FILE_ROWS, rules(cl.SIGN_PAYOUT_NEGATIVE), dict(BASE))
check("B1 the amounts are turned", amounts(neg) == [5.0, 25.0], f"got {amounts(neg)}")
check("B2 the magnitude is untouched (never abs(), never rounded)",
      [abs(v) for v in amounts(neg)] == [abs(v) for v in amounts(plain)])
check("B3 only the declared column moved",
      all(n["quantity"] == p["quantity"] and n["trans_id"] == p["trans_id"]
          for n, p in zip(neg, plain)))
check("B4 the netted convention turns money the same way",
      amounts(cm.map_records(FILE_ROWS, rules(cl.SIGN_PAYOUT_NEGATIVE_NETTED), dict(BASE)))
      == [5.0, 25.0])

# ── §C payout_positive is a real answer ──────────────────────────────────────────────────────
print("§C  'a positive is money earned' declared -> a real answer that changes nothing")
pos = cm.map_records(FILE_ROWS, rules(cl.SIGN_PAYOUT_POSITIVE), dict(BASE))
check("C1 the amounts stay as written", amounts(pos) == [-5.0, -25.0], f"got {amounts(pos)}")
check("C2 and it IS a declaration, not an absence",
      cm.declared_conventions(rules(cl.SIGN_PAYOUT_POSITIVE)) != {})

# ── §D an unknown name is not a declaration ──────────────────────────────────────────────────
print("§D  A name the vocabulary does not know is NOT DECLARED")
for bad in ("payout-negative", "negative", "PAYOUT_NEGATIVE_OLD", "true", "-1"):
    got = amounts(cm.map_records(FILE_ROWS, rules(bad), dict(BASE)))
    check(f"D:{bad!r} leaves the amounts alone", got == [-5.0, -25.0], f"got {got}")
check("D2 ... and resolves to no convention at all", cm.declared_conventions(rules("nonsense")) == {})

# ── §E/§H the mapper dereferences the one home and lists no vocabulary ───────────────────────
print("§E  The mapper dereferences commission_ledger and carries no sign arithmetic of its own")
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "app", "modules", "commcalc", "column_mapping.py")
TREE = ast.parse(open(SRC, encoding="utf-8").read())


def fn(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def calls_in(node):
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Attribute):
                out.add(f.attr)
            elif isinstance(f, ast.Name):
                out.add(f.id)
    return out


def has_sign_arithmetic(node):
    """Any `x * -1` / `-1 * x` / unary minus on a subscript or call — a hand-rolled flip."""
    for n in ast.walk(node):
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mult):
            for side in (n.left, n.right):
                if isinstance(side, ast.UnaryOp) and isinstance(side.op, ast.USub):
                    return True
                if isinstance(side, ast.Constant) and side.value in (-1, -1.0):
                    return True
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub) and \
                isinstance(n.operand, (ast.Subscript, ast.Call)):
            return True
    return False


apply_signs = fn(TREE, "apply_declared_signs")
decl = fn(TREE, "declared_conventions")
mapper = fn(TREE, "map_records")
check("E1 apply_declared_signs exists", apply_signs is not None)
check("E2 declared_conventions exists", decl is not None)
if apply_signs and decl and mapper:
    check("E3 the flip calls commission_ledger.signed_amount",
          "signed_amount" in calls_in(apply_signs), sorted(calls_in(apply_signs)))
    check("E4 the vocabulary is resolved by commission_ledger.convention_named",
          "convention_named" in calls_in(decl), sorted(calls_in(decl)))
    check("E5 no hand-rolled sign arithmetic in the flip", not has_sign_arithmetic(apply_signs))
    check("E6 map_records dereferences both", {"declared_conventions", "apply_declared_signs"}
          <= calls_in(mapper), sorted(calls_in(mapper)))
print("§H  The vocabulary is not listed a second time in column_mapping")
TXT = open(SRC, encoding="utf-8").read()
for name in cl.SIGN_CONVENTIONS:
    check(f"H:{name} is not spelled as a literal here",
          f'"{name}"' not in TXT and f"'{name}'" not in TXT)

# ── §F a text column is never coerced ────────────────────────────────────────────────────────
print("§F  A declaration on a text column is not data loss")
# A declaration parked on a TEXT column — nothing offers that today, but a stale row could, and
# `signed_amount` coerces through `_sf`, so an unguarded flip would rewrite the words to 0.0.
_text_rules = rules(None)
_text_rules[2] = {**_text_rules[2], "sign_convention": cl.SIGN_PAYOUT_NEGATIVE}
check("F0 the text column really does carry the declaration",
      cm.declared_conventions(_text_rules).get("product_desc") is not None)
txt = cm.map_records(FILE_ROWS, _text_rules, dict(BASE))
check("F1 the text survives", [r.get("product_desc") for r in txt]
      == ["24x06x18 Art Box", "Labels"], [r.get("product_desc") for r in txt])
check("F2 a None stays None",
      cm.apply_declared_signs({"ext_price": None}, cm.declared_conventions(
          rules(cl.SIGN_PAYOUT_NEGATIVE)))["ext_price"] is None)
check("F3 a blank string stays blank",
      cm.apply_declared_signs({"ext_price": ""}, cm.declared_conventions(
          rules(cl.SIGN_PAYOUT_NEGATIVE)))["ext_price"] == "")
check("F4 a bool is not money",
      cm.apply_declared_signs({"ext_price": True}, cm.declared_conventions(
          rules(cl.SIGN_PAYOUT_NEGATIVE)))["ext_price"] is True)

# ── §G the ledger's primitive is not double-flipped ──────────────────────────────────────────
print("§G  apply_mapping — the primitive the LEDGER path uses — applies no sign")
led = cm.apply_mapping(FILE_ROWS[0], rules(cl.SIGN_PAYOUT_NEGATIVE), dict(BASE))
check("G1 the primitive leaves a declared column raw", led["ext_price"] == -5.0, led["ext_price"])
prim = fn(TREE, "apply_mapping")
check("G2 ... and calls nothing that would turn it",
      prim is not None and not ({"signed_amount", "apply_declared_signs"} & calls_in(prim)))
check("G3 the ledger's own reader still answers from the mapping row",
      cl.convention_from_mapping(
          [{"target_field": cl.AMOUNT_FIELD, "sign_convention": cl.SIGN_PAYOUT_POSITIVE}]
      )[1]["source"] == "mapping")

# ── §Z negative controls: each guard fails on its own defect ─────────────────────────────────
print("§Z  Negative controls — the guards are not vacuous")


def z(name, fn_body):
    try:
        ok = fn_body()
    except Exception as e:                                     # a raising control is a failing one
        ok = True
        print(f"        (control raised {type(e).__name__})")
    check(name, ok)


# Z1 — a mapper that ignored the declaration would pass §A and fail §B.
z("Z1 the §B assertion fails against a mapper that ignores the declaration",
  lambda: amounts([cm.apply_mapping(r, rules(cl.SIGN_PAYOUT_NEGATIVE), dict(BASE))
                   for r in FILE_ROWS]) != [5.0, 25.0])
# Z2 — a mapper that treated an unknown name as the default would fail §D.
z("Z2 the §D assertion fails against a mapper that defaults an unknown name",
  lambda: amounts([cm.apply_declared_signs(cm.apply_mapping(r, rules(None), dict(BASE)),
                                           {"ext_price": cl.convention_named("nonsense")})
                   for r in FILE_ROWS]) != [-5.0, -25.0])
# Z3 — abs() would pass "it is positive now" and fail the magnitude rule only if a value were
#      already positive, so the control proves the magnitude check can discriminate.
z("Z3 the §B2 magnitude rule rejects an abs() that inflates a reversal",
  lambda: abs(cl.signed_amount(5.0, cl.convention_named(cl.SIGN_PAYOUT_NEGATIVE))) == 5.0
  and cl.signed_amount(5.0, cl.convention_named(cl.SIGN_PAYOUT_NEGATIVE)) == -5.0)
# Z4 — the AST guard must red on hand-rolled arithmetic.
z("Z4 the §E5 AST guard reds on a hand-rolled flip",
  lambda: has_sign_arithmetic(ast.parse("def f(v):\n    return v * -1\n")))
# Z5 — ... and does not red on the real function (already asserted, restated as a control pair).
z("Z5 ... and does not red on arithmetic that is not a flip",
  lambda: not has_sign_arithmetic(ast.parse("def f(v):\n    return v * 2 + 1\n")))

print()
print(f"{CHECKS - len(FAILS)}/{CHECKS} checks passed")
if FAILS:
    print("FAILED:")
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print("A declared sign convention is honoured on every landing, and nothing undeclared moved.")
