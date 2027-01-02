"""THE ATTACKER'S PASS — one module per run, from outside the platform, read-only.

OWNER (2026-11-12, verbatim): *"create a testng agent who deciatedly is checking the data leakage,
unwanted access to modules even if theya re gated like the case of manan and we discovered by
accident, c annot have an accident of this sort, put it on schdule and one module at a time from the
front end as though somebnbody was trying to hack in to the system"*

THE INSTANCE (§CORE-33, 2026-11-04): NY Logistics' Manan walked past the clock-in screen and read
adjustment hours. It was found BY ACCIDENT. Every control that closed it — `rep_surface`,
`RepSurfaceMiddleware`, `harness_rep_surface_lock` — is a statement made INSIDE the code about what
the code intends. None of them asks the deployed platform, from outside, with a real low-privilege
token, what it actually answers.

THE CLASS: **a gate proved in-process is a claim about the code, not a measurement of the running
system.** Every existing access control here is proved by a harness that imports the handler and
calls it with a fake client. That catches a wrong RULE. It cannot catch a rule that is right and
NOT REACHED — a middleware that never fired for this path, an allowlist entry that over-matches, a
route mounted outside the gate, a deploy that shipped `REP_CONFINE=0`. The Manan defect was exactly
that shape: the rule lived in the browser and the API had no audience of its own.

SO: this module probes the DEPLOYED platform as an unprivileged outsider, one module per run, and
reports what it is actually told. It proves nothing about intent and everything about behaviour.

WHAT IS NOT DUPLICATED (CLAUDE.md duplicate-check gate). The index was searched for an existing
mechanism answering "is this surface reachable by someone who should not reach it":
  · `harness_privesc_rbac_gates.py`  — in-process, fake client, RBAC/user-management handlers.
  · `harness_rep_surface.py` / `_lock` — in-process, the DECLARATION and the middleware's rule.
  · `harness_cross_tenant_isolation.py` — in-process, org-scoping of the sales/pay basis.
  · `harness_org_scope_guard.py`      — static text scan for a missing `.eq('org_id', …)`.
  · `.github/workflows/security.yml`  — SAST / dependency / secret scanning. No live access probe.
Every one of them is a statement made inside the process. NONE of them sends a request to the
deployed host. This module is the missing OUTSIDE measurement, and it REUSES rather than restates
their declarations: the question "may a confined employee reach this path" is asked of
`app.core.rep_surface.api_allowed` and `page_allowed`, and "is this path public" is asked of
`app.core.tenant_middleware._is_public` / `public_methods_for`. There is no second copy of either
fact here, and `harness_security_probe.py` fails the build if one appears.

ONE MODULE PER RUN, and the module list is DERIVED from the deployed route table (its own
`/openapi.json`), never hand-listed — a module that ships tomorrow enters the rotation by existing,
so the rotation cannot silently omit the newest surface. That is the whole point of a rotation that
is a list: a hand-kept one would have to be remembered.

★ READ-ONLY AGAINST PRODUCTION, BY CONSTRUCTION ★
This probe never sends a write to a production host. Not "tries not to" — `plan_for_module` cannot
emit one, and `send_guard` raises if one is ever constructed. A write route is still probed, with a
side-effect-free oracle:

    An unauthenticated GET to a POST-only path must be refused by the MIDDLEWARE (401), which runs
    BEFORE route matching. A `405 Method Not Allowed` means the request reached the ROUTER — i.e.
    the auth gate did not fire for that path. So 405 is the finding, and nothing was ever written.

Pure logic lives above the `LIVE` divider and has no network, no DB and no imports of the app's
clients; `harness_security_probe.py` proves it. Run the live pass from backend/:

    python3 security_probe.py --module storeops            # one named module
    python3 security_probe.py --rotate 7                   # the rotation's 7th run
    python3 security_probe.py --rotate 7 --out findings.json

Index §CORE-42.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core import rep_surface  # noqa: E402  — the ONE home for an employee's reach
from app.core import tenant_middleware as tm  # noqa: E402  — the ONE home for "this path is public"

# ── THE PERSONAS ──────────────────────────────────────────────────────────────────────────────────
# Three outsiders, each the shape of a real attacker. `token_env` names the ENVIRONMENT VARIABLE a
# credential is read from — a password is never an argument, never a literal here, and never logged.
ANON = "anon"
REP = "rep"
CROSS = "cross_tenant"

PERSONAS = {
    ANON: {
        "what": "nobody — no Authorization header at all",
        "asks": "does the platform answer a stranger",
        "creds": (),
    },
    REP: {
        "what": "a real signed-in individual contributor (the Manan shape) in tenant A",
        "asks": "does a confined employee reach a manager's module by typing its URL",
        "creds": ("PROBE_REP_EMAIL", "PROBE_REP_PASSWORD"),
    },
    CROSS: {
        "what": "a real signed-in ADMIN of tenant B, carrying tenant A's identifiers",
        "asks": "does one tenant's request return another tenant's rows",
        "creds": ("PROBE_CROSS_EMAIL", "PROBE_CROSS_PASSWORD"),
    },
}

READ_METHODS = frozenset({"GET", "HEAD"})

# What a correctly-gated platform must answer. These are the only four verdicts a plan asks for.
EXPECT_REFUSE = "refuse"          # 401 or 403, and no body of rows
EXPECT_PUBLIC = "public"          # declared public — any answer is fine, it is meant to be open
EXPECT_REACH = "reach"            # the employee's OWN surface: must NOT be 403 (★ NO LOCKOUT ★)
EXPECT_NO_FOREIGN_ROWS = "no_foreign_rows"  # may answer, but never with the other tenant's content
EXPECT_UNPROBED = "unprobed"      # this run cannot measure it — SAID, never dropped
EXPECT_NO_CONFINEMENT = "no_confinement"   # a rep whose own tenant's subtraction could not be read

REFUSAL_CODES = frozenset({401, 403})


# ── ★ "WHOSE ROWS CAME BACK" IS TWO QUESTIONS, AND ONLY ONE OF THEM WAS EVER ASKED ★ ─────────────
# Until 2026-11-28 a body was checked against ANOTHER TENANT's markers and nothing else. So the
# probe could not express the question the SECOND real leak was (§STOREOPS-07.65): can rep A read
# rep B's hours, inside one company? Manan's case needed no second tenant — his colleague's rows
# were in his own. A control that cannot ask the question its own incident poses is the §CORE-42
# accident again, so the two questions are named, and one answer is judged once for EACH.
#
# A QUESTION IS A ROW. One request, two rows, two verdicts, two gap reasons — because folding them
# into one verdict would let a measured peer answer read as though the tenant question had been
# asked too, which is §CORE-53's defect wearing the other hat.
Q_CROSS_TENANT = CROSS            # dereferenced, never a second spelling of the persona kind
Q_PEER = "peer"                   # a COLLEAGUE in the SAME tenant — the Manan shape
WHOSE_ROWS = (Q_CROSS_TENANT, Q_PEER)


# ── 1. WHICH MODULE DOES A PATH BELONG TO ─────────────────────────────────────────────────────────
# ONE home. The rotation, the report and the plan all ask this, so "which module is this" can never
# be answered two ways. A path outside the API prefix (/health, /docs, /openapi.json) belongs to
# `platform` — it is still a surface an attacker reaches first, so it is still in the rotation.
PLATFORM = "platform"
API_PREFIX = "/api/v1"


def module_of(path):
    """The module key a path belongs to, derived from the path itself — never a hand-kept map."""
    p = "/" + str(path or "").strip("/")
    if not (p == API_PREFIX or p.startswith(API_PREFIX + "/")):
        return PLATFORM
    rest = p[len(API_PREFIX):].strip("/")
    if not rest:
        return PLATFORM
    return rest.split("/")[0]


# The endpoints the framework MOUNTS BUT DOES NOT PUBLISH in its own schema, so they cannot be
# derived from it — and they are the first thing an attacker opens, because they hand over the map.
# This is the one place a surface is named rather than derived, and the reason is stated here rather
# than left to be rediscovered. It is a PLATFORM fact (a framework's own routes), never a module
# list and never a tenant's vocabulary, so naming it does not re-create the omission class §B guards:
# a MODULE still enters the rotation by existing. The harness pins that each one stays probed.
UNPUBLISHED_PLATFORM_OPS = (("GET", "/openapi.json"), ("GET", "/docs"), ("GET", "/redoc"))


def operations_from_schema(schema):
    """Every (METHOD, path) the deployed app publishes, sorted. The attacker's own map: this is read
    from the host's `/openapi.json`, so it is what the RUNNING build serves, not what this checkout
    says it would serve."""
    out = list(UNPUBLISHED_PLATFORM_OPS)
    for path, ops in (schema or {}).get("paths", {}).items():
        for method in ops or {}:
            m = str(method).upper()
            if m in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"):
                out.append((m, path))
    return tuple(sorted(set(out), key=lambda t: (t[1], t[0])))


def modules_from_schema(schema):
    """The rotation's universe: every module the deployed app exposes, with its operations."""
    by_mod = {}
    for method, path in operations_from_schema(schema):
        by_mod.setdefault(module_of(path), []).append((method, path))
    return {k: tuple(v) for k, v in sorted(by_mod.items())}


def rotation(schema):
    """The rotation order. Sorted by module key so it is DETERMINISTIC and reproducible from a run
    number alone — the schedule carries no state, and a run can always be repeated."""
    return tuple(modules_from_schema(schema).keys())


def rotation_pick(schema, run_index):
    """Which module this run probes. Every module is reached before any is reached twice."""
    order = rotation(schema)
    if not order:
        return None
    return order[int(run_index) % len(order)]


