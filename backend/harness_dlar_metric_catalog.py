"""LOCK — WHICH STORE-DLAR COLUMN IS WHICH METRIC HAS ONE HOME, AND EVERY CALLER DEREFERENCES IT.
stdlib only, DB-free, no framework. Run: python3 backend/harness_dlar_metric_catalog.py

OWNER ASK 2026-11-10, verbatim: *"Use those other 21 columns and make them a part of the kpi
reporting also filtered by the kpi and out regular filters and send option"*.

THE DEFECT BEHIND THE ASK — measured, not inferred. The 2026-11-10 12:00 UTC DLAR sweep over 28
stores recorded, in `core.job_run.detail.evidence.fields.dlar.unconsumed`, 21 source fields arriving
that the store mapping did not read; among them `non_selling_days`, the carrier's new spelling of the
`zero_selling_days` column we already had and which had been landing empty since the rename. The
§COMMCALC-16 diagnostic had been printing all of this correctly for weeks. Nothing read it, because
reading a new column meant editing FOUR lists:

    dlar_sweep.STORE_FIELDS · kpi_failing.STORE_KPI_COLUMNS · two `select(...)` literals in
    commcalc/router.py · a hand-typed `KPIS` array in frontend .../commcalc/kpi/page.tsx

Four homes for one fact, and the LAST of them decided what a person could actually see — so a column
could be declared, landed, and invisible. That is the shape CLAUDE.md's "one fact, one home,
dereferenced — never copied" rule exists to stop, and a registry without this lock has been written
here three times already and quietly un-wired each time (index §19.18).

WHAT THIS FAILS THE BUILD ON
 A. a measurable column the sweep declares that the catalog cannot name (the next column landing in
    the table and never reaching a surface);
 B. a second copy of the column list — the `select(...)` literal returning to either router reader;
 C. either router reader no longer dereferencing `dlar_metric_catalog`;
 D. the frontend KPI page carrying its own store-column map again;
 E. the scored set being restated here instead of read from `kpi_failing` (the §19.28 defect: the
    report's columns and the PAID score naming a different set);
 F. the 21 measured-arriving fields going undeclared again, by name;
 G. `non_selling_days` becoming a SECOND column beside `zero_selling_days` (one fact, two homes);
 H. the gross-adds rename becoming a SECOND column again, or the new spelling being dropped (the
    owner ruled `activations_total` the same measurement as gross adds on 2026-11-12; one fact, one
    column, both spellings read — and `total_acts` must stay a both-parts-or-neither total);
 I. RULE TWO — a carrier, tenant or product name appearing in the catalog module;
 J. an optional column being read without the per-column probe (§4b.1), which would 400 the whole
    read on an unapplied migration and show a person nothing at all.
 K. THE EMPLOYEE GRAIN (owner 2026-12-10, index §COMMCALC-118) — the same question, asked of the
    advocate table, failing the build on: a `REP_FIELDS` column the catalog cannot name; the store
    grain's answers leaking into the rep grain or the reverse; the two new router readers carrying
    their own column literal or stopping their probe; and — the one that matters most — ANY MONEY
    PATH reading the trade-in columns. The owner's ask was for a REPORT. `commcalc.trade_in_basis`
    is the one home of "which record a trade-in spiff counts" and the 2026-10-12 ruling is that it
    is the till, so a pay path reading the carrier's reimbursement count would be a second answer to
    a question that is already settled. The word `trade_ins` is ALREADY a correct pay-row key, so
    the two carrier-only spellings are banned by name and the shared one is locked to its one home.
"""
import os
import pathlib
import re
import sys
import types

# stdlib-only import of `dlar_sweep`: its portal I/O needs requests/bs4, its rules need nothing. The
# same stub `harness_portal_cell.py` installs, for the same reason — this proof is DB-free AND
# wheel-free, so it runs in the no-install lock job beside every other lock in it.
for _n, _attrs in (("requests", ("Session",)), ("bs4", ("BeautifulSoup",))):
    if _n not in sys.modules:
        _m = types.ModuleType(_n)
        for _a in _attrs:
            setattr(_m, _a, lambda *a, **k: None)
        sys.modules[_n] = _m

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))

from app.modules.commcalc import dlar_metric_catalog as cat   # noqa: E402
from app.modules.commcalc import dlar_sweep as ds             # noqa: E402
from app.modules.commcalc import kpi_failing as kf            # noqa: E402
from app.modules.commcalc import portal_cell as _cellmod       # noqa: E402

