"""THE KPI TABLE SHOWS THE KPIs THE TENANT DECLARED (index §COMMCALC-136).

THE REPORTED DEFECT, owner 2026-12-17: *"the kpi metrics dont show the total store trade in from the
imported report ... and also does not include in teh kpi metrics the category is also missing and so
is the data"*. Measured in production the same day: the December advocate report HAS the figures (76
trade-ins over 36 advocates, house org), migrations 1157/1159 are applied, and the pay engine already
knows how to score `tradein`. What could not show it was the SURFACE: the KPI Metrics "By Rep" table
built its columns from a seven-entry array typed into `commcalc/kpi/page.tsx`, so a KPI could be
declared, fed and scored and still be invisible.

Same class as the store half of that very page (§COMMCALC-60, where a `storeKey` map was the fourth
home of "which column is which metric") and as §COMMCALC-49.10 — a surface carrying its own copy of a
declaration answers for every tenant out of one tenant's vocabulary.

TWO FACTS THIS ADDS, both DERIVED from homes that already exist:
  · `kpi_failing.defs_split` — in force this period vs DECLARED BUT NOT YET STARTED. The second half
    is new: a metric dated into the future was simply dropped, so a tenant could not see a figure the
    feed was already delivering until the month it began to count. `defs_in_force` is now a
    dereference of this, never a second filter.
  · `dlar_metric_catalog.metric_kind` — is a scored metric a COUNT or a RATE. The page rendered every
    KPI as `value.toFixed(1) + '%'`, which is right for the house seven (all rates) and wrong for the
    eighth, a count, and wrong today for the count metrics other tenants already declare.
"""
import pytest

from app.modules.commcalc import dlar_metric_catalog as cat
from app.modules.commcalc import kpi_failing as kf


DEFS = (
    ("atu", "ATU", "kpi_atu_target", 55.0),
    ("tradein", "Trade-Ins", "kpi_tradein_target", 3.0),
)


# ── defs_split: scored now, versus declared for later ───────────────────────────────────────────
def test_an_undated_declaration_is_in_force_and_nothing_is_pending():
    in_force, pending = kf.defs_split(DEFS, {}, "December 2026")
    assert [d[0] for d in in_force] == ["atu", "tradein"]
    assert pending == ()


def test_a_metric_dated_into_the_future_is_pending_not_dropped():
    """THE WHOLE POINT. The owner's 2026-12-11 ruling scores trade-ins from January, and December's
    figure is already on the feed. Dropping it is what hid it."""
    in_force, pending = kf.defs_split(DEFS, {"tradein": "January 2027"}, "December 2026")
    assert [d[0] for d in in_force] == ["atu"]
    assert [d[0] for d in pending] == ["tradein"]


def test_the_month_it_starts_it_is_in_force_and_no_longer_pending():
    in_force, pending = kf.defs_split(DEFS, {"tradein": "January 2027"}, "January 2027")
    assert [d[0] for d in in_force] == ["atu", "tradein"]
    assert pending == ()


def test_december_2027_is_eleven_months_after_january_2027_not_before_it():
    """The text-compare trap this engine already carries one home for: 'December 2027' sorts BEFORE
    'January 2027' as a string. A metric starting in January 2027 must be in force that December."""
    in_force, _ = kf.defs_split(DEFS, {"tradein": "January 2027"}, "December 2027")
    assert [d[0] for d in in_force] == ["atu", "tradein"]


def test_no_period_asked_means_no_filter_and_nothing_pending():
    """`None` is "do not ask the question" everywhere in this module. A caller that does not name a
    month must not be told a metric is pending, which is a claim about a month."""
    in_force, pending = kf.defs_split(DEFS, {"tradein": "January 2027"}, None)
    assert [d[0] for d in in_force] == ["atu", "tradein"]
    assert pending == ()


def test_an_unreadable_start_date_leaves_the_metric_in_force():
    in_force, pending = kf.defs_split(DEFS, {"tradein": "whenever"}, "December 2026")
    assert [d[0] for d in in_force] == ["atu", "tradein"]
    assert pending == ()


def test_defs_in_force_is_the_same_answer_as_the_first_half_of_the_split():
    """One home, dereferenced. A second filter is the divergence this is all about."""
    for period in (None, "December 2026", "January 2027", "nonsense"):
        starts = {"tradein": "January 2027"}
        assert kf.defs_in_force(DEFS, starts, period) == kf.defs_split(DEFS, starts, period)[0]


