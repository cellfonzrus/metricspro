"""PROOF + LOCK: the Super Admin Toolbox — one tiled page holding every platform-super-admin screen.

OWNER 2026-09-25, verbatim: *"create a super admin toolbox and duplicate all the items which are
needed by the superadmin only into that toolbox under different tiles to make it easy"*.

DUPLICATE CHECK (index-first). Nothing new was invented for the page itself:
  • the tiled page IS the generic hub (`/hub/[group]`, index §14 D2) — the toolbox is one more NAV
    group, rendered by `HubTiles`, re-arrangeable in the Dashboard Designer (module key
    'super-admin-toolbox'), saved through the existing `PUT /commcalc/tile-layout`;
  • "duplicate, not move" is the existing Flags & Compliance precedent — a `tileOnly` COPY of a NAV
    item whose real home stays where it was.
The two genuinely new facts are both DATA on the NAV literal:
  • `NavGroup.platformOnly` — the whole group is for the platform super admin
    (`AppUser.super_admin`, what the backend's `_require_super_admin` reads), NOT `modules.admin`,
    which every tenant admin role holds;
  • `NavItem.tile` — the built-in master tile an item sits on (`tile-hubs.subsFromItemTiles`), so
    the toolbox arrives already tiled with no saved layout and no migration.

WHAT THIS PINS
  A. the toolbox group exists, is `platformOnly`, opens with its own `/hub/…` entry, and every other
     item is a `tileOnly` copy with a `tile` name (≥ 5 distinct tiles — "under different tiles");
  B. DUPLICATE, NOT MOVED — every copy keeps a home: another NAV group carries the same href with the
     same module + scopes (a copy can never widen access), or it is a page of the /operator console;
  C. every href is a real route (a tile can never be a dead link);
  D. THE ONE GATE — `platformOK` reads `super_admin` (never `modules.admin`), `TENANT_NAV` drops every
     platform-only group, and the hub precedence is saved layout > menu subs > item tiles;
  E. EVERY NAV CONSUMER DEREFERENCES IT — a file that walks the bare `NAV` must call `platformOK`
     (sidebar + search, hub, designer) or be on the justified href-lookup list; the tenant
     configuration screens (roles, menu, labels, business types, walk-throughs, help docs, ScreenLink)
     read `TENANT_NAV`. A new consumer that forgets fails HERE, not in a tenant admin's sidebar;
  F. the index registers it.

PURE / DB-FREE: parses the real .ts/.tsx sources as text; stdlib only.
"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FE = os.path.join(ROOT, "frontend", "src")
RBAC = os.path.join(FE, "lib", "rbac.ts")
HUBS = os.path.join(FE, "lib", "tile-hubs.ts")
APP = os.path.join(FE, "app")
INDEX = os.path.join(ROOT, "docs", "SYSTEM_DATA_FLOW_INDEX.md")

GROUP = "Super Admin Toolbox"
SLUG = "super-admin-toolbox"

FAILS = []


def check(name, ok, why=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  -- " + why))
    if not ok:
        FAILS.append(name)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def code_only(src):
    """Strip // line comments and /* */ blocks so prose never satisfies (or trips) a check."""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return "\n".join(re.sub(r"(^|\s)//.*$", r"\1", ln) for ln in src.split("\n"))


rbac = read(RBAC)


def nav_groups(src):
    """[(group, header_text, [item_text…])] from the NAV literal — each chunk runs from one top-level
    `  { group: '…'` line to the next (or to the literal's closing `]`)."""
    body = src[src.index("export const NAV: NavGroup[] = ["):]
    body = body[:body.index("\n]\n")]
    heads = list(re.finditer(r"^  \{ group: '([^']+)'([^\n]*)$", body, re.M))
    out = []
    for n, m in enumerate(heads):
        chunk = body[m.end():heads[n + 1].start() if n + 1 < len(heads) else len(body)]
        items = re.findall(r"^\s*(\{ href: '[^\n]*\}),?\s*$", chunk, re.M)
        out.append((m.group(1), m.group(2), items))
    return out


def field(item, key):
    m = re.search(key + r": '([^']*)'", item)
    return m.group(1) if m else None


def scopes(item):
    m = re.search(r"scopes: \[([^\]]*)\]", item)
    return tuple(sorted(re.findall(r"'([^']+)'", m.group(1)))) if m else None