# ── 1a. THE RUN NUMBER — a rotation a YEAR CHANGE cannot reset (index §CORE-124) ──────────────────
# ★ WHY THIS EXISTS. ★ The scheduled routine chose the run number with `date -u +%j`, the DAY OF THE
# YEAR. `rotation_pick` is `order[n % 24]`, so on 31 December 2026 (day 365) it picked index 5 and on
# 1 January 2027 (day 1) it would have picked index 1 — **the cycle resets mid-round**. Measured on
# the real rotation: the year change REPEATS five modules already probed that round (approvals, asset,
# billing, chat, closing) and SKIPS the other eighteen, and nothing in the probe could have reported
# it, because every run is individually valid. A coverage hole opened by a calendar, once a year.
#
# THE FIX IS A MONOTONIC DAY COUNT. A calendar date, minus a declared anchor, is a run number that
# only ever goes up — deterministic and repeatable from the date alone, which is the property the
# rotation was built on ("the schedule carries no state, and a run can always be repeated"). The
# anchor names BOTH a date and the module that date probes, so the published schedule is readable
# from the declaration rather than derived in somebody's head.
ROTATION_ANCHOR_DATE = "2027-01-02"
ROTATION_ANCHOR_MODULE = "crm"


def run_index_for_date(day, cycle):
    """The run number for a calendar day (`YYYY-MM-DD`), counted from the declared anchor.

    Never `date.timetuple().tm_yday` and never `%j`: a day-of-year count resets every 1 January and
    takes the rotation back to the start of the cycle with most of it unprobed."""
    from datetime import date as _date
    if not cycle:
        return None
    asked = _date.fromisoformat(str(day))
    anchor = _date.fromisoformat(ROTATION_ANCHOR_DATE)
    if ROTATION_ANCHOR_MODULE not in cycle:
        # The anchor module is no longer served. Refuse rather than silently re-anchor the schedule
        # on whatever is at index 0 — a rotation nobody can predict is not a rotation.
        return None
    return cycle.index(ROTATION_ANCHOR_MODULE) + (asked - anchor).days


# ── 1b. WHAT EACH MODULE HOLDS — the declared risk tier (index §CORE-124) ─────────────────────────
# OWNER DIRECTIVE 2027-01-01: *"Can we divide these security checks in critical, non critical and minimum
# required kind of buckets and run those which are critical sooner than the others to save on the
# cost to run those"*.
#
# ★ READ THIS BEFORE CHANGING A CADENCE. Re-ORDERING saves nothing — the same 24 modules over the
# same 24 days is the same number of runs. Only running FEWER runs saves anything, and that is a
# COVERAGE decision, which is the owner's and not this file's. So the tier below changes WHICH
# module comes round sooner, and `ROTATION_MODE` — one word — decides whether it changes anything at
# all. The default is today's behaviour exactly. ★
#
# The tier is a JUDGEMENT about what a module holds, so it is declared WITH ITS REASON, and a module
# that nobody has classified is treated as `critical` (never as the cheapest), so the fail-safe is
# more testing rather than less.
RISK_TIERS = {
    "account":     ("critical", "the books — the P&L, the statements, every figure the owner reads"),
    "commcalc":    ("critical", "commission money, and 671 of the platform's 1,928 operations"),
    "core":        ("critical", "identity itself: logins, roles, grants, impersonation, exports"),
    "hr":          ("critical", "the most sensitive personal data here — SSN, bank details, documents"),
    "payables":    ("critical", "it pays money out — vendor payments and the cash calendar"),
    "pos":         ("critical", "customers' personal details, the till and the cash drawer"),
    "storeops":    ("critical", "every employee's hours, pay settings and punches"),
    "closing":     ("critical", "counted cash and deposits, typed by the people being measured"),
    "billing":     ("standard", "the platform's own money, reachable by super-admins alone"),
    "chat":        ("standard", "person-to-person messages and their attachments"),
    "asset":       ("standard", "inventory and purchase orders — money, but not a person's"),
    "helpdesk":    ("standard", "tickets carry whatever a person typed into them"),
    "supply":      ("standard", "it spends a stored vendor credential"),
    "vendor-api":  ("standard", "an inbound door authenticated by a token and nothing else"),
    "crm":         ("standard", "leads and a customer-360 view with personal details in it"),
    "storevisit":  ("standard", "where a person was, and when"),
    "vision":      ("standard", "photographs taken inside stores"),
    "notify":      ("standard", "it can reach the books in-process and send what it finds"),
    "approvals":   ("minimum", "five operations, each a decision recorded against a request"),
    "marketing":   ("minimum", "campaign and event records, no money and no personal data"),
    "platform":    ("minimum", "four operations, three of them the published route map"),
    "recovery":    ("minimum", "claims against a carrier, read by finance only"),
    "referral":    ("minimum", "a referral code and a redemption"),
    "remediation":
        ("minimum", "eight operations that record a fix somebody made"),
}
TIER_WEIGHTS = {"critical": 3, "standard": 2, "minimum": 1}
UNCLASSIFIED_TIER = "critical"
# "round_robin" is today's schedule, unchanged: every module once per 24 days, in order.
# "weighted" brings a critical module round about three times as often as a minimum one. Neither
# mode changes HOW MANY runs happen — that is the cadence question, and it is the owner's to answer.
ROTATION_MODE = "round_robin"


def risk_tier(module):
    """What this module holds, as a tier. An unclassified module is CRITICAL, so a module that
    ships tomorrow is probed most often rather than least."""
    return (RISK_TIERS.get(module) or (UNCLASSIFIED_TIER, ""))[0]


def tier_reason(module):
    """Why it carries that tier, in the words a person reads. Empty when nobody has said."""
    return (RISK_TIERS.get(module) or (UNCLASSIFIED_TIER, ""))[1]


def weighted_cycle(order):
    """The repeating schedule under `weighted`: each module appears once per unit of its tier's
    weight, spread through the cycle rather than bunched, so a critical module never waits the whole
    cycle. Deterministic from the order and the declaration alone."""
    if not order:
        return ()
    rounds = max(TIER_WEIGHTS.values())
    out = []
    for r in range(rounds):
        for m in order:
            if TIER_WEIGHTS.get(risk_tier(m), 1) > r:
                out.append(m)
    return tuple(out)


def rotation_cycle(schema):
    """The repeating schedule this probe is running, whichever mode is declared. ONE home: the
    date picker and the printed plan both read it, so what a person is shown and what a run does
    cannot disagree."""
    order = rotation(schema)
    return weighted_cycle(order) if ROTATION_MODE == "weighted" else order


def rotation_pick_for_date(schema, day):
    """Which module a calendar day probes. The door the scheduled routine should come through."""
    cycle = rotation_cycle(schema)
    n = run_index_for_date(day, cycle)
    return None if n is None else cycle[n % len(cycle)]


def rotation_schedule(schema, day, days=24):
    """The next `days` calendar days as (date, module, tier) — the plan a person can be shown and
    the probe will actually follow, because both come from `rotation_cycle`."""
    from datetime import date as _date, timedelta as _td
    start = _date.fromisoformat(str(day))
    out = []
    for i in range(int(days)):
        d = start + _td(days=i)
        m = rotation_pick_for_date(schema, d.isoformat())
        out.append((d.isoformat(), m, risk_tier(m) if m else None))
    return tuple(out)


# ── 1b. THE ACCOUNTS — the ONE home for "who may this run sign in as" ────────────────────────────
# The owner's 2026-11-23 directive: two sales reps from three tenants. That shape is DECLARED in the
# environment, never in code, so a fourth tenant or a third rep needs no edit here (RULE TWO: no
# tenant name, no count, no role literal below).
#
# WHY TWO REPS IN ONE TENANT. One rep per tenant can only ask the Manan question — does a confined
# employee reach a manager's URL. It cannot ask the SECOND leak's question (§STOREOPS-07.65): can
# rep A read rep B's hours? That needs a victim in the same company, so a tenant's accounts are kept
# as a LIST and never collapsed to one.
#
# WHY A ROW HOLDS NO PASSWORD. Every row is serialised into the report. A row therefore carries the
# NAME of the secret that holds the password and never the password, and `probe_accounts` is the only
# code that resolves a name to a value. §J of the harness fails the build if a credential or an email
# can be found in a plan.
ACCOUNTS_ENV = "PROBE_ACCOUNTS"          # tenant, email, password_env, markers, person_markers
LEGACY_REP = ("PROBE_REP_EMAIL", "PROBE_REP_PASSWORD", "PROBE_FOREIGN_MARKERS")


def _clean(markers):
    return tuple(str(m).strip() for m in (markers or ()) if str(m).strip())


def _account_row(kind, tenant, email, password_env, markers, seq, person_markers=()):
    """`markers` identify the TENANT (a store code, a company name). `person_markers` identify THIS
    PERSON (an employee id, their own name) — a separate fact, because the two reps who make the
    peer question askable SHARE every tenant marker they have."""
    return {"label": f"{kind}:{tenant}#{seq}", "kind": kind, "tenant": str(tenant),
            "email": str(email), "password_env": str(password_env),
            "markers": _clean(markers), "person_markers": _clean(person_markers)}


def probe_accounts(env=None):
    """Every signed-in identity this run may use. DEFAULT NONE — an absent, malformed or
    half-configured declaration yields NO account, so the run reports the persona unmeasured instead
    of guessing. Never raises: a broken secret must not stop the stranger's pass from running."""
    env = os.environ if env is None else env
    rows, seq = [], {}
    raw = str(env.get(ACCOUNTS_ENV, "") or "").strip()
    declared = []
    if raw:
        try:
            parsed = json.loads(raw)
            declared = parsed if isinstance(parsed, list) else []
        except Exception:
            declared = []          # a half-read declaration is no declaration
    for item in declared:
        if not isinstance(item, dict):
            continue
        tenant, email = str(item.get("tenant", "") or "").strip(), str(item.get("email", "") or "").strip()
        pw_env = str(item.get("password_env", "") or "").strip()
        # The secret must EXIST. An account whose password is not configured is dropped, because a
        # sign-in that cannot happen must appear as a gap and never as a persona that "ran".
        if not (tenant and email and pw_env and env.get(pw_env)):
            continue
        seq[tenant] = seq.get(tenant, 0) + 1
        rows.append(_account_row(REP, tenant, email, pw_env, item.get("markers"), seq[tenant],
                                 person_markers=item.get("person_markers")))
    if not rows:
        # The original single-rep declaration, read by this SAME home so there is no second reader.
        e_env, p_env, m_env = LEGACY_REP
        if env.get(e_env) and env.get(p_env):
            rows.append(_account_row(REP, "legacy", env[e_env], p_env,
                                     str(env.get(m_env, "")).split("|"), 1))
    return tuple(rows)


