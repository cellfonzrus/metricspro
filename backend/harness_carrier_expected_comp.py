#!/usr/bin/env python3
"""PROOF + BUILD LOCK — ONE declared home for "what should the carrier pay US" (index §COMMCALC-130).

OWNER ASK 2026-12-15: a place where the expected commission is set up for each carrier, for every
product that carrier has, *"and the same should be back wired into boost without changing anything so
the data does not move on the boost front"*.

THAT LAST CLAUSE IS A MEASURABLE CLAIM, NOT A REASSURANCE, so §B measures it. The 20 live rows of the
house org's rate card are pinned below as a fixture — READ FROM PRODUCTION ON 2026-12-15 through the
read-only REST API — and replayed through BOTH the retired reader's semantics (reproduced here
verbatim as the oracle) and the new one home, over an EXHAUSTIVE cross-product of every payment
component present x {declared categories, an UNDECLARED category, no category} x as-of dates
straddling every effective_date in the fixture. Every cell must return an IDENTICAL float, or an
identical None. Not "close": identical.

WHAT THIS LOCKS:
  §A  the class: a rate could not say which carrier owed it or which product it was for.
  §B  BYTE-IDENTICAL — the exhaustive replay of the live rows through both readers.
  §C  the other tenant does not move either: LuxeLink's one live row still resolves to NOTHING under
      the compatible read. That row is DEAD and it is REPORTED, not fixed here.
  §D  the DEREFERENCE still happens — the engine asks this module and keeps no filter of its own, and
      no second reader of the legacy card exists in the backend.
  §E  the product vocabulary REUSES the device classifier's spelling instead of coining a second one.
  §F  a tenant's declaration is a REQUIRED argument with no house words behind it, and nothing
      declared is reported in words.
  §G  NULL means ANY, on all three dimensions, and a dated declaration needs a date.
  §H  a NEGATIVE CONTROL, so a vacuous pass is visible.

Stdlib only, DB-free. Run: python3 backend/harness_carrier_expected_comp.py
"""
import sys, os, re
from datetime import date
from itertools import product as xprod

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.commcalc import carrier_expected_comp as cec           # noqa: E402
from app.modules.commcalc import installment_category as icat           # noqa: E402

P = F = 0


def ck(label, cond, extra=""):
    global P, F
    if cond:
        P += 1
        print("  ok   %s" % label)
    else:
        F += 1
        print("  FAIL %s %s" % (label, extra))


