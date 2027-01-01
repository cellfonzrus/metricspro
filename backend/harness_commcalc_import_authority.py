"""§COMMCALC-96 — every route on the commcalc IMPORT CHANNEL asks what the caller may do.

DB-FREE. Pure AST over the shipped source, through the ONE home for the question
(`app/core/route_authority.py`), reading commcalc's OWN declaration
(`app/modules/commcalc/import_authority.py`). No import of the router, no network, no database.

THE DEFECT THIS REPRODUCES (owner 2026-12-03, verbatim: *"Fix it"*). Six sweeps' SAVE asked
`_require_import_admin`; not one of their GETs asked anything, so any signed-in member of the tenant
could read the mailbox address, the IMAP and FTP hosts, the portal URL, the filename routing rules —
and a screenshot of a browser session already signed in at the carrier. The `live-login/*` acts,
which spend the tenant's stored portal password, were open too.

WHAT THIS LOCK IS NOT. It does not claim commcalc is clean module-wide: 647 routes and 180 that
cannot ask at all stay pinned in `route_authority_coverage.BOOTSTRAP`, which is what that ledger's
own commcalc row says to do ("the next one to pay down, module by surface"). It claims this surface.
"""
from __future__ import annotations

import os
import sys
from app.core.source_segment import source_segment  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

PASS: list[str] = []
FAIL: list[str] = []


def ok(label, cond, detail=""):
    (PASS if cond else FAIL).append(label)
    print(("  PASS  " if cond else "  FAIL  ") + label + (("  — " + str(detail)) if (detail and not cond) else ""))


from app.core import route_authority as ra                                  # noqa: E402
from app.core import route_authority_coverage as cov                        # noqa: E402
from app.modules.commcalc import import_authority as ia                     # noqa: E402

ROWS = ia.classify_routes()
BY_KEY = {r["key"]: r for r in ROWS}

# ══════════════════════════════════════════════════════════════════════════════════════════════════
# ── THE SURFACE, DECLARED — not a size, a SET (§CORE-10, the subject-set rule) ─────────────────────
# A lock asserting `len(ROWS) >= 50` would stay green while a route LEFT the surface: the §CORE-53
# shape, a question answered about a shrinking set of subjects. Compared BOTH WAYS below, so a route
# that JOINS the surface must be declared by a person (and is then swept by §D like the rest), and a
# route that LEAVES names itself instead of quietly reducing what this lock measures.
SURFACE_KEYS = {
    "DELETE /custom-import-types/{report_key}",
    "DELETE /data-sources/{sid}",
    "DELETE /email-sweep/account/{account}",
    "GET /b2b/sweep/config",
    "GET /custom-import-types",
    "GET /report-arrivals",
    "GET /custom-import-types/{report_key}/binding",
    "GET /custom-import-types/{report_key}/columns",
    "GET /custom-import/{report_key}",
    "GET /data-sources",
    "GET /data-sources/{sid}/live-login/frame",
    "GET /data-sources/{sid}/live-login/state",
    "GET /data-sources/{sid}/login/screenshot",
    "GET /data-sources/{sid}/pull-diagnostic",
    "GET /data-sources/{sid}/reports",
    "GET /dlar/sweep/config",
    "GET /email-sweep/accounts",
    "GET /email-sweep/config",
    "GET /email-sweep/ingest-health",
    "GET /email-sweep/processed",
    "GET /epay/sweep/config",
    "GET /ftp-sweep/config",
    "GET /ftp-sweep/processed",
    "GET /vip/sweep/config",
    "POST /b2b/sweep/run-due",
    "POST /b2b/sweep/run-now",
    "POST /custom-import-types",
    "POST /custom-import-types/{report_key}/sample",
    "POST /data-source/test-proxy",
    "POST /data-sources/declare-reports",
    "POST /data-sources/import",
    "POST /data-sources/sweep/run-due",
    "POST /data-sources/{sid}/clear-block",
    "POST /data-sources/{sid}/live-login/calibrate",
    "POST /data-sources/{sid}/live-login/cancel",
    "POST /data-sources/{sid}/live-login/click",
    "POST /data-sources/{sid}/live-login/input",
    "POST /data-sources/{sid}/live-login/resend",
    "POST /data-sources/{sid}/live-login/start",
    "POST /data-sources/{sid}/live-login/submit",
    "POST /data-sources/{sid}/live-login/submit-totp",
    "POST /data-sources/{sid}/login/start",
    "POST /data-sources/{sid}/login/verify",
    "POST /data-sources/{sid}/reveal-password",
    "POST /data-sources/{sid}/run",
    "POST /dlar/sweep/run-due",
    "POST /dlar/sweep/run-now",
    "POST /email-sweep/run-due",
    "POST /email-sweep/run-now",
    "POST /email-sweep/test",
    "POST /epay/sweep/discover-reports",
    "POST /epay/sweep/run-due",
    "POST /epay/sweep/run-now",
    "POST /ftp-sweep/run-due",
    "POST /ftp-sweep/run-now",
    "POST /ftp-sweep/test",
    "POST /vip/sweep/run-due",
    "POST /vip/sweep/run-now",
    "PUT /b2b/sweep/config",
    "PUT /custom-import-types/{report_key}/binding",
    "PUT /data-sources",
    "PUT /data-sources/{sid}/reports",
    "PUT /dlar/sweep/config",
    "PUT /email-sweep/config",
    "PUT /epay/sweep/config",
    "PUT /ftp-sweep/config",
    "PUT /vip/sweep/config",
}

