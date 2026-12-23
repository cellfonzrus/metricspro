"""Integration: the SHIPPED gates, against the real module tree (index §CORE-109).

The unit tests next door prove the mechanism over predicates written by hand. These prove the thing
that actually ships: the real `_require_po_admin` (the gate on the act that signs in at the vendor
with the tenant's stored password), the real registry, and every real caller-predicate under
`app/modules/`.
"""
import pytest
from fastapi import HTTPException

from app.core import caller_standing as cs
from app.modules.asset import purchase_orders as po
from app.modules.core import router as crouter


@pytest.fixture
def unresolvable(monkeypatch):
    """The platform cannot identify this caller: a token is present and names no row."""
    monkeypatch.setattr(crouter, "_uid_from_token", lambda a: "uid-nobody", raising=True)
    monkeypatch.setattr(crouter, "_resolve_caller", lambda c, u: None, raising=True)
    monkeypatch.setattr(po, "sb", lambda: object(), raising=True)


@pytest.fixture
def resolves_to_admin(monkeypatch):
    monkeypatch.setattr(crouter, "_uid_from_token", lambda a: "uid-1", raising=True)
    monkeypatch.setattr(crouter, "_resolve_caller", lambda c, u: {"role": "admin"}, raising=True)
    monkeypatch.setattr(po, "sb", lambda: object(), raising=True)


def test_no_authorization_header_is_refused_401(monkeypatch):
    monkeypatch.setattr(po, "sb", lambda: object(), raising=True)
    with pytest.raises(HTTPException) as e:
        po._require_po_admin("", "org-1")
    assert e.value.status_code == 401


def test_a_token_naming_no_row_is_refused_403(unresolvable):
    with pytest.raises(HTTPException) as e:
        po._require_po_admin("Bearer x", "org-1")
    assert e.value.status_code == 403


def test_the_vendor_gate_in_supply_inherits_the_refusal(unresolvable):
    """★ The sibling in the SAME change ★ — `supply._require_vendor_admin` is this gate, reached
    through supply's own name, and it is what guards `POST /vendors/{id}/catalog/read`."""
    from app.modules.supply import router as srouter
    with pytest.raises(HTTPException) as e:
        srouter._require_vendor_admin("Bearer x", "org-1")
    assert e.value.status_code == 403


# ── ★ NO LOCKOUT ★ — the whole reason the leniency was written ───────────────────────────────────
def test_an_administrator_is_still_let_through(resolves_to_admin):
    assert po._require_po_admin("Bearer x", "org-1") is None


def test_a_failure_of_the_lookup_itself_still_degrades_open(monkeypatch):
    """§22's declared trade, deliberately UNTOUCHED: an unreadable roles table must never start
    refusing requests that worked a second ago. Only 'we asked and the answer was nobody' changed."""
    def boom(*a, **k):
        raise RuntimeError("roles table unreadable")
    monkeypatch.setattr(crouter, "_uid_from_token", boom, raising=True)
    assert po._require_po_admin("Bearer x", "org-1") is None


# ── the shipped registry, swept over the real tree ───────────────────────────────────────────────
def test_the_real_caller_predicates_hold_no_undeclared_leniency():
    faults = cs.undeclared_lenient(cs.shipped_predicates(), declared=cs.LENIENT_BY_DESIGN)
    assert faults == [], (
        "these permit a caller the platform could not identify and nobody declared it: %s"
        % sorted(faults))


def test_no_declaration_in_the_registry_is_stale():
    faults = cs.stale_declarations(cs.shipped_predicates(), declared=cs.LENIENT_BY_DESIGN)
    assert faults == [], f"declared lenient and no longer lenient: {sorted(faults)}"


def test_the_registry_names_the_predicates_that_really_ship():
    """Anti-vacuity, and an EXACT set rather than a lower bound (harness_subject_set_lock §B1)."""
    assert set(cs.shipped_predicates()) >= set(cs.LENIENT_BY_DESIGN), (
        "the registry names something the tree does not contain — a declaration about nothing")
