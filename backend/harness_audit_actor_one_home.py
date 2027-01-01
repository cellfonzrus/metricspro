"""LOCK — an audited row names the REAL HUMAN the server resolved (index §CORE-79).

THE DEFECT, found by the adversarial access probe (§CORE-42) on 2026-12-12, module `hr`, as the
blast-radius question behind a CLEAN run. Every HR read refused correctly — anon 401 on all 21
collection reads, both NY LOGISTICS reps 403 on every manager screen — so the next question was what
those surfaces RECORD:

    POST /api/v1/hr/onboarding/employee/<id>/advance  {"actor": "Somebody Else", ...}
    storeops.onboarding_event.actor  ->  "Somebody Else"

The browser computed the actor (`actor: user?.full_name || user?.email || 'HR'`) and the server wrote
it down, then printed it back as "by {e.actor}". 18 call sites in one module, plus `uploaded_by`,
`returned_by` and the recovered-file stamp.

THE CLASS: the actor on an audited row is taken from the REQUEST, or from the impersonation-swapped
identity, while `tenant_middleware._set_actor` has already resolved and published the real login.
Three answers to one question — HR's claim, commcalc's EFFECTIVE uid (§19.34's own one home, which
`core/router._uid_from_token`'s docstring had already told not to use for an audit trail), and
`core/onboarding._actor`'s third private resolution.

WHAT THIS FAILS THE BUILD ON (stdlib + ast; no database, no network, no pip install):
  A. THE ONE HOME'S BEHAVIOUR, exec'd from its own source against stub resolvers: a claim is never
     returned; a resolved human beats a server label; a non-UUID is None, never a sentinel; a label
     stands only when no human resolves; nothing raises.
  B. THE REAL HUMAN: the home asks `_real_uid_from_token` and never `_uid_from_token` (the
     impersonation-swapped identity an audit row must not name), and it reads the middleware's
     published actor first.
  C. THE CHOKEPOINT: `hr/router._log_event` writes its actor column through `audited_actor(...)`,
     so a future 21st call site cannot reach the table any other way.
  D. NO CLAIM REACHES A "WHO" COLUMN: nowhere under backend/app may a request-model actor field
     (`body.actor`, `payload.actor`, …) be used except as the `claimed=` argument of `audited_actor`,
     and no `<anything>.actor or "<literal>"` / `uploader or "<literal>"` fallback may come back.
  E. THE SIBLINGS DEREFERENCE IT: `commcalc/router._caller_uid` and `core/onboarding._actor` both
     call the one home and neither resolves a token itself.
  F. ONE HOME, ONE COPY: `caller_uid` and `audited_actor` are each defined exactly once under
     backend/app, in the declared home (read from `module_graph`, never a literal here).
  G. ★ NO LOCKOUT ★ / the screen still reads: the HR reads that return an actor-ish field render it
     through the display one home `core.actors.label_rows`, so a uid never reaches a person's eyes.
  H. NEGATIVE CONTROLS: every section above is planted with its own violation and must go RED, so a
     passing run is evidence rather than a sweep that found nothing to look at.
"""
import ast
import os
import re
import sys
import types
import uuid
from app.core.source_segment import source_segment  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from app.modules.core.module_graph import home_under_app       # noqa: E402

HOME_REL = home_under_app("audit_actor")                        # declared, never a literal here
HOME = os.path.join(APP, HOME_REL)
HR = os.path.join(APP, "modules", "hr", "router.py")
CC = os.path.join(APP, "modules", "commcalc", "router.py")
ONB = os.path.join(APP, "modules", "core", "onboarding.py")

REAL = "5b3f0c1e-9a4d-4e7b-8c2a-1f6d9e0a7b34"
CLAIM = "Somebody Else"

_passed, _failed = 0, 0


def check(label, ok, detail=""):
    global _passed, _failed
    if ok:
        _passed += 1
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}" + (f"  [{detail}]" if detail else ""))
    return bool(ok)


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def app_files():
    for root, _d, files in os.walk(APP):
        for fn in files:
            if fn.endswith(".py"):
                yield os.path.join(root, fn)


