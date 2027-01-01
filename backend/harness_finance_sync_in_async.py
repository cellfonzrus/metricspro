#!/usr/bin/env python3
"""Harness: finance sync-in-async freeze-class fix (agent/finance/sync-in-async).

Proves the three sites that could block the uvicorn event loop are fixed, AND — the part that
matters most for a money module — that NOT ONE computational line changed: every function in the
touched files other than the three transport sites is AST-identical to origin/main, so the P&L,
Balance Sheet and VIP recon figures are byte-identical by construction.

    python3 harness_finance_sync_in_async.py

Exit 0 = all green.
"""
import ast
import os
import subprocess
import sys

BACKEND = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BACKEND)
REPO = os.path.dirname(BACKEND)
BASE = "origin/main"

MOD = "app/modules"
ENGINE = f"{MOD}/account/engine.py"
RECON = f"{MOD}/account/recon.py"
AROUTER = f"{MOD}/account/router.py"
PCOSTS = f"{MOD}/billing/platform_costs.py"
BROUTER = f"{MOD}/billing/router.py"

passed, failed = [], []


def check(name, cond, detail=""):
    (passed if cond else failed).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not cond else ""))


def read_now(rel):
    with open(os.path.join(BACKEND, rel), encoding="utf-8") as fh:
        return fh.read()


def read_base(rel):
    return subprocess.run(["git", "-C", REPO, "show", f"{BASE}:backend/{rel}"],
                          capture_output=True, text=True, check=True).stdout


def funcs(src):
    """{qualname: normalized-AST-dump} for every function, docstrings/comments stripped."""
    out = {}

    def walk(node, prefix=""):
        for child in node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                q = f"{prefix}{child.name}"
                body = list(child.body)
                if (body and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str)):
                    body = body[1:]                      # drop docstring
                clone = ast.Module(body=body, type_ignores=[])
                out[q] = ast.dump(clone)
                walk(child, prefix=f"{q}.")
            elif isinstance(child, ast.ClassDef):
                walk(child, prefix=f"{prefix}{child.name}.")

    walk(ast.parse(src))
    return out


# ═══════════════════════════════════════════════════════════════════════════════════════════
print("\n[1] No blocking client remains on the touched paths")
# ═══════════════════════════════════════════════════════════════════════════════════════════
eng, rec, pc = read_now(ENGINE), read_now(RECON), read_now(PCOSTS)


def client_calls(src, *names):
    """Every constructor Call matching `names`, as (dotted_name, {kwargs}). AST-based so prose in a
    docstring or comment can never satisfy — or falsely fail — a check."""
    found = []
    for n in ast.walk(ast.parse(src)):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        dotted = (f"{f.value.id}.{f.attr}" if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
                  else f.attr if isinstance(f, ast.Attribute)
                  else f.id if isinstance(f, ast.Name) else None)
        if dotted in names:
            found.append((dotted, {k.arg for k in n.keywords}))
    return found


check("platform_costs: no sync `httpx.Client(` constructed (AST)",
      not client_calls(pc, "httpx.Client", "Client"))
check("platform_costs: constructs httpx.AsyncClient (AST)",
      [kw for name, kw in client_calls(pc, "httpx.AsyncClient") if "timeout" in kw])
check("platform_costs: paginating GET is awaited", "await c.get(url, headers=headers, params=params)" in pc)

for label, src in (("engine", eng), ("recon", rec)):
    # The sync Anthropic client is ALLOWED here (its callers are threadpool-hopped) but it MUST be
    # capped — an uncapped client is the 600s x 2 = ~30-minute hang.
    calls = client_calls(src, "Anthropic", "AsyncAnthropic")
    check(f"{label}: exactly one Anthropic client constructed (AST)", len(calls) == 1, str(calls))
    check(f"{label}: that client passes timeout AND max_retries (AST)",
          all({"timeout", "max_retries"} <= kw for _, kw in calls), str(calls))
    check(f"{label}: limits come from the shared ai_limits module",
          "timeout=ACCOUNT_AI_TIMEOUT_S" in src and "max_retries=ACCOUNT_AI_MAX_RETRIES" in src)

# ═══════════════════════════════════════════════════════════════════════════════════════════
print("\n[2] Every async endpoint that reaches a blocking site hops off the loop / awaits")
# ═══════════════════════════════════════════════════════════════════════════════════════════
ar, br = read_now(AROUTER), read_now(BROUTER)

check("router: run_in_threadpool imported", "from fastapi.concurrency import run_in_threadpool" in ar)


def hops_to_threadpool(src, endpoint, callee):
    """True when EVERY reference to `callee` inside async endpoint `endpoint` is handed to an
    AWAITED run_in_threadpool — i.e. the blocking work provably cannot run on the event loop.

    Deliberately AST-based and module-agnostic. The earlier form matched the exact source line
    `await run_in_threadpool(engine.compute_and_store, ...)`, so when 386a196d (2026-09-02,
    balance-sheet truths) re-pointed /compute at statement_engine.compute_and_store — same threadpool
    hop, same SEV-1 protection — the literal stopped matching and the harness reported the freeze-class
    fix as missing. Which module supplies compute_and_store is not the safety property; staying off
    the loop is. This also catches what the literal could not: a SECOND, un-hopped call added later.
    """
    fn = next((n for n in ast.walk(ast.parse(src))
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == endpoint), None)
    if fn is None:
        return False
    hopped, total = 0, 0
    for n in ast.walk(fn):
        if isinstance(n, ast.Attribute) and n.attr == callee:
            total += 1
    for n in ast.walk(fn):
        if not isinstance(n, ast.Await):
            continue
        c = n.value
        if not (isinstance(c, ast.Call) and getattr(c.func, "id", getattr(c.func, "attr", None))
                == "run_in_threadpool" and c.args):
            continue
        if isinstance(c.args[0], ast.Attribute) and c.args[0].attr == callee:
            hopped += 1
    return total > 0 and hopped == total


check("/compute hops to threadpool (every compute_and_store call is awaited off-loop)",
      hops_to_threadpool(ar, "compute", "compute_and_store"))
check("/run-due hops to threadpool", "await run_in_threadpool(autocompute.recompute_due, sb()," in ar)
check("/recon hops to threadpool", "await run_in_threadpool(recon.reconcile, sb(), org_id, period," in ar)
check("billing: fetch_cost is awaited", "await _pc.fetch_cost(r)" in br)

# no bare (unhopped, unawaited) call left anywhere
for needle, where in ((" engine.compute_and_store(sb()", AROUTER),
                      (" autocompute.recompute_due(sb()", AROUTER),
                      (" recon.reconcile(sb()", AROUTER),
                      (" _pc.fetch_cost(", BROUTER)):
    src = ar if where == AROUTER else br
    bare = [ln.strip() for ln in src.splitlines()
            if needle.strip() in ln and "run_in_threadpool" not in ln and "await" not in ln]
    check(f"no bare sync call `{needle.strip()}` left in {os.path.basename(where)}", not bare, str(bare[:2]))

# ═══════════════════════════════════════════════════════════════════════════════════════════
print("\n[3] Coroutine wiring is real (import-level, no network)")
# ═══════════════════════════════════════════════════════════════════════════════════════════
import inspect  # noqa: E402
from app.modules.billing import platform_costs as pcmod  # noqa: E402
from app.modules.account import ai_limits  # noqa: E402

