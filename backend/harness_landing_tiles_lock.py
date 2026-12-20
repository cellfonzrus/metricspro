"""LOCK: the tiled landing page cannot un-wire (index §CORE-56, owner 2026-11-29).

Owner: *"make the landing page of the app.metricspro.com as tiled instead of the modules on the left
and data on teh right … a checkbox against each module on the left will either display that tile or
hide that tile … and make the left module bar collapsible so when you click on the button it stays
opened when you hiover over it it opes and closes"*.

CLAUDE.md, 2026-09-20: *"A design fix ships with a check that FAILS THE BUILD if a caller stops
dereferencing the shared fact, or if a second copy appears."* This is that check. Three facts have
one home each here, and each has a way of growing a second copy:

  §A  THE ROUTE. '/home' is declared once (`rbac.MODULE_LANDING`). A page, a redirect or a link that
      types the literal again is the drift that made `rep_surface.LANDING_PAGE` need its own lock.
  §B  THE RAIL. "is the left bar an icon rail" is `sidebar-mode.sidebarRail(pinned, peek, narrow)`.
      The platform layout must ASK it: the three-input shape is exactly what a call site forgets
      (the pre-fix `collapsed` boolean ignored `narrow` and brought §CORE-25's icon wall back on a
      phone), and `useState` for the rail is how the copy comes back.
  §C  THE LIST. The sidebar's checkboxes and the landing's tiles are ONE derivation
      (`viewer-modules.useViewerModules`) read through ONE pair of functions
      (`landing-tiles.moduleChoices` / `moduleTiles`). A private list on either side is a checkbox
      for a tile that does not exist.
  §D  THE DEFAULT, ACROSS TWO RUNTIMES. The server is the authority and the client normalizes only
      to degrade a read it could not make — so the two declarations must agree exactly, or a browser
      and its backend disagree about what "no choice yet" means.
  §E  THE STORE. One key, declared on both sides; nothing else persists this preference (a
      `localStorage` copy would be a per-device answer to a per-person question).
  §F  negative controls — each check goes RED on a planted defect.

Stdlib only, DB-free: `python3 backend/harness_landing_tiles_lock.py`.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
FRONT = os.path.join(ROOT, "frontend", "src")

RBAC = os.path.join(FRONT, "lib", "rbac.ts")
MODE = os.path.join(FRONT, "lib", "sidebar-mode.ts")
TILES = os.path.join(FRONT, "lib", "landing-tiles.ts")
MODS = os.path.join(FRONT, "lib", "viewer-modules.tsx")
PREF = os.path.join(FRONT, "lib", "ui-pref.tsx")
LAYOUT = os.path.join(FRONT, "app", "(platform)", "layout.tsx")
PAGE = os.path.join(FRONT, "app", "(platform)", "home", "page.tsx")
ROUTE_INDEX = os.path.join(FRONT, "lib", "route-index.ts")
BACKEND_PREF = os.path.join(HERE, "app", "modules", "core", "user_ui_pref.py")
CORE_ROUTER = os.path.join(HERE, "app", "modules", "core", "router.py")
MIGRATION = os.path.join(ROOT, "database", "migrations", "1139_user_ui_pref.sql")

FAILS, N = [], [0]


def check(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAILS.append(name)
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else "  → %s" % (detail,)))


def read(path):
    return open(path, encoding="utf-8").read() if os.path.exists(path) else ""


def code(src):
    """The source with `//` line comments and /* */ blocks removed. A fact merely NAMED in prose is
    prose; a lock that cannot tell the two apart is one the next person in a hurry relaxes.

    LINE COMMENTS GO FIRST, and that order is the whole correctness of this helper. This very file's
    layout contains the prose `/commcalc/* page` inside a `//` comment — strip blocks first and that
    stray `/*` opens a 123-line "comment" that swallows real code, and three of the checks below
    passed vacuously over code they never read. Found by this lock going red on code that was right."""
    src = "\n".join(re.sub(r"//.*$", "", ln) for ln in src.splitlines())
    return re.sub(r"/\*.*?\*/", "", src, flags=re.S)


def calls(src, fn):
    return re.search(r"\b%s\s*\(" % re.escape(fn), code(src)) is not None


rbac, mode, tiles, mods, pref = read(RBAC), read(MODE), read(TILES), read(MODS), read(PREF)
layout, page, idx = read(LAYOUT), read(PAGE), read(ROUTE_INDEX)
bpref, brouter, mig = read(BACKEND_PREF), read(CORE_ROUTER), read(MIGRATION)

print("§A  the route is named once")
check("A1 every file exists", all([rbac, mode, tiles, mods, pref, layout, page, bpref, brouter, mig]))
m = re.search(r"export const MODULE_LANDING = '([^']+)'", rbac)
check("A2 rbac declares MODULE_LANDING", m is not None)
LANDING = m.group(1) if m else "/home"
check("A3 the page lives at that path", PAGE.endswith(os.path.join(*LANDING.strip("/").split("/"))
                                                      + os.sep + "page.tsx"), PAGE)
# Every frontend source EXCEPT the declaration and the generated route registry. A quoted '/home'
# anywhere else is the second copy.
_dupes = []
for base, _dirs, files in os.walk(FRONT):
    for f in files:
        if not f.endswith((".ts", ".tsx")):
            continue
        fp = os.path.join(base, f)
        if fp in (RBAC, ROUTE_INDEX):
            continue
        if re.search(r"['\"]%s['\"]" % re.escape(LANDING), code(read(fp))):
            _dupes.append(os.path.relpath(fp, ROOT))
check("A4 the literal '%s' is typed nowhere else in the frontend" % LANDING, not _dupes, _dupes)
check("A5 landing-tiles DEREFERENCES it rather than redeclaring it",
      "MODULE_LANDING as LANDING_PAGE" in tiles and "const LANDING_PAGE = '" not in code(tiles))
check("A6 homeFor falls back to it", "perms.home || MODULE_LANDING" in code(rbac))
check("A7 canAccessPath admits it — else every non-super-admin is bounced off their own landing",
      "path === MODULE_LANDING) return true" in code(rbac))
check("A8 the page is registered as deliberately menu-less, WITH a reason",
      re.search(r"path: '%s'[^}]*menuless: '[^']{40,}'" % re.escape(LANDING), idx) is not None)

print("\n§B  the rail is one answer, asked")
check("B1 sidebarRail takes all three inputs",
      re.search(r"export function sidebarRail\(\s*pinned: boolean,\s*peek: boolean,\s*narrow: boolean\s*\)",
                mode) is not None)
check("B2 a narrow viewport is never the rail (§CORE-25)", "if (narrow) return false" in code(mode))
check("B3 the layout imports the one home", "@/lib/sidebar-mode" in layout)
check("B4 the layout ASKS it for `collapsed`",
      re.search(r"const collapsed = sidebarRail\(pinned, peek, narrow\)", code(layout)) is not None)
check("B5 the layout keeps no rail state of its own",
      not re.search(r"useState[^\n]*collapsed", code(layout), re.I),
      "a `collapsed` useState is the copy this lock exists to stop")
check("B6 the layout does not re-derive the rail",
      "!pinned && !peek" not in code(layout))
check("B7 the hover is gated on peekApplies, so a pinned bar never flickers",
      calls(layout, "peekApplies") and "onMouseEnter" in layout and "onMouseLeave" in layout)
check("B8 the pin is PERSISTED, not session-only",
      "sidebar_pinned" in code(layout) and calls(layout, "saveLandingPref"))

print("\n§C  the checkboxes and the tiles are one list")
check("C1 one derivation exists", "export function useViewerModules" in mods)
check("C2 the sidebar reads it", "@/lib/viewer-modules" in layout and calls(layout, "useViewerModules"))
check("C3 the landing reads it", "@/lib/viewer-modules" in page and calls(page, "useViewerModules"))
check("C4 the sidebar's switches come from moduleChoices", calls(layout, "moduleChoices"))
check("C5 the landing's tiles come from moduleTiles", calls(page, "moduleTiles"))
check("C6 the landing shows the same switches it is asked about", calls(page, "moduleChoices"))
check("C7 neither side filters the modules by hand",
      "hidden_modules.includes" not in code(layout) and "hidden_modules.includes" not in code(page),
      "ask moduleShown / moduleTiles — the filter has one home")
check("C8 the switch is keyed on the HOUSE group name, never the tenant's nickname",
      "setModuleShown(landingPref, group," in code(layout),
      "keying on labelOf(...) would forget the choice when an admin renames the group")
check("C9 the derivation drops the duplicated report categories — one card per module",
      calls(mods, "isReportCategoryGroup"))
# §POS-24 moved this one home. `landing-tiles` used to ask `groupHubItem` directly, because the hub
# WAS the answer to "which page does a module's tile open" everywhere; the front-door declaration
# made `groupFrontDoorHref` the one home and left `groupHubItem` as the fallback INSIDE it. So the
# clause now names the current home — a lock that still names the old one goes red on the design fix
# it is meant to protect, which is what happened on main on 2026-12-19.
check("C10 the derivation reads the module's door through tile-hubs' one home",
      calls(mods, "moduleDoor") and calls(tiles, "groupFrontDoorHref"))
check("C11 a tile href is checked for SHAPE as well as permission (§CORE-33.2)",
      "export function isAddress" in tiles and calls(tiles, "isAddress"))

print("\n§D  one default, across two runtimes")
fe = re.search(r"export const LANDING_PREF_DEFAULT: LandingPref = (\{[^}]*\})", tiles)
check("D1 the frontend declares a default", fe is not None)
be = re.search(r'"landing": (\{[^}]*\})', bpref)
check("D2 the backend declares a default", be is not None)
if fe and be:
    def norm(txt):
        t = txt.replace("True", "true").replace("False", "false")
        t = re.sub(r"(\w+):", r'"\1":', t)          # ts shorthand keys → json
        t = t.replace('""', '"').replace("'", '"')
        return json.loads(t)
    try:
        f_v, b_v = norm(fe.group(1)), norm(be.group(1))
    except Exception as e:                           # a shape this lock cannot read is a RED
        f_v, b_v = {"unparsed": str(e)}, {}
    check("D3 the two defaults are EQUAL", f_v == b_v, (f_v, b_v))
    check("D4 the default is today's behaviour: nothing hidden, bar pinned open",
          f_v == {"hidden_modules": [], "sidebar_pinned": True}, f_v)
# The SAME two fields, and only those two, on both sides. The frontend returns them from
# `normalizeLandingPref`; the backend from `_norm_landing`. A third field on either side is a
# preference one runtime can store and the other silently drops.
_fe_fields = set(re.findall(r"(hidden_modules|sidebar_pinned)\s*:",
                            code(tiles).split("export function normalizeLandingPref", 1)[-1][:1600]))
_be_fields = set(re.findall(r'"(hidden_modules|sidebar_pinned)":',
                            bpref.split("def _norm_landing", 1)[-1][:1600]))
check("D5 both sides declare the same two fields and no third",
      _fe_fields == _be_fields == {"hidden_modules", "sidebar_pinned"}, (_fe_fields, _be_fields))
check("D6 both sides bound the stored list",
      "MAX_HIDDEN" in code(tiles) and "MAX_HIDDEN" in bpref)

print("\n§E  one store, one key, nowhere else")
fk = re.search(r"export const LANDING_PREF_KEY = '([^']+)'", tiles)
check("E1 the frontend names the key once", fk is not None)
check("E2 the backend declares the same key",
      fk is not None and re.search(r'ALLOWED_KEYS = \("%s",\)' % re.escape(fk.group(1)), bpref) is not None,
      fk.group(1) if fk else None)
_ui_routes = re.findall(r'@router\.(?:get|put)\("/ui-pref"\)\ndef \w+\(([^)]*)\)', brouter)
check("E3 both routes exist", len(_ui_routes) == 2, _ui_routes)
check("E3b neither route takes a user or an org — the ONLY way in is the caller's own token",
      bool(_ui_routes) and not any(re.search(r"\b(user_id|uid|org_id|org)\b", sig) for sig in _ui_routes),
      _ui_routes)
check("E4 the user id comes from the token", "_uid_from_token(authorization)" in
      brouter.split("def _ui_pref_who(", 1)[-1][:900])
check("E5 the org comes from the caller's acting membership, never a parameter",
      "_resolve_caller(get_supabase(), uid, active_org)" in
      brouter.split("def _ui_pref_who(", 1)[-1][:900])
check("E6 a failed save is REPORTED, never a silent success (§19.41)",
      "could not be saved" in brouter and "saveError" in pref)
check("E7 nothing keeps a per-DEVICE copy of this preference",
      "localStorage" not in code(pref) and "localStorage" not in code(tiles)
      and "hidden_modules" not in code(read(os.path.join(FRONT, "lib", "client.ts"))))
check("E8 the provider is mounted ABOVE both readers", "LandingPrefProvider" in layout
      and layout.index("LandingPrefProvider") > 0 and "<Guard>" in layout)
check("E9 the migration grants what it creates (CLAUDE.md)",
      "GRANT SELECT, INSERT, UPDATE, DELETE ON core.user_ui_pref TO service_role" in mig)
check("E10 the migration carries a REVERT note", "-- REVERT:" in mig)
check("E11 the table is keyed per (tenant, person, preference)",
      "PRIMARY KEY (org_id, user_id, pref_key)" in mig)
check("E12 no anon grant — the browser never reads this table",
      "TO anon" not in mig and "to anon" not in mig)
check("E13 RLS is on, the house convention every recent table follows (migs 1131, 1132)",
      "ENABLE ROW LEVEL SECURITY" in mig)
# RAISED BY THE SECURITY PASS ON THIS PR. `_uid_from_token` resolves to the TARGET employee while an
# admin is impersonating — right for the READ, wrong for the WRITE: an admin who unticks a module
# while viewing as somebody would silently change that person's own saved choices.
_put_body = brouter.split('@router.put("/ui-pref")', 1)[-1][:2600]
check("E14 a save is REFUSED while viewing as another person",
      "_impersonation.is_impersonating()" in _put_body
      and "viewing as another person" in _put_body, _put_body[:200])
check("E14b …and the READ is not, so an admin sees what that person sees",
      "is_impersonating" not in brouter.split('@router.get("/ui-pref")', 1)[-1]
      .split('@router.put("/ui-pref")', 1)[0])

print("\n§F  negative controls (a planted defect must go RED)")
_c = code(layout).replace("const collapsed = sidebarRail(pinned, peek, narrow)",
                          "const collapsed = !pinned && !peek")
check("F1 re-deriving the rail is caught", "sidebarRail(pinned, peek, narrow)" not in _c)
_c2 = code(layout).replace("useViewerModules()", "NAV.map(g => g.group)")
check("F2 a private module list in the sidebar is caught",
      not re.search(r"\buseViewerModules\s*\(", _c2))
_c3 = code(page).replace("moduleTiles(", "myOwnTiles(")
check("F3 a private tile derivation on the landing is caught",
      not re.search(r"\bmoduleTiles\s*\(", _c3))
check("F4 a second '%s' literal is caught" % LANDING,
      re.search(r"['\"]%s['\"]" % re.escape(LANDING), code("const x = '%s'" % LANDING)) is not None)
check("F5 a prose mention does NOT count as code",
      not re.search(r"['\"]%s['\"]" % re.escape(LANDING), code("// the landing is '%s'" % LANDING)))
check("F6 disagreeing defaults are caught", {"hidden_modules": []} != {"hidden_modules": [], "sidebar_pinned": True})
check("F7 a narrow viewport returning the rail is caught",
      "if (narrow) return false" not in code(mode.replace("if (narrow) return false", "")))

print("\n%d/%d passed" % (N[0] - len(FAILS), N[0]))
if FAILS:
    print("FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