# ── THE LIVE FIXTURE ─────────────────────────────────────────────────────────────────────────────
# commcalc.comp_rates, org 00000000-0000-0000-0000-000000000001, READ FROM PRODUCTION 2026-12-15 in
# id order — which is the order that matters, because `max()` keeps the FIRST of equal keys and two
# of these rows tie on effective_date (see the DEFECTS note below). Verbatim; nothing normalised.
LIVE_HOUSE_ROWS = [
    {"id": 1,  "comp_type": "NAB",   "rate_type": "pct_mrc", "value": 0.2,   "duration_months": 6,    "plan_category": "phone",  "effective_date": "2026-03-17"},
    {"id": 2,  "comp_type": "NAB",   "rate_type": "pct_mrc", "value": 0.1,   "duration_months": 6,    "plan_category": "tablet", "effective_date": "2026-03-17"},
    {"id": 3,  "comp_type": "MI",    "rate_type": "pct_mrc", "value": 0.1,   "duration_months": None, "plan_category": "phone",  "effective_date": "2026-03-17"},
    {"id": 4,  "comp_type": "MI",    "rate_type": "pct_mrc", "value": 0.1,   "duration_months": None, "plan_category": "tablet", "effective_date": "2026-03-17"},
    {"id": 5,  "comp_type": "SSLB",  "rate_type": "pct_mrc", "value": 0.1,   "duration_months": 6,    "plan_category": "phone",  "effective_date": "2026-03-17"},
    {"id": 6,  "comp_type": "SSLB",  "rate_type": "pct_mrc", "value": 0.05,  "duration_months": 6,    "plan_category": "tablet", "effective_date": "2026-03-17"},
    {"id": 7,  "comp_type": "BRB",   "rate_type": "pct_mrc", "value": 0.05,  "duration_months": 6,    "plan_category": "phone",  "effective_date": "2026-03-17"},
    {"id": 8,  "comp_type": "BRB",   "rate_type": "pct_mrc", "value": 0.025, "duration_months": 6,    "plan_category": "tablet", "effective_date": "2026-03-17"},
    {"id": 9,  "comp_type": "DUPGB", "rate_type": "pct_mrc", "value": 0.1,   "duration_months": 6,    "plan_category": "phone",  "effective_date": "2026-03-17"},
    {"id": 10, "comp_type": "ATUMI", "rate_type": "pct_mrc", "value": 0.05,  "duration_months": None, "plan_category": "phone",  "effective_date": "2026-03-17"},
    {"id": 11, "comp_type": "ISDFB", "rate_type": "pct_mrc", "value": 0.2,   "duration_months": 6,    "plan_category": "phone",  "effective_date": "2026-03-17"},
    {"id": 12, "comp_type": "ISDFB", "rate_type": "pct_mrc", "value": 0.1,   "duration_months": 6,    "plan_category": "tablet", "effective_date": "2026-03-17"},
    {"id": 13, "comp_type": "SIMCR", "rate_type": "flat",    "value": 2.5,   "duration_months": 1,    "plan_category": None,     "effective_date": "2026-03-17"},
    {"id": 14, "comp_type": "BYOD_SPIFF_UNL",      "rate_type": "flat", "value": 10.0, "duration_months": None, "plan_category": None, "effective_date": "2026-05-19"},
    {"id": 15, "comp_type": "BYOD_SPIFF_UNL_PLUS", "rate_type": "flat", "value": 12.5, "duration_months": None, "plan_category": None, "effective_date": "2026-05-19"},
    {"id": 16, "comp_type": "BYOD_SPIFF_UNL_PREM", "rate_type": "flat", "value": 15.0, "duration_months": None, "plan_category": None, "effective_date": "2026-05-19"},
    {"id": 17, "comp_type": "TRADE_IN_SPIFF",      "rate_type": "flat", "value": 25.0, "duration_months": 1,    "plan_category": None, "effective_date": "2026-06-04"},
    {"id": 18, "comp_type": "PLUG_SPIFF",          "rate_type": "flat", "value": 5.0,  "duration_months": 1,    "plan_category": None, "effective_date": "2026-06-04"},
    {"id": 20, "comp_type": "BYOD_SPIFF_UNL_PREM", "rate_type": "flat", "value": 15.0, "duration_months": None, "plan_category": None, "effective_date": "2026-05-19"},
    {"id": 21, "comp_type": "PLUG_SPIFF",          "rate_type": "flat", "value": 25.0, "duration_months": 1,    "plan_category": None, "effective_date": "2026-06-04"},
]

# The other tenant's ONE live row, same read. It is DEAD on arrival and §C proves this change does not
# quietly revive it: `plan_category = 'all'` matches nothing, because the compatible rule matches a
# category only when the row's category is NULL or EQUAL, and the caller's category is only ever one
# of the classifier's own words. REPORTED, not fixed — reviving it would start sizing claims at 75% of
# MRC on a tenant whose expected side has never priced a single claim, which is a money move.
LIVE_OTHER_TENANT_ROWS = [
    {"id": 23, "comp_type": "NAB", "rate_type": "pct_mrc", "value": 0.75, "duration_months": 2,
     "plan_category": "all", "effective_date": "2026-06-29"},
]

# DEFECTS VISIBLE IN THE FIXTURE ITSELF, reported in §COMMCALC-130 and NOT repaired by this change:
#   · ids 18 and 21 are the SAME component on the SAME effective_date with DIFFERENT values ($5.00
#     and $25.00), and ids 16 and 20 are a byte-identical duplicate pair. `max()` keeps the first of
#     equal keys, and the live select carries NO `order by`, so which of the two $-values applies is
#     decided by whatever order PostgREST happened to return. The new keyed home's unique index makes
#     the pair IMPOSSIBLE to store, which is why the optional backfill cannot copy both and asks for
#     a decision instead of making one.
#   · 7 of the 20 components are read by nobody: the engine only ever asks for NAB, SSLB, BRB, DUPGB,
#     ISDFB, MI, ATUMI and SIMCR.
# Both are findings about live data, REPORTED rather than "fixed" by code that hides them.

