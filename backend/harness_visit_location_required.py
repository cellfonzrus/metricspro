"""LOCK + PROOF: a store visit has two ends, each says where it was, and neither can happen without.

OWNER DIRECTIVE 2026-12-12 (verbatim): *"Add in the dm visit module what time their visit started and
what time it ended capturing the physical location at both times and make it mandatory to share the
location"*.

WHY A LOCK AND NOT JUST TESTS. The standing design rule (CLAUDE.md, owner 2026-09-20) is that a fix
ships with a check that FAILS THE BUILD if a caller stops dereferencing the shared fact or a second
copy appears — *"it has happened three times here"*. This feature has exactly the shape that goes
wrong: two write paths asking one declared question, a wording a surface is tempted to re-phrase, and
a column set that a hand-written dict would happily spell itself.

WHAT IT FAILS THE BUILD ON

  1. A VISIT END THAT IS NOT A DECLARED CAPTURE KIND — `store_geofence.KIND_STORE_VISIT_END` gone
     from `KINDS`, from `PUNCH_COLUMNS`, or sharing a column with the start (which would overwrite
     where the visit began).
  2. THE MANDATE NOT DECLARED — either visit kind dropping out of `FIX_REQUIRED_KINDS`, or the
     refusal losing its reason code.
  3. A SECOND WORDING — a module outside the one home spelling its own "location is required"
     sentence, which is how one mandate becomes two with two meanings.
  4. A WRITE PATH THAT STOPPED ASKING — `create_visit` or `end_visit` not reaching the refusal.
  5. A SECOND WRITER OF THE END — `check_out_at` writable from the edit route again, or either fix
     back in a PATCH body, which is the editable second answer this change removed.
  6. A HAND-SPELLED FIX COLUMN IN A WRITE — a router assigning `check_out_lat` (or any capture
     column) as a dict key instead of letting `store_geofence.stored_columns` lay the row out.
  7. THE CLOCK ACQUIRING A REFUSAL IT NEVER DECLARED — a punch must still never be refused for want
     of a location (index §STOREOPS-04), so the clock kinds must stay OUT of `FIX_REQUIRED_KINDS`.
  8. THE RETENTION PROMISE NOT COVERING THE NEW COORDINATES — the end's fix absent from
     `geo_retention`'s registry would be a coordinate nothing ever purges.

Plus §P: the PROOF of the rule itself, DB-free — the owner's mandate, the sharing-not-proximity
line, and the negative controls that prove each check can go red.

No DB, no network.  Run:  cd backend && python3 harness_visit_location_required.py
"""
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

from app.modules.core import geo                                    # noqa: E402
from app.modules.core import geo_retention as _ret                  # noqa: E402
from app.modules.core import store_geofence as sg                   # noqa: E402

PASS = 0
FAIL = 0

GEOFENCE_HOME = "app/modules/core/store_geofence.py"
VISIT_ROUTER = "app/modules/storevisit/router.py"


def ok(condition, failure_message, pass_message=None):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS  {pass_message or failure_message}")
    else:
        FAIL += 1
        print(f"  FAIL  {failure_message}")


def _code(rel):
    """A file's source with comments and docstrings stripped, so a module stays free to NAME what it
    deliberately does not do. `//`-style lines first is irrelevant here (python), but the ORDER of
    the two python strippers is not: the docstring sweep runs before the `#` sweep, because a `#`
    inside a docstring is prose and a docstring containing `#` must not be half-removed."""
    src = open(os.path.join(_HERE, rel), encoding="utf-8").read()
    src = re.sub(r'"""(?:.|\n)*?"""', '""', src)
    src = re.sub(r"(?m)^\s*#.*$", "", src)
    src = re.sub(r"(?m)#.*$", "", src)
    return src


def _py_files():
    out = []
    for root, _dirs, files in os.walk(os.path.join(_HERE, "app")):
        for name in files:
            if name.endswith(".py"):
                path = os.path.join(root, name)
                out.append((os.path.relpath(path, _HERE), path))
    return sorted(out)


