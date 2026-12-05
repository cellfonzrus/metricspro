"""WHO IS ASSESSED ON REP KPIs — the pure rules (index §COMMCALC-100).

Owner ruling 2026-12-05: *"Non selling manager is not assessed on kpi"*. These tests pin the three
things that decide whether that ruling is honoured or quietly inverted: what counts as a
DECLARATION, how a roster spelling reaches a pay-row spelling, and what happens to a declaration
that reaches nobody.

The live shapes are measured, not invented (house org, 2026-12-03/05):
  · the roster row for the DM spells him `Ismail` while his pay rows say `Ismail Khan`, and
    `commcalc.name_map` bridges `KHAN, ISMAIL → Ismail Khan`;
  · 46 of 60 roster rows carry no POS login at all, so an unbridgeable declaration is the NORMAL
    case here and must be reported rather than silently doing nothing;
  · the only other manager on the roster, `Rana`, is the month's biggest SELLER — so a rule that
    leaked from one person to another would move a real tier's worth of coaching.
"""

from app.modules.commcalc import kpi_assessment as kas


# ── WHAT IS A DECLARATION ────────────────────────────────────────────────────────────────────────

def test_only_an_explicit_false_declares_an_exemption():
    assert kas.declares_exempt({"name": "A", "kpi_assessed": False}) is True
    assert kas.declares_exempt({"name": "A", "kpi_assessed": True}) is False


def test_silence_is_assessed_in_all_its_shapes():
    # No column at all (the tenant has not applied migration 1146), the column holding NULL, and a
    # row that is not a row. Each must read as ASSESSED — the answer that changes nothing.
    assert kas.declares_exempt({"name": "A"}) is False
    assert kas.declares_exempt({"name": "A", "kpi_assessed": None}) is False
    assert kas.declares_exempt(None) is False
    assert kas.declares_exempt("not a row") is False


def test_postgrest_string_booleans_are_read():
    for v in ("false", "FALSE", " f ", "0", "no", "off"):
        assert kas.declares_exempt({"name": "A", "kpi_assessed": v}) is True, v
    for v in ("true", "t", "1", "yes", ""):
        assert kas.declares_exempt({"name": "A", "kpi_assessed": v}) is False, v


def test_assessed_default_is_true():
    assert kas.ASSESSED_DEFAULT is True


def test_a_declaration_with_no_name_declares_nobody():
    assert kas.declared_not_assessed([{"kpi_assessed": False}]) == ()


def test_roster_name_prefers_the_person_fields_in_order():
    assert kas.roster_name({"name": "Ismail"}) == "ISMAIL"
    assert kas.roster_name({"name": "", "epay_salesperson": "KHAN, ISMAIL"}) == "KHAN, ISMAIL"
    assert kas.roster_name({}) == ""


def test_declared_names_are_deduped_and_sorted():
    assert kas.declared_not_assessed([
        {"name": "Ismail", "kpi_assessed": False},
        {"name": "ismail", "kpi_assessed": False},
        {"name": "Rana", "kpi_assessed": True},
    ]) == ("ISMAIL",)


# ── NOTHING DECLARED EXEMPTS NOBODY ──────────────────────────────────────────────────────────────

def test_an_empty_roster_exempts_nobody():
    res = kas.resolve([], ["Ismail Khan", "Rana Akhtar"])
    assert res["exempt"] == frozenset()
    assert res["declared"] == ()
    assert res["unmatched"] == ()


def test_a_roster_without_the_column_exempts_nobody():
    res = kas.resolve([{"name": "Ismail"}, {"name": "Rana"}], ["Ismail Khan"])
    assert res["exempt"] == frozenset()


def test_everybody_is_assessed_when_the_exempt_set_is_empty():
    assert kas.is_assessed("Anyone", frozenset()) is True
    assert kas.is_assessed("Anyone", None) is True


# ── REACHING THE PERSON ──────────────────────────────────────────────────────────────────────────

def test_the_same_spelling_needs_no_link():
    res = kas.resolve([{"name": "Ismail Khan", "kpi_assessed": False}], ["Ismail Khan"])
    assert res["exempt"] == frozenset({"ISMAIL KHAN"})
    assert res["unmatched"] == ()


def test_case_and_padding_do_not_matter_for_the_same_name():
    res = kas.resolve([{"name": "  ismail khan  ", "kpi_assessed": False}], ["ISMAIL KHAN"])
    assert res["exempt"] == frozenset({"ISMAIL KHAN"})
    assert res["unmatched"] == ()


def test_a_declared_link_bridges_the_roster_to_the_pay_row():
    # THE LIVE CASE. The roster says `Ismail`; the pay rows say `Ismail Khan`; the declared link
    # between them is what makes the owner's flag reach the person he flagged.
    res = kas.resolve([{"name": "Ismail", "kpi_assessed": False}],
                      ["Ismail Khan", "Rana Akhtar"],
                      links={"ISMAIL": "Ismail Khan"})
    assert res["exempt"] == frozenset({"ISMAIL KHAN"})
    assert res["unmatched"] == ()


def test_a_chain_of_links_is_walked_not_hopped_once():
    # §CORE-33.5b: real alias rows disagree about which spelling is canonical, so one hop lands on
    # two answers for one person. A chain joins them whichever way the declarations point.
    res = kas.resolve([{"name": "Ismail", "kpi_assessed": False}],
                      ["KHAN, ISMAIL"],
                      links={"ISMAIL": "Ismail Khan", "KHAN, ISMAIL": "Ismail Khan"})
    assert res["exempt"] == frozenset({"KHAN, ISMAIL"})


