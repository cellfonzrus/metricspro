"""Proof harness: the back-office POS report feed — export payload in, declared-category rows out.

WHY THIS EXISTS. The portal sits behind a login with a second factor that nobody can reach from CI, so
the part of the integration that CAN be proven without the portal is proven here: given the report the
portal exports and the categories the TENANT declared, do we produce the right rows, and do we refuse
to produce a row we cannot justify? That is where the damage would be — a category matched by
resemblance and then compared against a rep's declaration as if it were the same thing, a worker's
lines summed into one, a totals row counted as a day, a store spelling landing twice.

Fixtures are REPRESENTATIVE shapes (header wording, a banner above the header, a totals row, two
spellings of one store, several lines inside one category). The CATEGORIES in them are the fixture's
own invention and must stay that way: this file proves a MECHANISM, and a tenant's real categories
living in a harness would be the hard-coding the owner asked us not to do.

No DB, no network, no browser. Run:  cd backend && python3 harness_pos_report_feed.py
Exit 0 = all green.
"""
import os
import re
import sys

sys.path.insert(0, ".")

from app.modules.commcalc import pos_report_feed as feed              # noqa: E402
from app.modules.commcalc import pos_report_sweep as adapter          # noqa: E402
from app.modules.commcalc import portal_report_pull as prp            # noqa: E402

PASS = FAIL = 0
_HERE = os.path.dirname(os.path.abspath(__file__))
_MIG = os.path.normpath(os.path.join(_HERE, "..", "database", "migrations",
                                     "1078_portal_metric_day.sql"))


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ %s" % msg)
    else:
        FAIL += 1
        print("  ✗ %s" % msg)


def eq(got, want, msg):
    ok(got == want, msg if got == want else "%s (got %r, want %r)" % (msg, got, want))


# ── the tenant's declared catalog (what metric_catalog.build returns, in the shape callers read) ──
CATALOG = [
    {"key": "pkg_dropoff", "label": "Package Drop Off", "value_kind": "both", "declared_by": "employee"},
    {"key": "ship_second_day", "label": "Second Day", "value_kind": "both", "declared_by": "employee"},
    {"key": "ship_third_day", "label": "Third Day", "value_kind": "both", "declared_by": "employee"},
    {"key": "printing", "label": "Printing", "value_kind": "amount", "declared_by": "employee"},
    {"key": "mailbox_annual", "label": "Mailbox Annual", "value_kind": "both", "declared_by": "store"},
]

# A representative export: a title banner above the real header, two stores, two workers, several
# lines inside one category on one day, a blank row, and the trailing TOTAL row every portal prints.
EXPORT = """Worker Sales By Product Category
Generated 10/12/2026

Date,Center Number,Worker,Product Category,Quantity,Net Sales
10/11/2026,0001,Asha,Package Drop Off,6,$0.00
10/11/2026,0001,Asha,Package Drop Off,4,$0.00
10/11/2026,0001,Asha,Second Day,3,"$1,240.50"
10/11/2026,0001,Bea,Second Day,1,$310.00
10/11/2026,0001,Bea,Printing,0,$84.25
10/11/2026,0002,Cyd,Third Day,2,$220.00
10/11/2026,0002,Cyd,Notary Service,1,$15.00
,,,,,
TOTAL,,,,17,"$1,869.75"
"""


def table():
    return adapter.read_table(EXPORT, "worker_sales.csv")


def normalize(**kw):
    kw.setdefault("catalog", CATALOG)
    kw.setdefault("org_id", "ORG")
    kw.setdefault("source_id", "SRC")
    kw.setdefault("connector", adapter.CONNECTOR)
    kw.setdefault("report_key", "worker_sales_by_category")
    return feed.normalize(table(), **kw)


print("\nA. the header is found under the banner the portal prints above it")
tbl = table()
eq(tbl[0][0], "Date", "the real header row is the first row returned, not the title banner")
idx = feed.map_headers(tbl[0])
for field in ("business_date", "store_code", "employee", "line_label", "units", "amount"):
    ok(field in idx, "the '%s' axis is recognized in this export's own wording" % field)
ok(feed.header_score(tbl[0]) >= 2, "header_score lets read_table tell the header from the banner")
ok(feed.header_score(["Worker Sales By Product Category"]) < 2,
   "…and the banner itself does not score as a header")

