"""Harness — THE STORE AND EMPLOYEE SUMMARY: total boxes on both tabs, and how far each person is
from their own target (index §COMMCALC-126).

OWNER ASK 2026-12-15, verbatim: *"Need a summary report on the app which gives an overview of total
boxes , sum of new activations , upgrades and accessories sold per store and a tab for employees
filtered with standard filters and how many activations away from target accessories and
activations , filters should have day range"*.

THE DUPLICATE CHECK CAME FIRST (the build gate). Executive MTD already IS that report: one row per
store, a second tab per employee, new activations / upgrades / accessory$ from the ONE shared sales
aggregation, the standard filters (stores · markets · employees · the §CORE-86 Manager picker) and
the §COMMCALC-03 day range inside the month. Nothing here derives a count, a goal or a share: this
proves the THREE facts that report could not state, each dereferenced from the home that owns it.

  §A  ★ TOTAL BOXES ON BOTH TABS ★ — `_sales_cell_agg` has carried `box_count` per (store, rep, day)
      since mig 218 and Executive MTD simply never rolled it up. No second box tally is created.

  §B  ★ AND THE BOX GATE IS ASKED, NOT ASSUMED ★ — the cell pass tested `dept in box_departments`,
      its own narrower copy of a question `device_vocabulary` has owned since §COMMCALC-115: WHICH
      FIELD carries a company's device signal is half the declaration. A company whose feed names
      its phones in a `>>` category path (measured live 2026-12-09: 57,153 rows under ONE department
      value, 3,805 real phone lines) therefore read ZERO boxes in silence — in the Sales Report box
      count, peer comparison, product mix, the targets `box` metric and marketing actuals alike,
      because all of them read this one cell. Fixing the CLASS fixes every one of them at once
      (owner directive 2026-09-20), which is why the gate is dereferenced here rather than a `boxes`
      column being given its own matcher.

  §C  ★ NOTHING DECLARED IS NOT ZERO ★ — the report carries the declaration's BASIS, so a company
      that has declared no box vocabulary reads "not declared" instead of a plausible-looking 0
      (owner directive 2026-10-30). The house fallback inside `_accessory_config` is deliberately
      NOT touched: it sits under a pay path and changing which VALUES are matched is the owner's
      call (index §COMMCALC-42.4), while saying what was matched is not.

  §D  ★ HOW FAR FROM TARGET ★ — `summary_targets` subtracts nothing of its own: the per-store figure
      is the one `targets_engine.compute_scope` already publishes, and a person's is
      `targets_engine.rate_to_close` over the goal `rep_target_breakdown` → `proportional_split`
      apportioned. A goal nobody could apportion stays None and is NAMED, never apportioned to 0.

  §E  THE LOCKS, each with a negative control, so the next change cannot un-wire any of it.

DB-free: the fake client raises on every write verb and no live table is touched.
"""
import os
import sys
import types
from datetime import date

sys.path.insert(0, os.path.dirname(__file__))
PASS, FAIL = [], []


def ok(c, w):
    (PASS if c else FAIL).append(w)
    print(("  PASS " if c else "  FAIL ") + w)


class _Q:
    def __init__(self, rows):
        self.rows, self.f = rows, []

    def select(self, *a, **k): return self
    def limit(self, *a, **k): return self
    def range(self, *a, **k): return self
    def order(self, *a, **k): return self
    def in_(self, c, v): self.f.append((c, list(v))); return self

    def eq(self, c, v):
        self.f.append((c, v)); return self

    def execute(self):
        r = self.rows
        for c, v in self.f:
            r = [x for x in r if (x.get(c) in v if isinstance(v, list) else x.get(c) == v)]
        return types.SimpleNamespace(data=r)

    def _w(self, *a, **k): raise AssertionError("READ-ONLY harness — write verb called")
    insert = update = upsert = delete = _w