def fn_source(src, name):
    """The source text of one function, so a section can exec it without importing the module."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            return source_segment(src, n)
    return None


# ── a stub `app.modules.core.router`, so §A exercises the home without the real app ──────────────
class _StubToken:
    def __init__(self, real=None, effective=None):
        self.real, self.effective = real, effective
        self.saved = {}

    def __enter__(self):
        for n in ("app.modules.core", "app.modules.core.router"):
            self.saved[n] = sys.modules.get(n)
        mod = types.ModuleType("app.modules.core.router")
        mod._real_uid_from_token = lambda _a: self.real
        mod._uid_from_token = lambda _a: self.effective
        pkg = types.ModuleType("app.modules.core")
        pkg.router = mod
        pkg.__path__ = [os.path.join(APP, "modules", "core")]
        sys.modules["app.modules.core"] = pkg
        sys.modules["app.modules.core.router"] = mod
        return self

    def __exit__(self, *a):
        for n, m in self.saved.items():
            if m is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = m


class _Published:
    """Stands in for the middleware having published an actor for this request."""

    def __init__(self, actor):
        self.actor = actor
        self.saved = None
        self.key = "app.core.tenant_middleware"

    def __enter__(self):
        self.saved = sys.modules.get(self.key)
        mod = types.ModuleType(self.key)
        mod._get_actor = lambda: self.actor
        sys.modules[self.key] = mod
        return self

    def __exit__(self, *a):
        if self.saved is None:
            sys.modules.pop(self.key, None)
        else:
            sys.modules[self.key] = self.saved


def build_home(src):
    ns = {"__name__": "acting_actor_under_test"}
    exec(compile(src, "<acting_actor>", "exec"), ns)
    return ns


def home_problems(src):
    """-> [problems]; [] means the home obeys every rule in its own docstring."""
    if not src:
        return [f"{HOME_REL} not found"]
    try:
        ns = build_home(src)
    except Exception as e:
        return [f"home does not exec: {e}"]
    cu, aa = ns.get("caller_uid"), ns.get("audited_actor")
    if not cu or not aa:
        return ["caller_uid / audited_actor missing"]
    probs = []
    # the claim is never the record
    with _Published(None), _StubToken(real=None):
        if aa(claimed=CLAIM) is not None:
            probs.append("a claim was returned when no human resolved")
        if aa(claimed=CLAIM, server_label="employee") != "employee":
            probs.append("the route's label did not stand with no human")
    # a resolved human wins over any label, and over a claim
    with _Published({"uid": REAL, "role": "admin"}):
        if aa(server_label="HR", claimed=CLAIM) != REAL:
            probs.append("a human did not beat the label")
        if cu("Bearer x") != REAL:
            probs.append("the published human was not read")
    # non-UUID -> None, never a sentinel (§19.34 kept)
    for bad in ("web", "system", "", None, "HR"):
        with _Published({"uid": bad}), _StubToken(real=bad):
            if cu("Bearer x") is not None:
                probs.append(f"a non-UUID identity {bad!r} was returned")
    # canonical, and the token fallback for an in-process caller
    with _Published(None), _StubToken(real=REAL.upper()):
        if cu("Bearer x") != REAL:
            probs.append("the token fallback did not canonicalise")
    # never raises

    def boom(_a):
        raise RuntimeError("auth down")
    with _Published(None), _StubToken(real=None) as st:
        sys.modules["app.modules.core.router"]._real_uid_from_token = boom
        try:
            if cu("Bearer x") is not None or aa(server_label="x") != "x":
                probs.append("a failing resolver did not degrade to the label")
        except Exception as e:
            probs.append(f"raised: {e}")
    # ★ the impersonated identity is never the actor ★
    with _Published(None), _StubToken(real=REAL, effective="22222222-2222-4222-8222-222222222222"):
        if cu("Bearer imp") != REAL:
            probs.append("impersonation renamed the actor")
    return probs


# ── §D: a value the lock can PROVE came from the request may appear only as `claimed=` ──────────
_REQ_NAMES = ("body", "payload", "data", "inp", "in_")
#: the columns and arguments that record who did something
WHO_KEYS = ("actor", "who", "uploaded_by", "returned_by", "verified_by", "uploader", "updated_by")

# ── §D2 (2026-12-13, index §CORE-81): ASK THE COLUMN, NOT THE ATTRIBUTE'S NAME ─────────────────
# `WHO_KEYS` above is a SEVEN-NAME list, and the day after §CORE-79 merged the access probe measured
# 36 live sites that walked straight through it under other spellings — `body.author_name` into
# `ticket_events.actor`, `payload.approved_by` into `daily_closing.expense_approved_by` (a money
# approval), `payload.confirmed_by` into `cash_pickup.mgmt_confirmed_by`. That is the standing
# lesson of this house restated: AN ABSENCE LOCK THAT FORBIDS A LIST OF IDENTIFIERS IS EVADABLE BY
# A SECOND SPELLING. So the question below is asked of the COLUMN BEING WRITTEN — "is anything the
# request carried being recorded as who did this" — and the attribute may be spelled anything.
#
# A who-column is any key ending `_by`, plus the handful that do not (`actor`, `author`, …). Two
# inventories keep it honest, and each entry carries its reason:
#   · BY_MEANS — `group_by`, `matched_by`, `resolved_by` name a METHOD, never a person. Flagging
#     them would fill the report with noise, which is how a lock gets switched off.
#   · OBSERVED_PARTY — a form that records SOMEBODY ELSE, deliberately. "Which DM received this
#     delivery" is data entry about a third party, not a claim about who sent the request, and
#     forcing the caller's own identity there would delete a fact the business needs.
BY_MEANS = ("group_by", "order_by", "sort_by", "filter_by", "matched_by", "resolved_by",
            "followed_by", "split_by", "keyed_by")

#: Columns a form fills in about a THIRD PARTY, with the reason each is not a claim about the caller.
#: An entry is (file, column) — never a bare column, so one module's judgement cannot excuse another's.
OBSERVED_PARTY = {
    # Who physically took delivery of a purchase order at the store — recorded by whoever is
    # entering the receipt, about the person who signed for it.
    ("modules/asset/purchase_orders.py", "received_by"),
    # Who investigated a missing handset — a technician or manager named by the person filing the
    # investigation note, routinely not the person at the keyboard.
    ("modules/asset/router.py", "investigated_by"),
    # Which employee the request is FOR (a shift/punch correction filed on somebody's behalf).
    ("modules/storeops/router.py", "requested_by"),
}

#: PURE LOGIC CANNOT ASK WHO IS CALLING, so it may carry the claim through and the identity is
#: stamped by the handler that owns the request. (file, column) -> the file that stamps it. The
#: check below FAILS if the named stamper stops doing it, so this excuse cannot go quiet either.
STAMPED_AT_THE_CALLER = {
    # `closing/verification_audit.build_audit_row` is pure and proven by
    # harness_dm_verification_audit.py; reaching the request context from inside it would end that.
    ("modules/closing/verification_audit.py", "verified_by"): "modules/closing/router.py",
}

#: THE EXCUSE INVENTORY — one entry, with its reason, because a blanket allowance is how a lock goes
#: quiet. `storevisit.signoff`'s `payload.who` is a ROLE SELECTOR ('rep' or 'dm'), validated against
#: that two-item allowlist and used to pick a COLUMN PREFIX; it names no person. The identity on that
#: same route (`payload.name`, written into `plan_{rep,dm}_signed_by`) IS an identity and is fixed.
EXCUSED = {("modules/storevisit/router.py", "payload.who")}


def is_who_column(name) -> bool:
    """Is `name` a column that records WHO DID SOMETHING? Shape, not enumeration."""
    c = str(name or "")
    if c in BY_MEANS:
        return False
    return c.endswith("_by") or c in ("actor", "author", "author_name", "uploader", "who")


def _request_value(node, allowed):
    """-> 'body.x' when THIS expression is itself a read of the request, else None.

    Deliberately shallow: it follows `or` chains, `.strip()` and a conditional, because those are how
    a claim is written in this codebase, and it does NOT walk into a subscript or an arbitrary call,
    because `cfg["group_by"]` taken off a request dict is a SETTING, not an identity.
    """
    if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id in _REQ_NAMES and id(node) not in allowed):
        return f"{node.value.id}.{node.attr}"
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get" and isinstance(node.func.value, ast.Name)
            and node.func.value.id in _REQ_NAMES and node.args
            and isinstance(node.args[0], ast.Constant) and id(node) not in allowed):
        return f'{node.func.value.id}.get("{node.args[0].value}")'
    if isinstance(node, ast.BoolOp):
        for v in node.values:
            got = _request_value(v, allowed)
            if got:
                return got
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("strip", "lower", "upper")):
        return _request_value(node.func.value, allowed)
    if isinstance(node, ast.IfExp):
        return _request_value(node.body, allowed) or _request_value(node.orelse, allowed)
    return None


def _plain_names(node):
    """Local names used AS the value — not reached through a subscript or an unrelated call."""
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.BoolOp):
        return [n for v in node.values for n in _plain_names(v)]
    if isinstance(node, ast.IfExp):
        return _plain_names(node.body) + _plain_names(node.orelse)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("strip", "lower", "upper")):
        return _plain_names(node.func.value)
    return []


def column_claims(src, rel=""):
    """-> [(line, what)] where something the request carried is recorded in a WHO-column."""
    out = []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return out
    allowed = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            fname = getattr(n.func, "attr", None) or getattr(n.func, "id", None)
            if fname and fname.startswith("audited_actor"):
                for kw in n.keywords:
                    if kw.arg == "claimed":
                        for sub in ast.walk(kw.value):
                            allowed.add(id(sub))
    # ★ PER FUNCTION, never per file ★ A local named `by` in one handler says nothing about a
    # parameter named `by` in another, and `commcalc/router.py` alone is 60k lines: a file-wide
    # taint map reported four sites that were a different function's argument. The scope of a local
    # is the scope the lock reasons about.
    def scopes(node):
        yield node
        for n in ast.walk(node):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield n

    for scope in scopes(tree):
        inner = [n for n in ast.walk(scope)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not scope]
        skip = set()
        for f in inner:
            for n in ast.walk(f):
                skip.add(id(n))
        nodes = [n for n in ast.walk(scope) if id(n) not in skip]
        local = {}
        for n in nodes:
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                got = _request_value(n.value, allowed)
                if got:
                    local[n.targets[0].id] = got

        def carries(value, local=local):
            got = _request_value(value, allowed)
            if got:
                return got
            for nm in _plain_names(value):
                if nm in local:
                    return f"{local[nm]} via `{nm}`"
            return None

        def record(col, value, line, local=local):
            if not is_who_column(col) or (rel, str(col)) in OBSERVED_PARTY:
                return
            if (rel, str(col)) in STAMPED_AT_THE_CALLER:
                return
            got = carries(value, local)
            if got:
                out.append((line, f'{col} <- {got}'))

        for n in nodes:
            if isinstance(n, ast.Dict):
                for k, v in zip(n.keys, n.values):
                    if isinstance(k, ast.Constant):
                        record(k.value, v, getattr(v, "lineno", 0))
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Subscript):
                sl = n.targets[0].slice
                if isinstance(sl, ast.Constant):
                    record(sl.value, n.value, getattr(n, "lineno", 0))
    return sorted(set(out))

# WHY THIS RULE IS NARROW, stated so nobody widens it into noise or narrows it into a blind spot.
# A `actor or "system"` fallback is NOT by itself a defect: `approvals/engine.cancel_request`,
# `approvals/adapters/remediation` and `vision/retention._audit` are plain functions whose callers
# already pass a SERVER-resolved identity (`mgr.get("email")`, `caller.get("email")`), and rewriting
# their stored shape would turn readable audit rows into raw uuids on screens that do not render
# them. What is always a defect is a value the REQUEST carried, and that is provable two ways:
#   · an attribute of a request model (`body.actor`, `body.who`) — the browser's own field; and
#   · a parameter of a ROUTE HANDLER (a function decorated `@router.*`) named for a who-column —
#     FastAPI binds those from the query string, the form or the body, so the caller chooses them.
# Both were live: `management_incentive_plan.updated_by = (body.actor or "admin")` on a money config,
# `sync_source_decision(actor=body.who)` on a payout approval, and helpdesk's `actor` QUERY PARAM on
# `ticket_events`. Each is now `audited_actor(server_label=..., claimed=...)`.


def _route_param_claims(tree):
    """-> {param name} for every parameter of a @router.* handler named for a who-column."""
    out = set()
    for n in ast.walk(tree):
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        routed = any(
            "router" in ast.dump(d) and isinstance(d, ast.Call) for d in n.decorator_list)
        if not routed:
            continue
        args = list(n.args.args) + list(n.args.kwonlyargs)
        for a in args:
            if a.arg in WHO_KEYS:
                out.add(a.arg)
    return out


def claim_leaks(src, path="<src>"):
    """-> [(line, what)] where a request-supplied identity is used as anything but `claimed=`.

    Two questions, asked together (§CORE-81): the three ATTRIBUTE-shaped ones below, which catch a
    known who-field wherever it goes, and `column_claims`, which catches anything the request
    carried arriving in a who-COLUMN whatever that field is spelled. A site both can see is reported
    once, by the request expression it names, so widening the sweep never doubles a report.
    """
    out = []
    try:
        rel = os.path.relpath(path, APP) if path != "<src>" else ""
    except ValueError:
        rel = ""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return out
    allowed = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            fname = getattr(n.func, "attr", None) or getattr(n.func, "id", None)
            if fname == "audited_actor":
                for kw in n.keywords:
                    if kw.arg == "claimed":
                        for sub in ast.walk(kw.value):
                            allowed.add(id(sub))
    # 1. a request model's own who-field
    for n in ast.walk(tree):
        if (isinstance(n, ast.Attribute) and n.attr in WHO_KEYS
                and isinstance(n.value, ast.Name) and n.value.id in _REQ_NAMES
                and id(n) not in allowed):
            out.append((getattr(n, "lineno", 0), f"{n.value.id}.{n.attr}"))
    # 2. ★ the shape this lock MISSED on its first run ★ — a request attribute parked in a local,
    #    then written to a dynamically-named "who" column (`upd[f"{pre}_signed_by"] = name`). The key
    #    is an f-string, so no key-name scan could see it; the trail is the LOCAL.
    tainted = {}
    for n in ast.walk(tree):
        if (isinstance(n, ast.Assign) and len(n.targets) == 1
                and isinstance(n.targets[0], ast.Name)):
            src_node = n.value
            for sub in ast.walk(src_node):
                if (isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name)
                        and sub.value.id in _REQ_NAMES and id(sub) not in allowed):
                    tainted[n.targets[0].id] = f"{sub.value.id}.{sub.attr}"
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Assign) and len(n.targets) == 1):
            continue
        tgt = n.targets[0]
        if not isinstance(tgt, ast.Subscript):
            continue
        key_text = ast.dump(tgt.slice)
        if "_by" not in key_text:
            continue
        if isinstance(n.value, ast.Name) and n.value.id in tainted:
            out.append((getattr(n, "lineno", 0),
                        f'{tainted[n.value.id]} -> a "_by" column via local `{n.value.id}`'))
        if isinstance(n.value, ast.IfExp) and isinstance(n.value.body, ast.Name) \
                and n.value.body.id in tainted:
            out.append((getattr(n, "lineno", 0),
                        f'{tainted[n.value.body.id]} -> a "_by" column via local `{n.value.body.id}`'))
    # 3. a ROUTE HANDLER's own who-parameter, used as a value rather than passed as claimed=
    params = _route_param_claims(tree)
    for n in ast.walk(tree):
        if isinstance(n, ast.BoolOp) and isinstance(n.op, ast.Or) and len(n.values) == 2:
            left, right = n.values
            if not (isinstance(right, ast.Constant) and isinstance(right.value, str) and right.value):
                continue
            name = getattr(left, "id", None)
            if name in params and id(left) not in allowed:
                out.append((getattr(n, "lineno", 0), f'{name} or "{right.value}" (route param)'))
    # 4. ★ §CORE-81 ★ anything the request carried, arriving in a who-COLUMN, any spelling.
    seen = {(line, what) for line, what in out}
    for line, what in column_claims(src, rel):
        expr = what.split(" <- ", 1)[-1]
        if (line, expr) in seen or any(l == line and expr.startswith(w) for l, w in seen):
            continue
        out.append((line, what))
    return out


def chokepoint_ok(src):
    """`_log_event`'s actor column is written through the one home."""
    fn = fn_source(src, "_log_event")
    if not fn:
        return False, "_log_event not found"
    m = re.search(r'"actor"\s*:\s*([^,\n]+)', fn)
    if not m:
        return False, "no actor key in the insert"
    return ("audited_actor(" in m.group(1)), m.group(1).strip()