print("\nB. the match ladder — and what it refuses")
k, b = feed.match_metric("Second Day", catalog=CATALOG)
eq((k, b), ("ship_second_day", feed.BASIS_LABEL),
   "the portal's wording IS the category's label — the design effect, no mapping needed")
k, b = feed.match_metric("2nd Day Air", catalog=CATALOG,
                         line_map={"2nd day air": "ship_second_day"})
eq((k, b), ("ship_second_day", feed.BASIS_LINE_MAP),
   "the tenant's own mapping wins, and is recorded as the basis")
k, b = feed.match_metric("  2ND-DAY   AIR ", catalog=CATALOG,
                         line_map={"2nd day air": "ship_second_day"})
eq(k, "ship_second_day", "matching is normalized: case, spacing and punctuation do not matter")
k, b = feed.match_metric("Printing Services", catalog=CATALOG)
eq((k, b), ("printing", feed.BASIS_LABEL_PART),
   "one-and-only-one containment match is accepted, and says so")
k, b = feed.match_metric("Notary Service", catalog=CATALOG)
eq((k, b), (None, feed.BASIS_UNMATCHED), "a line nothing declares is NOT guessed")
k, b = feed.match_metric("Day", catalog=CATALOG)
eq((k, b), (None, feed.BASIS_AMBIGUOUS),
   "two categories could claim it, so NEITHER does — a comparison must not rest on a coin toss")
two = CATALOG + [{"key": "printing_colour", "label": "Printing", "value_kind": "amount"}]
k, b = feed.match_metric("Printing", catalog=two)
eq((k, b), (None, feed.BASIS_AMBIGUOUS), "two categories sharing one label is ambiguous, not the first one")
k, b = feed.match_metric("Second Day", catalog=CATALOG, line_map={"second day": "no_such_key"})
eq((k, b), ("ship_second_day", feed.BASIS_LABEL),
   "a mapping onto a category the tenant no longer declares is not honoured silently")
eq(feed.match_metric("", catalog=CATALOG), (None, feed.BASIS_UNMATCHED), "a blank line label matches nothing")
eq(feed.match_metric("Second Day", catalog=[]), (None, feed.BASIS_UNMATCHED),
   "no declared categories ⇒ nothing matches (the adapter refuses the whole report in that case)")

print("\nC. basis is evidence, or it is not (the §66 rule in its second home)")
ok(feed.basis_is_declared(feed.BASIS_LINE_MAP) and feed.basis_is_declared(feed.BASIS_LABEL),
   "a declared mapping and a label match ARE the tenant's own words")
for b in (feed.BASIS_LABEL_PART, feed.BASIS_UNMATCHED, feed.BASIS_AMBIGUOUS):
    ok(not feed.basis_is_declared(b), "'%s' is NOT read as the tenant's declaration" % b)
ok(not feed.basis_is_declared("some_basis_invented_next_year"),
   "DECLARED_BASES is an ALLOWLIST — an unruled basis reads as not evidence")

print("\nD. the normalizer — rows, and the rows it will not write")
res = normalize()
rows = res["rows"]
by = {(r["store_code"], r["employee_name"], r["metric_key"]): r for r in rows}
eq(len(rows), 6, "six (store, worker, category) rows from this export — five placed, one not")
eq(by[("0001", "Asha", "pkg_dropoff")]["units"], 10,
   "two lines of one category on one day are SUMMED, not overwritten (6 + 4)")
eq(by[("0001", "Asha", "ship_second_day")]["amount"], 1240.50, "'$1,240.50' parses as money")
eq(by[("0001", "Bea", "printing")]["units"], 0, "an amount-only category keeps its zero units")
ok(all(r["business_date"] == "2026-10-11" for r in rows), "MM/DD/YYYY became an ISO business date")
ok(("0002", "Cyd", "ship_third_day") in by, "the second store's worker is kept separate")
ok(all(r["employee_name"] for r in rows), "the worker's own spelling is kept on every row")
# CHANGED 2026-11-17 by the owner's own ruling ("Whole day's revenue counts"), and the old assertion
# — "the unmatched line produced NO row" — is what this replaces. A line no declared category claimed
# is still a sale that happened, so it is now EMITTED at the landing grain, carrying no category. The
# rule it must still obey is the one below: it may never become a category, and so may never pay one.
_unclassified = [r for r in rows if feed.is_unclassified(r)]
eq(len(_unclassified), 1, "the unmatched line DOES produce a row, so its money has a day on it")
eq(_unclassified[0]["metric_key"], feed.UNCLASSIFIED_KEY,
   "…carrying no category, which is the honest spelling of 'nothing claimed it'")
