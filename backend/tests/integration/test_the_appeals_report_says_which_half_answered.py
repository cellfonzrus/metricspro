"""§COMMCALC-132 — every company gets ITS OWN answer, and a zero that says which half was silent.

The unit tests pin the pending declaration; these pin the one reader that produces it
(`commcalc/router.commission_discrepancy_appeals_data`) and the daily report that rides it, over
THREE companies whose findings are shaped completely differently:

  · a company whose carrier reports a payout per phone LINE per month — both halves answer;
  · a company whose trailing commission is paid on an order-keyed cash report that names no phone
    line — the reconciliation half answers, the residual half CANNOT, and the report says so;
  · a company that has loaded no commission data at all — NOTHING answers, and the report says that
    too rather than mailing a zero.

THE DEFECT THIS GUARDS. Measured live on 2026-12-16: two of the four live companies raise no
commission-discrepancy finding whatsoever and a third raises 8,781 of one kind and none of the
other. A daily mail that printed "0 pending" on any of them, without naming which half was silent,
is the clean bill of health nobody earned (owner directive 2026-10-30, said of a report that told
one company it had sold nothing).
"""
import asyncio

import pytest

from app.modules.commcalc import router as C
from app.modules.commcalc import flag_registry as REG
from app.modules.notify import report_registry as RR
from tests.fakes.supabase import FakeSupabase

PER_NUMBER_CO = "00000000-0000-0000-0000-000000000001"
ORDER_LINKED_CO = "854f6d7b-3b6b-4f4a-9f2f-6a6bd1d2f0aa"
NO_FEED_CO = "f4f1c16e-2acf-4221-854a-c29a605754a7"
PF, PT = "2026-12", "2026-12"


def _flag(org, ft, fid, amount=None, appeal=None, status="open"):
    return {"org_id": org, "id": fid, "flag_type": ft, "severity": "HIGH",
            "period": "December 2026", "status": status, "appeal_status": appeal,
            "appeal_note": None, "appealed_by": None, "appealed_at": None,
            "amount": amount, "description": "d", "store_code": "B-1115",
            "store_address": "1115 Market St", "epay_salesperson": "tarora",
            "mdn": "5550001", "imei": "350000000000001"}


def _recon(org, rid, gap, appeal=None, status="open"):
    return {"org_id": org, "id": rid, "period": "2026-12", "status": status,
            "appeal_status": appeal, "appeal_note": None, "appealed_by": None,
            "appealed_at": None, "gap": gap, "comp_type": "ACTIVATION", "source": "boost",
            "store": "B-1115", "rep_username": "tarora", "mdn": "5550001",
            "imei": "350000000000001", "notes": "", "rule_reason": ""}


@pytest.fixture
def db(monkeypatch):
    s = FakeSupabase()
    s.seed("commcalc.flags", [
        # the per-line company: a detector finding of each kind the registry ruled IN
        _flag(PER_NUMBER_CO, "CHARGEBACK", "P1", amount=300.0),
        _flag(PER_NUMBER_CO, "RESIDUAL_NEVER_RECEIVED", "P2", amount=12.0),
        _flag(PER_NUMBER_CO, "CHARGEBACK", "P3", amount=40.0, appeal="appeal_won"),
        _flag(PER_NUMBER_CO, "CHARGEBACK", "P4", amount=99.0, status="resolved"),
        # ruled OUT by the registry — our money withheld from a rep, not the carrier's to pay us
        _flag(PER_NUMBER_CO, "INSTALLMENT_WITHHELD_UNPAID", "P5", amount=500.0),
        # the order-linked company: findings exist, but none of them is a residual verdict
        _flag(ORDER_LINKED_CO, "CHARGEBACK", "O1", amount=7.0),
    ])
    s.seed("commcalc.discrepancy_results", [
        _recon(PER_NUMBER_CO, 1, 120.0),
        _recon(ORDER_LINKED_CO, 2, 55.0),
        _recon(ORDER_LINKED_CO, 3, 5.0, appeal="written_off"),
    ])
    # WHICH FEED FAMILY ANSWERS is chosen by which data EXISTS, never by a company name — the same
    # one home (`watchdog_router._residual_evidence_shape`) the detector itself asks.
    s.seed("commcalc.raw_mi", [{"org_id": PER_NUMBER_CO, "phone_number": "5550001"}])
    s.seed("commcalc.raw_ma_commission", [{"org_id": ORDER_LINKED_CO, "imei": "350000000000001"}])
    monkeypatch.setattr(C, "sb", lambda: s)
    return s


def _read(org):
    return C.commission_discrepancy_appeals_data(period_from=PF, period_to=PT, org_id=org)


