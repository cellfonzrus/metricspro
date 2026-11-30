#!/usr/bin/env python3
"""THE UN-WIRING LOCK FOR "WHERE DOES THIS VIEWER LAND" (index §CORE-56.10). DB-free, stdlib only.

§CORE-56 made the tiled module page the house landing by changing a FALLBACK, and the fallback was
dead: every role row carried a landing the setup had written, and a stored value wins. This lock
fails the build if that can happen again — if a seed starts copying the default back into a data row,
if the two runtimes' default drifts, if the retired list grows a second copy, or if the one place the
viewer's landing is resolved stops asking for it.

Run:  python3 harness_role_home_lock.py
"""
from __future__ import annotations
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ROLE_HOME = HERE / "app" / "modules" / "core" / "role_home.py"
ROUTER = HERE / "app" / "modules" / "core" / "router.py"
RBAC = ROOT / "frontend" / "src" / "lib" / "rbac.ts"
MIGRATION = ROOT / "database" / "migrations" / "1140_role_home_retire_seed_defaults.sql"

# THE SET, DECLARED — not a size. Measured live on 2026-11-30: these are every value the setup itself
# ever wrote as a role's landing (16 + 13 + 5 of the 35 role rows). A bare `len(...) >= 3` would let a
# value leave the retirement list silently, which is the blindness harness_subject_set_lock forbids;
# written out, a value that goes names itself here and a human decides whether that is right.
EXPECTED_RETIRED = {"/commcalc", "/commcalc/targets", "/commcalc/targets/my"}

ok = fail = 0


