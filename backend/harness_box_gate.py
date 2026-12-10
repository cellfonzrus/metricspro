"""PROOF + BUILD LOCK — WHICH SALE LINES ARE A BOX is a declaration with a FIELD, and the fit of
that declaration is MEASURED, never assumed (index §COMMCALC-115).

THE DEFECT THIS EXISTS FOR, measured live on 2026-12-09. "Is this sale line a phone / a box" was
answered by matching one declared list of values against ONE HARD-WIRED ROW FIELD, the POS
`department` column. That is a house assumption about every tenant's feed shape, and it is false:

  · Vzone's feed carries the SINGLE department value `Activations (Price Sheet)` on all 57,153 of its
    rows. Its phone identity lives in a `>>`-delimited CATEGORY PATH. So its declaration — which was
    a verbatim copy of another tenant's three POS labels — matched ZERO lines, and **3,805 real phone
    lines worth $3,854,265.89 read as "no phone sold", in silence.**
  · The ONE DEVICE CLASSIFIER (`installment_category`) already named every one of those lines
    correctly (phone / tablet / watch, and `None` for rate plans, financing rows and BYOD). Only the
    department gate threw the answer away before the classifier ever ran.

TWO FAILURES, AND THE SECOND IS THE CLASS. The first is "a department list cannot express this
tenant's feed". The second is worse and is why the existing `box_departments_declared` fix could not
catch it: **Vzone HAD a declaration, so `basis == DECLARED` passed and every surface trusted it.**
A declaration nobody measures against the feed is not a declaration — presence of a mapping is not
evidence that it works, and ZERO IS A PLAUSIBLE-LOOKING ANSWER, which is why this class hides.

SO THE FIX IS TWO FACTS, BOTH DECLARED AND BOTH DEREFERENCED:
  1. WHICH FIELD (and match operator) the gate reads — `accessory_config.box_gate_field` /
     `box_gate_op`, resolved in `router._accessory_config` beside the values it already resolves.
  2. WHAT THE DECLARATION ACTUALLY MATCHES on that tenant's own rows — `measure_fit`, surfaced on the
     mapping screen, so a mapping that fits nothing cannot be saved in silence.

RULE TWO. No tenant's department, category or carrier spelling appears in this file as a VALUE that
code matches on; the live strings below are FIXTURE DATA for the regression, which is the permitted
kind (CLAUDE.md: fixture data about a feed is not a declaration).

Run: `cd backend && python3 harness_box_gate.py`
DB-FREE. No client, no network, no environment — drive it under `env -i`.
"""
import inspect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import device_vocabulary as dv      # noqa: E402
from app.modules.commcalc.installment_category import effective_rules  # noqa: E402

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else f"{name}  [{detail}]")


def src(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def code_only(text):
    """`text` with comments and docstrings removed, so an ABSENCE check reads CODE and not PROSE.

    This house has twice shipped a lock that a passing mention in a comment could trip or satisfy
    (index: a lock that reads prose is not a lock). Every mention of the house fallback in the home
    below is a REFERENCE to where it lives, which is the documentation the design fix wants; only an
    actual second copy in code is the failure.
    """
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "#":                                   # line comment to EOL
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith(('"""', "'''"), i):        # docstring / block string
            q = text[i:i + 3]
            j = text.find(q, i + 3)
            i = n if j < 0 else j + 3
        elif ch in "\"'":                               # a real string literal is CODE — keep it
            q, j = ch, i + 1
            while j < n and text[j] != q:
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:min(j + 1, n)])
            i = min(j + 1, n)
        else:
            out.append(ch)
            i += 1
    return "".join(out)


HERE = os.path.dirname(os.path.abspath(__file__))
DV = os.path.join(HERE, "app", "modules", "commcalc", "device_vocabulary.py")
ROUTER = os.path.join(HERE, "app", "modules", "commcalc", "router.py")