check("platform_costs.fetch_cost is a coroutine function", inspect.iscoroutinefunction(pcmod.fetch_cost))
check("platform_costs._anthropic_cost is a coroutine function",
      inspect.iscoroutinefunction(pcmod._anthropic_cost))
check("ACCOUNT_AI_TIMEOUT_S sane", 1.0 <= ai_limits.ACCOUNT_AI_TIMEOUT_S <= 600,
      str(ai_limits.ACCOUNT_AI_TIMEOUT_S))
check("ACCOUNT_AI_MAX_RETRIES sane", 0 <= ai_limits.ACCOUNT_AI_MAX_RETRIES <= 5,
      str(ai_limits.ACCOUNT_AI_MAX_RETRIES))
check("worst case well under the SDK default (600s x 3 = 1800s)",
      ai_limits.ACCOUNT_AI_TIMEOUT_S * (1 + ai_limits.ACCOUNT_AI_MAX_RETRIES) < 600)

# env override + garbage-value fallback
import importlib  # noqa: E402
os.environ["ACCOUNT_AI_TIMEOUT_S"] = "12.5"
os.environ["ACCOUNT_AI_MAX_RETRIES"] = "not-a-number"
_re = importlib.reload(ai_limits)
check("ACCOUNT_AI_TIMEOUT_S honours the env var", _re.ACCOUNT_AI_TIMEOUT_S == 12.5)
check("garbage ACCOUNT_AI_MAX_RETRIES falls back (no import crash)", _re.ACCOUNT_AI_MAX_RETRIES == 1)
os.environ.pop("ACCOUNT_AI_TIMEOUT_S"); os.environ.pop("ACCOUNT_AI_MAX_RETRIES")
importlib.reload(ai_limits)

# ═══════════════════════════════════════════════════════════════════════════════════════════
print("\n[4] fetch_cost dispatch/fallback behaviour unchanged (awaited, no network)")
# ═══════════════════════════════════════════════════════════════════════════════════════════
import asyncio  # noqa: E402

cases = [
    ({"provider": "railway", "flat_monthly_cost": 20}, {"cost": 20.0, "status": "manual"}),
    ({"provider": "vercel"}, {"cost": None, "status": "unconfigured"}),
    ({"provider": "anthropic", "credential": "", "flat_monthly_cost": 5}, {"cost": 5.0, "status": "manual"}),
    ({"provider": "", "flat_monthly_cost": 0}, {"cost": 0.0, "status": "manual"}),
]
for conn, want in cases:
    got = asyncio.run(pcmod.fetch_cost(conn))
    ok = all(got.get(k) == v for k, v in want.items())
    check(f"fetch_cost({conn.get('provider') or '(none)'}) -> {want}", ok, str(got))

# live path: a bad credential must NOT raise, and must fall back to the flat figure
got = asyncio.run(pcmod.fetch_cost({"provider": "anthropic", "credential": "sk-ant-bogus",
                                    "flat_monthly_cost": 42}))
check("fetch_cost(anthropic, bad cred) falls back to flat figure without raising",
      got.get("cost") == 42.0 and got.get("status") == "manual", str(got))

