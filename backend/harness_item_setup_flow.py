"""BUILD GATE — a new item leads into its setup, and that cannot quietly un-wire (§CORE-99).

WHAT WAS ASKED FOR (owner 2026-12-17, verbatim)
───────────────────────────────────────────────
*"all new addtions should have a work flow assigned to … assign an agen to check all modules for
adding new items, where ever we have any new item to be introduced the next logical step should be
wired into it and a flow chart shown to tell the user what steps are required to complete the set up
of that feature or kpi or import or employee or store etc"*

THE REASON THIS FILE EXISTS. The house rule is that a design fix ships with a check that FAILS THE
BUILD when a caller stops dereferencing the shared fact. Here the shared fact is the registry, and
the way it un-wires is quiet: a page drops the panel while still adding the thing, and nothing
anywhere goes red. That has happened three times in this codebase to three other registries
(index §19.18), so it is not a hypothetical.

WHAT IT FAILS ON
  §A  the registry is not self-consistent: a probe names an unregistered relation, a kind with no
      row asks its own row for a field, or a step says nothing about what is missing.
  §B  a kind whose setup a guided flow already walks declares its own steps as well — two answers to
      "what are the steps", which is the sibling derivation the index rules forbid.
  §C  a screen the registry says ADDS a kind does not render the panel. This is the un-wire check.
  §D  the panel is not the one panel: a page renders its own after-add step list instead of the
      shared component, or the component stops reading the one registry through the endpoint.
  §E  the status vocabulary is re-spelled in the browser instead of being read from the server —
      §CORE-51 owns those five words and a second copy of them is what §L of its own lock forbids.
  §F  a step's screen is not a page this app serves, so the chart offers a 404.
  §G  a tenant's or carrier's word reached the copy a person reads (RULE TWO).
  §Z  the controls, each planted defect caught — without which this sweep could pass vacuously.

DB-FREE and import-light: the pure registry is imported, everything else is read as source.
Run:  python3 backend/harness_item_setup_flow.py
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FRONTEND = os.path.join(ROOT, "frontend", "src")

sys.path.insert(0, HERE)

from app.modules.core import guided_workflow as gw      # noqa: E402
from app.modules.core import item_setup_flow as isf     # noqa: E402
from app.modules.core import workflow_index as wi       # noqa: E402

PASS = 0
FAIL = 0

#: The component every add-point must render, and the module that must answer it.
PANEL = "SetupNextSteps"
PANEL_FILE = os.path.join(FRONTEND, "components", "SetupNextSteps.tsx")
LIB_FILE = os.path.join(FRONTEND, "lib", "item-setup-flow.ts")
ENDPOINT = "/core/item-setup"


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
        return ""


def code(src: str) -> str:
    """Source with comments dropped — a header may DESCRIBE what it must not do.

    LINE comments first, then block comments: prose like `/commcalc/* page` inside a `//` line
    otherwise opens a block that swallows the rest of the file and makes every check pass vacuously
    (the comment-strip-order trap, caught here on 2026-12-14).
    """
    out = []
    for line in src.splitlines():
        s = line.split("//", 1)[0]
        s = s.split("#", 1)[0]
        out.append(s)
    text = "\n".join(out)
    while "/*" in text and "*/" in text[text.index("/*"):]:
        a = text.index("/*")
        b = text.index("*/", a) + 2
        text = text[:a] + " " + text[b:]
    return text


def page_file(route: str) -> str:
    """The page file a route under the (platform) or (operator) group resolves to, or ''."""
    rel = route.strip("/").split("?")[0]
    for group in ("(platform)", "(operator)"):
        base = os.path.join(FRONTEND, "app", group, *rel.split("/"))
        f = os.path.join(base, "page.tsx")
        if os.path.isfile(f):
            return f
    return ""


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§A THE REGISTRY IS SELF-CONSISTENT")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ok(len(isf.kinds()) >= 4, f"§A1 the registry names {len(isf.kinds())} kinds")
for want in ("store", "employee", "email_import", "kpi_metric"):
    ok(want in isf.kinds(), f"§A2 the owner's own example '{want}' is registered")

for key in isf.kinds():
    k = isf.kind(key)
    steps = isf.steps_of(key)
    ok(bool(steps), f"§A3 {key} declares at least one step")
    ok(bool(k["title"].strip()) and bool(k["subject"].strip()),
       f"§A4 {key} says what it is and what one of it is about")
    ok(bool(k.get("added_at")), f"§A5 {key} says which screens add it")
    for s in steps:
        p = s.get("probe")
        ok(p is None or p["type"] in isf.PROBE_TYPES,
           f"§A6 {key}/{s['key']} uses a known probe shape")
        if p and p["type"] == isf.RELATED:
            ok((p["schema"], p["table"]) in isf.PROBE_RELATIONS,
               f"§A7 {key}/{s['key']} reads a whitelisted relation")
        if p and p["type"] == isf.OWN_FIELD:
            ok(bool(k.get("table")),
               f"§A8 {key}/{s['key']} asks a row this kind actually has")
        ok(bool(s["missing"].strip()),
           f"§A9 {key}/{s['key']} says WHAT is missing, never a bare status")

for key in isf.kinds():
    for rel in isf.relations(key):
        ok(rel in isf.PROBE_RELATIONS, f"§A10 {key} would read {rel[0]}.{rel[1]}, which is declared")

# A kind with no row may not declare a field on it — proved from the registry, not from a list here.
ok(isf.own_row_spec("market") is None,
   "§A11 a kind that is a value rather than a row has no own-row read")

# The flattened module-level constant the reader loops over may never drift from the declarations it
# is derived from: a stale copy would silently stop counting a step, which renders as "open forever".
_flat = {}
for _c in isf.COUNT_SPECS:
    _flat.setdefault(_c["kind"], []).append({k: v for k, v in _c.items() if k != "kind"})
ok(all(list(isf.count_specs(k)) == _flat.get(k, []) for k in isf.kinds()),
   "§A12 COUNT_SPECS is exactly what the declarations say, kind by kind")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§B A FLOW-BACKED KIND HOLDS NO SECOND COPY OF THE STEPS")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
flow_backed = [k for k in isf.kinds() if isf.kind(k).get("workflow")]
ok(bool(flow_backed), "§B1 at least one kind hands over to a guided flow rather than redeclaring it")
for key in flow_backed:
    k = isf.kind(key)
    ok(not k.get("steps"), f"§B2 {key} names a workflow and declares no steps of its own")
    flow = wi.workflow(k["workflow"])
    ok(bool(flow), f"§B3 {key} names a workflow the index has")
    if flow:
        ok([s["key"] for s in isf.steps_of(key)] == [s["key"] for s in flow["steps"]],
           f"§B4 {key}'s steps ARE the flow's, read and not copied")
        ok(k["workflow"] in isf.board_href(key, "X") or isf.board_href(key, "X").startswith(flow["board"]),
           f"§B5 {key} opens its own board")
        ok("X" in isf.board_href(key, "X"),
           f"§B6 {key}'s board opens ON the item just created, not on a chooser")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§C EVERY SCREEN THAT ADDS A KIND RENDERS THE PANEL — the un-wire check")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# Derived from the registry, not from a list kept by hand: a kind registered next month names its own
# screens and they are checked the day it ships.
screens = sorted({s for k in isf.kinds() for s in (isf.kind(k).get("added_at") or ())})
ok(bool(screens), "§C1 the registry names the screens that add things")
for route in screens:
    f = page_file(route)
    ok(bool(f), f"§C2 {route} is a page this app serves")
    if not f:
        continue
    src = code(read(f))
    ok(PANEL in src, f"§C3 {route} renders {PANEL} — it adds something and must say what is left")
    ok(f"kind=" in src or "kind={" in src,
       f"§C4 {route} tells the panel WHICH kind it added")

# ── §C5 PER KIND, NOT PER SCREEN — the gap that let a whole kind go un-wired in silence ───────────
#
# §C3 and §C4 above ask whether the SCREEN renders the panel and names a kind. A screen that adds
# TWO kinds satisfies both of those with ONE of them, and that is not a hypothetical: on 2027-01-02
# `/commcalc/email-imports` rendered the panel for the portal login it adds and nothing at all for
# the MAILBOX it also adds, while every check in this section was green. Somebody added a mailbox,
# read "✅ Saved." and had to ask what to do next — the exact dead end this whole package abolishes,
# on the screen that proves it is wired.
#
# So the question is asked once per (kind, screen): does that page name THIS kind's key. A page that
# chooses the kind at runtime (`kind={added.kind}`) cannot be read literally and is accepted on the
# dynamic spelling — which is why the allowance below exists rather than a blanket exemption.
#
# THE ALLOWANCE IS EXPLICIT, SHRINK-ONLY AND CHECKED FOR STALENESS. A kind listed here is registered
# and NOT triggered from the named screen; it is debt stated out loud, not a check turned off. Taking
# one out is the fix. Adding one needs this comment read first.
C5_ALLOWED = {
    # A market is not added by a button: it is TYPED into a store's form, so there is no moment the
    # page could call an add-point with a market id. Closing it is a change to the market field
    # itself, and it has been open since §CORE-99 shipped (2026-12-17) — named, not hidden.
    ("market", "/storeops/setup/stores"),
}
_c5_unused = set(C5_ALLOWED)
for key in isf.kinds():
    for route in (isf.kind(key).get("added_at") or ()):
        f = page_file(route)
        if not f:
            continue            # §C2 already failed for this route
        src = code(read(f))
        literal = f'kind="{key}"' in src or f"kind='{key}'" in src
        dynamic = "kind={" in src and f'kind="' not in src.replace(f'kind="{key}"', "")
        # `dynamic` is deliberately narrow: a page that names SOME kinds literally and also has a
        # dynamic one does not get to cover an unnamed kind with the dynamic spelling.
        wired = literal or dynamic
        if not wired and (key, route) in C5_ALLOWED:
            _c5_unused.discard((key, route))
            print(f"  ALLOWED  §C5 {key} is registered but not triggered from {route} (stated debt)")
            continue
        ok(wired, f"§C5 {route} names kind '{key}' — the kind it adds there, not just some kind")
ok(not _c5_unused,
   f"§C5z every allowance is still needed — stale: {sorted(_c5_unused)}")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§D THE PANEL IS THE ONE PANEL, AND IT ASKS THE ONE REGISTRY")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
panel = read(PANEL_FILE)
ok(bool(panel), f"§D1 {PANEL} exists")
pc = code(panel)
ok(ENDPOINT in pc, f"§D2 the panel reads {ENDPOINT} — the registry's own answer, never a local list")
ok("item-setup-flow" in pc, "§D3 the panel renders through the pure layout module")
for fn in ("chart(", "summary(", "worthShowing("):
    ok(fn in pc, f"§D4 the panel dereferences {fn[:-1]} rather than deciding it inline")
# No page may grow its own after-add step list: the panel is the only thing allowed to say it.
offenders = []
for dirpath, _dirs, files in os.walk(os.path.join(FRONTEND, "app")):
    for name in files:
        if not name.endswith(".tsx"):
            continue
        path = os.path.join(dirpath, name)
        src = code(read(path))
        if ENDPOINT in src and PANEL not in src:
            offenders.append(os.path.relpath(path, FRONTEND))
ok(not offenders,
   f"§D5 no page asks {ENDPOINT} behind the panel's back ({len(offenders)} would: {offenders[:3]})")
consumers = []
for dirpath, _dirs, files in os.walk(os.path.join(FRONTEND, "app")):
    for name in files:
        if name.endswith(".tsx") and PANEL in code(read(os.path.join(dirpath, name))):
            consumers.append(os.path.relpath(os.path.join(dirpath, name), FRONTEND))
ok(len(consumers) >= len(screens),
   f"§D6 {len(consumers)} screens render the panel, for {len(screens)} registered add-points")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§E THE FIVE STATUS WORDS ARE THE HOUSE'S, NOT A SECOND COPY")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
lib = read(LIB_FILE)
ok(bool(lib), "§E1 the pure layout module exists")
lc = code(lib)
# The browser may NAME the statuses in a type (it has to, to render them) but must never decide them:
# no label map, no "is it done" rule of its own.
ok("LABELS" not in lc and "label:" not in lc.replace("label: string", ""),
   "§E2 the browser does not keep its own label for a status — the server sends the label")
for word in gw.STATUSES:
    ok(word in lc, f"§E3 the browser can render the house status '{word}'")
ok("isSettled" in lc, "§E4 'settled either way' is expressed once in the browser")
# And the registry itself must not invent a sixth status.
produced = set()
for key in isf.kinds():
    for r in isf.plan(key, item_id="x", item={}, counts={})["steps"]:
        produced.add(r["status"])
ok(produced <= set(gw.STATUSES),
   f"§E5 the registry produces only house statuses ({sorted(produced)})")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§F EVERY STEP'S SCREEN IS A PAGE THIS APP SERVES")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
for key in isf.kinds():
    for s in isf.steps_of(key):
        screen = (s["screen"] or "").strip()
        ok(bool(screen), f"§F1 {key}/{s['key']} names a screen to close it on")
        if screen:
            ok(bool(page_file(screen)),
               f"§F2 {key}/{s['key']} -> {screen} is a real page, not a 404")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§G RULE TWO — no tenant, carrier or product word in anything a person reads")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
FORBIDDEN = ("boost", "luxelink", "vzone", "cellfonz", "verizon", "metro", "cricket", "epay",
             "vidapay", "assurant", "b2bsoft")
blob = []
for key in isf.kinds():
    k = isf.kind(key)
    blob += [k["title"], k["subject"]]
    for s in isf.steps_of(key):
        blob += [s["title"], s["why"], s["missing"]]
copy_text = " ".join(blob).lower()
for word in FORBIDDEN:
    ok(word not in copy_text, f"§G1 no '{word}' in the copy a person reads")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§Z THE CONTROLS — each planted defect is caught, so this sweep cannot pass vacuously")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
try:
    isf._probe(isf.RELATED, schema="public", table="not_a_table", link="x")
    caught = False
except ValueError:
    caught = True
ok(caught, "§Z1 a probe naming an unregistered relation is refused at declaration time")

try:
    isf._probe("sideways", field="x")
    caught = False
except ValueError:
    caught = True
ok(caught, "§Z2 an invented probe shape is refused")

ok(isf.plan("not_a_kind", item_id="x") is None and isf.kind("not_a_kind") is None,
   "§Z3 an unknown kind paints nothing rather than an empty chart that reads as 'all set up'")

unprobed = [(k, s["key"]) for k in isf.kinds() for s in isf.steps_of(k) if not s.get("probe")]
ok(bool(unprobed), "§Z4 at least one step is honestly UNPROBED — the shape this gate exists to keep")
for k, step in unprobed[:3]:
    rows = {r["key"]: r for r in isf.plan(k, item_id="x", item={}, counts={})["steps"]}
    ok(rows[step]["status"] != gw.DONE,
       f"§Z5 the unprobed step {k}/{step} is never reported as done")

a_count_that_failed = isf.plan("carrier", item_id="c", item={"id": "c"},
                               counts={c["step"]: None for c in isf.count_specs("carrier")})
ok(all(r["status"] != gw.DONE for r in a_count_that_failed["steps"]),
   "§Z6 a read that could not be taken leaves every step open — 'could not tell' is not 'nothing "
   "needed'")

ok(isf.link_value_for("store", isf.count_specs("store")[0], item={"store_code": ""},
                      item_id="S1") == "",
   "§Z7 a link value that cannot be known is empty, so no count is taken on an empty filter")

ok(code("// a line mentioning /* here */ must not open a block\nREAL_TOKEN").find("REAL_TOKEN") >= 0,
   "§Z8 the comment stripper drops line comments BEFORE blocks, so prose cannot swallow the file")

# ── The controls for what this change added. Each one is the exact defect it was written for. ────
_MB = "email_mailbox"


def _mb(**over):
    """One mailbox row in the shape the data API hands back, overridden per control."""
    row = {"account": "a", "label": "A mailbox", "imap_host": "imap.example.net",
           "enabled": True, "last_run_at": "2027-01-02T12:00:00+00:00",
           "patterns": [{"pattern": "*Report*", "upload_type": "daily_sales"}]}
    row.update(over)
    return row


def _status(row, step):
    p = isf.plan(_MB, item_id="a", item=row)
    return next(r["status"] for r in p["steps"] if r["key"] == step)


ok(isf.plan(_MB, item_id="a", item=_mb())["complete"],
   "§Z9 a mailbox with a server, a complete rule, switched on and run once reads as finished")
ok(_status(_mb(enabled=False), "enabled") not in gw.SETTLED_STATUSES,
   "§Z10 a switch that is OFF is not a step that is DONE — str(False) is truthy and was read as set")
ok(_status(_mb(enabled=True), "enabled") in gw.SETTLED_STATUSES,
   "§Z10a and a switch that is ON still reads as done, so the fix did not invert it")
ok(_status(_mb(patterns=[]), "rules") not in gw.SETTLED_STATUSES,
   "§Z11 an EMPTY list of rules is not done — a jsonb [] is a value, and 'carries something' said yes")
ok(_status(_mb(patterns="[]"), "rules") not in gw.SETTLED_STATUSES,
   "§Z11a an empty list that arrived as JSON TEXT is not done either")
ok(_status(_mb(patterns=[{"pattern": "", "upload_type": "x"}]), "rules") not in gw.SETTLED_STATUSES,
   "§Z12 a rule naming a report but NO FILE is not a rule — measured on a live mailbox 2027-01-02")
ok(_status(_mb(patterns=[{"pattern": "*X*"}]), "rules") not in gw.SETTLED_STATUSES,
   "§Z12a a rule naming a file but no report is not a rule either")
ok(_status(_mb(patterns=[{"pattern": "*X*", "upload_type": "x"}, {"pattern": ""}]), "rules")
   in gw.SETTLED_STATUSES,
   "§Z12b one complete rule beside a half-written one still satisfies the minimum")
ok(_status(_mb(patterns=["*X*"]), "rules") not in gw.SETTLED_STATUSES,
   "§Z13 a list of bare strings is not a list of rules, and answers 'not done' rather than raising")
# No secret may be reachable through this kind: the password column is named by no step, so it is
# not in the field list the caller reads. A probe added over it would show up here.
_mb_fields = isf.own_row_spec(_MB)["fields"]
ok(not any("password" in f for f in _mb_fields),
   f"§Z14 no password column is read for a mailbox — fields are {list(_mb_fields)}")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