# ── FIXTURE: the live feed shapes, measured 2026-12-09 from production ───────────────────────────
# Four tenants, each with its OWN feed shape. This is the cross-tenant test the 2026-10-30 owner
# directive requires: every tenant's shape must produce that tenant's answer, and no tenant's
# declaration may leak into another's read.
VZONE_DEPT = "Activations (Price Sheet)"
VZONE_ROWS = [
    # (category, product_desc, serial, what a human says it is)
    (">> Activations (Price Sheet) >> Verizon Wireless >> Cellular Equipment >> SmartPhones >> "
     "Android >> Samsung Smartphones", "SAMSUNG GALAXY S25 ULTRA 256 GB TITANIUM GRAY",
     "354474490063822", "phone"),
    (">> Activations (Price Sheet) >> Verizon Wireless >> Cellular Equipment >> SmartPhones >> "
     "Apple >> Apple Smartphones", "APPLE IPHONE 16 PRO MAX 512GB DESERT TITANIUM",
     "356864562124148", "phone"),
    (">> Activations (Price Sheet) >> Verizon Wireless >> Cellular Equipment >> Basic Phones >> "
     "Other Basic", "TAKUMI ETALK", "354834103286542", "phone"),
    (">> Activations (Price Sheet) >> Verizon Wireless >> Cellular Equipment >> Pull Through >> "
     "Tablets >> Apple Tablets", "APPLE IPAD A16 11.0 128GB SILVER (2025)",
     "357879857610576", "tablet"),
    # …and the lines that must NOT become boxes, which is half of why the gate matters.
    (">> Activations (Price Sheet) >> Verizon Wireless >> Rate Plans",
     "New Activation Rate Plan", "", "not a box"),
    (">> Activations (Price Sheet) >> Verizon Wireless >> Integration SKUs >> Installment Offset",
     "Device Payment Agreement Financed Amount", "", "not a box"),
    (">> Activations (Price Sheet) >> Verizon Wireless >> Rate Plan Rebates",
     "DPA Upgrade iPhone (Rate Plan Rebate)", "", "not a box"),
]
VZONE_RULES = effective_rules([
    {"category_key": "watch", "match_field": "category", "match_op": "contains",
     "match_value": "wearables", "priority": 25, "is_active": True},
])

# NY LOGISTICS — a UPS Store. Its departments are packaging and shipping, and one of them contains
# the WORD "box" while being a shipping carton. Zero phones is the right answer here, and it must be
# reached by a declaration rather than by inheriting another tenant's words.
UPS_DEPTS = ["Packaging Material", "Store Packing", "Mailers", "Print", "UPS Domestic",
             "Poly Merchandise Bags", "Boxes over 20 inches", "Corporate Accounts",
             "Specialty Paper"]

HOUSE_DEPTS = ["Android - XP", "IPHONE - XP", "TABLET - XP"]
LUXE_DEPTS = HOUSE_DEPTS + ["BrandedHandset", "Handset"]


def vz_row(cat, pd, ser):
    return {"department": VZONE_DEPT, "category": cat, "product_desc": pd,
            "serial_1": ser, "serial": ser}


# ══ A. THE GATE TAKES A FIELD, AND THE FIELD IS A REQUIRED DECLARATION ══════════════════════════
sig = inspect.signature(dv.is_box_line) if hasattr(dv, "is_box_line") else None
ok("a1 there is a gate that asks WHICH FIELD to read (`is_box_line`)", sig is not None,
   "device_vocabulary.is_box_line is missing — the gate is still hard-wired to `department`")

if sig is not None:
    params = list(sig.parameters.values())
    ok("a2 its `field` is declared by the caller, never defaulted to one feed's shape",
       "field" in sig.parameters
       and sig.parameters["field"].default is inspect.Parameter.empty,
       f"field default = {sig.parameters['field'].default if 'field' in sig.parameters else 'ABSENT'}")
    ok("a3 …and so is the match operator",
       "op" in sig.parameters and sig.parameters["op"].default is inspect.Parameter.empty,
       f"op default = {sig.parameters['op'].default if 'op' in sig.parameters else 'ABSENT'}")
    ok("a4 the values stay required too (the §COMMCALC-49.10 signature survives)",
       any(p.default is inspect.Parameter.empty and p.name in ("values", "departments")
           for p in params))

# ══ B. THE ALLOWED FIELDS ARE AN ALLOWLIST OVER THE ONE CLASSIFIER'S OWN FIELD VOCABULARY ═══════
ok("b1 the gate declares which fields may be gated on", hasattr(dv, "GATE_FIELDS"),
   "no GATE_FIELDS allowlist — a typo'd field name would silently match nothing")