eq(_unclassified[0]["metric_basis"], feed.BASIS_UNMATCHED, "…and the basis that says why")
ok(_unclassified[0]["business_date"] and _unclassified[0]["employee_name"],
   "…WITH its day and its worker, which is the whole reason the row exists")
ok(not feed.basis_is_declared(_unclassified[0]["metric_basis"]),
   "…and it is NOT the tenant's declaration about any category")
ok(all(not feed.is_unclassified(r) for r in rows if r["metric_key"]),
   "every row with a category is classified — the two states are exclusive")
unmapped = {u["line"]: u for u in res["unmapped"]}
ok("Notary Service" in unmapped,
   "…and the label is STILL reported for mapping — counting the money is not classifying the line")
eq(unmapped["Notary Service"]["amount"], 15.00, "the unmapped line's dollars are stated, not dropped")
ok(any("not mapped to a declared category" in w for w in res["warnings"]),
   "the pull's answer says a human must map it or add the category")
ok(not any(r.get("line_label", "").upper() == "TOTAL" for r in rows),
   "the TOTAL row is not a day (no date ⇒ skipped, never summed as one)")
eq(sum(1 for r in rows if r["store_code"] == "0001" and not feed.is_unclassified(r)), 4,
   "store 0001 contributes four worker-category rows")

print("\nE. two spellings of one store-day-worker-category restate each other")
twice = feed.dedupe([
    {"business_date": "2026-10-11", "store_code": "B-1", "employee_name": "Asha",
     "metric_key": "printing", "metric_basis": feed.BASIS_LABEL, "units": 1, "amount": 10.0},
    {"business_date": "2026-10-11", "store_code": "b 1", "employee_name": "asha",
     "metric_key": "printing", "metric_basis": feed.BASIS_LABEL, "units": 2, "amount": 5.5},
])
eq(len(twice), 1, "'B-1'/'b 1' and 'Asha'/'asha' are ONE row — the store-code case trap, closed here")
eq(twice[0]["amount"], 15.5, "…with the figures summed")
weak = feed.dedupe([
    {"business_date": "2026-10-11", "store_code": "B-1", "employee_name": "A", "metric_key": "printing",
     "metric_basis": feed.BASIS_LABEL, "units": 1, "amount": 10.0},
    {"business_date": "2026-10-11", "store_code": "B-1", "employee_name": "A", "metric_key": "printing",
     "metric_basis": feed.BASIS_LABEL_PART, "units": 1, "amount": 1.0},
])
eq(weak[0]["metric_basis"], feed.BASIS_LABEL_PART,
   "a fold takes the WEAKEST basis — one coincidence in the sum makes the sum not a declaration")

print("\nF. an unplaced store is reported, never attributed and never zero")
res2 = normalize(resolve_store=lambda raw: "B-100" if raw == "0001" else None)
placed = [r for r in res2["rows"] if r["store_code"]]
unplaced = [r for r in res2["rows"] if not r["store_code"]]
ok(all(r["store_code"] == "B-100" for r in placed), "a resolvable store lands on its canonical code")
# TWO rows now: store 0002's own category row, and its unclassified line. "Unplaced" here is the
# STORE; "unclassified" is the CATEGORY. The two are independent, which this count demonstrates.
eq(len(unplaced), 2, "store 0002 resolves to nothing — its rows are still STORED")
eq(sum(1 for r in unplaced if feed.is_unclassified(r)), 1,
   "…one of them is also unclassified, and the two conditions do not imply each other")
ok(unplaced and all(r["store_label"] == "0002" for r in unplaced),
   "…keeping the portal's own spelling as evidence")