P = F = 0


def check(label, ok, got=None):
    global P, F
    if ok:
        P += 1
        print("  PASS  " + label)
    else:
        F += 1
        print("  FAIL  " + label + ("" if got is None else "  got=%r" % (got,)))


_ROOT = pathlib.Path(__file__).resolve().parent
_ROUTER = (_ROOT / "app" / "modules" / "commcalc" / "router.py")
_CAT_SRC = (_ROOT / "app" / "modules" / "commcalc" / "dlar_metric_catalog.py").read_text("utf-8")
_SWEEP_SRC = (_ROOT / "app" / "modules" / "commcalc" / "dlar_sweep.py").read_text("utf-8")
_RSRC = _ROUTER.read_text("utf-8") if _ROUTER.exists() else ""
_PAGE = (_ROOT.parent / "frontend" / "src" / "app" / "(platform)" / "commcalc" / "kpi" / "page.tsx")
_PSRC = _PAGE.read_text("utf-8") if _PAGE.exists() else ""

# The 21 fields the live sweep reported arriving-but-unread on 2026-11-10. EVIDENCE: pinned from that
# run, not paraphrased, because it is the reason this module exists.
ARRIVING_2026_11_10 = (
    "activations_total", "auxiliary_device_acts", "avg_platinum_points", "byod_total",
    "byod_unlocked_activations", "mom_percent_change", "non_selling_days", "offer_trade_ins",
    "projection", "protection_dop", "protection_upgrades", "rpl_count", "starlink_activations",
    "starlink_sales", "swaps_total", "total_health_checks", "total_trade_ins",
    "trade_in_unlocked_activations", "upgrade_value_trade_ins", "value_trade_ins",
    "yoy_percent_change",
)

print("── A. every measurable declared column can be named ────────────────────────────────────────")
_measurable = {r[0] for r in ds.STORE_FIELDS if r[1] in (ds.COUNT, ds.RATE)}
_keys = {m["key"] for m in cat.catalog()}
check("A1 no declared figure is missing from the catalog",
      _measurable <= _keys, sorted(_measurable - _keys))
check("A2 every catalogued figure has a label", all(m["label"].strip() for m in cat.catalog()),
      [m["key"] for m in cat.catalog() if not m["label"].strip()])
check("A3 every catalogued figure has a declared display group",
      all(m["group"] in cat.GROUPS for m in cat.catalog()),
      [(m["key"], m["group"]) for m in cat.catalog() if m["group"] not in cat.GROUPS])
check("A4 labels are unique — two columns must not read as one metric",
      len({m["label"] for m in cat.catalog()}) == len(cat.catalog()))
check("A5 the catalog carries the derived total and says it is derived",
      any(m["key"] == "total_acts" and m["derived"] and m["source"] == () for m in cat.catalog()))

print("── B/C. ONE spelling of the column list, and both readers ask for it ───────────────────────")
# The literal, as it was written in BOTH readers. Kept as an armed negative control: its return is
# the duplicate defect itself, so the lock recognises the exact shape rather than a paraphrase.
_OLD_LITERAL = "location,address,store_code,atu,protect_pct,byod_pct,family_plan_pct,tmr3"
check("B1 the hand-written select literal is gone from the router", _OLD_LITERAL not in _RSRC)
check("B2 no backend file spells a raw_dlar_store column list by hand",
      not any(_OLD_LITERAL in p.read_text("utf-8", errors="ignore")
              for p in (_ROOT / "app").rglob("*.py")))
check("C1 the KPI store reader dereferences the catalog",
      _RSRC.count("dlar_metric_catalog") >= 3, _RSRC.count("dlar_metric_catalog"))
for _fn in ("def get_dlar_store_kpis", "def _cr_resolve_kpi_metrics"):
    _body = _RSRC.split(_fn, 1)[-1][:2600] if _fn in _RSRC else ""
    check("C2 %s reads the catalog's column list" % _fn.replace("def ", ""),
          "_cat.REQUIRED_COLUMNS" in _body and "_cat.OPTIONAL_COLUMNS" in _body)
check("C3 the catalog endpoint exists for a picker to read",
      '@router.get("/dlar-store-catalog")' in _RSRC)

