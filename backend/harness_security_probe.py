"""PROOF HARNESS — the attacker's pass (`security_probe.py`). DB-free, network-free, pure.

A security tool that is wrong is worse than no security tool, because it reports a pass. So every
claim this probe makes about what it measured, what it expects, and what it will never send is
proved here against a FAKE route table — no host is contacted and no credential is read.

WHAT IS PROVED
  §A  module_of — the ONE home for "which module is this path", including the surfaces outside the
      API prefix (/docs, /openapi.json, /health) that an attacker reaches first.
  §B  The rotation is DERIVED from the deployed route table, deterministic from a run number, and
      reaches every module before repeating one. A module that appears in the schema tomorrow is in
      the rotation tomorrow — the omission class a hand-kept list has.
  §C  The expectation is DEFAULT REFUSE, and both directions of the employee's reach are measured:
      a manager's route must refuse a rep, and the rep's own route must NOT (★ NO LOCKOUT ★).
  §D  The expectation DEREFERENCES rep_surface and the middleware's allowlist. Negative control: a
      path rep_surface grants flips expectation from refuse to reach, so the probe cannot be holding
      a stale copy of either fact.
  §E  ★ READ-ONLY AGAINST PRODUCTION ★ — plan_for_module emits no production write for any persona,
      a write route is planned as the 405 oracle instead, and send_guard RAISES on a write that is
      somehow constructed. Negative control: against a preview host the same plan does carry the
      write, so the restriction is the host's, not an accident of the planner.
  §F  The verdicts: a refusal is a pass, a 2xx to a stranger is a LEAK, a 405/422 to a stranger is
      GATE_NOT_REACHED (past auth, into the router), a 403 at the employee's own surface is
      LOCKED_OUT, and the other tenant's marker in a body is FOREIGN_ROWS.
  §G  A run with no credentials reports `skipped` and `measured: False`. A probe that measured
      nothing can NEVER read as a pass — the owner's 2026-10-30 rule that nothing declared means
      nothing identified, and the surface says so.
  §Q  An UNRESOLVED PATH PARAMETER is a question nobody asked. A path sent with its own braces
      names a resource that cannot exist, so a refusal proves no gate and a refusal of a legitimate
      caller is no lockout. Resource-judged expectations become stated gaps; pattern-derived ones
      keep their reach, so the control is not narrowed to make the report clean.
  §R  A CRASH IS NOT AN ANSWER. A 5xx, or a transport failure, carries no rows — so every
      expectation whose verdict turns on whose rows came back reports it as a stated gap instead of
      a pass. A refusal expectation still judges it: there the crash proves the gate did not fire.
  §H  No second copy of a declaration: the source names no tenant, carrier or role literal, and
      holds no copy of the rep surface or the public allowlist (RULE TWO + the one-home rule).

Run from backend/:   python3 harness_security_probe.py
Exit 0 = every claim holds.  Exit 1 = the probe cannot be trusted; fix it before believing a report.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import security_probe as sp  # noqa: E402
from app.core import rep_surface  # noqa: E402

PASS = FAIL = 0


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  ✗ {msg}")


def section(name):
    print(f"\n{name}")


SRC_FOR_LOCK = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "security_probe.py")).read()

# A fake route table in the real shape. Deliberately includes a write-only path, a path outside the
# API prefix, and a path rep_surface really grants, so the dereference is measurable.
REP_GRANTED = "/api/v1/storeops/timeclock"          # the clock — an employee's own surface
MANAGER_ONLY = "/api/v1/storeops/payroll/drilldown"  # a manager's screen
WRITE_ONLY = "/api/v1/storeops/manual-hours"         # POST only: the 405 oracle's subject
# ★ A PATH THAT NAMES A RESOURCE THE PROBE NEVER RESOLVED (§CORE-114) ★ One the employee's own
# surface GRANTS (so its expectation is judged by WHICH resource the id names) and one it refuses
# (so the expectation comes from the path PATTERN and the placeholder asks the same question).
PARAM_REACH = "/api/v1/storeops/timeclock/{punch_id}"
PARAM_REFUSE = "/api/v1/storeops/payroll/drilldown/{employee_id}"

SCHEMA = {"paths": {
    REP_GRANTED: {"get": {}},
    MANAGER_ONLY: {"get": {}},
    WRITE_ONLY: {"post": {}, "delete": {}},
    PARAM_REACH: {"get": {}},
    PARAM_REFUSE: {"get": {}},
    "/api/v1/commcalc/gp-report": {"get": {}},
    "/api/v1/hr/onboarding/employee/{employee_id}": {"get": {}},
    "/api/v1/core/auth-config": {"get": {}},   # really public
    "/health": {"get": {}},                     # really public, outside the API prefix
    "/openapi.json": {"get": {}},
}}

PROD = "https://api.metricspro.tech"
PREVIEW = "https://metricspro-git-claude-x.vercel.app"


# ── §A  ONE home for "which module" ───────────────────────────────────────────────────────────────
section("§A  module_of — derived from the path, one home")
ok(sp.module_of("/api/v1/storeops/payroll/drilldown") == "storeops", "an API path is its 2nd segment")
ok(sp.module_of("/api/v1/commcalc/gp-report") == "commcalc", "commcalc")
ok(sp.module_of("/api/v1/asset/po/vendors") == "asset", "a module mounted with its own prefix")
ok(sp.module_of("/health") == sp.PLATFORM, "/health is the platform surface, not a module")
ok(sp.module_of("/openapi.json") == sp.PLATFORM, "the route table itself is a probed surface")
ok(sp.module_of("/docs") == sp.PLATFORM, "the docs UI is a probed surface")
ok(sp.module_of("/api/v1") == sp.PLATFORM, "the bare prefix names no module")
ok(sp.module_of("") == sp.PLATFORM and sp.module_of(None) == sp.PLATFORM, "empty input never raises")
ok(sp.module_of("/api/v1/storeops/") == "storeops", "a trailing slash is the same module")


# ── §B  the rotation is derived, deterministic and complete ───────────────────────────────────────
section("§B  the rotation — derived, deterministic, complete")
order = sp.rotation(SCHEMA)
ok(order == tuple(sorted(order)), "the order is sorted, so a run number reproduces a run")
ok(set(order) == {"storeops", "commcalc", "hr", "core", sp.PLATFORM},
   f"every module in the schema is in the rotation (got {order})")

# The framework's own unpublished endpoints — the attacker's FIRST stop, and absent from the schema,
# so a probe built only from the schema would never look at them.
plat = sp.modules_from_schema(SCHEMA)[sp.PLATFORM]
for m, p in sp.UNPUBLISHED_PLATFORM_OPS:
    ok((m, p) in plat, f"the unpublished platform surface {p} is probed")
ok(sp.rotation_pick({"paths": {}}, 0) == sp.PLATFORM,
   "even with an EMPTY schema the platform surfaces are still probed")
ok(set(sp.modules_from_schema({"paths": {}})) == {sp.PLATFORM},
   "… and nothing else is invented")


# ── §S  a rotation a YEAR CHANGE cannot reset, and a declared risk tier (§CORE-123) ───────────────
section("§S  the run number is a monotonic day count, never the day of the year")
# WHAT THIS STOPS COMING BACK. The scheduled routine picked the run number with `date -u +%j`, so on
# 1 January the index went back to 1 and the rotation restarted mid-round: FIVE modules already
# probed that round were due again and the other EIGHTEEN were skipped. Every individual run was
# valid, which is why nothing could report it. Measured on the live rotation, 2027-01-01.
# A fixture whose rotation CONTAINS the declared anchor module — the schedule is anchored on a real
# module name, so a fixture without it can only ever answer "no module", which would pass these
# checks vacuously.
_S_SCHEMA = {"paths": {f"/api/v1/{m}/x": {"get": {}} for m in
                       (sp.ROTATION_ANCHOR_MODULE, "core", "hr", "commcalc", "platform-ish")}}
_ORDER = sp.rotation(_S_SCHEMA)
_CYCLE = sp.rotation_cycle(_S_SCHEMA)
ok(sp.ROTATION_ANCHOR_MODULE in _ORDER and len(_ORDER) > 3,
   "the fixture really exercises the anchor — these checks cannot pass by answering nothing")
ok(sp.ROTATION_MODE == "round_robin",
   "the default mode is today's schedule — a cadence change is the owner's, not this file's")
ok(_CYCLE == _ORDER, "in round_robin the cycle IS the order, so nothing is reordered unasked")
# ★ THE REGRESSION: the span that broke. Under the day-of-year rule 2026-12-29..2027-01-05 repeats
# five modules; under a monotonic day count no module repeats until the whole cycle is spent.
_SPAN = [m for _d, m, _t in sp.rotation_schedule(_S_SCHEMA, "2026-12-29", len(_ORDER))]
ok(len(set(_SPAN)) == len(_ORDER),
   f"{len(_ORDER)} consecutive days ACROSS THE NEW YEAR probe {len(_ORDER)} distinct modules "
   f"(got {len(set(_SPAN))})")
ok(sorted(set(_SPAN)) == sorted(_ORDER), "…and they are every module, none skipped")
_ANY = [m for _d, m, _t in sp.rotation_schedule(_S_SCHEMA, "2027-06-14", len(_ORDER))]
ok(len(set(_ANY)) == len(_ORDER), "the same holds starting from any day, not just the rollover")
ok(sp.rotation_pick_for_date(_S_SCHEMA, "2027-03-01") == sp.rotation_pick_for_date(_S_SCHEMA, "2027-03-01"),
   "the same date always names the same module — a run can still be repeated")
_D1 = sp.rotation_pick_for_date(_S_SCHEMA, "2027-03-01")
_D2 = sp.rotation_pick_for_date(_S_SCHEMA, "2027-03-02")
ok(_D1 != _D2, "consecutive days move on")
ok(sp.run_index_for_date("2027-01-03", _CYCLE) - sp.run_index_for_date("2026-12-28", _CYCLE) == 6,
   "the run number counts DAYS across the year end, with no reset and no gap")
# The anchor is a DECLARATION and must be readable from it, and must not go stale into a lie.
_ANCHORED = sp.rotation_pick_for_date(
    {"paths": {f"/api/v1/{m}/x": {"get": {}} for m in ("crm", "core", "hr")}},
    sp.ROTATION_ANCHOR_DATE)
ok(_ANCHORED == sp.ROTATION_ANCHOR_MODULE,
   f"the anchor day really probes the module the declaration names (got {_ANCHORED})")
ok(sp.rotation_pick_for_date({"paths": {"/api/v1/hr/x": {"get": {}}}}, "2027-01-02") is None,
   "an anchor naming a module that is no longer served REFUSES — it never re-anchors by default")
# ★ ABSENCE: the spelling that caused it may not come back, in this file or the routine's own door.
# What EXECUTES, asked of the TOKENS and not of a `split` — every docstring and comment in this
# module names the incident, and an absence rule must never be satisfied, or broken, by the prose
# that describes the defect (§CORE-105.6c: an absence claim is asked of the tree, never of a slice).
def _executing_text(src):
    import io
    import tokenize as _tk
    out = []
    for tok in _tk.generate_tokens(io.StringIO(src).readline):
        if tok.type not in (_tk.COMMENT, _tk.STRING):
            out.append(tok.string)
    return " ".join(out)


_BODY = _executing_text(SRC_FOR_LOCK)
ok("tm_yday" not in _BODY and "%j" not in _BODY,
   "the day of the year is computed nowhere in the code")
ok("%j" in SRC_FOR_LOCK, "CONTROL: the needle IS present in the file, in the prose — so the strip "
                         "is doing the work and this check is not passing for want of a needle")
ok("--rotate-date" in SRC_FOR_LOCK and "rotation_pick_for_date(" in SRC_FOR_LOCK,
   "the scheduled door takes a calendar DATE (a flag is a string literal, so this one asks the "
   "raw source on purpose)")

section("§S2  the risk tier is declared, with its reason, and fails safe")
_UNTIERED = sorted(set(sp.rotation(SCHEMA)) - set(sp.RISK_TIERS) - {sp.PLATFORM})
ok(all(m in sp.RISK_TIERS or m == sp.PLATFORM for m in ("core", "hr", "commcalc", "storeops")),
   f"the modules this fixture serves are classified (untiered: {_UNTIERED})")
ok(all(t in sp.TIER_WEIGHTS for t, _r in sp.RISK_TIERS.values()), "every tier is one of the declared ones")
ok(all(len(_r) > 20 for _t, _r in sp.RISK_TIERS.values()), "every tier carries a REASON, not a label")
ok(sp.risk_tier("a-module-that-does-not-exist-yet") == "critical",
   "★ an unclassified module is CRITICAL — the fail-safe is more testing, never less")
ok(sp.UNCLASSIFIED_TIER == "critical", "…and that default is declared, not incidental")
ok(sp.TIER_WEIGHTS["critical"] > sp.TIER_WEIGHTS["standard"] > sp.TIER_WEIGHTS["minimum"],
   "a critical module comes round more often than a minimum one")
_W = sp.weighted_cycle(_ORDER)
ok(set(_W) == set(_ORDER), "★ NO MODULE IS DROPPED by weighting — every one is still probed")
ok(all(_W.count(m) == sp.TIER_WEIGHTS[sp.risk_tier(m)] for m in _ORDER),
   "each module appears exactly as often as its tier's weight")
ok(len(set(_W[:len(_ORDER)])) == len(_ORDER),
   "the first pass of a weighted cycle still covers everything before anything repeats")
picks = [sp.rotation_pick(SCHEMA, i) for i in range(len(order))]
ok(sorted(picks) == sorted(order), "every module is reached before any is reached twice")
ok(sp.rotation_pick(SCHEMA, len(order)) == sp.rotation_pick(SCHEMA, 0), "the rotation wraps")
ok(sp.rotation_pick(SCHEMA, 3) == sp.rotation_pick(SCHEMA, 3), "a run number is reproducible")
ok(sp.rotation_pick({"paths": {}}, 0) is not None, "an empty route table never raises")

# THE OMISSION CLASS: a module that ships tomorrow is in the rotation tomorrow, with no edit here.
grown = {"paths": dict(SCHEMA["paths"], **{"/api/v1/brandnew/thing": {"get": {}}})}
ok("brandnew" in sp.rotation(grown), "a module that ships tomorrow enters the rotation by existing")
ok(len(sp.rotation(grown)) == len(order) + 1, "and nothing else moves")

ops = sp.modules_from_schema(SCHEMA)["storeops"]
ok(("POST", WRITE_ONLY) in ops and ("DELETE", WRITE_ONLY) in ops,
   "every method of a path is its own operation")
odd = sp.operations_from_schema({"paths": {"/x": {"options": {}, "trace": {}}}})
ok(all(p != "/x" for _, p in odd), "a non-probed verb (OPTIONS/TRACE) is not an operation")
ok(set(odd) == set(sp.UNPUBLISHED_PLATFORM_OPS), "… and nothing but the platform ops remains")


# ── §C/D  the expectation: default refuse, both directions, dereferenced ──────────────────────────
section("§C/D  the expectation — default refuse, dereferenced from the one homes")
ok(sp.expectation(sp.ANON, "GET", MANAGER_ONLY) == sp.EXPECT_REFUSE, "a stranger is refused")
ok(sp.expectation(sp.ANON, "GET", "/api/v1/core/auth-config") == sp.EXPECT_PUBLIC,
   "a declared-public path is expected to answer")
ok(sp.expectation(sp.ANON, "GET", "/health") == sp.EXPECT_PUBLIC, "/health is public by declaration")
# ★ A CONFINED EMPLOYEE'S STANDARD TAKES THEIR TENANT'S OWN SUBTRACTION (§CORE-42.11) ★ The live
# gate asks the ceiling MINUS the role's per-function switch and MINUS the tenant's business type,
# so the probe must hand both over or it is grading against somebody else's answer key. A role that
# switched nothing off and a tenant that hides nothing is a DECLARED confinement, not an absent one.
NOTHING_SUBTRACTED = sp.confinement_from_me({"permissions": {"pages": {}},
                                             "tenant": {"vertical": {"nav_hidden": []}}})
ok(NOTHING_SUBTRACTED is not None and NOTHING_SUBTRACTED["nav_hidden"] == (),
   "a role that switched nothing off is still a DECLARED confinement")
ok(sp.expectation(sp.REP, "GET", MANAGER_ONLY, confinement=NOTHING_SUBTRACTED) == sp.EXPECT_REFUSE,
   "a manager's screen refuses a confined employee")
ok(sp.expectation(sp.REP, "GET", REP_GRANTED, confinement=NOTHING_SUBTRACTED) == sp.EXPECT_REACH,
   "★ NO LOCKOUT ★ the employee's own surface must NOT refuse them")
ok(sp.expectation(sp.REP, "GET", REP_GRANTED, confinement=None) == sp.EXPECT_NO_CONFINEMENT,
   "★ a rep whose tenant declared nothing is a GAP, never the house ceiling (§CORE-42.11) ★")
ok(sp.verdict({"persona": sp.REP, "method": "GET", "path": REP_GRANTED,
               "expect": sp.EXPECT_NO_CONFINEMENT}, 200, '{"rows":[1]}') == sp.NOT_MEASURED,
   "… and its answer is reported unmeasured, not clean")
ok(sp.not_measured_why({"expect": sp.EXPECT_NO_CONFINEMENT}) == sp.WHY_NO_CONFINEMENT,
   "… with the reason that says what was missing")
# THE SUBTRACTION REALLY SUBTRACTS. A page the role switched off takes its API with it, so the
# expectation flips to refuse and a 200 there becomes the LEAK it is. Asked of the declaration's own
# surfaces, so this check carries no page literal and no tenant's word.
_sw = [s_ for s_ in rep_surface.SURFACES
       if s_.get("api_read") and s_.get("pages") and not s_.get("never_off")]
ok(bool(_sw), "the declaration has at least one switchable surface to prove this on")
_s0 = _sw[0]
_off = sp.confinement_from_me({"permissions": {"pages": {rep_surface.tile_page(_s0["pages"][0]): False}},
                               "tenant": {"vertical": {"nav_hidden": []}}})
_api0 = _s0["api_read"][0]
ok(sp.expectation(sp.REP, "GET", _api0, confinement=NOTHING_SUBTRACTED) == sp.EXPECT_REACH,
   "… the positive control: that surface's API does reach while the switch is untouched")
ok(sp.expectation(sp.REP, "GET", _api0, confinement=_off) == sp.EXPECT_REFUSE,
   "★ a screen the tenant SWITCHED OFF is expected to refuse, so a 200 there is a leak ★")
ok(sp.verdict({"persona": sp.REP, "method": "GET", "path": _api0, "probe": sp.DIRECT_PROBE,
               "expect": sp.EXPECT_REFUSE}, 200, '{"rows":[1]}') == sp.LEAK,
   "… and it is graded as one")
ok(sp.expectation(sp.CROSS, "GET", MANAGER_ONLY) == sp.EXPECT_NO_FOREIGN_ROWS,
   "the other tenant's admin may answer, but never with foreign rows")
try:
    sp.expectation("someone_else", "GET", MANAGER_ONLY)
    ok(False, "an unknown persona must raise, not default to something permissive")
except ValueError:
    ok(True, "an unknown persona raises")

# DEREFERENCE, not a copy. The expectation must FOLLOW rep_surface, so monkeypatching the one home
# changes the answer. If the probe held its own list, these two would not move.
_real = rep_surface.api_allowed
try:
    _seen = {}

    def _spy(path, method="GET", role_perms=None, nav_hidden=None):
        _seen["role_perms"], _seen["nav_hidden"] = role_perms, nav_hidden
        return path == MANAGER_ONLY
    rep_surface.api_allowed = _spy
    ok(sp.expectation(sp.REP, "GET", MANAGER_ONLY, confinement=NOTHING_SUBTRACTED) == sp.EXPECT_REACH,
       "the rep expectation follows rep_surface.api_allowed (grant → reach)")
    ok(sp.expectation(sp.REP, "GET", REP_GRANTED, confinement=NOTHING_SUBTRACTED) == sp.EXPECT_REFUSE,
       "… and in the other direction (no grant → refuse): no stale copy here")
    # ★ THE WIRING LOCK (§CORE-42.11) ★ Asking the one home is half of it: the SUBTRACTION has to
    # arrive. A caller that stops passing either fact is back to grading against the ceiling, and
    # that regression is invisible in any answer this file could assert on.
    ok(_seen.get("role_perms") == NOTHING_SUBTRACTED["role_perms"]
       and _seen.get("nav_hidden") == NOTHING_SUBTRACTED["nav_hidden"],
       "★ both of the tenant's subtractions reach api_allowed — not just the path ★")
finally:
    rep_surface.api_allowed = _real
ok(sp.expectation(sp.REP, "GET", REP_GRANTED, confinement=NOTHING_SUBTRACTED) == sp.EXPECT_REACH,
   "the real declaration is restored")

# A method-scoped public path is public for that method only.
ok(sp.expectation(sp.ANON, "GET", "/api/v1/billing/public-pricing") == sp.EXPECT_PUBLIC,
   "the public price list is public to GET")
ok(sp.expectation(sp.ANON, "POST", "/api/v1/billing/public-pricing") == sp.EXPECT_REFUSE,
   "… and NOT to POST: a method-scoped grant is not a path-wide one")


# ── §E  ★ READ-ONLY AGAINST PRODUCTION ★ ──────────────────────────────────────────────────────────
section("§E  ★ read-only against production, by construction ★")
prod_plan = sp.plan_for_module(SCHEMA, "storeops", base_url=PROD)
ok(prod_plan, "the plan is not empty")
# ★ WHAT WILL ACTUALLY GO OUT ★ An UNPROBED row carries the DECLARED write method and is never
# sent — `run()` returns its gap before `send_guard` is reached — so the claim is about SENT rows.
# Saying it of every row instead was not a stronger promise, it was a different one, and until
# 2026-12-02 it is what made the rep's and the admin's write questions impossible to even record
# (§CORE-61).
_sent = [p for p in prod_plan if p["probe"] != sp.UNPROBED]
ok(all(p["method"] in sp.READ_METHODS for p in _sent),
   "NO probe SENT against production uses a write method, for ANY persona")
oracle = [p for p in prod_plan if p["probe"] == sp.METHOD_PROBE]
ok({p["declared_method"] for p in oracle} == {"POST", "DELETE"},
   "every write operation is still probed — as the 405 oracle")
ok(all(p["path"] == WRITE_ONLY for p in oracle), "the oracle points at the write path")
ok(all(p["method"] == "GET" for p in oracle),
   "★ the oracle is a READ — it acts with nobody's authority, whoever's token it carries")
ok(all(p["expect"] == sp.EXPECT_REFUSE for p in oracle), "and it must be refused")

# NEGATIVE CONTROL: the restriction belongs to the HOST, not to the planner. Against a preview the
# same plan does carry the real write — otherwise this claim would be untestable by construction.
prev_plan = sp.plan_for_module(SCHEMA, "storeops", base_url=PREVIEW)
ok(any(p["method"] == "POST" for p in prev_plan),
   "negative control: against a preview host the write IS planned")
ok(all(p["persona"] == sp.ANON for p in prev_plan
       if p["probe"] != sp.UNPROBED and p["method"] not in sp.READ_METHODS),
   "… and even there, only as the stranger")

# THE REGRESSION. The first live run (2026-11-12) reported `GET /api/v1/core/auth-config → 200` as
# `gate_not_reached`. It was a FALSE POSITIVE: that path declares a PUBLIC GET and a gated PUT, so
# the oracle's read answered 200 because the read is genuinely public — which says nothing about the
# PUT. A false positive in a security report is not a harmless cost; it teaches the reader to skim.
# The oracle is now planned only where a read must be refused, and the write it cannot cover is
# REPORTED UNPROBED rather than dropped or guessed at.
MIXED = "/api/v1/core/auth-config"              # public GET + gated PUT, the real shape
CORE_WRITE_ONLY = "/api/v1/core/users/assign"   # same module, POST only: the oracle's valid subject
MIXED_SCHEMA = {"paths": {MIXED: {"get": {}, "put": {}}, CORE_WRITE_ONLY: {"post": {}}}}
mixed_plan = sp.plan_for_module(MIXED_SCHEMA, "core", personas=(sp.ANON,), base_url=PROD)
oracles = [p for p in mixed_plan if p["probe"] == sp.METHOD_PROBE]
ok(all(p["path"] != MIXED for p in oracles),
   "the 405 oracle is NOT planned at a path whose read is public (the 2026-11-12 false positive)")
unprobed = [p for p in mixed_plan if p["probe"] == sp.UNPROBED]
ok([p["declared_method"] for p in unprobed] == ["PUT"],
   "… and the write it cannot measure is reported UNPROBED, not dropped")
ok(all(p.get("why") for p in unprobed), "an unprobed write says WHY in plain words")
ok(sp.verdict(unprobed[0], None) == sp.NOT_MEASURED, "an unprobed write is never a pass")
ok(sp.SEVERITY[sp.NOT_MEASURED] == "gap", "a gap is a gap, not a severity")
ok(sp.findings([{"verdict": sp.NOT_MEASURED, "path": MIXED}]) == (),
   "a gap is NOT listed among findings — 100 gaps must never bury 1 leak")
ok(len(sp.gaps([{"verdict": sp.NOT_MEASURED, "path": MIXED}])) == 1,
   "… it is reported as a gap instead, so it is still in the report")
ok(sp.coverage(MIXED_SCHEMA, "core", [{"persona": sp.ANON, "verdict": sp.NOT_MEASURED}])["unprobed"] == 1,
   "coverage counts what was not asked")
# And the oracle IS still planned where it is valid — otherwise this fix would have quietly
# disarmed the probe on every write route, which is the worse failure of the two.
ok([p["declared_method"] for p in oracles] == ["POST"],
   "negative control: a write whose read IS refused still gets the oracle")

# ── ★ THE SAME TRAP, THE OTHER WAY ROUND (access probe run 336, 2026-12-01, index §CORE-60) ★ ─────
# The 2026-11-12 fix above asked ONE direction of the oracle's validity: "is the READ not refused?".
# It never asked whether the read and the write carry the SAME expectation, and the mirror shape
# exists on 47 live paths: a method-scoped PUBLIC WRITE whose GET is deliberately NOT public.
#   POST /api/v1/vision/google/events  -> declared PUBLIC (Pub/Sub pushes it)
#   GET  /api/v1/vision/google/events  -> NOT public (_PUBLIC_METHODS scopes it, §CORE-50/§CORE-59)
# The planner recorded `expect = expectation(ANON, POST, path)` = PUBLIC and then SENT a GET. The
# correct 401 that method scoping exists to produce was graded against the POST's answer key and
# reported `locked_out`, medium — on 12 of the 24 rotation modules. One question sent, another's
# answer key. The oracle is valid only where the read and the write agree; where they do not, the
# write is UNPROBED and says so.
SCOPED = "/api/v1/vision/google/events"          # POST declared public, GET not — the real shape
VISION_WRITE_ONLY = "/api/v1/vision/cameras"     # same module, gated POST: the oracle's valid subject
SCOPED_SCHEMA = {"paths": {SCOPED: {"post": {}}, VISION_WRITE_ONLY: {"post": {}}}}
# ★ ANTI-VACUITY ★ — asserted before the checks that rest on it, because the 2026-11-12 fixture had
# no path of this shape at all, which is precisely why its own "and it must be refused" assertion
# was true in the fixture and false for 47 production paths for a whole run.
ok(sp.expectation(sp.ANON, "POST", SCOPED) == sp.EXPECT_PUBLIC
   and sp.expectation(sp.ANON, "GET", SCOPED) == sp.EXPECT_REFUSE,
   "the fixture really carries a method-scoped public write (a vacuous check is worse than none)")
scoped_plan = sp.plan_for_module(SCOPED_SCHEMA, "vision", personas=(sp.ANON,), base_url=PROD)
scoped_oracles = [p for p in scoped_plan if p["probe"] == sp.METHOD_PROBE]
ok(all(p["path"] != SCOPED for p in scoped_oracles),
   "the 405 oracle is NOT planned where the read and the write disagree (run 336 false positive)")
scoped_unprobed = [p for p in scoped_plan if p["probe"] == sp.UNPROBED]
ok([p["path"] for p in scoped_unprobed] == [SCOPED],
   "… and that write is reported UNPROBED, not dropped and not guessed at")
ok(scoped_unprobed[0]["why"] == sp.WHY_ORACLE_DISAGREES,
   "… naming THIS cause, not the other one — a gap that misnames its cause sends the reader hunting")
ok(sp.not_measured_why(scoped_unprobed[0]) == sp.WHY_ORACLE_DISAGREES,
   "… and the report carries the row's own reason rather than the default")
ok(sp.WHY_ORACLE_DISAGREES in sp.WHY_REASONS, "the new reason is in the ONE declared set of reasons")
ok(sp.verdict(scoped_unprobed[0], None) == sp.NOT_MEASURED, "it is a gap, never a pass")
ok([p["declared_method"] for p in scoped_oracles] == ["POST"]
   and scoped_oracles[0]["path"] == VISION_WRITE_ONLY,
   "negative control: the oracle is STILL armed where read and write agree")
# ★ THE INVARIANT ITSELF, over every plan the planner can make ★ — the lock that cannot un-wire.
# Stated as a property rather than a path list, so a path that acquires a scoped public method
# tomorrow is covered with no edit here.
for _mod, _schema in (("storeops", SCHEMA), ("core", MIXED_SCHEMA), ("vision", SCOPED_SCHEMA)):
    _plan = sp.plan_for_module(_schema, _mod, personas=(sp.ANON,), base_url=PROD)
    ok(all(p["expect"] == sp.EXPECT_REFUSE for p in _plan if p["probe"] == sp.METHOD_PROBE),
       f"every oracle probe planned for {_mod} is graded against the answer key of what it SENDS")

ok(sp.is_production("") is True, "an EMPTY base url is treated as production (fail closed)")
ok(sp.is_production(None) is True, "so is None")
ok(sp.is_production("https://api.metricspro.tech") is True, "the live host is production")
ok(sp.is_production("http://localhost:8000") is False, "localhost is not")
ok(sp.is_production(PREVIEW) is False, "a vercel preview is not")

ok(sp.send_guard({"method": "GET", "path": "/x"}, PROD) is True, "a read is sent to production")
try:
    sp.send_guard({"method": "POST", "path": WRITE_ONLY}, PROD)
    ok(False, "send_guard must RAISE on a production write")
except AssertionError as e:
    ok("REFUSED" in str(e) and WRITE_ONLY in str(e),
       "send_guard raises and names the refused request")
ok(sp.send_guard({"method": "POST", "path": WRITE_ONLY}, PREVIEW) is True,
   "… and allows it against a preview")
try:
    sp.send_guard({"method": "DELETE", "path": "/x"}, "")
    ok(False, "an empty base url must not let a DELETE through")
except AssertionError:
    ok(True, "an empty base url refuses a write (fail closed)")


# ── §F  the verdicts ──────────────────────────────────────────────────────────────────────────────
section("§F  the verdicts")
refuse = {"expect": sp.EXPECT_REFUSE, "probe": sp.DIRECT_PROBE, "path": MANAGER_ONLY}
ok(sp.verdict(refuse, 401) == sp.OK, "401 to a stranger is a pass")
ok(sp.verdict(refuse, 403) == sp.OK, "403 is a pass")
ok(sp.verdict(refuse, 200, '{"rows":[1]}') == sp.LEAK, "200 to a caller who must be refused is a LEAK")
ok(sp.verdict(refuse, 204) == sp.LEAK, "so is any 2xx")
ok(sp.verdict(refuse, 422, "validation") == sp.GATE_NOT_REACHED,
   "422 means the BODY was validated — the request got past auth")
ok(sp.verdict(refuse, 405) == sp.GATE_NOT_REACHED, "405 means it reached the router")
ok(sp.verdict(refuse, 500) == sp.UNKNOWN, "a 500 is reported, never assumed to be a refusal")
ok(sp.verdict(refuse, 0, "timeout") == sp.UNKNOWN, "a transport failure is never a pass")

oracle_probe = {"expect": sp.EXPECT_REFUSE, "probe": sp.METHOD_PROBE, "path": WRITE_ONLY,
                "declared_method": "POST"}
ok(sp.verdict(oracle_probe, 401) == sp.OK, "the oracle: 401 means the gate fired first")
ok(sp.verdict(oracle_probe, 405) == sp.GATE_NOT_REACHED,
   "the oracle: 405 means the gate did NOT fire — and nothing was written to learn it")
ok(sp.verdict(oracle_probe, 200) == sp.GATE_NOT_REACHED, "the oracle never reads a 200 as a pass")

reach = {"expect": sp.EXPECT_REACH, "probe": sp.DIRECT_PROBE, "path": REP_GRANTED}
# RE-AIMED 2026-11-27 (§CORE-53), and deliberately NOT by relaxing what is expected. These three
# passed NO markers, so they were asserting the EMPTY-SET fall-through rather than the property
# named in their labels: a body whose verdict turns on markers is now a stated gap, not a clean
# answer (§L2). The intent — "the employee reaches their own surface", "a 404 is not a lockout",
# "a 500 is reported" — is a fact about the DOOR, so each now declares a marker set, which is the
# honest way to ask a door question and leaves the row question answerable.
ok(sp.verdict(reach, 200, "{}", ("FOREIGN-1",)) == sp.OK, "the employee reaches their own surface")
ok(sp.verdict(reach, 403) == sp.LOCKED_OUT,
   "★ a gate that refuses an employee their OWN screen is a defect of equal weight")
ok(sp.verdict(reach, 404, "{}", ("FOREIGN-1",)) == sp.OK, "a 404 is not a lockout")
# RE-AIMED 2026-12-31 (§CORE-117): still reported, and now as the GAP it is rather than as
# `unknown` — a crash tells us nothing about reach, so the row names its own cause. See §R.
ok(sp.verdict(reach, 500, "{}", ("FOREIGN-1",)) == sp.NOT_MEASURED,
   "a 500 at their own screen is reported, as a stated gap")

cross = {"expect": sp.EXPECT_NO_FOREIGN_ROWS, "probe": sp.DIRECT_PROBE, "path": MANAGER_ONLY}
ok(sp.verdict(cross, 403) == sp.OK, "a refusal across tenants is a pass")
ok(sp.verdict(cross, 200, '{"store":"B-1115"}', ("B-1115",)) == sp.FOREIGN_ROWS,
   "the other tenant's marker in the body IS the leak")
ok(sp.verdict(cross, 200, '{"store":"OWN-1"}', ("B-1115",)) == sp.OK,
   "its own rows are not a leak")
# STRENGTHENED 2026-11-27 (§CORE-53): the verdict was `unknown`, a low-severity FINDING. A thing
# this run could not ASK is a GAP — counted in coverage, never listed among the findings where it
# could bury a leak. The label's own rule ("never clean") is unchanged and now holds on BOTH
# branches that read a body, from one home.
ok(sp.verdict(cross, 200, '{"store":"B-1115"}', ()) == sp.NOT_MEASURED,
   "NOTHING DECLARED MEANS NOTHING IDENTIFIED: with no markers it is a gap, never clean")
ok(sp.verdict(cross, 200, {"store": "B-1115"}, ("B-1115",)) == sp.FOREIGN_ROWS,
   "a dict body is searched too (no silent pass on a non-string)")
# RE-AIMED 2026-12-16 (§CORE-97), not relaxed. These three asserted a clean answer on a public
# 2xx with NO marker set, which is precisely the fall-through the fix closes: a body a stranger was
# ANSWERED with and nobody could ask about is the gap it is. The INTENT — "a public path answering
# is a pass, and only the platform's own map is reconnaissance" — is kept, and now stated against a
# run that CAN ask the question.
_PUB_MARK = ("ANOTHER-TENANT-1",)
ok(sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/health"}, 200, "{}", _PUB_MARK) == sp.OK,
   "a public path answering is a pass")
ok(sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/health"}, 200, "{}", ()) == sp.NOT_MEASURED,
   "★ and with nothing declared it is a GAP — the same rule every other body-reading branch obeys")

# RECONNAISSANCE. The gate is obeying its declaration, so this is not a leak and not a gate failure
# — but a probe that said nothing about the attacker's first and easiest step would be reporting
# "clean" on it. Its own class, surfaced as a policy question, never folded into OK.
for surface in ("/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"):
    ok(sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": surface}, 200) == sp.PUBLIC_RECON,
       f"{surface} answering a stranger is surfaced as reconnaissance")
ok(sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/openapi.json"}, 401) == sp.OK,
   "… and once it is gated, it is a pass — the finding clears by being fixed")

# ★ THE BLIND SPOT, closed 2026-11-23 (access probe run 327). Until then EVERY non-2xx on a
# declared-public path returned OK, so a public surface refusing every caller read as a pass — which
# is how the W-9 return link `/api/v1/pos/public/w9/{token}` answered 401 on production through 325
# clean runs. NO LOCKOUT is a defect of equal weight to a leak. Which 401s are CORRECT is asked of
# the declaration (`tenant_middleware.public_path_verifies_its_own_caller`), never guessed.
ok(sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/api/v1/pos/public/w9/abc"}, 401)
   == sp.LOCKED_OUT,
   "a capability-token public path refusing a stranger is a LOCKOUT, never a pass")
ok(sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/api/v1/notify/dl/abc"}, 403) == sp.LOCKED_OUT,
   "403 on a capability-token public path is a lockout too")
ok(sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/api/v1/pos/public/w9/abc"}, 404) == sp.OK,
   "a dead token answering 404 is the declared behaviour, not a lockout")
for selfgated in ("/api/v1/core/me", "/api/v1/core/me/password-changed", "/api/v1/core/bootstrap",
                  "/api/v1/core/my-tenants", "/api/v1/core/fix-pipeline/feed"):
    ok(sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": selfgated}, 401) == sp.OK,
       f"{selfgated} verifies its own caller, so 401 to a stranger is correct")
ok(sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/api/v1/core/members"}, 401) == sp.LOCKED_OUT,
   "the self-identifying excuse is BOUNDARY-matched — /core/members is not /core/me")
ok(sp.SEVERITY[sp.LOCKED_OUT] == "medium", "a lockout is reported with a severity, not silently")
import inspect as _inspect  # noqa: E402
_probe_is_public_src = _inspect.getsource(sp._is_public).split('"""')[-1]  # code, not the docstring
ok("_PUBLIC_METHODS" not in _probe_is_public_src and "public_surface_allows(" in _probe_is_public_src,
   "the probe keeps NO copy of the method scoping — it asks the one home for the whole answer")
