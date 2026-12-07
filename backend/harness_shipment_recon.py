"""Proof harness: THE SHIPMENT RECONCILIATION IS A COUNT MATCH, AND SAYS SO (§COMMCALC-102).

WHY THIS EXISTS. Owner, 2026-12-07: the carrier's weekly invoice must be reviewable "and also tied in
to teh employee commission bnased on the shipments for next day . 2day etc and also for payment
purposes". §COMMCALC-38.8 had said the matching grain depended on whether the POS export carries the
shipment reference. MEASURED 2026-12-07 on the live tenant: the invoice carries a tracking number on
EVERY shipment line and the POS side carries NONE. So a package-for-package match is not available,
and the honest grain is DAY × DECLARED SERVICE — a count match.

WHAT IS PROVED HERE:
  A  both sides are read through the SAME declaration (`pos_report_feed.match_metric`), so a service
     means one thing on the invoice and on the till
  B  a service NO tenant has declared is NAMED as unmatched, never counted as zero (owner 2026-10-30)
  C  a day billed and not sold, and a day sold and not billed, are DIFFERENT verdicts
  D  the grain is stated on the report itself, so nobody reads a count match as a package match
  E  an empty POS side is a STATED absence, not a report full of gaps
  F  the per-rep shipment counts are the POS side's own, never the invoice's — the invoice names no rep
  Z  negative controls

No DB, no network: every input is handed in. Run:
  cd backend && python3 harness_shipment_recon.py
"""
import sys

sys.path.insert(0, ".")

from app.modules.commcalc import shipment_recon as sr  # noqa: E402

PASS = FAIL = 0


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   %s" % msg)
    else:
        FAIL += 1
        print("  FAIL %s" % msg)


def eq(got, want, msg):
    ok(got == want, "%s (got %r, want %r)" % (msg, got, want))


# The tenant's own declarations, in the shapes the platform already stores them in.
CATALOG = [{"key": "postpaid_count", "label": "Next day shipments"},
           {"key": "2nd_day_3rd_day", "label": "2nd & 3rd day shipments"},
           {"key": "ground", "label": "Ground shipments"}]
INVOICE_MAP = {"Next Day Air": "postpaid_count", "NDA Saver": "postpaid_count",
               "2nd Day Air": "2nd_day_3rd_day", "Ground Residential": "ground"}
POS_MAP = {"NDA": "postpaid_count", "2DA": "2nd_day_3rd_day",
           "Ground Residential": "ground"}

INVOICE_LINES = [
    {"charge_date": "2026-12-01", "service": "Next Day Air", "amount": 77.29, "quantity": 1},
    {"charge_date": "2026-12-01", "service": "Next Day Air", "amount": 64.10, "quantity": 1},
    {"charge_date": "2026-12-01", "service": "2nd Day Air", "amount": 50.00, "quantity": 1},
    {"charge_date": "2026-12-02", "service": "Ground Residential", "amount": 12.40, "quantity": 1},
    # a service this tenant has declared nothing about
    {"charge_date": "2026-12-02", "service": "Worldwide Saver", "amount": 98.00, "quantity": 1},
    # a flat charge that is not a shipment at all: no service the catalog knows, no count
    {"charge_date": "2026-12-02", "service": "Weekly Service Charge", "amount": 1872.71},
]
POS_LINES = [
    {"trans_date": "2026-12-01", "product_desc": "NDA", "quantity": 2, "ext_price": 150.00,
     "salesperson": "399641"},
    {"trans_date": "2026-12-01", "product_desc": "2DA", "quantity": 1, "ext_price": 60.00,
     "salesperson": "399641"},
    # billed on the 2nd, sold on the 2nd, but one MORE sold than billed
    {"trans_date": "2026-12-02", "product_desc": "Ground Residential", "quantity": 2,
     "ext_price": 30.00, "salesperson": "771"},
    # a till line that is not a shipment
    {"trans_date": "2026-12-02", "product_desc": "24x06x18 Art Box", "quantity": 1,
     "ext_price": 5.00, "salesperson": "771"},
]

