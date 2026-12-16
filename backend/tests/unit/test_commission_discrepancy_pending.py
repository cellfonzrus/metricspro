"""§COMMCALC-132 — "what is pending an appeal" is ONE declaration over TWO tables.

The appeal state machine already had one home for two tables (mig 947 on `discrepancy_results`,
mig 1060's byte-identical four on `commcalc.flags`). What it did NOT have was one answer to *"what
is pending"* — and the owner asked for a daily report of exactly that, which spans both. These
tests pin the declaration itself: which states count, which rows are still in the active queue,
which findings the registry rules in, and the refusal that keeps the ruling the registry's.

The proof harness (`backend/harness_commission_discrepancy_appeals.py`) covers the same ground
DB-free plus the locks; these are the regressions a reader looks for first.
"""
import pytest

from app.modules.commcalc import discrepancy_appeals as DA
from app.modules.commcalc import device_history as DH
from app.modules.commcalc import flag_registry as REG


def flag(ft, **kw):
    """A stored finding put through the ONE read-side dereference, as every surface must."""
    row = {"id": kw.pop("id", "F1"), "flag_type": ft, "status": kw.pop("status", "open"),
           "appeal_status": kw.pop("appeal_status", None), "amount": kw.pop("amount", None),
           "period": kw.pop("period", "December 2026")}
    row.update(kw)
    REG.decorate([row])
    return row


def recon(**kw):
    row = {"id": kw.pop("id", 1), "status": kw.pop("status", "open"),
           "appeal_status": kw.pop("appeal_status", None), "gap": kw.pop("gap", None),
           "comp_type": kw.pop("comp_type", "ACTIVATION")}
    row.update(kw)
    return row


# ── the declaration ───────────────────────────────────────────────────────────────────────────────
def test_pending_means_nobody_has_concluded_it():
    assert DA.PENDING_APPEAL_STATES == ("", "appeal_filed")
    assert DA.is_pending_appeal(None) and DA.is_pending_appeal("appeal_filed")
    for concluded in ("appeal_won", "appeal_denied", "written_off"):
        assert not DA.is_pending_appeal(concluded)
    # Derived, never a second hand-written list.
    assert set(DA.CONCLUDED_APPEAL_STATES) == set(DA.APPEAL_STATES) - set(DA.PENDING_APPEAL_STATES)


def test_a_retired_finding_is_not_pending_work():
    """A cleared condition retires in place (mig 287). It must not follow anybody into a daily queue."""
    items = DA.pending_items([recon(id=9, gap=1.0, status="resolved")],
                             [flag("RESIDUAL_NEVER_RECEIVED", id="R", amount=1.0, status="resolved")])
    assert items == []


def test_both_tables_fold_into_one_shape_biggest_claim_first():
    items = DA.pending_items([recon(id=4, gap=120.0)],
                             [flag("RESIDUAL_NEVER_RECEIVED", id="A", amount=300.0),
                              flag("CHARGEBACK", id="B", amount=40.0, appeal_status="appeal_filed")])
    assert [i["item_id"] for i in items] == ["A", "4", "B"]
    assert [i["item_kind"] for i in items] == ["flag", "discrepancy", "flag"]
    assert all(set(i) == set(items[0]) for i in items), "one shape, or a surface must branch"


def test_a_finding_nobody_priced_carries_none_and_sorts_last():
    """A zero there would read as 'the carrier owes nothing' — the §COMMCALC-22 defect at this grain."""
    items = DA.pending_items([], [flag("RESIDUAL_NEVER_RECEIVED", id="Z"), flag("RESIDUAL_NEVER_RECEIVED", id="Y", amount=5.0)])
    assert [i["item_id"] for i in items] == ["Y", "Z"]
    assert items[1]["amount"] is None


# ── the ruling is the registry's ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("ruled_out", REG.COMMISSION_DISCREPANCY_RULED_OUT)
def test_a_type_the_registry_ruled_out_never_enters_the_queue(ruled_out):
    assert DA.pending_items([], [flag(ruled_out, id="X", amount=99.0)]) == []


