"""PROOF — the carrier's own columns on the claim export (index §COMMCALC-133).

DB-FREE. Exercises the REAL rules in `commcalc/claim_export_layout.py`.

  A  ★ ONE HOME for the claim fields — the mapping table's outbound key dereferences them
  B  the layout is the carrier's order, and a column we cannot fill is kept, not dropped
  C  the basis is always stated: a default layout can never pass as the carrier's format
  D  ★ no second mapping table, and no second spelling of the unmapped prefix
  E  an unpriced claim exports BLANK, never 0.00
  F  a short layout is exported anyway and the omission is NAMED
  Z  negative controls

Run: `python3.11 backend/harness_claim_export_layout.py`
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import claim_export_layout as cel      # noqa: E402
from app.modules.commcalc import column_mapping as cm            # noqa: E402

FAIL = []
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = open(os.path.join(HERE, "app", "modules", "commcalc", "claim_export_layout.py"),
           encoding="utf-8").read()


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAIL.append(name)


print("A. ★ ONE HOME FOR THE CLAIM FIELDS")
check("the mapping table serves the outbound key with no machinery of its own",
      cm.TARGET_FIELDS[cel.REPORT_KEY] == list(cel.CLAIM_FIELDS))
check("...which means the suggester, the wizard and the exporter cannot disagree",
      [f["target_field"] for f in cm.target_fields(cel.REPORT_KEY)]
      == [f[0] for f in cel.CLAIM_FIELDS])
check("the default layout is DERIVED from the field list, so it cannot drift",
      [c["target_field"] for c in cel.DEFAULT_LAYOUT] == [f[0] for f in cel.CLAIM_FIELDS])
check("the required fields are the field list's own declaration",
      cel.REQUIRED_FIELDS == tuple(f[0] for f in cel.CLAIM_FIELDS if f[3]))

print("\nB. THE CARRIER'S ORDER, AND A COLUMN WE CANNOT FILL")
HEADERS = ["Subscriber Number", "Amount Claimed", "Their Internal Ref", "Claim Period"]
rows = cel.rows_for_headers(HEADERS, cm.suggest(HEADERS, cel.REPORT_KEY))
check("every heading in the file becomes a stored column", len(rows) == 4, rows)
check("the file's own order becomes the column order",
      [r["priority"] for r in rows] == [10, 20, 30, 40], rows)
check("a heading we have a field for is mapped to it",
      {r["source_header"]: r["target_field"] for r in rows}["Amount Claimed"] == "claim_amount",
      rows)
check("★ a heading nothing of ours answers is KEPT, under the declared prefix",
      cel.is_unmapped_field(
          {r["source_header"]: r["target_field"] for r in rows}["Their Internal Ref"]), rows)
cols, basis, sent, gaps = cel.resolve_layout(rows)
check("the layout comes back in the carrier's order",
      [c["header"] for c in cols] == HEADERS, cols)
check("the unfillable column is named, not hidden",
      gaps["unmapped_headers"] == ["Their Internal Ref"], gaps)
out = cel.render([{"mdn": "5550001", "claim_amount": 45.0, "claim_period": "2026-05"}], cols)
check("it exports as an EMPTY column, which is not the same as an absent one",
      out == [{"Subscriber Number": "5550001", "Amount Claimed": 45.0,
               "Their Internal Ref": "", "Claim Period": "2026-05"}], out)

print("\nC. THE BASIS IS ALWAYS STATED")
dcols, dbasis, dsent, dgaps = cel.resolve_layout([])
check("nothing uploaded -> the default layout", dbasis == cel.BASIS_DEFAULT
      and len(dcols) == len(cel.CLAIM_FIELDS))
check("★ and it says in words that it is NOT the carrier's format",
      "NOT the carrier's format" in dsent, dsent)
check("an uploaded layout says it IS theirs", basis == cel.BASIS_DECLARED
      and "carrier's own columns" in sent)
check("the declaration wins outright over the default",
      [c["header"] for c in cols] != [c["header"] for c in dcols])
check("the note always says something", len(cel.export_note(dbasis, dgaps)) > 40)

print("\nD. ★ NO SECOND MAPPING TABLE, NO SECOND PREFIX")
# The duplicate-check gate, LOCKED: this module must not create or read a mapping store of its own.
check("this module reads no table at all",
      not any(t in SRC for t in (".table(", ".execute()", "client.", "CREATE TABLE")))
for needle in ("claim_column_map", "claim_layout", "export_column_map", "outbound_mapping"):
    hits = subprocess.run(["grep", "-rl", needle, os.path.join(ROOT, "database", "migrations")],
                          capture_output=True, text=True).stdout.strip()
    check(f"no sibling mapping table named {needle!r} exists", not hits, hits)
# ONE spelling of the prefix, in one place, dereferenced.
others = subprocess.run(
    ["grep", "-rn", '"unmapped:"', os.path.join(ROOT, "backend", "app"),
     os.path.join(ROOT, "frontend", "src")], capture_output=True, text=True).stdout.strip()
bad = [ln for ln in others.splitlines() if "claim_export_layout.py" not in ln]
check("the unmapped prefix is spelled in ONE file and dereferenced everywhere else",
      not bad, "\n".join(bad))
check("the helpers are the only way to build or read it",
      cel.unmapped_field_for("X") == cel.UNMAPPED_PREFIX + "X"
      and cel.is_unmapped_field(cel.unmapped_field_for("X")))
check("no carrier, tenant or product word", not any(
    w in SRC for w in ("Total Wireless", "TW EDGE", "Boost", "VidaPay", "LuxeLink")))

print("\nE. AN UNPRICED CLAIM EXPORTS BLANK, NEVER 0.00")
blank = cel.render([{"mdn": "1", "claim_amount": None}], cols)
check("None exports as an empty cell", blank[0]["Amount Claimed"] == "", blank)
check("...and never as a zero", blank[0]["Amount Claimed"] != 0 and blank[0]["Amount Claimed"] != "0.00")
check("the user is told before the file is sent",
      "a claim for nothing" in cel.export_note(basis, gaps, unpriced=3))
check("...and is not told when there is nothing to tell",
      "a claim for nothing" not in cel.export_note(basis, gaps, unpriced=0))

print("\nF. A SHORT LAYOUT IS EXPORTED ANYWAY, AND NAMED")
short = cel.rows_for_headers(["Phone Number"], cm.suggest(["Phone Number"], cel.REPORT_KEY))
scols, sbasis, ssent, sgaps = cel.resolve_layout(short)
check("the export still happens", len(scols) == 1 and sbasis == cel.BASIS_DECLARED)
check("and our own missing required fields are named",
      "claim_amount" in sgaps["missing_required"], sgaps)
check("in words the user can act on",
      "cannot be sent in this format" in cel.export_note(sbasis, sgaps), ssent)

print("\nZ. CONTROL — the checks above can go RED")
check("negative control: a blank heading is not a column",
      cel.rows_for_headers(["", "  "], []) == [])
check("negative control: one field cannot be claimed by two headings",
      len({r["target_field"] for r in cel.rows_for_headers(
          ["Phone Number", "Phone Number"],
          cm.suggest(["Phone Number"], cel.REPORT_KEY))}) == 2)
check("negative control: an empty layout really does fall back",
      cel.resolve_layout([])[1] == cel.BASIS_DEFAULT)

print(f"\n{'FAILED: ' + ', '.join(FAIL) if FAIL else 'ALL CHECKS PASSED'}")
sys.exit(1 if FAIL else 0)