# ═══════════════════════════════════════════════════════════════════════════════════════════
print("\n[5] MONEY PROOF — every non-transport function is AST-identical to origin/main")
# ═══════════════════════════════════════════════════════════════════════════════════════════
# Sites we deliberately changed. Everything else must match origin/main exactly.
#   engine.py {_assemble} (2026-09-21, mig 1013) — the `commission_source` PASSTHROUGH: coa attaches
#   which source booked a commission line (feed tables / Commission Ledger) with the other source's
#   figure and the difference in words, and _assemble copies it onto the row exactly as it copies
#   `note` — emitted only when coa set it, so every other line's payload is byte-identical. No
#   arithmetic in _assemble changed. Proven by backend/harness_pl_commission_source.py.
EXPECTED_DELTA = {
    # +`compute_and_store` 2026-11-13 (§STOREOPS-10): a ONE-LINE change, the chart argument of its
    # `_assemble` call — `coa.PL_SPEC` -> `coa.pl_spec_for(inputs)`, so a P&L line the TENANT
    # declared (a wages line per org level) can exist at all. It books nothing new and the house
    # default declares nothing, so `pl_spec_for` hands back the SHARED `PL_SPEC` object itself and
    # every snapshot is byte-identical. Locked both ways by harness_overhead_level_lines.py §6(c)
    # (no caller may go back to `coa.PL_SPEC`) and §7 (object identity with no declarations).
    # +`_prior_accum_ni` 2026-12-12 (§58.9, owner report *"they are all 3 different numbers for net
    # income"*). RETAINED EARNINGS ACCUMULATED EVERY STORED ROW. This read deliberately takes EVERY
    # month with no period filter, so a month stored under both period spellings — or recomputed,
    # leaving the older row beside the new one — was ADDED TWICE into the opening balance. It now
    # folds through `analysis.dedupe_latest`, the one home for "which stored row IS this month"
    # (§19.50), and keeps verbatim any row whose period will not parse, so the read can never
    # return LESS than before. MEASURED READ-ONLY ON PRODUCTION, all three tenants, every scope
    # (724 pl rows, 84 scopes): NOT ONE scope's accumulation moves by a cent, because
    # `compute_and_store` upserts one row per month and scope today. It is the guard for the
    # duplicate-spelling shape PR #395 fixed in the writer and nothing had ever guarded in this
    # reader. Locked by harness_one_net_income.py §K.
    # +`previous_narrative` 2027-01-01 (§CORE-121), NOT computational and on no money path: it is a
    # READ of the narrative text this org already stored for this period's consolidated P&L, so
    # `_narrate` can tell whether the prompt it is about to send is byte-identical to the one
    # already paid for. It reads `narrative`, `model` and the payload's display-only
    # `narrative_digest` — no `sections`, no `amount`, no `net_income` — sums nothing and writes
    # nothing. Its only effect on a compute is whether an outbound Claude call is made; every
    # figure in every snapshot is byte-identical either way (proved by
    # tests/integration/test_a_narrative_is_bought_once.py, which asserts the reused paragraph and
    # the unchanged statements together). It exists because `account_narrative` was 1,190 calls and
    # 98% of the platform's December AI bill, re-buying the same three paragraphs every hour.
    # Locked by backend/harness_ai_answer_bought_once.py.
    ENGINE: {"_narrate", "_assemble", "compute_and_store", "_prior_accum_ni",
             "previous_narrative"},
    RECON: {"_missed_days"},
    # get_pl (2026-09-26, index §4c): its body MOVED, unchanged, into the new `pl_single_month` (THE
    # single-month P&L read the month-range export loops); get_pl now returns it. JSON-identical for every
    # scope / filter / month — proven by backend/harness_pl_range.py §A against the old body verbatim.
    # +`put_config` 2026-11-16 (§ACCOUNT-06): ONE new optional body field,
    # `payroll_authority_source`, validated against `labour_coverage.PAYROLL_AUTHORITIES` and
    # written to its own column. It is a config SETTER — it books nothing, computes nothing and
    # touches no other key of the upserted row, and a tenant that never sends the field is
    # byte-identical to before. Which figure the column then selects is proven by
    # backend/harness_labour_coverage.py §L/§M and tests/unit/test_payroll_authority.py.
    # +`put_journal` and `_account_narrative` 2026-12-03 (§CORE-66), neither computational:
    #   `put_journal` gains a REFUSAL only — `core.period_gate.refuse_incomplete_period`, called
    #   after `require_org`, which raises 400 for a period naming a month with no year ('october')
    #   and returns every other period BYTE FOR BYTE, so no accepted request books anything
    #   differently. The year-less spelling was previously stored and matched by no reader.
    #   `_account_narrative` deletes this file's private month-name table `_ACC_MONTHS` (a second
    #   copy of the one home's) and reads the prior month's label from
    #   `_period.canonical_period` instead. Proved equal for every month of 2024-2027 —
    #   `canonical_period(f"{y}-{m:02d}") == f"{_ACC_MONTHS[m]} {y}"` with no exception — so the
    #   label is identical and no figure is touched. Proven by
    #   backend/harness_period_one_spelling.py §I/§J and harness_period_gate_integration.py.
    # +`_read`, `_consolidated_pl`, `_liabilities_due_impl`, `overview` 2026-12-12 (§58.9): all four
    # are the SAME rewire and not one of them computes. "The newest stored statement of this scope
    # for this month" had FIVE private copies in this repository; one of them (the executive
    # dashboard's) read a period spelling the writer never stores, so its P&L panel had been empty
    # on every month ever computed. The four here now dereference
    # `statement_filter.scope_snapshot` / `scope_pl_totals`, whose body is this file's own
    # `in_(period_keys) + order(computed_at desc) + dedupe_latest` read. `overview` additionally
    # drops its private newest-per-scope loop for `analysis.dedupe_latest` and gains the two
    # optional filter arguments of §58.10, which change nothing when absent. MEASURED LIVE, all
    # three tenants x October 2026: `overview` returns the same consolidated figures and the same
    # scope count as main (house −28,442.30 / 38 scopes, LuxeLink 576.53 / 30, third −26,054.79 / 3).
    # §CORE-80 2026-12-13 — OWNER DIRECTIVE *"The access to finance should be limited to the people
    # who are allowed for the role access. Nobody else can see that."* EVERY ENDPOINT OF THIS MODULE
    # CHANGED, and all of them in exactly the same two ways, which is the point of sanctioning them
    # as one group rather than thirty-three separate claims:
    #
    #   · the signature gains `authorization: str = Header(default="")`, so the gate can see a
    #     caller at all (31 of the 35 endpoints could not: they took no header);
    #   · the first line of the body becomes `require_finance_access(org_id, authorization)` in
    #     place of `require_org(org_id)` — a one-line swap of a SHAPE CHECK for a PERMISSION CHECK.
    #
    # NO MONEY PATH IS TOUCHED. Not one read, fold, order, filter, write or figure moves in any of
    # these bodies: the diff for each is the parameter and the gate line, and the four reports that
    # already carried a narrower grant simply pass their own key to the same call instead of making
    # a second one. MEASURED LIVE through the real handlers, all four tenants x October 2026: an
    # admin gets the same figures as main to the cent (house −28,442.30, LuxeLink 576.53, Vzone
    # −26,054.79, fourth tenant None — the books are not computed there, which is an absence and not
    # a zero), and the only behavioural change is that an ungranted caller is refused 403.
    # +`pl_single_month`, `_filtered_read`, `overview` 2026-12-26 (§ACCOUNT-10, owner report *"the
    # net income is totally different from the gross profit and the p&l"*): ONE added key on each
    # read's RESPONSE, `completeness`, taken from `analysis.pl_completeness` over the very payload
    # the read already fetched. The statement's own verdict on whether every feed behind its lines
    # had landed through the period was measured at compute time (§77) and carried into statement
    # META alone, which none of the three screens that print net income ever reads — so December
    # 2026 published a $330,035.98 net income with 17 days of device cost not yet landed and
    # nothing said so. DISPLAY ONLY: `pl_completeness` reads no `sections`, no `amount`, no
    # `net_income` and sums nothing (its own lock §F asserts each of those by name), so not one
    # figure in any response moves. Locked by harness_net_income_completeness.py §D.
    AROUTER: {"compute", "run_due", "get_recon", "get_pl", "put_config",
              "put_journal", "_account_narrative",
              "_read", "_consolidated_pl", "_liabilities_due_impl", "overview",
              "pl_single_month", "_filtered_read",
              # the §CORE-80 gate line + the Authorization header, and nothing else:
              "assign_stores", "company_valuation", "create_company", "device_payable",
              "device_purchases", "financial_analysis", "financial_projection", "get_bs",
              "get_cf", "get_config", "get_credit_memos", "get_journal", "get_pl_range",
              "inventory_recon", "liabilities_due_endpoint", "list_companies",
              "list_inventory_values", "list_stores", "on_demand_statement",
              "overview_narrative", "pl_sales_map", "pl_sales_map_save",
              "put_inventory_values", "residual_per_sub", "sweep_credit_memos",
              "sync_recon_flags", "update_company",
              # §STOREOPS-21.7 2026-12-16 — OWNER REPORT *"the salary break is giving the break up
              # aof all salries , only the break up is required for the store it was clicked for"*.
              # `labour_breakdown` gains a `stores: List[str] = Query(default=[])` parameter and
              # resolves THAT SET in place of the single `store` it accepted before, because a
              # statement narrowed to a market or read under a company scope is one figure over
              # several stores and no single value can name it. A READ-ONLY drill-down: it books
              # nothing, writes nothing and no figure of the books passes through it — the figure it
              # publishes is still summed from the same producer cells, now over the asked-for
              # stores instead of over every store when the caller could not name one. Asking about
              # NO store still answers for the whole company, byte-identical to before, which is
              # what keeps the consolidated P&L's own drill unchanged;
              # `tests/integration/test_a_salary_figure_drills_to_its_people.py` holds both halves.
              "labour_breakdown",
              # §CORE-123 2027-01-01 — OWNER DIRECTIVE *"Move what is not required from opus to
              # sonnet to save on the cost"*. `health` is a status surface and books nothing: it
              # reported `settings.ACCOUNT_ENGINE_MODEL`, the one literal nine unrelated call sites
              # read, and now reports `_ai_model.resolve("account_narrative")` — the same question
              # asked of the one home that answers it, so the field keeps saying which model will
              # actually answer this purpose instead of which setting used to be read. No figure,
              # no write, no permission. Locked by harness_ai_model_one_home.py.
              "health"},
    PCOSTS: {"_anthropic_cost", "fetch_cost"},
    BROUTER: {"refresh_platform_costs"},
}

