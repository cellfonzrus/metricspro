"""Harness — the three FEED-SHAPE defects that silently corrupt a config-driven import.

DB-FREE. Reproduces each defect on the REAL numbers measured from the first POS line-sales feed
(a 48,876-row 'Sales By Product' export, Jan 2025 – Aug 2026, one store) and its companion
'Sales By Location' summary, then proves the fix.

MEASURED GROUND TRUTH (the location summary, which the line file must reproduce exactly):
    Gross Sales   4,604,292.43        Net Quantity   33,013
    Total Cost    3,591,798.85        Quantity Sold  40,944
    Gross Profit  1,012,493.58        Qty Refunded   -7,931

  1. FOOTER/TOTALS ROW. The sheet's last row repeats the whole file's totals with its identity
     columns blank. Ingested as data every total DOUBLES: Total Price summed 9,208,584.86 against a
     true 4,604,292.43. Row count 48,876 parsed = 48,875 records + 1 footer (40,944 + 7,931).
  2. US DATETIME. '06/27/2025 15:52:40' through `date10` stored '06/27/2025' — not ISO, and
     ambiguous with DD/MM on the 18,927 rows (39%) whose day is <= 12.
  3. MULTI-MONTH FILE. One caller-supplied period would book all 20 months to a single label.
"""
import re as _re
import sys, os
from decimal import Decimal

sys.path.insert(0, os.path.dirname(__file__))
PASS, FAIL = [], []


def ok(cond, what):
    (PASS if cond else FAIL).append(what)
    print(("  PASS " if cond else "  FAIL ") + what)


from app.modules.commcalc.feed_shape import period_fields, is_footer_row, category_path
from app.modules.commcalc.merchant_portals import iso_date
from app.modules.commcalc import column_mapping as cm

# ── (1) the footer row ───────────────────────────────────────────────────────────────────────
print("\n(1) FOOTER/TOTALS ROW — ingesting it doubles every total")
REQ = cm.required_fields("pos_product_sales")
ok(REQ == ["trans_id"], f"pos_product_sales declares its identity field: {REQ}")

record = {"trans_id": "Z1321IN6530", "ext_price": 0.0, "gp": 0.0, "quantity": 1.0}
footer = {"trans_id": "", "ext_price": 4604292.43, "gp": 1012493.58, "quantity": 33013.0}
ok(not is_footer_row(record, REQ), "a real line (has an invoice #) is KEPT")
ok(is_footer_row(footer, REQ), "the totals row (no invoice #, but carries the totals) is DROPPED")

# the regression, on the real magnitudes: with the footer in, every sum is exactly doubled
rows = [{"trans_id": f"INV{i}", "ext_price": 4604292.43 / 10} for i in range(10)] + [
    {"trans_id": "", "ext_price": 4604292.43}]
naive = round(sum(r["ext_price"] for r in rows), 2)
kept, dropped = cm.drop_footer_rows(list(rows), "pos_product_sales", {"org_id": "x"})
fixed = round(sum(r["ext_price"] for r in kept), 2)
ok(naive == 9208584.86, f"PRE-FIX reproduces the doubling: {naive:,.2f} (true 4,604,292.43)")
ok(fixed == 4604292.43, f"POST-FIX ties to the location summary: {fixed:,.2f}")
ok(dropped == 1, "exactly one footer row reported, never silently swallowed")
ok(len(kept) == 10, "every real record survives")

# the shape rule must not fire where it cannot be proven
ok(cm.drop_footer_rows([{"a": 1}], "no_such_report_key", {})[1] == 0,
   "a report with no declared identity is returned UNTOUCHED (rule cannot fire)")
ok(not is_footer_row({"trans_id": ""}, []), "no required fields declared -> never a footer")
ok(not is_footer_row({"trans_id": "0"}, ["trans_id"]), "'0' is a real identity, not a blank")

# a no-serial inventory row is a RECORD, not a footer (the 72 On Order / Back Order rows)
IREQ = cm.required_fields("pos_inventory_listing")
ok(IREQ == ["sku"], f"pos_inventory_listing keys on SKU, not serial: {IREQ}")
ok(not is_footer_row({"sku": "CLVZSA006970", "imei": "", "status": "On Order"}, IREQ),
   "an ordered-but-not-received row (no serial) is KEPT, not mistaken for a footer")