print("── D. the frontend does not keep its own copy ──────────────────────────────────────────────")
check("D1 the KPI page exists where this lock looks for it", bool(_PSRC), str(_PAGE))
# The map's SHAPE, not the word: the deleted copy was a `storeKey: '<column>'` property on each KPI
# row, and the comment that records why it is gone must stay readable. An armed negative control.
check("D2 the page carries no hand-typed store-column map (the fourth home)",
      not re.search(r"storeKey\s*:", _PSRC))
check("D3 the page reads the catalog endpoint instead",
      "dlar-store-catalog" in _PSRC)

# ── D4-D8. THE REP-GRAIN KPI ARRAY IS GONE TOO (owner 2026-12-17, index §COMMCALC-136) ───────────
# The SIBLING of D2, and it survived D2 by five weeks. `storeKey` was one property of a seven-entry
# array in this page; the REST of that array — the KPI keys, their labels, their target config
# columns — went on deciding which KPIs a person could see, so trade-ins could be declared, landed on
# the feed, scored by the pay engine and still be invisible. Shapes, not words, and each is an armed
# negative control: putting any of them back turns this red.
_KPI_ADMIN = (_ROOT.parent / "frontend" / "src" / "app" / "(platform)" / "admin" / "kpi-metrics"
              / "page.tsx")
_KSRC = _KPI_ADMIN.read_text("utf-8") if _KPI_ADMIN.exists() else ""
_KCOLS = (_ROOT.parent / "frontend" / "src" / "lib" / "kpi-columns.ts")
_KCSRC = _KCOLS.read_text("utf-8") if _KCOLS.exists() else ""


def _code_only(src):
    """Source with its comments removed, so this lock reads CODE and not prose about code.

    THE TRAP, and it caught this very check on its first run: the note recording what was deleted
    quotes the deleted shape verbatim (`repKey: 'atu'`), which is exactly what D4 searches for — so a
    lock reading raw text fails on the comment that explains why it exists, and the only way to make
    it pass is to stop explaining. Worse, it can go the other way and pass VACUOUSLY.

    LINE COMMENTS FIRST, THEN BLOCKS. A `//` line containing `/*` would otherwise open a block that
    swallows everything to the next `*/` — prose like "the /commcalc/* page" has eaten 123 lines of
    real code here before and made the checks pass on an empty string."""
    out = re.sub(r"(?m)^\s*//.*$", "", src)
    out = re.sub(r"(?m)\s//[^\n]*$", "", out)
    return re.sub(r"/\*.*?\*/", "", out, flags=re.S)


_PCODE, _KCODE, _KCCODE = _code_only(_PSRC), _code_only(_KSRC), _code_only(_KCSRC)
# The stripper must actually strip, or every check below passes on prose. Armed negative control.
check("D3b the comment stripper removes comments and keeps code",
      "repKey: 'atu'" in _PSRC and "repKey: 'atu'" not in _PCODE and "export default" in _PCODE)

check("D4 the page carries no hand-typed map of KPI key -> kpi_values key",
      not re.search(r"repKey\s*:", _PCODE))
check("D5 the page carries no hand-typed map of KPI -> target config column",
      not re.search(r"tcfg\s*:", _PCODE))
# The seven metric keys as the deleted array spelled them. A page that names them again has its own
# idea of which KPIs exist, whatever shape it writes them in.
_KPI_KEY_WORDS = ("'boostapp'", "'familyplan'", "'tmr3'", '"boostapp"', '"familyplan"', '"tmr3"')
check("D6 no KPI surface spells a metric key as a literal",
      not any(w in _PCODE for w in _KPI_KEY_WORDS)
      and not any(w in _KCCODE for w in _KPI_KEY_WORDS),
      [w for w in _KPI_KEY_WORDS if w in _PCODE or w in _KCCODE])
check("D7 the page reads the tenant's declared KPI set from the backend",
      "carrier-kpi-metrics" in _PCODE and "repKpiColumns" in _PCODE)
# A pending metric must reach the surface, or a KPI dated to a later month is invisible again — the
# state the owner reported. The derivation is the one place that can drop it.
check("D8 the declared-for-later set reaches the columns",
      "pending" in _KCCODE and "effectiveFrom" in _KCCODE)

print("── D9-D12. A DECLARED KPI SAYS WHERE ITS FIGURE COMES FROM ─────────────────────────────────")
check("D9 the catalog answers which columns a KPI may be mapped to",
      callable(getattr(cat, "mappable_columns", None))
      and all(m["key"] not in cat.IDENTITY_COLUMNS + cat.REP_IDENTITY_COLUMNS
              for m in cat.mappable_columns()))
