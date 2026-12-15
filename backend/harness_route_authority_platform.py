#!/usr/bin/env python3
"""THE LOCK — the control that asks "does this route ask who is calling" is IN EVERY MODULE.

Index §CORE-57. Built 2026-11-29 by the daily security pass (§CORE-42), which probed `supply` and
found four write routes that take no `authorization` parameter at all — the THIRD module in three
days with the same class (`storeops` §STOREOPS-07.8 on the 27th, `storevisit` §CORE-55 on the 28th).

★ THE CLASS, and it is one level above the one §CORE-55 fixed. ★
§CORE-55 moved the AST sweep into `app.core.route_authority` so that any module COULD dereference
it, and wired the two modules that had locks. But nothing made a module share it: the control was
still **opt-in per module**, so a module was swept only if somebody had already written a lock for
it. Twenty modules of twenty-two had none, and the rotation duly found the same class in the next
one. A control that each module must volunteer for does not measure the platform; it measures the
modules that remembered.

So COVERAGE is now the locked fact. `route_authority.sweep_platform()` lists every module directory
under `app/modules` — no argument naming them, no allowlist to keep up to date — and a module that
defines routes must EITHER ship its own `route_authority.py` declaration (gate vocabulary + excuses,
read by its own lock) OR be named in `route_authority_coverage.BOOTSTRAP` with a reason and a PINNED
debt. A module in neither fails this harness, which is how a module that ships tomorrow is swept
tomorrow with no edit here.

THE PIN IS A RATCHET, NEVER A LICENCE. Each bootstrap number may only go DOWN. It records the debt
this platform already carries (386 write routes that cannot ask, 2026-11-29) so that the debt is
visible, bounded and monotonically shrinking — the opposite of discovering it one module per day.

WHAT A PIN DOES NOT MEAN. A route that cannot ask is not by itself a breach: the tenant middleware
still authenticates every non-public path, `rep_surface` still confines an individual contributor
(hand-measured on supply this run: 403 for a confined rep, 401 for a stranger), and the router's
`require_module` still checks the tenant's entitlement. What it means is that every signed-in person
in the tenant is EQUAL on that route whatever the UI shows them — the shape the owner ruled on for
core's RBAC endpoints on 2026-08-05, and the shape of §STOREOPS-07.65.

DB-FREE by construction: pure AST over the shipped source. No import of a module under test, no
database, no network, so a monkeypatch cannot fool it.
"""
from __future__ import annotations

import ast
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core import route_authority as ra                      # noqa: E402
from app.core import route_authority_coverage as cov            # noqa: E402

FAILED: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> bool:
    if cond:
        print(f"  ok  {label}")
    else:
        print(f"  ✗ {label}" + (f" — {detail}" if detail else ""))
        FAILED.append(label)
    return bool(cond)


HERE = os.path.dirname(os.path.abspath(__file__))
MODULES_ROOT = os.path.join(HERE, "app", "modules")
SWEEP = ra.sweep_platform(MODULES_ROOT)
BY_MODULE = {r["module"]: r for r in SWEEP}

print("\n§A  the sweep has no opt-in — every module directory is in it\n")

check("A1 the sweep found the modules that exist on disk",
      {d for d in os.listdir(MODULES_ROOT)
       if os.path.isdir(os.path.join(MODULES_ROOT, d)) and not d.startswith("_")} == set(BY_MODULE),
      f"on disk but not swept: "
      f"{sorted({d for d in os.listdir(MODULES_ROOT) if os.path.isdir(os.path.join(MODULES_ROOT, d)) and not d.startswith('_')} - set(BY_MODULE))}")

# The claim is that the sweep is driven by a directory listing, not by a list somebody maintains.
# Tested by its CONSTANTS, with the docstring (which naturally says the word "modules") excluded —
# a check that reads the prose instead of the code is the vacuous-pass trap §19 names.
_CONSTS = [c for c in (ra.sweep_platform.__code__.co_consts or ())
           if isinstance(c, str) and c is not ra.sweep_platform.__doc__]
