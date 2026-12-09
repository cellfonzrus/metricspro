"""THE MONEY PATH'S PER-ORG INPUTS HAVE ONE HOME, AND THE ENGINE DEREFERENCES IT (index §COMMCALC-90.8).

DB-free. No network. An in-memory fake Supabase client + the REAL `commission_engine.preview`,
the REAL `_resolve_plan_for`, the REAL `money_path_inputs` loaders.

THE CLASS THIS LOCKS (owner's "a fix is a DESIGN fix", measured 2026-12-04 against production):
`commission_engine.preview()` took the two PER-ORG inputs the money path resolves as OPTIONAL
arguments every caller had to remember —

    identity_map   WHO a POS salesperson IS      (commcalc.name_map + commcalc.rep_aliases)
    source_mode    WHICH sales universe counts   (commission_org_config.sales_source, mig 306)

— and 17 of ~22 call sites forgot one or both. A rep whose employee-scope assignment is pinned
under their ROSTER name then attaches to NO plan and is SKIPPED, which is indistinguishable on
screen from a rep who earned $0. Measured live: Vzone Sept 2025, plan "Flat Comission" —
`GET /commcalc/commission-plans/preview` shipped reps=2 $880.00 where the configured plan pays
reps=4 $1,855.00; Luxelink Aug 2026 — 4,117 lines $2,248.69 shipped against 11,047 lines $8,729.67,
understated by $6,480.98.

WHAT IS PROVED HERE
  A. REGRESSION — Vzone's shape: four reps, two of them reachable only through the roster bridge.
     The DEFAULT call (no kwargs) pays all four. Pre-fix it paid two.
  B. REGRESSION — Luxelink's shape: a tenant configured `sales_source='union'` reads the union
     universe on the DEFAULT call. Pre-fix it always read 'legacy' and understated the line count.
  C. THE DEFAULT CANNOT REVERT TO "OFF" — behavioural, not a source-text search: an org that
     declares a bridge and a universe gets BOTH applied with no caller cooperation at all.
  D. THE ESCAPE HATCH SURVIVES — `identity_map={}` is bridge-free and `source_mode='legacy'` is
     the legacy universe EVEN ON AN ORG CONFIGURED OTHERWISE, so the proof harnesses that need a
     bridge-free / legacy run still have one.
  E. THE ENGINE REALLY DEREFERENCES THE ONE HOME — the loaders are substituted with recording
     stubs and the REAL preview is driven: both must be CALLED, with this org's id, and their
     returned values must be the ones that reach the money. A name-anchored source search would
     pass while un-wired; this cannot.
  F. NO SECOND COPY — nothing outside `money_path_inputs` reads `commcalc.name_map` /
     `commcalc.rep_aliases` to build an alias map, and nothing outside it normalizes
     `sales_source` with its own `or 'legacy'`. `router._rep_canon_map` / `router._sales_source_mode`
     keep their names and signatures and DELEGATE (structurally asserted, both directions).
  G. CROSS-TENANT — four tenant shapes (Vzone legacy+bridge, Luxelink union, Cellfonz union,
     NY LOGISTICS legacy) each produce their OWN answer from their OWN declarations, and NO
     tenant's bridge or universe ever leaks into another tenant's read. The two byte-identical
     controls (Cellfonz / NY LOGISTICS shapes with nothing declared) stay $0.00 / 0 reps.
  H. DEGRADATION — a client that RAISES on every read still returns no-bridge / 'legacy' and the
     preview still answers, because a pay surface must never 500 over its own inputs.

Run:  python3 harness_money_path_inputs_one_home.py
"""

import inspect
import pathlib
import re
import sys
import types

from app.modules.commcalc import commission_engine as ce
from app.modules.commcalc import money_path_inputs as mpi

_passed = 0
_failed = 0


def check(name, cond, got=None, want=None):
    global _passed, _failed
    if cond:
        _passed += 1
        print(f"  PASS  {name}")
    else:
        _failed += 1
        extra = "" if got is None and want is None else f"   (got={got!r} want={want!r})"
        print(f"  FAIL  {name}{extra}")