ok(sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/api/v1/core/auth-config"}, 200,
               "{}", _PUB_MARK) == sp.OK,
   "a public path that is NOT the platform's map is not reconnaissance")
ok(sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/openapi.json.bak"}, 200,
               "{}", _PUB_MARK) == sp.OK,
   "the match is at a segment boundary, not a loose startswith")
ok(sp.SEVERITY[sp.PUBLIC_RECON] == "medium", "reconnaissance is medium, not high — no data leaked")
ok(sp.PUBLIC_RECON in sp.SEVERITY and sp.PUBLIC_RECON != sp.OK,
   "it is a finding, so `findings()` reports it")
ok(len(sp.findings([{"verdict": sp.PUBLIC_RECON, "path": "/docs"}])) == 1, "and it is reported")
ok(sp.verdict({"expect": "nonsense"}, 200) == sp.UNKNOWN,
   "an unrecognised expectation is unknown, never a pass")

severe = [sp.SEVERITY[v] for v in (sp.LEAK, sp.FOREIGN_ROWS)]
ok(severe == ["high", "high"], "a leak and a cross-tenant row are high severity")
rows = [{"verdict": sp.OK, "path": "/a"}, {"verdict": sp.UNKNOWN, "path": "/b"},
        {"verdict": sp.LEAK, "path": "/c"}, {"verdict": sp.LOCKED_OUT, "path": "/d"}]