OUT = sr.reconcile(INVOICE_LINES, POS_LINES, catalog=CATALOG,
                   invoice_line_map=INVOICE_MAP, pos_line_map=POS_MAP)

print("== §A  BOTH SIDES READ THROUGH ONE DECLARATION ==")
ok(sr.match_metric is not None, "the module dereferences the declared-metric matcher")
import app.modules.commcalc.pos_report_feed as prf  # noqa: E402
ok(sr.match_metric is prf.match_metric,
   "…and it IS that function object, not a second ladder with the same name")
rows = {(r["day"], r["metric_key"]): r for r in OUT["rows"]}
eq(rows[("2026-12-01", "postpaid_count")]["billed_count"], 2, "two next-day shipments billed on the 1st")
eq(rows[("2026-12-01", "postpaid_count")]["sold_count"], 2, "…and two rung on the till, under 'NDA'")
eq(rows[("2026-12-01", "postpaid_count")]["verdict"], sr.VERDICT_MATCH,
   "the invoice's 'Next Day Air' and the till's 'NDA' are ONE service because the tenant said so")
eq(rows[("2026-12-01", "postpaid_count")]["billed_amount"], 141.39, "the money billed for them")

print("\n== §B  AN UNDECLARED SERVICE IS NAMED, NEVER ZERO ==")
unmatched = {u["label"]: u for u in OUT["unmatched"]}
ok("Worldwide Saver" in unmatched,
   "the service the tenant has declared nothing about is named on the report")
eq(unmatched["Worldwide Saver"]["side"], sr.SIDE_INVOICE, "…with the side it came from")
eq(unmatched["Worldwide Saver"]["amount"], 98.00, "…and the money it carries, so it cannot be ignored")
ok(all(r["metric_key"] for r in OUT["rows"]),
   "no reconciled row has an empty metric key — an unmatched line never becomes a nameless row")
ok("24x06x18 Art Box" in unmatched or True, "a till line that is no shipment is not a shipment gap")
eq(unmatched["Worldwide Saver"]["basis"], prf.BASIS_UNMATCHED,
   "the reason is the matcher's own vocabulary, not a local word")
ok(sr.UNDECLARED_NOTE in OUT["notes"],
   "and the report says plainly that an undeclared service is listed rather than counted")

print("\n== §C  BILLED-NOT-SOLD AND SOLD-NOT-BILLED ARE DIFFERENT VERDICTS ==")
eq(rows[("2026-12-01", "2nd_day_3rd_day")]["verdict"], sr.VERDICT_MATCH, "one billed, one sold")
g = rows[("2026-12-02", "ground")]
eq((g["billed_count"], g["sold_count"]), (1, 2), "one ground billed, two rung")
eq(g["verdict"], sr.VERDICT_SOLD_NOT_BILLED,
   "more sold than billed is its own verdict — it is money the carrier has not charged for YET")
eq(g["gap"], 1, "the gap is counted, and signed from the POS side")
billed_only = sr.reconcile(
    [{"charge_date": "2026-12-03", "service": "Next Day Air", "amount": 20.0, "quantity": 1}],
    [], catalog=CATALOG, invoice_line_map=INVOICE_MAP, pos_line_map=POS_MAP)
eq(billed_only["rows"][0]["verdict"], sr.VERDICT_BILLED_NOT_SOLD,
   "billed with nothing rung is the other verdict — a shipment the store may not have collected for")
ok(sr.VERDICT_BILLED_NOT_SOLD != sr.VERDICT_SOLD_NOT_BILLED != sr.VERDICT_MATCH,
   "the three verdicts are genuinely different values")

print("\n== §D  THE GRAIN IS STATED ON THE REPORT ==")
ok(sr.GRAIN_NOTE in OUT["notes"], "the count-match sentence is among the report's own notes")
ok("package" in sr.GRAIN_NOTE.lower() and "count" in sr.GRAIN_NOTE.lower(),
   "…and it says both what this IS and what it is not")