def test_defs_split_never_raises_on_rubbish():
    assert kf.defs_split(None, None, None) == ((), ())
    assert kf.defs_split([("x",)], {"x": None}, "December 2026")[0] == (("x",),)


# ── metric_kind: a count is not a percentage ───────────────────────────────────────────────────
def test_the_eighth_metric_is_a_count():
    assert cat.metric_kind("tradein") == cat.COUNT


def test_the_house_seven_are_all_rates_so_no_display_moves():
    for key in ("atu", "protect", "boostapp", "byod", "familyplan", "tmr3", "aal"):
        assert cat.metric_kind(key) == cat.RATE, key


def test_a_metric_no_feed_fills_has_no_declared_kind():
    """A tenant's hand-entered metric is whatever they typed; claiming it is a percentage is how a
    count came to be printed as '5.0%'. None means "say nothing about the unit"."""
    assert cat.metric_kind("quota") is None
    assert cat.metric_kind("") is None
    assert cat.metric_kind(None) is None


def test_metric_kind_reads_the_pay_engines_own_column_maps():
    """DERIVED, not restated: every scored metric with a rep- or store-grain column resolves, so the
    catalog and the paid score can never disagree about which metrics have a unit."""
    for key in set(kf.REP_DLAR_COLUMNS) | set(kf.STORE_KPI_COLUMNS):
        assert cat.metric_kind(key) in (cat.COUNT, cat.RATE), key


# ── a typed metric key must reach the metric the feed fills ────────────────────────────────────
# MEASURED, production, 2026-12-17 16:42:35Z: the owner declared the eighth KPI on the KPI
# Definitions screen as `trade_in`, label "Trade Ins", target 10. The pay engine's feed map spells it
# `tradein`, so the declaration matched no column, every rep resolved `no_data`, and the category
# existed while nothing could ever fill it. `score()` leaves no_data OUT of the denominator, so no
# payout moved — the defect was silent, which is the whole problem with it.
#
# THE CLASS: a vocabulary a person types must reach the vocabulary the engine declares, or the
# declaration is unsayable (the §69.7 shape — "a ruling the owner cannot spell is a ruling he cannot
# make"). The fold happens where a human types, NOT inside the scorer: a fuzzy match in the pay engine
# would let two declared metrics collide onto one column and pay on the wrong one.
def test_a_near_miss_spelling_reaches_the_metric_the_feed_fills():
    assert kf.canonical_metric_key("trade_in") == "tradein"
    assert kf.canonical_metric_key("Trade In") == "tradein"
    assert kf.canonical_metric_key("Trade-In") == "tradein"
    assert kf.canonical_metric_key("tradein") == "tradein"


def test_a_plural_is_not_guessed_at_and_the_surface_must_say_so_instead():
    """DELIBERATELY NOT FOLDED. `upgrades` is a key LuxeLink has declared and `upgrade` is not, so a
    singular/plural fold would be a rule that can rename one tenant's declaration into another's. The
    protection against a spelling nobody can place is therefore not a cleverer fold — it is that the
    surface SAYS the metric has nothing feeding it (`auto_fed` false) instead of showing a column of
    dashes, which is what made the `trade_in` declaration silent."""
    assert kf.canonical_metric_key("trade-ins") == "trade-ins"
    assert kf.auto_fed("trade-ins") is False
    assert kf.auto_fed("tradein") is True


def test_the_house_seven_fold_onto_themselves():
    for key in ("atu", "protect", "boostapp", "byod", "familyplan", "tmr3", "aal"):
        assert kf.canonical_metric_key(key) == key


def test_a_spelling_no_feed_map_knows_is_kept_as_typed():
    """A tenant's own metric is THEIR word. Folding it onto something would rename a declaration."""
    assert kf.canonical_metric_key("vz_perks_rate") == "vz_perks_rate"
    assert kf.canonical_metric_key("  my_own_metric ") == "my_own_metric"


def test_canonicalising_never_collapses_two_declared_metrics_onto_one():
    """The safety property. If two feed keys ever normalised alike, a typed spelling would silently
    pick one of them — so the fold is only ever applied to keys whose normal form is unique."""
    import collections
    norms = collections.Counter(kf._metric_key_norm(k) for k in kf.FEED_METRIC_KEYS)
    assert [k for k, n in norms.items() if n > 1] == []


def test_canonical_metric_key_never_raises():
    assert kf.canonical_metric_key(None) == ""
    assert kf.canonical_metric_key("") == ""
    assert kf.canonical_metric_key(123) == "123"