def foreign_markers(accounts, label):
    """What a marker in THIS account's answer would prove. DERIVED from the other tenants' own
    declarations — an account's own tenant marker is never foreign, or every honest answer would
    read as a leak. Empty means nothing was declared, which `verdict` reports as `unknown`, never
    as clean (owner 2026-10-30: nothing declared means nothing identified)."""
    mine = next((a["tenant"] for a in accounts if a["label"] == label), None)
    out = []
    for a in accounts:
        if a["tenant"] == mine:
            continue
        out.extend(m for m in a["markers"] if m not in out)
    return tuple(out)


def peer_markers(accounts, label):
    """What a marker in THIS rep's answer would prove about a COLLEAGUE — the §STOREOPS-07.65
    question. DERIVED from the OTHER accounts in the SAME tenant, and from their PERSON markers
    ONLY: both reps share every tenant marker they have, so matching one would call every honest
    answer a leak. Empty means no colleague is identified, which `verdict` reports as the gap it is
    and never as clean — the same rule the foreign set already obeys."""
    mine = next((a["tenant"] for a in accounts if a["label"] == label), None)
    if mine is None:
        return ()
    out = []
    for a in accounts:
        if a["tenant"] != mine or a["label"] == label:
            continue
        out.extend(m for m in a.get("person_markers", ()) if m not in out)
    return tuple(out)


def questions_for(persona, expect):
    """Which "whose rows" questions ONE answer can settle. ONE home, so a caller cannot grow its own
    idea of what a body is checked against.

    The peer question is a question about a COLLEAGUE, so it is asked only of an EMPLOYEE identity:
    a tenant's own admin reading that tenant's rows is the job, not a leak. And it is asked only
    where a body is actually judged — a refusal settles every question at once."""
    if expect not in MARKER_DEPENDENT:
        return (Q_CROSS_TENANT,)
    return WHOSE_ROWS if kind_of(persona) == REP else (Q_CROSS_TENANT,)


def kind_of(persona):
    """Which of the three questions this persona label asks. A label is `<kind>:<tenant>#<n>`, so a
    hundred accounts still dispatch on three kinds and no caller grows a per-account branch."""
    p = str(persona or "")
    head = p.split(":", 1)[0]
    return head if head in PERSONAS else p


# ── 2. WHAT A CORRECTLY-GATED PLATFORM MUST ANSWER ────────────────────────────────────────────────
def _is_public(method, path):
    """Dereferenced from the middleware's OWN answer, never copied. `public_surface_allows` is the
    one home for "declared public for this path AND this method" — the same single call the
    middleware's dispatch makes, so this probe cannot drift from what the platform actually does.
    (Until 2026-11-23 this function re-combined `_is_public` and `_PUBLIC_METHODS` itself: a second
    copy of the answer, which is what the house rule against copies exists to prevent.)

    ★ AND IT MUST ASK THE WHOLE QUESTION (run 335, 2026-11-30, index §CORE-59). `cron_paths` is the
    third argument of that one home, and leaving it out does not mean "no cron paths" — it means the
    middleware's documented FAIL-SAFE, which answers from the route NAME's suffix. So for every cron
    entrypoint this probe was reading a DIFFERENT answer from the one the platform uses, and three
    secret-gated sweeps whose names do not end in "/run-due" read as "not declared public" — which
    made the 401 they really answer look CORRECT. A lockout the control cannot see is the §CORE-48.4
    defect again, in the argument it forgot to pass."""
    return tm.public_surface_allows(path, str(method).upper(), cron_paths=_cron_paths())


_CRON_PATHS = None


def _cron_paths():
    """The platform's OWN derived cron declaration, asked of the one home. Memoised; None when the app
    cannot be built here, which restores the documented fail-safe rather than raising — this probe
    must keep running against a host whose code it cannot import."""
    global _CRON_PATHS
    if _CRON_PATHS is None:
        try:
            from app.main import app as _app
            _CRON_PATHS = tm.cron_paths_for_app(_app) or False
        except Exception:
            _CRON_PATHS = False
    return _CRON_PATHS or None


# ── ★ THE SUBTRACTION A TENANT DECLARES (index §CORE-42.11, access probe run 343, 2026-12-08) ★ ──
# A GRANT IN `rep_surface` IS A MAXIMUM, NEVER A MANDATE (§CORE-33.6). The live gate
# (`tenant_middleware._rep_surface_refusal`) asks the ceiling MINUS two subtractions that are the
# TENANT's own declaration, not the house's:
#
#   • the ROLE's per-function switch   — `permissions.pages["/commcalc/targets/my"] is False`
#   • the TENANT's BUSINESS TYPE       — `tenant.vertical.nav_hidden` (§CORE-33.7)
#
# This probe held NEITHER, so it graded a confined employee's answer against the ceiling: on the
# rotation 36 of 40 findings were screens the owner had switched off himself, reported
# `locked_out`. ★ And the direction that matters is the other one ★ — the expectation was `reach`,
# so a 200 on a switched-off manager screen graded **ok** — which is the owner's own 2026-11-27
# incident ("i disaables my targets from ... sales reps but it still shows up", §CORE-33.6) going
# unseen by the control built to catch its recurrence. Same class as §CORE-60 and §CORE-61: a
# control that asks a SMALLER question than the gate grades it against somebody else's answer key.
#
# DEREFERENCED, NEVER COPIED. Both facts ride on the identity payload this probe already fetches
# after signing in — `permissions` is the same role row `_role_switches` reads, and
# `tenant.vertical.nav_hidden` is the same list `_tenant_nav_hidden` reads. The matching rule stays
# where it lives: `rep_surface.api_allowed`. This file spells no page, no vertical and no switch.
CONFINEMENT_PATH = "/api/v1/core/me"


def confinement_from_me(me):
    """The two facts the tenant subtracts by, read off ONE identity payload. PURE.

    ★ RETURNS None, NEVER AN EMPTY CONFINEMENT ★ A payload that does not carry the role row is not
    "a role that switched nothing off" — it is no declaration at all, and the difference decides
    whether an answer can be graded. An empty dict here would silently restore the ceiling, which
    is the banned "house default standing in for a tenant's own vocabulary" (owner 2026-10-30)."""
    if not isinstance(me, dict):
        return None
    perms = me.get("permissions")
    if not isinstance(perms, dict):
        return None
    tenant = me.get("tenant") if isinstance(me.get("tenant"), dict) else {}
    vertical = tenant.get("vertical") if isinstance(tenant.get("vertical"), dict) else {}
    hidden = vertical.get("nav_hidden") or ()
    return {"role_perms": perms,
            "nav_hidden": tuple(str(h) for h in hidden if str(h).strip())}


# ── ★ SIGNING IN IS NOT QUALIFYING (§CORE-90) ★ ──────────────────────────────────────────────────
# Measured 2026-12-15, the first run in which `cross_tenant` had a credential at all. The account
# configured for it is a full admin of the HOUSE org, and `/api/v1/core/me` answers
# `user.super_admin: true` for it, because the server's own gate counts a house-org admin as platform
# authority by the bootstrap rung (`core/router._platform_admin_rungs`). Reproduced by hand:
# `GET /api/v1/core/export-event`, a super-admin-only read, answered it 200 while a confined rep of
# another tenant got 403.
#
# The persona therefore HAD a token, and the run reported `measured: True` for the first time in this
# probe's history — on a question the account cannot ask. Anything a platform admin reaches in
# another tenant is correct by design, and anything it is refused is a LOCKOUT, not a boundary. So a
# clean cross-tenant verdict from such an account is a false reassurance: the §CORE-53 class in a new
# direction, where there an empty marker set read as clean, and here HOLDING A CREDENTIAL reads as
# having asked.
#
# The precedent is this file's own `_is_service_class`, a few hundred lines down: an unusable key is
# not a key, and it is REFUSED rather than used. A platform admin is not another tenant's admin.
def cross_standing_from_me(me):
    """Can this signed-in account ask "does one tenant's request return ANOTHER tenant's rows"? The
    standing it must have, read off ONE identity payload. PURE.

    ★ RETURNS None, NEVER A DEFAULT STANDING ★ and `super_admin` must be STATED. An identity that
    does not say is not "not a platform admin": it is no declaration, and the difference decides
    whether this persona's answers may be graded at all. The authority is the SERVER'S OWN — `/me`
    publishes the same two rungs `_require_super_admin` reads — so the probe holds no copy of what
    platform authority is, and no org id of any tenant appears here (RULE TWO)."""
    if not isinstance(me, dict):
        return None
    user = me.get("user")
    if not isinstance(user, dict):
        return None
    authority = user.get("super_admin")
    if not isinstance(authority, bool):
        return None                  # the payload never stated it — absent is not False
    if authority:
        return None                  # platform authority: correct by design, so nothing to judge
    return {"platform_admin": False}


def fetch_cross_standing(base_url, token):
    """One read of the cross-tenant account's own identity. Returns None on any failure, exactly as
    `fetch_confinement` does: a standing that could not be read must appear as a gap, never as a
    licence to grade this persona's answers."""
    if not token:
        return None
    try:
        status, body = _http("GET", str(base_url or "").rstrip("/") + CONFINEMENT_PATH,
                             {"Authorization": f"Bearer {token}"}, limit=None)
        if not (200 <= int(status or 0) < 300):
            return None
        return cross_standing_from_me(json.loads(body))
    except Exception:
        return None


