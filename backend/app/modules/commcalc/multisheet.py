"""Multi-sheet workbook stitching — PURE helpers (stdlib only, DB-free, pandas-free).

WHY (owner incident 2026-09-01, "LuxeLink sales feed frozen at 08-30"): B2B Soft's scheduled
'My Sales Transaction Details (Legacy)' export SPLITS across continuation worksheets once the
month-to-date file outgrows one sheet (each continuation sheet repeats the same header row).
The generic upload path parsed only the FIRST sheet (`pd.read_excel(..)` default), so every
hourly email parsed to the identical ~24k rows ending mid-08-30 while the real file kept
growing — days 08-31+ lived on sheet 2 and were silently dropped. These helpers decide, from
HEADERS ALONE, which extra sheets are continuations of the first (same columns) and which rows
are repeated header echoes, so the router can concatenate exactly the right sheets. Pure so
`harness_multisheet_ingest.py` proves the rules without pandas in the container.

Registered in docs/SYSTEM_DATA_FLOW_INDEX.md §2 (universal upload).
"""

__all__ = ["norm_header", "same_header", "continuation_sheet_names", "is_header_echo",
           "entity_sheet_names", "stack_entity_sheets"]


def norm_header(cols):
    """Normalize a header row for comparison: str(), strip, case preserved (b2bsoft is
    consistent about case; preserving it keeps 'Store' vs 'store' visible in audits)."""
    return tuple(str(c).strip() for c in cols)


def same_header(cols_a, cols_b):
    """True when two sheets carry the SAME header — same names in the same order after
    normalization. Order matters: a summary sheet that merely reuses some column names in a
    different layout must NOT be concatenated into the detail data."""
    a, b = norm_header(cols_a), norm_header(cols_b)
    return len(a) == len(b) and a == b


def continuation_sheet_names(primary_cols, other_sheets):
    """Which extra sheets continue the first sheet's data?

    `other_sheets`: iterable of (sheet_name, header_cols) for every sheet AFTER the first,
    in workbook order. Returns the names whose header matches the primary sheet's header —
    those are continuation pages of the same export. Sheets with different headers (summary
    tabs, notes) are excluded, preserving the old single-sheet behavior for them.
    """
    primary = norm_header(primary_cols)
    return [name for name, cols in other_sheets
            if len(norm_header(cols)) == len(primary) and norm_header(cols) == primary]


# ── A WORKBOOK SPLIT BY ENTITY, NOT BY LENGTH (§COMMCALC-07.12, measured 2027-01-02) ─────────────
# The split above is by LENGTH: the same table continued, so the headers match exactly. A carrier's
# retention workbook splits by ENTITY instead — one tab per selling location, each tab's FIRST column
# headed with that location's own account number and its rows keyed by month. Measured on two real
# workbooks: 20 tabs, and in every one of them columns 2..N are byte-identical
# ("Total Activations", "Port In Mix", "2MR".."12MR") while column 1 differs — it is the account
# number on one workbook and the literal "Sheet 1" on the other, which is why the TAB NAME is the only
# reliable link from a tab to its location.
#
# These tabs are correctly NOT continuation pages: stacking them raw would give one column per tab
# instead of one month column. They are stackable only once the tenant DECLARES what the tab name is
# and what the first column holds — a required argument with no house default, because those are the
# tenant's own words (OWNER DIRECTIVE 2026-10-30). Nothing declared means nothing stacked, and the
# reader says which tabs it left (§COMMCALC-07.10).


def entity_sheet_names(primary_cols, other_sheets):
    """Which extra sheets are the SAME table for a different entity?

    Same shape of argument as `continuation_sheet_names`, and the same kind of answer — but the
    comparison ignores the FIRST column, because that is where a per-entity export writes the
    entity's own label. Every other column must match exactly, in order, so a summary tab is still
    excluded: this is a narrower tolerance, not a looser rule.

    A one-column sheet can never qualify — with the first column ignored there would be nothing left
    to compare, and every such tab would match every other.
    """
    primary = norm_header(primary_cols)
    if len(primary) < 2:
        return []
    out = []
    for name, cols in other_sheets:
        c = norm_header(cols)
        if len(c) == len(primary) and c[1:] == primary[1:]:
            out.append(name)
    return out


def stack_entity_sheets(sheets, *, entity_header, row_key_header):
    """Fold per-entity tabs into ONE table of rows, keyed by the entity AND the row key.

    `sheets` is an iterable of (sheet_name, header_cols, rows) in workbook order, where `rows` is a
    list of cell lists. Both header arguments are REQUIRED KEYWORDS and must be non-empty: they are
    the tenant's own column names, and a caller that has not asked the tenant must not be able to
    answer (OWNER DIRECTIVE 2026-10-30). Returns (header, rows).

    The entity is the SHEET NAME, never the first column's header — a tab whose first cell reads
    "Sheet 1" still knows which location it is, and migration 1187's own note says a tab name is not
    something an upload can be trusted to READ. So it is not trusted: it is carried into a declared
    column, where the mapping and the report's own account resolution judge it like any other value.

    A row shorter than the header is padded and a longer one is cut to the header, because a trailing
    blank cell is not a missing column; a row with no cell in the row-key position is dropped, since a
    month-less retention row names no month and a plausible-looking blank is worse than an absence.
    """
    eh = str(entity_header or "").strip()
    rk = str(row_key_header or "").strip()
    if not eh or not rk:
        raise ValueError("stack_entity_sheets needs both declared column names")
    header, out = None, []
    for name, cols, rows in sheets:
        c = norm_header(cols)
        if len(c) < 2:
            continue
        if header is None:
            header = (eh, rk) + tuple(c[1:])
        width = len(c)
        for row in rows or ():
            vals = list(row)[:width] + [""] * max(0, width - len(list(row)))
            if str(vals[0] if vals else "").strip() == "":
                continue
            if is_header_echo(vals, c):
                continue
            out.append([str(name), vals[0]] + vals[1:])
    return (header or ()), out


def is_header_echo(row_values, header_cols):
    """True when a DATA row is actually the header repeated mid-data (paged report exports
    re-print the column names). A row is an echo only when EVERY non-empty cell equals its
    own column name and at least two cells are non-empty — so a legitimate record that
    happens to contain one column-name string (e.g. a product literally named 'Store') is
    never dropped, and a fully blank row is not an echo (blank rows are someone else's rule).
    """
    header = norm_header(header_cols)
    vals = [str(v).strip() if v is not None else "" for v in row_values]
    if len(vals) != len(header):
        return False
    non_empty = [(v, h) for v, h in zip(vals, header) if v != "" and v.lower() != "nan"]
    if len(non_empty) < 2:
        return False
    return all(v == h for v, h in non_empty)
