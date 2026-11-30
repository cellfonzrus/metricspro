"""UNIT: the Weekly Performance Review fold — pure, DB-free (docs/TESTING.md §1, TDD).

Owner ask 2026-11-16, verbatim: *"Add the performance deck to the management tile but allow access
only for the admins, make this report every week at the end of the week so the same can be reviewed
every monday with the dm, it should have invenotry aging for rteh repsective carrier also as one of
the items to review., make a separate report for each market and one consolidated for the entire
company, is there any way we can make this on demand"* — and, in the follow-up, *"let us make it on
demand"*.

These tests are written BEFORE the module. They pin the three things this report can get silently
wrong:

  · A FACT NOBODY MEASURED IS NEVER A ZERO. Every item is three-state (measured / not measured), the
    reason is carried in words, and the figure is None — the Zero Sales doctrine (§CORE-27) applied
    to a review pack a district manager is going to be judged on.
  · A STORE IS NEVER DROPPED. A store the market index cannot place lands in a named scope of its
    own; a market scope that loses a store would quietly shrink the company total.
  · THE TENANT'S OWN VOCABULARY IS A REQUIRED ARGUMENT (CLAUDE.md "Every feature is for EVERY
    tenant"). Markets and carrier labels are handed in. With nothing declared the review says
    nothing is identified, and it can never reach for another tenant's words.
"""
import pytest

from app.modules.commcalc import weekly_review as wr


# ── the item registry ─────────────────────────────────────────────────────────────────────────────
def test_every_review_item_is_declared_once_with_the_words_a_manager_reads():
    keys = [i["key"] for i in wr.ITEMS]
    assert len(keys) == len(set(keys)), "an item key is declared twice"
    for i in wr.ITEMS:
        assert i["label"] and i["source"], f"{i['key']} must say what it is and where it comes from"
        assert i["unit"] in ("money", "count", "pct"), i["key"]
        # WHAT THE FIGURE COVERS is declared, because a month-to-date figure on a weekly pack is
        # honest only when the pack says it is monthly.
        assert i["window"] in ("week", "period", "today"), i["key"]


def test_every_item_carries_its_window_onto_the_pack():
    out = wr.review(_scope(), facts={}, week=_WEEK)
    for item in out["items"]:
        assert item["window"] == wr.ITEM_BY_KEY[item["key"]]["window"]


def test_the_items_the_owner_named_are_on_the_review():
    keys = set(i["key"] for i in wr.ITEMS)
    for named in ("profit", "commission", "accessory", "growth", "rep_watch", "aging", "payroll"):
        assert named in keys, f"the owner's review item {named!r} is not declared"


# ── the week ──────────────────────────────────────────────────────────────────────────────────────
def test_the_review_week_is_the_last_completed_week_before_the_monday_meeting():
    # Monday 16 November 2026, weeks declared to end on Sunday: the week under review is the one
    # that just closed, 9–15 November — never the part-week the meeting sits in.
    w = wr.week_window("2026-11-16", week_ends_on=wr.SUNDAY)
    assert w["date_from"] == "2026-11-09"
    assert w["date_to"] == "2026-11-15"
    assert w["week_ending"] == "2026-11-15"
    assert "9" in w["label"] and "15" in w["label"]


def test_a_review_generated_on_the_closing_day_itself_covers_that_week():
    # Run on Saturday with Saturday declared as the end of the week: the week ending TODAY is
    # complete, so it is the one reviewed.
    w = wr.week_window("2026-11-14", week_ends_on=wr.SATURDAY)
    assert w["date_from"] == "2026-11-08" and w["date_to"] == "2026-11-14"


def test_the_closing_weekday_is_declared_not_assumed():
    assert wr.HOUSE_CONFIG["week_ends_on"] in range(7)
    # A value outside the week is refused rather than silently read as Sunday.
    with pytest.raises(wr.ConfigRefused):
        wr.week_window("2026-11-16", week_ends_on=9)