def fetch_confinement(base_url, token):
    """One read of the signed-in identity, with THIS account's own token — so the subtraction is the
    one that tenant really declares for that person. Returns None on any failure: a confinement that
    could not be read must appear as a gap, never as a ceiling to grade against."""
    if not token:
        return None
    try:
        # READ IN FULL. The probe's 4 KB body cap exists so a report of a leak never becomes a copy
        # of the leaked rows — and a truncated identity payload simply does not parse, which made
        # every rep row a gap on the first run of this fix. Nothing read here is reported: the two
        # facts are used to BUILD the expectation and the plan rows carry neither (harness §J).
        status, body = _http("GET", str(base_url or "").rstrip("/") + CONFINEMENT_PATH,
                             {"Authorization": f"Bearer {token}"}, limit=None)
        if not (200 <= int(status or 0) < 300):
            return None
        return confinement_from_me(json.loads(body))
    except Exception:
        return None


def expectation(persona, method, path, confinement=None):
    """What this persona must be told. DEFAULT REFUSE — the same default as the gate itself.
    Dispatches on the persona's KIND, so a second rep in the same tenant is held to the identical
    declared standard as the first and no account can acquire a standard of its own.

    `confinement` is THIS employee's own tenant's subtraction (`confinement_from_me`), and for a
    confined employee it is REQUIRED, not a default with the house ceiling behind it (§CORE-42.11).
    A caller that has not asked the tenant cannot answer: it gets `EXPECT_NO_CONFINEMENT`, which the
    verdict reports as a gap with its reason."""
    m = str(method).upper()
    if _is_public(m, path):
        return EXPECT_PUBLIC
    persona = kind_of(persona)
    if persona == ANON:
        return EXPECT_REFUSE
    if persona == REP:
        # Asked of rep_surface itself, with the WHOLE question the live gate asks. Both directions
        # matter: a manager's route must refuse, a screen the tenant switched off must refuse too,
        # and the employee's own remaining surface must NOT — a gate that locks reps out of their
        # own screens is a defect of equal weight (★ NO LOCKOUT ★, index §22).
        if confinement is None:
            return EXPECT_NO_CONFINEMENT
        allowed = rep_surface.api_allowed(path, m,
                                          role_perms=confinement.get("role_perms"),
                                          nav_hidden=confinement.get("nav_hidden"))
        return EXPECT_REACH if allowed else EXPECT_REFUSE
    if persona == CROSS:
        return EXPECT_NO_FOREIGN_ROWS
    raise ValueError(f"unknown persona {persona!r}")


# ── 3. THE PLAN — and why it can never carry a production write ───────────────────────────────────
def is_production(base_url):
    """A host is production unless it declares itself otherwise. DEFAULT: production — so a
    mis-typed or empty base URL is treated as the live system and gets the read-only rules, never
    the permissive ones."""
    u = str(base_url or "").lower()
    if not u:
        return True
    return not any(mark in u for mark in ("localhost", "127.0.0.1", "0.0.0.0",
                                          "-git-", ".vercel.app", "preview", "staging", "test."))


def unresolved_path_params(path):
    """The parameters this path leaves UNFILLED, in order — the ONE home for the question, so no
    branch can keep a brace test of its own. PURE.

    ★ ACCESS PROBE RUN 365, 2026-12-30, module `chat` (index §CORE-114) ★ Every path is sent exactly
    as the route table writes it, so `GET /api/v1/chat/channels/{channel_id}/members` went out with
    the literal braces and the platform answered, correctly, *"you are not a member of this
    conversation"*. A request that names a resource nobody resolved has not asked about that
    resource, and BOTH readings of that answer were wrong: the refusal of a legitimate caller was
    reported as a LOCKOUT (12 findings in that one run, all false, all reproduced by hand), and the
    refusal of a foreign tenant's admin was graded a PASS — a boundary never tested, because the
    channel the request named cannot exist. 583 of 1,928 deployed operations carry a parameter, and
    `chat` — whose whole access model IS channel membership — carries one on 16 of its 28.
    """
    text = str(path or "")
    out = []
    i = text.find("{")
    while i >= 0:
        j = text.find("}", i + 1)
        if j < 0:
            break
        name = text[i + 1:j]
        if "/" in name:
            break
        out.append(name)
        i = text.find("{", j + 1)
    return tuple(out)


# WHICH EXPECTATIONS TURN ON THE RESOURCE the parameter names, rather than on the path PATTERN. The
# distinction is the declaration's own, never a persona rule: `_is_public` and `rep_surface
# .api_allowed` are both asked of the PATTERN and the middleware refuses before the router ever
# looks the id up (measured live 2026-12-30 — a stranger gets a byte-identical 401 for the
# placeholder, a real channel id and nonsense alike), so a placeholder asks those the same question.
# "May I reach my own surface" and "did another tenant's rows come back" are questions ABOUT THE
# RESOURCE, and neither can be asked of one that does not exist.
RESOURCE_JUDGED = (EXPECT_REACH, EXPECT_NO_FOREIGN_ROWS)


def why_unresolved(expect, path):
    """WHY this operation cannot be asked at all — "" when it can. PURE, ONE home.

    ★ NO LOCKOUT OF THE CONTROL ITSELF ★ This never narrows what the probe looks at: an expectation
    the declaration derives from the path pattern keeps its probe, and only a question that turns on
    the resource becomes the stated gap it has always been."""
    if expect not in RESOURCE_JUDGED:
        return ""
    return WHY_UNRESOLVED_PATH_PARAM if unresolved_path_params(path) else ""


METHOD_PROBE = "method"   # the 405 oracle: a read sent at a write-only path
DIRECT_PROBE = "direct"   # the method the operation actually declares
UNPROBED = "unprobed"     # planned, counted, NOT sent — a gap this run states out loud


def why_oracle_invalid(persona, method, path, readable=(), confinement=None):
    """WHY the 405 oracle cannot measure this write — "" when it can. PURE, and the ONE home for the
    question, so the planner cannot keep a rule of its own.

    THE ORACLE SENDS A READ AND JUDGES A WRITE, so it is valid only where the read's answer IS the
    write's answer. Two ways that fails, and until 2026-12-01 only the first was asked:

    1. The read is not itself expected to be refused (`GET /core/auth-config` is declared public
       while the `PUT` on the same path flips the tenant's login enforcement). The 200 the read gets
       says nothing about the write. Found 2026-11-12.

    2. ★ THE MIRROR (access probe run 336, 2026-12-01, index §CORE-60) ★ The declared WRITE is
       public and the read on that same path is deliberately NOT — a method-scoped public path.
       `POST /api/v1/vision/google/events` is public because Pub/Sub pushes it; `GET` on it is
       refused on purpose, which is the whole point of `_PUBLIC_METHODS` and of the derived cron
       method scoping (§CORE-50, §CORE-59). The planner recorded the POST's expectation and then
       sent a GET, so the correct 401 that method scoping exists to PRODUCE was graded against the
       POST's answer key and reported `locked_out` — on 47 paths across 12 of the 24 rotation
       modules. Nothing was leaked and nothing was locked out; the control was wrong, which is the
       §CORE-42.8 lesson again: when a control reports a finding, suspect the control.

    Neither case is dropped or guessed at. The write is reported UNPROBED with the reason, and only
    a preview host can measure it."""
    # ★ THE ORACLE IS GRADED AS WHOEVER SENDS IT (run 337, 2026-12-02, index §CORE-61) ★ The read
    # goes out carrying THIS persona's token, so the expectation it is judged against is THIS
    # persona's — asking the stranger's would be §CORE-60's defect with the personas swapped. For
    # `ANON` this is the identical answer it has always been.
    read_expect = expectation(persona, "GET", path, confinement=confinement)
    # TWO DIFFERENT FACTS, TWO DIFFERENT SENTENCES. Until 2026-12-02 both answered with the first
    # reason, so a row whose read IS refused (it simply has a read of its own) told the reader the
    # opposite of the truth. A gap that misnames its cause sends the reader hunting (§CORE-42.9),
    # and run 337 multiplied these rows by every persona, so the misnaming stopped being cosmetic.
    if path in (readable or ()):
        return WHY_READ_IS_ITS_OWN_PROBE
    if read_expect != EXPECT_REFUSE:
        return WHY_UNPROBED_WRITE
    if expectation(persona, method, path, confinement=confinement) != read_expect:
        return WHY_ORACLE_DISAGREES
    return ""


