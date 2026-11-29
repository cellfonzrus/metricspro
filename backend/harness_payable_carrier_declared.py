"""THE LOCK — a carrier on a tenant's screen is a carrier that tenant DECLARES, and a table's shape
has one home.

OWNER REPORT 2026-11-29, verbatim: *"i ran performance overview and it showed me total in boost
tenat ... Boost / VIP 60 days 1704 841 $196,251.05 / Total / MA 12 days 0 0 $0.00 ... this needs to
be fixed here and everywhere"*. Index §COMMCALC-26.6.

CLAUDE.md, "A fix is a DESIGN fix": *"Lock it so it cannot un-wire. A design fix ships with a check
that FAILS THE BUILD if a caller stops dereferencing the shared fact, or if a second copy appears."*
And, "Every feature is for EVERY tenant": *"a vocabulary a tenant declares is a REQUIRED argument,
never a default with house words behind it."*

WHAT FAILS THE BUILD

 (a) ONE READER OF `payable_source_map` FOR POLICY. `unsold_inventory.load_carrier_gate` is the only
     function that reads that table for a window or an attribution, and `load_policies` goes through
     it. A second module reading it for the same purpose is the duplicate defect — and it is how the
     gate stops applying without anything looking broken.

 (b) THE GATE DEREFERENCES THE DECLARATION AND KEEPS NO COPY OF IT. It reads `commcalc.carrier` for
     the org and folds the words through `report_labels.normalize_carrier_code` — the one home that
     already owns that fold for report kinds and connectors. No carrier name is spelled here.

 (c) THE DECLARATION IS A REQUIRED ARGUMENT. `maps_declared` cannot be called without the org's
     carrier rows: a caller that has not asked the org must not be able to answer.

 (d) NOTHING DECLARED IDENTIFIES NOTHING — checked BEHAVIOURALLY, not by reading the source. A
     tenant with no carrier row keeps no map, and every dropped row carries a reason in words.

 (e) EVERY CALLER IS WIRED. `asset/router.get_aging` reads the gate and publishes what it dropped;
     `/asset/aging`'s per-carrier fold and its window ladder are both built from the gated maps.

 (f) ONE "WITHIN THE WINDOW". The count is the fold's own cell field, and no surface adds the
     buckets up itself — the three private copies are what let the deck's copy lose the column.

 (g) ONE TABLE SHAPE. `weekly_review_deck.ITEM_COLUMNS` declares every item's columns, the pack
     serves it, and the screen renders from the payload instead of keeping its own header list and
     its own cell list — the arrangement that let six headings sit over five cells.

 (h) NEGATIVE CONTROLS: each scan above is shown to be capable of failing.

  python3 backend/harness_payable_carrier_declared.py
"""
import inspect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app.modules.payables import unsold_inventory as U            # noqa: E402
from app.modules.commcalc import device_aging_policy as A         # noqa: E402
from app.modules.commcalc import weekly_review_deck as DK         # noqa: E402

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
    never mistaken for a second implementation."""
    body = text.split("if __name__ ==")[0]
    return re.sub(r"#[^\n]*", "", re.sub(r'"""[\s\S]*?"""', "", body))


UNSOLD = src("app/modules/payables/unsold_inventory.py")
UNSOLD_CODE = code_of(UNSOLD)
ASSET = code_of(src("app/modules/asset/router.py"))
WR_CODE = code_of(src("app/modules/commcalc/weekly_review.py"))
DECK_CODE = code_of(src("app/modules/commcalc/weekly_review_deck.py"))
CC_ROUTER = code_of(src("app/modules/commcalc/router.py"))
PAGE = src("frontend/src/app/(platform)/commcalc/weekly-review/page.tsx", base=ROOT)
EXPORT = src("frontend/src/lib/weekly-review-export.ts", base=ROOT)

#: Every backend module, so "who else reads this table" is asked of the tree and not of a list
#: somebody remembers to update.
BACKEND = os.path.join(HERE, "app")


def py_files():
    for base, _dirs, files in os.walk(BACKEND):
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(base, f)


# ── (a) ONE READER OF THE TABLE FOR POLICY ───────────────────────────────────────────────────────
#: The admin editor and the setup/health screens legitimately read the raw rows — the editor is
#: where a stale row is DELETED, and a health check counts rows. Named here, so a NEW reader is red
#: until somebody says which of the two it is.
ALLOWED_READERS = {
    "app/modules/payables/unsold_inventory.py",     # the one home
    "app/modules/payables/router.py",               # the admin editor: list/save/delete a row
    "app/modules/commcalc/router.py",               # the setup screen's raw row list
    "app/modules/account/finance_attention.py",     # counts rows to say "nothing is mapped yet"
    "app/modules/commcalc/device_cost_recon.py",    # reads distributor_id, not a window
    "app/modules/commcalc/derived_builds.py",       # reads which TABLES a carrier declared
    "app/modules/core/relation_home.py",            # the relation registry: names the table
    # THE LEDGER BUILD, EXPLICITLY EXCUSED (not overlooked). `payables/engine.build_ledger` and
    # `payables/refresh.refresh` read every map to delete+insert that carrier's leg of
    # `device_payable_ledger`. Gating the BUILD on the declaration would DELETE a carrier's ledger
    # rows the moment its carrier row went stale — a money change, which this house surfaces for the
    # owner's approval rather than shipping inside a display fix. The READ side is gated, so a
    # carrier the tenant does not declare reaches no screen either way; its ledger rows are left
    # exactly as they are. Measured 2026-11-29: the one stale map on the house org has 0 unsold
    # ledger rows, so nothing is being hidden by this choice today.
    "app/modules/payables/engine.py",
    "app/modules/payables/refresh.py",
}
_readers = sorted(
    os.path.relpath(p, HERE).replace(os.sep, "/") for p in py_files()
    if '"payable_source_map"' in code_of(open(p, encoding="utf-8").read())
    or "'payable_source_map'" in code_of(open(p, encoding="utf-8").read()))
check("a1. every reader of payable_source_map is a named one",
      set(_readers) <= ALLOWED_READERS, sorted(set(_readers) - ALLOWED_READERS))
check("a2. load_carrier_gate is the one home's reader",
      'table("payable_source_map")' in UNSOLD_CODE.split("def load_carrier_gate", 1)[1]
      .split("\ndef ", 1)[0])
check("a3. load_policies goes THROUGH the gate and no longer reads the table itself",
      'table("payable_source_map")' not in UNSOLD_CODE.split("def load_policies", 1)[1]
      .split("\ndef ", 1)[0]
      and "load_carrier_gate(" in UNSOLD_CODE.split("def load_policies", 1)[1]
      .split("\ndef ", 1)[0])

# ── (b) IT DEREFERENCES THE DECLARATION, AND KEEPS NO COPY OF THE FOLD ───────────────────────────
check("b1. the gate reads the org's own carrier rows",
      'table("carrier")' in UNSOLD_CODE.split("def load_carrier_gate", 1)[1].split("\ndef ", 1)[0]
      and '.eq("org_id", org_id)' in UNSOLD_CODE.split("def load_carrier_gate", 1)[1]
      .split("\ndef ", 1)[0])
check("b2. the carrier-word fold is the one home's, not a second copy",
      "normalize_carrier_code" in UNSOLD_CODE
      and not re.search(r'["\']boost["\']|["\']total["\']|["\']cricket["\']', UNSOLD_CODE,
                        re.IGNORECASE))

# ── (c) THE DECLARATION IS A REQUIRED ARGUMENT ───────────────────────────────────────────────────
_sig = inspect.signature(U.maps_declared)
check("c1. maps_declared requires the org's carrier rows",
      [n for n, p in _sig.parameters.items()
       if p.kind is not inspect.Parameter.KEYWORD_ONLY] == ["maps", "carrier_rows"]
      and all(p.default is inspect.Parameter.empty for p in _sig.parameters.values()
              if p.kind is not inspect.Parameter.KEYWORD_ONLY))
try:
    U.maps_declared([{"carrier_id": "x", "label": "Y"}])
    _refused = False
except TypeError:
    _refused = True
check("c2. a caller that has not asked the org cannot answer", _refused)

# ── (d) NOTHING DECLARED IDENTIFIES NOTHING (behavioural) ────────────────────────────────────────
_MAPS = [{"carrier_id": "live-1", "label": "Shape One", "sell_within_days": 60,
          "warn_after_days": 45},
         {"carrier_id": "orphan-1", "label": "Shape Two", "sell_within_days": 12,
          "warn_after_days": 8}]
_ROWS = [{"id": "live-1", "name": "Shape One", "code": "shape-one"}]

_gate = U.maps_declared(_MAPS, _ROWS)
check("d1. a map whose carrier the tenant does not declare is dropped",
      [m["label"] for m in _gate["maps"]] == ["Shape One"], _gate)
check("d2. every dropped row says why, in words",
      all(d.get("reason") for d in _gate["dropped"]) and _gate["dropped"][0]["label"] == "Shape Two")
_none = U.maps_declared(_MAPS, [])
check("d3. nothing declared keeps nothing and says so",
      _none["maps"] == [] and _none["nothing_declared"] is True and len(_none["dropped"]) == 2)
# A FAILED READ IS NOT A CONFIGURATION ANSWER (found by the security pass on PR #779 before it
# merged). The gate used to hand an empty carrier list to the fold when the read had merely FAILED,
# so the surface said "this company has not declared a carrier yet" and told an administrator to add
# a carrier they already had. The platform's own rule: an unreadable feed is not an empty one.
_unread = U.maps_declared(_MAPS, [], declaration_read=False)
check("d3a. an unreadable declaration says so and never blames the setup",
      _unread["declaration_unreadable"] is True and _unread["nothing_declared"] is False
      and all(d["reason"] == U.DROP_UNREADABLE for d in _unread["dropped"]), _unread)
check("d3b. and it still identifies nothing — the safe direction is kept",
      _unread["maps"] == [])
check("d3c. the three reasons are three different sentences",
      len({U.DROP_UNREADABLE, U.DROP_NOTHING_DECLARED, U.DROP_NOT_DECLARED}) == 3)
check("d3d. the gate carries a failed carrier read through instead of flattening it",
      "declaration_read=read" in UNSOLD_CODE.split("def load_carrier_gate", 1)[1]
      .split("\ndef ", 1)[0])
check("d3e. two orphans rescued by their own words each get their own verdict",
      len(U.maps_declared([{"carrier_id": None, "label": "Shape One"},
                           {"carrier_id": "", "label": "Shape One"}], _ROWS)["matched_by"]) == 2)
check("d4. an orphaned id whose own words ARE declared keeps its devices",
      [m["label"] for m in U.maps_declared(
          [{"carrier_id": "gone", "label": "Shape One"}], _ROWS)["maps"]] == ["Shape One"])
check("d5. the policies come from the gated maps only",
      list(U.policies_from(_gate["maps"])) == ["live-1"])

# ── (e) EVERY CALLER IS WIRED ────────────────────────────────────────────────────────────────────
_AGING = ASSET.split("async def get_aging", 1)[1].split("\n@router", 1)[0]
check("e1. the aging report reads the gate", "load_carrier_gate(" in _AGING)
check("e2. and publishes what the gate did not treat as this tenant's",
      '"carrier_gate"' in _AGING and "not_this_company" in _AGING)
check("e2a. and says when the declaration could not be READ, not that there is none",
      "declaration_unreadable" in _AGING
      and "declaration_unreadable" in src("frontend/src/app/(platform)/commcalc/asset/aging/"
                                          "page.tsx", base=ROOT))
check("e3. the per-carrier fold and the window ladder are both built from the gated maps",
      "aging_by_carrier(all_rows, policies, maps" in _AGING
      and "policies_from(maps)" in _AGING
      and "for m in maps]" in _AGING)
check("e4. the frontend states the absence rather than showing one row fewer",
      "carrier_gate" in src("frontend/src/app/(platform)/commcalc/asset/aging/page.tsx", base=ROOT))

# ── (f) ONE "WITHIN THE WINDOW" ──────────────────────────────────────────────────────────────────
_SHELF = ([{"aging_bucket": A.BUCKET_FRESH}] * 2 + [{"aging_bucket": A.BUCKET_WARN}]
          + [{"aging_bucket": A.BUCKET_MISSED}])
_FOLD = U.aging_by_carrier(_SHELF, U.policies_from([_MAPS[0]]), [_MAPS[0]])
check("f1. the fold counts the devices inside each carrier's window",
      _FOLD["by_carrier"][0]["within_window"] == 3 and _FOLD["within_window"] == 3, _FOLD)
check("f2. and the count accounts for every device",
      _FOLD["by_carrier"][0]["within_window"] + _FOLD["by_carrier"][0][A.BUCKET_MISSED]
      + _FOLD["by_carrier"][0][A.BUCKET_UNKNOWN] == _FOLD["by_carrier"][0]["devices"])
#: The arithmetic, as source text, in every surface that shows this table. A surface that adds the
#: buckets up again has grown the copy back.
_BUCKET_SUM = re.compile(r"under45[^\n]{0,40}(\+|warn)[^\n]{0,40}warn|warn[^\n]{0,40}\+"
                         r"[^\n]{0,40}under45")
for _label, _text in (("the review's prose", WR_CODE), ("the screen", PAGE),
                      ("the spreadsheet", EXPORT), ("the deck", DECK_CODE)):
    check("f3. %s dereferences within_window rather than re-summing the buckets" % _label,
          not _BUCKET_SUM.search(_text), _label)
check("f4. the review's prose quotes the fold's own count",
      'fact.get("within_window")' in WR_CODE)
check("f5. devices with no carrier are counted per DEVICE, not once per cell",
      U.aging_by_carrier(
          [{"aging_bucket": A.BUCKET_MISSED}] * 5,
          U.policies_from(_MAPS), _MAPS)["devices_with_no_carrier"] == 5)

# ── (g) ONE TABLE SHAPE ──────────────────────────────────────────────────────────────────────────
check("g1. every declared column has a heading, a field and a kind",
      all(len(c) == 3 for cols in DK.ITEM_COLUMNS.values() for c in cols))
check("g2. the aging table declares its within-the-window column",
      ("Within the window", "within_window", DK.COL_COUNT) in DK.ITEM_COLUMNS["aging"])
check("g3. the pack serves the shape", "item_columns_payload()" in CC_ROUTER)
check("g4. the screen renders from the payload and keeps no header list of its own",
      "item_columns" in PAGE and "columnText(" in PAGE
      and "const headers" not in PAGE and "ROW_VALUES" not in PAGE)
check("g5. every column the declaration names is served to the screen",
      all({"heading", "field", "kind"} <= set(c)
          for cols in DK.item_columns_payload().values() for c in cols))
check("g6. a heading can no longer sit over a missing cell",
      all(len(DK.item_columns_payload()[k]) == len(DK.ITEM_COLUMNS[k]) for k in DK.ITEM_COLUMNS))

# ── (h) NEGATIVE CONTROLS ────────────────────────────────────────────────────────────────────────
check("h1. control: the bucket-sum scan matches the arithmetic it forbids",
      bool(_BUCKET_SUM.search("Number(r.under45 || 0) + Number(r.warn || 0)")))
check("h2. control: the carrier-word scan matches a spelled carrier",
      bool(re.search(r'["\']boost["\']|["\']total["\']|["\']cricket["\']', "x = 'Boost'",
                     re.IGNORECASE)))
check("h3. control: the gate can refuse every map",
      U.maps_declared(_MAPS, [{"id": "nobody", "name": "Shape Nine", "code": "shape-nine"}])
      ["maps"] == [])
check("h3a. control: the fold can tell a failed read from an empty one",
      U.maps_declared(_MAPS, [])["dropped"][0]["reason"]
      != U.maps_declared(_MAPS, [], declaration_read=False)["dropped"][0]["reason"])
check("h4. control: a map naming a live carrier row is kept by that id",
      U.maps_declared([_MAPS[0]], _ROWS)["matched_by"]["live-1"] == U.MATCH_CARRIER_ID)

print("\n" + "=" * 60)
print("%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