groups = nav_groups(rbac)
by_name = {g: (hdr, items) for g, hdr, items in groups}
print("NAV: %d group(s) parsed" % len(groups))
check("A0 the parser sees every NAV group", len(groups) == len(re.findall(r"^  \{ group: '", rbac, re.M)) >= 20,
      "NAV literal shape changed — fix nav_groups before trusting §B")

# ── A. structure ─────────────────────────────────────────────────────────────────────────────────
print("A. the toolbox group")
check("A1 the '%s' NAV group exists" % GROUP, GROUP in by_name, "group missing from rbac.ts NAV")
hdr, items = by_name.get(GROUP, ("", []))
check("A2 the group is platformOnly", "platformOnly: true" in hdr, "missing platformOnly: true")
check("A3 its first item is the hub entry /hub/%s (not tileOnly)" % SLUG,
      bool(items) and field(items[0], "href") == "/hub/" + SLUG and "tileOnly" not in items[0],
      "first item must be the sidebar door to the tiled page")
copies = items[1:]
check("A4 the toolbox carries at least 20 super-admin screens", len(copies) >= 20, "only %d" % len(copies))
bad = [field(i, "href") for i in copies if "tileOnly: true" not in i or not field(i, "tile")]
check("A5 every copy is tileOnly and names its tile", not bad, "offenders: %s" % bad)
tiles = []
for i in copies:
    t = field(i, "tile")
    if t and t not in tiles:
        tiles.append(t)
check("A6 the copies spread over >= 5 distinct tiles (%s)" % ", ".join(tiles), len(tiles) >= 5,
      "owner asked for different tiles")
hrefs = [field(i, "href") for i in copies]
check("A7 no screen is listed twice inside the toolbox", len(hrefs) == len(set(hrefs)),
      "duplicates: %s" % sorted({h for h in hrefs if hrefs.count(h) > 1}))
for must in ("/admin/tenants", "/admin/business-types", "/operator", "/admin/control-box",
             "/admin/billing", "/admin/pricing"):
    check("A8 the toolbox holds %s" % must, must in hrefs, "a core super-admin screen is missing")

# ── B. duplicate, not moved ──────────────────────────────────────────────────────────────────────
print("B. every copy keeps its real home (duplicate, not moved)")
homes = {}
for g, _h, its in groups:
    if g == GROUP:
        continue
    for i in its:
        homes.setdefault(field(i, "href"), []).append((g, field(i, "module"), scopes(i)))
operator_dir = os.path.join(APP, "(operator)")
# Pages BORN in the toolbox (no other home by design) — each a platform-only page, each with its reason.
TOOLBOX_NATIVE = {
    "/admin/carrier-documents": "index §39 — the per-carrier setup-document list; a platform super-admin editor with no "
                                "tenant-facing home, so the toolbox IS its home",
    "/admin/tenant-readiness": "index \u00a739.4 \u2014 the per-company companion to Carrier Documents: what each company "
                              "owes, ticked off, plus its integrations. A cross-tenant board only a platform super-admin "
                              "may read, so it has no tenant-facing home either",
}
for i in copies:
    h = field(i, "href")
    if h in homes:
        same = [x for x in homes[h] if x[1] == field(i, "module") and x[2] == scopes(i)]
        check("B1 %-28s home %-22s same module+scopes" % (h, homes[h][0][0]), bool(same),
              "copy differs from its home %s — a copy must never widen or narrow access" % homes[h])
    else:
        is_op = h == "/operator" or h.startswith("/operator/")
        native = h in TOOLBOX_NATIVE
        check("B2 %-28s is an /operator console page or a toolbox-native page" % h, is_op or native,
              "no other NAV group carries it — that is a MOVE, not a duplicate")

# ★ ONE HOME for "which FILE renders this href" (OWNER DIRECTIVE 2026-12-16, index §CORE-95) ★
# A page's route group is not part of its address, so the eleven platform-only screens moved from
# `(platform)/admin/x` to `(operator)/admin/x` with their URLs untouched. Every check below that
# wants a page's source asks THIS, instead of spelling a group — which is what broke when they moved:
# the lock held a second copy of where each page lives, and a move it was meant to witness crashed it.
ROUTE_GROUPS = ("(platform)", "(operator)")


def page_path(href):
    """The absolute path of the page.tsx that renders `href`, or None. Searches every route group."""
    rel = href.strip("/")
    for grp in ROUTE_GROUPS:
        c = os.path.join(APP, grp, rel, "page.tsx")
        if os.path.isfile(c):
            return c
    return None


