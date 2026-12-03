"""THE ONE HOME for "what does a line on an external POS report mean in THIS tenant's own declared
vocabulary". PURE — rows in, dicts out; stdlib plus the platform's portal value readers.

THE OWNER'S WORDS (2026-10-12), and the part of them this module answers: *"the reports should be
checked against what the employees declare daily … but i dont wnat them to be hard coded it should be
a design effect"*.

THE CLASS. A portal report arrives as the PORTAL's words — one row per worker per product category
per day, labelled however that vendor labels things. What the business declares at closing is the
TENANT's words, and §76 made those a config registry (`closing/metric_catalog.py`): a tenant adds a
category and every surface picks it up. Joining the two is one question — "which declared category is
this report line?" — and the wrong answers to it are both worse than no answer:

  • SPELL THE CATEGORIES IN CODE. Then the tenant who adds a category tomorrow has no report line, the
    tenant on a different portal has none at all, and the vendor's wording is frozen into the repo.
    This is exactly what the owner's last sentence forbids, and RULE TWO forbids it house-wide.
  • GUESS. A report line that resembles two categories, resolved to the closer one, produces a
    comparison that reads as evidence and is not. A line this module cannot place is REPORTED as
    unmapped — never dropped, never guessed, and never used to invent a category nobody declared.

So the match is resolved in a stated order, and every row carries the BASIS it was matched on, so a
consumer can tell a declared mapping from a text coincidence. The §66 rule applies and is why `basis`
exists at all: a surface that reads a value without reading its basis treats a last-resort placement
as evidence.

THE MATCH LADDER (`match_metric`), best first:
  1. `line_map`   — the tenant SAID this portal line is this category (config: a per-source
                    `portal_calibration.line_map`, edited on the data-source screen). Authoritative.
  2. `label`      — the portal's wording equals a declared category's own label, normalized. This is
                    the "design effect": name the category what the portal calls it and nothing needs
                    mapping at all.
  3. `label_part` — the portal's wording CONTAINS exactly one declared category's label (or the
                    reverse). Accepted only when exactly one candidate matches; two candidates is
                    `ambiguous`, which is an unmapped line with a reason, not a coin toss.
  4. unmatched    — reported with its label and the money it carried, so the admin can map it or add
                    the category. Its figures are NOT silently folded into another category.

A metric key is never invented here. The catalog is the tenant's, built by `closing/metric_catalog`
from the count-field and tender registries; this module only ever points at a key that catalog
already has.

Proof: `backend/harness_pos_report_feed.py`. The value readers (`money`, `iso_date`) are dereferenced
from `merchant_portals` — the platform's existing PURE portal-export readers, proven by
`harness_merchant_portals.py`. An eleventh private money parser is not a thing this repo needs.
"""
import re

from app.modules.commcalc import commission_ledger as _ledger
from app.modules.commcalc.merchant_portals import iso_date, money
# The column-vocabulary MECHANISM lives in ONE home (§COMMCALC-36) and the VOCABULARY lives here.
# `norm`, `map_headers` and `header_score` below are DEREFERENCES of it, kept at their old spellings
# and signatures so every existing caller reads the same code it always did.
from app.modules.commcalc import feed_shape as _fs
from app.modules.commcalc import report_columns as rc

# ── the columns a POS report line can carry ──────────────────────────────────────────────────────
# House defaults. A tenant whose export carries a header we have not seen adds it per source in
# `portal_calibration.column_synonyms` (RULE TWO: config, not a code change). Matching is normalized
# and LONGEST-SYNONYM-FIRST, so "net sales" wins over "sales" on a header containing both.
#
# NOTHING in this table is a category. These are the AXES of a report — when it happened, where, who,
# what the line was called, how many and how much. The categories themselves are never spelled here.
COLUMN_SYNONYMS = {
    "business_date": ("business date", "transaction date", "trans date", "date", "sale date",
                      "activity date", "post date", "day"),
    "store_code": ("store code", "store number", "store no", "store id", "location code",
                   "location number", "center", "center number", "franchise id"),
    "store_label": ("store", "store name", "location", "location name", "branch", "site",
                    "business name", "dba"),
    "employee": ("employee", "employee name", "worker", "worker name", "user", "user name",
                 "cashier", "salesperson", "sales person", "associate", "rep", "clerk", "operator",
                 "team member"),
    "line_label": ("product category", "category", "product", "product name", "item", "item name",
                   "description", "service", "service type", "department", "class", "report line",
                   "type"),
    "units": ("quantity", "qty", "units", "unit", "count", "items", "pieces", "transactions",
              "transaction count", "number of items", "no of items"),
    "amount": ("net sales", "net amount", "extended price", "ext price", "total amount", "amount",
               "sales", "sales amount", "revenue", "total", "line total", "net"),
}

_MONEY_FIELDS = ("amount",)

