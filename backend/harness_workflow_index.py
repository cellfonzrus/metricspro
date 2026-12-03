"""BUILD GATE — every guided workflow is in ONE index, and no step screen is a dead end (§CORE-54).

WHAT WAS ASKED FOR (owner 2026-11-28, verbatim)
───────────────────────────────────────────────
*"employee set up workflow looks good but when you leave one step to go the next it does not let you
go anywhere and yth euser has to search what next, the whole idea of the work flow is lost,, the
system should give 2 options either go back or go to teh next step, when using the work flow and this
should be a part of all work flows, first i would put all workflows in one endex so getting to them
becomes easy then if a change is needed we know where to look for the rest of the workflows rather
than do one anot address the others."*

The last clause is this file's whole job. "Do one and not address the others" is the defect the owner
is naming, and a build gate is the only thing that stops it coming back: a fourth workflow that
forgets the index, or a board that goes back to linking a bare screen, fails CI by name.

WHAT IT FAILS ON
  §A  the index is not the one place: a workflow's steps are COPIED here rather than read from the
      flow module's own `shape()`, or a flow module has no `shape()` to read.
  §B  a board hands out a link that forgets which step it is — the exact shape of the reported
      defect. Every step link in a workflow board comes from `workflow_index.step_rows`, and no
      board may build the query string itself.
  §C  the bar is not mounted for every screen: it is rendered per page instead of once in the
      platform layout, which is how ten screens get it and the eleventh does not.
  §D  a flow exists that the index does not name. Derived from the modules on disk, not a list kept
      by hand — a fourth flow module is red the day it ships (index §CORE-10: a guard that derives
      its own subjects can tell a clean set from a shrinking one).
  §E  the way Back and Next are derived stops being the order the flow declared.
  §F  the browser and the server disagree about the two parameter names.
  §G  a step's screen is not a page this app serves.
  §Z  the controls, each planted defect caught.

DB-FREE and import-light: the pure core is imported, everything else is read as source.
Run:  python3 backend/harness_workflow_index.py
"""
from __future__ import annotations

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FRONTEND = os.path.join(ROOT, "frontend", "src")
APP = os.path.join(HERE, "app")

sys.path.insert(0, HERE)

from app.modules.core import workflow_index as wi            # noqa: E402
from app.modules.commcalc import email_feed_flow as _feed     # noqa: E402
from app.modules.storeops import employee_setup_flow as _emp  # noqa: E402
from app.modules.storeops import payroll_run_flow as _pay     # noqa: E402
from app.modules.storeops import schedule_week_flow as _sch   # noqa: E402

PASS = 0
FAIL = 0


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {msg}")
    else:
        FAIL += 1
        print(f"  FAIL  {msg}")


def read(path) -> str:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        # A binary asset under src/ (an icon, a font) is not source. Unreadable is not a finding.
        return ""


def code(src: str) -> str:
    """Source with `#` and `//` line comments dropped — a header may DESCRIBE what it must not do."""
    out = []
    for line in src.splitlines():
        s = line.split("#", 1)[0]
        s = s.split("//", 1)[0]
        out.append(s)
    return "\n".join(out)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§A THE INDEX READS EACH FLOW'S OWN DECLARATION — it is not a second copy of the steps")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
FLOW_MODULES = {"employee_setup": _emp, "schedule_week": _sch, "payroll_run": _pay,
                "email_feed_setup": _feed}

for key, mod in FLOW_MODULES.items():
    ok(callable(getattr(mod, "shape", None)),
       f"{key}: the flow module exposes `shape()` — the one declaration of its steps")

cat = wi.catalog()
by_key = {w["key"]: w for w in cat}

for key, mod in FLOW_MODULES.items():
    declared = tuple((s["key"], s["title"], s["screen"]) for s in mod.shape())
    served = tuple((s["key"], s["title"], s["screen"]) for s in by_key.get(key, {}).get("steps", ()))
    ok(declared == served,
       f"{key}: the index serves exactly the steps the flow declares, in order "
       f"({len(declared)} steps) — a difference here is two answers to 'what are the steps'")

src_index = read(os.path.join(APP, "modules", "core", "workflow_index.py"))
ok("shape" in src_index and 'gw.step(' not in code(src_index),
   "§A2 the index declares no step of its own (`gw.step(` appears nowhere in it) — it reads `shape`")

# The index must reach each flow's shape by REFERENCE, so a renamed step cannot be missed.
ok(all(re.search(r'"shape":\s*_\w+\.shape', src_index) for _ in (0,))
   and src_index.count('"shape": _') == len(FLOW_MODULES),
   f"§A3 every one of the {len(FLOW_MODULES)} index rows points at a flow module's own `shape`")