# ── (2) the US datetime ──────────────────────────────────────────────────────────────────────
print("\n(2) US DATETIME — date10 stored a non-ISO, DD/MM-ambiguous string")
ok(cm.apply_transform("06/27/2025 15:52:40", "date10") == "06/27/2025",
   "PRE-FIX reproduces it: date10 -> '06/27/2025' (not ISO)")
ok(cm.apply_transform("06/27/2025 15:52:40", "date_auto") == "2025-06-27",
   "POST-FIX: date_auto -> '2025-06-27'")
# the ambiguous half: day <= 12 on both sides. 07/08/2025 must be 8 July, never 7 August.
ok(cm.apply_transform("07/08/2025 09:00:00", "date_auto") == "2025-07-08",
   "an ambiguous cell (both parts <= 12) resolves MM/DD, not DD/MM")
ok(cm.apply_transform("not a date", "date_auto") is None, "an undatable cell -> None, never a guess")
ok(cm.apply_transform("", "date_auto") is None, "a blank cell -> None")

print("  -- iso_date REGRESSION: every format it already accepted still parses --")
for src, exp in [("2025-06-27", "2025-06-27"), ("08-12-2026", "2026-08-12"),
                 ("Aug 12, 2026", "2026-08-12"), ("12 Aug 2026", "2026-08-12"),
                 ("2026-08-12T10:00:00", "2026-08-12"), ("8/3/26 4:04 PM", "2026-08-03")]:
    ok(iso_date(src) == exp, f"iso_date({src!r}) == {exp}")

# ── (3) the multi-month file ─────────────────────────────────────────────────────────────────
print("\n(3) MULTI-MONTH FILE — one period label would mis-book 20 months")
ok(cm.period_source_field("pos_product_sales") == "trans_date",
   "the period is derived from the report's own date field")
ok(cm.period_source_field("pos_inventory_listing") is None,
   "a report with no date field derives no period (a snapshot has none)")

# the real span: 2025-01 .. 2026-08, with the measured per-month row counts
SPAN = [("2025-01", 2220), ("2025-06", 3239), ("2025-12", 6110), ("2026-01", 3087), ("2026-08", 1056)]
sample = []
for ym, n in SPAN:
    sample += [{"trans_id": f"{ym}-{i}", "trans_date": f"{ym}-15"} for i in range(n)]
stamped, dated = cm.derive_row_periods(list(sample), "pos_product_sales")
months = {}
for r in stamped:
    months[r["period"]] = months.get(r["period"], 0) + 1
ok(dated == len(sample), f"every dated row stamped ({dated:,} rows)")
ok(months == {"January 2025": 2220, "June 2025": 3239, "December 2025": 6110,
              "January 2026": 3087, "August 2026": 1056},
   f"each row books to ITS OWN month: {months}")
ok(len(months) == 5, "a 5-month sample yields 5 period labels, not 1")

ok(period_fields("2025-06-27") == {"period": "June 2025", "period_month": 6, "period_year": 2025},
   "period label matches the canonical '%B %Y' spelling every read matches")
ok(period_fields("06/27/2025") == {}, "a NON-ISO date derives NOTHING (caller must parse first)")
ok(period_fields("") == {} and period_fields(None) == {}, "blank/None derive nothing")
ok(period_fields("2025-13-01") == {}, "an impossible month derives nothing, never a wrong label")

undated = [{"trans_id": "A", "trans_date": None}, {"trans_id": "B", "trans_date": "2025-06-27"}]
rows2, n2 = cm.derive_row_periods(undated, "pos_product_sales")
ok(n2 == 1 and "period" not in rows2[0], "an undated row is left UNSTAMPED, not booked to a guess")

# ── (4) the category path ────────────────────────────────────────────────────────────────────
print("\n(4) HIERARCHICAL CATEGORY — one cell feeds both category and department")
CAT = " >> Activations (Price Sheet) >> Verizon Wireless >> Cellular Equipment >> Customer Provided Device"
ok(category_path(CAT) == ("Activations (Price Sheet)", "Customer Provided Device"),
   "top level and leaf are both recovered")
