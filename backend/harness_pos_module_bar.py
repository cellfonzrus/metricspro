"""PROOF + LOCK — THE REGISTER IS THE POS FRONT DOOR, AND THE MODULES SIT ACROSS THE TOP (index §POS-24).

OWNER ASK 2026-12-19, verbatim: *"the pos tile on the employee dashboard should show the options of using
the register right away and all the other modules should be shown on top spread from left t right so the
employees dont have to go out of the reqguter to use the customer screen or product scrteen"*.

TWO FACTS, and neither was a POS fact.

1. **"WHICH PAGE IS THIS GROUP'S FRONT DOOR" WAS NOT A QUESTION ANYBODY COULD ASK.** It was the HUB,
   everywhere, because `tile-hubs.groupHubItem` was the only thing a tile builder could consult. That is
   right for a group you BROWSE and wrong for a group you WORK in: the person standing at a counter pressed
   POS, read a page of tiles, and pressed Register. The front door is now a property OF THE GROUP, declared
   on the row (`NavGroup.frontDoor`) and resolved in one place (`groupFrontDoorHref`). A group that declares
   none answers exactly what it answered before.

2. **EVERY POS PAGE IS `tileOnly`, SO NONE OF THEM IS IN THE SIDEBAR** — the only route from the register to
   the customer screen was out to the hub and back in. That is what `tileOnly` means and it is not specific
   to POS; POS is simply where somebody is standing at a counter with a customer waiting.

★ THE BAR REVEALS NOTHING, AND THAT IS THE PART A LOCK HAS TO HOLD. ★ Its entries are
`hub-gate.useHubGate().gateItems` over the group's OWN declared NAV items — THE one home for "may this viewer
open this page from a tile". A second predicate written in the component is precisely the defect that put
eleven pages a store rep could not open onto the Workforce dashboard (2026-10-14), so the component carries
no predicate at all: it decides what the bar LOOKS like and asks the gate what goes in it.

  §A  the declaration: optional on the type, declared by POS, one of the group's own items, hub still there,
      and an EXACT SET of the groups that declare one (never a count — §CORE-10)
  §B  one home, dereferenced: the resolver is defined once, the tile builder reads it and no longer reads
      `groupHubItem`, and its caller hands over the GROUP rather than the group's items
  §C  the bar asks the gate: `useHubGate` dereferenced, no predicate retyped, no hand-written page list
  §D  ★ NO LOCKOUT ★: the resolver falls back to the hub, the bar renders nothing rather than an empty
      strip, and it is mounted ONCE — in the layout that runs for every /pos/* route and nothing else
  §E  negative controls — each lock goes RED on a planted defect

Stdlib only, DB-free: `python3 backend/harness_pos_module_bar.py`.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))

FAILS, N = [], [0]


def check(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAILS.append(name)
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  → {detail}"))


def read(rel):
    return open(os.path.join(ROOT, rel), encoding="utf-8").read()


def strip_comments(src):
    """Line comments FIRST, then block comments — never the other way round.

    Prose inside a `//` line can hold `/*`, and stripping blocks first swallows everything to the next
    `*/`, which makes an absence check pass vacuously over code it never read (the 2026-11-29 lesson).
    """
    out = re.sub(r"(?m)^[ \t]*//.*$", "", src)
    out = re.sub(r"(?<![:\w])//[^\n]*", "", out)
    return re.sub(r"/\*.*?\*/", "", out, flags=re.S)


RBAC = "frontend/src/lib/rbac.ts"
HUBS = "frontend/src/lib/tile-hubs.ts"
LANDING = "frontend/src/lib/landing-tiles.ts"
VIEWER = "frontend/src/lib/viewer-modules.tsx"
BAR = "frontend/src/components/pos/PosModuleBar.tsx"
LAYOUT = "frontend/src/app/(platform)/pos/layout.tsx"
GATE = "frontend/src/lib/hub-gate.ts"

POS_GROUP = "Point of Sale"
REGISTER = "/pos/sales"
POS_HUB = "/hub/point-of-sale"

rbac = read(RBAC)
hubs = read(HUBS)
landing = read(LANDING)
bar = read(BAR)
layout = read(LAYOUT)


def nav_groups(src):
    """[(group_name, header_text, [hrefs])] from rbac.ts's NAV literal.

    `header_text` is the group object's own text up to `items: [` — where a group-level declaration such
    as `frontDoor` lives. Brace-counted rather than regex-sliced so a nested object cannot end a group
    early.
    """
    out = []
    for m in re.finditer(r"\{\s*group:\s*'([^']+)'", strip_comments(src)):
        body = strip_comments(src)[m.start():]
        items_at = body.find("items: [")
        if items_at < 0:
            continue
        header = body[:items_at]
        depth, end = 0, None
        for i, ch in enumerate(body[items_at + len("items: ["):], start=items_at + len("items: [")):
            if ch == "[":
                depth += 1
            elif ch == "]":
                if depth == 0:
                    end = i
                    break
                depth -= 1
        items_src = body[items_at:end] if end else ""
        out.append((m.group(1), header, re.findall(r"href:\s*'([^']+)'", items_src)))
    return out


GROUPS = nav_groups(rbac)
BY_NAME = {g: (h, items) for g, h, items in GROUPS}

# ── §A the declaration ──────────────────────────────────────────────────────────────────────────────────
print("§A the front door is declared, not inferred")
check("A1 NavGroup declares an optional frontDoor",
      re.search(r"export type NavGroup = \{[^}]*frontDoor\?: string", strip_comments(rbac)) is not None)
check("A2 the Point of Sale group declares the register as its front door",
      POS_GROUP in BY_NAME and re.search(r"frontDoor:\s*'/pos/sales'", BY_NAME[POS_GROUP][0]) is not None,
      BY_NAME.get(POS_GROUP, ("", []))[0][-160:])
check("A3 the declared front door is one of the group's OWN items",
      REGISTER in BY_NAME.get(POS_GROUP, ("", []))[1])
# ★ NO LOCKOUT ★ — the hub stays declared so a viewer who cannot open the register keeps a door.
check("A4 the group still declares its hub dashboard", POS_HUB in BY_NAME.get(POS_GROUP, ("", []))[1])
# An exact SET, never `len(...) >= 1`: a group that starts declaring one must be reviewed, and a group
# that STOPS declaring one must go red rather than read as "nothing to see".
DECLARING = sorted(g for g, h, _ in GROUPS if re.search(r"frontDoor:\s*'", h))
check("A5 exactly the Point of Sale group declares a front door", DECLARING == [POS_GROUP], DECLARING)
# ORDER IS PART OF THE ASK ("spread from left t right"). The bar lifts the declared front door to
# the front rather than reordering NAV, whose order the sidebar and the hub also read.
check("A6 the bar puts the group's front door first, through the shared orderer",
      "frontDoorFirst(gateItems(group.items), group.frontDoor)" in strip_comments(bar))

# ── §B one home, dereferenced ───────────────────────────────────────────────────────────────────────────
print("§B the resolver has one home and the tile builder reads it")
defs = [f for f in (HUBS, LANDING, VIEWER, BAR, LAYOUT, RBAC, GATE)
        if re.search(r"(export )?function groupFrontDoorHref", strip_comments(read(f)))]
check("B1 groupFrontDoorHref is defined exactly once, in tile-hubs.ts", defs == [HUBS], defs)
check("B2 the tile builder dereferences it", "groupFrontDoorHref(" in strip_comments(landing))
# The point of the change: moduleDoor must no longer be able to answer "the hub" by itself.
check("B3 the tile builder no longer reads groupHubItem directly",
      "groupHubItem" not in strip_comments(landing))
check("B4 moduleDoor takes the GROUP, not the group's items",
      re.search(r"moduleDoor\(\s*\n?\s*group:", strip_comments(landing)) is not None)
_ordr = [f for f in (HUBS, LANDING, VIEWER, BAR, LAYOUT, RBAC, GATE)
         if re.search(r"(export )?function frontDoorFirst", strip_comments(read(f)))]
check("B5 frontDoorFirst is defined exactly once, in tile-hubs.ts", _ordr == [HUBS], _ordr)
check("B6 its caller hands over the group",
      re.search(r"moduleDoor\(NAV\.find\([^)]*\),\s*canOpen\)", strip_comments(read(VIEWER))) is not None)

# ── §C the bar asks the gate and writes no predicate of its own ─────────────────────────────────────────
print("§C the bar reveals nothing — it asks the one gate")
barx = strip_comments(bar)
check("C1 the bar dereferences useHubGate", "useHubGate()" in barx)
RETYPED = ("canSeeItem", "canAccessPath", "verticalOK", "carrierOKActive", "navOffered",
           "permissions", "rbacEnabled", "isSuperAdmin")
leaked = [w for w in RETYPED if w in barx]
check("C2 no gate predicate is retyped in the bar", not leaked, leaked)
# A hand-written list is the other way the same defect arrives: the bar must read NAV.
check("C3 the bar reads the group off NAV", "NAV.find(g => g.group === POS_GROUP)" in barx)
hand = [h for h in re.findall(r"'(/pos/[^']*)'", barx)]
check("C4 the bar hard-codes no POS page href", not hand, hand)

# ── §D no lockout, and mounted once ─────────────────────────────────────────────────────────────────────
print("§D ★ NO LOCKOUT ★ and one mount point")
check("D1 the bar renders nothing when the gate admits nothing",
      re.search(r"if \(!items\.length\) return null", barx) is not None)
check("D2 the resolver falls back to the group's hub",
      re.search(r"const hub = groupHubItem\(items\)", strip_comments(hubs)) is not None
      and "visible.has(hubPath)" in strip_comments(hubs))
check("D3 a front door the group does not declare as its own item cannot win",
      "items.some(it => pathOf(it.href) === declared)" in strip_comments(hubs))
check("D4 the bar is mounted in the POS layout", "<PosModuleBar />" in layout)
mounts = []
for base, _dirs, files in os.walk(os.path.join(ROOT, "frontend/src")):
    for f in files:
        if f.endswith((".ts", ".tsx")):
            rel = os.path.relpath(os.path.join(base, f), ROOT)
            if rel != BAR and "<PosModuleBar" in strip_comments(read(rel)):
                mounts.append(rel)
check("D5 it is mounted in exactly one place", mounts == [LAYOUT], mounts)
check("D6 the mount is not on the setup wizard", "{!onWizard && <PosModuleBar />}" in layout)

# ── §E negative controls ────────────────────────────────────────────────────────────────────────────────
print("§E negative controls")
check("E1 the group parser can see a frontDoor declaration",
      bool(nav_groups("{ group: 'X', module: 'x', frontDoor: '/a', items: [ { href: '/a' } ] }")[0][1]
           .count("frontDoor")))
_fake = nav_groups("{ group: 'X', module: 'x', items: [ { href: '/a' } ] }")
check("E2 …and reports none when a group declares none", "frontDoor" not in _fake[0][1])
check("E3 the item sweep really reads the group's items", _fake[0][2] == ["/a"], _fake)
check("E4 the retyped-predicate sweep can go red",
      "canAccessPath" in strip_comments("const x = canAccessPath(p, '/a')"))
check("E5 the hard-coded-href sweep can go red",
      re.findall(r"'(/pos/[^']*)'", strip_comments("const x = '/pos/customers'")) == ["/pos/customers"])
check("E6 strip_comments takes line comments before blocks",
      "KEEP" in strip_comments("// a /* comment\nconst KEEP = 1\n")
      and "GONE" not in strip_comments("/* x\nGONE\n*/\n"))
check("E7 a nested object cannot end a group's item list early",
      nav_groups("{ group: 'X', module: 'x', items: [ { href: '/a', scopes: ['all'] },"
                 " { href: '/b' } ] }")[0][2] == ["/a", "/b"])

print(f"\n{N[0] - len(FAILS)}/{N[0]} passed")
if FAILS:
    print("FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
