"""Unit: the register's day-end count is one row per tender the ORG offers (index §POS-23).

OWNER ASK 2026-12-19, verbatim: *"create a cash register open and close process for all stores with
tender count at the end of the day and cash declare at the beginning of the day"*.

The close used to take ONE number — the cash in the drawer — and compare it against opening float
plus the day's cash payments. Every other tender the till took (the card batch, the checks, the
external terminal) was closed with nothing counted and nothing compared, so a card total that did
not match the processor's batch was invisible at the one moment a human is standing at the drawer.

WHAT THESE COVER THAT THE HARNESS DOES NOT. `harness_pos_register_count.py` locks the wiring and the
one-home rules by reading source. These are the arithmetic and the refusals, exercised through
pytest so a regression shows up in the ordinary test run as well as in the harness.
"""
import pytest

from app.modules.pos import register_count as rc
from app.modules.pos import tender_vocabulary as tv

#: Two orgs that declared DIFFERENT things, resolved through the §POS-15 one home rather than written
#: out by hand — a fixture where both tenants offer the same buttons cannot see a leak.
HOUSE = tv.offered({})
EXTERNAL = tv.offered({tv.SUSPEND_CARDS_KEY: True, tv.TERMS_ENABLED_KEY: False})

PAYMENTS = [
    {"payment_method": "cash", "amount": 120.00},
    {"payment_method": "cash", "amount": 35.50},
    {"payment_method": "credit_card", "amount": 420.00},
    {"payment_method": "check", "amount": 60.00},
    {"payment_method": "terms", "amount": 250.00},
]
FLOAT = 200.00
DRAWER = rc.drawer_keys(HOUSE)[0]


def by_key(sheet):
    return {r["key"]: r for r in sheet["rows"]}


def test_a_sheet_has_one_row_per_tender_the_org_offers():
    assert [r["key"] for r in rc.sheet(HOUSE, FLOAT, PAYMENTS)["rows"]] == [t["key"] for t in HOUSE]


def test_the_opening_declaration_lands_on_the_drawer_leg_and_no_other():
    rows = by_key(rc.sheet(HOUSE, FLOAT, PAYMENTS))
    assert rows[DRAWER]["expected"] == pytest.approx(355.50)      # 200 float + 155.50 cash rung
    raw = rc.totals_by_method(PAYMENTS)
    for key, row in rows.items():
        if key != DRAWER:
            assert row["expected"] == pytest.approx(raw.get(key, 0.0))


def test_the_sheet_carries_the_declaration_it_is_measured_from():
    """A reader must not have to find the opening float on another screen to judge the close."""
    assert rc.sheet(HOUSE, FLOAT, PAYMENTS)["opening_float"] == pytest.approx(200.00)


def test_offered_is_required_because_a_vocabulary_is_never_a_default():
    """Owner directive 2026-10-30: a caller that has not asked the org may not answer for it."""
    with pytest.raises(ValueError):
        rc.sheet(None, FLOAT, PAYMENTS)
    with pytest.raises(ValueError):
        rc.expected_legs(None, FLOAT, PAYMENTS)


def test_an_org_that_offers_nothing_gets_nothing_not_the_house_set():
    assert rc.sheet([], FLOAT, PAYMENTS)["rows"] == []


def test_not_counted_is_not_zero():
    part = by_key(rc.sheet(HOUSE, FLOAT, PAYMENTS, {DRAWER: 355.50}))
    for t in rc.countable(HOUSE):
        if t["key"] == DRAWER:
            continue
        assert part[t["key"]]["counted"] is None, "an uncounted leg must not read as 0.00"
        assert part[t["key"]]["variance"] is None, "and it must carry no variance"


def test_a_counted_zero_is_distinct_from_not_counted():
    assert rc.sheet(HOUSE, 0, [], {DRAWER: 0})["rows"][0]["counted"] == 0.0
    assert rc.sheet(HOUSE, 0, [], {})["rows"][0]["counted"] is None


def test_counting_every_leg_balances_and_says_so():
    full = {t["key"]: rc.expected_legs(HOUSE, FLOAT, PAYMENTS)[t["key"]] for t in rc.countable(HOUSE)}
    done = rc.sheet(HOUSE, FLOAT, PAYMENTS, full)
    assert done["counted_all"] is True
    assert done["variance_total"] == 0.0
    assert rc.sentence(done) == "Counted and balanced."


@pytest.mark.parametrize("delta,word", [(-20, "short"), (20, "over")])
def test_a_short_or_over_drawer_is_named(delta, word):
    full = {t["key"]: rc.expected_legs(HOUSE, FLOAT, PAYMENTS)[t["key"]] for t in rc.countable(HOUSE)}
    full[DRAWER] += delta
    s = rc.sheet(HOUSE, FLOAT, PAYMENTS, full)
    assert by_key(s)[DRAWER]["over_short"] == word
    assert word in rc.sentence(s)


