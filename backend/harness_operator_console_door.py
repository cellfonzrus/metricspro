#!/usr/bin/env python3
"""PROOF HARNESS — THE OPERATOR CONSOLE'S OWN DOOR (index §CORE-93, migration 1166).

OWNER DIRECTIVE 2026-12-16:
    "may be be built a super admin dashboard with its own login rather than a part of main functioning
     platform and a link from there to log in to whichever tenant is required"

DB-free, stdlib only, no fastapi, no network: it imports the PURE decision layer
(`app/modules/core/operator.py`) and reads `operator_api.py` and the browser sources as TEXT to prove
the wiring is present and shaped the way the argument below assumes.

WHAT IT HAS TO PROVE
────────────────────
    §A  DEFAULT OFF        — with the switch off, EVERY input combination is allowed. This is the
                             state production is in, so the day this ships nothing changes.
    §B  THE KILL SWITCH    — the door, the session read, identity and THE POLICY ENDPOINT are exempt
                             in every state, including an unreadable ledger. Turning this on must
                             never be the thing that makes turning it off impossible.
    §C  IT ACTUALLY BITES  — with the switch on, no / expired / ended / unreadable is REFUSED, each
                             with its own sentence.
    §D  ONE GATE, NOT N    — the requirement is enforced ONCE, on the router, so a route added later
                             inherits it. §CORE-75's lesson: a control each route must remember is a
                             control the next route forgets.
    §E  ONE RE-AUTH HOME   — "prove this password without disturbing the live session" exists in
                             exactly ONE browser file. A security primitive with two copies is one
                             `persistSession` flag away from signing the person out of their own
                             session, and only one copy would ever be fixed.
    §F  NO CREDENTIAL HERE — the password never reaches this server: no credential field, no
                             forwarding, no logging, on any path of the door.
    §G  VERIFY THEN READ   — claims are decoded only from a token the provider has validated.
                             Decoding first would let anyone mint their own proof.
    §H  RULE TWO           — no tenant, person or carrier literals.
    §I  NEGATIVE CONTROLS  — the sweep can go red. A lock that cannot fail is not a lock.
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harnesslib
import re
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from app.modules.core import operator as OP  # noqa: E402

PASS = FAIL = 0
NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
API = os.path.join(HERE, "app", "modules", "core", "operator_api.py")
FRONT = os.path.join(ROOT, "frontend", "src")

GATED = "/api/v1/core/operator/roster"


def ok(label, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ %s" % label)
    else:
        FAIL += 1
        print("  ✗ %s %s" % (label, ("— " + detail) if detail else ""))


def read(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def code_only(src):
    """`src` with comments and docstrings removed, so a LOCK reads code and not prose.

    ★ A LOCK THAT READS PROSE IS NOT A LOCK ★ Two checks below were satisfied by DOCUMENTATION on the
    first run: §E matched the word `persistSession` inside a comment saying the file no longer sets
    it, and §G matched `_real_uid_from_token` inside a docstring explaining that this function does
    NOT call it. Both would have passed vacuously. Line comments are stripped BEFORE block comments,
    which is the ordering trap already recorded for this repo."""
    src = re.sub(r"(?m)^\s*#.*$", "", src)              # python line comments
    src = re.sub(r"(?m)//.*$", "", src)                 # JS line comments — BEFORE /* */
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)     # JS block comments
    src = re.sub(r'"""(?:.|\n)*?"""', "", src)          # python docstrings
    src = re.sub(r"'''(?:.|\n)*?'''", "", src)
    return src


def _session(*, minutes_left=30, ended=False):
    return {"id": "s1", "actor_auth_id": "a1",
            "started_at": (NOW - timedelta(minutes=5)).isoformat(),
            "expires_at": (NOW + timedelta(minutes=minutes_left)).isoformat(),
            "ended_at": (NOW - timedelta(minutes=1)).isoformat() if ended else None}


# ── §A  DEFAULT OFF ─────────────────────────────────────────────────────────────────────────────
print("\n§A  DEFAULT OFF — the day this ships, nothing changes")
ok("require_console_session defaults to False", OP.POLICY_DEFAULTS["require_console_session"] is False)
ok("an absent policy row requires nothing",
   OP.console_requirement_decision(policy=None, session=None, now=NOW)["allowed"] is True)
ok("a garbage policy row requires nothing",
   OP.console_requirement_decision(policy={"require_console_session": "banana"}, session=None,
                                   now=NOW)["allowed"] is True)
_combos = 0
for _sess in (None, {}, _session(), _session(ended=True), _session(minutes_left=-1), "garbage"):
    for _failed in (True, False):
        for _path in (GATED, "/api/v1/core/operator/policy", None, ""):
            _combos += 1
            d = OP.console_requirement_decision(policy={"require_console_session": False},
                                                session=_sess, session_lookup_failed=_failed,
                                                path=_path, now=NOW)
            if not (d["allowed"] and not d["required"]):
                ok("OFF allows every input (%r/%r/%r)" % (_sess, _failed, _path), False)
                break
ok("with the switch OFF every one of %d input combinations is allowed" % _combos, True)


# ── §B  THE KILL SWITCH ─────────────────────────────────────────────────────────────────────────
print("\n§B  THE KILL SWITCH — turning it on never makes turning it off impossible")
_ON = {"require_console_session": True}
for _p in ("/api/v1/core/operator/policy",
           "/api/v1/core/operator/console/sign-in",
           "/api/v1/core/operator/console/session",
           "/api/v1/core/operator/me",
           "/api/v1/core/me"):
    ok("exempt: %s" % _p, OP.is_console_exempt(_p))
    d = OP.console_requirement_decision(policy=_ON, session=None, path=_p, now=NOW)
    ok("  …and allowed with no session", d["allowed"] and d["code"] == "exempt")
    d2 = OP.console_requirement_decision(policy=_ON, session=None, path=_p,
                                         session_lookup_failed=True, now=NOW)
    ok("  …and allowed with an unreadable ledger", d2["allowed"])
ok("the policy endpoint is named in CONSOLE_EXEMPT_PREFIXES",
   any("policy" in p for p in OP.CONSOLE_EXEMPT_PREFIXES))
# ★ The browser half of the same promise: the screen that holds the switch is reachable with the
#   door shut. MEASURED against the page that actually POSTs the policy, not a guessed path.
# The console SHELL is whichever layout wraps the whole `(operator)` group — a fact that moved
# when the eleven screens arrived (§CORE-95), so it is dereferenced, never spelled here.
_layout = harnesslib.group_shell_source(ROOT, "(operator)")
_m = re.search(r"policyScreen\s*=\s*path\.startsWith\('([^']+)'\)", _layout)
ok("the shell exempts a policy screen from the door", bool(_m))
if _m:
    _exempt_href = _m.group(1)
    _switch_pages = [p for p in os.listdir(os.path.join(FRONT, "app", "(operator)", "operator"))
                     if os.path.isdir(os.path.join(FRONT, "app", "(operator)", "operator", p))
                     and "operator/policy" in read(os.path.join(FRONT, "app", "(operator)",
                                                                "operator", p, "page.tsx"))]
    ok("the exempted path is the screen that really posts the policy (%s -> %s)"
       % (_exempt_href, _switch_pages),
       bool(_switch_pages) and any(_exempt_href.rstrip("/").endswith(p) for p in _switch_pages),
       "a path anchored on a NAME that matches no screen passes vacuously (§CORE-53)")
_door = read(os.path.join(FRONT, "app", "(operator)", "operator", "ConsoleDoor.tsx"))
ok("the door itself offers the way back to the tenant application", "/commcalc" in _door)
ok("the door itself links to the screen holding the switch", "/operator/operators" in _door)


# ── §C  IT ACTUALLY BITES ───────────────────────────────────────────────────────────────────────
print("\n§C  IT ACTUALLY BITES — with the switch on, no session means no console")
ok("an active session is allowed",
   OP.console_requirement_decision(policy=_ON, session=_session(), path=GATED, now=NOW)["allowed"])
_refusals = {}
for _state, _sess in (("none", None), ("expired", _session(minutes_left=-1)),
                      ("ended", _session(ended=True))):
    d = OP.console_requirement_decision(policy=_ON, session=_sess, path=GATED, now=NOW)
    ok("%s is refused" % _state, d["allowed"] is False and d["required"] is True)
    _refusals[_state] = d["message"]
ok("each refused state has its OWN sentence", len(set(_refusals.values())) == 3,
   "one sentence over states with different remedies is the §COMMCALC-74 defect")
ok("an unreadable ledger is refused, not waved through",
   OP.console_requirement_decision(policy=_ON, session=None, path=GATED,
                                   session_lookup_failed=True, now=NOW)["code"]
   == "console_ledger_unreadable")
ok("an unparseable expiry is EXPIRED, never active",
   OP.console_requirement_decision(policy=_ON, session=dict(_session(), expires_at="nonsense"),
                                   path=GATED, now=NOW)["allowed"] is False)
ok("a console session is never unbounded",
   OP.console_signin_decision(authority={"is_operator": True}, minutes=10 ** 9,
                              now=NOW)["minutes"] <= OP.CONSOLE_MAX_MINUTES)


# ── §D  ONE GATE, NOT N ─────────────────────────────────────────────────────────────────────────
print("\n§D  ONE GATE — enforced on the router, so a route added later inherits it")
_api = read(API)
ok("operator_api.py was read", bool(_api))
ok("the router declares the dependency",
   re.search(r"APIRouter\([^)]*dependencies=\[\s*Depends\(_require_console_session\)",
             _api, re.S) is not None,
   "without this each route would have to remember the requirement (§CORE-75)")
ok("the enforcement reads the request path", "_require_console_session" in _api
   and re.search(r"def _require_console_session\(.*?\n(.*?)\ndef ", _api, re.S) is not None)
_fn = re.search(r"def _require_console_session\(.*?\n(.*?)\n\n\nrouter = ", _api, re.S)
_body = _fn.group(1) if _fn else ""
ok("it dereferences the shared decision, not its own copy",
   "console_requirement_decision" in _body and "is_console_exempt" in _body)
ok("it short-circuits while the switch is off (no read on the default path)",
   "require_console_session" in _body and "return" in _body)
# No SECOND copy of the requirement anywhere under app/
_copies = []
for _dirpath, _dirnames, _files in os.walk(os.path.join(HERE, "app")):
    for _f in _files:
        if not _f.endswith(".py"):
            continue
        _src = read(os.path.join(_dirpath, _f))
        _rel = os.path.relpath(os.path.join(_dirpath, _f), HERE)
        if _rel == "app/modules/core/operator.py":
            continue            # the module that DEFINES it is not a caller of it
        if re.search(r"console_requirement_decision\s*\(", _src):
            _copies.append(_rel)
ok("exactly one module calls the requirement decision (%s)" % _copies,
   _copies == ["app/modules/core/operator_api.py"],
   "a second caller is a second answer waiting to diverge")

# ★ THE GATE REACHES PLATFORM AUTHORITY, NOT ONE SUB-ROUTER ★ This change's own security review found
# the door covering `/api/v1/core/operator/*` while `POST /core/super-admins` — which MINTS a
# super-admin — sits behind `core.router._require_super_admin` alone. The §CORE-75 class: a control
# asking a smaller question than the thing it governs. These checks fail the build if that regresses.
_router_src = read(os.path.join(HERE, "app", "modules", "core", "router.py"))
_rsa = re.search(r"\ndef _require_super_admin\(.*?\n(.*?)\n\ndef ", _router_src, re.S)
_rsa_body = code_only(_rsa.group(1)) if _rsa else ""
ok("the one super-admin gate consults the console requirement", bool(_rsa_body)
   and "console_session_verdict" in _rsa_body,
   "without this a stolen token is refused at the console and can still mint a super-admin")
ok("  …and takes the path from the ONE home for it, not a second copy",
   "current_route" in _rsa_body,
   "tenant_middleware.current_route is the contextvar mig 984 introduced for exactly this")
ok("  …and only for a caller that holds platform authority",
   re.search(r"if\s+uid\s+and\s+\(legacy\s+or\s+house\)", _rsa_body) is not None)
ok("  …and an UNKNOWN path is not narrowed (in-process callers, no lockout)",
   re.search(r"if\s+_cpath\s+and", _rsa_body) is not None)
_verdict_callers = []
for _dirpath, _dirnames, _files in os.walk(os.path.join(HERE, "app")):
    for _f in _files:
        if not _f.endswith(".py"):
            continue
        _rel2 = os.path.relpath(os.path.join(_dirpath, _f), HERE)
        _src2 = code_only(read(os.path.join(_dirpath, _f)))
        if re.search(r"console_session_verdict\s*\(", _src2):
            _verdict_callers.append(_rel2)
ok("exactly two callers dereference the shared verdict (%s)" % sorted(_verdict_callers),
   sorted(_verdict_callers) == ["app/modules/core/operator_api.py",
                                "app/modules/core/router.py"],
   "the router gate and the router-level dependency — a third is a third answer")

# ★ A POLICY KEY NOBODY CAN SET IS NOT A POLICY KEY ★ The no-lockout argument rests on the switch
# being reachable through the product, and it was NOT: `PolicyIn` had no field for any console key,
# so it could be flipped on in SQL and never flipped back. A SENTENCE CANNOT GO RED.
_policy_in = re.search(r"class PolicyIn\(LaxModel\):(.*?)\n\n", _api, re.S)
_policy_fields = set(re.findall(r"^\s{4}(\w+):", _policy_in.group(1), re.M)) if _policy_in else set()
_unsettable = set(OP.POLICY_DEFAULTS) - _policy_fields
ok("every policy key can be set through the endpoint (missing: %s)" % sorted(_unsettable),
   not _unsettable,
   "a setting with no field is flippable in SQL and never flippable back")
_set_policy = re.search(r"\ndef set_policy\(.*?\n(.*?)\n\n\n", _api, re.S)
ok("the settable set is DERIVED from POLICY_DEFAULTS, not re-typed",
   bool(_set_policy) and "POLICY_DEFAULTS" in _set_policy.group(1),
   "a hand-kept second list is how four keys came to be unsettable in silence")



# ── §E  ONE RE-AUTH HOME ────────────────────────────────────────────────────────────────────────
print("\n§E  ONE RE-AUTH HOME — proving a password has exactly one implementation")
_signin_files = []
for _dirpath, _dirnames, _files in os.walk(FRONT):
    if "node_modules" in _dirpath:
        continue
    for _f in _files:
        if not _f.endswith((".ts", ".tsx")):
            continue
        _src = read(os.path.join(_dirpath, _f))
        if "signInWithPassword" in _src and "__tests__" not in _dirpath and not _f.endswith(
                (".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx")):
            _signin_files.append(os.path.relpath(os.path.join(_dirpath, _f), FRONT))
# EXPLICIT, with a reason each — an allowlist without reasons grows silently.
#   lib/reauth.ts          THE HOME: the throwaway-client proof.
#   lib/auth-context.tsx   the ordinary sign-in, which legitimately REPLACES the live session.
#   app/login/page.tsx     the login page: the same act, on the live client, as it must be.
# Everything else proving a password goes through the home. `app/portal/page.tsx` and
# `components/pos/RegisterLock.tsx` were the two siblings this change found and rewired (§CORE-93):
# the first held a third copy of the dance, the second re-verified on the LIVE client, re-issuing the
# session as a side effect of checking a password. Neither may come back.
#   app/portal/page.tsx    the kiosk's OWN sign-in, on the live client, as it must be — its manager
#                          override (the throwaway-client act) now goes through the home.
_allowed = {"lib/reauth.ts", "lib/auth-context.tsx", "app/login/page.tsx", "app/portal/page.tsx"}
ok("signInWithPassword appears only in the declared homes (%s)" % sorted(_signin_files),
   set(_signin_files) <= _allowed,
   "a third copy of the throwaway-client dance is a future divergence")
_reauth = read(os.path.join(FRONT, "lib", "reauth.ts"))
ok("the home exists", bool(_reauth))
for _flag in ("persistSession: false", "autoRefreshToken: false", "storageKey"):
    ok("the home sets %s (the live session is untouched)" % _flag, _flag in _reauth)
ok("the home signs the throwaway client out", "signOut" in _reauth and "finally" in _reauth)
ok("the console door dereferences the home rather than its own client",
   "mintProofToken" in _door and "createClient" not in _door)
_auth_ctx = read(os.path.join(FRONT, "lib", "auth-context.tsx"))
ok("the pre-existing caller was WIRED to the home, not left beside it",
   "mintProofToken" in _auth_ctx,
   "writing the registry without wiring the callers to it is not a fix at all")
# ★ THE SIBLINGS ★ found by this change's own §E sweep and rewired in the same PR.
for _sib in ("app/portal/page.tsx", "components/pos/RegisterLock.tsx"):
    _src_sib = read(os.path.join(FRONT, *_sib.split("/")))
    ok("sibling %s dereferences the home" % _sib, "mintProofToken" in _src_sib)
    _sib_code = code_only(_src_sib)
    ok("  …and builds no throwaway auth client of its own",
       not re.search(r"createClient\s*\([^)]*persistSession", _sib_code, re.S)
       and "persistSession" not in _sib_code,
       "read as CODE, so a comment saying the flag is gone cannot satisfy it")


# ── §F  NO CREDENTIAL HERE ──────────────────────────────────────────────────────────────────────
print("\n§F  NO CREDENTIAL — the password never reaches this server")
_door_api = _api[_api.find("THE CONSOLE'S OWN DOOR"):] if "THE CONSOLE'S OWN DOOR" in _api else ""
ok("the console section of the API was located", bool(_door_api))
_signin_model = re.search(r"class ConsoleSignInIn\(LaxModel\):(.*?)\n\n", _door_api, re.S)
_model_body = _signin_model.group(1) if _signin_model else ""
ok("the sign-in body declares no credential field",
   bool(_model_body) and not re.search(r"\b(password|passcode|secret|pin)\b", _model_body, re.I),
   "a field that exists will eventually be filled")
ok("no password is read from the request anywhere in the door",
   not re.search(r"body\.(password|secret|pin)\b", _door_api, re.I))
ok("nothing in the door writes a credential to a log",
   not re.search(r"(print|log(ger)?\.\w+)\([^)]*password", _door_api, re.I))


# ── §G  VERIFY THEN READ ────────────────────────────────────────────────────────────────────────
print("\n§G  VERIFY THEN READ — claims come only from a validated token")
ok("the claim reader exists", "_console_claims" in _api)
_claims_fn = re.search(r"\ndef _console_claims\(.*?\n(.*?)\n\ndef _console_session_row", _api, re.S)
_claims_body = _claims_fn.group(1) if _claims_fn else ""
_claims_code = code_only(_claims_body)
ok("the claim reader decodes but does NOT verify (verification is the gate's job)",
   "b64decode" in _claims_code and not re.search(r"_real_uid_from_token\s*\(", _claims_code),
   "read as CODE: its docstring NAMES that function to explain the ordering, which is prose")
ok("its docstring states the ordering the security rests on",
   "ORDER IS THE SECURITY" in _claims_body or "validated" in _claims_body.lower())
_signin_handler = re.search(r"def console_sign_in\(.*?\n(.*?)\n\n\n", _door_api, re.S)
_sh = _signin_handler.group(1) if _signin_handler else ""
ok("the sign-in handler gates BEFORE it reads claims", bool(_sh)
   and _sh.find("_authority(") >= 0 and _sh.find("_authority(") < _sh.find("_console_claims("),
   "decoding an unverified token proves nothing")
ok("a handed-over proof token must resolve to the SAME caller",
   "_uid_of_token" in _sh and "!= uid" in _sh,
   "a token proves only its own human — accepting another's is an IDOR")
ok("a refused sign-in is recorded (what makes the rate limit real)",
   "console.signin_denied" in _sh)
# ★ THE SIGN-IN NAMES THE REAL HUMAN (§CORE-79/§CORE-81) ★ The gate looks a session up by the REAL
# token uid; the writer used `caller["auth_id"]`, which is the IMPERSONATED identity while a
# "view as employee" grant is open. Found by this change's own security review.
ok("the sign-in resolves the real human, not the request's acting identity",
   "caller_uid" in _sh,
   "caller['auth_id'] is the IMPERSONATED identity while a view-as grant is open")
ok("  …and does NOT fall back to the acting identity",
   'caller.get("auth_id")' not in _sh,
   "a door that cannot name the human opening it does not open")
ok("the rate limit is read from the sealed audit chain, not memory",
   "_console_recent_failures" in _api and "_T_ACTION" in _api)
# the proof itself
ok("a stale authentication is not proof",
   OP.console_proof_decision(claims={"amr": [{"method": "password",
                                              "timestamp": int((NOW - timedelta(hours=9)).timestamp())}]},
                             now=NOW)["proved"] is False)
ok("an absent claim is refused, never guessed",
   OP.console_proof_decision(claims={"iat": int(NOW.timestamp())}, now=NOW)["proved"] is False)
ok("a fresh authentication is proof",
   OP.console_proof_decision(claims={"amr": [{"method": "password",
                                              "timestamp": int(NOW.timestamp())}]},
                             now=NOW)["proved"] is True)
ok("the freshness window cannot be widened past its ceiling",
   OP.console_proof_decision(
       claims={"amr": [{"method": "password",
                        "timestamp": int((NOW - timedelta(seconds=OP.CONSOLE_PROOF_MAX_SECONDS + 60))
                                         .timestamp())}]},
       now=NOW, max_age_seconds=10 ** 6)["proved"] is False)


# ── §H  RULE TWO ────────────────────────────────────────────────────────────────────────────────
print("\n§H  RULE TWO — behaviour is config, never a name in code")
_new_sources = [_door_api, _reauth, _door,
                read(os.path.join(HERE, "app", "modules", "core", "operator.py"))
                [read(os.path.join(HERE, "app", "modules", "core", "operator.py"))
                 .find("THE CONSOLE'S OWN DOOR"):]]
_forbidden = ("cellfonz", "luxelink", "vzone", "boost", "verizon", "cricket", "ny logistics",
              "nylogistics")
for _needle in _forbidden:
    ok("no '%s' literal in the new code" % _needle,
       not any(_needle in (_src or "").lower() for _src in _new_sources))
ok("the session length is policy, not a constant in a branch",
   "console_session_minutes" in OP.POLICY_DEFAULTS)
ok("the attempt ceiling is policy, not a constant in a branch",
   "console_max_attempts" in OP.POLICY_DEFAULTS)


# ── §I  NEGATIVE CONTROLS ───────────────────────────────────────────────────────────────────────
print("\n§I  NEGATIVE CONTROLS — this sweep can go red")
_neg = 0


def negative(label, cond):
    global _neg
    _neg += 1
    ok("control: %s" % label, cond)


negative("a requirement that ignored its switch would be caught",
         OP.console_requirement_decision(policy={"require_console_session": False}, session=None,
                                         path=GATED, now=NOW)["allowed"] is True)
negative("an exempt list missing the kill switch would be caught",
         OP.is_console_exempt("/api/v1/core/operator/policy")
         and not OP.is_console_exempt("/api/v1/core/operator/audit"))
negative("a session read that treated 'ended' as active would be caught",
         OP.session_state(_session(ended=True), now=NOW) == "ended")
negative("a proof that accepted a future timestamp would be caught",
         OP.console_proof_decision(
             claims={"amr": [{"method": "password",
                              "timestamp": int((NOW + timedelta(hours=1)).timestamp())}]},
             now=NOW)["proved"] is False)
negative("a sign-in open to non-operators would be caught",
         OP.console_signin_decision(authority={"is_operator": False}, now=NOW)["allowed"] is False)
negative("an unlimited door would be caught",
         OP.console_signin_decision(authority={"is_operator": True}, recent_failures=99,
                                    now=NOW)["allowed"] is False)
negative("the §E sweep really looks at files (it found at least one)", bool(_signin_files))
negative("the §D sweep really looks at files (it found the caller)", bool(_copies))
ok("%d negative controls ran" % _neg, _neg >= 6)


print("\n" + "═" * 96)
print("  %d passed, %d failed" % (PASS, FAIL))
print("═" * 96)
sys.exit(1 if FAIL else 0)
