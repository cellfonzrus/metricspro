"""LOCK: a guided workflow is ITS OWN TILE, in the group its ROW declares — and nothing keeps a
second list of where workflows live (index §CORE-58, owner 2026-11-30).

WHAT WAS ASKED FOR, verbatim: *"make schduling and payroll workflos as a separate tiles under
schdueling and payroll & hr respectively"*.

THE INSTANCE. The payroll-run board — seven checks before a pay period can be run (§STOREOPS-16) —
was a card stacked INSIDE the Workforce hub's 'Schedule' master tile, beside the scheduling flow,
and its menu row sat in the Workforce group. Payroll & HR is its own group with its own hub and had
no workflow tile at all, so the one guided flow somebody opens to RUN A PAY PERIOD was two clicks
deep inside a tile about building next week's shifts.

THE CLASS, which is what this file locks. "Which group does a workflow belong to" was answered
TWICE: once by the row's position in `rbac.NAV`, and once by whichever hand-woven hub page's
`GROUPS` literal happened to list it. Two answers to one question is the duplicate defect CLAUDE.md
forbids, and the proof that it is a class is that this instance was BOTH answers disagreeing with
the subject matter at once. So:

  · THE ONE HOME is the NAV row itself — it already carried the board, the label, the icon, the
    module and the scopes, and now carries `workflow` (the `core/workflow_index` key), `tile` (the
    master tile the workflow IS, the field §38 already defined for exactly this question) and
    `blurb` (the line that tile shows).
  · BOTH HUBS DEREFERENCE IT through `tile-hubs.workflowTileGroups(hub)`, which reads the rows of
    the NAV group that carries the hub page. Neither hub page may type a board path again.
  · THE INDEX STAYS THE AUTHORITY ON WHAT THE WORKFLOWS ARE (`core/workflow_index.WORKFLOWS`,
    §CORE-54). This lock derives the expected set from it, so a FOURTH workflow is red the day it
    ships until somebody says which group it belongs to — and a row naming a workflow the index has
    never heard of is red too.

WHAT FAILS THE BUILD
  §A  the declaration: a workflow with no row, two rows, a row whose href is not its board, or a
      row missing `tile` / `blurb` / `tileOnly`; a row naming an unindexed workflow.
  §B  the placement, asserted by EQUALITY against a module-level declaration (never a `>= N`
      bound — `harness_subject_set_lock` §B1's rule): the payroll run under 'Payroll & HR', the
      other two under 'Workforce', each hub carrying exactly its own group's workflows.
  §C  the wiring: either hub page not calling the one home, typing a board path or a workflow key
      itself, or rendering an un-gated literal.
  §D  the one home's own shape: the helper reads NAV and the row's fields, resolves the group from
      the hub path rather than a second mapping, and emits a tile holding exactly one item.
  §E  what must NOT have moved with the tile: module, scopes and `tileOnly` byte-identical, so no
      role is re-seeded and no permission surface changed.
  §F  negative controls — each check goes RED on the pre-fix source patched back in.

PURE / DB-FREE: imports the pure index, reads the frontend as text. Stdlib only.
Run:  python3 backend/harness_workflow_tiles.py
"""
from __future__ import annotations

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FRONTEND = os.path.join(ROOT, "frontend", "src")

sys.path.insert(0, HERE)

from app.modules.core import workflow_index as wi  # noqa: E402

RBAC = os.path.join(FRONTEND, "lib", "rbac.ts")
TILE_HUBS = os.path.join(FRONTEND, "lib", "tile-hubs.ts")
HUB_PAGES = {
    "/storeops": os.path.join(FRONTEND, "app", "(platform)", "storeops", "page.tsx"),
    "/payroll": os.path.join(FRONTEND, "app", "(platform)", "payroll", "page.tsx"),
}

# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE EXPECTED SETS, DECLARED HERE AND ASSERTED BY EQUALITY. Not a size bound: a lock that checks
# `len(derived) >= 3` passes over a missing member, which is the defect harness_subject_set_lock §B1
# was written to end. A fourth workflow turns §A1/§B1 red until it is named here WITH its group.
# ══════════════════════════════════════════════════════════════════════════════════════════════════
#: workflow key → everything this lock declares about WHERE its row lives and what must not have
#: moved with it. One dict rather than four parallel ones, so a fourth workflow cannot be half
#: declared — which is how a lock comes to assert three of a row's four facts.
#:
#: `module` and `scopes` are the row's EXISTING permission surface, asserted by equality so the tile
#: placement cannot re-seed a role (§E). They differ per group on purpose: a workflow row inherits
#: the module and the scope tier of the group it sits in, and asserting one literal across all of
#: them would force the fourth flow to claim a module it has nothing to do with.
EXPECTED_ROW = {
    "employee_setup": {"group": "Workforce", "tile": "Employee Setup Workflow",
                       "module": "storeops", "scopes": ["all", "market"]},
    "schedule_week": {"group": "Workforce", "tile": "Scheduling Workflow",
                      "module": "storeops", "scopes": ["all", "market"]},
    "payroll_run": {"group": "Payroll & HR", "tile": "Payroll Run Workflow",
                    "module": "storeops", "scopes": ["all", "market"]},
    # §COMMCALC-07.8, 2026-12-03 — getting a report emailed in and measured. It sits in Integrations
    # & Imports, whose tiles are served by the GENERIC `/hub/…` door rather than a hand-woven hub
    # page: that door reads the same `tile` field (§D9), so the row is the one home either way and
    # no second hub page had to be written for it.
    "email_feed_setup": {"group": "Integrations & Imports", "tile": "Emailed Report Workflow",
                         "module": "commissions", "scopes": ["all"]},
}
EXPECTED_GROUP = {k: v["group"] for k, v in EXPECTED_ROW.items()}
#: workflow key → the master tile it IS (never one it sits inside).
EXPECTED_TILE = {k: v["tile"] for k, v in EXPECTED_ROW.items()}
#: NAV group → the HAND-WOVEN hub page that renders its workflow tiles. A group absent from here is
#: served by the generic `/hub/<slug>` door, which is declared below — stated rather than left
#: implicit, because "this group has no hub" and "this group's hub is the generic one" are different
#: facts and only one of them is a defect.
GROUP_HUB = {"Workforce": "/storeops", "Payroll & HR": "/payroll"}
#: NAV groups whose workflow tiles come from the generic hub door (`subsFromItemTiles`).
GENERIC_HUB_GROUPS = {"Integrations & Imports"}

PASS = 0
FAIL = 0


