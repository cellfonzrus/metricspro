"""Integration: the SHIPPED route-authority ledger, swept against the real module tree (§CORE-88).

The unit tests next door assert the mechanism over ledgers written by hand. These assert the thing
that actually ships: the real `BOOTSTRAP`, the real `REASON_REFERENCES`, and the real routes under
`app/modules/`, so that a claim about the platform fails when the platform changes rather than when
a fixture does.

Found by access-probe run 350 (2026-12-15), probing `payables`: the ledger's `payables` row stated
no reason of its own, it pointed at `account`'s — and `account`'s was retired by the owner's ruling
of 2026-12-13 (§CORE-80, 23/28 -> 13/10) with nothing bringing the borrower back in front of a
person. Prose cannot go red.
"""
import os

from app.core import route_authority as ra
from app.core import route_authority_coverage as cov

BACKEND = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODULES = os.path.join(BACKEND, "app", "modules")


def test_the_shipped_ledger_borrows_no_stale_reason():
    faults = ra.stale_deferrals(cov.BOOTSTRAP, references=cov.REASON_REFERENCES)
    assert faults == [], "\n".join(
        "%s -> %s: %s" % (f["module"], f["cited"], f["why"]) for f in faults)


def test_no_row_states_its_reason_only_by_naming_another_pinned_module():
    """The B5 hole, asserted directly: 'words' is not 'a reason'. Every row must either stand on
    its own sentence, defer STRUCTURALLY, or declare the citation a reference with a reason."""
    for module, row in cov.BOOTSTRAP.items():
        why = str(row.get("why") or "")
        cited = {c for c in cov.BOOTSTRAP if c != module and ra._names_module(why, c)}
        declared = set(cov.REASON_REFERENCES.get(module, {}))
        deferred = {str((row.get("defers_to") or {}).get("module") or "")} - {""}
        assert not (cited - declared - deferred), (
            f"{module} names {sorted(cited - declared - deferred)} in prose with nothing structural "
            f"behind it")


def test_every_reference_entry_carries_a_reason_and_is_not_stale():
    for module, entries in cov.REASON_REFERENCES.items():
        why = str((cov.BOOTSTRAP.get(module) or {}).get("why") or "")
        for cited, reason in entries.items():
            assert str(reason).strip(), f"{module} -> {cited} is reasonless"
            assert ra._names_module(why, cited), (
                f"{module} -> {cited} is STALE: the reason no longer names that module")


def test_the_payables_pin_still_matches_what_the_tree_measures():
    """★ The instance, pinned against the REAL tree. ★ `payables` ships no gate vocabulary at all —
    which is why §CORE-80's sweep passed it by: that change replaced `require_org`, and there was
    no `require_org` here to replace. If somebody gates a payables route, this goes red and the pin
    must come DOWN with it — the ratchet's whole point, and the reason a paid-down debt is re-pinned
    rather than left as slack.
    """
    rows = {r["module"]: r for r in ra.sweep_platform(MODULES)}
    assert rows.get("payables", {}).get("routes"), (
        "payables no longer ships routes — re-examine its ledger row")
    pin = cov.BOOTSTRAP["payables"]
    measured_w = rows["payables"]["writes_cannot_ask"]
    measured_r = rows["payables"]["reads_cannot_ask"]
    assert measured_w <= pin["writes_cannot_ask"], (
        f"payables blind WRITES rose to {measured_w} over a pin of {pin['writes_cannot_ask']}")
    assert measured_r <= pin["reads_cannot_ask"], (
        f"payables blind READS rose to {measured_r} over a pin of {pin['reads_cannot_ask']}")
    assert measured_w >= pin["writes_cannot_ask"] - cov.PIN_SLACK, (
        f"payables blind writes fell to {measured_w}: re-pin it, do not leave the slack")
    assert measured_r >= pin["reads_cannot_ask"] - cov.PIN_SLACK, (
        f"payables blind reads fell to {measured_r}: re-pin it, do not leave the slack")