def test_money_that_settles_later_is_shown_but_not_counted():
    """A sale on account is money OWED. Its day total is still reported — silence would read as
    "none" — but no cashier is asked to count cash that is not in the building."""
    later = [t for t in HOUSE if not t.get("settles_now")][0]
    rows = by_key(rc.sheet(HOUSE, FLOAT, PAYMENTS))
    assert rows[later["key"]]["countable"] is False
    assert rows[later["key"]]["expected"] == pytest.approx(250.00)
    assert rc.clean_counts({later["key"]: 250.0}, HOUSE) == {}


def test_the_deferred_leg_is_left_out_of_the_total_being_counted_against():
    assert rc.sheet(HOUSE, FLOAT, PAYMENTS)["expected_total"] == pytest.approx(355.50 + 420.00 + 60.00)


def test_an_unknown_tender_is_reported_never_dropped():
    """Folding money we do not have a word for into nothing would make a short drawer look balanced."""
    odd = rc.sheet(HOUSE, FLOAT, PAYMENTS + [{"payment_method": "gift_card", "amount": 75.00}])
    assert {r["key"]: r["taken"] for r in odd["unrecognised"]} == {"gift_card": 75.00}
    assert odd["drawer_expected"] == pytest.approx(355.50), "and it must not reach the drawer"


def test_a_payment_with_no_tender_at_all_is_named():
    odd = rc.sheet(HOUSE, FLOAT, PAYMENTS + [{"amount": 5.00}])
    assert {r["label"] for r in odd["unrecognised"]} == {"(no tender recorded)"}


def test_a_negative_count_is_refused_in_one_sentence():
    with pytest.raises(ValueError):
        rc.clean_counts({DRAWER: -1}, HOUSE)
    assert rc.blockers(HOUSE, {DRAWER: -1}) == ["a counted amount cannot be negative"]


def test_the_drawer_must_be_counted_before_the_register_closes():
    assert rc.blockers(HOUSE, {}) == ["count the cash in the drawer before closing"]
    assert rc.blockers(HOUSE, {DRAWER: 1}) == []


def test_a_tenant_asking_for_a_full_count_is_blocked_until_every_leg_is_counted():
    blocked = rc.blockers(HOUSE, {DRAWER: 1}, require_every_tender=True)
    assert len(blocked) == 1
    assert "Credit" in blocked[0], "the legs still to count are NAMED, not merely counted"


def test_a_key_the_org_does_not_offer_is_never_stored_as_a_count():
    assert rc.clean_counts({"gift_card": 10, DRAWER: 5}, HOUSE) == {DRAWER: 5.0}


# ── the 2026-10-30 rule: every tenant, and no leakage between them ─────────────────────────────────
def test_each_tenant_gets_its_own_shape_from_the_same_payment_rows():
    house, external = rc.sheet(HOUSE, FLOAT, PAYMENTS), rc.sheet(EXTERNAL, FLOAT, PAYMENTS)
    assert [r["key"] for r in house["rows"]] != [r["key"] for r in external["rows"]]
    assert house["expected_total"] != external["expected_total"]


def test_a_tenant_with_card_processing_suspended_has_no_integrated_card_leg():
    keys = [r["key"] for r in rc.sheet(EXTERNAL, FLOAT, PAYMENTS)["rows"]]
    assert "credit_card" not in keys and "debit_card" not in keys
    assert "credit_card" in [r["key"] for r in rc.sheet(HOUSE, FLOAT, PAYMENTS)["rows"]]


def test_a_tenant_that_switched_off_a_tender_still_sees_the_money_rung_on_it():
    """Switching a tender off mid-day does not unring the sales — the money is reported, not hidden."""
    taken = {r["key"] for r in rc.sheet(EXTERNAL, FLOAT, PAYMENTS)["unrecognised"]}
    assert "credit_card" in taken and "terms" in taken


def test_one_tenants_declaration_never_mutates_the_others():
    assert tv.offered({}) == HOUSE
    assert tv.offered({tv.SUSPEND_CARDS_KEY: True, tv.TERMS_ENABLED_KEY: False}) == EXTERNAL


def test_exactly_one_tender_is_the_physical_drawer():
    """`in_drawer` is DECLARED on the vocabulary. If a second tender ever claims the drawer, the
    opening float would be counted twice."""
    assert sum(1 for t in tv.all_tenders() if t.get("in_drawer")) == 1