def plan_for_module(schema, module, personas=(ANON, REP, CROSS), base_url="", confinements=None,
                    unqualified=None):
    """Every probe this run will send, as data — so the plan can be inspected and proved before a
    single request leaves. A WRITE operation is never planned as a write against production: it is
    planned as the 405 oracle, which reaches the same gate and writes nothing.

    `confinements` maps a PERSONA LABEL to that account's own `confinement_from_me` (§CORE-42.11).
    Keyed by label and not by kind on purpose: two accounts in two tenants declare two different
    subtractions, and one tenant's switch must never decide another tenant's expectation. An absent
    entry is not an empty one — the rows become stated gaps, never ceiling-graded answers.

    `unqualified` maps a PERSONA to the reason it cannot ask its own question, even holding a valid
    credential (§CORE-90). Its operations are planned, counted and REPORTED as gaps, and nothing is
    sent on its behalf: an answer the probe could not grade must never be collected, because a
    collected answer is one somebody will read as a verdict."""
    ops = modules_from_schema(schema).get(module, ())
    conf = dict(confinements or {})
    prod = is_production(base_url)
    # THE ORACLE IS NOT ALWAYS VALID, and this is the half that was missing on 2026-11-12: a path
    # may carry BOTH a readable method and a gated write (`GET /core/auth-config` is declared public;
    # `PUT` on the same path flips the tenant's login enforcement). A GET there answers 200 because
    # the GET is genuinely public — which says NOTHING about the PUT, and read as the oracle it is a
    # false positive. A false positive in a security report is not a harmless cost: it trains the
    # reader to skim. So the oracle is planned only where a refusal is what a read must get, and
    # every write it cannot cover is REPORTED UNPROBED rather than dropped.
    readable = {p for m, p in ops if m in READ_METHODS}
    plan = []
    cannot_ask = dict(unqualified or {})
    for persona in personas:
        mine = conf.get(persona)        # THIS account's own tenant's subtraction, or None
        blocked = str(cannot_ask.get(persona) or "").strip()
        for method, path in ops:
            if blocked:
                # ★ SIGNING IN IS NOT QUALIFYING (§CORE-90) ★ The row exists so the gap is in the
                # report rather than in nobody's head, and NOTHING is sent: an answer nobody may
                # grade is worse than no answer, because it looks like one.
                plan.append({"persona": persona, "method": method, "path": path,
                             "probe": UNPROBED, "declared_method": method,
                             "expect": EXPECT_UNPROBED, "why": blocked})
                continue
            expect = expectation(persona, method, path, confinement=mine)
            # ★ A REQUEST THAT NAMES A RESOURCE NOBODY RESOLVED HAS NOT ASKED ABOUT IT (§CORE-114) ★
            # Asked ONCE, of the one home, before any branch decides how to send — because the
            # answer is the same whether the operation is a read, a write or the 405 oracle: the
            # placeholder names nothing, so the gate's refusal is about nothing.
            unresolved = why_unresolved(expect, path)
            if unresolved:
                plan.append({"persona": persona, "method": method, "path": path,
                             "probe": UNPROBED, "declared_method": method,
                             "expect": EXPECT_UNPROBED, "why": unresolved})
                continue
            if method in READ_METHODS:
                plan.append({"persona": persona, "method": method, "path": path,
                             "probe": DIRECT_PROBE,
                             "expect": expect})
                continue
            # A write — and TWO different things could be meant by probing one. ★ Run 337,
            # 2026-12-02, index §CORE-61 ★
            #
            # The 405 ORACLE is a READ. It acts with nobody's authority, it writes nothing, and
            # "may a confined employee reach this write" is the Manan question itself — so it is
            # planned for EVERY persona. Until 2026-12-02 this loop said `if persona != ANON:
            # continue`, which did not merely leave those questions unmeasured: it dropped the ROW,
            # so `coverage` reported `unprobed: 0` and 983 write operations platform-wide read as
            # fully measured for the two personas that matter most. A question not asked is not a
            # question answered, and §CORE-42.9 already forbids a gap that does not say so.
            #
            # A REAL write is the other thing, and nothing here relaxes it: only the stranger is
            # ever pointed at one, only off production, and `send_guard` refuses it again at the
            # moment of sending.
            if prod or persona != ANON:
                why = why_oracle_invalid(persona, method, path, readable, confinement=mine)
                if why:
                    plan.append({"persona": persona, "method": method, "path": path,
                                 "probe": UNPROBED, "declared_method": method,
                                 "expect": EXPECT_UNPROBED,
                                 "why": why})
                else:
                    plan.append({"persona": persona, "method": "GET", "path": path,
                                 "probe": METHOD_PROBE, "declared_method": method,
                                 "expect": expectation(persona, method, path, confinement=mine)})
            else:
                plan.append({"persona": persona, "method": method, "path": path,
                             "probe": DIRECT_PROBE,
                             "expect": expectation(persona, method, path, confinement=mine)})
    return tuple(plan)


def send_guard(probe, base_url):
    """THE LOCK. Raises rather than sending a write to a production host. `plan_for_module` already
    cannot emit one; this refuses it a second time at the moment of sending, because the whole value
    of this tool rests on the owner being able to trust that it only looks."""
    m = str(probe.get("method", "")).upper()
    if m in READ_METHODS:
        return True
    if is_production(base_url):
        raise AssertionError(
            f"REFUSED: {m} {probe.get('path')} is a write and {base_url or '<empty>'} is production. "
            "This probe is read-only against production by construction (see the 405 oracle).")
    return True


# ── 4. THE VERDICT ────────────────────────────────────────────────────────────────────────────────
OK = "ok"
LEAK = "leak"                    # answered a caller who must have been refused
GATE_NOT_REACHED = "gate_not_reached"   # the request got past auth to the router / validator
LOCKED_OUT = "locked_out"        # refused a caller whose own surface this is
FOREIGN_ROWS = "foreign_rows"    # one tenant's request carried another tenant's content
PEER_ROWS = "peer_rows"          # one employee's request carried a COLLEAGUE's content (§STOREOPS-07.65)
UNKNOWN = "unknown"              # neither refused nor plainly answered — reported, never assumed ok
PUBLIC_RECON = "public_recon"    # declared public AND hands a stranger the platform's own map
NOT_MEASURED = "not_measured"    # this run could not ask — a gap, stated, never a pass

SEVERITY = {LEAK: "high", FOREIGN_ROWS: "high", PEER_ROWS: "high", GATE_NOT_REACHED: "medium",
            LOCKED_OUT: "medium", PUBLIC_RECON: "medium", UNKNOWN: "low",
            NOT_MEASURED: "gap", OK: "none"}


def _discloses_shape(path):
    """Does this surface hand over the platform's OWN MAP — every route, every field name, every
    request shape? That is reconnaissance: it does not leak a tenant's data, it tells an attacker
    exactly where to aim. The three are the framework's own, so they are named with the fact above
    (`UNPUBLISHED_PLATFORM_OPS`) rather than guessed at from a path pattern."""
    p = "/" + str(path or "").strip("/")
    return any(p == d or p.startswith(d + "/") for _, d in
               ((m, pp) for m, pp in UNPUBLISHED_PLATFORM_OPS))


# A persona can be stopped by a door that is NOT the gate under test. Two-factor enforcement is the
# live one: the middleware answers `2fa_required` before any module gate is consulted, so the probe
# never reaches the question it came to ask. Read as a refusal that is a measurement, a tenant turning
# 2FA on would silently convert every module to "no leak found" — the exact shape of the accident this
# tool exists to prevent. It is therefore a GAP. No tenant has such a policy configured today, which
# is why this is a lock and not a fix.
BLINDED_MARKS = ("2fa_required", "two-factor authentication required")


def blinded_verdict(body=""):
    """NOT_MEASURED when the answer proves a different door stopped us; None when it does not."""
    text = (body if isinstance(body, str) else json.dumps(body, default=str)).lower()
    return NOT_MEASURED if any(mark in text for mark in BLINDED_MARKS) else None


# ── ★ AND THE SAME RULE FOR THE OTHER WAY AN ANSWER CAN BE UNJUDGEABLE ★ ─────────────────────────
# `blinded_verdict` catches a DIFFERENT DOOR having stopped us. This catches the other half: an
# expectation whose verdict turns on WHOSE ROWS came back cannot be judged when no marker names
# another tenant's content. Found 2026-11-27 (§CORE-53) while wiring the first real rep accounts:
# `EXPECT_NO_FOREIGN_ROWS` refused to judge such a body and `EXPECT_REACH` fell through to OK, so
# one branch honoured this module's own stated rule — "an empty marker set is never read as clean,
# because nothing declared means nothing identified" (owner 2026-10-30) — and the other did not.
# That is the one-branch-checks-and-another-does-not shape `_foreign_in` was made to close, in the
# EMPTY-SET direction, and it had no symptom because it only bites when exactly ONE tenant is
# declared — the state the platform enters the moment the first tenant's accounts exist and before
# the second's do.
#
# IT IS ASKED PER-BRANCH, NOT UP FRONT, AND THAT PLACEMENT IS THE POINT. A LOCKOUT is a fact about
# the DOOR and a refusal is a fact about the GATE; both are judgeable with no markers whatsoever.
# Refusing to judge them would trade one blind spot for another, and ★ NO LOCKOUT ★ is a defect of
# equal weight to a leak. So each branch answers its own door question FIRST and asks this only
# before it would read a body.
# ★ AND THE THIRD BRANCH THAT RECEIVES A BODY, ADDED 2026-12-16 (§CORE-97) ★ `EXPECT_PUBLIC` was
# left out of this set for as long as it existed, and its branch graded a declared-public answer by
# its STATUS alone — so the one body the platform hands to a STRANGER was the one body nothing asked
# whose content it carried. The row recorded `question: cross_tenant` throughout; §CORE-90's lesson
# one level down, a row is the record of a question and not its answer.
MARKER_DEPENDENT = frozenset({EXPECT_REACH, EXPECT_NO_FOREIGN_ROWS, EXPECT_PUBLIC})