# ── §1 the END of a visit is a capture kind of its own ───────────────────────────────────────────
print("§1  a visit's end is its own declared capture")
ok(sg.KIND_STORE_VISIT_END in sg.KINDS,
   "the end of a visit is no longer a declared capture kind",
   "the end of a visit is a declared capture kind")
ok(sg.KIND_STORE_VISIT_END in sg.PUNCH_COLUMNS,
   "the end of a visit has no column row, so a writer and a reader can drift",
   "the end of a visit has its own row in the one column table")
_start = set(sg.PUNCH_COLUMNS[sg.KIND_STORE_VISIT].values())
_end = set(sg.PUNCH_COLUMNS[sg.KIND_STORE_VISIT_END].values())
ok(not (_start & _end),
   f"the two ends of a visit share a column ({sorted(_start & _end)}) — an end fix would destroy "
   "the record of where the visit began",
   "the two ends of a visit share no column")
ok(len(_end) == 5, "the end's column row is incomplete", "the end declares all five columns")

# ── §2 the mandate is declared, with a reason code ───────────────────────────────────────────────
print()
print("§2  the mandate is declared where every caller can read it")
for kind in (sg.KIND_STORE_VISIT, sg.KIND_STORE_VISIT_END):
    ok(kind in sg.FIX_REQUIRED_KINDS,
       f"{kind} no longer requires a location — the owner made it mandatory on 2026-12-12",
       f"{kind} requires a location")
_r = sg.fix_refusal(sg.KIND_STORE_VISIT, fix_lat=None, fix_lng=None, fix_accuracy_m=None)
ok(bool(_r) and _r["reason"] == sg.REASON_NO_FIX,
   "the refusal lost its reason code, so a surface cannot tell this refusal from any other",
   "the refusal carries its declared reason code")
ok(bool(sg.LOCATION_REQUIRED_MESSAGE.strip()) and _r["message"] == sg.LOCATION_REQUIRED_MESSAGE,
   "the refusal does not carry the one declared wording",
   "the refusal carries the one declared wording")
ok(sg.REQUIRE_CONFIG.get("visit_location_required") is True,
   "the house default stopped requiring a location",
   "the house default requires a location, for every tenant (project rule 2026-10-30)")
ok(set(sg.REQUIRE_CONFIG) == {"visit_location_required"},
   f"the requirement config grew keys that are not policy: {sorted(sg.REQUIRE_CONFIG)}",
   "the requirement config is one policy switch and nothing else")
ok("visit_location_required" not in sg.CONFIG_COLUMNS,
   "the requirement column joined the punch policy SELECT — on a database where migration 1162 is "
   "not applied that select raises, and every tenant silently drops back to the house fence",
   "the requirement column stays out of the punch policy SELECT")

# ── §3 one wording, nowhere else ─────────────────────────────────────────────────────────────────
print()
print("§3  ONE home for the sentence a refused DM reads")
_NEEDLE = re.compile(r"location\s+(sharing\s+)?is\s+(required|mandatory)", re.I)
offenders = {}
for rel, _path in _py_files():
    if rel == GEOFENCE_HOME:
        continue
    code = _code(rel)
    if _NEEDLE.search(code):
        offenders[rel] = True
ok(not offenders,
   f"a second 'location is required' wording lives outside {GEOFENCE_HOME}: {sorted(offenders)}",
   f"the wording has one home ({GEOFENCE_HOME})")

# ── §4 both write paths still ask ────────────────────────────────────────────────────────────────
print()
print("§4  both ends of the visit still ask the one home")
_router = _code(VISIT_ROUTER)
ok("fix_refusal" in _router,
   f"{VISIT_ROUTER} stopped dereferencing store_geofence.fix_refusal",
   f"{VISIT_ROUTER} dereferences the one refusal")


def _body(src, name):
    """One handler's own source: from its `def` to the next top-level `def`/`@`."""
    m = re.search(r"(?m)^def %s\(" % re.escape(name), src)
    if not m:
        return ""
    rest = src[m.start():]
    nxt = re.search(r"(?m)^(def |@router)", rest[1:])
    return rest[: nxt.start() + 1] if nxt else rest


