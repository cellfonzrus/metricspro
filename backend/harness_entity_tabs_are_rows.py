"""§COMMCALC-07.12 — A WORKBOOK SPLIT ONE TAB PER ENTITY BECOMES ROWS, ON THE TENANT'S DECLARATION.

THE SHAPE, MEASURED ON TWO REAL CARRIER WORKBOOKS (2027-01-02). 20 tabs between them, one per selling
location. In every tab, columns 2..N are byte-identical ("Total Activations", "Port In Mix",
"2MR".."12MR") and column 1 differs: in one workbook it is the account number, in the other the
literal "Sheet 1". So the TAB NAME is the only reliable link from a tab to its location, and each
tab's rows are keyed by a month name in that first column.

TWO DEFECTS, NOT ONE, AND THE SECOND IS WORSE.
 (a) Where the first cells differ the tabs are not continuation pages, so only the first tab imported
     — 7 rows of 70 (fixed as far as SAYING so in §COMMCALC-07.10).
 (b) ★ Where every tab's first cell reads the SAME literal ("Sheet 1"), the headers match EXACTLY, so
     all ten tabs stitched as continuation pages and 81 rows LANDED — with no column saying which
     location any row belonged to. Data that lands wrong is worse than data that does not land, and
     nothing in either path could tell the two workbooks apart.

THE DECLARATION IS REQUIRED, WITH NO HOUSE DEFAULT. What the tab name means and what the first column
holds are the TENANT'S OWN WORDS (OWNER DIRECTIVE 2026-10-30), so they arrive as a required argument
read from that tenant's own mapping rows. Nothing declared means nothing stacked: the workbook is read
exactly as it is read today and the unread tabs are reported. Half a declaration stacks nothing.

AND THE GAP IT EXPOSED. Stacking makes every tab's Grand Total row a row, and its identity column is
PRESENT (the tab name), so the footer rule cannot see it. A row missing a required field is not a row:
it is set aside and COUNTED with its columns named, before the insert — §COMMCALC-97's principle
("the database is the right LAST line of defence and the wrong first one") on every required column.
"""
import ast
import inspect
import io
import pathlib

import openpyxl

from app.modules.commcalc import column_mapping as cm
from app.modules.commcalc import multisheet as ms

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