DECLARED_CATEGORIES = ("phone", "tablet")      # everything `_plan_category` can ever return
UNDECLARED_CATEGORY = "watch"                  # a real device class the card declares no rate for
AS_OF_DATES = [
    date(2026, 1, 1),    # before every declaration
    date(2026, 3, 16), date(2026, 3, 17), date(2026, 3, 18),   # straddling 2026-03-17
    date(2026, 5, 18), date(2026, 5, 19), date(2026, 5, 20),   # straddling 2026-05-19
    date(2026, 6, 3),  date(2026, 6, 4),  date(2026, 6, 5),    # straddling 2026-06-04
    date(2026, 6, 28), date(2026, 6, 29), date(2026, 6, 30),   # straddling the other tenant's row
    date(2026, 12, 15), date(2030, 1, 1),                      # today, and far past every row
]


def retired_get_rate(comp_type, plan_cat, as_of, rates):
    """THE ORACLE — `discrepancy_engine._get_rate` as it stood before this change, reproduced
    verbatim from git so the comparison is against the real retired semantics and not a paraphrase."""
    cands = [
        r for r in rates
        if r["comp_type"] == comp_type
        and (r["plan_category"] is None or r["plan_category"] == plan_cat)
        and date.fromisoformat(r["effective_date"]) <= as_of
    ]
    if not cands:
        return None
    return float(max(cands, key=lambda r: r["effective_date"])["value"])


# ── §A  the class this fixes ─────────────────────────────────────────────────────────────────────
print("\n§A  the class: a rate that cannot say which carrier owes it")
_legacy = cec.adapt_legacy_rows(LIVE_HOUSE_ROWS)
ck("A1 every legacy row adapts to carrier NULL — the old card could not say",
   all(r["carrier_id"] is None for r in _legacy))
ck("A2 and to product NULL — nor which product it was for",
   all(r["product_key"] is None for r in _legacy))
ck("A3 the component is the old comp_type, renamed nowhere",
   sorted({r["component_key"] for r in _legacy}) == sorted({r["comp_type"] for r in LIVE_HOUSE_ROWS}))
ck("A4 every adapted row is stamped with the store that answered",
   all(r["store"] == cec.STORE_LEGACY for r in _legacy) and len(_legacy) == 20)
_keyed = cec.normalize_rows([{"id": "x", "carrier_id": "C1", "product_key": "tablet",
                              "component_key": "NAB", "plan_category": None, "rate_type": "flat",
                              "value": 40, "duration_months": 3,
                              "effective_date": "2026-01-01"}])
ck("A5 a keyed row can say both, which is the whole fix",
   _keyed[0]["carrier_id"] == "C1" and _keyed[0]["product_key"] == "tablet")
ck("A6 a carrier's rate is invisible to another carrier",
   cec.rate_value(_keyed, component="NAB", carrier_id="C2", as_of=date(2026, 6, 1)) is None
   and cec.rate_value(_keyed, component="NAB", carrier_id="C1", product="tablet",
                      as_of=date(2026, 6, 1)) == 40.0)


# ── §B  BYTE-IDENTICAL — the live rows through both readers, exhaustively ────────────────────────
print("\n§B  byte-identical: the 20 live house rows, both readers, every cell")
_components = sorted({r["comp_type"] for r in LIVE_HOUSE_ROWS})
_cats = list(DECLARED_CATEGORIES) + [UNDECLARED_CATEGORY, None]
_cells = _mismatch = _nones = _floats = 0
_first_bad = None
for comp, cat, when in xprod(_components, _cats, AS_OF_DATES):
    want = retired_get_rate(comp, cat, when, LIVE_HOUSE_ROWS)
    got = cec.rate_value(_legacy, component=comp, product=None, plan_category=cat,
                         as_of=when, carrier_id=None)
    _cells += 1
    if want is None and got is None:
        _nones += 1
        continue
    if want is None or got is None or want != got or type(want) is not type(got):
        _mismatch += 1
        _first_bad = _first_bad or (comp, cat, str(when), want, got)
    else:
        _floats += 1