# The basis strings. A consumer MUST be able to tell a declared mapping from a text coincidence, so
# these are a shared vocabulary, not local prose. `component_is_evidence`'s lesson (index §66), in a
# second place that needed it.
BASIS_LINE_MAP = "line_map"          # the tenant declared this mapping
BASIS_LABEL = "label"                # the portal's wording IS the category's label
BASIS_LABEL_PART = "label_part"      # one-and-only-one containment match
BASIS_UNMATCHED = "unmatched"        # nothing claimed it
BASIS_AMBIGUOUS = "ambiguous"        # two categories could claim it — so neither does
BASES = (BASIS_LINE_MAP, BASIS_LABEL, BASIS_LABEL_PART, BASIS_UNMATCHED, BASIS_AMBIGUOUS)

# Which bases may be read as a tenant-declared fact about this line. An ALLOWLIST, so a basis added
# later reads as NOT declared until somebody rules on it — the §66 shape, deliberately.
DECLARED_BASES = (BASIS_LINE_MAP, BASIS_LABEL)


def basis_is_declared(basis) -> bool:
    """Did the tenant SAY this line is this category (as opposed to the text happening to match)?"""
    return str(basis or "") in DECLARED_BASES


# ── A LINE NO CATEGORY CLAIMED IS STILL A SALE ───────────────────────────────────────────────────
# Owner 2026-11-17, choosing "Whole day's revenue counts": money we could not classify still happened.
#
# So an unclassified line is now EMITTED as a row, at the landing grain — the day it happened, the store
# it happened in, the person who rang it — carrying no metric key. Before this it existed only in the
# label-keyed `unmapped` bag below, which is the admin's mapping worklist and has no date on it, so
# $22,653.31 of a live tenant's October could not be attributed to any day at all.
#
# THE KEY IS EMPTY, AND THAT IS THE HONEST SPELLING, not a sentinel standing in for a real category.
# `metric_key` is the category this line was matched to; nothing matched it; the absence is the fact.
# It is named here so no caller spells the emptiness itself, and because every existing reader of
# these rows already skips a row whose key is blank — `metric_authority.lines_from_feed`,
# `excluded_from_feed` and `declared_feed_recon`'s catalog lookup all guard it — so an unclassified row
# is inert everywhere that asks a per-CATEGORY question, which is exactly what it should be.
#
# WHAT IT MAY NEVER DO is pay a category. `lines_from_feed` carries no unclassified row, so no per_unit
# or percent-of-amount rule can ever be paid by money nobody classified. Only the WHOLE DAY's
# revenue may include it, and only where the tenant has declared that it does
# (`commcalc/revenue_scope.py`).
UNCLASSIFIED_KEY = ""


def is_unclassified(row) -> bool:
    """Is this row money that no declared category claimed? PURE."""
    return not str((row or {}).get("metric_key") or "").strip()


# ── HOW MANY did this line do (owner 2026-11-17: *"each transaction is qty 1"*) ──────────────────
# A portal that publishes an AGGREGATE carries its own quantity column; a POS that exports one row
# per sale LINE carries none, and `_units` read an absent cell as 0 — so every parcel, rental and
# activation on such an export counted as nothing and a units gate could never pass.
#
# WHICH SHAPE THIS EXPORT IS, IS DECLARED. It cannot be inferred: an export with no quantity column
# might equally be one whose quantities are genuinely unknown, and counting a row as a unit there
# would invent volume nobody sold. `column` is what every existing tenant has, so an absent
# declaration moves nobody.
UNIT_BASIS_COLUMN = "column"   # the export states its own quantity (today's behaviour)
UNIT_BASIS_ROW = "row"         # one row IS one unit, when the export states no quantity
UNIT_BASES = (UNIT_BASIS_COLUMN, UNIT_BASIS_ROW)
UNIT_BASIS_DEFAULT = UNIT_BASIS_COLUMN
UNIT_BASIS_LABELS = {
    UNIT_BASIS_COLUMN: "The export states a quantity on each line",
    UNIT_BASIS_ROW: "Each line of the export is one transaction",
}


def unit_basis_named(raw):
    """The declared unit basis. Blank/None reads as the house default; anything else is REFUSED
    rather than guessed — a mistyped basis that silently counted rows would invent volume. PURE."""
    v = str(raw or "").strip().lower() or UNIT_BASIS_DEFAULT
    if v not in UNIT_BASES:
        raise ValueError("unit_basis must be one of %s" % ", ".join(UNIT_BASES))
    return v


# ── WHICH SIGN IS A SALE — dereferenced, never re-decided here ───────────────────────────────────
# A POS that writes a sale NEGATIVE and a refund POSITIVE is an ordinary export shape, and read as
# written it pays every percent-of-amount rule a negative number. "Which sign is money earned" is
# already one home in this platform (`commission_ledger`, mig 1006) and it already nets a reversal
# into the thing it reverses. A second rule here would be the divergence the house rules forbid, so
# this is a DEREFERENCE: the vocabulary, the parser and the netting are all that module's.
#
# The DEFAULT is the opposite of that module's, deliberately and by measurement: every tenant reading
# this feed today has its amounts taken as written, so `payout_positive` is the only default that
# moves nobody.
AMOUNT_SIGNS = _ledger.SIGN_CONVENTIONS
AMOUNT_SIGN_DEFAULT = _ledger.SIGN_PAYOUT_POSITIVE
AMOUNT_SIGN_LABELS = _ledger.SIGN_CONVENTION_LABELS