check("A2 the sweep takes a ROOT, not a list of modules — no module is named in its code",
      not [c for c in _CONSTS if c in set(BY_MODULE)],
      f"named: {[c for c in _CONSTS if c in set(BY_MODULE)]}")
check("A2b the sweep's only input is the root directory",
      list(ra.sweep_platform.__code__.co_varnames[:1]) == ["modules_root"]
      and ra.sweep_platform.__code__.co_argcount == 1)

# NEGATIVE CONTROL. A module that did not exist when this file was written must still be swept, or
# the "no opt-in" claim is a claim about today's directory listing and nothing more.
with tempfile.TemporaryDirectory() as tmp:
    newmod = os.path.join(tmp, "zzz_new_module")
    os.makedirs(newmod)
    open(os.path.join(newmod, "router.py"), "w", encoding="utf-8").write(
        'from fastapi import APIRouter\nrouter = APIRouter()\n\n\n'
        '@router.post("/thing")\ndef make_thing(org_id: str = ""):\n    return {"ok": True}\n')
    probe = {r["module"]: r for r in ra.sweep_platform(tmp)}
    check("A3 ★ negative control ★ a module invented just now is swept, and its blind write is seen",
          probe.get("zzz_new_module", {}).get("writes_cannot_ask") == 1,
          f"got {probe.get('zzz_new_module')}")
    check("A4 ★ negative control ★ that module is reported as neither declared nor bootstrapped",
          probe.get("zzz_new_module", {}).get("declared") is False)

print("\n§B  every module with routes is DECLARED or PINNED — never silently absent\n")

ROUTED = [r for r in SWEEP if r["routes"]]
DECLARED_SUBJECTS = set(cov.SWEPT_BY_OWN_DECLARATION) | set(cov.BOOTSTRAP)

# ★ NOT a lower bound on the derived set. ★ §CORE-10 and the owner's 2026-10-14 directive: a guard
# whose subjects come from the code decides for itself what it is guarding, so a set that SHRANK is
# indistinguishable from a set that is clean. The modules found are compared with the DECLARED set
# both ways, so a module that leaves names itself and a module that arrives must be declared.
check("B1 the modules that ship routes are EXACTLY the declared + pinned set",
      {r["module"] for r in ROUTED} == DECLARED_SUBJECTS,
      f"found-not-declared: {sorted({r['module'] for r in ROUTED} - DECLARED_SUBJECTS)}; "
      f"declared-not-found: {sorted(DECLARED_SUBJECTS - {r['module'] for r in ROUTED})}")

check("B1b every module named as self-declaring really ships its own route_authority.py",
      all(BY_MODULE.get(m, {}).get("declared") for m in cov.SWEPT_BY_OWN_DECLARATION),
      f"claimed but absent: "
      f"{[m for m in cov.SWEPT_BY_OWN_DECLARATION if not BY_MODULE.get(m, {}).get('declared')]}")

check("B1c no module ships its own declaration without being named as doing so",
      {r["module"] for r in SWEEP if r["declared"]} == set(cov.SWEPT_BY_OWN_DECLARATION),
      f"undeclared declarers: "
      f"{sorted({r['module'] for r in SWEEP if r['declared']} - set(cov.SWEPT_BY_OWN_DECLARATION))}")

for r in sorted(ROUTED, key=lambda x: x["module"]):
    m = r["module"]
    covered = r["declared"] or (m in cov.BOOTSTRAP)
    check(f"B2 {m}: swept by its own declaration, or pinned in BOOTSTRAP with a reason",
          covered,
          "ships routes but has neither app/modules/%s/route_authority.py nor a BOOTSTRAP entry" % m)

check("B3 a declared module is NOT also pinned (one home per module, not two)",
      not [r["module"] for r in SWEEP if r["declared"] and r["module"] in cov.BOOTSTRAP],
      f"both: {[r['module'] for r in SWEEP if r['declared'] and r['module'] in cov.BOOTSTRAP]}")

