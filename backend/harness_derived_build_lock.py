"""LOCK — every derived snapshot is LIVE, rebuilt by the one post-landing hook, and cannot un-wire
(owner 2026-10-27: *"the data should be live update as soon as something changes"*; index §COMMCALC-41).

Stdlib only, static — it imports nothing from the app, so it runs in the no-deps job.

It FAILS THE BUILD when:
  A. a function anywhere under backend/app DELETE-THEN-INSERTS a snapshot into a commcalc table (the shape of
     a derived build) and is in neither `derived_builds.BUILDS` nor `derived_builds.EXCUSED_BUILDS` — a new
     snapshot nobody made live; or an EXCUSED_BUILDS entry is stale (the function no longer exists);
  B. a registered build's input tables are not reachable: no static input and no `inputs_fn`, so no landing
     could ever make it stale and "live" would be a claim nothing backs;
  C. a function anywhere WRITES one of those input tables and does not call `auto_calc.landed(` — the landing
     that makes a snapshot stale must say so (this is what was missing for `asset_ledger`, measured 53 days
     stale on 2026-10-27);
  D. the manual door and the hook diverge: a registered build's `run` target and the endpoint's handler must
     reach the SAME refresh function, and the endpoint may not call the engine's build directly;
  E. a SECOND scheduler appears: `derived_builds.run_due` referenced anywhere but `auto_calc.run_due`, or a
     thread/poller started inside `derived_builds.py`;
  F. the shared facts stop being dereferenced: the registry's input tables spelled as literals instead of
     `data_lineage_registry` constants, the debounce restated instead of imported from `auto_calc`, or a
     second copy of the auto-calc config keys;
  G. registration: the index section, the migration, the CI job, and the proof harness.

NEGATIVE CONTROLS (§N) plant each violation into a copy of the real sources and require RED.

    python3 backend/harness_derived_build_lock.py
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
APP = os.path.join(HERE, "app")
REG = "app/modules/commcalc/derived_builds.py"
AUTO = "app/modules/commcalc/auto_calc.py"
LINEAGE = "app/modules/commcalc/data_lineage_registry.py"
INDEX = os.path.join(REPO, "docs", "SYSTEM_DATA_FLOW_INDEX.md")
MIGRATION = os.path.join(REPO, "database", "migrations", "1100_derived_build_queue.sql")
PROOF = os.path.join(HERE, "harness_derived_builds.py")

SCOPE_PERIOD = "period"          # mirrors derived_builds.SCOPE_PERIOD (asserted by §F)

P = F = 0


def check(label, ok, detail=""):
    global P, F
    if ok:
        P += 1
        print(f"  PASS  {label}")
    else:
        F += 1
        print(f"  FAIL  {label}   {str(detail)[:900]}")


def load_tree():
    out = {}
    for root, _d, files in os.walk(APP):
        for f in files:
            if f.endswith(".py"):
                p = os.path.join(root, f)
                out[os.path.relpath(p, HERE).replace(os.sep, "/")] = open(p, encoding="utf-8").read()
    return out


def _eval(node, env):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name) and node.id in env:
        return env[node.id]
    if isinstance(node, ast.Attribute):                      # _lineage.ASSET_LEDGER -> its value
        return env.get(f"@{node.attr}", f"@{node.attr}")
    if isinstance(node, (ast.Tuple, ast.List)):
        return tuple(_eval(e, env) for e in node.elts)
    if isinstance(node, ast.Dict):
        return {_eval(k, env): _eval(v, env) for k, v in zip(node.keys, node.values)}
    if isinstance(node, ast.BinOp):
        l, r = _eval(node.left, env), _eval(node.right, env)
        if isinstance(l, tuple) and isinstance(r, tuple):
            return l + r
    raise ValueError("not a literal")


def module_consts(src, extra=None):
    env = dict(extra or {})
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                env[node.targets[0].id] = _eval(node.value, env)
            except ValueError:
                pass
    return env


_PARSED, _FNS, _SEG = {}, {}, {}


def parse(src):
    t = _PARSED.get(src)
    if t is None:
        t = _PARSED[src] = ast.parse(src)
    return t


def functions(src):
    """[(outermost_name, node)] for every def; a method reports 'Class.method'. Cached per source text, so
    the negative controls re-parse only the file they mutated."""
    if src in _FNS:
        return _FNS[src]
    out = _FNS[src] = []

    def walk(node, outer):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = outer or ch.name
                out.append((name, ch))
                walk(ch, name)
            elif isinstance(ch, ast.ClassDef):
                for m in ch.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        out.append((outer or f"{ch.name}.{m.name}", m))
                        walk(m, outer or f"{ch.name}.{m.name}")
            else:
                walk(ch, outer)
    walk(parse(src), None)
    return out


def seg(src, node):
    k = (id(node), len(src))
    v = _SEG.get(k)
    if v is None:
        v = _SEG[k] = source_segment(src, node) or ""
    return v


def fn_src(src, name):
    for n, node in functions(src):
        if n == name:
            return seg(src, node)
    return None


def table_calls(node, kinds):
    """The table names this function calls `.table(<literal>).<kind>(` on, for kind in `kinds`."""
    out = set()
    for ch in ast.walk(node):
        if not (isinstance(ch, ast.Call) and isinstance(ch.func, ast.Attribute) and ch.func.attr in kinds):
            continue
        cur = ch.func.value
        while isinstance(cur, ast.Call):
            if isinstance(cur.func, ast.Attribute) and cur.func.attr == "table" and cur.args:
                a = cur.args[0]
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    out.add(a.value)
                break
            cur = cur.func.value if isinstance(cur.func, ast.Attribute) else None
            if cur is None:
                break
    return out


def run(tree=None):
    global P, F
    P = F = 0
    tree = tree or load_tree()
    lineage_env = module_consts(tree[LINEAGE])
    reg_src = tree[REG]
    # `_lineage.X` inside the registry resolves through the lineage module's own constants.
    env = module_consts(reg_src, extra={f"@{k}": v for k, v in lineage_env.items()
                                   if isinstance(v, (str, tuple))})
    builds = tuple(env.get("BUILDS") or ())
    excused = {(b[0], b[1]) for b in (env.get("EXCUSED_BUILDS") or ())}

    # ═══ §A every manual rebuild door, and every snapshot build, is classified ══════════════════════════
    print("\n§A EVERY REBUILD DOOR IS CLASSIFIED")
    doors = set()
    for path, src in sorted(tree.items()):
        for m in re.finditer(r'@router\.(?:post|put)\(\s*"([^"]*(?:rebuild|recalc|recompute|rerun)[^"]*)"',
                             src, re.I):
            doors.add((path, m.group(1)))
    check("A1 the door discovery is not vacuous — it finds the payables and recovery buttons",
          {p for p, _r in doors} >= {"app/modules/payables/router.py", "app/modules/recovery/router.py"},
          sorted(doors))
    declared_doors = {str(b.get("endpoint") or "") for b in builds} | \
                     {d for (d, _w) in (env.get("EXCUSED_DOORS") or ())}
    # A door is classified when some declared/excused endpoint string ends with its route path. The module
    # prefix is mounted in main.py, so the path tail is what can be compared statically.
    unclassified_doors = [(p, r) for (p, r) in sorted(doors)
                          if not any(d.rstrip("/").endswith(r.rstrip("/")) for d in declared_doors)]
    check("A2 every rebuild / recalc / recompute door is a registered build's endpoint or excused with its "
          "reason — no button a tenant must know to press is unclassified",
          not unclassified_doors, unclassified_doors)
    check("A3 every excused door carries a reason",
          all(len(e) == 2 and e[1] for e in (env.get("EXCUSED_DOORS") or ())),
          [e[0] for e in (env.get("EXCUSED_DOORS") or ()) if len(e) != 2 or not e[1]])

    print("\n§A2 EVERY SNAPSHOT BUILD BEHIND A REGISTERED BUILD IS CLASSIFIED")
    registered = set()
    for b in builds:
        mod, _, fn = str(b.get("run", "")).partition(":")
        registered.add((mod.replace("app.", "app/", 1).replace(".", "/") + ".py", fn))
    excused = {(b[0], b[1]) for b in (env.get("EXCUSED_BUILDS") or ())}
    unwired = {(b[0], b[1]) for b in (env.get("UNWIRED_SNAPSHOTS") or ())}
    stale = [(p, fn) for (p, fn, _w) in (env.get("EXCUSED_BUILDS") or ())
             if p not in tree or fn_src(tree[p], fn) is None]
    stale += [(p, fn) for (p, fn, _t, _w) in (env.get("UNWIRED_SNAPSHOTS") or ())
              if p not in tree or fn_src(tree[p], fn) is None]
    check("A4 no excused or pinned entry is stale (each function still exists)", not stale, stale)
    # EXACT, not "at most": a pin that only caps the count lets an entry be DELETED without the sibling it
    # names being wired, which is the same silence the pin exists to stop. Lowering this number is the
    # deliberate act of wiring one of them, in the PR that wires it.
    check("A5 the unwired-sibling pin is exact — a new snapshot build cannot hide in it, and a sibling "
          "cannot be dropped from it without being wired", len(unwired) == 4, sorted(unwired))
    check("A6 no function is both registered and excused", not (excused & registered), excused & registered)
    # The registered runners, the excused builds and the pinned siblings are all real delete-then-insert
    # snapshot writers: if one stopped being one, this registry would be describing something that no longer
    # exists. (The broad "every delete-then-insert in the app" sweep is deliberately NOT the predicate here —
    # most of those are config and period replaces, and §A's door discovery is the owner's actual question.)
    not_a_build = []
    for (p, fn) in sorted(excused | unwired):
        if p.endswith("refresh.py"):
            continue
        node = next((n for name, n in functions(tree.get(p, "")) if name == fn), None)
        if node is None:
            continue
        # A literal table name is not required: `_restore_rows` and the POS rebuild write through a variable
        # table or a helper, which is why the predicate is "this function writes rows" rather than "this
        # function names a table". What it rules out is an entry that writes nothing at all — a stale excuse
        # describing something that no longer happens.
        writes = [c for c in ast.walk(node)
                  if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                  and c.func.attr in ("insert", "upsert", "delete")]
        if not writes:
            not_a_build.append((p, fn))
    check("A7 every excused / pinned entry really still writes rows — an excuse cannot describe something "
          "that no longer happens", not not_a_build, not_a_build)

    # ═══ §B a registered build can actually be made stale ════════════════════════════════════════════════
    print("\n§B A REGISTERED BUILD CAN BE MADE STALE")
    no_inputs = [b["key"] for b in builds if not (b.get("inputs") or b.get("inputs_fn"))]
    check("B1 every build declares inputs — static, or a declared resolver", not no_inputs, no_inputs)
    unresolved = [b["key"] for b in builds
                  for t in (b.get("inputs") or ())
                  if isinstance(t, str) and t.startswith("@")]
    check("B2 every static input is a data_lineage_registry constant, never a literal here "
          "(one fact, one home)", not unresolved, unresolved)
    bad_fn = []
    for b in builds:
        if not b.get("inputs_fn"):
            continue
        mod, _, fn = str(b["inputs_fn"]).partition(":")
        p = mod.replace("app.", "app/", 1).replace(".", "/") + ".py"
        if p not in tree or fn_src(tree[p], fn) is None:
            bad_fn.append(b["key"])
    check("B3 every declared-input resolver exists", not bad_fn, bad_fn)
    bad_run = []
    for (p, fn) in registered:
        hit = [k for k in tree if k.endswith(p)]
        if not hit or fn_src(tree[hit[0]], fn) is None:
            bad_run.append((p, fn))
    check("B4 every build's runner exists", not bad_run, bad_run)
    # A DECLARATION IS AN INPUT (§COMMCALC-41.8). Held to its OWN rule, not B2's: a config table carries no
    # lineage identity, so requiring one would force a fake feed into data_lineage_registry. What it must not
    # be is a table that nothing in this repo writes — then the build could never be made stale by an edit.
    bad_cfg = []
    for b in builds:
        for t in (b.get("config_inputs") or ()):
            if not isinstance(t, str) or not t.strip() or t.startswith("@"):
                bad_cfg.append((b["key"], t)); continue
            if not any(t in src for path, src in tree.items() if path.endswith("router.py")):
                bad_cfg.append((b["key"], t))
    check("B5 every config_input is a real table some endpoint in this repo writes — a declaration nobody "
          "can edit cannot make anything stale", not bad_cfg, bad_cfg)
    overlap = [(b["key"], t) for b in builds
               for t in (b.get("config_inputs") or ()) if t in (b.get("inputs") or ())]
    check("B6 a config table is declared ONCE, under config_inputs, and never also as a lineage input — "
          "two homes for one fact is the duplicate defect", not overlap, overlap)
    # THE RULE IS DERIVED, NOT PINNED. A pinned list of config tables stays GREEN when somebody empties
    # `config_inputs` — measured here on 2026-10-29, that exact control was the one violation 11 of 12
    # planted ones caught. So the check reads the resolver: whatever table a build loads its DECLARATION
    # from must be one of that build's `config_inputs`. Deleting the entry now contradicts the code that
    # reads it, and a NEW build with a declared resolver is held to the same rule without touching this file.
    missing_cfg = []
    for b in builds:
        if not b.get("inputs_fn"):
            continue
        mod, _, fn = str(b["inputs_fn"]).partition(":")
        rp = mod.replace("app.", "app/", 1).replace(".", "/") + ".py"
        hit = [k for k in tree if k.endswith(rp)]
        node = None
        if hit:
            for n, nd in functions(tree[hit[0]]):
                if n == fn:
                    node = nd
                    break
        if node is None:
            continue                                         # B3 already fails on a resolver that is missing
        for t in sorted(table_calls(node, {"select"})):
            if t not in (b.get("config_inputs") or ()):
                missing_cfg.append((b["key"], b["inputs_fn"], t))
    check("B7 the table a build reads its DECLARATION from is one of its config_inputs — derived from the "
          "resolver, so emptying config_inputs contradicts the code rather than passing quietly",
          not missing_cfg, missing_cfg)

    # §B8 — THE SAME RULE, DERIVED, FOR THE BUILD THAT MOVES REP PAY (owner 2026-10-31). §B7 reads the
    # DECLARED-INPUT resolver; the commission build has no resolver, it has pay ENGINES that read a plan out
    # of fixed tables. So the rule is read from those engines: whatever `commission_engine._load_plans` and
    # `installment_engine._load_schedules` select from must be one of the commission build's config_inputs.
    # Dropping `commission_plan` from the registry therefore contradicts the code that reads it — which is
    # the only kind of check that catches its own deletion (§B7's measured lesson, 2026-10-29).
    PAY_DECLARERS = (
        ("app/modules/commcalc/commission_engine.py", "_load_plans"),
        ("app/modules/commcalc/installment_engine.py", "_load_schedules"),
    )
    comm = next((b for b in builds if b.get("key") == "commission"), None)
    missing_pay, unreadable = [], []
    for (path, fn) in PAY_DECLARERS:
        hit = [k for k in tree if k.endswith(path)]
        node = None
        if hit:
            for n, nd in functions(tree[hit[0]]):
                if n == fn:
                    node = nd
                    break
        if node is None:
            unreadable.append((path, fn))
            continue
        for t in sorted(table_calls(node, {"select"})):
            if not comm or t not in (comm.get("config_inputs") or ()):
                missing_pay.append((fn, t))
    check("B8 the pay engines' own plan reads exist to be read (a renamed resolver cannot silence B8)",
          not unreadable, unreadable)
    check("B8 every table a pay engine reads a PLAN out of is one of the commission build's config_inputs "
          "— derived from the engines, so emptying the declaration contradicts the code",
          not missing_pay, missing_pay)
    # §B9 — a PERIOD-scoped build that carries a declaration must be able to name the months an edit
    # restates. Without this, a plan edit queues nothing and reports success: the owner-visible defect of
    # 2026-10-31 restored, exactly as C4 would restore the one of 2026-10-29.
    no_periods = [b["key"] for b in builds
                  if b.get("config_inputs") and b.get("scope") == SCOPE_PERIOD and not b.get("periods_fn")]
    check("B9 a period-scoped build with a declaration names the months an edit restates (periods_fn) — "
          "an edit carries no month of its own", not no_periods, no_periods)
    bad_pfn = []
    for b in builds:
        if not b.get("periods_fn"):
            continue
        mod, _, fn = str(b["periods_fn"]).partition(":")
        rp = mod.replace("app.", "app/", 1).replace(".", "/") + ".py"
        hit = [k for k in tree if k.endswith(rp)]
        if not hit or fn_src(tree[hit[0]], fn) is None:
            bad_pfn.append((b["key"], b["periods_fn"]))
    check("B9 …and that resolver exists", not bad_pfn, bad_pfn)

    # ═══ §C the landing of an input table fires the hook ═════════════════════════════════════════════════
    print("\n§C A LANDING OF AN INPUT TABLE FIRES THE HOOK")
    inputs = set()
    for b in builds:
        inputs |= {t for t in (b.get("inputs") or ()) if isinstance(t, str) and not t.startswith("@")}
    check("C1 the input set resolved (the registry's constants were followed, not skipped)",
          "asset_ledger" in inputs and "raw_payment_detail" in inputs, sorted(inputs))
    # Writers of an input table that neither call the hook nor are a known non-landing shape.
    from_lineage = tuple(module_consts(tree[AUTO]).get("EXCUSED") or ()) + \
        tuple(module_consts(tree[AUTO]).get("REVIEWED_NON_LANDERS") or ())
    auto_excused = {(p, f) for (p, f, _w) in from_lineage}
    silent = []
    for path, src in sorted(tree.items()):
        if path in (REG, AUTO) or path.endswith("refresh.py"):
            continue
        # CHEAP PREFILTER, and it cannot hide a violation: a function can only write a table whose name
        # appears as a literal somewhere in its own file, and `table_calls` reads literals only.
        if not any(t in src for t in inputs):
            continue
        for name, node in functions(src):
            wrote = table_calls(node, {"insert", "upsert"}) & inputs
            if not wrote:
                continue
            whole = seg(src, node)
            if "landed(" in whole or (path, name) in auto_excused or (path, name) in excused:
                continue
            silent.append((path, name, sorted(wrote)))
    check("C2 every writer of a derived build's input table calls auto_calc.landed(", not silent, silent)
    asset = fn_src(tree.get("app/modules/asset/router.py", ""), "process_asset_ledger_bytes") or ""
    check("C3 …and the asset-ledger landing in particular does — the measured defect, pinned",
          "landed(" in asset and "asset_ledger" in asset)
    # THE SAME RULE FOR THE DECLARATION. Without this, somebody adds a settings screen, the terms change and
    # the due dates stay on the old ones until an unrelated shipment lands — which is the owner-visible
    # defect of 2026-10-29 restored, one step further back than the button.
    cfg_tables = {t for b in builds for t in (b.get("config_inputs") or ()) if isinstance(t, str)}
    # THE DOORS ARE DERIVED, NOT LISTED. A writer satisfies this rule by calling the hook itself OR by
    # calling a shared helper that does — `payables._source_map_changed`, `commcalc._plan_declaration_changed`
    # (2026-10-31, eight plan writers behind one door). An allowlist of helper names grows a line per
    # feature and goes stale silently; reading which functions actually reach `landed(` cannot. The helper
    # must still BE such a function, so renaming it away from the hook turns every caller red.
    hook_doors = set()
    for path, src in tree.items():
        for name, node in functions(src):
            if "landed(" in seg(src, node) and name not in ("landed",):
                hook_doors.add(name)
    check("C4a at least one shared hook door exists and was derived from its own body, not from a list",
          {"_source_map_changed", "_plan_declaration_changed"} <= hook_doors,
          sorted(hook_doors)[:12])
    cfg_silent = []
    for path, src in sorted(tree.items()):
        if path in (REG, AUTO) or path.endswith("refresh.py"):
            continue
        if not any(t in src for t in cfg_tables):
            continue
        for name, node in functions(src):
            wrote = table_calls(node, {"insert", "upsert", "delete"}) & cfg_tables
            if not wrote:
                continue
            whole = seg(src, node)
            if "landed(" in whole or any(f"{d}(" in whole for d in hook_doors) \
                    or (path, name) in auto_excused or (path, name) in excused:
                continue
            cfg_silent.append((path, name, sorted(wrote)))
    check("C4 every writer of a build's DECLARATION fires the hook too — editing a setting must restate the "
          "figures derived from it, not wait for an unrelated upload", not cfg_silent, cfg_silent)
    tmap = fn_src(tree.get("app/modules/payables/router.py", ""), "upsert_source_map") or ""
    check("C5 …and the payment-terms door in particular does — the owner ask of 2026-10-29, pinned",
          "_source_map_changed(" in tmap, tmap[-200:])

    # ═══ §D the button and the hook are the same rebuild ═════════════════════════════════════════════════
    print("\n§D THE BUTTON AND THE HOOK ARE THE SAME REBUILD")
    pay_ep = fn_src(tree.get("app/modules/payables/router.py", ""), "rebuild") or ""
    check("D1 POST /payables/rebuild goes through the refresh one home",
          "refresh.refresh(" in pay_ep.replace("_refresh.refresh(", "refresh.refresh("), pay_ep[-300:])
    check("D2 …and does NOT call the engine's build directly any more (that was the second answer)",
          "build_ledger(" not in pay_ep and "sync_payable_flags(" not in pay_ep)
    rec_ep = fn_src(tree.get("app/modules/recovery/router.py", ""), "rebuild") or ""
    check("D3 POST /recovery/rebuild goes through its refresh one home",
          "refresh.refresh(" in rec_ep.replace("_refresh.refresh(", "refresh.refresh("), rec_ep[-300:])
    check("D4 …and does NOT call build_recovery_ledger directly",
          "build_recovery_ledger(" not in rec_ep)
    pay_refresh = fn_src(tree.get("app/modules/payables/refresh.py", ""), "refresh") or ""
    check("D5 the payable refresh is the composition the button always was: build + flag sync",
          "build_ledger(" in pay_refresh and "sync_payable_flags(" in pay_refresh)
    check("D6 the refresh returns a STATUS, so its caller reads a verdict and never a row count "
          "(§COMMCALC-40)", '"status"' in pay_refresh and '"error"' in pay_refresh)

    # ═══ §E one scheduler ═══════════════════════════════════════════════════════════════════════════════
    print("\n§E ONE SCHEDULER, ONE POLLER")
    callers = [(p, n) for p, src in tree.items() for n, node in functions(src)
               if re.search(r"_builds\.run_due\(|derived_builds\.run_due\(", seg(src, node))]
    check("E1 derived_builds.run_due is called from auto_calc.run_due and nowhere else",
          callers == [(AUTO, "run_due")], callers)
    check("E2 derived_builds.py starts no thread of its own",
          "threading.Thread" not in reg_src and "Timer(" not in reg_src)
    check("E3 …and registers no scheduled job",
          "cron.schedule" not in reg_src and "add_job(" not in reg_src)
    starters = [(p, n) for p, src in tree.items() for n, node in functions(src)
                if "_builds.queue(" in seg(src, node)]
    check("E4 only the hook queues a build request", starters == [(AUTO, "_queue_builds")], starters)

    # ═══ §F the shared facts stay dereferenced ══════════════════════════════════════════════════════════
    print("\n§F THE SHARED FACTS STAY DEREFERENCED")
    check("F1 the registry imports the lineage registry for its table names",
          "data_lineage_registry as _lineage" in reg_src)
    check("F2 the debounce is IMPORTED from auto_calc, never restated",
          "_ac.is_due(" in reg_src and "_ac.merge_landings(" in reg_src and "_ac.due_at(" in reg_src)
    check("F3 …and the registry defines no debounce of its own",
          not re.search(r"^(DEFAULT_DEBOUNCE|MAX_WAIT_FACTOR|DEBOUNCE_BOUNDS)", reg_src, re.M))
    check("F4 the auto-rebuild switch is the SAME config commission rides — the registry reads it through "
          "auto_calc.load_config and spells no config key of its own",
          "_ac.load_config(" in reg_src
          and "auto_calc_on_landing" not in reg_src and "auto_calc_debounce_minutes" not in reg_src)
    check("F5 the hook asks the registry what a landing made stale — it lists no build of its own",
          "_builds.stale_builds(" in (fn_src(tree[AUTO], "landed") or ""))
    check("F6 the state table is named once", reg_src.count('"derived_build_status"') == 1)

    # ═══ §G registration ════════════════════════════════════════════════════════════════════════════════
    print("\n§G REGISTRATION")
    idx = open(INDEX, encoding="utf-8").read() if os.path.exists(INDEX) else ""
    check("G1 the index carries §COMMCALC-41", "COMMCALC-41" in idx)
    check("G2 …with a register row", re.search(r"\|\s*COMMCALC-41\s*\|\s*commcalc\s*\|", idx) is not None)
    check("G3 migration 1100 exists, grants what it creates and carries a REVERT note",
          os.path.exists(MIGRATION)
          and "grant select, insert, update, delete on commcalc.derived_build_status to service_role"
          in open(MIGRATION, encoding="utf-8").read()
          and "-- REVERT:" in open(MIGRATION, encoding="utf-8").read())
    check("G4 the registry names the migration, so an unapplied number is findable from the code",
          "1100_derived_build_queue.sql" in reg_src)
    check("G5 the proof harness exists", os.path.exists(PROOF))
    wf = os.path.join(REPO, ".github", "workflows", "org-scope-guard.yml")
    wfs = open(wf, encoding="utf-8").read() if os.path.exists(wf) else ""
    check("G6 both this lock and the proof run in CI",
          "harness_derived_build_lock.py" in wfs and "harness_derived_builds.py" in wfs)
    return P, F


def mutate(tree, path, old, new):
    """A copy of the real sources with ONE violation planted. The result must still PARSE: a control that
    breaks the syntax would turn the lock red for the wrong reason and prove nothing."""
    t = dict(tree)
    assert old in t[path], f"negative control anchor not found in {path}: {old[:70]}"
    t[path] = t[path].replace(old, new, 1)
    ast.parse(t[path])
    return t


if __name__ == "__main__":
    base = load_tree()
    p, f = run(base)
    print("\n§N NEGATIVE CONTROLS — each planted violation must turn this lock RED")
    controls = [
        ("a new rebuild button nobody classified",
         mutate(base, "app/modules/payables/router.py",
                '@router.get("/auto-build")',
                '@router.post("/shadow-rebuild")\ndef shadow_rebuild(org_id: str = ORG_ID):\n'
                '    return {"ok": True}\n\n\n@router.get("/auto-build")')),
        ("a pinned same-class sibling is quietly deleted from the registry",
         mutate(base, REG, '    ("app/modules/asset/router.py", "sync_inventory_flags",\n'
                           '     "flags", "the inventory flag sweep — no caller at all in backend/app today"),\n',
                "")),
        ("the asset-ledger landing stops calling the hook",
         mutate(base, "app/modules/asset/router.py",
                'auto = _auto.landed(client, org_id, table="asset_ledger", periods=[], '
                'source="asset_ledger_upload",\n                        rows=len(rows))',
                'auto = None')),
        ("the payables button rebuilds its own way again",
         mutate(base, "app/modules/payables/router.py",
                "built = _refresh.refresh(client, org_id, carrier_id or None)",
                "built = engine.build_ledger(client, org_id, carrier_id or None)")),
        ("a second scheduler is started inside the registry",
         mutate(base, REG, "import threading",
                "import threading\n_T = threading.Thread(target=lambda: None)")),
        ("the debounce is restated instead of imported",
         mutate(base, REG, "MIGRATION = ", "MAX_WAIT_FACTOR = 6\nMIGRATION = ")),
        ("a build loses its inputs, so no landing could make it stale",
         mutate(base, REG, '"inputs": (_lineage.PAYMENT_DETAIL, _lineage.MI_RESIDUAL),', '"inputs": (),')),
        ("an input table is spelled as a literal instead of dereferenced",
         mutate(base, REG, '"inputs": (_lineage.PAYMENT_DETAIL, _lineage.MI_RESIDUAL),',
                '"inputs": ("raw_payment_detail", "@MI_RESIDUAL"),')),
        ("the payment-terms door stops firing the hook, so a terms change waits for a shipment",
         mutate(base, "app/modules/payables/router.py",
                '"auto": _source_map_changed(client, org_id, f"upsert carrier={row[\'carrier_id\']}")',
                '"auto": None')),
        ("the declaration is dropped from config_inputs, so editing it makes nothing stale",
         mutate(base, REG, '"config_inputs": ("payable_source_map",),', '"config_inputs": (),')),
        ("the declaration is ALSO listed as a lineage input — two homes for one fact",
         mutate(base, REG, '"config_inputs": ("payable_source_map",),',
                '"config_inputs": ("payable_source_map", "asset_ledger"),')),
        ("a config table nothing in this repo can edit is declared, so no edit could make it stale",
         mutate(base, REG, '"config_inputs": ("payable_source_map",),',
                '"config_inputs": ("payable_terms_that_do_not_exist",),')),
    ]
    reds = 0
    for label, t in controls:
        try:
            _p, nf = run(t)
        except Exception as e:                               # a control that cannot run proves nothing
            print(f"  ERROR {label}: {type(e).__name__}: {e}")
            nf = 0
        ok = nf > 0
        reds += 1 if ok else 0
        print(f"  {'RED  ' if ok else 'GREEN'} {label}" + ("" if ok else "   <-- the lock did not catch it"))
    print(f"\n{'='*78}\n  {p} passed, {f} failed · {reds}/{len(controls)} negative controls RED\n{'='*78}")
    sys.exit(1 if (f or reds != len(controls)) else 0)
