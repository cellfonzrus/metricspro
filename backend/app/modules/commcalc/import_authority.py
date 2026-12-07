"""ONE SURFACE — does a commcalc IMPORT-CHANNEL route ask WHAT THE CALLER MAY DO?

Index §COMMCALC-96. Written 2026-12-03 after the owner, shown the finding, said *"Fix it"*.

THE FINDING, and it is not "no gate exists" — the gate existed and was put on one half.
`_require_import_admin` has guarded the import channel since 2026-08-06, fail-closed, on core's
registered `import_health` settings area so an owner can grant it to one role. Every sweep's SAVE
asks it: `PUT /email-sweep/config`, `PUT /ftp-sweep/config`, `PUT /dlar/sweep/config`,
`PUT /b2b/sweep/config`, `PUT /epay/sweep/config`, `PUT /vip/sweep/config`. **Not one of their GETs
asked anything.** Six twins, one gated and one open — in the house's words, the same defect wearing
a hat (§CORE-57.1 named that shape on a supply route five days earlier).

What the open half returns is the configuration itself: the mailbox address and IMAP host, the FTP
host and path, the portal URL, the filename routing rules, the processed-file log — and
`GET /data-sources/{sid}/login/screenshot`, a rendered image of a browser session already signed in
at the carrier's portal. The ACTS were open too: the whole `live-login/*` family, which makes the
platform sign in at the vendor or carrier with the tenant's STORED password. The coverage ledger had
already written down that `POST /data-sources/{sid}/live-login/start` is the sibling of the supply
route §CORE-57.1 gated, "named here so nobody re-derives it". This is that payment.

WHY NOBODY'S BUILD CAUGHT IT. §CORE-57's platform sweep measures whether a route **can** ask — no
`authorization` parameter and no `Depends` — and ratchets that per module. Nearly every route here
CAN ask: it takes the token and uses it for attribution, then decides nothing with it. The ledger's
own docstring says judging whether a route that can ask asks the RIGHT thing "stays with the
module's own declaration, where its own vocabulary lives" — and commcalc, pinned in BOOTSTRAP
rather than self-declaring, had no declaration. So the half-gated surface was nobody's question.
This file is that question, for this surface.

WHY NOT `route_authority.py`, the name the other three modules use. The platform lock's B1c/B3
require that a module shipping `route_authority.py` be named in `SWEPT_BY_OWN_DECLARATION` and NOT
pinned — i.e. clean module-wide. commcalc has 647 routes and 180 that cannot ask at all, and the
coverage ledger is explicit that gating that many on guessed audiences "would be a worse defect
than the one it cures". So commcalc stays pinned and pays down BY SURFACE, which is what its own
ledger row says to do; this declaration covers the import channel and claims nothing about the rest.
The QUESTION still has one home — `app/core/route_authority.py` — and is dereferenced below, never
re-implemented.

★ NO LOCKOUT ★ is of equal weight to the leak. The gate chosen is the one this surface's own Save
buttons already ask, so nobody who can change an import channel today loses anything. What is taken
away is the ability to LOOK without being able to change, which is precisely the leak. The nightly
`/run-due` entrypoints carry the house run secret instead of a person's token — a different
principal — and gating them on a user right would stop every sweep in the platform; §CORE-59 is the
scar from treating a cron entrypoint as a named path, so they are excused BY NAME below and the
header they carry is dereferenced from its one home rather than spelled here again.

RULE TWO: no carrier, vendor or tenant is named here. The vocabulary below is commcalc's OWN.
"""
from __future__ import annotations

import os

from app.core import route_authority as _ra
# ONE HOME for "which header does a JWT-less scheduler present" (§CORE-59,
# `tenant_middleware.declares_cron_secret`). Dereferenced, never re-spelled: a rename there must not
# leave this lock quietly excusing nothing.
from app.core.tenant_middleware import _CRON_SECRET_PARAM

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))

