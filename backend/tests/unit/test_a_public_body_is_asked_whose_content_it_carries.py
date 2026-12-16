"""★ A DECLARED-PUBLIC BODY IS ASKED WHOSE CONTENT IT CARRIED ★ (access probe run 351, 2026-12-16)

Index §CORE-96. Found on the `platform` rotation — the four surfaces outside the API prefix — whose
verdict was the known policy note (`public_recon` ×9) and whose defect sat in the blast-radius
question after it: *the probe reads those bodies; does anything ask what is in them?*

THE DEFECT, in two halves that each hid the other.

1. `verdict`'s `EXPECT_PUBLIC` branch never read the body at all. It graded a declared-public answer
   by its STATUS — 2xx plus a declared path fact meant `public_recon`, anything else meant `ok` or
   `locked_out` — so a public surface answering a stranger with another tenant's rows was reported
   `ok`. Every other branch that can receive a body has asked `_foreign_in` since 2026-11-23; this
   one was left out, which is the one-branch-checks-and-another-does-not shape §L was made to close.

2. `_markers_for` handed the stranger an EMPTY marker set, justified in its own docstring by *"it is
   refused before any body"*. MEASURED on production the same day, that sentence is false: the
   middleware declares 17 exact public paths plus the three platform surfaces, and four of them
   answered an anonymous request **200 with a body** (`/core/auth-config`, `/core/signup-status`,
   `/core/password-policy/public`, `/billing/public-pricing`). A sentence cannot go red (§CORE-88),
   and this one had been wrong for as long as there were public paths.

So the row recorded `"question": "cross_tenant"` and the question was never asked — §CORE-90's
lesson one level down: *a row is not a measurement, it is the record of a question.* Either half
would have been caught by the other had the other been right.

HONEST LIMIT, stated because the probe's whole value rests on it: nothing is leaking through those
four bodies today. Each was re-read by hand on 2026-12-16 and carries policy and pricing — a
password policy, a signup switch, an `rbac_enabled` flag — and no tenant's rows. This closes a blind
spot; it does not repair a measured leak.

THE FIX IS TO DEREFERENCE WHAT WAS ALREADY THERE. `foreign_markers(accounts, label)` skips the
account's OWN tenant and returns every other tenant's declarations — and a stranger has no tenant of
its own, so for the stranger that derivation already answers correctly: every declared tenant is
foreign. The special case is deleted rather than corrected.
"""
import pytest

import security_probe as sp


FOREIGN = "ANOTHER-TENANT-1"
FOREIGN_BODY = '{"rows":[{"store":"' + FOREIGN + '"}]}'
OWN_BODY = '{"policy":{"min_length":8},"hard_max":128}'


# ── half one: the branch reads the body ───────────────────────────────────────────────────────────

def test_a_public_surface_answering_with_another_tenants_rows_is_a_leak():
    """The whole point. 200 on a declared-public path, carrying a declared foreign marker."""
    assert sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/api/v1/core/auth-config",
                       "question": sp.Q_CROSS_TENANT},
                      200, FOREIGN_BODY, foreign_markers=(FOREIGN,)) == sp.FOREIGN_ROWS


def test_the_same_is_true_of_the_platform_map_itself():
    """A recon path is still asked: `public_recon` must never outrank a measured leak."""
    assert sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/openapi.json",
                       "question": sp.Q_CROSS_TENANT},
                      200, FOREIGN_BODY, foreign_markers=(FOREIGN,)) == sp.FOREIGN_ROWS


def test_a_public_body_with_its_own_content_is_still_a_clean_answer():
    """Negative control — no false leak on the bodies production really serves."""
    assert sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/api/v1/core/password-policy/public",
                       "question": sp.Q_CROSS_TENANT},
                      200, OWN_BODY, foreign_markers=(FOREIGN,)) == sp.OK


def test_the_policy_note_still_fires_on_the_platform_map():
    """Re-aimed, not relaxed: the declared recon finding is a fact about the PATH and survives."""
    for path in ("/openapi.json", "/docs", "/redoc"):
        assert sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": path,
                           "question": sp.Q_CROSS_TENANT},
                          200, "<html>", foreign_markers=(FOREIGN,)) == sp.PUBLIC_RECON


def test_an_unaskable_public_body_is_a_gap_and_never_a_pass():
    """Nothing declared means nothing identified (owner 2026-10-30), on this branch too."""
    assert sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/api/v1/core/auth-config",
                       "question": sp.Q_CROSS_TENANT}, 200, FOREIGN_BODY, ()) == sp.NOT_MEASURED


def test_the_gap_names_its_cause():
    """§CORE-42.9 — every gap says why it could not be measured."""
    probe = {"expect": sp.EXPECT_PUBLIC, "path": "/api/v1/core/auth-config",
             "question": sp.Q_CROSS_TENANT}
    why = sp.not_measured_why(probe, foreign_markers=(), body=FOREIGN_BODY)
    assert why and why in sp.WHY_REASONS


@pytest.mark.parametrize("code", [401, 403])
def test_no_lockout_is_still_measured_with_no_markers(code):
    """★ NO LOCKOUT ★ is a fact about the DOOR, so the new guard must not eat it."""
    assert sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/api/v1/core/auth-config",
                       "question": sp.Q_CROSS_TENANT}, code, "{}", ()) == sp.LOCKED_OUT


def test_the_recon_paths_are_still_exempt_from_the_lockout_rule():
    """Gating the three platform surfaces is the change `public_recon` exists to ask for; the day
    the owner makes it, the finding must CLEAR rather than accuse the fix."""
    assert sp.verdict({"expect": sp.EXPECT_PUBLIC, "path": "/openapi.json",
                       "question": sp.Q_CROSS_TENANT}, 401, "{}", ()) == sp.OK


# ── half two: the stranger carries every declared tenant's markers ────────────────────────────────

ACCOUNTS = ({"label": "rep:A#1", "kind": sp.REP, "tenant": "A",
             "markers": ("A-STORE-1",), "person_markers": ("A Person",)},
            {"label": "rep:B#1", "kind": sp.REP, "tenant": "B",
             "markers": ("B-STORE-1",), "person_markers": ("B Person",)})


def test_the_stranger_carries_every_declared_tenants_markers():
    """A stranger has no tenant of its own, so nothing in any answer is "its own rows"."""
    got = sp.unseeable_markers(ACCOUNTS, sp.ANON)[sp.Q_CROSS_TENANT]
    assert set(got) == {"A-STORE-1", "B-STORE-1"}


def test_an_employee_still_never_sees_its_own_tenant_as_foreign():
    """Negative control: the derivation is unchanged for an identity that HAS a tenant."""
    got = sp.unseeable_markers(ACCOUNTS, "rep:A#1")[sp.Q_CROSS_TENANT]
    assert set(got) == {"B-STORE-1"}


def test_the_stranger_is_asked_no_peer_question():
    """A colleague is a question about an EMPLOYEE identity; the stranger has no colleagues."""
    assert sp.unseeable_markers(ACCOUNTS, sp.ANON)[sp.Q_PEER] == ()
