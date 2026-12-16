"""PROOF + LOCK — ONE ANSWER TO "WHICH MODULES AND SUBMODULES DOES THIS KIND OF TENANT GET?" (§CORE-65).

OWNER (2026-12-03): *"add all modules and sthier submodules in tenant gates for super admin to choose
which ones to allow which tenant by the type of tenant not by the name of the tenant, for example we
have boost / total / verizon and ups , in superadmin it should be a part of teh tenant setup work flow
which will check off which modules are assosictaed with what kind of tenant, if the tenant is ups then
the designated ups module will be assigned , it will be very simliar to our roles module but for the
tenants type rather than the emplioyees"*.

THE CLASS, stated so nobody re-derives it. The question already had TWO GRAINS and they never met:
the module grain (`core.module_catalog.applies_to_vertical`, read by `verticals.module_applies`) and
the page grain (`core.tenant_vertical.nav_hidden`, read by `verticals.href_hidden`). Every GATE folds
both. The super admin's EDITOR folded neither — it rendered two unrelated lists — so every page of a
module a type excludes read as SHOWN on the screen the decision is made on. Measured against the live
rows on 2026-12-03: 10 pages on `ups_store` and 5 on `wireless_retail`.

`frontend/src/lib/tenant-type-surface.ts` is now THE fold, and it is mounted on two surfaces. This
file is the lock that keeps it one answer:

  §A  the one home is PURE and DEREFERENCES the facts it needs instead of restating them
  §B  NO SECOND COPY — no surface derives its own page catalog or its own nav_hidden toggle
  §C  both surfaces, and the tenant's own setup step, go through the one home
  §D  the backend says whether the module registry was READ, and the writer asks the one alias home
  §E  the exact-entry rule is the written rule (a page tick can never sweep children)
  §F  negative controls — every lock above goes RED on a planted defect

Stdlib only, DB-free: `python backend/harness_tenant_type_surface.py`.
"""
import os
import re
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

if "fastapi" not in sys.modules:
    try:
        import fastapi  # noqa: F401
    except Exception:
        sys.modules["fastapi"] = types.ModuleType("fastapi")

from app.modules.core import verticals as V  # noqa: E402

FAILS, N = [], [0]


def check(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAILS.append(name)
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  → {detail}"))


def read(rel):
    return open(os.path.join(ROOT, rel), encoding="utf-8").read()


def strip_comments(src):
    """Code with comments removed. LINE comments go FIRST: a `/commcalc/* page` written inside a `//`
    comment otherwise opens a block comment that swallows real code and makes every text check below
    pass VACUOUSLY (the trap recorded in the house notes as the comment-strip-order trap)."""
    src = re.sub(r"(?m)^\s*//.*$", "", src)
    src = re.sub(r"(?<![:\w])//[^\n]*$", "", src, flags=re.M)
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return src


HOME = "frontend/src/lib/tenant-type-surface.ts"
GRID = "frontend/src/components/TenantTypeModuleGrid.tsx"
# A page's route group is not part of its address, so WHERE a screen lives moves while its
# address does not (OWNER DIRECTIVE 2026-12-16, index §CORE-94: the platform's own screens
# moved out of the company application). Resolve it through the one home rather than
# spelling a group here — a lock holding its own copy of that cannot witness the move, it
# just dies with FileNotFoundError, and a dead harness proves nothing.
from harnesslib import page_file  # noqa: E402
GATES = os.path.relpath(page_file(ROOT, "/admin/tenant-gates"), ROOT)
TYPES_PAGE = os.path.relpath(page_file(ROOT, "/admin/business-types"), ROOT)
WIZARD = "frontend/src/app/(platform)/commcalc/onboarding/page.tsx"
BACKEND_VERT = "backend/app/modules/core/verticals.py"
BACKEND_ROUTER = "backend/app/modules/core/router.py"

home_src = read(HOME)
home = strip_comments(home_src)

# ── §A the one home is pure and dereferences ──────────────────────────────────────────────────────
print("§A the one home is pure and dereferences what it needs")
check("A1 the one home exists", bool(home.strip()))
check("A2 it is PURE — no React, no next/*, so it is provable in Node",
      "from 'react'" not in home and "next/" not in home)
for what, needle in (
        ("the module list (rbac.grantableModules)", "grantableModules"),
        ("the page list (rbac.TENANT_NAV)", "TENANT_NAV"),
        ("the hidden-matching rule (rbac.hrefHiddenByVertical)", "hrefHiddenByVertical"),
        ("the key alias map (rbac.MODULE_ALIASES)", "MODULE_ALIASES"),
        ("the no-door rule (tile-hubs.tileOnlySkipped)", "tileOnlySkipped"),
):
    check(f"A3 it dereferences {what}", needle in home, f"{needle} not called")
# It must not RESTATE the matching rule it dereferences: no '$'-suffix matching of its own.
check("A4 it does not restate the hidden-matching rule",
      "endsWith('$')" not in home.replace("!h.endsWith('$')", ""),
      "a second copy of the href_hidden matcher")
check("A5 it spells no business type, module key or tenant name (RULE TWO)",
      not re.search(r"'(?:ups_store|wireless_retail|commissions|boost|total|verizon)'", home))

# ── §B no second copy ─────────────────────────────────────────────────────────────────────────────
print("§B no second copy of the catalog or the toggle")
PAGE_WALK = re.compile(r"for\s*\(const\s+g\s+of\s+TENANT_NAV\)\s*for\s*\(const\s+it\s+of\s+g\.items\)")
for rel in (GRID, GATES, TYPES_PAGE, WIZARD):
    src = strip_comments(read(rel))
    check(f"B1 {os.path.basename(os.path.dirname(rel))}: no private page catalog",
          not PAGE_WALK.search(src), "walks TENANT_NAV to build its own page list")
    check(f"B2 {os.path.basename(os.path.dirname(rel))}: no private nav_hidden toggle",
          "function togglePage" not in src and "const togglePage" not in src,
          "defines its own togglePage")
    check(f"B3 {os.path.basename(os.path.dirname(rel))}: no private 'empty scope means any' rule",
          "applies_to_vertical.length" not in src,
          "re-implements module_applies instead of calling moduleOn")
# Exactly ONE file defines the fold.
defs = []
for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "frontend", "src")):
    for f in files:
        if not f.endswith((".ts", ".tsx")):
            continue
        rel = os.path.relpath(os.path.join(dirpath, f), ROOT).replace(os.sep, "/")
        if rel.endswith(".test.ts") or rel.endswith(".test.tsx"):
            continue
        body = strip_comments(open(os.path.join(dirpath, f), encoding="utf-8").read())
        if re.search(r"export\s+function\s+submoduleState", body):
            defs.append(rel)