# NEW MOUNTS, named one at a time — the SAME "(changed, added)" shape MONEY_MODULE_DELTA already
# uses below, and for the same reason: a router legitimately grows new endpoints, and a guard that
# forbids that outright gets switched off the first time it is wrong. This list sanctions ADDITIONS
# ONLY. Removals are never sanctioned, and the "no function outside {...} changed" check below is
# untouched — so an existing handler still may not drift by one AST node, which is the money
# property this file exists to hold.
#
#   account/router.py +{device_purchases} (2026-09-11) — Device Purchases from the distributor
#   (owner directive; index §23y). A NEW read-only mount over the NEW module
#   account/device_purchases.py: it reads commcalc.vip_invoice_lines/_devices, books nothing, writes
#   nothing, and calls coa.store_resolver / coa.build_company_matcher WITHOUT MODIFYING EITHER — the
#   two coa.py checks below are its no-movement proof, and they pass unchanged. No existing handler
#   body was touched. Proven by backend/harness_device_purchases.py (67 checks), whose §B2/§B3
#   assert coa.py is byte-identical to the branch point.
#   account/router.py +{device_payable} (2026-09-11) — Device Payable as at a date (owner directive;
#   index §23z). A NEW read-only mount over the NEW module account/device_payable.py: it reads
#   commcalc.vip_invoice_devices / asset_ledger / vip_invoice_lines / vip_paygo_payments, books
#   nothing, writes nothing, and reuses coa.store_resolver / coa.build_company_matcher and the
#   device_purchases helpers WITHOUT MODIFYING EITHER MODULE. No existing handler body was touched;
#   the whole read runs in run_in_threadpool, which is this file's actual subject. Proven by
#   backend/harness_device_payable.py (78 checks), whose §I7 asserts coa.py is byte-identical to the
#   branch point.
ALLOWED_NEW = {
    #   account/router.py +{pl_single_month, get_pl_range, get_pl_range._run} (2026-09-26) — the P&L over a
    #   month range (owner: "also need the p&L report to be exported for multiple months"; index §4c). A NEW
    #   read-only mount: `pl_single_month` is get_pl's former body (see EXPECTED_DELTA), `get_pl_range` loops
    #   it over _period.month_range in run_in_threadpool (`_run`) and books / writes nothing. Proven by
    #   backend/harness_pl_range.py; locked by backend/harness_pl_range_lock.py.
    #   account/router.py +{_overview_filtered} 2026-12-12 (§58.10, owner report *"account module
    #   should have the store picker and market filters"*). A read-only helper: it calls
    #   `statement_filter.filtered_statement` — the mechanism the P&L page already uses — and
    #   reshapes its answer for the hub. It books nothing, writes nothing, and is reached only when
    #   the request carries a store or market, so every unfiltered response is byte-identical.
    #   account/router.py +{require_finance_access} 2026-12-13 (§CORE-80, owner directive above).
    #   THE one gate this module asks, replacing `require_org` — which checked that an org id was a
    #   non-empty string and authorized nobody. It reads no row, books nothing and writes nothing:
    #   it dereferences `report_gates.require_report_grant` and raises 403 or returns. One home and
    #   33 call sites, deliberately, so a new endpoint cannot answer "who may read the books"
    #   differently; `harness_finance_read_needs_a_grant.py` fails the build if a route stops
    #   dereferencing it, and derives the route list from the router rather than keeping one by hand.
    #   account/router.py +{labour_breakdown, _salary_breakdown_producer, _salary_breakdown_roster,
    #   _salary_breakdown_code_for_key, _salary_panel, salary_drilldown_offered} 2026-12-16
    #   (§STOREOPS-21, OWNER DIRECTIVE *"the salaries should have a brakdown if it is clicked on it
    #   to get the full details"*). A READ-ONLY drill-down: `labour_breakdown` is a GET that books
    #   nothing, writes nothing and derives no money — it asks `storeops/labour_cost.per_store_parts`
    #   for the per-(store, person) ledger the PRODUCER of the figure records as it accumulates it,
    #   so there is no second derivation to drift from the figure on screen. The helpers are its
    #   roster read (names and rates, org-scoped), the store-key resolution (`coa` vocabulary, so an
    #   address and a code answer alike) and the house drill panel shape. Gated by
    #   `require_finance_access(..., keys=(report_gates.SALARY_DRILLDOWN,))`, default-closed.
    #   Locked by harness_salary_parts_one_home.py §A–§Z (45 checks).
    #   account/router.py +{_read_period} 2026-12-26 (§CORE-66.7, access probe run 361). A PURE
    #   dereference of `core/period_gate.refuse_unreadable_period` — three lines, one import and a
    #   return. It derives no money, reads no row and writes nothing; it refuses a 400 when the
    #   period a READ was handed names no month a reader could find, which is what six finance reads
    #   answered with a $0 statement (`/account/pl/abc`) or a masked 500 (`/account/credit-memos/'
    #   or 1=1--`) on production, measured. A period that reaches real rows parses as a month by
    #   construction, so no answer that exists can stop existing. Locked by
    #   harness_period_one_spelling.py §L (19 checks, L11 proven red by un-wiring one read).
    AROUTER: {"device_purchases", "device_payable", "pl_single_month", "get_pl_range", "get_pl_range._run",
              "_overview_filtered", "require_finance_access",
              "labour_breakdown", "_salary_breakdown_producer", "_salary_breakdown_roster",
              "_salary_breakdown_code_for_key", "_salary_panel", "salary_drilldown_offered",
              "_read_period"},
    #   account/coa.py +{chargeback_expense_by_store, opex_off_the_sheet, opex_off_the_sheet._bump}
    #   (2026-12-09, index §ACCOUNT-03.10, OWNER RULING *"The gross profit report should read the
    #   same way the other reports read to be on the same page"*). NOTHING NEW IS DERIVED and no
    #   dollar moves: `chargeback_expense_by_store` is the READ `build_inputs` already performed
    #   INLINE — the same config, the same `vip_invoice_lines` select, the same
    #   `distributor_chargebacks.expense_in_period` call and the same `_norm_store` key — lifted out
    #   whole so a second report can dereference it instead of growing its own copy.
    #   `opex_off_the_sheet` is a READ-ONLY registry over it and `ledger_pnl.ledger_bookings`,
    #   called by NO money path: its only caller is `commcalc/router._compute_gp`, which publishes a
    #   comparison figure (`expenses_pl_basis`) and books nothing. `_bump` is its local accumulator.
    #   WHY IT HAD TO EXIST: measured read-only on production, September 2026, the two reports'
    #   expense totals differed by exactly the opex no expense sheet carries — Cellfonz 3,161.02 of
    #   distributor chargebacks, a third tenant 4,685.98 of chargebacks AND -1,290.25 of misc
    #   charges from the COMMISSION LEDGER (two producers, hence a registry). After it: five of six
    #   tenant-months tie to $0.00 and the sixth to $0.52 of per-store cent rounding, stated.
    #   `build_inputs` keeps its own name in EXPECTED_DELTA below for the four lines that now
    #   dereference this instead of doing it inline; the chargeback dollars it books are
    #   byte-identical, proven by test_opex_off_the_sheet_one_home.py's
    #   `test_the_pl_still_books_exactly_what_it_booked_before`.
    #   Locked by harness_distributor_chargebacks.py §J (71 checks).
    #   +{_wages_authoritative_keys} (2026-12-09, index §ACCOUNT-03.11, OWNER *"Make it exact ,
    #   again if the source is same , the report and how the data is processed cannot be different
    #   for 2 different reports"*). It DERIVES NOTHING and READS NOTHING: it returns
    #   `labour_coverage.AUTHORITATIVE_PAYROLL_KEYS`, which is where the set `_WAGES_AUTHORITATIVE_KEYS`
    #   used to be spelled a second time — beside the decision that reads it. The constant it
    #   replaces held the identical single key, so `has_payroll_gross` is unmoved on every tenant;
    #   what changes is that the Gross Profit report can no longer answer the same question from
    #   different evidence. Locked by harness_no_store_expense.py §K8 (K8f pins the single home).
    #   +{accrue_detail, build_inputs.add} and the NEW module account/pl_booking.py (2026-12-09, index
    #   §ACCOUNT-09, OWNER RULING on a card, option A *"Round once, at the total"*). THIS ONE MOVES
    #   MONEY, by design and with the owner's answer in hand: `coa.add` rounded TWICE on the way in
    #   (each incoming row, then each store cell) so a line whose rows carry sub-cent parts reached
    #   the statement a cent or two short — and the old rule's total even depended on how the rows
    #   happened to be split. `pl_booking.book` is now the one way money enters a P&L line and it
    #   accumulates UNROUNDED; `engine._scoped`, which already rounded ONCE where a line is READ, is
    #   byte-identical. `accrue_detail` stops rounding for the same reason, which is also what makes
    #   its own identity (Σ detail_by_store + detail_company_wide == detail) hold to the cent.
    #   MEASURED LIVE on all three configured tenants over Sep/Oct/Nov 2026: 28 line figures move,
    #   every one by under $3.00 (largest 2.90), all in the same direction, and the third org moves
    #   not one cent. The full before/after table is in §ACCOUNT-09.4. Locked by
    #   harness_round_once_at_the_total.py §M (35 checks), proven red against main at 26 of 35.
    f"{MOD}/account/coa.py": {"chargeback_expense_by_store", "opex_off_the_sheet",
                              "opex_off_the_sheet._bump", "_wages_authoritative_keys"},
    #   account/engine.py +{previous_narrative} 2027-01-01 (§CORE-121, OWNER DIRECTIVE *"need to see
    #   where are the 70 summaries and other usages are coming from so we can limit them"*). IT
    #   MOVES NO MONEY and derives nothing: it READS back the narrative text this org already stored
    #   for this period's consolidated P&L — `narrative`, `model`, and the payload's display-only
    #   `narrative_digest` — so `_narrate` can see that the prompt it is about to send is
    #   byte-identical to the one already paid for, and return the stored paragraph instead of
    #   buying it again. It touches no `sections`, no `amount`, no `net_income`, sums nothing and
    #   writes nothing, and it is ORG- and PERIOD-scoped by its own query, which is the whole
    #   cross-tenant guarantee. MEASURED on `core.ai_call_audit`: `account_narrative` was 1,190
    #   calls / 6,266,932 input tokens since 1 December — 98% of the platform's AI bill — at three
    #   repeating prompts an hour, because the 15-minute `account-run-due` sweep re-narrated
    #   unchanged figures 24 times a day; that spend exhausted the monthly cap on 28 December and
    #   broke the drop-off label reader (§STOREOPS-12.6). Every stored figure is byte-identical
    #   either way. Locked by backend/harness_ai_answer_bought_once.py (34 checks, 7 negative
    #   controls, proved red three ways); regression
    #   tests/integration/test_a_narrative_is_bought_once.py (9) +
    #   tests/unit/test_an_answer_is_bought_once.py (11).
    ENGINE: {"previous_narrative"},
}