def dereferences(src, fname, needle):
    fn = fn_source(src, fname)
    if not fn:
        return False, f"{fname} not found"
    if needle not in fn:
        return False, f"{fname} does not call {needle}"
    for bad in ("_uid_from_token(", "uuid.UUID(", "_uuid_mod.UUID("):
        if bad in fn:
            return False, f"{fname} re-answers it with {bad}"
    return True, ""


def defined_once(name):
    """-> [paths] under backend/app that define `name`."""
    hits = []
    for p in app_files():
        src = read(p)
        if f"def {name}(" not in src:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
                hits.append(os.path.relpath(p, APP))
    return hits


def main():
    home_src, hr_src, cc_src, onb_src = read(HOME), read(HR), read(CC), read(ONB)

    print("\n§A  the one home answers WHO, and the claim is never the record")
    probs = home_problems(home_src)
    check("A1 behaviour across every resolver shape", not probs, "; ".join(probs))

    print("\n§B  the REAL human, never the impersonation-swapped one")
    check("B1 the home asks _real_uid_from_token", "_real_uid_from_token" in home_src)
    code_only = re.sub(r'"""(?:.|\n)*?"""', "", home_src)      # the docstring NAMES the banned
    code_only = re.sub(r"#.*", "", code_only)                   # call in order to forbid it
    check("B2 the home never asks _uid_from_token (code, not prose)",
          not re.search(r"(?<!_real)_uid_from_token", code_only), code_only.count("_uid_from_token"))
    check("B3 the home reads the middleware's published actor", "_get_actor" in home_src)

    print("\n§C  the chokepoint: every audited HR row goes through it")
    ok, detail = chokepoint_ok(hr_src)
    check("C1 _log_event writes its actor through audited_actor", ok, detail)

    print("\n§D  no request-supplied actor reaches a 'who' column, anywhere under app/")
    leaks = []
    for p in app_files():
        rel = os.path.relpath(p, APP)
        for line, what in claim_leaks(read(p), p):
            if (rel, what) in EXCUSED:
                continue
            leaks.append(f"{rel}:{line} {what}")
    check("D1 no body.actor outside claimed=, no `who or \"literal\"` fallback",
          not leaks, "; ".join(leaks[:6]))

    print("\n§E  the siblings dereference the home instead of re-answering")
    ok, d = dereferences(cc_src, "_caller_uid", "acting_actor.caller_uid")
    check("E1 commcalc/router._caller_uid (§19.34) dereferences it", ok, d)
    ok, d = dereferences(onb_src, "_actor", "acting_actor.caller_uid")
    check("E2 core/onboarding._actor dereferences it", ok, d)

    print("\n§F  one home, one copy")
    for name in ("caller_uid", "audited_actor"):
        hits = defined_once(name)
        check(f"F {name} is defined exactly once, in the declared home",
              hits == [HOME_REL], f"{hits}")

    print("\n§G  ★ NO LOCKOUT ★ — a uid never reaches a person's eyes")
    check("G1 the HR audit-trail read renders through core.actors.label_rows",
          "label_rows(rows, org_id, [\"actor\"])" in hr_src)
    check("G2 the HR checklist read renders its who-fields the same way",
          hr_src.count("label_rows(") >= 3, f"{hr_src.count('label_rows(')} call(s)")
    check("G3 label_rows exists in the display one home",
          "def label_rows(" in read(os.path.join(APP, "core", "actors.py")))

    print("\n§H  negative controls — each section can go RED")
    broken = home_src.replace("    uid = caller_uid(authorization)\n    if uid:\n        return uid\n",
                              "    uid = caller_uid(authorization)\n")
    broken = broken.replace('    label = str(server_label or "").strip()\n    return label or None',
                            '    return str(claimed or server_label or "").strip() or None')
    check("H1 control CAUGHT: a home that returns the claim", bool(home_problems(broken)))
    check("H2 control CAUGHT: a home that resolves the EFFECTIVE identity",
          bool(home_problems(home_src.replace("_real_uid_from_token", "_uid_from_token"))))
    nocanon = home_src.replace("    uid = _canonical(_published_uid())",
                               "    uid = _published_uid()")
    check("H3 control CAUGHT: a home that passes a non-UUID through",
          nocanon != home_src and bool(home_problems(nocanon)))
    ok, _d = chokepoint_ok(hr_src.replace('"actor": audited_actor(server_label=actor),',
                                          '"actor": actor,'))
    check("H4 control CAUGHT: _log_event writing the value handed in", not ok)
    check("H5 control CAUGHT: a body.actor used as the record",
          bool(claim_leaks('_log_event(o, e, "x", actor=body.actor)')))
    check("H6 control CAUGHT: the `or \"HR\"` fallback coming back",
          bool(claim_leaks('x = (body.actor or "HR")')))
    check("H6b control CAUGHT: a route handler's own actor param used as the record",
          bool(claim_leaks('@router.patch("/t/{t}")\n'
                           'def f(t: str, actor: str = ""):\n'
                           '    db().insert({"actor": actor or "agent"})')))
    check("H6d control CAUGHT: a request attribute reaching a dynamic \"_by\" column via a local",
          bool(claim_leaks('def f(payload):\n'
                           '    name = payload.name or ""\n'
                           '    upd = {}\n'
                           '    upd[f"{pre}_signed_by"] = name if s else None')))
    check("H6c control NOT over-caught: a server-resolved actor in a plain function",
          not claim_leaks('def _audit(client, org_id, actor, r):\n'
                          '    client.insert({"actor": actor or "system"})'))
    check("H7 control NOT over-caught: body.actor as claimed= is fine",
          not claim_leaks('audited_actor(server_label="HR", claimed=body.actor)'))
    check("H8 control NOT over-caught: an unrelated `or` default is fine",
          not claim_leaks('note = body.note or "none"'))
    ok, _d = dereferences(
        cc_src.replace("    from app.core import acting_actor\n"
                       "    return acting_actor.caller_uid(authorization)",
                       "    from app.modules.core.router import _uid_from_token\n"
                       "    return _uid_from_token(authorization)"),
        "_caller_uid", "acting_actor.caller_uid")
    check("H9 control CAUGHT: a sibling that resolves the token itself", not ok)

    print("\n§I  ★ §CORE-81 ★ the question is asked of the COLUMN, not of the field's name")
    # The seven spellings measured live on 2026-12-13, none of them in the old WHO_KEYS list. Each
    # must be caught on its own, so one of them going quiet cannot hide behind the other six.
    for spelling, src in (
            ("body.author_name -> ticket_events.actor",
             'row = {"actor": body.author_name}'),
            ("body.author -> ticket_comments.author",
             'row = {"author": body.author}'),
            ("payload.approved_by -> a money approval",
             'upd = {"expense_approved_by": (payload.approved_by or "DM")}'),
            ("payload.confirmed_by -> a cash pickup",
             'upd = {"mgmt_confirmed_by": (payload.confirmed_by or "").strip() or "management"}'),
            ("body.requested_by -> remediation_request",
             'row = {"requested_by": body.requested_by}'),
            ('body.get("employee_name") -> closing_expense.created_by',
             'row = {"created_by": (body.get("employee_name") or None)}'),
            ("payload.released_by via a local",
             'def f(payload):\n'
             '    by = (payload.released_by or "").strip() or "management"\n'
             '    upd = {"released_by": by}'),
            ("a spelling nobody has used yet",
             'row = {"blessed_by": body.whoever_the_browser_says}'),
    ):
        check(f"I1 control CAUGHT: {spelling}", bool(claim_leaks(src)))
    # ★ AND IT MUST NOT OVER-CATCH ★ — a lock that fills a report with noise is a lock somebody
    # switches off, and two whole classes of honest call site look like this one.
    check("I2 control NOT over-caught: `by what MEANS`, not `by WHOM`",
          not claim_leaks('cfg = body.get("config")\n'
                          'row = {"group_by": cfg, "matched_by": body.period,'
                          ' "resolved_by": body.how}'))
    check("I2b control NOT over-caught: the readable shape of the one home",
          not claim_leaks('row = {"approved_by": _acting.audited_actor_label('
                          'server_label="DM", claimed=payload.approved_by)}'))
    check("I2c control NOT over-caught: a request dict\'s OTHER keys read through a local",
          not claim_leaks('def f(body):\n'
                          '    doc = body.get("document") or {}\n'
                          '    row = {"confirmed_by": doc.get("signer")}'))
    check("I3 a local is scoped to ITS function, never to the file",
          not claim_leaks('def a(body):\n'
                          '    by = body.assigned_by\n'
                          'def b(by=None):\n'
                          '    row = {"assigned_by": by}'))
    check("I4 the observed-party inventory is per FILE, never a bare column",
          all(isinstance(e, tuple) and len(e) == 2 and e[0].endswith(".py")
              for e in OBSERVED_PARTY), sorted(OBSERVED_PARTY))
    stale = [e for e in OBSERVED_PARTY if not os.path.exists(os.path.join(APP, e[0]))]
    check("I5 no stale excuse: every excused file still exists", not stale, stale)
    # An excuse that no longer describes a live site is an excuse that has stopped being reviewed.
    unused = []
    for rel, col in sorted(OBSERVED_PARTY):
        src = read(os.path.join(APP, rel))
        if f'"{col}"' not in src:
            unused.append(f"{rel}:{col}")
    check("I6 no stale excuse: every excused column is still written there", not unused, unused)
    unstamped = []
    for (rel, col), stamper in sorted(STAMPED_AT_THE_CALLER.items()):
        src = read(os.path.join(APP, stamper))
        if f'["{col}"] = ' not in src or "audited_actor" not in src:
            unstamped.append(f"{stamper} no longer stamps {col}")
    check("I7 pure logic's excuse holds only while its caller stamps the identity",
          not unstamped, unstamped)

    print("\n§J  the READABLE shape is the same answer, not a second one")
    check("J1 audited_actor_label is defined exactly once, in the declared home",
          defined_once("audited_actor_label") == [HOME_REL], defined_once("audited_actor_label"))
    lab = fn_source(home_src, "audited_actor_label")
    check("J2 it reads the one home's own caller_uid", "caller_uid(" in (lab or ""))
    check("J3 it never resolves a token itself",
          lab and "_uid_from_token" not in lab and "_get_actor" not in lab)
    check("J4 it never returns the claim",
          lab and "return claimed" not in lab and "or claimed" not in lab)
    check("J5 it cannot raise: the lookup is guarded", lab and "except" in lab)

    print("\n" + "=" * 94)
    print(f"audit actor one home: {_passed} passed, {_failed} failed")
    return 1 if _failed else 0


if __name__ == "__main__":
    sys.exit(main())