# ── fake Supabase client (chained builder; (schema, table)-keyed fixtures) ────────────────────────
class _Q:
    """Honours `.eq()` — the cross-tenant checks are worthless against a fake that ignores filters,
    since every leak this locks out IS a missing org filter."""

    def __init__(self, rows, log=None, key=None, raise_on=()):
        self._rows, self._log, self._key, self._raise_on = rows, log, key, raise_on
        self._eq = []

    def select(self, *a, **k): return self

    def eq(self, col, val):
        self._eq.append((col, val))
        return self
    def in_(self, *a, **k): return self
    def neq(self, *a, **k): return self
    def gte(self, *a, **k): return self
    def lt(self, *a, **k): return self
    def order(self, *a, **k): return self
    def range(self, *a, **k): return self
    def limit(self, *a, **k): return self

    def execute(self):
        if self._key and self._key[1] in self._raise_on:
            raise RuntimeError(f"PGRST fake failure reading {self._key[1]}")
        if self._log is not None and self._key:
            self._log.append(self._key)
        rows = [dict(r) for r in self._rows
                if all(c not in r or r.get(c) == v for c, v in self._eq)]
        return types.SimpleNamespace(data=rows, count=len(rows))


class FakeClient:
    """Reads only. Any table absent from the fixture reads as empty, exactly as an unconfigured
    tenant does. `raise_on` makes named tables raise, for the degradation checks."""

    def __init__(self, tables, raise_on=(), schema_name="public"):
        self._t, self._raise_on, self._schema = tables, tuple(raise_on), schema_name
        self.reads = []

    def schema(self, name):
        c = FakeClient(self._t, self._raise_on, name)
        c.reads = self.reads
        return c

    def table(self, name):
        key = (self._schema, name)
        return _Q(self._t.get(key, []), self.reads, key, self._raise_on)

    def rpc(self, *a, **k):
        return types.SimpleNamespace(execute=lambda: types.SimpleNamespace(data=[]))


PERIOD = "2026-08"

# the four live tenants, by the ids the diagnosis measured
VZONE = "f4f1c16e-2acf-4221-854a-c29a605754a7"
LUXELINK = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
CELLFONZ = "cellfonz-org-id"
NYLOG = "nylogistics-org-id"


def _plan(org, pid="P1", name="Flat Comission"):
    return {"id": pid, "org_id": org, "name": name, "is_active": True}


def _rule(pid="P1", rid="R1", amount=10):
    return {"id": rid, "plan_id": pid, "payout_kind": "flat_per_unit",
            "amount": amount, "match_field": "any", "match_op": "equals", "match_value": "",
            "qualifies": True, "sort": 0}


def _assign(org, roster_name, pid="P1", aid=None):
    return {"id": aid or f"A-{roster_name}", "org_id": org, "plan_id": pid, "scope": "employee",
            "scope_value": roster_name, "priority": 0}


def _sale(org, rep, tid):
    return {"org_id": org, "salesperson": rep, "store": "S1", "period": PERIOD, "trans_id": tid,
            "trans_type": "Sale", "voided": None, "ext_price": 100.0, "gp": 40.0,
            "product_desc": "Device", "contract_type": "New", "mdn": "", "serial_1": ""}


# ── (A) VZONE'S SHAPE — the roster bridge, declared, with no caller cooperation ───────────────────
# Roster stores short names; the POS feed rings the full ones (the live pairs from the diagnosis):
#   Shweta -> Shweta Singh,  SS -> the owner Singh,  Mailk -> Jona Sejat,  Anum Khokhar (no bridge)
VZONE_PAIRS = [("Shweta Singh", "Shweta"), ("the owner Singh", "SS"), ("Jona Sejat", "Mailk")]


def vzone_tables():
    return {
        ("commcalc", "commission_plan"): [_plan(VZONE)],
        ("commcalc", "commission_rule"): [_rule()],
        ("commcalc", "commission_tier"): [],
        ("commcalc", "commission_plan_assignment"): [
            _assign(VZONE, "Shweta"), _assign(VZONE, "SS"),
            _assign(VZONE, "Mailk"), _assign(VZONE, "Anum Khokhar")],
        ("commcalc", "raw_sales"): [
            _sale(VZONE, "Shweta Singh", "T1"), _sale(VZONE, "the owner Singh", "T2"),
            _sale(VZONE, "Jona Sejat", "T3"), _sale(VZONE, "Anum Khokhar", "T4")],
        # Vzone's OWN declarations — the bridge, and sales_source 'legacy'
        ("commcalc", "name_map"): [{"org_id": VZONE, "epay_salesperson": pos, "storeops_name": ros}
                                   for pos, ros in VZONE_PAIRS],
        ("commcalc", "rep_aliases"): [],
        ("commcalc", "commission_org_config"): [{"org_id": VZONE, "sales_source": "legacy"}],
    }