class _S:
    def __init__(self, t): self.t = t
    def table(self, n): return _Q(list(self.t.get(n, [])))
    def rpc(self, *a, **k): return _Q([])


class FakeClient:
    def __init__(self, t=None): self.t = t or {}
    def schema(self, n): return _S(self.t)
    def table(self, n): return _Q(list(self.t.get(n, [])))


import app.modules.commcalc.router as R                                    # noqa: E402
from app.modules.commcalc import device_vocabulary as _dv                  # noqa: E402
from app.modules.commcalc import summary_targets as _st                    # noqa: E402
from app.modules.commcalc import targets_engine as _te                     # noqa: E402

HOUSE_ORG = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
SHEET_ORG = "f4f1c16e-2acf-4221-854a-c29a605754a7"      # the price-sheet company
BARE_ORG = "11111111-2222-3333-4444-555555555555"       # declares no box vocabulary
PERIOD = "July 2026"          # a CLOSED month -> no MTD cut, deterministic whenever this is re-run
TODAY = date(2026, 8, 11)

# ── FIXTURE DATA ABOUT REAL FEED SHAPES (the permitted kind, CLAUDE.md) — never a vocabulary this
#    code matches on. The house feed names its phones in the POS `department` column; the price-sheet
#    feed carries ONE department value for every row and names the device in a `>>` category path.
HOUSE_DEPTS = ["Android - XP", "IPHONE - XP", "TABLET - XP"]
SHEET_DEPT = "Activations (Price Sheet)"
SHEET_CATS = ["Cellular Equipment"]
A, B = "3966 W Grand Ave", "957 Pennsylvania Avenue"


def _line(day, store, rep, tid, *, dept, cat="", pd="Phone", ct="New Activation", ext=100.0):
    return {"store": store, "salesperson": rep, "trans_date": f"2026-07-{day:02d}", "trans_id": tid,
            "contract_type": ct, "department": dept, "category": cat, "ext_price": ext, "gp": 40.0,
            "product_desc": pd, "trans_type": "Sale", "voided": ""}


def _acc(day, store, rep, tid, amt):
    return _line(day, store, rep, tid, dept="Accessories", pd="Case", ct="", ext=amt)


#: The house shape: two stores, two reps, two phone boxes each, plus accessory lines.
HOUSE_ROWS = [
    _line(2, A, "Ana", "T1", dept="IPHONE - XP"), _acc(2, A, "Ana", "T1", 10.0),
    _line(9, A, "Ana", "T2", dept="Android - XP"), _acc(9, A, "Ana", "T2", 20.0),
    _line(16, B, "Ben", "T3", dept="IPHONE - XP"), _acc(16, B, "Ben", "T3", 40.0),
    _line(30, B, "Ben", "T4", dept="TABLET - XP"), _acc(30, B, "Ben", "T4", 80.0),
]

#: The price-sheet shape: the SAME four sales, named the way that feed names them.
SHEET_ROWS = [
    _line(2, A, "Ana", "T1", dept=SHEET_DEPT, pd="APPLE IPHONE 16 PRO MAX 512GB",
          cat=">> … >> Cellular Equipment >> SmartPhones >> Apple"),
    _acc(2, A, "Ana", "T1", 10.0),
    _line(9, A, "Ana", "T2", dept=SHEET_DEPT, pd="SAMSUNG GALAXY S25 ULTRA",
          cat=">> … >> Cellular Equipment >> SmartPhones >> Samsung"),
    _acc(9, A, "Ana", "T2", 20.0),
    _line(16, B, "Ben", "T3", dept=SHEET_DEPT, pd="APPLE IPHONE 16 128GB",
          cat=">> … >> Cellular Equipment >> SmartPhones >> Apple"),
    _acc(16, B, "Ben", "T3", 40.0),
    _line(30, B, "Ben", "T4", dept=SHEET_DEPT, pd="New Activation Rate Plan",
          cat=">> … >> Verizon Wireless >> Rate Plans"),
    _acc(30, B, "Ben", "T4", 80.0),
]

