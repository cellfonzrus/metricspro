"""Unit: IS ONE REGISTRY KIND OFFERED TO THIS TENANT — the single-key answer.

OWNER (2026-12-17): *"it shoudl not say import paramount email in cellfonz ru s, paramaount is total
not boost under the kpi metrics"*.

THE CLASS. "Which tenants is this feed for?" is a registry fact (`commcalc.report_kind
.applies_to_carrier`), and the registry already answered it for every LIST of kinds
(`visible_kinds` / `hidden_kinds`). What it had no answer for is ONE key: a page or a route holding a
single door could not ask "is this one mine?", so each such door simply opened. `offer` is that one
answer, DEFINED IN TERMS OF the two existing functions rather than beside them — a third rule would
be the duplicate the house rules forbid, and the day it drifted one surface would show a door the
other refuses.

Both answers come back with the registry's own reason, because a door that vanishes with no sentence
is the defect the Uploads page already learned ("N kinds not offered" tells nobody anything).
"""
import pytest

from app.modules.commcalc import report_kinds as RK

KEY = "ma_kpi_mtd_email"
HOUSE = RK.HOUSE_ORG


def _rows():
    """Two house rows: one scoped to a carrier, one scoped to nothing."""
    return [
        RK.normalise_row({"org_id": HOUSE, "key": KEY, "label": "MTD performance report (email body)",
                          "landing": "module", "applies_to_carrier": ["total"], "sort_order": 410}),
        RK.normalise_row({"org_id": HOUSE, "key": "something_else", "label": "Something else",
                          "landing": "other", "sort_order": 110}),
    ]


def _decl(carriers, pos=("b2bsoft",)):
    return {"pos": list(pos), "carriers": list(carriers), "reasons": [], "uses_carriers": True}


def test_a_kind_is_offered_to_the_carrier_it_applies_to():
    v = RK.offer(_rows(), _decl(["total"]), key=KEY)
    assert v["offered"] is True, v
    assert v["label"] == "MTD performance report (email body)"
    assert v["why"] is None


@pytest.mark.parametrize("carrier", ["boost", "verizon", "upsstore"])
def test_a_kind_is_refused_to_every_other_carrier_with_the_registrys_own_reason(carrier):
    v = RK.offer(_rows(), _decl([carrier]), key=KEY)
    assert v["offered"] is False, v
    assert "total" in (v["why"] or ""), v
    assert carrier in (v["why"] or ""), v


def test_a_tenant_that_declared_no_carrier_is_refused_not_guessed():
    """Nothing declared means nothing identified (CLAUDE.md 2026-10-30) — never another tenant's feed."""
    v = RK.offer(_rows(), _decl([]), key=KEY)
    assert v["offered"] is False
    assert "no carrier" in (v["why"] or "")


def test_an_unscoped_kind_is_offered_to_every_carrier():
    for c in ("boost", "total", "verizon"):
        assert RK.offer(_rows(), _decl([c]), key="something_else")["offered"] is True, c


def test_a_key_the_registry_does_not_hold_is_refused_and_says_so():
    v = RK.offer(_rows(), _decl(["total"]), key="no_such_kind")
    assert v["offered"] is False
    assert v["why"], v


def test_the_super_admin_override_decides_both_ways():
    caps = {RK.CAP_PREFIX + KEY: False}
    assert RK.offer(_rows(), _decl(["total"]), caps, key=KEY)["offered"] is False
    caps = {RK.CAP_PREFIX + KEY: True}
    assert RK.offer(_rows(), _decl(["boost"]), caps, key=KEY)["offered"] is True


def test_offer_agrees_with_the_list_functions_for_every_key_and_declaration():
    """No third rule: `offer` is the two existing functions, so it can never answer differently."""
    rows = _rows()
    for carriers in ([], ["boost"], ["total"], ["boost", "total"]):
        d = _decl(carriers)
        vis = {r["key"] for r in RK.visible_kinds(rows, d)}
        for r in rows:
            assert RK.offer(rows, d, key=r["key"])["offered"] is (r["key"] in vis), (carriers, r["key"])


def test_a_house_kind_not_yet_seeded_is_still_readable(monkeypatch):
    """SHIPPING CODE AND APPLYING SQL ARE TWO STEPS. Between them the mirror is the only copy of a new
    house declaration — and a door that answers "not yours" because its seed is pending is wrong for
    the tenant it belongs to, in exactly the direction nobody notices."""
    class _Client:
        def schema(self, _):
            return self

        def table(self, _):
            return self

        def select(self, *_a, **_k):
            return self

        def in_(self, *_a, **_k):
            return self

        def execute(self):
            # the table EXISTS and holds the already-seeded rows — just not the new one
            return type("R", (), {"data": [{"org_id": HOUSE, "key": "something_else",
                                            "label": "Something else", "landing": "other"}]})()

    monkeypatch.setattr(RK, "HOUSE_KINDS", [{"key": KEY, "label": "MTD performance report (email body)",
                                             "landing": "module", "applies_to_carrier": ["total"],
                                             "sort_order": 410}])
    rows, ready = RK.load_registry(_Client(), "org-1")
    assert ready is True
    assert {r["key"] for r in rows} == {"something_else", KEY}
    assert RK.offer(rows, _decl(["total"]), key=KEY)["offered"] is True
    assert RK.offer(rows, _decl(["boost"]), key=KEY)["offered"] is False
