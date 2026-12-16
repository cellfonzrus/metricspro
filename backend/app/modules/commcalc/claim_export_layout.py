"""THE CARRIER'S OWN COLUMNS — an OUTBOUND layout for the claim file we send them.

OWNER ASK 2026-12-16, verbatim: *"an option to upload the carrier format should be provided so the
report is exported as per the columns laid out in the carrier file."*

Index §COMMCALC-133. PURE, stdlib only.

★ THE DUPLICATE CHECK, AND WHY THERE IS NO NEW TABLE (build gate, stated here and in the PR)
────────────────────────────────────────────────────────────────────────────────────────────
`commcalc.column_mapping` (mig `042`) is already this platform's one home for *"which column of a
file carries which of our fields"*, as DATA, per (org, report, carrier), with a transform per column
and a priority. It was built INBOUND — a carrier's spreadsheet header feeding one of our fields — and
an outbound claim layout is the SAME fact read the other way: our field, under the carrier's own
column heading, in the carrier's own column order.

Migration `1006` already settled the precedent for this exact question. Asked to make an amount
column's sign declarable, it put the fact on `column_mapping` and wrote down why: *"It is a fact
about ONE COLUMN OF ONE FILE — the same thing commcalc.column_mapping already records for every other
column."* A second table here would be the sibling derivation the index rules forbid, and the two
would drift the moment a carrier renamed a column.

SO THE LAYOUT IS `column_mapping` ROWS UNDER ONE RESERVED REPORT KEY:

    report_key    `carrier_claim_export` (this module's `REPORT_KEY`, registered in
                  `column_mapping.TARGET_FIELDS` so the existing wizard, the suggester and the
                  readiness matrix all serve it with no new machinery)
    carrier_id    which carrier's layout this is — the column the inbound side already uses for
                  exactly that, so one org can hold one layout per carrier and no code branches
    target_field  OUR canonical claim field (`CLAIM_FIELDS` below)
    source_header THE CARRIER'S OWN COLUMN HEADING, verbatim from their file
    priority      the COLUMN ORDER in the exported file
    transform     how the value is written out

The ONE thing the inbound key cannot hold is a carrier column we have NO value for, because the
unique index is keyed on `target_field` and such a column has none. It is not dropped — the file must
carry the carrier's columns as they laid them out — so it is stored under `UNMAPPED_PREFIX` + the
heading, which keeps the key unique, is a DECLARED spelling rather than an accident, and renders as an
empty column that the surface NAMES in words. `harness_claim_export_layout.py` §D fails the build if
a second prefix appears or if such a column is silently dropped.

★ NO SAMPLE FILE HAS BEEN SUPPLIED, AND THAT IS STATED RATHER THAN GUESSED AT. The owner was asked
for the carrier's claim-file layout and has not sent one. So this ships the UPLOAD SLOT plus
`DEFAULT_LAYOUT` — our own columns, in a sensible order — and every surface says which of the two it
is rendering (`BASIS_DECLARED` / `BASIS_DEFAULT`). A default layout presented as the carrier's format
is how a file gets rejected at the other end with nobody able to say why.

★ WHY THE DEFAULT IS ALLOWED HERE. The 2026-10-30 directive bans a default that is really one
tenant's VOCABULARY. `DEFAULT_LAYOUT` is not a tenant's vocabulary: every heading in it is OUR OWN
field name, and the basis flag makes it impossible to mistake for a carrier's. The moment a carrier's
file is uploaded, the declaration wins outright.

RULE TWO: no carrier, tenant or product name appears in this file.

💰 MOVES NO MONEY. It arranges figures somebody else computed into columns.
"""
from __future__ import annotations

#: THE reserved report key. One spelling, here, dereferenced by the router and the harness.
REPORT_KEY = "carrier_claim_export"

#: A carrier column we hold no value for. DECLARED, never improvised; see the docstring.
UNMAPPED_PREFIX = "unmapped:"

#: Which layout a surface is rendering. Two words, so nobody coins a third.
BASIS_DECLARED = "declared"
BASIS_DEFAULT = "default"

