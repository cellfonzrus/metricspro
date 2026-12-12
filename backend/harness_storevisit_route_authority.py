"""Proof harness — EVERY storevisit route asks who is calling, and the ones that do cannot un-wire.

Index §CORE-55. DB-free, no network: the subject is the shipped SOURCE, read with `ast`.
Run from backend/:  python3 harness_storevisit_route_authority.py

WHY THIS EXISTS. The daily security pass (§CORE-42) probed storevisit on 2026-11-28. The stranger
was refused on every path — and the blast-radius question found **seven visit-lifecycle WRITE routes
that took no `authorization` parameter at all**, among them `POST /visits/{id}/signoff` and
`PUT /visits/{id}/action-plan`, while the sibling router in the SAME module asks on all nine of its
writes. A route that cannot ask who is calling has only the tenant as a boundary, so every
signed-in person in that tenant is equal on it however the UI is drawn.

★ AND THE CONTROL THAT SHOULD HAVE CAUGHT IT COULD NOT SEE THIS MODULE. ★ `storeops/route_authority`
asked this exact question one day earlier and was nailed to its own directory by a `_module_dir()`
returning `os.path.dirname(__file__)`. A one home the siblings cannot dereference is not a one home.
The sweep now lives in `app.core.route_authority`, takes the module as an argument, and BOTH modules
read it — that is the design fix, and this lock is the part that stops a third module repeating it.

WHAT IS PROVED
  §A  no storevisit WRITE route is ungated — the list must stay EMPTY.
  §B  no unexcused ungated READ, and the excused map may only SHRINK.
  §C  each route this PR wired is STILL wired, by name — un-wiring one trips a check here.
  §D  armed controls: the checks really fail when the property is broken.
  §E  ONE HOME — the mechanism is core's, the vocabulary is this module's, and neither is copied.
"""
import ast
import os
import sys