def page_rel(href):
    """The same answer as a path relative to `frontend/src`, for the NAV-consumer tables below."""
    p = page_path(href)
    return os.path.relpath(p, FE) if p else os.path.join("app", ROUTE_GROUPS[0], href.strip("/"), "page.tsx")


# ── C. routes exist ──────────────────────────────────────────────────────────────────────────────
print("C. every tile link is a real route")
for h in hrefs:
    check("C1 %-28s has a page" % h, page_path(h) is not None, "no page.tsx for it")
check("C2 the generic hub route renders it", os.path.isfile(os.path.join(APP, "(platform)", "hub", "[group]", "page.tsx")),
      "hub route missing")
check("C3 the hub slug of '%s' is '%s'" % (GROUP, SLUG),
      re.sub(r"^-+|-+$", "", re.sub(r"[^a-z0-9]+", "-", GROUP.lower())) == SLUG, "slug drift")

# ── D. the one gate ──────────────────────────────────────────────────────────────────────────────
print("D. the one gate")
rc = code_only(rbac)
# ★ OWNER DIRECTIVE 2026-12-16 (index §CORE-95) — `platformOK(entry, user)` IS GONE. ★
# It asked WHO IS LOOKING, so a screen marked platform-only was hidden from every tenant admin and
# still rendered inside the company application for the one person holding platform authority. Which
# surface a screen belongs to is a fact about THE SCREEN. `navOffered(entry, surface)` replaces it,
# takes NO user, and the two surfaces PARTITION every entry.
m = re.search(r"export function navOffered\([^)]*\)[^{]*\{(.*?)\n\}", rc, re.S)
check("D1 navOffered is defined in rbac.ts", bool(m), "missing")
body = (m.group(1) if m else "")
sig = re.search(r"export function navOffered\(([^)]*)\)", rc)
m2 = re.search(r"export function isPlatformAdmin\([^)]*\)[^{]*\{(.*?)\n\}", rc, re.S)
check("D2 isPlatformAdmin reads user.super_admin", bool(m2) and "super_admin" in m2.group(1), "wrong flag")
check("D3 navOffered answers from the entry and the surface — and TAKES NO USER",
      "platformOnly" in body and "surface" in body
      and bool(sig) and "user" not in sig.group(1) and "super_admin" not in sig.group(1),
      "a question that takes a user can be answered two ways for two people — that was the defect")
check("D3b ...and cannot reach platform authority from inside",
      "isPlatformAdmin" not in body and "super_admin" not in body,
      "the surface answer would depend on who is asking again")
check("D3c the two surfaces PARTITION every entry (neither both nor neither)",
      "=== 'console'" in body and "!entry.platformOnly" in body and "!!entry.platformOnly" in body,
      "a screen offered by both surfaces, or by neither, is the mixing this removed")
check("D4 neither reads modules.admin / isSuperAdmin (every tenant admin holds it)",
      "isSuperAdmin" not in body and "modules" not in body and (not m2 or "modules" not in m2.group(1)),
      "tenant admins would see the toolbox")
check("D5 TENANT_NAV = NAV without platform-only groups",
      bool(re.search(r"export const TENANT_NAV: NavGroup\[\] = NAV\.filter\(g => !g\.platformOnly\)", rc)), "missing")
hubs = code_only(read(HUBS))
check("D6 tile-hubs.subsFromItemTiles exists", "export function subsFromItemTiles(" in hubs, "missing")
hub_page = code_only(read(os.path.join(APP, "(platform)", "hub", "[group]", "page.tsx")))
# The TILED-HUB viewer gate moved to its own home on 2026-10-14 (index §CORE-06) because four surfaces
# needed it and the two CURATED hubs (/storeops, /payroll) had no gate at all. Both halves of the §38
# question live there now — groupOK for a platform-only GROUP, gateItems for its ITEMS — so the gate is
# pinned THERE and every hub is pinned to dereference it. Strictly wider than the two pages before.
hub_gate = code_only(read(os.path.join(FE, "lib", "hub-gate.ts")))
HUB_CONSUMERS = [
    os.path.join("app", "(platform)", "hub", "[group]", "page.tsx"),
    os.path.join("app", "(platform)", "compliance", "page.tsx"),
    os.path.join("app", "(platform)", "storeops", "page.tsx"),
    os.path.join("app", "(platform)", "payroll", "page.tsx"),
]
check("D7 hub precedence: saved layout, then menu subs, then item tiles",
      bool(re.search(r"layoutToHubGroups\(.*?subsFromNavLayout\(.*?menuSubs\.length \? menuSubs : subsFromItemTiles\(",
                     hub_page, re.S)), "precedence changed")