totals = feed.totals_by_store_day(res2["rows"])
ok(all(k[0] for k in totals), "…and EXCLUDED from store totals, so no store reads high")
ok(("B-100", "2026-10-11", "pkg_dropoff") in totals, "the placed store's totals are keyed for comparison")
mixed = feed.totals_by_store_day([
    {"store_code": "B-1", "business_date": "2026-10-11", "metric_key": "printing",
     "metric_basis": feed.BASIS_LABEL, "units": 1, "amount": 10.0},
    {"store_code": "B-1", "business_date": "2026-10-11", "metric_key": "printing",
     "metric_basis": feed.BASIS_LABEL_PART, "units": 1, "amount": 1.0},
])
ok(mixed[("B-1", "2026-10-11", "printing")]["declared_basis"] is False,
   "a total containing a coincidence is flagged — the consumer can see it is not all declared")

print("\nG. an export this feed cannot read fails NAMED, never silently")
eq(feed.normalize([], catalog=CATALOG)["rows"], [], "an empty export produces no rows")
ok(feed.normalize([], catalog=CATALOG)["warnings"], "…and says it was empty")
nocat = feed.normalize([["Date", "Worker", "Quantity"], ["10/11/2026", "Asha", "3"]], catalog=CATALOG)
eq(nocat["rows"], [], "an export with no category column produces NOTHING")
ok(any("names the report line" in w for w in nocat["warnings"]),
   "…and says which column is missing and where to declare it")
nodate = feed.normalize([["Date", "Product Category", "Quantity"], ["", "Second Day", "3"]],
                        catalog=CATALOG)
eq(nodate["rows"], [], "a line with no date is never given a day")
ok(nodate["skipped"] and nodate["skipped"][0]["why"] == "no date on the row", "…and is reported as skipped")

print("\nH. the adapter contract, and the config it refuses to assume")
for name in prp.REQUIRED:
    ok(callable(getattr(adapter, name, None)), "the adapter exposes %s() — the pull loop's contract" % name)
eq(adapter.connector_keys(), ("pos_report",), "it serves one connector KIND, not a vendor")
eq(prp.adapter_for("pos_report"), adapter, "the pull registry resolves this connector to this adapter")
ok(adapter.portal_descriptor("pos_report")["base_url"] is None,
   "the portal's ADDRESS is config on the source row — no vendor URL in this repository")
eq(adapter.report_specs("pos_report", None, src_row={}), (),
   "a source that has declared no report pulls NOTHING")
ok("live login" in adapter.setup_hint({}) and "export" in adapter.setup_hint({}),
   "…and the answer says what the operator must declare, where they are already looking")
specs = adapter.report_specs("pos_report", None, src_row={"portal_reports": [
    {"key": "worker_sales", "label": "Worker sales by category", "nav": ["reports", "worker sales"]}]})
eq(len(specs), 1, "a declared report becomes one spec")
eq(specs[0]["nav"], ("reports", "worker sales"), "the menu words are the tenant's, from config")
bare = adapter.report_specs("pos_report", None, src_row={"portal_reports": ["Worker Sales"]})
eq(bare[0]["key"], "worker_sales", "a bare string declaration still works (the key's words are the hint)")
ok("worker" in bare[0]["nav"] and "sales" in bare[0]["nav"], "…and its own words become the navigation hint")
filtered = adapter.report_specs("pos_report", ["worker_sales"], src_row={"portal_reports": [
    {"key": "worker_sales", "label": "A"}, {"key": "other", "label": "B"}]})
eq([s["key"] for s in filtered], ["worker_sales"], "the enabled-report filter narrows the declaration")
lm = adapter._line_map({"portal_calibration": {"line_map": {"a": "k1"},
                                               "worker_sales": {"line_map": {"b": "k2"}}}},
                       {"key": "worker_sales"})
eq(lm, {"a": "k1", "b": "k2"}, "the source's mapping and the report's own are ONE fact, narrower winning")

print("\nI. the code's natural key IS the migration's unique index")
sql = open(_MIG).read()
m = re.search(r"create unique index[^(]*portal_metric_day_key\s*\n?\s*on commcalc\.portal_metric_day \(([^)]*)\)",
              sql, re.I)
ok(m is not None, "migration 1078 declares the natural-key unique index")
cols = [c.strip() for c in (m.group(1) if m else "").split(",")]
eq(cols, [c.strip() for c in adapter.ON_CONFLICT.split(",")],
   "the upsert's on_conflict and the index agree, column for column — a drift here duplicates days")
for c in cols:
    ok(("%s " % c) in sql or ("%s\n" % c) in sql, "the key column '%s' exists on the table" % c)
ok(all(c in sql for c in adapter._LAND_COLS),
   "every column the adapter writes exists in the migration")