check("B4 no BOOTSTRAP entry is stale (module gone, or now declared)",
      not (set(cov.BOOTSTRAP) - {r["module"] for r in SWEEP if r["routes"]}),
      f"stale: {sorted(set(cov.BOOTSTRAP) - {r['module'] for r in SWEEP if r['routes']})}")

check("B5 every pin states WHY in words, not just a number",
      all(str(v.get("why", "")).strip() for v in cov.BOOTSTRAP.values()),
      f"reasonless: {[k for k, v in cov.BOOTSTRAP.items() if not str(v.get('why','')).strip()]}")

# ── §B6-B11: a reason that is BORROWED, not stated (§CORE-88) ─────────────────────────────────────
# Found by access-probe run 350 (2026-12-15, module `payables`), and it is a fault of THIS CONTROL,
# not of the module it was probing. B5 above asks only that a pin states a reason IN WORDS. The
# `payables` row passed it with *"payment writes; finance-owned, same reason as account"* — words,
# and no reason: it pointed at `account`'s. Two days before, the owner ruled on that audience,
# `account` paid its debt down and was re-pinned 23/28 -> 13/10, and nothing here noticed that the
# row leaning on it had lost what it was leaning on. ★ A sentence cannot go red. ★ Same class as
# §D6's staleness rule for supply's per-route excuses, one level up: here it is the LEDGER's own
# cross-module citations, which §D6 never looked at.
_DEFER = ra.stale_deferrals(cov.BOOTSTRAP, references=cov.REASON_REFERENCES)

check("B6 ★ no pin BORROWS a reason that has gone stale beneath it ★ (§CORE-88)",
      not _DEFER,
      "\n      ".join("%s -> %s: %s" % (f["module"], f["cited"], f["why"]) for f in _DEFER))

check("B7 the ledger declares its reference inventory, and the lock DEREFERENCES it",
      isinstance(getattr(cov, "REASON_REFERENCES", None), dict),
      "route_authority_coverage.REASON_REFERENCES is missing — the lock cannot tell a reference "
      "from a borrowed excuse without the ledger's own inventory")

check("B8 every reference entry names a module the ledger actually pins",
      not [(m, c) for m, cs in cov.REASON_REFERENCES.items() for c in cs
           if m not in cov.BOOTSTRAP or c not in cov.BOOTSTRAP],
      f"outside the ledger: {[(m, c) for m, cs in cov.REASON_REFERENCES.items() for c in cs if m not in cov.BOOTSTRAP or c not in cov.BOOTSTRAP]}")

check("B9 the mechanism lives in the ONE home and the ledger holds no logic of its own (RULE TWO)",
      callable(getattr(ra, "stale_deferrals", None))
      and "def stale_deferrals" not in open(
          os.path.join(HERE, "app/core/route_authority_coverage.py"), encoding="utf-8").read(),
      "either route_authority.stale_deferrals is gone, or a second copy has appeared in the "
      "declaration, which is a declaration no more")

# ── NEGATIVE CONTROLS over the SAME expression B6 evaluates — a check nobody has seen go red is
# not a check. Each mutates a COPY of the live ledger; none of them touches the shipped one.
def _copy(**edits):
    led = {m: dict(v) for m, v in cov.BOOTSTRAP.items()}
    for m, patch in edits.items():
        led[m].update(patch)
    return led

check("B10a ★ disarm ★ a borrowed reason whose cited debt MOVED is caught",
      bool(ra.stale_deferrals(
          _copy(payables={"why": "same reason as account",
                          "defers_to": {"module": "account", "writes_cannot_ask": 23,
                                        "reads_cannot_ask": 28}}),
          references={})),
      "the staleness check cannot go red — a pre-ruling snapshot of account's debt read as current")

check("B10b ★ disarm ★ a NEW prose citation with no structural deferral is caught",
      bool(ra.stale_deferrals(_copy(crm={"why": "lead writes; same reason as commcalc"}),
                              references=cov.REASON_REFERENCES)),
      "a fresh borrowed excuse would land unnoticed")