# ── nothing measured is never zero ────────────────────────────────────────────────────────────────
def test_an_item_with_no_facts_says_so_and_carries_no_figure():
    out = wr.review(_scope(), facts={}, week=_WEEK)
    by_key = {i["key"]: i for i in out["items"]}
    for key in ("profit", "commission", "accessory", "growth", "rep_watch", "aging", "payroll"):
        item = by_key[key]
        assert item["state"] == wr.NOT_MEASURED, key
        assert item["figure"] is None, f"{key} invented a figure out of nothing"
        assert item["reason"], f"{key} must say in words why it has no number"


def test_a_failed_read_is_reported_as_itself_and_does_not_fail_the_whole_review():
    out = wr.review(_scope(), facts={"profit": wr.Unreadable("the gross profit read timed out")},
                    week=_WEEK)
    item = {i["key"]: i for i in out["items"]}["profit"]
    assert item["state"] == wr.NOT_MEASURED and item["figure"] is None
    assert "timed out" in item["reason"]
    assert len(out["items"]) == len(wr.ITEMS), "one unreadable fact must not drop the other items"


# ── the money items ───────────────────────────────────────────────────────────────────────────────
def test_profit_is_folded_from_the_store_rows_the_gp_report_served():
    rows = [{"store_code": "A-1", "address": "1 First St", "total_rev": 1000.0, "net_profit": 250.0},
            {"store_code": "A-2", "address": "2 Second St", "total_rev": 500.0, "net_profit": -75.0}]
    out = wr.review(_scope(["A-1", "A-2"]), facts={"profit": rows}, week=_WEEK)
    item = {i["key"]: i for i in out["items"]}["profit"]
    assert item["state"] == wr.MEASURED
    assert item["figure"] == 175.0
    assert item["detail"]["revenue"] == 1500.0
    assert [r["store_code"] for r in item["rows"]] == ["A-1", "A-2"]
    assert [r["store_code"] for r in item["detail"]["losing"]] == ["A-2"], "a losing store is named"


def test_growth_needs_both_periods_and_states_the_direction():
    out = wr.review(_scope(), week=_WEEK,
                    facts={"growth": {"current": {"boxes": 110, "revenue": 2200.0},
                                      "prior": {"boxes": 100, "revenue": 2000.0}}})
    item = {i["key"]: i for i in out["items"]}["growth"]
    assert item["state"] == wr.MEASURED
    assert item["figure"] == 10.0, "boxes grew 10%"
    assert item["detail"]["revenue_change_pct"] == 10.0


def test_growth_with_no_prior_period_refuses_to_claim_a_direction():
    out = wr.review(_scope(), week=_WEEK,
                    facts={"growth": {"current": {"boxes": 110, "revenue": 2200.0}, "prior": None}})
    item = {i["key"]: i for i in out["items"]}["growth"]
    assert item["state"] == wr.NOT_MEASURED and item["figure"] is None
    assert "prior" in item["reason"].lower()


def test_the_accessory_gap_is_measured_against_the_targets_the_tenant_saved():
    rows = [{"store_code": "A-1", "target": 12000.0, "achieved": 9000.0},
            {"store_code": "A-2", "target": None, "achieved": 4000.0}]
    out = wr.review(_scope(["A-1", "A-2"]), facts={"accessory": rows}, week=_WEEK)
    item = {i["key"]: i for i in out["items"]}["accessory"]
    assert item["figure"] == -3000.0, "the gap is achieved minus target, over targeted stores only"
    # A store with no saved target is SHOWN and not counted — never scored against another store's
    # goal and never read as a store that hit its number.
    shown = {r["store_code"]: r for r in item["rows"]}
    assert shown["A-2"]["gap"] is None and shown["A-2"]["state"] == wr.NOT_MEASURED
    assert item["detail"]["stores_without_a_target"] == 1