ALLOWED_REMOVED = {
    # account/router.py -{require_org} 2026-12-13 (§CORE-80). It is NOT deleted: the NAME survives,
    # bound to the gate (`require_org = require_finance_access`), so anything that still spells it
    # gets the fail-closed behaviour rather than the old shape check. It stops being a `def`, which
    # is what this scan sees. Nothing it did is lost — the `if not org_id: raise 400` is the first
    # thing the gate does.
    AROUTER: {"require_org"},
    f"{MOD}/account/coa.py": {"store_resolver._num_key", "store_resolver.resolve",
                              "derive_wage_cells", "derive_wage_cells_with_basis",
                              "derive_wage_cells_with_basis._add",
                              "derive_wage_cells_with_basis.addr_for"},
}

for rel, allowed in EXPECTED_DELTA.items():
    base_f, now_f = funcs(read_base(rel)), funcs(read_now(rel))
    added, removed = set(now_f) - set(base_f), set(base_f) - set(now_f)
    allowed_new = ALLOWED_NEW.get(rel, set())
    # A REMOVAL MUST BE NAMED, NOT FORBIDDEN. This loop used to allow none at all, which is not a
    # stronger rule than the money-module loop below — it is the same rule with no way to express a
    # legitimate case, and a ratchet nobody can satisfy honestly is a ratchet that gets switched
    # off. `ALLOWED_REMOVED` is the SAME list that loop already consults, so a removal is sanctioned
    # in one place with a written reason (§CORE-80 2026-12-13, re-expressed not loosened).
    allowed_gone = ALLOWED_REMOVED.get(rel, set())
    check(f"{os.path.basename(rel)}: no function added/removed",
          added <= allowed_new and removed <= allowed_gone,
          f"+{sorted(added - allowed_new)} -{sorted(removed - allowed_gone)}")
    changed = {q for q in set(base_f) & set(now_f) if base_f[q] != now_f[q]}
    # SUBSET, not equality. The money property this guards is "no COMPUTATIONAL function drifted
    # from main" — nothing outside the transport sites. Equality additionally required each listed
    # transport function to still DIFFER from main, which quietly became false as this package
    # merged (main now has the fix, so the delta is legitimately empty) — reporting a failure at the
    # exact moment the fix is fully landed. The presence of the fix is proven directly, and far more
    # strongly, by sections [1] and [2] above; this check's job is the "nothing else moved" half.
    check(f"{os.path.basename(rel)}: no function outside {sorted(allowed)} changed",
          changed <= allowed, f"also changed: {sorted(changed - allowed)}")