# ── and every handler that asks the import-admin right, likewise declared ─────────────────────────
# `len(...) >= 50` here would have been satisfied by the 13 that already asked plus any 37 others. The
# SET is what matters: a handler that stops asking disappears from the derivation and is reported BY
# NAME, which is the only form of this check that catches an un-wiring.
GATED_BY_IMPORT_ADMIN = {
    "data_sources_run_due",            # the INTERACTIVE branch only (§CORE-68, 2026-12-04)
    "b2b_sweep_get_config",
    "b2b_sweep_put_config",
    "b2b_sweep_run_now",
    "clear_source_block",
    "create_custom_import_type",
    "custom_import_columns",
    "custom_import_sample",
    "data_source_login_screenshot",
    "data_source_login_start",
    "data_source_login_verify",
    "data_source_pull_diagnostic",
    "data_source_reports",
    "declare_reports_across_logins",
    "delete_custom_import_type",
    "delete_data_source",
    "delete_email_account",
    "dlar_sweep_get_config",
    "dlar_sweep_put_config",
    "dlar_sweep_run_now",
    "email_ingest_health",
    "email_processed",
    "email_run_now",
    "epay_discover_reports",
    "epay_sweep_get_config",
    "epay_sweep_put_config",
    "epay_sweep_run_now",
    "ftp_processed",
    "ftp_run_now",
    "get_custom_import_binding",
    "get_email_config",
    "get_ftp_config",
    "import_data_sources",
    "list_custom_import_types",
    "list_data_sources",
    "list_email_accounts",
    "live_login_calibrate",
    "live_login_cancel",
    "live_login_click",
    "live_login_frame",
    "live_login_input",
    "live_login_resend",
    "live_login_start",
    "live_login_state",
    "live_login_submit",
    "live_login_submit_totp",
    "put_custom_import_binding",
    "put_email_config",
    "put_ftp_config",
    "put_sales_derive_config",
    "report_arrivals",
    "reveal_source_password",
    "run_data_source",
    "save_data_source",
    "save_data_source_reports",
    "test_email",
    "test_ftp",
    "test_proxy",
    "view_custom_import",
    "vip_sweep_get_config",
    "vip_sweep_put_config",
    "vip_sweep_run_now",
}