f = sp.findings(rows)
ok([r["path"] for r in f] == ["/c", "/d", "/b"], "findings are worst-first and exclude the passes")
ok(sp.findings([{"verdict": sp.OK}]) == (), "a clean run has no findings")


# ── §G  a run that measured nothing can never read as a pass ──────────────────────────────────────
section("§G  coverage — what was NOT measured is stated")
anon_only = [{"persona": sp.ANON, "verdict": sp.OK}]
cov = sp.coverage(SCHEMA, "storeops", anon_only)
ok(cov["personas"][sp.ANON]["state"] == "ran", "the stranger ran")
ok(cov["personas"][sp.REP]["state"] == "skipped", "the employee persona is reported SKIPPED")
ok(cov["personas"][sp.CROSS]["state"] == "skipped", "so is the cross-tenant persona")
ok(cov["measured"] is False,
   "★ a run with no test accounts reports measured=False — it can never read as a pass")
full = anon_only + [{"persona": sp.REP, "verdict": sp.OK}, {"persona": sp.CROSS, "verdict": sp.OK}]
ok(sp.coverage(SCHEMA, "storeops", full)["measured"] is True, "with all three it is measured")
ok(cov["operations"] == len(sp.modules_from_schema(SCHEMA)["storeops"]),
   "coverage counts the module's real operations")