ok(adapter.TABLE in sql and ("commcalc.%s" % adapter.TABLE) in sql,
   "the table the adapter names is the table the migration creates")
ok("-- REVERT:" in sql or "-- REVERT: " in sql, "the migration carries its REVERT note")
ok("create table if not exists" in sql.lower() and "if not exists" in sql.lower(),
   "idempotent and additive")

print("\nJ. negative controls — the checks above can fail")
ok(feed.match_metric("Second Day", catalog=CATALOG)[0] is not None,
   "control: a label match DOES resolve (so B is not vacuously green)")
ok(feed.norm("B-1") == feed.norm("b 1") and feed.norm("B-1") != feed.norm("B-2"),
   "control: norm folds spelling but does not fold two different stores together")
ok(len(feed.dedupe([{"business_date": "d", "store_code": "a", "employee_name": "x",
                     "metric_key": "k1", "metric_basis": feed.BASIS_LABEL, "units": 1, "amount": 1},
                    {"business_date": "d", "store_code": "a", "employee_name": "x",
                     "metric_key": "k2", "metric_basis": feed.BASIS_LABEL, "units": 1, "amount": 1}])) == 2,
   "control: two DIFFERENT categories are not folded into one")
_armed = [m for m in CATALOG if m["key"] != "printing"]
ok(feed.match_metric("Printing Services", catalog=_armed)[0] is None,
   "control: remove the category and its containment match goes away — §B is reading the catalog, "
   "not a list in this file")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE WIDE SHAPE (§COMMCALC-07.7) — a measure that sits in a COLUMN, not in a row
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# The fixture is a representative WIDE export: a banner above the header, a date and a store column,
# two workers, a measure per column, a blank separator row, the export's own TOTAL row, and a
# trailing prose footer (the "applied filters" line every back-office export prints). Its column
# names are the fixture's own invention and must stay that way — this proves a MECHANISM, and a
# tenant's real column names living in a harness is the hard-coding RULE TWO forbids.
WIDE_EXPORT = """Worker Scorecard
Generated 12/02/2026

Worker,Center Number,Day,Margin,Packages,Boxes Rented,Rating
Asha,0001,12/01/2026,542.49,3,1,4.5
Bea,0001,12/01/2026,795.67,2,,4.9
Cyd,0002,12/01/2026,475.20,1,2,
,,,,,,
Total,,12/01/2026,1813.36,6,3,4.7
"Applied filters: Center Open is Y",,,,,,
"""

WIDE_CAT = [
    {"key": "margin", "label": "Margin", "value_kind": "amount", "declared_by": "employee"},
    {"key": "pkg_count", "label": "Packages", "value_kind": "count", "declared_by": "employee"},
    {"key": "mailbox_annual", "label": "Mailbox Annual", "value_kind": "both", "declared_by": "store"},
]
WIDE_CAL = {
    "column_bindings": {"employee": "Worker", "business_date": "Day", "store_code": "Center Number"},
    "metric_columns": [
        {"column": "Margin", "measure": "amount"},
        {"column": "Packages", "measure": "units"},
        {"column": "Boxes Rented", "measure": "units", "label": "Mailbox Annual"},
        {"column": "Rating"},                              # declared with NO measure
        {"column": "Referrals", "measure": "units"},       # declared and NOT on this export
    ],
}


def wide_table(export=None):
    return adapter.read_table(export or WIDE_EXPORT, "worker_scorecard.csv")


def wide(cal=None, catalog=None, **kw):
    kw.setdefault("org_id", "ORG")
    kw.setdefault("source_id", "SRC")
    kw.setdefault("connector", adapter.CONNECTOR)
    kw.setdefault("report_key", "worker_scorecard")
    return feed.normalize(wide_table(), catalog=(WIDE_CAT if catalog is None else catalog),
                          calibration=(WIDE_CAL if cal is None else cal), **kw)


print("\nL. the declaration decides the shape — and there is no default")
plain = feed.normalize(wide_table(), catalog=WIDE_CAT,
                       calibration={k: v for k, v in WIDE_CAL.items() if k != "metric_columns"})
eq(plain["rows"], [], "with NOTHING declared a wide export reads as today: no rows…")
ok(any("names the report line" in w for w in plain["warnings"]),
   "…and it SAYS the long shape found no category column, rather than reporting a quiet zero")
