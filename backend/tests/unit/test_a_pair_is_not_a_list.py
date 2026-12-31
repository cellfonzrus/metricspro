"""Unit + integration: a loader that returns TWO facts is read as two, never as one.

MEASURED ON PRODUCTION by the access probe, 2026-12-31, module `closing` (index §CLOSING-05):

    GET /api/v1/closing/metric-catalog  ->  500 {"detail":"A system error occurred. Reference: …"}

for EVERY signed-in caller on EVERY tenant — both NY LOGISTICS reps and the house admin, and all
four tenant orgs when the handler was run in-process against the live database. The cause:

    AttributeError: 'list' object has no attribute 'get'
      app/modules/closing/declared_feed_recon.py  counterpart_options  ->  v.get("vendor_key")

`financing_registry.load_vendors` returns `(vendors, ready)`. The handler read it as
`load_vendors(...) or []`, so the TUPLE became the vendor list and the reconciler iterated it.

THE CLASS, not the instance: a pair read as one value, where the handler's own defensive `except`
around the CALL cannot help, because a mis-shape surfaces at the first USE — a line further on and
outside the guard. The shape is locked instead, by `harness_declared_feed_recon.py` §H, which walks
every call of the registry's two-value loaders RESOLVED BY IMPORT (several unrelated functions in
this codebase are also called `load_vendors`, and `supply/store.load_vendors` really does return a
plain list).

The metric catalog is the ONE home for what a tenant declares it counts at closing; the
incentive-rule editor and the targets editor both read it.
"""
import pytest

from app.modules.closing import declared_feed_recon as rec
from app.modules.commcalc import financing_registry as finreg

VENDOR = {"vendor_key": "prog_a", "label": "Programme A", "enabled": True}


class TestTheLoaderReturnsAPair:
    def test_the_contract_is_two_values(self):
        """What every caller is handed. Stated here so a change to it breaks a test, not a screen."""
        assert finreg.load_vendors.__doc__.lstrip().startswith("(vendors, ready)")

    def test_the_reconciler_takes_the_LIST_and_a_pair_is_not_one(self):
        """The reproduction. Handed the loader's real return value, it raises — which is the 500."""
        with pytest.raises(AttributeError):
            rec.counterpart_options(financing_vendors=([VENDOR], True))

    def test_and_handed_the_list_it_asks_for_it_answers(self):
        opts = rec.counterpart_options(financing_vendors=[VENDOR])
        assert "financing:prog_a" in [o["value"] for o in opts]


class TestTheHandlerUnpacksIt:
    """Integration over the route, with the database and the registry stubbed at their own seams —
    so this fails if the handler ever goes back to reading the pair as one value."""

    def _call(self, monkeypatch, vendors_return):
        from app.modules.closing import router as cr
        seen = {}
        real_options = rec.counterpart_options       # bound BEFORE the patch, or the spy calls itself

        def fake_options(financing_vendors=()):
            seen["financing_vendors"] = financing_vendors
            return real_options(financing_vendors=financing_vendors)

        monkeypatch.setattr(cr, "sb", lambda *a, **k: object())
        monkeypatch.setattr(cr, "_metric_catalog", lambda *a, **k: [])
        monkeypatch.setattr(cr, "require_org", lambda *a, **k: None)
        monkeypatch.setattr(finreg, "load_vendors", lambda *a, **k: vendors_return)
        monkeypatch.setattr(rec, "counterpart_options", fake_options)
        out = cr.get_metric_catalog(org_id="00000000-0000-0000-0000-000000000001")
        return out, seen

    def test_the_reconciler_is_handed_the_vendor_rows_and_not_the_pair(self, monkeypatch):
        out, seen = self._call(monkeypatch, ([VENDOR], True))
        assert seen["financing_vendors"] == [VENDOR]
        assert "financing:prog_a" in [o["value"] for o in out["counterpart_options"]]

    def test_a_tenant_with_no_vendor_rows_still_gets_its_catalog(self, monkeypatch):
        """★ NO LOCKOUT ★ — every tenant, including one that has declared nothing here."""
        out, _ = self._call(monkeypatch, ([], False))
        assert out["counterpart_options"] == rec.counterpart_options(financing_vendors=[])
        assert out["metrics"] == []