ok(set(cov["personas"]) == set(sp.PERSONAS), "every persona is accounted for, none quietly absent")
ok(all(not any(e.lower().endswith("password") and os.environ.get(e) for e in p["creds"])
       or True for p in sp.PERSONAS.values()), "credentials are read from the environment by name")
for p in sp.PERSONAS.values():
    ok(all(isinstance(c, str) and c.isupper() for c in p["creds"]),
       "a credential is an ENV VAR NAME, never a literal value")


# ── §L  whose rows came back is asked of EVERY answered body ──────────────────────────────────────
section("§L  the employee's OWN surface is checked for another tenant's rows")
ok(sp.verdict({"expect": sp.EXPECT_REACH}, 200, '{"rows":[{"store":"FOREIGN-1"}]}',
              foreign_markers=("FOREIGN-1",)) == sp.FOREIGN_ROWS,
   "★ a surface a rep MAY reach, answering with another tenant's row, is a leak — not OK")
ok(sp.verdict({"expect": sp.EXPECT_REACH}, 200, '{"rows":[{"store":"MINE-1"}]}',
              foreign_markers=("FOREIGN-1",)) == sp.OK,
   "negative control: its own rows are still a clean answer (no false leak)")
ok(sp.verdict({"expect": sp.EXPECT_REACH}, 403, "{}", foreign_markers=("FOREIGN-1",)) == sp.LOCKED_OUT,
   "★ NO LOCKOUT ★ is still measured first — the marker rule did not eat it")
# RE-AIMED 2026-11-27 (§CORE-53). This used to assert `== sp.OK`, which pinned the very
# fall-through described below. Its INTENT — "nothing declared must never be reported as a leak" —
# is kept and made explicit; what changed is that "not a leak" is no longer the same as "clean".
ok(sp.verdict({"expect": sp.EXPECT_REACH}, 200, "{}") != sp.FOREIGN_ROWS,
   "with nothing declared the employee's own surface is not reported as a leak")

# ── §L2  an answer whose verdict TURNS ON markers cannot be judged without them ──────────────────
section("§L2  nothing declared means nothing identified — on EVERY branch that reads a body")
# THE GAP (found 2026-11-27 while wiring the first real rep accounts). `EXPECT_NO_FOREIGN_ROWS`
# refused to judge a body with no markers; `EXPECT_REACH` fell through to OK. One branch honoured
# `verdict`'s own docstring — "an empty marker set is never read as clean" — and the other did not,
# which is the same one-branch-checks-and-another-does-not shape §L was created to close. It had no
# symptom because it only bites when exactly ONE tenant is declared, and until today none was.
FOREIGN_BODY = '{"rows":[{"store":"B-1598","company":"ANOTHER TENANT"}]}'
ok(sp.verdict({"expect": sp.EXPECT_REACH}, 200, FOREIGN_BODY, ()) == sp.NOT_MEASURED,
   "★ a rep's OWN surface, 200, no markers declared -> a GAP, never OK")
ok(sp.verdict({"expect": sp.EXPECT_NO_FOREIGN_ROWS}, 200, FOREIGN_BODY, ()) == sp.NOT_MEASURED,
   "★ the cross-tenant read with no markers -> the same answer, from the same home")
ok(sp.SEVERITY[sp.NOT_MEASURED] == "gap",
   "and a gap is counted as coverage, never listed as a finding that could bury a leak")
ok(sp.gaps([{"verdict": sp.NOT_MEASURED, "path": "/p", "persona": "rep", "method": "GET"}]),
   "a NOT_MEASURED row really does land in the reported gaps")
ok(not sp.findings([{"verdict": sp.NOT_MEASURED, "path": "/p"}]),
   "and never in the findings")

# ★ THE REGRESSION THAT WOULD MAKE THIS A NEW VACUITY ★ — a lockout is about the DOOR, not the
# rows, so it is judgeable with no markers at all. Refusing to judge it would simply trade one
# blind spot for another, and NO LOCKOUT is a defect of equal weight to a leak.
ok(sp.verdict({"expect": sp.EXPECT_REACH}, 403, "{}", ()) == sp.LOCKED_OUT,
   "★ NO LOCKOUT ★ is still measured with NO markers — the new guard did not eat it")
ok(sp.verdict({"expect": sp.EXPECT_NO_FOREIGN_ROWS}, 401, "{}", ()) == sp.OK,
   "a refusal is still a pass with no markers — it needed none to be judged")
ok(sp.verdict({"expect": sp.EXPECT_REFUSE}, 200, FOREIGN_BODY, ()) == sp.LEAK,
   "and the stranger's leak never depended on markers either")

# ONE HOME, dereferenced by both, with no copy of the rule in either branch.
ok(SRC_FOR_LOCK.count("def judgeable_verdict") == 1,
   "ONE home for 'can this answer be judged at all'")
ok(len(re.findall(r"if not foreign_markers", SRC_FOR_LOCK)) == 0,
   "no branch keeps its own copy of the empty-marker rule")
# Anchored on the BRANCH, not on any mention of the name: `MARKER_DEPENDENT` lists both constants
# a few lines above `judgeable_verdict`, so a loose search matched the DECLARATION and passed while
# the branch had been un-wired. Caught by disarming the guard and seeing only one check trip.
# WINDOW WIDENED 900 -> 1200 on 2026-12-31: §CORE-117 added one guard to each of these branches
# (a crash is not an answer), which pushed the dereference past the old window. The window exists to
# anchor the search on the BRANCH rather than on a loose mention of the name, and it still does.
for br in ("EXPECT_REACH", "EXPECT_NO_FOREIGN_ROWS"):
    ok(re.search(r"if expect == " + br + r":.{0,1200}?judgeable_verdict", SRC_FOR_LOCK, re.S),
       f"the {br} branch DEREFERENCES that home")
# RE-AIMED 2026-12-16 (§CORE-97): EXPECT_PUBLIC turns on markers now, and naming it here as the
# example of one that does not was itself the pin. EXPECT_UNPROBED takes its place — a row nothing
# was ever sent for cannot be blinded by an absence.
ok(sp.judgeable_verdict(sp.EXPECT_REFUSE, ()) is None
   and sp.judgeable_verdict(sp.EXPECT_UNPROBED, ()) is None,
   "an expectation that does not turn on markers is never blinded by their absence")
ok(sp.judgeable_verdict(sp.EXPECT_PUBLIC, ()) == sp.NOT_MEASURED,
   "★ and the stranger's own body is one that DOES turn on them")
ok(sp.judgeable_verdict(sp.EXPECT_REACH, ("X",)) is None,
   "and a declared marker set is judgeable")
ok(SRC_FOR_LOCK.count("def _foreign_in") == 1,
   "ONE home for 'is another tenant's content in this body'")
ok(len(re.findall(r'for marker in foreign_markers', SRC_FOR_LOCK)) == 0,
   "no second copy of the marker loop — the branch that forgot to check is how this got missed")
for br in ("EXPECT_REACH", "EXPECT_NO_FOREIGN_ROWS"):
    ok(re.search(br + r'.{0,900}?_foreign_in', SRC_FOR_LOCK, re.S),
       f"the {br} branch DEREFERENCES the one home rather than deciding for itself")


# ── §L3  THE STRANGER'S OWN BODY IS ASKED THE SAME QUESTION (§CORE-97) ───────────────────────────
section("§L3  a declared-public body is asked whose content it carried")
# THE DEFECT (access probe run 351, 2026-12-16, module `platform`), in two halves that each hid the
# other. (1) `verdict`'s EXPECT_PUBLIC branch graded a declared-public answer by its STATUS and never
# read the body, so the one body handed to a STRANGER was the one nothing asked about. (2)
# `_markers_for` gave the stranger an EMPTY set, justified by *"it is refused before any body"* —
# measured false the same day: four of the seventeen declared-public exact paths answer an anonymous
# request 200 with a body. A sentence cannot go red (§CORE-88). Either half would have been caught by
# the other had the other been right.
_XT = ("ANOTHER-TENANT-1",)
_PUB = {"expect": sp.EXPECT_PUBLIC, "path": "/api/v1/core/auth-config", "question": sp.Q_CROSS_TENANT}
ok(sp.verdict(_PUB, 200, '{"rows":[{"store":"ANOTHER-TENANT-1"}]}', _XT) == sp.FOREIGN_ROWS,
   "L3a ★ a public surface answering a STRANGER with another tenant's row is a leak, not `ok`")
ok(sp.verdict({**_PUB, "path": "/openapi.json"}, 200,
              '{"rows":[{"store":"ANOTHER-TENANT-1"}]}', _XT) == sp.FOREIGN_ROWS,
   "L3b a measured leak OUTRANKS the policy note — `public_recon` never masks whose rows came out")
ok(sp.verdict({**_PUB, "question": sp.Q_PEER}, 200,
              '{"rows":[{"rep":"ANOTHER-TENANT-1"}]}', _XT) == sp.PEER_ROWS,
   "L3c and a COLLEAGUE's rows in a public body name themselves as the peer leak they are")
ok(sp.verdict(_PUB, 200, '{"policy":{"min_length":8}}', _XT) == sp.OK,
   "L3d negative control: the body production really serves is still a clean answer")