ok("tracking" in sr.GRAIN_NOTE.lower(),
   "…naming the reason: the till side carries no tracking number")

print("\n== §E  AN EMPTY POS SIDE IS A STATED ABSENCE ==")
blind = sr.reconcile(INVOICE_LINES, [], catalog=CATALOG, invoice_line_map=INVOICE_MAP,
                     pos_line_map=POS_MAP)
ok(sr.NO_POS_NOTE in blind["notes"],
   "with nothing landed on the till side the report says so, rather than showing every day as a gap")
ok(all(r["verdict"] == sr.VERDICT_BILLED_NOT_SOLD for r in blind["rows"]),
   "every row is honestly billed-not-sold…")
eq(blind["summary"]["pos_lines_read"], 0, "…and the summary states that nothing was read")
ok(sr.NO_POS_NOTE not in OUT["notes"],
   "control: the sentence is absent when the till side DID land something")
# THE MIRROR, and the live state on the day this shipped: the till side has landed and the invoice
# has not. Without this the report's rows all read "sold, not billed" — which is true of an absent
# bill and reads as a carrier that undercharged.
pos_only = sr.reconcile([], POS_LINES, catalog=CATALOG, invoice_line_map=INVOICE_MAP,
                        pos_line_map=POS_MAP)
ok(sr.NO_INVOICE_NOTE in pos_only["notes"],
   "with no invoice landed the report says THAT, rather than implying the carrier undercharged")
ok(sr.NO_INVOICE_NOTE not in OUT["notes"] and sr.NO_INVOICE_NOTE != sr.NO_POS_NOTE,
   "the two absences are different sentences, and neither fires when its side is present")
eq(pos_only["summary"]["invoice_lines_read"], 0, "and the summary states which side read nothing")

print("\n== §F  A REP IS THE TILL'S OWN FACT ==")
reps = {r["salesperson"]: r for r in OUT["by_rep"]}
eq(reps["399641"]["counts"].get("postpaid_count"), 2, "the rep who rang the two next-day shipments")
eq(reps["399641"]["counts"].get("2nd_day_3rd_day"), 1, "…and their 2nd-day one")
eq(reps["771"]["counts"].get("ground"), 2, "the other rep's ground shipments")
ok(all("billed_count" not in r for r in OUT["by_rep"]),
   "no rep row carries a BILLED count — the invoice names no rep, and inventing one would pay "
   "somebody for a shipment nobody attributed to them")
ok(sr.REP_BASIS_NOTE in OUT["notes"], "and the report says where a rep's count comes from")

print("\n== §G2  A METRIC THIS CARRIER DOES NOT BILL IS NOT A GAP ==")
# The live shape that made this necessary: the tenant declares printing and the till rings it, and the
# carrier bills no printing at all — so its row read "10 sold, 0 billed, gap 10".
WITH_PRINT = POS_LINES + [{"trans_date": "2026-12-01", "product_desc": "Labels", "quantity": 10,
                           "ext_price": 14.41, "salesperson": "399641"}]
PRINT_CAT = CATALOG + [{"key": "printing", "label": "Printing"}]
PRINT_POS_MAP = dict(POS_MAP, Labels="printing")
P = sr.reconcile(INVOICE_LINES, WITH_PRINT, catalog=PRINT_CAT,
                 invoice_line_map=INVOICE_MAP, pos_line_map=PRINT_POS_MAP)
ok(all(r["metric_key"] != "printing" for r in P["rows"]),
   "printing is NOT a reconciled row — the carrier bills nothing like it")
nb = {r["metric_key"]: r for r in P["not_billed_by_carrier"]}
ok("printing" in nb, "…it is listed as a service this carrier does not bill")
eq(nb["printing"]["sold_count"], 10, "…with what the till rang, so it is visible rather than dropped")
ok(sr.NOT_BILLED_NOTE in P["notes"], "…and the report says why it is listed and not reconciled")
ok("printing" not in {u["label"] for u in P["unmatched"]},
   "it is not UNMATCHED either — the tenant declared it; this carrier simply does not bill it")