def amount_sign_named(raw):
    """The declared sign convention's name. Blank/None reads as the house default; an unknown name
    is REFUSED, because silently defaulting would flip a tenant's revenue. PURE."""
    v = str(raw or "").strip().lower() or AMOUNT_SIGN_DEFAULT
    if v not in AMOUNT_SIGNS:
        raise ValueError("amount_sign must be one of %s" % ", ".join(AMOUNT_SIGNS))
    return v


def earned_amount(raw_amount, sign_name=None):
    """One cell → the money this line EARNED, under the declared convention. A reversal books
    negative so it nets off; it is never `abs()`-ed into a second sale. PURE, and every step of it
    is `commission_ledger`'s."""
    conv = _ledger.convention_named(amount_sign_named(sign_name))
    amt = money(raw_amount)
    return round(_ledger.booked_amount(amt, _ledger.direction(amt, conv)), 2)


def norm(v) -> str:
    """Normalized matching spelling — `report_columns.norm` (§COMMCALC-36). Kept at this spelling
    because `pos_report_sweep._project` builds the upsert's KEY columns with it: `store_key` and
    `employee_key` must be normalized by exactly the same rule the matcher used, and two rules is a
    store that exists twice."""
    return rc.norm(v)


def map_headers(header_row, synonyms=None, bindings=None):
    """{field: column index} for the headers we recognize — `report_columns.map_headers` over THIS
    feed's vocabulary. A tenant's declared BINDING names the column outright and outranks every
    synonym; otherwise longest synonym first. The mechanism is not re-implemented here
    (§COMMCALC-36)."""
    return rc.map_headers(header_row, COLUMN_SYNONYMS, synonyms, bindings=bindings)


def header_score(row, synonyms=None) -> int:
    """How many of our fields this row's cells look like — what `portal_report_pull.read_table` uses
    to tell the real header from the title banner printed above it. One home (§COMMCALC-36)."""
    return rc.header_score(row, COLUMN_SYNONYMS, synonyms)


# ── the match ladder ─────────────────────────────────────────────────────────────────────────────
def _catalog_labels(catalog):
    """{normalized label: [metric keys]} — a list, because two categories CAN share a label and that
    is precisely the case this module must refuse to resolve."""
    out = {}
    for m in (catalog or []):
        k = str(m.get("key") or "").strip()
        if not k:
            continue
        for text in (m.get("label"), m.get("key")):
            n = norm(text)
            if n:
                out.setdefault(n, [])
                if k not in out[n]:
                    out[n].append(k)
    return out


def declared_items(portal_calibration):
    """THE reader for "which ITEMS has this tenant declared, across every report" (owner 2026-11-27).

    Returns [{item_label, metric_key}] — the tenant's own product spellings and the category each
    rolls into — for `closing/metric_catalog.build(item_defs=...)` to turn into payable attributes.

    This is a DIFFERENT question from `pos_report_sweep._line_map`, which resolves the map for ONE
    report with the narrower declaration winning. Here every declared spelling counts, whichever
    report carried it, because an item a tenant has ever mapped is an item they may pay on — so this
    UNIONS and deliberately does not re-implement that precedence. Two readers answering the same
    question would be the duplicate defect; these answer two.

    Folded through `metric_catalog.item_key`, so `NDA` and `nda` are one attribute. PURE.
    """
    from app.modules.closing import metric_catalog as _mc
    cal = portal_calibration if isinstance(portal_calibration, dict) else {}
    out, seen = [], set()

    def add(m):
        for raw, key in (m or {}).items() if isinstance(m, dict) else []:
            label, k = str(raw or "").strip(), str(key or "").strip()
            if not label or not k:
                continue
            ck = _mc.item_key(label)
            if ck in seen:
                continue
            seen.add(ck)
            out.append({"item_label": label, "metric_key": k})

    add(cal.get("line_map"))
    for v in cal.values():
        if isinstance(v, dict):
            add(v.get("line_map"))
    return out


def _norm_line_map(line_map, catalog_keys):
    """{normalized portal label: metric key} from the tenant's config, dropping any entry that points
    at a category the catalog does not have. A mapping to a deleted category is not honoured silently:
    `normalize` reports it, because a rule or a target may still be pointing at it."""
    out, stale = {}, []
    for raw, key in (line_map or {}).items():
        n, k = norm(raw), str(key or "").strip()
        if not n or not k:
            continue
        if k in catalog_keys:
            out[n] = k
        else:
            stale.append({"line": str(raw), "metric_key": k})
    return out, stale