print("\n§A  the declaration exists, dereferences the one home, and really sweeps something")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ok("A1 the surface declaration ships and names its own gate vocabulary",
   bool(ia.AUTHORITY_GATES) and bool(ia.SURFACE_MARKERS))
ok("A2 the QUESTION is not re-implemented here — it is read from app/core/route_authority.py",
   "route_authority" in open(os.path.join(ROOT, "app/modules/commcalc/import_authority.py"),
                             encoding="utf-8").read())
# NON-VACUITY FLOOR. A marker list that stopped matching would make every check below pass on an
# empty set — the §CORE-53 defect (a verdict on a question nobody asked). The floor is a real count.
_found_keys = {r["key"] for r in ROWS}
ok("A3 the swept surface is EXACTLY the declared set — nothing joined it undeclared",
   not (_found_keys - SURFACE_KEYS), sorted(_found_keys - SURFACE_KEYS))
ok("A3b and nothing LEFT it silently (a shrinking subject set is the §CORE-53 defect)",
   not (SURFACE_KEYS - _found_keys), sorted(SURFACE_KEYS - _found_keys))
ok("A4 the six sweep-config SAVES are on the surface (the half that always asked)",
   all(f"PUT {p}" in BY_KEY for p in ("/email-sweep/config", "/ftp-sweep/config", "/dlar/sweep/config",
                                      "/b2b/sweep/config", "/epay/sweep/config", "/vip/sweep/config")),
   sorted(k for k in BY_KEY if k.startswith("PUT ")))
ok("A5 commcalc is NOT claimed clean module-wide — it stays pinned, by design",
   "commcalc" in cov.BOOTSTRAP and "commcalc" not in cov.SWEPT_BY_OWN_DECLARATION)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§B  the twins — a sweep's READ asks wherever its SAVE asks  ★ the reported defect ★")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
TWINS = ("/email-sweep/config", "/ftp-sweep/config", "/dlar/sweep/config",
         "/b2b/sweep/config", "/epay/sweep/config", "/vip/sweep/config")
for p in TWINS:
    put, get = BY_KEY.get(f"PUT {p}"), BY_KEY.get(f"GET {p}")
    ok(f"B1 {p}: the SAVE asks", bool(put) and put.get("asks") is True)
    ok(f"B2 {p}: the READ asks too — it returns the host, the address and the routing rules",
       bool(get) and get.get("asks") is True,
       "this is the reported leak: one twin gated, the other open")

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§C  the acts that spend the tenant's stored password")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# Named individually rather than swept, because the coverage ledger already named the first of them
# as the sibling of the supply route §CORE-57.1 gated — so a regression here must fail BY NAME.
ACTS = ("POST /data-sources/{sid}/live-login/start",
        "POST /data-sources/{sid}/live-login/submit",
        "POST /data-sources/{sid}/live-login/submit-totp",
        "POST /data-sources/{sid}/login/start",
        "POST /data-sources/{sid}/login/verify",
        "POST /data-sources/{sid}/run")
for k in ACTS:
    ok(f"C1 {k} asks", bool(BY_KEY.get(k)) and BY_KEY[k].get("asks") is True,
       "this makes the platform sign in at the vendor/carrier with the tenant's stored password")
ok("C2 GET /data-sources/{sid}/login/screenshot asks",
   BY_KEY.get("GET /data-sources/{sid}/login/screenshot", {}).get("asks") is True,
   "it returns a rendered image of a session already signed in at the portal")

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§D  nothing on the surface is left blind — reads included")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
UW, UR = ia.ungated_writes(ROWS), ia.ungated_reads(ROWS)
ok("D1 every WRITE on the surface asks, or is excused BY NAME", not UW,
   f"{len(UW)} blind: {[r['key'] for r in UW][:8]}")
ok("D2 every READ on the surface asks, or is excused BY NAME", not UR,
   f"{len(UR)} blind: {[r['key'] for r in UR][:8]}")