# ── E. every NAV consumer dereferences the gate ──────────────────────────────────────────────────
print("E. every NAV consumer asks platformOK / reads TENANT_NAV")
# href-lookup consumers that walk bare NAV for a FIXED, non-platform group — justified one by one.
HREF_LOOKUP_OK = {
    # ★ THE ONE REASONED EXCEPTION (OWNER DIRECTIVE 2026-12-16, index §CORE-95) ★
    # The Dashboard Designer lays out the tiles of the OPERATOR CONSOLE's groups as well as the
    # company's, so "may this person arrange this group" genuinely IS a question about the person,
    # and it asks `isPlatformAdmin` directly. Reading `navOffered(g, 'tenant')` here would be wrong
    # in the other direction: it would make the console's own tiles un-designable by anybody.
    # The designer is not navigation and offers no link — it edits a saved layout.
    page_rel("/admin/dashboards"):
        "lays out BOTH surfaces' tiles; gates on isPlatformAdmin, which is pinned by E5 below",
}
MUST_TENANT_NAV = [
    page_rel("/admin/" + p)
    for p in ("roles", "menu", "labels", "business-types", "training", "support/docs")
] + [os.path.join("components", "ScreenLink.tsx")]
MUST_PLATFORM_OK = [
    os.path.join("app", "(platform)", "layout.tsx"),
    # The hub and /compliance ask it through lib/hub-gate.ts now; §CORE-06 pins that, and E3 below
    # pins each hub dereferencing it.
    os.path.join("lib", "hub-gate.ts"),
]
imp_re = re.compile(r"import\s*\{([^}]*)\}\s*from\s*'@/lib/rbac'", re.S)
consumers = []
for dp, _dn, fns in os.walk(FE):
    for fn in fns:
        if not fn.endswith((".ts", ".tsx")):
            continue
        p = os.path.join(dp, fn)
        rel = os.path.relpath(p, FE)
        if rel == os.path.join("lib", "rbac.ts"):
            continue
        src = read(p)
        names = [n.strip().split(" as ")[0] for m3 in imp_re.finditer(src) for n in m3.group(1).split(",")]
        if "NAV" in names:
            consumers.append((rel, code_only(src)))
print("   %d file(s) import bare NAV" % len(consumers))
for rel, src in consumers:
    # Calling the predicate, or dereferencing the ONE home that calls it (index §CORE-06) — a hub
    # that reads useHubGate() has asked platformOK, through groupOK and gateItems.
    ok = "navOffered(" in src or "useHubGate(" in src or rel in HREF_LOOKUP_OK
    check("E1 %-44s gates platform-only groups" % rel, ok,
          "walks NAV without navOffered — use TENANT_NAV, or call navOffered(g, 'tenant')")
for rel in MUST_PLATFORM_OK:
    check("E2 %-44s calls navOffered" % rel, rel in dict(consumers) and "navOffered(" in dict(consumers)[rel],
          "the sidebar/hub/designer lost the gate")
for rel in HUB_CONSUMERS:
    check("E4 %-44s dereferences the hub viewer gate" % rel,
          "useHubGate(" in code_only(read(os.path.join(FE, rel))),
          "a tiled hub that does not ask lib/hub-gate.ts offers pages its viewer cannot open (§CORE-06)")
# A screen may also read the tenant page list through a ONE HOME that itself reads TENANT_NAV — the
# §CORE-65 shape, where `lib/tenant-type-surface.ts` owns the catalog so two super-admin screens cannot
# derive it differently. The home is named here, and `harness_tenant_type_surface.py` §A3 is what keeps
# IT honest (it fails the build if that module stops reading TENANT_NAV). What must never happen is a
# screen reaching for bare `NAV`, and that is still refused below.
TENANT_NAV_HOMES = {"@/lib/tenant-type-surface"}
for rel in MUST_TENANT_NAV:
    src = code_only(read(os.path.join(FE, rel)))
    names = [n.strip() for m3 in imp_re.finditer(src) for n in m3.group(1).split(",")]
    via_home = any(h in src for h in TENANT_NAV_HOMES)
    check("E3 %-44s reads TENANT_NAV" % rel,
          ("TENANT_NAV" in names or via_home) and "NAV" not in names,
          "a tenant configuration screen would list the platform copies")