def _by_rep(pr):
    return {r["rep"]: r for r in (pr.get("by_rep") or [])}


def part_a():
    print("\n(A) REGRESSION — Vzone's shape: the two bridge-only reps are paid on the DEFAULT call")
    pr = ce.preview(FakeClient(vzone_tables()), VZONE, PERIOD)
    br = _by_rep(pr)
    check("DEFAULT preview pays all FOUR reps (pre-fix: two)", len(br) == 4, sorted(br))
    for pos, _ros in VZONE_PAIRS:
        check(f"  bridge-only rep {pos!r} attaches a plan and is paid",
              pos in br and float(br[pos].get("total_payout") or 0) > 0,
              br.get(pos, {}).get("total_payout"))
    check("  the un-bridged rep 'Anum Khokhar' still matches exactly",
          "Anum Khokhar" in br, sorted(br))
    check("DEFAULT total == 4 reps x 1 line x $10 == $40.00",
          abs(float(pr["totals"]["payout"]) - 40.0) < 0.005, pr["totals"]["payout"])

    # the pre-fix answer is still reachable through the escape hatch — that is what makes this a
    # REGRESSION rather than a rewrite: the old number is $10 (the one exact-match rep).
    pr_off = ce.preview(FakeClient(vzone_tables()), VZONE, PERIOD, identity_map={})
    check("escape hatch reproduces the pre-fix answer (1 rep, $10.00)",
          len(_by_rep(pr_off)) == 1 and abs(float(pr_off["totals"]["payout"]) - 10.0) < 0.005,
          (sorted(_by_rep(pr_off)), pr_off["totals"]["payout"]))


# ── (B) LUXELINK'S SHAPE — the configured sales universe, on the DEFAULT call ─────────────────────
# `_read_sales('legacy')` reads raw_sales and only falls back to the feed when raw_sales is EMPTY.
# Luxelink's August 2026 is exactly the shape that hides: BOTH tables hold rows, and the union is
# the bigger universe. Here raw_sales holds 1 line and the feed 3 — legacy pays 1, union pays 4
# (the union reader is substituted below so this stays DB-free and router-free).
def luxelink_tables():
    return {
        ("commcalc", "commission_plan"): [_plan(LUXELINK)],
        ("commcalc", "commission_rule"): [_rule()],
        ("commcalc", "commission_tier"): [],
        ("commcalc", "commission_plan_assignment"): [_assign(LUXELINK, "Luxe Rep")],
        ("commcalc", "raw_sales"): [_sale(LUXELINK, "Luxe Rep", "L1")],
        ("commcalc", "daily_sales_feed"): [_sale(LUXELINK, "Luxe Rep", f"L{i}") for i in (2, 3, 4)],
        ("commcalc", "name_map"): [],
        ("commcalc", "rep_aliases"): [],
        ("commcalc", "commission_org_config"): [{"org_id": LUXELINK, "sales_source": "union"}],
    }


def _union_stub(seen):
    """Stands in for `router._sales_rows_union_txn` (the real one is the router's; importing it here
    would drag fastapi into a DB-free harness). Returns the feed ∪ raw_sales, deduped by trans_id —
    the same rule, so what is proved is the THREADING of `source_mode`, not the union's own math."""
    def _f(client, org_id, period, cols="*"):
        seen.append((org_id, period))
        rows, ids = [], set()
        for sch_tbl in (("commcalc", "daily_sales_feed"), ("commcalc", "raw_sales")):
            for r in client._t.get(sch_tbl, []):
                if r.get("org_id") == org_id and r.get("trans_id") not in ids:
                    ids.add(r.get("trans_id"))
                    rows.append(dict(r))
        return rows, {"stub": True}
    return _f