ok("D3 every excuse states WHY in words, not just a key",
   all(str(v).strip() for v in {**ia.EXCUSED_WRITES, **ia.EXCUSED_READS}.values()),
   [k for k, v in {**ia.EXCUSED_WRITES, **ia.EXCUSED_READS}.items() if not str(v).strip()])
ok("D4 no excuse names a route that has left the surface (a stale excuse forgives nothing)",
   not (set(ia.EXCUSED_WRITES) | set(ia.EXCUSED_READS)) - set(BY_KEY),
   sorted((set(ia.EXCUSED_WRITES) | set(ia.EXCUSED_READS)) - set(BY_KEY)))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§E  the cron entrypoints keep their OWN principal — gating them would be the lockout")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# §CORE-59 is the scar: a sweep allowlist that asked `path.endswith("/run-due")` 401'd three
# secret-gated sweeps and a whole inbound API. The header is dereferenced from its one home.
from app.core.tenant_middleware import _CRON_SECRET_PARAM                   # noqa: E402
ok("E1 the excused cron entrypoints are excused because they carry the RUN SECRET, measured",
   all(BY_KEY.get(k, {}).get("secret_gated") is True for k in ia.EXCUSED_WRITES),
   [k for k in ia.EXCUSED_WRITES if not BY_KEY.get(k, {}).get("secret_gated")])
ok("E2 the header those routes carry is read from its one home, not spelled here",
   ia.SECRET_GATES == (_CRON_SECRET_PARAM,), ia.SECRET_GATES)
# ★ E3 ASKS THE PATH, NOT THE FILE (rewritten 2026-12-04, index §CORE-68). ★
# It used to assert that `_require_import_admin` appears NOWHERE in a cron entrypoint's body, which
# reads the wrong thing: a cron door that ALSO serves an interactive caller must gate that caller,
# and `/data-sources/sweep/run-due` does since the security pass found it reachable with no
# credential at all. What must stay true is narrower and is the NO LOCKOUT half — the gate must not
# sit on the path the SCHEDULER takes, because a user right there stops every tenant's sweep.
#
# The walk that answers it is `route_authority.secret_branch_verdict`, dereferenced, NOT copied:
# `harness_public_allowlist_lock.py` §I reads the same function for the other half of the same fact
# (does the no-secret branch refuse or reach the caller). Two harnesses with their own copy of this
# walk is the §19.18 divergence the house rules forbid.
import inspect as _ins                                                      # noqa: E402
from app.modules.commcalc import router as _rt                              # noqa: E402

_VERDICTS = {}
for _k in ia.EXCUSED_WRITES:
    _row = BY_KEY.get(_k) or {}
    _fname = _row.get("func")
    _src = None
    if _fname:
        try:
            _src = _ins.getsource(getattr(_rt, _fname))
        except Exception:
            _src = None
    _VERDICTS[_k] = (ra.secret_branch_verdict(_src, verifier="verify_notify_secret",
                                               gate_names=ia.AUTHORITY_GATES) if _src else None)

ok("E3 the user gate is never on the SCHEDULER's path (a right there stops every tenant's sweep)",
   all(v is not None and not v["cron_path_gated"] for v in _VERDICTS.values()),
   {k: (v and v["why"]) for k, v in _VERDICTS.items()
    if v is None or v["cron_path_gated"]})

ok("E3b and every cron entrypoint REFUSES, or reaches the caller, when the secret says no",
   all(v is not None and v["ok"] for v in _VERDICTS.values()),
   {k: (v and v["why"]) for k, v in _VERDICTS.items() if v is None or not v["ok"]})

ok("control: E3 really would catch a gate on the scheduler's path",
   ra.secret_branch_verdict(
       "def h(org_id='', authorization='', x_notify_secret=''):\n"
       "    _require_import_admin(authorization, org_id)\n"
       "    cron = verify_notify_secret(x_notify_secret)\n"
       "    if not cron:\n        raise HTTPException(403, 'no')\n    return s()\n",
       verifier="verify_notify_secret", gate_names=ia.AUTHORITY_GATES)["cron_path_gated"] is True)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§F  no gated handler is reached IN-PROCESS without the caller's token  ★ NO LOCKOUT ★")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE TRAP, and it is the gate's own warning (`_require_import_admin` docstring). Calling a FastAPI
