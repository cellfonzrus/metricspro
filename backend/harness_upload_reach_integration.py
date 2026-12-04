#!/usr/bin/env python3
"""INTEGRATION — the REAL trace writer tells the person nothing reads where the rows landed (§COMMCALC-95).

The companion to `harness_upload_reach.py`, split from it by DEPENDENCY, not by subject. That file
is stdlib-only and runs in the dependency-free guard job; these checks drive the shipped
`commcalc.router._write_upload_trace`, which imports FastAPI, so they belong in a job that installs
the backend's dependencies (index §19.25 — a harness placed in the no-deps job dies on
`import fastapi` before check one).

WHY AN INTEGRATION TEST AT ALL. Because the whole defect is that a landing REPORTED SUCCESS: 847
rows into a table no report reads, `status: ok`, and a note that reads like reassurance. What has to
be proved is therefore not that the registry knows the answer — §A of the companion proves that —
but that the answer **arrives on the row the person can see**, through the real writer, with every
other field of that row unchanged.

AND THE COLUMN HAS TO BE A REAL COLUMN. `_ingest_record.write_trace` swallows a failed insert by
design, so a row naming a column `commcalc.upload_trace` does not have is not a row with a missing
field — it is NO ROW AT ALL, silently. That is the exact shape of the bug this change is about, so
§C declares the live table's columns and fails the build if the writer invents one. (This already
happened once in this repo: an assertion iterated an empty list and passed, because the insert had
failed on an undeclared column and the lander swallowed it.)

`sb` is replaced for the whole run: `_write_upload_trace` takes NO client and calls `sb()` itself,
which is how an earlier harness here left six rows in PRODUCTION. §D fails the build if a call
escapes the fake.

Run: `python3 backend/harness_upload_reach_integration.py` from `backend/`.
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from app.modules.commcalc import router as _ccr                              # noqa: E402
from app.modules.commcalc import data_lineage_registry as _reg               # noqa: E402

ok = fail = 0


def check(label, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  ok   {label}")
    else:
        fail += 1
        print(f"  FAIL {label}" + (f" — {detail}" if detail else ""))


# ── the live `commcalc.upload_trace` columns, read from production 2026-12-03 and DECLARED here, so
#    a writer that invents a column fails the build instead of writing nothing at all.
TRACE_COLUMNS = {
    "id", "org_id", "created_at", "source", "filename", "upload_type", "target_table",
    "rows_in", "rows_saved", "status", "skipped", "guard", "periods", "date_counts",
    "duration_ms", "note", "error",
}

_sb_calls = []
_captured = []


class _FakeTable:
    def __init__(self, name):
        self.name = name

    def insert(self, row):
        _captured.append((self.name, row))
        return self

    def execute(self):
        return type("R", (), {"data": []})()


class _FakeDB:
    def schema(self, _s):
        return self

    def table(self, name):
        return _FakeTable(name)


def _fake_sb(*_a, **_kw):
    _sb_calls.append(1)
    return _FakeDB()


_ccr.sb = _fake_sb                      # for the whole run — nothing may reach production
try:
    from app.modules.commcalc import ingest_record as _ir
    _ir.sb = _fake_sb
except Exception:
    pass

ORG = "00000000-0000-0000-0000-0000000000a2"      # matches no tenant


def trace(**kw):
    """Drive the REAL writer and hand back the row it tried to insert."""
    _captured.clear()
    _ccr._write_upload_trace(ORG, **kw)
    rows = [r for (_t, r) in _captured]
    return rows[0] if rows else None


# ═══ A. THE REPORTED INSTANCE, through the shipped writer ═════════════════════════════════════
print("\nA. the reported instance — a successful import into a table no report reads")

row = trace(source="onboarding-intake", filename="sales-by-invoice-report.xlsx",
            upload_type="sales_by_invoice",
            result={"saved": 847,
                    "note": "onboarding import: 847 row(s) into raw_sales_invoice; replaced ONLY "
                            "this file's slice; derived each row's period from its own date",
                    "_trace": {"rows_in": 847, "target_table": "raw_sales_invoice"}})
check("A1 a trace row was written at all", row is not None)
if row:
    check("A2 the import is still reported as the SUCCESS it was", row.get("status") == "ok"
          and row.get("rows_saved") == 847, f"{row.get('status')} {row.get('rows_saved')}")
    note = str(row.get("note") or "")
    check("A3 and the note now says no report reads it", "no report reads this table" in note, note)
    check("A4 the READ verdict comes BEFORE the write note, which reads like reassurance",
          note.index("no report reads") < note.index("onboarding import"), note)
    check("A5 it names the file that DOES reach the reports", "raw_sales" in note, note)
    check("A6 the original write note survives — nothing is replaced",
          "replaced ONLY this file's slice" in note, note)
    g = row.get("guard") if isinstance(row.get("guard"), dict) else {}
    check("A7 the verdict is machine-readable on the row too, not only prose",
          g.get("reach") == _reg.REACH_NO_READER, f"{row.get('guard')!r}")

row2 = trace(source="onboarding-intake", filename="sales-by-invoice-report.xlsx",
             upload_type="sales_by_invoice",
             result={"saved": 1790, "_trace": {"rows_in": 1790,
                                               "target_table": "raw_sales_invoice_tender"}})
check("A8 the SIBLING table the same file also lands in says it too (both, or it is half a fix)",
      row2 is not None and "no report reads this table" in str(row2.get("note") or ""))

# ═══ B. A LANDING THAT IS READ GAINS NOTHING ══════════════════════════════════════════════════
print("\nB. a landing that IS read is untouched, byte for byte")

base = {"saved": 1056, "note": "monthly sales archive",
        "_trace": {"rows_in": 1056, "target_table": "raw_sales"}}
good = trace(source="onboarding-intake", filename="sales-by-product-report.xlsx",
             upload_type="sales", result=dict(base))
check("B1 the by-product landing traced fine", good is not None)
if good:
    check("B2 its note is EXACTLY the ingest's own words — no sentence added",
          good.get("note") == "monthly sales archive", repr(good.get("note")))
    check("B3 and no reach key is stamped on a table that is read",
          not isinstance(good.get("guard"), dict) or "reach" not in good["guard"],
          repr(good.get("guard")))

undecl = trace(source="manual", filename="whatever.xlsx", upload_type="kpi_details",
               result={"saved": 5, "_trace": {"rows_in": 5, "target_table": "some_unmeasured_table"}})
check("B4 an UNDECLARED table says nothing — a false alarm would train the owner to ignore it",
      undecl is not None and not str(undecl.get("note") or ""),
      repr(undecl.get("note") if undecl else None))

err = trace(source="manual", filename="wrong.xlsx", upload_type="comp_report",
            error="400: This doesn't look like the right file for 'comp_report'")
check("B5 a FAILED upload still reports its own error, not a reach sentence",
      err is not None and err.get("status") == "error" and "right file" in str(err.get("error")))

# ═══ C. EVERY COLUMN THE WRITER NAMES IS A REAL COLUMN ════════════════════════════════════════
print("\nC. the row is insertable — an invented column writes NOTHING, silently")

seen = set()
for r in (row, row2, good, undecl, err):
    if isinstance(r, dict):
        seen |= set(r)
check("C1 some row was captured to check", bool(seen))
check("C2 the writer invents no column (an undeclared one voids the whole row, swallowed)",
      seen <= TRACE_COLUMNS, f"not in upload_trace: {sorted(seen - TRACE_COLUMNS)}")
check("C3 and it still writes the fields the debug surface is read for",
      {"target_table", "status", "rows_saved", "note"} <= seen, f"{sorted(seen)}")

# ═══ D. NOTHING REACHED A REAL DATABASE ═══════════════════════════════════════════════════════
print("\nD. the writer cannot reach production from here")

check("D1 it did reach for a client of its own — which is why sb() is captured", len(_sb_calls) > 0,
      "if 0, the writer stopped calling sb() and this pin has gone vacuous")
check("D2 and every such call got the FAKE, so no row can leave this process",
      _ccr.sb is _fake_sb)
check("D3 every captured insert was aimed at upload_trace and nowhere else",
      all(t == "upload_trace" for (t, _r) in _captured) or not _captured,
      f"{sorted({t for (t, _r) in _captured})}")

print("\n" + "─" * 78)
print(f"{ok} ok, {fail} FAIL")
print("─" * 78)
sys.exit(1 if fail else 0)