def book(tabs, first_header="per_tab", months=("July 2026", "August 2026"), total=True):
    """A per-entity workbook. first_header 'per_tab' heads column 1 with the tab's own name (one real
    carrier shape); 'same' heads every tab with one literal (the OTHER real shape, the one that
    stitched silently)."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for t in tabs:
        ws = wb.create_sheet(title=str(t))
        ws.append([str(t) if first_header == "per_tab" else "Sheet 1", "Total Activations", "2MR"])
        for i, m in enumerate(months):
            ws.append([m, 10 + i, 0.5])
        if total:
            ws.append(["Grand Total", 20 + len(months), 0.5])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


print("\n§A  the shape test is a PURE rule, narrower than a looser one")
ck("A1 a tab matching from the SECOND column on is the same table for another entity",
   ms.entity_sheet_names(["170078", "Total", "2MR"],
                         [("170085", ["170085", "Total", "2MR"])]) == ["170085"])
ck("A2 a summary tab is still excluded — this is a narrower tolerance, not a looser rule",
   ms.entity_sheet_names(["170078", "Total", "2MR"], [("Summary", ["Note", "Value"])]) == [])
ck("A3 a tab differing in a LATER column is excluded, so a different report in the same file is not "
   "folded in",
   ms.entity_sheet_names(["a", "Total", "2MR"], [("b", ["b", "Total", "3MR"])]) == [])
ck("A4 column ORDER still matters",
   ms.entity_sheet_names(["a", "Total", "2MR"], [("b", ["b", "2MR", "Total"])]) == [])
ck("A5 a ONE-column sheet can never qualify: with column 1 ignored there is nothing left to compare "
   "and every such tab would match every other",
   ms.entity_sheet_names(["a"], [("b", ["b"])]) == [])
ck("A6 identical headers qualify too — that is defect (b), where tabs stitched with no entity at all",
   ms.entity_sheet_names(["Sheet 1", "Total"], [("x", ["Sheet 1", "Total"])]) == ["x"])

print("\n§B  the stack carries the TAB NAME, and both column names are required")
hdr, rows = ms.stack_entity_sheets(
    [("170078", ["170078", "Total", "2MR"], [["July 2026", "59", "0.79"]]),
     ("170085", ["Sheet 1", "Total", "2MR"], [["July 2026", "68", "0.86"]])],
    entity_header="Account ID", row_key_header="Month")
ck("B1 the declared names head the first two columns", hdr[:2] == ("Account ID", "Month"), hdr)
ck("B2 the rest of the header is the tab's own, unchanged", hdr[2:] == ("Total", "2MR"), hdr)
ck("B3 ★ the entity is the SHEET NAME, never the first column's header — a tab whose first cell reads "
   "'Sheet 1' still knows which location it is",
   [r[0] for r in rows] == ["170078", "170085"], rows)
ck("B4 the first column's VALUE is kept as the row key", [r[1] for r in rows] == ["July 2026"] * 2)
for bad in ({"entity_header": "", "row_key_header": "Month"},
            {"entity_header": "Account ID", "row_key_header": ""},
            {"entity_header": None, "row_key_header": None}):
    try:
        ms.stack_entity_sheets([("a", ["a", "b"], [])], **bad)
        ck("B5 half a declaration raises rather than stacking (%r)" % bad, False)
    except ValueError:
        ck("B5 half a declaration raises rather than stacking (%s)"
           % ("entity" if not bad["entity_header"] else "row key"), True)
_h, _r = ms.stack_entity_sheets([("a", ["a", "T"], [["July 2026", "1"], ["", "2"], ["a", "T"]])],
                                entity_header="E", row_key_header="K")
ck("B6 a row with no row key is dropped — a month-less retention row names no month, and a "
   "plausible-looking blank is worse than an absence", len(_r) == 1, _r)
ck("B7 a repeated header row is dropped through the EXISTING echo rule, not a second one",
   "is_header_echo" in inspect.getsource(ms.stack_entity_sheets))
_h2, _r2 = ms.stack_entity_sheets([("a", ["a", "T", "U"], [["July 2026", "1"]])],
                                  entity_header="E", row_key_header="K")
ck("B8 a short row is padded rather than dropped — a trailing blank cell is not a missing column",
   len(_r2) == 1 and len(_r2[0]) == len(_h2), (_h2, _r2))

print("\n§C  the router reads the declaration and never invents one")
_S = src("_stack_entity_sheets_frame")
ck("C1 the SHAPE test is the pure rule, dereferenced", "multisheet.entity_sheet_names(" in _S)
ck("C2 the stack itself is the pure rule, dereferenced", "multisheet.stack_entity_sheets(" in _S)
ck("C3 the declared names are passed through, never defaulted here",
   'stacking["entity_header"]' in _S and 'stacking["row_key_header"]' in _S)
ck("C4 a workbook that is NOT this shape returns None, so a declaration is permission to stack this "
   "shape and never an instruction to stack whatever arrived",
   "if not kept:" in _S and "return None" in _S)
_R = src("_read_excel_all_sheets")
ck("C5 the reader does nothing at all unless BOTH names are declared",
   'stacking.get("entity_header") and stacking.get("row_key_header")' in _R)
ck("C6 and what it stacked is put on the record", "_note_sheets_stacked(" in _S)
_B = src("_custom_report_binding")
ck("C7 the declaration is read from the tenant's OWN mapping rows, beside the dataset binding that "
   "already lives there — no second table and no second read",
   "SHEET_ENTITY_SENTINEL" in _B and "SHEET_ROW_KEY_SENTINEL" in _B)
ck("C8 BOTH or NEITHER: half a rule is not a rule",
   'if (ent and rk) else None' in _B)
ck("C9 an absent declaration degrades to None rather than to a guess",
   '"stacking": None' in _B)
_I = src("_ingest_custom_report")
ck("C10 the sweep's own door reads it BEFORE the file, because the answer has to reach the READ",
   _I.index("_custom_report_binding(") < _I.index("_read_upload_df("))
ck("C11 and the binding below reuses that one read instead of asking twice",
   "binding = _binding" in _I)

print("\n§D  a row missing a required field is not a row")
ORG = "00000000-0000-0000-0000-000000000001"
rows = [{"org_id": ORG, "account_id": "1", "activation_year": "2026", "activation_month": "7",
         "total_activations": "5"},
        {"org_id": ORG, "account_id": "1", "activation_year": "", "activation_month": "",
         "total_activations": "99"}]
kept, aside, cols = cm.split_incomplete_rows(rows, "mr_retention", None, None, {"org_id": ORG})
ck("D1 the incomplete row is set aside", len(kept) == 1 and len(aside) == 1, (len(kept), len(aside)))
ck("D2 and the COLUMNS are named, which the database never does",
   cols == ["activation_month", "activation_year"], cols)
ck("D3 a field the CALLER supplies is never the row's to carry",
   "f not in keys" in inspect.getsource(cm.split_incomplete_rows))
ck("D4 which fields are required is the REPORT'S declaration, never a list here",
   "required_fields(" in inspect.getsource(cm.split_incomplete_rows))
ck("D5 a report declaring nothing required sets nothing aside",
   cm.split_incomplete_rows(rows, "__no_such_report__", None, None)[1] == [])
ck("D6 it is a SET-ASIDE that is COUNTED, not a silent drop: the router reports the number and the "
   "columns", '"incomplete_rows": incomplete_rows' in src("_ingest_mapped_df")
   and '"incomplete_columns": _incomplete_cols' in src("_ingest_mapped_df"))
ck("D7 …and says so in the sentence the operator reads",
   "a row missing a required field is not a row" in src("_ingest_mapped_df"))
ck("D8 it runs BEFORE the insert, not after a 23502",
   src("_ingest_mapped_df").index("split_incomplete_rows")
   < src("_ingest_mapped_df").index("def _chunk") if "def _chunk" in src("_ingest_mapped_df")
   else "split_incomplete_rows" in src("_ingest_mapped_df"))

print("\n§E  the month in one cell becomes a year and a month, without dating what nobody stated")
ck("E1 'July 2026' answers both", (cm.apply_transform("July 2026", "period_year"),
                                   cm.apply_transform("July 2026", "period_month")) == ("2026", "7"))
ck("E2 an abbreviated spelling answers too, because the one home already accepts it",
   cm.apply_transform("Sept 2026", "period_month") == "9")
ck("E3 the numeric spelling answers too", cm.apply_transform("2026-08", "period_month") == "8")
ck("E4 ★ a month with NO YEAR answers no year (§CORE-66) — a guessed year is the defect that section "
   "exists for", cm.apply_transform("october", "period_year") == ""
   and cm.apply_transform("october", "period_month") == "10")
ck("E5 rubbish answers nothing at all, in both",
   cm.apply_transform("rubbish", "period_year") == "" and cm.apply_transform("", "period_month") == "")
ck("E6 the parsing RULE is dereferenced from the canonical parser, not re-derived",
   "parse_period" in inspect.getsource(cm._t_period_year)
   and "_period" in inspect.getsource(cm._t_period_year))
ck("E7 both are registered where every mapped feed can reach them",
   cm.TRANSFORMS.get("period_year") and cm.TRANSFORMS.get("period_month"))

print("\n§F  it fires on the real shapes, measured end to end")
import app.modules.commcalc.router as R        # noqa: E402  (after the text checks, on purpose)

DECL = {"entity_header": "Account ID", "row_key_header": "Month"}
R._XLSX_REPAIR.sheets = None
per_tab = book(["170078", "170085", "170075"])
plain = R._read_upload_df(per_tab, "mr.xlsx"); R._take_sheets_dropped()
stacked = R._read_upload_df(per_tab, "mr.xlsx", DECL)
note = R._take_sheets_dropped()
ck("F1 undeclared, the workbook reads as it does today — one tab", len(plain) == 3, len(plain))
ck("F2 declared, every tab becomes rows", len(stacked) == 9, len(stacked))
ck("F3 and each row names its own location",
   sorted(set(stacked["Account ID"])) == ["170075", "170078", "170085"], list(stacked.columns))
ck("F4 the stack is on the record, and says the tab name was carried",
   note and note.get("stacked") and "tab name" in note["note"], note)
R._XLSX_REPAIR.sheets = None
same = book(["168872", "168873"], first_header="same")
st2 = R._read_upload_df(same, "nova.xlsx", DECL); R._take_sheets_dropped()
ck("F5 ★ defect (b): tabs that stitched with NO entity column now each name their own location",
   len(st2) == 6 and sorted(set(st2["Account ID"])) == ["168872", "168873"], list(st2.columns))
R._XLSX_REPAIR.sheets = None
one = book(["only"])
ck("F6 a single-tab workbook is unchanged even when declared",
   len(R._read_upload_df(one, "one.xlsx", DECL)) == 3)
R._take_sheets_dropped()
wb = openpyxl.Workbook(); wb.remove(wb.active)
ws = wb.create_sheet(title="Data"); ws.append(["Month", "Total"]); ws.append(["July 2026", 1])
ws = wb.create_sheet(title="Notes"); ws.append(["Note"]); ws.append(["ask the carrier"])
buf = io.BytesIO(); wb.save(buf)
R._XLSX_REPAIR.sheets = None
ck("F7 a workbook whose other tab is NOT this shape is not stacked, and the unread tab is still "
   "reported (§COMMCALC-07.10)", len(R._read_upload_df(buf.getvalue(), "x.xlsx", DECL)) == 1)
_n = R._take_sheets_dropped()
ck("F8 …as a DROP, not as a stack", _n and not _n.get("stacked"), _n)

print("\n§G  every tenant's own shape, and no tenant's words in another's read")
shapes = {
    # (tenant shape): (tabs, first-column style, the words THAT tenant declares)
    "accounts/months": (["170078", "170085"], "per_tab", {"entity_header": "Account ID",
                                                          "row_key_header": "Month"}),
    "one literal/months": (["168872", "168873"], "same", {"entity_header": "Sub Agent ID",
                                                          "row_key_header": "Activation Month"}),
    "other words again": (["A", "B", "C"], "per_tab", {"entity_header": "Store", "row_key_header": "Week"}),
}
for name, (tabs, style, decl) in shapes.items():
    R._XLSX_REPAIR.sheets = None
    df = R._read_upload_df(book(tabs, first_header=style), "f.xlsx", decl)
    R._take_sheets_dropped()
    ck("G1 %s: stacked under ITS OWN declared column names" % name,
       list(df.columns)[:2] == [decl["entity_header"], decl["row_key_header"]]
       and len(df) == 3 * len(tabs), (list(df.columns)[:2], len(df)))
other = shapes["accounts/months"][2]
R._XLSX_REPAIR.sheets = None
df = R._read_upload_df(book(["A", "B"]), "f.xlsx", shapes["other words again"][2])
R._take_sheets_dropped()
ck("G2 ★ one tenant's words never appear in another's read: nothing named 'Account ID' is produced "
   "for the tenant that declared 'Store'",
   other["entity_header"] not in list(df.columns), list(df.columns))
ck("G3 and a tenant that declared NOTHING gets no entity column at all, not another tenant's",
   "Account ID" not in list(R._read_upload_df(book(["A", "B"]), "f.xlsx").columns))
R._take_sheets_dropped()

print("\n§I  a period-less mapped feed must prove its slice, or its replace is org-wide")
# WHY THIS IS A RATCHET AND NOT A ONE-LINE ASSERTION. The mapped ingest deletes before it inserts,
# scoped by org AND period. A table with NO period column therefore narrows to the ORG ALONE — and
# where two companies feed one org, the file covering one clears the other's rows and reports a clean
# success. That is the 2026-09-02 two-portal incident (raw_ma_commission August 824 -> 364). The
# defence is `ingest_slice.INGEST_PARTITION`, so every such feed needs an entry in it.
from app.modules.commcalc import data_lineage_registry as _dlr     # noqa: E402
from app.modules.commcalc import ingest_slice as _isl              # noqa: E402

_NO_MONTH = set(getattr(_dlr, "NO_MONTH_COLUMN_REASONS", {}) or {})
_MAPPED = set(cm.TABLE_MAP.values())
_EXPOSED = sorted((_NO_MONTH & _MAPPED) - set(_isl.INGEST_PARTITION))
# SHRINK-ONLY, and every name here is REPORTED rather than excused. raw_epay_daily_tx was found by
# this check on the day it was written: it is a period-less mapped feed with no partition, so its
# replace is org-wide today. Whether that is a live exposure depends on whether two sources feed it
# for one org, which has NOT been measured — so it is named here and reported, never quietly fixed
# by code that would narrow its delete on a guess. Removing a name requires measuring it.
_ALLOWED = ["raw_epay_daily_tx"]
ck("I1 no NEW period-less mapped feed lands without a provable slice (allowed, shrink-only: %s)"
   % ", ".join(_ALLOWED), set(_EXPOSED) <= set(_ALLOWED), _EXPOSED)
ck("I2 the allowance is not stale — every name in it is still a period-less mapped feed",
   all(a in (_NO_MONTH & _MAPPED) for a in _ALLOWED),
   [a for a in _ALLOWED if a not in (_NO_MONTH & _MAPPED)])
ck("I3 this feed itself declares one", "raw_mr_retention" in _isl.INGEST_PARTITION)
_spec = _isl.INGEST_PARTITION.get("raw_mr_retention") or {}
ck("I4 …partitioned by the ACCOUNT the tab name carries", _spec.get("partition") == "account_id")
ck("I5 …with no date dimension, because the sheet is a full restatement per location",
   _spec.get("date") is None)
_rows = [{"account_id": "170078"}, {"account_id": "170085"}]
_sc = _isl.replace_scope("raw_mr_retention", _rows)
ck("I6 the slice it proves is the accounts in the file and nothing else",
   _sc and _sc["values"] == ["170078", "170085"] and _sc["date_col"] is None, _sc)
ck("I7 ★ one blank account and the slice is NOT provable — the legacy wide delete stands rather "
   "than a narrowing on a guess",
   _isl.replace_scope("raw_mr_retention", _rows + [{"account_id": ""}]) is None)


class _Q:
    def __init__(self):
        self.f = []

    def in_(self, c, v):
        self.f.append(("in", c, len(v)))
        return self

    def gte(self, c, v):
        self.f.append(("gte", c, v))
        return self

    def lte(self, c, v):
        self.f.append(("lte", c, v))
        return self


ck("I8 a dateless scope adds the entity filter ALONE — a filter on a column the table lacks would "
   "make the store refuse the delete, and a refused delete there is a failed import",
   _isl.apply_scope(_Q(), _sc).f == [("in", "account_id", 2)], _isl.apply_scope(_Q(), _sc).f)
_dated = _isl.replace_scope("raw_ma_daily_tx", [{"account_id": "1", "tx_date": "2026-07-01"},
                                                {"account_id": "1", "tx_date": "2026-07-09"}])
ck("I9 (control) a DATED partition still gets its date filters, so §I8 measures the new shape rather "
   "than a filter that stopped working",
   [t[0] for t in _isl.apply_scope(_Q(), _dated).f] == ["in", "gte", "lte"],
   _isl.apply_scope(_Q(), _dated).f)

print("\n§H  negative controls — the checks can go red")
def _a1(payload):
    wb = openpyxl.load_workbook(io.BytesIO(payload), read_only=True)
    v = wb[wb.sheetnames[0]]["A1"].value
    wb.close()
    return str(v)


ck("H1 (control) the two fixture shapes really differ in column 1, so F2 and F5 measure two things "
   "rather than the same thing twice — asked of the CELL, not of the zip's bytes",
   _a1(book(["a"])) == "a" and _a1(book(["a"], first_header="same")) == "Sheet 1",
   (_a1(book(["a"])), _a1(book(["a"], first_header="same"))))
ck("H2 (control) the pure shape test really can say NO: a summary tab answers []",
   ms.entity_sheet_names(["a", "T"], [("s", ["x"])]) == [])
ck("H3 (control) §D's set-aside really can keep everything: a complete row set is untouched",
   len(cm.split_incomplete_rows(rows[:1], "mr_retention", None, None, {"org_id": ORG})[0]) == 1)
ck("H4 (control) §E4's needle is real — the same call DOES answer a year when one is stated",
   cm.apply_transform("october 2026", "period_year") == "2026")
ck("H5 (control) the recorder really distinguishes a stack from a drop: both set the same "
   "thread-local, and only one carries `stacked`",
   "stacked" in src("_note_sheets_stacked") and "stacked" not in src("_note_sheets_dropped"))
ck("H6 (control) without a declaration the router really cannot stack: the frame helper is never "
   "reached", "if stacking and" in _R)

print("\n%d passed, %d failed" % (P, F))
raise SystemExit(1 if F else 0)