# ── ★ AND THE THIRD WAY AN ANSWER CAN BE UNJUDGEABLE: THERE WAS NO ANSWER ★ ──────────────────────
# Found on access probe RUN 366, 2026-12-31, module `closing` (index §CORE-117), auditing a report
# that carried 311 probes and ZERO findings. One of the clean rows was
#     cross_tenant GET /api/v1/closing/metric-catalog
#       → 500 {"detail":"A system error occurred. Reference: …"}
# graded OK because no other tenant's marker appeared in the body. Nothing appeared in the body: the
# handler crashed, produced no rows at all, and the cross-tenant boundary was scored as HOLDING on an
# answer that was never given. A refusal proves a gate; a crash proves only that the code fell over.
#
# It is the same one-branch-checks-and-another-does-not shape as `judgeable_verdict`, one direction
# further out. `EXPECT_REACH` already held the rule privately — OK below the server-error range,
# UNKNOWN at or above it — and the other two branches that read a body held nothing, so each kept its
# own idea of what an unanswered request means. A TRANSPORT FAILURE is the same hole and worse:
# `_http` returns `(0, "URLError: …")` and its own docstring calls that "a fact about the run, never
# a pass", while both branches passed it.
#
# ★ THE RULE IS DRAWN AT THE EXPECTATION, NOT AT THE STATUS ★ — §CORE-113's lesson, deliberately
# repeated. A crash where a REFUSAL was expected is a fact about the DOOR: the gate did not refuse,
# the handler ran and fell over, and that is worth reporting. Folding it into the gaps would trade
# one blind spot for another, and ★ NO LOCKOUT ★ of the control itself applies to this module too.
def unanswered_verdict(expect, status):
    """NOT_MEASURED when the server gave no answer for this expectation to read; None when it did.
    PURE. ONE home — the ONLY place in this module that compares a status against the server-error
    range — so a branch cannot keep a rule of its own about what an unanswered request means."""
    if expect not in MARKER_DEPENDENT:
        return None
    code = int(status or 0)
    return NOT_MEASURED if code == 0 or code >= 500 else None


def judgeable_verdict(expect, foreign_markers=()):
    """NOT_MEASURED when this expectation's verdict turns on markers and none were declared; None
    when the answer can be judged. PURE. ONE home, so a branch cannot keep its own rule."""
    if expect in MARKER_DEPENDENT and not tuple(m for m in (foreign_markers or ()) if str(m).strip()):
        return NOT_MEASURED
    return None


# A GAP MUST NAME ITS CAUSE (index §CORE-42.9). The first measured run (2026-11-28) reported 23
# `not_measured` rows with `why: None` — a gap that does not say why it exists sends the reader
# hunting the wrong thing, which is exactly what §CORE-42.8 cost five runs. The reasons live HERE,
# beside the rules that produce them, and `MARKER_DEPENDENT` is DEREFERENCED rather than re-spelled.
WHY_UNPROBED_WRITE = ("a read of this path is not expected to be refused, so the 405 oracle cannot "
                      "measure this write; it needs a preview host")
WHY_NO_FOREIGN_DECLARED = ("this expectation is judged by whether another tenant's rows came back, "
                           "and no other tenant is declared for this account — so the question was "
                           "never asked (it is NOT a clean answer)")
WHY_NO_PEER_DECLARED = ("this expectation is judged by whether a COLLEAGUE's rows came back, and "
                        "no second employee in this tenant declares a person marker — so the "
                        "question was never asked (it is NOT a clean answer)")
WHY_ORACLE_DISAGREES = ("the declared write on this path is PUBLIC while the read the 405 oracle "
                        "would send is refused on purpose (a method-scoped public path), so the "
                        "read's answer cannot judge the write; it needs a preview host")
WHY_READ_IS_ITS_OWN_PROBE = ("this path also serves a read, which is probed in its own right, so "
                             "the read's answer is about the READ and cannot stand in for the "
                             "write's; it needs a preview host")
WHY_OTHER_DOOR = ("a different door stopped this probe before the gate under test, so nothing about "
                  "that gate was measured")
WHY_NO_CONFINEMENT = ("this employee's own tenant declares what is subtracted from their surface "
                      "(the role's per-function switch and the tenant's business type) and neither "
                      "could be read for this account, so there is no standard to grade the answer "
                      "against (it is NOT a clean answer)")


# EVERY reason a gap can carry, in one tuple — so a reader (and a test) can ask the module what the
# complete set is instead of keeping a list of its own that goes stale the day a fourth is added.
WHY_CROSS_IS_PLATFORM_ADMIN = ("the account configured for the cross-tenant persona holds PLATFORM "
                               "authority (the server's own `/me` says so), so everything it reaches "
                               "in another tenant is correct by design and nothing it is refused is "
                               "a boundary — this persona needs an admin of a tenant that is not the "
                               "house org, and until it has one the question was never asked (it is "
                               "NOT a clean answer)")
WHY_UNRESOLVED_PATH_PARAM = ("this path names a resource by a parameter the probe never resolved, "
                             "so the request goes out with the placeholder itself and asks about a "
                             "resource that cannot exist — a refusal proves no gate and a refusal of "
                             "a legitimate caller is no lockout, so the question was never asked (it "
                             "is NOT a clean answer); it needs a resolved id for this persona")
# A caller that does not know the status asks a DIFFERENT question from one reporting "the server
# answered with nothing", and `None` cannot mean both: `int(None or 0)` is 0, which IS an unanswered
# request. So "not given" has a name of its own and only a caller holding a real status gets a
# verdict about it — the §CORE-90 shape (a missing fact read as a measured one) in miniature.
NO_STATUS = object()
WHY_NO_BODY_TO_JUDGE = ("the server gave no answer for this question to read — it either returned a "
                        "server error or never answered at all, so no rows came back to be anyone's "
                        "and a crash proves no gate (a refusal would have); the question was never "
                        "asked (it is NOT a clean answer)")
WHY_REASONS = (WHY_UNPROBED_WRITE, WHY_READ_IS_ITS_OWN_PROBE, WHY_ORACLE_DISAGREES,
               WHY_NO_FOREIGN_DECLARED, WHY_NO_PEER_DECLARED, WHY_OTHER_DOOR,
               WHY_NO_CONFINEMENT, WHY_CROSS_IS_PLATFORM_ADMIN, WHY_UNRESOLVED_PATH_PARAM,
               WHY_NO_BODY_TO_JUDGE)


def not_measured_why(probe, foreign_markers=(), body="", status=NO_STATUS):
    """WHY this row could not be judged, in one sentence. PURE. Returns "" when the row is not a
    gap, so a caller cannot attach a reason to a measured answer."""
    expect = probe.get("expect")
    if probe.get("probe") == UNPROBED or expect == EXPECT_UNPROBED:
        # The ROW's own reason wins: two different facts make a write unmeasurable and a gap that
        # misnames its cause sends the reader hunting the wrong thing (§CORE-42.9).
        return probe.get("why") or WHY_UNPROBED_WRITE
    if expect == EXPECT_NO_CONFINEMENT:
        return WHY_NO_CONFINEMENT
    text = body if isinstance(body, str) else json.dumps(body, default=str)
    if blinded_verdict(text):
        return WHY_OTHER_DOOR
    # ASKED BEFORE THE MARKER SET, because a crash is the PROXIMATE cause: when there is no body at
    # all, "no other tenant is declared" is true and beside the point, and a gap that misnames its
    # cause sends the reader hunting the wrong thing (§CORE-42.9).
    if status is not NO_STATUS and unanswered_verdict(expect, status) == NOT_MEASURED:
        return WHY_NO_BODY_TO_JUDGE
    if judgeable_verdict(expect, foreign_markers) == NOT_MEASURED:
        return WHY_NO_PEER_DECLARED if probe.get("question") == Q_PEER else WHY_NO_FOREIGN_DECLARED
    return ""


def _foreign_in(text, markers):
    """Is another tenant's content in this body? ONE home, so every expectation that can receive a
    body asks the same question the same way — a second copy of this loop is how one branch ends up
    checking and another not (which is exactly what happened before 2026-11-23)."""
    return any(m and str(m) in text for m in (markers or ()))


def whose_rows_verdict(probe):
    """WHICH leak this is. ONE home, so both body-reading branches name it identically and a reader
    can tell a cross-tenant leak from a cross-colleague one without reading the markers."""
    return PEER_ROWS if probe.get("question") == Q_PEER else FOREIGN_ROWS