def test_an_exemption_never_leaks_to_another_person():
    # The guarantee that makes this safe: the identity home GROUPS what a human declared and never
    # splits or merges on spelling alone. Rana must keep his scorecard whatever Ismail's says.
    res = kas.resolve([{"name": "Ismail", "kpi_assessed": False}],
                      ["Ismail Khan", "Rana Akhtar", "Ismail Ahmed"],
                      links={"ISMAIL": "Ismail Khan"})
    assert res["exempt"] == frozenset({"ISMAIL KHAN"})
    assert kas.is_assessed("Rana Akhtar", res["exempt"]) is True
    assert kas.is_assessed("Ismail Ahmed", res["exempt"]) is True


def test_containment_is_not_a_match_without_a_link():
    # `Ismail` is CONTAINED in `Ismail Khan`, and `loosely_same_person` would say yes. This module
    # deliberately does not: a fuzzy match here hides the wrong employee from their own coaching.
    res = kas.resolve([{"name": "Ismail", "kpi_assessed": False}], ["Ismail Khan"])
    assert res["exempt"] == frozenset()
    assert res["unmatched"] == ("ISMAIL",)


def test_word_order_alone_is_not_a_match():
    res = kas.resolve([{"name": "Khan Ismail", "kpi_assessed": False}], ["Ismail Khan"])
    assert res["exempt"] == frozenset()


# ── A DECLARATION THAT REACHED NOBODY IS REPORTED ────────────────────────────────────────────────

def test_an_unreachable_declaration_is_reported_not_dropped():
    res = kas.resolve([{"name": "Ennio Rodas", "kpi_assessed": False}], ["Ismail Khan"])
    assert res["declared"] == ("ENNIO RODAS",)
    assert res["unmatched"] == ("ENNIO RODAS",)
    assert res["exempt"] == frozenset()


def test_a_matched_declaration_is_not_reported_as_unmatched():
    res = kas.resolve([{"name": "Ismail Khan", "kpi_assessed": False},
                       {"name": "Ennio Rodas", "kpi_assessed": False}],
                      ["Ismail Khan"])
    assert res["unmatched"] == ("ENNIO RODAS",)


# ── WHAT A SURFACE DOES WITH IT ──────────────────────────────────────────────────────────────────

def test_split_returns_both_halves_in_order():
    rows = [{"rep": "A"}, {"rep": "Ismail Khan"}, {"rep": "B"}]
    assessed, excused = kas.split(rows, frozenset({"ISMAIL KHAN"}))
    assert [r["rep"] for r in assessed] == ["A", "B"]
    assert [r["rep"] for r in excused] == ["Ismail Khan"]


def test_split_takes_a_name_reader_for_rows_shaped_otherwise():
    rows = ["A", "Ismail Khan"]
    assessed, excused = kas.split(rows, frozenset({"ISMAIL KHAN"}), name_of=lambda n: n)
    assert (assessed, excused) == (["A"], ["Ismail Khan"])


def test_split_with_nothing_exempt_keeps_every_row():
    rows = [{"rep": "A"}, {"rep": "B"}]
    assessed, excused = kas.split(rows, frozenset())
    assert len(assessed) == 2 and excused == []


def test_payload_names_who_was_left_out():
    res = kas.resolve([{"name": "Ismail Khan", "kpi_assessed": False},
                       {"name": "Ennio Rodas", "kpi_assessed": False}],
                      ["Ismail Khan"])
    _, excused = kas.split([{"rep": "Ismail Khan"}], res["exempt"])
    p = kas.payload(res, excused)
    assert p["not_assessed"] == ["Ismail Khan"]
    assert p["not_assessed_count"] == 1
    assert p["declared_unmatched"] == ["ENNIO RODAS"]
    assert p["unavailable"] is False
    assert p["basis"] == "storeops.employees.kpi_assessed"


def test_payload_tells_a_failed_read_apart_from_an_empty_declaration():
    # "I could not look" and "nobody is exempt" are different facts. A report that conflates them
    # tells the owner his declaration is being honoured when nothing was read at all.
    empty = kas.payload(kas.resolve([], ["A"]), [])
    assert empty["unavailable"] is False
    failed = kas.payload({"exempt": frozenset(), "declared": (), "unmatched": (), "unavailable": True}, [])
    assert failed["unavailable"] is True


def test_payload_dedupes_names():
    p = kas.payload({"unmatched": ()}, [{"rep": "A"}, {"rep": "A"}])
    assert p["not_assessed"] == ["A"]


# ── PURITY ───────────────────────────────────────────────────────────────────────────────────────

def test_resolve_mutates_nothing_and_never_raises():
    roster = [{"name": "Ismail", "kpi_assessed": False}]
    names = ["Ismail Khan"]
    links = {"ISMAIL": "Ismail Khan"}
    before = (repr(roster), repr(names), repr(links))
    kas.resolve(roster, names, links)
    assert (repr(roster), repr(names), repr(links)) == before
    # Rubbish in, an answer out — this runs inside six read endpoints.
    for bad in (None, "x", 7, [None], [{"name": None, "kpi_assessed": False}]):
        kas.resolve(bad, bad, bad if isinstance(bad, dict) else None)


def test_the_module_reads_no_database_and_imports_no_router():
    import inspect
    src = inspect.getsource(kas)
    for forbidden in ("supabase", "sb(", ".table(", "import router", "requests"):
        assert forbidden not in src, forbidden