def ok(cond, msg, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS  %s" % msg)
    else:
        FAIL += 1
        print("  FAIL  %s%s" % (msg, "" if not detail else "   → %s" % (detail,)))


def read(path):
    return open(path, encoding="utf-8").read() if os.path.exists(path) else ""


def code(src):
    """The source with comments removed. LINE COMMENTS GO FIRST and that order is this helper's whole
    correctness: a `//` line holding a stray `/*` otherwise opens a block that swallows real code and
    every check below passes over source it never read (harness_landing_tiles_lock learnt this the
    hard way). A fact merely NAMED in prose is prose."""
    src = "\n".join(re.sub(r"//.*$", "", ln) for ln in src.splitlines())
    return re.sub(r"/\*.*?\*/", "", src, flags=re.S)


def calls(src, fn):
    return re.search(r"\b%s\s*\(" % re.escape(fn), code(src)) is not None


def parse_nav(src):
    """[(group, [row dict])] from rbac.ts's NAV literal — the same split-on-group-headers shape
    `harness_nav_reachability.parse_nav` uses (a lazy `items: [...]` match runs past a one-item
    group into the next one)."""
    block = src.split("export const NAV: NavGroup[] = [", 1)[1].split("\n]\n", 1)[0]
    out = []
    for part in re.split(r"\n  \{ group: '", block)[1:]:
        group = part.split("'", 1)[0]
        rows = []
        for line in (part.split("items: [", 1)[1] + "\n").splitlines():
            m = re.match(r"\s*\{ href: '([^']+)',(.*)\},?\s*$", line)
            if not m:
                continue
            href, tail = m.group(1), m.group(2)
            field = lambda k: (re.search(r"%s: '((?:[^'\\]|\\.)*)'" % k, tail).group(1)  # noqa: E731
                               if re.search(r"%s: '" % k, tail) else "")
            scopes = re.search(r"scopes: \[([^\]]*)\]", tail)
            rows.append({
                "href": href, "label": field("label"), "icon": field("icon"),
                "module": field("module"), "tile": field("tile"),
                "workflow": field("workflow"), "blurb": field("blurb"),
                "tileOnly": "tileOnly: true" in tail,
                "scopes": [x.strip().strip("'") for x in scopes.group(1).split(",")] if scopes else [],
            })
        out.append((group, rows))
    return out


rbac = read(RBAC)
hubs = read(TILE_HUBS)
NAV = parse_nav(rbac)
INDEXED = {w["key"]: w for w in wi.catalog()}
#: every NAV row that declares itself a guided workflow, with the group it sits in
WF_ROWS = [dict(r, group=g) for g, rows in NAV for r in rows if r["workflow"]]

# ── §A the declaration ────────────────────────────────────────────────────────────────────────────
print("\n§A  one row per workflow, carrying the whole fact")
ok(bool(rbac) and bool(hubs), "§A0 the sources are there")
ok(set(INDEXED) == set(EXPECTED_GROUP),
   "§A1 the workflow index holds exactly the workflows this lock declares a group for "
   "(a fourth flow is red until it is placed)", (sorted(INDEXED), sorted(EXPECTED_GROUP)))
ok(sorted(r["workflow"] for r in WF_ROWS) == sorted(EXPECTED_GROUP),
   "§A2 every indexed workflow has exactly ONE NAV row, and no row names an unindexed one",
   sorted(r["workflow"] for r in WF_ROWS))
_href = {r["workflow"]: r["href"] for r in WF_ROWS}
ok(_href == {k: INDEXED[k]["board"] for k in INDEXED},
   "§A3 each row opens the BOARD the index declares — never a step screen or a stale path", _href)
_tiles = {r["workflow"]: r["tile"] for r in WF_ROWS}
ok(_tiles == EXPECTED_TILE, "§A4 each row names the master tile it IS", _tiles)
ok(all(len(r["blurb"].strip()) > 40 for r in WF_ROWS),
   "§A5 each row carries the line its tile shows — a tile with no words is a dead card",
   {r["workflow"]: len(r["blurb"]) for r in WF_ROWS})
ok(len(set(EXPECTED_TILE.values())) == len(EXPECTED_TILE),
   "§A6 no two workflows share a tile title — a shared title stacks them back together")
ok(all(r["icon"] for r in WF_ROWS), "§A7 each row carries its own glyph")
# The index is the authority on WHAT a workflow is; this file adds only WHERE it lives. If the index
# ever grows a 'group' of its own, that is the second copy and this check is the one that says so.
ok("group" not in wi.WORKFLOWS[0] and "nav_group" not in wi.WORKFLOWS[0],
   "§A8 the backend index does NOT also declare a group — the row is the only home for placement",
   sorted(wi.WORKFLOWS[0]))

# ── §B the placement ─────────────────────────────────────────────────────────────────────────────
print("\n§B  the placement, by equality")
_placed = {r["workflow"]: r["group"] for r in WF_ROWS}
ok(_placed == EXPECTED_GROUP, "§B1 each workflow's row sits in the declared group", _placed)
ok(_placed.get("payroll_run") == "Payroll & HR",
   "§B2 THE REPORTED DEFECT: the payroll run is out of the Workforce group")
ok(all(g in dict(NAV) for g in EXPECTED_GROUP.values()),
   "§B3 every declared group is a real NAV group")
ok(set(GROUP_HUB) | GENERIC_HUB_GROUPS == set(EXPECTED_GROUP.values()),
   "§B4 every group that holds a workflow has a hub declared for it — a hand-woven page or the "
   "generic door, and never neither", sorted(set(GROUP_HUB) | GENERIC_HUB_GROUPS))
ok(not (set(GROUP_HUB) & GENERIC_HUB_GROUPS),
   "§B4b no group is served by BOTH doors — two hubs rendering one group's tiles is the duplicate "
   "this file exists to stop")
for _grp in sorted(GENERIC_HUB_GROUPS):
    # The generic door groups a group's items by their own `tile`, so a workflow row there becomes
    # its own master tile with no hub page typing anything. What must hold is that the group really
    # has a `/hub/…` entry: without one the tile is reachable from the menu and nowhere else.
    ok(any(str(r["href"]).startswith("/hub/") for r in dict(NAV)[_grp]),
       "§B4c %s carries a /hub/ entry, so its workflow tile has a hub to appear on" % _grp)
for _hub, _path in sorted(HUB_PAGES.items()):
    _grp = [g for g, h in GROUP_HUB.items() if h == _hub][0]
    ok([r["href"] for r in dict(NAV)[_grp] if r["href"] == _hub] == [_hub],
       "§B5 %s is carried by exactly one NAV group (%s) — the helper resolves it that way" % (_hub, _grp))

# ── §C the wiring: both hubs dereference the one home ────────────────────────────────────────────
print("\n§C  both hand-woven hubs read the rows")
for _hub, _path in sorted(HUB_PAGES.items()):
    src = read(_path)
    ok(bool(src), "§C0 %s exists" % os.path.relpath(_path, ROOT))
    ok("@/lib/tile-hubs" in src, "§C1 %s imports the one home" % _hub)
    ok("workflowTileGroups('%s')" % _hub in code(src),
       "§C2 %s ASKS it, for its own hub path" % _hub)
    boards = [b for b in (w["board"] for w in INDEXED.values()) if "'%s'" % b in code(src)]
    ok(not boards, "§C3 %s types no workflow board of its own any more" % _hub, boards)
    keys = [k for k in INDEXED if "'%s'" % k in code(src)]
    ok(not keys, "§C4 %s keeps no list of workflow keys" % _hub, keys)
    ok("const groups = gateHubGroups(GROUPS)" in code(src),
       "§C5 %s still passes the whole literal through the viewer gate, derived tiles included" % _hub)
    ok(re.search(r"<HubTiles\s+groups=\{groups\}", src) is not None,
       "§C6 %s renders the GATED value, never the raw literal" % _hub)
    ok(code(src).count("workflowTileGroups(") == 1,
       "§C7 %s asks once — a second call would be a second placement" % _hub)
# Nowhere ELSE in the frontend may a board path be typed: the rows and the generated route registry
# only. A third surface listing a workflow would be exactly the copy this lock removes.
ALLOWED = {RBAC, os.path.join(FRONTEND, "lib", "route-index.ts")}
_strays = []
for base, _dirs, files in os.walk(FRONTEND):
    for f in files:
        if not f.endswith((".ts", ".tsx")):
            continue
        fp = os.path.join(base, f)
        if fp in ALLOWED or os.path.sep + "storeops" + os.path.sep in fp.replace(FRONTEND, "", 1) \
                and os.path.basename(os.path.dirname(fp)).endswith("workflow"):
            continue            # a board's OWN page may name itself
        for w in INDEXED.values():
            if "'%s'" % w["board"] in code(read(fp)):
                _strays.append((os.path.relpath(fp, ROOT), w["board"]))
ok(not _strays, "§C8 no other frontend surface types a workflow board", _strays)

# ── §D the one home's own shape ──────────────────────────────────────────────────────────────────
print("\n§D  the helper reads the row, and nothing else")
_fn = code(hubs).split("export function workflowTileGroups", 1)[-1].split("\nexport ", 1)[0]
ok("export function workflowTileGroups" in hubs, "§D1 the one home exists")
ok("import { TENANT_NAV, navPath } from '@/lib/rbac'" in hubs,
   "§D2 it reads the REAL nav and rbac's own path home — not a copy of either")
ok("TENANT_NAV.find(" in _fn and not re.search(r"\bNAV\.find\(", _fn),
   "§D2b …and the TENANT nav, so a platform-only group is not a tenant's hub (§38.6)")
ok("it.workflow" in _fn and "it.tile" in _fn and "it.blurb" in _fn,
   "§D3 it reads the row's own fields")
ok("navPath(it.href) === path" in _fn,
   "§D4 the group is RESOLVED from the hub path — no second 'this hub is that group' mapping", _fn[:200])
ok(not re.search(r"'(Workforce|Payroll & HR)'", _fn) and not re.search(r"'/(storeops|payroll)'", _fn),
   "§D5 the helper names no group and no hub of its own", _fn[:300])
ok(not [k for k in INDEXED if "'%s'" % k in _fn], "§D6 …and no workflow key")
ok("items: [{ href: it.href" in _fn,
   "§D7 a tile holds exactly ONE item, its board — which is how HubTiles navigates directly")
ok("return []" in _fn, "§D8 a hub no group declares renders nothing rather than guessing")
ok("subsFromItemTiles" in hubs,
   "§D9 the `/hub/…` door still reads the SAME `tile` field — one fact, two readers")

# ── §E nothing moved but the placement ───────────────────────────────────────────────────────────
print("\n§E  no permission surface moved with the tile")
for r in sorted(WF_ROWS, key=lambda x: x["workflow"]):
    _want = EXPECTED_ROW[r["workflow"]]
    ok(r["module"] == _want["module"] and r["scopes"] == _want["scopes"],
       "§E1 %s keeps module %r + scopes %r — byte-identical, nothing re-seeded"
       % (r["workflow"], _want["module"], _want["scopes"]), (r["module"], r["scopes"]))
    ok(r["tileOnly"] is True,
       "§E2 %s stays tileOnly — and now has a tile of its own, so nothing is stranded" % r["workflow"])

# ── §F negative controls ─────────────────────────────────────────────────────────────────────────
print("\n§F  negative controls (the pre-fix source patched back in must go RED)")
_pre = [dict(r, group="Workforce") if r["workflow"] == "payroll_run" else r for r in WF_ROWS]
ok({r["workflow"]: r["group"] for r in _pre} != EXPECTED_GROUP,
   "§F1 putting the payroll run back in Workforce is caught")
_wf = read(HUB_PAGES["/storeops"])
ok(not calls(_wf.replace("workflowTileGroups('/storeops')", "[]"), "workflowTileGroups"),
   "§F2 a hub that stops asking the one home is caught")
_hand = code(_wf) + "\n  { href: '/storeops/payroll-workflow', icon: '!' },\n"
ok(any("'%s'" % w["board"] in _hand for w in INDEXED.values()),
   "§F3 a hand-written workflow card coming back is caught")
ok("'/storeops/payroll-workflow'" not in code("// once lived at '/storeops/payroll-workflow'"),
   "§F4 a board named only in PROSE does not count as a copy")
ok("'/storeops/payroll-workflow'" in code("const x = '/storeops/payroll-workflow'"),
   "§F5 …and one in CODE does")
_two = WF_ROWS + [dict(WF_ROWS[0])]
ok(sorted(r["workflow"] for r in _two) != sorted(EXPECTED_GROUP),
   "§F6 a second row for one workflow is caught")
_fourth = dict(EXPECTED_GROUP, late_flow="Workforce")
ok(set(INDEXED) != set(_fourth), "§F7 a workflow nobody placed (or placed twice) is caught")
_moved = [dict(r, module="storeops") for r in WF_ROWS]
ok(any(x["module"] != EXPECTED_ROW[x["workflow"]]["module"] for x in _moved),
   "§F8a re-seeding a row's module to another group's is caught")
_nofield = [dict(r, tile="") for r in WF_ROWS]
ok({r["workflow"]: r["tile"] for r in _nofield} != EXPECTED_TILE,
   "§F9 a row that stops naming its tile is caught")

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