def part_b():
    print("\n(B) REGRESSION — Luxelink's shape: `sales_source='union'` is read on the DEFAULT call")
    seen = []
    import app.modules.commcalc.commission_engine as _ceng
    saved = getattr(_ceng, "_sales_rows_union_txn_for_test", None)
    sys.modules.setdefault("app.modules.commcalc.router", types.ModuleType(
        "app.modules.commcalc.router"))
    _router = sys.modules["app.modules.commcalc.router"]
    _prev = getattr(_router, "_sales_rows_union_txn", None)
    _router._sales_rows_union_txn = _union_stub(seen)
    try:
        pr = ce.preview(FakeClient(luxelink_tables()), LUXELINK, PERIOD)
        br = _by_rep(pr)
        check("DEFAULT preview reads the UNION universe (4 lines, $40.00), not legacy's 1 line",
              abs(float(pr["totals"]["payout"]) - 40.0) < 0.005, pr["totals"]["payout"])
        check("  the union reader was asked, for THIS org and period",
              seen and seen[-1] == (LUXELINK, PERIOD), seen)
        check("  one rep, as before — the universe moved, not the population",
              sorted(br) == ["Luxe Rep"], sorted(br))

        # escape hatch: an explicit 'legacy' still reads legacy on a union-configured tenant
        seen.clear()
        pr_leg = ce.preview(FakeClient(luxelink_tables()), LUXELINK, PERIOD, source_mode="legacy")
        check("escape hatch `source_mode='legacy'` reproduces the pre-fix answer ($10.00)",
              abs(float(pr_leg["totals"]["payout"]) - 10.0) < 0.005, pr_leg["totals"]["payout"])
        check("  and never asked the union reader", seen == [], seen)
    finally:
        if _prev is None:
            delattr(_router, "_sales_rows_union_txn")
        else:
            _router._sales_rows_union_txn = _prev
        if saved is None and hasattr(_ceng, "_sales_rows_union_txn_for_test"):
            delattr(_ceng, "_sales_rows_union_txn_for_test")


# ── (C) THE DEFAULT CANNOT REVERT TO "OFF" ───────────────────────────────────────────────────────
def part_c():
    print("\n(C) the default is RESOLVE, not off — proved behaviourally, per input")
    # identity: a declared bridge reaches the resolver with no kwarg at all
    t = vzone_tables()
    t[("commcalc", "commission_plan_assignment")] = [_assign(VZONE, "Shweta")]
    t[("commcalc", "raw_sales")] = [_sale(VZONE, "Shweta Singh", "T1")]
    paid = _by_rep(ce.preview(FakeClient(t), VZONE, PERIOD))
    check("a declared bridge applies with NO identity_map kwarg", sorted(paid) == ["Shweta Singh"],
          sorted(paid))
    # and with identity_map explicitly None (the historic signature default) — same answer
    paid_none = _by_rep(ce.preview(FakeClient(t), VZONE, PERIOD, identity_map=None))
    check("identity_map=None means RESOLVE (not 'off')", paid_none.keys() == paid.keys(),
          sorted(paid_none))
    # source universe: None means resolve
    check("sales_source_mode resolves the org's declared value",
          mpi.sales_source_mode(FakeClient(luxelink_tables()), LUXELINK) == "union")
    check("  and the house answer for an org that declares nothing",
          mpi.sales_source_mode(FakeClient({}), CELLFONZ) == "legacy")
    check("resolve() treats None as resolve and {} / an explicit mode as an override",
          mpi.resolve(FakeClient(vzone_tables()), VZONE, None, None)[0] != {}
          and mpi.resolve(FakeClient(vzone_tables()), VZONE, {}, None)[0] == {}
          and mpi.resolve(FakeClient(luxelink_tables()), LUXELINK, None, "legacy")[1] == "legacy")


# ── (D) escape hatch (covered per-input in A/B; pinned here as the contract) ──────────────────────
def part_d():
    print("\n(D) the escape hatch is part of the contract")
    sig = inspect.signature(ce.preview).parameters
    check("preview still accepts identity_map and source_mode",
          "identity_map" in sig and "source_mode" in sig)
    check("both still default to None (signature unchanged — no caller breaks)",
          sig["identity_map"].default is None and sig["source_mode"].default is None)
    doc = (ce.preview.__doc__ or "")
    check("the docstring names the one home it dereferences", "money_path_inputs" in doc)


