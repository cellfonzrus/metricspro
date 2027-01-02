"""Unit: WHAT TABULAR DATA IS IN THIS MESSAGE BODY — the one home.

OWNER (2027-01-02): *"the email have data in teh body of the email not the attachment for all emails
coming from paramount which is the master agent, need a way to read those emails and then attach them
to the proper reporting"*.

THE CLASS, named rather than the instance. "What data did this message carry" was answered in exactly
one place — `email_sweep._attachments` — and that function can only see MIME parts that have bytes of
their own. A report printed INTO the body is therefore invisible to every mailbox rule, every feed
freshness check and every ingest journal, and the only way in was a human pasting it. One report had
a bespoke parser (`paramount_kpi`) and it walked the document itself with BeautifulSoup, so it could
read an HTML copy of that one report and nothing else — not the plain-text alternative of the SAME
report, which is what a mail client hands you when you copy it.

So the question "what tables are in this body" gets ONE home, reading both shapes a body arrives in,
and every caller dereferences it.

Shapes measured on the master agent's real mail, 2027-01-02 (five reports): an HTML `<table>`; the
tab-separated plain-text alternative of the same table; cells carrying a hyperlink around the value;
a row SHORTER than its header (the export simply stops); and a row LONGER than its header (a blank
spacer cell).
"""
import pytest

from app.modules.commcalc import email_body_table as EBT


# ── the real plain-text shape: heading, tab-separated header, tab-separated rows ──────────────────
TEXT_ZULU = """Hello Team,

Data Refresh

Zulu data updated through: 2026-12-07

Doors Above 3% Zulu
Door TSP\tAddress\tCity\tState\tCurrent Zulu%
168874\t957 Pennsylvania Ave\tBrooklyn\tNY\t38.0%
168876\t21880 Hempstead Ave\tQueens Village\tNY\t33.0%
"""

HTML_ZULU = """<p>Doors Above 3% Zulu</p>
<table>
 <tr><th>Door TSP</th><th>Address</th><th>City</th><th>State</th><th>Current Zulu%</th></tr>
 <tr><td>168874</td><td><a href="https://maps.example/x">957 Pennsylvania Ave</a></td>
     <td>Brooklyn</td><td>NY</td><td>38.0%</td></tr>
</table>"""


def test_a_tab_separated_body_is_a_table():
    tables = EBT.tables_in_body(text=TEXT_ZULU)
    assert len(tables) == 1, tables
    t = tables[0]
    assert t["header"][0] == "Door TSP" and t["header"][-1] == "Current Zulu%"
    assert t["rows"][0] == ["168874", "957 Pennsylvania Ave", "Brooklyn", "NY", "38.0%"]
    assert len(t["rows"]) == 2


def test_the_heading_above_the_table_names_it():
    """A body carries several tables and the only thing telling them apart is the line above."""
    assert EBT.tables_in_body(text=TEXT_ZULU)[0]["heading"] == "Doors Above 3% Zulu"


def test_prose_is_not_a_table():
    """'Zulu data updated through: 2026-12-07' must never become a one-row feed."""
    for body in ("Hello Team,\n\nPlease review the items below.\n", "", "   \n\n  "):
        assert EBT.tables_in_body(text=body) == []


def test_the_html_and_the_text_copy_of_one_report_read_the_same():
    """THE POINT OF ONE HOME: the same report in either shape yields the same rows."""
    a = EBT.tables_in_body(text=TEXT_ZULU)[0]
    b = EBT.tables_in_body(html=HTML_ZULU)[0]
    assert a["header"] == b["header"]
    assert a["rows"][0] == b["rows"][0], (a["rows"][0], b["rows"][0])


def test_a_linked_cell_yields_its_label_not_its_url():
    """Every address cell in this mail is wrapped in a maps hyperlink; the value is the label."""
    row = EBT.tables_in_body(html=HTML_ZULU)[0]["rows"][0]
    assert row[1] == "957 Pennsylvania Ave"
    assert "http" not in " ".join(row)


def test_a_markdown_link_yields_its_label_too():
    """A body copied out of a mail client arrives with [label](url) in the cell."""
    txt = ("Doors\nDoor TSP\tAddress\tCurrent Zulu%\n"
           "168874\t[957 Pennsylvania Ave](https://www.google.com/maps/search/957?entry=gmail)\t38.0%\n")
    assert EBT.tables_in_body(text=txt)[0]["rows"][0][1] == "957 Pennsylvania Ave"


