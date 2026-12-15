"""Unit: a route-authority deferral that BORROWS another module's reason (§CORE-88) — DB-free, pure.

THE CLASS, found by the daily access probe (§CORE-42) on 2026-12-15 while probing `payables`.

`route_authority_coverage.BOOTSTRAP` carries, per module, the blind-route debt it still owes and a
`why` saying why that debt is not closed yet. One of those reasons did not state a reason at all —
it POINTED AT ANOTHER MODULE's: *"payment writes; finance-owned, same reason as account"*. Two days
earlier the owner ruled on exactly that audience, `account`'s debt was paid down and its row
re-pinned 23/28 -> 13/10 — and nothing brought the module that had borrowed the retired reason back
in front of a human. A `why` is prose; no check compared it with the state of the module it cited.

So the deferral becomes STRUCTURAL and the staleness becomes MACHINE-CHECKABLE: a borrowing row
records the cited module's debt as it stood when the excuse was written, and the build goes red the
moment that debt moves.

Asserted over declarations written HERE, so a claim about the mechanism fails for its own reason
rather than because a real module's pin changed.
"""
import pytest

from app.core import route_authority as ra


def _led(**rows):
    """A ledger shaped like BOOTSTRAP's rows, with only what this mechanism reads."""
    out = {}
    for mod, spec in rows.items():
        row = {"writes_cannot_ask": spec.get("w", 0),
               "reads_cannot_ask": spec.get("r", 0),
               "why": spec.get("why", "a reason of its own")}
        if "defers_to" in spec:
            row["defers_to"] = spec["defers_to"]
        out[mod] = row
    return out


# ── 1. a citation that still holds is not a finding ───────────────────────────────────────────────
def test_a_citation_whose_snapshot_still_matches_is_quiet():
    led = _led(
        account=dict(w=13, r=10),
        payables=dict(w=7, r=14, why="payment writes; finance-owned, same reason as account",
                      defers_to={"module": "account", "writes_cannot_ask": 13, "reads_cannot_ask": 10}),
    )
    assert ra.stale_deferrals(led, references={}) == []


# ── 2. ★ THE INSTANCE: the cited module's debt moved and nobody re-examined the borrower ★ ────────
def test_a_borrowed_reason_goes_red_when_the_cited_debt_is_paid_down():
    led = _led(
        account=dict(w=13, r=10),                      # paid down on 2026-12-13
        payables=dict(w=7, r=14, why="payment writes; finance-owned, same reason as account",
                      defers_to={"module": "account",  # snapshot taken BEFORE the ruling
                                 "writes_cannot_ask": 23, "reads_cannot_ask": 28}),
    )
    bad = ra.stale_deferrals(led, references={})
    assert [b["module"] for b in bad] == ["payables"]
    assert bad[0]["cited"] == "account"
    assert "23" in bad[0]["why"] and "13" in bad[0]["why"]


def test_it_goes_red_when_the_cited_debt_GROWS_too():
    """Either direction is a changed reason. A ratchet elsewhere forbids growth; this one only
    asks whether the sentence a human wrote is still about the module it names."""
    led = _led(
        account=dict(w=30, r=10),
        payables=dict(w=7, r=14, why="same reason as account",
                      defers_to={"module": "account", "writes_cannot_ask": 23, "reads_cannot_ask": 28}),
    )
    assert [b["module"] for b in ra.stale_deferrals(led, references={})] == ["payables"]


# ── 3. a citation of a module the ledger does not carry ───────────────────────────────────────────
def test_a_citation_of_an_absent_module_is_a_finding():
    led = _led(payables=dict(w=7, r=14, why="same reason as account",
                             defers_to={"module": "account", "writes_cannot_ask": 23,
                                        "reads_cannot_ask": 28}))
    bad = ra.stale_deferrals(led, references={})
    assert [b["module"] for b in bad] == ["payables"]
    assert "does not carry" in bad[0]["why"]