@pytest.mark.parametrize("ruled_in", REG.COMMISSION_DISCREPANCY)
def test_every_type_the_registry_ruled_in_does_enter_it(ruled_in):
    items = DA.pending_items([], [flag(ruled_in, id="X", amount=99.0)])
    assert [i["item_id"] for i in items] == ["X"]
    assert items[0]["finding"] == REG.label_of(ruled_in)


def test_an_undecorated_row_raises_in_both_folds():
    """The un-wiring this house has shipped three times must fail LOUDLY, not return a plausible list."""
    raw = {"id": "R", "flag_type": "RESIDUAL_NEVER_RECEIVED", "amount": 1.0, "status": "open"}
    with pytest.raises(ValueError, match="decorate"):
        DA.pending_items([], [dict(raw)])
    with pytest.raises(ValueError, match="decorate"):
        DH.build_flags_block([dict(raw)], show_amounts=True)


# ── the summary that keeps a zero honest ──────────────────────────────────────────────────────────
def test_the_summary_names_which_half_answered_and_what_it_set_aside():
    rec = [recon(id=1, gap=10.0), recon(id=2, gap=1.0, appeal_status="written_off")]
    fl = [flag("RESIDUAL_NEVER_RECEIVED", id="A", amount=2.0), flag("CHARGEBACK", id="B", status="resolved")]
    s = DA.summarize_pending(DA.pending_items(rec, fl), discrepancy_rows=rec, flag_rows=fl)
    assert s["pending_count"] == 2 and s["pending_amount"] == 12.0
    assert s["by_kind"]["discrepancy"]["count"] == 1 and s["by_kind"]["flag"]["count"] == 1
    assert s["concluded"]["written_off"] == 1
    assert s["inactive_count"] == 1


def test_a_company_with_nothing_still_gets_both_halves_named():
    """Zero is a plausible-looking answer, which is why this class hides (owner directive 2026-10-30)."""
    s = DA.summarize_pending(DA.pending_items([], []))
    assert s["pending_count"] == 0
    assert set(s["by_kind"]) == set(DA.ITEM_KINDS)


# ── the device-history block ──────────────────────────────────────────────────────────────────────
def test_the_findings_block_shows_the_finding_and_hides_the_figure_without_the_grant():
    rows = [flag("RESIDUAL_NEVER_RECEIVED", id="A", amount=300.0), flag("CHARGEBACK", id="B", amount=40.0)]
    shut = DH.build_flags_block(rows, show_amounts=False)
    assert shut["count"] == 2 and shut["commission_discrepancy_count"] == 2
    assert all(r["amount"] is None for r in shut["rows"])
    assert shut["commission_discrepancy_amount"] is None
    assert "restricted" in shut["note"]
    open_b = DH.build_flags_block(rows, show_amounts=True)
    assert open_b["commission_discrepancy_amount"] == 340.0


def test_an_empty_findings_block_never_reads_as_clean_and_never_counts_what_it_hid():
    scoped = DH.build_flags_block([], show_amounts=True, scoped=True)
    assert "in your view" in scoped["note"]
    assert not any(ch.isdigit() for ch in scoped["note"]), \
        "a count of another rep's findings is itself the leak this block is gated to prevent"


def test_a_finding_of_another_kind_still_shows_under_its_own_count():
    b = DH.build_flags_block([flag("DUPLICATE_IMEI", id="X"), flag("RESIDUAL_NEVER_RECEIVED", id="A", amount=1.0)],
                             show_amounts=True)
    assert [r["id"] for r in b["rows"]] == ["A", "X"]
    assert b["commission_discrepancy_count"] == 1 and b["other_count"] == 1


def test_the_carriers_last_word_on_the_line_is_reported_and_never_judged():
    got = DH.latest_reported_status([{"period": "2026-07", "subscriber_status": "ACTIVE"},
                                    {"period": "September 2026", "subscriber_status": "PORT_OUT"}])
    assert got == {"status": "PORT_OUT", "period": "September 2026"}
    # absent and "active" are different statements and must never collapse
    assert DH.latest_reported_status([{"period": "2026-07"}]) is None
