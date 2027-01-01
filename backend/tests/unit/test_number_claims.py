"""§CORE-119 — a reserved number, written so two branches cannot silently claim one.

Red before the code: every one of these failed when `number_claims` did not exist, and the two
marked REGRESSION reproduce the real collisions (§CORE-116's own §CORE-115→116 renumber, and the
2026-09-28 tree that carried two 1030 migrations).
"""
import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import number_claims as nc  # noqa: E402


@pytest.fixture()
def claim_dir(tmp_path, monkeypatch):
    d = tmp_path / "index_claims"
    d.mkdir()
    monkeypatch.setattr(nc, "CLAIM_DIR", str(d))
    return d


TODAY = datetime.date(2027, 1, 1)


def test_no_claims_reads_as_nothing_reserved(claim_dir):
    assert nc.claims() == []
    assert nc.claimed_numbers("CORE") == set()
    assert nc.claimed_migrations() == set()


def test_a_missing_folder_is_not_an_error(monkeypatch, tmp_path):
    monkeypatch.setattr(nc, "CLAIM_DIR", str(tmp_path / "nope"))
    assert nc.claims() == []


def test_writing_a_claim_makes_the_number_taken(claim_dir):
    nc.write("section", "CORE-119", "claude/x", "a title", today=TODAY)
    assert nc.claimed_numbers("CORE") == {119}
    assert nc.claimed_numbers("POS") == set()


def test_a_claim_carries_what_makes_it_traceable(claim_dir):
    nc.write("section", "CORE-119", "claude/x", "a title", pr="1020", today=TODAY)
    (subject, fields, fn) = nc.claims("section")[0]
    assert subject == "CORE-119"
    assert fields["branch"] == "claude/x"
    assert fields["pr"] == "1020"
    assert fields["claimed"] == "2027-01-01"
    assert fn == "section-CORE-119.md"


def test_migration_claims_are_their_own_kind(claim_dir):
    nc.write("migration", "1181", "claude/x", "a schema change", today=TODAY)
    nc.write("section", "CORE-119", "claude/x", "a section", today=TODAY)
    assert nc.claimed_migrations() == {1181}
    assert nc.claimed_numbers("CORE") == {119}
    assert [s for s, _f, _n in nc.claims("migration")] == ["1181"]


# ── REGRESSION: the collisions this exists to end ────────────────────────────────────────────────
def test_regression_two_branches_claiming_one_section_write_DIFFERENT_files(claim_dir):
    """The defect: two byte-identical register lines merge into ONE and nobody sees a conflict.

    A claim's content differs per branch, so the same path holds different bytes on each branch and
    git must stop and ask. That difference IS the mechanism.
    """
    nc.write("section", "CORE-119", "claude/first", "the first change", today=TODAY)
    first = (claim_dir / "section-CORE-119.md").read_text()
    nc.write("section", "CORE-119", "claude/second", "the second change", today=TODAY)
    second = (claim_dir / "section-CORE-119.md").read_text()
    assert first != second, "two branches must not produce the same bytes, or git merges them away"
    assert "claude/first" in first and "claude/second" in second


def test_regression_a_claimed_migration_number_is_taken_before_either_lands(claim_dir):
    """2026-09-28: two 1030_*.sql reached main because the lock cannot fire until BOTH are there."""
    nc.write("migration", "1030", "claude/first", "auto calc on landing", today=TODAY)
    assert 1030 in nc.claimed_migrations()


# ── staleness: a claim nobody clears blocks a number for ever ─────────────────────────────────────
def test_a_claim_whose_subject_has_LANDED_is_stale(claim_dir):
    nc.write("section", "CORE-119", "claude/x", "t", today=TODAY)
    probs = nc.stale("section", landed={"CORE-119"}, today=TODAY)
    assert len(probs) == 1 and "LANDED" in probs[0][1]


def test_a_claim_is_not_stale_while_its_subject_is_absent(claim_dir):
    nc.write("section", "CORE-119", "claude/x", "t", today=TODAY)
    assert nc.stale("section", landed={"CORE-118"}, today=TODAY) == []