# ── a KPI can be POINTED AT a column of the pulled report ───────────────────────────────────────
# OWNER DIRECTIVE 2026-12-17: *"if the system pull the trade in report then it shoudl ask teh user to
# map the new kpi added to data being pulled for the kpi so it is easy and we dont land in to the
# manual issue"*.
#
# THE DEFECT IT ANSWERS. Which column fills a KPI was a map in CODE (`kpi_failing.REP_DLAR_COLUMNS` /
# `STORE_KPI_COLUMNS`), so a tenant could declare a metric and had no way to say what fills it. The
# KPI Definitions screen normalises a typed name to snake_case, so "Trade In" became `trade_in` and
# the house map's `tradein` never matched — measured on the house org at 16:42:35Z on the day of the
# directive. Spelling is now irrelevant: the tenant names the COLUMN, in config, never in code.
#
# RULE TWO holds. The house maps remain the default for every org; a declaration is a per-org CONFIG
# ROW (`carrier_kpi_metric.feed_column`, migration 1171), not a branch in code.
def test_with_nothing_declared_the_maps_are_the_house_maps():
    """Byte-identical for every tenant that declares nothing — which is every tenant today."""
    eff = cat.effective_column_maps(None)
    assert eff["rep"] == kf.REP_DLAR_COLUMNS
    assert eff["store"] == kf.STORE_KPI_COLUMNS
    assert eff["ignored"] == ()


def test_a_declared_rep_column_fills_a_metric_the_house_map_never_heard_of():
    """The reported case: `trade_in`, declared by hand, pointed at the advocate report's own column."""
    eff = cat.effective_column_maps({"trade_in": "trade_ins"})
    assert eff["rep"]["trade_in"] == ("trade_ins",)
    assert eff["ignored"] == ()
    # and it does not disturb the metric the house map already fills
    assert eff["rep"]["tradein"] == kf.REP_DLAR_COLUMNS["tradein"]


def test_a_declared_store_column_lands_on_the_store_map():
    eff = cat.effective_column_maps({"store_trade_ins": "total_trade_ins"})
    assert eff["store"]["store_trade_ins"] == "total_trade_ins"
    assert "store_trade_ins" not in eff["rep"]


def test_a_declaration_overrides_the_house_column_for_that_metric_only():
    eff = cat.effective_column_maps({"protect": "device_insurance_total"})
    assert eff["rep"]["protect"] == ("device_insurance_total",)
    assert eff["rep"]["atu"] == kf.REP_DLAR_COLUMNS["atu"]


def test_a_column_the_report_does_not_carry_is_IGNORED_AND_NAMED_never_obeyed():
    """MISSING BEATS WRONG. A column nobody publishes cannot fill anything, and silently accepting it
    would leave a KPI that reads `no_data` forever while the screen showed a mapping. It is reported
    so the surface can say which declaration it could not use."""
    eff = cat.effective_column_maps({"trade_in": "not_a_column"})
    assert "trade_in" not in eff["rep"]
    assert eff["ignored"] == (("trade_in", "not_a_column"),)


def test_an_identity_column_is_not_a_figure_and_cannot_be_mapped():
    """`rep_name` says WHICH person, not how many of anything. Mapping a KPI to it would score a name."""
    eff = cat.effective_column_maps({"trade_in": "rep_name"})
    assert eff["ignored"] == (("trade_in", "rep_name"),)


def test_the_mappable_columns_offered_are_the_catalog_itself():
    """A picker can never offer a column the read does not return — the §COMMCALC-60 property."""
    opts = cat.mappable_columns()
    keys = {o["key"] for o in opts}
    assert "trade_ins" in keys and "total_trade_ins" in keys
    assert "rep_name" not in keys and "address" not in keys
    assert {o["grain"] for o in opts} == {cat.GRAIN_REP, cat.GRAIN_STORE}
    assert all(o["label"] and o["kind"] in (cat.COUNT, cat.RATE) for o in opts)


def test_a_mapped_metric_is_auto_fed_and_carries_the_columns_unit():
    eff = cat.effective_column_maps({"trade_in": "trade_ins"})
    assert cat.metric_kind("trade_in", maps=eff) == cat.COUNT
    assert cat.metric_kind("trade_in") is None          # ...and without the declaration, nothing


def test_effective_column_maps_never_raises():
    for bad in ("", 0, [], {"": "trade_ins"}, {"k": None}, {"k": 7}):
        eff = cat.effective_column_maps(bad)
        assert eff["rep"] and eff["store"]