def match_metric(label, *, catalog=None, line_map=None):
    """(metric_key | None, basis) for one portal report line. PURE. See the ladder in the docstring.

    `line_map` is already-normalized `{norm label: key}` when it comes from `normalize`; a raw dict is
    accepted too, so this is callable on its own (the editor previews a mapping with it)."""
    n = norm(label)
    if not n:
        return None, BASIS_UNMATCHED
    keys = {str(m.get("key") or "").strip() for m in (catalog or []) if m.get("key")}
    # ALWAYS re-resolve the map against the catalog, even when it arrives already normalized: an entry
    # pointing at a category the tenant has since deleted must not be honoured, and skipping this when
    # the keys merely LOOKED normalized is how it got honoured once (caught by the harness, 2026-10-12).
    lm, _stale = _norm_line_map(dict(line_map or {}), keys)
    if n in lm:
        return lm[n], BASIS_LINE_MAP
    labels = _catalog_labels(catalog)
    exact = labels.get(n) or []
    if len(exact) == 1:
        return exact[0], BASIS_LABEL
    if len(exact) > 1:
        return None, BASIS_AMBIGUOUS
    hits = []
    for ln, ks in labels.items():
        if len(ln) < 4:
            continue                      # a two-letter label matches half the report
        if ln in n or n in ln:
            for k in ks:
                if k not in hits:
                    hits.append(k)
    if len(hits) == 1:
        return hits[0], BASIS_LABEL_PART
    if len(hits) > 1:
        return None, BASIS_AMBIGUOUS
    return None, BASIS_UNMATCHED


# ── the normalizer ───────────────────────────────────────────────────────────────────────────────
def _cell(row, idx):
    """One cell, or "" — `report_columns.cell` with this feed's own missing-cell default. Byte-identical
    to the local indexing it replaces; the INDEXING is what had no business existing twice."""
    return rc.cell(row, idx, default="")


def _units(v):
    s = str(v if v is not None else "").strip()
    if not s:
        return 0
    try:
        return int(round(money(s)))
    except Exception:
        return 0


# ── A METRIC THAT SITS IN A COLUMN, NOT IN A ROW (§COMMCALC-07.7) ────────────────────────────────
# TWO SHAPES OF ONE REPORT, and only one of them could be read. The shape this module was written for
# is LONG: one row per (day, store, worker, category), the category NAMED in a cell. The shape a
# back-office KPI export actually has is WIDE: one row per (day, store, worker) and every measure in
# its OWN COLUMN — thirty-eight of them on the export that exposed this. Read as long, a wide export
# produces nothing at all and says "no column names the report line", which is true and useless.
#
# WHICH COLUMNS HOLD MEASURES IS DECLARED, AND THE DECLARATION IS REQUIRED. `metric_columns` on the
# source's (or the report's) `portal_calibration` names the export's OWN headers. There is no default
# and there can never be one: a default list of column names would be one tenant's vocabulary wearing
# a house default's clothes, which is exactly what the 2026-10-30 directive bans — the device-line
# report that told a tenant it had sold nothing did it by defaulting to the other tenant's POS labels.
# Nothing declared ⇒ nothing is read as a metric and the reader says so.
#
# WHETHER A COLUMN HOLDS MONEY OR A COUNT IS ALSO DECLARED, per column (`measure`). It is a fact about
# the FILE — the same kind of fact as `column_bindings` and `unit_basis` beside it — and not the same
# fact as the declared category's `value_kind`, which is a fact about the CATEGORY. They will usually
# agree; where they disagree the reader WARNS and reads the file's declaration, because the file is
# what it is reading. A column declared without a measure is REPORTED and not read: money landing in
# a units column is a silent misstatement, and a guess between the two is a coin toss on money.
MEASURE_AMOUNT = "amount"
MEASURE_UNITS = "units"
MEASURES = (MEASURE_AMOUNT, MEASURE_UNITS)
#: What an operator reads for each. Beside the vocabulary, like `UNIT_BASIS_LABELS` above, so the
#: editor serves the words from here rather than typing its own list — a screen offering a value the
#: parser refuses is the second-list defect.
MEASURE_LABELS = {MEASURE_AMOUNT: "Money — the column holds an amount",
                  MEASURE_UNITS: "A count — the column holds how many"}

#: What a declared category's `value_kind` implies about a column that feeds it. 'both' implies
#: nothing — which is why `measure` is the declaration and this is only the cross-check.
_VALUE_KIND_MEASURE = {"amount": MEASURE_AMOUNT, "count": MEASURE_UNITS}


def _declared_metric_columns(calibration):
    """The raw declaration, in either accepted shape, or []. PURE."""
    declared = (calibration or {}).get("metric_columns") or []
    if isinstance(declared, dict):
        # {"GP": "amount", ...} — the shape an editor saving a form would naturally produce.
        return [{"column": k, "measure": v} for k, v in declared.items()]
    if isinstance(declared, (list, tuple)):
        return [({"column": d} if isinstance(d, str) else dict(d))
                for d in declared if isinstance(d, (str, dict))]
    return []