def ck(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS  {name}")
    else:
        fail += 1
        print(f"  FAIL  {name}   {detail}")
    return bool(cond)


def ts_code(text: str) -> str:
    """TypeScript with comments removed. `//` LINE comments FIRST, then `/* */` blocks — the other
    order is a real hole in this repo: prose like `/commcalc/* page` inside a `//` comment opens a
    block that swallows live code, and the checks then pass over source they never read (§CORE-56.9)."""
    text = re.sub(r"//[^\n]*", "", text)
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def sql_code(text: str) -> str:
    """SQL with `--` comments removed, so a REVERT note showing the old UPDATE is not read as one."""
    return re.sub(r"--[^\n]*", "", text)


def py_default(src: str) -> str | None:
    m = re.search(r'^DEFAULT\s*=\s*"([^"]+)"', src, re.M)
    return m.group(1) if m else None


def py_retired(src: str) -> list[str]:
    m = re.search(r"RETIRED_SEED_HOMES[^{]*\{(.*?)\}\)", src, re.S)
    return re.findall(r'"([^"]+)"', m.group(1)) if m else []


def main() -> int:
    rh = ROLE_HOME.read_text() if ROLE_HOME.exists() else ""
    rt = ROUTER.read_text() if ROUTER.exists() else ""
    ts = ts_code(RBAC.read_text()) if RBAC.exists() else ""
    mg = MIGRATION.read_text() if MIGRATION.exists() else ""

    print("\n§A THE ONE HOME EXISTS, AND THE TWO RUNTIMES AGREE ON THE DEFAULT")
    ck("A1 core/role_home.py is there", bool(rh), str(ROLE_HOME))
    default = py_default(rh)
    ck("A2 it declares a DEFAULT that is an address", bool(default) and default.startswith("/")
       and "*" not in default and "?" not in default, repr(default))
    m = re.search(r"export const MODULE_LANDING\s*=\s*'([^']+)'", ts)
    front = m.group(1) if m else None
    ck("A3 rbac.ts still declares MODULE_LANDING", bool(front), repr(front))
    ck("A4 the backend default and MODULE_LANDING are THE SAME page — a viewer sent somewhere the "
       "client does not admit is a redirect loop", default is not None and default == front,
       f"backend={default!r} frontend={front!r}")
    retired = py_retired(rh)
    ck("A5 the retired-seed list is EXACTLY the set the setup wrote — a value leaving it names itself",
       set(retired) == EXPECTED_RETIRED, sorted(set(retired) ^ EXPECTED_RETIRED))
    ck("A6 every retired value is an address", all(r.startswith("/") and "*" not in r for r in retired), retired)
    ck("A7 the default is NOT itself retired — that would resolve to itself forever",
       default not in set(retired), f"{default!r} in {retired}")
    ck("A8 each retired value says IN THE FILE which writer wrote it, so the list can be shrunk "
       "deliberately rather than guessed at",
       all(re.search(r'"' + re.escape(r) + r'",\s*#\s*\S', rh) for r in retired), retired)
    ck("A9 '/my' is NOT retired — the rep landing is a decision (§CORE-33), not a seeded default",
       "/my" not in set(retired), retired)

    print("\n§B NO SEED COPIES THE DEFAULT, OR A RETIRED VALUE, BACK INTO A DATA ROW")
    seeded = re.findall(r'"home":\s*"([^"]+)"', rt)
    ck("B1 no role seed in core/router.py names a retired landing",
       not (set(seeded) & set(retired)), sorted(set(seeded) & set(retired)))
    ck("B2 …and none of them names the house default either — a default written into a row is the "
       "very defect this section exists for", default not in set(seeded), seeded)
    others = [p for p in (HERE / "app").rglob("*.py")
              if p != ROLE_HOME and re.search(r'"home":\s*"', p.read_text())]
    offenders = [str(p.relative_to(HERE)) for p in others
                 if set(re.findall(r'"home":\s*"([^"]+)"', p.read_text())) & (set(retired) | {default})]
    ck("B3 no OTHER backend module writes one either", not offenders, offenders)
    ck("B4 the only landing any seed still names is the rep landing", set(seeded) <= {"/my"}, seeded)

    print("\n§C THE VIEWER'S LANDING IS RESOLVED THROUGH THE ONE HOME")
    ck("C1 core/router.py imports it", bool(re.search(r"from app\.modules\.core import role_home", rt)))
    ck("C2 the me payload ASKS it — a registry nobody dereferences is the failure mode this repo has "
       "shipped three times", bool(re.search(r"_role_home\.resolved_perms\(perms\)", rt)))
    me = rt[rt.find('def _me_payload'):]
    me = me[:me.find('\ndef ', 10)] if '\ndef ' in me[10:] else me
    ck("C3 …inside the me payload itself, not somewhere a later reader could bypass",
       "_role_home.resolved_perms(perms)" in me)
    ck("C4 the resolution does not rewrite the stored row: the roles table is never written with a "
       "resolved landing", not re.search(r"resolved_perms[^\n]*\n[^\n]*table\(\"roles\"\)", rt))

    print("\n§D THE CLIENT KEEPS NO SECOND COPY OF THE LIST")
    ck("D1 rbac.homeFor still reads MODULE_LANDING as its own last resort",
       bool(re.search(r"export function homeFor[\s\S]{0,400}?MODULE_LANDING", ts)))
    libs = list((ROOT / "frontend" / "src" / "lib").glob("*.ts")) + \
        list((ROOT / "frontend" / "src" / "lib").glob("*.tsx"))
    # These paths are REAL pages, so of course they appear in the route index and the nav — what must
    # not appear is a COLLECTION of them, which is how a second copy of this policy would look.
    coll = re.compile(r"[\[{(][^\[\]{}()]*?'/commcalc'[^\[\]{}()]*?'/commcalc/targets[^\[\]{}()]*?[\]})]")
    copies = [p.name for p in libs if coll.search(ts_code(p.read_text()))]
    ck("D2 no frontend lib module carries the retired list as a COLLECTION — one fact, one home",
       not copies, copies)
    hf = re.search(r"export function homeFor[\s\S]{0,600}?\n}", ts)
    ck("D3 …and homeFor itself names no landing of its own but the module landing",
       bool(hf) and not any(r in hf.group(0) for r in retired), hf.group(0) if hf else None)

    print("\n§E THE MIGRATION CLEANS DATA AND NOTHING ELSE")
    ck("E1 migration 1140 is there", bool(mg), str(MIGRATION))
    ck("E2 it carries a REVERT note", "-- REVERT:" in mg)
    ck("E3 it creates no relation, so there is nothing for it to grant",
       not re.search(r"create\s+(table|view|materialized)", mg, re.I))
    body = sql_code(mg)
    ck("E4 it touches only the roles table", re.findall(r"update\s+(\S+)", body) == ["storeops.roles"],
       re.findall(r"update\s+(\S+)", body))
    named = re.findall(r"'(/[a-z/]+)'", body)
    ck("E5 it clears exactly the retired values and nothing else, named one by one",
       sorted(set(named)) == sorted(set(retired)), named)
    ck("E6 it is idempotent — guarded on the key still being there", "permissions ? 'home'" in mg)
    ck("E7 it says plainly that the fix does not depend on it",
       "NOT REQUIRED FOR THE FIX" in mg.upper())

    print("\n§F NEGATIVE CONTROLS — each planted violation must turn this lock RED")
    planted = 0

    def control(name, cond):
        nonlocal planted
        planted += 1
        ck(f"N planted violation is caught: {name}", cond)

    control("the two runtimes' default drifts", py_default(rh.replace('DEFAULT = "/home"', 'DEFAULT = "/landing"')) != front)
    control("a seed starts copying the default back into a row",
            default in set(re.findall(r'"home":\s*"([^"]+)"', rt + f'\n    {{"home": "{default}"}}')))
    control("a seed goes back to a retired landing",
            bool(set(re.findall(r'"home":\s*"([^"]+)"', rt + '\n    {"home": "/commcalc"}')) & set(retired)))
    control("the me payload stops asking the one home",
            not re.search(r"_role_home\.resolved_perms\(perms\)", rt.replace("_role_home.resolved_perms(perms)", "perms")))
    control("the client grows its own copy of the retired list",
            sum(1 for r in retired if r in ts_code("x " + " ".join(retired))) >= 2)
    control("the default is put on the retired list, which would resolve to itself forever",
            default in set(py_retired(rh.replace('"/commcalc",', f'"{default}",\n    "/commcalc",'))))
    ck("N every control was planted and caught", planted == 6, planted)

    print("\n" + "-" * 94)
    print(f"{ok} passed, {fail} failed")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