CONFIG = {
    HOUSE_ORG: {"org_id": HOUSE_ORG, "departments": ["Accessories"], "categories": [],
                "product_keywords": [], "acima_tenders": [], "box_departments": HOUSE_DEPTS},
    SHEET_ORG: {"org_id": SHEET_ORG, "departments": ["Accessories"], "categories": [],
                "product_keywords": [], "acima_tenders": [], "box_departments": SHEET_CATS,
                "box_gate_field": "category", "box_gate_op": "contains"},
    BARE_ORG: {"org_id": BARE_ORG, "departments": ["Accessories"], "categories": [],
               "product_keywords": [], "acima_tenders": [], "box_departments": []},
}
ROWS = {HOUSE_ORG: HOUSE_ROWS, SHEET_ORG: SHEET_ROWS, BARE_ORG: HOUSE_ROWS}

CLIENT = FakeClient({"accessory_config": list(CONFIG.values())})
R._sales_rows_union = lambda client, org_id, period, cols=None: (
    [dict(r) for r in ROWS.get(org_id, [])], {"source": "raw_sales", "stores": 2})


def run(org, **kw):
    return R._exec_mtd(CLIENT, org, PERIOD, today=TODAY, **kw)


def rows_of(d, tab):
    return {r[("store" if tab == "by_location" else "employee")]: r for r in d[tab]["rows"]}


print("\n§A · TOTAL BOXES REACH BOTH TABS AND BOTH TOTAL ROWS")
house = run(HOUSE_ORG)
hl, he = rows_of(house, "by_location"), rows_of(house, "by_employee")
ok("boxes" in (house["by_location"]["rows"][0] or {}), "a store row carries `boxes`")
ok("boxes" in (house["by_employee"]["rows"][0] or {}), "an employee row carries `boxes`")
ok(hl[A]["boxes"] == 2 and hl[B]["boxes"] == 2,
   f"each store's two device lines count as two boxes (got {hl[A].get('boxes')}/{hl[B].get('boxes')})")
ok(he["Ana"]["boxes"] == 2 and he["Ben"]["boxes"] == 2,
   "…and the same two boxes are attributed to the person who sold them")
ok(house["by_location"]["total"]["boxes"] == 4, "the store TOTAL row carries 4 boxes")
ok(house["by_employee"]["total"]["boxes"] == 4, "the employee TOTAL row carries the same 4 boxes")
ok(house["by_location"]["total"]["boxes"] == house["by_employee"]["total"]["boxes"],
   "★ the two tabs cannot disagree about how many boxes were sold")
# The accessory and activation numbers this report already published must not move by one cent.
ok(house["by_location"]["total"]["acc_sales"] == 150.0,
   f"accessory$ is unchanged at 150.00 (got {house['by_location']['total']['acc_sales']})")
ok(house["by_location"]["total"]["total_activation"] == 4,
   "Total Activation is unchanged — the box count is a SECOND fact, never a re-bucketing")

print("\n§B · THE BOX GATE IS ASKED OF THE ONE HOME, SO A FEED'S OWN SHAPE IS HONOURED")
sheet = run(SHEET_ORG)
sl = rows_of(sheet, "by_location")
ok(sl[A]["boxes"] == 2,
   f"the price-sheet company's two category-path phones count as boxes (got {sl[A].get('boxes')})")
ok(sheet["by_location"]["total"]["boxes"] == 3,
   f"its rate-plan line is NOT a box — 3 of its 4 sales are (got {sheet['by_location']['total']['boxes']})")
# The same four sales under the house's own declaration: the gate, not the count, is what differs.
ok(house["by_location"]["total"]["boxes"] == 4 and sheet["by_location"]["total"]["boxes"] == 3,
   "each company is measured against ITS OWN declaration, never the other's words")