ck("B1 the sweep is exhaustive over the live card (%d cells = %d components x %d categories x %d dates)"
   % (_cells, len(_components), len(_cats), len(AS_OF_DATES)),
   _cells == len(_components) * len(_cats) * len(AS_OF_DATES) and _cells > 700)
ck("B2 not one cell differs — identical floats, identical Nones",
   _mismatch == 0, "first mismatch %r" % (_first_bad,))
ck("B3 the sweep is not vacuous: it exercises both outcomes",
   _floats > 100 and _nones > 100, "floats=%d nones=%d" % (_floats, _nones))
ck("B4 and the value is the same OBJECT TYPE, not a Decimal wearing a float's face",
   all(isinstance(cec.rate_value(_legacy, component=c, plan_category="phone",
                                 as_of=date(2026, 12, 15)), (float, type(None)))
       for c in _components))
# The tie the live data actually contains, pinned so a future "tidy-up" cannot silently flip it.
_tie = cec.resolve(_legacy, component="PLUG_SPIFF", plan_category="phone", as_of=date(2026, 12, 15))
ck("B5 the same-date pair resolves to the FIRST row, exactly as the retired reader did",
   _tie.value == retired_get_rate("PLUG_SPIFF", "phone", date(2026, 12, 15), LIVE_HOUSE_ROWS)
   and _tie.row_id == 18)
ck("B6 input order is preserved, because that tie-break depends on it",
   [r["id"] for r in _legacy] == [r["id"] for r in LIVE_HOUSE_ROWS])


# ── §C  the other tenant does not move either ────────────────────────────────────────────────────
print("\n§C  the other tenant: a dead row stays dead, and is reported not revived")
_other = cec.adapt_legacy_rows(LIVE_OTHER_TENANT_ROWS)
_other_cells = 0
for cat, when in xprod(_cats, AS_OF_DATES):
    want = retired_get_rate("NAB", cat, when, LIVE_OTHER_TENANT_ROWS)
    got = cec.rate_value(_other, component="NAB", plan_category=cat, as_of=when)
    _other_cells += 1
    ck_ok = (want is None and got is None) or want == got
    if not ck_ok:
        ck("C-cell %s/%s" % (cat, when), False, "%r vs %r" % (want, got))
ck("C1 every cell of the other tenant's card agrees too (%d cells)" % _other_cells,
   _other_cells == len(_cats) * len(AS_OF_DATES))
ck("C2 its one row resolves to NOTHING for a classifier category, as it did before",
   all(cec.rate_value(_other, component="NAB", plan_category=c, as_of=date(2026, 12, 15)) is None
       for c in DECLARED_CATEGORIES))
ck("C3 the row is not dead because of this change — the retired reader said the same",
   all(retired_get_rate("NAB", c, date(2026, 12, 15), LIVE_OTHER_TENANT_ROWS) is None
       for c in DECLARED_CATEGORIES))
ck("C4 and it would resolve if its category were declared, which is the REPORT not the fix",
   cec.rate_value(_other, component="NAB", plan_category="all", as_of=date(2026, 12, 15)) == 0.75)


# ── §D  the dereference still happens ────────────────────────────────────────────────────────────
print("\n§D  one home, dereferenced, never copied")
_eng_path = os.path.join(HERE, "app", "modules", "commcalc", "discrepancy_engine.py")
_eng = open(_eng_path).read()
ck("D1 the engine asks the one home for a rate",
   "cec.rate_value(" in _eng)
ck("D2 and reads its rows through the one home's own fetch",
   "cec.fetch_rows(" in _eng)
ck("D3 the engine keeps NO candidate filter of its own",
   'r["comp_type"] == comp_type' not in _eng and "r['comp_type'] == comp_type" not in _eng)