# `steps(declared)` must still validate the tenant's vocabulary — the split must not have dropped it.
for key, mod in FLOW_MODULES.items():
    # THE MODULE'S OWN FILE, not a hand-built path under one package. A flow does not have to live
    # in `storeops` — the fourth one is a commcalc feed — and a scan that assumed one folder would
    # have crashed on it rather than checking it, which is a gate that stops gating on the first
    # flow it was not written for.
    src = read(mod.__file__)
    body = src[src.index("def steps(declared)"):]
    body = body[:body.index("\n\n\n")] if "\n\n\n" in body else body
    ok("_declared(declared)" in body and "return shape()" in body,
       f"§A4 {key}: `steps(declared)` still validates the tenant's declarations and then reads "
       f"`shape()` — the vocabulary gate was not lost when navigation was split out")

for key, mod in FLOW_MODULES.items():
    try:
        mod.steps({})
        bad = True
    except Exception:
        bad = False
    ok(not bad, f"§A5 {key}: `steps({{}})` still REFUSES — a caller that has not asked this "
                f"organisation for its vocabulary cannot reach a verdict")
    ok(len(mod.shape()) > 0,
       f"§A6 {key}: `shape()` answers with NO declarations — navigation is the product's structure, "
       f"so a tenant that has declared nothing still gets Back and Next")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§B EVERY STEP LINK A BOARD HANDS OUT REMEMBERS WHICH STEP IT IS")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
BOARD_APIS = {
    "employee_setup": "employee_setup_api.py",
    "schedule_week": "schedule_week_api.py",
    "payroll_run": "payroll_run_api.py",
}
for key, fname in BOARD_APIS.items():
    src = read(os.path.join(APP, "modules", "storeops", fname))
    body = code(src)
    ok(f'_wi.step_rows("{key}"' in body,
       f"§B1 {fname}: the step list comes from the one index (`_wi.step_rows`)")
    ok('"screen": s["screen"]}' not in body,
       f"§B2 {fname}: does not build the step dict itself again — that is the triplicate this "
       f"replaced, and the copy is where a forgotten link would come back")
    ok(wi.PARAM_WORKFLOW not in body.replace("workflow_index", ""),
       f"§B3 {fname}: writes no step parameter of its own — one place builds the link")

for key in BOARD_APIS:
    rows = wi.step_rows(key, by_key[key]["steps"])
    ok(rows and all(r["href"].startswith(r["screen"]) for r in rows),
       f"§B4 {key}: every served link opens the step's own screen")
    ok(all(f"{wi.PARAM_WORKFLOW}={key}" in r["href"] and f"{wi.PARAM_STEP}={r['key']}" in r["href"]
           for r in rows),
       f"§B5 {key}: every served link names the workflow AND the step")

BOARD_PAGES = {
    "employee_setup": os.path.join(FRONTEND, "app", "(platform)", "storeops", "setup",
                                   "employee-workflow", "page.tsx"),
    "schedule_week": os.path.join(FRONTEND, "app", "(platform)", "storeops",
                                  "schedule-workflow", "page.tsx"),
    "payroll_run": os.path.join(FRONTEND, "app", "(platform)", "storeops",
                                "payroll-workflow", "page.tsx"),
}
for key, path in BOARD_PAGES.items():
    src = read(path)
    ok(bool(src), f"§B6 {key}: the board page is where this gate expects it ({os.path.basename(path)})")
    body = code(src)
    ok("hrefForStep(" in body,
       f"§B7 {key}: the board links a step through the shared lookup, not `s.screen` raw")
    ok("href={s.screen}" not in body.replace(" ", ""),
       f"§B8 {key}: no link site left pointing at the bare screen — that link is the dead end")
    ok(f"{wi.PARAM_WORKFLOW}=" not in body,
       f"§B9 {key}: the board writes no query string of its own")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§C THE BAR IS MOUNTED ONCE, FOR EVERY SCREEN — not per page")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
LAYOUT = os.path.join(FRONTEND, "app", "(platform)", "layout.tsx")
layout = read(LAYOUT)
ok("<WorkflowStepBar />" in layout,
   "§C1 the platform layout renders the bar, so no screen has to opt in")
ok("import WorkflowStepBar from '@/components/WorkflowStepBar'" in layout,
   "§C2 …and imports it from the one component")
ok(re.search(r"<Suspense[^>]*>\s*<WorkflowStepBar\s*/>", layout, re.S) is not None,
   "§C3 …inside its own Suspense boundary: it reads the query string (three scheduling steps share "
   "one path), and without a boundary every page under this layout joins it")