def test_a_claim_past_the_window_is_reported_as_abandoned(claim_dir):
    nc.write("section", "CORE-119", "claude/x", "t",
             today=TODAY - datetime.timedelta(days=nc.STALE_DAYS + 1))
    probs = nc.stale("section", landed=set(), today=TODAY)
    assert len(probs) == 1 and "abandoned" in probs[0][1]


def test_a_claim_exactly_at_the_window_is_still_honoured(claim_dir):
    nc.write("section", "CORE-119", "claude/x", "t",
             today=TODAY - datetime.timedelta(days=nc.STALE_DAYS))
    assert nc.stale("section", landed=set(), today=TODAY) == []


def test_a_claim_that_names_no_branch_is_refused(claim_dir):
    (claim_dir / "section-CORE-119.md").write_text("subject: CORE-119\nclaimed: 2027-01-01\n")
    probs = nc.stale("section", landed=set(), today=TODAY)
    assert len(probs) == 1 and "branch:" in probs[0][1]


def test_an_unreadable_date_is_reported(claim_dir):
    (claim_dir / "section-CORE-119.md").write_text("branch: claude/x\nclaimed: soon\n")
    probs = nc.stale("section", landed=set(), today=TODAY)
    assert len(probs) == 1 and "unreadable" in probs[0][1]


def test_a_file_that_is_not_a_claim_is_ignored(claim_dir):
    (claim_dir / "README.md").write_text("notes")
    (claim_dir / "section-CORE-119.md").write_text("branch: b\nclaimed: 2027-01-01\n")
    assert [s for s, _f, _n in nc.claims()] == ["CORE-119"]


def test_age_days_counts_from_the_claim_date(claim_dir):
    nc.write("section", "CORE-119", "claude/x", "t", today=datetime.date(2026, 12, 25))
    (_s, fields, _n) = nc.claims("section")[0]
    assert nc.age_days(fields, today=TODAY) == 7


def test_the_next_migration_skips_both_the_landed_and_the_claimed():
    assert nc._next_migration({1180}, set()) == 1181
    assert nc._next_migration({1180}, {1181}) == 1182
    assert nc._next_migration(set(), set()) == 1


# ── what the review caught before this shipped ────────────────────────────────────────────────────
def test_a_claim_that_cannot_be_read_is_a_finding_not_a_traceback(claim_dir):
    """§CORE-118's own class, found inside §CORE-119: a hand-written file is the expected input."""
    (claim_dir / "section-CORE-119.md").write_bytes(b"branch: \xff\xfe not utf 8\n")
    probs = nc.stale("section", landed=set(), today=TODAY)
    assert len(probs) == 1 and "cannot be read" in probs[0][1]


def test_claims_does_not_raise_on_an_unreadable_file(claim_dir):
    (claim_dir / "section-CORE-119.md").write_bytes(b"\xff\xfe\x00")
    (subject, fields, _fn) = nc.claims("section")[0]
    assert subject == "CORE-119" and "unreadable" in fields


def test_a_body_that_names_a_DIFFERENT_subject_is_refused(claim_dir):
    """The file NAME holds the number; a body naming another documents one and reserves another."""
    (claim_dir / "section-CORE-120.md").write_text(
        "branch: claude/x\nclaimed: 2027-01-01\nsubject: CORE-130\n")
    probs = nc.stale("section", landed=set(), today=TODAY)
    assert len(probs) == 1 and "body says" in probs[0][1]


def test_a_body_that_agrees_with_its_name_passes(claim_dir):
    nc.write("section", "CORE-120", "claude/x", "t", today=TODAY)
    assert nc.stale("section", landed=set(), today=TODAY) == []


def test_a_lettered_migration_still_occupies_its_digits(claim_dir):
    """268 and 268b are different migrations, but a claim for 1030 beside 1030b must be reported."""
    nc.write("migration", "1030", "claude/x", "t", today=TODAY)
    assert nc.stale("migration", landed={"1030b", "1030"}, today=TODAY) != []