ck("D4 nor its own effective-date comparison",
   "date.fromisoformat(r[" not in _eng)
# No SECOND reader of the legacy card anywhere in the backend. The one home is the only module
# allowed to name it; a new select on it is the duplicate defect wearing a hat.
_offenders = []
for root, _dirs, files in os.walk(os.path.join(HERE, "app")):
    for fn in files:
        if not fn.endswith(".py"):
            continue
        path = os.path.join(root, fn)
        if fn == "carrier_expected_comp.py":
            continue
        src = open(path, encoding="utf-8", errors="replace").read()
        if re.search(r"""table\(\s*["']comp_rates["']\s*\)""", src):
            offenders_label = os.path.relpath(path, HERE)
            # The CRUD endpoints for the legacy card are allowed to write it; what is forbidden is a
            # second module RESOLVING from it. A writer is named here explicitly rather than by a
            # pattern, so a new reader cannot hide behind the allowance.
            if offenders_label not in ("app/modules/commcalc/router.py",):
                _offenders.append(offenders_label)
ck("D5 no module but the one home resolves from the legacy card",
   not _offenders, "offenders: %r" % (_offenders,))
_router = open(os.path.join(HERE, "app", "modules", "commcalc", "router.py")).read()
ck("D6 the router's expected-comp endpoints go through the one home",
   "carrier_expected_comp as cec" in _router or "import carrier_expected_comp" in _router)
# THE TABLE'S KEY IS WRITTEN DOWN ONCE. An upsert that spells its own column list is a second
# statement of the key, and the two drift the day the key grows a dimension.
ck("D7 the upserts derive their on-conflict target from the one home's key tuple",
   "on_conflict=cec.ON_CONFLICT" in _router
   and "on_conflict=cec.AVAILABILITY_ON_CONFLICT" in _router)
ck("D8 and no caller spells this table's column list",
   cec.ON_CONFLICT not in _router and cec.AVAILABILITY_ON_CONFLICT not in _router)
# THE ENFORCED KEY IS THE ONE THE LAST MIGRATION LEAVES BEHIND, not the one that happened to create
# it first: a key that grows a dimension is re-created by a later file (§COMMCALC-141 added `rung` in
# migration 1180), and a guard pinned to the earliest file would read a key the database no longer
# has — it would go red while the schema and the home actually agree. So every migration that creates
# this index is scanned and the HIGHEST-numbered one answers.
_MIG_DIR = os.path.join(os.path.dirname(HERE), "database", "migrations")
_key_migs = sorted(
    (f for f in os.listdir(_MIG_DIR)
     if f.endswith(".sql") and "carrier_expected_comp_key" in open(
         os.path.join(_MIG_DIR, f), encoding="utf-8").read()),
    key=lambda f: int(f.split("_", 1)[0]))
ck("D9a some migration creates this table's unique index at all", bool(_key_migs),
   "files=%r" % (_key_migs,))
_mig_src = open(os.path.join(_MIG_DIR, _key_migs[-1]), encoding="utf-8").read()
# The LAST `create ... index ... carrier_expected_comp_key` in that file, because a file that replaces
# the key drops and re-creates it and the REVERT note quotes the old column list above both.
_creates = re.findall(r"create unique index[\s\S]*?carrier_expected_comp_key[\s\S]*?\(([^)]*)\)",
                      _mig_src)
_idx_cols = tuple(c.strip() for c in (_creates[-1] if _creates else "").replace("\n", " ")
                  .split(","))
ck("D9 the migration's unique index enforces exactly that key, in that order",
   _idx_cols == cec.KEY_FIELDS,
   "file=%s index=%r home=%r" % (_key_migs[-1], _idx_cols, cec.KEY_FIELDS))


# ── §E  the product vocabulary is reused, not re-spelled ────────────────────────────────────────
print("\n§E  one spelling for a product")
_mig = open(os.path.join(os.path.dirname(HERE), "database", "migrations",
                         "1165_carrier_expected_comp.sql")).read()