if hasattr(dv, "GATE_FIELDS"):
    ok("b2 `department` is among them (every tenant but one gates on it today)",
       "department" in dv.GATE_FIELDS)
    ok("b3 …and so is the category path, which is the shape that exposed this",
       "category" in dv.GATE_FIELDS)
    ok("b4 the allowlist is a closed PLATFORM vocabulary, not a tenant's words — every entry is a "
       "row FIELD NAME the one classifier already reads",
       all(re.fullmatch(r"[a-z_]+", f) for f in dv.GATE_FIELDS),
       f"{sorted(dv.GATE_FIELDS)}")
ok("b5 the operators are an allowlist too", hasattr(dv, "GATE_OPS"))
if hasattr(dv, "GATE_OPS"):
    ok("b6 `equals` is the house operator (what every tenant does today) and `contains` exists for "
       "a path-shaped field",
       "equals" in dv.GATE_OPS and "contains" in dv.GATE_OPS, f"{sorted(dv.GATE_OPS)}")

# ══ C. THE REGRESSION — VZONE'S 3,805 PHONES STOP READING AS ZERO ═══════════════════════════════
# This is the reported defect, reproduced on the real feed shape. It must be RED before the fix.
if sig is not None and hasattr(dv, "GATE_FIELDS"):
    # today's declaration: the house labels on the `department` field → matches nothing
    today = [r for r in VZONE_ROWS
             if dv.is_box_line(vz_row(r[0], r[1], r[2]), HOUSE_DEPTS,
                               field="department", op="equals")]
    ok("c1 REGRESSION: the OLD shape (house labels on `department`) still reads ZERO boxes for this "
       "tenant — the defect, reproduced", len(today) == 0, f"matched {len(today)}")

    # the declaration this tenant can now make: the equipment subtree on the `category` path
    declared = dv.is_box_line
    gated = [r for r in VZONE_ROWS
             if declared(vz_row(r[0], r[1], r[2]), ["Cellular Equipment"],
                         field="category", op="contains")]
    ok("c2 FIXED: declaring the equipment subtree on the category path gates in exactly the "
       "equipment lines", len(gated) == 4, f"gated {len(gated)} of an expected 4")
    ok("c3 …and gates OUT the rate plans, the financing rows and the rebates, which are the "
       "majority of this feed", all(r[3] != "not a box" for r in gated),
       f"{[r[1] for r in gated if r[3] == 'not a box']}")

    # …and the one classifier then names each gated line, which it already did correctly
    named = {}
    for cat, pd, ser, want in VZONE_ROWS:
        row = vz_row(cat, pd, ser)
        named[pd] = dv.box_class_of(row, ["Cellular Equipment"], VZONE_RULES,
                                    field="category", op="contains")
    ok("c4 the gated lines are then NAMED by the one classifier, not by a second one",
       named.get("APPLE IPHONE 16 PRO MAX 512GB DESERT TITANIUM") == "phone"
       and named.get("APPLE IPAD A16 11.0 128GB SILVER (2025)") == "tablet",
       f"{named}")
    ok("c5 a line outside the gate is still the empty string, so an `in` rule cannot match it",
       named.get("New Activation Rate Plan") == dv.NOT_A_BOX_DEPARTMENT, f"{named}")

# ══ D. CROSS-TENANT — EVERY TENANT'S SHAPE GIVES THAT TENANT'S ANSWER, AND NONE LEAKS ═══════════
if sig is not None:
    # the three department-shaped tenants keep working BYTE-IDENTICALLY on the default field
    ok("d1 the house tenant's own labels still gate on `department`",
       dv.is_box_line({"department": "Android - XP"}, HOUSE_DEPTS, field="department", op="equals")
       and not dv.is_box_line({"department": "Bill Payments"}, HOUSE_DEPTS,
                              field="department", op="equals"))
    ok("d2 a second tenant's OWN words gate in its own handsets…",
       dv.is_box_line({"department": "BrandedHandset"}, LUXE_DEPTS, field="department", op="equals")
       and dv.is_box_line({"department": "Handset"}, LUXE_DEPTS, field="department", op="equals"))
    ok("d3 …and that tenant's words NEVER gate in anything on the house tenant's declaration "
       "(no vocabulary leak between tenants)",
       not dv.is_box_line({"department": "BrandedHandset"}, HOUSE_DEPTS,
                          field="department", op="equals"))
    ok("d4 a tenant that declared NOTHING identifies NOTHING, whatever the field",
       not any(dv.is_box_line({"department": d, "category": d}, [], field=f, op="equals")
               for d in UPS_DEPTS for f in ("department", "category")))
    ok("d5 a shipping carton is not a device box — a declaration-free tenant whose departments "
       "contain the WORD box still counts none",
       not any(dv.is_box_line({"department": d}, [], field="department", op="contains")
               for d in UPS_DEPTS))