# ── inventory aging, per carrier ──────────────────────────────────────────────────────────────────
#
# THE FOLD IS NOT HERE ANY MORE, and that is the fix (owner report 2026-11-17: *"the inventory aging
# is not correct it shows all devices out of the [carrier]'s day window"*). The review used to
# compose the aging report's `buckets` — the owed > 0 BILLING subset, which is almost entirely old
# stock — and report every device as past its window. The per-carrier fold over the WHOLE shelf has
# one home (`payables/unsold_inventory.aging_by_carrier`, proved by `harness_device_aging_policy.py`
# §I) and the review QUOTES it. What is pinned here is that the quote is honest.
#: Two carriers, with the windows and shelves this test needs — and BUILT BY THE REAL FOLD rather
#: than typed out. A hand-written fact is a second copy of the fold's output shape, and on
#: 2026-11-29 that copy went stale: the fold gained a `within_window` field per cell and this
#: fixture, carrying the old shape, went on asserting against a fact no caller is ever served.
#: `aging_by_carrier` is pure and DB-free, so the test can just call it.
_AGING_MAPS = [{"carrier_id": "c1", "label": "Shape One", "sell_within_days": 12,
                "warn_after_days": 8},
               # DECLARES NO WINDOW: the house default answers for it, and the cell says so.
               {"carrier_id": "c2", "label": "Shape Two"}]
_AGING_SHELF = [{"carrier_id": "c1", "aging_bucket": "warn", "owed_to_vip": 300.0},
                {"carrier_id": "c1", "aging_bucket": "missed", "owed_to_vip": 100.0},
                {"carrier_id": "c2", "aging_bucket": "under45", "owed_to_vip": 50.0}]


def _aging_fact(**over):
    from app.modules.payables import unsold_inventory as _unsold
    fact = dict(_unsold.aging_by_carrier(_AGING_SHELF, _unsold.policies_from(_AGING_MAPS),
                                         _AGING_MAPS),
                basis="every unsold device handed in")
    fact.update(over)
    return fact


def test_inventory_aging_quotes_the_whole_shelf_per_carrier_with_each_declared_window():
    out = wr.review(_scope(), week=_WEEK, facts={"aging": _aging_fact()})
    item = {i["key"]: i for i in out["items"]}["aging"]
    assert item["state"] == wr.MEASURED
    assert item["figure"] == 1, "one device is past its carrier's own window"
    # THE REGRESSION: the devices still INSIDE their window are reported, which is precisely what a
    # pack built from the owed>0 subset could never say.
    assert item["detail"]["devices"] == 3 and item["detail"]["within_window"] == 2
    by_carrier = {c["label"]: c for c in item["rows"]}
    assert by_carrier["Shape One"]["sell_within_days"] == 12
    assert by_carrier["Shape One"]["missed"] == 1 and by_carrier["Shape One"]["owed"] == 400.0
    # A carrier that declared no window is still reported, saying the house default answered.
    assert by_carrier["Shape Two"]["declared"] is False
    assert item["detail"]["carriers_with_no_declared_window"] == 1


def test_a_device_whose_carrier_is_not_declared_is_reported_not_silently_bucketed():
    out = wr.review(_scope(), week=_WEEK,
                    facts={"aging": _aging_fact(devices_with_no_carrier=1)})
    item = {i["key"]: i for i in out["items"]}["aging"]
    assert item["detail"]["devices_with_no_carrier"] == 1
    assert "carrier" in " ".join(item["narrative"]).lower()


def test_an_aging_answer_without_its_per_carrier_fold_is_not_measured_never_an_empty_shelf():
    item = {i["key"]: i for i in
            wr.review(_scope(), week=_WEEK, facts={"aging": {"devices": 9}})["items"]}["aging"]
    assert item["state"] == wr.NOT_MEASURED and item["figure"] is None


# ── scopes: one review per market, one consolidated, nothing dropped ──────────────────────────────
def _facts_for(codes):
    return {"profit": [{"store_code": c, "address": c, "total_rev": 100.0, "net_profit": 10.0}
                       for c in codes]}


def test_one_review_per_declared_market_plus_a_consolidated_company_review():
    scopes = wr.scopes(markets={"Chicago": ["A-1", "A-2"], "New York": ["B-1"]},
                       store_codes=["A-1", "A-2", "B-1"], visible_markets=None)
    kinds = [s["kind"] for s in scopes]
    assert kinds.count("company") == 1
    assert sorted(s["label"] for s in scopes if s["kind"] == "market") == ["Chicago", "New York"]
    company = [s for s in scopes if s["kind"] == "company"][0]
    assert sorted(company["store_codes"]) == ["A-1", "A-2", "B-1"]


