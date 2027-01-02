"""§COMMCALC-07.10 — ONE WORKBOOK READER AT EVERY DOOR, AND ITS UNREAD SHEETS ARE SAID. DB-free.

THE DEFECT, MEASURED RATHER THAN REASONED. Two functions in this router answered "read this uploaded
workbook", and they disagreed. `_read_excel_all_sheets` stitches continuation worksheets — added
2026-09-01 after a feed froze for five days because a big export outgrew one sheet. `_read_upload_df`
had its own `pandas.read_excel` with NO `sheet_name`, which returns THE FIRST SHEET, so the nine doors
reading through it — the mapped upload every tenant-declared feed lands through among them — never got
that fix. Run against the carrier's own retention workbook: 10 tabs, one per selling location, 70 rows,
of which an upload landed 7 and reported a clean success.

THE CLASS, NOT THE INSTANCE. The instance is one carrier's retention file. The class is twofold and
both halves are general: a file can carry MORE TABLES THAN THE READER TOOK, for every feed and every
tenant; and two paths answering one question is the duplicate defect, of which one fixed and the other
not is the same defect wearing a hat.

WHAT THE SILENCE COSTS. The locations in the unread tabs do not read as missing. They read as
locations that sold nothing — a plausible answer, which is why nobody catches it (owner 2026-10-30).

WHAT A FLATTENED FILE NEEDS is stated in the sentence itself, because the person reading a sweep
status is the person who has to fix the file.
"""
import ast
import inspect
import io
import pathlib

import openpyxl

from app.modules.commcalc import xlsx_tolerant as xt

P = F = 0


def ck(label, cond, extra=""):
    global P, F
    if cond:
        P += 1
        print("  ok   %s" % label)
    else:
        F += 1
        print("  FAIL %s%s" % (label, (" — %s" % extra) if extra else ""))


