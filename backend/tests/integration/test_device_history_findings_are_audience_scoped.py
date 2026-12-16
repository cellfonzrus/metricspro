"""§COMMCALC-132 — the device-history findings block cannot be a side door round the flags RBAC.

THE DEFECT THIS GUARDS, STATED PLAINLY. `GET /commcalc/flags/{period}` resolves an audience: a
self-scoped rep sees only rows that are theirs (`payout_audience.mine_only`), a manager only their
span (`storeops.in_keyset`), an unrestricted caller sees all. `GET /commcalc/device-history` has
never applied any of that — its only gate is the `device_commission` grant on the MONEY table. So a
findings block bolted on ungated would let anybody who can type a phone number read any rep's
finding at any store, which is an IDOR and item 9 of the security checklist.

WHAT IS UNDER TEST HERE is that this endpoint ASKS the existing resolution and acts on its answer —
and that the grant and the audience stay two separate questions, so a caller who may see that a
finding exists still cannot read its figure. The resolvers themselves are proven in
`test_rep_self_scope_resolves.py` and `test_my_targets_is_the_viewers_own.py`; re-deriving them here
would be the second copy this house forbids.
"""
import pytest

from app.modules.commcalc import router as C
from tests.fakes.supabase import FakeSupabase

ORG = "00000000-0000-0000-0000-000000000001"
OTHER_ORG = "854f6d7b-3b6b-4f4a-9f2f-6a6bd1d2f0aa"
MDN = "5550001"
IMEI = "350000000000001"


def _flag(org, fid, rep, store_code, store_address):
    return {"org_id": org, "id": fid, "flag_type": "RESIDUAL_NEVER_RECEIVED", "severity": "critical",
            "period": "December 2026", "status": "open", "appeal_status": None, "amount": 300.0,
            "description": "d", "store_code": store_code, "store_address": store_address,
            "epay_salesperson": rep, "mdn": MDN, "imei": IMEI}


@pytest.fixture
def db(monkeypatch):
    s = FakeSupabase()
    s.seed("commcalc.flags", [
        _flag(ORG, "MINE", "Ana Lopez", "B-1115", "1115 Market St"),
        _flag(ORG, "THEIRS", "Mark Saul", "B-9999", "9999 Other Ave"),
        # the same number at ANOTHER company — it must never appear in this company's lookup
        _flag(OTHER_ORG, "FOREIGN", "Ana Lopez", "B-1115", "1115 Market St"),
    ])
    monkeypatch.setattr(C, "sb", lambda: s)
    # The money grant resolves CLOSED by default here (no caller to resolve), which is the posture
    # under test for the figures; the row-audience is set per test below.
    return s


def _lookup(q="", org=ORG, auth=""):
    return C.get_device_history(q=q or MDN, authorization=auth, org_id=org)


def _confine_to_rep(monkeypatch, keys):
    monkeypatch.setattr(C, "_caller_rep_keys", lambda a, o: keys)
    monkeypatch.setattr(C, "_rep_canon_map", lambda c, o: {})


def _confine_to_stores(monkeypatch, keyset):
    monkeypatch.setattr(C, "_caller_rep_keys", lambda a, o: None)
    monkeypatch.setattr("app.modules.storeops.router.scope_keyset", lambda a, o: keyset)


# ── the audience ──────────────────────────────────────────────────────────────────────────────────
def test_an_unrestricted_caller_sees_every_finding_on_the_number(db, monkeypatch):
    monkeypatch.setattr(C, "_caller_rep_keys", lambda a, o: None)
    monkeypatch.setattr("app.modules.storeops.router.scope_keyset", lambda a, o: None)
    out = _lookup()
    assert {r["id"] for r in out["flags"]["rows"]} == {"MINE", "THEIRS"}
    assert out["flags"]["scoped"] is False


def test_a_confined_rep_sees_only_their_own_finding_on_the_number(db, monkeypatch):
    _confine_to_rep(monkeypatch, {"ANA LOPEZ"})
    out = _lookup()
    assert [r["id"] for r in out["flags"]["rows"]] == ["MINE"]
    assert out["flags"]["scoped"] is True
    assert out["flags"]["count"] == 1


