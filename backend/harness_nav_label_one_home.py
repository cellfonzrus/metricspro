"""PROOF + LOCK — A PAGE'S NAME HAS ONE HOME, AND NO TWO ROWS OF A GROUP ANSWER TO IT (index §CORE-82).

OWNER DIRECTIVE 2026-12-14, verbatim: *"Change the name store takeover module to finance as that is mis
represented"*.

TWO FACTS WERE WRONG, and only one of them was the name.

1. **THE NAME WAS TYPED TWICE.** `rbac.NAV` is the one home for what a page is called — every browser tab
   title has been derived from it since 2026-09-27 (`navLabelForPath`, "a second list of route titles would
   be the duplicate this file's own invariant forbids"). The Store Takeover page's own `<h1>` held a SECOND
   spelling of the same words, so renaming the registry row would have renamed the menu row, the tile, the
   ⌘K entry, the Reports directory and the browser tab, and left the OLD name on the page itself. A name
   that is typed twice drifts the first time somebody renames it — which is exactly the occasion on which
   nobody is looking at the second copy.

2. **THE ASKED-FOR NAME WOULD HAVE COLLIDED.** The report is not a module: it is one row of the group
   already called **Finance**, which already holds a row called **Finance Dashboard**. The bare word
   "Finance" would have made the menu, the search list and the Reports directory answer one name with two
   destinations. Nothing in the suite asked whether a group's rows are distinguishable, so nothing would
   have gone red.

THE CLASS, not the instance: this locks "a renameable name is dereferenced, never re-spelled" and "a
group's rows are told apart by their names" for EVERY row of the registry, not for the renamed one.

  §A  the registry parses, and the renamed row kept its href, module and scopes (a label is not a grant)
  §B  THE INVARIANT: no two rows of one group carry the same label
  §C  the one home exists and is dereferenced: `navEntryForPath` walks NAV once, `navLabelForPath` is its
      label, and the renamed page's heading reads it rather than spelling it
  §D  the old name survives as a SEARCH ALIAS and nowhere in page copy — a rename must not make the page
      unfindable for anyone who still searches yesterday's name
  §E  negative controls — each lock goes RED on a planted defect

Stdlib only, DB-free: `python3 backend/harness_nav_label_one_home.py`.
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


RBAC = "frontend/src/lib/rbac.ts"
ROUTE_INDEX = "frontend/src/lib/route-index.ts"
PAGE = "frontend/src/app/(platform)/commcalc/store-takeover/page.tsx"

TAKEOVER_HREF = "/commcalc/store-takeover"
NEW_LABEL = "Store Financial Evaluation"
OLD_LABEL = "Store Takeover Evaluation"

rbac = read(RBAC)


def strip_comments(src):
    """Line comments FIRST, then block comments — never the other way round.

    Prose inside a `//` line can contain `/*`, and stripping blocks first swallows everything to the next
    `*/`, which makes an absence check pass vacuously over code it never read (the 2026-11-29 lesson).
    """
    out = re.sub(r"(?m)^[ \t]*//.*$", "", src)
    out = re.sub(r"(?<![:\w])//[^\n]*", "", out)
    return re.sub(r"/\*.*?\*/", "", out, flags=re.S)


def parse_nav(src):
    """[(group, [{'href','label','module','scopes','tileOnly'}])] from rbac.ts's NAV literal.

    Split on the group headers: a lazy match of each group's `items: [...]` stops at the first `]` a
    `scopes` array closes, which silently reads a fraction of the rows (harness_nav_reachability's
    §A note).
    """
    body = src[src.index("export const NAV: NavGroup[] = ["):]
    body = body[:body.index("\nexport ", 1)]
    groups, parts = [], re.split(r"\{\s*group:\s*'([^']+)'", body)
    for i in range(1, len(parts), 2):
        name, chunk = parts[i], parts[i + 1]
        items = []
        for m in re.finditer(r"\{\s*href:\s*'([^']+)',\s*label:\s*'((?:[^'\\]|\\.)*)'([^}]*)\}", chunk):
            href, label, rest = m.group(1), m.group(2).replace("\\'", "'"), m.group(3)
            mod = re.search(r"module:\s*'([^']+)'", rest)
            scopes = re.search(r"scopes:\s*\[([^\]]*)\]", rest)
            items.append({
                "href": href, "label": label,
                "module": mod.group(1) if mod else "",
                "scopes": [s.strip().strip("'") for s in scopes.group(1).split(",") if s.strip()] if scopes else None,
                "tileOnly": "tileOnly: true" in rest,
            })
        groups.append((name, items))
    return groups


# ── §A the registry parses, and only the LABEL moved ────────────────────────────────────────────────────
print("§A the registry parses, and only the label moved")

# DECLARED, not bounded (index §CORE-10): a parser whose subjects are DERIVED from the source must be
# compared with a set a human wrote, because a group that drops out of the parse takes its rows' checks
# with it — silently, and a lower bound on a count cannot see it. A group added or renamed in rbac.ts
# fails here and names itself.
GROUPS_DECLARED = {
    "Store Operations", "Point of Sale", "CRM", "Marketing", "Supply Ordering", "Referral", "Vision",
    "Management Overview", "Flags & Compliance", "Sales & Performance", "Incentives",
    "Incentive Payout Plans",
    "Targets & Coaching", "Finance", "Assets", "Distributors", "Approvals", "Chat", "Workforce",
    "Payroll & HR", "Daily Closing", "Integrations & Imports", "Mapping", "Notify", "Helpdesk",
    "Support", "Super Admin Toolbox", "Configuration", "Reports",
}

NAV = parse_nav(rbac)
ROWS = [(g, it) for g, items in NAV for it in items]
_seen_groups = {g for g, _ in NAV}
check("A1 the parsed groups are EXACTLY the declared set",
      _seen_groups == GROUPS_DECLARED,
      {"missing": sorted(GROUPS_DECLARED - _seen_groups), "new": sorted(_seen_groups - GROUPS_DECLARED)})
_empty = [g for g, items in NAV if not items]
check("A2 every declared group parsed at least one row (a group read as empty asserts nothing)",
      not _empty, _empty)
check("A3 every row carries a label", all(it["label"] for _, it in ROWS))

TAKEOVER = [(g, it) for g, it in ROWS if it["href"] == TAKEOVER_HREF]
check("A4 the renamed report is one row, in the Finance group",
      len(TAKEOVER) == 1 and TAKEOVER[0][0] == "Finance", [g for g, _ in TAKEOVER])
_row = TAKEOVER[0][1] if TAKEOVER else {}
check(f"A5 it is named {NEW_LABEL!r}", _row.get("label") == NEW_LABEL, _row.get("label"))
check("A6 A LABEL IS NOT A GRANT: module and scopes are untouched by the rename",
      _row.get("module") == "commissions" and _row.get("scopes") == ["all"],
      (_row.get("module"), _row.get("scopes")))
check("A7 the Finance group still holds the row that already carries the word Finance",
      "Finance Dashboard" in [it["label"] for g, it in ROWS if g == "Finance"])

# ── §B THE INVARIANT: a group's rows are told apart by their names ──────────────────────────────────────
print("§B no two rows of one group answer to the same name")


def collisions(groups):
    out = []
    for name, items in groups:
        seen = {}
        for it in items:
            if it["label"] in seen and seen[it["label"]] != it["href"]:
                out.append((name, it["label"], seen[it["label"]], it["href"]))
            seen.setdefault(it["label"], it["href"])
    return out


check("B1 no group names two destinations the same", not collisions(NAV), collisions(NAV)[:4])
check("B2 the bare word 'Finance' is not a row of the Finance group (the collision this rename avoided)",
      "Finance" not in [it["label"] for g, it in ROWS if g == "Finance"])

# ── §C the one home exists and is dereferenced ──────────────────────────────────────────────────────────
print("§C one home, dereferenced")
check("C1 navEntryForPath is exported", "export function navEntryForPath(" in rbac)
check("C2 navLabelForPath is ITS label, not a second walk of NAV",
      re.search(r"export function navLabelForPath\([^)]*\)[^{]*\{\s*return navEntryForPath\(", rbac) is not None)
_title_fn = rbac[rbac.index("export function navEntryForPath("):]
_title_fn = _title_fn[:_title_fn.index("\nexport function documentTitleForPath")]
check("C3 exactly one traversal of NAV serves both", _title_fn.count("for (const g of NAV)") == 1,
      _title_fn.count("for (const g of NAV)"))

page = read(PAGE)
page_code = strip_comments(page)
check("C4 the renamed page dereferences the registry for its name",
      "navEntryForPath" in page_code and f"'{TAKEOVER_HREF}'" in page_code)
check("C5 its heading spells NEITHER the name nor the glyph",
      "<h1" in page_code and NEW_LABEL not in page_code and OLD_LABEL not in page_code
      and "PAGE?.label" in page_code)

# ── §D the old name is still findable, and is nowhere in page copy ──────────────────────────────────────
print("§D the old name is a search alias, not page copy")
aliases = read(ROUTE_INDEX)
_entry = re.search(r"\{\s*path:\s*'" + re.escape(TAKEOVER_HREF) + r"',\s*aliases:\s*\[([^\]]*)\]", aliases)
_alias_list = [a.strip().strip("'") for a in _entry.group(1).split(",")] if _entry else []
check("D1 the page is still searchable by its old name", "store takeover" in _alias_list, _alias_list[:6])
check("D2 and by its new one", "store financial evaluation" in _alias_list, _alias_list[:6])

SRC = os.path.join(ROOT, "frontend/src")
stale = []
for base, _dirs, files in os.walk(SRC):
    for f in files:
        if not f.endswith((".ts", ".tsx")):
            continue
        rel = os.path.relpath(os.path.join(base, f), ROOT)
        body = strip_comments(read(rel))
        if OLD_LABEL in body:
            stale.append(rel)
check("D3 the old label survives in no frontend code or copy", not stale, stale)

# ── §E negative controls ────────────────────────────────────────────────────────────────────────────────
print("§E negative controls")
_dup = [("Finance", [{"href": "/a", "label": "Finance"}, {"href": "/b", "label": "Finance"}])]
check("E1 the collision sweep goes red on a planted duplicate", len(collisions(_dup)) == 1)
check("E2 it does not red when one row is listed twice at the same href",
      not collisions([("X", [{"href": "/a", "label": "A"}, {"href": "/a", "label": "A"}])]))
# NOT a count: two named rows whose tileOnly values DIFFER, so a parser that stopped reading the flag
# (or read it as always-true) is caught without bounding any derived set's size.
_flags = {it["href"]: it["tileOnly"] for _, it in ROWS}
check("E3 the parser really reads tileOnly (two named rows, opposite answers)",
      _flags.get(TAKEOVER_HREF) is True and _flags.get("/hub/finance") is False,
      {k: _flags.get(k) for k in (TAKEOVER_HREF, "/hub/finance")})
check("E4 strip_comments takes line comments before blocks",
      "KEEP" in strip_comments("// a /* comment\nconst KEEP = 1\n")
      and "GONE" not in strip_comments("/* x\nGONE\n*/\n"))
check("E5 the old-label sweep can go red", OLD_LABEL in strip_comments(f"const x = '{OLD_LABEL}'"))

print(f"\n{N[0] - len(FAILS)}/{N[0]} passed")
if FAILS:
    print("FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