ok(feed._declared_metric_columns({}) == [], "no declaration reads as no declaration, never a house list")
eq(feed._declared_metric_columns({"metric_columns": ["A", {"column": "B", "measure": "units"}]}),
   [{"column": "A"}, {"column": "B", "measure": "units"}],
   "a bare column name and a full object are both accepted declarations")
eq(feed._declared_metric_columns({"metric_columns": {"A": "amount"}}),
   [{"column": "A", "measure": "amount"}], "the map shape an editor's form would save is accepted too")

print("\nM. a declared column is found on the file, or the reader says which one is missing")
res, probs = feed.resolve_metric_columns(wide_table()[0], WIDE_CAL["metric_columns"])
eq([r["column"] for r in res], ["Margin", "Packages", "Boxes Rented", "Rating"],
   "every declared column that IS on the export resolves, in declared order")
eq([p["column"] for p in probs], ["Referrals"], "the one that is not is named, not skipped silently")
res2, _ = feed.resolve_metric_columns(["  margin  ", "Day"], [{"column": "MARGIN"}])
eq([r["index"] for r in res2], [0], "a column matches on the normalized spelling: case and spacing do not matter")
_, dup = feed.resolve_metric_columns(["Margin"], [{"column": "Margin"}, {"column": "margin"}])
eq([p["why"] for p in dup], ["two declarations name the same column"],
   "two declarations on one column is a configuration error, not a doubled figure")
_, bad = feed.resolve_metric_columns(["Margin"], [{"column": "Margin", "measure": "dollars"}])
ok(bad and "measure must be" in bad[0]["why"], "a measure that is not amount or units is refused")
eq(feed.resolve_metric_columns(["Margin"], [{"column": "Margin"}])[0][0]["label"], "Margin",
   "the label the match ladder is asked about defaults to the file's OWN header")
eq(feed.resolve_metric_columns(["Boxes Rented"], [{"column": "Boxes Rented", "label": "Mailbox Annual"}])[0][0]["label"],
   "Mailbox Annual", "…and a declared label overrides it, which is how a column is mapped by name")

print("\nN. the rows a wide export produces are the rows the long path produces")
out = wide()
got = sorted((r["employee_name"], r["metric_key"], r["units"], r["amount"]) for r in out["rows"])
eq(got, sorted([("Asha", "margin", 0, 542.49), ("Asha", "mailbox_annual", 1, 0.0),
                ("Asha", "pkg_count", 3, 0.0),
                ("Bea", "margin", 0, 795.67), ("Bea", "pkg_count", 2, 0.0),
                ("Cyd", "margin", 0, 475.2), ("Cyd", "mailbox_annual", 2, 0.0),
                ("Cyd", "pkg_count", 1, 0.0)]),
   "one row per (worker × declared column), money in `amount` and a count in `units`")
eq(sorted({r["business_date"] for r in out["rows"]}), ["2026-12-01"],
   "the day comes from the export's own date column, through the declared binding")
eq(sorted({r["store_code"] for r in out["rows"]}), ["0001", "0002"],
   "the store comes from the export's own column, same as the long path")
eq({r["line_label"] for r in out["rows"] if r["metric_key"] == "mailbox_annual"}, {"Mailbox Annual"},
   "the landed line_label is what the column was mapped AS, so an admin reads back their own mapping")
ok(all(r["portal_key"] == adapter.CONNECTOR and r["report_key"] == "worker_scorecard"
       for r in out["rows"]), "every row is stamped with the connector and the report it came from")
eq(feed.KEY_FIELDS, ("business_date", "store_code", "employee_name", "metric_key"),
   "the grain is untouched: a wide export lands at the SAME key, so nothing downstream can tell")

print("\nO. what a wide export must NOT land")
eq([s["why"] for s in out["skipped"]],
   ["the export's own total row, not a record", "no date on the row"],
   "the export's own TOTAL row is refused (it carries the same date and would double the day), and "
   "the prose footer below it is refused for having no date at all")
ok(not any(r["employee_name"] == "Total" for r in out["rows"]), "…so no worker called Total appears")
ok(sum(r["amount"] for r in out["rows"]) == round(542.49 + 795.67 + 475.20, 2),
   "the money sums to the three workers, not to 2x the day")