mounted_elsewhere = []
for base, _dirs, files in os.walk(FRONTEND):
    for f in files:
        p = os.path.join(base, f)
        if p == LAYOUT or f == "WorkflowStepBar.tsx":
            continue
        if not f.endswith((".tsx", ".ts", ".jsx", ".js")):
            continue
        if "<WorkflowStepBar" in read(p):
            mounted_elsewhere.append(os.path.relpath(p, FRONTEND))
ok(not mounted_elsewhere,
   f"§C4 the bar is mounted in exactly ONE place — a second mount is two bars on one screen "
   f"({', '.join(mounted_elsewhere) or 'none'})")

bar = read(os.path.join(FRONTEND, "components", "WorkflowStepBar.tsx"))
ok(bool(bar), "§C5 the bar component exists")
ok("/api/v1/core/workflows" in bar,
   "§C6 the bar asks the ONE endpoint where the step sits — it derives no order itself")
ok("position" not in code(bar) and "total" not in code(bar).replace("searchParams", ""),
   "§C7 the bar counts nothing: 'step 3 of 7' is the server's answer, rendered")

ROUTER = os.path.join(APP, "modules", "core", "router.py")
ok('@router.get("/workflows")' in read(ROUTER),
   "§C8 the endpoint the bar reads exists in the core router")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§D NO FLOW EXISTS THAT THE INDEX DOES NOT NAME — derived from the modules on disk")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
on_disk = set()
# EVERY MODULE, not one folder (widened 2026-12-03, §COMMCALC-07.8). The fourth guided flow is a
# commcalc one — its steps cross imports, closing's categories and the daily figures — and a scan
# that only looked in `storeops` would have reported the set as clean while that flow stranded
# people. A guard that derives its own subjects must derive them from everywhere they can live.
MODULES_DIR = os.path.join(APP, "modules")
for mod_name in sorted(os.listdir(MODULES_DIR)):
    mod_dir = os.path.join(MODULES_DIR, mod_name)
    if not os.path.isdir(mod_dir):
        continue
    for f in sorted(os.listdir(mod_dir)):
        if not f.endswith("_flow.py"):
            continue
        src = read(os.path.join(mod_dir, f))
        # A GUIDED flow is one that declares steps through the shared home. Shape, not a list kept
        # by hand.
        if "guided_workflow" in src and "gw.declare(" in src:
            on_disk.add(f[:-3])
named = {w["shape"].__module__.rsplit(".", 1)[-1] for w in wi.WORKFLOWS}
missing = sorted(on_disk - named)
stale = sorted(named - on_disk)
ok(not missing,
   f"§D1 every guided flow module is in the index — unindexed: {missing or 'none'}. A flow the "
   f"index does not name is a flow whose steps strand people.")
ok(not stale, f"§D2 the index names no flow that no longer exists — stale: {stale or 'none'}")
ok(len(wi.WORKFLOWS) == len(set(wi.keys())),
   "§D3 no workflow key is declared twice")
for w in wi.WORKFLOWS:
    ok(bool(w["title"]) and bool(w["subject"]) and w["board"].startswith("/") and bool(w["index"]),
       f"§D4 {w['key']}: carries a title, a subject, a board and its index section")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§E BACK AND NEXT ARE THE ORDER THE FLOW DECLARED")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
for w in cat:
    keys = [s["key"] for s in w["steps"]]
    for i, k in enumerate(keys):
        got = wi.locate(w["key"], k)
        want_back = w["board"] if i == 0 else keys[i - 1]
        want_next = w["board"] if i == len(keys) - 1 else keys[i + 1]
        got_back = got["back"]["href"] if got["back"]["is_board"] else got["back"]["step"]
        got_next = got["next"]["href"] if got["next"]["is_board"] else got["next"]["step"]
        if (got_back, got_next) != (want_back, want_next):
            ok(False, f"§E {w['key']}/{k}: back/next is {got_back}/{got_next}, "
                      f"the declared order says {want_back}/{want_next}")
            break
    else:
        ok(True, f"§E {w['key']}: every one of its {len(keys)} steps offers the step either side of "
                 f"it, and the board at each end")
    ok(all(wi.locate(w["key"], s["key"])["board"] == w["board"] for s in w["steps"]),
       f"§E2 {w['key']}: the board is offered from EVERY step, not only the first")

ok(wi.locate("nope", "punches") is None and wi.locate("payroll_run", "nope") is None,
   "§E3 an unknown workflow or step locates to nothing — a stale link renders no bar, never a "
   "confident wrong one")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§F THE BROWSER AND THE SERVER AGREE ON THE TWO PARAMETER NAMES")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
