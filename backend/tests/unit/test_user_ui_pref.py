"""Unit: a per-user UI preference is DECLARED, bounded, and never a free-form blob (§CORE-56).

OWNER 2026-11-29: *"a checkbox against each module on the left will either display that tile or hide
that tile to reduce clutter and make the left module bar collapsible"*. The checkbox has to be
remembered per person, and the store behind it is `app.modules.core.user_ui_pref`.

THE EXHAUSTIVE PROOF of this module — 39 checks, including the client double that records the SCOPE
of every read and write — is `backend/harness_user_ui_pref.py`, and it runs in CI as its own gate.
These are the invariants a reader of the test suite should not have to run a harness to see, written
once each and never a second copy of that file's cases:

  the declaration decides what can be stored; a shape error degrades to today's behaviour; the
  declaration cannot be mutated by a caller; and the frontend's default is the same default.

The route itself, over the real app and two tenants, is
`backend/tests/integration/test_ui_pref_endpoint.py`.
"""
import json
import os
import re

import pytest

from app.modules.core import user_ui_pref as U

DEFAULT = {"hidden_modules": [], "sidebar_pinned": True}


@pytest.mark.unit
def test_only_declared_keys_can_be_stored():
    assert U.is_allowed_key("landing")
    # Whitespace is trimmed (a key is a token, not text), so "landing " IS the declared key.
    assert U.is_allowed_key("landing ")
    for junk in ("", "evil", "LANDING", "landing2", None, 7, {}):
        assert not U.is_allowed_key(junk), junk
    # …and an undeclared key normalizes to nothing storable, so refusing it cannot be bypassed.
    assert U.normalize("evil", {"a": 1}) == {}


@pytest.mark.unit
def test_every_declared_key_has_a_default_and_a_normalizer():
    for key in U.ALLOWED_KEYS:
        assert key in U.DEFAULTS, key
        assert U.normalize(key, {}) == U.DEFAULTS[key], key


@pytest.mark.unit
@pytest.mark.parametrize("raw", [None, "Finance", ["Finance"], 7, {}, {"hidden_modules": "Finance"},
                                {"hidden_modules": {"a": 1}}, {"sidebar_pinned": "no"}])
def test_a_shape_error_degrades_to_todays_behaviour(raw):
    """Every tile shown, bar pinned open. A corrupt row must not be able to hide a person's app."""
    assert U.normalize("landing", raw) == DEFAULT


@pytest.mark.unit
def test_an_undeclared_field_never_survives():
    out = U.normalize("landing", {"evil": 1, "home": "/x", "hidden_modules": []})
    assert sorted(out) == ["hidden_modules", "sidebar_pinned"]


@pytest.mark.unit
def test_the_stored_list_is_bounded_and_deduped():
    many = U.normalize("landing", {"hidden_modules": [f"G{i}" for i in range(5000)]})
    assert len(many["hidden_modules"]) == U.MAX_HIDDEN
    assert U.normalize("landing", {"hidden_modules": ["B", "A", "B"]})["hidden_modules"] == ["B", "A"]
    assert U.normalize("landing", {"hidden_modules": ["x" * (U.MAX_NAME + 1), "ok"]})["hidden_modules"] == ["ok"]


@pytest.mark.unit
def test_normalizing_is_idempotent():
    once = U.normalize("landing", {"hidden_modules": ["A", "A"], "sidebar_pinned": False})
    assert U.normalize("landing", once) == once


@pytest.mark.unit
def test_a_caller_cannot_mutate_the_declaration():
    got = U.default_for("landing")
    got["hidden_modules"].append("Finance")
    got["sidebar_pinned"] = False
    assert U.DEFAULTS["landing"] == DEFAULT


@pytest.mark.unit
def test_the_frontend_declares_the_same_default():
    """The client normalizes only to DEGRADE a read it could not make; the server is the authority.
    If the two defaults differ, a browser and its backend disagree about what "no choice yet" means
    — and the person's menu silently changes state on a slow network. The build-time lock is
    `backend/harness_landing_tiles_lock.py` §D; this is the same fact, asserted where a reader of
    the test suite will see it."""
    root = os.path.abspath(__file__)
    for _ in range(4):                       # tests/unit/<file> → tests/unit → tests → backend → repo
        root = os.path.dirname(root)
    src = open(os.path.join(root, "frontend", "src", "lib", "landing-tiles.ts"),
               encoding="utf-8").read()
    m = re.search(r"export const LANDING_PREF_DEFAULT: LandingPref = \{([^}]*)\}", src)
    assert m, "the frontend no longer declares LANDING_PREF_DEFAULT"
    parsed = json.loads("{" + re.sub(r"(\w+):", r'"\1":', m.group(1)).replace("'", '"') + "}")
    assert parsed == DEFAULT == U.DEFAULTS["landing"]