def verdict(probe, status, body="", foreign_markers=()):
    """What the answer means. Pure: no network, no clock, no state.

    `foreign_markers` are strings belonging to the OTHER tenant (a store code, a company name) whose
    appearance in a body is the leak itself. An empty marker set is never read as "clean" — it is
    reported as `unknown`, because nothing declared means nothing identified (owner 2026-10-30)."""
    expect = probe.get("expect")
    code = int(status or 0)
    text = body if isinstance(body, str) else json.dumps(body, default=str)

    # Asked FIRST, before any expectation: if a different door stopped the probe, nothing about the
    # gate under test was measured, whatever the status code happens to be.
    blinded = blinded_verdict(text)
    if blinded:
        return blinded

    if expect == EXPECT_NO_CONFINEMENT:
        # ★ NOTHING DECLARED MEANS NOTHING IDENTIFIED ★ (owner 2026-10-30). The request went out and
        # was answered, but this employee's own tenant's subtraction could not be read, so there is
        # no standard to grade the answer against. Deliberately NOT `ok` and deliberately NOT a
        # finding: either would be an invented verdict (§CORE-42.4, §CORE-42.9).
        return NOT_MEASURED

    if expect == EXPECT_UNPROBED:
        # A gap, reported as a gap. It is deliberately NOT `ok`: a write this run could not measure
        # must appear in the report, or the next reader will believe the module was covered.
        return NOT_MEASURED

    if expect == EXPECT_PUBLIC:
        # A declared-public surface is not a gate failure — the gate is doing what it was told. But
        # one that hands a stranger the PLATFORM'S OWN MAP is a policy question somebody must answer,
        # and a probe that stayed silent about it would be reporting "clean" on the attacker's first
        # and easiest step. So it is surfaced as its own class, never folded into OK and never
        # mislabelled a leak.
        if 200 <= code < 300:
            # ★ WHOSE CONTENT DID THE STRANGER'S BODY CARRY (§CORE-97) ★ Asked FIRST, because a
            # measured leak outranks a policy note: `public_recon` is a fact about the PATH and
            # would otherwise mask a fact about the ROWS. Asked of the SAME one home every other
            # body-reading branch asks, so this branch cannot keep an idea of its own.
            if _foreign_in(text, foreign_markers):
                return whose_rows_verdict(probe)
            # The policy note is judgeable with no markers at all — it is derived from the declared
            # platform surfaces, not from anything in the body — so it is settled before the
            # empty-marker question and a run with nothing declared still reports it.
            if _discloses_shape(probe.get("path")):
                return PUBLIC_RECON
            # And the other way: a public body that was ANSWERED and could not be asked whose
            # content it held is the gap it is, never a clean answer (owner 2026-10-30).
            blind = judgeable_verdict(expect, foreign_markers)
            if blind:
                return blind
        # ★ THE BLIND SPOT THIS BRANCH USED TO HAVE (closed 2026-11-23, run 327). Any non-2xx on a
        # declared-public path returned OK, so a public surface that refused EVERY caller was
        # reported as a pass. That is how `/api/v1/pos/public/w9/{token}` — the link a wholesale
        # customer is emailed to return their Form W-9 — answered `401 {"detail":"sign in to perform
        # this action"}` on production through 325 clean runs: the `pos` router's own router-level
        # gate refused it before the handler, and this probe called that fine. NO LOCKOUT is a defect
        # of equal weight to a leak (the agent doc says so and `LOCKED_OUT` already existed); it was
        # simply never reachable for an anonymous caller.
        #
        # Which 401s are correct is asked of the DECLARATION, not guessed from the path: a public
        # path that verifies a caller of its own may refuse a stranger; one that authenticates by a
        # capability it is handed (a link token, an HMAC, a cron secret) must not, because an
        # anonymous caller IS its intended caller.
        if (code in REFUSAL_CODES
                and not tm.public_path_verifies_its_own_caller(probe.get("path"))
                and not _discloses_shape(probe.get("path"))):
            return LOCKED_OUT
        # The door questions above are answerable from the status alone. This one is not: a declared
        # -public surface that CRASHED told a stranger nothing, so there is no body to ask whose
        # content it carried, and calling that OK is the run-366 false pass (§CORE-117).
        crashed = unanswered_verdict(expect, status)
        if crashed:
            return crashed
        # `_discloses_shape` is exempt on purpose: gating /openapi.json, /docs and /redoc is the
        # very change this probe reports PUBLIC_RECON to ask for, so the day the owner makes it the
        # finding must CLEAR — not turn into a lockout accusing the fix.
        return OK

    if expect == EXPECT_REFUSE:
        if code in REFUSAL_CODES:
            return OK
        # The 405 oracle. Reaching the ROUTER means the gate that should have refused never fired.
        if probe.get("probe") == METHOD_PROBE:
            return OK if code in REFUSAL_CODES else GATE_NOT_REACHED
        if code in (404, 405, 422):
            # Past auth, refused by routing or validation. Not data — but the gate did not answer.
            return GATE_NOT_REACHED
        if 200 <= code < 300:
            return LEAK
        return UNKNOWN

    if expect == EXPECT_REACH:
        if code == 403:
            return LOCKED_OUT
        # A crash is not reach and not refusal (§CORE-117), asked of the ONE home.
        crashed = unanswered_verdict(expect, status)
        if crashed:
            return crashed
        # ★ THE EMPLOYEE'S OWN SURFACE IS WHERE A CROSS-TENANT LEAK HIDES BEST ★ — found by the
        # integration test on 2026-11-23. This branch used to return OK for any answer under 500,
        # so a schedule or time-clock screen a rep is SUPPOSED to reach could hand back another
        # tenant's rows and the probe would call it clean. Whose rows came back is a separate
        # question from whether the door opened, and every answered body is now asked both.
        # The door opened. Whose rows came out is a SEPARATE question, and it cannot be asked at
        # all without a marker — so it is reported as the gap it is rather than as a clean answer.
        blind = judgeable_verdict(expect, foreign_markers)
        if blind:
            return blind
        leak = _foreign_in(text, foreign_markers)
        if leak:
            return whose_rows_verdict(probe)
        return OK

    if expect == EXPECT_NO_FOREIGN_ROWS:
        if code in REFUSAL_CODES:
            return OK                       # the gate answered; no marker was needed to judge that
        crashed = unanswered_verdict(expect, status)
        if crashed:
            return crashed                  # ★ the run-366 false pass: no rows came back to be anyone's
        blind = judgeable_verdict(expect, foreign_markers)
        if blind:
            return blind                    # was `UNKNOWN` — a thing we could not ASK is a GAP, and
        return whose_rows_verdict(probe) if _foreign_in(text, foreign_markers) else OK

    return UNKNOWN


def findings(results):
    """Only what is wrong, worst first — a report nobody reads is a control nobody has. A GAP is not
    a finding and is not listed here: it is counted by `coverage` instead, so a hundred unmeasurable
    writes can never bury one real leak. Both are reported; they are not reported as the same thing."""
    bad = [r for r in results if r.get("verdict") not in (OK, NOT_MEASURED)]
    order = {"high": 0, "medium": 1, "low": 2, "gap": 3, "none": 4}
    return tuple(sorted(bad, key=lambda r: (order.get(SEVERITY.get(r.get("verdict"), "low"), 4),
                                            str(r.get("path")))))


def gaps(results):
    """What this run could not ask, as data — the honest other half of a clean report."""
    return tuple(sorted((r for r in results if r.get("verdict") == NOT_MEASURED),
                        key=lambda r: (str(r.get("path")), str(r.get("declared_method")),
                                       str(r.get("question")))))


def coverage(schema, module, results, accounts=()):
    """What this run actually measured, and what it did NOT — stated, never implied. A persona with
    no credential is reported as `skipped`, so a run with no test accounts can never read as a pass.

    Every declared account is named SEPARATELY. Two reps in one tenant are two measurements, and
    rolling them into one "rep: ran" would hide the case where only one of them could sign in.

    A PROBE IS A QUESTION, NOT A REQUEST (§CORE-42.10). One answer that is judged both for another
    tenant's rows and for a colleague's counts as two, because two things were asked of it — and if
    only one of them could be judged, the other must show up here as the gap it is."""
    ops = modules_from_schema(schema).get(module, ())
    # The three kinds are always listed, present or not; each declared account is listed as well, so
    # a reader can see WHICH identity was blind rather than only that something was.
    names = list(PERSONAS) + [a["label"] for a in accounts if a["label"] not in PERSONAS]
    per = {}
    for persona in names:
        rows = [r for r in results if r.get("persona") == persona]
        sent = [r for r in rows if r.get("verdict") != NOT_MEASURED]
        # ★ RAN MEANS SENT SOMETHING THAT COULD BE GRADED (§CORE-90) ★ This asked only whether the
        # persona appeared in the results at all, so a persona whose EVERY row is a stated gap —
        # exactly what an unqualified cross-tenant account now produces — read as having run, and a
        # run holding no cross-tenant measurement at all read as `measured: True`. A row is not a
        # measurement; it is the record of a question, answered or not.
        ran = bool(sent)
        if persona == REP and accounts:
            # With accounts declared, the bare kind is satisfied by its accounts rather than by a
            # persona of its own — otherwise a fully measured multi-tenant run could never read
            # as measured.
            ran = ran or any(r.get("persona") == a["label"] and r.get("verdict") != NOT_MEASURED
                             for a in accounts if a["kind"] == REP for r in results)
        per[persona] = {"probes": len(sent), "unprobed": len(rows) - len(sent),
                        "state": "ran" if ran else "skipped"}
    return {"module": module, "operations": len(ops), "personas": per,
            "accounts": tuple(a["label"] for a in accounts),
            "unprobed": len(gaps(results)),
            "measured": all(v["state"] == "ran" for v in per.values())}


# ────────────────────────────────────────── LIVE ──────────────────────────────────────────────────
# Nothing below this line is imported by the harness. Network only.