lib = read(os.path.join(FRONTEND, "lib", "workflow-step.ts"))
ok(f"export const PARAM_WORKFLOW = '{wi.PARAM_WORKFLOW}'" in lib,
   f"§F1 the browser's workflow parameter is the server's ({wi.PARAM_WORKFLOW})")
ok(f"export const PARAM_STEP = '{wi.PARAM_STEP}'" in lib,
   f"§F2 the browser's step parameter is the server's ({wi.PARAM_STEP})")
ok('"workflow": _workflow_index.PARAM_WORKFLOW' in read(ROUTER),
   "§F3 the endpoint returns the names it used, so a rename is visible to the browser at runtime "
   "and not only to this gate")
ok("prove_workflow_step.mjs" in os.listdir(os.path.join(ROOT, "frontend")),
   "§F4 the browser's rules are proven by their own harness")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§G EVERY STEP'S SCREEN IS A PAGE THIS APP SERVES")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def page_exists(route: str) -> bool:
    """A route under the (platform) group, as the app directory lays it out."""
    rel = route.strip("/").split("?")[0]
    base = os.path.join(FRONTEND, "app", "(platform)", *rel.split("/"))
    if os.path.isfile(os.path.join(base, "page.tsx")):
        return True
    # A dynamic segment: any single [param] directory at the last level.
    parent = os.path.dirname(base)
    if os.path.isdir(parent):
        for d in os.listdir(parent):
            if d.startswith("[") and os.path.isfile(os.path.join(parent, d, "page.tsx")):
                return True
    return False


for w in cat:
    ok(page_exists(w["board"]), f"§G1 {w['key']}: its board is a real page ({w['board']})")
    bad = [s["screen"] for s in w["steps"] if not page_exists(s["screen"])]
    ok(not bad, f"§G2 {w['key']}: every step's screen is a real page — missing: {bad or 'none'}")
    ok(w["board"] not in {s["screen"] for s in w["steps"]},
       f"§G3 {w['key']}: no step sends somebody to the board they came from")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§Z CONTROLS — each planted defect must be caught by the rules above")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def locate_over(steps, board="/b"):
    """`locate`'s derivation over a planted flow, through the real functions."""
    saved = wi.WORKFLOWS
    try:
        wi.WORKFLOWS = ({"key": "z", "title": "Z", "subject": "z", "board": board,
                         "index": "Z-1", "shape": lambda: tuple(steps)},)
        return [wi.locate("z", s["key"]) for s in steps]
    finally:
        wi.WORKFLOWS = saved


from app.modules.core import guided_workflow as gw  # noqa: E402

TWO = gw.declare([gw.step("a", "A", screen="/x"), gw.step("b", "B", screen="/y")])
got = locate_over(TWO)
ok(got[0]["back"]["is_board"] and got[0]["next"]["step"] == "b",
   "§Z1 a planted two-step flow: the first step goes back to the board and on to the second")
ok(got[1]["next"]["is_board"] and got[1]["back"]["step"] == "a",
   "§Z2 …and the last step goes back to the first and on to the board")

ONE = gw.declare([gw.step("only", "Only", screen="/x")])
got1 = locate_over(ONE)
ok(got1[0]["back"]["is_board"] and got1[0]["next"]["is_board"],
   "§Z3 a ONE-step flow sends both ways to the board — it invents no sibling")

ok(wi.step_href_for("/x", "w", "s") == f"/x?{wi.PARAM_WORKFLOW}=w&{wi.PARAM_STEP}=s",
   "§Z4 a link on a screen with no parameters opens with `?`")
ok(wi.step_href_for("/x?week=1", "w", "s") == f"/x?week=1&{wi.PARAM_WORKFLOW}=w&{wi.PARAM_STEP}=s",
   "§Z5 a link APPENDS to a screen's own parameters — replacing them would open the right page "
   "showing the wrong week")

try:
    wi.step_href("schedule_week", "not_a_step")
    raised = False
except ValueError:
    raised = True
ok(raised, "§Z6 a link asked for a step that does not exist RAISES — a board writing it is a defect "
           "in the board, not something to render around")

ok(wi.step_rows("w", ())==[] and wi.step_rows("w", None) == [],
   "§Z7 no steps served for no steps — an empty flow renders no links rather than guessing")

shared = {}
for w in cat:
    for s in w["steps"]:
        shared.setdefault(s["screen"], set()).add((w["key"], s["key"]))
multi = {k: v for k, v in shared.items() if len(v) > 1}
ok(bool(multi),
   f"§Z8 a screen really is shared by more than one step ({len(multi)} of them) — which is why the "
   f"link carries the step and a path lookup would be wrong")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
