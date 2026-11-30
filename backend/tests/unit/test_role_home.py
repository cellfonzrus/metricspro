"""Unit: "where does this viewer land" (§CORE-56.10). No database, no app.

The defect this guards: a default COPIED INTO DATA stops being a default. These assert the one
answer, and that the two runtimes declare the same page — a viewer sent to a landing the client does
not admit is an endless redirect, which is how this class presents ("I can't log in").
"""
import re
from pathlib import Path

import pytest

from app.modules.core import role_home

pytestmark = pytest.mark.unit

RBAC = Path(__file__).resolve().parents[3] / "frontend" / "src" / "lib" / "rbac.ts"


def test_the_house_landing_is_an_address():
    assert role_home.DEFAULT.startswith("/")
    assert not re.search(r"[*?]", role_home.DEFAULT)


def test_the_frontend_declares_the_same_landing():
    """The one check that catches the drift nobody would notice until a login loops."""
    m = re.search(r"export const MODULE_LANDING\s*=\s*'([^']+)'", RBAC.read_text())
    assert m, "rbac.ts no longer declares MODULE_LANDING"
    assert m.group(1) == role_home.DEFAULT


@pytest.mark.parametrize("stored", ["/commcalc", "/commcalc/targets", "/commcalc/targets/my"])
def test_a_value_the_setup_wrote_resolves_to_the_house_landing(stored):
    assert role_home.landing(stored) == role_home.DEFAULT


@pytest.mark.parametrize("stored", ["/hr/people", "/admin/support", "/my", "/commcalc/chargebacks"])
def test_a_value_somebody_chose_is_returned_untouched(stored):
    assert role_home.landing(stored) == stored


@pytest.mark.parametrize("stored", [None, "", "   ", 5, {}, [], True])
def test_nothing_stored_means_the_house_landing(stored):
    assert role_home.landing(stored) == role_home.DEFAULT


def test_surrounding_whitespace_is_not_a_different_page():
    assert role_home.landing("  /commcalc  ") == role_home.DEFAULT
    assert role_home.landing("  /hr/people ") == "/hr/people"


def test_the_rep_landing_is_never_retired():
    """`/my` is a decision about individual contributors (§CORE-33), not a seeded default."""
    assert "/my" not in role_home.RETIRED_SEED_HOMES


def test_the_house_landing_is_not_itself_retired():
    assert role_home.DEFAULT not in role_home.RETIRED_SEED_HOMES


def test_resolved_perms_keeps_everything_else_and_mutates_nothing():
    row = {"scope": "all", "modules": {"commissions": True}, "home": "/commcalc"}
    out = role_home.resolved_perms(row)
    assert out["home"] == role_home.DEFAULT
    assert out["scope"] == "all" and out["modules"] == {"commissions": True}
    assert row["home"] == "/commcalc", "the stored row was rewritten by being read"


def test_resolved_perms_survives_a_row_that_is_not_a_dict():
    assert role_home.resolved_perms(None)["home"] == role_home.DEFAULT
    assert role_home.resolved_perms("nonsense")["home"] == role_home.DEFAULT


def test_every_retired_value_records_which_writer_wrote_it():
    """The list can only be SHRUNK deliberately if each entry says where it came from."""
    src = Path(role_home.__file__).read_text()
    for value in role_home.RETIRED_SEED_HOMES:
        assert re.search(r'"' + re.escape(value) + r'",\s*#\s*\S', src), value