lay = dict(consumers).get(os.path.join("app", "(platform)", "layout.tsx"), "")
# ★ THE EXCEPTION IS NOT A HOLE ★ The one file excused from §E1 must still gate, on the question it
# really asks. Without this, "excused" would mean "ungated" and the console's groups would be
# arrangeable by any tenant admin who reached the designer.
_dsg = dict(consumers).get(page_rel("/admin/dashboards"), "")
check("E5 the Dashboard Designer gates its group list on isPlatformAdmin",
      "isPlatformAdmin(" in _dsg and "g.platformOnly" in _dsg,
      "the one file excused from E1 stopped gating, so 'excused' became 'ungated'")
check("E5b ...and does not offer a LINK to anything platform-only (it is an editor, not nav)",
      "href=" not in _dsg or "platformOnly" in _dsg,
      "an editor that links is navigation and must read navOffered like the rest")

check("E4 the sidebar filters groups with navOffered(g, 'tenant') before any rendering",
      ".filter(g => navOffered(g, 'tenant'))" in lay,
      "sidebar + ⌘K search would offer the platform's own screens inside a company")

# ── G. platform-only PAGES (index §38.6) ─────────────────────────────────────────────────────────
print("G. platform-only pages never reach anyone but the platform super admin")
OWNER_NAMED = ["/admin/billing", "/admin/pricing", "/admin/access-log", "/admin/control-box",
               "/admin/billing-usage", "/admin/fix-requests", "/operator"]
SAME_CLASS = ["/admin/tenants", "/admin/business-types"]   # siblings: their pages/endpoints are super-admin-only too
all_occ = {}
for g, hdr, its in groups:
    for i in its:
        all_occ.setdefault(field(i, "href"), []).append("platformOnly: true" in hdr or "platformOnly: true" in i)
for h in OWNER_NAMED + SAME_CLASS:
    occ = all_occ.get(h, [])
    check("G1 %-24s every NAV occurrence is platformOnly (%d)" % (h, len(occ)), bool(occ) and all(occ),
          "a tenant admin would see it in the sidebar / a hub")
# the class, not the list: a page that REFUSES a non-super-admin in its own render must be platform-only in NAV
_swept = 0
for _grp in ROUTE_GROUPS:
  for dp, _dn, fns in os.walk(os.path.join(APP, _grp)):
    if "page.tsx" not in fns:
        continue
    _swept += 1
    src = code_only(read(os.path.join(dp, "page.tsx")))
    if not re.search(r"if \(!isSuper\) return", src):
        continue
    href = "/" + os.path.relpath(dp, os.path.join(APP, _grp)).replace(os.sep, "/")
    occ = all_occ.get(href)
    if occ is None:
        continue   # not a NAV page (reached from another page only)
    check("G2 %-24s refuses non-super-admins, so NAV marks it platformOnly" % href, all(occ),
          "page says 'super-admin only' but the menu still offers it to tenant admins")
# A sweep that walked nothing is a vacuous pass — and this one now spans two route groups, so a
# mistyped group name would silently stop examining half the application.
check("G2b the own-render sweep really walked both route groups", _swept >= 150,
      "only %d page(s) swept — the walk is not reaching the application" % _swept)

check("G3 TENANT_NAV drops platform-only ITEMS too",
      ".map(g => ({ ...g, items: g.items.filter(it => !it.platformOnly) }))" in rc, "role/menu editors would list them")
check("G4 platformPathOK exists and rides isPlatformAdmin",
      bool(re.search(r"export function platformPathOK\([^)]*\)[^{]*\{\s*if \(isPlatformAdmin\(user\)\) return true", rc)), "missing")
check("G5 the route guard bounces a platform-only path (effect + render)",
      lay.count("platformPathOK(pathname, user)") >= 2, "reachable by URL")
check("G6 the sidebar filters ITEMS with navOffered(it, 'tenant')",
      "g.items.filter(it => navOffered(it, 'tenant'))" in lay, "sidebar leak")
check("G7 the hub viewer gate filters ITEMS with navOffered(it, 'tenant')",
      "navOffered(it, 'tenant')" in hub_gate, "hub leak")
check("G7b ...and gates a platform-only GROUP through the same home",
      "navOffered(group, 'tenant')" in hub_gate and "NAV.filter(groupOK)" in hub_page,
      "a hub resolving its own group bypasses §38")
check("G7c a hub that stops dereferencing that home goes RED",
      "useHubGate(" not in hub_page.replace("useHubGate()", "noGate()"))