# ── 4. ★ PROSE CANNOT CITE SILENTLY ★ — the same discipline §G already keeps for gate calls ───────
def test_a_why_that_names_another_module_without_a_structural_deferral_is_a_finding():
    led = _led(
        account=dict(w=13, r=10),
        payables=dict(w=7, r=14, why="payment writes; finance-owned, same reason as account"),
    )
    bad = ra.stale_deferrals(led, references={})
    assert [b["module"] for b in bad] == ["payables"]
    assert "prose" in bad[0]["why"].lower()


def test_a_module_name_inside_a_longer_word_is_not_a_citation():
    """`core` must not be found inside `scorecard`, or every row becomes a false citation."""
    led = _led(core=dict(w=8, r=18),
               payables=dict(w=7, r=14, why="the scorecard's own vocabulary, not a module's"))
    assert ra.stale_deferrals(led, references={}) == []


# ── 5. the reasoned inventory — a REFERENCE is not a DEFERRAL, and it must be non-stale ──────────
def test_a_declared_reference_excuses_the_prose_citation():
    led = _led(
        notify=dict(w=11, r=8),
        account=dict(w=13, r=10, why="the remainder are the cron entrypoint (gated on the notify "
                                     "secret, no role to ask)"),
    )
    assert ra.stale_deferrals(led, references={"account": {"notify": "names a SECRET, not a debt"}}) == []


def test_a_reference_whose_reason_is_blank_is_a_finding():
    led = _led(notify=dict(w=11, r=8), account=dict(w=13, r=10, why="the notify secret"))
    bad = ra.stale_deferrals(led, references={"account": {"notify": "   "}})
    assert [b["module"] for b in bad] == ["account"]
    assert "reasonless" in bad[0]["why"]


def test_a_reference_the_prose_no_longer_makes_is_STALE_and_a_finding():
    """The allowlist may not outlive the sentence it excuses (house rule: an inventory must be
    proved non-stale, or it silently widens)."""
    led = _led(notify=dict(w=11, r=8), account=dict(w=13, r=10, why="a reason naming nobody"))
    bad = ra.stale_deferrals(led, references={"account": {"notify": "names a SECRET, not a debt"}})
    assert [b["module"] for b in bad] == ["account"]
    assert "stale" in bad[0]["why"].lower()


def test_a_row_cannot_both_defer_to_and_merely_reference_the_same_module():
    led = _led(
        account=dict(w=13, r=10),
        payables=dict(w=7, r=14, why="same reason as account",
                      defers_to={"module": "account", "writes_cannot_ask": 13,
                                 "reads_cannot_ask": 10}),
    )
    bad = ra.stale_deferrals(led, references={"payables": {"account": "a reference"}})
    assert [b["module"] for b in bad] == ["payables"]
    assert "both" in bad[0]["why"]


# ── 6. the shape of a deferral is itself checked ──────────────────────────────────────────────────
@pytest.mark.parametrize("spec", [
    {"module": "account"},                                   # no snapshot at all
    {"module": "account", "writes_cannot_ask": 13},          # half a snapshot
    {"writes_cannot_ask": 13, "reads_cannot_ask": 10},       # names nobody
])
def test_an_ill_shaped_deferral_is_a_finding(spec):
    """A half-written snapshot is reported for its SHAPE. The row's prose still cites `account`
    with no usable deferral behind it, so the prose fault is reported too — both are true of the
    same row and the lock prints both rather than picking one."""
    led = _led(account=dict(w=13, r=10),
               payables=dict(w=7, r=14, why="same reason as account", defers_to=spec))
    bad = ra.stale_deferrals(led, references={})
    assert bad and {b["module"] for b in bad} == {"payables"}


# ── 7. ★ the inventory is a REQUIRED argument — no house default behind it ★ ──────────────────────
def test_references_is_required_and_has_no_default():
    with pytest.raises(TypeError):
        ra.stale_deferrals(_led(account=dict(w=13, r=10)))        # type: ignore[call-arg]


def test_a_module_never_cites_itself():
    led = _led(account=dict(w=13, r=10, why="account's own reason, naming account"))
    assert ra.stale_deferrals(led, references={}) == []