for handler in ("create_visit", "end_visit"):
    body = _body(_router, handler)
    ok(bool(body), f"{handler} is gone from {VISIT_ROUTER}", f"{handler} exists")
    ok("_require_shared_location" in body,
       f"{handler} no longer refuses a visit that shares no location",
       f"{handler} refuses a visit that shares no location")
ok("_require_shared_location" in _router and "fix_refusal" in _body(_router,
                                                                   "_require_shared_location"),
   "_require_shared_location stopped asking the one home and now decides for itself",
   "_require_shared_location is I/O around the one home and decides nothing")

# ── §5 one writer of the end ─────────────────────────────────────────────────────────────────────
print()
print("§5  ONE writer of when the visit ended and where")
_update = _body(_router, "update_visit")
_NOT_EDITABLE_SRC = re.search(r"(?s)_NOT_EDITABLE = \((.*?)\n\n", _router)
_NOT_EDITABLE_SRC = _NOT_EDITABLE_SRC.group(1) if _NOT_EDITABLE_SRC else ""
ok("check_out_at" not in _update,
   "the edit route can write check_out_at again — a second, EDITABLE answer to when the visit ended",
   "the edit route cannot write the end time")
# DECLARED-AND-REFUSED, which is stronger than absent. `LaxModel` is `extra="ignore"`, so a field
# the model does not declare is dropped before the handler runs: removing these would turn an old
# client's "check out & submit" into a 200 that ended nothing, and the visit would be submitted with
# no end time and no end location — the mandate bypassed without anybody refusing to share a
# location. So the model must DECLARE each one, the handler must refuse it by name, and the write
# list must not carry it.
_update_in = re.search(r"(?s)class UpdateVisitIn\(LaxModel\):(.*?)\n\nclass ", _router)
_fields = _update_in.group(1) if _update_in else ""
_header = re.search(r"(?s)header = \((.*?)\)", _update)
_header_cols = _header.group(1) if _header else ""
for col in ("check_out_at", "check_in_lat", "check_in_lng", "check_in_accuracy",
            "check_out_lat", "check_out_lng", "check_out_accuracy"):
    ok(f"{col}: Any" in _fields,
       f"UpdateVisitIn no longer DECLARES {col}, so a PATCH naming it is silently ignored instead "
       f"of refused — and a visit can be submitted having never been ended",
       f"UpdateVisitIn declares {col} in order to refuse it")
    ok(f'"{col}"' not in _header_cols,
       f"the edit route WRITES {col} again — a second answer to a fact with one writer",
       f"the edit route does not write {col}")
# The refusal list is DEREFERENCED from the one column table rather than spelled, so a renamed
# column cannot leave a list behind holding the old name.
ok("PUNCH_COLUMNS" in _NOT_EDITABLE_SRC and '"check_out_at"' in _NOT_EDITABLE_SRC,
   "the refusal list spells its columns by hand instead of reading store_geofence.PUNCH_COLUMNS",
   "the refusal list reads its columns from the one home")
ok("_refuse_fields_this_route_may_not_write" in _update,
   "the edit route stopped refusing the fields it may not write",
   "the edit route refuses the fields it may not write")
ok("_require_the_visit_has_ENDED" in _body(_router, "submit_visit"),
   "a visit can be SUBMITTED without ever having been ended — the other half of the same hole",
   "a visit cannot be submitted until it has been ended")
_create = _body(_router, "create_visit")
ok("payload.check_in_at" not in _create and '"check_in_at": _now()' in _create,
   "the start time is taken from the payload again — a time a phone can name is a time it can choose",
   "the start time is the server's")
ok('"check_out_at": _now()' in _body(_router, "end_visit"),
   "the end time is no longer stamped by the server",
   "the end time is the server's")

# ── §6 no hand-spelled capture column in a write ─────────────────────────────────────────────────
print()
print("§6  the row layout comes from the one column table, never a hand-written dict")
# The VISIT's own capture columns. The clock-in's three (`gps_lat` …) are deliberately out of scope:
# they are migration 045's columns, hand-laid in four modules since long before any of this, and
# widening this check to them would be a refactor of the punch path dressed up as a lock on the
# visit. They have their own §3 lock in `harness_store_geofence_lock.py`.
_CAPTURE_COLS = sorted({sg.PUNCH_COLUMNS[k][f]
                        for k in (sg.KIND_STORE_VISIT, sg.KIND_STORE_VISIT_END)
                        for f in ("lat", "lng", "accuracy")})
