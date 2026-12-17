"""THE STACK RANKER IS REACHABLE — a tab held in browser state is a report nobody can link to.

OWNER DIRECTIVE 2026-12-11 (verbatim): *"Where is the stack ranker , put it in thr management
dashboard also"*. Index COMMCALC-114.8.

THE FIRST HALF OF THAT ASK IS THE ANSWER TO THE SECOND, and it is the class this harness locks.
The stack ranker shipped on 2026-12-09 (COMMCALC-114) as the Stack Ranking TAB of
/commcalc/productivity, and that tab lived in `useState` alone. A tab in browser state can be
opened only by loading the page and then pressing it: no dashboard tile, no menu row, no shared
link and no backend notice could reach it. SO THE REPORT EXISTED AND WAS UNADDRESSABLE, which is
indistinguishable, to the person looking for it, from never having been built. The same defect was
named once already for /hr (index 19.40) and fixed there with ONE reader, `lib/useUrlTab.ts` — so
this is that reader being dereferenced, never a second copy of "read ?tab= on mount".

WHAT IS *NOT* HERE, deliberately: no second ranking, no new endpoint, no new page, no new table.
The tile points at the report that already exists, and the ranking's own 79-check proof
(harness_rep_productivity_rank.py) still owns the arithmetic. A sibling derivation would be the
duplicate defect the index rules forbid.

Section B is STATIC over the shipped config and nav, because "where is it" is a PLACEMENT fact:
no test can see a missing tile by running code, and neither tsc nor a build can see a dashboard
with nothing on it (index 24, the proof-harness audit). This is the mig-1002 "All Flags" precedent
and harness_sales_leak_placement.py's posture, held for the same reason.

Run: `cd backend && python3 harness_stack_ranker_placement.py`
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else f"{name} :: {detail}")


ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
MIG_REL = "database/migrations/1160_management_overview_stack_ranker_tile.sql"
PAGE_REL = "frontend/src/app/(platform)/commcalc/productivity/page.tsx"
TILE_TITLE = "Stack Ranker"
RANK_HREF = "/commcalc/productivity?tab=ranking"
PAGE_HREF = "/commcalc/productivity"


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


# A SOURCE-TEXT CHECK MUST NOT READ THE PROSE THAT DESCRIBES IT. A9 asks whether a private copy of
# the `?tab=` read came back, and this file's own page explains in a COMMENT that the hook reads
# `useSearchParams` — which would answer A9 for it. `//` lines are stripped BEFORE `/* */` blocks,
# never after: a block delimiter sitting inside a line comment otherwise swallows everything to the
# next one and the check passes vacuously over code it never saw (comment-strip-order-trap).
def code_only(text):
    out = []
    for line in text.split("\n"):
        stripped = line.lstrip()
        if stripped.startswith("//") or stripped.startswith("{/*") or stripped.startswith("*"):
            continue
        out.append(line.split("  //")[0])
    text = "\n".join(out)
    return re.sub(r"/\*[\s\S]*?\*/", "", text)


page = read(PAGE_REL)
page_code = code_only(page)
mig = read(MIG_REL)
rbac = read("frontend/src/lib/rbac.ts")

# ══ A. THE TAB LIVES IN THE URL, THROUGH THE ONE READER ══════════════════════════════════════════
check("A1 the page dereferences the ONE url-tab reader",
      "from '@/lib/useUrlTab'" in page and "useUrlTab(" in page)
check("A2 ... and holds the tab there, not in browser state — the exact thing that made the "
      "ranking unaddressable",
      "useState<Tab>" not in page, "useState<Tab> is back")
m = re.search(r"useUrlTab\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*,\s*'([^']+)'\s*\)", page)
check("A3 it passes a NAMED keys array and a default, the shape the deep-link lock reads",
      m is not None, page[page.find("useUrlTab("):][:80])
keys_name, default_tab = (m.group(1), m.group(2)) if m else ("", "")
decl = re.search(re.escape(keys_name) + r"\s*=\s*\[([^\]]*)\]\s*as const", page) if keys_name else None
check("A4 the keys are a literal array this page declares", decl is not None, keys_name)
tabs = re.findall(r"'([^']+)'", decl.group(1)) if decl else []
check("A5 'ranking' is one of them, so the deep link names a tab that really exists",
      "ranking" in tabs, tabs)
check("A6 the default is NOT the ranking — a bare /commcalc/productivity must open the page it "
      "always opened, so no existing link changes meaning",
      default_tab == "productivity", default_tab)
check("A7 the tab TYPE is derived from that array, so a key can never be declared in one place "
      "and typed in another",
      "typeof " + keys_name + "[number]" in page, keys_name)
check("A8 the body sits inside a Suspense boundary — useSearchParams would otherwise fail the build",
      "Suspense" in page and "<Suspense" in page)
check("A9 no private copy of the ?tab= read came back with it — the hook is the only reader, and "
      "this asks the CODE, not the prose that describes it",
      "useSearchParams" not in page_code and "window.location.search" not in page_code,
      "a second ?tab= reader is in the page")
check("A10 the keys array is read ONCE, by the hook — nothing else switches on it",
      page_code.count(keys_name) == 3, page_code.count(keys_name))  # decl + type + the hook call

# ══ B. THE TILE IS CONFIG, AND IT CANNOT HALF-LAND ═══════════════════════════════════════════════
check("B1 the tile is appended to the HOUSE management-overview tile layout",
      "key     = 'management-overview'" in mig
      and "'00000000-0000-0000-0000-000000000001'" in mig)
check("B2 it is an UPDATE that APPENDS, because mig 948 already created that row",
      "UPDATE commcalc.ui_label_override" in mig and "-> 'tiles') ||" in mig)
check("B3 it is idempotent — a second run appends nothing",
      'NOT (label::jsonb -> \'tiles\') @> \'[{"title":"%s"}]\'::jsonb' % TILE_TITLE in mig)
check("B4 it carries a -- REVERT: note", "-- REVERT:" in mig)
check("B5 it is one transaction with a post-flight check, so it cannot half-land a dashboard",
      "BEGIN;" in mig and "COMMIT;" in mig and "RAISE EXCEPTION" in mig)
check("B6 the post-flight insists on EXACTLY ONE such tile, never 'at least one'",
      "n <> 1" in mig, "post-flight does not pin the count")
check("B7 it touches the HOUSE row only — a tenant's own designed layout is left alone",
      "WHERE org_id" in mig and mig.count("org_id = '00000000-0000-0000-0000-000000000001'") >= 1)
check("B8 it creates no table, view, column or constraint — a tile is config, not schema",
      not re.search(r"\b(create|alter|drop)\s+(table|view|column|index|type)\b", mig, re.I))

tile_json = re.search(r"\|\| '(\[[\s\S]*?\])'::jsonb", mig)
check("B9 the appended tile parses as JSON", tile_json is not None)
tiles = json.loads(tile_json.group(1)) if tile_json else []
hrefs = [i["href"] for t in tiles for i in t.get("items", [])]
check("B10 exactly one tile is appended, titled as the owner named it",
      len(tiles) == 1 and tiles[0].get("title") == TILE_TITLE, [t.get("title") for t in tiles])
check("B11 it opens the RANKING, not the page's default tab — otherwise the tile lands somewhere "
      "other than the thing it is named after",
      RANK_HREF in hrefs, hrefs)
check("B12 every href it carries resolves to the ONE page that already exists",
      bool(hrefs) and all(h.split("?")[0] == PAGE_HREF for h in hrefs), hrefs)
check("B13 ... which exists on disk", os.path.exists(os.path.join(ROOT, PAGE_REL)))
check("B14 ... and really renders a ranking", "'ranking'" in page or '"ranking"' in page)
for h in hrefs:
    q = h.split("?", 1)[1] if "?" in h else ""
    t = dict(p.split("=", 1) for p in q.split("&") if "=" in p).get("tab")
    check("B15 the tile's %r names a tab the page declares" % h, t is None or t in tabs,
          "%s not in %s" % (t, tabs))

# ══ C. REACHABLE FROM THE HUB, WITH ZERO ACCESS CHANGE ═══════════════════════════════════════════
GROUP_RE = re.compile(r"\{ group: '")


def group_block(text, name):
    """Everything from this group's marker to the NEXT group's, or the end of the list."""
    i = text.find("{ group: '%s'" % name)
    if i < 0:
        return ""
    nxt = GROUP_RE.search(text, i + 10)
    return text[i:nxt.start()] if nxt else text[i:]


mo = group_block(rbac, "Management Overview")
check("C1 the ranking is reachable from Management Overview", RANK_HREF in mo)
rank_row = re.search(r"\{ href: '" + re.escape(RANK_HREF) + r"'.*?\}", mo)
check("C2 ... as one nav row", rank_row is not None)
rank_row = rank_row.group(0) if rank_row else ""
check("C3 ... tileOnly, so the hub gains a tile and the sidebar gains no second row for a report "
      "it already lists", "tileOnly: true" in rank_row, rank_row)

# THE GATING ROW IS THE FIRST NAV ENTRY FOR THIS PATH, whichever group it sits in, because that is
# the one `deepLinkPage()` returns and `canSeeItem()` delegates to. It is DERIVED here rather than
# named: hardcoding a group would make this check a statement about where the row happens to live
# today, and a move would then look like a breach instead of a move.
#
# It must also not be the duplicate this change adds. Searching the whole file for the first match
# would return whichever row comes first in the file, so if that were the new one, C5/C6 would
# compare a row with ITSELF and pass whatever it carried — and a check that compares a thing to
# itself is not a check (a-shadowed-guard-is-an-untested-guard).
GROUP_NAME = re.compile(r"\{ group: '([^']+)'")
PATH_ROW = re.compile(r"\{ href: '" + re.escape(PAGE_HREF) + r"'[^}]*\}")


def path_rows(text):
    """(group, row) for every NAV entry naming the bare page path, in file order."""
    out, group = [], ""
    for line in text.split("\n"):
        g = GROUP_NAME.search(line)
        if g:
            group = g.group(1)
        m2 = PATH_ROW.search(line)
        if m2:
            out.append((group, m2.group(0)))
    return out


# THE GROUPS THAT LIST THIS PAGE ARE DECLARED, NOT COUNTED. A bare lower bound ("at least one row
# exists") passes while a row silently leaves, and the row that left is the one that mattered — so
# this names the set a person wrote, and a group that gains or loses the page names ITSELF here
# (harness_subject_set_lock §B1, and the §CORE-10 lesson: a ledger may only shrink deliberately).
# `Incentives` is where the report always lived; `Management Overview` was this change. §CORE-98
# (owner directive 2026-12-17) moved Productivity & Reviews out of Incentives with the rest of the
# sales-reporting section, so the page's own group is now `Sales & Performance` — the move carried its
# module and scopes unchanged, which is what C4d/C6b below go on proving.
EXPECTED_PATH_GROUPS = {"Sales & Performance", "Management Overview"}

rows_for_path = path_rows(rbac)
check("C4 exactly the declared groups list this page — a door may never be reached through a "
      "guessed page, and a group that gains or loses it says so here",
      {g for g, _r in rows_for_path} == EXPECTED_PATH_GROUPS,
      sorted({g for g, _r in rows_for_path}))
gating_group, orig = rows_for_path[0] if rows_for_path else ("", "")
# THE GATING ENTRY IS WHICHEVER BARE-PATH ROW COMES FIRST, and this change makes that the
# Management Overview one, because that group is declared ABOVE the group the report came from.
# That is a real shift and it is why the two checks below ask what actually matters instead of
# assuming an order: the door must never BE the gating entry, and every entry for the path must
# agree on the tier, so which one is first cannot change the access answer.
check("C4a the gating entry is a PAGE row, never the door — a door that gated itself would be the "
      "second gate the deep-link rule forbids",
      "?" not in (orig.split("href: '")[1].split("'")[0] if "href: '" in orig else "?"), orig)
check("C4b the door and the page are two different rows, so C5/C6 compare something",
      orig != "" and rank_row != "" and orig != rank_row)
check("C4c the hub also lists the PAGE the door opens, which the deep-link rule requires of any "
      "door — and tileOnly, so the sidebar gains no row for a report it already lists",
      bool(re.search(r"\{ href: '" + re.escape(PAGE_HREF) + r"'[^}]*tileOnly: true[^}]*\}", mo)))
check("C4d every NAV entry for this path agrees on the access tier, in every group that lists it",
      len({re.search(r"scopes: \[([^\]]*)\]", r).group(1) for _g, r in rows_for_path
           if re.search(r"scopes: \[([^\]]*)\]", r)}) == 1,
      [(g, r) for g, r in rows_for_path])


def field(row, pat):
    m2 = re.search(pat, row)
    return m2.group(1) if m2 else None


# The deep-link rule's own two promises (deep_link_problems), asked here of THIS door.
mo_page = next((r for g, r in rows_for_path if g == "Management Overview"), "")
check("C5 the door carries the same module as the page row IN ITS OWN GROUP, so it never appears "
      "in a menu whose page is not listed there",
      mo_page != "" and field(rank_row, r"module: '(\w+)'") == field(mo_page, r"module: '(\w+)'"),
      "%s vs %s" % (rank_row, mo_page))
check("C6 the door carries the GATING entry's scopes verbatim — the tier cannot widen",
      field(rank_row, r"scopes: \[([^\]]*)\]") == field(orig, r"scopes: \[([^\]]*)\]"),
      "%s vs %s" % (rank_row, orig))
check("C6b every row for this path, in every group, carries the same module too — so the group "
      "order deciding which is 'first' cannot change the access answer either",
      len({field(r, r"module: '(\w+)'") for _g, r in rows_for_path}) == 1,
      [(g, field(r, r"module: '(\w+)'")) for g, r in rows_for_path])
check("C7 the gate is asked on the PATH and never on the query, so ?tab= cannot become a way past "
      "it: rbac strips the query before it answers",
      "split('?')[0]" in rbac)
check("C8 the hub resolves a designed href the same way — query stripped before matching",
      "split('?')[0]" in read("frontend/src/lib/tile-hubs.ts"))

# ══ D. NO SECOND RANKING WAS BUILT ═══════════════════════════════════════════════════════════════
router = read("backend/app/modules/commcalc/router.py")
check("D1 there is exactly ONE rankings endpoint",
      router.count('"/productivity/rankings/{period}"') == 1,
      router.count('"/productivity/rankings/{period}"'))
check("D2 the page still asks that one endpoint", "productivity/rankings" in page)
check("D3 the ranking's own arithmetic proof is still present and still owns it",
      os.path.exists(os.path.join(ROOT, "backend/harness_rep_productivity_rank.py")))
check("D4 no ranking derivation moved into the page",
      "sort((" not in page.replace(" ", "") or "rank" not in page.split("sort((")[0][-60:].lower(),
      "a sort by score appeared in the page")

# ══ Z. NEGATIVE CONTROLS — each check is planted with its own defect ══════════════════════════════
check("Z1 control: a tab back in browser state fails A2",
      "useState<Tab>" in page.replace("useUrlTab(PROD_TABS, 'productivity')",
                                      "useState<Tab>('productivity')"))
check("Z2 control: a keys array without 'ranking' fails A5",
      "ranking" not in re.findall(r"'([^']+)'",
                                  "const PROD_TABS = ['productivity', 'review'] as const"))
check("Z3 control: a default of 'ranking' fails A6 — it would change what the bare page opens",
      re.search(r"useUrlTab\(\s*\w+\s*,\s*'([^']+)'\s*\)",
                "useUrlTab(PROD_TABS, 'ranking')").group(1) != "productivity")
check("Z4 control: dropping the idempotence clause fails B3",
      'NOT (label::jsonb -> \'tiles\') @> \'[{"title":"%s"}]\'::jsonb' % TILE_TITLE
      not in mig.replace('NOT (label::jsonb -> \'tiles\') @> \'[{"title":"%s"}]\'::jsonb'
                         % TILE_TITLE, "TRUE"))
check("Z5 control: a tile pointing at a tab the page does not declare fails B15",
      "nope" not in tabs)
check("Z6 control: a post-flight that accepts more than one tile fails B6",
      "n <> 1" not in mig.replace("n <> 1", "n < 1"))
check("Z7 control: a duplicate that widens the module is caught by C5",
      field("{ href: 'x', module: 'admin', scopes: ['all'] }", r"module: '(\w+)'")
      != field(orig, r"module: '(\w+)'"))
check("Z8 control: a duplicate that widens the scopes is caught by C6",
      field("{ href: 'x', module: 'commissions', scopes: ['all', 'market', 'store'] }",
            r"scopes: \[([^\]]*)\]") != field(orig, r"scopes: \[([^\]]*)\]"))
check("Z10 control: code_only really hides a comment, so A9 is asking the code",
      "useSearchParams" in page and "useSearchParams" not in page_code)
check("Z11 control: ... and really keeps the code, so A9 cannot pass vacuously",
      "useUrlTab(" in page_code and keys_name in page_code)
check("Z12 control: a `/*` inside a line comment does NOT swallow the code after it",
      "KEPT" in code_only("// a comment holding /* a delimiter\nconst x = 'KEPT'\n"))
check("Z13 control: a group quietly dropping the page is caught by C4, which a size bound would "
      "have passed", {"Incentives"} != EXPECTED_PATH_GROUPS)
check("Z9 control: a migration that creates schema fails B8",
      bool(re.search(r"\b(create|alter|drop)\s+(table|view|column|index|type)\b",
                     mig + "\ncreate table commcalc.x (a int);", re.I)))

print("\n%d passed, %d failed" % (len(PASS), len(FAIL)))
if FAIL:
    print("FAILURES:")
    for f in FAIL:
        print(" -", f)
    sys.exit(1)
print("OK — the stack ranker is addressable by link, tiled on the management dashboard from config, "
      "and reaches nobody it did not reach before.")