def resolve_metric_columns(header_row, declared):
    """(resolved, problems) for a WIDE export's declared metric columns. PURE.

    `resolved` is `[{column, index, measure, label}]` in declared order — `column` as the tenant
    spelled it, `index` where it really is on this file, `label` what the match ladder is asked about
    (the declared label when given, else the file's own header, because the header IS what a person
    reading the export would call it). `problems` names every declared column this file cannot honour
    and why, so an export whose headers moved reads as a configuration problem and not as a quiet
    zero.

    A column is found by its exact header first and by the normalized spelling second — the same
    `norm` the rest of this module matches with, so case, spacing and punctuation do not matter and
    there is no second normalizer."""
    header = [str(c or "") for c in (header_row or [])]
    exact = {}
    loose = {}
    for i, c in enumerate(header):
        exact.setdefault(c.strip(), i)
        n = norm(c)
        if n:
            loose.setdefault(n, i)
    resolved, problems, claimed = [], [], set()
    for d in (declared or []):
        name = str(d.get("column") or d.get("header") or "").strip()
        if not name:
            problems.append({"column": "", "why": "a declared metric column has no column name"})
            continue
        measure = str(d.get("measure") or "").strip().lower()
        if measure and measure not in MEASURES:
            problems.append({"column": name,
                             "why": "measure must be %s" % " or ".join(MEASURES)})
            continue
        idx = exact.get(name)
        if idx is None:
            idx = loose.get(norm(name))
        if idx is None:
            problems.append({"column": name, "why": "this export has no such column"})
            continue
        if idx in claimed:
            problems.append({"column": name, "why": "two declarations name the same column"})
            continue
        claimed.add(idx)
        resolved.append({"column": name, "index": idx, "measure": measure or "",
                         "label": str(d.get("label") or "").strip() or header[idx].strip()})
    return resolved, problems


def _measure_for(spec, metric_key, catalog):
    """(measure, note) — the file's own declaration, cross-checked against the declared category.

    The declaration wins; a disagreement is REPORTED. With no declaration the category's `value_kind`
    cannot stand in for one (see the note above), so the answer is ("", why) and the column is not
    read."""
    declared = spec.get("measure") or ""
    entry = next((m for m in (catalog or []) if str(m.get("key") or "").strip() == (metric_key or "")),
                 None)
    implied = _VALUE_KIND_MEASURE.get(str((entry or {}).get("value_kind") or "").strip().lower(), "")
    if declared:
        if implied and implied != declared:
            return declared, ("column %r is declared as %s and the category it feeds is declared %s "
                              "— the file's own declaration is used"
                              % (spec.get("column"), declared, implied))
        return declared, ""
    return "", ("column %r does not say whether it holds money or a count, so nothing is read from "
                "it. Declare measure: amount or measure: units on it."
                % (spec.get("column"),))


def _where_and_who(raw, idx, resolve_store, store_code_default):
    """(store_code, store_raw, employee) for one data row. ONE home, because BOTH shapes of this
    report need it and "which cell says where, and what if it is unmapped" must not have two answers.

    An unresolvable store keeps the report's own spelling in `store_raw` and resolves to None, which
    is what marks the row unplaced — the figure is still evidence, so it is still stored, and it is
    excluded from store totals rather than attributed to nobody."""
    store_raw = (str(_cell(raw, idx.get("store_code")) or "").strip()
                 or str(_cell(raw, idx.get("store_label")) or "").strip()
                 or str(store_code_default or "").strip())
    store_code = None
    if store_raw:
        store_code = store_raw
        if resolve_store is not None:
            try:
                store_code = resolve_store(store_raw) or None
            except Exception:
                store_code = None
    employee = str(_cell(raw, idx.get("employee")) or "").strip() or None
    return store_code, store_raw, employee


def _is_rollup_row(raw, idx):
    """True when this row is the export's own TOTAL line rather than a record.

    The word rule is `feed_shape`'s (§COMMCALC-07.7) — whole cell, so a worker or a store whose NAME
    contains the word is not deleted. Asked of the identity cells and of the first cell, which is
    where every export prints it. The long path has never needed this: a totals line there carries no
    date and no category and is already refused. A WIDE export's totals line carries the same date as
    the records above it and every measure filled in, so landing it would DOUBLE the store's day.
    """
    cells = [_cell(raw, idx.get("employee")), _cell(raw, idx.get("store_code")),
             _cell(raw, idx.get("store_label"))]
    if raw:
        cells.append(raw[0])
    return any(_fs.is_total_label(c) for c in cells)


