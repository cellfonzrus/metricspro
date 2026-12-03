"""PROOF + LOCK for §COMMCALC-92 — a goal type names what measures it, and it DEREFERENCES.

Owner ask 2026-12-03 (Sanjot, verbatim): *"im not able to add a target for tablets as a goal in
vzone , im sure that is not avaivle in other tenansta also , need to let the user decide what goals
are tehre rather than have them hard coded, add a page to define goals also unless it is already
there m, then make it visible in taregts and coaching page"*.

MEASURED LIVE 2026-12-03, before any code changed. `targets_engine.target_axis([])` — Vzone's axis,
because Vzone holds ZERO `closing_count_field_def` rows — returned exactly four categories:
activations, upgrades, byod, accessories, which are physical columns on `commcalc.targets` (mig 006)
spelling ONE tenant's wireless vocabulary. Across all four tenants fifteen categories are declared
(house 4, Luxelink 4, NY Logistics 7, Vzone 0) and not one is a tablet. The report was right and
wider than it read: Tablets was unreachable in every tenant.

THE CLASS, NOT THE INSTANCE (CLAUDE.md "a fix is a DESIGN fix"). The instance is "Vzone cannot set a
tablet target". The class is: **what MEASURES a goal is a fact the tenant declares, and the platform
dereferences — never a branch in code naming four categories.** `source_of`'s one line

    return SOURCE_SALES_FEED if cat in BUILTIN_UNITS else SOURCE_DECLARED

was the whole defect: two answers, both written down, so a declared goal could only ever be one a
rep hand-types at closing even though the platform's ONE device classifier already names a tablet.

So this harness pins a MECHANISM:
  §A  the measure vocabulary has ONE home and the classifier's words are DEREFERENCED, not relisted
  §B  an unserved or unknown measure is REFUSED, never guessed into a measure-against-nothing
  §C  one authority per goal type — a measure and a typed figure are never summed
  §D  the measure counts SALES (chains), not lines, and a void is not a sale
  §E  every tenant, from its own declarations, and no tenant's words reach another's read
  §F  no product / department / carrier literal lives in the measure (RULE TWO)
  §G  the one device classifier is still dereferenced by BOTH gates (pay and measure)
  §H  the migration's CHECK and the classifier's keys cannot drift
  §I  the router has ONE construction site for a goal's achievement, and it reads the feed once
  §J  the axis answers the owner's actual report, and the four built-ins are byte-for-byte unmoved
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

FAILURES = []
CHECKS = [0]


def ok(label, cond, detail=""):
    CHECKS[0] += 1
    if not cond:
        FAILURES.append(f"{label}: {detail or 'assertion failed'}")


import harnesslib as _hl                                            # noqa: E402
from app.modules.commcalc import goal_measure as GM                 # noqa: E402
from app.modules.commcalc import installment_category as ICAT       # noqa: E402
from app.modules.commcalc import targets_engine as TE               # noqa: E402
from app.modules.closing import metric_catalog as MC                # noqa: E402

REPO = os.path.dirname(HERE)
GM_SRC = open(os.path.join(HERE, "app/modules/commcalc/goal_measure.py")).read()
GM_CODE = _hl.py_code_only(GM_SRC)
TE_SRC = open(os.path.join(HERE, "app/modules/commcalc/targets_engine.py")).read()
CR_SRC = open(os.path.join(HERE, "app/modules/commcalc/router.py")).read()
CL_SRC = open(os.path.join(HERE, "app/modules/closing/router.py")).read()
VOCAB_SRC = open(os.path.join(HERE, "app/modules/commcalc/device_vocabulary.py")).read()
MIG = os.path.join(REPO, "database/migrations/1144_goal_measure.sql")
MIG_SRC = open(MIG).read() if os.path.exists(MIG) else ""

RULES = ICAT.effective_rules([])

TABLET_CHAIN = [
    {"trans_id": "T1", "trans_date": "2026-12-01", "store": "V-1",
     "department": "BrandedHandset", "category": "KittedBranded",
     "product_desc": "Samsung Galaxy Tab A11+ 5G", "serial_1": "356938035643809"},
    {"trans_id": "T1", "trans_date": "2026-12-01", "store": "V-1", "department": "RatePlan",
     "category": "", "product_desc": "Min $50 tablet plan"},
    {"trans_id": "T1", "trans_date": "2026-12-01", "store": "V-1", "department": "SimMarketplace",
     "category": "", "product_desc": "SIM Kit", "serial_1": "8901260882909876543"},
]
UP = (lambda s: str(s or "").upper())


def _tablet_goal():
    return {"field_key": "tablets", "label": "Tablets", "value_kind": "count",
            "goal_measure": "device_class:tablet", "sort_order": 40}


def _typed_goal():
    return {"field_key": "printing", "label": "Printing", "value_kind": "amount"}


# ── §A — ONE HOME, and the classifier's words are dereferenced ────────────────────────────────────

def section_a():
    ok("A1 the measure kinds are declared once",
       GM.MEASURE_KINDS == ("device_class",), GM.MEASURE_KINDS)
    ok("A2 the measurable classes ARE the one classifier's, minus 'unknown'",
       GM.measurable_classes() == tuple(k for k in ICAT.CATEGORY_KEYS if k != "unknown"),
       f"{GM.measurable_classes()} vs {ICAT.CATEGORY_KEYS}")
    ok("A3 the picker is built FROM the classifier's keys, not a literal list",
       "CATEGORY_KEYS" in GM_CODE and "_icat." in GM_CODE,
       "a relisted vocabulary is the duplicate defect the index rules forbid")
    ok("A4 the picker's labels are the classifier's own",
       all(ICAT.CATEGORY_LABELS[o["ref"]] in o["label"] for o in GM.measure_options()),
       "two screens must not name one class two ways")
    ok("A5 'unknown' is never offerable",
       "device_class:unknown" not in [o["value"] for o in GM.measure_options()]
       and GM.parse_measure("device_class:unknown") is None,
       "a goal measured by 'could not classify' could never be hit on purpose")
    ok("A6 there are exactly two authority words",
       (GM.AUTHORITY_SALES_FEED, GM.AUTHORITY_DECLARED) == ("sales_feed", "declared"))
    ok("A7 authority_of is the ONE reader of the column",
       len(re.findall(r'\.get\(\s*["\']goal_measure["\']', GM_CODE)) == 1,
       "a second read of the column is a second opinion about what measures a goal")
    ok("A8 nothing outside goal_measure parses the column",
       'get("goal_measure")' not in _hl.py_code_only(TE_SRC)
       and 'get("goal_measure")' not in _hl.py_code_only(CR_SRC),
       "the engine and the router must ASK, never interpret the string")


# ── §B — a measure that is not served is refused, never guessed ───────────────────────────────────

def section_b():
    for raw in ("", None, "tablet", "device_class:", "nonsense:tablet", "financing:edge",
                ":tablet", "device_class:unknown", "device_class:iphone"):
        ok(f"B1 refused: {raw!r}", GM.parse_measure(raw) is None,
           "an unserved prefix would measure against nothing and read as 'sold none'")
    ok("B2 a served measure parses to kind+ref",
       GM.parse_measure("device_class:tablet") == {"kind": "device_class", "ref": "tablet"})
    ok("B3 case and padding do not make a second measure",
       GM.parse_measure("  DEVICE_CLASS: Tablet ") == {"kind": "device_class", "ref": "tablet"})
    ok("B4 measure_key round-trips the stored spelling",
       GM.measure_key(GM.parse_measure("device_class:tablet")) == "device_class:tablet",
       "the picker and the resolver must store one spelling")
    ok("B5 financing is DELIBERATELY not a measure kind",
       "financing" not in GM.MEASURE_KINDS,
       "declared-vs-captured (mig 1102) owns that comparison; a second home would drift")


# ── §C — ONE authority per goal type, never a sum ─────────────────────────────────────────────────

def section_c():
    cat = MC.build([_tablet_goal(), _typed_goal()])
    by = {m["key"]: m for m in cat}
    ok("C1 a named measure means the feed answers",
       GM.authority_of(by["tablets"]) == GM.AUTHORITY_SALES_FEED)
    ok("C2 no measure means the rep answers, as before mig 1144",
       GM.authority_of(by["printing"]) == GM.AUTHORITY_DECLARED)
    merged = GM.merge_authorities({"2026-12-01": {"tablets": 9.0, "printing": 40.0}},
                                  {"2026-12-01": {"tablets": 1.0}}, cat)
    ok("C3 the measure WINS and the typed figure is dropped, never added",
       merged == {"2026-12-01": {"tablets": 1.0, "printing": 40.0}}, merged)
    ok("C4 a measured goal with no sale is a measured ZERO, not the typed number",
       GM.merge_authorities({"2026-12-01": {"tablets": 9.0}}, {}, cat)["2026-12-01"]["tablets"] == 0.0,
       "§ACCOUNT-03 at the goal grain: two authorities for one figure must never be summed")
    ok("C5 the merge does not mutate its inputs",
       (lambda d: (GM.merge_authorities(d, {"2026-12-01": {"tablets": 1.0}}, cat),
                   d == {"2026-12-01": {"tablets": 9.0}})[1])({"2026-12-01": {"tablets": 9.0}}))
    ok("C6 feed_keys and declared_keys partition the catalog",
       sorted(GM.feed_keys(cat) + GM.declared_keys(cat)) == sorted(m["key"] for m in cat),
       "a category answered by neither, or by both, is the divergence this removes")
    bystore = GM.merge_authorities_by_store({"B-1": {"2026-12-01": {"tablets": 9.0}}},
                                            {"B-1": {"2026-12-01": {"tablets": 2.0}}}, cat)
    ok("C7 the per-store merge is the same one answer",
       bystore["B-1"]["2026-12-01"]["tablets"] == 2.0, bystore)


# ── §D — the measure counts SALES, not lines ──────────────────────────────────────────────────────

def section_d():
    cat = MC.build([_tablet_goal()])
    one = GM.feed_measured_by_store_day(TABLET_CHAIN, cat, rules=RULES, resolve_store=UP)
    ok("D1 one tablet sale of three lines counts ONCE",
       one == {"V-1": {"2026-12-01": {"tablets": 1.0}}}, one)
    phone = [{"trans_id": "P1", "trans_date": "2026-12-01", "store": "V-1",
              "department": "BrandedHandset", "category": "KittedBranded",
              "product_desc": "Apple iPhone 16 128GB", "serial_1": "356938035643810"}]
    both = GM.feed_measured_by_store_day(TABLET_CHAIN + phone, cat, rules=RULES, resolve_store=UP)
    ok("D2 a phone sale is not a tablet", both["V-1"]["2026-12-01"]["tablets"] == 1.0, both)
    voided = [dict(r, trans_id="T9", voided=True) for r in TABLET_CHAIN]
    ok("D3 a voided sale is not a sale",
       GM.feed_measured_by_store_day(TABLET_CHAIN + voided, cat, rules=RULES,
                                     resolve_store=UP)["V-1"]["2026-12-01"]["tablets"] == 1.0)
    ok("D4 a row with no date is not a day",
       GM.feed_measured_by_store_day([dict(r, trans_date="") for r in TABLET_CHAIN], cat,
                                     rules=RULES, resolve_store=UP) == {})
    ok("D5 rows with NO transaction id are not folded into one activation",
       GM.feed_measured_by_store_day(
           [dict(r, trans_id="") for r in TABLET_CHAIN], cat, rules=RULES,
           resolve_store=UP)["V-1"]["2026-12-01"]["tablets"] >= 1.0,
       "one bucket for every id-less row would resolve a whole day as a single sale")
    ok("D6 the store spelling is resolved by the INJECTED resolver",
       GM.feed_measured_by_store_day([dict(r, store="3 palisade ave yonkers") for r in TABLET_CHAIN],
                                     cat, rules=RULES, resolve_store=lambda s: "B-3PL")
       == {"B-3PL": {"2026-12-01": {"tablets": 1.0}}},
       "a second store folding here is how a store silently reads zero")
    ok("D7 the chain resolver is DEREFERENCED, provable by injection",
       GM.feed_measured_by_store_day(TABLET_CHAIN, cat, rules=RULES, resolve_store=UP,
                                     resolve_chain=lambda *a: ("phone", {})) == {},
       "the module must not classify a line itself")
    ok("D8 the day key is a 10-character ISO string, as the merge expects",
       list(one["V-1"].keys()) == ["2026-12-01"])


# ── §E — every tenant, and no tenant's words reach another's read ─────────────────────────────────

def section_e():
    # The four tenants' real shapes as read live 2026-12-03.
    shapes = {
        "vzone": [],
        "nyl": [{"field_key": "new_line_count", "label": "Drop Off"},
                {"field_key": "printing", "label": "Printing", "value_kind": "amount"}],
        "house": [{"field_key": "fin_acima", "label": "ACIMA lease-to-own", "value_kind": "both"}],
        "vzone_declares_tablets": [_tablet_goal()],
    }
    got = {t: sorted(GM.feed_keys(MC.build(d))) for t, d in shapes.items()}
    ok("E1 each tenant's own declarations produce its own answer",
       got == {"vzone": [], "nyl": [], "house": [], "vzone_declares_tablets": ["tablets"]}, got)
    ok("E2 nothing declared means nothing measured — never another tenant's words",
       GM.feed_measured_by_store_day(TABLET_CHAIN, MC.build([]), rules=RULES) == {},
       "the 2026-10-30 directive: a silent fall back to house words is the banned default")
    ok("E3 one tenant's catalog cannot answer over another's",
       GM.feed_measured_by_store_day(TABLET_CHAIN, MC.build(shapes["nyl"]), rules=RULES,
                                     resolve_store=UP) == {},
       "NY Logistics declares no tablet goal, so its read must find none")
    for arg, missing in (("catalog", (TABLET_CHAIN,)), ("rules", (TABLET_CHAIN, MC.build([])))):
        try:
            GM.feed_measured_by_store_day(*missing)
            bad = True
        except TypeError:
            bad = False
        ok(f"E4 `{arg}` is REQUIRED with no house list behind it", not bad,
           "a caller that has not asked the org must not be able to answer")
    ok("E5 the declaration is a required argument in the source text too",
       re.search(r"def feed_measured_by_store_day\(sale_rows, catalog, \*, rules", GM_SRC)
       is not None, "a default here would be one tenant's vocabulary standing in for another's")


# ── §F — RULE TWO: no product, department or carrier literal in the measure ───────────────────────

def section_f():
    banned = ("iphone", "samsung", "galaxy", "ipad", "boost", "verizon", "t-mobile", "metro",
              "brandedhandset", "kittedbranded", "simmarketplace", "handset", "rateplan",
              "sim kit", "home internet", "vhi")
    low = GM_CODE.lower()
    for w in banned:
        ok(f"F1 no literal {w!r} in goal_measure", w not in low,
           "RULE TWO: a product or carrier name in code is a per-tenant branch")
    ok("F2 the module writes no match rule of its own",
       "match_value" not in GM_CODE and "MATCH_OPS" not in GM_CODE,
       "a sixth classifier is the duplicate defect; the rules belong to installment_category")
    ok("F3 the only vocabulary import is the one classifier",
       re.findall(r"^from app\.modules\.[\w.]+ import .*$", GM_SRC, re.M)
       == ["from app.modules.commcalc import installment_category as _icat"],
       "a second vocabulary source is a second answer")


# ── §G — the one classifier, two gates, both still dereferencing ──────────────────────────────────

def section_g():
    ok("G1 the measure dereferences resolve_chain_category",
       "resolve_chain_category" in GM_CODE,
       "counting lines instead would report three tablets for one tablet sale")
    ok("G2 the PAY gate still dereferences the same classifier",
       "resolve_line_category" in _hl.py_code_only(VOCAB_SRC),
       "device_vocabulary.box_class_of is the other gate over the same one classifier")
    ok("G3 the measure does NOT gate on the pay switch, and says why",
       "devices_configured" not in GM_CODE and "pay switch" in GM_SRC.lower(),
       "a goal pays nobody; gating a measure on a money switch would show a silent zero")
    ok("G4 the pay switch is still what gates PAY",
       "configured" in _hl.py_code_only(
           open(os.path.join(HERE, "app/modules/commcalc/line_class.py")).read()),
       "removing the pay gate would move what somebody is paid")


# ── §H — the migration's CHECK and the classifier's keys cannot drift ─────────────────────────────

def section_h():
    ok("H0 migration 1144 exists", bool(MIG_SRC), MIG)
    in_check = set(re.findall(r"'device_class:([a-z_]+)'", MIG_SRC))
    ok("H1 the CHECK allows exactly the measurable classes",
       in_check == set(GM.measurable_classes()),
       f"migration {sorted(in_check)} vs code {sorted(GM.measurable_classes())} — "
       "a class the code offers and the column refuses is a save that fails for no stated reason")
    ok("H2 the CHECK refuses 'unknown'", "device_class:unknown" not in MIG_SRC)
    ok("H3 the column is nullable with no default, so no tenant moves",
       "add column if not exists goal_measure text" in MIG_SRC
       and "default" not in MIG_SRC.split("add column if not exists goal_measure text")[1][:80])
    ok("H4 the migration grants what it touches (§CORE-13)",
       "to service_role" in MIG_SRC
       and not re.search(r"grant[^;]*\bto\s+anon\b", MIG_SRC, re.I | re.S),
       "service_role only: the browser never reads this table")
    ok("H5 the migration carries a REVERT note", "-- REVERT:" in MIG_SRC)
    ok("H6 the migration is idempotent",
       "if not exists" in MIG_SRC and "duplicate_object" in MIG_SRC)


# ── §I — ONE construction site for a goal's achievement, and one read of the feed ────────────────

def section_i():
    code = _hl.py_code_only(CR_SRC)
    ok("I1 the achievement helper exists",
       "def _goal_achievement_by_store_day(" in code)
    ok("I2 every target surface routes through it",
       len(re.findall(r"_goal_achievement_by_store_day\(", code)) == 4,
       "one definition + three call sites: the drill-down, the summary and the action plan")
    ok("I3 the period-wide declared reader has ONE caller — the helper",
       len(re.findall(r"_declared_by_store_day_for_targets\(", code)) == 2,
       "a surface reading declarations directly would never learn about a measured goal")
    ok("I4 the single-store declared reader was DELETED, not left beside it",
       "def _declared_by_day_for_targets(" not in code,
       "two readers of one question, and only one of them taught about a measure")
    ok("I5 the feed is read ONCE, through the existing out-parameter",
       len(re.findall(r"rows_out=_sale_rows", code)) == 3,
       "a second read of the union for the same question is the duplicate the index forbids")
    ok("I6 the store code is folded to ONE spelling before the merge",
       "_upper_keyed" in code,
       "'b-1115' beside 'B-1115' merged as two stores once already")
    ok("I7 the measure's classifier inputs are LOADED per org, never assumed",
       "load_category_rules" in code and "build_catalog_category_lookup" in code)
    ok("I8 the editor saves a measure through the ONE parser",
       "_goal_measure.parse_measure(" in _hl.py_code_only(CL_SRC),
       "an unparseable value must be refused at save, not read as 'not measured'")
    ok("I9 the editor OFFERS the measures rather than letting one be typed (RULE THREE)",
       "goal_measure_options" in CL_SRC and "_goal_measure.measure_options()" in CL_SRC)
    # ⚠ THE FUNCTION BODY IS TAKEN FROM `harnesslib.function_sources`, NOT BY SPLITTING ON "def ".
    # A naive `.split("def ")` ends this body after TEN lines, because put_count_config's own comment
    # reads "for any def whose payload omits them all" — so the check passed over a slice that did
    # not contain the code it was asserting about. Same class as the comment-strip-order trap.
    _pcc = _hl.function_sources(CL_SRC).get("put_count_config", "")
    ok("I11 the save DEGRADES on a database where mig 1144 is not applied",
       bool(_pcc) and 'k != "goal_measure"' in _pcc,
       "PostgREST refuses an insert naming an absent column, and the save has already DELETED the "
       "rows by then — without the retry, merging before the migration lands loses every tenant's "
       "count config")
    ok("I10 a client that does not know about the measure cannot un-wire it",
       re.search(r'"goal_measure",?\s*\)', CL_SRC) is not None
       or '"goal_measure")' in CL_SRC,
       "the full-replace save must carry the stored measure forward")


# ── §J — the axis answers the owner's report, and the built-ins do not move ──────────────────────

def section_j():
    axis = TE.target_axis(MC.build([_tablet_goal()]))
    tab = [a for a in axis if a["key"] == "tablets"]
    ok("J1 a declared tablet goal IS on the axis", bool(tab), [a["key"] for a in axis])
    ok("J2 and it is measured, not typed",
       tab and tab[0]["source"] == TE.SOURCE_SALES_FEED, tab)
    ok("J3 its target still lives in commcalc.target_line, no new table",
       tab and tab[0]["store"] == "line", tab)
    typed = {a["key"]: a for a in TE.target_axis(MC.build([_typed_goal()]))}
    ok("J4 a rep-typed goal is still declared-sourced",
       typed["printing"]["source"] == TE.SOURCE_DECLARED)
    ok("J5 THE REGRESSION — the four built-ins are byte-for-byte what they were",
       TE.target_axis([]) == [
           {"key": "activations", "label": "Activations", "unit": "count",
            "store": "column", "source": "sales_feed"},
           {"key": "upgrades", "label": "Upgrades", "unit": "count",
            "store": "column", "source": "sales_feed"},
           {"key": "byod", "label": "BYOD", "unit": "count",
            "store": "derived", "source": "sales_feed"},
           {"key": "accessories", "label": "Accessories", "unit": "dollars",
            "store": "column", "source": "sales_feed"}],
       "no tenant's existing figure may move on apply")
    ok("J6 source_of no longer decides in a single hard-coded line",
       "else SOURCE_DECLARED" not in _hl.py_code_only(TE_SRC).replace("\n", " ")
       or "authority_of" in _hl.py_code_only(TE_SRC),
       "the two-answer branch is the whole defect")
    ok("J7 source_of ASKS goal_measure",
       "authority_of" in _hl.py_code_only(TE_SRC))


def main():
    for fn in (section_a, section_b, section_c, section_d, section_e,
               section_f, section_g, section_h, section_i, section_j):
        try:
            fn()
        except Exception as exc:                       # a section must never abort the run
            FAILURES.append(f"{fn.__name__} raised {type(exc).__name__}: {exc}")
    print(f"harness_goal_measure: {CHECKS[0]} checks")
    if FAILURES:
        print(f"\nFAILED ({len(FAILURES)}):")
        for f in FAILURES:
            print(f"  - {f}")
        sys.exit(1)
    print("all proofs hold")


if __name__ == "__main__":
    main()
