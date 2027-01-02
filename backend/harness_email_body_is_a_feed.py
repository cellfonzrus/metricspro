#!/usr/bin/env python3
"""PROOF HARNESS — A REPORT PRINTED IN THE EMAIL BODY IS A REPORT (index §COMMCALC-07.13).

OWNER 2027-01-02: *"the email have data in teh body of the email not the attachment for all emails
coming from paramount which is the master agent, need a way to read those emails and then attach them
to the proper reporting"*.

THE CLASS. "What data did this message carry" was answered in ONE place — `email_sweep._attachments` —
and that function can only see MIME parts that have bytes of their own. A report printed into the body
therefore never arrived: no mailbox rule could route it, no freshness check could call it stale, and
the only way in was a person pasting it. One report had a paste door and its parser walked the
document itself, so it could read an HTML copy of that one report and not the plain-text copy of the
SAME report — which is exactly what a mail client hands you when you copy one out.

DB-FREE AND STDLIB-ONLY except where the module under test imports BeautifulSoup for the HTML shape;
every check below that touches alignment, naming, prose-refusal and the text shape runs on the stdlib
alone, because those are the decisions that read a value under the wrong heading when they are wrong.

Run: python3 harness_email_body_is_a_feed.py   (exit 1 on any failure)
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.commcalc import email_body_table as EBT          # noqa: E402

P = F = 0


def check(label, ok, detail=""):
    global P, F
    if ok:
        P += 1
        print("  PASS  %s" % label)
    else:
        F += 1
        print("  FAIL  %s   %s" % (label, str(detail)[:400]))


def read(path):
    with open(os.path.join(HERE, path), encoding="utf-8") as fh:
        return fh.read()


# ═══ the shapes, measured on the master agent's own mail 2027-01-02 ═══════════════════════════════
# Five reports were read: MTD Sales Performance, Quota & Performance Targets, Retention & Operational
# Alerts, Zulu Alert, Marketplace Exposure. These fixtures are their real quirks, not invented ones.

ZULU_TEXT = (
    "Action Required: The following doors have a Current Zulu rate above 3.0%.\n"
    "\n"
    "Doors Above 3% Zulu\n"
    "Door TSP\tAddress\tCity\tState\tCurrent Zulu%\n"
    # EIGHT of the ten rows carry a BLANK cell after the door and the other two do not, so one table
    # arrives at two widths. This is the check that stops a value landing under the wrong heading.
    "168874\t\t[957 Pennsylvania Ave](https://www.google.com/maps/search/957?entry=gmail)"
    "\t[Brooklyn](https://x)\t[NY](https://x)\t38.0%\n"
    "170975\t[3706 Third Ave](https://x)\tBronx\tNY\t18.0%\n"
)

# A row that simply STOPS — measured in Retention Section B, which prints three of thirteen columns
# for one door.
SHORT_TEXT = ("Section B: Quality Metrics\n"
              "Door TSP\tAddress\tPacing 2MR%\tFinalized 2MR%\tPacing 3MR%\n"
              "170405\t10408 Lefferts Blvd\t94.4%\n")

PROSE = ("Hello Team,\n\nData Refresh\n\nZulu data updated through: 2026-12-07\n\n"
         "Please review the items below. If you have any questions, please reach out.\n")


print("\n§A  ONE HOME ANSWERS 'WHAT TABLES ARE IN THIS BODY'")
check("(A1) the one home exposes the four calls its callers need",
      all(callable(getattr(EBT, n, None))
          for n in ("tables_in_body", "as_csv", "body_parts", "align")),
      sorted(n for n in dir(EBT) if not n.startswith("_")))

_src = read("app/modules/commcalc/email_body_table.py")
check("(A2) it is PURE — no database, no network, no app config",
      not re.search(r"\b(get_supabase|requests\.|httpx|urllib\.request|psycopg|create_client)\b", _src),
      "a reader of a message body must not be able to reach anything")

_t = EBT.tables_in_body(text=ZULU_TEXT)
check("(A3) the tab-separated body yields one table with its header",
      len(_t) == 1 and _t[0]["header"] == ["Door TSP", "Address", "City", "State", "Current Zulu%"],
      _t)
check("(A4) the line above the table NAMES it",
      _t and _t[0]["heading"] == "Doors Above 3% Zulu", _t and _t[0]["heading"])


print("\n§B  ALIGNMENT IS A NAMED DECISION — a value never reads under the wrong heading")
_rows = _t[0]["rows"]
check("(B1) the measured BLANK spacer cell is dropped, not carried",
      _rows[0] == ["168874", "957 Pennsylvania Ave", "Brooklyn", "NY", "38.0%"], _rows[0])
check("(B2) a row WITHOUT the spacer reads identically",
      _rows[1] == ["170975", "3706 Third Ave", "Bronx", "NY", "18.0%"], _rows[1])
check("(B3) both widths in one table still agree on where the figure is",
      _rows[0][-1] == "38.0%" and _rows[1][-1] == "18.0%", _rows)
check("(B4) realigning a row is REPORTED, never silent",
      any("spacer" in n for n in _t[0]["notes"]), _t[0]["notes"])

_s = EBT.tables_in_body(text=SHORT_TEXT)[0]
check("(B5) a row that stops mid-way is padded on the RIGHT, so its values keep their headings",
      _s["rows"][0] == ["170405", "10408 Lefferts Blvd", "94.4%", "", ""], _s["rows"][0])
check("(B6) … and that is reported too", any("short" in n for n in _s["notes"]), _s["notes"])

_wide, _note = EBT.align(["a", "b"], ["1", "2", "VALUE UNDER NO HEADING"])
check("(B7) a cell under NO heading is refused and named, never guessed into place",
      _wide == ["1", "2"] and ("wider" in _note or "no heading" in _note), (_wide, _note))


print("\n§C  PROSE IS NOT A TABLE")
check("(C1) a body of sentences yields nothing", EBT.tables_in_body(text=PROSE) == [],
      EBT.tables_in_body(text=PROSE))
check("(C2) 'Zulu data updated through: 2026-12-07' is not a one-row feed",
      EBT.tables_in_body(text="Zulu data updated through: 2026-12-07\n") == [])
check("(C3) a single tabbed line is a sentence with a tab in it, not a header",
      EBT.tables_in_body(text="Total\tof everything\n") == [])
check("(C4) an empty body offers no part", EBT.body_parts("Anything", EBT.tables_in_body(text="")) == [])


print("\n§D  A LINKED CELL YIELDS ITS LABEL, NEVER ITS URL")
check("(D1) markdown link → label", EBT.clean_cell("[957 Pennsylvania Ave](https://x/y?z=1)")
      == "957 Pennsylvania Ave", EBT.clean_cell("[957 Pennsylvania Ave](https://x)"))
check("(D2) no url survives into any cell of the measured body",
      not any("http" in c for r in _rows for c in r), _rows)


print("\n§E  THE SUBJECT NAMES A PART AND CAN BE NOTHING ELSE")
# The subject is text a stranger wrote. It is carried into a filename comparison and an ingest
# journal keyed on (message_id, filename), so a separator or a dot run in it has no business
# surviving — security checklist items 5 (sanitize input) and 16 (check upload types).
for _hostile in ("../../etc/passwd", "a/b\\c", "..\n..", "report\x00.csv", "  ", "." * 30):
    _n = EBT.safe_name(_hostile)
    check("(E1) %-22r cannot be a path" % _hostile[:22],
          "/" not in _n and "\\" not in _n and ".." not in _n and "\n" not in _n
          and "\x00" not in _n and _n.strip() != "", _n)
_parts = EBT.body_parts("Zulu Alert", _t)
check("(E2) one table takes the subject's own name",
      len(_parts) == 1 and _parts[0][0] == "Zulu Alert.csv", _parts and _parts[0][0])
_multi = EBT.tables_in_body(text=ZULU_TEXT + "\nSection B: Quality Metrics\n"
                                             "Door TSP\tFinalized 3MR%\n168874\t76.4%\n")
_names = [n for n, _ in EBT.body_parts("MTD Sales Performance Report", _multi)]
check("(E3) several tables get DISTINCT names, each keyed on its own heading",
      len(_names) == 2 and len(set(_names)) == 2 and all("MTD Sales" in n for n in _names), _names)
check("(E4) a table becomes CSV bytes, so it rides the doors a file rides",
      isinstance(EBT.as_csv(_t[0]), bytes)
      and EBT.as_csv(_t[0]).decode().splitlines()[0].startswith("Door TSP,Address"),
      EBT.as_csv(_t[0])[:60])


print("\n§F  EVERY CALLER DEREFERENCES THE ONE HOME — and holds no reader of its own")
_pk = read("app/modules/commcalc/paramount_kpi.py")
check("(F1) the master-agent parser dereferences it", "email_body_table" in _pk
      and "tables_in_body(" in _pk)
check("(F2) … and no longer walks a document itself",
      "BeautifulSoup" not in _pk and 'find_all("table")' not in _pk,
      "a second reader is a second answer to one question")

_es = read("app/modules/commcalc/email_sweep.py")
check("(F3) the mail sweep dereferences it", "email_body_table" in _es
      and "def body_table_parts(" in _es)
check("(F4) the SWEEP offers the body's tables beside the attachments",
      "body_table_parts(msg)" in re.sub(r"\s+", " ", _es.split("def fetch_new_attachments")[1]),
      "a body read only by the preview is a body no feed ever receives")
check("(F5) the PREVIEW offers them too — it is the screen read when nothing imports",
      "body_table_parts(msg)" in re.sub(r"\s+", " ", _es.split("def list_messages")[1]
                                        .split("def _msg_sent_at")[0]))
check("(F6) a body part is routed by the tenant's OWN filename rules, with no second vocabulary",
      "match_upload_type" in _es and not re.search(r"body_(rule|pattern|match)s?\b", _es),
      "a routing vocabulary of its own would be a second answer to one question")

# THE LOCK THAT KEEPS IT WIRED: nobody else may grow a reader of an email body.
_offenders = []
for _root, _dirs, _files in os.walk(os.path.join(HERE, "app")):
    for _f in _files:
        if not _f.endswith(".py"):
            continue
        _p = os.path.join(_root, _f)
        _rel = os.path.relpath(_p, HERE)
        if _rel.endswith("commcalc/email_body_table.py"):
            continue
        _txt = open(_p, encoding="utf-8").read()
        # A module that reads a MESSAGE BODY and parses tables out of it must come through the one
        # home. Reading an uploaded FILE's tables is a different question with its own home.
        if ("get_payload" in _txt or "message_from_" in _txt) and (
                'find_all("table")' in _txt or "find_all('table')" in _txt or "read_html" in _txt):
            _offenders.append(_rel)
check("(F7) no second reader of an email body exists anywhere under app/", not _offenders, _offenders)


print("\n§G  NEGATIVE CONTROLS — the sweep above can go red")
_controls = 0
if EBT.align(["a", "b", "c"], ["1", "2"])[0] != ["1", "2", ""]:
    print("  CONTROL-FAIL padding — a short row did not pad on the right")
else:
    _controls += 1
if EBT.align(["a", "b"], ["1", "", "2"])[0] == ["1", "", "2"]:
    print("  CONTROL-FAIL spacer — a blank spacer cell was carried instead of dropped")
else:
    _controls += 1
check("(G1) a planted misalignment would be caught (two controls)", _controls == 2, _controls)
check("(G2) the checks above are not vacuous — the fixtures really do carry both quirks",
      "\t\t" in ZULU_TEXT and SHORT_TEXT.count("\t") < ZULU_TEXT.count("\t"),
      "if a fixture loses its quirk the check passes having asked nothing")


print("\n%d passed, %d failed" % (P, F))
if F:
    print("FAILED — a report printed in the body is a report; see index §COMMCALC-07.13")
    sys.exit(1)
print("OK — one home reads a message body, every caller dereferences it, and alignment is named.")