# ── (E) THE ENGINE REALLY DEREFERENCES THE ONE HOME ──────────────────────────────────────────────
def part_e():
    print("\n(E) the engine DEREFERENCES money_path_inputs — recorded, not grepped")
    calls = []
    real_map, real_mode = mpi.rep_canon_map, mpi.sales_source_mode

    def _map_stub(client, org_id):
        calls.append(("rep_canon_map", org_id))
        return {"SHWETA SINGH": "Shweta"}

    def _mode_stub(client, org_id, cfg=None):
        calls.append(("sales_source_mode", org_id))
        return "legacy"

    mpi.rep_canon_map, mpi.sales_source_mode = _map_stub, _mode_stub
    try:
        t = vzone_tables()
        # strip the org's OWN declarations: whatever the engine pays can only have come from the
        # substituted loaders, so this cannot pass while un-wired.
        t[("commcalc", "name_map")] = []
        t[("commcalc", "rep_aliases")] = []
        t[("commcalc", "commission_plan_assignment")] = [_assign(VZONE, "Shweta")]
        t[("commcalc", "raw_sales")] = [_sale(VZONE, "Shweta Singh", "T1")]
        br = _by_rep(ce.preview(FakeClient(t), VZONE, PERIOD))
        check("preview called rep_canon_map for THIS org", ("rep_canon_map", VZONE) in calls, calls)
        check("preview called sales_source_mode for THIS org",
              ("sales_source_mode", VZONE) in calls, calls)
        check("the STUB's map is what reached the money (rep paid via a bridge only the stub knows)",
              sorted(br) == ["Shweta Singh"], sorted(br))
    finally:
        mpi.rep_canon_map, mpi.sales_source_mode = real_map, real_mode

    # an explicit override must NOT re-read the one home (that is what makes it an override)
    calls.clear()
    mpi.rep_canon_map, mpi.sales_source_mode = _map_stub, _mode_stub
    try:
        ce.preview(FakeClient(vzone_tables()), VZONE, PERIOD, identity_map={}, source_mode="legacy")
        check("an explicit identity_map + source_mode short-circuits both loaders", calls == [], calls)
    finally:
        mpi.rep_canon_map, mpi.sales_source_mode = real_map, real_mode


# ── (F) NO SECOND COPY ───────────────────────────────────────────────────────────────────────────
_BACKEND = pathlib.Path(__file__).resolve().parent
_HOME_REL = "app/modules/commcalc/money_path_inputs.py"

# The ONLY files that may read the alias tables themselves, each because it builds something that is
# NOT the money path's `{alias(UPPER) -> canonical}` bridge. A NEW reader fails this build: that is
# the gate that stops a second copy of the bridge appearing. (Named, reasoned exceptions — a new
# entry is a review decision, not a parking space.)
_ALIAS_READ_EXEMPT = {
    # the broader entity index (entity_id-keyed; subsumes this bridge AND the employee-id collision
    # guard). Its consolidation with this home is tracked separately — see index §COMMCALC-90.8.
    "app/core/identity.py",
    # `router._intake_rep_resolver` (lowercase alias -> canonical, over the ROSTER, for upload intake
    # resolution) and the `/rep-aliases` CRUD endpoints that MAINTAIN the rows this home reads.
    "app/modules/commcalc/router.py",
}
# Files allowed to normalize `sales_source` themselves: none. `router._commission_org_config`
# assembles the whole per-org config row and DEREFERENCES the shared normalizer.
_SOURCE_NORM_EXEMPT = set()


def _py_files():
    for p in sorted((_BACKEND / "app").rglob("*.py")):
        yield p