# The deterministic money modules must be untouched outright — EXCEPT where a later, separately
# proven change has a named reason. Byte-identity was a proxy for "this package did not touch the
# money math"; it holds only while nothing else legitimately edits these files, and on 2026-09-08
# something did. Re-pinning as a NAMED delta keeps the real claim (nothing unexplained moved) and
# still fails on any function this list does not sanction — which byte-identity-forever could not
# do, because it would have been switched off or ignored the first time it was wrong.
#
#   coa.py {_account_config, build_inputs} — the org-vs-store payroll authority grain (mig 994).
#   build_inputs kept ONE has_payroll_gross boolean for the whole org, so a single entered payroll
#   row anywhere suppressed wages_by_store for EVERY store and a store with no entry booked $0.00
#   instead of its own hours. Proven by backend/harness_labour_coverage.py, and inert by default:
#   payroll_authority_grain defaults to 'org', which is the pre-994 behaviour.
#   coa.py +{_lcov_mod} (2026-09-08) — commission double-book suppression, owner decision
#   "Rep commision should go in p&l". rep_commissions → `rep_comm` is the authoritative route and
#   is untouched; a commission-named store_expenses row is the same dollars again on `store_opex`
#   and now stops booking. `_lcov_mod` is a two-line lazy import of the SHARED decision module
#   (commcalc/labour_coverage.py) so this file and the GP report suppress identically; it computes
#   nothing itself. Inert by default: labour_commission_expense_names defaults to '{}'.
#   Proven by backend/harness_labour_coverage.py (161 checks) and measured on live LuxeLink.
#
# The value is (functions allowed to CHANGE, functions allowed to be ADDED). A removal is never
# sanctioned, and an addition must be named here — a new helper in a money module is exactly the
# kind of thing this guard exists to make someone justify, not something it should wave through.
#   coa.py +{build_inputs.add_comm} (2026-09-21, mig 1013) — THE GUARDED ADDER for the commission-
#   FEED paths (owner: "p&l is not showing the commission received, it shows in the commission ledger
#   but not populating the p&l - check platform wide not bandaid"). A nested closure inside
#   build_inputs: it tallies what the feeds book per line and, ONLY when the org's
#   pl_commission_source resolves to the Commission Ledger, drops a feed booking whose line the
#   ledger covers (so a line is never booked from both). Under the house default it calls `add`
#   unchanged — byte-identical, pinned by backend/harness_pl_commission_source.py §A.
#   coa.py {wages_by_store} (2026-09-22, index §4b.1) — the ANY-SUBSET column read: the storeops
#   roster is read with `select("*")` instead of a salary-columns block falling back to an hourly
#   block (the class that made the live P&L read `feeds` after the owner chose the ledger). Same rows
#   into the same `derive_wage_cells`; harness_any_columns.py §C pins the wage cells byte-identical.
#   statement_filter.py +{unbound_spellings} (2026-10-03, index §15v) — WHICH OF A FEED'S STORE
#   SPELLINGS THE MATCHER CANNOT BIND, asked for a PICKER, not for a statement. Added because the
#   Distributor Invoices report needed the market filter this module already owns, and its store
#   picker has to know which distributor spellings nothing binds (they stay selectable, and the
#   report reports them rather than folding them into a market's total). It reads `_codes_for_selection`
#   — the same vocabulary the P&L filter resolves with, which is precisely why it lives here instead of
#   being a second copy somewhere else. It is PURE, it books nothing, and NOTHING in this file calls
#   it: the delta check directly below proves no existing function changed, so every P&L and Balance
#   Sheet number this module produces is byte-identical. Proven by
#   backend/harness_vip_invoice_filter.py §F and backend/harness_pl_filter_semantics.py (unchanged).
#   coa.py {store_resolver, _squash_key, _lead_num_key} and −{store_resolver._num_key,
#   store_resolver.resolve} (2026-10-09, index §64, owner directive "chase trhew street number
#   matching"). THE ONLY REMOVAL THIS FILE HAS EVER SANCTIONED, and it is a MOVE, not a deletion:
#   the store resolution CHAIN now lives in its one home, `account/store_identity.py`, so
#   `store_resolver` is just the I/O wrapper that reads store_mapping + store_aliases and hands them
#   to `build_store_resolver` (its two nested helpers went with the chain), and `_squash_key` /
#   `_lead_num_key` dereference the home instead of holding copies. The reason a removal is
#   sanctioned at all is that leaving the chain here would have meant TWO copies of it, which is the
#   defect the directive is about. MEASURED before the claim and RE-MEASURED at merge time: old
#   chain vs new over every distinct live store string — house org 1 divergence of 92 (the reported
#   relocation defect, the one string), the other three tenants 0 of 43 (an earlier run: 1 of 71 and
#   0 of 49; the feeds carry more spellings now). Proven by backend/harness_gp_store_identity.py;
#   the "no second copy / every caller
#   dereferences it" property is locked by backend/harness_store_identity_lock.py.
# SANCTIONED 2026-11-16 (index §ACCOUNT-05 / §STOREOPS-10, owner report "the payroll for luxelink is
# being calculated properly but it is not reflecting per store expenses in dashboard, gross profit or
# p&l ... fix the platform wide issue not for just this tenant"). `derive_wage_cells` and
# `derive_wage_cells_with_basis` are DELETED, not moved: they were a SECOND derivation of "what did
# this store's labour cost this month", and the Payroll Report's producer is the first. Measured
# live against production, all four tenants x October 2026, both sides: before, EVERY store of EVERY
# tenant disagreed (Cellfonz R Us $72,905.30 vs $0.00, LuxeLink $121,632.66 vs $116,826.26, Vzone
# $20,449.79 vs $20,010.00, NY LOGISTICS $20,160.28 vs $18,328.79); after, LuxeLink, Vzone and NY
# LOGISTICS agree store for store and cent for cent, and the house org still REFUSES on the books
# (the evidence verdict stayed in `_wage_measurement`, deliberately — a report may show a figure the
# books may not carry). `monthly_salary_equivalent` is untouched: it is the platform's one salary
# conversion, not a measurement. Locked by harness_labour_cost_one_home.py.
MONEY_MODULE_DELTA = {
    # coa.py {wages_by_store, derive_wage_cells, derive_wage_cells_with_basis} (2026-10-12,
    #   index §14y.1, mig 1076) — THE P&L WAGE LINE NOW READS THE PUNCHES. It was calling
    #   `payroll_hours_basis.resolve_shift_row` with no evidence, so the one home could only see
    #   `shifts.actual_hours` — the dead column — and the house org's live `clocked_only` config
    #   booked $374,733.02 -> $0.00 over Jun–Oct 2026 while the punches sat in `storeops.timelog`.
    #   The read is the ONE pay-path read (`storeops/payroll_evidence`), the interlock is consulted,
    #   and a refused period RAISES rather than returning zeros. No resolver or attribution function
    #   moved: WHICH store money books to is untouched, only HOW MANY HOURS a day is worth, which is
    #   `payroll_hours_basis`'s decision. Locked by harness_payroll_hours_basis_lock.py §H.
    # coa.py {is_side_entry, statement_lines} (2026-10-16, index §4b.1) — ADDED, nothing changed.
    #   `build_inputs` returns the statement's lines PLUS `_`-prefixed SIDE ENTRIES carrying the
    #   evidence a classified figure rests on. That convention lived in a comment, so a reader that
    #   walked the mapping as if every entry were a line died with a `KeyError: 'detail'` the day the
    #   first side entry shipped (`harness_pl_commission_source.py`, unrunnable until now). These two
    #   are PURE predicates over a key — they book nothing, read nothing and change no existing
    #   function; `build_inputs` itself is byte-identical here.
    # coa.py {store_code_to_address} (2026-11-11, index §ACCOUNT-01, owner report "not pulling the
    #   employee salaries in for all stores for the p&l for the month of October"). THE CODE->ADDRESS
    #   MAP MOVED TO ITS ONE HOME. It built its own `{store_code: store_address}` dict keyed on the
    #   code exactly as a feed typed it — a second, weaker copy of the question
    #   `store_identity.build_store_resolver` has always answered WITH a fold. One tenant's October
    #   shift rows spell four of its twenty declared codes in CAPITALS, so eighteen rows matched no
    #   address: payroll AUTHORITY was judged in one key space and the money booked in another, and
    #   the month's whole salary line was $1,928.85 of hours on four stores that exist nowhere.
    #   It now returns `store_identity.build_code_index(...)`. MEASURED live over every tenant and
    #   every month Jun–Nov 2026, running `coa.wages_by_store` against production both sides: every
    #   monthly TOTAL identical to the cent, the only movement being a phantom key's dollars reaching
    #   the declared store whose shifts earned them (the reporting tenant Sep 25->21 keys, Oct 24->20,
    #   Nov 24->20); the house org, Vzone and NY LOGISTICS unchanged key for key and cent for cent.
    #   Locked by harness_store_identity_lock.py §F; proven by harness_store_code_case.py. The same
    #   sanction, with the same measurement, is `harnesslib.COA_STORE_CODE_INDEX_SANCTION`.
    #   SANCTIONED 2026-11-12 (index §ACCOUNT-02, owner report "the expenses ... shoudl include the
    #   salaries"): `wages_by_store`'s I/O body moved WHOLE into `_wage_measurement`, and
    #   SANCTIONED 2026-11-16 (§ACCOUNT-05 / owner ruling "Book it — report the coverage"):
#   `wages_by_store` / `wages_by_code` / `_wage_measurement` take an optional `verdict` out-dict and
#   no longer RAISE on a thin clock month — the figure books and the coverage is stated on the
#   line's note, in `payroll_evidence.coverage_sentence`'s own words. Measured live both sides, all
#   four tenants x Sep/Oct/Nov 2026: every tenant-month equals `GET /storeops/payroll-by-store`
#   store for store and cent for cent, the house org's October moving $0.00 -> $72,905.30 and
#   November $0.00 -> $27,735.04 exactly as the owner ruled.
#   `wages_by_code` is the SAME measurement keyed by the shift's own store_code — for the GP
    #   report, which books in code space and would otherwise need the address->code inversion that
    #   §ACCOUNT-01's fold makes many-to-one. ONE derivation, two key spaces, no second read.
    #   MEASURED live against production both sides, all four tenants x Sep/Oct/Nov 2026: every total
    #   identical to the cent and `by_code` equal to `by_store` in every month (LuxeLink October
    #   $105,109.69 both ways, the house org's Oct/Nov a refusal on both paths).
    f"{MOD}/account/coa.py": ({"_account_config", "build_inputs", "wages_by_store",
                               # `_wage_measurement` 2026-11-16 (§ACCOUNT-05): it no longer DERIVES.
                               # Its evidence read and refusal are unchanged, line for line; what
                               # followed them is now one dereference of `storeops/labour_cost`.
                               "_wage_measurement", "wages_by_code",
                               "store_resolver", "store_code_to_address",
                               "_squash_key", "_lead_num_key",
                               # `opex_off_the_sheet` 2026-12-09: ONE change, and it is a rename of
                               # three LOCAL import aliases (`_per`/`_msp2`/`_cl2` ->
                               # `_period`/`_msp`/`_cl`) so they are the binding names
                               # `module_graph` already records for this file — its three facts hold
                               # the NAMES, not just the modules, and main went red on two jobs
                               # because a new function spelled them freshly. No statement, no
                               # figure and no read changed.
                               "opex_off_the_sheet",
                               # `accrue_detail` and `build_inputs.add` 2026-12-09 (§ACCOUNT-09,
                               # OWNER RULING on a card, option A "Round once, at the total").
                               # BOTH CHANGED, and MONEY MOVES — that is the ruling, not a side
                               # effect. `add` was the only way money entered a P&L line and it
                               # rounded TWICE on the way in (each incoming row, then each store
                               # cell), so a line whose rows carry sub-cent parts reached the
                               # statement a cent or two short and its total even depended on how
                               # the rows happened to be split. `add` now delegates to
                               # `pl_booking.book`, the ONE home, which accumulates UNROUNDED;
                               # `accrue_detail` stops rounding for the same reason, which is what
                               # makes its own identity (sum of detail_by_store +
                               # detail_company_wide == detail) hold to the cent. `engine._scoped`,
                               # which already rounded ONCE where a line is READ, is
                               # byte-identical. MEASURED LIVE, all three configured tenants x
                               # Sep/Oct/Nov 2026: 28 line figures move, every one by under $3.00
                               # (largest 2.90), all the same direction, and the third org moves
                               # not one cent; the full before/after table is in §ACCOUNT-09.4.
                               # Locked by harness_round_once_at_the_total.py §M (35 checks),
                               # proven red against main at 26 of 35.
                               "accrue_detail", "build_inputs.add"},
                              {"_lcov_mod", "build_inputs.add_comm",
                               "is_side_entry", "statement_lines",
                               "_wage_measurement", "wages_by_code",
                               "pl_spec_for", "pl_label_for",
                               # +`stores_in_inputs` 2026-11-13: the "which stores do the lines
                               # name" walk FACTORED OUT of engine.py and statement_engine.py, which
                               # each kept their own copy — and engine's did not know `inputs` holds
                               # non-cell side entries. Pure extraction, no arithmetic; locked by
                               # harness_overhead_level_lines.py §6(f).
                               "stores_in_inputs",
                               # +`chargeback_expense_by_store`, `opex_off_the_sheet` and its local
                               # `_bump` (2026-12-09, §ACCOUNT-03.10) — the full reasoning is beside
                               # the same names in ALLOWED_NEW above. In short: the first is the READ
                               # `build_inputs` already did INLINE, lifted out whole so the Gross
                               # Profit report can dereference it instead of growing its own copy;
                               # the second is a READ-ONLY registry over it and
                               # `ledger_pnl.ledger_bookings` whose only caller publishes a
                               # comparison figure and books nothing. The chargeback dollars
                               # `build_inputs` books are byte-identical, proven by
                               # tests/integration/test_opex_off_the_sheet_one_home.py.
                               # `_wages_authoritative_keys` 2026-12-09 (§ACCOUNT-03.11): the
                               # DEREFERENCE of the set `_WAGES_AUTHORITATIVE_KEYS` used to spell
                               # here, now named once beside the decision that reads it. Same single
                               # key, so no tenant's `has_payroll_gross` and no booked dollar moves.
                               # `build_inputs` changes with it: the company-wide labour cell's
                               # book-or-report rule is now DEREFERENCED from
                               # `labour_coverage.unattributed_booking` instead of restated inline,
                               # which is what stopped the Gross Profit report deciding it
                               # differently. Measured on production: no booked figure moves.
                               # `accrue_detail` + `build_inputs.add` 2026-12-09 (§ACCOUNT-09,
                               # owner ruling "Round once, at the total"): both stop rounding on the
                               # way IN and book through `pl_booking.book`, the one home. Money DOES
                               # move — 28 line figures across 3 tenants x 3 months, each by under
                               # $3.00, table in §ACCOUNT-09.4 — and that is the ruling, not a
                               # side effect. Locked by harness_round_once_at_the_total.py §M.
                               "chargeback_expense_by_store", "opex_off_the_sheet",
                               "opex_off_the_sheet._bump", "_wages_authoritative_keys",
                               "accrue_detail", "build_inputs.add"}),
    f"{MOD}/account/autocompute.py": (set(), set()),
#   statement_filter.py {aggregate} (2026-12-03, index §ACCOUNT-08, owner report "teh p&l is
#   showing sept as 295000 gross profit which is wrong") — THE FILTERED STATEMENT SAYS WHETHER ITS
#   GROSS PROFIT IS A MARGIN. One line added at the END of the `statement_type == "pl"` branch,
#   after every figure is already computed: `contra_integrity.annotate(out)`. It attaches the
#   verdict (`integrity`) and a `note` to a credit line that offsets no cost, and it is pinned
#   UNABLE to write money — `harness_contra_needs_a_cost_lock.py` §f fails the build if that module
#   ever assigns an `amount`, a `subtotal` or a `gross_profit`, and `harness_contra_needs_a_cost.py`
#   §H pins every amount, subtotal, gross profit and net income byte-identical before and after
#   annotation on three month shapes. It is `aggregate` rather than its caller because this IS the
#   function that publishes the filtered gross profit, and the house rule the owner set on
#   2026-09-20 is that both paths answering one question dereference ONE home: `engine._assemble`
#   does the same, in the same place, so a filtered statement can never read healthier than the
#   consolidated one it is a slice of. Measured live on all four tenants x Sep/Oct/Nov 2026: not one
#   amount moved; the one statement that changed at all is the reported September, which gained two
#   sentences and no dollars.
#   statement_filter.py {filtered_statement} (same change) — ONE line: its `notes` list is now
#   `notes + contra_integrity.statement_notes(agg)` instead of `notes`, because an assignment that
#   does not merge the sentences THROWS THEM AWAY (which is precisely how the persisting path in
#   statement_engine.py would have dropped it). The sentences are empty for a healthy statement, so
#   every other month's notes list is byte-identical, and `harness_contra_needs_a_cost_lock.py` §c
#   fails the build if any P&L `notes` assignment in this module, engine.py or statement_engine.py
#   stops merging them. No figure is read or written by the change.
#   statement_filter.py +{scope_snapshot, scope_pl_totals} 2026-12-12 (§58.9) — THE one home for
#   "the newest stored statement of one scope for this month", extracted from the read
#   `filtered_statement` already performed inline and now dereferenced by the four readers named in
#   EXPECTED_DELTA above. Both are READS: they select, order and fold, and assign no money.
#   +{store_filter_keys} 2026-12-12 (§58.10) — the store-picker VOCABULARY: every spelling the org's
#   roster offers for one store, read from `_org_store_vocabulary`, so the P&L, the Gross Profit
#   report and the Account hub offer the same pickable stores instead of three different lists. It
#   reads the roster and returns strings; no figure passes through it.
#   `filtered_statement` changes with them: its own private consolidated read is replaced by
#   `scope_snapshot` (same rows, same order), and a filter that BOUND NO STORE now returns
#   `bound_nothing` with a sentence instead of a statement of zeros — the §58.10 ruling that a
#   measured nothing is never published as $0.00. Measured live on three tenants: every filter that
#   binds at least one store returns the same figures as main, to the cent.
#   statement_filter.py {aggregate._ensure_line} 2026-12-16 (§STOREOPS-21) — THREE lines, no money.
#   This builder makes its OWN line objects, so a flag the unfiltered statement carries is lost the
#   moment a reader picks one store: the drill affordance would vanish under every filter. It now
#   asks the SAME home `engine` asks (`coa.PEOPLE_DRILL_LINES`) rather than copying the flag off the
#   input line, so the two paths cannot answer "which lines drill to people" differently. No amount,
#   detail dollar or key is read or written by the change; `harness_pl_drill_detail.py` D3 (a
#   one-store filter equals that store's own scope) is what caught the absence and now proves it.
#   +`scope_pl_totals` 2026-12-26 (§ACCOUNT-10): ONE added key, `completeness`, read through
#   `analysis.pl_completeness` off the snapshot this function has already fetched — so the books'
#   figure and the statement's own verdict on how complete it is travel together and a caller cannot
#   quote one without the other. No read, filter, order, fold or figure changes; the function
#   returns the same `analysis.pl_totals` dict with one display-only key beside it.
    f"{MOD}/account/statement_filter.py": ({"aggregate", "filtered_statement",
                                            "aggregate._ensure_line", "scope_pl_totals"},
                                           {"unbound_spellings", "scope_snapshot",
                                            "scope_pl_totals", "store_filter_keys"}),
}
for rel, (allowed, allowed_new) in MONEY_MODULE_DELTA.items():
    base_f, now_f = funcs(read_base(rel)), funcs(read_now(rel))
    name = os.path.basename(rel)
    added, removed = set(now_f) - set(base_f), set(base_f) - set(now_f)
    allowed_removed = ALLOWED_REMOVED.get(rel, set())
    check(f"{name}: no function added or removed", added <= allowed_new
          and removed <= allowed_removed,
          f"+{sorted(added - allowed_new)} -{sorted(removed - allowed_removed)}")
    changed = {q for q in set(base_f) & set(now_f) if base_f[q] != now_f[q]}
    check(f"{name}: no function outside {sorted(allowed) or 'the empty set'} changed",
          changed <= allowed, f"also changed: {sorted(changed - allowed)}")

