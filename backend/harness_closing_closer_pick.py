"""PROOF + LOCK: whose name a daily closing is submitted under (owner 2026-09-26, index §29.7).

Owner, verbatim: *"while submitting the daily closing the employee name should default to the person who is
signed in, only the DM and above should get the option to select any body other than themselves"*.

ONE rule — `app/modules/closing/closer_pick.py` — enforced by the server (`closing/router.create_row` →
`_closer_gate`) and mirrored for the screen by `rbac.canPickAnyCloser` (the form offers the picker only when
it says yes). This harness proves the rule and fails the build if the server stops asking it, the screen
stops mirroring it, or the two drift.

  A. the rule: rep / store manager → own name only (case + spacing insensitive); DM (market), region and
     company-wide → anyone; platform super admin → anyone; an explicit Roles grant wins either way;
     a caller with no name on file is refused with a reason, never waved through
  B. the server asks it: create_row calls _closer_gate before anything is written, and _closer_gate asks
     closer_pick.verdict with the login's full name + employee-record name
  C. the screen mirrors it: same grant key, same scope tiers; the form gates the picker on canPickAnyCloser
     and otherwise shows the signed-in name read-only (a saved draft cannot override it)
  D. the Roles page can grant/withdraw it (DATA_GRANTS carries the key)
  E. registered in the index

PURE / DB-FREE: imports the pure module and reads sources as text.
"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from app.modules.closing import closer_pick as cp  # noqa: E402

FAILS = []


def check(name, ok, why=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  -- " + why))
    if not ok:
        FAILS.append(name)


def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as f:
        return f.read()


# ── A. the rule ──────────────────────────────────────────────────────────────────────────────────
print("A. the rule")
me = cp.own_names("Ennio Rodas", "Rodas, Ennio")
rep = {"__resolved": True, "scope": "store"}
selfp = {"__resolved": True, "scope": "self"}
dm = {"__resolved": True, "scope": "market"}
region = {"__resolved": True, "scope": "region"}
admin = {"__resolved": True, "scope": "all"}
check("A1 rep submitting under own name passes", cp.verdict(rep, "Ennio Rodas", me)[0])
check("A2 own name is case/spacing insensitive", cp.verdict(rep, "  ennio   RODAS ", me)[0])
check("A3 the employee-record spelling is also own", cp.verdict(rep, "Rodas, Ennio", me)[0])
ok, why = cp.verdict(rep, "Someone Else", me)
check("A4 rep under someone else's name is REFUSED with a reason", not ok and "own name" in why)
check("A5 self-scope behaves like a rep", not cp.verdict(selfp, "Someone Else", me)[0])
check("A6 DM (market scope) may pick anyone", cp.verdict(dm, "Someone Else", me)[0])
check("A7 region scope may pick anyone", cp.verdict(region, "Someone Else", me)[0])
check("A8 company-wide may pick anyone", cp.verdict(admin, "Someone Else", me)[0])
check("A9 no scope set reads as company-wide (house default)", cp.may_pick_any({"__resolved": True}))
check("A10 platform super admin may pick anyone", cp.verdict({"__super_admin": True, "scope": "store"}, "X", me)[0])
check("A11 explicit grant lets a store manager pick anyone",
      cp.verdict({"scope": "store", "data": {cp.GRANT_KEY: True}}, "Someone Else", me)[0])
check("A12 explicit withdrawal locks a DM to their own name",
      not cp.verdict({"scope": "market", "data": {cp.GRANT_KEY: False}}, "Someone Else", me)[0])
ok, why = cp.verdict(rep, "Anyone", set())
check("A13 a rep with no name on file is refused, told why", not ok and "no name on file" in why)
check("A14 own_names drops blanks", cp.own_names("", None, "  ") == set())

def _raises(fn):
    """True when `fn()` refuses rather than answering — used to prove a REQUIRED argument is really
    required (a default would make every assertion above answerable with another module's words)."""
    try:
        fn()
        return False
    except Exception:
        return True


# ── B. the server asks it ────────────────────────────────────────────────────────────────────────
print("B. the server asks it")
router = read("backend/app/modules/closing/router.py")
m = re.search(r"async def create_row\(.*?\n(?=@router\.|\ndef |\nasync def )", router, re.S)
body = m.group(0) if m else ""
check("B1 create_row takes the Authorization header", "authorization: str = Header(" in body[:300])
gate_at = body.find("_closer_gate(client, org_id, authorization, payload.get(\"employee_name\"))")
write_at = min([i for i in (body.find(".insert("), body.find(".update(")) if i >= 0] or [len(body)])
check("B2 create_row calls _closer_gate before any write", 0 <= gate_at < write_at, "gate missing or after the write")
g = re.search(r"def _closer_gate\(.*?\n(?=\ndef |\nasync def |@router\.)", router, re.S)
gs = g.group(0) if g else ""
# The two facts the rule needs — the caller's perms and the caller's own names — moved into
# `_closer_verdict` on 2026-12-07 (§CORE-72) so the READS could ask the identical question. The
# expectations are unchanged; they are asserted where the code now lives, and B3b pins that the gate
# DEREFERENCES that one answer instead of resolving its own.
v = re.search(r"def _closer_verdict\(.*?\n(?=\ndef |\nasync def |@router\.)", router, re.S)
vs = v.group(0) if v else ""
check("B3 the one answer asks closer_pick.verdict", "closer_pick.verdict(perms, person_name, names)" in vs)
check("B3b _closer_gate dereferences it rather than resolving its own",
      "_closer_verdict(client, org_id, authorization, submitted_name)" in gs
      and "_caller_perms(" not in gs and "closer_pick.verdict(" not in gs)
check("B4 own names = login full_name + employee record name",
      "full_name" in vs and "employee_id" in vs and "closer_pick.own_names(" in vs)
check("B4b a caller nobody could identify is refused BEFORE the rule is asked (§CORE-72)",
      'if not perms.get("__resolved"):' in vs
      and vs.find('__resolved') < vs.find("closer_pick.verdict("))
# B5 (updated 2026-10-02, index §29.11): the gate no longer raises its own 403. It RETURNS one of
# two declared refusal codes and `create_row` refuses through the one audited raise site, so the
# refusal is recorded in commcalc.closing_attempt instead of vanishing — which is what made a
# missing closing unexplainable. Still a 403, still carrying the reason; the reason now has a home.
from app.modules.closing import submit_refusal as _sr                        # noqa: E402
check("B5a the gate returns a declared refusal code rather than raising its own 403",
      "HTTPException(403" not in gs
      and 'return "closer_no_name" if not names else "closer_not_permitted"' in gs)
check("B5b both codes are declared, and both answer 403 carrying the reason",
      all(c in _sr.REFUSALS and _sr.status_for(c) == 403 and _sr.message_for(c)
          for c in ("closer_no_name", "closer_not_permitted")))
check("B5c create_row refuses on the returned code through the audited raise site",
      "if _gate_code:" in body and "_refuse(client, org_id, d, body, _gate_code," in body)
check("B6 no second copy of the tiers in the router", "PICK_ANY_SCOPES" not in router and "'market', 'region'" not in router)

# ── C. the screen mirrors it ─────────────────────────────────────────────────────────────────────
print("C. the screen mirrors it")
rbac = read("frontend/src/lib/rbac.ts")
mk = re.search(r"export const CLOSER_PICK_ANY_GRANT = '([^']+)'", rbac)
check("C1 same grant key", bool(mk) and mk.group(1) == cp.GRANT_KEY, "drift")
ms = re.search(r"export const CLOSER_PICK_ANY_SCOPES: readonly string\[\] = \[([^\]]*)\]", rbac)
fe_scopes = tuple(re.findall(r"'([^']+)'", ms.group(1))) if ms else ()
check("C2 same scope tiers %s" % (fe_scopes,), fe_scopes == tuple(cp.PICK_ANY_SCOPES), "drift")
form = read("frontend/src/components/ClosingSubmitForm.tsx")
check("C3 the form asks canPickAnyCloser", "canPickAnyCloser(permissions, isPlatformAdmin(user))" in form)
check("C4 the picker is offered only when allowed", "{pickAny ? (" in form and "<EntityPicker options={empOptions}" in form)
check("C5 otherwise the signed-in name, read-only, and never a draft's name",
      "const employeeName = pickAny ? (f.employee_name || (nameTouched ? '' : prefillName)) : lockedName" in form
      and "readOnly" in form)

# ── D. configurable per role ─────────────────────────────────────────────────────────────────────
print("D. configurable per role")
check("D1 DATA_GRANTS lists the key (Roles page tick box)", "{ key: '%s'" % cp.GRANT_KEY in rbac)


# ── F. EVERY person-keyed closing READ asks the same one answer (§CORE-72) ────────────────────────
# Added 2026-12-07 after the daily access pass measured a confined sales rep reading a COLLEAGUE's
# closing state by typing their name into the query string. §B locks the WRITE; this locks the reads,
# so the next person-keyed read cannot ship un-wired — which is how these two came to exist beside a
# gated submit on the same screen.
print("F. every person-keyed closing READ asks it too (§CORE-72)")
from app.core import route_authority as _ra                                  # noqa: E402

PERSON_PARAMS = ("employee_name", "employee_id")
GATE = "_require_own_person"
# EXCUSED BY NAME, WITH A REASON — never a silent omission, and never a shape ("everything in this
# file"), because an excuse that forgives a pattern forgives tomorrow's route too.
EXCUSED_READS = {
    "GET /envelope-url": (
        "a manager-only surface: `rep_surface.api_allowed` refuses it to every confined employee in "
        "every tenant (MEASURED on production 2026-12-07 — 403 `not_your_access` for both NY "
        "LOGISTICS reps, 401 anonymous). What it still does not ask is WHOSE STORE the envelope "
        "belongs to, and that is the scope question (`core.scope`), not this gate's; it needs a "
        "manager test account to measure and is reported to the owner, not patched blind."),
    "GET /expenses": (
        "same: manager-only (403 for both reps, measured 2026-12-07), and `employee_id` here names "
        "whose EXPENSE a store's closing booked, not whose closing is being read."),
}
_rows = _ra.classify_routes(os.path.join(ROOT, "backend", "app", "modules", "closing"),
                            gates=(GATE, "_closer_gate"), secret_gates=("x_run_secret",))
_person = _ra.person_keyed_routes(_rows, person_params=PERSON_PARAMS)
_open = _ra.person_reads_not_gated(_rows, person_params=PERSON_PARAMS, gate=GATE,
                                   excused=EXCUSED_READS)
check("F1 no person-keyed closing READ is left un-gated and un-excused",
      not _open, "; ".join(r["key"] for r in _open))
# ANTI-VACUITY, and it names the EXACT set rather than a lower bound: a `>= 2` would be met by a
# sweep that found the two excused routes and lost both real ones (harness_subject_set_lock §B1's
# lesson, 2026-12-02).
_gated = {r["key"] for r in _person if not r["is_write"] and GATE in r["body"]}
check("F2 the sweep really found the two reads the probe measured",
      _gated == {"GET /resume", "GET /entry-quality/me"}, repr(sorted(_gated)))
check("F3 both reads can SEE the caller — a route with no `authorization` cannot ask",
      all("authorization" in dict((r["key"], r["params"]) for r in _person)[k]
          for k in ("GET /resume", "GET /entry-quality/me")))
check("F4 the gate raises rather than returning a code a caller could ignore",
      "raise HTTPException(403" in re.search(
          r"def _require_own_person\(.*?\n(?=\ndef |\nasync def |@router\.)", router, re.S).group(0))
check("F5 every excuse carries a reason somebody can argue with",
      all(isinstance(v, str) and len(v) > 60 for v in EXCUSED_READS.values()))
check("F6 the shared predicate refuses to answer without the module's own vocabulary",
      _raises(lambda: _ra.person_keyed_routes(_rows, person_params=()))
      and _raises(lambda: _ra.person_reads_not_gated(_rows, person_params=PERSON_PARAMS,
                                                     gate=GATE, excused=None)))

# ── E. registered ────────────────────────────────────────────────────────────────────────────────
print("E. registered")
idx = read("docs/SYSTEM_DATA_FLOW_INDEX.md")
check("E1 index §29.7 documents it", "### 29.7" in idx and "harness_closing_closer_pick.py" in idx)
check("E2 index §CORE-72 documents the read side", "§CORE-72" in idx and "_require_own_person" in idx)

print()
print("%d FAIL(s)" % len(FAILS) if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