ok(cm.apply_transform(CAT, "category_top") == "Activations (Price Sheet)", "category_top transform")
ok(cm.apply_transform(CAT, "category_leaf") == "Customer Provided Device", "category_leaf transform")
ok(cm.apply_transform(CAT, "text") == CAT.strip(), "the FULL path is still kept on `category`")
ok(category_path("") == ("", ""), "a blank category yields no department")
ok(category_path("Accessories") == ("Accessories", "Accessories"), "a flat category is its own leaf")

# ── (5) the layouts are wired end to end ─────────────────────────────────────────────────────
print("\n(5) LAYOUTS — the real export headers map to real columns")
SALES_HDR = ["Invoice #", "Invoiced By", "Invoiced At", "Sold By", "Tendered By", "Sold On",
             "Invoice Comments", "Customer", "Product SKU", "Tracking #", "Sold As Used",
             "Contract #", "Product Name", "Vendor SKU", "Refund", "Quantity", "Unit Cost",
             "Unit Price", "Total Cost", "Total Price", "List Price", "Selling Price",
             "Original Price", "Adjusted Price", "Net Profit", "Gross Profit", "Carrier Price",
             "Net Sales", "Pricing Discounts", "Sold For", "Total Product Coupons", "Channel",
             "Region", "District", "Category", "Location Type"]
INV_HDR = ["Location", "Product SKU", "Product Name", "Tracking #", "Quantity", "Unit Cost",
           "Total Cost", "Status", "Vendor", "Vendor SKU", "Manufacturer SKU", "Bar Code",
           "Category", "Warehouse Location", "Discontinued Date", "Do Not Sell", "Do Not Order",
           "Special Order", "EOL", "Write Off", "Refund Period (days)", "Channel", "Region",
           "District", "Location Type", "Used"]
for key, hdr in (("pos_product_sales", SALES_HDR), ("pos_inventory_listing", INV_HDR)):
    sug = {s["target_field"]: s for s in cm.suggest(hdr, key)}
    unmatched = sorted(f for f, s in sug.items() if not s.get("suggested_source"))
    ok(not unmatched, f"{key}: every declared field finds its header (unmatched: {unmatched})")
    # PIN UPDATED 2026-09-20 (landing identity): the by-product layout lands in its OWN table (mig 1011) — landed in
    # raw_sales it double-counted against the line-level rows and its slice replace deleted them (org f4f1c16e…).
    ok(cm.TABLE_MAP[key] in ("raw_sales_product", "inventory_aging_device"),
       f"{key} targets {cm.TABLE_MAP[key]} (the product table of mig 1011 / the existing inventory table)")

# the six redundant money columns must NOT each be mapped (that would book the same money 6x)
sales_fields = {f[0] for f in cm.TARGET_FIELDS["pos_product_sales"]}
ok("ext_price" in sales_fields, "one price column is mapped (ext_price)")
ok(len([f for f in cm.TARGET_FIELDS["pos_product_sales"]
        if f[4] in ("Total Price", "Net Sales", "Sold For", "Selling Price",
                    "Adjusted Price", "Unit Price")]) == 1,
   "exactly ONE of the six identical price columns is mapped — the money is never counted twice")
ok(len([f for f in cm.TARGET_FIELDS["pos_product_sales"]
        if f[4] in ("Gross Profit", "Net Profit")]) == 1,
   "exactly ONE of the two identical profit columns is mapped")

# ══ THE BLANK IDENTIFIER (owner bug report 2026-09-16) ═══════════════════════════════════════════
# The upload could never succeed, and the reason was invisible from the screen. The RQ inventory
# export carries 455 rows, 72 of them ORDERED or BACK-ORDERED units: no handset has arrived, so the
# IMEI cell is blank. apply_transform yields the EMPTY STRING for a blank text cell, Postgres treats
# '' as a real value, and inventory_aging_device_org_imei_uq is UNIQUE on (org_id, imei) — so the
# SECOND such row raises 23505 and the whole import dies. Measured against the live database.
print()
print("— blank identifier -> NULL (owner 2026-09-16) —")
from app.modules.commcalc import feed_shape as fs