def _normalize_wide(table, *, idx, declared_cols, catalog, lm, stale, sign_name, warnings, org_id,
                    source_id, connector, report_key, resolve_store, store_code_default):
    """A WIDE export → the SAME rows the long path produces. PURE.

    One row per (day, store, worker, DECLARED COLUMN), so everything downstream — the dedupe, the
    natural key, `metric_authority.lines_from_feed`, the catalog's fold — is unchanged and cannot
    tell the two shapes apart. That is the whole point: this is a second READER, never a second
    landing, a second grain or a second answer to what a store-day did.
    """
    rows_out, skipped, unmapped = [], [], {}
    resolved, problems = resolve_metric_columns(table[0], declared_cols)
    for pr in problems:
        warnings.append("Declared metric column %r is not read: %s." % (pr["column"], pr["why"]))
    if "business_date" not in idx:
        warnings.append("No column on this export names the day. Map the export's own date header on "
                        "this source's column bindings — without it a figure cannot reach a day.")
        return {"rows": [], "skipped": [], "unmapped": [], "stale_map": stale[:50],
                "warnings": warnings}
    if not resolved:
        warnings.append("This source declares its metrics as COLUMNS and none of them is on this "
                        "export, so nothing was read. The export's own columns are: %s."
                        % (", ".join(str(c) for c in table[0] if str(c or "").strip())[:300]))
        return {"rows": [], "skipped": [], "unmapped": [], "stale_map": stale[:50],
                "warnings": warnings}
    # Resolved ONCE per column, not once per row: which category a column feeds and whether it holds
    # money is a fact about the FILE, so asking it 3,000 times would be the same answer 3,000 times —
    # and, worse, 3,000 copies of the same warning.
    plan, notes = [], []
    for spec in resolved:
        key, basis = match_metric(spec["label"], catalog=catalog, line_map=lm)
        measure, note = _measure_for(spec, key, catalog)
        if note:
            notes.append(note)
        if not measure:
            continue
        plan.append({**spec, "metric_key": key, "basis": basis, "measure": measure})
        if not key:
            # REPORTED FROM THE DECLARATION, not from the data. A column nothing declares is an
            # admin's mapping worklist item whether or not today's file happens to carry a figure in
            # it — in the long shape an unmapped LINE only exists when it appears, but an unmapped
            # COLUMN exists the moment it is declared, and a worklist that empties itself on a quiet
            # day is how a column stays unmapped for a month.
            unmapped.setdefault(norm(spec["label"]), {"line": spec["label"], "basis": basis,
                                                      "units": 0, "amount": 0.0, "rows": 0})
    for note in notes:
        if note not in warnings:
            warnings.append(note[0].upper() + note[1:])
    if not plan:
        return {"rows": [], "skipped": [], "unmapped": [], "stale_map": stale[:50],
                "warnings": warnings}
    for lineno, raw in enumerate(table[1:], start=2):
        if not any(str(c or "").strip() for c in raw):
            continue                                        # a blank separator row
        if _is_rollup_row(raw, idx):
            skipped.append({"line": lineno, "why": "the export's own total row, not a record"})
            continue
        day = iso_date(_cell(raw, idx.get("business_date")))
        if not day:
            skipped.append({"line": lineno, "why": "no date on the row"})
            continue
        store_code, store_raw, employee = _where_and_who(raw, idx, resolve_store, store_code_default)
        for spec in plan:
            cell = _cell(raw, spec["index"])
            if str(cell or "").strip() == "":
                continue                                    # the export leaves a measure blank
            units = _units(cell) if spec["measure"] == MEASURE_UNITS else 0
            amount = earned_amount(cell, sign_name) if spec["measure"] == MEASURE_AMOUNT else 0.0
            if not units and not amount:
                continue                                    # a declared zero is not a figure
            row_out = {
                "org_id": org_id, "source_id": source_id, "portal_key": connector,
                "report_key": report_key, "business_date": day,
                "store_code": store_code, "store_label": store_raw or None,
                "employee_name": employee,
                "metric_key": spec["metric_key"] or UNCLASSIFIED_KEY, "metric_basis": spec["basis"],
                "line_label": spec["label"], "units": units, "amount": amount,
                "source_line": lineno,
            }
            if not spec["metric_key"]:
                u = unmapped.setdefault(norm(spec["label"]),
                                        {"line": spec["label"], "basis": spec["basis"], "units": 0,
                                         "amount": 0.0, "rows": 0})
                u["units"] += units
                u["amount"] = round(u["amount"] + amount, 2)
                u["rows"] += 1
            rows_out.append(row_out)
    if stale:
        warnings.append("%d mapped report line(s) point at a category this tenant no longer declares."
                        % len(stale))
    if unmapped:
        warnings.append("%d declared metric column(s) are not mapped to a declared category — map "
                        "them on this source, or add the category. Their figures are reported, not "
                        "counted." % len(unmapped))
    return {"rows": dedupe(rows_out), "skipped": skipped[:50], "warnings": warnings,
            "unmapped": sorted(unmapped.values(), key=lambda x: -x["amount"])[:50],
            "stale_map": stale[:50]}


