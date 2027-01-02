"""§CORE-99.2 — a MAILBOX is a thing somebody adds, and it says what it still needs.

THE DEFECT BEING PINNED (2027-01-02). A person added a mailbox on the Email imports screen, read
"✅ Saved." and had to ask what to do next. §CORE-99 exists precisely to end that sentence, and its
panel was rendered on that very screen — for the PORTAL LOGIN the screen also adds. Two different
things live on one screen, one of them was registered, and the lock asked whether the SCREEN was
wired rather than whether each KIND was, so it was green throughout.

The row the person had saved was: a correct Gmail server, a password, six filename rules, and
`enabled = false`. Nothing would ever have run, and nothing anywhere said so. Every assertion below
is a fact about that row.

DB-FREE. The registry is pure: the caller reads the rows and hands the facts in.
"""
import pytest

from app.modules.core import guided_workflow as gw
from app.modules.core import item_setup_flow as isf

KIND = "email_mailbox"


def mailbox(**over):
    """A mailbox row in the shape the data API returns, fully set up unless overridden."""
    row = {
        "account": "reports",
        "label": "Carrier reports",
        "imap_host": "imap.example.net",
        "enabled": True,
        "last_run_at": "2027-01-02T12:00:00+00:00",
        "patterns": [{"pattern": "*Report*", "upload_type": "daily_sales"}],
    }
    row.update(over)
    return row


def status_of(row, step):
    plan = isf.plan(KIND, item_id=row.get("account", ""), item=row)
    return next(r["status"] for r in plan["steps"] if r["key"] == step)


def settled(row, step):
    return status_of(row, step) in gw.SETTLED_STATUSES


# ── the kind exists at all, which is the whole defect ────────────────────────────────────────────
def test_a_mailbox_is_a_registered_kind_separate_from_the_portal_login():
    assert KIND in isf.kinds()
    k = isf.kind(KIND)
    assert k["table"] == "email_sweep_config", "a mailbox is not the data_source row"
    assert isf.kind("email_import")["table"] == "data_source", "and the login is not the mailbox"
    assert k["id_field"] == "account", "the table has no id column; account is what it is known by"


def test_the_email_imports_screen_is_named_as_the_place_a_mailbox_is_added():
    assert "/commcalc/email-imports" in isf.kind(KIND)["added_at"]


# ── the exact row that started this ──────────────────────────────────────────────────────────────
def test_the_row_that_was_saved_and_switched_off_reads_as_unfinished_and_says_why():
    row = mailbox(enabled=False, last_run_at=None)
    plan = isf.plan(KIND, item_id="reports", item=row)
    assert plan["complete"] is False
    assert plan["resume"] == "enabled", "the first thing left is the switch, so that is where it resumes"
    off = next(r for r in plan["steps"] if r["key"] == "enabled")
    assert "switched off" in " ".join(off["needs_input"]).lower()


def test_a_mailbox_that_is_finished_reads_as_finished():
    plan = isf.plan(KIND, item_id="reports", item=mailbox())
    assert plan["complete"] is True
    assert plan["required_done"] == plan["required_total"]


# ── the switch. str(False) is the five-character word "False", which is truthy. ──────────────────
def test_a_switch_that_is_off_is_not_a_step_that_is_done():
    assert settled(mailbox(enabled=True), "enabled") is True
    assert settled(mailbox(enabled=False), "enabled") is False


def test_a_boolean_field_is_read_as_the_boolean_and_not_as_its_spelling():
    # The narrow regression: before this, any boolean column on any kind read as DONE when false,
    # because the probe asked whether `str(value).strip()` was non-empty.
    probe = {"type": isf.OWN_FIELD, "field": "enabled"}
    assert isf._own_field_done(probe, {"enabled": False}) is False
    assert isf._own_field_done(probe, {"enabled": True}) is True


# ── the rules list ───────────────────────────────────────────────────────────────────────────────
def test_no_rules_at_all_is_not_a_finished_mailbox():
    assert settled(mailbox(patterns=[]), "rules") is False
    assert settled(mailbox(patterns=None), "rules") is False


def test_an_empty_list_that_arrived_as_json_text_is_still_empty():
    assert settled(mailbox(patterns="[]"), "rules") is False
    assert settled(mailbox(patterns='[{"pattern": "*A*", "upload_type": "daily_sales"}]'),
                   "rules") is True


@pytest.mark.parametrize("rule", [
    {"pattern": "", "upload_type": "my_inventory_quantity_by_date"},   # the live one, 2027-01-02
    {"upload_type": "daily_sales"},                                    # no file named at all
    {"pattern": "*Report*"},                                           # no report named at all
    {"pattern": "*Report*", "upload_type": ""},
])
def test_a_rule_missing_either_half_is_a_rule_that_imports_nothing(rule):
    assert settled(mailbox(patterns=[rule]), "rules") is False


def test_one_complete_rule_beside_a_half_written_one_still_counts():
    assert settled(mailbox(patterns=[{"pattern": "*A*", "upload_type": "daily_sales"},
                                     {"pattern": ""}]), "rules") is True


def test_a_list_of_something_other_than_rules_answers_not_done_rather_than_raising():
    for junk in (["*A*"], [None], 7, "not json at all", {"pattern": "*A*"}):
        assert settled(mailbox(patterns=junk), "rules") is False


# ── no secret is ever a probe ────────────────────────────────────────────────────────────────────
def test_the_password_is_not_among_the_columns_a_setup_read_asks_for():
    fields = isf.own_row_spec(KIND)["fields"]
    assert not any("password" in f for f in fields), fields
    assert "imap_host" in fields and "patterns" in fields and "enabled" in fields


def test_a_mailbox_takes_no_related_count_so_it_needs_no_second_read():
    assert isf.count_specs(KIND) == (), "every step is answered from the mailbox's own row"


# ── the shape is the product's, not a tenant's (the 2026-10-30 rule) ─────────────────────────────
def test_every_tenants_mailbox_gets_the_same_steps_and_its_own_answers():
    steps = [s["key"] for s in isf.steps_of(KIND)]
    assert steps == ["server", "rules", "enabled", "first_run"]
    one = isf.plan(KIND, item_id="a", item=mailbox(account="a"))
    two = isf.plan(KIND, item_id="b", item=mailbox(account="b", enabled=False))
    assert [s["key"] for s in one["steps"]] == [s["key"] for s in two["steps"]]
    assert one["complete"] is True and two["complete"] is False


def test_a_mailbox_nobody_has_read_paints_nothing_rather_than_an_empty_chart():
    # An absent row is not a finished mailbox: `item=None` leaves every probed step open.
    plan = isf.plan(KIND, item_id="missing", item=None)
    assert plan["complete"] is False
    assert all(r["status"] not in gw.SETTLED_STATUSES for r in plan["steps"])