ok(apply := (cm.apply_transform("", "text") == ""),
   "REPRODUCE THE CAUSE: a blank text cell maps to the EMPTY STRING, not None")
ok("inventory_aging_device" in fs.UNIQUE_KEY_FIELDS
   and "imei" in fs.UNIQUE_KEY_FIELDS["inventory_aging_device"],
   "the table's unique-key column is registered (a schema fact, mig 216's index)")

rows = [{"imei": "", "sku": "A"}, {"imei": "   ", "sku": "B"},
        {"imei": "353915110000001", "sku": "C"}, {"imei": None, "sku": "D"}]
out, n = fs.blank_keys_to_null(rows, "inventory_aging_device")
ok(n == 2, f"THE FIX: both blank IMEIs become NULL (changed {n})")
ok(out[0]["imei"] is None and out[1]["imei"] is None, "  …blank and whitespace-only both become NULL")
ok(out[2]["imei"] == "353915110000001", "  …a real IMEI is never touched")
ok(out[3]["imei"] is None, "  …an already-NULL key is left alone")
ok(all(r["sku"] for r in out), "  …no other column is disturbed")

# THE PROPERTY THAT MAKES THE INSERT SUCCEED: '' collides in a unique index, NULL does not.
# NOTE: blank_keys_to_null mutates IN PLACE, so every assertion below builds a FRESH fixture. An
# earlier draft of this harness snapshotted `rows` after the call and compared it to itself, which
# is a check that can only ever pass or be meaningless. Caught by running it.
def _fixture():
    # MIRRORS THE REAL FILE: apply_transform returns "" for every blank IMEI cell, so the 72
    # ordered units all carry the SAME value — which is exactly why they collide. ("   " is here
    # to prove whitespace is handled too; it is not what the live rows looked like.)
    return [{"imei": "", "sku": "A"}, {"imei": "", "sku": "B"}, {"imei": "   ", "sku": "C"},
            {"imei": "353915110000001", "sku": "D"}, {"imei": None, "sku": "E"}]

_unfixed = _fixture()
_ukeys = [str(r["imei"]) for r in _unfixed if r["imei"] is not None]
ok(len(_ukeys) != len(set(_ukeys)),
   "WITHOUT the fix the keys COLLIDE — '' twice — which is the 23505 the upload died on")

_fixed, _ = fs.blank_keys_to_null(_fixture(), "inventory_aging_device")
_fkeys = [r["imei"] for r in _fixed if r["imei"] is not None]
ok(len(_fkeys) == len(set(_fkeys)),
   "  …WITH the fix every remaining key is distinct, so the unique index accepts the batch")
ok(sum(1 for r in _fixed if r["imei"] is None) == 4,
   "  …and the three keyless rows all coexist as NULL (NULLs are distinct in a unique index)")

# BYTE-IDENTICAL EVERYWHERE ELSE — the scoping is the whole safety argument.
ok(fs.blank_keys_to_null([{"imei": ""}], "raw_sales")[1] == 0,
   "a table with no unique-key field registered is untouched")
ok(fs.blank_keys_to_null([{"store": "", "sku": ""}], "inventory_aging_device")[1] == 0,
   "a NON-key blank column keeps its empty string — this is not a blanket ''-to-NULL change")
ok(fs.blank_keys_to_null([], "inventory_aging_device")[1] == 0, "empty input is a no-op")
ok(fs.blank_keys_to_null(None, "inventory_aging_device")[1] == 0, "None input is a no-op, not a crash")
ok(cm.blank_keys_to_null(_fixture(), "inventory_aging_device")[1] == 3,
   "reached through column_mapping too, so router.py uses ONE module for every feed-shape rule")

# AND THE WIRING: the pure rule proves nothing unless the ingest path actually calls it.
_RTR = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "app/modules/commcalc/router.py"), encoding="utf-8").read()
_fn = _RTR[_RTR.index("def _ingest_mapped_df("):]
_fn = _fn[:_fn.index("def ", 100)]
ok("column_mapping.blank_keys_to_null(mapped, table)" in _fn,
   "_ingest_mapped_df APPLIES the rule — so a real upload of this file now succeeds")

