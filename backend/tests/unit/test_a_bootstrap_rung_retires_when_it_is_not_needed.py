"""Unit: A BOOTSTRAP RUNG IS FOR WHEN THERE IS NOBODY ELSE (index §CORE-91).

Found by the daily access probe on 2026-12-15, while wiring the `cross_tenant` persona. `/core/me`
answered `super_admin: true` for a tenant admin that appeared in NEITHER audit surface, because
`_require_super_admin` has a second rung: *"(bootstrap) a house-org admin — so the very first
operator is never locked out before the flag is seeded."* Nothing ever asked whether the flag had
since been seeded, so every admin of the house org held every platform capability permanently —
8 of them on production, 1 of whom any screen could name.

THE CLASS: a rung justified by an ABSENCE must be conditional on that absence. These tests are about
the condition, and about the direction it must fail in:

  ★ NO LOCKOUT ★ — an unreadable census keeps the rung. Stranding the owner outside their own
  platform is a defect of equal weight to the one being fixed, so "I could not tell" means "stay in",
  never "shut the door".

    python3 -m pytest tests/unit/test_a_bootstrap_rung_retires_when_it_is_not_needed.py -q
"""
import pytest

from app.modules.core import operator


def _d(legacy, registry):
    return operator.house_bootstrap_decision(legacy_flag_holders=legacy,
                                             active_registry_operators=registry)


def test_a_platform_with_no_authority_at_all_keeps_the_bootstrap():
    """The rung's whole purpose: a fresh environment, or a backup restored mid-seed, still has a
    way in."""
    d = _d(0, 0)
    assert d["live"] is True
    assert d["why"]


@pytest.mark.parametrize("legacy,registry", [(1, 0), (0, 1), (3, 2), (0, 7)])
def test_any_other_holder_of_platform_authority_retires_it(legacy, registry):
    """Somebody can already get in by a rung that a screen can NAME. The bootstrap has done its job
    and a house-org admin is a tenant admin again."""
    d = _d(legacy, registry)
    assert d["live"] is False, (legacy, registry)
    assert d["why"]


@pytest.mark.parametrize("legacy,registry", [(None, 0), (0, None), (None, None)])
def test_a_census_that_could_not_be_read_keeps_the_bootstrap(legacy, registry):
    """★ NO LOCKOUT ★ — unknown is not zero and it is not 'shut the door' either."""
    d = _d(legacy, registry)
    assert d["live"] is True
    assert "could not" in d["why"].lower() or "unknown" in d["why"].lower()


@pytest.mark.parametrize("bad", ["", "two", -1, 1.5, object()])
def test_an_unusable_count_is_unknown_not_zero(bad):
    """A count this function cannot believe must not be read as 'nobody holds authority', which is
    the reading that silently re-opens the rung for everybody."""
    assert _d(bad, 0)["live"] is True
    assert _d(0, bad)["live"] is True


def test_the_decision_never_raises_whatever_it_is_handed():
    for a in (None, 0, 1, "x", -4, [], {}):
        for b in (None, 0, 1, "x", -4, [], {}):
            d = operator.house_bootstrap_decision(legacy_flag_holders=a,
                                                  active_registry_operators=b)
            assert isinstance(d, dict) and isinstance(d["live"], bool) and d["why"]


def test_both_counts_are_required_keywords():
    """A caller that has not asked the platform must not be able to answer for it (owner directive
    2026-10-30: a declaration is a required argument, never a default)."""
    with pytest.raises(TypeError):
        operator.house_bootstrap_decision(legacy_flag_holders=0)
    with pytest.raises(TypeError):
        operator.house_bootstrap_decision(active_registry_operators=0)
    with pytest.raises(TypeError):
        operator.house_bootstrap_decision(0, 0)