_seeded = set(re.findall(r"'00000000-0000-0000-0000-000000000001',\s*'([a-z_]+)'", _mig))
_classes = set(icat.CATEGORY_KEYS) - {"unknown"}
#: THE DECLARED PICK-LIST, written out by a human rather than counted, so a product key that leaves
#: the migration NAMES ITSELF here instead of passing a size test (the derived-subject rule).
EXPECTED_SEEDED = {"phone", "tablet", "watch", "home_internet", "sim", "accessory",
                   "xfinity", "starlink"}
ck("E1 the migration seeds exactly the declared platform pick-list",
   _seeded == EXPECTED_SEEDED,
   "missing %r extra %r" % (sorted(EXPECTED_SEEDED - _seeded), sorted(_seeded - EXPECTED_SEEDED)))
ck("E2 every device class is offered, spelled exactly as the classifier spells it",
   _classes <= _seeded, "missing %r" % (sorted(_classes - _seeded),))
ck("E3 and no near-miss spelling of one was coined",
   not ({"handset", "phones", "tablets", "homeinternet", "home-internet", "sims"} & _seeded))
_src = open(os.path.join(HERE, "app", "modules", "commcalc",
                         "carrier_expected_comp.py")).read()
_FORBIDDEN = ("boost", "verizon", "cricket", "metro", "starlink", "xfinity", "luxelink",
              "vzone", "total wireless", "upsstore", "phone'", "tablet'")
_prose_stripped = re.sub(r'(?s)""".*?"""', "", _src)
_hits = [w for w in _FORBIDDEN if w in _prose_stripped.lower()]
ck("E4 RULE TWO: no carrier, tenant or product word in the one home's code",
   not _hits, "hits %r" % (_hits,))


# ── §F  a declaration is a required argument ─────────────────────────────────────────────────────
print("\n§F  every tenant, measured against its OWN declaration")
_catalog = [{"org_id": "HOUSE", "product_key": "tablet", "label": "Tablets", "sort_order": 20,
             "is_active": True},
            {"org_id": "HOUSE", "product_key": "phone", "label": "Phones", "sort_order": 10,
             "is_active": True}]
_avail_a = [{"carrier_id": "CA", "product_key": "tablet", "is_available": True},
            {"carrier_id": "CA", "product_key": "phone", "is_available": False}]
_avail_b = [{"carrier_id": "CB", "product_key": "phone", "is_available": True}]
_a = cec.products_for(_avail_a, carrier_id="CA", catalog=_catalog)
_b = cec.products_for(_avail_b, carrier_id="CB", catalog=_catalog)
ck("F1 a carrier is offered exactly what IT declares",
   [p["product_key"] for p in _a["products"]] == ["tablet"])
ck("F2 and the other carrier's own answer differs",
   [p["product_key"] for p in _b["products"]] == ["phone"])
ck("F3 one carrier's declaration cannot be reached from the other's read",
   not cec.products_for(_avail_a, carrier_id="CB", catalog=_catalog)["products"]
   and not cec.products_for(_avail_b, carrier_id="CA", catalog=_catalog)["products"])
_none = cec.products_for([], carrier_id="CA", catalog=_catalog)
ck("F4 nothing declared offers nothing, and SAYS so in words",
   _none["products"] == [] and _none["notice"] == cec.NOTHING_DECLARED and _none["declared"] == 0)
ck("F5 a declared NO is still a declaration, and is not the same as silence",
   _a["declared"] == 2 and _a["notice"] == "")
_raised = False
try:
    cec.products_for(None, carrier_id="CA", catalog=_catalog)
except ValueError:
    _raised = True
ck("F6 a caller that has not asked the org CANNOT answer — no default behind it", _raised)
ck("F7 the pick-list is not an availability claim: the catalog alone offers nothing",
   cec.products_for([], carrier_id="CA", catalog=_catalog)["products"] == [])
_cat = cec.catalog_for(_catalog + [{"org_id": "T1", "product_key": "tablet",
                                    "label": "Our own word", "sort_order": 5, "is_active": True}],
                       org_id="T1", house_org_id="HOUSE")
