"""A COUNT OF ROWS IS NOT A COUNT OF PEOPLE — the Weekly Performance Review's rep counts.

Owner, 2026-11-30, on the November pack for Cellfonz R Us: *"we dont have 84 reps , why it shows 84
reps"*. Reproduced against production the same day: the Daily Action Plan the review quotes returns
one row per rep PER STORE, and 84 of those rows named **40 people** — Syed Ahmed appeared 7 times,
Harsh Chauhan 5, Amir Khan 5. `len(rows)` was then printed as "reps ranked", and the same mistake
was in the commission item beside it.

THE CLASS, stated so it cannot come back in a third item: a figure labelled with a UNIT of people
must be counted in people. Rows stay rows, and the pack says how many of each.

WHO IS ONE PERSON is not decided here: `core/person_identity.people` is the one home, and the fold
hands each row its person key, exactly as the store resolver hands it its store key.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.modules.commcalc import weekly_review as wr                        # noqa: E402
from app.modules.core import person_identity as pi                          # noqa: E402

_WEEK = {"date_from": "2026-11-23", "date_to": "2026-11-29", "week_ending": "2026-11-29",
         "label": "23–29 November 2026"}


def _scope(codes):
    return {"kind": "company", "key": "company", "label": "Company",
            "store_codes": list(codes), "note": ""}


def _stamped(rows):
    """What the router hands the fold: every rep row carrying its person key."""
    groups = pi.people([r.get("rep") for r in rows])
    for r in rows:
        r[wr.PERSON_KEY_FIELD] = groups.get(str(r.get("rep") or "").strip().upper(), "")
    return rows


# ── the one home: who is one person ───────────────────────────────────────────────────────────────
def test_one_person_spelled_two_ways_is_one_person():
    """The live shape, from the November pack: the feed spells a rep both ways."""
    g = pi.people(["Abdullah Mohammed", "MOHAMMED, ABDULLAH", "Akber Awais", "Awais, Akber"])
    assert g["ABDULLAH MOHAMMED"] == g["MOHAMMED, ABDULLAH"]
    assert g["AKBER AWAIS"] == g["AWAIS, AKBER"]
    assert len(set(g.values())) == 2, "four spellings, two people"


def test_two_people_a_human_never_linked_stay_two():
    g = pi.people(["Amir Khan", "Ismail Khan"])
    assert len(set(g.values())) == 2


def test_a_declared_link_still_joins_two_people_the_fold_would_not():
    """A human's own alias row is the stronger claim and keeps working: "Rana" IS Rana Akhtar when
    somebody said so, and nothing but a declaration can say it."""
    g = pi.people(["Rana", "Rana Akhtar"], links={"RANA": "Rana Akhtar"})
    assert g["RANA"] == g["RANA AKHTAR"]
    assert len(set(pi.people(["Rana", "Rana Akhtar"]).values())) == 2, \
        "without the declaration they are two — a nickname is not a fold"


def test_a_blank_spelling_is_nobody():
    g = pi.people(["", None, "   ", "Amir Khan"])
    assert len(set(g.values())) == 1


# ── the review's own counts ────────────────────────────────────────────────────────────────────────
def test_reps_ranked_counts_people_and_rows_are_reported_as_rows():
    rows = _stamped([
        {"rep": "Syed Ahmed", "store_code": "B-1", "behind": True, "verdict": "x"},
        {"rep": "Syed Ahmed", "store_code": "B-2", "behind": True, "verdict": "x"},
        {"rep": "AHMED, SYED", "store_code": "B-3", "behind": False, "verdict": "keeping up"},
        {"rep": "Amir Khan", "store_code": "B-1", "behind": False, "verdict": "keeping up"},
    ])
    item = wr.review(_scope(["B-1", "B-2", "B-3"]), facts={"rep_watch": rows}, week=_WEEK,
                     period="November 2026")
    rw = next(i for i in item["items"] if i["key"] == "rep_watch")
    assert rw["detail"]["reps_ranked"] == 2, "four rows, two people"
    assert rw["detail"]["rep_store_rows"] == 4, "the rows are still reported, as rows"
    assert rw["figure"] == 1, "one person is behind, at two of their stores"
    assert rw["detail"]["reps_behind"] == 1


def test_a_person_behind_at_one_store_of_several_is_behind_once():
    rows = _stamped([
        {"rep": "Harsh Chauhan", "store_code": "B-1", "behind": False, "verdict": "keeping up"},
        {"rep": "Chauhan, Harsh", "store_code": "B-2", "behind": True, "verdict": "short on boxes"},
    ])
    rw = next(i for i in wr.review(_scope(["B-1", "B-2"]), facts={"rep_watch": rows}, week=_WEEK,
                                   period="November 2026")["items"] if i["key"] == "rep_watch")
    assert rw["figure"] == 1 and rw["detail"]["reps_ranked"] == 1
    assert len(rw["rows"]) == 1, "the table shows the store they are behind at"


def test_commission_counts_people_too_and_still_totals_every_row():
    rows = _stamped([
        {"rep": "Syed Ahmed", "store_code": "B-1", "total_payout": 100.0, "units": 3},
        {"rep": "AHMED, SYED", "store_code": "B-2", "total_payout": 50.0, "units": 1},
        {"rep": "Amir Khan", "store_code": "B-1", "total_payout": 25.0, "units": 1},
    ])
    c = next(i for i in wr.review(_scope(["B-1", "B-2"]), facts={"commission": rows}, week=_WEEK,
                                  period="November 2026")["items"] if i["key"] == "commission")
    assert c["detail"]["reps"] == 2, "three rows, two people"
    assert c["detail"]["rep_store_rows"] == 3
    assert c["figure"] == 175.0, "every row is still paid — only the COUNT changes"


def test_an_unstamped_row_is_counted_by_its_own_spelling_never_merged_into_one_person():
    """DEGRADES OPEN, not closed: if the stamp is missing the count falls back to the spelling, so a
    pack whose identity pass failed over-counts rather than reporting two people as one."""
    rows = [{"rep": "Syed Ahmed", "store_code": "B-1", "behind": True, "verdict": "x"},
            {"rep": "AHMED, SYED", "store_code": "B-2", "behind": True, "verdict": "x"}]
    rw = next(i for i in wr.review(_scope(["B-1", "B-2"]), facts={"rep_watch": rows}, week=_WEEK,
                                   period="November 2026")["items"] if i["key"] == "rep_watch")
    assert rw["detail"]["reps_ranked"] == 2


def test_the_words_say_people_not_rows():
    rows = _stamped([
        {"rep": "Syed Ahmed", "store_code": "B-1", "behind": True, "verdict": "x"},
        {"rep": "AHMED, SYED", "store_code": "B-2", "behind": True, "verdict": "x"},
    ])
    rw = next(i for i in wr.review(_scope(["B-1", "B-2"]), facts={"rep_watch": rows}, week=_WEEK,
                                   period="November 2026")["items"] if i["key"] == "rep_watch")
    assert "1 of 1" in " ".join(rw["narrative"]) or "1" in " ".join(rw["narrative"])
    assert "2 rep" not in " ".join(rw["narrative"]), "a row count must not be read out as people"