BASIS_SENTENCES = {
    BASIS_DECLARED: "These are the carrier's own columns, from the claim file uploaded for them.",
    BASIS_DEFAULT: "No carrier claim file has been uploaded for this carrier, so this export uses "
                   "our own column names in a sensible order. It is NOT the carrier's format — "
                   "upload their claim file and the export comes out in their columns.",
}

#: OUR canonical claim fields. These are the PLATFORM's own words for what a claim line contains, not
#: any carrier's, which is why they may be spelled here. The tuple shape is
#: `column_mapping.TARGET_FIELDS`' own: (field, label, transform, required, default header, aliases).
CLAIM_FIELDS = (
    ("claim_period", "Claim period", "text", True, "Claim Period", ["Period", "Month"]),
    ("mdn", "Phone number", "mdn", True, "Phone Number", ["MDN", "Subscriber Number"]),
    ("imei", "Device serial", "text", False, "IMEI", ["Device Serial", "Serial"]),
    ("subscriber_id", "Subscriber ID", "text", False, "Subscriber ID", ["Account Number"]),
    ("store_code", "Store code", "text", False, "Store Code", ["Dealer Code", "Location Code"]),
    ("store_address", "Store", "text", False, "Store", ["Location", "Dealer"]),
    ("activation_period", "Activation month", "text", False, "Activation Month", ["Activated"]),
    ("months_claimed", "Months claimed", "text", True, "Months Claimed", ["Month Of Life"]),
    ("claim_amount", "Amount claimed", "number", True, "Amount Claimed", ["Claim Amount", "Amount"]),
    ("claim_reason", "Reason", "text", False, "Reason", ["Dispute Reason", "Notes"]),
    ("verified_by", "Checked by", "text", False, "Checked By", ["Verified By"]),
    ("verified_at", "Checked on", "text", False, "Checked On", ["Verified On"]),
)

#: The default order, derived from `CLAIM_FIELDS` so it can never disagree with it.
DEFAULT_LAYOUT = tuple(
    {"header": default_header, "target_field": field, "transform": transform,
     "order": (i + 1) * 10, "mapped": True}
    for i, (field, _label, transform, _req, default_header, _aliases) in enumerate(CLAIM_FIELDS))

#: The fields a claim line must carry for the file to mean anything. A layout missing one of these is
#: EXPORTED ANYWAY and the omission is NAMED — refusing the export would leave the user with nothing
#: and no explanation, which is worse than a file they can see is short a column.
REQUIRED_FIELDS = tuple(f for f, _l, _t, req, _d, _a in CLAIM_FIELDS if req)


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def is_unmapped_field(target_field) -> bool:
    """PURE. Is this stored `target_field` a carrier column we hold no value for?"""
    return _s(target_field).startswith(UNMAPPED_PREFIX)


def unmapped_field_for(header) -> str:
    """PURE. The stored `target_field` for a carrier column with no source of ours."""
    return UNMAPPED_PREFIX + _s(header)


def layout_from_rules(rules):
    """PURE. `column_mapping` rows for `REPORT_KEY` -> the ordered columns of the export.

    Ordered by the stored `priority`, then by the heading, so a layout uploaded in one go keeps the
    carrier's own column order and two columns that tie are still deterministic.
    """
    cols = []
    for r in rules or ():
        if not isinstance(r, dict):
            continue
        header = _s(r.get("source_header"))
        field = _s(r.get("target_field"))
        if not header or not field:
            continue
        cols.append({
            "header": header,
            "target_field": field,
            "transform": _s(r.get("transform")) or "text",
            "order": r.get("priority", 100),
            "mapped": not is_unmapped_field(field),
        })
    cols.sort(key=lambda c: (c["order"], c["header"]))
    return cols