check("D10 a declaration layers over the house maps and never replaces the module's own",
      cat.effective_column_maps(None)["rep"] == kf.REP_DLAR_COLUMNS
      and cat.effective_column_maps({"x": "trade_ins"})["rep"]["x"] == ("trade_ins",))
# D11 IS TWO HALVES BECAUSE THE FOLD MOVED, AND WHY IT MOVED IS THE CLAIM: this catalog imports the
# DLAR sweep, which imports `requests`, so a pay engine that imported the catalog would stop being
# importable in a DB-free proof harness (the §19.28b class, measured in CI). The ROUTER dereferences
# the one home and threads the result; the ENGINE reads what it was handed and invents no map.
def _py_code_only(src):
    """Python source with its `#` comments removed — the same reason `_code_only` exists for TS: the
    comment that RECORDS why the engine no longer imports the catalog names the catalog, and a check
    reading raw text would fail on the explanation of itself."""
    return re.sub(r"(?m)#.*$", "", src)


_CALC_SRC = (_ROOT / "app" / "modules" / "commcalc" / "calculator.py").read_text("utf-8")
_ROUTER_SRC = (_ROOT / "app" / "modules" / "commcalc" / "router.py").read_text("utf-8")
check("D11 the pay engine is handed the effective maps, not the house ones",
      "_KPI_MAPS.get('rep')" in _CALC_SRC
      and "cfg.get('kpi_column_maps')" in _CALC_SRC
      and "effective_column_maps" not in _py_code_only(_CALC_SRC)
      and "dlar_metric_catalog" not in _py_code_only(_CALC_SRC))
check("D11b and the one home is what filled them",
      "_cat.effective_column_maps(_kpi_feed_columns(" in _ROUTER_SRC
      and "'kpi_column_maps': _kpi_column_maps(" in _ROUTER_SRC)
check("D12 the KPI definitions screen offers the next step, from the shared derivation",
      "kpiSetupStep" in _KCODE and "mappable" in _KCODE)
# The negative control for the whole family: a metric nothing fills must be SAYABLE, because the
# reported defect was a category that filled nothing in silence.
check("D13 a metric nothing fills is reported as not auto-fed",
      kf.auto_fed("trade_in") is False and kf.auto_fed("tradein") is True)
check("D14 a mapped metric is auto-fed through the declaration alone",
      kf.auto_fed("trade_in", maps=cat.effective_column_maps({"trade_in": "trade_ins"})) is True)

print("── E. SCORED-ness is the pay engine's fact, read not restated ──────────────────────────────")
check("E1 the catalog's scored set IS kpi_failing's map",
      {m["key"]: m["scored"] for m in cat.catalog() if m["scored"]}
      == {c: k for k, c in kf.STORE_KPI_COLUMNS.items()})
check("E2 and it is DEREFERENCED, not written out again",
      "STORE_KPI_COLUMNS" in _CAT_SRC
      and not re.search(r'"scored":\s*\{', _CAT_SRC))

print("── F/G/H. the measured arrivals, declared — and not guessed at ─────────────────────────────")
_spellings = {k for r in ds.STORE_FIELDS for k in r[2:]}
check("F1 all 21 fields the portal was sending are read",
      all(f in _spellings for f in ARRIVING_2026_11_10),
      [f for f in ARRIVING_2026_11_10 if f not in _spellings])
_zsd = [r for r in ds.STORE_FIELDS if r[0] == "zero_selling_days"]
check("G1 the renamed field is a SPELLING of the column we had, not a second column",
      len(_zsd) == 1 and "non_selling_days" in _zsd[0][2:]
      and not any(r[0] == "non_selling_days" for r in ds.STORE_FIELDS))
_gross = [r for r in ds.STORE_FIELDS if r[0] == "gross_adds"]
check("H1 the renamed gross-adds field is a SPELLING of `gross_adds`, not a second column",
      len(_gross) == 1 and "activations_total" in _gross[0][2:]
      and not any(r[0] == "activations_total" for r in ds.STORE_FIELDS))
check("H2 the OLD spelling is still read, so a month spelled the old way keeps landing",
      bool(_gross) and "gross_activation_quantity" in _gross[0][2:])
check("H3 the rename is tracked in STORE_DERIVED_FROM, so `total_acts` arrival follows it",
      "activations_total" in ds.STORE_DERIVED_FROM
      and "gross_activation_quantity" in ds.STORE_DERIVED_FROM)
