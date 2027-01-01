#!/usr/bin/env python3
"""A PERSON LITERAL IS NOT PUBLISHED — NOT THE OWNER'S NAME (§A), NOT A ROSTER ADDRESS (§B).
(DB-free, stdlib only.)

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

★ §B — A ROSTER EMAIL ADDRESS IS A PERSON LITERAL TOO (OWNER DIRECTIVE 2027-01-01).

Found by scanning the whole published history on 2027-01-01: **57 real employee email addresses**
in the shipped tree, 35 of them in one migration's comments, each printed beside the store that
person is granted. No credential was exposed; the addresses were. The occurrences were incident
write-ups — somebody diagnosed a real outage and wrote down exactly who it hit, which is good
practice in a PRIVATE repository and a disclosure in a public one.

This is §A's class one step out: §A forbade ONE person's name, and nothing extended the reasoning to
everybody else's login. So the fix is the same home, not a sibling harness (the duplicate rule).

WHAT §B FORBIDS, BY SHAPE AND NEVER BY A LIST OF ADDRESSES — the list would publish what it protects:
  · ANY address at a consumer-mail domain. A personal mailbox is never house configuration.
  · A PERSON-SHAPED local part (`first.last`, `first_last`) at a domain that is not a placeholder.
Neither needs a tenant's name, so RULE TWO holds: no tenant vocabulary enters this file.

★ HONEST LIMIT, AND SAY IT RATHER THAN PRETEND OTHERWISE: an initials-only mailbox (`dc@`, `rj@`)
is not person-shaped and §B cannot see it. Two such addresses were redacted BY HAND in the same
change. Shape catches the class; it does not catch every instance, and a reviewer still reads.

★ WHY THE RULE IS A SHAPE AND NOT THE DOMAIN LIST THE SCAN STARTED FROM: the scan's own domain list
MISSED TWO REAL ADDRESSES — one at a `.us` variant of a domain listed as `.com`, and one whose
domain was MISSPELLED with a tripled letter. A list of what you already know is not a control.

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

# ══ §B A ROSTER EMAIL ADDRESS IS A PERSON LITERAL TOO ════════════════════════════════════════════
# The needles are SHAPES, declared here, never a list of real addresses — see the docstring.

#: Mailbox providers an individual uses. An address here is somebody's personal mailbox, never config.
CONSUMER_MAIL = {
    "gmail.com", "googlemail.com", "yahoo.com", "hotmail.com", "outlook.com", "live.com",
    "aol.com", "icloud.com", "me.com", "mac.com", "proton.me", "protonmail.com", "gmx.com",
    "yandex.com", "zoho.com", "msn.com", "comcast.net", "verizon.net", "att.net", "sbcglobal.net",
}
#: Domains reserved for documentation and tests (RFC 2606 / RFC 6761). A name here identifies nobody.
PLACEHOLDER_TLDS = (".test", ".example", ".invalid", ".localhost")
PLACEHOLDER_DOMAINS = {"example.com", "example.org", "example.net", "localhost"}

#: `first.last` / `first_last` — how a roster mints a login out of a person's name.
PERSON_LOCAL = re.compile(r"^[a-z]{2,}[._][a-z]{2,}")
#: Not preceded by `:` or `/`, so a `user:pass@host` URL authority is not read as an address.
ADDRESS = re.compile(r"(?<![:/\w.-])([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")

#: Files where a person-shaped address is NOT a roster address. Every entry carries its reason.
ADDRESS_ALLOW = {
    # synthetic duplicate-name fixture: two same-named staff at a throwaway domain, the POINT of it
    "backend/harness_cash_pickup_who_worked.py",
    # this file, which has to name the shapes it forbids
    "backend/harness_owner_name_not_in_declarations.py",
    # the unit test for §B, which feeds synthetic person-shaped addresses IN to prove they are caught
    "backend/tests/unit/test_a_roster_address_is_not_published.py",
}


def roster_addresses(text):
    """Every address in `text` that names a person. Empty means none — never "none found"."""
    out = []
    for m in ADDRESS.finditer(text):
        local, domain = m.group(1).lower(), m.group(2).lower()
        placeholder = (domain.endswith(PLACEHOLDER_TLDS)
                       or domain in PLACEHOLDER_DOMAINS
                       or domain.endswith(".example.com"))
        if domain in CONSUMER_MAIL or (PERSON_LOCAL.match(local) and not placeholder):
            out.append(m.group(0))
    return out


addr_offenders = {}
addr_scanned = 0
for f in files:
    if f in ADDRESS_ALLOW:
        continue
    try:
        with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
            src = fh.read()
    except (OSError, UnicodeDecodeError):
        continue
    addr_scanned += 1
    found = roster_addresses(src)
    if found:
        addr_offenders[f] = sorted(set(found))[:5]

check("B1 no shipped file carries a roster email address", addr_offenders, {})
if addr_offenders:
    for f, found in sorted(addr_offenders.items()):
        FAIL.append(f"      {f}: {len(found)} address(es)")

# A sweep that read nothing passes vacuously, which is the failure this check exists to catch.
check("B2 the address sweep really read the repository", addr_scanned > 500, True)

# ── §B NEGATIVE CONTROLS — both halves of the rule must be able to go RED ────────────────────────
check("B3 ARMED CONTROL — a person-shaped local part at a real domain is caught",
      roster_addresses("contact first.last@a-real-company.co.uk please"),
      ["first.last@a-real-company.co.uk"])
check("B4 ARMED CONTROL — any address at a consumer-mail domain is caught",
      roster_addresses("login atg9999@gmail.com"), ["atg9999@gmail.com"])
check("B5 OVER-CATCH CONTROL — a placeholder domain is left alone, so fixtures still work",
      roster_addresses("john.smith@example.com rep.one@example.test a@b.invalid"), [])
check("B6 OVER-CATCH CONTROL — a role mailbox is left alone whatever the domain",
      roster_addresses("support@metricspro.tech sales@vendor.com hr@house.co"), [])
check("B7 OVER-CATCH CONTROL — a `user:pass@host` URL is not an address",
      roster_addresses("postgres://u:hunter2@db.internal.net:5432/app"), [])
check("B8 the allowlist is not stale — each entry still carries an address it excuses",
      [f for f in sorted(ADDRESS_ALLOW)
       if os.path.exists(os.path.join(ROOT, f))
       and not roster_addresses(open(os.path.join(ROOT, f), encoding="utf-8").read())],
      [])
check("B9 every address-allowlisted file still exists",
      [f for f in sorted(ADDRESS_ALLOW) if not os.path.exists(os.path.join(ROOT, f))], [])

print(f"\n{'=' * 78}")
for f in FAIL:
    print(f"  ✗ {f}")
print(f"  PASS {len(PASS)} / {len(PASS) + len(FAIL)}")
print(f"{'=' * 78}")
sys.exit(1 if FAIL else 0)