def resolve_layout(rules):
    """PURE. (columns, basis, sentence, gaps) — the layout to export in, and what it IS.

    `gaps` names the two honest problems a layout can have, and NEITHER blocks the export:
      · `unmapped_headers` — the carrier asks for columns we hold no value for (exported empty).
      · `missing_required` — our own required claim fields that the carrier's layout has no column
        for, so the file cannot carry them. Named, because a claim file missing the amount is going
        to be rejected and the reason should be on OUR screen, not in their reply.
    """
    cols = layout_from_rules(rules)
    if not cols:
        return (list(DEFAULT_LAYOUT), BASIS_DEFAULT, BASIS_SENTENCES[BASIS_DEFAULT],
                {"unmapped_headers": [], "missing_required": []})
    present = {c["target_field"] for c in cols if c["mapped"]}
    return (cols, BASIS_DECLARED, BASIS_SENTENCES[BASIS_DECLARED], {
        "unmapped_headers": [c["header"] for c in cols if not c["mapped"]],
        "missing_required": [f for f in REQUIRED_FIELDS if f not in present],
    })


def rows_for_headers(headers, suggestions=None):
    """PURE. An uploaded claim file's HEADERS -> the `column_mapping` rows to store, in file order.

    `suggestions` is `column_mapping.suggest(...)`'s output — the platform's ONE header-matching
    answer, so this module never matches a header itself and cannot disagree with the inbound side
    about which heading means which field. A heading nothing of ours answers is stored under
    `UNMAPPED_PREFIX`, never dropped: the carrier laid out that column and the file must carry it.

    THE FILE'S OWN ORDER IS THE EXPORT'S ORDER. `priority` is the heading's position, so a layout
    round-trips through the table without anybody re-deciding the order.
    """
    taken: dict[str, str] = {}
    for sug in (suggestions or ()):
        src = _s(sug.get("suggested_source"))
        field = _s(sug.get("target_field"))
        if src and field and src.lower() not in taken:
            taken[src.lower()] = field
    rows, used = [], set()
    for i, raw in enumerate(headers or ()):
        header = _s(raw)
        if not header:
            continue
        field = taken.get(header.lower())
        if not field or field in used:
            field = unmapped_field_for(header)
        else:
            used.add(field)
        transform = next((t for f, _l, t, _r, _d, _a in CLAIM_FIELDS if f == field), "text")
        rows.append({"target_field": field, "source_header": header,
                     "transform": transform, "priority": (i + 1) * 10})
    return rows


def render(items, columns):
    """PURE. Claim items -> rows in the carrier's columns, in their order.

    A column we hold no value for renders as "" — the column is PRESENT and EMPTY, which is a
    different statement from the column being absent, and the one the carrier's parser expects.

    ★ AN UNPRICED CLAIM EXPORTS AS BLANK, NEVER AS 0.00. A claim the declared structure priced
    nothing for carries None, and writing 0.00 into a carrier's amount column would be submitting a
    claim for nothing (§COMMCALC-22). The surface counts those separately so a user knows the file is
    short some lines' amounts before it is sent.
    """
    out = []
    for it in items or ():
        if not isinstance(it, dict):
            continue
        row = {}
        for c in columns or ():
            if not c.get("mapped"):
                row[c["header"]] = ""
                continue
            v = it.get(c["target_field"])
            row[c["header"]] = "" if v is None else v
        out.append(row)
    return out


def export_note(basis, gaps, *, unpriced=0) -> str:
    """PURE. One paragraph a user reads before sending the file. Never empty."""
    parts = [BASIS_SENTENCES.get(basis, BASIS_SENTENCES[BASIS_DEFAULT])]
    g = gaps or {}
    if g.get("missing_required"):
        parts.append("The uploaded layout has no column for: "
                     + ", ".join(g["missing_required"])
                     + ". Those values cannot be sent in this format.")
    if g.get("unmapped_headers"):
        parts.append(str(len(g["unmapped_headers"])) + " column(s) in the carrier's layout have no "
                     "value of ours behind them and are exported empty: "
                     + ", ".join(g["unmapped_headers"][:8]) + ".")
    if unpriced:
        parts.append(str(unpriced) + " claim line(s) have no declared rate behind them, so their "
                     "amount is left BLANK rather than written as 0.00 — a zero there is a claim for "
                     "nothing.")
    return " ".join(parts)