def test_a_store_no_market_claims_is_reviewed_in_a_scope_of_its_own():
    scopes = wr.scopes(markets={"Chicago": ["A-1"]}, store_codes=["A-1", "ORPHAN"], visible_markets=None)
    unplaced = [s for s in scopes if s["kind"] == "unplaced"]
    assert unplaced and unplaced[0]["store_codes"] == ["ORPHAN"]
    assert "market" in unplaced[0]["note"].lower()
    company = [s for s in scopes if s["kind"] == "company"][0]
    assert "ORPHAN" in company["store_codes"], "the company total still counts every store"


def test_nothing_declared_means_nothing_identified_and_the_review_says_so():
    # No markets declared for this tenant: there is no market report to give, and the company
    # review still stands. A house market vocabulary must never appear here.
    scopes = wr.scopes(markets={}, store_codes=["A-1"], visible_markets=None)
    assert [s["kind"] for s in scopes] == ["company", "unplaced"]
    assert "no market" in scopes[-1]["note"].lower()


def test_the_market_vocabulary_is_a_required_argument():
    with pytest.raises(TypeError):
        wr.scopes(store_codes=["A-1"], visible_markets=None)          # type: ignore[call-arg]


def test_the_company_review_totals_what_the_market_reviews_total():
    scopes = wr.scopes(markets={"Chicago": ["A-1", "A-2"], "New York": ["B-1"]},
                       store_codes=["A-1", "A-2", "B-1"], visible_markets=None)
    pack = wr.build(scopes, facts=_facts_for(["A-1", "A-2", "B-1"]), week=_WEEK,
                    as_of="2026-11-16")
    def profit(review):
        return {i["key"]: i for i in review["items"]}["profit"]["figure"]
    assert profit(pack["company"]) == 30.0
    assert sum(profit(m) for m in pack["markets"]) == profit(pack["company"])
    assert pack["week"] == _WEEK and pack["as_of"] == "2026-11-16"


def test_every_review_carries_the_week_and_its_scope_so_a_pack_cannot_be_read_out_of_context():
    scopes = wr.scopes(markets={"Chicago": ["A-1"]}, store_codes=["A-1"], visible_markets=None)
    pack = wr.build(scopes, facts=_facts_for(["A-1"]), week=_WEEK, as_of="2026-11-16")
    for review in [pack["company"]] + list(pack["markets"]):
        assert review["scope"]["kind"] in ("company", "market", "unplaced")
        assert review["week"] == _WEEK
        assert len(review["items"]) == len(wr.ITEMS)


# ── the gate: two tiers, and the second one is bounded by what the person manages ────────────────
#
# Owner 2026-11-30: *"Weekly Performance Review needs access by regional manager in cellfonzrus"*.
# The pack was administrators-only. A regional manager now opens the markets they are ASSIGNED to
# manage — and nothing else: no consolidated company pack, no market they do not cover, no config
# write and no standing-run control. The tier is decided here, once, and the router hands in the two
# facts it must ask an authority for (is this role market-or-wider; which stores does this login
# manage), because this module is pure.
def test_an_administrator_opens_every_scope():
    assert wr.review_access({"perms": {"modules": ["admin", "commissions"]}},
                            market_or_wider=False) == wr.ACCESS_ALL
    assert wr.review_access({"super_admin": True, "perms": {}},
                            market_or_wider=False) == wr.ACCESS_ALL


def test_a_market_or_wider_manager_opens_their_own_markets_only():
    perms = {"perms": {"scope": "region", "modules": ["commissions"]}}
    assert wr.review_access(perms, market_or_wider=True) == wr.ACCESS_COVERED
    assert wr.review_allowed(perms, market_or_wider=True) is True


def test_a_store_scoped_login_is_still_refused():
    rep = {"perms": {"scope": "self", "modules": []}}
    assert wr.review_access(rep, market_or_wider=False) == wr.ACCESS_NONE
    assert wr.review_allowed(rep, market_or_wider=False) is False
    assert wr.review_access(None, market_or_wider=True) == wr.ACCESS_NONE, \
        "an unresolvable caller is refused, never admitted — the gate degrades CLOSED"
    assert wr.review_access({}, market_or_wider=True) == wr.ACCESS_NONE


