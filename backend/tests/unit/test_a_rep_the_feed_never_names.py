"""§COMMCALC-137 — A REP THE FEED NEVER NAMES IS NOT A REP WHO SOLD NOTHING.

OWNER REPORT 2026-12-20: *"wht cant we see rosa amata accesspry sales in luxelinlk"*.

MEASURED FIRST, read-only, against production. The roster spells her **Rosa Mata** (E302, added
2026-12-07, home store Lefferts) and BOTH sales feeds carry zero rows under any spelling containing
"rosa" or "mata", in every month — her POS salesperson identity does not exist, so every sale she
rang went out under a colleague's login. Nine more LuxeLink people DO sell, under a POS spelling no
roster name folds to ("Cartos Vega" / `Vega, Carlos`, "Zuliecka Lopez" / `Lopez, Zuleicka`,
"Nathalie Mendoza" / `Mendoza, Natalie`, …): **$48,313.16 of December sales, $6,490.09 of it
accessories**, filed under a name the reports cannot select.

THE CLASS, not the instance (owner directive 2026-09-20). A report filtered to one of those people
returns NOTHING, and nothing on the screen distinguishes *"no row names this person"* from
*"this person sold nothing"* — zero is a plausible-looking answer, which is why this hid. §CORE-103
answered exactly this question one day earlier for the rep's OWN screens (`payout_audience
.mine_names`'s `unmatched_self`) and left every administrator-facing report silent: one surface
fixed and its siblings not.

★ AND THE REMEDY SCREEN COULD NOT EXPRESS THE REMEDY ★. `REP_UNMATCHED_HINT` sends the reader to
**Merge duplicate reps**, whose name universe was two HAND-LISTED reads — `storeops.shifts` and
`commcalc.raw_dlar_rep` — and never the sales feed the reports actually key on. Measured live:
LuxeLink's `raw_dlar_rep` holds ZERO names, so the screen offered 64 schedule spellings and NOT ONE
of the nine POS spellings that needed merging. "Which stored vocabularies name a rep" is one fact
with one home now, dereferenced by both the merge screen and this verdict.

These prove the PURE fold. Red before `app/modules/commcalc/rep_name_universe.py` existed.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from app.modules.commcalc import rep_name_universe as RNU  # noqa: E402
from app.modules.core import person_identity as PI          # noqa: E402

# The live December shape, trimmed: the feed's spelling on the left of each pair, the roster's on
# the right. Only the first pair is one person under two spellings a fold can see through.
FEED = ["Antunez, Diana", "Vega, Carlos", "Lopez, Zuleicka", "Islam Khan, Ariful"]
ROSTER = ["Diana Antunez", "Cartos Vega", "Zuliecka Lopez", "Ariful Islam Khan", "Rosa Mata"]


# ── A1: THE DEFECT. A roster person no feed spelling names is NAMED, not scored zero ─────────────
def test_a_roster_person_the_feed_never_names_is_reported():
    unnamed = RNU.unnamed_by_feed(ROSTER, FEED)
    assert "Rosa Mata" in unnamed, "the person the owner asked about must be reported"
    assert "Cartos Vega" in unnamed and "Zuliecka Lopez" in unnamed, "a misspelling is unnamed too"


# ── A2: a fold the platform can already see through is NOT reported ──────────────────────────────
def test_a_spelling_the_fold_already_matches_is_not_reported():
    unnamed = RNU.unnamed_by_feed(ROSTER, FEED)
    assert "Diana Antunez" not in unnamed, "word order alone is not an unmatched rep (§CORE-33.5)"
    assert "Ariful Islam Khan" not in unnamed


# ── A3: the same fold as every other reader, never a second one ──────────────────────────────────
def test_the_grouping_is_person_identitys_own():
    names = FEED + ROSTER
    assert RNU.person_groups(names) == PI.people(names), "no second answer to 'one person?'"


# ── A4: an alias row the owner typed settles a spelling the fold cannot ──────────────────────────
def test_a_declared_alias_settles_what_the_fold_cannot():
    links = {"CARTOS VEGA": "Vega, Carlos"}
    assert "Cartos Vega" not in RNU.unnamed_by_feed(ROSTER, FEED, links=links)
    assert RNU.requested_is_unnamed("Cartos Vega", FEED, links=links) is False


# ── B1: THE ADMIN-SIDE VERDICT, the sibling §CORE-103 left silent ────────────────────────────────
def test_a_requested_rep_no_row_names_is_an_answer_not_an_empty_report():
    assert RNU.requested_is_unnamed("Rosa Mata", FEED) is True
    assert RNU.requested_is_unnamed("Antunez, Diana", FEED) is False


# ── B2: NOTHING SEEN MEANS NOTHING IDENTIFIED — never a verdict of "unmatched" ───────────────────
def test_nothing_seen_is_unmeasurable_and_not_a_verdict():
    assert RNU.requested_is_unnamed("Rosa Mata", []) is False, "no names at all cannot judge a name"
    assert RNU.unnamed_by_feed(ROSTER, []) == ()


# ── B3: no rep requested is no question asked ────────────────────────────────────────────────────
def test_no_rep_requested_is_no_question_asked():
    assert RNU.requested_is_unnamed("", FEED) is False
    assert RNU.requested_is_unnamed(None, FEED) is False


# ── C1: WHICH VOCABULARIES NAME A REP is declared once, and the sales feed is in it ──────────────
def test_the_sales_feed_is_one_of_the_declared_rep_vocabularies():
    pairs = {(s.table, s.column) for s in RNU.REP_NAME_SOURCES}
    from app.modules.commcalc import data_lineage_registry as DLR
    assert (DLR.LIVE_SALES_FEED, "salesperson") in pairs, "the live sales feed names reps"
    assert (DLR.MONTHLY_SALES, "salesperson") in pairs, "so does the monthly archive"
    assert ("shifts", "employee_name") in pairs, "and the schedule, which the screen already read"
    assert (DLR.DLAR_REP, "rep_name") in pairs, "and the advocate report, which it also read"


# ── C2: the table names are DEREFERENCED from the lineage registry, never spelled here ───────────
def test_no_source_spells_a_lineage_table_as_a_literal():
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "..", "..", "app", "modules", "commcalc",
                            "rep_name_universe.py")).read()
    for lit in ("daily_sales_feed", "raw_sales", "raw_dlar_rep"):
        assert f'"{lit}"' not in src, f"{lit} must come from data_lineage_registry, not a literal"


# ── C3: ONE WORDING for the administrator's side, as §CORE-103 has one for the rep's ─────────────
def test_one_wording_states_the_fact_and_does_not_assert_the_cause():
    note = RNU.unmatched_note("Rosa Mata")
    assert "Rosa Mata" in note
    assert "Merge duplicate reps" in note, "it points at the screen that fixes it"
    assert "sold nothing" not in note.lower(), "it must not assert a cause it cannot know"


# ── C4: PURITY — the fold reads no database ──────────────────────────────────────────────────────
def test_the_module_reads_no_database():
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "..", "..", "app", "modules", "commcalc",
                            "rep_name_universe.py")).read()
    for forbidden in (".table(", ".execute(", "sb()", "supabase"):
        assert forbidden not in src, f"{forbidden} belongs to the caller, not this fold"


# ── D1: ★ THE DEFECT ★ — a roster pick finds the till's own spelling of the same person ──────────
# Live, December 2026: NOT ONE of LuxeLink's 49 active roster names equals a feed spelling, and only
# 9 of the house org's 54 do. Letter-for-letter equality — what every rep filter did — is the line
# marked DEFECT below, and it finds nobody.
def test_a_rep_pick_resolves_to_the_tills_own_spelling():
    assert [n for n in FEED if n == "Diana Antunez"] == [], "DEFECT: equality finds nobody"
    assert RNU.spellings_of("Diana Antunez", FEED) == ("Antunez, Diana",)
    assert RNU.spellings_of("Ariful Islam Khan", FEED) == ("Islam Khan, Ariful",)


# ── D2: the rows follow the pick, and an unfiltered report cannot shift ──────────────────────────
def test_rows_follow_the_pick_and_an_unfiltered_report_is_untouched():
    rows = [{"salesperson": "Antunez, Diana", "ext_price": 10.0},
            {"salesperson": "Vega, Carlos", "ext_price": 20.0},
            {"salesperson": "Antunez, Diana", "ext_price": 5.0}]
    assert RNU.rows_for(rows, "") is rows, "no pick, same list object"
    got = RNU.rows_for(rows, "Diana Antunez")
    assert [r["ext_price"] for r in got] == [10.0, 5.0]


# ── D3: a pick no row names EMPTIES the report and SAYS SO — it never widens ─────────────────────
def test_a_pick_no_row_names_empties_and_reports():
    rows = [{"salesperson": "Antunez, Diana"}, {"salesperson": "Vega, Carlos"}]
    assert RNU.rows_for(rows, "Rosa Mata") == [], "a bound is not a filter: never widen"
    note = RNU.scope_note("Rosa Mata", RNU.names_in(rows))
    assert note["rep_unmatched"] is True and note["matched_as"] == []
    assert "Rosa Mata" in (note["note"] or "")


# ── D4: the published shape names the spellings a figure was actually read under ─────────────────
def test_the_published_shape_names_what_the_pick_matched():
    note = RNU.scope_note("Diana Antunez", FEED)
    assert note == {"rep": "Diana Antunez", "matched_as": ["Antunez, Diana"],
                    "rep_unmatched": False, "note": None}


# ── D5: ONE TENANT'S SPELLING NEVER RESOLVES ANOTHER TENANT'S PICK ───────────────────────────────
# The resolution is over the names the CALLER'S OWN rows carried, so a vocabulary this reader may not
# see cannot name their rep (owner directive 2026-10-30; the bound is applied before this).
def test_a_pick_is_resolved_only_against_the_names_its_own_rows_carried():
    other_tenant = ["Antunez, Diana"]
    mine = [{"salesperson": "Mata, Rosa"}]
    assert RNU.spellings_of("Diana Antunez", RNU.names_in(mine)) == ()
    assert RNU.rows_for(mine, "Diana Antunez", seen_names=other_tenant) == [], \
        "another tenant's spelling must not pull this tenant's rows"


# ── D6: a person named on a SCHEDULE has not thereby sold anything ───────────────────────────────
def test_a_sales_figure_asks_only_the_sales_vocabularies():
    tables = {s.table for s in RNU.SALES_NAME_SOURCES}
    assert "shifts" not in tables and "daily_closing" not in tables
    assert len(RNU.SALES_NAME_SOURCES) == 2


# ── D7: the fold still refuses what it has always refused — a dropped middle initial ─────────────
def test_the_fold_refuses_what_person_identity_refuses():
    assert RNU.spellings_of("Caba, David", ["Caba, David, A"]) == (), \
        "merging those is a judgement a human makes (§CORE-33.5)"