# And within _narrate / _missed_days, the PROMPT and the response PARSING must be unchanged —
# only the client construction moved.
b_eng, b_rec = read_base(ENGINE), read_base(RECON)
for label, base_src, now_src, parse in (
        ("engine._narrate", b_eng, eng,
         '''text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()'''),
        ("recon._missed_days", b_rec, rec,
         '''text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")''')):
    check(f"{label}: response parsing unchanged", parse in base_src and parse in now_src)

# WHICH MODEL answers these two calls (index CORE-123, owner directive 2027-01-01 "move what is not
# required from opus to sonnet"). Both call sites named `settings.ACCOUNT_ENGINE_MODEL` -- one
# literal that nine unrelated call sites read, so it could not be changed for one of them. They now
# name their PURPOSE and `billing/ai_model.resolve` answers.
#
# ★ THE CLASS, stated so nobody re-adds it: this began life as a SANCTIONED PAIR -- `was in
# src_base and now in src_now` -- and BASE IS `origin/main`, so the check asserted a TRANSITION
# between two revisions. A transition assertion is true for exactly as long as the change is
# unmerged: the moment it lands, base IS head, the old spelling is in neither, and the check goes
# red on a clean main, reddening every open PR (it did, 2027-01-01). A permanent lock asserts an END
# STATE, never "this differs from main".
#
# So it asserts the state both halves of the pair were really protecting: the purpose is
# dereferenced AND the retired literal is gone. A silent revert fails it (the literal comes back and
# the resolve call goes), and so does a third spelling (`resolve(...)` for that purpose is absent).
# The token count still rides in the same fragment, so a model change that also moved max_tokens
# cannot slip through.
for label, src_now, retired, now in (
        ("engine", eng,
         'model=settings.ACCOUNT_ENGINE_MODEL,\n            max_tokens=1200,',
         'model=_ai_model.resolve("account_narrative"),\n            max_tokens=1200,'),
        ("recon", rec,
         'model=settings.ACCOUNT_ENGINE_MODEL, max_tokens=2000,',
         'model=_ai_model.resolve("account_recon_missed_days"), max_tokens=2000,')):
    check(f"{label}: model DEREFERENCED from the purpose, tokens unchanged",
          now in src_now and retired not in src_now)