def part_f():
    print("\n(F) no second copy of either loader")
    home = _BACKEND / _HOME_REL
    check("the one home exists", home.exists(), str(home))
    home_src = home.read_text()
    check("  it reads commcalc.name_map and commcalc.rep_aliases",
          re.search(r"""['"]name_map['"]""", home_src)
          and re.search(r"""['"]rep_aliases['"]""", home_src))
    bad_imports = [l.strip() for l in home_src.splitlines()
                   if re.match(r"\s*(from|import)\s", l)
                   and re.search(r"\b(fastapi|router|app\.core\.config|get_supabase)\b", l)]
    check("  it imports NO fastapi / router / settings — a DB-free harness can import it",
          bad_imports == [], bad_imports)

    alias_offenders, norm_offenders = [], []
    for p in _py_files():
        rel = p.relative_to(_BACKEND).as_posix()
        if rel == _HOME_REL:
            continue
        src = p.read_text()
        if re.search(r"table\(\s*['\"]rep_aliases['\"]\s*\)", src) and rel not in _ALIAS_READ_EXEMPT:
            alias_offenders.append(rel)
        # a second copy of the `sales_source` normalization rule
        if re.search(r"sales_source[^\n]{0,60}or\s*['\"]legacy['\"]", src) \
                and rel not in _SOURCE_NORM_EXEMPT:
            norm_offenders.append(rel)
    check("nothing outside the one home reads commcalc.rep_aliases", alias_offenders == [],
          alias_offenders)
    check("nothing outside the one home re-expresses the sales_source rule", norm_offenders == [],
          norm_offenders)

    # router keeps the names/signatures AND delegates (both directions asserted)
    rsrc = (_BACKEND / "app/modules/commcalc/router.py").read_text()
    for fn in ("_rep_canon_map", "_sales_source_mode"):
        body = rsrc.split(f"def {fn}(", 1)
        check(f"router.{fn} still exists (its monkeypatchers and locks keep working)",
              len(body) == 2)
        if len(body) == 2:
            blk = body[1].split("\ndef ", 1)[0]
            check(f"  router.{fn} DELEGATES to the one home",
                  "money_path_inputs" in blk or "_mpi." in blk, blk[:200])
    check("router._commission_org_config dereferences the shared normalizer",
          "normalize_sales_source" in rsrc.split("def _commission_org_config(", 1)[-1]
          .split("\ndef ", 1)[0])
    check("the engine dereferences the one home by import, not by copying either body",
          "money_path_inputs" in (_BACKEND / "app/modules/commcalc/commission_engine.py").read_text())

    # F4 — no caller may hand-roll either input. Anything passed as `identity_map=` / `source_mode=`
    # must come off the one home (directly, or through the router names that delegate to it) or be
    # the documented escape hatch (`{}` / a literal mode). A map built locally is the defect's seed.
    _OK_ID = re.compile(r"""^(\{\}|None|_?id(entity)?_?map|_mpi\.|_?money_path_inputs\.|"""
                        r"""_rep_canon_map\(|_?cmap|_ad_idmap|identity_map)""")
    _OK_SRC = re.compile(r"""^(None|['"](legacy|union)['"]|source_mode|_mpi\.|"""
                         r"""_?money_path_inputs\.|_sales_source_mode\(|_?mode)""")
    handrolled = []
    for p in _py_files():
        rel = p.relative_to(_BACKEND).as_posix()
        for m in re.finditer(r"(identity_map|source_mode)\s*=\s*([^,\)\n]+)", p.read_text()):
            kw, val = m.group(1), m.group(2).strip()
            rx = _OK_ID if kw == "identity_map" else _OK_SRC
            if not rx.match(val):
                handrolled.append(f"{rel}: {kw}={val}")
    check("no caller hand-rolls identity_map / source_mode — every value comes off the one home",
          handrolled == [], handrolled)


# ── (G) CROSS-TENANT — each tenant's own shape, and no leakage ────────────────────────────────────
def cellfonz_tables():
    """Cellfonz R Us: sales_source='union', no plans configured → $0.00 / 0 reps (the live control)."""
    return {("commcalc", "commission_plan"): [],
            ("commcalc", "commission_rule"): [],
            ("commcalc", "commission_tier"): [],
            ("commcalc", "commission_plan_assignment"): [],
            ("commcalc", "raw_sales"): [_sale(CELLFONZ, "Cellfonz Rep", "C1")],
            ("commcalc", "name_map"): [],
            ("commcalc", "rep_aliases"): [],
            ("commcalc", "commission_org_config"): [{"org_id": CELLFONZ, "sales_source": "union"}]}


def nylog_tables():
    """NY LOGISTICS: sales_source='legacy', no plans configured → $0.00 / 0 reps (the live control)."""
    return {("commcalc", "commission_plan"): [],
            ("commcalc", "commission_rule"): [],
            ("commcalc", "commission_tier"): [],
            ("commcalc", "commission_plan_assignment"): [],
            ("commcalc", "raw_sales"): [_sale(NYLOG, "NY Rep", "N1")],
            ("commcalc", "name_map"): [],
            ("commcalc", "rep_aliases"): [],
            ("commcalc", "commission_org_config"): [{"org_id": NYLOG, "sales_source": "legacy"}]}