# ── the vocabulary of ASKING ──────────────────────────────────────────────────────────────────────
# Each already exists and is already this surface's answer; no new rule, no second copy.
AUTHORITY_GATES = (
    "_require_import_admin",   # commcalc/router — the import-channel gate, on core's `import_health`
    "_can_edit_setting",       # core/router — the settings-area rule _require_import_admin asks
    "_require_admin",          # commcalc/router — the broader settings admin, where already used
)

# A scheduler presenting the house run secret is a DIFFERENT principal, not a weaker one.
SECRET_GATES = (_CRON_SECRET_PARAM,)

# ── the SUBJECT: which routes form the import channel ─────────────────────────────────────────────
# Path markers, not a hand-listed route set, so a NEW route on this surface is swept the day it
# ships instead of waiting to be added to a list — the §CORE-57 lesson about opt-in controls.
SURFACE_MARKERS = (
    "/email-sweep", "/ftp-sweep", "/dlar/sweep", "/b2b/sweep", "/epay/sweep", "/vip/sweep",
    "/data-sources", "/data-source/", "/custom-import", "/custom-import-types",
    # The arrivals board (§COMMCALC-107) names the attachments a mailbox received and the reports
    # they were filed as — the same audience as the mailbox screen itself, so it is swept here.
    "/report-arrivals",
)


def on_surface(row) -> bool:
    """Is this route part of the import channel? One answer, used by the lock and by nothing else."""
    p = str(row.get("path") or "")
    return any(mk in p for mk in SURFACE_MARKERS)


def classify_routes(rows=None) -> list[dict]:
    """Every commcalc route on this surface, with whether it asks. Dereferences the one home."""
    allrows = rows if rows is not None else _ra.classify_routes(
        MODULE_DIR, gates=AUTHORITY_GATES, secret_gates=SECRET_GATES)
    return [r for r in allrows if on_surface(r)]


# ── the excuses, each a sentence somebody can argue with ──────────────────────────────────────────
# The map may only SHRINK. The lock refuses an excuse without a reason behind it.
EXCUSED_WRITES = {
    "POST /email-sweep/run-due":
        "pg_cron entrypoint: carries the house run secret, not a person's token. A user right here "
        "would stop the nightly sweep for every tenant (§CORE-59).",
    "POST /ftp-sweep/run-due":
        "pg_cron entrypoint, same principal as above (§CORE-59).",
    "POST /dlar/sweep/run-due":
        "pg_cron entrypoint, same principal as above (§CORE-59).",
    "POST /b2b/sweep/run-due":
        "pg_cron entrypoint, same principal as above (§CORE-59).",
    "POST /epay/sweep/run-due":
        "pg_cron entrypoint, same principal as above (§CORE-59).",
    "POST /vip/sweep/run-due":
        "pg_cron entrypoint, same principal as above (§CORE-59).",
    "POST /data-sources/sweep/run-due":
        "pg_cron entrypoint, same principal as above (§CORE-59) — and the ONE door on this surface "
        "that also serves an interactive caller, who since 2026-12-04 must hold `import_health` "
        "like every other screen here. The excuse covers the CRON path only: the security pass "
        "found that the other path authenticated nobody, because these /run-due paths are "
        "allowlisted public for the scheduler and `require_org` only checked that an org id was "
        "non-empty. `harness_public_allowlist_lock.py` §I now fails the build on any cron door "
        "whose no-secret branch neither refuses nor reaches the caller (§CORE-68).",
}

EXCUSED_READS: dict[str, str] = {}


def ungated_writes(rows=None) -> list[dict]:
    """Every WRITE on this surface that asks nobody and is not excused by name. Must be EMPTY."""
    return _ra.ungated_writes(classify_routes(rows), EXCUSED_WRITES)


def ungated_reads(rows=None) -> list[dict]:
    """Every READ on this surface that asks nobody and is not excused by name. Must be EMPTY."""
    return _ra.ungated_reads(classify_routes(rows), EXCUSED_READS)