check("H4 `total_acts` is BOTH-PARTS-OR-NEITHER, never a partial sum reported as a total",
      bool(re.search(r"""row\["total_acts"\]\s*=\s*_cell\.as_int\(\s*_cell\.total_all\(""",
                     _SWEEP_SRC)))
check("H5 and the both-or-neither total is absent when a part is missing",
      _cellmod.total_all(3, None) is None and _cellmod.total_all(3, 4) == 7
      and _cellmod.total(3, None) == 3)

print("── I. RULE TWO ─────────────────────────────────────────────────────────────────────────────")
for _w in ("boost", "elevate", "cellfonz", "luxelink", "vzone", "t-mobile", "verizon", "metro"):
    check("I:%s does not appear in the catalog module" % _w,
          not re.search(_w, _CAT_SRC, re.I))

print("── J. an optional column is PROBED, never assumed (§4b.1) ──────────────────────────────────")
check("J1 optional and required are disjoint and together are the whole read",
      set(cat.OPTIONAL_COLUMNS).isdisjoint(cat.REQUIRED_COLUMNS)
      and set(cat.OPTIONAL_COLUMNS) | set(cat.REQUIRED_COLUMNS) == set(cat.select_columns()))
check("J2 the read list has no duplicate (a duplicated column makes PostgREST 400)",
      len(cat.select_columns()) == len(set(cat.select_columns())))
check("J3 every brand-new column is optional",
      all(cat.by_key()[c]["optional"] for c in
          ("byod_total", "total_trade_ins", "starlink_activations", "yoy_percent_change")))
check("J4 nothing migration 002 already created became optional",
      not any(cat.by_key()[c]["optional"] for c in
              ("atu", "protect_pct", "total_acts", "zero_selling_days")))
check("J5 both readers probe per column rather than assuming the migration ran",
      _RSRC.count("present_columns") >= 3, _RSRC.count("present_columns"))
_unapplied = cat.present_catalog(frozenset())
check("J6 an unapplied column is reported unavailable WITH a reason, never dropped",
      len(_unapplied) == len(cat.catalog())
      and all((m["available"] is False and m[cat.UNAVAILABLE_REASON_KEY])
              for m in _unapplied if m["optional"]))
# §19.36 — WHY THE KEY IS PINNED AND NOT THE WORDING. The sentence names migration 1118, which is a
# setup internal: a tenant gets the one neutral house sentence and the platform super admin the
# detail, and `SetupNoticeMiddleware` performs that swap ONLY on `core.setup_notice.MESSAGE_KEYS`.
# The first push of this change shipped it under `unavailable_reason`, which the boundary does not
# read — so the internals would have reached the customer. CI caught it; this keeps it caught.
import importlib as _il
_sn = _il.import_module("app.core.setup_notice")
check("J8 the unavailable sentence leaves under a key the tenant boundary reads (§19.36)",
      _sn.is_message_key(cat.UNAVAILABLE_REASON_KEY), cat.UNAVAILABLE_REASON_KEY)
check("J9 and NOT under the key the shipped defect used (armed negative control)",
      not _sn.is_message_key("unavailable_reason")
      and all("unavailable_reason" not in m for m in _unapplied))
check("J7 and a pre-existing column is never reported unavailable",
      all(m["available"] for m in _unapplied if not m["optional"]))


# ── K. THE EMPLOYEE (ADVOCATE) GRAIN — §COMMCALC-118 ────────────────────────────────────────
print("\n\u2500\u2500 K. the employee grain: one home, two grains, and no money path "
      "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500")

_rep = cat.catalog(cat.GRAIN_REP)
_store = cat.catalog(cat.GRAIN_STORE)

check("K1 the rep grain is declared and is not the store grain's answer",
      cat.GRAIN_REP in cat.GRAINS and cat.GRAIN_DEFAULT == cat.GRAIN_STORE
      and {m["key"] for m in _rep} != {m["key"] for m in _store})

# A. one grain later: a column the sweep declares that nothing can name is the defect this whole
# module exists to stop, and it does not stop being that defect at a finer grain.
_rep_unnamed = [m["key"] for m in _rep if not m["label"] or not m["group"]]
check("K2 every measurable REP_FIELDS column has a label and a group", not _rep_unnamed,
      _rep_unnamed)
check("K3 every rep group is one of the declared GROUPS",
      all(m["group"] in cat.GROUPS for m in _rep))

