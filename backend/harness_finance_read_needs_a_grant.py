#!/usr/bin/env python3
"""§CORE-80 — A FINANCE READ ASKS FOR A FINANCE PERMISSION, AND A REPORTING SCOPE IS NOT ONE.

OWNER DIRECTIVE 2026-12-13: *"The access to finance should be limited to the people who are allowed
for the role access. Nobody else can see that. Also, this is only limited to the admin right now for
all companies. If there is anybody else, get them out of it right away."*

TWO MEASURED DEFECTS, read-only across four tenants on 2026-12-13:

  1. 31 of the Account module's 35 endpoints — the P&L, the balance sheet, the cash flow, the
     journal, the chart of accounts, the overview — asked only `require_org`, which checks that an
     org id is a non-empty string and authorizes NOBODY. All 21 royalty / cost-centre endpoints
     asked only the TENANT's module entitlement. 24 active non-admin logins could read the books.

  2. On the four that WERE gated, `grant_allowed` passed any role carrying `perms.scope == 'all'` —
     the REPORTING SPAN, not a permission. 5 active non-admin logins passed every finance gate
     having never been granted one, on keys whose own help text in `rbac.ts` already promised
     "DEFAULT-CLOSED — admin-only until granted".

A SCOPE SAYS WHOSE NUMBERS; A GRANT SAYS WHICH NUMBERS. One standing in for the other is the class,
and this lock fails the build if either half comes back.

★ A LOCK MUST FAIL, NOT RAISE ★ — every subject is imported defensively and §M0 is the subject's own
existence, so a renamed module reports one red line instead of a traceback.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)

from harnesslib import function_sources, py_code_only  # noqa: E402

ok = fail = 0


def check(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"ok   {name}")
    else:
        fail += 1
        print(f"FAIL {name} — {detail}")


def read(*parts):
    try:
        with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
            return fh.read()
    except Exception:
        return ""


# ── §M0 the subject exists ───────────────────────────────────────────────────────────────────────
rg = None
gp = None
try:
    sys.path.insert(0, os.path.join(ROOT, "backend"))
    from app.modules.account import report_gates as rg          # noqa: E402
    from app.modules.commcalc import gp_report as gp            # noqa: E402
except Exception as exc:                                        # pragma: no cover - reported, not raised
    print(f"FAIL M0 the finance gate imports — {exc}")
    fail += 1

AROUTER = read("backend", "app", "modules", "account", "router.py")
ROYALTY = read("backend", "app", "modules", "account", "royalty_router.py")
GATES = read("backend", "app", "modules", "account", "report_gates.py")
CROUTER = read("backend", "app", "modules", "commcalc", "router.py")
RBAC = read("frontend", "src", "lib", "rbac.ts")
LAYOUT = read("frontend", "src", "app", "(platform)", "accounts", "layout.tsx")

# ★ THE SUBJECT IS THE NAME, NOT THE MODULE ★ — on `main` the module imports perfectly well and
# simply has no `FINANCE_STATEMENTS`, so an import-only M0 passes and every later check RAISES.
# A lock must FAIL, not raise.
_subject = (rg is not None and gp is not None
            and getattr(rg, "FINANCE_STATEMENTS", None)
            and callable(getattr(rg, "can_view_finance", None))
            and callable(getattr(rg, "require_finance", None))
            and callable(getattr(rg, "require_finance_dependency", None))
            and callable(getattr(gp, "withhold_net_income", None)))
check("M0 the finance gate and its fold exist", bool(_subject),
      "report_gates / gp_report do not carry the §CORE-80 names")
check("M0b every subject file was read",
      all([AROUTER, ROYALTY, GATES, CROUTER, RBAC, LAYOUT]),
      "a subject file is missing or empty")

if not _subject or not AROUTER:
    print(f"\n{ok} passed, {fail} failed")
    sys.exit(1)

AGATES = py_code_only(GATES)
ACODE = py_code_only(AROUTER)
RCODE = py_code_only(ROYALTY)
CCODE = py_code_only(CROUTER)

# ── §M1–M6 a reporting scope is never a grant (EXECUTED, not read) ──────────────────────────────
check("M1 the module's key exists and is labelled",
      rg.FINANCE_STATEMENTS == "finance_statements"
      and bool(rg.REPORT_LABELS.get(rg.FINANCE_STATEMENTS)),
      "finance_statements is not declared or has no label")

_scope_caller = {"role": "executive", "perms": {"scope": "all"}}
check("M2 scope 'all' grants NO key this module gates",
      all(rg.grant_allowed(_scope_caller, k) is False for k in rg.REPORT_LABELS),
      "a company-wide reporting scope still passes: "
      + ", ".join(k for k in rg.REPORT_LABELS if rg.grant_allowed(_scope_caller, k)))

# ★ MATCH TOKENS, NOT THE WORD ★ — the function's own comment says, in prose, that the scope is
# deliberately not read, and a substring search for "scope" matches the explanation that proves the
# rule is kept. `py_code_only` strips comments and strings; the body is dedented first so it can be
# tokenized on its own.
import textwrap  # noqa: E402

_fold = py_code_only(textwrap.dedent(function_sources(GATES).get("grant_allowed") or "pass"))
check("M3 the fold READS no scope",
      not re.search(r"""\bscope\b""", _fold),
      "grant_allowed still reads a scope — a reporting span must not reach a permission decision")

check("M4 an admin passes (the owner's 'admin only, for all companies')",
      rg.grant_allowed({"role": "admin", "perms": {}}, rg.FINANCE_STATEMENTS) is True
      and rg.grant_allowed({"super_admin": True, "perms": {}}, rg.FINANCE_STATEMENTS) is True,
      "an administrator is refused the books")

check("M5 an explicit grant passes with no scope of any kind",
      rg.grant_allowed({"role": "x", "perms": {"data": {"finance_statements": True}}},
                       rg.FINANCE_STATEMENTS) is True,
      "ticking the key on a role does not open it")

check("M6 the gate degrades CLOSED",
      rg.grant_allowed(None, rg.FINANCE_STATEMENTS) is False
      and rg.grant_allowed({"role": "admin"}, "") is False,
      "an unresolved caller or an empty key is not refused")

check("M6b the module entitlement is not the permission",
      rg.grant_allowed({"role": "x", "perms": {"modules": {"accounts": True}}},
                       rg.FINANCE_STATEMENTS) is False,
      "`modules.accounts` (may the hub open) is being read as (may the books be read)")

# ── §M7–M10 every finance route dereferences the one gate ───────────────────────────────────────
# DERIVED from the file, never a hand-kept list: a route added tomorrow is in scope automatically.
_funcs = function_sources(AROUTER)


def routes_of(src):
    """[(method, path, function name)] for every @router.<verb>("<path>") in a module source."""
    out, lines = [], src.split("\n")
    for i, line in enumerate(lines):
        m = re.match(r'\s*@router\.(get|post|put|delete|patch)\("([^"]+)"', line)
        if not m:
            continue
        j = i + 1
        while j < len(lines) and not re.match(r"\s*(async )?def ", lines[j]):
            j += 1
        if j < len(lines):
            name = re.sub(r"\s*(async )?def ([A-Za-z_0-9]+).*", r"\2", lines[j])
            out.append((m.group(1).upper(), m.group(2), name))
    return out


# ★ THE DECLARED SUBJECT SETS (§CORE-10) ★ — every route of the two finance routers, as
# "<METHOD> <path>". §M7/§M14 derive the same sets from the routers and compare BOTH WAYS, because a
# bare `len(routes) >= N` tolerates a subject LEAVING the scan: a route whose decorator the walk
# stopped matching would take its own coverage assertion with it and this file would still read
# green. A route that leaves now NAMES ITSELF; a route that arrives has to be declared here by a
# person, who at that moment has to decide whether it is a finance read.
DECLARED_ACCOUNT_ROUTES = {
    "GET /analysis", "GET /balance-sheet/{period}", "GET /cash-flow/{period}", "GET /companies",
    "GET /config", "GET /credit-memos/{period}", "GET /device-payable", "GET /device-purchases",
    "GET /health", "GET /inventory-recon", "GET /inventory-values", "GET /journal/{period}",
    "GET /labour-breakdown",
    "GET /liabilities-due", "GET /overview/{period}", "GET /overview/{period}/narrative",
    "GET /pl-range", "GET /pl-sales-map", "GET /pl/{period}", "GET /projection",
    "GET /recon/{period}", "GET /residual-per-sub", "GET /statement/{period}", "GET /stores",
    "GET /valuation", "PATCH /companies/{company_id}", "POST /companies", "POST /companies/assign",
    "POST /compute/{period}", "POST /credit-memos/sweep", "POST /recon/{period}/sync-flags",
    "POST /run-due", "PUT /config", "PUT /inventory-values", "PUT /journal/{period}",
    "PUT /pl-sales-map",
}
DECLARED_ROYALTY_ROUTES = {
    "DELETE /centers/{center_type}/{code}", "DELETE /royalty/report/{report_id}", "GET /centers",
    "GET /centers/cost-view/{period}", "GET /centers/pl/{period}", "GET /royalty/config",
    "GET /royalty/coverage", "GET /royalty/recon/{period}", "GET /royalty/report/{report_id}",
    "GET /royalty/reports", "GET /royalty/summary", "POST /royalty/batch/import",
    "POST /royalty/batch/preview", "POST /royalty/import", "POST /royalty/manual",
    "POST /royalty/parse", "PUT /centers", "PUT /centers/line-tag", "PUT /centers/store-map",
    "PUT /royalty/config", "PUT /royalty/lines",
}


def both_ways(declared, derived):
    """The §CORE-10 comparison: what left the scan, and what arrived undeclared."""
    left, arrived = sorted(declared - derived), sorted(derived - declared)
    return (not left and not arrived,
            (("no longer derived: " + ", ".join(left) + " ") if left else "")
            + (("undeclared: " + ", ".join(arrived)) if arrived else ""))


# THE TWO EXCUSED ROUTES, each with its reason written down. Neither serves a figure to a person.
EXCUSED = {
    # A cron entrypoint authenticated by the notify secret, not by a role — a scheduler holds no
    # role to grant (§CORE-59: a cron entrypoint is not a name, and it is not a reader either).
    "run_due": "cron entrypoint, gated on the notify secret",
    # The platform's liveness probe. It returns no tenant data at all and is declared public.
    "health": "liveness probe, returns no tenant data",
}

_aroutes = routes_of(AROUTER)
_a_ok, _a_why = both_ways(DECLARED_ACCOUNT_ROUTES, {f"{m} {p}" for m, p, _f in _aroutes})
check("M7 the Account module's routes are EXACTLY the declared set", _a_ok, _a_why)

_ungated = [(mth, path, fn) for mth, path, fn in _aroutes
            if fn not in EXCUSED
            and "require_finance_access(" not in (_funcs.get(fn) or "")]
check("M8 EVERY Account route asks the one gate", not _ungated,
      "ungated: " + ", ".join(f"{m} {p} ({f})" for m, p, f in _ungated))

# ★ A PARAMETER LIST IS READ BY BALANCING ITS PARENTHESES, NOT BY `[^)]*` ★ (§STOREOPS-21.7).
# Every FastAPI marker — `Header(default="")`, `Query(default=[])`, `Depends(...)` — closes a paren
# INSIDE the signature, so the old needle stopped at the first one and could not see a parameter
# declared after it. It passed only because `authorization` happened to come first everywhere; the
# day a route declared a `Query(...)` ahead of it, the lock reported a gated route as taking no
# header at all. A security control that cannot read the thing it checks has to be fixed, never
# worked around by reordering the code it checks.
def _param_list(src, fn):
    """The text between the parentheses of `def fn(...)`, parens balanced. '' if absent."""
    m = re.search(r"def\s+%s\s*\(" % re.escape(fn), src)
    if not m:
        return ""
    i, depth = m.end(), 1
    while i < len(src) and depth:
        if src[i] == "(":
            depth += 1
        elif src[i] == ")":
            depth -= 1
        i += 1
    return src[m.end():i - 1]


_noauth = [fn for _m, _p, fn in _aroutes
           if fn not in EXCUSED and "authorization" not in _param_list(AROUTER, fn)]
check("M9 every gated route takes the Authorization header", not _noauth,
      "no header parameter, so the gate can never see a caller: " + ", ".join(_noauth))

check("M10 the excused routes are still the two written down",
      set(EXCUSED) == {fn for _m, _p, fn in _aroutes if fn in EXCUSED},
      "an excused name no longer names a route in this file — the excuse has gone stale")

check("M11 the gate has ONE home in this module",
      ACODE.count("def require_finance_access") == 1
      and "def require_report_grant" not in ACODE
      and len(re.findall(r"require_report_grant\s*\(", ACODE)) == 1,
      "a second copy of the decision exists outside require_finance_access")

check("M12 the one home dereferences report_gates, and does not re-implement it",
      re.search(r"report_gates\s*\.\s*require_report_grant\s*\(",
                _funcs.get("require_finance_access") or ""),
      "require_finance_access does not call the shared gate")

check("M13 the old org-shape check cannot authorize anything",
      "def require_org" not in ACODE,
      "require_org is still defined as its own function — it authorizes nobody and must not look "
      "like a gate")

# ── §M14–M15 the royalty / cost-centre router ───────────────────────────────────────────────────
_rroutes = routes_of(ROYALTY)
_r_ok, _r_why = both_ways(DECLARED_ROYALTY_ROUTES, {f"{m} {p}" for m, p, _f in _rroutes})
check("M14 the royalty router's routes are EXACTLY the declared set", _r_ok, _r_why)
check("M15 the royalty router declares the gate on the ROUTER",
      re.search(r"dependencies\s*=\s*\[[^\]]*report_gates\s*\.\s*require_finance_dependency\s*\(",
                RCODE, re.S),
      "a route added to this router would not inherit the gate")

# ── §M16–M19 the books' figure quoted on a commission screen ────────────────────────────────────
_cfuncs = function_sources(CROUTER)

# ANCHORED ON EACH HANDLER'S OWN BODY, not on the module. The §58.10 lesson, paid for once already:
# a source-text lock anchored on a NAME can match the declaration and pass while un-wired — the
# `filter_keys` stamping landed in the wrong function and the module-level check never saw it.
check("M16 the Gross Profit handler itself asks the gate",
      re.search(r"can_view_finance\s*\(", _cfuncs.get("get_gp_report") or ""),
      "get_gp_report does not ask whether this caller may see the books' net income")
check("M17 the Gross Profit handler withholds through the one fold",
      re.search(r"withhold_net_income\s*\(", _cfuncs.get("get_gp_report") or ""),
      "get_gp_report does not dereference withhold_net_income")
check("M18 the commission dashboard's P&L panel asks the gate",
      re.search(r"can_view_finance\s*\(", _cfuncs.get("exec_overview") or ""),
      "exec_overview serves revenue, gross profit and net income without asking")
check("M18b the dashboard says the figure is withheld, never that it is absent",
      "pl_withheld" in (_cfuncs.get("exec_overview") or ""),
      "an ungranted caller gets an empty panel, which reads as 'no books'")

_basis, _rows = gp.net_income_basis(
    -10757.30, {"consolidated": {"net_income": -28442.30, "computed_at": "x"},
                "by_store": {"A": {"net_income": 1.0}}}, ["A"], finance_permitted=False)
check("M19 a withheld figure publishes NO figure",
      _basis["pl_basis"] is None and _basis["difference"] is None and _rows == {}
      and _basis["stores_quoted"] == 0 and _basis["withheld"] is True,
      f"a books figure survived withholding: {_basis}")
check("M19b a withheld figure is not a zero, and names the permission",
      "finance_statements" in _basis["note"] and "0.00" not in _basis["note"],
      "the sentence does not name the permission, or prints a zero for a figure that exists")

_wh = gp.withhold_net_income(
    {"totals": {"net_profit": -1.0, "net_income_pl_basis": -2.0,
                "net_income_basis": {"gp_basis": -1.0, "pl_basis": -2.0}},
     "store_rows": [{"store": "A", "net_profit": 3.0, "net_income_pl_basis": 4.0}]})
check("M19c the fold strips the company figure AND every store's",
      _wh["totals"]["net_income_pl_basis"] is None
      and _wh["totals"]["net_income_basis"]["pl_basis"] is None
      and _wh["store_rows"][0]["net_income_pl_basis"] is None,
      f"a figure survived the fold: {_wh}")
check("M19d the fold leaves the report's own figures alone",
      _wh["totals"]["net_profit"] == -1.0 and _wh["store_rows"][0]["net_profit"] == 3.0,
      "withholding the quoted figure also took the report's own columns")

# ── §M20–M24 the front-end mirror ───────────────────────────────────────────────────────────────
RCODE_JS = RBAC   # the declaration is read from the RAW file: the keys are string literals, which
                  # js_code_only strips, and the point of the check is the literals themselves.
# ★ RE-EXPRESSED, NOT LOOSENED (index §CORE-83) ★ M20 asserted the mirror held EXACTLY the finance
# keys. That was wrong in SHAPE, not merely out of date: it made the mirror a finance-only list, so
# the day another module closed its own keys the same way — which is what the owner asked for on
# 2026-12-14 — this lock went red for the tightening rather than for a drift. The mirror is now
# DERIVED from the whole DATA_GRANTS registry (everything minus the short declared-open list), so the
# stable claim is the one that matters to finance: none of its four keys may be declared open, and the
# layout must gate on the finance set alone. Checked both ways, never as a size.
_open = re.search(r"SCOPE_OPENS_THESE_GRANTS\s*:\s*string\[\]\s*=\s*\[(.*?)\]", RCODE_JS, re.S)
_open_keys = set(re.findall(r"'([a-z_0-9]+)'", _open.group(1))) if _open else None
_fin = re.search(r"FINANCE_GRANTS\s*:\s*string\[\]\s*=\s*\[(.*?)\]", RCODE_JS, re.S)
_fin_keys = set(re.findall(r"'([a-z_0-9]+)'", _fin.group(1))) if _fin else set()
check("M20 the mirror derives the closed set from the registry, not a hand-kept list",
      bool(re.search(r"SCOPE_IS_NEVER_A_GRANT\s*:\s*string\[\]\s*=\s*\n?\s*DATA_GRANTS", RCODE_JS)),
      "SCOPE_IS_NEVER_A_GRANT is hand-listed again — a key added later would default OPEN")
check("M20b not one finance key is declared open to a company-wide scope",
      _open_keys is not None and not (_open_keys & set(rg.REPORT_LABELS)),
      f"declared-open {sorted(_open_keys or [])} overlaps finance {sorted(rg.REPORT_LABELS)}")
# ★ COMPARED AGAINST THE PAGE KEYS, NOT EVERY KEY THIS MODULE GATES ★ (§STOREOPS-20). A key that
# gates a FIGURE INSIDE an already-open page (`salary_drilldown`) must not be in the set the
# `/accounts` layout opens on — a reader granted only the salary drill-down would otherwise be handed
# the whole books. Both sets are DERIVED on their own side; checked both ways, never as a size.
check("M20c the finance set the layout gates on IS the backend's PAGE key set",
      _fin_keys == set(rg.FINANCE_PAGE_GRANTS),
      f"frontend {sorted(_fin_keys)} vs backend {sorted(rg.FINANCE_PAGE_GRANTS)} — a key tightened "
      "on one side only is a key the screen and the server disagree about")
check("M20d a figure grant opens no page, and every page key is gated",
      set(rg.FIGURE_GRANTS).isdisjoint(set(rg.FINANCE_PAGE_GRANTS))
      and set(rg.FIGURE_GRANTS) | set(rg.FINANCE_PAGE_GRANTS) == set(rg.REPORT_LABELS),
      f"figure {sorted(rg.FIGURE_GRANTS)} vs page {sorted(rg.FINANCE_PAGE_GRANTS)} do not partition "
      f"{sorted(rg.REPORT_LABELS)}")
check("M20e every figure grant is TICKABLE in the Roles screen",
      all(re.search(r"\{\s*key:\s*'%s'" % k, RCODE_JS) for k in rg.FIGURE_GRANTS),
      "a key closed with no way to grant it locks everyone out for good (§CORE-48)")

check("M21 hasDataGrant consults the mirror before passing a scope",
      re.search(r"SCOPE_IS_NEVER_A_GRANT\s*\.\s*includes\s*\(\s*key\s*\)[^\n]*scope", RCODE_JS)
      or re.search(r"!\s*SCOPE_IS_NEVER_A_GRANT\s*\.\s*includes\s*\(\s*key\s*\)\s*&&",
                   RCODE_JS),
      "the scope pass is not guarded by the mirror")

check("M22 the key is registered so an admin can tick it",
      re.search(r"\{\s*key:\s*'finance_statements'", RCODE_JS),
      "finance_statements is not in DATA_GRANTS, so the Roles screen cannot grant it")

check("M23 the Accounts group gates in ONE place",
      re.search(r"hasAnyDataGrant\s*\(", LAYOUT) and "RestrictedReport" in LAYOUT,
      "the accounts layout does not ask the gate")

check("M24 the layout gates on the whole FINANCE key set, not one key and not every closed key",
      "FINANCE_GRANTS" in LAYOUT and "SCOPE_IS_NEVER_A_GRANT" not in LAYOUT,
      "a role granted only one finance report would be locked out of its own page — and gating on "
      "every closed key would let a `customer_360` grantee open the books")

# ── §M25 negative controls — this lock can go red ───────────────────────────────────────────────
class _Flipped:
    """`grant_allowed` with the defect put back, to prove M2 is not vacuous."""

    @staticmethod
    def grant_allowed(caller, key):
        perms = (caller or {}).get("perms") or {}
        return perms.get("scope") == "all"


check("M25 the scope check would go red against the defect",
      _Flipped.grant_allowed(_scope_caller, rg.FINANCE_STATEMENTS) is True,
      "the negative control does not reproduce the defect, so M2 proves nothing")

check("M25b the coverage check would go red against an ungated route",
      "require_finance_access(" not in "def get_pl(period):\n    return {}",
      "the coverage check cannot tell a gated route from an ungated one")

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