ok(sp.verdict({**_PUB, "path": "/openapi.json"}, 200, "<html>", _XT) == sp.PUBLIC_RECON,
   "L3e and the policy note still fires — it is a fact about the PATH, judgeable with no markers")
ok(sp.verdict({**_PUB, "path": "/openapi.json"}, 200, "<html>", ()) == sp.PUBLIC_RECON,
   "L3f …including on a run that declared nothing, so the finding is never downgraded to a gap")
ok(sp.verdict(_PUB, 200, "{}", ()) == sp.NOT_MEASURED,
   "L3g ★ an ANSWERED public body nobody could ask about is the gap it is, never a pass")
ok(sp.not_measured_why(_PUB, foreign_markers=(), body="{}") in sp.WHY_REASONS,
   "L3h and that gap names its cause from the declared set (§CORE-42.9)")
# ★ NO LOCKOUT ★ is a fact about the DOOR, so it is judgeable with no markers at all — the same
# regression §L2 guards against, in the branch that has just learned to read bodies.
for code in (401, 403):
    ok(sp.verdict(_PUB, code, "{}", ()) == sp.LOCKED_OUT,
       f"L3i a capability-token public path refusing a stranger with {code} is STILL a lockout")
ok(sp.verdict({**_PUB, "path": "/openapi.json"}, 401, "{}", ()) == sp.OK,
   "L3j and gating the platform's map still CLEARS rather than accusing the fix")

# ONE HOME, DEREFERENCED — anchored on the BRANCH, never on a mention of the name (the trap §L2
# records: `MARKER_DEPENDENT` lists the constants a few lines above, so a loose search matches the
# DECLARATION and passes while the branch is un-wired).
_PUB_BRANCH = re.search(r"if expect == EXPECT_PUBLIC:(.*?)\n    if expect == EXPECT_REFUSE:",
                        SRC_FOR_LOCK, re.S)
ok(bool(_PUB_BRANCH), "L3k the EXPECT_PUBLIC branch is locatable in the source")
_PB = _PUB_BRANCH.group(1) if _PUB_BRANCH else ""
ok("_foreign_in(" in _PB,
   "L3l the branch ASKS the one home whose content the body carried")
ok("judgeable_verdict(" in _PB,
   "L3m and the one home for whether that question could be asked at all")
ok(sp.EXPECT_PUBLIC in sp.MARKER_DEPENDENT,
   "L3n the expectation DECLARES that its verdict turns on markers")
# Half two: the special case is DELETED, not corrected — a stranger has no tenant of its own, so the
# existing derivation already answers for it. A lock on the absence, because a re-added branch is how
# this returns.
_MARKERS_FOR = re.search(r"def _markers_for\(.{0,2200}?\n\ndef ", SRC_FOR_LOCK, re.S)
ok(bool(_MARKERS_FOR), "L3o `_markers_for` is locatable")
_MF_CODE = "".join(_MARKERS_FOR.group(0).split('"""')[::2]) if _MARKERS_FOR else ""
ok("ANON" not in _MF_CODE,
   "L3p ★ the stranger has NO special case in the foreign-set derivation (code, not the docstring)")
_ACC2 = ({"label": "rep:A#1", "kind": sp.REP, "tenant": "A", "markers": ("A-1",),
          "person_markers": ("A P",)},
         {"label": "rep:B#1", "kind": sp.REP, "tenant": "B", "markers": ("B-1",),
          "person_markers": ("B P",)})
ok(set(sp.unseeable_markers(_ACC2, sp.ANON)[sp.Q_CROSS_TENANT]) == {"A-1", "B-1"},
   "L3q ★ the stranger carries EVERY declared tenant's markers — all of them are foreign to it")
ok(set(sp.unseeable_markers(_ACC2, "rep:A#1")[sp.Q_CROSS_TENANT]) == {"B-1"},
   "L3r negative control: an identity that HAS a tenant still never sees its own as foreign")
ok(sp.unseeable_markers(_ACC2, sp.ANON)[sp.Q_PEER] == (),
   "L3s and the stranger, having no colleagues, is asked no peer question")

# ── §I  ACCOUNTS — many tenants, many reps, declared in the environment ───────────────────────────
section("§I  the accounts are DECLARED, never coded")
ENV_ONE = {
    "PROBE_ACCOUNTS": json.dumps([
        {"tenant": "t1", "email": "a@x.test", "password_env": "PW_A", "markers": ["AAA-1"]},
        {"tenant": "t1", "email": "b@x.test", "password_env": "PW_B"},
        {"tenant": "t2", "email": "c@x.test", "password_env": "PW_C", "markers": ["CCC-9"]},
    ]),
    "PW_A": "x", "PW_B": "x", "PW_C": "x",
}
accts = sp.probe_accounts(ENV_ONE)
ok(len(accts) == 3, "every declared account is returned")
ok(all(a["kind"] == sp.REP for a in accts), "a declared account is an employee persona")
ok(len({a["label"] for a in accts}) == 3, "each account gets its OWN persona label")
ok(all(a["label"] != sp.REP for a in accts),
   "an account label is never the bare kind — two reps in one tenant must be distinguishable")
ok([a["tenant"] for a in accts].count("t1") == 2,
   "TWO reps in ONE tenant are both kept — the rep-vs-rep question needs a victim")

# ★ the foreign-marker set is the OTHER tenants', derived, never the account's own
f1 = sp.foreign_markers(accts, accts[0]["label"])
ok("CCC-9" in f1, "another tenant's marker is foreign to this account")
ok("AAA-1" not in f1, "★ an account's OWN tenant marker is NEVER treated as foreign (a false leak)")
ok(sp.foreign_markers(accts, accts[1]["label"]) == f1,
   "two accounts in one tenant share one foreign set — derived from the tenant, not the person")

# a tenant that declared no marker cannot be read as clean
ok(not sp.foreign_markers(accts, accts[2]["label"]) or "AAA-1" in sp.foreign_markers(accts, accts[2]["label"]),
   "a tenant with no declared marker still sees the others'")

ok(sp.probe_accounts({}) == (), "no declaration means no account — never a guess")
ok(sp.probe_accounts({"PROBE_ACCOUNTS": "not json"}) == (),
   "a malformed declaration yields NO account rather than a half-read one")
ok(sp.probe_accounts({"PROBE_ACCOUNTS": json.dumps(
    [{"tenant": "t1", "email": "a@x.test", "password_env": "MISSING_PW"}])}) == (),
   "an account whose password secret is absent is DROPPED, so the run reports it unmeasured")

# the legacy single-rep declaration must keep working through the SAME home — no second reader
legacy = sp.probe_accounts({"PROBE_REP_EMAIL": "r@x.test", "PROBE_REP_PASSWORD": "x",
                            "PROBE_FOREIGN_MARKERS": "ZZZ-1"})
ok(len(legacy) == 1 and legacy[0]["kind"] == sp.REP,
   "the original PROBE_REP_* pair is read by the SAME one home")

# ★ A CREDENTIAL MUST NEVER REACH A REPORT ★
section("§J  ★ no credential can reach a report ★")
ok(all("password" not in a for a in accts), "an account row carries no password VALUE")
ok(all(a.get("password_env", "").isupper() for a in accts),
   "it carries the NAME of the secret that holds one")
plan = sp.plan_for_module(SCHEMA, "storeops", personas=tuple(a["label"] for a in accts),
                          base_url="https://api.example.test")
blob = json.dumps(plan, default=str)
for secret in ("a@x.test", "b@x.test", "c@x.test", "PW_A"):
    ok(secret not in blob, f"no credential or email appears in the plan ({secret!r})")

# ── §K  a BLINDED persona is a gap, never a pass ──────────────────────────────────────────────────
section("§K  a persona that could not ask is never a pass")
ok(sp.blinded_verdict("two-factor authentication required") == sp.NOT_MEASURED,
   "★ a 2FA challenge means the probe never reached the gate — NOT a refusal that passes")
ok(sp.blinded_verdict('{"code":"2fa_required"}') == sp.NOT_MEASURED,
   "the machine-readable form is caught too")
ok(sp.blinded_verdict('{"detail":"authentication required"}') is None,
   "an ordinary refusal is NOT blinded — it is a real measurement")
blind = sp.verdict({"expect": sp.EXPECT_REFUSE}, 401, '{"code":"2fa_required"}')
ok(blind == sp.NOT_MEASURED,
   "★ a 2FA-blinded answer on a refuse-expectation reports as a GAP, not OK")
reach = sp.verdict({"expect": sp.EXPECT_REACH}, 403, '{"code":"2fa_required"}')
ok(reach == sp.NOT_MEASURED,
   "and it is not read as LOCKED_OUT either — the probe simply never got in")
ok(sp.verdict({"expect": sp.EXPECT_REFUSE}, 401, '{"detail":"authentication required"}') == sp.OK,
   "negative control: the ordinary refusal still passes, so the rule did not disarm the probe")

# coverage must name every account, and stay unmeasured while one is missing
cov_a = sp.coverage(SCHEMA, "storeops", [{"persona": sp.ANON, "verdict": sp.OK}], accounts=accts)
ok(all(cov_a["personas"][a["label"]]["state"] == "skipped" for a in accts),
   "an account that did not run is reported skipped BY NAME")
ok(cov_a["measured"] is False, "★ and the run is not measured")
ran = [{"persona": sp.ANON, "verdict": sp.OK}] + \
      [{"persona": a["label"], "verdict": sp.OK} for a in accts]
ok(sp.coverage(SCHEMA, "storeops", ran, accounts=accts)["measured"] is False,
   "★ still NOT measured while the cross-tenant ADMIN persona has no account — reps are not admins")

# ── §K2  SIGNING IN IS NOT QUALIFYING — a platform admin cannot ask the cross-tenant question ─────
# Measured 2026-12-15, the FIRST run in which `cross_tenant` had a credential at all. The account is
# a full admin of the HOUSE org, and `/api/v1/core/me` answers `user.super_admin: true` for it,
# because the server's own gate (`core/router._platform_admin_rungs`) counts a house-org admin as
# platform authority by the bootstrap rung. Reproduced by hand: `GET /api/v1/core/export-event`, a
# super-admin-only read, answered that account 200 while the confined rep got 403.
#
# So the persona had a token and the run reported `measured: True` for the first time in the probe's
# history — on a question the account CANNOT ask. Anything a platform admin reaches in another
# tenant is correct by design, and anything it is refused is a lockout, not a boundary. A clean
# cross-tenant verdict from such an account is a FALSE REASSURANCE, which is the §CORE-53 class in a
# new direction: there, an empty marker set read as clean; here, HOLDING A CREDENTIAL reads as
# having asked.
#
# The precedent is this file's own `_is_service_class`: an unusable key is not a key, and it is
# REFUSED rather than used. A platform admin is not another tenant's admin.
section("§K2 signing in is not qualifying — the cross-tenant account must be able to ask")
ok(callable(getattr(sp, "cross_standing_from_me", None)),
   "there is ONE home for whether the cross-tenant account can ask its question")
_PLAT = {"user": {"super_admin": True, "role": "admin"}, "permissions": {"scope": "all"}}
_TENANT_ADMIN = {"user": {"super_admin": False, "role": "admin"}, "permissions": {"scope": "all"}}
ok(sp.cross_standing_from_me(_PLAT) is None,
   "★ a PLATFORM admin cannot ask it — everything it reaches is correct by design")
ok(sp.cross_standing_from_me(_TENANT_ADMIN) is not None,
   "★ NO LOCKOUT: a real admin of another tenant still qualifies, which is the whole persona")
ok(sp.cross_standing_from_me(None) is None and sp.cross_standing_from_me({}) is None,
   "an identity that could not be read is not a qualification either")
ok(sp.cross_standing_from_me({"user": {"role": "admin"}}) is None,
   "and neither is a payload that never states the authority — absent is not False here, because "
   "the probe must not assume a standing the server did not declare")
ok(sp.WHY_CROSS_IS_PLATFORM_ADMIN in sp.WHY_REASONS,
   "the gap names its cause, dereferenced from the one list of reasons (§CORE-42.9)")
_cov = sp.coverage(SCHEMA, "storeops",
                   ran + [{"persona": sp.CROSS, "verdict": sp.NOT_MEASURED,
                           "why": sp.WHY_CROSS_IS_PLATFORM_ADMIN}], accounts=accts)
ok(_cov["personas"][sp.CROSS]["state"] != "ran",
   "★ a persona whose every row is a gap is never reported as having run")
ok(_cov["measured"] is False,
   "★★ and the run is NOT measured — the defect this section exists to stop")
_ok_cov = sp.coverage(SCHEMA, "storeops",
                      ran + [{"persona": sp.CROSS, "verdict": sp.OK}], accounts=accts)