ck("F8 a tenant's own catalog row wins over the platform word for the same key",
   [c for c in _cat if c["product_key"] == "tablet"][0]["label"] == "Our own word")
ck("F9 and is marked as the tenant's own, so a screen can say whose word it is",
   [c for c in _cat if c["product_key"] == "tablet"][0]["source"] == "org"
   and [c for c in _cat if c["product_key"] == "phone"][0]["source"] == "platform")


# ── §G  NULL means ANY, and a dated declaration needs a date ─────────────────────────────────────
print("\n§G  NULL means any, on all three dimensions")
_any = cec.normalize_rows([
    {"id": "any", "carrier_id": None, "product_key": None, "component_key": "K",
     "plan_category": None, "rate_type": "flat", "value": 1, "duration_months": None,
     "effective_date": "2026-01-01"},
    {"id": "spec", "carrier_id": "C1", "product_key": "tablet", "component_key": "K",
     "plan_category": "phone", "rate_type": "flat", "value": 2, "duration_months": None,
     "effective_date": "2026-01-01"},
])
ck("G1 an any-row answers every carrier, product and category",
   cec.rate_value(_any[:1], component="K", carrier_id="Z", product="z", plan_category="z",
                  as_of=date(2026, 6, 1)) == 1.0)
ck("G2 a specific row answers only its own cell",
   cec.rate_value(_any[1:], component="K", carrier_id="C1", product="tablet",
                  plan_category="phone", as_of=date(2026, 6, 1)) == 2.0
   and cec.rate_value(_any[1:], component="K", carrier_id="C1", product="phone",
                      plan_category="phone", as_of=date(2026, 6, 1)) is None)
ck("G3 a rate before its effective date does not exist",
   cec.rate_value(_any[:1], component="K", as_of=date(2025, 12, 31)) is None)
_dated = False
try:
    cec.rate_value(_any, component="K")
except ValueError:
    _dated = True
ck("G4 and a rate cannot be asked for without an as-of date (§COMMCALC-109)", _dated)
ck("G5 the resolution carries what the declaration said, including the two facts nobody obeys yet",
   cec.resolve(_legacy, component="SIMCR", plan_category="phone",
               as_of=date(2026, 12, 15)).rate_type == "flat"
   and cec.resolve(_legacy, component="NAB", plan_category="phone",
                   as_of=date(2026, 12, 15)).duration_months == 6)
ck("G6 and names the store that answered, so a reader knows which statement they have",
   cec.resolve(_legacy, component="NAB", plan_category="phone",
               as_of=date(2026, 12, 15)).store == cec.STORE_LEGACY)


# ── §H  NEGATIVE CONTROL — can this lock go red ─────────────────────────────────────────────────
print("\n§H  negative control")
_broken = [dict(r) for r in _legacy]
_broken[0]["value"] = 0.21
_bad = sum(1 for comp, cat, when in xprod(_components, _cats, AS_OF_DATES)
           if retired_get_rate(comp, cat, when, LIVE_HOUSE_ROWS)
           != cec.rate_value(_broken, component=comp, plan_category=cat, as_of=when))
ck("H1 a single moved rate would fail §B2", _bad > 0, "bad=%d" % _bad)
_planted_eng = _eng.replace("cec.rate_value(", "_inlined_rate(")
ck("H2 removing the dereference would fail §D1", "cec.rate_value(" not in _planted_eng)
_planted_key = ("org_id", "carrier_id", "product_key", "component_key", "plan_category")
ck("H2b a key that lost a dimension would fail §D9", _planted_key != cec.KEY_FIELDS)
_planted_src = _prose_stripped + "\n_carrier = 'boost'\n"
ck("H3 a carrier word reaching the one home would fail §E4",
   any(w in _planted_src.lower() for w in _FORBIDDEN))
ck("H4 the oracle really can answer non-None (the sweep is not comparing None to None)",
   retired_get_rate("NAB", "phone", date(2026, 12, 15), LIVE_HOUSE_ROWS) == 0.2)


print("\n%d passed, %d failed" % (P, F))
sys.exit(1 if F else 0)
