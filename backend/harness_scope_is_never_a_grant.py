"""§CORE-83 — A REPORTING SCOPE IS NOT A PERMISSION, for every default-closed data grant.

OWNER DIRECTIVE 2026-12-14, of the keys left over from §CORE-80: *"close the same way"*.

WHAT THIS LOCK HOLDS (§N):

  N0   the subject exists BY NAME (a lock must FAIL, not RAISE — §CORE-80's lesson: on a tree
       without the fix the module imports fine and merely lacks the name, so an import-only
       existence check passes and every later check raises instead of failing).
  N1-3 the one home answers the rule: scope never passes, an admin and an explicit grant do, an
       UNTICKED box is a refusal and not an absence.
  N4   the one home reads no scope AT ALL — matched on TOKENS, not on the word, because the
       module's own docstring explains in prose that scope is not read.
  N5-6 EVERY gate in the declared set refuses a company-wide scope and admits a grantee, asked
       through each gate's OWN fold.
  N7   every gate DEREFERENCES the one home — a correct rule nobody asks is how this defect
       survived §CORE-80.
  N8   NO NINTH COPY: nothing under app/ re-implements the resolution. Declared as a SET and
       compared both ways (§CORE-10 — never a size bound), with every excused file named in
       writing and N9 failing if an excuse goes stale.
  N10-13 the browser mirror: the closed set is DERIVED from the registry (so a key added later is
       closed without anybody editing the file), every declared-open key says so in its own help
       text, and every gated key is registered so an admin can actually tick it.

Run: `python3 harness_scope_is_never_a_grant.py` from the backend dir. DB-free.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from harnesslib import py_code_only                                        # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
APP = os.path.join(HERE, "app")

PASS = FAIL = 0
FAILED = []


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        FAILED.append(name)
        print(f"  FAIL {name}" + (f" — {detail}" if detail else ""))


def read(*parts):
    try:
        with open(os.path.join(*parts), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def both_ways(label, got, want):
    """§CORE-10: declare the set and compare it BOTH ways, never with a size bound."""
    missing, extra = sorted(set(want) - set(got)), sorted(set(got) - set(want))
    check(label, not missing and not extra,
          f"missing {missing} / unexpected {extra}")


# ── §N0 the subject, BY NAME ────────────────────────────────────────────────────────────────────
print("── §N the rule has one home, and every gate asks it ──")

HOME_SRC = read(APP, "core", "data_grant.py")
try:
    from app.core import data_grant as DG
except Exception as exc:                                    # pragma: no cover - the red path
    DG = None
    print(f"  (import failed: {exc})")

_named = bool(DG) and all(hasattr(DG, n) for n in ("holds", "holds_any", "SCOPE_IS_NEVER_A_GRANT"))
check("N0 the one home exists and declares its names "
      "(holds / holds_any / SCOPE_IS_NEVER_A_GRANT)", _named,
      "app/core/data_grant.py does not answer the rule — every later check would RAISE, and a lock "
      "must FAIL, not raise")
if not _named:
    print(f"\n  {PASS} passed, {FAIL} failed")
    sys.exit(1)

SCOPE_CALLER = {"role": "executive", "perms": {"scope": "all"}}
ADMIN = {"role": "admin", "perms": {}}


def granted(key):
    return {"role": "market_manager", "perms": {"scope": "store", "modules": {key: True}}}


# ── §N1–N4 the rule itself ──────────────────────────────────────────────────────────────────────
check("N1 a company-wide reporting scope grants nothing",
      DG.holds(SCOPE_CALLER, "imei_rebates") is False)
check("N2 an administrator and an explicit grantee both pass",
      DG.holds(ADMIN, "imei_rebates") is True
      and DG.holds(granted("imei_rebates"), "imei_rebates") is True
      and DG.holds({"perms": {"modules": ["imei_rebates"]}}, "imei_rebates") is True
      and DG.holds({"perms": {"data": {"imei_rebates": True}}}, "imei_rebates") is True)
check("N3 an UNTICKED box is a refusal, not an absence",
      DG.holds({"perms": {"modules": {"imei_rebates": False}}}, "imei_rebates") is False
      and DG.holds({"perms": {"data": {"imei_rebates": False}}}, "imei_rebates") is False,
      "`key in dict` asks only whether the key is PRESENT")

# ★ MATCH TOKENS, NOT THE WORD ★ — the module explains in PROSE that it does not read the scope, so a
# substring search over the raw file matches the explanation and passes for the wrong reason.
_home_code = py_code_only(HOME_SRC)
check("N4 the one home reads no scope at all",
      not re.search(r"\bscope\b", _home_code),
      "app/core/data_grant.py names `scope` in CODE, not only in its prose")

# ── §N5–N7 every gate ───────────────────────────────────────────────────────────────────────────
# (import path, fold attribute, the key it gates, whether the fold takes the key as an argument).
GATES = (
    ("app.modules.account.report_gates", "grant_allowed", "finance_statements", True),
    ("app.modules.account.report_gates", "grant_allowed", "residual_per_sub", True),
    ("app.modules.account.report_gates", "grant_allowed", "account_trends", True),
    ("app.modules.account.report_gates", "grant_allowed", "company_valuation", True),
    ("app.modules.commcalc.device_history", "device_commission_allowed", "device_commission", False),
    ("app.modules.commcalc.commission_statement", "statement_held_allowed", "statement_held", False),
    ("app.modules.commcalc.imei_rebate_report", "imei_rebates_allowed", "imei_rebates", False),
    ("app.modules.commcalc.ma_handset_cogs", "ma_handset_cogs_allowed", "ma_handset_cogs", False),
    ("app.modules.commcalc.device_cost_recon", "device_cost_recon_allowed", "device_cost_recon", False),
    ("app.modules.commcalc.whatif_gates", "whatif_report_allowed", "whatif_employee_payout", True),
    ("app.modules.commcalc.whatif_gates", "whatif_report_allowed", "whatif_byod_residual", True),
    ("app.modules.commcalc.whatif_gates", "whatif_report_allowed", "whatif_accessory_corr", True),
    ("app.modules.commcalc.whatif_gates", "whatif_report_allowed", "whatif_carrier_income", True),
    ("app.modules.crm.customer360", "customer_360_allowed", "customer_360", False),
    ("app.modules.crm.customer360", "customer_360_financial_allowed", "customer_360_financial", False),
    ("app.modules.asset.invoice_due", "invoice_due_allowed", "asset_invoice_due", False),
)
GATED_KEYS = tuple(dict.fromkeys(k for _, _, k, _ in GATES))


def _fold(path, attr):
    import importlib
    return getattr(importlib.import_module(path), attr)


_refused, _admitted = [], []
for path, attr, key, takes_key in GATES:
    try:
        fold = _fold(path, attr)
        args = (lambda c: (c, key)) if takes_key else (lambda c: (c,))
        if fold(*args(SCOPE_CALLER)) is False:
            _refused.append(key)
        if fold(*args(ADMIN)) is True and fold(*args(granted(key))) is True:
            _admitted.append(key)
    except Exception as exc:                                # a gate that raises has not answered
        print(f"        ({path}.{attr} raised {exc})")

both_ways("N5 every gated key refuses a company-wide reporting scope", _refused, GATED_KEYS)
both_ways("N6 every gated key still admits an administrator and its own grantee",
          _admitted, GATED_KEYS)

GATE_FILES = {
    "modules/account/report_gates.py", "modules/commcalc/device_history.py",
    "modules/commcalc/commission_statement.py", "modules/commcalc/imei_rebate_report.py",
    "modules/commcalc/ma_handset_cogs.py", "modules/commcalc/device_cost_recon.py",
    "modules/commcalc/whatif_gates.py", "modules/crm/customer360.py",
    "modules/asset/invoice_due.py",
}
_deref = {rel for rel in GATE_FILES
          if re.search(r"_dg\s*\.\s*holds", py_code_only(read(APP, *rel.split("/"))))}
both_ways("N7 every gate DEREFERENCES the one home", _deref, GATE_FILES)

# ── §N8–N9 no ninth copy ────────────────────────────────────────────────────────────────────────
# The resolution, as code: a scope read in the same expression as an admin-role read. That pair is
# the defect's fingerprint — a scope read on its own is a reporting SPAN question and legitimate.
COPY = re.compile(r"""get\(\s*["']scope["']\s*\)\s*==\s*["']all["']\s*\)?\s*"""
                  r"""or\s*\(\(?\s*caller\.get\(\s*["']role["']""")

# Every file that still pairs the two, each excused IN WRITING. These answer "is this caller
# management", which is a different question from "does this caller hold a default-closed grant":
# they gate a SETTINGS area (a declared posture — an explicit `perms.settings.<area>` switch wins
# when present) or a management surface with no grant key at all. Reported to the owner 2026-12-14,
# not swept in: taking access away on an unrelated screen unasked is not the instruction.
EXCUSED = {
    "modules/vision/router.py": "settings area — `perms.settings.vision` wins when declared",
    "modules/referral/router.py": "settings area — `perms.settings.referral` wins when declared",
    "modules/marketing/router.py": "settings area — `perms.settings.marketing` wins when declared",
    "modules/crm/router.py": "settings area — `perms.settings.crm` wins when declared",
    "modules/commcalc/pay_simulator.py": "`is_privileged` — who already reads every rep's pay on the "
                                         "Rep Commission Report; no grant key, not a data grant",
    "modules/storeops/pay_visibility.py": "the payroll domain's own ruling (`employee_pay_rates`), "
                                          "declared default-open for company-wide roles",
    "modules/commcalc/router.py": "`_can_view_carrier_residual` — declared default-OPEN unless the "
                                  "tenant sets residual visibility to 'permissioned'",
    "modules/core/self_lockout.py": "may this caller edit roles at all — a management test",
    "modules/core/import_health.py": "a management test, no grant key",
    "modules/core/router.py": "the /failures console — a per-page switch (`perms.pages['/failures']`) "
                              "wins when declared; a management test, no grant key",
}

_found = set()
for root, _dirs, files in os.walk(APP):
    for fn in files:
        if not fn.endswith(".py"):
            continue
        full = os.path.join(root, fn)
        rel = os.path.relpath(full, APP).replace(os.sep, "/")
        if COPY.search(py_code_only(read(full))):
            _found.add(rel)

check("N8 no NINTH copy of the resolution has appeared",
      not (_found - set(EXCUSED)),
      f"these files re-implement the rule instead of dereferencing it: {sorted(_found - set(EXCUSED))}")
check("N9 not one excuse has gone stale",
      not (set(EXCUSED) - _found),
      f"these files no longer carry the pattern and must leave EXCUSED: "
      f"{sorted(set(EXCUSED) - _found)}")

# ── §N10–N13 the browser mirror ─────────────────────────────────────────────────────────────────
print("── §N the browser mirror ──")
RBAC = read(REPO, "frontend", "src", "lib", "rbac.ts")

_registered = set(re.findall(r"\{\s*key:\s*'([a-z_0-9]+)'", RBAC))
check("N10 every gated key is registered, so an admin can actually tick it",
      not (set(GATED_KEYS) - _registered),
      f"not in DATA_GRANTS, so closing it locks a non-admin out with no way back: "
      f"{sorted(set(GATED_KEYS) - _registered)}")

check("N11 the closed set is DERIVED from the registry, not hand-listed",
      bool(re.search(r"SCOPE_IS_NEVER_A_GRANT\s*:\s*string\[\]\s*=\s*\n?\s*DATA_GRANTS", RBAC)),
      "a key added later would default OPEN, which is the wrong direction for a mistake to fall")

_open = re.search(r"SCOPE_OPENS_THESE_GRANTS\s*:\s*string\[\]\s*=\s*\[(.*?)\]", RBAC, re.S)
# Strip the `//` notes first: each entry carries the sentence that justifies it, and a quoted word
# inside that prose would read as a fifth declared-open key.
_open_body = re.sub(r"//[^\n]*", "", _open.group(1)) if _open else ""
_open_keys = set(re.findall(r"'([a-z_0-9]+)'", _open_body))
check("N12 not one gated key is on the declared-open list",
      bool(_open) and not (_open_keys & set(GATED_KEYS)),
      f"declared open {sorted(_open_keys)} overlaps the closed gates "
      f"{sorted(_open_keys & set(GATED_KEYS))}")
check("N13 every declared-open key is registered too (so the claim can be read on the screen)",
      not (_open_keys - _registered),
      f"declared open but not in DATA_GRANTS: {sorted(_open_keys - _registered)}")

# ── §N14 negative controls — this lock can go red ───────────────────────────────────────────────
print("── §N negative controls ──")


def _flipped(caller, key):
    """The rule with the defect put back."""
    return ((caller or {}).get("perms") or {}).get("scope") == "all"


check("N14 the rule check would go red against the defect",
      _flipped(SCOPE_CALLER, "imei_rebates") is True,
      "the negative control does not reproduce the defect, so N1 proves nothing")
check("N14b the copy sweep's pattern really matches the defect",
      bool(COPY.search('if (perms.get("scope") == "all") or ((caller.get("role") or "").lower() '
                       '== "admin"):')),
      "N8 cannot see a ninth copy, so it would pass vacuously")
check("N14c the copy sweep does NOT match a bare reporting-span read",
      not COPY.search('if scope == "all":'),
      "N8 would flag every legitimate span question and have to be excused into uselessness")

print("\n" + "=" * 90)
print(f"  {PASS} passed, {FAIL} failed")
if FAILED:
    for n in FAILED:
        print(f"    - {n}")
print("=" * 90)
sys.exit(1 if FAIL else 0)