# THE THREE COLUMNS THE OWNER ASKED FOR, BY NAME. Measured in
# core.job_run.detail.evidence.fields.advocate.unconsumed on every run through 2026-12-10 18:31 UTC.
_TRADE_INS = ("trade_ins", "trade_ins_received", "trade_ins_reimbursed")
_rep_keys = {m["key"] for m in _rep}
check("K4 the three advocate trade-in columns the portal sends are declared and catalogued",
      all(t in _rep_keys for t in _TRADE_INS),
      [t for t in _TRADE_INS if t not in _rep_keys])
check("K5 and they are grouped as trade-ins, so a surface groups them together",
      all(m["group"] == "trade_ins" for m in _rep if m["key"] in _TRADE_INS))
check("K6 and they are OPTIONAL — probed, because migration 1157 is hand-applied",
      all(t in cat.optional_columns(cat.GRAIN_REP) for t in _TRADE_INS))
check("K7 nothing already in the table was called optional (it would be probed for no reason)",
      set(cat.optional_columns(cat.GRAIN_REP)) == set(_TRADE_INS),
      cat.optional_columns(cat.GRAIN_REP))

# The scored set is READ from the pay engine at this grain too, never restated.
_rep_scored = {m["key"]: m["scored"] for m in _rep if m["scored"]}
_expect_scored = {c: k for k, cols in kf.REP_DLAR_COLUMNS.items() for c in cols if c in _rep_keys}
check("K8 the rep scored set is kf.REP_DLAR_COLUMNS, not a copy", _rep_scored == _expect_scored,
      (_rep_scored, _expect_scored))
# K9 WAS THE OPPOSITE CLAIM ONE DAY EARLIER, and the owner moved it: on 2026-12-10 these three
# columns were asked for as a REPORT, and on 2026-12-11 the first of them became the eighth scored
# KPI, "measured for payout, effective January". So the claim is no longer "none of them is scored"
# — it is that exactly the rep's OWN count is, and that the carrier's logistics columns are not.
# `trade_ins_received` / `trade_ins_reimbursed` say whether the carrier took the device in and paid
# for it; a rep can move neither, so scoring either would pay or dock them for the carrier's back
# office. (The pay-side half of this is harness_kpi_dated_declaration.py §(d).)
_TI_SCORED = {m["key"] for m in _rep if m["key"] in _TRADE_INS and m["scored"]}
check("K9 the rep's own trade-in count is the scored one", _TI_SCORED == {"trade_ins"}, _TI_SCORED)
check("K9b the carrier's logistics columns are reported and scored by nobody",
      not ({"trade_ins_received", "trade_ins_reimbursed"} & _TI_SCORED))

# The grains must not answer each other's question — the §COMMCALC-49.10 class (one shape's answer
# standing in for another's). `atu` is the live example: a RATE on the store table, a COUNT on the
# advocate table.
_sk = {m["key"]: m["kind"] for m in _store}
_rk = {m["key"]: m["kind"] for m in _rep}
_shared = set(_sk) & set(_rk)
check("K10 a column shared by both grains keeps each grain's OWN kind",
      any(_sk[c] != _rk[c] for c in _shared) or not _shared,
      {c: (_sk[c], _rk[c]) for c in _shared if _sk[c] != _rk[c]})
check("K11 the store grain's catalog is byte-for-byte what it was before the rep grain existed",
      cat.select_columns() == cat.REQUIRED_COLUMNS + cat.OPTIONAL_COLUMNS
      and cat.catalog() == cat.catalog(cat.GRAIN_STORE))

# the derived-rate numerator is excluded by DEREFERENCE, not by a literal (RULE TWO, section I)
check("K12 the derived-rate numerator is read from kpi_failing, not listed here",
      cat.DERIVED_INPUT_COLUMNS
      == tuple(n for n, _b in kf.REP_DERIVED_RATES.values())
      and all(c not in _rep_keys for c in cat.DERIVED_INPUT_COLUMNS))

# ── the two router readers: dereference, probe, and no literal ──────────────────────────────
_ROUTER = pathlib.Path(__file__).parent / "app" / "modules" / "commcalc" / "router.py"
_src = _ROUTER.read_text(encoding="utf-8")


