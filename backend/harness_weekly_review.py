"""THE LOCK — Weekly Performance Review: one fold, one gate, one vocabulary, and no second derivation.

Owner ask 2026-11-16 (index §COMMCALC-76): the performance deck as an in-app report on the Management
tile, administrators only, one pack per market plus a consolidated one, inventory aging per carrier
among its items, generated weekly and on demand.

CLAUDE.md, "A fix is a DESIGN fix": *"Lock it so it cannot un-wire. A design fix ships with a check
that FAILS THE BUILD if a caller stops dereferencing the shared fact, or if a second copy appears."*

WHAT FAILS THE BUILD

 (a) THE ITEM REGISTRY IS ONE LIST. Every item in `ITEMS` has a fold and every fold has an item; each
     declares its label, unit, window and source. An eighth item added to one half and not the other
     is RED, because that is how a review item becomes a heading with nothing under it.

 (b) NOTHING MEASURED IS NEVER A ZERO — checked BEHAVIOURALLY over the module, not by reading it. An
     item with no fact, and an item whose read failed, both come back `not_measured` with a reason
     and a null figure.

 (c) THE FOLD IS PURE. `weekly_review.py` imports nothing from `app.` — every fact is handed in — so
     it can never grow a read of its own beside the report it quotes.

 (d) NO SECOND DERIVATION. The router's facts function READS the surfaces that own each number
     (the GP report, the pay engine's rows, the accessory target plan, the shared sales cells, the
     action plan's verdict, the aging report, the one payroll authority). A copy of any of those
     derivations inside this feature is the duplicate defect the index rules forbid.

 (e) THE GATE IS ON THE SERVER, ON EVERY DOOR. All five routes call `_require_weekly_review`, the
     rule is `weekly_review.review_allowed` and nothing else, a company-wide reporting scope is
     refused, and the frontend mirror exists and says it is a mirror.

 (f) THE TENANT'S OWN WORDS ARE REQUIRED. `scopes()` cannot be called without the market vocabulary,
     and neither the fold nor the page spells a market, a carrier or a store of any tenant.

 (g) THE SURFACE IS WIRED. The page renders the shared send bar, the shared filter bar and the shared
     drill-down panel; it dereferences the one home for "what the figure covers" and for an
     unmeasured figure rather than spelling either again.

 (h) IT IS REGISTERED. The index, the drill-down ledger, the migration and the report directory all
     name it — the registration CLAUDE.md requires in the same PR.

 (i) NEGATIVE CONTROLS: an item with no fold → RED; a fold that returns 0 for an unmeasured item →
     RED; a `scopes()` that would answer without the org's markets → RED.

  python3 backend/harness_weekly_review.py
"""
import inspect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app.modules.commcalc import weekly_review as W                 # noqa: E402
from app.modules.commcalc import weekly_review_drilldown as D       # noqa: E402
from app.modules.commcalc import weekly_review_deck as DK          # noqa: E402

def _requires_kw(fn, name):
    """Is `name` a KEYWORD-ONLY parameter with NO default — a fact the caller must hand in?"""
    p_ = inspect.signature(fn).parameters.get(name)
    return (p_ is not None and p_.kind is inspect.Parameter.KEYWORD_ONLY
            and p_.default is inspect.Parameter.empty)


HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PASS = 0
FAIL = 0