_ASSIGN = re.compile(r"""["'](%s)["']\s*:""" % "|".join(map(re.escape, _CAPTURE_COLS)))
# A REVIEWED excuse, pinned so it cannot grow. The marketing event check-in is a different relation
# (`core.marketing_event_checkin`, mig 986, index §23.5) that adopted the storevisit capture contract
# VERBATIM — the same three column names for an EVENT's venue, which has no store, no roster and no
# visit. It lays its own row out and judges itself through the same shared decision. A NEW entry here
# has to be argued for in a PR.
_LAYOUT_EXCUSED = {
    "app/modules/marketing/router.py": "the EVENT check-in reuses the capture contract — §23.5",
}
offenders = {}
for rel, _path in _py_files():
    if rel == GEOFENCE_HOME or rel in _LAYOUT_EXCUSED:
        continue
    hits = sorted({m.group(1) for m in _ASSIGN.finditer(_code(rel))})
    if hits:
        offenders[rel] = hits
ok(not offenders,
   f"a capture coordinate is laid out by hand instead of by store_geofence.stored_columns: "
   f"{offenders}",
   "every write lays its coordinates out through stored_columns")
ok("stored_columns" in _create and "stored_columns" in _body(_router, "end_visit"),
   "a visit write stopped using stored_columns",
   "both visit writes use stored_columns")

# ── §7 the clock keeps its own posture ───────────────────────────────────────────────────────────
print()
print("§7  a punch is still never refused for want of a location (index §STOREOPS-04)")
for kind in (sg.KIND_CLOCK_IN, sg.KIND_CLOCK_OUT):
    ok(kind not in sg.FIX_REQUIRED_KINDS,
       f"{kind} acquired a refusal nobody asked for — a rep with no signal could not end their shift",
       f"{kind} is still never refused for want of a location")
    ok(sg.fix_refusal(kind, fix_lat=None, fix_lng=None, fix_accuracy_m=None) is None,
       f"{kind} is being refused without a location", f"{kind} proceeds without a location")

# ── §8 the retention promise covers the new coordinates ──────────────────────────────────────────
print()
print("§8  the end's coordinates are something the purge can reach")
_entry = _ret.RELATIONS_BY_NAME["storeops.store_visits"]
ok(sg.KIND_STORE_VISIT_END in _entry["captures"],
   "the end of a visit is not registered for retention, so its coordinates are a position nothing "
   "will ever delete",
   "the end of a visit is registered for retention")
_fix = _ret.fix_columns_for(_entry)
for col in sg.PUNCH_COLUMNS[sg.KIND_STORE_VISIT_END].values():
    is_fix = col in _fix
    should = col in (sg.PUNCH_COLUMNS[sg.KIND_STORE_VISIT_END][k]
                     for k in ("lat", "lng", "accuracy"))
    ok(is_fix == should,
       f"{col} is on the wrong side of the purge (cleared={is_fix}, should be {should})",
       f"{col} is on the right side of the purge")

# ── §P the rule itself, proved ───────────────────────────────────────────────────────────────────
print()
print("§P  the rule, DB-free")
ok(sg.fix_refusal(sg.KIND_STORE_VISIT, fix_lat=None, fix_lng=None, fix_accuracy_m=None) is not None,
   "a visit with no location is allowed to start",
   "a visit with no location is refused")
ok(sg.fix_refusal(sg.KIND_STORE_VISIT_END, fix_lat=40.65, fix_lng=-73.95,
                  fix_accuracy_m=9999) is None,
   "a shared location was refused for being coarse — the owner asked for mandatory SHARING, not "
   "mandatory proximity, and a DM must not be locked out by a building's roof",
   "a coarse but shared location is accepted, then judged by the fence")