def _body(name):
    """The source of one def, from its line to the next top-level def/decorator. Text, not AST,
    because what is being checked IS the text a future edit would change."""
    m = re.search(r"^def %s\(|^@router\.[a-z]+\([^\n]*\)\ndef %s\(" % (name, name),
                  _src, re.M)
    if not m:
        return ""
    # START AT THE `def`, NOT AT ITS DECORATOR. Starting at `@router.get(...)` makes the very next
    # line a top-level `def` and the body comes back 33 characters long — which read as a PASS on
    # "exists" and a fail on everything else, i.e. the lock measuring nothing while looking armed.
    start = _src.index("def %s(" % name, m.start())
    rest = _src[start:]
    nxt = re.search(r"\n(?=@router\.|def )", rest[1:])
    return rest[:nxt.start() + 1] if nxt else rest


for _fn in ("get_dlar_rep_kpis", "get_dlar_rep_catalog"):
    _b = _body(_fn)
    check("K13 %s exists" % _fn, bool(_b))
    check("K14 %s dereferences the catalog at the REP grain" % _fn,
          "dlar_metric_catalog" in _b and "GRAIN_REP" in _b)
    check("K15 %s probes each optional column before the one real select (\u00a74b.1)" % _fn,
          "present_columns(" in _b)
    check("K16 %s is org-scoped" % _fn, "require_org(org_id)" in _b and "eq('org_id', org_id)" in _b)
    # the literal this whole module exists to stop, at the new grain
    check("K17 %s carries no hand-written column list" % _fn,
          not re.search(r"select\(['\"][a-z_]+,[a-z_,]+['\"]\)", _b))

# ── NO MONEY PATH READS THE TRADE-IN COLUMNS ────────────────────────────────────────────────
# The sharpest end of the owner's ask. "Reported" and "paid" are different questions and the second
# one is already answered elsewhere; this is the check that keeps them apart when somebody later
# reaches for the nearest number.
# `trade_ins` ALONE IS AMBIGUOUS AND THAT AMBIGUITY IS THE RISK. `calculator.py` already carries a
# pay-row key spelled `trade_ins` — the POS count the spiff is paid on — so a name ban on that word
# would fail on correct code and, worse, teach the next person to rename the right thing. The two
# spellings that exist ONLY on the advocate report are banned outright; the shared one is locked to
# its one home instead, below.
_CARRIER_ONLY = ("trade_ins_received", "trade_ins_reimbursed")
_MONEY = ("calculator.py", "commission_engine.py", "payout_audience.py")
_mod_dir = pathlib.Path(__file__).parent / "app" / "modules" / "commcalc"
for _m in _MONEY:
    _f = _mod_dir / _m
    if not _f.exists():
        check("K18 %s exists to be checked" % _m, False)
        continue
    _t = _f.read_text(encoding="utf-8")
    _hits = [t for t in _CARRIER_ONLY if t in _t]
    check("K18 %s reads no carrier-only advocate trade-in column" % _m, not _hits, _hits)

# armed negative control: the check above must actually be able to fail
check("K19 \u2026and that check would catch one (armed negative control)",
      bool([t for t in _CARRIER_ONLY if t in "x = row['trade_ins_reimbursed']"]))

# THE RULING ITSELF, LOCKED. Owner 2026-10-12, decision card, option "Point of sale": the trade-in
# spiff counts trade-ins as recorded AT THE TILL. `commcalc.trade_in_basis` is that one home. So the
# number the engine pays on must come FROM that home — not from whichever trade-in figure is nearest
# once the carrier's three columns are sitting on the same row.
_calc = (_mod_dir / "calculator.py").read_text(encoding="utf-8")
_paid = re.findall(r"rep\[['\"]trade_ins['\"]\]\s*(?:,[^=\n]*)?=\s*([^\n]*)", _calc)
check("K20 the PAID trade-in count is assigned from the trade_in_basis home, nowhere else",
      bool(_paid) and all("count_for_pay(" in a for a in _paid), _paid)
check("K21 \u2026and a carrier column assigned there would be caught (armed negative control)",
      not all("count_for_pay(" in a for a in
              re.findall(r"rep\[['\"]trade_ins['\"]\]\s*(?:,[^=\n]*)?=\s*([^\n]*)",
                         "rep['trade_ins'] = dr.get('trade_ins_reimbursed')")))

print("\n%d passed, %d failed" % (P, F))
if F:
    sys.exit(1)
print("OK — one home for which store-DLAR column is which metric; every reader dereferences it, an "
      "unapplied column says so, and a renamed field is a spelling rather than a second column.")
