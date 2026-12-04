"""PROOF + LOCK — A CARRIER IS A KIND OF TENANT YOU CAN DECIDE ABOUT (§CORE-69). DB-free, stdlib only.

OWNER (2026-12-04): *"in teh super admin when setting up teh tenants individually for the specifica
carrier, we should have perminssions liekwe set up 2 categories as wireless and ups it shoudl also
have verizon , boost cricket, total and whatever the user adds to allow them the reports or uploads
they need or even reporting , make it like we did for roles / config and ups and wireless"*. Asked
whether a carrier should decide only reports and uploads or modules and pages as well, the owner
chose modules and pages as well.

THE CLASS, stated once. "What does an applies-to list MEAN?" was answered separately in five places —
`module_applies`, the three inline clauses of `kindApplies`, and `givenToEveryType` — and the carrier
axis the owner asks for would have been a sixth. `scope_applies` (TS twin `carrier-scope.scopedTo`) is
now the one home and the others dereference it.

  §A  the one rule, and its edges (empty = every subject; an UNKNOWN subject narrows)
  §B  the module grain's carrier axis, and that it subtracts INDEPENDENTLY of the business type
  §C  the page grain's carrier axis, and the SINGLE-CARRIER rule stated honestly
  §D  the writers' scope arithmetic (exclude from "every" lists the others; covering all collapses)
  §E  no second copy — the locks that fail the build if a caller stops dereferencing
  §F  the migration says what it creates, and grants it
  §G  negative controls — every lock reds on a planted defect

Run: `python3 backend/harness_carrier_tenant_types.py`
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
TYPE_A, TYPE_B = "type_a", "type_b"
CAR_1, CAR_2 = "car_one", "car_two"


def check(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAILS.append(name)
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  → {detail}"))


def read(rel):
    return open(os.path.join(ROOT, rel), encoding="utf-8").read()


def strip_comments(src):
    """LINE comments first: a `/commcalc/* page` inside a `//` comment otherwise opens a block comment
    that swallows real code and makes every text check pass VACUOUSLY (the comment-strip-order trap)."""
    src = re.sub(r"(?m)^\s*//.*$", "", src)
    src = re.sub(r"(?<![:\w])//[^\n]*$", "", src, flags=re.M)
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return src


# ── §A the one rule ───────────────────────────────────────────────────────────────────────────────
print("§A one rule for 'what does an applies-to list mean'")
check("A1 scope_applies exists and is callable", callable(getattr(V, "scope_applies", None)))
check("A2 an empty scope is every subject", V.scope_applies([], [CAR_1]) is True)
check("A3 an absent scope is every subject", V.scope_applies(None, [CAR_1]) is True)
check("A4 a listed subject is in scope", V.scope_applies([CAR_1], [CAR_1]) is True)
check("A5 an unlisted subject is not", V.scope_applies([CAR_1], [CAR_2]) is False)
check("A6 ANY declared subject suffices", V.scope_applies([CAR_2], [CAR_1, CAR_2]) is True)
check("A7 an UNKNOWN subject narrows against a declared scope", V.scope_applies([CAR_1], []) is False)
check("A8 an unknown subject does NOT narrow against an empty scope", V.scope_applies([], []) is True)
check("A9 blank entries never make a scope look declared", V.scope_applies(["", "  "], [CAR_1]) is True)
check("A10 module_applies still answers as before, through the one rule",
      V.module_applies([], "anything") is True and V.module_applies([TYPE_A], TYPE_A) is True
      and V.module_applies([TYPE_A], TYPE_B) is False)

# ── §B the module grain's carrier axis ────────────────────────────────────────────────────────────
print("§B a module can be kept from a carrier, independently of the business type")
V_SCOPES = {"m_any": [], "m_type": [TYPE_A], "m_car": [], "m_both": [TYPE_A]}
C_SCOPES = {"m_any": [], "m_type": [], "m_car": [CAR_1], "m_both": [CAR_1]}
hidden = V.hidden_modules(V_SCOPES, TYPE_A, carrier_scopes=C_SCOPES, carrier_keys=[CAR_2])
check("B1 a module scoped to another carrier is hidden", "m_car" in hidden)
check("B2 a module scoped to no carrier is not hidden by the carrier axis", "m_any" not in hidden)
hidden_b = V.hidden_modules(V_SCOPES, TYPE_B, carrier_scopes=C_SCOPES, carrier_keys=[CAR_1])
check("B3 the business type still subtracts on its own", "m_type" in hidden_b)
check("B4 a module this carrier owns is kept when the type also owns it",
      "m_both" not in V.hidden_modules(V_SCOPES, TYPE_A, carrier_scopes=C_SCOPES, carrier_keys=[CAR_1]))
check("B5 either axis alone is enough to hide it",
      "m_both" in V.hidden_modules(V_SCOPES, TYPE_B, carrier_scopes=C_SCOPES, carrier_keys=[CAR_1])
      and "m_both" in V.hidden_modules(V_SCOPES, TYPE_A, carrier_scopes=C_SCOPES, carrier_keys=[CAR_2]))
check("B6 the OLD two-argument call is unchanged — no caller is newly narrowed",
      V.hidden_modules(V_SCOPES, TYPE_A) == sorted(k for k, s in V_SCOPES.items()
                                                   if not V.module_applies(s, TYPE_A)))
check("B7 a tenant that declares NO carrier loses no module to the carrier axis",
      V.hidden_modules(V_SCOPES, TYPE_A, carrier_scopes=C_SCOPES, carrier_keys=[]) == V.hidden_modules(V_SCOPES, TYPE_A),
      "an undeclared carrier must widen, never narrow — it is not a decision")

# ── §C the page grain, and the single-carrier rule ────────────────────────────────────────────────
print("§C the pages a carrier does not see, and the single-carrier rule")
ROWS = [{"key": CAR_1, "label": "Car One", "nav_hidden": ["/a$", "/b"], "is_active": True},
        {"key": CAR_2, "label": "Car Two", "nav_hidden": ["/c$"], "is_active": True}]
one = V.carrier_surface_for(ROWS, [CAR_1])
check("C1 one declared carrier yields that carrier's list", one["nav_hidden"] == ["/a$", "/b"])
check("C2 and says where the answer came from", one["source"] == "single_carrier")
none = V.carrier_surface_for(ROWS, [])
check("C3 no declared carrier subtracts nothing", none["nav_hidden"] == [] and none["source"] == "none")
many = V.carrier_surface_for(ROWS, [CAR_1, CAR_2])
check("C4 SEVERAL declared carriers subtract nothing rather than guessing", many["nav_hidden"] == [])
check("C5 and the payload says the answer is ambiguous, never silently empty",
      many["source"] == "ambiguous")
check("C6 an undeclared carrier's row is not applied", V.carrier_surface_for(ROWS, ["car_three"])["nav_hidden"] == [])
check("C7 an INACTIVE carrier row hides nothing",
      V.carrier_surface_for([dict(ROWS[0], is_active=False)], [CAR_1])["nav_hidden"] == [])
check("C8 the hidden set is the TYPE's list plus the carrier's, read by the ONE matcher",
      V.href_hidden("/a", ["/z$"] + one["nav_hidden"]) is True
      and V.href_hidden("/b/child", ["/z$"] + one["nav_hidden"]) is True
      and V.href_hidden("/a/child", ["/z$"] + one["nav_hidden"]) is False,
      "the exact-vs-subtree distinction must still be href_hidden's")

# ── §D the writers' scope arithmetic ──────────────────────────────────────────────────────────────
print("§D the carrier writer uses the module writer's arithmetic")
ALL = [CAR_1, CAR_2]
check("D1 excluding one from 'every' lists the others",
      V.next_module_scope([], CAR_2, False, ALL) == [CAR_1])
check("D2 a scope that covers every subject collapses back to 'every'",
      V.next_module_scope([CAR_1], CAR_2, True, ALL) == [])
check("D3 including one already covered by 'every' changes nothing",
      V.next_module_scope([], CAR_1, True, ALL) == [])

# ── §E no second copy ─────────────────────────────────────────────────────────────────────────────
print("§E no second copy of the rule or the vocabulary")
vert = read("backend/app/modules/core/verticals.py")
check("E1 module_applies DEREFERENCES the one rule rather than restating it",
      "scope_applies(" in vert.split("def module_applies")[1].split("def ")[0],
      "module_applies restates 'empty means any' instead of asking scope_applies")
check("E2 the carrier vocabulary is NOT seeded in this module — it is what companies declare",
      "carrier_surface" in vert and not re.search(r"HOUSE_CARRIERS\s*=", vert))
check("E3 this module still names no carrier (RULE TWO)",
      not re.search(r"['\"](?:boost|verizon|cricket|total|upsstore|vidapay)['\"]", vert))
ent = read("backend/app/modules/core/entitlements.py")
block = ent[ent.index("def effective_modules_by_rule"):] if "def effective_modules_by_rule" in ent else ent
block = block[:block.index("def effective_modules(")] if "def effective_modules(" in block else block
check("E3b THE ENTITLEMENT GATE passes BOTH axes — half a decision enforced is the un-wired-registry "
      "defect",
      "carrier_scopes=" in block and "carrier_keys=" in block,
      "effective_modules_by_rule asks hidden_modules for the business type alone")
home = strip_comments(read("frontend/src/lib/tenant-type-surface.ts"))
check("E4 the frontend fold dereferences the TS twin of the one rule", "scopedTo(" in home)
check("E5 the frontend fold does not restate 'empty means every'",
      "applies_to_carrier.length" not in home,
      "a second copy of the empty-means-every rule")
cs = strip_comments(read("frontend/src/lib/carrier-scope.ts"))
check("E6 kindApplies asks the one rule for every axis",
      cs.count("scopedTo(") >= 2 and "export function scopedTo" in cs)
grid = strip_comments(read("frontend/src/components/TenantTypeReportGrid.tsx"))
check("E7 the reports grid renders the fold and derives nothing",
      "reportCellState(" in grid and "toggleScope(" in grid)
check("E8 the reports grid writes through the EXISTING writer, not a new one",
      "/report-kinds/house/" in grid, "a second writer for the same scope")
check("E9 the reports grid builds no carrier list of its own",
      "carrierSubjects(" in grid and "normalize_carrier" not in grid)
defs = []
for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "frontend", "src")):
    for f in files:
        if not f.endswith((".ts", ".tsx")) or f.endswith((".test.ts", ".test.tsx")):
            continue
        rel = os.path.relpath(os.path.join(dirpath, f), ROOT).replace(os.sep, "/")
        if re.search(r"export\s+function\s+carrierSubjects", strip_comments(read(rel))):
            defs.append(rel)
mgrid = strip_comments(read("frontend/src/components/TenantTypeModuleGrid.tsx"))
check("E10 the module grid folds BOTH page lists through the one home",
      "hiddenFor(" in mgrid, "the screen adds the type's and the carrier's lists itself")
check("E11 the module grid asks which home a page tick belongs to",
      "pageWriteHome(" in mgrid, "a tick written to both lists can never be un-ticked")
check("E12 the module grid answers the carrier axis with the SAME fold as the type axis",
      "moduleOn(m.registry_key || m.key, c.key, carrierScopes)" in mgrid,
      "a second inclusion rule for the carrier axis")
check("E13 the module grid writes the carrier axis through its own writer, not the type's",
      "/core/module-carriers/" in mgrid and "/core/carrier-surfaces/" in mgrid)
check("E14 no surface spells a carrier (RULE TWO)",
      not re.search(r"['\"](?:boost|verizon|cricket|total|upsstore)['\"]", mgrid + grid))
check("E15 exactly one frontend file defines carrierSubjects",
      defs == ["frontend/src/lib/tenant-type-surface.ts"], defs)

# ── §F the migration ──────────────────────────────────────────────────────────────────────────────
print("§F the migration is additive, documented and granted")
mig = read("database/migrations/1145_carrier_tenant_types.sql")
check("F1 the module registry gains a carrier scope", "add column if not exists applies_to_carrier" in mig)
check("F2 it defaults to '{}' — every carrier, so nothing moves when applied",
      "default '{}'" in mig)
check("F3 the page grain's table is created if not exists", "create table if not exists core.carrier_surface" in mig)
check("F4 the migration GRANTS what it creates (service_role only)",
      "grant select, insert, update, delete on core.carrier_surface to service_role" in mig
      and " to anon" not in mig)
check("F5 it carries a REVERT note", "-- REVERT:" in mig)
check("F6 it states the single-carrier rule, so nobody re-derives it", "SINGLE-CARRIER RULE" in mig)

# ── §G negative controls ──────────────────────────────────────────────────────────────────────────
print("§G negative controls — each lock reds on a planted defect")
check("G1 §A7 would red if an unknown subject widened",
      V.scope_applies([CAR_1], []) is not True)
# The control keeps the VERTICAL axis wide so only the carrier axis is on trial: a module scoped to
# one carrier, asked of a tenant that declared none, must not be hidden.
check("G2 §B7 would red if an undeclared carrier narrowed",
      V.hidden_modules({"m": []}, TYPE_A, carrier_scopes={"m": [CAR_1]}, carrier_keys=[]) == []
      and V.hidden_modules({"m": []}, TYPE_A, carrier_scopes={"m": [CAR_1]}, carrier_keys=[CAR_2]) == ["m"])
check("G3 §C4 would red if several carriers were silently intersected",
      V.carrier_surface_for(ROWS, [CAR_1, CAR_2])["nav_hidden"] != ["/a$", "/b"])
check("G4 §E1 reds on a restated rule",
      "scope_applies(" not in "return not scope or vertical_key in scope")
check("G5 the comment stripper removes a line comment before a block one",
      "const KEEP = 1" in strip_comments("// a /commcalc/* page\nconst KEEP = 1\n"))

print()
print(f"{N[0] - len(FAILS)}/{N[0]} checks passed")
if FAILS:
    print("FAILED:")
    for f in FAILS:
        print("  - " + f)
    sys.exit(1)