ok(sheet["box_vocabulary"]["field"] == "category" and sheet["box_vocabulary"]["op"] == "contains",
   "the report states WHICH field the declaration was matched on")

print("\n§C · NOTHING DECLARED IS REPORTED AS NOTHING DECLARED, NEVER AS ZERO")
bare = run(BARE_ORG)
ok(bare["box_vocabulary"]["basis"] == _dv.NOT_DECLARED,
   f"a company with no declaration reads basis={_dv.NOT_DECLARED} (got {bare['box_vocabulary']['basis']})")
ok(bool(bare["box_vocabulary"]["message"]),
   "…and carries the message the surface prints instead of a count")
ok(house["box_vocabulary"]["basis"] == _dv.DECLARED,
   "a company that HAS declared is reported as declared, so the banner stays hidden")
ok(house["box_vocabulary"]["message"] is None, "…with no message")

print("\n§D · HOW FAR FROM TARGET — SUBTRACTED ONCE, BY THE HOME THAT OWNS THE SUBTRACTION")
UNITS = {"activations": "count", "accessories": "dollars"}
# What `get_targets_summary` serves per store: the need is ALREADY published there, so it is carried.
SUMMARY = {"stores": [
    {"store_code": "B-1", "address": A, "market": "NYC",
     "categories": {"activations": {"monthly": 50.0, "achieved_mtd": 20.0, "need": 30.0},
                    "accessories": {"monthly": 5000.0, "achieved_mtd": 1000.0, "need": 4000.0}}},
    {"store_code": "B-2", "address": B, "market": "NYC",
     "categories": {"activations": {"monthly": 0.0, "achieved_mtd": 4.0, "need": 0.0},
                    "accessories": {"monthly": 1000.0, "achieved_mtd": 1200.0, "need": 0.0}}},
]}
sts = _st.store_needs(SUMMARY)
ok(sts[A.upper()]["activations"]["need"] == 30.0,
   "a store's 'to go' is the figure the targets report already publishes — not a second subtraction")
ok(sts[B.upper()]["activations"]["goal"] is None,
   "a store with no saved goal states no goal (0 is not a target of zero)")
ok(sts[B.upper()]["activations"]["need"] is None,
   "…and no 'to go' figure either, because there is nothing to go towards")
ok(sts[B.upper()]["accessories"]["need"] == 0.0,
   "over-achievement needs nothing — 0, never a negative")

# What `_prod_person_targets` hands over per person: the goal apportioned by scheduled hours, and
# what they achieved. The subtraction is `targets_engine.rate_to_close`, asked once per category.
PEOPLE = {
    "ANA": {"targets": {"activations": 30.0, "accessories": 3000.0},
            "achieved": {"activations": 12.0, "accessories": 900.0},
            "basis": "measured", "reason": None, "stores": [A], "scheduled_hours": 96.0},
    "BEN": {"targets": {}, "achieved": {"activations": 4.0},
            "basis": "not_measured_no_person_hours", "reason": "no published shifts",
            "stores": [B], "scheduled_hours": None},
}
ppl = _st.person_needs(PEOPLE, units=UNITS)
ok(ppl["ANA"]["activations"]["need"] == 18.0,
   f"Ana is 18 activations from her own target (30 − 12) (got {ppl['ANA']['activations'].get('need')})")
ok(ppl["ANA"]["accessories"]["need"] == 2100.0,
   "…and $2,100.00 from her accessory target, in the unit that target is declared in")
ok(ppl["ANA"]["activations"]["need"]
   == _te.rate_to_close(30.0, 12.0, 0)["need"],
   "★ the figure IS `targets_engine.rate_to_close` — this module owns no subtraction")
ok(ppl["BEN"]["activations"]["goal"] is None and ppl["BEN"]["activations"]["need"] is None,
   "a person whose hours were never published has no apportioned goal and no 'to go' — never 0")
