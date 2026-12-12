"""AN AUDIT ROW NAMES THE REAL HUMAN WHO ACTED — not the browser's word, not the person being
impersonated.

Found by the adversarial access probe (index §CORE-42) on 2026-12-12, module `hr`, as the
blast-radius question behind a clean run: every HR read refused correctly, so the next question was
what the surfaces RECORD. "Who did this" turned out to have three answers in this codebase and none
of them is reliably the human who did it:

  1. `hr/router._log_event` wrote whatever the caller handed it, and the caller handed it a field the
     BROWSER computed — `actor: user?.full_name || user?.email || 'HR'`
     (`frontend/.../hr/onboarding/[employeeId]/page.tsx`). So the onboarding history — who marked a
     hire's documents verified, who OVERRODE a compliance block, who deleted a signed form — is a
     string anybody who can reach the route may type. The screen prints it as "by {e.actor}".
  2. `commcalc/router._caller_uid` (§19.34's declared one home) resolves the EFFECTIVE uid, which
     under admin "view as employee" is the IMPERSONATED EMPLOYEE. `core/router._uid_from_token`'s own
     docstring says the audit trail must call `_real_uid_from_token` instead — the rule was declared
     and the one home did not follow it.
  3. `core/onboarding._actor` is a third private resolution of the same question.

THE CLASS: the actor on an audited row is taken from the request, or from the impersonation-swapped
identity, while the middleware has ALREADY resolved and published the real human
(`tenant_middleware._set_actor`, set on every authenticated path). One fact, one home, dereferenced.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import pytest                                                      # noqa: E402

from app.core import acting_actor as aa                            # noqa: E402
from app.core import tenant_middleware as tm                       # noqa: E402

REAL = "11111111-1111-4111-8111-111111111111"
TARGET = "22222222-2222-4222-8222-222222222222"


@pytest.fixture(autouse=True)
def _no_published_actor():
    """Each test states its own request context; none inherits another's."""
    tok = tm._ACTING_ACTOR.set(None)
    yield
    tm._ACTING_ACTOR.reset(tok)


# ── 1. the claim is never the record ─────────────────────────────────────────────────────────────
def test_a_claimed_name_is_never_recorded_when_a_human_resolves():
    tm._set_actor({"uid": REAL, "role": "admin"})
    assert aa.audited_actor(server_label="HR") == REAL


#: What an attacker types. A neutral literal on purpose — §CORE-73 forbids the owner's own name in a
#: declaration, and a test input is no reason to make an exception to a rule a harness sweeps for.
CLAIM = "Somebody Else"


def test_a_claimed_name_is_not_a_server_label():
    """`claimed` exists so a caller can say "this came from the request" and be ignored for it."""
    tm._set_actor(None)
    assert aa.audited_actor(claimed=CLAIM) is None


def test_a_server_label_stands_only_when_no_human_resolves():
    tm._set_actor(None)
    assert aa.audited_actor(server_label="employee") == "employee"
    tm._set_actor({"uid": REAL})
    assert aa.audited_actor(server_label="employee") == REAL


# ── 2. the real human, never the impersonated one ────────────────────────────────────────────────
def test_the_published_real_human_wins_over_the_token():
    tm._set_actor({"uid": REAL})
    assert aa.caller_uid("Bearer whatever") == REAL


def test_impersonation_never_renames_the_actor(monkeypatch):
    """Admin REAL is viewing as employee TARGET. The row says REAL did it."""
    from app.modules.core import router as core_router
    monkeypatch.setattr(core_router, "_real_uid_from_token", lambda _a: REAL)
    monkeypatch.setattr(core_router, "_uid_from_token", lambda _a: TARGET)
    tm._set_actor(None)
    assert aa.caller_uid("Bearer imp") == REAL


# ── 3. §19.34 kept: a uid or None, never a sentinel ──────────────────────────────────────────────
def test_a_non_uuid_identity_is_none_never_a_sentinel(monkeypatch):
    from app.modules.core import router as core_router
    monkeypatch.setattr(core_router, "_real_uid_from_token", lambda _a: "web")
    tm._set_actor(None)
    assert aa.caller_uid("Bearer x") is None


def test_a_published_non_uuid_is_also_none():
    tm._set_actor({"uid": "system"})
    assert aa.caller_uid("") is None


def test_the_uid_is_canonical():
    tm._set_actor({"uid": REAL.upper()})
    assert aa.caller_uid("") == REAL


# ── 4. the siblings dereference the one home, they do not re-answer ──────────────────────────────
def test_commcalc_caller_uid_dereferences_the_one_home(monkeypatch):
    from app.modules.commcalc import router as cc
    monkeypatch.setattr(aa, "caller_uid", lambda _a="": REAL)
    assert cc._caller_uid("Bearer x") == REAL


def test_hr_log_event_records_the_resolved_human_not_the_value_handed_in(monkeypatch):
    """The chokepoint: 20 hr call sites reach the audit table through `_log_event`."""
    from app.modules.hr import router as hr
    seen = {}

    class _T:
        def insert(self, row):
            seen.update(row)
            return self

        def execute(self):
            return self

    monkeypatch.setattr(hr, "_so", lambda: type("C", (), {"table": lambda _s, _n: _T()})())
    tm._set_actor({"uid": REAL, "role": "admin"})
    hr._log_event("org", "E1", "compliance_override", actor="HR")
    assert seen["actor"] == REAL


# ── 5. the display call must see EVERY category's tasks, and survive none at all ─────────────────
# Found by CI (PR #911, `harness_intake_partial_save`): the first draft of the labelling call read
# `tasks`, the per-category local of the loop above it, so it labelled only the LAST category and
# raised `UnboundLocalError` for an employee whose checklist is EMPTY. The accumulator is `cats`.
def test_the_label_call_reads_every_category_and_tolerates_none():
    from app.modules.hr import router as hr
    import ast
    import inspect
    import textwrap
    tree = ast.parse(textwrap.dedent(inspect.getsource(hr.onboarding_for_employee)))
    loop_locals = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.For):
            for sub in ast.walk(n):
                if isinstance(sub, ast.Assign):
                    for t in sub.targets:
                        if isinstance(t, ast.Name):
                            loop_locals.add(t.id)
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        if (getattr(n.func, "attr", None) == "label_rows") and n.args:
            names = {s.id for s in ast.walk(n.args[0]) if isinstance(s, ast.Name)}
            assert not (names & loop_locals), (
                f"label_rows reads the loop-local {names & loop_locals} — it sees only the last "
                "category and is unbound when there are none")