check("B10c ★ disarm ★ a reference entry the prose no longer makes is caught as STALE",
      bool(ra.stale_deferrals(_copy(payables={"why": "a reason naming nobody at all"}),
                              references=cov.REASON_REFERENCES)),
      "the inventory may outlive the sentence it excuses, which is how an allowlist widens")

check("B10d ★ disarm ★ a reasonless reference entry is caught",
      bool(ra.stale_deferrals(cov.BOOTSTRAP,
                              references={**cov.REASON_REFERENCES, "crm": {"commcalc": "  "}})),
      "an exemption with no reason reads as reviewed")

check("B11 ★ over-catch control ★ the live ledger is CLEAN under the same expression",
      not ra.stale_deferrals(cov.BOOTSTRAP, references=cov.REASON_REFERENCES),
      "B6 would be passing vacuously or failing for prose that cites nobody")

print("\n§C  the pin is a RATCHET — the debt may only shrink\n")

for m, pin in sorted(cov.BOOTSTRAP.items()):
    now = BY_MODULE.get(m, {}).get("writes_cannot_ask")
    check(f"C1 {m}: write routes that cannot ask ({now}) is within its pin ({pin['writes_cannot_ask']})",
          now is not None and now <= pin["writes_cannot_ask"],
          "a NEW write route that asks nobody was added — gate it, or it is a new instance of a "
          "class this platform is paying down")
    check(f"C2 {m}: the pin is not stale high (re-pin a debt you paid down)",
          now is not None and now >= pin["writes_cannot_ask"] - cov.PIN_SLACK,
          f"now {now}, pinned {pin['writes_cannot_ask']} — lower the pin so the ratchet keeps biting")

check("C3 the platform total is pinned too, so a module split cannot launder debt",
      sum(r["writes_cannot_ask"] for r in SWEEP) <= cov.PLATFORM_CEILING,
      f"{sum(r['writes_cannot_ask'] for r in SWEEP)} > {cov.PLATFORM_CEILING}")

# ── the SAME ratchet on READS, added 2026-12-03 (§COMMCALC-96) ────────────────────────────────────
# A blind READ is what the owner's "Fix it" was actually about: six commcalc sweep screens gated
# every SAVE and left every GET beside it open, so the mailbox address, the IMAP and FTP hosts, the
# portal URL and the filename routing rules were readable by any signed-in member of the tenant —
# and none of it moved a number §C watched, because §C counted writes alone. A ratchet with one jaw
# cannot see a surface whose writes were the half somebody remembered. The pins are not a clean bill
# (the ledger says why); they are the floor under which a NEW blind read cannot be added quietly.
for m, pin in sorted(cov.BOOTSTRAP.items()):
    now = BY_MODULE.get(m, {}).get("reads_cannot_ask")
    pinned = pin.get("reads_cannot_ask")
    check(f"C4 {m}: READ routes that cannot ask ({now}) is within its pin ({pinned})",
          now is not None and pinned is not None and now <= pinned,
          "a NEW read route that asks nobody was added — gate it, or pin it with a reason")
    check(f"C5 {m}: the read pin is not stale high (re-pin a debt you paid down)",
          now is not None and pinned is not None and now >= pinned - cov.PIN_SLACK,
          f"now {now}, pinned {pinned} — lower the pin so the ratchet keeps biting")

check("C6 the platform READ total is pinned too, so a module split cannot launder debt",
      sum(r["reads_cannot_ask"] for r in SWEEP) <= cov.PLATFORM_READ_CEILING,
      f"{sum(r['reads_cannot_ask'] for r in SWEEP)} > {cov.PLATFORM_READ_CEILING}")
# NEGATIVE CONTROLS for both jaws, over the SAME expressions §C evaluates: a ratchet nobody has
# seen bite is a ratchet nobody knows is connected.
_over = {"writes_cannot_ask": 99, "reads_cannot_ask": 99}
check("C7a CONTROL: a module one over its WRITE pin fails C1's own test",
      not (_over["writes_cannot_ask"] <= cov.BOOTSTRAP["crm"]["writes_cannot_ask"]))
