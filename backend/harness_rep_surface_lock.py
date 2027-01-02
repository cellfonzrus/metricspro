"""LOCK — the individual contributor's reach stays ONE declaration, and the API stays the one that
enforces it. Stdlib only, static on purpose: an ABSENT gate compiles, renders and ships, so neither
`tsc` nor a test run can see a caller that simply stopped asking.

OWNER (2026-11-04): *"Manan was able to go past it and also see the adjustment hours … fix the
permissions accordingly — this is universal across the board."*

WHY A LOCK AT ALL (CLAUDE.md, "A fix is a DESIGN fix"): the registry-written-but-not-wired failure
has happened in this repo three times (index §19.18). The fix here is only a fix while
  · `backend/app/core/rep_surface.py` is the ONLY list of what an employee may reach,
  · the four person-writes keep dereferencing `require_person_write`,
  · `lib/rbac.ts` keeps reading the SERVER's list instead of holding its own, and
  · the API gate stays installed and stays unconditional.
Each of those is a line below, with a negative control that proves the line can actually go red.

    python3 backend/harness_rep_surface_lock.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
# This lock reads source TEXT for most of its checks. It also IMPORTS the declaration, for the one
# fact a text search must never re-derive: the address of a page-grammar pattern (`tile_page`). A
# private copy of that conversion in this very file is why the 2026-11-27 tile 404 shipped green.
from app.core import rep_surface as _rs                     # noqa: E402
P = F = 0


def check(name, cond, detail=""):
    global P, F
    if cond:
        P += 1
        print(f"  PASS  {name}")
    else:
        F += 1
        print(f"  FAIL  {name}" + (f" — {detail}" if detail else ""))


def ctl(name, cond, detail=""):
    """A negative control: the rule above it must be able to go RED."""
    check("CONTROL " + name, cond, detail)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()



def code_only(src, lang="py"):
    """What actually executes: comments and docstrings removed. A rule must never be satisfied — or
    broken — by prose that merely EXPLAINS the defect."""
    if lang == "py":
        src = re.sub(r'"""(?:.|\n)*?"""', "", src)
        return "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    src = re.sub(r"/\*(?:.|\n)*?\*/", "", src)
    return "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("//"))


RS = read("backend", "app", "core", "rep_surface.py")
RBAC = read("frontend", "src", "lib", "rbac.ts")
MAIN = read("backend", "app", "main.py")
TM = read("backend", "app", "core", "tenant_middleware.py")
SO = read("backend", "app", "modules", "storeops", "router.py")
HR = read("backend", "app", "modules", "hr", "router.py")
CORE = read("backend", "app", "modules", "core", "router.py")
DL = read("backend", "app", "modules", "storeops", "dropoff_label_api.py")

# ── 1. ONE DECLARATION ───────────────────────────────────────────────────────────────────────────
print("\n1. the declaration is the only list")
check("1a the declaration exists and declares the surfaces", "SURFACES = (" in RS)
check("1b it declares the landing", bool(re.search(r'^LANDING_PAGE = "', RS, re.M)))
LANDING = re.search(r'^LANDING_PAGE = "([^"]+)"', RS, re.M).group(1)
fe_landing = re.search(r"export const REP_LANDING = '([^']+)'", RBAC)
check("1c the frontend names the same landing route", fe_landing and fe_landing.group(1) == LANDING,
      f"{fe_landing and fe_landing.group(1)} vs {LANDING}")
ctl("1c can go red", "REP_LANDING = '/not-the-landing'" not in RBAC)
check("1d the frontend holds NO page list of its own — it reads the server's",
      "repPages(perms)" in RBAC and "perms.rep_surface.pages" in RBAC)
# The one literal still in rbac.ts is the LEGACY self branch (an older backend sends no payload). It
# must stay inside that branch and nothing else may read it.
legacy = re.search(r"if \(scope === 'self'\) \{(.*?)\n  \}", RBAC, re.S)
RBAC_CODE = code_only(RBAC, "ts")
check("1e the only SELF_ALLOWED literal is inside the legacy branch",
      RBAC_CODE.count("SELF_ALLOWED") == 2 and legacy and "SELF_ALLOWED" in legacy.group(1)
      and RBAC_CODE.count("const SELF_ALLOWED = [") == 1,
      f"{RBAC_CODE.count('SELF_ALLOWED')} mentions in code")
ctl("1e can go red", RBAC.count("const SELF_ALLOWED = [") == 1)
check("1f no second employee-page list anywhere in the frontend lib",
      "REP_ALLOWED" not in RBAC and "EMPLOYEE_PAGES" not in RBAC)

# ── 2. THE PREFIX HOLE STAYS SHUT ────────────────────────────────────────────────────────────────
print("\n2. the prefix hole")
HOLE = "path.startsWith(it.href + '/')) && canSeeItem"
check("2a the parent-prefix widening appears ONCE and only in the legacy branch",
      RBAC.count(HOLE) == 1 and legacy and HOLE in legacy.group(1), f"{RBAC.count(HOLE)}")
ctl("2a can go red", RBAC.count(HOLE) == 1)
CAP = RBAC[RBAC.index("export function canAccessPath"):RBAC.index("export function homeFor")]
check("2b canAccessPath asks the confinement BEFORE the scope ladder",
      CAP.index("if (repConfined(perms)) return repPageAllowed(perms, path)")
      < CAP.index("const scope = perms.scope || 'all'"))
check("2c canSeeItem asks it too, so the menu and the guard cannot disagree",
      "if (repConfined(perms)) return repPageAllowed(perms, item.href)" in RBAC)
check("2d the confined answer is CLOSED — it returns the predicate, never `|| something`",
      not re.search(r"repConfined\(perms\)\)\s*return repPageAllowed\([^)]*\)\s*\|\|", RBAC))
check("2e a page's scope restriction binds one segment deeper (the governing nav item)",
      "const gov = governingNavItem(path)" in RBAC and "export function governingNavItem" in RBAC)
SUB = "/" + "**"
check("2f the page grammar is mirrored, not reinvented — both sides know the subtree marker and "
      "the carve-out",
      "REP_SUBTREE = '/' + REP_STAR + REP_STAR" in RBAC and f'SUBTREE = "{SUB}"' in RS
      and "page_except" in RBAC and "page_except" in RS)
check("2g the frontend never spells the subtree marker as one literal, nor its two stars as one — a "
      "plain text scan reads the first as the start of a block comment and the second as a filename "
      "glob, and THREE source-text locks read this file one of those two ways",
      ("'" + SUB + "'") not in RBAC and ('"' + SUB + '"') not in RBAC
      and "'" + "**" + "'" not in RBAC and '"' + "**" + '"' not in RBAC)

# ── 3. THE API GATE IS INSTALLED AND UNCONDITIONAL ───────────────────────────────────────────────
print("\n3. the API gate")
check("3a the middleware exists", "class RepSurfaceMiddleware" in TM)
check("3b it is registered in main.py", "app.add_middleware(RepSurfaceMiddleware)" in MAIN)
check("3c it is registered AFTER TenantScopeMiddleware ⇒ OUTER of it",
      MAIN.index("app.add_middleware(RepSurfaceMiddleware)")
      > MAIN.index("app.add_middleware(TenantScopeMiddleware)"))
mw = code_only(TM[TM.index("class RepSurfaceMiddleware"):])
check("3d it is NOT gated behind MULTI_TENANT_ENFORCE — a permission fix behind another flag is "
      "the browser-only gate with an env variable in front of it",
      "MULTI_TENANT_ENFORCE" not in mw and "_enabled()" not in mw)
ctl("3d can go red", "_enabled()" in code_only(TM))          # the flag IS read elsewhere in this file
check("3e it dereferences THE declaration and derives nothing itself",
      "rep_surface as _rs" in mw and "_rs.api_allowed(path, method)" in mw)
check("3f it asks the declaration BEFORE any identity work (a declared path costs no I/O)",
      mw.index("_rs.api_allowed") < mw.index("_resolve_identity"))
check("3g the acting tenant is the login's own membership, never the caller's org_id string",
      "_pick_active_org(member_orgs, default_org, requested)" in mw and "org_id" not in mw)
check("3h who is confined is THE one answer, not a second derivation",
      "role_is_self_scoped" in TM and "_rep_surface_refusal" in mw)
check("3i it fails OPEN on anything unexpected (★ NO LOCKOUT ★)",
      mw.count("return await self.app(scope, receive, send)") >= 6 and "except Exception" in mw)
check("3j the break-glass exists", "REP_CONFINE" in TM)
check("3k the refusal carries its own code so a client can tell it apart",
      '"code": "not_your_access"' in TM)

# ── 4. THE FOUR PERSON-WRITES STAY WIRED ─────────────────────────────────────────────────────────
print("\n4. the person-writes")
check("4a the gate is defined ONCE", SO.count("def require_person_write") == 1
      and SO.count("def person_write_allowed") == 1)
check("4b it dereferences the §14w one home and derives no span of its own",
      "schedule_emp_ids(authorization, org_id)" in
      SO[SO.index("def person_write_allowed"):SO.index("def require_person_write")])
# 4c THE ONE HOME for "this act is a manager's". Extracted 2026-11-20 from the `manager_only`
# branch, because the first act that needed it was not about a person at all (a tenant DECLARING a
# drop-off label type), and passing that through `require_person_write` would have refused managers
# too — so a copy of the role test would have appeared beside it. Both halves are pinned: the one
# home asks the self-scope answer, and `require_person_write` dereferences the one home.
def body_of(src, name):
    """One top-level function's text, from its `def` to the next one. A CHARACTER WINDOW was used
    here before and it is the wrong tool: it silently stops at an arbitrary offset, so a docstring
    that grows moves the thing being pinned out of view and the check goes red for no reason the
    reader can see (it did, 2026-11-20). The function's own extent is the honest boundary, and a
    stricter one — nothing from the NEXT function can satisfy a check about this one."""
    i = src.index("def %s(" % name)
    nxt = re.search(r"^(?:def |class |@)", src[i + 4:], re.M)
    return src[i: i + 4 + nxt.start()] if nxt else src[i:]


_RNIC = "def require_not_individual_contributor"
check("4c manager authority is THE self-scope answer, not a role-name list, asked in ONE place",
      SO.count(_RNIC) == 1
      and "role_is_self_scoped(org_id," in body_of(SO, "require_not_individual_contributor"))
check("4c2 require_person_write dereferences that one home rather than re-spelling the role test",
      "require_not_individual_contributor(authorization, org_id, what)" in
      body_of(SO, "require_person_write")
      and "role_is_self_scoped" not in body_of(SO, "require_person_write"))
check("4c3 the label-type writes ask it too, so the rep_surface carve-out is not the only gate",
      "require_not_individual_contributor" in DL and _RNIC not in DL
      and '_require_manager_act(authorization, org_id, "Declaring a label type")' in DL
      and '_require_manager_act(authorization, org_id, "Retiring a label type")' in DL)
check("4c4 …and the route that asks takes an authorization header to ask with",
      "def retire_profile(profile_id: str, authorization: str = Header(default=\"\")" in DL)
WIRED = {
    "add_manual_hours": (SO, 'require_person_write(authorization, org_id, employee_id, "Adjusting hours", manager_only=True)'),
    "delete_manual_hours": (SO, '"Removing an hours adjustment", manager_only=True'),
    "create_time_off": (SO, '"Filing time off"'),
    "create_shift_swap": (SO, '"Raising a shift swap"'),
    # The ANSWER to each ask, gated by the security pass on this change (2026-11-04). The grant was
    # on the collection; these live below it and had no authority of their own.
    "update_time_off": (SO, '"Answering a time-off request", manager_only=True'),
    "update_shift_swap": (SO, '"Answering a shift swap", manager_only=True'),
    "reconcile_timeoff_duplicates": (SO, "mgr = _require_manager(authorization, org_id)"),
    "onboarding_for_employee": (HR, '"Opening onboarding paperwork"'),
    "onboarding_set_profile": (HR, '"Changing onboarding paperwork"'),
}
for fn, (src, needle) in WIRED.items():
    check(f"4- {fn} still dereferences the gate", needle in src, "it stopped asking")
    check(f"4- {fn} takes an authorization header to ask with",
          bool(re.search(rf"def {fn}\(.*?authorization", src, re.S | re.M)))
# DECLARED, not counted: a route that stops being manager-only — or a new one that quietly becomes
# manager-only — names itself here. (A bare count went blind to exactly that; same lesson as
# harness_subject_set_lock.py.)
MANAGER_ONLY = {"Adjusting hours", "Removing an hours adjustment",
                "Answering a time-off request", "Answering a shift swap",
                # Added by the 2026-11-27 security pass (§STOREOPS-07.8). Both are acts ABOUT a
                # person that an individual contributor must not perform even on THEMSELVES:
                # setting withholding changes what comes out of a paycheck, and a rep writing their
                # own shift is the same shape as a rep adjusting their own hours — the thing the
                # owner stopped. Neither is an ASK, so §4f is untouched.
                "Changing payroll tax settings", "Creating a shift"}
_mo = set(re.findall(r'"([^"]+)", manager_only=True', SO))
check("4d the manager-only writes are exactly the declared set — the ask-for-yourself writes are "
      "NOT manager-only, or an employee could not ask",
      _mo == MANAGER_ONLY,
      "only in code: %s / only in this lock: %s" % (sorted(_mo - MANAGER_ONLY),
                                                    sorted(MANAGER_ONLY - _mo)))
ctl("4d can go red", "manager_only=True" in SO)
check("4f the ASK is never manager-only — a confined employee must be able to raise one",
      "'\"Filing time off\", manager_only" not in SO
      and '"Filing time off", manager_only' not in SO
      and '"Raising a shift swap", manager_only' not in SO)
check("4e the import reaches HR from the one home, not a copy",
      "require_person_write" in HR and "def require_person_write" not in HR)

# ── 4g. A GRANT ON A COLLECTION IS NOT A GRANT ON ITS MEMBERS ────────────────────────────────────
# The security pass on this very change found the first draft granting whole API prefixes for every
# method, so the POST that ASKS for time off also carried the PATCH that APPROVES it. The carve-out
# is the fix; these pin that it cannot quietly stop being asked, and that its grammar stays the one
# that makes sense for a member (strictly BELOW the collection, unlike a page subtree).
print("\n4g the API carve-out")
check("4g1 the declaration carves manager routes out of its granted prefixes",
      '"api_except"' in RS and "def api_exceptions" in RS)
check("4g2 the carve-out is asked FIRST in api_allowed, before any grant can answer",
      re.search(r"def api_allowed.*?api_except_matches.*?universal_for\(", RS, re.S) is not None)
check("4g3 …and in surface_for_api too, so a trace never names a surface the gate refuses",
      re.search(r"def surface_for_api.*?api_except_matches", RS, re.S) is not None)
check("4g4 a member carve-out is STRICTLY below its collection — carving the approve must not "
      "refuse the ask",
      "def _api_except_matches" in RS
      and 'return p.startswith(_norm(e[: -len(SUBTREE)]) + "/")' in RS)
API_EXCEPT = {
    "/api/v1/storeops/timeclock/attendance-config", "/api/v1/storeops/timeclock/geo-config",
    "/api/v1/storeops/timeclock/face-config", "/api/v1/storeops/timeclock/face-retention/**",
    "/api/v1/storeops/timeclock/lunch-config", "/api/v1/storeops/timeclock/permissions/**",
    "/api/v1/storeops/timeclock/force-clockout/**",
    "/api/v1/storeops/time-off/**", "/api/v1/storeops/shift-swaps/**",
    "/api/v1/storeops/shift-extensions/**",
    # The two helpdesk carve-outs are GONE as of 2026-11-27 (§CORE-33.6) and must not come back:
    # the grant they carved — the whole `/api/v1/helpdesk` module, every method — was replaced by the
    # ticket routes plus a read of the form's vocabulary. Carving what was never granted is "a
    # comment pretending to be a gate", and that carve-out was also REFUSING `/config/bootstrap`,
    # which all three employee screens fetch on mount. See 4g7.
    "/api/v1/closing/row/**", "/api/v1/chat/admin/**",
    # 2026-11-20: a tenant's drop-off label DECLARATIONS. The rescue was opened to a confined
    # employee; retiring one of the organisation's declarations was not.
    "/api/v1/storeops/dropoff-label/profiles/**",
    # 2026-12-19 (§POS-23): the till is granted to a confined rep, and these three are what a
    # cashier's grant must NOT carry. A sale that is already rung is a manager's business — amending
    # it moves what a customer owes and voiding it stops them owing it, and both have their own
    # authority checks (§POS-12, §POS-17). `/customers/**` carries the PII reveal and the W-9
    # override. `/register/close/**` is carved so no route mounted under the close tomorrow inherits
    # a cashier's grant.
    "/api/v1/pos/sales/{sale_id}/**", "/api/v1/pos/customers/**",
    "/api/v1/pos/register/close/**",
}
_ae = {m for grp in re.findall(r'"api_except":\s*\(([^)]*)\)', RS)
       for m in re.findall(r'"([^"]+)"', grp)}
check("4g5 the carved routes are exactly the declared set",
      _ae == API_EXCEPT,
      "only in code: %s / only in this lock: %s" % (sorted(_ae - API_EXCEPT),
                                                    sorted(API_EXCEPT - _ae)))
check("4g6 the closing grant is NAMED routes, not the whole /closing prefix (which carried every "
      "tender, cash, deposit and sweep config write)",
      '"api": ("/api/v1/closing/row", "/api/v1/closing/envelope-photo",' in RS
      and '"api": ("/api/v1/closing",)' not in RS)
# 4g7 — THE HELPDESK IS GRANTED BY WHAT ITS SCREENS CALL (§CORE-33.6). The settings screen is still
# carved out on the PAGE side; on the API side the module prefix is no longer granted at all, so the
# settings writes, the agent console and the manager stats are refused by default deny rather than by
# a carve-out. The form's own vocabulary is a READ, which is what the employee screens were missing.
check("4g7 the helpdesk settings screen is refused on BOTH sides",
      "/helpdesk/settings" in RS
      and '"api": ("/api/v1/helpdesk",)' not in RS
      and '"api": ("/api/v1/helpdesk/tickets",)' in RS
      and not _rs.api_allowed("/api/v1/helpdesk/config/settings", "PUT")
      and not _rs.api_allowed("/api/v1/helpdesk/config/categories", "GET")
      and not _rs.api_allowed("/api/v1/helpdesk/support/queue", "GET")
      and not _rs.api_allowed("/api/v1/helpdesk/stats/dashboard", "GET"))
check("4g7b …and the ticket form's vocabulary is granted read-only",
      _rs.api_allowed("/api/v1/helpdesk/config/bootstrap", "GET")
      and not _rs.api_allowed("/api/v1/helpdesk/config/bootstrap", "POST"))


# ── 5. /me SERVES THE SAME DECLARATION ───────────────────────────────────────────────────────────
print("\n5. /me")
check("5a /me builds the payload from the one home", "rep_surface as _rs" in CORE
      and "_rs.viewer_payload(" in CORE)
check("5b it reuses the self-scope answer already computed, with no second read",
      "_rs.viewer_payload(_is_self," in CORE)
check("5c nothing else in the backend builds that payload",
      sum(1 for _ in re.finditer(r"viewer_payload\(", RS)) == 1
      and "def viewer_payload" in RS)

# ── 6. EVERY DECLARED PAGE IS A REAL PAGE ────────────────────────────────────────────────────────
print("\n6. the declared pages exist")
entries = [m for grp in re.findall(r'"pages":\s*\(([^)]*)\)', RS) for m in re.findall(r'"([^"]+)"', grp)]
entries += [m for grp in re.findall(r'"page_except":\s*\(([^)]*)\)', RS) for m in re.findall(r'"([^"]+)"', grp)]
# Declared, not counted: a page that leaves the declaration — or arrives in it — names itself here
# rather than sliding under a size floor. Index §CORE-33; the same rule harness_subject_set_lock.py
# enforces across every harness.
DECLARED_PAGES = {
    "/account/password/**",
    "/chat/**",
    "/closing/submit",
    "/commcalc/targets/action-plan",
    "/commcalc/targets/my",
    # The rep's own phone shelf and the counter device lookup, each its own page with its own tile
    # (owner 2026-11-27, §CORE-33.7). The shelf was a CARD on My targets and went with it when a
    # tenant switched that page off; the lookup is a page the UPS business type hides and the
    # wireless one does not, which is the whole of the owner's "not on the portal" / "missing from
    # Ali's dashboard" pair.
    "/commcalc/asset/my-shelf",
    "/commcalc/device-history",
    "/employee/**",
    "/helpdesk/**",
    "/helpdesk/dashboard",
    "/helpdesk/settings",
    "/my/**",
    # The employee's own schedule (owner 2026-11-27, §CORE-33.2). Already inside `/my/**`, and
    # declared on its OWN surface anyway because a tile's link is its surface's FIRST page — the
    # tile labelled "My schedule" used to open `/storeops/timeoff`, the time-off request form.
    "/my/schedule",
    # The rep's tier target (owner 2026-12-02, §COMMCALC-88) — "which tier am I on, and how many
    # more boxes reach the next one". Inside `/my/**` like the schedule, and declared on the TARGETS
    # surface anyway, beside the other half of the same question. Its API
    # (`/api/v1/commcalc/rep-tier-targets`) is granted in the same breath, which §6d1 enforces.
    "/my/targets",
    # THE TILL (owner ask 2026-12-19, §POS-23). EXACT, never `/pos/**`: `/pos` is a 20-screen
    # subsystem (vendors, purchase orders, the bulk importer, the settings, the reports) and the
    # cashier's grant is the register and nothing beside it.
    "/pos/sales",
    "/portal/**",
    "/storeops/dropoff-barcode",
    "/storeops/swaps",
    "/storeops/timeoff",
    "/training/**",
}
check("6a the declared pages are exactly the declared set",
      set(entries) == DECLARED_PAGES,
      "only in the code: %s / only in this lock: %s"
      % (sorted(set(entries) - DECLARED_PAGES), sorted(DECLARED_PAGES - set(entries))))
APP = os.path.join(ROOT, "frontend", "src", "app")


def _on_disk(route):
    rel = str(route or "").strip("/")
    return any(os.path.isfile(os.path.join(APP, pre, rel, "page.tsx"))
               for pre in ("(platform)", "", "(auth)"))


for e in sorted(set(entries)):
    # THE ADDRESS OF A PATTERN HAS ONE HOME, and this lock dereferences it rather than carrying its
    # own slice of the pattern. That private copy is why the 404 of 2026-11-27 shipped green:
    # this lock knew a
    # pattern is not an address and `tiles()` did not, so the pages all existed on disk while the
    # tiles linked to patterns of them.
    route = _rs.tile_page(e)
    check(f"6- {e} has a page on disk", _on_disk(route), f"no page.tsx for {route}")

# ── 6c. A TILE'S LINK IS AN ADDRESS, NOT A PATTERN ───────────────────────────────────────────────
# The owner's report, 2026-11-27: a confined employee tapped "My commissions" and then "Clock in /
# out" on the landing and got the app's 404 — on NY Logistics, and on every tenant, because the tile
# published the permission pattern (`/employee/**`, `/my/**`) as its href. Three facts are pinned so
# it cannot return: every tiled surface DECLARES where it goes, that destination is navigable, and
# the browser is handed nothing it cannot open.
print("\n6c a tile's link is an address")
TILES = _rs.tiles()
check("6c1 every tiled surface declares its own destination",
      all(s.get("tile_page") for s in _rs.SURFACES if s.get("tile")),
      [s["key"] for s in _rs.SURFACES if s.get("tile") and not s.get("tile_page")])
check("6c2 THE 404: no tile publishes a pattern as its link",
      all(t["page"] and "*" not in t["page"] for t in TILES), [t["page"] for t in TILES])
for t in TILES:
    check(f"6c- the {t['key']} tile opens a real page", _on_disk(t["page"]),
          f"no page.tsx for {t['page']}")
check("6c3 …and every destination is one the gate admits",
      all(_rs.page_allowed(t["page"]) for t in TILES))
# A GRANTED PAGE WITH NO TILE IS UNREACHABLE (owner 2026-11-27, three reports in ten minutes). A
# confined employee has no menu row, so the tiles are the only way in: a surface that declares a page
# and no tile can be opened only by typing its address.
check("6c7 every surface that declares a page has a tile",
      [s["key"] for s in _rs.SURFACES if s["pages"] and not s.get("tile")] == [],
      [s["key"] for s in _rs.SURFACES if s["pages"] and not s.get("tile")])
check("6c4 the destination is DECLARED, never guessed from the first grant — no pages[0] fallback "
      "survives in the tile builder",
      'pages"][0]' not in RS.split("def tiles(")[1].split("\ndef ")[0])
check("6c5 the pattern → address conversion is ONE function the builder dereferences",
      RS.count("def tile_page(") == 1 and "tile_page(s[\"tile_page\"])" in RS)
ctl("6c5 can go red", "def tiles(" in RS)
MINE = open(os.path.abspath(__file__), encoding="utf-8").read()
# The forbidden spelling is assembled, never written, so this check cannot trip on itself.
_SLICE_COPY = "[" + ":-3" + "]"
check("6c6 and this lock keeps no second copy of it",
      MINE.count("_rs.tile_page(") >= 1 and _SLICE_COPY not in MINE)
ctl("6c6 can go red", _SLICE_COPY in "route = e" + _SLICE_COPY)
nav_hrefs = set(re.findall(r"href: '([^']+)'", RBAC))
check("6b the landing is registered in NAV, so it carries a page title like every other page",
      LANDING in nav_hrefs)

# ── 6d. A GRANTED PAGE MAY NOT CALL AN API THE GATE REFUSES ──────────────────────────────────────
# The owner, 2026-11-27, opening the tile that had just been added for him: *"on employee dashboard
# it shows Inventory aging could not be loaded (This is not part of your access. GET
# /api/v1/commcalc/my-shelf belongs to a manager screen…)"*. Same shape as the device lookup the day
# before (§CORE-33.3): THE BROWSER OFFERED WHAT THE API REFUSES. Granting the page is half a grant;
# the cards on it ask the server too, and a refused card is what the employee actually sees.
#
# So this walks every page a confined employee may open, reads the API paths its own code calls —
# comments stripped, `const BASE = "/api/v1/…"` templates expanded — and asks the gate itself. A
# refused call is a FAILED BUILD unless it is excused here BY NAME, with the reason the screen never
# makes it for this viewer. Four screens were already broken when this check was written (the shelf
# card, the ticket form's vocabulary, the time-off policy read, and the personnel roster two pages
# used as a name picker); each is a grant or a rewrite in this same change, not an excuse.
print("\n6d every API a granted page calls is granted")
PLAT = os.path.join(ROOT, "frontend", "src", "app", "(platform)")
# EXCUSED — a call the screen makes only for a viewer this is not. The reason is the point: an excuse
# without one is how a real refusal gets filed as noise.
API_EXCUSED = {
    "/api/v1/core/users": "the helpdesk Assignee roster, fetched only when `isAgent` (the ticket "
                          "page returns early for a requester)",
    "/api/v1/chat/admin/retention": "the chat retention purge, inside the admin-only control block",
    "/api/v1/storeops/dropoff-label/scans": "the audit list of everyone's rescues — manager only, "
                                            "and the page renders no list for a confined viewer",
    "/api/v1/storeops/dropoff-label": "the collection itself is never called; every call is a "
                                      "member of it (`${BASE}/read`, `${BASE}/barcodes`)",
    "/api/v1/core/training/scripts": "the recording scripts, fetched only inside `if (… canEdit)` "
                                     "on the scripts tab — production notes for whoever records "
                                     "the walk-throughs, never a thing an employee is shown "
                                     "(§CORE-122)",
}
_CALL = re.compile(r"/api/v1/[A-Za-z0-9/_.-]+")


def _page_files(route, subtree):
    """The files that render `route`: its own page/layout/components, plus — for a SUBTREE grant —
    the child routes the gate still admits. A carved-out child (`/helpdesk/settings`) is not this
    viewer's page, so its calls are not this viewer's calls."""
    base = os.path.join(PLAT, route.lstrip("/"))
    out = []
    if not os.path.isdir(base):
        return out
    for root, dirs, files in os.walk(base):
        rel = os.path.relpath(root, base)
        if rel != ".":
            parts = [p for p in rel.split(os.sep)]
            # `_components` and friends are not routes; a route segment is anything else.
            if any(not p.startswith("_") for p in parts):
                child = route.rstrip("/") + "/" + "/".join(parts)
                if not subtree or not _rs.page_allowed(child):
                    dirs[:] = []
                    continue
        out.extend(os.path.join(root, f) for f in files if f.endswith((".tsx", ".ts")))
    return out


def _calls(src):
    """Every API path the code (not the prose) asks for, with `const BASE = "/api/v1/…"` templates
    resolved — a lock that cannot see through one literal indirection is a lock that passes while
    the screen is broken."""
    code = code_only(src, "ts")
    found = set()
    for name, lit in re.findall(r"const\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*[\'\"`](/api/v1/[^\'\"`]+)", code):
        for tail in re.findall(r"\$\{" + name + r"\}([A-Za-z0-9/_.-]*)", code):
            found.add((lit.rstrip("/") + tail).rstrip("/"))
    for m in _CALL.findall(code):
        found.add(m.split("${")[0].rstrip("/"))
    return {p for p in found if p.count("/") > 3 or p.startswith("/api/v1/")}


REFUSED_CALLS = []
for e in _rs.pages():
    route, subtree = _rs.tile_page(e), e.endswith("/**")
    for f in _page_files(route, subtree):
        for path in sorted(_calls(open(f, encoding="utf-8", errors="replace").read())):
            if _rs.api_allowed(path, "GET") or path in API_EXCUSED:
                continue
            REFUSED_CALLS.append((route, path, os.path.relpath(f, ROOT)))
check("6d1 no granted page calls an API the gate refuses",
      not REFUSED_CALLS,
      "; ".join(f"{r}: {p} ({f})" for r, p, f in REFUSED_CALLS[:6]))
ctl("6d1 can go red", not _rs.api_allowed("/api/v1/commcalc/report-cards", "GET"))
check("6d2 every excuse names its reason", all(len(v) > 25 for v in API_EXCUSED.values()))
# An excuse for a path the gate now GRANTS is stale: it reads as "the screen must not call this"
# while the screen may. Delete it rather than leave a contradiction in the file.
STALE = [p for p in API_EXCUSED if _rs.api_allowed(p, "GET")]
check("6d3 no excuse survives its own grant", not STALE, STALE)
# THE REPORTED DEFECT, as its own regression.
check("6d4 the rep's own shelf is granted to the screen that shows it",
      _rs.api_allowed("/api/v1/commcalc/my-shelf", "GET")
      and not _rs.api_allowed("/api/v1/commcalc/my-shelf", "POST"))

# ── 6e. THE ADMIN'S SWITCH CAN CLOSE WHAT THIS FILE OPENS ────────────────────────────────────────
# The owner, 2026-11-27: *"i disaables my targets from ny logistics sales reps but it still shows
# up"*. He had switched the page off for that role and the tile stayed, the page opened and the API
# answered — because for a confined viewer this declaration was consulted as the WHOLE truth, so a
# tenant's own administrator could not take away what it gave. These pin the subtraction in all
# three places at once, because a switch honoured in two of them is the browser-only gate again.
print("\n6e the role's own switch")
OFF = {"pages": {"/commcalc/targets/my": False}}
check("6e1 the switch closes the TILE",
      "targets" in [t["key"] for t in _rs.tiles()]
      and "targets" not in [t["key"] for t in _rs.tiles(OFF)])
check("6e2 …the PAGE", _rs.page_allowed("/commcalc/targets/my")
      and not _rs.page_allowed("/commcalc/targets/my", OFF))
# The shelf read is granted by TWO surfaces now (the targets page still carries the card, and the
# shelf has its own page), so closing one of them must not close the read — and closing BOTH must.
OFF_BOTH = {"pages": {"/commcalc/targets/my": False, "/commcalc/asset/my-shelf": False}}
check("6e3 …and the API the page calls, once every page that calls it is closed",
      _rs.api_allowed("/api/v1/commcalc/my-shelf", "GET")
      and _rs.api_allowed("/api/v1/commcalc/my-shelf", "GET", role_perms=OFF)
      and not _rs.api_allowed("/api/v1/commcalc/my-shelf", "GET", role_perms=OFF_BOTH))
check("6e3b …and the device lookup goes with its own page",
      _rs.api_allowed("/api/v1/commcalc/device-history", "GET")
      and not _rs.api_allowed("/api/v1/commcalc/device-history", "GET",
                              role_perms={"pages": {"/commcalc/device-history": False}}))
check("6e4 a switch can only SUBTRACT — turning a refused page ON does not grant it",
      not _rs.page_allowed("/commcalc/report-cards", {"pages": {"/commcalc/report-cards": True}})
      and not _rs.api_allowed("/api/v1/commcalc/report-cards", "GET",
                              role_perms={"pages": {"/commcalc/report-cards": True}}))
check("6e5 only an explicit False counts — absent, True and a non-dict leave the declaration whole",
      all(len(_rs.tiles(p)) == len(_rs.tiles())
          for p in ({}, {"pages": {}}, {"pages": {"/commcalc/targets/my": True}},
                    {"pages": "nonsense"}, None)))
check("6e6 ★ NO LOCKOUT ★ the password surface is never switchable",
      len(_rs.tiles({"pages": {"/account/password": False}})) == len(_rs.tiles())
      and _rs.page_allowed("/account/password", {"pages": {"/account/password": False}}))
check("6e7 closing one page of a surface leaves its siblings open — the time-off form is not the "
      "schedule beside it",
      _rs.page_allowed("/my/schedule", {"pages": {"/storeops/timeoff": False}})
      and not _rs.page_allowed("/storeops/timeoff", {"pages": {"/storeops/timeoff": False}})
      and _rs.api_allowed("/api/v1/storeops/shifts", "GET",
                          role_perms={"pages": {"/storeops/timeoff": False}}))
check("6e8 the UNIVERSAL shell is never subtracted — asked of each grant's OWN declared method, "
      "never a bare GET, because a grant is an operation (§CORE-75)",
      all(_rs.api_allowed(o["path"], _m, role_perms={"pages": {p: False for p in
                                                               [_rs.tile_page(x) for x in _rs.pages()]}})
          for o in _rs.UNIVERSAL_OPS
          for _m in ([ "GET" ] if _rs.ANY_METHOD in o["methods"] else o["methods"])))
check("6e9 /me hands the browser the role's own switches, with no second read",
      "role_perms=perms" in CORE)
check("6e10 the API middleware asks the switch too — and only when a surface call makes it matter",
      "api_switchable(" in TM and "_role_switches(" in TM
      and "def api_switchable" in RS
      and not _rs.api_switchable("/api/v1/core/me", "GET")
      and _rs.api_switchable("/api/v1/commcalc/my-shelf", "GET"))
check("6e11 the switch has ONE home — nothing else reads the permissions key",
      RS.count("ROLE_PAGE_SWITCH_KEY") == 2
      and "def switched_off" in RS and RBAC.count("rep_surface") >= 1
      and '"pages"]' not in TM)
ctl("6e can go red", _rs.page_allowed("/commcalc/targets/my"))

# ── 6f. AND THE TENANT'S BUSINESS TYPE ───────────────────────────────────────────────────────────
# The owner, 2026-11-27, on a rep of the NY LOGISTICS tenant — which is registered as The UPS Store:
# *"barcode resue does not belong to the wireless stors it is only for the ups store, also the device
# history is also missing from alis dashbpard"*. Both halves are one fact: what a tenant IS was
# already declared (`core.tenant_vertical.nav_hidden`, §35) and already obeyed by the sidebar; the
# tiles never asked. These pin that they ask, that they ask through the ONE matching rule, and that
# this file still spells no vertical (RULE TWO).
print("\n6f the tenant's business type")
VERT = read("backend", "app", "modules", "core", "verticals.py")
from app.modules.core import verticals as _V        # the ONE matching rule and the ONE mirror
_UPS_HIDDEN = next(v["nav_hidden"] for v in _V.HOUSE_VERTICALS if not v["is_default"])
MIG = read("database", "migrations", "1136_business_type_rep_tiles.sql")
_HIDE = ["/commcalc/asset/my-shelf", "/commcalc/device-history", "/storeops/dropoff-barcode"]
check("6f1 a hidden page has no tile",
      {"shelf", "device_history", "dropoff"} <= {t["key"] for t in _rs.tiles()}
      and not ({"shelf", "device_history", "dropoff"} & {t["key"] for t in _rs.tiles(None, _HIDE)}))
check("6f2 …nor its page", _rs.page_allowed("/storeops/dropoff-barcode")
      and not _rs.page_allowed("/storeops/dropoff-barcode", nav_hidden=_HIDE))
check("6f3 …nor the API that page calls",
      _rs.api_allowed("/api/v1/storeops/dropoff-label/read", "POST")
      and not _rs.api_allowed("/api/v1/storeops/dropoff-label/read", "POST", nav_hidden=_HIDE))
check("6f4 the matching rule is verticals.href_hidden, dereferenced — not a second copy here",
      "href_hidden" in RS and "def href_hidden" in VERT and RS.count("def href_hidden") == 0)
check("6f5 both subtractions are ONE answer every caller asks",
      "def page_off" in RS and RS.count("def page_off") == 1
      and all(f"page_off(" in RS.split(f"def {fn}(")[1].split("\ndef ")[0]
              for fn in ("tiles", "pages", "surface_switched_off")))
check("6f6 the shell is never subtracted by a business type",
      all(_rs.api_allowed(o["path"], _m, nav_hidden=[_rs.tile_page(p) for p in _rs.pages()])
          for o in _rs.UNIVERSAL_OPS
          for _m in (["GET"] if _rs.ANY_METHOD in o["methods"] else o["methods"])))
check("6f7 /me hands the tiles the SAME nav_hidden the nav gate reads, with no second read",
      "nav_hidden=_nav_hidden" in CORE and '("vertical") or {}).get("nav_hidden")' in CORE)
check("6f8 the API gate asks it too, cached beside the role's switches",
      "_tenant_nav_hidden(" in TM and "def _tenant_nav_hidden" in TM
      and "nav_hidden=hidden" in TM)
# THE SPLIT ITSELF IS CONFIG. The migration is the only place the two business types' page lists
# live (plus the byte-equal mirror the vertical harness parses back), and no vertical key appears in
# any declaration or gate.
check("6f9 the UPS/wireless split is a config row, not code",
      "/storeops/dropoff-barcode" in MIG and "wireless_retail" in MIG
      and "/commcalc/asset/my-shelf" in MIG and "ups_store" in MIG
      and "wireless_retail" not in RS and "ups_store" not in RS)
# WHICH TILES A BUSINESS TYPE MAY TAKE AWAY IS DECLARED, NOT INCIDENTAL. Mig 1136 made the tiles obey
# the hide-list, which was right — and in doing so took My commissions away from every franchise rep,
# because that list had carried "/employee" since mig 1020 as a SIDEBAR hide and nobody had ever
# compared the list against the rep's own tiles. The owner's answer, 2026-11-28: *"Ny logistics keep
# my commission based on the data they entered or what we uploaded"* (mig 1137). So the pairing is
# pinned here BY REASON: a business type that starts hiding another rep tile fails the build until
# somebody says, in this table, that it was meant to.
_MAY_HIDE = {
    ("wireless_retail", "/storeops/dropoff-barcode"):
        "the drop-off barcode rescue is a franchise counter job; a wireless store has no such flow",
    ("ups_store", "/commcalc/asset/my-shelf"):
        "a franchise shipping store sells no handsets, so the phone-aging shelf can only read empty",
    ("ups_store", "/commcalc/device-history"):
        "device lookup is a handset history; the owner scoped it to wireless stores only",
}
_pairs = {(v["key"], p) for v in _V.HOUSE_VERTICALS
          for p in [t["page"] for t in _rs.tiles()] if p and _V.href_hidden(p, v["nav_hidden"])}
check("6f10 every tile a business type takes away is declared here, with a reason",
      _pairs == set(_MAY_HIDE) and all(len(r) > 30 for r in _MAY_HIDE.values()))
check("6f11 a franchise rep keeps My commissions (owner decision 2026-11-28, mig 1137)",
      not _V.href_hidden(_rs.tile_page("/employee/**"), _UPS_HIDDEN)
      and "/employee" not in _UPS_HIDDEN
      and "1137" in read("database", "migrations", "1137_ups_reps_keep_my_commissions.sql"))
ctl("6f can go red", _rs.page_allowed("/storeops/dropoff-barcode"))

# ── 7. RULE TWO + EVERY TENANT ───────────────────────────────────────────────────────────────────
# ── 6j. ★ A UNIVERSAL GRANT IS AN OPERATION, NEVER A PATH (§CORE-75) ★ ───────────────────────────
# Found by the daily access probe on 2026-12-09, module `core`, signed in as two real confined sales
# reps of a live tenant. `UNIVERSAL_API` was a tuple of PATHS matched for EVERY METHOD by `_matches`,
# which is a SUBTREE match, so of the 39 operations the deployed route table serves inside these
# grants, EIGHT were granted that nobody had declared universal — among them
# `PUT /api/v1/core/auth-config`, the PLATFORM-WIDE master login-enforcement switch, and all six admin
# operations of the Failure Logs.
#
# Nothing leaked: every one of those handlers holds its own gate, and all four 403s were reproduced by
# hand. That is exactly why it needed fixing — the layer built to CONFINE was not the thing confining,
# and the next route mounted under one of these paths without a gate of its own would have been
# reachable by every confined employee of every tenant with no control noticing.
#
# These pin the shape of the declaration, the behaviour at each boundary, and — the part that makes it
# a design fix rather than a repair — that the NEIGHBOURHOOD of every grant is fully ruled on, so a new
# route cannot inherit a grant nobody reviewed.
print("\n6j a universal grant is an operation, not a path")
check("6j1 the declaration is OPERATIONS — every grant names its methods, and the old path tuples "
      "are gone so no caller can match a bare path again",
      all(isinstance(o, dict) and o.get("methods") for o in _rs.UNIVERSAL_OPS)
      and not hasattr(_rs, "UNIVERSAL_API") and not hasattr(_rs, "UNIVERSAL_API_READ"))
check("6j2 ONE home, dereferenced — both the gate and the trace ask universal_for and neither "
      "carries its own match",
      "def universal_for" in RS and RS.count("def universal_for") == 1
      and all("universal_for(" in RS.split(f"def {fn}(")[1].split("\ndef ")[0]
              for fn in ("api_allowed", "surface_for_api")))
# ★ THE NINE. The left column is what the shell genuinely needs; the right is what rode the subtree.
_SHELL_NEEDS = (("GET", "/api/v1/core/me"), ("POST", "/api/v1/core/me/set-password"),
                ("GET", "/api/v1/core/auth-config"), ("POST", "/api/v1/core/failures"),
                ("POST", "/api/v1/core/export-event"), ("GET", "/api/v1/storeops/stores"),
                ("GET", "/api/v1/storeops/stores/geo-pins"))
_RODE_ALONG = (("PUT", "/api/v1/core/auth-config"), ("GET", "/api/v1/core/failures"),
               ("GET", "/api/v1/core/failures/grouped"), ("GET", "/api/v1/core/failures/config"),
               ("PUT", "/api/v1/core/failures/config"),
               ("POST", "/api/v1/core/failures/bulk-review"),
               ("PATCH", "/api/v1/core/failures/{fid}"), ("GET", "/api/v1/core/export-event"),
               ("GET", "/api/v1/core/failures/a-route-that-does-not-exist-yet"))
check("6j3 ★ NO LOCKOUT ★ every operation the shell makes is still granted",
      all(_rs.api_allowed(p, m) for m, p in _SHELL_NEEDS),
      [f"{m} {p}" for m, p in _SHELL_NEEDS if not _rs.api_allowed(p, m)])
check("6j4 ★ and the eight that rode the subtree are refused, along with a path that does not "
      "exist yet, because a future child of a grant must not inherit it",
      not any(_rs.api_allowed(p, m) for m, p in _RODE_ALONG),
      [f"{m} {p}" for m, p in _RODE_ALONG if _rs.api_allowed(p, m)])
check("6j5 an exclusion cannot go stale into a lie — nothing a grant lists as not its own is granted",
      not any(_rs.api_allowed(nm.split(" ", 1)[1], nm.split(" ", 1)[0])
              for o in _rs.UNIVERSAL_OPS for nm in o["not_mine"]))
check("6j6 only a grant that says it reaches children does",
      all(not o["also"] for o in _rs.UNIVERSAL_OPS if not o["subtree"])
      and all(_rs.universal_for(c, "GET") is not None
              for o in _rs.UNIVERSAL_OPS if o["subtree"] for c in o["also"]))
# ★ THE NEIGHBOURHOOD PIN lives in the PROOF, not here — this file is stdlib-only on purpose (its CI
# step runs before any dependency is installed) and the pin must read the REAL route table, which
# needs the app. These two make sure it cannot quietly go missing from there, or from CI.
_PROOF = read("backend", "harness_rep_surface.py")
_WF = read(".github", "workflows", "org-scope-guard.yml")
check("6j7 the neighbourhood pin exists in the proof, reads the REAL route table, compares it with "
      "the declaration's own answer — and CI runs the proof that holds it",
      "universal_neighbourhood(" in _PROOF and "from app.main import app" in _PROOF
      and "served_paths(" in _PROOF and "not_mine" in _PROOF
      and "harness_rep_surface.py" in _WF)
check("6j8 …and nothing else re-derives the neighbourhood: universal_neighbourhood has ONE home "
      "and the proof is its only caller besides this pin's own assertion",
      RS.count("def universal_neighbourhood") == 1
      and _PROOF.count("universal_neighbourhood(") == 1)
ctl("6j can go red", "def universal_for" in RS)

print("\n6k a grant never reaches a screen only an administrator opens (§CORE-122)")
# WHAT THIS STOPS COMING BACK (access probe run 367, 2027-01-01, module `core`). `training` granted
# the bare router root `/api/v1/core/training` for EVERY method, so `POST /api/v1/core/training/seed`
# — the super-admin reseed of the PLATFORM DEFAULT walk-throughs — was granted to every confined
# employee on every tenant. Its handler refuses on its own, which is why nothing saw it.
#
# THE RULE, and it is derivable rather than listed: an operation whose ONLY caller in the whole
# frontend is a page under `/admin` is an administrator's operation. The confined employee cannot
# open that page (`/admin/**` is granted to no surface), so a grant that nonetheless reaches its
# calls is a grant that has outrun its own screens. The universal shell and a `never_off` surface are
# exempt by construction: those calls are the shell every signed-in person makes, and an admin page
# making one too says nothing about who else may (★ NO LOCKOUT ★ — refusing one strands the person).
FRONT_SRC = os.path.join(ROOT, "frontend", "src")
ADMIN_DIR = os.path.join("app", "(platform)", "admin") + os.sep
_CALLERS = {}
for _base in (os.path.join(FRONT_SRC, "app"), os.path.join(FRONT_SRC, "lib"),
              os.path.join(FRONT_SRC, "components")):
    for _root, _dirs, _files in os.walk(_base):
        for _f in _files:
            if not _f.endswith((".ts", ".tsx")):
                continue
            _fp = os.path.join(_root, _f)
            with open(_fp, encoding="utf-8", errors="replace") as _fh:
                for _p in _calls(_fh.read()):
                    _CALLERS.setdefault(_p, set()).add(os.path.relpath(_fp, FRONT_SRC))
_EXEMPT_SURFACES = {"universal"} | {s["key"] for s in _rs.SURFACES if s.get("never_off")}
_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


def _admin_only_but_granted():
    out = []
    for path, files in sorted(_CALLERS.items()):
        if not files or not all(f.startswith(ADMIN_DIR) for f in files):
            continue
        ms = [m for m in _METHODS if _rs.api_allowed(path, m)]
        if not ms:
            continue
        who = {_rs.surface_for_api(path, m) for m in ms}
        if who <= _EXEMPT_SURFACES:
            continue
        out.append(f"{path} ({','.join(sorted(k for k in who if k))}) ← {sorted(files)[0]}")
    return out


check("6k1 the frontend could be read at all — a rule with no callers to read passes vacuously, "
      "which is how a source-text lock goes quietly dead",
      len(_CALLERS) > 200, len(_CALLERS))
check("6k2 ★ no surface grants an operation whose only caller is an /admin page",
      not _admin_only_but_granted(), _admin_only_but_granted())
# The control proves the sweep can SEE such a thing: `POST /api/v1/core/training/seed` is the exact
# operation the probe found, and it is called from `admin/training/page.tsx` and nowhere else.
ctl("6k2 can go red", "/api/v1/core/training/seed" in _CALLERS
    and all(f.startswith(ADMIN_DIR) for f in _CALLERS["/api/v1/core/training/seed"]),
    sorted(_CALLERS.get("/api/v1/core/training/seed") or []))
# The census itself lives in the PROOF (§H of harness_rep_surface.py), for the same reason §6j7 gives
# for the universal one: it must read the REAL route table, which needs the app, and this file is
# stdlib-only so its CI step can run before any dependency is installed. These two keep it from
# quietly going missing from there, or from CI.
check("6k3 the surface neighbourhood has ONE home, it is asked of the real route table, and CI runs "
      "the proof that holds it",
      RS.count("def surface_neighbourhood") == 1 and "surface_neighbourhood(" in _PROOF
      and "from app.main import app" in _PROOF and "harness_rep_surface.py" in _WF)
# Not a COUNT of calls — the proof asks it three times on purpose (the real table and two
# fabricated ones) and a ceiling like that is tripped by the next honest test for nothing. What must
# stay true is that no SHIPPED code path re-derives the census: the gate asks `api_allowed`, and the
# neighbourhood is a measuring instrument that only a harness has any business calling.
_APP_DIR = os.path.join(ROOT, "backend", "app")
_CENSUS_CALLERS = sorted(
    os.path.relpath(os.path.join(r, f), ROOT)
    for r, _d, fs in os.walk(_APP_DIR) for f in fs
    if f.endswith(".py") and "surface_neighbourhood(" in code_only(read(os.path.relpath(
        os.path.join(r, f), ROOT).replace(os.sep, "/")))
    and os.path.join(r, f) != os.path.join(_APP_DIR, "core", "rep_surface.py"))
check("6k4 …and nothing a request runs re-derives it — the census is a measuring instrument, never "
      "a gate, so no shipped module outside its own home calls it",
      not _CENSUS_CALLERS, _CENSUS_CALLERS)

print("\n6l a universal grant is never an administrator's operation (§CORE-125)")
# WHAT THIS STOPS COMING BACK (owner directive 2027-01-02: *"No employee see import health"*).
# `GET /api/v1/commcalc/setup-documents/gate` sat in UNIVERSAL_OPS as "the setup confinement the
# shell asks about". It was never the shell: `setup-gate.setupGateApplies` answers
# `isCompanyAdmin && !isPlatformAdmin`, so a confined employee's browser never made the call, while
# the handler asks `import_health._gate`, which refuses anyone who is not a company admin. The
# DECLARATION and the HANDLER'S OWN GATE disagreed, and nothing compared them — the access probe
# reported the disagreement on every `commcalc` run from 2026-12-08 (§CORE-42.11) and it took a
# ruling, not a control, to close it.
#
# ★ THE CLASS, not the instance: a universal grant means "every signed-in person must reach this",
# so an operation whose handler asks an administrator-only gate cannot be one — whatever the grant's
# prose says. This is DERIVED from the shipped handlers (pure AST through `route_authority`, the one
# home for "how does this route ask who is calling"), never from a list of paths, so the next grant
# added over an admin-gated operation fails the build on the day it is written.
#
# The gate vocabulary is declared per module WITH ITS REASON, exactly as `classify_routes` requires
# of every caller (owner directive 2026-10-30 — a module that has not declared its own vocabulary
# gets no answer rather than another module's).
from app.core import route_authority as _ra                   # noqa: E402  (stdlib-only: ast/os/re)

_ADMIN_GATES = {
    "commcalc": (("_gate", "import_health._gate — the import-health gate: company admins only"),
                 ("_require_import_admin", "the same authority, named directly"),
                 ("_require_super_admin", "platform authority — narrower still than a company admin")),
    "core": (("_require_super_admin", "platform authority — the operator console's own gate"),),
    "storeops": (("_require_super_admin", "platform authority over every tenant's stores"),),
}
_MODULES_ROOT = os.path.join(_APP_DIR, "modules")
_UNIV_GRANTED = sorted({
    (m, _rs._norm(o["path"]))
    for o in _rs.UNIVERSAL_OPS
    for m in (("GET", "POST", "PUT", "PATCH", "DELETE")
              if _rs.ANY_METHOD in o["methods"] else o["methods"])})
_ADMIN_HITS = []
_PER_MODULE = {}
for _mod, _vocab in sorted(_ADMIN_GATES.items()):
    _dir = os.path.join(_MODULES_ROOT, _mod)
    if not os.path.isdir(_dir):
        continue
    _rows = _ra.classify_routes(_dir, gates=tuple(g for g, _why in _vocab), secret_gates=())
    _PER_MODULE[_mod] = len(_rows)
    for _r in _rows:
        _full = _rs._norm(f"/api/v1/{_mod}{_r['path']}")
        if not _rs.api_allowed(_full, _r["method"]):
            continue                       # refused today: the grant does not reach it
        if (_r["method"], _full) not in _UNIV_GRANTED:
            continue                       # a per-surface grant, ruled on by §6k and §H
        if _r["gates"]:
            _ADMIN_HITS.append(f"{_r['method']} {_full} asks {','.join(_r['gates'])} "
                               f"({_r['file']}:{_r['line']})")
# Anti-vacuity, in NAMES and not in a count (§CORE-106's lesson, enforced by
# `harness_subject_set_lock.py` §B1): a bare lower bound on a derived set goes quietly blind when the
# set shrinks, so the shell calls the rule MUST have judged are declared here by hand.
_MUST_JUDGE = {
    ("GET", "/api/v1/core/me"),
    ("GET", "/api/v1/core/bootstrap"),
    ("GET", "/api/v1/commcalc/nav-config"),
    ("GET", "/api/v1/storeops/payroll/clock-gate"),
}
check("6l0 the handlers could be swept at all and the shell's own calls were among them — a rule "
      "asked of no route is not a rule, so this never passes by finding nothing to look at",
      all(n > 0 for n in _PER_MODULE.values()) and sorted(_PER_MODULE) == sorted(_ADMIN_GATES)
      and _MUST_JUDGE <= set(_UNIV_GRANTED),
      (_PER_MODULE, sorted(_MUST_JUDGE - set(_UNIV_GRANTED))))
check("6l1 ★ no universal grant reaches an operation whose own handler asks an administrator-only "
      "gate — the declaration and the handler cannot disagree again",
      not _ADMIN_HITS, _ADMIN_HITS)
check("6l2 …and the one the owner withdrew is refused, by path and by method",
      not _rs.api_allowed("/api/v1/commcalc/setup-documents/gate", "GET")
      and not _rs.api_allowed("/api/v1/commcalc/setup-documents/gate", "HEAD")
      and _rs.universal_for("/api/v1/commcalc/setup-documents/gate", "GET") is None)
check("6l3 ★ NO LOCKOUT ★ the shell calls the rest of the universal list still answer, and the "
      "wizard's own reader is a company admin's — which is why withdrawing the grant takes nothing "
      "from anybody",
      all(_rs.api_allowed(p, m) for m, p in (
          ("GET", "/api/v1/commcalc/nav-config"), ("GET", "/api/v1/core/me"),
          ("GET", "/api/v1/core/bootstrap"),
          ("GET", "/api/v1/storeops/payroll/clock-gate"), ("GET", "/api/v1/health")))
      and "isCompanyAdmin && !isPlatformAdmin"
          in read("frontend", "src", "lib", "setup-gate.ts").replace("\n", " "))
check("6l4 the gate vocabulary every sweep above used is DECLARED with its reason, never a bare "
      "name list",
      all(_vocab and all(isinstance(w, str) and len(w) > 20 for _g, w in _vocab)
          for _vocab in _ADMIN_GATES.values()))
ctl("6l1 can go red — restoring the withdrawn grant puts an admin-gated operation back inside the "
    "universal list",
    any(r["gates"] for r in _ra.classify_routes(
        os.path.join(_MODULES_ROOT, "commcalc"),
        gates=tuple(g for g, _w in _ADMIN_GATES["commcalc"]), secret_gates=())
        if _rs._norm(f"/api/v1/commcalc{r['path']}") == "/api/v1/commcalc/setup-documents/gate"))

print("\n7. house policy, not a tenant's words")
check("7a the declaration's executing lines name no tenant, carrier or product",
      not any(w in code_only(RS).lower() for w in ("cellfonz", "luxelink", "vzone", "boost")))
check("7b who lands on the tiled page is derived from role CONFIG, never a role NAME",
      "LANDING_SCOPES" in RS and "LANDING_ROLES" not in RS and
      not re.search(r'"(sales_rep|store_manager)"', code_only(RS)))
ctl("7b can go red", 'LANDING_SCOPES = ("store",)' in RS)
check("7c the declaration's public functions take no org", not re.search(
    r"def (page_allowed|api_allowed|tiles|pages|refusal)\([^)]*org", RS))

print("\n8. a surface that declares a MODULE is default-deny, from ONE answer (§POS-23)")
# THE RULE, locked so it cannot un-wire. Before this, "may a confined rep use the POS" had two
# answers — the role's `modules.pos` switch on the Roles screen and this declaration — and the gate
# consulted only the second, so one tenant's reps had the module turned ON and still could not open
# the till. A surface may now NAME its module, and that name is asked by the tiles, the page list and
# the API gate from the same function, with DEFAULT DENY: an absent key is not a yes, because a
# cashier's grant reaches a cash drawer.
_MODULE_SURFACES = {"register": "pos"}
_declared_modules = dict(re.findall(r'"key": "(\w+)"[^}]*?"module": "(\w+)"', RS, re.S))
check("8a the surfaces that declare a module are exactly the declared set",
      _declared_modules == _MODULE_SURFACES,
      "only in the code: %s / only in this lock: %s"
      % (sorted(set(_declared_modules) - set(_MODULE_SURFACES)),
         sorted(set(_MODULE_SURFACES) - set(_declared_modules))))
check("8b the module key is the SAME storage the Roles screen already writes — no new vocabulary",
      'ROLE_MODULE_KEY = "modules"' in RS)
check("8c module_off has ONE home and every reader dereferences it",
      RS.count("def module_off(") == 1
      and RS.count("module_off(s, role_perms)") == 2        # tiles() and pages()
      and "if module_off(surface, role_perms)" in RS)
_on = {"modules": {"pos": True}}
for _lbl, _perm in (("absent key", {"modules": {}}), ("no modules map", {"pages": {}}),
                    ("no permissions row at all", None), ("switched off", {"modules": {"pos": False}}),
                    ("a string no", {"modules": {"pos": "false"}})):
    check("8d default deny — %s grants the till nothing" % _lbl,
          not _rs.page_allowed("/pos/sales", role_perms=_perm)
          and not _rs.api_allowed("/api/v1/pos/sales/checkout", "POST", role_perms=_perm)
          and not any(t["key"] == "register" for t in _rs.tiles(_perm)))
check("8e the module turned ON grants the till, the tile and the checkout together",
      _rs.page_allowed("/pos/sales", role_perms=_on)
      and _rs.api_allowed("/api/v1/pos/sales/checkout", "POST", role_perms=_on)
      and any(t["key"] == "register" for t in _rs.tiles(_on)))
check("8f a string yes is honoured too (pos_settings and roles store jsonb by hand)",
      _rs.page_allowed("/pos/sales", role_perms={"modules": {"pos": "true"}}))
check("8g EVERY OTHER SURFACE IS BYTE-IDENTICAL — a role with no modules map keeps all of them",
      set(_rs.pages({"modules": {}})) | {"/pos/sales"} == set(_rs.pages(_on))
      and _rs.api_allowed("/api/v1/storeops/timeclock", "POST", role_perms={"modules": {}}))
check("8h never_off still wins over a module (★ NO LOCKOUT ★)",
      not _rs.module_off({"module": "pos", "never_off": True}, {"modules": {}}))
check("8i the cashier's grant does NOT carry the amend, the void, the PII reveal or the importer",
      not any(_rs.api_allowed(p, m, role_perms=_on) for p, m in (
          ("/api/v1/pos/sales/abc/amend", "POST"), ("/api/v1/pos/sales/abc/void", "POST"),
          ("/api/v1/pos/customers/abc/reveal", "GET"), ("/api/v1/pos/import/products", "POST"),
          ("/api/v1/pos/settings", "PUT"), ("/api/v1/pos/vendors", "GET"),
          ("/api/v1/pos/receipt-remit", "PUT"))))
check("8j …and it DOES carry the open, the close and the sheet the close is counted on",
      all(_rs.api_allowed(p, m, role_perms=_on) for p, m in (
          ("/api/v1/pos/register/open", "POST"), ("/api/v1/pos/register/close", "POST"),
          ("/api/v1/pos/register/close-sheet", "GET"), ("/api/v1/pos/register/drawer-cash", "GET"),
          ("/api/v1/pos/tender-types", "GET"))))
ctl("8 can go red", _rs.module_off({"module": "pos"}, {"modules": {}}))

print("\n" + "=" * 100)
print("%d passed, %d failed" % (P, F))
print("OK — the employee-reach lock holds." if not F else "FAIL — the employee-reach lock is open.")
sys.exit(1 if F else 0)