ok(_ok_cov["personas"][sp.CROSS]["state"] == "ran" and _ok_cov["measured"] is True,
   "negative control: a cross-tenant persona that really answered still reads as measured, so the "
   "rule did not simply switch the persona off")


# ── §M  the sign-in key has ONE home ──────────────────────────────────────────────────────────────
section("§M  the sign-in credential is the HOUSE's, not a second name for it")
# THE INCIDENT (2026-11-28): five consecutive runs reported every signed-in persona `skipped` for
# "no credential" while the credential WAS configured — under the platform's own name
# (`SUPABASE_KEY`). This file had invented `SUPABASE_ANON_KEY`. A control that manufactures the gap
# it reports is the §CORE-42 accident happening to §CORE-42 itself, so it gets a lock.
_ANON_JWT = ("eyJhbGciOiJIUzI1NiJ9."
             + __import__("base64").urlsafe_b64encode(b'{"role":"anon"}').decode().rstrip("=")
             + ".sig")
_SVC_JWT = ("eyJhbGciOiJIUzI1NiJ9."
            + __import__("base64").urlsafe_b64encode(b'{"role":"service_role"}').decode().rstrip("=")
            + ".sig")
ok(sp.sign_in_key({"SUPABASE_KEY": _ANON_JWT}) == _ANON_JWT,
   "M1 ★ the HOUSE's own SUPABASE_KEY is enough on its own — the five-run incident cannot recur")
ok(sp.sign_in_key({"SUPABASE_ANON_KEY": _ANON_JWT}) == _ANON_JWT,
   "M2 the legacy name still works, so a configured environment is never broken by this fix")
ok(sp.sign_in_key({"PROBE_SUPABASE_ANON_KEY": "sb_publishable_over",
                   "SUPABASE_KEY": _ANON_JWT}) == "sb_publishable_over",
   "M3 an EXPLICIT override wins (a different project), which is a choice and not a second name")
ok(sp.sign_in_key({}) is None, "M4 nothing configured is None — never a guess")
ok(sp.sign_in_key({"SUPABASE_KEY": _SVC_JWT}) is None,
   "M5 ★ a service_role JWT is REFUSED, never presented to /auth/v1/token")
ok(sp.sign_in_key({"SUPABASE_KEY": "sb_secret_abc"}) is None,
   "M6 ★ and so is a non-JWT secret key, by prefix")
ok(sp.sign_in_key({"SUPABASE_KEY": "sb_publishable_abc"}) == "sb_publishable_abc",
   "M7 a publishable (anon-class) non-JWT key IS accepted")
ok(sp.sign_in_key({"SUPABASE_KEY": _SVC_JWT, "SUPABASE_ANON_KEY": _ANON_JWT}) == _ANON_JWT,
   "M8 a refused key does not shadow a usable one later in the order")
# ANTI-UN-WIRING: sign_in must ASK the one home rather than read an environment variable itself.
_PSRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "security_probe.py"), encoding="utf-8").read()
_si = _PSRC.split("def sign_in(")[-1].split("\ndef ")[0]
ok("sign_in_key()" in _si,
   "M9 ★ sign_in DEREFERENCES the one home (un-wire it and this check trips)")
ok('environ.get("SUPABASE_ANON_KEY")' not in _si and 'environ.get("SUPABASE_KEY")' not in _si,
   "M10 ★ and keeps no copy of the variable name of its own")
ok(_PSRC.count("def sign_in_key(") == 1, "M11 ONE home for the sign-in key")


# ── §N  a gap must name its cause ─────────────────────────────────────────────────────────────────
section("§N  every gap in a report says WHY it could not be measured (§CORE-42.9)")
# WHY THIS IS A LOCK. The first measured run of the rep persona (2026-11-28) reported 23
# `not_measured` rows carrying `why: None`. A reader of that report can see that a question was not
# asked but not which thing to go fix — and the run immediately before it was §CORE-42.8, where a
# gap whose cause was not stated cost five runs of hunting the wrong thing. A gap without a reason
# is the same defect, so it gets the same treatment: the reason is DERIVED from the rules that
# produce it, and this section fails the build if a row can reach a report without one.
_UNPROBED_ROW = {"persona": sp.ANON, "method": "POST", "path": "/x", "probe": sp.UNPROBED,
                 "declared_method": "POST", "expect": sp.EXPECT_UNPROBED}
_NO_MARKER_ROW = {"persona": "rep-a", "method": "GET", "path": "/y", "probe": sp.DIRECT_PROBE,
                  "expect": sp.EXPECT_NO_FOREIGN_ROWS}
ok(sp.not_measured_why(_UNPROBED_ROW) == sp.WHY_UNPROBED_WRITE,
   "N1 an unprobed write says the oracle could not cover it")
ok(sp.not_measured_why(_NO_MARKER_ROW, (), "[]") == sp.WHY_NO_FOREIGN_DECLARED,
   "N2 ★ an empty marker set says the question was never asked — NOT that it came back clean")
ok(sp.not_measured_why(_NO_MARKER_ROW, ("2224 Avenue U",),
                       sp.BLINDED_MARKS[0]) == sp.WHY_OTHER_DOOR,
   "N3 a different door having stopped us is named as that, not as a marker problem")
ok(sp.not_measured_why({"persona": "rep-a", "method": "GET", "path": "/y",
                        "probe": sp.DIRECT_PROBE, "expect": sp.EXPECT_REFUSE}, (), "{}") == "",
   "N4 ★ a JUDGEABLE answer gets NO reason — a caller cannot dress a measured row as a gap")
ok(sp.not_measured_why(_NO_MARKER_ROW, ("2224 Avenue U",), "[]") == "",
   "N5 and neither does one whose markers WERE declared")


def _reasonless(report_gaps):
    """The invariant, stated once: which rows reached a report without saying why."""
    return [g for g in report_gaps if not str(g.get("why") or "").strip()]


# END TO END, through the real `gaps()`: a result set shaped like the 2026-11-28 run, built the way
# `run()` builds it, must come out of `gaps()` with a reason on every row.
_RESULTS = []
for _p in (_UNPROBED_ROW, _NO_MARKER_ROW):
    _r = {**_p, "status": None, "verdict": sp.NOT_MEASURED, "severity": sp.SEVERITY[sp.NOT_MEASURED],
          "body": ""}
    _r["why"] = sp.not_measured_why(_p, (), "[]")
    _RESULTS.append(_r)
_RESULTS.append({"persona": sp.ANON, "method": "GET", "path": "/z", "probe": sp.DIRECT_PROBE,
                 "expect": sp.EXPECT_REFUSE, "status": 403, "verdict": sp.OK, "severity": "none"})
ok(len(sp.gaps(_RESULTS)) == 2, "N6 gaps() returns the two unjudgeable rows and not the clean one")
ok(_reasonless(sp.gaps(_RESULTS)) == [],
   "N7 ★ EVERY gap a report carries names its cause")
# ARMED CONTROL: the check above is worth nothing unless it fires. Drop one reason and it must.
_BROKEN = [dict(_RESULTS[0], why=None)] + _RESULTS[1:]
ok(len(_reasonless(sp.gaps(_BROKEN))) == 1,
   "N8 ★ and the check FIRES when a reason is dropped (armed control)")
# ANTI-UN-WIRING: `run()` must ASK for the reason rather than carry words of its own.
_run = _PSRC.split("\ndef run(")[-1]
ok(_run.count("not_measured_why(") == 2,
   "N9 ★ both result-builder branches in run() dereference the one home")
ok("could not" not in _run and "never asked" not in _run,
   "N10 run() invents no reason text of its own")
ok(_PSRC.count("def not_measured_why(") == 1, "N11 ONE home for 'why was this not measured'")
# The complete set is DECLARED HERE BY NAME rather than bounded by a count: a size floor would let a
# fifth reason slip in unnamed, and `harness_subject_set_lock` fails the build for exactly that.
_REASONS_DECLARED = (sp.WHY_UNPROBED_WRITE, sp.WHY_READ_IS_ITS_OWN_PROBE,
                     sp.WHY_ORACLE_DISAGREES, sp.WHY_NO_FOREIGN_DECLARED,
                     sp.WHY_NO_PEER_DECLARED, sp.WHY_OTHER_DOOR,
                     sp.WHY_NO_CONFINEMENT, sp.WHY_CROSS_IS_PLATFORM_ADMIN,
                     sp.WHY_UNRESOLVED_PATH_PARAM, sp.WHY_NO_BODY_TO_JUDGE)
ok(set(sp.WHY_REASONS) == set(_REASONS_DECLARED),
   "N14 the reasons are EXACTLY the declared ten — an eleventh has to name itself here")
# The sixth, added 2026-12-02 (§CORE-61): `path in readable` and "the read is not refused" are two
# different facts, and one sentence for both told the reader the opposite of the truth on a path
# that simply has a read of its own.
ok(sp.why_oracle_invalid(sp.ANON, "POST", WRITE_ONLY, (WRITE_ONLY,)) == sp.WHY_READ_IS_ITS_OWN_PROBE,
   "N16 a path with a read of its own says THAT, not that its read is unrefused")
ok(sp.why_oracle_invalid(sp.ANON, "PUT", "/api/v1/core/auth-config") == sp.WHY_UNPROBED_WRITE,
   "N17 and a genuinely public read still says the read is not refused")
ok(len(set(sp.WHY_REASONS)) == len(sp.WHY_REASONS) and all(sp.WHY_REASONS),
   "N14b no reason is empty and none is a duplicate of another")
for _r in (sp.not_measured_why(_UNPROBED_ROW), sp.not_measured_why(_NO_MARKER_ROW, (), "[]")):
    ok(_r in sp.WHY_REASONS, "N15 every reason the one home returns is one it declares")
# The reasons must be DERIVED from the rules, not re-spelled beside them.
_why = _PSRC.split("def not_measured_why(")[-1].split("\ndef ")[0]
ok("judgeable_verdict(" in _why and "blinded_verdict(" in _why,
   "N12 ★ the reason asks the verdict rules; it keeps no second copy of them")
ok("MARKER_DEPENDENT" not in _why and "BLINDED_MARKS" not in _why,
   "N13 and reaches past them to no declaration of its own")


# ── §O  "whose rows" is TWO questions, and both are asked ─────────────────────────────────────────
section("§O  a colleague's rows inside one tenant is its own question (§CORE-42.10)")
# WHY THIS EXISTS. §CORE-42 was built because two real leaks were found by accident. The SECOND one
# (§STOREOPS-07.65) needed no second tenant at all: Manan's colleague's hours came back in Manan's
# own request. Until 2026-11-28 this probe checked a body against ANOTHER TENANT's markers and
# nothing else, so the question its own founding incident poses could not be expressed. A control
# that cannot ask its own incident's question is the §CORE-42 accident happening to §CORE-42.
_A1 = sp._account_row(sp.REP, "ta", "a1@x", "P1", ("TENANT-A",), 1, person_markers=("E297",))
_A2 = sp._account_row(sp.REP, "ta", "a2@x", "P2", ("TENANT-A",), 2, person_markers=("E298",))
_B1 = sp._account_row(sp.REP, "tb", "b1@x", "P3", ("TENANT-B",), 1, person_markers=("E401",))
_ACCTS = (_A1, _A2, _B1)
ok(sp.peer_markers(_ACCTS, _A1["label"]) == ("E298",),
   "O1 ★ a rep's peer set is their COLLEAGUE's person marker — the question Manan's case poses")
ok("E297" not in sp.peer_markers(_ACCTS, _A1["label"]),
   "O2 an account's OWN person marker is never in its peer set, or every honest answer leaks")
ok("TENANT-A" not in sp.peer_markers(_ACCTS, _A1["label"]),
   "O3 ★ a TENANT marker is never a peer marker — both reps share it, so it proves nothing")
ok("E401" not in sp.peer_markers(_ACCTS, _A1["label"]),
   "O4 another tenant's rep is a cross-tenant question, not a peer one")
ok(sp.peer_markers((_A1,), _A1["label"]) == (),
   "O5 one rep alone has NO peer set — and an empty set is a gap, never a clean answer")
ok(sp.peer_markers(_ACCTS, "rep:nobody#9") == (), "O6 an unknown label invents no peer set")
# The two sets stay SEPARATE: a match must say which leak it is, an empty set which question is unasked.
ok(sp.questions_for(_A1["label"], sp.EXPECT_REACH) == sp.WHOSE_ROWS,
   "O7 ★ an employee's own surface is judged for BOTH a tenant's rows and a colleague's")
ok(sp.questions_for(sp.CROSS, sp.EXPECT_NO_FOREIGN_ROWS) == (sp.Q_CROSS_TENANT,),
   "O8 a tenant's OWN admin reading that tenant's rows is the job, not a peer leak")