# handler from Python does NOT leave `authorization` empty — it binds the `Header(default="")`
# SENTINEL, a truthy object the gate reads as a token it cannot resolve, so a caller that is already
# gated by its own module gets a 401. The house has been bitten by that truthiness before
# (`auth_header.auth_str`). So widening this gate to 47 more routes is only safe while every
# in-process caller either THREADS the operator's token or reaches the ACT instead of the ROUTE.
#
# This is the LOCK on that, not a one-off check: a third caller appearing tomorrow reds the build.
import ast as _ast                                                          # noqa: E402

# THE SCAN READS THE MODULE'S OWN FILES, not one hand-named path (§COMMCALC-107). It used to parse
# `router.py` alone, which was true of the surface on the day it was written and stopped being true
# the first time a board on this surface shipped in a file of its own: its handler asked the gate,
# the scan could not see it, and §F would have gone on reporting a complete answer about an
# incomplete set — the §CORE-53 shape (a verdict on a question nobody asked). Same correction
# `harness_workflow_index` §A4 made for the same reason.
_ROUTER = os.path.join(ia.MODULE_DIR, "router.py")
_RSRC = open(_ROUTER, encoding="utf-8").read()
_RTREE = _ast.parse(_RSRC)
_MODULE_SOURCES = {}
for _fn in sorted(os.listdir(ia.MODULE_DIR)):
    if not _fn.endswith(".py"):
        continue
    try:
        _src = open(os.path.join(ia.MODULE_DIR, _fn), encoding="utf-8").read()
        _MODULE_SOURCES[_fn] = (_src, _ast.parse(_src))
    except Exception as _pe:                      # a file this python cannot parse is NAMED, not skipped
        print(f"  note  {_fn} could not be parsed for the gate scan: {_pe}")
GATED_HANDLERS = {
    n.name
    for _src, _tree in _MODULE_SOURCES.values()
    for n in _ast.walk(_tree)
    if isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef)) and n.name != "_require_import_admin"
    and "_require_import_admin(" in (source_segment(_src, n) or "")
}


def _inprocess_calls(root="app"):
    """Every CALL (never a string, never a definition — this is AST) to a gated handler.

    `threads_token` is whether the call hands the gate a real `authorization`. A positional 4th
    argument would not be read here, which is deliberate: these handlers take keyword-only-shaped
    FastAPI parameters and a positional token would be a different defect worth a red.
    """
    out = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in sorted(files):
            if not f.endswith(".py"):
                continue
            fp = os.path.join(base, f)
            try:
                tree = _ast.parse(open(fp, encoding="utf-8").read())
            except SyntaxError:
                continue
            for n in _ast.walk(tree):
                if not isinstance(n, _ast.Call):
                    continue
                fn = n.func
                name = fn.id if isinstance(fn, _ast.Name) else (
                    fn.attr if isinstance(fn, _ast.Attribute) else None)
                if name not in GATED_HANDLERS:
                    continue
                out.append({"file": fp, "line": n.lineno, "name": name,
                            "threads_token": any(k.arg == "authorization" for k in (n.keywords or []))})
    return out


def _inprocess_calls_of_source(code: str):
    """The SAME derivation over a snippet, so §Z can prove F1 goes red when it should."""
    out = []
    for n in _ast.walk(_ast.parse(code)):
        if isinstance(n, _ast.Call):
            fn = n.func
            name = fn.id if isinstance(fn, _ast.Name) else (
                fn.attr if isinstance(fn, _ast.Attribute) else None)
            if name in GATED_HANDLERS:
                out.append({"name": name,
                            "threads_token": any(k.arg == "authorization" for k in (n.keywords or []))})
    return out