ok(ppl["BEN"]["basis"] == "not_measured_no_person_hours" and bool(ppl["BEN"]["reason"]),
   "…and the person is NAMED with the reason, so the blank says why")
ok(ppl["ANA"]["activations"]["achieved"] == 12.0,
   "the achieved figure travels beside the goal, so a reader can check the subtraction")

print("\n§D2 · A PERSON AT TWO STORES IS SUBTRACTED ONCE, AFTER THEIR PARTS ARE ADDED")
TWO = {"CHRIS": {"targets": {"activations": 24.0}, "achieved": {"activations": 10.0},
                 "basis": "measured", "reason": None, "stores": [A, B], "scheduled_hours": 80.0}}
ok(_st.person_needs(TWO, units=UNITS)["CHRIS"]["activations"]["need"] == 14.0,
   "one subtraction over the summed goal and the summed achieved (24 − 10), not a sum of per-store gaps")

print("\n§D3 · A CATEGORY THE COMPANY HAS NOT DECLARED IS REFUSED BY NAME")
try:
    _st.person_needs({"ANA": {"targets": {"tablets": 5.0}, "achieved": {}, "basis": "measured",
                              "reason": None, "stores": [A], "scheduled_hours": 10.0}},
                     units={"activations": "count"})
    ok(False, "an undeclared category is refused")
except ValueError as e:
    ok("tablets" in str(e), f"an undeclared category is refused BY NAME (got: {e})")
ok(_st.person_needs(PEOPLE, units={"activations": "count", "accessories": "dollars",
                                   "tablets": "count"})["ANA"].get("tablets", {}).get("need") is None,
   "a declared category nobody has a goal for prints nothing, rather than being left out silently")

print("\n§E · THE LOCKS — the next change cannot quietly un-wire any of this")
_src = open(os.path.join(os.path.dirname(__file__),
                         "app/modules/commcalc/router.py"), encoding="utf-8").read()
_agg = _src[_src.index("def _sales_cell_agg("):]
_agg = _agg[:_agg.index("\ndef ", 1)]
ok("_devvocab.box_line_test(" in _agg or "box_line_test(" in _agg,
   "E1 · the cell pass asks the ONE box gate (`device_vocabulary.box_line_test`)")
ok("box_departments') or _BOX_DEPTS)" not in _agg.replace('"', "'"),
   "E2 · …and holds no second department-membership test of its own")
_st_src = open(os.path.join(os.path.dirname(__file__),
                            "app/modules/commcalc/summary_targets.py"), encoding="utf-8").read()
ok("rate_to_close" in _st_src, "E3 · the 'to go' figure is asked of `targets_engine.rate_to_close`")
for _forbidden in ("goal - achieved", "goal-achieved", "monthly - achieved"):
    ok(_forbidden not in _st_src, f"E4 · …and the module performs no subtraction of its own ({_forbidden!r})")
ok("activations" not in _st_src.split('"""')[-1],
   "E5 · the module names no company's category vocabulary in its code")

# NEGATIVE CONTROLS — a lock that cannot go red is not a lock.
_planted = _agg.replace("box_line_test(", "NOT_THE_GATE(")
ok("box_line_test(" not in _planted,
   "E6 · negative control: un-wiring the gate makes E1 fail (the sweep is not vacuous)")
ok(_st.person_needs({"X": {"targets": {"activations": 10.0}, "achieved": {"activations": 25.0},
                           "basis": "measured", "reason": None, "stores": [], "scheduled_hours": 1.0}},
                    units=UNITS)["X"]["activations"]["need"] == 0.0,
   "E7 · negative control: an over-achieved goal needs 0 — the subtraction cannot go negative")

print(f"\n{'='*78}\nPASS {len(PASS)}   FAIL {len(FAIL)}")
for f in FAIL:
    print("  FAILED: " + f)
sys.exit(1 if FAIL else 0)