def normalize(table, *, catalog=None, line_map=None, calibration=None, org_id=None, source_id=None,
              connector=None, report_key=None, resolve_store=None, store_code_default=None):
    """One exported POS report → `{rows, skipped, warnings, unmapped, stale_map}`. PURE.

    A row is produced per (day, store, employee, metric). `employee_name` is kept EXACTLY as the
    portal spelled it and is never resolved to a person here — "which spelling is which employee" is
    `storeops` territory with its own one home, and a feed that guessed would be the §STOREOPS-01
    defect in a new place. The consumer joins on it.

    `resolve_store(raw) -> canonical` is the platform's ONE store resolver
    (`account/store_identity.build_store_resolver`, loaded by the caller). Omitted ⇒ the report's own
    spelling is kept and the row is still STORED, because a figure the portal published is evidence
    whether or not we can place it; a row whose STORE could not be placed is reported and excluded from
    store totals rather than being attributed to nobody and read as zero. ("Unplaced" in this module
    always means the STORE; a line whose CATEGORY could not be matched is UNCLASSIFIED. The two are
    independent, and one word for both is how a reader comes to think an unmapped product line was a
    store-resolution problem.)
    """
    cal = dict(calibration or {})
    syn = cal.get("column_synonyms") or {}
    bindings = cal.get("column_bindings") or {}
    unit_basis = unit_basis_named(cal.get("unit_basis"))
    sign_name = amount_sign_named(cal.get("amount_sign"))
    rows_out, skipped, warnings, unmapped = [], [], [], {}
    table = [list(r) for r in (table or []) if r is not None]
    if not table:
        return {"rows": [], "skipped": [], "warnings": ["The export was empty."], "unmapped": [],
                "stale_map": []}
    idx = map_headers(table[0], syn, bindings=bindings)
    # A DECLARED COLUMN THAT IS NOT ON THE FILE IS SAID OUT LOUD, naming the column the tenant asked
    # for and what the export actually carries. Falling back to the house default here would hand
    # back the very column the binding rejected and read as agreement.
    missed = rc.binding_misses(table[0], bindings)
    if missed:
        warnings.append(
            "This source names %s as the column(s) for %s, and the export has no such column. "
            "Nothing is read from it — correct the column name on this source, or remove the "
            "binding to fall back to the usual headers. The export's own columns are: %s."
            % (", ".join(repr(str(bindings.get(f))) for f in missed), ", ".join(missed),
               ", ".join(str(c) for c in table[0] if str(c or "").strip())[:300]))
    # WIDE OR LONG — decided by the DECLARATION, never by sniffing the file (the header of this
    # module's §COMMCALC-07.7 block says why there is no default). Nothing declared ⇒ the long path
    # below, byte-for-byte what every existing tenant already gets.
    declared_cols = _declared_metric_columns(cal)
    keys = {str(m.get("key") or "").strip() for m in (catalog or []) if m.get("key")}
    lm, stale = _norm_line_map(dict(line_map or {}) or (cal.get("line_map") or {}), keys)
    if declared_cols:
        return _normalize_wide(table, idx=idx, declared_cols=declared_cols, catalog=catalog, lm=lm,
                               stale=stale, sign_name=sign_name, warnings=warnings, org_id=org_id,
                               source_id=source_id, connector=connector, report_key=report_key,
                               resolve_store=resolve_store, store_code_default=store_code_default)
    if "line_label" not in idx:
        if missed:
            return {"rows": [], "skipped": [], "unmapped": [], "stale_map": [],
                    "warnings": warnings}
        return {"rows": [], "skipped": [], "unmapped": [], "stale_map": [],
                "warnings": ["No column on this export names the report line (the category). Map the "
                             "export's own header on this source's column synonyms."]}
    for lineno, raw in enumerate(table[1:], start=2):
        label = str(_cell(raw, idx.get("line_label")) or "").strip()
        day = iso_date(_cell(raw, idx.get("business_date")))
        if not label and not day:
            continue                                      # a blank or total row, not a line
        if not day:
            skipped.append({"line": lineno, "why": "no date on the row", "label": label})
            continue
        if not label:
            skipped.append({"line": lineno, "why": "no report line on the row"})
            continue
        key, basis = match_metric(label, catalog=catalog, line_map=lm)
        # The export's OWN quantity always wins where it states one — a `row` basis declared on an
        # export that does carry quantities must never silently replace 4 activations with 1.
        units = _units(_cell(raw, idx.get("units")))
        if not units and unit_basis == UNIT_BASIS_ROW and "units" not in idx:
            units = 1
        amount = earned_amount(_cell(raw, idx.get("amount")), sign_name)
        # WHERE AND WHO, resolved BEFORE asking whether the line could be CLASSIFIED. An
        # unclassified line is still a sale, on a day, in a store, rung by a person, and a day's
        # revenue needs all three. Resolving only the classified lines is precisely what left a live
        # tenant's unclassified money with no date and no operator on it, and so unable to reach the
        # day it belonged to.
        store_code, store_raw, employee = _where_and_who(raw, idx, resolve_store,
                                                         store_code_default)
        row_out = {
            "org_id": org_id, "source_id": source_id, "portal_key": connector,
            "report_key": report_key, "business_date": day,
            "store_code": store_code, "store_label": store_raw or None,
            "employee_name": employee,
            "metric_key": key or UNCLASSIFIED_KEY, "metric_basis": basis, "line_label": label,
            "units": units, "amount": amount, "source_line": lineno,
        }
        if not key:
            # BOTH, deliberately. The label bag is the admin's mapping worklist and keeps its exact
            # shape — every existing consumer of `unmapped` is unmoved. The ROW is the same money at
            # the landing grain, which is the only form a day's revenue can read.
            u = unmapped.setdefault(norm(label), {"line": label, "basis": basis, "units": 0,
                                                  "amount": 0.0, "rows": 0})
            u["units"] += units
            u["amount"] = round(u["amount"] + amount, 2)
            u["rows"] += 1
            rows_out.append(row_out)
            continue
        rows_out.append(row_out)
    if stale:
        warnings.append("%d mapped report line(s) point at a category this tenant no longer declares."
                        % len(stale))
    if unmapped:
        warnings.append("%d report line(s) are not mapped to a declared category — map them on this "
                        "source, or add the category. Their figures are reported, not counted."
                        % len(unmapped))
    return {"rows": dedupe(rows_out), "skipped": skipped[:50], "warnings": warnings,
            "unmapped": sorted(unmapped.values(), key=lambda x: -x["amount"])[:50],
            "stale_map": stale[:50]}