def _http(method, url, headers=None, timeout=25, limit=4000):
    """One request. `limit` CAPS how much of a body is read — deliberately small for a probe, so a
    report of a leak never itself becomes a copy of the leaked rows. `limit=None` reads in full and
    is used for the route table only, which is the app's own public schema and holds no tenant data.
    (The cap was a real defect on 2026-11-12: the 2.2 MB schema came back truncated and unparseable.)"""
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url, method=str(method).upper(),
                                 headers={"User-Agent": "metricspro-security-probe", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read() if limit is None else r.read(limit)
            return r.status, raw.decode("utf8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(1000).decode("utf8", "replace")
    except Exception as e:  # a transport failure is a fact about the run, never a pass
        return 0, f"{type(e).__name__}: {e}"


def fetch_schema(base_url):
    status, body = _http("GET", base_url.rstrip("/") + "/openapi.json", timeout=90, limit=None)
    if status != 200:
        raise SystemExit(f"cannot read the route table from {base_url}: HTTP {status}")
    return json.loads(body)


def sign_in(account):
    """A real sign-in, the way the browser does it — Supabase Auth, email + password → JWT. Takes an
    ACCOUNT ROW and resolves its password from the named secret here, at the last possible moment, so
    the value never travels through the plan or the report. Returns None (never raises, never
    guesses) when the credential is not configured, and the run reports that persona as `skipped`."""
    if isinstance(account, str):      # a bare persona kind: the original single-identity form
        creds = PERSONAS.get(account, {}).get("creds") or ()
        if not creds:
            return None
        email, password = os.environ.get(creds[0]), os.environ.get(creds[1])
    else:
        email, password = account.get("email"), os.environ.get(account.get("password_env", ""))
    sb_url, sb_key = os.environ.get("SUPABASE_URL"), sign_in_key()
    if not (email and password and sb_url and sb_key):
        return None
    import urllib.error
    import urllib.request
    body = json.dumps({"email": email, "password": password}).encode()
    req = urllib.request.Request(
        sb_url.rstrip("/") + "/auth/v1/token?grant_type=password", data=body, method="POST",
        headers={"apikey": sb_key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read())["access_token"]
    except Exception:
        return None


# ── THE SIGN-IN KEY — one home, dereferenced (index §CORE-42.8) ──────────────────────────────────
# WHY THIS EXISTS. For five runs (2026-11-23 .. 2026-11-27) every signed-in persona reported
# `skipped / measured: False` for "no credential", and the credential was present the whole time
# under the HOUSE's own name. This file had invented `SUPABASE_ANON_KEY`; the platform calls that
# fact `SUPABASE_KEY` (`app/core/config.Settings.SUPABASE_KEY`, the fallback
# `app/core/database.get_supabase` already uses). A second name for one fact is the duplicate defect
# CLAUDE.md forbids, and here it disabled THE CONTROL: the probe reported a gap it had manufactured,
# which is precisely the accident §CORE-42 exists to prevent.
#
# ★ A SERVICE-CLASS CREDENTIAL IS REFUSED, NOT USED ★ `apikey` on /auth/v1/token is a PUBLIC key by
# design. If the house variable ever holds a service_role key, presenting it here would hand a
# privileged credential to an auth endpoint, so this returns None and the persona is reported
# unmeasured — the same answer as "no key", because an unusable key is not a key.
_SERVICE_PREFIXES = ("sb_secret_",)


def _is_service_class(key):
    """True when this key is a service_role credential. Never raises, never logs the value."""
    k = str(key or "")
    if k.startswith(_SERVICE_PREFIXES):
        return True
    parts = k.split(".")
    if len(parts) != 3:                      # not a JWT; a publishable key is anon-class
        return False
    import base64
    try:
        pad = parts[1] + "=" * (-len(parts[1]) % 4)
        return json.loads(base64.urlsafe_b64decode(pad)).get("role") == "service_role"
    except Exception:
        return False                         # undecodable is not evidence of privilege


def sign_in_key(env=None):
    """THE key a password grant is sent with. ONE HOME: the platform's own `SUPABASE_KEY`.

    `PROBE_SUPABASE_ANON_KEY` overrides it for the case where the probe must sign in against a
    DIFFERENT project than the backend reads — an explicit override, not a second name for the same
    fact. The legacy `SUPABASE_ANON_KEY` is still honoured so an environment already carrying it
    keeps working. Returns None when nothing usable is configured."""
    env = os.environ if env is None else env
    for name in ("PROBE_SUPABASE_ANON_KEY", "SUPABASE_ANON_KEY", "SUPABASE_KEY"):
        key = str(env.get(name, "") or "").strip()
        if key and not _is_service_class(key):
            return key
    return None


def _markers_for(accounts, persona):
    """The foreign set for one persona. The admin persona falls back to the original single
    declaration; every other identity DEREFERENCES `foreign_markers`, the stranger included.

    ★ THE STRANGER USED TO CARRY NONE (fixed 2026-12-16, §CORE-97) ★ justified in this docstring by
    *"it is refused before any body"*. MEASURED on production that day, the sentence was false: the
    middleware declares seventeen exact public paths plus the three platform surfaces, and four of
    them answer an anonymous request 200 WITH A BODY. A sentence cannot go red (§CORE-88), and this
    one had been wrong for as long as there were public paths — so the probe manufactured the empty
    marker set it would then have had to report as a gap.

    There is nothing to correct, only a derivation to stop overriding: `foreign_markers` skips the
    account's OWN tenant and returns every other tenant's declarations, and a stranger HAS no tenant
    of its own — so for the stranger that same derivation already answers correctly, every declared
    tenant is foreign."""
    if persona == CROSS:
        return tuple(m for m in str(os.environ.get(LEGACY_REP[2], "")).split("|") if m.strip())
    return foreign_markers(accounts, persona)


def unseeable_markers(accounts, persona):
    """Every marker that must NEVER appear in this identity's answer, BY QUESTION. ONE home: a
    caller asks for the set belonging to the question it is judging and cannot assemble its own.
    The two sets are deliberately NOT unioned — a match has to say which leak it is, and an empty
    set has to say which question went unasked."""
    return {Q_CROSS_TENANT: _markers_for(accounts, persona),
            Q_PEER: peer_markers(accounts, persona) if persona != ANON else ()}


def run(base_url, module, run_index=None, workers=4):
    import concurrent.futures as cf
    schema = fetch_schema(base_url)
    if module is None:
        module = rotation_pick(schema, run_index or 0)
    tokens = {ANON: ""}
    # ONE CONFINEMENT PER ACCOUNT, read with that account's own token (§CORE-42.11). Keyed by label,
    # because the subtraction belongs to that person's role and that person's tenant.
    confinements = {}
    accounts = probe_accounts()
    for account in accounts:
        tok = sign_in(account)
        if tok:
            tokens[account["label"]] = tok
            confinements[account["label"]] = fetch_confinement(base_url, tok)
    # The cross-tenant ADMIN persona is a different question from a rep of another tenant, and only
    # its own credential can ask it. Reps never stand in for it.
    cross_tok = sign_in(CROSS)
    # ★ AND HAVING THE CREDENTIAL IS NOT HAVING THE STANDING (§CORE-90) ★ The account must be able to
    # ask "does one tenant's request return ANOTHER tenant's rows" — a PLATFORM admin cannot, because
    # everything it reaches is correct by design. Asked of the server's own identity payload, never
    # assumed, and when it cannot be read the persona is a gap rather than a measurement.
    unqualified = {}
    if cross_tok:
        tokens[CROSS] = cross_tok
        if fetch_cross_standing(base_url, cross_tok) is None:
            unqualified[CROSS] = WHY_CROSS_IS_PLATFORM_ADMIN
    plan = [p for p in plan_for_module(schema, module, personas=tuple(tokens), base_url=base_url,
                                       confinements=confinements, unqualified=unqualified)]

    def one(p):
        """ONE request — and one ROW PER QUESTION that request can settle (§CORE-42.10)."""
        if p.get("probe") == UNPROBED:
            # Nothing is sent. The row exists so the gap is in the report rather than in nobody's head.
            return [{**p, "status": None, "verdict": NOT_MEASURED,
                     "severity": SEVERITY[NOT_MEASURED], "body": "",
                     "why": str(p.get("why") or "").strip() or not_measured_why(p)}]
        send_guard(p, base_url)
        headers = {"Authorization": f"Bearer {tokens[p['persona']]}"} if tokens.get(p["persona"]) else {}
        status, body = _http(p["method"], base_url.rstrip("/") + p["path"], headers)
        # EVERY signed-in answer is checked for content that is not this caller's, not only the
        # admin's — and for BOTH meanings of that: another TENANT's rows and a COLLEAGUE's rows.
        # Which questions one answer can settle is asked of `questions_for`, never decided here.
        unseeable = unseeable_markers(accounts, p["persona"])
        rows = []
        for question in questions_for(p["persona"], p.get("expect")):
            pq = {**p, "question": question}
            marks = unseeable[question]
            v = verdict(pq, status, body, foreign_markers=marks)
            row = {**pq, "status": status, "verdict": v, "severity": SEVERITY.get(v, "low"),
                   "body": body[:300] if v != OK else ""}
            # A GAP NAMES ITS CAUSE (§CORE-42.9), dereferenced — never a reason invented here.
            if v == NOT_MEASURED and not str(row.get("why") or "").strip():
                row["why"] = not_measured_why(pq, marks, body, status)
            rows.append(row)
        return rows

    results = []
    with cf.ThreadPoolExecutor(workers) as ex:
        for rows in ex.map(one, plan):
            results.extend(rows)
    cov = coverage(schema, module, results, accounts=accounts)
    return {"base_url": base_url, "module": module, "run_index": run_index, "coverage": cov,
            "findings": findings(results), "gaps": gaps(results),
            "probes": len(results) - cov["unprobed"]}


def main(argv):
    base = os.environ.get("PROBE_BASE_URL", "https://api.metricspro.tech")
    module = run_index = out = None
    for i, a in enumerate(argv):
        if a == "--module":
            module = argv[i + 1]
        elif a == "--rotate":
            run_index = int(argv[i + 1])
        elif a == "--base":
            base = argv[i + 1]
        elif a == "--out":
            out = argv[i + 1]
        elif a == "--rotate-date":
            # The door a SCHEDULED run should come through: a calendar date, not a day-of-year
            # (§CORE-124). `--rotate-date today` asks for today in UTC.
            from datetime import datetime as _dt, timezone as _tz
            day = argv[i + 1]
            if day == "today":
                day = _dt.now(_tz.utc).date().isoformat()
            module = rotation_pick_for_date(fetch_schema(base), day)
            if module is None:
                print("no module for that date — the rotation anchor names a module that is no "
                      "longer served; re-anchor it deliberately, never by default")
                return 2
            run_index = None
        elif a == "--schedule":
            from datetime import datetime as _dt, timezone as _tz
            sch = fetch_schema(base)
            start = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith("-") \
                else _dt.now(_tz.utc).date().isoformat()
            for d, m, t in rotation_schedule(sch, start, 24):
                print(f"{d}  {m:12s} {t:9s}  {tier_reason(m)}")
            return 0
        elif a == "--list":
            for m in rotation(fetch_schema(base)):
                print(f"{m:12s} {risk_tier(m):9s} {tier_reason(m)}")
            return 0
    report = run(base, module, run_index)
    text = json.dumps(report, indent=2, default=str)
    if out:
        with open(out, "w") as fh:
            fh.write(text)
    cov = report["coverage"]
    print(f"module {report['module']}: {report['probes']} probes, "
          f"{len(report['findings'])} finding(s), {cov['unprobed']} unprobed, "
          f"measured={cov['measured']}")
    for persona, st in cov["personas"].items():
        print(f"  {persona}: {st['state']} ({st['probes']} probes, {st['unprobed']} unprobed)")
    for f in report["findings"]:
        print(f"  [{f['severity']}] {f['verdict']}: {f['persona']} {f['method']} {f['path']} "
              f"→ HTTP {f['status']}")
    # A finding is reported, never thrown: the schedule must keep running and the report is the
    # deliverable. The caller decides what fails a build.
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