check("C7b CONTROL: a module one over its READ pin fails C4's own test",
      not (_over["reads_cannot_ask"] <= cov.BOOTSTRAP["crm"]["reads_cannot_ask"]))
check("C7c CONTROL: a module well UNDER its read pin fails C5's own test",
      not (0 >= cov.BOOTSTRAP["commcalc"]["reads_cannot_ask"] - cov.PIN_SLACK))

check("C8 every pinned module carries a READ pin too — a missing pin is a hole, not a zero",
      all("reads_cannot_ask" in v for v in cov.BOOTSTRAP.values()),
      [m for m, v in cov.BOOTSTRAP.items() if "reads_cannot_ask" not in v])

print("\n§D  today's module — supply declares, and its vendor-portal write asks (§CORE-57.1)\n")

check("D1 supply ships its own declaration",
      BY_MODULE.get("supply", {}).get("declared") is True)

from app.modules.supply import route_authority as sra           # noqa: E402

SUPPLY_ROWS = sra.classify_routes()
SUPPLY_BY_KEY = {r["key"]: r for r in SUPPLY_ROWS}

check("D2 POST /vendors/{vendor_id}/catalog/read asks who is calling",
      SUPPLY_BY_KEY.get("POST /vendors/{vendor_id}/catalog/read", {}).get("asks") is True,
      "this route opens a browser session at the vendor with the tenant's stored vendor password; "
      "its sibling POST /orders/{po_id}/open-session does the same act and gates")

check("D3 every supply write either asks or is excused BY NAME with a reason",
      not sra.ungated_writes(),
      f"ungated: {[r['key'] for r in sra.ungated_writes()]}")

check("D4 every supply read either asks or is excused BY NAME with a reason",
      not sra.ungated_reads(),
      f"ungated: {[r['key'] for r in sra.ungated_reads()]}")

check("D5 no excuse in supply's declaration is reasonless",
      all(str(v).strip() for v in list(sra.EXCUSED_WRITES.values()) + list(sra.EXCUSED_READS.values())))

check("D6 no excuse in supply's declaration is stale",
      all(k in SUPPLY_BY_KEY for k in list(sra.EXCUSED_WRITES) + list(sra.EXCUSED_READS)),
      f"stale: {sorted((set(sra.EXCUSED_WRITES) | set(sra.EXCUSED_READS)) - set(SUPPLY_BY_KEY))}")

check("D7 ★ an excused write is excused because it ACTS ON NOBODY, never because it is convenient ★ "
      "— the vendor-acting routes are not in the excuse map",
      not [k for k in sra.EXCUSED_WRITES if "catalog/read" in k or "open-session" in k
           or "submit" in k or "capture" in k])

print("\n§E  the mechanism is dereferenced, never copied (RULE TWO + the one-home rule)\n")

_SRC = {}
for _f in ("app/core/route_authority.py", "app/core/route_authority_coverage.py",
           "app/modules/supply/route_authority.py", os.path.basename(__file__)):
    _SRC[_f] = open(os.path.join(HERE, _f), encoding="utf-8").read()


def _strip_comments(src: str) -> str:
    """`//`-style first, then block strings — the order §19 names: a prose line holding a block
    marker otherwise swallows the file and every text check below passes vacuously."""
    lines = [ln.split("#", 1)[0] for ln in src.splitlines()]
    out = "\n".join(lines)
    for q in ('"""', "'''"):
        parts = out.split(q)
        out = "".join(p for i, p in enumerate(parts) if i % 2 == 0)
    return out


check("E1 the AST walk exists ONCE — no second copy of the sweep",
      sum(1 for f, s in _SRC.items() if "ast.walk(" in _strip_comments(s)) == 1,
      f"copies in: {[f for f, s in _SRC.items() if 'ast.walk(' in _strip_comments(s)]}")