# ══ E. THE FIT IS MEASURED, WHICH IS THE CLASS THIS FIXES ═══════════════════════════════════════
ok("e1 there is a way to MEASURE what a declaration matches on real rows", hasattr(dv, "measure_fit"),
   "no measure_fit — presence of a declaration would again stand in for evidence it works")
if hasattr(dv, "measure_fit"):
    rows = [vz_row(c, p, s) for c, p, s, _ in VZONE_ROWS]
    bad = dv.measure_fit(rows, HOUSE_DEPTS, field="department", op="equals")
    good = dv.measure_fit(rows, ["Cellular Equipment"], field="category", op="contains")
    ok("e2 a declaration that fits NOTHING reports zero matched out of the rows it saw",
       bad.get("matched") == 0 and bad.get("rows") == len(rows), f"{bad}")
    ok("e3 …and says so in words a human can act on, rather than returning a bare zero",
       bool(str(bad.get("message") or "").strip()), f"{bad}")
    ok("e4 a declaration that fits reports what it matched",
       good.get("matched") == 4, f"{good}")
    ok("e5 the measurement offers the UNMATCHED values, so the operator can see what to declare",
       bool(bad.get("unmatched_examples")), f"{bad}")
    ok("e6 the fit is reported per declared VALUE too, so one dead entry in a working list is "
       "visible rather than hidden by the others",
       isinstance(good.get("by_value"), dict) and "Cellular Equipment" in (good.get("by_value") or {}),
       f"{good.get('by_value')}")
    ok("e7 a fit measured over NO rows is not a failing fit — it is unmeasurable, and says so",
       (dv.measure_fit([], HOUSE_DEPTS, field="department", op="equals") or {}).get("matched") is None)

# ══ F. LOCKS — the fix cannot un-wire, and the default cannot come back ══════════════════════════
_dv = src(DV)
ok("f1 no tenant's POS department spelling appears in the home as a matched VALUE",
   not re.search(r"['\"](?:Android - XP|IPHONE - XP|TABLET - XP|BrandedHandset|Handset)['\"]", _dv),
   "a department literal is back in device_vocabulary")
ok("f2 the gate reads the field it was GIVEN — it may not name a row field as a literal fallback",
   not re.search(r"\.get\(\s*['\"]department['\"]\s*\)\s*(?:or|if)", _dv),
   "a `department` literal is being used as a fallback field")
if hasattr(dv, "GATE_FIELDS"):
    ok("f3 the allowlist is dereferenced by the gate, not re-spelled inside it",
       "GATE_FIELDS" in _dv and _dv.count("GATE_FIELDS") >= 2)
_rt = src(ROUTER)
ok("f4 the resolver exposes the declared FIELD beside the declared values, so a caller gets both "
   "facts from ONE read",
   "box_gate_field" in _rt and "box_gate_op" in _rt,
   "router._accessory_config does not resolve the gate field — callers would have to guess it")
ok("f5 …and still exposes the pre-fallback declaration the pay path reads (§COMMCALC-49.10 stands)",
   "box_departments_declared" in _rt)
ok("f6 the house fallback keeps its ONE home in the router and gains no second copy",
   "_BOX_DEPTS" not in code_only(_dv) and _rt.count("_BOX_DEPTS = ") == 1,
   "device_vocabulary now holds a second copy of the house fallback in CODE")
_eng = code_only(src(os.path.join(HERE, "app", "modules", "commcalc", "commission_engine.py")))
ok("f7 the production caller asks the org for the WHOLE declaration and passes the field through to "
   "the gate — this is where un-wiring would cost money",
   "declared_box_gate(" in _eng
   and re.search(r"box_class_of\((?:[^()]|\([^()]*\))*field\s*=", _eng) is not None,
   "commission_engine calls box_class_of without passing the org's declared gate field")
ok("f8 the measured fit is REACHABLE from an endpoint, or the screen cannot show it",
   "measure_fit" in _rt, "no caller of measure_fit in the router")

print(f"\n{'=' * 78}")
for f in FAIL:
    print(f"  ✗ {f}")
print(f"  PASS {len(PASS)} / {len(PASS) + len(FAIL)}")
print(f"{'=' * 78}")
sys.exit(1 if FAIL else 0)