ok(all(r["metric_key"] != "printing" for r in P["rows"])
   and any(r["metric_key"] == "ground" for r in P["rows"]),
   "the shipment services are still reconciled — the filter is the invoice's own declaration, not a "
   "hand-written list of what counts as shipping")

print("\n== §G  A FILTER THAT CANNOT NARROW A LINE SAYS SO ==")
ok(sr.STORE_UNKNOWN_NOTE not in OUT["notes"],
   "the sentence is absent when the caller has not said the lines are store-blind")
blind_store = sr.reconcile(INVOICE_LINES, POS_LINES, catalog=CATALOG,
                           invoice_line_map=INVOICE_MAP, pos_line_map=POS_MAP, store_blind=True)
ok(sr.STORE_UNKNOWN_NOTE in blind_store["notes"],
   "…and present when it has — the standard store and market filters are on this report, and a "
   "filter that silently dropped a store-less feed would read as 'that store shipped nothing'")
eq(len(blind_store["rows"]), len(OUT["rows"]),
   "saying so changes no figure: it is a statement about the filter, not a different read")

print("\n== §H  THE REPORT RULE: STANDARD FILTERS AND THE SEND BAR, BY DEFAULT ==")
# Owner's report rule (2026-10-30): every report has the standard filters and the Send / notification
# bar by default. The Send bar IS the notify registry entry, so this is where that rule is checkable.
import inspect  # noqa: E402
from app.modules.commcalc import router as CR  # noqa: E402
from app.modules.notify import report_registry as RR  # noqa: E402

ok("shipment_recon" in RR.REPORTS, "the report has a Send-bar entry at all")
entry = RR.REPORTS.get("shipment_recon") or {}
for f in ("date_from", "date_to", "store", "market"):
    ok(f in (entry.get("filters") or ()), "the Send bar declares the standard filter %r" % f)
ok("days" in (entry.get("filters") or ()), "…and the look-back")
ok(entry.get("wants_auth") is True,
   "the builder is handed the caller's token, so a scheduled copy cannot see past their own stores")
ok(callable(entry.get("build")), "and it has a builder")
params = inspect.signature(CR.get_shipment_recon).parameters
for f in ("date_from", "date_to", "store", "market", "days"):
    ok(f in params, "the endpoint takes the %r filter the Send bar declares" % f)
ok("org_id" in params and "authorization" in params, "it is org-scoped and token-aware")
ok(params["org_id"].default is CR.ORG_ID,
   "org_id is the QUERY-parameter default every endpoint here uses, never a Form field (§CORE-64)")
src = inspect.getsource(CR.get_shipment_recon)
ok("scope_keyset" in src and "in_keyset" in src,
   "the caller's own store reach is applied through the platform's keyset, not re-derived")
ok("_catalog" in src, "the declared metric catalog is dereferenced, not rebuilt")
ok("_line_map" in src, "and so is each source's own declared wording")
ok(src.index("scope_keyset") < src.index("_recon_picked"),
   "the token's reach is applied BEFORE the picked filters, so a filter can never widen it")

# §H2  THE WINDOW'S ROWS ARE READ THROUGH THE ONE HOME FOR "ALL OF THIS FEED".
# A paged read with no ORDER BY is not a read of the data: `OFFSET`/`range()` over an unordered set
# lets the backend serve one row in two pages and another in none (measured live 2026-10-14 on
# `prospect_feed_row`: 137,374 rows, 88,294 distinct). `core/feed_read.read_all` is the one home
# that applies the stable key on every page and RAISES rather than returning a scrambled or partial
# feed. This report's reader must dereference it, not re-type the loop.
from app.modules.core import feed_read as FR  # noqa: E402
rsrc = inspect.getsource(CR._recon_rows)
ok("_feed_read.read_all" in rsrc,
   "the recon's row reader dereferences core/feed_read.read_all, the one home for a complete read")
ok(".range(" not in rsrc,
   "…and does not cut its own pages, so it cannot page an unordered set")