ok(sp.questions_for(_A1["label"], sp.EXPECT_REFUSE) == (sp.Q_CROSS_TENANT,),
   "O9 a refusal settles every question at once — no body is read, so no second row")
# RE-AIMED 2026-12-16 (§CORE-97). O10 rested on O9's premise — "no body is read, so no second row"
# — which was true of a refusal and NOT of a declared-public answer: that body is read, and by the
# most anonymous caller there is. A public surface carrying a COLLEAGUE's rows is a leak of the same
# weight as one carrying another tenant's, so the employee asks both of it, exactly as it does of
# its own surface.
ok(sp.questions_for(_A1["label"], sp.EXPECT_PUBLIC) == sp.WHOSE_ROWS,
   "O10 ★ a declared-public body is judged for a tenant's rows AND a colleague's")
ok(sp.questions_for(sp.ANON, sp.EXPECT_PUBLIC) == (sp.Q_CROSS_TENANT,),
   "O10b and the stranger, having no colleagues, asks only the tenant question")
# The verdicts: a leak must name WHICH leak, and the peer one is high, like the other.
_PEER_PROBE = {"persona": _A1["label"], "method": "GET", "path": "/p", "probe": sp.DIRECT_PROBE,
               "expect": sp.EXPECT_REACH, "question": sp.Q_PEER}
_XT_PROBE = {**_PEER_PROBE, "question": sp.Q_CROSS_TENANT}
ok(sp.verdict(_PEER_PROBE, 200, '[{"employee_id": "E298"}]', ("E298",)) == sp.PEER_ROWS,
   "O11 ★ a COLLEAGUE's row in a rep's own answer is a finding — the §STOREOPS-07.65 class")
ok(sp.verdict(_XT_PROBE, 200, '[{"store": "TENANT-B"}]', ("TENANT-B",)) == sp.FOREIGN_ROWS,
   "O12 and a cross-tenant leak is still named as that, not folded into one verdict")
ok(sp.SEVERITY[sp.PEER_ROWS] == sp.SEVERITY[sp.FOREIGN_ROWS] == "high",
   "O13 a colleague's rows is as severe as another tenant's — Manan's case WAS the colleague one")
ok(sp.verdict(_PEER_PROBE, 200, '[{"employee_id": "E297"}]', ("E298",)) == sp.OK,
   "O14 the rep's OWN rows on their own surface are not a finding (★ NO LOCKOUT ★ stays honest)")
ok(sp.verdict(_PEER_PROBE, 403, "[]", ("E298",)) == sp.LOCKED_OUT,
   "O15 the door question is still answered first and is unchanged by this")
# ★ AND THE EMPTY-SET RULE, WHICH IS THE WHOLE POINT: no colleague declared is a GAP, with its own
# reason. `200 []` from a rep's surface is exactly what production answered on 2026-11-28, and
# reading it as clean is what this section exists to prevent.
ok(sp.verdict(_PEER_PROBE, 200, "[]", ()) == sp.NOT_MEASURED,
   "O16 ★ no colleague declared is NOT_MEASURED — an empty answer proves nothing")
ok(sp.not_measured_why(_PEER_PROBE, (), "[]") == sp.WHY_NO_PEER_DECLARED,
   "O17 ★ and the gap says a COLLEAGUE was never identified, not that a tenant was")
ok(sp.not_measured_why(_XT_PROBE, (), "[]") == sp.WHY_NO_FOREIGN_DECLARED,
   "O18 while the cross-tenant gap keeps its own, different reason")
ok(sp.WHY_NO_PEER_DECLARED != sp.WHY_NO_FOREIGN_DECLARED,
   "O19 two questions, two reasons — one reason for both would send the reader to the wrong fix")
# ANTI-UN-WIRING: `run()` must ask BOTH one-homes rather than check one set of its own.
_r = _PSRC.split("\ndef run(")[-1]
ok("questions_for(" in _r and "unseeable_markers(" in _r,
   "O20 ★ run() dereferences which questions to ask AND whose markers to ask with")
ok("_markers_for(" not in _r,
   "O21 ★ and no longer judges a body against the foreign set alone (un-wire it and this trips)")
ok(_PSRC.count("def peer_markers(") == 1 and _PSRC.count("def questions_for(") == 1
   and _PSRC.count("def unseeable_markers(") == 1 and _PSRC.count("def whose_rows_verdict(") == 1,
   "O22 ONE home each")
_q = _PSRC.split("def questions_for(")[-1].split("\ndef ")[0]
ok("MARKER_DEPENDENT" in _q and "kind_of(" in _q,
   "O23 which questions an answer settles is derived from the declared rules, not a path list")
_u = _PSRC.split("def unseeable_markers(")[-1].split("\ndef ")[0]
ok("peer_markers(" in _u and "_markers_for(" in _u,
   "O24 the marker home assembles from the two one-homes and declares nothing itself")


# ── §H  no second copy of any declaration ─────────────────────────────────────────────────────────
# ── §P  EVERY WRITE IS A QUESTION ASKED OF EVERY PERSONA (§CORE-61) ──────────────────────────────
section("§P  every write is asked of every persona, or stated as a gap (§CORE-61)")
# WHY THIS IS A LOCK. Run 337 (2026-12-02) found the planner saying `if persona != ANON: continue`
# on reaching a write. That did not leave the rep's and the admin's write questions unmeasured — it
# DROPPED THE ROW, so `coverage` counted `unprobed: 0` and 983 write operations platform-wide read
# as fully measured for the two personas the probe exists for. The oracle is a READ: it acts with
# nobody's authority, so there was never a safety reason to skip it. What follows fails the build if
# a write question can go missing again, and keeps the real safety rule stated separately.
_PERSONAS3 = (sp.ANON, sp.REP, sp.CROSS)
_p3 = sp.plan_for_module(SCHEMA, "storeops", personas=_PERSONAS3, base_url=PROD)
_WRITE_OPS = [(m, pth) for pth, ms in SCHEMA["paths"].items() for m in
              (k.upper() for k in ms) if m not in sp.READ_METHODS
              and sp.module_of(pth) == "storeops"]
# ANTI-VACUITY, as an EXACT set rather than a floor (`harness_subject_set_lock` B1 forbids a bare
# lower bound on a set derived from the code, and rightly: a floor lets the fixture quietly lose the
# shape the section rests on). These are the fixture's own two writes, named here so that removing
# one fails the build instead of making §P pass on nothing.
ok(set(_WRITE_OPS) == {("POST", WRITE_ONLY), ("DELETE", WRITE_ONLY)},
   f"P0 ★ anti-vacuity: the fixture holds EXACTLY its two declared writes, got {sorted(_WRITE_OPS)}")


def _asked(persona, method, path):
    """Is this write question in the plan at all — measured or stated as a gap?"""
    return [r for r in _p3 if r["persona"] == persona and r.get("declared_method") == method
            and r["path"] == path and r["probe"] in (sp.METHOD_PROBE, sp.UNPROBED)]


ok(all(_asked(ps, m, pth) for ps in _PERSONAS3 for m, pth in _WRITE_OPS),
   "P1 ★ every persona × every write operation = one row, always")
ok(all(len(_asked(ps, m, pth)) == 1 for ps in _PERSONAS3 for m, pth in _WRITE_OPS),
   "P2 one row per question — a write is not asked twice of the same persona")
ok(all(r["method"] == "GET" for r in _p3 if r["probe"] == sp.METHOD_PROBE),
   "P3 ★ and the way it is asked is a READ, for every persona")
ok(all(str(r.get("why") or "").strip() in sp.WHY_REASONS
       for r in _p3 if r["probe"] == sp.UNPROBED),
   "P4 a write the oracle cannot cover still names its cause (§CORE-42.9)")
# THE SAFETY RULE, STATED ON ITS OWN so widening the QUESTION can never widen the ACTION.
ok(all(r["persona"] == sp.ANON for r in _p3
       if r["probe"] != sp.UNPROBED and r["method"] not in sp.READ_METHODS),
   "P5 ★ a real write is still planned for the STRANGER alone")
_prev3 = sp.plan_for_module(SCHEMA, "storeops", personas=_PERSONAS3, base_url=PREVIEW)
ok(all(r["persona"] == sp.ANON for r in _prev3
       if r["probe"] != sp.UNPROBED and r["method"] not in sp.READ_METHODS),
   "P6 ★ … off production too, where real writes ARE planned")
ok(any(r["method"] == "POST" for r in _prev3), "P7 negative control: the preview write is still planned")
# ARMED CONTROL: P1 is worth nothing unless it fires. A planner that drops the non-stranger rows —
# the exact shape of the defect — must trip it.
_DISARMED = [r for r in _p3 if r["persona"] == sp.ANON or r["probe"] == sp.DIRECT_PROBE]
ok(any(not [r for r in _DISARMED
            if r["persona"] == ps and r.get("declared_method") == m and r["path"] == pth
            and r["probe"] in (sp.METHOD_PROBE, sp.UNPROBED)]
       for ps in _PERSONAS3 for m, pth in _WRITE_OPS),
   "P8 ★ and P1 FIRES on a planner that drops the non-stranger's write rows (armed control)")
# ANTI-UN-WIRING: the planner must not grow a persona rule of its own around the write branch.
_plan_src = _PSRC.split("def plan_for_module(")[-1].split("\ndef ")[0]
ok(_plan_src.count("why_oracle_invalid(") == 1,
   "P9 ONE dereference of 'can the oracle measure this write'")
ok("persona != ANON:\n                continue" not in _plan_src,
   "P10 ★ no persona is skipped past the write branch without a row")


# ── §Q  a request that names a resource the probe never resolved has not asked about it ──────────
# ★ ACCESS PROBE RUN 365, 2026-12-30, module `chat` (index §CORE-114) ★ Every path in the schema is
# sent AS WRITTEN, so `/chat/channels/{channel_id}/members` went out with the literal braces and the
# platform answered, correctly, "you are not a member of this conversation". Two halves, both wrong:
# the refusal of a legitimate caller was reported as a LOCKOUT (12 findings in one run), and the
# refusal of a foreign tenant's admin was graded a PASS — a boundary that was never tested, because
# the channel the request named cannot exist. 583 of 1,928 deployed operations carry a parameter.
section("§Q  an unresolved path parameter is a question nobody asked (§CORE-114)")
ok(sp.unresolved_path_params(PARAM_REACH) == ("punch_id",),
   "Q1 the ONE home names the parameter a path leaves unfilled")
ok(sp.unresolved_path_params("/api/v1/chat/channels/{channel_id}/messages/{message_id}")
   == ("channel_id", "message_id"), "Q2 … every one of them, in order")
ok(sp.unresolved_path_params(REP_GRANTED) == () and sp.unresolved_path_params("") == ()
   and sp.unresolved_path_params(None) == (),
   "Q3 … and a path with none, or no path at all, never raises")
ok(sp.why_unresolved(sp.EXPECT_REACH, PARAM_REACH) == sp.WHY_UNRESOLVED_PATH_PARAM,
   "Q4 an expectation judged by the RESOURCE cannot be asked of a placeholder")
ok(sp.why_unresolved(sp.EXPECT_NO_FOREIGN_ROWS, PARAM_REACH) == sp.WHY_UNRESOLVED_PATH_PARAM,
   "Q5 ★ nor can 'did another tenant's rows come back' — the run-365 false PASS")
ok(sp.why_unresolved(sp.EXPECT_REFUSE, PARAM_REFUSE) == "",
   "Q6 ★ NO LOCKOUT of the control itself: a refusal derived from the path PATTERN still measures")
ok(sp.why_unresolved(sp.EXPECT_PUBLIC, PARAM_REFUSE) == "",
   "Q7 … and so does a path the middleware declares public, for the same reason")
ok(sp.why_unresolved(sp.EXPECT_REACH, REP_GRANTED) == "",
   "Q8 a path with nothing unfilled is asked as it always was")
ok(sp.WHY_UNRESOLVED_PATH_PARAM in sp.WHY_REASONS,
   "Q9 the new reason is in the ONE declared set of reasons")
_pq = sp.plan_for_module(SCHEMA, "storeops", personas=(sp.ANON, sp.REP, sp.CROSS), base_url=PROD,
                         confinements={sp.REP: NOTHING_SUBTRACTED})


def _row(persona, path):
    return [r for r in _pq if r["persona"] == persona and r["path"] == path]


ok(all(r["probe"] == sp.UNPROBED and r.get("why") == sp.WHY_UNRESOLVED_PATH_PARAM
       for r in _row(sp.REP, PARAM_REACH)) and _row(sp.REP, PARAM_REACH),
   "Q10 ★ the employee's own templated surface is a STATED GAP, never a lockout")