# ── the grain ────────────────────────────────────────────────────────────────────────────────────
KEY_FIELDS = ("business_date", "store_code", "employee_name", "metric_key")


def row_key(r):
    return tuple(norm(r.get(f)) if f != "business_date" else str(r.get(f) or "")
                 for f in KEY_FIELDS)


def dedupe(rows):
    """SUM rows that share the landing grain. A report can print several lines for one category in a
    day — one per product inside it, or one per transaction — and the table's grain is the day, so
    they must be summed BEFORE the upsert. Upserting them one by one would let the last line overwrite
    the rest and a category's day would read as one product's total. (The settlement feed learned this
    the same way; `dedupe_settlement` is the same lesson at a different grain.)"""
    out, order = {}, []
    for r in rows or []:
        k = row_key(r)
        if k not in out:
            out[k] = dict(r)
            order.append(k)
            continue
        cur = out[k]
        cur["units"] = (cur.get("units") or 0) + (r.get("units") or 0)
        cur["amount"] = round((cur.get("amount") or 0.0) + (r.get("amount") or 0.0), 2)
        # The BASIS of a folded row is the WEAKEST of the lines folded into it: if one line was only a
        # text coincidence, the sum is not a tenant-declared fact either.
        if BASES.index(str(r.get("metric_basis"))) > BASES.index(str(cur.get("metric_basis"))):
            cur["metric_basis"] = r.get("metric_basis")
    return [out[k] for k in order]


def totals_by_store_day(rows):
    """{(store_code, business_date, metric_key): {units, amount}} — the shape a comparison reads.
    Rows with no resolved store are EXCLUDED (and were reported by `normalize`): folding them into a
    store's total would make that store read high, and dropping them silently would make it read low.
    Which is why they are neither."""
    out = {}
    for r in rows or []:
        sc = r.get("store_code")
        if not sc:
            continue
        # An UNCLASSIFIED row is excluded here, and not because it is doubtful. This shape is keyed BY
        # CATEGORY and is what the declaration comparison reads; a bucket for "no category" would be
        # compared against a declaration that cannot exist. The day's revenue reads that money
        # through `unclassified_by_store_day` below, where it is a day's total and not a category's.
        if is_unclassified(r):
            continue
        k = (sc, str(r.get("business_date") or ""), str(r.get("metric_key") or ""))
        agg = out.setdefault(k, {"units": 0, "amount": 0.0, "declared_basis": True})
        agg["units"] += r.get("units") or 0
        agg["amount"] = round(agg["amount"] + (r.get("amount") or 0.0), 2)
        if not basis_is_declared(r.get("metric_basis")):
            agg["declared_basis"] = False
    return out


def unclassified_by_store_day(rows):
    """{(store_code, business_date): {amount, units, rows, by_employee{name: amount}}} — the money no
    declared category claimed, at the grain a day's revenue can read it.

    The sibling of `totals_by_store_day`, and deliberately a SEPARATE shape rather than another
    bucket inside it: that one answers "what did category X do", keyed by category, and this one
    answers "what else did the day take", which has no category by definition. One shape answering
    both would invite a caller to sum a category's figure and a day's remainder into one total.

    `by_employee` is what a pool split proportional to individual sales needs — the owner's own words
    (2026-11-17): *"which ever sales rep generates the most revenue he get his proportional share"*.
    The employee spelling is the report's own, UNRESOLVED, exactly as `normalize` left it; a row with
    no employee on it contributes to the day's total and to nobody's share, which is honest in both
    directions. Rows with no resolved store are excluded for the same reason `totals_by_store_day`
    excludes them. PURE."""
    out = {}
    for r in rows or []:
        if not is_unclassified(r):
            continue
        sc = r.get("store_code")
        if not sc:
            continue
        k = (sc, str(r.get("business_date") or ""))
        agg = out.setdefault(k, {"amount": 0.0, "units": 0, "rows": 0, "by_employee": {}})
        amt = round(float(r.get("amount") or 0.0), 2)
        agg["amount"] = round(agg["amount"] + amt, 2)
        agg["units"] += r.get("units") or 0
        agg["rows"] += 1
        who = str(r.get("employee_name") or "").strip()
        if who:
            agg["by_employee"][who] = round(agg["by_employee"].get(who, 0.0) + amt, 2)
    return out