def part_g():
    print("\n(G) cross-tenant: each tenant's OWN declarations, and no leakage")
    # every tenant together in ONE fixture — the only thing separating them is org_id
    allt = {}
    for t in (vzone_tables(), luxelink_tables(), cellfonz_tables(), nylog_tables()):
        for k, v in t.items():
            allt.setdefault(k, []).extend(v)

    expect_mode = {VZONE: "legacy", LUXELINK: "union", CELLFONZ: "union", NYLOG: "legacy"}
    for org, want in expect_mode.items():
        got = mpi.sales_source_mode(FakeClient(allt), org)
        check(f"{org[:8]}: sales_source resolves to its OWN {want!r}", got == want, got, want)

    # the bridge is Vzone's alone
    vz_map = mpi.rep_canon_map(FakeClient(allt), VZONE)
    check("Vzone's bridge carries its three declared pairs", len(vz_map) == 3, vz_map)
    for other in (LUXELINK, CELLFONZ, NYLOG):
        m = mpi.rep_canon_map(FakeClient(allt), other)
        check(f"  {other[:8]} sees NO bridge — Vzone's words never leak in", m == {}, m)

    # byte-identical controls: both declare no plans, so both stay $0.00 / 0 reps
    for org, tables, label in ((CELLFONZ, cellfonz_tables(), "Cellfonz R Us"),
                               (NYLOG, nylog_tables(), "NY LOGISTICS")):
        pr = ce.preview(FakeClient(tables), org, PERIOD)
        check(f"{label} control: 0 reps, $0.00 — byte-identical",
              (pr.get("by_rep") or []) == [] and float((pr.get("totals") or {}).get("payout", 0)) == 0.0,
              (pr.get("by_rep"), pr.get("totals")))

    # a tenant whose roster name collides with ANOTHER tenant's POS name is not mis-attached
    t = vzone_tables()
    t[("commcalc", "commission_plan")] = [_plan(VZONE)] + [_plan(LUXELINK, "P9")]
    t[("commcalc", "commission_plan_assignment")].append(_assign(LUXELINK, "Shweta Singh", "P9"))
    br = _by_rep(ce.preview(FakeClient(t), VZONE, PERIOD))
    check("another tenant's identically-named assignment is not reachable (org-scoped read)",
          br.get("Shweta Singh", {}).get("plan_name") == "Flat Comission",
          br.get("Shweta Singh", {}).get("plan_name"))


# ── (H) DEGRADATION — the inputs can never 500 a pay surface ──────────────────────────────────────
def part_h():
    print("\n(H) degradation: a raising client still answers")
    bad = FakeClient(vzone_tables(), raise_on=("name_map", "rep_aliases",
                                               "commission_org_config"))
    check("rep_canon_map degrades to no bridge", mpi.rep_canon_map(bad, VZONE) == {})
    check("sales_source_mode degrades to 'legacy'", mpi.sales_source_mode(bad, VZONE) == "legacy")
    pr = ce.preview(bad, VZONE, PERIOD)
    check("preview still answers (the one exact-match rep, $10.00)",
          abs(float(pr["totals"]["payout"]) - 10.0) < 0.005, pr["totals"]["payout"])

    class _Hostile:
        def schema(self, *a, **k): raise RuntimeError("no schema")
        def table(self, *a, **k): raise RuntimeError("no table")

    check("a client with no schema() at all still degrades, both loaders",
          mpi.rep_canon_map(_Hostile(), VZONE) == {}
          and mpi.sales_source_mode(_Hostile(), VZONE) == "legacy")
    check("normalize_sales_source refuses anything outside the vocabulary",
          [mpi.normalize_sales_source(v) for v in (None, "", "UNION", " union ", "nonsense", "legacy")]
          == ["legacy", "legacy", "union", "union", "legacy", "legacy"])


def main():
    for part in (part_a, part_b, part_c, part_d, part_e, part_f, part_g, part_h):
        part()
    print(f"\n==== {_passed} passed, {_failed} failed ====")
    return 1 if _failed else 0


if __name__ == "__main__":
    sys.exit(main())