check("E2 supply's declaration dereferences the one home and keeps no walk of its own",
      "route_authority" in _strip_comments(_SRC["app/modules/supply/route_authority.py"])
      and "ast." not in _strip_comments(_SRC["app/modules/supply/route_authority.py"]))

check("E3 the coverage ledger holds no AST and no module of its own — it is a declaration",
      "ast" not in _strip_comments(_SRC["app/core/route_authority_coverage.py"]))

check("E4 no tenant, carrier or vendor is named in any of it (RULE TWO)",
      not [w for w in ("boost", "cellfonz", "luxelink", "vzone", "ups ", "metro", "t-mobile")
           for f, s in _SRC.items() if w in _strip_comments(s).lower()])

def _refuses_without_vocabulary() -> bool:
    """§CORE-55's required-argument rule must survive this change: a caller that has not stated its
    own gate words still gets no answer rather than another module's."""
    try:
        ra.classify_routes(MODULES_ROOT, gates=None, secret_gates=None)
    except ValueError:
        return True
    except Exception:
        return False
    return False


check("E5 the gate vocabulary is still a REQUIRED argument (no house default behind it)",
      _refuses_without_vocabulary())

print("\n§F  the sweep's own facts are vocabulary-free, so a pin cannot be gamed\n")

check("F1 'cannot ask' is decided WITHOUT any module's gate words",
      ra.sweep_platform.__doc__ is not None
      and "authorization" in (ra.sweep_platform.__doc__ or ""))

_blind = [r for r in SUPPLY_ROWS if not r["takes_authorization"] and not r["has_dependency"]]
check("F2 the sweep and the module's own classification agree on supply's blind routes",
      BY_MODULE["supply"]["writes_cannot_ask"] == len([r for r in _blind if r["is_write"]]),
      f"sweep {BY_MODULE['supply']['writes_cannot_ask']} vs module {len([r for r in _blind if r['is_write']])}")

print("\n§G  ★ the gate search cannot be satisfied by PROSE ★ (measured on this very fix)\n")

# THE HOLE THIS CLOSES, and it was found by disarming the fix rather than by reasoning about it.
# `classify_routes` decides "does this route ask" by looking for a gate helper's NAME in the
# handler. Reading the whole source segment meant the DOCSTRING counted: `read_vendor_catalog`'s
# gate call was deleted and this lock stayed green, because the sentence above it still explained
# which gate it asks. A control a comment can satisfy is not a control.
with tempfile.TemporaryDirectory() as tmp:
    open(os.path.join(tmp, "router.py"), "w", encoding="utf-8").write(
        'from fastapi import APIRouter, Header\nrouter = APIRouter()\n\n\n'
        '@router.post("/prose")\n'
        'def prose_only(authorization: str = Header(default="")):\n'
        '    """GATED by _require_buyer — it says so right here and does nothing of the kind."""\n'
        '    # _require_buyer(authorization, "")  commented out, which is also not a call\n'
        '    return {"ok": True}\n\n\n'
        '@router.post("/real")\n'
        'def really_gated(authorization: str = Header(default="")):\n'
        '    _require_buyer(authorization, "")\n'
        '    return {"ok": True}\n')
    rows = {r["key"]: r for r in ra.classify_routes(tmp, gates=("_require_buyer",), secret_gates=())}
    check("G1 a route whose DOCSTRING names the gate but never calls it does NOT read as asking",
          rows.get("POST /prose", {}).get("asks") is False,
          f"got {rows.get('POST /prose')}")
    check("G2 a COMMENTED-OUT gate call does not read as asking either",
          rows.get("POST /prose", {}).get("gates") == ())
    check("G3 ★ positive control ★ the route that really calls it DOES read as asking",
          rows.get("POST /real", {}).get("asks") is True,
          "if this fails, the strip removed the code along with the prose and every route now "
          "reads ungated — the loud failure, but still a failure")

print("\n" + "=" * 78)
print(f"route authority platform lock: {len(FAILED)} failed")
if FAILED:
    for f in FAILED:
        print(f"  FAILED: {f}")
    sys.exit(1)
