#!/usr/bin/env python3
"""PROOF + LOCK — the public allowlist can never be satisfied by a PARAMETERISED route.

THE DEFECT THIS CLOSES (security review 2026-10-28).
`tenant_middleware._is_public` ended with:

    if path.endswith("/run-due") or path.endswith("/promote-due"):
        return True

The intent is right: `pg_cron` calls the sweeps with no JWT and authenticates with its own
`x-notify-secret`, so the middleware's auth requirement must not fire before the handler. The
EXPRESSION is wrong, because it reads the REQUEST PATH, not the ROUTE. This app has 315 routes whose
last segment is a path PARAMETER — `/commcalc/config/{period}`, `/commcalc/calculate/{period}`,
`/commcalc/upload/{file_type}`, `/core/roles/{role_id}` … — and asking for one of them with the
literal value `run-due` produces a path that ends in `/run-due`. The allowlist then fires, which
skips BOTH the authentication requirement AND the `org_id` rewrite:

    PUT /api/v1/commcalc/config/run-due?org_id=<any tenant>      # no token at all
    POST /api/v1/commcalc/calculate/run-due?org_id=<any tenant>  # no token at all

`save_config` has no permission gate of its own (nor do most of the 315) — it relies entirely on the
middleware — so that is an unauthenticated write into another tenant's `commcalc.payout_config`, and
an unauthenticated trigger of another tenant's commission recalculation.

THE CLASS, NOT THE INSTANCE (CLAUDE.md "a fix is a DESIGN fix"). The general fact that was wrong is
not "two routes happen to collide" but **"a request path is not evidence of which route it reached"**.
So the fix stops guessing from the path and DEREFERENCES the thing that actually declares which paths
are self-authenticating sweeps: the app's own route table. A literal (parameter-free) template ending
in `/run-due` IS a sweep; a parameterised template can never become one, whatever is typed into it.
That is the same move `app/core/path_redact.py` already makes for "which URL segments are secrets",
and this harness reuses its `route_templates()` rather than walking the router a second time.

WHAT THIS PROVES (DB-free; §F builds the real FastAPI app, which needs no database):
  A. the collision is real      — a parameterised template, filled with "run-due"/"promote-due",
                                  must NOT be public
  B. the sweeps still work      — every literal cron route IS public (a sweep that 401s is an outage)
  C. allowlist unchanged        — the exact/prefix/method entries behave exactly as before
  D. fail-safe                  — an unreadable route table falls back to the old suffix match rather
                                  than stranding 37 cron jobs
  E. break-glass                — CRON_PATH_LITERAL_ONLY=0 restores the pre-fix behaviour exactly
  F. the real app               — against the REAL 1805-route table: every literal cron route is
                                  public and NONE of the 315 parameterised routes can be
  G. wiring lock                — the dispatcher passes the derived set, and the bare suffix match is
                                  gone from `_is_public`'s own body
  N. negative controls          — the PRE-FIX logic must FAIL §A, and §F must actually find routes
                                  (a lock that measures nothing passes forever)

Run: python3 backend/harness_public_allowlist_lock.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))
# How many LITERAL routes in this app ask for the house run secret (§CORE-59). DECLARED, so the
# derived set below is compared with a human-acknowledged number rather than a lower bound that a
# blind scan would still satisfy (§CORE-10). Changing it is the point: a sweep added or removed, or
# a handler that stops asking, must be acknowledged here.
CRON_ASKERS_DECLARED = 44
from app.core.path_redact import route_rows as _ROUTE_ROWS  # noqa: E402
PASS = FAIL = 0


def check(name, cond, detail=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f"  -> {detail!r}" if detail is not None else ""))


from app.core import tenant_middleware as tm   # noqa: E402

# The two shapes a cron entrypoint takes today. Read off the module so the harness cannot drift from it.
SUFFIXES = (tm._RUN_DUE_SUFFIX, tm._PROMOTE_DUE_SUFFIX)

# A handful of REAL parameterised templates whose last segment is a parameter, with the verb that makes
# the collision bite. Spelled out (not derived) so this section still asserts something if the route
# table cannot be built.
COLLIDING = (
    ("PUT", "/api/v1/commcalc/config/{period}"),
    ("POST", "/api/v1/commcalc/calculate/{period}"),
    ("POST", "/api/v1/commcalc/upload/{file_type}"),
    ("PUT", "/api/v1/commcalc/targets/{period}"),
    ("PUT", "/api/v1/commcalc/expenses/{period}"),
    ("PUT", "/api/v1/core/roles/{role_id}"),
    ("GET", "/api/v1/commcalc/commissions/{period}"),
)

# Literal cron routes that MUST stay reachable without a JWT (a sweep that 401s is a silent outage).
LITERAL_CRON = (
    "/api/v1/notify/run-due",
    "/api/v1/closing/sweep/run-due",
    "/api/v1/commcalc/sales/promote-due",
)


def fill(template, value="run-due"):
    """A parameterised template with its FINAL parameter replaced by a literal value."""
    return re.sub(r"/\{[A-Za-z_][A-Za-z0-9_]*\}$", "/" + value, template)


def cron_set(paths):
    """The derived 'these literal paths are sweeps' fact, as the dispatcher builds it."""
    return frozenset(paths)


print("A. a parameterised route cannot be made public by typing the sweep's name into it")
for value in ("run-due", "promote-due"):
    for verb, template in COLLIDING:
        concrete = fill(template, value)
        check(f"{verb} {concrete} is NOT public (route is {template})",
              not tm._is_public(concrete, cron_paths=cron_set(LITERAL_CRON)), concrete)

print("B. every literal cron route is still public (the sweeps keep working)")
for p in LITERAL_CRON:
    check(f"{p} is public", tm._is_public(p, cron_paths=cron_set(LITERAL_CRON)), p)
check("a literal cron route NOT in the derived set is not public (the set is the authority)",
      not tm._is_public("/api/v1/made-up/run-due", cron_paths=cron_set(LITERAL_CRON)))

print("C. the rest of the allowlist is byte-identical in behaviour")
cs = cron_set(LITERAL_CRON)
check("/health stays public", tm._is_public("/health", cron_paths=cs))
check("/api/v1/core/auth-config stays public", tm._is_public("/api/v1/core/auth-config", cron_paths=cs))
check("/api/v1/core/me prefix stays public", tm._is_public("/api/v1/core/me/password-changed", cron_paths=cs))
check("/api/v1/notify/dl prefix stays public", tm._is_public("/api/v1/notify/dl/abc.def", cron_paths=cs))
check("a sibling of a prefix entry is NOT over-matched",
      not tm._is_public("/api/v1/core/members", cron_paths=cs))
check("an ordinary protected route stays protected",
      not tm._is_public("/api/v1/commcalc/commissions/July%202026", cron_paths=cs))
check("method scoping untouched: auth-config is GET-only public",
      tm._public_method_ok("/api/v1/core/auth-config", "GET")
      and not tm._public_method_ok("/api/v1/core/auth-config", "PUT"))

print("D. fail-safe — an unreadable route table must not strand 37 cron jobs")
check("cron_paths=None falls back to the suffix match (sweeps reachable)",
      tm._is_public("/api/v1/notify/run-due", cron_paths=None))
check("cron_paths=empty set ALSO falls back (an empty derivation means 'could not read it')",
      tm._is_public("/api/v1/notify/run-due", cron_paths=frozenset()))
check("the fallback is the only path on which a parameterised route is public — and it is named",
      tm._is_public("/api/v1/commcalc/config/run-due", cron_paths=None))

print("E. break-glass")
try:
    os.environ["CRON_PATH_LITERAL_ONLY"] = "0"
    check("CRON_PATH_LITERAL_ONLY=0 restores the pre-fix suffix match exactly",
          tm._is_public("/api/v1/commcalc/config/run-due", cron_paths=cs))
    os.environ["CRON_PATH_LITERAL_ONLY"] = "1"
    check("CRON_PATH_LITERAL_ONLY=1 (and unset) enforces",
          not tm._is_public("/api/v1/commcalc/config/run-due", cron_paths=cs))
finally:
    os.environ.pop("CRON_PATH_LITERAL_ONLY", None)
check("default (unset) enforces",
      not tm._is_public("/api/v1/commcalc/config/run-due", cron_paths=cs))

print("F. against the REAL route table (1805 routes)")
real_literal = real_param = pre_fix_collisions = 0
try:
    from app.main import app as real_app          # no database work at import
    from app.core import path_redact as pr
    templates = pr.route_templates(real_app)
    derived = tm.cron_paths_for_app(real_app)
    # WHAT A CRON ENTRYPOINT IS, as of §CORE-59 (2026-11-30): a LITERAL route whose HANDLER asks for
    # the house run secret. The suffix match stays in the expectation only as the fail-safe net it now
    # is — four sweeps ask for the secret and are named otherwise, and before §CORE-59 all four were
    # refused 401 by this middleware before their own check could run.
    literal = sorted({t for t, _m, ep in _ROUTE_ROWS(real_app)
                      if "{" not in t and (tm.declares_cron_secret(ep)
                                           or any(t.endswith(s) for s in SUFFIXES))})
    suffix_only = sorted({t for t in templates if "{" not in t
                          and any(t.endswith(s) for s in SUFFIXES)})
    real_literal = len(literal)

    def allowlisted_for_another_reason_fwd(p):
        """Public via the EXACT/PREFIX entries, where every method is deliberately public and the
        handler self-gates. The SWEEP method rule below is about the cron derivation only."""
        if p in tm._PUBLIC_EXACT:
            return True
        return any(p == q or p.startswith(q + "/") for q in tm._PUBLIC_PREFIXES)

    check("the derived set IS exactly the literal cron routes the app declares",
          set(derived) == set(literal), (len(derived), real_literal))
    check("D+ and that is STRICTLY MORE than the name-matched set (the §CORE-59 defect was real)",
          set(suffix_only) < set(literal), (len(suffix_only), real_literal))
    # ── THE METHOD AXIS (access probe run 328, 2026-11-24, index §CORE-50) ────────────────────────
    # The check above pins WHICH PATHS. A sweep is a cron entrypoint for the METHOD it declares and
    # for no other: FastAPI routes a different method on the same path to whatever parameterised
    # route also matches it. Measured anonymously on production, GET on
    # /api/v1/storeops/salary-advance/additional-payroll/run-due answered 500 — the parameterised
    # payroll read RAN for a stranger — while each of the other 38 sweeps answered 405.
    check("the derivation CARRIES the methods (a path alone cannot answer the method question)",
          hasattr(derived, "get") and all(isinstance(derived.get(p), frozenset) for p in literal))
    unscoped = [(p, m) for p in literal
                for m in ("GET", "PUT", "PATCH", "DELETE")
                if m not in (derived.get(p) or ())
                and not allowlisted_for_another_reason_fwd(p)
                and tm.public_surface_allows(p, m, cron_paths=derived)]
    check("NO sweep path is public for a method it does not declare", unscoped == [], unscoped[:5])
    check("every sweep is STILL public for the method it declares (no cron lockout)",
          all(tm.public_surface_allows(p, m, cron_paths=derived)
              for p in literal for m in (derived.get(p) or ())), None)
    # The two routes the probe actually found, pinned as named regressions.
    for path_, method_ in (("/api/v1/storeops/salary-advance/additional-payroll/run-due", "GET"),
                           ("/api/v1/commcalc/connectors/run-due", "PATCH")):
        if path_ in derived:
            check(f"regression: {method_} {path_} is NOT public",
                  tm.public_surface_allows(path_, method_, cron_paths=derived) is False)
            check(f"regression: POST {path_} IS still public",
                  tm.public_surface_allows(path_, "POST", cron_paths=derived) is True)
    for p in literal:
        check(f"literal cron route public: {p}", tm._is_public(p, cron_paths=derived), p)
    def allowlisted_for_another_reason(p):
        """Public via the EXACT/PREFIX entries — deliberately so (each self-gates in its handler on a
        token, an HMAC or a least-privilege secret). This section is about the SWEEP rule only."""
        if p in tm._PUBLIC_EXACT:
            return True
        return any(p == q or p.startswith(q + "/") for q in tm._PUBLIC_PREFIXES)

    collide, pre_fix = [], set()
    for t in templates:
        if not re.search(r"/\{[A-Za-z_][A-Za-z0-9_]*\}$", t):
            continue
        for value in ("run-due", "promote-due"):
            c = fill(t, value)
            if c in derived or allowlisted_for_another_reason(c):
                continue
            if tm._is_public(c, cron_paths=derived):
                collide.append((t, c))
            if c.endswith(SUFFIXES):
                pre_fix.add(t)      # what the PRE-FIX suffix test would have handed away
    real_param = len({t for t, _ in collide})
    pre_fix_collisions = len(pre_fix)
    print(f"  ..    {pre_fix_collisions} parameterised routes WERE reachable this way before the fix")
    check("NO parameterised route in the whole app can be reached unauthenticated this way",
          collide == [], collide[:5])
except ImportError as exc:                        # fastapi absent in a stdlib-only runner
    print(f"  SKIP  real route table ({exc})")

print("G. wiring lock")
src = open(os.path.join(HERE, "app", "core", "tenant_middleware.py")).read()
body = src.split("def _is_public(", 1)[1].split("\ndef ", 1)[0] if "def _is_public(" in src else ""
check("_is_public takes the derived set", re.search(r"def _is_public\([^)]*cron_paths", src) is not None)
check("_is_public no longer ENDS on a bare suffix test of the request path",
      not re.search(r"if\s+path\.endswith\(_RUN_DUE_SUFFIX\)\s+or\s+path\.endswith\(_PROMOTE_DUE_SUFFIX\)"
                    r"\s*:\s*\n\s+return True\s*\n\s*return False", body))
check("the dispatcher passes the derived set into _is_public",
      re.search(r"_is_public\(\s*path\s*,\s*cron_paths\s*=", src) is not None)
check("the derived set comes from the app's own route table via path_redact.route_templates",
      "route_templates" in src)
check("cron_paths_for_app is public API (the harness and the dispatcher read the same fact)",
      hasattr(tm, "cron_paths_for_app"))

print("N. negative controls")
# The PRE-FIX logic, written out. It MUST fail §A — a harness that passes against the bug it was
# written for is decoration.
def pre_fix_is_public(path):
    if path in tm._PUBLIC_EXACT:
        return True
    for p in tm._PUBLIC_PREFIXES:
        if path == p or path.startswith(p + "/"):
            return True
    return path.endswith(tm._RUN_DUE_SUFFIX) or path.endswith(tm._PROMOTE_DUE_SUFFIX)


check("control: the PRE-FIX logic really does make PUT /commcalc/config/run-due public",
      pre_fix_is_public("/api/v1/commcalc/config/run-due") is True)
check("control: the PRE-FIX logic really does make POST /commcalc/calculate/run-due public",
      pre_fix_is_public("/api/v1/commcalc/calculate/run-due") is True)
check("control: §F actually measured something (literal cron routes found)", real_literal >= 20, real_literal)
check("control: §F actually found colliding routes to refuse (the defect was real and widespread)",
      pre_fix_collisions >= 100, pre_fix_collisions)
check("control: fill() replaces only a TRAILING parameter",
      fill("/a/{x}/b") == "/a/{x}/b" and fill("/a/{x}") == "/a/run-due")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# H. ★ THE NAME IS NOT THE FACT ★ (access probe run 335, 2026-11-30, index §CORE-59)
#
# §A..§G above stopped the allowlist being satisfied by a REQUEST PATH, and derived the sweep set
# from the ROUTE TABLE instead. The derivation it put in place still asked a question about the
# route's NAME: does the template end in "/run-due" or "/promote-due". A name is not the fact.
#
# This file's own header already records the class happening once: "/promote-due" is in the suffix
# list because ONE secret-gated sweep predated the naming convention and "got the middleware's 401
# on every tick — never reaching the handler's own verify_notify_secret". The repair was to add that
# sweep's spelling to the list. That is the patchwork CLAUDE.md forbids, and on 2026-11-30 the
# outside probe measured three more sweeps in exactly the same state:
#
#     POST /api/v1/closing/derive-due                                  401 (middleware)
#     POST /api/v1/crm/run-reminders                                   401 (middleware)
#     POST /api/v1/storeops/payroll/approvals/run-weekly-notice        401 (middleware)
#     POST /api/v1/notify/run-due             (control)                403 (the HANDLER answered)
#
# THE FACT ALREADY HAS A HOME, and it is not the URL: a cron entrypoint is a route whose HANDLER
# ASKS FOR THE HOUSE RUN SECRET. That is declared in the route's own signature, cannot be spelled
# wrong, and registers a new sweep the moment it asks. `tenant_middleware.declares_cron_secret` is
# the one home for it and `cron_paths_for_app` dereferences it.
#
# Both directions are locked: a route that asks for the secret must be reachable (NO LOCKOUT), and a
# route that asks for it must actually VERIFY it through the one home (so secret ROTATION reaches
# every sweep, not 42 of 43).
print("H. the name is not the fact — a cron entrypoint is one whose handler asks for the secret")
try:
    from app.main import app as _real_app
    _derived = tm.cron_paths_for_app(_real_app)
    _asks, _verifies = [], []
    for _t, _ms, _ep in _ROUTE_ROWS(_real_app):
        if "{" in _t or not tm.declares_cron_secret(_ep):
            continue
        _asks.append((_t, frozenset(m for m in (_ms or ()) if m not in ("HEAD", "OPTIONS"))))
        try:
            import inspect as _i
            if "verify_notify_secret" in _i.getsource(_ep):
                _verifies.append(_t)
        except Exception:
            pass
    _missing = sorted(t for t, _m in _asks if t not in _derived)
    check("H1 every route that ASKS for the run secret is a derived cron entrypoint (no lockout)",
          _missing == [], _missing[:6])
    check("H2 every route that asks for it VERIFIES it through the one home (rotation reaches all)",
          sorted(t for t, _m in _asks) == sorted(_verifies),
          sorted(set(t for t, _m in _asks) - set(_verifies))[:6])
    check("H3 the derived set carries the METHODS the asking route declares",
          all(_derived.get(t) and _derived[t] >= m for t, m in _asks if m),
          [t for t, m in _asks if m and not (_derived.get(t) and _derived[t] >= m)][:4])
    check("H4 the three sweeps the probe measured are registered",
          all(t in _derived for t in ("/api/v1/closing/derive-due", "/api/v1/crm/run-reminders",
                                      "/api/v1/storeops/payroll/approvals/run-weekly-notice")))
    check("H5 the derivation did NOT become 'everything' — a route that does not ask is not in it",
          "/api/v1/core/auth-config" not in _derived and len(_derived) < 120, len(_derived))
    # ★ THE STRONG FORM, not a lower bound (§CORE-10, harness_subject_set_lock). `_asks` is DERIVED
    # from the code, so a bare `len(_asks) >= 40` tolerates the scan's own axis going blind and never
    # names what left. Compared against a DECLARED count instead: a sweep that stops asking for the
    # secret, or a new one that starts, fails HERE and has to be acknowledged by a human.
    check("control: the derived asker set is EXACTLY the declared size (a shrink names itself)",
          len(_asks) == CRON_ASKERS_DECLARED, (len(_asks), CRON_ASKERS_DECLARED))
    check("control: a route that does not ask for the secret is really not detected",
          not any(tm.declares_cron_secret(_ep) for _t, _ms, _ep in _ROUTE_ROWS(_real_app)
                  if _t == "/api/v1/core/auth-config"))
except Exception as _exc:                                    # pragma: no cover - a red is the point
    check("H. the handler-derived cron declaration is reachable", False, repr(_exc)[:160])

print("H6. the vendor-facing inbound API is declared, so its own token check can run")
# ── §I A CRON DOOR WITH A SECOND PATH (security pass 2026-12-04, index §CORE-68) ─────────────────
# THE DEFECT THIS CLOSES. §H locked both halves of "is this route a cron entrypoint": a route that
# asks for the run secret is reachable (no lockout), and a route that asks for it VERIFIES it. Both
# were true of `POST /commcalc/data-sources/sweep/run-due`, and it was still reachable with NO
# CREDENTIAL AT ALL by anyone on the internet:
#
#     POST /api/v1/commcalc/data-sources/sweep/run-due?org_id=      ->  400 {"detail":"org_id required"}
#     POST /api/v1/commcalc/email-sweep/run-due?org_id=  (control)  ->  403 {"detail":"forbidden"}
#
# A 400 is the HANDLER speaking: the request passed the middleware with no token, because the route is
# allowlisted public for the cron principal, and then entered the body. Its guard read
#
#     cron = verify_notify_secret(x_notify_secret)
#     if not cron:
#         require_org(org_id)            # checks only that org_id is NON-EMPTY — it authenticates nobody
#
# so a secret-less caller naming any org in the query string reached a sweep that signs into THAT
# tenant's carrier and vendor portals with their stored passwords and returns the pull results inline.
#
# ★ THE CLASS: VERIFYING A CREDENTIAL IS NOT THE SAME AS REFUSING WITHOUT IT. ★ §H asks whether the
# secret is verified; nothing asked what happens when the verification says NO. A handler's second,
# "a person asked for this now" branch was written when every route in the app required a JWT, and
# the §CORE-48/50 work that allowlisted these paths for the scheduler removed the only authentication
# that branch ever had — in the middleware, far from the handler whose docstring still claims to be
# "an ordinary authenticated call". The excuse in `commcalc/import_authority.EXCUSED_WRITES` ("carries
# the house run secret, not a person's token") was true of the cron path and silently wrong of the
# other one.
#
# THE RULE, AND IT IS VOCABULARY-FREE. A cron entrypoint must either REFUSE when the secret is false,
# or be able to REACH THE CALLER another way (an `authorization` parameter or a `Depends(...)`
# default) so that its own module's declaration judges it — exactly the division §CORE-57 draws. A
# handler that does neither has a reachable branch that asks nobody anything, and is named here.
# No gate words are read, so this cannot answer one module's question with another's.
print("I. a cron door may not carry a second path that asks nobody (index §CORE-68)")
try:
    import ast as _ast, inspect as _ins
    from app.core.run_secret import verify_notify_secret as _vns          # the one home, dereferenced
    _VERIFIER = _vns.__name__

    # ONE HOME, DEREFERENCED — never a second copy of the walk. `harness_commcalc_import_authority`
    # §E reads the SAME function for the opposite half of this fact (is the CRON path free of a user
    # gate), which is exactly why the walk is in `app/core/route_authority.py` and not in here.
    from app.core.route_authority import secret_branch_verdict as _verdict

    def _refuses_without_the_secret(src):
        v = _verdict(src, verifier=_VERIFIER)
        return v["ok"], v["why"]

    _app2 = _real_app
    _doors = [(t, ep) for t, ms, ep in _ROUTE_ROWS(_app2)
              if "{" not in t and tm.declares_cron_secret(ep)]
    _blind = []
    for _t, _ep in _doors:
        try:
            _src = _ins.getsource(_ep)
        except Exception as _e:                      # pragma: no cover - unreadable source is a red
            _blind.append(f"{_t} — source unreadable: {_e!r}")
            continue
        ok, why = _refuses_without_the_secret(_src)
        if not ok:
            _blind.append(f"{_t} — {why}")
    check("I1 every cron door either refuses without the secret or can reach the caller",
          _blind == [], _blind[:6])
    check("I2 the sweep the pass found is one of the doors measured",
          any(t.endswith("/commcalc/data-sources/sweep/run-due") for t, _e in _doors))
    check("I3 and it is the import channel's own excuse that covered it",
          "POST /data-sources/sweep/run-due" in
          __import__("app.modules.commcalc.import_authority", fromlist=["x"]).EXCUSED_WRITES)
    # ── controls. A lock that cannot go red has measured nothing. ───────────────────────────────
    check("control: the door set is EXACTLY the declared number of askers (a shrink names itself)",
          len(_doors) == CRON_ASKERS_DECLARED, (len(_doors), CRON_ASKERS_DECLARED))

    _ctl_blind = ("""
        def h(org_id="", x_notify_secret=""):
            cron = verify_notify_secret(x_notify_secret)
            if not cron:
                require_org(org_id)
            return do_the_sweep()
    """)
    _ctl_refuses = ("""
        def h(org_id="", x_notify_secret=""):
            cron = verify_notify_secret(x_notify_secret)
            if not cron:
                raise HTTPException(403, "forbidden")
            return do_the_sweep()
    """)
    _ctl_asks = ("""
        def h(org_id="", authorization="", x_notify_secret=""):
            cron = verify_notify_secret(x_notify_secret)
            if not cron:
                some_gate(authorization, org_id)
            return do_the_sweep()
    """)
    check("control: the PRE-FIX shape (require_org on the no-secret branch) is CAUGHT",
          _refuses_without_the_secret(_ctl_blind)[0] is False,
          _refuses_without_the_secret(_ctl_blind)[1])
    check("control: a handler that raises on the no-secret branch PASSES",
          _refuses_without_the_secret(_ctl_refuses)[0] is True)
    check("control: a handler that HANDS the caller to a gate PASSES (its module judges which)",
          _refuses_without_the_secret(_ctl_asks)[0] is True,
          _refuses_without_the_secret(_ctl_asks)[1])
    # ★ The disarm test that caught this check's own first spelling. ★ Declaring `authorization` and
    # then not using it on the branch read as "can ask", so removing the gate call from the fixed
    # handler left this lock green — the un-wiring §19.18 warns about, in the control itself.
    _ctl_declares_only = ("""
        def h(org_id="", authorization="", x_notify_secret=""):
            cron = verify_notify_secret(x_notify_secret)
            if not cron:
                require_org(org_id)
            return do_the_sweep()
    """)
    check("control: DECLARING the caller parameter without using it on the branch is CAUGHT",
          _refuses_without_the_secret(_ctl_declares_only)[0] is False,
          _refuses_without_the_secret(_ctl_declares_only)[1])
    _ctl_depends = ("""
        def h(org_id="", caller=Depends(current_user), x_notify_secret=""):
            cron = verify_notify_secret(x_notify_secret)
            if not cron:
                require_org(org_id)
            return do_the_sweep()
    """)
    check("control: a Depends(...) default PASSES (it resolves before any branch runs)",
          _refuses_without_the_secret(_ctl_depends)[0] is True)
except Exception as _exc:                                    # pragma: no cover - a red is the point
    check("I. the cron-door rule is reachable", False, repr(_exc)[:200])


check("H6 /api/v1/vendor-api is declared public (the vendor carries no member JWT)",
      tm.public_surface_allows("/api/v1/vendor-api/orders", "GET") is True)
check("H6 and for the status post-back it serves",
      tm.public_surface_allows("/api/v1/vendor-api/orders/{order_id}/status", "POST") is True)
check("H6 and NOT for a method neither route declares (the declaration stays method-scoped)",
      tm.public_surface_allows("/api/v1/vendor-api/orders", "DELETE") is False)
check("H6 and the HQ-only connector admin routes are NOT swept in with it",
      tm.public_surface_allows("/api/v1/pos/vendor-connectors", "POST") is False)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
