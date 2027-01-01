"""Unit tests for the merge-watch lock (index §CORE-114).

Switching a trigger off is exactly the kind of saving that quietly takes a control with it, so these
tests are about the two ways this one could rot: the trigger being removed, and the trigger naming
the wrong paths — which is how `database/migrations/` came to be unwatched in the first place.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

import harness_ci_merge_watch as H  # noqa: E402


PUSH = (
    "on:\n"
    "  pull_request:\n"
    "  push:\n"
    "    branches: [main]\n"
    "    paths:\n"
    '      - "backend/app/**"\n'
    '      - "docs/SYSTEM_DATA_FLOW_INDEX.md"\n'
    '      - "database/migrations/**"\n'
    "  workflow_dispatch:\n"
)


def test_a_push_block_is_found_and_its_paths_read():
    block = H.push_block("\n" + PUSH)
    assert block is not None
    assert H.declared_paths(block) == [
        "backend/app/**", "docs/SYSTEM_DATA_FLOW_INDEX.md", "database/migrations/**"]


def test_no_push_trigger_is_detected():
    assert H.push_block("\non:\n  pull_request:\n  workflow_dispatch:\n") is None


def test_a_glob_covers_what_is_under_it():
    assert H.covers("database/migrations/**", "database/migrations/")
    assert H.covers("backend/app/**", "backend/app/core/x.py")


def test_a_glob_does_not_cover_an_unrelated_subject():
    assert not H.covers("backend/app/**", "database/migrations/")
    assert not H.covers("docs/SYSTEM_DATA_FLOW_INDEX.md", "database/migrations/")


def test_an_exact_path_covers_only_itself():
    assert H.covers("docs/SYSTEM_DATA_FLOW_INDEX.md", "docs/SYSTEM_DATA_FLOW_INDEX.md")
    assert not H.covers("docs/SYSTEM_DATA_FLOW_INDEX.md", "docs/OTHER.md")


def test_the_migrations_gap_this_lock_was_written_for():
    """The real shape of the defect: the index named, the migrations folder not."""
    without = ["backend/app/**", "docs/SYSTEM_DATA_FLOW_INDEX.md"]
    assert any(H.covers(p, "docs/SYSTEM_DATA_FLOW_INDEX.md") for p in without)
    assert not any(H.covers(p, "database/migrations/") for p in without)


def test_the_real_workflow_passes_every_rule():
    assert H.main() == 0