ok(sg.fix_refusal(sg.KIND_STORE_VISIT, fix_lat=999, fix_lng=-73.95, fix_accuracy_m=10) is not None,
   "a coordinate that is not on the Earth satisfied the mandate — the requirement defeats itself",
   "a junk coordinate is not a shared location")
ok(sg.fix_refusal(sg.KIND_STORE_VISIT, fix_lat=40.65, fix_lng=None, fix_accuracy_m=10) is not None,
   "half a fix satisfied the mandate", "half a fix is not a place")
_off = {"visit_location_required": False}
ok(sg.fix_refusal(sg.KIND_STORE_VISIT, fix_lat=None, fix_lng=None, fix_accuracy_m=None,
                  config=_off) is None,
   "a tenant that declared location optional is refused anyway (RULE TWO: config, never code)",
   "a tenant that declared location optional is obeyed")
ok(sg.resolve_requirement(None)["visit_location_required"] is True
   and sg.resolve_requirement({})["visit_location_required"] is True
   and sg.resolve_requirement({"visit_location_required": None})["visit_location_required"] is True,
   "an absent declaration reads as 'optional' — a pending migration would then suspend the mandate",
   "an absent declaration reads as the owner's mandate")
_end_verdict = sg.evaluate_presence(sg.KIND_STORE_VISIT_END, fix_lat=40.70, fix_lng=-73.95,
                                    fix_accuracy_m=10,
                                    store_row={"geo_lat": 40.65, "geo_lng": -73.95},
                                    config=dict(sg.DEFAULT_CONFIG))
ok(_end_verdict["decision"] == geo.OUTSIDE and _end_verdict["accepted"] is True,
   "ending a visit away from the store is refused instead of flagged",
   "ending a visit away from the store is recorded and flagged, never refused")
_safe = sg.strip_fix_columns({sg.PUNCH_COLUMNS[sg.KIND_STORE_VISIT_END]["lat"]: 40.70,
                              sg.PUNCH_COLUMNS[sg.KIND_STORE_VISIT_END]["decision"]: geo.OUTSIDE})
ok(_safe[sg.PUNCH_COLUMNS[sg.KIND_STORE_VISIT_END]["lat"]] is None
   and _safe[sg.PUNCH_COLUMNS[sg.KIND_STORE_VISIT_END]["decision"]] == geo.OUTSIDE,
   "redaction either keeps the coordinates or loses the verdict",
   "redaction removes the coordinates and keeps the verdict")

# ── §N negative controls — every check above can go red ──────────────────────────────────────────
print()
print("§N  armed controls (a check that cannot fail is not a check)")
_was = sg.FIX_REQUIRED_KINDS
try:
    sg.FIX_REQUIRED_KINDS = (sg.KIND_STORE_VISIT_END,)
    ok(sg.fix_refusal(sg.KIND_STORE_VISIT, fix_lat=None, fix_lng=None, fix_accuracy_m=None) is None,
       "the refusal does not read FIX_REQUIRED_KINDS, so §2 and §7 pass vacuously",
       "the refusal reads FIX_REQUIRED_KINDS (dropping a kind really stops refusing it)")
finally:
    sg.FIX_REQUIRED_KINDS = _was
ok(_NEEDLE.search("Location sharing is required to start a visit") is not None
   and _NEEDLE.search("the fence is 150 m wide") is None,
   "§3's needle matches nothing or everything",
   "§3's needle finds a second wording and not innocent prose")
ok(_ASSIGN.search('{"check_out_lat": 1}') is not None
   and _ASSIGN.search("payload.check_out_lat") is None,
   "§6's pattern cannot tell a hand-written row from a payload field read",
   "§6's pattern finds a hand-written row and not a payload field read")
ok(_body("def create_visit(\n    pass\n\n\ndef other():\n    x\n", "create_visit").strip()
   == "def create_visit(\n    pass", "the handler slicer reads past its own handler",
   "the handler slicer stops at the next top-level definition")

print()
print("=" * 94)
print(f"RESULT: {PASS} passed, {FAIL} failed")
print("=" * 94)
sys.exit(1 if FAIL else 0)