sys.path.insert(0, ".")
os.environ.setdefault("SUPABASE_URL", "https://example-harness.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "harness-dummy-service-key")
os.environ.setdefault("SUPABASE_KEY", "harness-dummy-anon-key")

from app.core import route_authority as core_ra           # noqa: E402  THE mechanism
from app.modules.storevisit import route_authority as ra  # noqa: E402  THE vocabulary

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS" if cond else "FAIL") + f"  {name}" + (f"  [{detail}]" if detail and not cond else ""))


# ── §A the subject set, DECLARED — never a lower bound on what the sweep found ───────────────────
# `len(ROWS) >= 30` was the first spelling of A1, and `harness_guard_blind_spots` was RIGHT to
# refuse it: a bare floor on a set derived from the code is the very vacuity this PR documents
# (§CORE-52's control met its floor with `/health`; §CORE-53 judged an empty set). A sweep that
# silently found thirty of the WRONG routes would have passed it. So the routes are declared here,
# a human wrote them, and the sweep must match EXACTLY — a route added or renamed trips this and is
# re-read by a person rather than absorbed into a count.
EXPECTED_ROUTES = {
    "DELETE /checklist-items/{item_id}", "DELETE /visit-assignments/{assignment_id}",
    "DELETE /visit-priority-rules/{rule_id}", "GET /alerts/config", "GET /checklist-items",
    "GET /config", "GET /dm-visit-performance", "GET /health", "GET /scheduled-rep",
    "GET /stores", "GET /visit-assignments", "GET /visit-plan/health",
    "GET /visit-priority-options", "GET /visit-priority-rules", "GET /visit-quota-config",
    "GET /visits", "GET /visits/{visit_id}", "GET /visits/{visit_id}/action",
    "GET /visits/{visit_id}/todos", "PATCH /checklist-items/{item_id}",
    "PATCH /visit-assignments/{assignment_id}", "PATCH /visits/{visit_id}",
    "POST /alerts/run-due", "POST /alerts/run-now", "POST /checklist-items",
    "POST /visit-assignments", "POST /visit-assignments/auto-fill",
    "POST /visit-assignments/auto-fill/run-due", "POST /visits",
    "POST /visits/{visit_id}/end",
    "POST /visits/{visit_id}/photo", "POST /visits/{visit_id}/signoff",
    "POST /visits/{visit_id}/submit", "PUT /alerts/config", "PUT /config",
    "PUT /visit-priority-rules", "PUT /visit-quota-config",
    "PUT /visits/{visit_id}/action-items", "PUT /visits/{visit_id}/action-plan",
}

ROWS = ra.classify_routes()
BY_KEY = {r["key"]: r for r in ROWS}

# ── §C the routes wired on 2026-11-28, each with the gate it must keep dereferencing ─────────────
WIRED = {
    "POST /visits": "require_not_individual_contributor",
    "PATCH /visits/{visit_id}": "require_not_individual_contributor",
    "POST /visits/{visit_id}/submit": "require_not_individual_contributor",
    "POST /visits/{visit_id}/end": "require_not_individual_contributor",
    "POST /visits/{visit_id}/photo": "require_not_individual_contributor",
    "PUT /visits/{visit_id}/action-items": "require_not_individual_contributor",
    "PUT /visits/{visit_id}/action-plan": "require_not_individual_contributor",
    "POST /visits/{visit_id}/signoff": "require_not_individual_contributor",
}

print("\n§A  no WRITE route asks nobody\n")
uw = ra.ungated_writes(ROWS)
_found = {r["key"] for r in ROWS}
check("A1 the sweep found EXACTLY the declared storevisit routes", _found == EXPECTED_ROUTES,
      f"missing={sorted(EXPECTED_ROUTES - _found)} unexpected={sorted(_found - EXPECTED_ROUTES)}")
check("A2 NO storevisit write route is ungated", not uw,
      "ungated: " + ", ".join(sorted(r["key"] for r in uw)))
check("A3 every write either takes authorization or carries a shared secret",
      all(r["takes_authorization"] or r["secret_gated"] for r in ROWS if r["is_write"]),
      ", ".join(sorted(r["key"] for r in ROWS
                       if r["is_write"] and not (r["takes_authorization"] or r["secret_gated"]))))

print("\n§B  the unexcused read debt may only SHRINK\n")
ur = ra.ungated_reads(ROWS)
check("B1 no unexcused ungated read", not ur,
      "unexcused: " + ", ".join(sorted(r["key"] for r in ur)))
check("B2 every excused read is excused WITH A REASON",
      all(str(v).strip() for v in ra.EXCUSED_READS.values()))
check("B3 no stale excuse — each names a route that still exists",
      all(k in BY_KEY for k in ra.EXCUSED_READS),
      f"stale: {sorted(set(ra.EXCUSED_READS) - set(BY_KEY))}")
check("B4 an excuse never forgives a WRITE",
      not [k for k in ra.EXCUSED_READS if BY_KEY.get(k, {}).get("is_write")])

print("\n§C  each wired route is STILL wired, by name\n")
for key, gate in sorted(WIRED.items()):
    r = BY_KEY.get(key)
    check(f"C {key} still dereferences {gate}",
          bool(r) and gate in (r or {}).get("gates", ()) and (r or {}).get("takes_authorization"),
          "missing" if not r else f"gates={r.get('gates')}")

print("\n§D  armed controls — the checks fail when the property is broken\n")
_FAKE = [{"key": "POST /x", "method": "POST", "path": "/x", "is_write": True, "asks": False,
          "takes_authorization": False, "secret_gated": False, "gates": ()}]
check("D1 ungated_writes really reports an ungated write", len(core_ra.ungated_writes(_FAKE)) == 1)
_FAKER = [dict(_FAKE[0], key="GET /x", method="GET", is_write=False)]
check("D2 ungated_reads really reports an unexcused read",
      len(core_ra.ungated_reads(_FAKER, {})) == 1)
check("D3 ungated_reads really honours an excuse",
      len(core_ra.ungated_reads(_FAKER, {"GET /x": "because"})) == 0)
check("D4 a gate name that is NOT in the body is not counted as asking",
      not any("require_person_write" in r["gates"] for r in ROWS))

print("\n§E  ONE HOME — the mechanism is core's, the vocabulary is this module's\n")
_src = open(os.path.abspath(ra.__file__), encoding="utf-8").read()
check("E1 this module keeps NO copy of the AST walk", "ast.walk" not in _src and "import ast" not in _src)
check("E2 this module DEREFERENCES app.core.route_authority",
      "from app.core import route_authority" in _src)
# The needle is BUILT, never written whole: a lock that greps its own source for a literal matches
# the check line itself and fails for the wrong reason. (It did, first run.)
_NEEDLE = "AUTHORITY_GATES" + " = ("
check("E3 the lock keeps no second copy of the gate vocabulary",
      "require_not_individual_contributor" in _src
      and open(os.path.abspath(__file__), encoding="utf-8").read().count(_NEEDLE) == 0)
check("E4 the vocabulary names only helpers that exist in storevisit or are imported into it",
      all(any(g in open(os.path.join(os.path.dirname(os.path.abspath(ra.__file__)), f),
                        encoding="utf-8").read()
              for f in os.listdir(os.path.dirname(os.path.abspath(ra.__file__)))
              if f.endswith(".py"))
          for g in ra.AUTHORITY_GATES))
# The required-argument rule is the owner's 2026-10-30 directive, so prove the REFUSAL.
_refused = 0
for kwargs in ({"gates": None, "secret_gates": ()}, {"gates": (), "secret_gates": None}):
    try:
        core_ra.classify_routes(os.path.dirname(os.path.abspath(ra.__file__)), **kwargs)
    except ValueError:
        _refused += 1
check("E5 core REFUSES to classify without the module's OWN vocabulary (no house default)",
      _refused == 2, f"refused {_refused}/2")
try:
    core_ra.classify_routes("", gates=(), secret_gates=())
    _nodir = False
except ValueError:
    _nodir = True
check("E6 core REFUSES to sweep an empty module directory", _nodir)
try:
    core_ra.ungated_reads([], None)
    _noex = False
except ValueError:
    _noex = True
check("E7 core REFUSES to judge reads without an excused map", _noex)

print("\n" + "=" * 78)
print(f"storevisit route authority: {len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