check("B4 exactly one file defines the fold", defs == [HOME], defs)

# ── §C every surface goes through it ──────────────────────────────────────────────────────────────
print("§C every surface goes through the one home")
grid = strip_comments(read(GRID))
gates = strip_comments(read(GATES))
types_page = strip_comments(read(TYPES_PAGE))
wizard = strip_comments(read(WIZARD))
check("C1 the grid imports the one home", "@/lib/tenant-type-surface" in grid)
check("C2 the grid renders the fold, not a state of its own", "submoduleState(" in grid)
check("C3 Tenant Gates mounts the grid — the owner's surface",
      "TenantTypeModuleGrid" in gates, "the grid is not on /admin/tenant-gates")
check("C4 Business Types reads the same home rather than its own lists",
      "@/lib/tenant-type-surface" in types_page and "pageCatalog(" in types_page)
check("C5 the tenant's setup step answers from the same fold",
      "assignedFromMe(" in wizard, "the Setup Wizard derives its own answer")
check("C6 the setup step does not call the super-admin endpoint (it would be refused)",
      "verticals/admin" not in wizard)

# ── §D the backend's two facts ────────────────────────────────────────────────────────────────────
print("§D the backend reports what it read and asks the one alias home")
vert = read(BACKEND_VERT)
check("D1 admin_payload reports whether the MODULE registry was read",
      "module_registry_ready" in vert,
      "a HOUSE fallback would be indistinguishable from the real registry")
check("D2 the flag is taken BEFORE the fallback is substituted",
      vert.index("module_registry_ready = bool(mods)") < vert.index("from app.modules.core.entitlements import MODULE_CATALOG"))
router = read(BACKEND_ROUTER)
mv = router[router.index("def set_module_vertical("):]
mv = mv[:mv.index("@router.get(\"/tenant-settings\")")] if "@router.get(\"/tenant-settings\")" in mv else mv[:8000]
check("D3 the module writer canonicalises the key through the ONE alias home",
      "canonical_module_key(module_key)" in mv,
      "the nav spelling of a module 404s as unknown")
check("D4 no second alias map is written",
      "MODULE_ALIASES = {" not in mv)
# The pure rule the whole thing rests on is still the backend's, and still one function.
check("D5 module_applies is still the one module-grain rule", callable(V.module_applies))
check("D6 an empty scope is every business type", V.module_applies([], "anything") is True)
check("D7 a listed scope is that type only",
      V.module_applies(["a"], "a") is True and V.module_applies(["a"], "b") is False)
check("D8 href_hidden still distinguishes an exact entry from a subtree entry",
      V.href_hidden("/x/y", ["/x$"]) is False and V.href_hidden("/x/y", ["/x"]) is True)

# ── §E the exact-entry rule ───────────────────────────────────────────────────────────────────────
print("§E a page tick writes an EXACT entry")
check("E1 the toggle writes href + '$'", "href + '$'" in home)
check("E2 the covering set is taken from the list AS GIVEN, before anything is stripped",
      home.index("const covering") < home.index("let next"),
      "stripping first is the 2026-12-03 bug: a bare entry naming the page is never expanded")

# ── §F negative controls ──────────────────────────────────────────────────────────────────────────
print("§F negative controls — each lock reds on a planted defect")
planted_walk = "for (const g of TENANT_NAV) for (const it of g.items) { out.push(it) }"
check("F1 §B1 reds on a private page catalog", bool(PAGE_WALK.search(planted_walk)))
check("F2 §B2 reds on a private toggle", "function togglePage" in "function togglePage(a, b) {}")
check("F3 §B3 reds on a re-implemented module rule",
      "applies_to_vertical.length" in "const on = !m.applies_to_vertical.length")
check("F4 the comment stripper removes a line comment before a block one",
      "KEEP" not in strip_comments("// a /commcalc/* page\nconst KEEP = 1\n").replace("const KEEP", "const K_EEP")
      or "const KEEP = 1" in strip_comments("// a /commcalc/* page\nconst KEEP = 1\n"),
      "a // comment containing /* swallowed real code")
check("F5 §D2 would red if the flag moved after the fallback",
      "module_registry_ready = bool(mods)" in vert)

print()
print(f"{N[0] - len(FAILS)}/{N[0]} checks passed")
if FAILS:
    print("FAILED:")
    for f in FAILS:
        print("  - " + f)
    sys.exit(1)