CALLS = _inprocess_calls()
BLIND_CALLS = [c for c in CALLS if not c["threads_token"]]
ok("F1 every in-process call into a gated handler threads the caller's token", not BLIND_CALLS,
   [f"{c['file']}:{c['line']} {c['name']}" for c in BLIND_CALLS])
ok("F2 the walk is NON-VACUOUS: it really finds supply's call into save_data_source",
   any(c["name"] == "save_data_source" and c["file"].endswith("supply/router.py") for c in CALLS),
   [f"{c['file']}:{c['line']} {c['name']}" for c in CALLS])
ok("F3 the handlers asking the import-admin right are EXACTLY the declared set",
   not (GATED_HANDLERS - GATED_BY_IMPORT_ADMIN), sorted(GATED_HANDLERS - GATED_BY_IMPORT_ADMIN))
ok("F3b and not one of them has STOPPED asking (this is the un-wiring check)",
   not (GATED_BY_IMPORT_ADMIN - GATED_HANDLERS), sorted(GATED_BY_IMPORT_ADMIN - GATED_HANDLERS))
ok("F4 supply reaches the live-login ACT, not the ROUTE (the route would 401 its vendor admin)",
   "_live_login_start_body" in open("app/modules/supply/router.py", encoding="utf-8").read()
   and "import live_login_start" not in open("app/modules/supply/router.py", encoding="utf-8").read())
# ASKED OF THE CODE, NEVER OF THE TEXT. The first spelling of this check searched the function's
# SOURCE SEGMENT for the gate's name and went red on the docstring that EXPLAINS which routes ask
# it — the §CORE-57 scar the other way round (a control a comment can satisfy, here a control a
# comment can break). An AST walk for a CALL cannot be written into prose.
_ACT = [n for n in _ast.walk(_RTREE)
        if isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef))
        and n.name == "_live_login_start_body"]
ok("F5 the ACT exists as a plain function, so the route is not what supply imports", len(_ACT) == 1)
ok("F5b the ACT CALLS no user gate, so neither module's gate is doubled on the other's caller",
   _ACT and not [c for c in _ast.walk(_ACT[0]) if isinstance(c, _ast.Call)
                 and getattr(c.func, "id", getattr(c.func, "attr", None)) == "_require_import_admin"])

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§G  the PROOF layer reaches these handlers in-process too, and must say so")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# MEASURED, NOT FORESEEN. §F swept `app/` and found two callers. The first CI run after this change
# then reddened THREE unrelated jobs, because proof harnesses and tests call these handlers directly
# as well — `data_source_pull_diagnostic`, five sweep config reads — and each got the gate's 401,
# which says nothing about what those harnesses measure. That is the same truthy-`Header` trap one
# layer out, and a 401 deep inside an unrelated job is the worst place to learn it.
#
# A file in this set must therefore SAY what it is doing: thread a token, or neutralise
# `_require_import_admin` by name with the reason. The set itself is DECLARED (the §CORE-10
# subject-set rule), so a new in-process caller is a line a person writes here, not a surprise in
# another job's log.
PROOF_CALLERS: set[str] = {
    "harness_any_columns.py",
    "harness_data_sources_dispatch.py",      # §CORE-68, 2026-12-04: the interactive sweep branch
    "harness_connector_registry.py",
    "harness_ssrf_import_gate.py",
    "tests/unit/test_data_source_save_shape.py",
}

_HERE = os.path.dirname(os.path.abspath(__file__))