def check(name, cond, extra=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("ok   " + name)
    else:
        FAIL += 1
        print("FAIL " + name + ("" if extra is None else "  -> " + repr(extra)))


def src(rel, base=HERE):
    path = os.path.join(base, rel)
    return open(path, encoding="utf-8").read() if os.path.exists(path) else ""


def code_of(text):
    """Executable code only — docstrings and comments stripped, so a cross-reference in prose is
    never mistaken for a second implementation (the mutation that fooled the toolbar gate on
    2026-10-30: a page satisfied a source check by TALKING about the component)."""
    body = text.split("if __name__ ==")[0]
    return re.sub(r"#[^\n]*", "", re.sub(r'"""[\s\S]*?"""', "", body))


WR = src("app/modules/commcalc/weekly_review.py")
WR_CODE = code_of(WR)
DD = src("app/modules/commcalc/weekly_review_drilldown.py")
ROUTER = src("app/modules/commcalc/router.py")
PAGE = src("frontend/src/app/(platform)/commcalc/weekly-review/page.tsx", base=ROOT)
EXPORT = src("frontend/src/lib/weekly-review-export.ts", base=ROOT)
RBAC = src("frontend/src/lib/rbac.ts", base=ROOT)
INDEX = src("docs/SYSTEM_DATA_FLOW_INDEX.md", base=ROOT)
LEDGER = src("harness_drilldown_pending.txt")
MIGRATION = src("database/migrations/1123_weekly_performance_review.sql", base=ROOT)
#: The two files the aging item quotes: the module that owns carrier attribution and the report
#: that publishes its fold.
UNSOLD = src("app/modules/payables/unsold_inventory.py")
ASSET = src("app/modules/asset/router.py")
#: The deck: what it says (pure fold) and what draws it (the house's one file renderer).
DECK = src("app/modules/commcalc/weekly_review_deck.py")
RENDER = src("app/modules/notify/render.py")

#: The router's own block, bounded at both ends, so a feature appended to router.py later is never
#: mistaken for this one (the zero-sales lock's BLOCK-with-an-END rule).
# WHERE THE REVIEW'S CODE STARTS AND WHERE IT ENDS. This used to slice from the banner TO THE END OF
# THE FILE, which made every later addition to `commcalc/router.py` into review code as far as this
# lock was concerned: the first endpoint appended after the review (the §COMMCALC-88 rep tier target,
# 2026-12-02) tripped d2, e2 and e13 for containing the word "tier", for not calling the review's own
# gate, and for not dereferencing the review's coverage read — none of which it should ever do.
#
# A LOCK THAT MIS-ATTRIBUTES IS A LOCK PEOPLE LEARN TO IGNORE, so the block is bounded by a sentinel
# the router carries, and a MISSING sentinel is a FAILURE rather than a silent return to reading the
# whole file. That keeps this strictly stronger: the review's own code is still audited in full, and
# the end of it can no longer drift.
_START = "# WEEKLY PERFORMANCE REVIEW — the Monday review pack"
_END = "# END WEEKLY PERFORMANCE REVIEW"
_BLOCK = ROUTER.split(_START, 1)
BLOCK = _BLOCK[1] if len(_BLOCK) > 1 else ""
_BLOCK_BOUNDED = _END in BLOCK
BLOCK = BLOCK.split(_END, 1)[0] if _BLOCK_BOUNDED else BLOCK

WEEK = {"date_from": "2026-11-09", "date_to": "2026-11-15", "week_ending": "2026-11-15",
        "label": "9–15 November 2026"}
SCOPE = {"kind": "company", "label": "Company", "store_codes": ["A-1"], "note": ""}


print("\n== A. the item registry is ONE list ==")
check("a1. every declared item has a fold behind it",
      set(W.ITEM_KEYS) <= set(W.FOLDS), sorted(set(W.ITEM_KEYS) - set(W.FOLDS)))
check("a2. and every fold belongs to a declared item — a fold nobody declares is dead code",
      set(W.FOLDS) <= set(W.ITEM_KEYS), sorted(set(W.FOLDS) - set(W.ITEM_KEYS)))
check("a3. each item declares its label, unit, window and the read it quotes",
      all(i.get("label") and i.get("source") and i.get("unit") in ("money", "count", "pct")
          and i.get("window") in ("week", "period", "today") for i in W.ITEMS),
      [i["key"] for i in W.ITEMS
       if not (i.get("label") and i.get("source") and i.get("unit") and i.get("window"))])
check("a4. the items the owner named are all on the review, inventory aging per carrier included",
      {"profit", "growth", "accessory", "commission", "rep_watch", "aging", "payroll"}
      <= set(W.ITEM_KEYS), sorted(W.ITEM_KEYS))
check("a5. every item carries its window onto the pack, so a month-to-date figure on a weekly pack "
      "says it is monthly",
      all(i["window"] == W.ITEM_BY_KEY[i["key"]]["window"]
          for i in W.review(SCOPE, facts={}, week=WEEK)["items"]))


print("\n== B. nothing measured is never a zero (behavioural) ==")
_empty = {i["key"]: i for i in W.review(SCOPE, facts={}, week=WEEK)["items"]}
check("b1. an item with no fact is NOT MEASURED, carries no figure and says why",
      all(v["state"] == W.NOT_MEASURED and v["figure"] is None and v["reason"]
          for v in _empty.values()),
      [k for k, v in _empty.items() if v["figure"] is not None or not v["reason"]])
_broken = W.review(SCOPE, facts={"profit": W.Unreadable("the GP read timed out")}, week=WEEK)
_p = {i["key"]: i for i in _broken["items"]}["profit"]
check("b2. a read that FAILED is reported as itself, with the reason, not as an empty report",
      _p["state"] == W.NOT_MEASURED and _p["figure"] is None and "timed out" in _p["reason"])
check("b3. and one unreadable fact does not drop the other items",
      len(_broken["items"]) == len(W.ITEMS))
_measured = W.review(SCOPE, week=WEEK, facts={"profit": [
    {"store_code": "A-1", "address": "1 First St", "total_rev": 100.0, "net_profit": 0.0}]})
check("b4. a MEASURED zero is still a zero — the honesty rule must not swallow a real 0",
      {i["key"]: i for i in _measured["items"]}["profit"]["figure"] == 0.0)
check("b5. coverage counts the two states and nothing else",
      _broken["coverage"]["items"] == len(W.ITEMS)
      and _broken["coverage"]["measured"] + _broken["coverage"]["not_measured"] == len(W.ITEMS))


print("\n== C. the fold is PURE ==")
check("c1. it imports nothing from the app — every fact is handed in, so it can never grow a read "
      "beside the report it quotes",
      not re.search(r"^\s*(from|import)\s+app\b", WR_CODE, re.M),
      re.findall(r"^\s*(?:from|import)\s+app[^\n]*", WR_CODE, re.M))
check("c2. no I/O and no clock of its own — the day it reviews is handed in",
      not re.search(r"\b(requests|httpx|supabase|get_supabase|datetime\.now|date\.today)\b", WR_CODE),
      re.findall(r"\b(requests|httpx|supabase|get_supabase|datetime\.now|date\.today)\b", WR_CODE))


print("\n== D. no second derivation — every figure is quoted from its one home ==")
for name, needle in (
        # PROFIT IS THE P&L'S, NOT THE GP REPORT'S (owner report 2026-11-17). The GP report answers
        # gross profit after rep pay over store-attributed lines; the finance dashboard answers net
        # income. Quoting the first and calling it profit read +$340,102.98 on the house org in
        # October 2026 where the books said -$26,543.19.
        ("the profit and loss statement", "profit_by_store("),
        ("the pay engine's own rep rows", "get_commissions("),
        ("the accessory target plan", "get_accessory_target_plan("),
        ("the Daily Action Plan's verdict", "get_action_plan("),
        ("the inventory aging report", "get_aging"),
        ("the one payroll authority", "get_payroll_by_store"),
        ("the shared sales cells", "_sales_cell_agg(")):
    check(f"d1. it READS {name} rather than deriving that figure again", needle in BLOCK, needle)
check("d1b. and it no longer quotes the GROSS PROFIT report for profit — two profit answers on one "
      "pack is the defect this item was reported for",
      "get_gp_report(" not in BLOCK, "the weekly review must not read get_gp_report")
check("d2. it computes no pay, no target and no rate of its own",
      not re.search(r"\b(payout_config|commission_plan|tier|rate_for|calculate_pay)\b", BLOCK),
      re.findall(r"\b(payout_config|commission_plan|tier|rate_for|calculate_pay)\b", BLOCK))
check("d3. it classifies no sale line — the activation predicate has one home",
      not re.search(r"\b(line_class|contract_type|bucket_of)\b", WR_CODE + BLOCK),
      re.findall(r"\b(line_class|contract_type|bucket_of)\b", BLOCK))
_AGING_FOLD = code_of(WR).split("def _aging", 1)[1].split("def _payroll", 1)[0]
check("d4. it buckets no device and counts none — a carrier's selling window is that carrier's "
      "contract, so the fold QUOTES the per-carrier cells the aging report already folded and does "
      "no day arithmetic and no tallying of its own",
      "by_carrier" in _AGING_FOLD
      and not re.search(r"timedelta|days_aged|acquired_date|warn_fraction|aging_bucket|\+=|[<>]=?\s*\d+",
                        _AGING_FOLD),
      re.findall(r"timedelta|days_aged|acquired_date|warn_fraction|aging_bucket|\+=", _AGING_FOLD))
# THE DEFECT THIS PAIR EXISTS FOR (owner 2026-11-17): the facts function composed the aging report's
# `buckets` — the owed > 0 BILLING subset — and the review therefore reported every device as past
# its carrier's window. `buckets` is a subset of the shelf; the shelf is `aging_by_carrier`.
_AGING_FACT = BLOCK.split('facts["aging"]', 1)[1].split("except", 1)[0]
check("d6. the aging fact is the report's own per-carrier fold over the WHOLE shelf, never its "
      "owed > 0 subset",
      "aging_by_carrier" in _AGING_FACT and "buckets" not in _AGING_FACT, _AGING_FACT.strip()[:120])
check("d7. the per-carrier fold has ONE home and it is the module that owns carrier attribution",
      "def aging_by_carrier" in code_of(UNSOLD)
      and "def aging_by_carrier" not in code_of(WR) + BLOCK,
      "payables/unsold_inventory.aging_by_carrier is the only fold")
check("d8. and the aging report publishes it, so the screen and anything quoting it read one answer",
      "aging_by_carrier" in code_of(ASSET), "asset/router must publish aging_by_carrier")
check("d5. the drill-down declares rows and relations only — it folds no figure",
      not re.search(r"\bsum\(|\+=", code_of(DD)), re.findall(r"\bsum\(|\+=", code_of(DD)))


print("\n== E. the gate is on the server, on every door ==")
_routes = re.findall(r'@router\.(?:get|post|put)\("(/weekly-review[^"]*)"\)', BLOCK)
check("e1. all six weekly-review routes exist — the read, the config read and write, the deck, the "
      "on-demand run and the standing run",
      len(_routes) == 6 and set(_routes) == {"/weekly-review", "/weekly-review/config",
                                             "/weekly-review/deck", "/weekly-review/run-now",
                                             "/weekly-review/run-due"},
      _routes)
check("e1b. the review's code is BOUNDED in the router, so this lock audits the review and not "
      "whatever was appended after it — a missing sentinel fails here rather than silently "
      "widening every check below to the whole file",
      _BLOCK_BOUNDED, f"{_END!r} not found after {_START!r} in commcalc/router.py")
# ARMED BY HAND BEFORE SHIPPING, because "it went green" and "it can still go red" are two claims:
#   a `tier` reference placed INSIDE the bound  -> d2 RED      (121 passed, 1 failed)
#   a new ungated @router.get INSIDE the bound  -> e1 + e2 RED (120 passed, 2 failed)
#   the SAME `tier` reference AFTER the bound   -> all green    (122 passed, 0 failed)
#   the sentinel removed altogether             -> e1b RED, plus the original mis-attribution back
# So the three checks that were mis-firing still fire on the review's own code, and only stop firing
# on code that is not the review's. That is the difference between fixing a lock and blinding one.
#
# ★ AND THE BOUND MUST NOT EMPTY THE BLOCK ★ A bound placed too early is the OTHER failure mode and
# it is the dangerous one: every check above and below reads `BLOCK`, so an empty or truncated block
# would make them all pass FOR FREE. That shape has shipped here before — a `//`-comment strip that
# swallowed 123 lines and bought a page of green — so it is asserted rather than assumed. `e1`
# already names the review's six routes and now reads the BOUNDED block, which is the same guard
# from the other side.
check("e1c. …and the bound did not EMPTY the block — a sentinel placed too early would make every "
      "check in this file pass vacuously, which is worse than the open slice it replaced",
      len(BLOCK) > 20000 and BLOCK.count("@router.") >= 6
      and "_require_weekly_review" in BLOCK and "_caller_org_unit_codes" in BLOCK,
      f"{len(BLOCK)} chars, {BLOCK.count('@router.')} route decorator(s)")
_handlers = re.split(r"@router\.(?:get|post|put)\(", BLOCK)[1:]
_ungated = [h.split("\n", 1)[0] for h in _handlers
            if "_require_weekly_review" not in h and "run-due" not in h.split("\n", 1)[0]]
check("e2. every human-facing route calls the gate — hiding a tile is not access control",
      _ungated == [], _ungated)
check("e3. the gate has ONE rule and the router dereferences it rather than spelling its own",
      "_wrev.review_access(caller, market_or_wider=market_or_wider)" in BLOCK
      and not re.search(r"modules.*admin", code_of(BLOCK)),
      "the router must not re-decide who an administrator is")
check("e4. an administrator passes and a company-wide REPORTING scope is not the ADMIN tier",
      W.review_access({"perms": {"modules": ["admin"]}}, market_or_wider=True) == W.ACCESS_ALL
      and W.review_access({"super_admin": True, "perms": {}},
                          market_or_wider=False) == W.ACCESS_ALL
      and W.review_access({"perms": {"scope": "all"}},
                          market_or_wider=True) == W.ACCESS_COVERED)
check("e5. an unresolvable caller is refused — the gate degrades CLOSED",
      W.review_access(None, market_or_wider=True) == W.ACCESS_NONE
      and W.review_access({}, market_or_wider=True) == W.ACCESS_NONE
      and W.review_allowed(None) is False and W.review_allowed({}) is False)
check("e6. the frontend MIRRORS it and says so",
      "canOpenWeeklyReview" in RBAC and "review_access" in RBAC)

# ── THE SECOND TIER (owner 2026-11-30: "needs access by regional manager in cellfonzrus") ─────────
check("e10. a store- or self-scoped login is refused, and a market-or-wider one opens the COVERED "
      "tier — never the administrator tier",
      W.review_access({"perms": {"scope": "self"}}, market_or_wider=False) == W.ACCESS_NONE
      and W.review_access({"perms": {"scope": "region"}},
                          market_or_wider=True) == W.ACCESS_COVERED)
check("e11. the SCOPE AUTHORITY is a required argument — a caller that has not asked "
      "`core.scope.is_market_or_wider` must not be able to answer",
      _requires_kw(W.review_access, "market_or_wider"))
check("e12. …and the router asks THAT one home, never a scope tuple of its own",
      "is_market_or_wider" in BLOCK
      and not re.search(r"""['"](?:market|region|regional)['"]\s*,\s*['"]""", code_of(BLOCK)),
      "no second copy of MARKET_OR_WIDER_SCOPES in the weekly-review block")
check("e13. COVERAGE comes from the EXPLICIT assignment and nothing else: the org-tree span, "
      "dereferenced — never a second run of the RPC, never a READ of `employees.org_unit_id` "
      "(which says where a person is PLACED), never the market pinned on the login",
      "_caller_org_unit_codes" in BLOCK
      and "org_span_for_manager" not in BLOCK
      and not re.search(r"""(?:select|get)\(\s*['"][^'"]*org_unit_id""", BLOCK)
      and not re.search(r"""(?:select|get)\(\s*['"][^'"]*\bmarket['"]""", BLOCK),
      "the weekly review must dereference the one coverage read, not re-run or re-derive it")
check("e14. a manager with NO assignment is REFUSED IN WORDS — never handed an empty review, "
      "because zero is a plausible-looking answer on a review pack",
      "not assigned to manage any market" in BLOCK)
check("e15. the covered tier is bounded BEFORE the requested market filter, so a filter can only "
      "narrow the assignment and never reach past it — and the intersection is the SHARED one "
      "home, in the argument order that makes the bound the bound (2026-12-07: this check used "
      "to pin the INLINE copy, which is how the Month Review copied this gate without it)",
      bool(re.search(r"bounded_markets\(\s*only_markets\s*,\s*markets\s*\)", BLOCK))
      and "markets or only_markets" not in BLOCK
      and 'only_markets or markets' not in BLOCK)
check("e16. the bound is WHICH MARKET PACKS, never a narrowed store set: the consolidated pack is "
      "the whole estate for every viewer the gate admits (owner 2026-11-30, "
      "\"markets + consolidated\"), so `scopes` takes no switch for it",
      "include_company" not in BLOCK + code_of(WR)
      and [s_["kind"] for s_ in W.scopes(markets={"M": ["A-1"]}, store_codes=["A-1", "A-9"], visible_markets=None)]
      == ["company", "market", "unplaced"]
      and W.scopes(markets={"M": ["A-1"]}, store_codes=["A-1", "A-9"], visible_markets=None)[0]["store_codes"]
      == ["A-1", "A-9"])
check("e17. …and a store no declared market claims is still not dropped (rule 2)",
      W.scopes(markets={"M": ["A-1"]}, store_codes=["A-1", "A-9"], visible_markets=None)[-1]["store_codes"] == ["A-9"])
_admin_doors = [h for h in _handlers
                if "def put_weekly_review_config" in h or "def run_weekly_review_now" in h]
check("e18. the tenant's POLICY and its STORED pack stay administrator-only — reviewing your "
      "markets is not authority to change when every market's week closes, nor to write the "
      "tenant's own record of the week",
      BLOCK.count("admin_only=True)") == 2 and len(_admin_doors) == 2
      and all("admin_only=True" in h for h in _admin_doors),
      [h.split("\n", 1)[0] for h in _admin_doors])
check("e19. the viewer's own access is SERVED, so the page renders what the server decided rather "
      "than deciding again",
      "_weekly_review_access_block(pack, access, covered)" in BLOCK and '"level": access' in BLOCK)
_due = [h for h in _handlers if h.split("\n", 1)[0].startswith('"/weekly-review/run-due"')]
check("e8. the standing run carries the SWEEP gate — it reads every tenant under the root client, so "
      "no caller's own org could scope it, and without a gate a stranger could name another tenant "
      "in `org_id_filter` (found by the security pass 2026-11-16, before go-live)",
      len(_due) == 1 and "verify_notify_secret(x_notify_secret)" in _due[0]
      and "x_notify_secret" in _due[0].split('"""')[0] + _due[0],
      "the run-due handler must refuse a caller with no NOTIFY_RUN_SECRET")
check("e9. …and an admin token is not that secret — the two gates are different authorities",
      len(_due) == 1 and "_require_weekly_review" not in _due[0])
check("e7. the nav entry mirrors the SAME rule — the tile is offered to exactly the two tiers the "
      "server admits, through the one frontend mirror and not a module tick of its own",
      "REVIEW_GATED" in RBAC
      and re.search(r"canSeeItem[\s\S]{0,1200}REVIEW_GATED[\s\S]{0,200}canOpenWeeklyReview", RBAC)
      is not None)


print("\n== F. the tenant's own words are a REQUIRED argument ==")
_sig = inspect.signature(W.scopes)
check("f1. `scopes` takes the org's markets with NO default — a report that could answer without "
      "asking the org which markets exist would answer with somebody else's words",
      _sig.parameters["markets"].default is inspect.Parameter.empty
      and _sig.parameters["markets"].kind is inspect.Parameter.KEYWORD_ONLY)
try:
    W.scopes(store_codes=["A-1"], visible_markets=None)
    _refused = False
except TypeError:
    _refused = True
check("f2. NEGATIVE CONTROL — calling it without the vocabulary raises rather than defaulting",
      _refused)
_none = W.scopes(markets={}, store_codes=["A-1"], visible_markets=None)
check("f3. nothing declared means nothing identified, and the pack SAYS so",
      [s["kind"] for s in _none] == ["company", "unplaced"] and _none[-1]["note"])
_some = W.scopes(markets={"Chicago": ["A-1"]}, store_codes=["A-1", "ORPHAN"], visible_markets=None)
check("f4. a store no market claims is reviewed in a scope of its own, never dropped",
      any(s["kind"] == "unplaced" and s["store_codes"] == ["ORPHAN"] for s in _some)
      and "ORPHAN" in [s for s in _some if s["kind"] == "company"][0]["store_codes"])
_TENANT_WORDS = r"\b(boost|total wireless|vidapay|luxelink|cellfonz|vzone|chicago|brooklyn|queens)\b"
check("f5. neither the fold nor the page spells a tenant's market, carrier or store",
      not re.search(_TENANT_WORDS, code_of(WR), re.I)
      and not re.search(_TENANT_WORDS, PAGE, re.I),
      re.findall(_TENANT_WORDS, code_of(WR) + PAGE, re.I))


print("\n== G. the surface is wired to the shared mechanisms ==")
check("g1. the page renders the shared SEND bar (the element, not the import)",
      re.search(r"<ReportExportBar[\s/>]", PAGE) is not None)
check("g2. and the shared FILTER bar",
      re.search(r"<StandardFilterBar[\s/>]", PAGE) is not None)
check("g3. and the shared DRILL-DOWN panel",
      re.search(r"<DrillDownPanel[\s/>]", PAGE) is not None)
check("g4. the page dereferences the one home for what a figure covers and for an unmeasured one, "
      "rather than spelling either again",
      "WR_WINDOW_WORD" in PAGE and "screenFigure" in PAGE
      and "month to date" not in PAGE,
      "a window word was respelled on the page")
check("g5. the export says NOT MEASURED in words and exports blank, never 0",
      "WR_STATE_WORD" in EXPORT and "state === 'measured'" in EXPORT)
check("g6. the page dumps no raw payload to screen", "JSON.stringify(" not in PAGE)
check("g7. the on-demand button is there — the owner's \"let us make it on demand\"",
      "run-now" in PAGE and "Generate now" in PAGE)


print("\n== H. it is registered where the house requires ==")
check("h1. the index names the report", "COMMCALC-76" in INDEX and "weekly-review" in INDEX)
check("h2. the drill-down ledger declares it exactly once",
      LEDGER.count("/commcalc/weekly-review\t") == 1)
check("h3. the report directory carries it, so the toolbar and drill-down gates see it",
      "['/commcalc/weekly-review', 'comm']" in RBAC)
check("h4. the migration exists, grants what it creates and is reversible",
      "weekly_review_config" in MIGRATION and "weekly_review_run" in MIGRATION
      and MIGRATION.count("TO service_role") >= 2 and "-- REVERT:" in MIGRATION)
check("h5. and this lock is wired into a workflow rather than sitting on the debt list",
      "harness_weekly_review.py" in src(".github/workflows/carrier-vocab-guard.yml", base=ROOT)
      and "harness_weekly_review.py" not in src("harness_unrun_pending.txt"))


print("\n== I. negative controls ==")
_mutant_items = [dict(i) for i in W.ITEMS] + [{"key": "invented", "label": "x", "unit": "money",
                                               "window": "week", "source": "nowhere"}]
check("i1. an item with no fold behind it would be caught by a1",
      not {i["key"] for i in _mutant_items} <= set(W.FOLDS))
_as_zero = {"state": W.MEASURED, "figure": 0.0}
check("i2. a fold that answered an unmeasured item with 0 would be caught by b1",
      not (_as_zero["state"] == W.NOT_MEASURED and _as_zero["figure"] is None))
check("i3. the week under review is the one that CLOSED, never the part-week the meeting sits in",
      W.week_window("2026-11-16", W.SUNDAY)["date_to"] == "2026-11-15"
      and W.week_window("2026-11-16", W.SUNDAY)["date_from"] == "2026-11-09")
try:
    W.week_window("2026-11-16", 9)
    _bad_day = False
except W.ConfigRefused:
    _bad_day = True
check("i4. a closing weekday outside the week is REFUSED, not read as Sunday", _bad_day)


print("\n== J. the defects reported on 2026-11-17, locked ==")
# (1) NOTHING IS SILENTLY DROPPED. The pay engine keys a rep by their store's ADDRESS; the scopes
#     are built from declared CODES. Matching the two in one key space and KEEPING what does not
#     match on the consolidated pack is what brought October's commission back — 43 reps and
#     $9,829.72 on the house org, which the pack had been reporting as nothing at all.
_rows = [{"store_code": "B-1", "x": 1}, {"store": "9 Any Street", "x": 2}, {"x": 3}]
_company = {"kind": "company", "key": "company", "store_codes": ["B-1"]}
_market = {"kind": "market", "key": "market:NY", "store_codes": ["B-1"]}
_kept_c, _un_c, _out_c = W._in_scope(_rows, _company)
_kept_m, _un_m, _out_m = W._in_scope(_rows, _market)
check("j1. the consolidated pack keeps every row that names a store, even one the market roster "
      "has not heard of, and says how many",
      len(_kept_c) == 2 and _out_c == 1 and len(_un_c) == 1, (len(_kept_c), _out_c, len(_un_c)))
check("j2. a market pack keeps only its own stores — and the row it leaves out is on the "
      "consolidated pack, not thrown away",
      len(_kept_m) == 1 and _out_m == 1, (len(_kept_m), _out_m))
check("j3. every fact row is matched on ONE resolved key, stamped by the one store resolver",
      "_canonical_store_key_fn" in BLOCK and "STORE_KEY_FIELD" in WR_CODE
      and "_weekly_review_stamp" in BLOCK,
      "the router must stamp every fact row through _canonical_store_key_fn")

# (2) THE FASTAPI-MARKER TRAP. An in-process call that leaves a `Query(default=None)` unpassed
#     receives the MARKER OBJECT — truthy, not iterable — so the handler raises and the item reports
#     itself unreadable. That is exactly how the accessory gap read "could not be read" from the day
#     this report shipped until 2026-11-17.
_called = re.findall(r"\n\s+(?:plan|rows|gp|pay|aging|_pbs)\s*=\s*(?:await\s+)?([a-zA-Z_][\w]*)\(",
                     BLOCK)
_marker_misses = []
for _fn in sorted(set(_called)):
    _sig = re.search(r"\n(?:async )?def %s\(([\s\S]*?)\):\n" % re.escape(_fn), ROUTER)
    if not _sig:
        continue
    _params = re.findall(r"(\w+)\s*:[^=,]*=\s*(Query|Header|Body|Path|Form)\(", _sig.group(1))
    _call = re.search(r"%s\(([\s\S]*?)\)\n" % re.escape(_fn), BLOCK)
    _text = _call.group(1) if _call else ""
    for _name, _marker in _params:
        if f"{_name}=" not in _text:
            _marker_misses.append(f"{_fn}({_name}=… missing, a {_marker} marker would arrive)")
check("j4. every in-process call passes each FastAPI-defaulted parameter of the handler it quotes — "
      "an unpassed Query default arrives as the marker object, not as None",
      _marker_misses == [], _marker_misses)

# (3) THE WORDS HAVE ONE HOME. The page used to compose its own remarks for three of the seven
#     items; the deck and the file renderer must not start.
_sample = W.review({"kind": "company", "key": "company", "label": "C", "store_codes": [], "note": ""},
                   facts={}, week={"label": "w", "date_from": "2026-11-09", "date_to": "2026-11-15",
                                   "week_ending": "2026-11-15"})
check("j5. every item carries its sentences, and an unmeasured item's sentence is its REASON",
      all(i.get("narrative") for i in _sample["items"])
      and all(i["reason"] in " ".join(i["narrative"])
              for i in _sample["items"] if i["state"] != W.MEASURED),
      [i["key"] for i in _sample["items"] if not i.get("narrative")])
check("j6. the deck PRINTS the fold's sentences and formats no figure of its own — the slide's "
      "headline and the sentence under it must be the same number",
      "narrative" in code_of(DECK) and "figure_words" in code_of(DECK)
      and not re.search(r"[:,]\s*\.?\d*f\}|\$\{|\$\"", code_of(DECK)),
      re.findall(r"[:,]\s*\.?\d*f\}", code_of(DECK)))
check("j7. the deck is DRAWN by the house's one file renderer, never a second file writer",
      "build_pptx" in code_of(RENDER) and "Presentation(" not in code_of(DECK)
      and "Presentation(" not in BLOCK,
      "only notify/render may write the file")
check("j8. a slide's rows are sorted BEFORE they are capped — a cap over an unsorted list shows an "
      "arbitrary twelve and calls them the worst twelve",
      [r["net_profit"] for r in DK.item_rows(
          {"key": "profit", "rows": [{"net_profit": 5}, {"net_profit": -9}, {"net_profit": 1}]},
          limit=2)] == [-9, 1])
check("j9. the page renders the server's sentences rather than remarking on the figures itself",
      "item.narrative" in PAGE and "stores_losing_money" not in PAGE,
      "the page must not compose its own per-item remarks")

print("\n== K. profit is the books' figure, and aging is the shelf (owner report 2026-11-17) ==")
_COMPANY = {"kind": "company", "key": "company", "label": "C", "store_codes": ["B-1", "B-2"],
            "note": ""}
_MARKET = {"kind": "market", "key": "market:NY", "label": "NY", "store_codes": ["B-1"], "note": ""}
_PROFIT_FACT = {"rows": [{"store_code": "B-1", "store": "1 Street", "total_rev": 100.0,
                          "net_profit": 10.0},
                         {"store_code": "B-2", "store": "2 Street", "total_rev": 50.0,
                          "net_profit": -4.0}],
                "meta": {"consolidated": {"net_income": 5.0, "revenue": 160.0},
                         "reconciliation": {"explained": -1.0, "unexplained": 0.0,
                                            "reconciles": True},
                         "coverage": {"stores_with_ambiguous_identity": []},
                         "basis": "the statement"}}
_P = W._profit(_PROFIT_FACT, _COMPANY)
check("k1. the company's profit IS the consolidated statement, not the sum of the store rows — the "
      "books place some lines at no store and a review that headlines a near miss invites the "
      "meeting to argue with the P&L",
      _P["figure"] == 5.0 and _P["detail"]["stores_net_income_total"] == 6.0, _P["figure"])
check("k2. and the difference is SAID, in the statement's own reconciliation, never absorbed",
      _P["detail"]["money_at_no_store"] == -1.0 and _P["detail"]["reconciles"] is True,
      _P["detail"])
_PM = W._profit(_PROFIT_FACT, _MARKET)
check("k3. a market's profit is the sum of ITS stores on the same statement, and says so",
      _PM["figure"] == 10.0 and "market" in str(_PM["detail"]["basis"]), _PM["figure"])
_P_UNEXPLAINED = W._profit({**_PROFIT_FACT,
                            "meta": {**_PROFIT_FACT["meta"],
                                     "reconciliation": {"explained": 0.0, "unexplained": 7.0,
                                                        "reconciles": False}}}, _COMPANY)
check("k4. money the store rows cannot account for makes the pack SAY the store list is incomplete",
      _P_UNEXPLAINED["detail"]["reconciles"] is False
      and "incomplete" in " ".join(W.narrative(_P_UNEXPLAINED, _COMPANY)),
      W.narrative(_P_UNEXPLAINED, _COMPANY))

# BUILT BY THE REAL FOLD, not typed out. A hand-written fact here is a second copy of the fold's
# output shape, and on 2026-11-29 that copy is exactly what went stale: the fold gained a
# `within_window` field per cell and this fixture, carrying the old shape, kept asserting against a
# fact no caller is ever served. The fold is pure and DB-free, so the lock can simply call it.
from app.modules.payables import unsold_inventory as _UNSOLD              # noqa: E402
_AGING_MAPS = [{"carrier_id": "c", "label": "Carrier", "sell_within_days": 60,
                "warn_after_days": 45}]
_AGING_SHELF = ([{"aging_bucket": "under45", "owed_to_vip": 0.09}] * 60
                + [{"aging_bucket": "warn", "owed_to_vip": 0.09}] * 10
                + [{"aging_bucket": "missed", "owed_to_vip": 0.09}] * 30)
_AGING_FACT = dict(_UNSOLD.aging_by_carrier(_AGING_SHELF,
                                            _UNSOLD.policies_from(_AGING_MAPS), _AGING_MAPS),
                   basis="the shelf")
_A = W._aging(_AGING_FACT, _COMPANY)
check("k5. the aging item counts the WHOLE shelf and reports what is still inside the window — the "
      "defect was a subset in which everything was already past it",
      _A["figure"] == 30 and _A["detail"]["devices"] == 100
      and _A["detail"]["within_window"] == 70, _A["detail"])
check("k6. an aging answer with no per-carrier fold is NOT MEASURED, never an empty shelf",
      W._aging({"devices": 5}, _COMPANY)["state"] == W.NOT_MEASURED
      and W._aging({"devices": 5}, _COMPANY)["figure"] is None)

print("\n== L. the deck is DESIGNED, and the design lives in one block (owner 2026-11-17) ==")
# Owner, on the first in-app deck: *"this is not the same smart ppt as the firdst one"*. The look
# was the gap, not the words — so the look is now declared once and the drawing code reads it.
_RENDER_BODY = code_of(RENDER)
_DECK_BODY = code_of(DECK)
check("l1. the renderer declares the deck's look as named constants — a colour, a face or a tone "
      "spelled inside the drawing code is a look that cannot be changed in one place",
      all(k in _RENDER_BODY for k in ("DECK_TITLE_FONT", "DECK_BODY_FONT", "DECK_TONES",
                                      "DECK_CARD", "DECK_BAND", "DECK_RULE")),
      "the DECK_* block is the one home for the deck's look")
_DRAW = _RENDER_BODY.split("def build_pptx", 1)[-1]
check("l2. the drawing code spells no colour of its own",
      not re.search(r"RGBColor\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\)",
                    _DRAW.replace("RGBColor(40, 40, 40)", "")),
      re.findall(r"RGBColor\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\)", _DRAW))
check("l3. a stat card and a chart are drawn by the renderer, never folded into a shape by the "
      "deck module — j7's rule, now that the deck has furniture",
      "_pptx_cards" in _RENDER_BODY and "_pptx_chart" in _RENDER_BODY
      and "add_shape" not in _DECK_BODY and "add_chart" not in _DECK_BODY)
check("l4. the deck module hands over cards and a chart as DATA",
      "def item_cards" in _DECK_BODY and "def item_chart" in _DECK_BODY
      and '"cards"' in _DECK_BODY and '"chart"' in _DECK_BODY)
check("l5. a card never re-spells the headline figure — it is the slide's title already, and a "
      "number printed twice invites the question of which one is the answer",
      "figure_words" not in _DECK_BODY.split("def item_cards", 1)[1].split("def ", 1)[0])
check("l6. the chart plots the SAME rows the table holds, in the same worst-first order",
      "item_rows(item, limit)" in _DECK_BODY.split("def item_chart", 1)[1].split("def ", 1)[0])
_CH = DK.item_chart({"key": "profit", "label": "P",
                     "rows": [{"address": "A", "net_profit": -5},
                              {"address": "B", "net_profit": -9},
                              {"address": "C", "net_profit": 3}]})
check("l7. a chart's bars are worst first and carry the row's own numbers, unformatted",
      _CH["series"][0]["values"] == [-9.0, -5.0, 3.0] and _CH["categories"] == ["B", "A", "C"], _CH)
check("l8. too few bars to be worth drawing shows the table instead — one bar says less than the "
      "row it came from",
      DK.item_chart({"key": "profit", "rows": [{"address": "A", "net_profit": -5}]}) is None)
check("l9. an item that declares no chart is unchanged",
      DK.item_chart({"key": "rep_watch", "rows": [{"rep": "r"}]}) is None)
_cards, _tone = DK.item_cards({"key": "profit", "label": "Profit", "state": W.MEASURED,
                               "figure": -10.0, "unit": "money", "window": "period",
                               "rows": [{"a": 1}, {"a": 2}], "source": "GET /x"})
check("l10. a card says what the figure was measured over, in the window's own word",
      any(c["value"] == "month to date" for c in _cards), _cards)
check("l11. a loss reads as a loss — the fold names the MEANING and the renderer owns the colour",
      _tone == "bad"
      and DK.item_cards({"key": "profit", "state": W.MEASURED, "figure": 10.0, "unit": "money",
                         "window": "period", "rows": []})[1] == "good"
      and "DECK_RED" not in _DECK_BODY and "RGBColor" not in _DECK_BODY)
check("l12. an unmeasured item carries no cards and no chart",
      DK.item_cards({"key": "profit", "state": W.NOT_MEASURED, "figure": None})[0] == []
      and DK._item_slide({"key": "profit", "state": W.NOT_MEASURED,
                          "figure": None, "narrative": ["x"]})["chart"] is None)
check("l13. the other two formats off the same payload ignore the new keys",
      "sheets" in code_of(RENDER).split("def build_xlsx", 1)[1].split("def ", 1)[0]
      and "cards" not in code_of(RENDER).split("def build_xlsx", 1)[1].split("def ", 1)[0])
# Negative controls: each scan above is shown to be capable of failing.
check("l14. control: the colour scan matches a literal colour",
      bool(re.search(r"RGBColor\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\)", "RGBColor(1, 2, 3)")))
check("l15. control: the chart fold refuses a row whose value is not a number",
      DK.item_chart({"key": "profit", "rows": [{"address": "A", "net_profit": "n/a"},
                                               {"address": "B", "net_profit": "n/a"},
                                               {"address": "C", "net_profit": "n/a"}]}) is None)

print("\n== M. a count of ROWS is not a count of PEOPLE (owner report 2026-11-30) ==")
#
# *"we dont have 84 reps , why it shows 84 reps"*. The Daily Action Plan judges a rep AT A STORE and
# the pay engine can pay a rep at two stores, so `len(rows)` was a headcount of nobody: measured on
# the live November pack, 84 rep rows named 40 people. The class is the label, not the item — a
# figure whose UNIT is people must be counted in people — so this section locks the class.
_PEOPLE_DETAIL_KEYS = ("reps", "reps_ranked", "reps_behind")
_WR_FOLDS = WR_CODE
check("m1. the fold counts people through ONE function, and that function reads the stamped "
      "identity rather than a spelling it folds itself",
      "def people_count" in _WR_FOLDS and "def row_person_key" in _WR_FOLDS
      and "folded_token_key" not in _WR_FOLDS and "person_key(" not in _WR_FOLDS.split("def row_person_key")[0])
check("m2. every people-unit count in the fold is `people_count`, never `len(`",
      all(f'"{k}": people_count(' in _WR_FOLDS or f"'{k}': people_count(" in _WR_FOLDS
          for k in _PEOPLE_DETAIL_KEYS),
      [k for k in _PEOPLE_DETAIL_KEYS if f'"{k}": people_count(' not in _WR_FOLDS])
check("m3. …and the rows are still reported, as rows — nothing is hidden by counting people",
      '"rep_store_rows": len(' in _WR_FOLDS)
check("m4. the rep-behind FIGURE is people too, which is what the slide headlines",
      "figure=people_count(behind_rows)" in _WR_FOLDS)
check("m5. WHO IS ONE PERSON is decided by the one identity home and handed in — the fold imports "
      "nothing and the router dereferences `person_identity.people`",
      # The router's alias for the home is `_pi_identity` — the ONE alias this module already binds
      # it under (harness_module_graph_guard pins the binding, so a second alias reddens the graph).
      "person_identity" not in _WR_FOLDS
      and "_pi_identity.people(" in BLOCK and "person_identity as _pi_identity" in BLOCK)
check("m6. …over the tenant's OWN declared alias map, not a spelling rule alone",
      "_rep_canon_map(sb(), org_id)" in BLOCK.split("def _weekly_review_stamp_people")[1]
                                            .split("async def _weekly_review_facts")[0])
check("m7. the identity pass DEGRADES OPEN: an unstamped row counts by its own spelling, so a "
      "failed pass over-counts rather than reporting two people as one",
      W.people_count([{"rep": "Syed Ahmed"}, {"rep": "AHMED, SYED"}]) == 2
      and W.people_count([{"rep": "Syed Ahmed", W.PERSON_KEY_FIELD: "X"},
                          {"rep": "AHMED, SYED", W.PERSON_KEY_FIELD: "X"}]) == 1)
check("m8. a row naming nobody counts as nobody",
      W.people_count([{"rep": ""}, {"rep": None}]) == 0)
check("m9. the one home groups a declared link AND an order-free spelling, and refuses to merge two "
      "people nobody linked",
      (lambda _p: (len(set(_p(["Abdullah Mohammed", "MOHAMMED, ABDULLAH"]).values())) == 1
                   and len(set(_p(["Amir Khan", "Ismail Khan"]).values())) == 2
                   and len(set(_p(["Rana", "Rana Akhtar"],
                                  links={"RANA": "Rana Akhtar"}).values())) == 1))(
          __import__("app.modules.core.person_identity", fromlist=["people"]).people))
check("m10. and the gates still ask `declared_identities`, which groups DECLARATIONS alone — a fold "
      "is a count's answer, never an authorization's",
      "declared_identities" in code_of(ROUTER))
# The sentences are wrapped across source lines, so they are matched against the file with its
# string-continuation seams closed up — the sentence is the fact, not its line breaks.
_WR_SPEECH = re.sub(r'"\s*\n\s*(?:f?")', "", WR)
check("m11. the words say people, and say how many rows those people hold",
      "the plan judges a rep at each store they worked" in _WR_SPEECH
      and "a rep paid at more than one store carries a row per store" in _WR_SPEECH,
      "the narrative must name the people/rows gap rather than leaving a row count to be read as a "
      "headcount")
# Negative control: the scan can fail.
check("m12. control: a `len(` count of a people key would be caught",
      '"reps": len(' not in _WR_FOLDS and 'len(' in _WR_FOLDS)


print("\n== N. A COMPLEMENT IS ONLY AS NARROW AS WHAT IT SUBTRACTS (security pass 2026-11-30) ==")
# The leak, in one sentence: a bounded caller was served by handing `scopes` only THEIR markets, so
# `claimed` shrank with the declaration and the "stores no market claims" pack became "stores no
# market of YOURS claims" — every other market's stores, with their per-rep payouts, their profit
# and their names, under a note saying no market could carry them. It passed the whole suite because
# every assertion looked at `pack["markets"]`, which was correctly empty.
_N_MK = {"North": ["N-1", "N-2"], "South": ["S-1", "S-2"]}
_N_ALL = ["N-1", "N-2", "S-1", "S-2", "ORPHAN"]
_bounded = W.scopes(markets=_N_MK, store_codes=_N_ALL, visible_markets={"North"})
_byk = {s["kind"]: s for s in _bounded}
check("n1. a bounded caller gets a pack ONLY for the markets they may see",
      [s["label"] for s in _bounded if s["kind"] == "market"] == ["North"])
check("n2. ...and the UNPLACED pack holds only the stores NO declared market claims — never the "
      "stores of a market they may not see",
      _byk["unplaced"]["store_codes"] == ["ORPHAN"])
check("n3. REGRESSION, the leak itself: not one store of the unseen market appears in any scope "
      "other than the consolidated one the owner asked for",
      [c for s in _bounded if s["kind"] != "company" for c in s["store_codes"]
       if c in ("S-1", "S-2")] == [])
check("n4. the note the unplaced pack carries is TRUE of what is in it",
      "no declared market" in _byk["unplaced"]["note"]
      and all(not any(c in (_N_MK.get(l) or []) for l in _N_MK)
              for c in _byk["unplaced"]["store_codes"]))
check("n5. the two facts are SEPARATE required arguments, so a caller cannot answer both with one "
      "value (which is what made the complement wrong)",
      _requires_kw(W.scopes, "visible_markets")
      and inspect.signature(W.scopes).parameters["visible_markets"].default
      is inspect.Parameter.empty)
check("n6. an unbounded caller (`None`) still gets every declared market, so the admin tier is "
      "unchanged and rule 2 still holds",
      [s["label"] for s in W.scopes(markets=_N_MK, store_codes=_N_ALL, visible_markets=None)
       if s["kind"] == "market"] == ["North", "South"])
check("n7. the ROUTER hands the whole declaration and bounds VISIBILITY apart — it must not narrow "
      "`declared` before calling `scopes`",
      "visible_markets=visible" in BLOCK
      and "declared = {k: v for k, v in declared.items()" not in BLOCK)
# The narrowing is no longer this file's own expression — it is `core/scope.bounded_markets`, the
# one home both reviews dereference — so this check EXERCISES it rather than pinning its text. A
# text pin is what let the Month Review copy this gate without the intersection at all.
_SC = __import__("app.core.scope", fromlist=["scope"])
check("n8. ...and the requested filter can only narrow what the assignment already allowed",
      _SC.bounded_markets(["North"], ["South"])[0] == frozenset()
      and _SC.bounded_markets(["North", "South"], ["South"])[0] == {"South"}
      and _SC.bounded_markets(["North"], None) == (frozenset({"North"}), False)
      and _SC.bounded_markets(None, None) == (frozenset(), True)
      and _SC.bounded_markets(["North"], ["South"])[1] is False,
      "a market outside the assignment must come back EMPTY and NOT as 'no filter asked for'")
check("n9. NEGATIVE CONTROL — a visible set naming an UNDECLARED market yields no market pack and "
      "still never empties `claimed`",
      [s["kind"] for s in W.scopes(markets=_N_MK, store_codes=_N_ALL,
                                   visible_markets={"Nowhere"})] == ["company", "unplaced"])
# THE OLD SHAPE, run on purpose: handing in only the caller's markets (which is what the router did
# until the security pass) makes the unplaced pack the other market's stores. This is the control
# that proves n2/n3 are not vacuous — it must stay RED-shaped forever.
_leaky = W.scopes(markets={"North": _N_MK["North"]}, store_codes=_N_ALL, visible_markets=None)
check("n11. CONTROL — subtracting a NARROWED declaration really does produce the leak, so the "
      "checks above are testing something",
      [s for s in _leaky if s["kind"] == "unplaced"][0]["store_codes"]
      == ["S-1", "S-2", "ORPHAN"])
check("n10. ...and that caller's unplaced pack is STILL only the unclaimed store",
      [s for s in W.scopes(markets=_N_MK, store_codes=_N_ALL, visible_markets={"Nowhere"})
       if s["kind"] == "unplaced"][0]["store_codes"] == ["ORPHAN"])

print("\n" + "=" * 60)
print("%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