# ── each company's own answer ─────────────────────────────────────────────────────────────────────
def test_the_per_line_company_is_answered_from_both_halves(db):
    out = _read(PER_NUMBER_CO)
    ids = [i["item_id"] for i in out["pending"]]
    assert ids == ["P1", "1", "P2"], ids               # biggest unworked claim first
    assert out["pending_summary"]["by_kind"] == {"discrepancy": {"count": 1, "amount": 120.0},
                                                 "flag": {"count": 2, "amount": 312.0}}
    assert out["evidence"]["halves"]["residual"]["answers"] is True
    assert out["evidence"]["halves"]["residual"]["findings"] == 1
    assert out["evidence"]["answered"] is True


def test_a_concluded_appeal_and_a_retired_finding_are_counted_not_queued(db):
    out = _read(PER_NUMBER_CO)
    ids = {i["item_id"] for i in out["pending"]}
    assert "P3" not in ids and "P4" not in ids
    assert out["pending_summary"]["concluded"]["appeal_won"] == 1
    assert out["pending_summary"]["inactive_count"] == 1


def test_a_type_the_registry_ruled_out_is_not_even_read(db):
    """The predicate is `flag_registry`'s and the query itself asks for it — no literal in the handler."""
    out = _read(PER_NUMBER_CO)
    assert "INSTALLMENT_WITHHELD_UNPAID" not in {r["flag_type"] for r in out["flag_rows"]}
    assert "INSTALLMENT_WITHHELD_UNPAID" in REG.COMMISSION_DISCREPANCY_RULED_OUT


def test_the_order_linked_company_gets_the_half_that_can_answer_and_the_sentence_for_the_half_that_cannot(db):
    out = _read(ORDER_LINKED_CO)
    assert [i["item_id"] for i in out["pending"]] == ["2", "O1"]
    assert out["evidence"]["halves"]["residual"]["answers"] is False
    assert out["evidence"]["notes"], "a feed that cannot answer must say so in words"
    assert any("does not name" in n or "cannot" in n.lower() or "named" in n
               for n in out["evidence"]["notes"]), out["evidence"]["notes"]


def test_a_company_with_no_commission_data_is_told_so_rather_than_mailed_a_zero(db):
    out = _read(NO_FEED_CO)
    assert out["pending"] == [] and out["flag_rows"] == [] and out["rows"] == []
    assert out["evidence"]["answered"] is False
    joined = " ".join(out["evidence"]["notes"]).lower()
    assert "nothing to measure" in joined or "has been loaded" in joined, out["evidence"]["notes"]
    assert "nothing was measured" in joined


# ── no company's rows can be reached from another's request ───────────────────────────────────────
@pytest.mark.parametrize("org,foreign", [(PER_NUMBER_CO, "O1"), (ORDER_LINKED_CO, "P1"),
                                         (NO_FEED_CO, "P1")])
def test_one_companys_findings_never_reach_anothers_read(db, org, foreign):
    out = _read(org)
    seen = {r["id"] for r in out["flag_rows"]} | {i["item_id"] for i in out["pending"]}
    assert foreign not in seen
    assert all(r["org_id"] == org for r in out["flag_rows"])
    assert all(r["org_id"] == org for r in out["rows"])


# ── the daily report rides the same reader ────────────────────────────────────────────────────────
def _build(org):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(
        RR.build_payload("commission_discrepancy_appeals", org,
                         {"period_from": PF, "period_to": PT}))


def test_the_daily_report_leads_with_what_it_could_not_see(db, monkeypatch):
    monkeypatch.setattr(RR.C, "sb", lambda: db)
    pl = _build(ORDER_LINKED_CO)
    assert pl["sheets"][0]["name"] == "What this could not see"
    assert pl["sheets"][0]["rows"], "the evidence sheet is never empty"
    assert pl["sheets"][1]["name"] == "Pending an appeal"
    assert [r["item_id"] for r in pl["sheets"][1]["rows"]] == ["2", "O1"]


def test_the_daily_report_marks_an_incomplete_measurement_in_its_subtitle(db, monkeypatch):
    monkeypatch.setattr(RR.C, "sb", lambda: db)
    assert _build(NO_FEED_CO)["subtitle"].startswith("NOT A FULL MEASUREMENT")
    assert "0 pending an appeal" in _build(NO_FEED_CO)["subtitle"]
    assert not _build(PER_NUMBER_CO)["subtitle"].startswith("NOT A FULL MEASUREMENT")


def test_the_daily_report_is_declared_the_way_a_daily_report_is(db):
    spec = RR.REPORTS["commission_discrepancy_appeals"]
    assert spec["wants_auth"] is True, "the handler scopes by caller — without it the Header sentinel binds"
    assert spec["urgent"] is True
    assert spec["role_scopes"] == ["market", "region", "regional", "all"]
    assert spec["live_path"]({}) == "/commcalc/commission-discrepancy"