def _proof_callers():
    """Every harness or test that CALLS a gated handler without threading a token."""
    files = [f for f in sorted(os.listdir(_HERE))
             if f.startswith("harness_") and f.endswith(".py")]
    for base, dirs, fs in os.walk(os.path.join(_HERE, "tests")):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        files += [os.path.relpath(os.path.join(base, f), _HERE)
                  for f in sorted(fs) if f.endswith(".py")]
    out = {}
    for rel in files:
        if rel == os.path.basename(__file__):
            continue
        try:
            text = open(os.path.join(_HERE, rel), encoding="utf-8").read()
            tree = _ast.parse(text)
        except (SyntaxError, OSError, UnicodeDecodeError):
            continue
        for n in _ast.walk(tree):
            if not isinstance(n, _ast.Call):
                continue
            fn = n.func
            nm = fn.id if isinstance(fn, _ast.Name) else (
                fn.attr if isinstance(fn, _ast.Attribute) else None)
            if nm in GATED_HANDLERS and not any(k.arg == "authorization" for k in (n.keywords or [])):
                out.setdefault(rel, set()).add(nm)
    return out


PROOFS = _proof_callers()
ok("G1 the files reaching a gated handler in-process are EXACTLY the declared set",
   not (set(PROOFS) - PROOF_CALLERS), sorted(set(PROOFS) - PROOF_CALLERS))
ok("G2 and a declared one has not quietly stopped calling (then its line is stale)",
   not (PROOF_CALLERS - set(PROOFS)), sorted(PROOF_CALLERS - set(PROOFS)))
ok("G3 every one of them NAMES the gate — it neutralises it on purpose, with the reason",
   all("_require_import_admin" in open(os.path.join(_HERE, f), encoding="utf-8").read()
       for f in sorted(PROOFS)),
   [f for f in sorted(PROOFS)
    if "_require_import_admin" not in open(os.path.join(_HERE, f), encoding="utf-8").read()])
# NON-VACUITY is carried by G1/G2 — an equality against a declared set cannot go vacuous, because an
# empty derivation fails G2 by name. What is left to say is that each declared file really yielded
# the handler names it was declared for, so a file matched for some other reason cannot stand in.
ok("G4 every declared caller yielded at least one named handler (no empty match)",
   all(PROOFS.get(f) for f in PROOF_CALLERS),
   {f: sorted(PROOFS.get(f) or ()) for f in sorted(PROOF_CALLERS)})

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§Z  negative controls — each goes RED when the thing it claims is removed")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
_blind_read = dict(BY_KEY[f"GET /email-sweep/config"])
_blind_read.update({"asks": False, "gates": ()})
ok("Z1 a blind READ on the surface is REPORTED by D2's own derivation",
   len(ra.ungated_reads([_blind_read], ia.EXCUSED_READS)) == 1)
_blind_write = dict(BY_KEY["PUT /email-sweep/config"])
_blind_write.update({"asks": False, "gates": ()})
ok("Z2 a blind WRITE on the surface is REPORTED by D1's own derivation",
   len(ra.ungated_writes([_blind_write], ia.EXCUSED_WRITES)) == 1)
ok("Z3 CONTROL: an excused cron key is NOT reported even while blind",
   len(ra.ungated_writes([{**BY_KEY["POST /email-sweep/run-due"], "asks": False, "is_write": True}],
                         ia.EXCUSED_WRITES)) == 0)
ok("Z4 CONTROL: a route OFF the surface is not swept by this lock",
   not ia.on_surface({"path": "/commcalc/commission-buckets"}))
ok("Z5 CONTROL: the marker test really matches a surface path",
   ia.on_surface({"path": "/email-sweep/config"}))
ok("Z6 CONTROL: F1's own derivation REPORTS a call that does not thread the token",
   len([c for c in _inprocess_calls_of_source(
       "res = save_data_source(payload, org_id=org_id)") if not c["threads_token"]]) == 1)
ok("Z7 CONTROL: F1's derivation does NOT report the same call once the token is threaded",
   len([c for c in _inprocess_calls_of_source(
       "res = save_data_source(payload, org_id=org_id, authorization=authorization)")
       if not c["threads_token"]]) == 0)

print("\n" + "=" * 94)
print(f"  commcalc import channel asks: {len(PASS)} passed, {len(FAIL)} failed")
print("=" * 94)
if FAIL:
    for f in FAIL:
        print("    FAILED: " + f)
    sys.exit(1)