# ── (7) "DOES THIS CELL SAY TOTAL" — ONE HOME, AND IT CANNOT UN-WIRE (§COMMCALC-07.7) ────────────
# THE CLASS: the question had three answers. `is_footer_row` above tests SHAPE (a record carries its
# identity fields). The WORD test had two copies — `merchant_portals._is_totals_row`, which matched a
# SUBSTRING of the first three cells, and `onboarding_intake.TOTAL_WORDS_RE`, which matched the whole
# cell and wrote down why. The laxer one deleted any row whose own first cells merely CONTAINED the
# word. One home now; this section fails the build if a second copy returns or a caller stops asking.
print("\n(7) THE TOTALS WORD — one home, locked")
for word, want in (("Total", True), ("Totals", True), ("totals:", True), ("Grand Total", True),
                   ("Sub-total", True), ("sub total", True), (" TOTAL ", True),
                   ("Total Wireless", False), ("Grand Totaliser", False), ("Subtotals of x", False),
                   ("", False), (None, False), ("Summary", False), ("Report Total", False)):
    ok(fs.is_total_label(word) is want,
       "is_total_label(%r) is %s — the WHOLE cell, never a substring" % (word, want))
ok(fs.is_subtotal_label("Sub-total") and not fs.is_subtotal_label("Grand Total"),
   "a SECTION subtotal is identified separately, because the intake tells the two apart")
ok(fs.is_rollup_label("Summary") and fs.is_rollup_label("Report Total") and fs.is_rollup_label("Total"),
   "a PORTAL export's roll-up vocabulary is the wider question, and includes the plain word")
ok(not fs.is_rollup_label("Summary of charges") and not fs.is_rollup_label("Total Wireless"),
   "…and it is whole-cell too: a document's 'Summary of charges' heading is not a roll-up")

_AP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app/modules/commcalc")


def _executable(rel):
    """A module's source with COMMENTS AND DOCSTRINGS REMOVED — `//`-style line comments do not occur
    in Python, so `#` lines go first and then triple-quoted blocks. Order matters: a docstring that
    quotes a `#` line, or a comment that quotes a quote, makes a source-text lock pass VACUOUSLY."""
    src = open(os.path.join(_AP, rel), encoding="utf-8").read()
    src = "\n".join(_l for _l in src.split("\n") if not _l.lstrip().startswith("#"))
    return _re.sub(r'("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\')', "", src)


_CALLERS = ("merchant_portals.py", "onboarding_intake.py", "pos_report_feed.py")
for rel in _CALLERS:
    body = _executable(rel)
    ok("feed_shape" in body or "_fs." in body,
       "%s dereferences feed_shape for the totals word rather than keeping a copy" % rel)
    ok(not _re.search(r'\(\s*"total"\s*,\s*"totals"', body),
       "%s does not carry its own totals-word tuple" % rel)
    ok(not _re.search(r're\.compile\([^)]*totals\?', body),
       "%s does not compile its own totals regex" % rel)
ok(_re.search(r're\.compile\([^)]*totals\?', _executable("feed_shape.py")) is not None,
   "control: the one home DOES compile it — so the three checks above are reading real text")
# The pair that MUST agree: one SKIPS the export's totals row, the other READS it for the tie-out.
# Two copies of the test agreed only by luck; a disagreement would tie the file's own total out
# against a sum that includes a different row.
for rel, fn in (("merchant_portals.py", "_is_totals_row"), ("onboarding_intake.py", "merchant_totals_row")):
    body = _executable(rel)
    i = body.index("def %s(" % fn)
    j = body.find("\ndef ", i + 1)
    ok("is_rollup_label" in body[i:(j if j > 0 else len(body))],
       "%s.%s asks the one home, so the skipped row and the tied-out row are the same row"
       % (rel[:-3], fn))
ok('"total"' not in _executable("merchant_portals.py"),
   "the substring test that lost a row whose name contains the word is gone, not commented out")

print(f"\nharness_rq_ingest: {len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