def test_a_rep_we_could_not_map_sees_nobody_elses_finding(db, monkeypatch):
    """An unmappable self-scoped caller gets NOTHING — never another rep's row (the lockout posture
    `_caller_rep_identity` already documents)."""
    _confine_to_rep(monkeypatch, set())
    out = _lookup()
    assert out["flags"]["rows"] == []
    assert "in your view" in out["flags"]["note"]


def test_a_manager_sees_only_their_spans_finding(db, monkeypatch):
    _confine_to_stores(monkeypatch, {"B-1115", "1115 MARKET ST"})
    out = _lookup()
    assert [r["id"] for r in out["flags"]["rows"]] == ["MINE"]
    assert out["flags"]["scoped"] is True


def test_a_scoped_empty_block_never_counts_what_it_hid(db, monkeypatch):
    """A count of another rep's findings is itself the leak this block is gated to prevent."""
    _confine_to_stores(monkeypatch, {"B-0000"})
    note = _lookup()["flags"]["note"]
    assert "in your view" in note
    assert not any(ch.isdigit() for ch in note), note


# ── the other company ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org,forbidden", [(ORG, "FOREIGN"), (OTHER_ORG, "MINE")])
def test_one_companys_finding_is_unreachable_from_anothers_lookup(db, monkeypatch, org, forbidden):
    """The same phone number exists at both companies. An admin of either must see only their own."""
    monkeypatch.setattr(C, "_caller_rep_keys", lambda a, o: None)
    monkeypatch.setattr("app.modules.storeops.router.scope_keyset", lambda a, o: None)
    out = _lookup(org=org)
    assert forbidden not in {r["id"] for r in out["flags"]["rows"]}
    assert all(r["flag_type"] for r in out["flags"]["rows"])


def test_the_lookup_matches_on_the_imei_as_well_as_the_number(db, monkeypatch):
    """Phone number and IMEI are NOT two searches — both halves of the owner's ask, one block."""
    monkeypatch.setattr(C, "_caller_rep_keys", lambda a, o: None)
    monkeypatch.setattr("app.modules.storeops.router.scope_keyset", lambda a, o: None)
    by_imei = _lookup(q=IMEI)
    by_mdn = _lookup(q=MDN)
    assert {r["id"] for r in by_imei["flags"]["rows"]} == {r["id"] for r in by_mdn["flags"]["rows"]}
    assert by_imei["found"] is True, "a line known only by its findings is still FOUND"


def test_a_finding_is_counted_once_even_when_both_keys_match(db, monkeypatch):
    """`_rows` probes each key separately, so a row carrying BOTH is read twice and must fold to one."""
    monkeypatch.setattr(C, "_caller_rep_keys", lambda a, o: None)
    monkeypatch.setattr("app.modules.storeops.router.scope_keyset", lambda a, o: None)
    assert _lookup()["flags"]["count"] == 2


# ── the grant is a separate question from the audience ────────────────────────────────────────────
def test_the_finding_shows_and_the_figure_does_not_without_the_money_grant(db, monkeypatch):
    monkeypatch.setattr(C, "_caller_rep_keys", lambda a, o: None)
    monkeypatch.setattr("app.modules.storeops.router.scope_keyset", lambda a, o: None)
    monkeypatch.setattr(C, "_can_view_device_commission", lambda a, o: False)
    out = _lookup()
    assert out["flags"]["count"] == 2
    assert all(r["amount"] is None for r in out["flags"]["rows"])
    assert out["flags"]["amounts_visible"] is False
    assert out["money"] is None and out["money_locked"] is not None


def test_the_figure_shows_once_the_money_grant_is_held(db, monkeypatch):
    monkeypatch.setattr(C, "_caller_rep_keys", lambda a, o: None)
    monkeypatch.setattr("app.modules.storeops.router.scope_keyset", lambda a, o: None)
    monkeypatch.setattr(C, "_can_view_device_commission", lambda a, o: True)
    out = _lookup()
    assert out["flags"]["commission_discrepancy_amount"] == 600.0
    assert out["flags"]["amounts_visible"] is True