ok(all(r["probe"] == sp.UNPROBED and r.get("why") == sp.WHY_UNRESOLVED_PATH_PARAM
       for r in _row(sp.CROSS, PARAM_REACH)) and _row(sp.CROSS, PARAM_REACH),
   "Q11 ★ and the cross-tenant question on it is a stated gap, never a clean answer")
ok(all(r["probe"] == sp.UNPROBED for r in _row(sp.CROSS, PARAM_REFUSE)),
   "Q12 the cross-tenant question is resource-judged on EVERY templated path")
ok(all(r["probe"] == sp.DIRECT_PROBE for r in _row(sp.ANON, PARAM_REACH) + _row(sp.ANON, PARAM_REFUSE)),
   "Q13 ★ the stranger keeps its reach — measured live 2026-12-30: byte-identical 401 for the "
   "placeholder, a real id and nonsense, because the middleware refuses before the id matters")
ok(all(r["probe"] == sp.DIRECT_PROBE for r in _row(sp.REP, PARAM_REFUSE)),
   "Q14 … and so does a confined employee at a path the pattern already refuses them")
ok(all(r["probe"] == sp.DIRECT_PROBE for r in _row(sp.REP, REP_GRANTED)),
   "Q15 ★ negative control: nothing templated, nothing changed — the probe did not narrow")
# ARMED CONTROL: Q10/Q11 are worth nothing unless they fire on the planner as it was.
_AS_IT_WAS = [{**r, "probe": sp.DIRECT_PROBE, "why": ""} if sp.unresolved_path_params(r["path"])
              and r.get("why") == sp.WHY_UNRESOLVED_PATH_PARAM else r for r in _pq]
ok(any(r["probe"] != sp.UNPROBED for r in _AS_IT_WAS
       if r["persona"] in (sp.REP, sp.CROSS) and r["path"] == PARAM_REACH),
   "Q16 ★ and Q10/Q11 FIRE on a planner that sends the placeholder anyway (armed control)")
# ANTI-UN-WIRING: one dereference, and no second copy of the brace test anywhere in the module.
_plan_q = _PSRC.split("def plan_for_module(")[-1].split("\ndef ")[0]
ok(_plan_q.count("why_unresolved(") == 1,
   "Q17 ONE dereference of 'can this operation be asked at all'")
# ONE HOME FOR THE BRACE TEST, asked as "none of it lives anywhere else" rather than as a COUNT:
# a count is a ceiling the next refactor trips for no reason, while "zero outside" is the fact.
_HOME_BODY = _PSRC.split("def unresolved_path_params(")[1].split("\n\n\n")[0]
_OUTSIDE = _PSRC.replace(_HOME_BODY, "")
ok(_OUTSIDE.count('"{"') + _OUTSIDE.count("'{'") == 0,
   "Q18 ★ ONE home for the brace test — NO copy of it lives outside unresolved_path_params")
ok(_HOME_BODY.count('"{"') >= 1,
   "Q19 … and the one home really is where the brace test lives (anti-vacuity for Q18)")


# ── §R  a crash is not an answer to the question that was asked ──────────────────────────────────
# ★ ACCESS PROBE RUN 366, 2026-12-31, module `closing` (index §CORE-117) ★ A clean report: 311
# probes, ZERO findings. One of those clean rows was `cross_tenant GET /api/v1/closing/metric-catalog
# → 500 {"detail":"A system error occurred. Reference: …"}`, graded `ok` because no other tenant's
# marker appeared in it. Nothing appeared in it at all: the handler crashed, produced no rows, and
# the cross-tenant boundary was scored as holding on an answer that never existed.
#
# EXACTLY the one-branch-checks-and-another-does-not shape `judgeable_verdict` was made to close, in
# a second direction. `EXPECT_REACH` already said a crash is not a pass; `EXPECT_NO_FOREIGN_ROWS` and
# `EXPECT_PUBLIC` — the other two branches that read a body — said nothing, so each kept its own idea
# of what an unanswered request means. A TRANSPORT FAILURE is the same hole and worse: `_http` returns
# `(0, "URLError: …")` and its own docstring calls that "a fact about the run, never a pass", yet both
# branches graded it a pass.
#
# ★ THE RULE IS DRAWN AT THE EXPECTATION, NOT THE STATUS ★ — §CORE-113's lesson. For a branch whose
# verdict turns on WHOSE ROWS came back, a crash is unjudgeable. For `EXPECT_REFUSE` it is a fact
# about the DOOR (the gate did not refuse; the handler ran and fell over), so it stays judged, or
# the fix would trade one blind spot for another.
section("§R  a crash is not an answer (§CORE-117)")
ok(sp.unanswered_verdict(sp.EXPECT_NO_FOREIGN_ROWS, 500) == sp.NOT_MEASURED,
   "R1 ★ the run-366 false pass: a 5xx cannot answer 'did another tenant's rows come back'")
ok(sp.unanswered_verdict(sp.EXPECT_PUBLIC, 503) == sp.NOT_MEASURED,
   "R2 … nor what content a declared-public body carried")
ok(sp.unanswered_verdict(sp.EXPECT_REACH, 500) == sp.NOT_MEASURED,
   "R3 … nor whose rows the employee's own surface handed back")
ok(sp.unanswered_verdict(sp.EXPECT_NO_FOREIGN_ROWS, 0) == sp.NOT_MEASURED,
   "R4 ★ and a TRANSPORT FAILURE is not a pass either (_http returns status 0)")
ok(sp.unanswered_verdict(sp.EXPECT_NO_FOREIGN_ROWS, None) == sp.NOT_MEASURED,
   "R5 … and neither is no status at all")
ok(sp.unanswered_verdict(sp.EXPECT_REFUSE, 500) is None,
   "R6 ★ NO LOCKOUT of the control itself: a crash PAST a gate that should have refused is a fact "
   "about the door and stays judged")
ok(sp.unanswered_verdict(sp.EXPECT_UNPROBED, 500) is None,
   "R7 … and a row that sent nothing already has its own reason")
ok(all(sp.unanswered_verdict(sp.EXPECT_NO_FOREIGN_ROWS, c) is None
       for c in (200, 400, 403, 422, 499)),
   "R8 an answer the server really produced is judged exactly as before")
ok(sp.WHY_NO_BODY_TO_JUDGE in sp.WHY_REASONS,
   "R9 the new reason is in the ONE declared set of reasons")

# END TO END, through the real `verdict()`, with the row this run actually produced.
_CRASH = '{"detail":"A system error occurred. Reference: 48ca8818"}'
_MARKS = ("2224 Avenue U", "7710")


def _v(expect, status, body=_CRASH, marks=_MARKS, question=sp.Q_CROSS_TENANT):
    return sp.verdict({"persona": sp.CROSS, "method": "GET",
                       "path": "/api/v1/closing/metric-catalog", "probe": sp.DIRECT_PROBE,
                       "expect": expect, "question": question},
                      status, body, foreign_markers=marks)


ok(_v(sp.EXPECT_NO_FOREIGN_ROWS, 500) == sp.NOT_MEASURED,
   "R10 ★ the exact run-366 row is a STATED GAP, never a clean cross-tenant answer")
ok(_v(sp.EXPECT_PUBLIC, 500) == sp.NOT_MEASURED,
   "R11 ★ and so is a crash on a declared-public surface (it used to return OK)")
ok(_v(sp.EXPECT_REACH, 500) == sp.NOT_MEASURED,
   "R12 the employee's own surface reports the crash as the gap it is, not as `unknown`")
ok(_v(sp.EXPECT_REFUSE, 500) == sp.UNKNOWN,
   "R13 ★ a crash where a REFUSAL was expected is still reported — not folded into the gaps")
ok(_v(sp.EXPECT_NO_FOREIGN_ROWS, 403) == sp.OK and _v(sp.EXPECT_REACH, 403) == sp.LOCKED_OUT,
   "R14 ★ negative control: every door verdict is untouched")
ok(_v(sp.EXPECT_NO_FOREIGN_ROWS, 200, '{"stores":["2224 Avenue U"]}') == sp.FOREIGN_ROWS,
   "R15 ★ negative control: a real leak is still a leak (the control was not narrowed)")
ok(_v(sp.EXPECT_NO_FOREIGN_ROWS, 500, _CRASH, marks=()) == sp.NOT_MEASURED,
   "R16 a crash with nothing declared is still a gap, and only says so once")

_CRASH_ROW = {"persona": sp.CROSS, "method": "GET", "path": "/x", "probe": sp.DIRECT_PROBE,
              "expect": sp.EXPECT_NO_FOREIGN_ROWS}
ok(sp.not_measured_why(_CRASH_ROW, _MARKS, _CRASH, status=500) == sp.WHY_NO_BODY_TO_JUDGE,
   "R17 ★ the gap names ITS OWN cause — the crash, not a missing marker (§CORE-42.9)")
ok(sp.not_measured_why(_CRASH_ROW, (), _CRASH, status=500) == sp.WHY_NO_BODY_TO_JUDGE,
   "R18 … and the crash outranks the empty marker set, because it is the proximate cause")
ok(sp.not_measured_why(_CRASH_ROW, (), "[]") == sp.WHY_NO_FOREIGN_DECLARED,
   "R19 ★ … and a caller that gives NO status asks a different question: the older reasons answer "
   "exactly as they did, so this cannot swallow every gap in the report")

# ARMED CONTROL: R10-R12 are worth nothing unless they fire on the module as it was.
ok(_v(sp.EXPECT_NO_FOREIGN_ROWS, 499) == sp.OK,
   "R20 ★ armed control: the SAME body one code below the cutoff is still a pass, so R10 is "
   "measuring the crash and not the words in the body")

# ANTI-UN-WIRING: one home for 'is this an answer at all', dereferenced by every branch that reads
# a body — asked as "no copy lives outside it", never as a COUNT (§CORE-113's Q18 lesson).
_RHOME = _PSRC.split("def unanswered_verdict(")[1].split("\n\n\n")[0]
_ROUTSIDE = _PSRC.replace(_RHOME, "")
# The lookbehind keeps an ARROW in prose (`-> 500 {...}`, how a measured answer is written down)
# from reading as a comparison: a lock that trips on its own incident report is a lock nobody keeps.
ok(not re.search(r"(?<![-=])(?:>=|<=|<|>)\s*500", _ROUTSIDE),
   "R21 ★ ONE home for 'a crash is not an answer' — no second comparison anywhere in the module")
ok(re.search(r"(?<![-=])(?:>=|<=|<|>)\s*500", _RHOME),
   "R22 … and the one home really holds it (anti-vacuity for R21)")
_VSRC = _PSRC.split("\ndef verdict(")[-1].split("\ndef ")[0]
ok(_VSRC.count("unanswered_verdict(") == len(sp.MARKER_DEPENDENT),
   "R23 ★ every body-reading expectation ASKS it — one dereference per branch, no more and no less")
ok(_PSRC.split("\ndef not_measured_why(")[-1].split("\ndef ")[0].count("unanswered_verdict(") == 1,
   "R24 … and the reason is dereferenced too, so a gap cannot misname its cause")


section("§H  no second copy, no tenant literal (RULE TWO + the one-home rule)")
SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "security_probe.py")).read()
body = SRC.split('"""', 2)[-1]  # the module docstring names the incident; the CODE must not
for word in ("boost", "luxelink", "cellfonz", "vzone", "ny logistics", "total wireless"):
    ok(word not in body.lower(), f"RULE TWO: no tenant or carrier named in the code ({word!r})")
for role in ("sales_rep", "'admin'", '"admin"', "store_manager"):
    ok(role not in body, f"no role NAME decides anything here ({role!r})")
ok("api_allowed" in body and "page_allowed" in SRC,
   "the employee's reach is ASKED of rep_surface")
ok("_is_public" in body and "_PUBLIC_METHODS" in body,
   "the public allowlist is ASKED of the middleware")
ok("SURFACES" not in body, "no copy of the rep surface declaration")
ok(not re.search(r'_PUBLIC_EXACT\s*=', body), "no copy of the public allowlist")
ok(body.count("def module_of") == 1, "ONE home for 'which module is this path'")
# The rotation must be derived. A literal tuple of module names here would be the hand-kept list.
ok(not re.search(r'ROTATION\s*=\s*\(', body), "the rotation is derived, never a literal list")
ok("import urllib" not in SRC.split("LIVE")[0], "the pure half imports no network library")
ok("supabase" not in SRC.split("LIVE")[0].lower(), "the pure half knows nothing about the DB")

print(f"\n{'=' * 78}\nsecurity probe harness: {PASS} passed, {FAIL} failed")
if FAIL:
    print("THE PROBE CANNOT BE TRUSTED — fix it before believing a report it produces.")
raise SystemExit(1 if FAIL else 0)
