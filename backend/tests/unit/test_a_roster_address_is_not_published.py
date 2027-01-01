"""§CORE-73.7 — a roster email address must never reach the published tree.

The lock itself (`harness_owner_name_not_in_declarations.py`) runs its sweep at import time and
exits, so these tests lift just its predicate out of the source with the shared `function_source`
home (§CORE-116) and exercise the SHAPES it judges by. That is deliberate: the rule is a shape and
never a list of addresses, because a list would publish exactly what it protects.
"""
import os
import re

import pytest

from app.core.source_segment import function_source

HARNESS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "harness_owner_name_not_in_declarations.py")


@pytest.fixture(scope="module")
def roster_addresses():
    """The lock's own predicate, executed with only the constants it declares above itself."""
    src = open(HARNESS, encoding="utf-8").read()
    start = src.index("CONSUMER_MAIL = {")
    head = src[start:src.index("#: Files where a person-shaped address is NOT", start)]
    ns = {"re": re}
    exec(head, ns)                                   # noqa: S102 - the lock's own declarations
    exec(function_source(src, "roster_addresses"), ns)  # noqa: S102
    return ns["roster_addresses"]


@pytest.mark.parametrize("text,expected", [
    # ── caught: a person-shaped local part at a domain that is somebody's real mail
    ("write to first.last@a-real-company.co.uk", ["first.last@a-real-company.co.uk"]),
    ("underscores count too: first_last@realco.net", ["first_last@realco.net"]),
    # ── caught: any address at a consumer-mail provider, whatever the local part looks like
    ("login atg9999@gmail.com", ["atg9999@gmail.com"]),
    ("login nothing.like.a.name@icloud.com", ["nothing.like.a.name@icloud.com"]),
    ("login someuser@yahoo.com", ["someuser@yahoo.com"]),
])
def test_a_person_literal_is_caught(roster_addresses, text, expected):
    assert roster_addresses(text) == expected


@pytest.mark.parametrize("text", [
    # ── left alone: the reserved documentation domains, so every fixture keeps working
    "john.smith@example.com rep.one@example.test colleague@sub.example.com a@b.invalid",
    # ── left alone: a role mailbox is house configuration, not a person
    "support@metricspro.tech sales@vendor.com hr@house.co no-reply@portal.io",
    # ── left alone: a URL authority is not an email address
    "postgres://u:hunter2@db.internal.net:5432/app",
    # ── left alone: the pseudonym this cleanup introduced
    "person07@example.test person42@example.test",
    # ── left alone: nothing that looks like an address at all
    "3 feeds overdue for store 4640",
])
def test_what_is_not_a_person_literal_is_left_alone(roster_addresses, text):
    assert roster_addresses(text) == []


#: The only person-shaped addresses the lock may carry: its OWN armed controls, which is why it is
#: the one file in its address allowlist. An EXACT set, never a floor — a floor passes while the
#: needles drain away, which is the §CORE-82.5 failure this kind of assertion exists to catch.
DECLARED_NEEDLES = [
    "first.last@a-real-company.co.uk",   # B3, the person-shaped half
    "atg9999@gmail.com",                 # B4, the consumer-mail half
]


def test_the_lock_carries_only_its_own_armed_needles(roster_addresses):
    """The lock must not carry a REAL address — that would publish exactly what it protects."""
    src = open(HARNESS, encoding="utf-8").read()
    assert sorted(set(roster_addresses(src))) == sorted(set(DECLARED_NEEDLES))


def test_the_needles_are_armed_and_not_decorative(roster_addresses):
    """Each declared needle must really trip the predicate, or the controls pass vacuously."""
    for needle in DECLARED_NEEDLES:
        assert roster_addresses("see %s" % needle) == [needle]


def test_the_shape_catches_what_a_domain_list_missed(roster_addresses):
    """Why the rule is a shape: the scan's own domain list missed a `.us` variant and a misspelling."""
    assert roster_addresses("a person at first.last@company.us") == ["first.last@company.us"]
    assert roster_addresses("and at first.last@commpany.net") == ["first.last@commpany.net"]