def test_a_short_row_is_padded_on_the_right_and_never_shifted():
    """MEASURED: Retention Section B prints three of thirteen columns for one door and stops.
    Padding on the right keeps each value under the heading it was printed beneath."""
    txt = ("Section B\nDoor TSP\tAddress\tPacing 2MR%\tFinalized 2MR%\tPacing 3MR%\n"
           "170405\t10408 Lefferts Blvd\t94.4%\n")
    t = EBT.tables_in_body(text=txt)[0]
    assert t["rows"][0] == ["170405", "10408 Lefferts Blvd", "94.4%", "", ""]
    assert "short" in " ".join(t["notes"]).lower(), t["notes"]


def test_a_blank_spacer_cell_is_dropped_so_the_values_stay_under_their_headings():
    """MEASURED: the Zulu alert prints an EMPTY cell after the door on eight of ten rows and not on
    the other two, so one table carries both widths. A row longer than its header by exactly its
    blank cells is realigned; a row longer by a cell with a VALUE in it is reported, never guessed."""
    txt = ("Doors\nDoor TSP\tAddress\tCity\tCurrent Zulu%\n"
           "168874\t\t957 Pennsylvania Ave\tBrooklyn\t38.0%\n"
           "170975\t3706 Third Ave\tBronx\t18.0%\n")
    t = EBT.tables_in_body(text=txt)[0]
    assert t["rows"][0] == ["168874", "957 Pennsylvania Ave", "Brooklyn", "38.0%"], t["rows"][0]
    assert t["rows"][1] == ["170975", "3706 Third Ave", "Bronx", "18.0%"]


def test_a_row_with_an_unnamed_VALUE_is_reported_not_guessed():
    txt = ("Doors\nDoor TSP\tCity\n"
           "168874\tBrooklyn\tSOMETHING ELSE\n")
    t = EBT.tables_in_body(text=txt)[0]
    assert t["rows"][0][:2] == ["168874", "Brooklyn"]
    assert any("wider" in n.lower() or "unnamed" in n.lower() for n in t["notes"]), t["notes"]


def test_several_tables_in_one_body_each_keep_their_own_heading():
    """MEASURED: the MTD report carries five sections and the retention mail four."""
    txt = (TEXT_ZULU + "\nSection B: Quality Metrics\n"
           "Door TSP\tFinalized 3MR%\n168874\t76.4%\n")
    tables = EBT.tables_in_body(text=txt)
    assert [t["heading"] for t in tables] == ["Doors Above 3% Zulu", "Section B: Quality Metrics"]


# ── a table becomes a file, so it rides the doors that already exist ──────────────────────────────
def test_a_table_becomes_csv_bytes():
    t = EBT.tables_in_body(text=TEXT_ZULU)[0]
    csv = EBT.as_csv(t)
    assert isinstance(csv, bytes)
    first, second = csv.decode().splitlines()[:2]
    assert first.startswith("Door TSP,Address")
    assert second.startswith("168874,957 Pennsylvania Ave")


def test_the_part_is_named_for_the_subject_so_the_mailbox_rules_can_match_it():
    """The mailbox already declares filename globs; a body part is named from the SUBJECT so the
    tenant's existing rules route it, with no second routing vocabulary to keep in step."""
    parts = EBT.body_parts("Zulu Alert", EBT.tables_in_body(text=TEXT_ZULU))
    assert len(parts) == 1
    name, payload = parts[0]
    assert name.lower().startswith("zulu alert") and name.lower().endswith(".csv")
    assert b"168874" in payload


def test_several_tables_get_distinct_names_keyed_on_their_heading():
    txt = (TEXT_ZULU + "\nSection B: Quality Metrics\nDoor TSP\tFinalized 3MR%\n168874\t76.4%\n")
    names = [n for n, _ in EBT.body_parts("MTD Sales Performance Report",
                                          EBT.tables_in_body(text=txt))]
    assert len(names) == len(set(names)) == 2, names
    assert all(n.lower().startswith("mtd sales performance report") for n in names), names


def test_a_subject_cannot_escape_its_own_filename():
    """The subject is attacker-supplied text: it names a part, so it may not carry a path."""
    parts = EBT.body_parts("../../etc/passwd\nInventory Aging", EBT.tables_in_body(text=TEXT_ZULU))
    name = parts[0][0]
    assert "/" not in name and "\\" not in name and "\n" not in name and ".." not in name, name


def test_a_body_with_no_table_offers_no_part():
    assert EBT.body_parts("Hello", EBT.tables_in_body(text="just prose\n")) == []