ok(not any(feed.norm(r["line_label"]) == feed.norm("Rating") for r in out["rows"]),
   "a column that does not say whether it holds money or a count is NOT read")
ok(any("holds money or a count" in w for w in out["warnings"]),
   "…and the reader says exactly that, naming the column, so the gap is fixable")
ok(any("Referrals" in w for w in out["warnings"]),
   "a declared column this export does not carry is named in a warning")
ok(not any(r["employee_name"] is None and r["amount"] == 0 and r["units"] == 0 for r in out["rows"]),
   "a blank cell is not a figure: no row is landed for one")
blankrow = [r for r in out["rows"] if r["employee_name"] == "Bea" and r["metric_key"] == "mailbox_annual"]
eq(blankrow, [], "Bea's blank 'Boxes Rented' lands nothing rather than a zero that reads as measured")

print("\nP. a figure is never attached to a category by guesswork, in either shape")
unmapped_cal = {**WIDE_CAL, "metric_columns": [{"column": "Margin", "measure": "amount"},
                                               {"column": "Rating", "measure": "units"}]}
u = wide(cal=unmapped_cal)
eq([x["line"] for x in u["unmapped"]], ["Rating"],
   "a declared column nothing declares a category for is on the mapping worklist…")
ok(any(r["metric_key"] == feed.UNCLASSIFIED_KEY for r in u["rows"]),
   "…its figures are LANDED as unclassified (a figure the portal published is still evidence)…")
ok(any("not mapped to a declared category" in w for w in u["warnings"]),
   "…and the reader says how many columns need mapping")
blank_rating = wide(cal={**WIDE_CAL, "metric_columns": [{"column": "Rating", "measure": "units"}]})
eq([x["line"] for x in blank_rating["unmapped"]], ["Rating"],
   "an unmapped column is reported from the DECLARATION, so a quiet day does not empty the worklist")
mapped = wide(cal={**WIDE_CAL, "metric_columns": [{"column": "Boxes Rented", "measure": "units"}]},
              catalog=WIDE_CAT)
eq({r["metric_key"] for r in mapped["rows"]}, {feed.UNCLASSIFIED_KEY},
   "without the declared label the fixture's own column name matches nothing — no resemblance match")
dis = wide(cal={**WIDE_CAL, "metric_columns": [{"column": "Margin", "measure": "units"}]})
ok(any("declared as units" in w and "declared amount" in w for w in dis["warnings"]),
   "a column declared a count while its category is declared money is REPORTED, not silently reread")
eq([(r["units"], r["amount"]) for r in dis["rows"] if r["employee_name"] == "Asha"], [(542, 0.0)],
   "…and the FILE's declaration is what is used, because the file is what is being read")

print("\nQ. the day is not optional, and a wide export with no date column says so")
nodate = feed.normalize(wide_table(), catalog=WIDE_CAT,
                        calibration={**WIDE_CAL, "column_bindings": {"employee": "Worker"},
                                     "column_synonyms": {"business_date": ["__nothing__"]}})
ok(nodate["rows"] == [] or all(r["business_date"] for r in nodate["rows"]),
   "no row is ever landed without a day")


src = open(os.path.join(_HERE, "app/modules/commcalc/pos_report_feed.py")).read()
code = re.sub(r'"""[\s\S]*?"""', "", src)
print("\nK. RULE TWO — no tenant, vendor or category is spelled in the code")
def spells(text, word):
    """Whole-word search. A substring scan is useless here: 'ups' is inside 'upsert' and 'setup', and a
    check that cannot tell those apart would either be red forever or be deleted."""
    return re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(word), text.lower()) is not None

FORBIDDEN = ("ups", "theupsstore", "drop off", "dropoff", "2nd day", "second day", "third day",
             "notary", "mailbox", "logistics", "shopify", "boost", "total wireless")
acode = re.sub(r'"""[\s\S]*?"""', "", open(os.path.join(_HERE, "app/modules/commcalc/pos_report_sweep.py")).read())
for word in FORBIDDEN:
    ok(not spells(code, word),
       "the feed's executable text does not spell %r (it is config, or the tenant's own label)" % word)
    ok(not spells(acode, word), "the adapter's executable text does not spell %r" % word)
ok(spells("a notary service", "notary") and not spells("upsert setup", "ups"),
   "control: the word scan finds a real mention and is not fooled by 'upsert' or 'setup'")

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