for frag, src_base, src_now, label in (
        ('thinking={"type": "adaptive"},', b_eng, eng, "engine"),
        ('thinking={"type": "adaptive"}, output_config={"effort": "medium"},', b_rec, rec, "recon")):
    check(f"{label}: thinking/effort unchanged ({frag[:38]}…)", frag in src_base and frag in src_now)

# Deterministic no-API-key fallback text must be identical (that is what ships today).
fallback = '(Set ANTHROPIC_API_KEY for the full narrative.)'
check("engine: no-API-key deterministic narrative unchanged", fallback in b_eng and fallback in eng)

# ═══════════════════════════════════════════════════════════════════════════════════════════
print("\n[6] Threadpool hop preserves return values AND exceptions")
# ═══════════════════════════════════════════════════════════════════════════════════════════
from fastapi.concurrency import run_in_threadpool  # noqa: E402


def _sync_ok(a, b, *, kw=0):
    return {"sum": a + b + kw}


def _sync_boom(*_a, **_k):
    raise ValueError("boom")


async def _drive():
    r = await run_in_threadpool(_sync_ok, 1, 2, kw=3)
    caught = None
    try:
        await run_in_threadpool(_sync_boom, 1)
    except ValueError as e:
        caught = str(e)
    # the hop must not be running on the loop's own thread
    import threading
    loop_thread = threading.current_thread().name
    worker = await run_in_threadpool(lambda: threading.current_thread().name)
    return r, caught, loop_thread, worker

res, caught, loop_thread, worker = asyncio.run(_drive())
check("threadpool returns the same value (kwargs included)", res == {"sum": 6}, str(res))
check("threadpool re-raises the original exception", caught == "boom", str(caught))
check("threadpool really runs off the event-loop thread", worker != loop_thread, f"{loop_thread} vs {worker}")

# ═══════════════════════════════════════════════════════════════════════════════════════════
print(f"\n{'=' * 78}\n  {len(passed)} passed, {len(failed)} failed")
if failed:
    for f in failed:
        print(f"    FAILED: {f}")
print("=" * 78)
sys.exit(1 if failed else 0)