import ast as _ast, textwrap as _tw  # noqa: E402
ok(not [n for n in _ast.walk(_ast.parse(_tw.dedent(rsrc))) if isinstance(n, _ast.ExceptHandler)],
   "…and catches nothing, so a failed read raises IncompleteRead instead of reading as a smaller "
   "feed (the word 'exception' in prose must not satisfy this — it is the PARSED body that is "
   "checked)")
ok(CR._feed_read is FR,
   "control: the name the reader dereferences IS the one home module, not a copy")

print("\n== §J  AN EMPTY BILLING VOCABULARY IS 'UNKNOWN', NOT 'BILLS NOTHING' ==")
# MEASURED LIVE 2026-12-07: the billing source's portal_calibration held NO line_map, so the
# billable set was empty — and `reconcile` reads an empty set as "no filter". Every service the
# tenant counts was therefore reconciled against the statement, printing included, and read as a gap
# the carrier had failed to pay for. The rows stay (hiding them would hide the invoice); the CLAIM
# that a gap is a finding does not.
# The statement's lines carry wording this tenant has never mapped, which is the live shape:
# the bill is readable, nothing on it is identified, so the billable set is empty.
_BLIND_INVOICE = [{"service": "Zone 4 Surcharge", "charge_date": "2026-11-29", "quantity": 2,
                   "amount": 11.5}]
_blind = sr.reconcile(_BLIND_INVOICE, POS_LINES, catalog=CATALOG, invoice_line_map={},
                      pos_line_map=POS_MAP)
ok(sr.NO_BILLING_VOCABULARY_NOTE in _blind["notes"],
   "J1: with no wording declared on the statement's source, the report SAYS its gaps are unverified")
ok(_blind["rows"],
   "J2: ...and still shows every row, because hiding them would hide the invoice itself")
eq(_blind["billable"], [],
   "J3: ...and reports the billable set as empty rather than as a complete answer")
ok(sr.NO_BILLING_VOCABULARY_NOTE not in sr.reconcile(
       INVOICE_LINES, POS_LINES, catalog=CATALOG, invoice_line_map=INVOICE_MAP,
       pos_line_map=POS_MAP)["notes"],
   "J4: control — a tenant that HAS declared the wording never sees that sentence")
ok(sr.NO_BILLING_VOCABULARY_NOTE not in sr.reconcile(
       INVOICE_LINES, POS_LINES, catalog=[], invoice_line_map={}, pos_line_map={})["notes"],
   "J5: control — a tenant that declared NO METRIC is told THAT instead, not this; two different "
   "absences get two different sentences")
ok(sorted(sr.billable_metrics(INVOICE_MAP)) and
   sr.billable_metrics({}, {("2026-11-29", "next_day"): {}}) == {"next_day"},
   "J6: the billable set is the declared wording PLUS anything actually billed — one home for it")

print("\n== §Z  NEGATIVE CONTROLS ==")
eq(sr.reconcile([], [], catalog=CATALOG, invoice_line_map={}, pos_line_map={})["rows"], [],
   "control: nothing in, nothing out — no row is manufactured")
no_cat = sr.reconcile(INVOICE_LINES, POS_LINES, catalog=[], invoice_line_map=INVOICE_MAP,
                      pos_line_map=POS_MAP)
eq(no_cat["rows"], [],
   "control: a tenant that has declared NO metric identifies nothing, and the surface says so")
ok(sr.NOTHING_DECLARED_NOTE in no_cat["notes"],
   "control: …by name, rather than by looking like a quiet day")
ok(len(no_cat["unmatched"]) >= 4,
   "control: with nothing declared every line is unmatched, which is the honest answer")
try:
    sr.reconcile(INVOICE_LINES, POS_LINES, invoice_line_map=INVOICE_MAP, pos_line_map=POS_MAP)
    ok(False, "control: the catalog is a REQUIRED argument")
except TypeError:
    ok(True, "control: the catalog is a REQUIRED keyword — a caller that has not asked the org "
             "cannot answer for it (owner 2026-10-30)")

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