HERE = pathlib.Path(__file__).resolve().parent
ROUTER = (HERE / "app" / "modules" / "commcalc" / "router.py").read_text(encoding="utf-8")
TREE = ast.parse(ROUTER)
FNS = {n.name: n for n in ast.walk(TREE) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def src(name):
    from app.core.source_segment import source_segment
    return source_segment(ROUTER, FNS[name]) or ""


def book(sheets, per_sheet_header=False, rows=1):
    """A workbook with these sheet names.

    per_sheet_header mirrors THE CARRIER'S OWN SHAPE, which is how this was found: each tab heads its
    month column with the account number itself, so no tab is a continuation page of the first. The
    default — one header for all — is the b2bsoft continuation split of 2026-09-01.
    """
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name in sheets:
        ws = wb.create_sheet(title=name)
        ws.append([str(name) if per_sheet_header else "Month", "Total"])
        for i in range(rows):
            ws.append(["July 2026", i])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


print("\n§A  ONE reader answers 'what is in this uploaded workbook', and both doors dereference it")
ck("A1 the mapped door reads through the shared reader",
   "_read_excel_all_sheets(" in src("_read_upload_df"))
ck("A2 and has NO workbook read of its own — the second path is what made one door's 2026-09-01 fix "
   "invisible at the other nine",
   "_xlsx_read(" not in src("_read_upload_df") and "read_excel(" not in src("_read_upload_df"))
ck("A3 the fixed-upload door reads through the same one",
   "_read_excel_all_sheets(contents" in src("_upload_file_impl"))
ck("A4 the shared reader takes the FILENAME, so the record names the file the operator sent rather "
   "than the word 'workbook'",
   "filename" in src("_read_excel_all_sheets").split("\n")[0])
ck("A5 no helper was left behind with no caller: `sheet_names` was written for this change and "
   "deleted, because the reader asks the book it has already opened (§19.18, my own draft)",
   not hasattr(xt, "sheet_names"))
ck("A6 which sheets are continuation pages is DEREFERENCED from the pure rule, never re-derived",
   "multisheet.continuation_sheet_names(" in src("_read_excel_all_sheets"))

print("\n§B  the sentence is one home, and it says what to do")
note = xt.sheets_dropped_note("first", ["b", "c"])
ck("B1 it counts every sheet, not just the dropped ones", "3 sheets" in note)
ck("B2 it names what WAS read, so the reader can tell which figures they are looking at",
   "(first)" in note)
ck("B3 it counts what was left behind", "2 were not imported" in note)
ck("B4 it names the sheets left behind", "b, c" in note)
ck("B5 a long list is truncated and the remainder COUNTED, never silently cut",
   "and 3 more" in xt.sheets_dropped_note("k", list("abcdefgh")))
ck("B6 it says what the file needs, because the person reading a sweep status is the person who has "
   "to fix the file",
   "flattened onto one sheet" in note and "in a column" in note)
ck("B7 it takes MANY kept sheets, not one: one door stitches continuation pages and the other does "
   "not, and a sentence that assumed one would be wrong at the other",
   "(Page1, Page2)" in xt.sheets_dropped_note(["Page1", "Page2"], ["Summary"]))
ck("B8 the wording lives in ONE place — the router spells no sentence of its own",
   "sheets_dropped_note" in ROUTER and "were not imported" not in ROUTER)

print("\n§C  the reader notes what it did not read")
_RS = src("_read_excel_all_sheets")
ck("C1 it notes the drop through the one recorder, never by building a payload of its own",
   "_note_sheets_dropped(" in _RS)
ck("C2 what it reports as KEPT is what it actually concatenated — the first sheet plus the "
   "continuation pages, never a guess",
   "_kept = [names[0]] + [n for n in names[1:] if n in keep]" in _RS)
ck("C3 and DROPPED is everything else, derived from kept rather than listed twice",
   "_dropped = [n for n in names if n not in _kept]" in _RS)
ck("C4 nothing is recorded when nothing was dropped — no feed's behaviour moves for a normal file",
   "if _dropped:" in _RS)
ck("C5 saying what was left can NEVER fail the read: a feed that lands today must still land if the "
   "sentence raises",
   "except Exception" in _RS.split("_note_sheets_dropped")[1][:400])
# ★ ASKED OF THE CODE, NOT OF THE TEXT. The first draft of this section searched the function's
# source for a keyword name and went red on its own explanatory COMMENT — the §CORE-53 trap, where a
# sweep that cannot tell a statement from prose reports the explanation as the offence. The AST
# answers the question that was actually meant.
_CALLS = [n for n in ast.walk(FNS["_read_excel_all_sheets"]) if isinstance(n, ast.Call)]
ck("C6 it asks for EVERY sheet, which is the one place in this router that must",
   [k for c in _CALLS for k in (c.keywords or []) if k.arg == "sheet_name"])
ck("C7 the repair action rides the FRAME, so no caller peeks a thread-local and picks up a previous "
   "file's unread note", 'df.attrs["xlsx_repair"]' in _RS)

print("\n§D  the recorder is the shape the repair note already established")
ck("D1 the drop is recorded on the SAME thread-local as the repair note, not a second mechanism",
   "_XLSX_REPAIR.sheets" in src("_note_sheets_dropped"))
ck("D2 it is cleared on read, so one file's note can never be reported against the next file",
   "_XLSX_REPAIR.sheets = None" in src("_take_sheets_dropped"))
ck("D3 the note it stores is the one home's sentence",
   "sheets_dropped_note(" in src("_note_sheets_dropped"))
ck("D4 nothing is stored when nothing was dropped", "if dropped:" in src("_note_sheets_dropped"))

print("\n§E  every door and every sweep reports it")
ck("E1 the upload result carries the caveat, which is what the sweep, the response and the trace "
   "all read",
   '"sheets_dropped": _drop' in src("upload_file"))
ck("E2 it is TAKEN once, through the reader's own pair", "_take_sheets_dropped()" in src("upload_file"))
ck("E3 an existing `note` is not overwritten — a price guard's reason is not replaced by this one",
   '_res.get("note") or _drop["note"]' in src("upload_file"))
ck("E4 ★ the sweep says it ON A SUCCESS, which is the whole point: rows landed, so every other "
   "branch would have recorded a clean ✓ and the unread locations would read as locations that "
   "sold nothing",
   "res.get('sheets_dropped')" in src("_sweep_ingest_outcome"))
ck("E5 and it says it BEFORE the caveat-marker ladder, so the wording cannot be lost to a marker "
   "that happens to be set as well",
   (src("_sweep_ingest_outcome").index("sheets_dropped")
    < src("_sweep_ingest_outcome").index("SWEEP_CAVEAT_MARKERS")))

print("\n§F  it fires on the file that found it, and not on a file that is fine")
import app.modules.commcalc.router as R          # noqa: E402  (after the text checks, on purpose)

R._XLSX_REPAIR.sheets = None
df = R._read_upload_df(book(["170078", "170085", "170075"], per_sheet_header=True),
                       "LuxMR_12_22_2026.xlsx")
taken = R._take_sheets_dropped()
ck("F1 a one-tab-per-location workbook is noted", bool(taken), taken)
ck("F2 the note names what was read and counts the rest",
   taken and taken["kept"] == ["170078"] and taken["dropped"] == ["170085", "170075"], taken)
ck("F3 its rows are still the first tab's — those tabs are NOT continuation pages and stitching them "
   "would invent a column per tab, so the silence is what was wrong, not the read", len(df) == 1,
   len(df))
ck("F4 taking it twice yields None", R._take_sheets_dropped() is None)
stitched = R._read_upload_df(book(["Sheet1", "Sheet2", "Sheet3"]), "big_export.xlsx")
ck("F5 ★ continuation pages now STITCH at this door too — three tabs of one row read as three, which "
   "is the 2026-09-01 feed freeze fixed for every door instead of one", len(stitched) == 3,
   len(stitched))
ck("F6 and nothing is reported as dropped, because nothing was",
   R._take_sheets_dropped() is None)
R._read_upload_df(book(["only"]), "one.xlsx")
ck("F7 a single-sheet workbook notes nothing", R._take_sheets_dropped() is None)
R._read_upload_df(b"Month,Total\nJuly 2026,1\n", "plain.csv")
ck("F8 a CSV notes nothing — it has no sheets to drop", R._take_sheets_dropped() is None)
out = R._sweep_ingest_outcome({"saved": 7, "sheets_dropped": {"note": "NINE TABS UNREAD"}},
                              upload_type="mr_retention")
ck("F9 a successful sweep ingest reports the caveat in its detail",
   out["status"] == "ok" and out["rows_saved"] == 7 and out["detail"] == "NINE TABS UNREAD", out)
out2 = R._sweep_ingest_outcome({"saved": 7}, upload_type="mr_retention")
ck("F10 an ingest with nothing dropped is unchanged — still a clean ✓ with no detail",
   out2["status"] == "ok" and out2["detail"] is None, out2)
both = book(["Sheet1", "Sheet2"], per_sheet_header=True)
a = R._read_excel_all_sheets(both, "x.xlsx"); R._take_sheets_dropped()
b = R._read_upload_df(both, "x.xlsx"); R._take_sheets_dropped()
ck("F11 ★ both doors now answer identically — measured, not asserted from the source",
   list(a.columns) == list(b.columns) and len(a) == len(b), (len(a), len(b)))

print("\n§G  negative controls — the checks can go red")
ck("G1 (control) the two fixture shapes really differ, so F3 and F5 measure two things",
   R._read_upload_df(book(["a", "b"], per_sheet_header=True), "p.xlsx") is not None
   and len(R._read_upload_df(book(["a", "b"]), "q.xlsx")) == 2)
R._take_sheets_dropped()
ck("G2 (control) the sentence really changes with the count",
   xt.sheets_dropped_note("k", ["a"]) != xt.sheets_dropped_note("k", ["a", "b"]))
ck("G3 (control) §B8's needle would FIND a hand-written sentence: it finds the one in this file",
   "were not imported" in pathlib.Path(__file__).read_text(encoding="utf-8"))
ck("G4 (control) §C6's AST sweep really can tell the keyword is ABSENT: the mapped door passes none",
   not [k for c in ast.walk(FNS["_read_upload_df"]) if isinstance(c, ast.Call)
        for k in (c.keywords or []) if k.arg == "sheet_name"])
ck("G5 (control) §A2's needles are real needles — they FIND the read in the reader that has one",
   "_xlsx_read(" in src("_read_excel_all_sheets"))
ck("G6 (control) the drop really is invisible without the recorder: per-sheet-header tabs return the "
   "same one-row frame whether there are two of them or one",
   len(R._read_upload_df(book(["a", "b"], per_sheet_header=True), "x.xlsx"))
   == len(R._read_upload_df(book(["a"], per_sheet_header=True), "y.xlsx")))
R._take_sheets_dropped()

print("\n%d passed, %d failed" % (P, F))
raise SystemExit(1 if F else 0)
