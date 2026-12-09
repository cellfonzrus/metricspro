#!/usr/bin/env python3
"""THE OWNER'S PERSONAL NAME IS NOT HOW A DECLARATION IS ATTRIBUTED. (DB-free, stdlib only.)

OWNER INSTRUCTION 2026-12-09, verbatim: *"don't use my name anywhere while declaring anything"*.

Said of the LuxeLink incentive payout structure, whose `commission_plan.notes` opened with "...plus
<name>'s four rulings of 2026-11-30" and therefore printed a private individual's name into an
EMPLOYEE-FACING document. The data was fixed the same day; this harness is the part that stops it
coming back, because the house rule is that a design fix ships with a check that FAILS THE BUILD
when the pattern reappears.

WHAT THIS FORBIDS: the owner's personal name used to attribute a directive, ask, ruling, report or
decision — in a comment, a docstring, a seeded string or user-facing copy. Write "the owner", or
"OWNER DIRECTIVE <date>", which carries the same authority and names nobody.

★ WHAT THIS DELIBERATELY ALLOWS, AND WHY EACH ONE WOULD BE A DEFECT TO "FIX". Four kinds of
occurrence are not attributions, and blanking them would break something real. Each is listed with
the reason, so a later reader does not helpfully delete the exception:

  · A SECURITY LOCK'S FORBIDDEN NEEDLE. `harness_operator_scope_enforcement`,
    `harness_operator_entry_enforcement` and `harness_pct_earned_installments` SEARCH for the name
    to prove no authorization path or money home contains a person literal. Removing the needle
    removes the control and the lock then passes vacuously.
  · A LOGIN / auth_id. The owner's own account label is how several fixtures look the user up.
    Renaming it makes the lookup miss and the test asserts nothing.
  · FIXTURE DATA ABOUT A PERSON — a cash handover's `counted_by`, an override's `override_by`.
    That is a record of who did something, not a declaration of policy.
  · PII / XSS TEST INPUT. The redaction and escaping harnesses feed a name-shaped address IN to
    prove it comes OUT redacted or escaped.
  · THE CONTACT ADDRESS ON THE LEGAL TERMS PAGE, which has to be a real mailbox.

Run: python3 harness_owner_name_not_in_declarations.py
"""
import os
import re
import subprocess
import sys

NAME = "sanjot"

#: Files where the name is NOT an attribution. Every entry carries its reason above.
ALLOW = {
    # security locks that search FOR the name
    "backend/harness_operator_scope_enforcement.py",
    "backend/harness_operator_entry_enforcement.py",
    "backend/harness_pct_earned_installments.py",
    # the owner's own login / auth_id, used to look the account up
    "backend/harness_self_keyset_home_store.py",
    "backend/fixtures_self_keyset_live.json",
    "backend/tests/unit/test_signed_in_is_the_user_greeted.py",
    "backend/tests/unit/test_payroll_run_flow.py",
    "backend/scratchpad/ma_upload_proof.py",
    "scratchpad/harness_pos_superadmin_gate.py",
    # fixture data about a person doing something
    "backend/harness_accountability_chain.py",
    # PII / XSS test INPUT, fed in to prove it is redacted or escaped
    "backend/harness_vision_behavior.py",
    "backend/harness_vision_ingest.py",
    "backend/harness_vectors_export_xss.json",
    # the real contact mailbox on the legal terms page
    "frontend/src/app/terms/page.tsx",
    # this file, which has to name what it forbids
    "backend/harness_owner_name_not_in_declarations.py",
}

EXTS = (".py", ".ts", ".tsx", ".sql", ".md", ".json")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

PASS, FAIL = [], []


def check(label, got, want):
    if got == want:
        PASS.append(label)
    else:
        FAIL.append(f"{label}\n      got:  {got!r}\n      want: {want!r}")


def tracked():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True)
    return [f for f in out.stdout.split() if f.endswith(EXTS)]


files = tracked()
check("A1 the file list is non-empty (a silent empty sweep would pass vacuously)",
      len(files) > 500, True)

offenders = {}
for f in files:
    if f in ALLOW:
        continue
    try:
        with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
            src = fh.read()
    except (OSError, UnicodeDecodeError):
        continue
    hits = [(i, ln.strip()[:110]) for i, ln in enumerate(src.split("\n"), 1)
            if NAME in ln.lower()]
    if hits:
        offenders[f] = hits

check("A2 no file outside the allowlist attributes anything to the owner by name",
      offenders, {})
if offenders:
    for f, hits in sorted(offenders.items()):
        for i, ln in hits:
            FAIL.append(f"      {f}:{i}: {ln}")

# Every allowlisted path must still EXIST and still contain the name. A stale entry is how an
# allowlist quietly grows into a blanket exemption.
missing = [f for f in sorted(ALLOW) if not os.path.exists(os.path.join(ROOT, f))]
check("A3 every allowlisted file still exists", missing, [])

inert = []
for f in sorted(ALLOW):
    p = os.path.join(ROOT, f)
    if not os.path.exists(p):
        continue
    try:
        with open(p, encoding="utf-8") as fh:
            if NAME not in fh.read().lower():
                inert.append(f)
    except (OSError, UnicodeDecodeError):
        pass
check("A4 no allowlist entry is stale — each one still carries the name it excuses",
      inert, [])

# ── NEGATIVE CONTROL — the sweep must be able to go RED ──────────────────────────────────────────
# A check that cannot fail is blinded, not passing. This re-runs the SAME predicate over a file
# that genuinely contains the name while pretending it is not allowlisted.
_probe = "backend/harness_accountability_chain.py"
_probe_hits = []
_pp = os.path.join(ROOT, _probe)
if os.path.exists(_pp):
    with open(_pp, encoding="utf-8") as fh:
        _probe_hits = [i for i, ln in enumerate(fh.read().split("\n"), 1) if NAME in ln.lower()]
check("A5 NEGATIVE CONTROL — the same predicate finds the name in a file known to carry it",
      len(_probe_hits) > 0, True)

# And the forbidden-attribution phrasings themselves must be absent from the shipped tree.
_phrases = re.compile(rf"({NAME}'s |{NAME}’s |owner {NAME}|\({NAME},|\({NAME}@\))", re.I)
_phrase_hits = {}
for f in files:
    if f in ALLOW:
        continue
    try:
        with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
            src = fh.read()
    except (OSError, UnicodeDecodeError):
        continue
    if _phrases.search(src):
        _phrase_hits[f] = _phrases.findall(src)[:3]
check("A6 none of the attribution phrasings survive anywhere outside the allowlist",
      _phrase_hits, {})

print(f"\n{'=' * 78}")
for f in FAIL:
    print(f"  ✗ {f}")
print(f"  PASS {len(PASS)} / {len(PASS) + len(FAIL)}")
print(f"{'=' * 78}")
sys.exit(1 if FAIL else 0)
