"""A CLAIM CANNOT NAME THE ACTOR — WHATEVER THE FIELD IS SPELLED (index §CORE-80).

THE DEFECT, found by the adversarial access probe (§CORE-42) on 2026-12-13 as the blast-radius
question behind a CLEAN `marketing` run. §CORE-79 had already declared the rule — a value that
arrived in the request cannot name who acted — and locked it in
`harness_audit_actor_one_home.claim_leaks`. But that lock asked a SEVEN-NAME list:

    WHO_KEYS = ("actor", "who", "uploaded_by", "returned_by", "verified_by", "uploader", "updated_by")

so the identical defect under any other spelling walked straight through. Measured on the tree the
day after §CORE-79 merged: 36 live sites, including

    helpdesk/router.py:613  ticket_events.actor      <- body.author_name
    closing/router.py:2125  expense_approved_by      <- payload.approved_by     (a money approval)
    closing/router.py:10298 mgmt_confirmed_by        <- payload.confirmed_by    (a cash pickup)
    remediation/router.py:330 requested_by           <- body.requested_by

THE CLASS: an ABSENCE lock that forbids a list of IDENTIFIERS is evadable by a second spelling. The
question has to be asked of the COLUMN — "is anything from the request being recorded as who did
this" — with an explicit, reasoned inventory of the exceptions, never of the attribute's name.

These tests are the failing-first proof: they exercise the lock's own sweep against planted source,
so they go red on the needle-list version and green on the question-shaped one.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import harness_audit_actor_one_home as L  # noqa: E402


def _leaks(src):
    return [w for _line, w in L.claim_leaks(src)]


def test_the_spelling_that_walked_through_is_caught():
    """Every spelling measured live on 2026-12-13 is a leak, not only the seven that were listed."""
    planted = '\n'.join([
        'row = {"actor": body.author_name, "event_type": "comment"}',
        'row2 = {"author": body.author}',
        'row3 = {"created_by": payload.created_by}',
        'row4 = {"created_by": body.get("employee_name")}',
        'row5 = {"requested_by": body.requested_by}',
        'row6 = {"expense_approved_by": (payload.approved_by or "DM")}',
        'row7 = {"saved_by": body.saved_by}',
    ])
    found = _leaks(planted)
    assert len(found) == 7, f"only caught {found}"


def test_a_server_resolved_identity_is_not_a_leak():
    """★ NO LOCKOUT for the honest call site ★ — the rule is about the REQUEST, not about the column."""
    clean = '\n'.join([
        'row = {"created_by": caller.get("email")}',
        'row2 = {"actor": audited_actor(server_label="agent", claimed=body.author_name)}',
        'row3 = {"approved_by": _acting.audited_actor_label(server_label="DM", claimed=payload.approved_by)}',
        'row4 = {"requested_by": mgr.get("employee_id")}',
    ])
    assert _leaks(clean) == []


def test_by_what_means_is_not_by_whom():
    """`group_by` / `matched_by` / `resolved_by` name a METHOD, never a person. Flagging them would
    turn the lock into noise, which is how a lock gets switched off."""
    means = '\n'.join([
        'cfg = body.get("config")',
        'row = {"group_by": cfg, "matched_by": body.period, "resolved_by": body.how}',
    ])
    assert _leaks(means) == []


def test_the_claim_is_still_allowed_as_the_claimed_argument():
    """`claimed=` exists so a call site can SAY what it used to trust. It must stay clean."""
    assert _leaks('row = {"actor": audited_actor(server_label="x", claimed=body.actor)}') == []


def test_a_request_value_parked_in_a_local_still_counts():
    """The hop through a local is the shape the lock missed on its own first run."""
    src = '\n'.join([
        'by = (payload.released_by or "").strip()',
        'row = {"released_by": by}',
    ])
    assert len(_leaks(src)) == 1


def test_the_backend_tree_is_clean():
    """The sweep over backend/app, which is what actually fails the build."""
    leaks = []
    for p in L.app_files():
        rel = os.path.relpath(p, L.APP)
        for line, what in L.claim_leaks(L.read(p), p):
            if (rel, what) in L.EXCUSED:
                continue
            leaks.append(f"{rel}:{line} {what}")
    assert not leaks, "a request value names an actor at:\n  " + "\n  ".join(leaks)