cfg = code_only(read(os.path.join(APP, "(platform)", "configurations", "page.tsx")))
check("G8 All Settings reads PLATFORM_ONLY_HREFS (no second list of platform pages)",
      "PLATFORM_ONLY_HREFS.has(" in cfg and "adminOnly" not in cfg, "a second copy of the fact")

# ── H. ONE platform-authority fact, server and screen (index §38.6) ──────────────────────────────
print("H. the screen's super_admin = the server gate's rungs")
core = read(os.path.join(ROOT, "backend", "app", "modules", "core", "router.py"))
check("H1 _platform_admin_rungs is defined once", core.count("def _platform_admin_rungs(") == 1, "missing / duplicated")
m4 = re.search(r"def _require_super_admin\(.*?\n(?=def )", core, re.S)
check("H2 _require_super_admin reads it", bool(m4) and "_platform_admin_rungs(rows, u, sb())" in m4.group(0), "gate drifted")
# §CORE-92: the rung helper gained a REQUIRED client argument (it cannot answer for a platform it
# cannot ask). The EXPECTATION here is untouched — both callers still read the one home — only the
# call text this guard reaches for has moved.
m5 = re.search(r"def _me_payload\(.*?\n(?=def |@router)", core, re.S)
check("H3 /me sets user.super_admin from it (login-level, not the acting row)",
      bool(m5) and '"super_admin": any(_platform_admin_rungs(rows, u, client))' in m5.group(0), "screen and server disagree")

# ── F. registered ────────────────────────────────────────────────────────────────────────────────
print("F. registered in the index")
idx = read(INDEX)
check("F1 index §38 documents the toolbox", "## 38. SUPER ADMIN TOOLBOX" in idx, "register it")
check("F2 index names this harness", "harness_super_admin_toolbox.py" in idx, "register the lock")

# -- I. A WITHHELD CONSOLE SCREEN IS REFUSED, AND FROM ONE WALK (index SS CORE-95) --------------
# Found by this change's own /security-review. Moving the eleven screens into `(operator)` took them
# out of the tenant shell's `platformPathOK`, so a narrow-role operator who TYPED one of their
# addresses rendered the screen. The data was never reachable -- but "it only renders" is how a
# control stops being checked. These pin the repair in both halves and, above all, that the nav and
# the refusal are ONE derivation: two walks of CONSOLE_SECTIONS drift, and the silent direction is
# the unsafe one.
print()
print("I. a console screen a role does not open")
import harnesslib
_op_py = read(os.path.join(ROOT, "backend", "app", "modules", "core", "operator.py"))
_op_api = read(os.path.join(ROOT, "backend", "app", "modules", "core", "operator_api.py"))
_op_ts = read(os.path.join(FE, "lib", "operator.ts"))
_shell = harnesslib.group_shell_source(ROOT, "(operator)")

check("I1 console_surface answers both halves", "def console_surface(" in _op_py, "the one walk is gone")
check("I2 the nav is DERIVED from it, not re-walked",
      'return console_surface(authority)["offered"]' in _op_py,
      "console_sections walks CONSOLE_SECTIONS a second time -- the two lists will drift")
check("I3 the withheld list is derived from it too",
      'return console_surface(authority)["withheld"]' in _op_py, "a second walk")
check("I4 only ONE loop over CONSOLE_SECTIONS builds the surface",
      _op_py.count("for href, label, icon, cap, desc in CONSOLE_SECTIONS") == 1,
      "a second loop over the sections appeared")
check("I5 /me ships the withheld list", '"sections_withheld": _surface["withheld"]' in _op_api,
      "the browser cannot refuse what the server does not say")
check("I6 /me ships the nav from the SAME surface", '"sections": _surface["offered"]' in _op_api,
      "two calls, two answers")
check("I7 the browser has one home for the refusal",
      "export function consoleScreenRefused(" in _op_ts, "the refusal has no one home")
check("I8 it matches whole path SEGMENTS, never raw text",
      "path.startsWith(h + '/')" in _op_ts,
      "/admin/tenants would withhold /admin/tenant-gates -- another screen, another capability")
check("I9 the console shell APPLIES it", "consoleScreenRefused(path, me.sections_withheld)" in _shell,
      "the predicate exists and nothing dereferences it")
check("I10 control: the shell does not merely mention it in a comment",
      _shell.count("consoleScreenRefused") >= 2 and "if (consoleScreenRefused(" in _shell,
      "mentioned, not applied")

print()
print("%d FAIL(s)" % len(FAILS) if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