def test_an_explicit_per_role_grant_decides_either_way():
    granted = {"perms": {"scope": "store", "pages": {wr.PAGE: True}}}
    assert wr.review_access(granted, market_or_wider=False) == wr.ACCESS_COVERED, \
        "an admin may grant the review to a role the scope tier would refuse — config, never code"
    denied = {"perms": {"scope": "region", "pages": {wr.PAGE: False}}}
    assert wr.review_access(denied, market_or_wider=True) == wr.ACCESS_NONE, \
        "and may take it away from a role the scope tier would admit"
    assert wr.review_access({"super_admin": True, "perms": {"pages": {wr.PAGE: False}}},
                            market_or_wider=False) == wr.ACCESS_ALL, \
        "a platform super-admin is never locked out of the platform (NO LOCKOUT)"


def test_an_explicit_grant_never_widens_to_the_whole_company():
    for perms in ({"perms": {"scope": "all", "pages": {wr.PAGE: True}}},
                  {"perms": {"scope": "all", "modules": ["commissions"]}}):
        assert wr.review_access(perms, market_or_wider=True) == wr.ACCESS_COVERED, \
            "a company-wide REPORTING scope is still not the administrator tier"


def test_the_scope_authority_is_a_required_argument():
    import pytest as _pytest
    with _pytest.raises(TypeError):
        wr.review_access({"perms": {"scope": "region"}})


def test_a_covered_caller_sees_their_market_packs_and_the_whole_company():
    """Owner 2026-11-30 chose "markets + consolidated": the company's own week is the context their
    markets are read in. WHICH markets they get a pack FOR is a separate argument from which markets
    EXIST, because the unplaced scope is a COMPLEMENT and a complement is only as narrow as the set
    it subtracts (security pass 2026-11-30)."""
    scoped = wr.scopes(markets={"NYC": ["B-1"], "NJ": ["B-2"]},
                       store_codes=["B-1", "B-2", "B-9", "B-7"],
                       visible_markets={"NYC"})
    assert [s["kind"] for s in scoped] == ["company", "market", "unplaced"]
    assert scoped[0]["store_codes"] == ["B-1", "B-2", "B-9", "B-7"], \
        "the consolidated pack is the whole estate, never the assignment"
    assert scoped[1]["label"] == "NYC" and scoped[1]["store_codes"] == ["B-1"]
    assert scoped[2]["store_codes"] == ["B-9", "B-7"] and scoped[2]["note"], \
        "a store no DECLARED market claims is still not dropped (rule 2)"


def test_the_unplaced_pack_is_never_the_markets_a_caller_may_not_see():
    """THE REGRESSION. Until the security pass the router handed `scopes` only the caller's own
    markets, so `claimed` shrank with the declaration and "stores no market claims" became "stores
    no market of YOURS claims" — the other market's stores, with their rows, under a note saying no
    market could carry them."""
    markets = {"North": ["N-1", "N-2"], "South": ["S-1", "S-2"]}
    codes = ["N-1", "N-2", "S-1", "S-2", "ORPHAN"]
    scoped = wr.scopes(markets=markets, store_codes=codes, visible_markets={"North"})
    unplaced = [s for s in scoped if s["kind"] == "unplaced"][0]
    assert unplaced["store_codes"] == ["ORPHAN"]
    assert not [c for s in scoped if s["kind"] != "company"
                for c in s["store_codes"] if c in ("S-1", "S-2")], \
        "not one store of a market they may not see, outside the consolidated pack"
    # The control: the old shape really did leak, so the assertion above is not vacuous.
    leaky = wr.scopes(markets={"North": markets["North"]}, store_codes=codes, visible_markets=None)
    assert [s for s in leaky if s["kind"] == "unplaced"][0]["store_codes"] \
        == ["S-1", "S-2", "ORPHAN"]


def test_which_markets_exist_and_which_may_be_seen_are_both_required():
    with pytest.raises(TypeError):
        wr.scopes(markets={"NYC": ["B-1"]}, store_codes=["B-1"])


_WEEK = {"date_from": "2026-11-09", "date_to": "2026-11-15", "week_ending": "2026-11-15",
         "label": "9–15 November 2026"}


def _scope(codes=("A-1",)):
    return {"kind": "company", "label": "Company", "store_codes": list(codes), "note": ""}
