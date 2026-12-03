"""TENANT ONBOARDING — the COMMISSION-STATEMENT INTAKE (design stage 3, steps 3.1–3.9). PURE.

Owner (2026-09-20): *"I will not do anything manually — the system should ask me while onboarding
under 3.4 what is considered commission positive or negative. The user does not know how this system
works, they only can upload their existing data … We should be able to take those reports and assign
the existing fields to the uploaded data and SAVE that, use the intelligence to assign the categories
to the fields and ask the user to confirm. Whatever is being uploaded should be able to save is most
important — previously mostly all imports did not save the first time."*

WHAT THIS MODULE IS. Every decision the intake makes about a FILE — which sheet, which row is the
header, which row is the footer and what it says, which column is which and WHY we think so, the two
panels of the 3.4 sign question, the distinct labels with their sign mix, the bucket each label is
pre-placed in and where that guess came from, the five-bucket gross/chargebacks/net card, and the
tie-out against the file's own total — expressed over plain lists and dicts so
`backend/harness_onboarding_intake.py` can run the real rules with no database, no pandas and no
network. The router (`onboarding_intake_*` in commcalc/router.py) does the I/O: it reads the upload,
loads the tenant's saved mapping/rules, calls in here, and writes through the EXISTING writers.

WHAT IT DELIBERATELY DOES NOT DO (duplicate-check, CLAUDE.md build gate):
  · it does not classify a line — `commission_ledger.classify_line / build_row / summarize` do;
  · it does not decide direction — `commission_ledger.direction / booked_amount` under a NAMED
    convention (`commission_ledger.CONVENTIONS`, mig 1006 + 1008);
  · it does not derive a footer of its own — it calls `feed_shape.is_footer_row` with the identity
    list the router takes from `column_mapping.identity_fields` (the mig-1004 rule);
  · it does not guess header→field matches on its own — `column_mapping.suggest` does; this module
    only ATTACHES PROVENANCE (from your file / house default for <carrier> / your earlier choice)
    and three sample values, which is what a person needs to confirm a proposal;
  · it does not persist — the mapping goes through `POST /commcalc/column-mapping` (the ONE writer,
    §25.11), the bucket rules through `POST /commcalc/commission-category-map`, the lines through the
    ledger importer, and the resumable state through mig 1007's two tables.
  · it never names a carrier, tenant or product (RULE TWO): the carrier is a row the router hands in
    as `carrier_code` + `carrier_label`; the "house default" provenance is the house org's rows for
    that code, never a branch.

STAGE B (2026-09-20) — sales / POS / inventory / "other" reports on the SAME spine (design §2, 2.0–2.6):
`source_kind` names the kind, `target_table` the landing table (an EXISTING one, or none for 'other'),
`identity_fields` the report's own identity list, and the verify block always carries our numbers beside
the file's. The Stage-2 section below adds: the shared store / rep RESOLUTION shape (`resolve_stores`,
`resolve_reps` — the router hands in the §13a chain; zero unresolved is the exit gate), the verify numbers
per kind (`sales_verify`, `inventory_verify`, `other_summary`, `simple_tie`), the gate (`stage2_refusals`),
and the rail's Stage-4 `verify_table` + Stage-5 `runbook`. Nothing here lands a row: the router's
`_intake_land` calls the existing importer / snapshot writer per kind.
"""
import re
from datetime import datetime

from app.modules.commcalc import commission_ledger as CL
from app.modules.commcalc import column_mapping as CM      # the layout → table registry (dereferenced, never copied)
from app.modules.commcalc import multisheet
from app.modules.commcalc import feed_shape as _fs
from app.modules.commcalc.feed_shape import is_footer_row, period_fields
from app.modules.commcalc import invoice_tenders as _invoice_tenders     # 2026-09-21 — the invoice tender split (pure)

# ── vocabulary ──────────────────────────────────────────────────────────────────────────────────
SOURCE_KINDS = ("commission", "sales", "inventory", "pos", "invoice", "x_report", "merchant_payments", "bill_payments", "other")
SOURCE_KIND_LABELS = {
    "commission": "Commission statement", "sales": "Sales report", "inventory": "Inventory report",
    "pos": "POS report",
    "invoice": "Sales by invoice with tender types",
    "x_report": "X-report (POS daily takings by tender, per store)",
    "merchant_payments": "Merchant / card-processor settlement report",
    "bill_payments": "Bill-payment report from the carrier's processor",
    "other": "Other report (anything else)",
}
# THE 2.0 "OTHER REPORTS" PICKER (Stage C, owner 2026-09-20: "other reports land in their respective
# categories if such a report is present for that carrier"): the KNOWN kinds each have a destination
# that already exists on the platform; free-text `other` stays RECORDED + red. The picker is this
# tuple; a kind's hint says what the report is, never who sends it (RULE TWO).
OTHER_KINDS = ("x_report", "merchant_payments", "bill_payments", "other")
OTHER_KIND_HINTS = {
    "x_report": "the POS's end-of-day tender matrix (cash / card / other per store) — one file per day; "
                "lands where every closing cash / card recon already reads",
    "merchant_payments": "the card processor's settlement export (per merchant, per business day, per card "
                         "brand, with fees) — the processor side of the daily card tally",
    "bill_payments": "the carrier processor's bill-payment transactions — the feed the bill-pay coverage "
                     "recon and the P&L carve-out read. If your carrier sends none, the intake EXTRACTS bill "
                     "payments from your sales export instead (see the Bill Payments report)",
    "other": "anything else — recorded as received with its columns, row count and money totals; the file "
             "is kept; nothing is written into a table until an owner names one",
}
# WHERE EACH KIND LANDS (Stage B, 2026-09-20; Stage C adds the three typed 'other' kinds) — the EXISTING
# destination tables (index §2, §11a, §12a, §23b), never a sibling raw_* table: a sales / POS export →
# raw_sales through the mapped importer, an inventory listing → inventory_aging_device through the
# snapshot writer, a commission statement → the ledger, an X-report → pos_tender_summary through the
# X-report import, a merchant settlement → merchant_settlement_day (mig 955) through the portal
# normalizers, a carrier bill-pay report → the processor daily-tx feed the coverage recon reads (the
# layout names WHICH feed table — see BILLPAY_FEED_TABLES). Free-text 'other' has NO destination
# table; it is recorded as RECEIVED with its headers and row count, never faked into a table and never
# dropped (see other_summary / the router's commit).
# The mapped kinds DEREFERENCE the layout registry (column_mapping.TABLE_MAP, the one home of "which
# table a layout lands in" — 2026-09-20): a sales export → the line-level table, a POS by-product
# export → its OWN product-level table (owner decision; mig 1011), inventory → the snapshot table.
# Spelling a table here again was the second copy that let the two drift.
SOURCE_KIND_TARGET = {"commission": CL.LEDGER_TABLE, "sales": CM.TABLE_MAP["sales"], "pos": CM.TABLE_MAP["pos_product_sales"],
                      "invoice": CM.TABLE_MAP["sales_by_invoice"],
                      "inventory": CM.TABLE_MAP["pos_inventory_listing"],
                      "x_report": "pos_tender_summary", "merchant_payments": "merchant_settlement_day",
                      "bill_payments": "raw_ma_daily_tx"}
# The processor bill-pay feed tables the mig-939 coverage recon resolves between
# (router._billpay_processor_by_store_day). A bill-pay report lands in the one its LAYOUT targets;
# the org's configured processor picks the default layout (config, never a carrier branch here).
BILLPAY_FEED_TABLES = ("raw_ma_daily_tx", "raw_epay_daily_tx")
# Kinds whose file is NOT a header + records table mapped through column_mapping: the X-report is a
# per-store tender MATRIX read by the existing X-report parser; a merchant settlement is read by the
# portal normalizers' own header-synonym map. Both skip 2.3 (nothing to map by hand).
MATRIX_KINDS = ("x_report", "merchant_payments")
# a matrix kind has no layout, so its instance key's third slot is a fixed word: one X-report instance
# per POS source, one settlement instance per portal (mirrored by stage2.tsx's ikey())
MATRIX_INSTANCE_SLOT = {"x_report": "x_report", "merchant_payments": "settlement"}
# The column-mapping REPORT KEY (column_mapping.TARGET_FIELDS / TABLE_MAP) each kind maps through —
# the default LAYOUT; a kind may offer several layouts that land in the same table (layouts_for_kind).
REPORT_KEY_BY_KIND = {"commission": CL.mapping_report_key(""), "sales": "sales", "pos": "pos_product_sales",
                      "invoice": "sales_by_invoice",
                      "inventory": "pos_inventory_listing", "bill_payments": "ma_daily_tx"}
LAYOUT_LABELS = {
    "sales": "daily sales export (store / salesperson / product lines)",
    "pos_product_sales": "POS product-sales export (one row per invoice line)",
    "sales_by_invoice": "sales by invoice (one row per invoice, one amount column per tender type)",
    "pos_inventory_listing": "POS on-hand inventory listing (one row per unit)",
    "ma_daily_tx": "processor daily-transaction report (account / order type / product / retail cost)",
    "epay_daily_tx": "processor daily transaction detail (terminal / product title / retail)",
}
# The field each kind SUMS for its tie-out, its date, its store, its rep, its transaction id.
KIND_FIELDS = {
    "sales":     {"amount": "ext_price", "gp": "gp", "date": "trans_date", "store": "store",
                  "rep": "salesperson", "txn": "trans_id", "void": "voided"},
    "pos":       {"amount": "ext_price", "gp": "gp", "date": "trans_date", "store": "store",
                  "rep": "salesperson", "txn": "trans_id", "void": "voided"},
    # the invoice export ties on NET SALES by default (the person may pick another money field at 2.5 —
    # INVOICE_TIE_FIELDS); `total` is what the tender columns must add up to; `tax` the invoice's total tax
    "invoice":   {"amount": "net_sales", "gp": "gp", "date": "trans_date", "store": "store",
                  "rep": "salesperson", "txn": "trans_id", "total": "invoice_total", "tax": "tax"},
    "inventory": {"amount": "total_cost", "unit_cost": "unit_cost", "qty": "quantity", "store": "store",
                  "key": "imei", "key2": "serial", "sku": "sku"},
    "commission": {"amount": CL.AMOUNT_FIELD, "store": "store", "rep": "rep_user", "date": "trans_date"},
}
# A bill-pay report's fields depend on its LAYOUT (which processor feed table it lands in): the
# "store" is the processor's own account / terminal id, resolved through storeops.store_merchant_id
# (mig 902) — the SAME map the feed readers resolve through — never through the store-name resolver.
BILLPAY_LAYOUT_FIELDS = {
    "ma_daily_tx":   {"amount": "retail_cost", "date": "tx_date", "store": "account_id", "txn": "order_number",
                      "product": "product_name", "order_type": "order_type"},
    "epay_daily_tx": {"amount": "retail", "date": "settlement_date", "store": "terminal_id", "txn": "transaction_id",
                      "product": "product_title", "order_type": "tx_type"},
}
# The columns a kind MUST have before it may land — what the slice-scoped replace and the tie-out need
# (design §2: period from each row's own date; replace only the slice the file owns = store × dates).
INVOICE_TIE_FIELDS = ("net_sales", "sales", "invoice_total", "subtotal")
KIND_REQUIRED = {"sales": ("store", "trans_date", "ext_price"), "pos": ("store", "trans_date", "ext_price"),
                 "invoice": ("store", "trans_date", "trans_id", "invoice_total"),
                 "inventory": ("store", "sku"), "commission": (CL.AMOUNT_FIELD, "product_name"), "other": (),
                 "x_report": (), "merchant_payments": ()}
BILLPAY_LAYOUT_REQUIRED = {"ma_daily_tx": ("account_id", "tx_date", "retail_cost", "product_name"),
                           "epay_daily_tx": ("terminal_id", "settlement_date", "retail", "transaction_id")}
STATEMENT_TYPE_DEFAULT = CL.LEDGER_STATEMENT_TYPE_DEFAULT      # ONE home (commission_ledger; index §30.15)
INVENTORY_NONE_KEY = "inventory:none:none"          # the explicit "no inventory export" choice (design §6.6)

STAGE_COMMISSION = "3"
STAGE_SALES = "2"
KIND_STAGE = {"commission": STAGE_COMMISSION, "sales": STAGE_SALES, "pos": STAGE_SALES, "invoice": STAGE_SALES,
              "inventory": STAGE_SALES, "other": STAGE_SALES,
              "x_report": STAGE_SALES, "merchant_payments": STAGE_SALES, "bill_payments": STAGE_SALES}


def kind_fields(kind, layout=None):
    """The KIND_FIELDS entry, or the layout's entry for a bill-pay report (its fields depend on which
    processor feed table the layout lands in). None for a kind with no mapped fields."""
    k = _s(kind).lower()
    if k == "bill_payments":
        return BILLPAY_LAYOUT_FIELDS.get(_s(layout)) or BILLPAY_LAYOUT_FIELDS[REPORT_KEY_BY_KIND["bill_payments"]]
    return KIND_FIELDS.get(k)


def kind_required(kind, layout=None):
    k = _s(kind).lower()
    if k == "bill_payments":
        return BILLPAY_LAYOUT_REQUIRED.get(_s(layout)) or BILLPAY_LAYOUT_REQUIRED[REPORT_KEY_BY_KIND["bill_payments"]]
    return KIND_REQUIRED.get(k, ())
STEPS = [
    ("3.1", "Upload the statement"),
    ("3.2", "Sheet, header row, footer"),
    ("3.3", "Confirm the columns"),
    ("3.4", "Which sign is money earned"),
    ("3.5", "Labels found in the file"),
    ("3.6", "Put every label in a bucket"),
    ("3.7", "Store / account attribution"),
    ("3.8", "Our totals beside the file's"),
    ("3.9", "Confirm this statement"),
]
STEPS_STAGE2 = [
    ("2.0", "What do you have?"),
    ("2.1", "Upload the export"),
    ("2.2", "Sheet, header row, footer"),
    ("2.3", "Confirm the columns"),
    ("2.4", "Stores and reps"),
    ("2.5", "Our numbers beside the file's"),
    ("2.5a", "What counts as an activation"),
    ("2.5b", "Tender types and tax columns"),
    ("2.6", "Confirm this export"),
]
# 2.5a (owner 2026-09-21): the line-level sales export's activation TYPES (new activation / upgrade /
# bring-your-own-device / port-in) and the Executive-MTD line buckets (phones, bill payments …) are
# MAPPED here from the file's own words — the rules live in the two existing config homes
# (accessory_config.activation_details_rules, exec_metric_config); the step reads and writes them
# through the router's /onboarding/intake/line-class. The gate below refuses to call a landed export
# verified while not one line can be told apart as an activation type, unless the person attests.
STEP_LINE_CLASS = "2.5a"
# 2.5b (owner 2026-09-21): an INVOICE export's tender columns — "which columns are tender types, and what
# kind of payment is each?" — proposed from the header words through the one tender vocabulary
# (closing.router.TENDER_VOCAB / tender_class), confirmed, remembered as closing_tender_map rows
# (report='invoice'), landed one row per (invoice, column); the tax component columns ride along.
STEP_TENDER_COLUMNS = "2.5b"
STEPS_STAGE4 = [("4.1", "Every source, verified"), ("4.2", "Sign-off")]
STEPS_STAGE5 = [("5.1", "Monthly runbook")]
STEPS_BY_STAGE = {"2": STEPS_STAGE2, "3": STEPS, "4": STEPS_STAGE4, "5": STEPS_STAGE5}
STEP_KEYS = [k for k, _ in STEPS]
STEP_KEYS_STAGE2 = [k for k, _ in STEPS_STAGE2]
ALL_STEP_KEYS = [k for st in ("2", "3", "4", "5") for k, _ in STEPS_BY_STAGE[st]]
STATUS_NOT_STARTED, STATUS_IN_PROGRESS, STATUS_NEEDS_INPUT, STATUS_VERIFIED = (
    "not_started", "in_progress", "needs_input", "verified")
# 'retired' (2026-09-21): a line that was FILED WRONG (a report added under the wrong card) is retired
# with a reason and a name — kept on the record, out of the verify table, the runbook and the sign-off.
# Never a manual DB edit; POST /onboarding/intake/retire. Nothing it landed is touched by retiring it.
STATUS_RETIRED = "retired"
STATUSES = (STATUS_NOT_STARTED, STATUS_IN_PROGRESS, STATUS_NEEDS_INPUT, STATUS_VERIFIED, STATUS_RETIRED)

# THE THREE PROVENANCES (design §0.3). There is no fourth, and none of them is "another carrier".
PROV_FILE = "from your file"
PROV_HOUSE = "house default"            # rendered as "house default for <carrier>"
PROV_EARLIER = "your earlier choice"
PROV_GUESS = "guess"                    # a neutral keyword hint, flagged as such
PROVENANCES = (PROV_FILE, PROV_HOUSE, PROV_EARLIER, PROV_GUESS)

# The 3.4 answers, verbatim on screen: "In this file, is money you EARNED positive or negative?"
SIGN_QUESTION = "In this file, is money you EARNED positive or negative?"
SIGN_POSITIVE, SIGN_NEGATIVE = "positive", "negative"
SIGN_ANSWERS = (SIGN_POSITIVE, SIGN_NEGATIVE)
# Both answers NET a reversal into the bucket it reverses (design §3.6): the same money coming back
# is booked NEGATIVE in its own bucket, never abs()-ed, never a sixth bucket.
SIGN_ANSWER_TO_CONVENTION = {SIGN_POSITIVE: CL.SIGN_PAYOUT_POSITIVE,
                             SIGN_NEGATIVE: CL.SIGN_PAYOUT_NEGATIVE_NETTED}
CONVENTION_TO_SIGN_ANSWER = {
    CL.SIGN_PAYOUT_POSITIVE: SIGN_POSITIVE,
    CL.SIGN_PAYOUT_NEGATIVE_NETTED: SIGN_NEGATIVE,
    # a mapping declared through the older wizard as payout_negative is ALSO "earned is negative";
    # the intake displays it as such and, on commit, re-declares the netted form.
    CL.SIGN_PAYOUT_NEGATIVE: SIGN_NEGATIVE,
}

# THE BUCKETS ARE THE REGISTRY (commcalc.commission_bucket, mig 1009; owner 2026-09-20 "the user should
# be able to define the buckets"). Every function below that needs them takes `buckets` — the org's
# merged list from commission_ledger.load_buckets — and falls back to the built-in house defaults
# (the mirror of the 1009 seed) only when none is passed. Nothing here names a bucket key.
BUCKETS = CL.bucket_keys()                       # house-default keys — the FALLBACK, never the truth
BUCKET_LABELS = {b["key"]: b["label"] for b in CL.builtin_buckets()}
UNASSIGNED = "unassigned"
# A label whose TEXT says it is money coming back (design §3.6). Neutral words, no carrier vocabulary.
REVERSAL_WORDS = ("chargeback", "charge back", "charge-back", "deact", "reversal", "clawback",
                  "claw back", "claw-back")
# The neutral keyword hints are the registry's own `hint_words` per bucket (house defaults seeded by
# mig 1009, editable per tenant) — never a dict keyed by bucket in code. Offered as a 'guess', never
# applied silently. This is the house default rendered in the old (pattern, category) shape for any
# caller that still reads it.
KEYWORD_HINTS = [(w, b["key"]) for b in CL.builtin_buckets() for w in b["hint_words"]]
# What a footer's LABEL cell may say (design §3.2: "last row whose label contains total/grand"): the
# WHOLE cell is the word — "Total", "Grand total", "Totals:", "Sub-total" — case-insensitive. Deliberately
# not a substring test: a carrier or product whose NAME contains the word must never be dropped as a
# footer (RULE TWO: no vocabulary of theirs is assumed here). A section SUBTOTAL is a footer too but
# never the file's total.
# DEREFERENCED since §COMMCALC-07.7. The rule, and the reason above for why it is whole-cell and not
# a substring, are the platform's one home for it (`feed_shape`); these names stay so every caller
# here is unmoved, and the expression they bind to is no longer a second copy that can drift from the
# sibling reader's. `feed_shape` is stdlib-only, so this module stays import-clean.
TOTAL_WORDS_RE = _fs.TOTAL_LABEL_RE
SUBTOTAL_RE = _fs.SUBTOTAL_LABEL_RE


def bucket_keys(buckets=None):
    return CL.bucket_keys(buckets)


def bucket_labels(buckets=None):
    return {b["key"]: b["label"] for b in CL.active_buckets(buckets)}

LABEL_FIELD, SUBLABEL_FIELD, AMOUNT_FIELD = "product_name", "order_type", CL.AMOUNT_FIELD
BLANK_LABEL = "(blank)"
HEADER_TEXT_RATIO = 0.6       # design §3.2: ≥60% of the cells are non-numeric strings
NEXT_ROW_FILL_RATIO = 0.5     # …and the next row is mostly populated
SAMPLES_PER_FIELD = 3
SIGN_PANEL_ROWS = 3
MONEY_HEADER_WORDS = ("amount", "gross", "net", "total", "commission", "paid", "payout", "payable",
                      "spiff", "residual", "rebate", "margin", "price", "cost", "$", "fee", "credit",
                      "debit", "balance", "earn")


# ── small helpers ───────────────────────────────────────────────────────────────────────────────
def _sf(v):
    from app.modules.commcalc.calculator import safe_float
    return safe_float(v)


def _s(v):
    return "" if v is None else str(v).strip()


def money(x):
    return round(float(x or 0.0), 2)


_NUM_RE = re.compile(r"^\(?[-+]?[$£€]?\s*[\d,]*\.?\d+\s*\)?$")


def is_number_text(s):
    """Does this cell READ as a number (money spellings included)? '' is not a number."""
    t = _s(s)
    if not t or t.lower() in ("nan", "none", "nat"):
        return False
    return bool(_NUM_RE.match(t.replace(" ", "")))


def slug(text):
    """A stable key from a display string: lower, [a-z0-9_] only, no leading/trailing '_'. DEREFERENCES
    the ledger's one slug (commission_ledger.ledger_slug) — the intake's keys and the ledger's identity
    are built from the same function (index §30.15)."""
    return CL.ledger_slug(text)


def source_report_key(carrier_code, statement_type=STATEMENT_TYPE_DEFAULT):
    """The tenant's OWN rule-set namespace for (carrier, statement type) — the commission_category_map
    `source_report` and the commission_ledger `source_report` this intake writes under. A statement
    type is a ROW-LIKE key, not a branch: a carrier that sends a separate residual file gets a second
    key the same way (design §3.1). DEREFERENCES the ONE ledger identity derivation
    (commission_ledger.ledger_source_report, index §30.15) — the older wizard and the MA refresh land
    under the same key through the same function."""
    return CL.ledger_source_report(carrier_code, statement_type or STATEMENT_TYPE_DEFAULT)


def instance_key(source_kind, carrier_id, statement_type=STATEMENT_TYPE_DEFAULT):
    """The Stage-3 instance a stage_state row is keyed by (design §4): one per carrier × statement
    type. Nothing from one instance prefills another."""
    return f"{source_kind}:{_s(carrier_id)}:{slug(statement_type or STATEMENT_TYPE_DEFAULT)}"


def stage2_instance_key(source_kind, source_ref, layout_or_name):
    """The Stage-2 instance key: `sales:<pos source>:<layout>` / `inventory:<pos source>:<layout>` /
    `other:<pos source or 'file'>:<the name the person typed>`. The POS source is a code the person
    picked or typed (a row, never a branch); one file per (source, layout) — a second POS is a second
    instance, prefilled from nothing of the first."""
    kind = _s(source_kind).lower()
    if kind not in KIND_STAGE or kind == "commission":
        raise ValueError("stage-2 kinds are sales | pos | invoice | inventory | x_report | merchant_payments | bill_payments | other")
    return f"{kind}:{slug(source_ref) or 'file'}:{slug(layout_or_name) or 'report'}"


def kind_of_instance(ikey):
    return _s(ikey).split(":", 1)[0]


def stage_of_kind(kind):
    return KIND_STAGE.get(_s(kind).lower(), STAGE_SALES)


def layouts_for_kind(kind, table_map):
    """The column-mapping report keys a kind may map through — every registered key whose target is
    the kind's destination table (column_mapping.TABLE_MAP is the registry; nothing here names a
    POS). The kind's default layout comes first."""
    kind = _s(kind).lower()
    tgt = SOURCE_KIND_TARGET.get(kind)
    if not tgt or kind in MATRIX_KINDS:
        return []          # a matrix kind is read by its own parser; nothing to map through a layout
    # a bill-pay report may land in EITHER processor feed table — every layout targeting one is offered
    targets = set(BILLPAY_FEED_TABLES) if kind == "bill_payments" else {tgt}
    default = REPORT_KEY_BY_KIND.get(kind)
    keys = [k for k, t in (table_map or {}).items() if t in targets]
    keys.sort(key=lambda k: (k != default, k))
    return [{"report_key": k, "label": LAYOUT_LABELS.get(k, k.replace("_", " ")), "default": k == default,
             "target_table": (table_map or {}).get(k)}
            for k in keys]


# ── 3.2 detect: sheet, header row, records ──────────────────────────────────────────────────────
def _row_cells(row):
    return [_s(c) for c in (row or [])]


def detect_header_row(grid, max_scan=50):
    """The first row where ≥60% of its non-blank cells are non-numeric strings AND one of the next
    few rows is mostly populated (design §3.2). None when nothing qualifies (an empty sheet). A title
    block above the real header is skipped because its rows have one or two cells."""
    rows = [_row_cells(r) for r in (grid or [])]
    if not rows:
        return None
    width = max(len(r) for r in rows) or 1
    for i in range(min(len(rows), max_scan)):
        cells = [c for c in rows[i] if c]
        if len(cells) < 2 or len(cells) < width * 0.5:
            continue
        text = [c for c in cells if not is_number_text(c)]
        if len(text) / len(cells) < HEADER_TEXT_RATIO:
            continue
        # …and one of the next few rows is mostly populated (a statement may put a subtotal or a
        # blank line right under its header; a title block never has a populated row under it)
        need = max(1, int(len(cells) * NEXT_ROW_FILL_RATIO))
        for j in range(i + 1, min(i + 4, len(rows))):
            if len([c for c in rows[j] if c]) >= need:
                return i
    return None


def records_from_grid(grid, header_row):
    """(headers, records) for a sheet: the header row's cells name the columns; every later row that
    is not blank and not a header echo (multisheet.is_header_echo — the SAME rule the multi-sheet
    stitcher uses) becomes a {header: cell} record. A blank header cell is named by position."""
    rows = [_row_cells(r) for r in (grid or [])]
    if header_row is None or header_row >= len(rows):
        return [], []
    raw_hdr = rows[header_row]
    headers = [h or f"column_{i + 1}" for i, h in enumerate(raw_hdr)]
    # de-duplicate repeated headers positionally so a repeated name never swallows a column
    seen = {}
    for i, h in enumerate(headers):
        if h in seen:
            seen[h] += 1
            headers[i] = f"{h} ({seen[h]})"
        else:
            seen[h] = 1
    out = []
    for r in rows[header_row + 1:]:
        if not any(r):
            continue
        if multisheet.is_header_echo(r[:len(raw_hdr)], raw_hdr):
            continue
        rec = {}
        for i, h in enumerate(headers):
            rec[h] = r[i] if i < len(r) else ""
        out.append(rec)
    return headers, out


def stitch_sheets(sheets, sheet_name=None, header_row=None):
    """Pick the primary sheet, detect its header, append continuation sheets, drop header echoes.

    `sheets`: [(name, grid)] in workbook order, every cell already a string. The primary sheet is
    the one with the WIDEST consistent header block (design §3.2); ties go to workbook order. A later
    sheet whose detected header is IDENTICAL (multisheet.same_header) is a continuation page and is
    appended (design §5.6 — continuation sheets are never silently dropped); every sheet is listed
    with its row count and whether it was used, so nothing disappears without a trace.
    `sheet_name` / `header_row` are the person's OVERRIDES (design §3.2: shown and overridable): the
    named sheet becomes primary and the given row its header, whatever the detector thought."""
    detected = []
    for name, grid in (sheets or []):
        forced = (sheet_name is not None and _s(name) == _s(sheet_name))
        hr = header_row if (forced and header_row is not None) else detect_header_row(grid)
        if forced and header_row is None and hr is None and grid:
            hr = 0
        headers, recs = records_from_grid(grid, hr) if hr is not None else ([], [])
        detected.append({"name": name, "header_row": hr, "headers": headers, "records": recs,
                         "rows": len(grid or []), "forced": forced})
    usable = [d for d in detected if d["header_row"] is not None and (d["records"] or d["forced"])]
    if not usable:
        return {"sheet": None, "header_row": None, "headers": [], "records": [],
                "sheets": [{"name": d["name"], "rows": d["rows"], "header_row": d["header_row"],
                            "data_rows": len(d["records"]), "used": False, "role": "unreadable"}
                           for d in detected]}
    primary = next((d for d in usable if d["forced"]), None) or \
        max(usable, key=lambda d: (len(d["headers"]), -detected.index(d)))
    records = list(primary["records"])
    listing = []
    for d in detected:
        if d is primary:
            role, used = "primary", True
        elif d["header_row"] is not None and multisheet.same_header(d["headers"], primary["headers"]):
            role, used = "continuation", True
            records.extend(d["records"])
        else:
            role, used = "other", False
        listing.append({"name": d["name"], "rows": d["rows"], "header_row": d["header_row"],
                        "data_rows": len(d["records"]), "used": used, "role": role})
    return {"sheet": primary["name"], "header_row": primary["header_row"],
            "headers": list(primary["headers"]), "records": records, "sheets": listing}


# ── 3.3 columns: proposal with provenance + samples ─────────────────────────────────────────────
def sample_values(records, header, n=SAMPLES_PER_FIELD):
    """The first n DISTINCT non-blank values a column holds — what tells a person whether a header
    match is right (a header named 'Invoiced At' that holds store names, §25)."""
    out = []
    for r in records or []:
        v = _s((r or {}).get(header))
        if v and v.lower() not in ("nan", "none", "nat") and v not in out:
            out.append(v[:60])
            if len(out) >= n:
                break
    return out


def _header_in_file(header, headers):
    hmap = {h.strip().lower(): h for h in headers if _s(h)}
    return hmap.get(_s(header).lower())


def propose_columns(fields, suggestions, saved_rules, house_rules, headers, records,
                    carrier_label="", overrides=None):
    """One row per platform field: the column we propose, WHERE that proposal came from, and three
    sample values. Precedence (design §3.6's order, applied to columns): the tenant's own saved row
    → the house default for THIS carrier code → the header match `column_mapping.suggest` found in
    the file → nothing. `overrides` ({target_field: header}) is what the person has already chosen on
    screen and wins outright, with provenance 'your earlier choice' only if it equals a saved row,
    else 'from your file'."""
    saved = {r.get("target_field"): r for r in (saved_rules or []) if r.get("target_field")}
    house = {r.get("target_field"): r for r in (house_rules or []) if r.get("target_field")}
    sugg = {s.get("target_field"): s for s in (suggestions or [])}
    overrides = overrides or {}
    out = []
    for f in fields or []:
        tf = f.get("target_field")
        column, prov = "", None
        if tf in overrides:
            column = _header_in_file(overrides.get(tf), headers) or ""
            if column:
                prov = PROV_EARLIER if _s(saved.get(tf, {}).get("source_header")).lower() == column.lower() else PROV_FILE
        if not column and tf in saved:
            column = _header_in_file(saved[tf].get("source_header"), headers) or ""
            prov = PROV_EARLIER if column else None
        if not column and tf in house:
            column = _header_in_file(house[tf].get("source_header"), headers) or ""
            prov = PROV_HOUSE if column else None
        if not column and sugg.get(tf, {}).get("suggested_source"):
            column = _header_in_file(sugg[tf]["suggested_source"], headers) or ""
            prov = PROV_FILE if column else None
        out.append({
            "target_field": tf, "label": f.get("label"), "required": bool(f.get("required")),
            "transform": f.get("transform") or "text",
            "column": column,
            "provenance": prov,
            "provenance_label": (f"house default for {carrier_label or 'this carrier'}" if prov == PROV_HOUSE
                                 else prov),
            "confidence": sugg.get(tf, {}).get("confidence") or "",
            "samples": sample_values(records, column) if column else [],
        })
    return out


def mapping_rules(proposal):
    """The header→field rules the ledger's `column_mapping.apply_mapping` reads, from a confirmed
    proposal — the SAME shape `column_mapping.load_rules` returns, so preview and import cannot
    disagree about what a column means."""
    return [{"target_field": p["target_field"], "source_header": p["column"],
             "transform": p.get("transform") or "text"}
            for p in (proposal or []) if p.get("column")]


def money_columns(headers, records, amount_header, mapped_text_headers=()):
    """Every column that READS as money, with its Σ — so a money column the person did not pick is
    RECORDED with its total, never silently ignored (design §5.9). A column is money when ≥90% of its
    non-blank cells parse as numbers and it is not a text-mapped identifier, and either its header
    says money, or its values carry decimals or negatives (an integer-only id column does not)."""
    skip = {h.strip().lower() for h in mapped_text_headers if _s(h)}
    out = []
    for h in headers or []:
        if _s(h).lower() in skip:
            continue
        vals = [_s((r or {}).get(h)) for r in records or []]
        vals = [v for v in vals if v and v.lower() not in ("nan", "none", "nat")]
        if not vals:
            continue
        nums = [v for v in vals if is_number_text(v)]
        if len(nums) / len(vals) < 0.9:
            continue
        header_says_money = any(w in _s(h).lower() for w in MONEY_HEADER_WORDS)
        has_fraction = any(("." in v and not v.endswith(".0")) for v in nums)
        has_negative = any(_sf(v) < 0 for v in nums)
        if not (header_says_money or has_fraction or has_negative):
            continue
        total = money(sum(_sf(v) for v in nums))
        out.append({"header": h, "sum": total, "cells": len(nums),
                    "is_amount": _s(h).lower() == _s(amount_header).lower()})
    return out


# ── mapped rows: identity, footer ───────────────────────────────────────────────────────────────
def usable(src):
    """The ledger importer's own 'is this a line at all' test, kept identical to router.py's."""
    return bool(src.get(LABEL_FIELD) or src.get(AMOUNT_FIELD) or src.get(SUBLABEL_FIELD))


FOOTER_BLANK_IDENTITY = "blank_identity"      # rule 1 — mig 1004: every identity field blank
FOOTER_SUM_MATCH = "sum_match"                # rule 2 — design §3.2: no label, amount = Σ of every other row
FOOTER_TOTAL_WORD = "total_word"              # rule 3 — design §3.2: the label cell says total / grand total
FOOTER_SUBTOTAL_WORD = "subtotal_word"        # rule 3b — a section subtotal: a footer, never the file's total


def _label_says_total(m):
    """'grand_total' | 'subtotal' | None from the label / sub-label cells (whole words, any case)."""
    for f in (LABEL_FIELD, SUBLABEL_FIELD):
        t = _s(m.get(f))
        if t and TOTAL_WORDS_RE.search(t):
            return "subtotal" if SUBTOTAL_RE.search(t) else "grand_total"
    return None


def split_footer(mapped, identity_fields, mapped_fields=None, amount_field=AMOUNT_FIELD):
    """(kept, footers) — the file's own TOTAL rows, by THREE rules, in order (design §3.2):

      1. the mig-1004 shape rule (`feed_shape.is_footer_row`: every identity field blank, money
         present) with the identity list the router takes from `column_mapping.identity_fields` — the
         same predicate `column_mapping.drop_footer_rows` applies, except the rows are RETURNED so the
         value the file claims can be shown and compared;
      2. a label / sub-label cell that says `total` / `grand total` (or `subtotal` — a section
         subtotal is a footer too, flagged so it is never taken for the file's total);
      3. a row with NO label at all whose amount equals the sum of EVERY other remaining row to the
         cent — the file's total, whatever else the row carries (a statement that stamps the store or
         the run date on its total line defeated rule 1: owner 2026-09-20, the total appeared in 3.6 as
         a "(blank)" label).

    Each footer says which rule caught it (`rule`) and whether it is the grand total or a subtotal.

    `mapped_fields` (the target fields that actually have a column) narrows the identity list to
    the fields the file CAN populate: before the person has confirmed a label/store/date column,
    every row's identity is blank and rule 1 would call the whole file a footer; rule 3 likewise
    needs the LABEL column mapped (else every label is blank). With nothing mapped no rule can fire
    and nothing is dropped — the summary says so."""
    ident = list(identity_fields or [])
    label_mapped = True
    if mapped_fields is not None:
        mf = set(mapped_fields)
        ident = [f for f in ident if f in mf]
        label_mapped = LABEL_FIELD in mf or SUBLABEL_FIELD in mf
    footers, candidates = [], []
    for i, m in enumerate(mapped or []):
        amt = money(_sf(m.get(amount_field)))
        if ident and is_footer_row(m, ident, ()):
            footers.append({"row": i, "raw_amount": amt, "rule": FOOTER_BLANK_IDENTITY, "kind": "grand_total"})
            continue
        said = _label_says_total(m) if label_mapped else None
        if said:
            footers.append({"row": i, "raw_amount": amt, "kind": said,
                            "rule": FOOTER_SUBTOTAL_WORD if said == "subtotal" else FOOTER_TOTAL_WORD})
            continue
        candidates.append((i, m, amt))
    kept = []
    if label_mapped:
        total_all = money(sum(a for (_i, _m, a) in candidates))
        for (i, m, amt) in candidates:
            if label_of(m) == BLANK_LABEL and amt != 0.0 and money(total_all - amt) == amt:
                footers.append({"row": i, "raw_amount": amt, "rule": FOOTER_SUM_MATCH, "kind": "grand_total"})
            else:
                kept.append(m)
    else:
        kept = [m for (_i, m, _a) in candidates]
    footers.sort(key=lambda f: f["row"])
    return kept, footers


def footer_summary(kept, footers, identity_mapped=True, amount_field=AMOUNT_FIELD):
    """What the footer says, and whether it equals the other lines' own sum — the number the verify
    step compares against. `file_total_raw` is None when the file states no total (the tenant may
    then type one; recorded as 'typed'), or when no identity column is mapped yet (the rule cannot
    tell a total from a line until it knows which columns identify a line). Section subtotals are
    listed but never summed into the file's total when a grand-total row exists."""
    lines_sum = money(sum(_sf(m.get(amount_field)) for m in kept or []))
    if not identity_mapped:
        return {"detected": False, "rows": [], "file_total_raw": None, "lines_sum_raw": lines_sum,
                "equals_lines_sum": None, "basis": "not detectable yet — confirm the label / store / date columns first"}
    if not footers:
        return {"detected": False, "rows": [], "file_total_raw": None, "lines_sum_raw": lines_sum,
                "equals_lines_sum": None, "basis": "no total row detected — every identity field blank on no row"}
    grand = [f for f in footers if f.get("kind", "grand_total") != "subtotal"]
    basis_rows = grand or footers
    total = money(sum(f["raw_amount"] for f in basis_rows))
    rules = sorted({f.get("rule", FOOTER_BLANK_IDENTITY) for f in basis_rows})
    basis = {FOOTER_BLANK_IDENTITY: "every identity field blank and an amount (mig-1004 shape rule)",
             FOOTER_SUM_MATCH: "no label, and the amount equals the sum of every other row to the cent",
             FOOTER_TOTAL_WORD: "the label cell says total / grand total",
             FOOTER_SUBTOTAL_WORD: "section subtotal rows (no grand-total row found; their sum is the file's total)"}
    return {"detected": True, "rows": footers, "file_total_raw": total, "lines_sum_raw": lines_sum,
            "equals_lines_sum": money(total - lines_sum) == 0.0,
            "basis": "row(s) found by: " + "; ".join(basis[r] for r in rules)}


# ── 3.4 the sign question ───────────────────────────────────────────────────────────────────────
def sign_panels(kept, n=SIGN_PANEL_ROWS):
    """The three largest positive and three largest negative rows — label, sub-label, store, amount —
    so the person answers 3.4 by LOOKING at real lines rather than reading a definition."""
    def row(m):
        return {"label": _s(m.get(LABEL_FIELD)) or BLANK_LABEL, "sub_label": _s(m.get(SUBLABEL_FIELD)),
                "store": _s(m.get("store")) or _s(m.get("account_name")) or _s(m.get("account_id")),
                "amount": money(_sf(m.get(AMOUNT_FIELD)))}
    pos = sorted((m for m in kept or [] if _sf(m.get(AMOUNT_FIELD)) > 0), key=lambda m: -_sf(m.get(AMOUNT_FIELD)))
    neg = sorted((m for m in kept or [] if _sf(m.get(AMOUNT_FIELD)) < 0), key=lambda m: _sf(m.get(AMOUNT_FIELD)))
    return {"question": SIGN_QUESTION, "positive": [row(m) for m in pos[:n]], "negative": [row(m) for m in neg[:n]],
            "positive_count": len(pos), "negative_count": len(neg),
            "options": [{"value": SIGN_POSITIVE, "label": "Earned is positive"},
                        {"value": SIGN_NEGATIVE, "label": "Earned is negative"}]}


def convention_for_answer(answer):
    """The NAMED convention (commission_ledger.CONVENTIONS key) the 3.4 answer declares on the amount
    column's mapping row. Anything else is 'unanswered' — there is no default (design §3.4)."""
    return SIGN_ANSWER_TO_CONVENTION.get(_s(answer).lower())


def answer_for_convention(name):
    return CONVENTION_TO_SIGN_ANSWER.get(_s(name).lower())


# ── 3.5 labels ──────────────────────────────────────────────────────────────────────────────────
def label_of(src):
    """The label a line is bucketed by: the label column, else the sub-label when the label is blank
    (a rule can then be written on that field), else '(blank)'."""
    return _s(src.get(LABEL_FIELD)) or _s(src.get(SUBLABEL_FIELD)) or BLANK_LABEL


def label_field_of(src):
    return LABEL_FIELD if _s(src.get(LABEL_FIELD)) else (SUBLABEL_FIELD if _s(src.get(SUBLABEL_FIELD)) else None)


def label_summary(kept, conv=None):
    """Distinct labels with row count, Σ raw, Σ canonical, sign mix and their sub-labels, sorted by
    |Σ raw| descending (design §3.5). Canonical = raw × payout_sign of the convention, or None when
    3.4 is unanswered — never a defaulted direction."""
    sign = (conv or {}).get("payout_sign") if conv else None
    agg = {}
    for m in kept or []:
        lbl = label_of(m)
        a = agg.setdefault(lbl, {"label": lbl, "match_field": label_field_of(m), "count": 0,
                                 "sum_raw": 0.0, "positives": 0, "negatives": 0, "zeros": 0,
                                 "sub_labels": {}})
        amt = _sf(m.get(AMOUNT_FIELD))
        a["count"] += 1
        a["sum_raw"] += amt
        if amt > 0:
            a["positives"] += 1
        elif amt < 0:
            a["negatives"] += 1
        else:
            a["zeros"] += 1
        sub = _s(m.get(SUBLABEL_FIELD)) if a["match_field"] == LABEL_FIELD else ""
        if sub:
            s = a["sub_labels"].setdefault(sub, {"sub_label": sub, "count": 0, "sum_raw": 0.0})
            s["count"] += 1
            s["sum_raw"] += amt
    out = []
    for a in agg.values():
        a["sum_raw"] = money(a["sum_raw"])
        a["sum_canonical"] = money(a["sum_raw"] * sign) if sign else None
        a["sign_mix"] = ("mixed" if a["positives"] and a["negatives"] else
                         "all_positive" if a["positives"] else
                         "all_negative" if a["negatives"] else "all_zero")
        a["sub_labels"] = sorted(({**s, "sum_raw": money(s["sum_raw"])} for s in a["sub_labels"].values()),
                                 key=lambda s: -abs(s["sum_raw"]))
        a["reversal_flag"] = reversal_preflag(a, sign)
        out.append(a)
    return sorted(out, key=lambda a: (-abs(a["sum_raw"]), a["label"]))


def reversal_preflag(label_row, payout_sign=None):
    """Pre-set the reversal flag when the label's text says so, or when every line points against
    the earned direction after normalisation (design §3.6). Unanswered sign → text only."""
    text = _s(label_row.get("label")).lower()
    if any(w in text for w in REVERSAL_WORDS):
        return True
    if payout_sign:
        mix = label_row.get("sign_mix")
        return (mix == "all_negative" and payout_sign > 0) or (mix == "all_positive" and payout_sign < 0)
    return False


# ── 3.6 bucket suggestions ──────────────────────────────────────────────────────────────────────
def _rule_hits(label, sub_labels, rules, label_field=LABEL_FIELD, keys=None):
    """The category of the first rule (ascending priority) that matches this label under the
    ledger's own matcher semantics (equals / contains on product_name or order_type)."""
    keys = set(keys if keys is not None else BUCKETS)
    for r in sorted(rules or [], key=lambda r: (r.get("priority") if r.get("priority") is not None else 100)):
        cat = _s(r.get("category")).lower()
        if cat not in keys:
            continue
        pat = _s(r.get("pattern")).lower()
        op = _s(r.get("match_op")) or "contains"
        field = _s(r.get("match_field")) or LABEL_FIELD
        if not pat or op not in ("equals", "contains"):
            continue
        # a label taken from the sub-label column (blank main label) is matched on THAT field
        if field == LABEL_FIELD:
            targets = [label.lower()] if label_field == LABEL_FIELD else []
        else:
            targets = [s.lower() for s in sub_labels] + ([label.lower()] if label_field == SUBLABEL_FIELD else [])
        for t in targets:
            if (t == pat) if op == "equals" else (pat in t):
                return cat
    return None


def _hint_hits(text, buckets):
    """Every (bucket key, kind, matched word) a text's words hit across the ACTIVE registry buckets'
    `hint_words`. Whole-word-ish containment, lower-cased; the longest matched word is the most
    specific hit."""
    t = _s(text).lower()
    hits = []
    for b in CL.active_buckets(buckets):
        for w in b.get("hint_words") or []:
            toks = [x for x in re.split(r"[^a-z0-9]+", _s(w).lower()) if x]
            if not toks:
                continue
            # a hint starts on a word boundary and may be a STEM: 'upgrade' hits 'Upgrades', 'deact'
            # hits 'Deactivations', 'add-a-line' hits 'Add-A-Line' — but 'fee' never hits 'coffee'
            pat = r"(?<![a-z0-9])" + r"[^a-z0-9]+".join(re.escape(x) for x in toks)
            if re.search(pat, t):
                hits.append((b["key"], b.get("kind"), " ".join(toks)))
    return hits


def _best_hit(hits, prefer_deduction=False):
    """The bucket a set of hits elects: the LONGEST matched word wins (most specific); on a tie a
    deduction-kind bucket wins (money going out is the rarer, more telling signal), then registry
    order as given. `prefer_deduction` (the sign-mix tiebreak: a label pointing AGAINST the earned
    direction, or whose text says reversal) elects the best DEDUCTION hit when there is one."""
    if not hits:
        return None
    if prefer_deduction:
        ded = [h for h in hits if h[1] == CL.KIND_DEDUCTION]
        if ded:
            hits = ded
    ranked = sorted(enumerate(hits), key=lambda ih: (-len(ih[1][2]), ih[1][1] != CL.KIND_DEDUCTION, ih[0]))
    return ranked[0][1][0]


def _hint(text, buckets=None, prefer_deduction=False):
    return _best_hit(_hint_hits(text, buckets), prefer_deduction)


def keyword_guess(label, sub_labels=(), buckets=None, prefer_deduction=False):
    """The neutral keyword hint for a label — the registry buckets' own hint words — or None. When
    the label itself says nothing, its sub-labels are consulted and a hint is offered only when
    every hinted sub-label agrees (a section that mixes 'Commission' and 'Spiff' lines is nobody's
    guess to make)."""
    b = _hint(label, buckets, prefer_deduction)
    if b:
        return b
    hints = {h for h in (_hint(s, buckets, prefer_deduction) for s in sub_labels or ()) if h}
    return hints.pop() if len(hints) == 1 else None


def suggest_buckets(labels, tenant_rules=None, house_rules=None, carrier_label="", buckets=None):
    """Attach {bucket, provenance} to each label row: the tenant's own earlier rules for THIS
    source_report ('your earlier choice') → the house org's rules for THIS carrier code ('house
    default for <carrier>') → a keyword hint from the registry's hint words ('guess') → none (stays in
    the Unassigned tray). The sign-mix tiebreak: a label flagged as a reversal (its text, or every
    line pointing against the earned direction) whose words match an EARNED bucket is instead
    offered the deduction bucket its words hit, else the first active deduction bucket — as a guess
    the person confirms, never applied. A label that reads as the footer's "(blank)" is never
    offered a bucket."""
    keys = bucket_keys(buckets)
    ded_first = next((b["key"] for b in CL.active_buckets(buckets) if b.get("kind") == CL.KIND_DEDUCTION), None)
    out = []
    for a in labels or []:
        subs = [s["sub_label"] for s in a.get("sub_labels") or []]
        lf = a.get("match_field") or LABEL_FIELD
        b, prov = None, None
        if a.get("label") != BLANK_LABEL:
            b, prov = _rule_hits(a["label"], subs, tenant_rules, lf, keys), PROV_EARLIER
            if not b:
                b, prov = _rule_hits(a["label"], subs, house_rules, lf, keys), PROV_HOUSE
            if not b:
                rev = bool(a.get("reversal_flag"))
                b, prov = keyword_guess(a["label"], subs, buckets, prefer_deduction=rev), PROV_GUESS
                if rev and b and CL.bucket_kind(b, buckets) == CL.KIND_EARNED and ded_first:
                    b = ded_first
        row = dict(a)
        row["bucket"] = b or UNASSIGNED
        row["provenance"] = prov if b else None
        row["provenance_label"] = (f"house default for {carrier_label or 'this carrier'}" if (b and prov == PROV_HOUSE)
                                   else (prov if b else None))
        out.append(row)
    return out


def blank_label_issue(labels):
    """The lines that carry NO label and money (not the footer — split_footer already took that):
    {count, sum_raw} or None. Surfaced as a red banner at 3.6 ('check the label column at 3.3'),
    never as an assignable card."""
    for a in labels or []:
        if a.get("label") == BLANK_LABEL and (a.get("count") or 0) - (a.get("zeros") or 0) > 0:
            return {"count": (a.get("count") or 0) - (a.get("zeros") or 0), "sum_raw": money(a.get("sum_raw")),
                    "message": (f"{(a.get('count') or 0) - (a.get('zeros') or 0)} line(s) carry no label "
                                f"({money(a.get('sum_raw')):,.2f}) — check the label column at 3.3; they cannot be bucketed.")}
    return None


def rules_for_assignments(source_report, assignments, buckets=None):
    """The commission_category_map rows an assignment list becomes — one `equals` rule per label on
    the field the label came from, ascending priority in tray order. `sign_rule` stays the default:
    under a NETTING convention a reversal is offered to the rules by direction, so it books −|amt|
    into the bucket it reverses; 'any' would be the abs() inflation the sign proof forbids. A rule
    targeting a DEDUCTION bucket is offered a line either way by the classifier itself."""
    keys = set(bucket_keys(buckets))
    rules, seen = [], set()
    for i, a in enumerate(assignments or []):
        label, bucket = _s(a.get("label")), _s(a.get("bucket")).lower()
        if not label or label == BLANK_LABEL or bucket not in keys:
            continue
        field = _s(a.get("match_field")) or LABEL_FIELD
        key = (field, label.lower())
        if key in seen:
            continue
        seen.add(key)
        rules.append({"source_report": source_report, "match_field": field, "match_op": "equals",
                      "pattern": label, "category": bucket, "sign_rule": "negative_only",
                      "priority": 10 + i})
    return rules


def unassigned_labels(labels, assignments, buckets=None):
    """Every label in the file that the assignment list does not put in an ACTIVE registry bucket.
    The footer's "(blank)" is not a label and is never listed here — `blank_label_issue` reports it."""
    keys = set(bucket_keys(buckets))
    placed = {_s(a.get("label")): _s(a.get("bucket")).lower() for a in assignments or []}
    return [a["label"] for a in labels or []
            if a["label"] != BLANK_LABEL and placed.get(a["label"]) not in keys]


# ── 3.7 identity strings (surfaced; resolution is the shared resolver's job) ────────────────────
def identity_strings(kept, fields=("store", "account_id", "account_name", "rep_user")):
    """Distinct store / account / rep strings with count and Σ raw — what 3.7 hands the resolver."""
    out = {}
    for f in fields:
        agg = {}
        for m in kept or []:
            v = _s(m.get(f))
            if not v:
                continue
            a = agg.setdefault(v, {"value": v, "count": 0, "sum_raw": 0.0})
            a["count"] += 1
            a["sum_raw"] += _sf(m.get(AMOUNT_FIELD))
        if agg:
            out[f] = sorted(({**a, "sum_raw": money(a["sum_raw"])} for a in agg.values()),
                            key=lambda a: -abs(a["sum_raw"]))[:200]
    return out


# ── period ──────────────────────────────────────────────────────────────────────────────────────
def period_proposal(kept, date_field="trans_date"):
    """The period the statement's OWN dates imply (design §6.8): the months present with counts,
    the span, and a proposal when one month dominates. Asked, not assumed, when it spans two."""
    months = {}
    lo = hi = None
    for m in kept or []:
        pf = period_fields(_s(m.get(date_field))[:10])
        if not pf:
            continue
        months[pf["period"]] = months.get(pf["period"], 0) + 1
        d = _s(m.get(date_field))[:10]
        lo = d if lo is None or d < lo else lo
        hi = d if hi is None or d > hi else hi
    ordered = sorted(months.items(), key=lambda kv: -kv[1])
    return {"months": [{"period": p, "rows": n} for p, n in ordered],
            "span_from": lo, "span_to": hi,
            "proposed": ordered[0][0] if ordered else None,
            "spans_two_months": len(ordered) > 1,
            "dated_rows": sum(months.values())}


# ── 3.8 totals + tie-out ────────────────────────────────────────────────────────────────────────
def bucket_totals(ledger_rows, buckets=None):
    """gross / chargebacks / net per ACTIVE registry bucket from LEDGER rows (built or re-read — the
    same shape), plus the unmapped ('other') and charge lines that keep a tie-out from closing, and
    the roll-up the owner asked for: `earned_total` (Σ net of the earned-kind buckets),
    `deductions_total` (Σ net of the deduction-kind buckets, signed), `net_total` = their sum.
    Never abs(): gross is the Σ of positive bookings, chargebacks the Σ of negative bookings, net
    their sum — for a deduction bucket 'chargebacks' IS the deduction and 'gross' a refund of one.
    A row filed under a key the registry no longer lists is summed under `unlisted` and counted in
    net_total, so editing the registry can never make money vanish from the tie-out."""
    reg = CL.active_buckets(buckets)
    b = {x["key"]: {"gross": 0.0, "chargebacks": 0.0, "net": 0.0, "count": 0, "kind": x.get("kind"),
                    "label": x["label"]} for x in reg}
    other = {"gross": 0.0, "chargebacks": 0.0, "net": 0.0, "count": 0}
    unlisted = {"gross": 0.0, "chargebacks": 0.0, "net": 0.0, "count": 0, "keys": {}}
    charge_total, charge_count = 0.0, 0
    for r in ledger_rows or []:
        cat = _s(r.get("category"))
        amt = _sf(r.get("payout_total"))
        if cat in b:
            tgt = b[cat]
        elif cat == "other":
            tgt = other
        elif cat == "charge" or not cat or cat == "exclude" or not r.get("is_payout", True):
            if cat == "charge":
                charge_total += _sf(r.get("raw_amount"))
                charge_count += 1
            continue
        else:
            tgt = unlisted
            unlisted["keys"][cat] = unlisted["keys"].get(cat, 0) + 1
        tgt["count"] += 1
        tgt["net"] += amt
        if amt > 0:
            tgt["gross"] += amt
        elif amt < 0:
            tgt["chargebacks"] += amt
    for d in list(b.values()) + [other, unlisted]:
        for k in ("gross", "chargebacks", "net"):
            d[k] = money(d[k])
    earned_total = money(sum(d["net"] for d in b.values() if d["kind"] == CL.KIND_EARNED))
    deductions_total = money(sum(d["net"] for d in b.values() if d["kind"] == CL.KIND_DEDUCTION))
    net_total = money(sum(d["net"] for d in b.values()) + unlisted["net"])
    return {"buckets": b, "bucket_labels": {k: v["label"] for k, v in b.items()},
            "bucket_order": [x["key"] for x in reg],
            "earned_total": earned_total, "deductions_total": deductions_total, "net_total": net_total,
            "other": other, "unlisted": unlisted,
            "charges": {"total": money(charge_total), "count": charge_count},
            "rows": len(ledger_rows or [])}


def tie_out(totals, file_total_raw, payout_sign, typed_total=None):
    """Σ canonical (all five buckets) beside the file's own total, to the cent (design §3.8).
    The file's total is the footer's RAW value × the earned sign; a typed total (no footer) is
    recorded as 'typed'. `match` is None when there is nothing to compare against."""
    src, ft = None, None
    if file_total_raw is not None:
        src, ft = "footer", money(_sf(file_total_raw) * (payout_sign or 1))
    elif typed_total not in (None, ""):
        src, ft = "typed", money(_sf(typed_total) * (payout_sign or 1))
    net = money((totals or {}).get("net_total") or 0.0)
    diff = money(net - ft) if ft is not None else None
    return {"our_total": net, "file_total": ft, "file_total_source": src, "difference": diff,
            "match": (diff == 0.0) if diff is not None else None,
            "other_unassigned": money(((totals or {}).get("other") or {}).get("net") or 0.0),
            "other_count": int(((totals or {}).get("other") or {}).get("count") or 0)}


def sanity_banners(labels_assigned, totals, payout_sign, buckets=None):
    """The yellow banners of design §3.4: an EARNED bucket netting negative, a DEDUCTION bucket
    netting positive, or a reversal-flagged label netting POSITIVE — each means the sign answer (or
    the bucket's kind) is probably the wrong way round."""
    out = []
    for key, b in ((totals or {}).get("buckets") or {}).items():
        if not b.get("count"):
            continue
        if b.get("kind", CL.KIND_EARNED) == CL.KIND_EARNED and b.get("net", 0) < 0:
            out.append(f"Your {b.get('label') or key} bucket nets NEGATIVE — re-check 3.4: your sign choice makes chargebacks positive.")
        elif b.get("kind") == CL.KIND_DEDUCTION and b.get("net", 0) > 0:
            out.append(f"Your {b.get('label') or key} bucket nets POSITIVE — a deduction should take money off the "
                       "statement; re-check 3.4, or the bucket's kind on the Category → Bucket Map page.")
    for a in labels_assigned or []:
        if a.get("is_reversal") and payout_sign and a.get("sum_raw") is not None:
            if money(_sf(a.get("sum_raw")) * payout_sign) > 0:
                out.append(f"'{a.get('label')}' is flagged as a reversal but nets POSITIVE under your sign choice — re-check 3.4.")
    return out


# ── 3.9 commit gate ─────────────────────────────────────────────────────────────────────────────
def commit_refusals(sign_answer, labels, assignments, tie, attestation=None, buckets=None):
    """Why a commit is REFUSED (design §0.1, §5.3, §5.11): 3.4 unanswered; any label unassigned;
    lines that carry no label (they can never be bucketed — the label column is wrong); a non-zero
    difference (or nothing to compare against) without an explicit attestation carrying a reason. An
    empty list means the commit may proceed."""
    out = []
    if not convention_for_answer(sign_answer):
        out.append("3.4 is unanswered — say whether money you EARNED is positive or negative in this file.")
    missing = unassigned_labels(labels, assignments, buckets)
    if missing:
        out.append(f"{len(missing)} label(s) are still Unassigned: " + ", ".join(missing[:8])
                   + (" …" if len(missing) > 8 else ""))
    blank = blank_label_issue(labels)
    if blank:
        out.append("3.6: " + blank["message"])
    att = attestation or {}
    att_ok = bool(_s(att.get("reason")))
    if tie is not None:
        if tie.get("match") is None and not att_ok:
            out.append("The file states no total and none was typed — enter the statement's total, or attest why there is none.")
        elif tie.get("match") is False and not att_ok:
            out.append(f"Our total {tie.get('our_total'):,.2f} differs from the file's {tie.get('file_total'):,.2f} "
                       f"by {tie.get('difference'):,.2f} — fix the mapping/buckets, or attest the difference with a reason.")
        if tie.get("file_total") == 0.0 and tie.get("our_total") == 0.0 and not att_ok:
            out.append("Both totals are $0.00 — a zero statement is verified only with an attestation and a reason.")
    return out


# ── STAGE 2 (sales / POS / inventory / other) — identity resolution, verify numbers, the gate ─────
# The SAME spine as stage 3: the file is read the same way, the columns are proposed with the same
# provenance, the footer is found by the same rule; what differs is the NUMBERS shown beside the file's
# (design §2 verify: rows, distinct txns, Σ amount, Σ GP, date span, voided, per-store, per-rep) and
# the exit gate (zero unresolved store strings). Everything below is pure over mapped rows.
IDENTITY_ACTIONS = ("assign", "create", "not_ours", "company_level")
ID_RESOLVED, ID_UNRESOLVED = "resolved", "unresolved"


def identity_rows(kept, field, amount_field, cap=500):
    """Distinct values of ONE identity column with count and Σ — what the resolver is handed."""
    agg = {}
    for m in kept or []:
        v = _s(m.get(field))
        if not v:
            continue
        a = agg.setdefault(v, {"value": v, "count": 0, "sum_raw": 0.0})
        a["count"] += 1
        a["sum_raw"] += _sf(m.get(amount_field))
    return sorted(({**a, "sum_raw": money(a["sum_raw"])} for a in agg.values()),
                  key=lambda a: (-a["count"], a["value"]))[:cap]


def resolve_stores(rows, resolve, decisions=None, allow_company_level=False):
    """Attach the resolver's answer and the person's decision to each store string.

    `resolve(raw)` → (store_code or None, how) is the SHARED resolver (index §13a: aliases →
    store_mapping → the storeops roster; the router builds it from the existing `_store_maps`).
    `decisions` = {raw: {action: assign|create|not_ours|company_level, store_code, reason}} is what the
    person chose on 2.4 / 3.7. A string's `status` is 'resolved' when the resolver knows it or a
    decision covers it, else 'unresolved' — and zero unresolved is the exit gate (design §5.7: an
    unresolved store string never lands as 'Default'). `not_ours` needs a reason; it is recorded and
    its rows are EXCLUDED from the landing, never silently kept."""
    out = []
    for r in rows or []:
        raw = r["value"]
        code, how = resolve(raw) if resolve else (None, None)
        d = dict((decisions or {}).get(raw) or {})
        action = _s(d.get("action")).lower() or None
        row = {**r, "resolved_code": code or None, "how": how if code else None, "action": action,
               "decision_code": _s(d.get("store_code")) or None, "reason": _s(d.get("reason")) or None,
               "address": _s(d.get("address")) or None}
        if action == "assign" and row["decision_code"]:
            row["status"], row["lands_as"] = ID_RESOLVED, row["decision_code"]
        elif action == "create" and row["decision_code"]:
            row["status"], row["lands_as"] = ID_RESOLVED, row["decision_code"]
        elif action == "not_ours":
            row["status"] = ID_RESOLVED if row["reason"] else ID_UNRESOLVED
            row["lands_as"] = None
            if not row["reason"]:
                row["needs"] = "a reason is required to mark a store as not yours"
        elif action == "company_level" and allow_company_level:
            row["status"], row["lands_as"] = ID_RESOLVED, None
        elif code:
            row["status"], row["lands_as"] = ID_RESOLVED, code
        else:
            row["status"], row["lands_as"] = ID_UNRESOLVED, None
        out.append(row)
    return out


def unresolved_stores(rows):
    return [r["value"] for r in rows or [] if r.get("status") != ID_RESOLVED]


def excluded_stores(rows):
    """The strings the person marked 'not ours' (with a reason): their rows do not land."""
    return {r["value"]: r.get("reason") for r in rows or [] if r.get("action") == "not_ours" and r.get("reason")}


def resolve_reps(rows, resolve, decisions=None):
    """Rep strings → employees. `resolve(raw)` → (canonical employee name or None, how) over the
    roster + rep_aliases. A rep the roster does not know is SURFACED, not a gate (design §2 gates on
    stores; a rep's pay attaches later through the same aliases). Decision: assign → a rep_aliases row
    alias → canonical; leave → recorded as-is."""
    out = []
    for r in rows or []:
        raw = r["value"]
        name, how = resolve(raw) if resolve else (None, None)
        d = dict((decisions or {}).get(raw) or {})
        action = _s(d.get("action")).lower() or None
        row = {**r, "resolved_name": name or None, "how": how if name else None, "action": action,
               "decision_name": _s(d.get("canonical")) or None}
        if action == "assign" and row["decision_name"]:
            row["status"] = ID_RESOLVED
        elif name:
            row["status"] = ID_RESOLVED
        else:
            row["status"] = "leave" if action == "leave" else ID_UNRESOLVED
        out.append(row)
    return out


def date_span(kept, date_field):
    lo = hi = None
    undated = 0
    for m in kept or []:
        d = _s(m.get(date_field))[:10]
        if not period_fields(d):
            undated += 1
            continue
        lo = d if lo is None or d < lo else lo
        hi = d if hi is None or d > hi else hi
    return {"from": lo, "to": hi, "undated_rows": undated}


def _per(kept, field, amount_field, cap=300):
    agg = {}
    for m in kept or []:
        k = _s(m.get(field)) or "(blank)"
        a = agg.setdefault(k, {"value": k, "count": 0, "sum": 0.0})
        a["count"] += 1
        a["sum"] += _sf(m.get(amount_field))
    return sorted(({**a, "sum": money(a["sum"])} for a in agg.values()), key=lambda a: -a["count"])[:cap]


def is_voided(v):
    return _s(v).lower() in ("yes", "y", "true", "1", "t", "voided", "void", "refund", "refunded")


def sales_verify(kept, fields=None):
    """The design-§2 verify numbers for a sales / POS export over mapped rows (built OR re-read — the
    same shape, so the commit compares like with like): rows, distinct transaction ids, Σ amount,
    Σ GP, date span, voided count, per-store and per-rep counts with Σ."""
    f = fields or KIND_FIELDS["sales"]
    amt, gp, dt, st, rep, txn, vd = (f["amount"], f.get("gp"), f["date"], f["store"], f.get("rep"),
                                     f.get("txn"), f.get("void"))
    kept = list(kept or [])
    txns = {_s(m.get(txn)) for m in kept if txn and _s(m.get(txn))}
    return {
        "rows": len(kept),
        "distinct_txns": len(txns),
        "sum_amount": money(sum(_sf(m.get(amt)) for m in kept)),
        "sum_gp": money(sum(_sf(m.get(gp)) for m in kept)) if gp else None,
        "date_span": date_span(kept, dt),
        "voided_rows": sum(1 for m in kept if vd and is_voided(m.get(vd))),
        "per_store": _per(kept, st, amt),
        "per_rep": _per(kept, rep, amt) if rep else [],
        "storeless_rows": sum(1 for m in kept if not _s(m.get(st))),
    }


def inventory_verify(kept, fields=None):
    """Units, Σ cost, per-store units, rows with / without a device key (an ordered unit legitimately
    has no IMEI yet — reported, never mistaken for a total)."""
    f = fields or KIND_FIELDS["inventory"]
    amt, uc, qty, st, k1, k2 = f["amount"], f["unit_cost"], f["qty"], f["store"], f["key"], f["key2"]
    kept = list(kept or [])

    def units(m):
        q = _sf(m.get(qty)) if _s(m.get(qty)) else 1.0
        return q if q else 1.0

    def cost(m):
        return _sf(m.get(amt)) if _s(m.get(amt)) else _sf(m.get(uc)) * units(m)
    per = {}
    for m in kept:
        k = _s(m.get(st)) or "(blank)"
        a = per.setdefault(k, {"value": k, "count": 0, "units": 0.0, "sum": 0.0})
        a["count"] += 1
        a["units"] += units(m)
        a["sum"] += cost(m)
    keyed = sum(1 for m in kept if _s(m.get(k1)) or _s(m.get(k2)))
    return {
        "rows": len(kept), "units": round(sum(units(m) for m in kept), 2),
        "sum_cost": money(sum(cost(m) for m in kept)),
        "sum_unit_cost": money(sum(_sf(m.get(uc)) for m in kept)),
        "rows_with_device_key": keyed, "rows_without_device_key": len(kept) - keyed,
        "per_store": sorted(({**a, "units": round(a["units"], 2), "sum": money(a["sum"])} for a in per.values()),
                            key=lambda a: -a["count"])[:300],
        "storeless_rows": sum(1 for m in kept if not _s(m.get(st))),
    }


def other_summary(headers, records, money_cols):
    """What we can honestly say about a report with NO destination: its headers, row count and
    every money column's Σ. Recorded as 'received', shown as such, never faked into a table."""
    return {"rows": len(records or []), "headers": list(headers or []),
            "money_columns": [{"header": m["header"], "sum": m["sum"], "cells": m["cells"]} for m in money_cols or []],
            "destination": None,
            "basis": "received — no destination table on the platform for this report yet; kept with its headers and row count"}


# ── STAGE C — the typed "other" kinds: X-report, merchant settlement, carrier bill-pay (2026-09-20) ──
# Owner: "other reports land in their respective categories if such a report is present for that
# carrier … merchant payments are the merchant reports which are used to reconcile the credit card
# payments received in the store … X report has their own report where the data should be uploaded."
# Everything below is pure over what the EXISTING parsers produce: the X-report parser's
# (store, date, tender, amount) tuples, the portal normalizer's settlement rows, the mapped bill-pay
# feed rows. The router lands them through the existing writers and RE-READS through the existing
# readers; these helpers only shape the numbers shown beside the file's own.
XR_FILENAME_DATE_RE = re.compile(r"(\d{2})(\d{2})(\d{4})\s*-\s*(\d{2})(\d{2})(\d{4})")
TENDER_CLASSES = ("cash", "card", "other")


def xreport_file_date(filename):
    """The close date an X-report's FILENAME states (MMDDYYYY-MMDDYYYY, a single day), else None.
    A multi-day range is returned as {"range": True} so the caller can refuse it as the parser does —
    an X-report reconciles ONE day's drawer. Never guesses today's date: the person types one."""
    m = XR_FILENAME_DATE_RE.search(str(filename or ""))
    if not m:
        return None
    if (m.group(1), m.group(2), m.group(3)) != (m.group(4), m.group(5), m.group(6)):
        return {"range": True, "from": f"{m.group(3)}-{m.group(1)}-{m.group(2)}",
                "to": f"{m.group(6)}-{m.group(4)}-{m.group(5)}"}
    return f"{m.group(3)}-{m.group(1)}-{m.group(2)}"


def xreport_sheet_total(rows, hdr_idx, net_col):
    """The sheet's OWN total for the tender block: the first row after the header whose label cell is
    blank or says total / grand total and whose Net cell is an amount (the shape both POS builds
    write — the blank-label totals row ends the tender block for the parser). None when the sheet
    states no total."""
    if hdr_idx is None or net_col is None:
        return None
    for r in list(rows or [])[hdr_idx + 1:]:
        cells = [str(c).strip() for c in r]
        label = cells[0] if cells else ""
        if label and not TOTAL_WORDS_RE.match(label):
            continue
        net = cells[net_col] if net_col < len(cells) else ""
        if is_number_text(net):
            return money(_sf(net))
    return None


def xreport_verify(rows, class_of, sheet_totals=None):
    """Per store-day cash / card / other / total from the parser's (store, date, tender, amount)
    tuples — the SAME tender class rule the import stamps (`class_of` = router._xr_tender_class,
    injected so this stays pure). `sheet_totals` = {store: the sheet's own total} beside ours."""
    per, tenders = {}, {}
    for (store, day, tender, amt) in rows or []:
        k = (_s(store), _s(day)[:10])
        slot = per.setdefault(k, {"store": k[0], "date": k[1], "cash": 0.0, "card": 0.0, "other": 0.0, "total": 0.0,
                                  "tenders": 0, "file_total": None, "difference": None})
        cls = class_of(tender)
        cls = cls if cls in TENDER_CLASSES else "other"
        slot[cls] = money(slot[cls] + _sf(amt))
        slot["total"] = money(slot["total"] + _sf(amt))
        slot["tenders"] += 1
        tenders[_s(tender)] = tenders.get(_s(tender), 0) + 1
    for slot in per.values():
        ft = (sheet_totals or {}).get(slot["store"])
        if ft is not None:
            slot["file_total"] = money(ft)
            slot["difference"] = money(slot["total"] - money(ft))
    out_rows = sorted(per.values(), key=lambda s: (s["date"], s["store"]))
    tot = {c: money(sum(s[c] for s in out_rows)) for c in TENDER_CLASSES}
    return {"rows": len(rows or []), "stores": len({s["store"] for s in out_rows}),
            "dates": sorted({s["date"] for s in out_rows}),
            "per_store_day": out_rows, "sum_cash": tot["cash"], "sum_card": tot["card"], "sum_other": tot["other"],
            "sum_total": money(sum(s["total"] for s in out_rows)),
            "file_total": (money(sum(s["file_total"] for s in out_rows if s["file_total"] is not None))
                           if any(s["file_total"] is not None for s in out_rows) else None),
            "tenders_seen": sorted(tenders), "storeless_rows": sum(1 for s in out_rows if not s["store"])}


def merchant_totals_row(table, fields):
    """The export's own TOTALS row (the normalizer skips it — correctly — so read it here for the
    tie-out): {gross, net, fees, count} or None. `fields` is the normalizer's header map.

    DEREFERENCED since §COMMCALC-07.7, and this one HAD to be: it must identify the very row
    `merchant_portals._is_totals_row` skipped, or the tie-out compares the file's own total against a
    sum that includes a different row. Both carried their own copy of the same substring test, so
    they agreed only by luck; both ask `feed_shape.is_rollup_label` now, so they cannot disagree."""
    for raw in list(table or [])[1:]:
        if not any(_fs.is_rollup_label(c) for c in list(raw)[:3]):
            continue

        def cell(f):
            i = (fields or {}).get(f)
            return raw[i] if i is not None and i < len(raw) else None
        return {"gross": money(_sf(cell("gross_amount"))), "net": money(_sf(cell("net_amount"))),
                "fees": money(_sf(cell("fee_amount"))), "count": int(_sf(cell("txn_count")) or 0)}
    return None


def merchant_verify(norm_rows, totals_row=None):
    """Σ gross / Σ net / Σ fees / txn count per merchant per business day from the normalizer's rows,
    beside the file's own totals row. `store_code` per row is whatever the resolver stamped (None =
    unmapped merchant id — REPORTED, never counted as a store's $0)."""
    per, brands = {}, {}
    for r in norm_rows or []:
        k = (_s(r.get("merchant_id")) or _s(r.get("terminal_id")) or "(no merchant id)", _s(r.get("business_date"))[:10])
        slot = per.setdefault(k, {"merchant_id": k[0], "date": k[1], "store_label": r.get("store_label"),
                                  "store_code": r.get("store_code"), "gross": 0.0, "net": 0.0, "fees": 0.0,
                                  "refunds": 0.0, "count": 0, "lines": 0})
        slot["gross"] = money(slot["gross"] + _sf(r.get("gross_amount")))
        slot["net"] = money(slot["net"] + _sf(r.get("net_amount")))
        slot["fees"] = money(slot["fees"] + _sf(r.get("fee_amount")))
        slot["refunds"] = money(slot["refunds"] + _sf(r.get("refund_amount")))
        slot["count"] += int(_sf(r.get("txn_count")) or 0)
        slot["lines"] += 1
        if not slot["store_code"] and r.get("store_code"):
            slot["store_code"] = r.get("store_code")
        b = _s(r.get("card_brand")) or "unknown"
        brands[b] = money(brands.get(b, 0.0) + _sf(r.get("net_amount")))
    rows = sorted(per.values(), key=lambda s: (s["date"], s["merchant_id"]))
    out = {"rows": len(norm_rows or []), "merchants": sorted({s["merchant_id"] for s in rows}),
           "dates": sorted({s["date"] for s in rows}), "per_merchant_day": rows,
           "sum_gross": money(sum(s["gross"] for s in rows)), "sum_net": money(sum(s["net"] for s in rows)),
           "sum_fees": money(sum(s["fees"] for s in rows)), "sum_refunds": money(sum(s["refunds"] for s in rows)),
           "txn_count": sum(s["count"] for s in rows), "by_brand": brands,
           "unmapped_merchants": sorted({s["merchant_id"] for s in rows if not s["store_code"]}),
           "file_totals": totals_row}
    if totals_row:
        out["difference"] = {"gross": money(out["sum_gross"] - totals_row["gross"]),
                             "net": money(out["sum_net"] - totals_row["net"]),
                             "fees": money(out["sum_fees"] - totals_row["fees"]),
                             "count": out["txn_count"] - int(totals_row.get("count") or 0)}
    return out


def billpay_feed_verify(kept, fields, is_billpay, resolve_store=None):
    """A carrier bill-pay report beside itself: every row in the file, the rows the org's OWN bill-pay
    predicate counts (the same `_ma_billpay_pred` / fee rule the coverage recon reads with), Σ amount
    + count per store-day of THOSE rows, and the account / terminal ids the processor map resolves.
    `is_billpay(row)` and `resolve_store(id) -> code|''` are injected (config-driven, DB-backed)."""
    amt, dt, st, txn = fields["amount"], fields["date"], fields["store"], fields.get("txn")
    per, ids = {}, {}
    n_bill, sum_all = 0, 0.0
    for m in kept or []:
        sum_all += _sf(m.get(amt))
        acct = _s(m.get(st))
        code = (resolve_store(acct) if (resolve_store and acct) else "") or ""
        a = ids.setdefault(acct or "(blank)", {"value": acct or "(blank)", "count": 0, "sum_raw": 0.0, "store_code": code or None})
        a["count"] += 1
        a["sum_raw"] = money(a["sum_raw"] + _sf(m.get(amt)))
        if not is_billpay(m):
            continue
        n_bill += 1
        k = (code or acct or "—", _s(m.get(dt))[:10])
        slot = per.setdefault(k, {"store": k[0], "account_id": acct, "date": k[1], "amount": 0.0, "count": 0})
        slot["amount"] = money(slot["amount"] + _sf(m.get(amt)))
        slot["count"] += 1
    rows = sorted(per.values(), key=lambda s: (s["date"], s["store"]))
    return {"rows": len(kept or []), "billpay_rows": n_bill, "non_billpay_rows": len(kept or []) - n_bill,
            "sum_all_rows": money(sum_all), "sum_amount": money(sum(s["amount"] for s in rows)),
            "count": sum(s["count"] for s in rows), "per_store_day": rows,
            "dates": sorted({s["date"] for s in rows}),
            "accounts": sorted(ids.values(), key=lambda a: -a["count"]),
            "unmapped_accounts": sorted(a["value"] for a in ids.values() if not a["store_code"]),
            "storeless_rows": sum(1 for m in kept or [] if not _s(m.get(st))),
            "distinct_txns": len({_s(m.get(txn)) for m in kept or [] if txn and _s(m.get(txn))}) if txn else None}


def activation_gate(counts, attestation=None, previous=None, by=None):
    """THE ACTIVATION GATE (owner 2026-09-21). `counts` = line_class.count_classes over the landed slice
    (None = the check did not run → not blocked, stated). Blocked when the slice has lines and not one
    is an activation type AND nobody attested that the file truly has no activations. The attestation
    is `attestation['no_activations']` (the commit form) or `attestation['reason']` on the 2.5a save,
    or one already recorded on `previous` — recorded with the name, never inferred. PURE."""
    c = counts or {}
    att = attestation or {}
    prev = previous or {}
    reason_txt = _s(att.get("no_activations") or "")
    if not reason_txt and prev.get("attested"):
        rec = prev["attested"]
    elif reason_txt:
        rec = {"reason": reason_txt, "by": by or att.get("by"), "at": now_iso()}
    else:
        rec = None
    if not c or c.get("error") or "scanned" not in c:
        return {"blocked": False, "open": False, "checked": False, "attested": rec,
                "reason": (c or {}).get("error") or "activation types not checked", "step": STEP_LINE_CLASS}
    is_open = int(c.get("scanned") or 0) > 0 and int(c.get("activation_type_lines") or 0) == 0
    # THE TWIN of the silent zero (2026-09-21): a saved word that names nearly every line makes every
    # invoice an activation. `refused` rides the counts (line_class.count_classes); no "no activations"
    # attestation closes it — the fix is the word itself, at the step (or an attestation OF THE WORD there)
    refused = [b for b in (c.get("refused") or []) if isinstance(b, dict)]
    blocked = (is_open and not rec) or bool(refused)
    reason = ""
    if refused:
        reason = ("the activation rule in force cannot be trusted: "
                  + ", ".join(f"\"{b.get('token')}\" ({int(round(float(b.get('ratio') or 0) * 100))}% of the lines)" for b in refused)
                  + f" names nearly every line, so every invoice counts as that type — fix the words under step {STEP_LINE_CLASS}")
    elif blocked:
        reason = (f"{int(c.get('scanned') or 0):,} line(s) landed and not one could be told apart as an activation, "
                  f"upgrade, port-in or bring-your-own-device line (columns read: {', '.join(c.get('fields') or [])}) — "
                  f"map which words mean which under step {STEP_LINE_CLASS}, or attest that this file truly has no activations.")
    elif is_open and rec:
        reason = f"no activation-type line; attested by {rec.get('by') or '?'}: {rec.get('reason')}"
    return {"blocked": blocked, "open": is_open, "checked": True, "attested": rec, "reason": reason,
            "refused": refused, "step": STEP_LINE_CLASS,
            "activation_type_lines": int(c.get("activation_type_lines") or 0),
            "activation_type_transactions": int(c.get("activation_type_transactions") or 0),
            "scanned": int(c.get("scanned") or 0)}


def activation_note(vn):
    """The Stage-4 line for the activation split of a landed sales export: the counts per class, the
    attestation, or 'not yet checked' for a line-level export landed before the step existed."""
    vn = vn or {}
    ac = vn.get("activation_classes")
    if not ac or ac.get("error") or "classes" not in ac:
        if vn.get("target_table") == SOURCE_KIND_TARGET["sales"]:
            return f"activation types not yet checked — open step {STEP_LINE_CLASS}"
        return None
    g = vn.get("activation_gate") or {}
    cl = ac.get("classes") or {}
    refused = [b for b in (ac.get("refused") or []) if isinstance(b, dict)]
    if refused:
        # never read as clean: "activations: 88 new activation" from a word inside every line is the
        # silent zero's twin — the row says the rule is refused and names the word
        return ("rule refused — " + ", ".join(f"\"{b.get('token')}\" names {int(round(float(b.get('ratio') or 0) * 100))}% of {int(ac.get('scanned') or 0):,} lines"
                                              for b in refused) + f" — fix the words at step {STEP_LINE_CLASS}")
    parts = [f"{cl[k]['transactions']} {cl[k]['label'].lower()}" for k in ("activation", "port", "byod", "upgrade") if k in cl and cl[k].get("transactions")]
    if parts:
        return "activations: " + ", ".join(parts) + f" (of {int(ac.get('scanned') or 0):,} lines)"
    if g.get("attested"):
        return f"no activations — attested by {g['attested'].get('by') or '?'}"
    return f"no line could be told apart as an activation — step {STEP_LINE_CLASS}"


def stage4_note(vn):
    """The one-line cross-check a Stage-4 row carries beside its totals (Stage C): the bill-pay lines
    EXTRACTED from a sales export, or the units the inventory check found activated but still on hand.
    None when the commit ran no cross-check."""
    vn = vn or {}
    bx = vn.get("billpay_extract") or {}
    if bx and bx.get("basis"):
        return (f"{int(bx.get('lines') or 0)} bill-pay line(s) extracted, {money(bx.get('sum') or 0):,.2f}"
                + (f" — carrier bill-pay report present, difference {money(bx.get('difference') or 0):,.2f}"
                   if bx.get("feed_present") else " — no carrier bill-pay report for these days; see the Bill Payments report"))
    sc = vn.get("sold_check") or {}
    if sc and sc.get("basis"):
        parts = [f"{int(sc.get('activated_not_rung_out') or 0)} unit(s) activated but still on hand",
                 f"{int(sc.get('sold_not_cleared') or 0)} sold but still on hand"]
        if sc.get("activations_unpairable"):
            parts.append(f"{int(sc['activations_unpairable'])} activation(s) could not be paired to a unit")
        if not sc.get("activations_present"):
            parts.append("no activation report loaded — checked against sales only")
        return "; ".join(parts)
    return None


def simple_tie(our_total, file_total_raw, typed_total=None):
    """Σ ours beside the file's own total (footer, else typed — recorded as such), to the cent."""
    src, ft = None, None
    if file_total_raw is not None:
        src, ft = "footer", money(_sf(file_total_raw))
    elif typed_total not in (None, ""):
        src, ft = "typed", money(_sf(typed_total))
    ours = money(our_total)
    diff = money(ours - ft) if ft is not None else None
    return {"our_total": ours, "file_total": ft, "file_total_source": src, "difference": diff,
            "match": (diff == 0.0) if diff is not None else None}


def stage2_refusals(kind, mapped_fields, stores, tie, attestation=None, undated_rows=0,
                    storeless_rows=0, rows_to_land=0, layout=None, extra=None, tender_tie=None):
    """Why a Stage-2 commit is REFUSED (design §0.1, §2 exit, §5.3, §5.7). An empty list = proceed.
    `extra` = kind-specific refusals the router computed (an X-report with no close date, a merchant
    upload that would double days the scheduled pull already landed) — appended verbatim.
    `tender_tie` (the invoice kind, 2.5b) = Σ of the declared tender columns beside Σ invoice total —
    a non-zero difference is refused unless attested with a reason, like the file's own total."""
    out = []
    att_ok = bool(_s((attestation or {}).get("reason")))
    if tender_tie is not None and tender_tie.get("match") is False and not att_ok:
        out.append(f"The tender columns do not add up to the invoice totals — {tender_tie.get('words')}. "
                   f"Fix the columns at step {STEP_TENDER_COLUMNS}, or attest the difference with a reason.")
    kind = _s(kind).lower()
    missing = [f for f in kind_required(kind, layout) if f not in set(mapped_fields or [])]
    if missing:
        out.append("Map these columns first: " + ", ".join(missing) + " — they identify the slice this file owns.")
    unresolved = unresolved_stores(stores)
    if unresolved:
        out.append(f"{len(unresolved)} store string(s) are unresolved: " + ", ".join(unresolved[:8])
                   + (" …" if len(unresolved) > 8 else "") + " — assign each to one of your stores, create the store, or mark it not yours with a reason.")
    if kind in ("sales", "pos", "invoice") and undated_rows:
        out.append(f"{undated_rows} row(s) carry no parseable date — a row without a date cannot be booked to a month; fix the date column or the file.")
    if storeless_rows:
        out.append(f"{storeless_rows} row(s) carry no store — the file cannot prove which slice it owns; fix the store column or the file.")
    if rows_to_land == 0 and kind != "other":
        out.append("Nothing would land — every row is a footer, excluded, or empty.")
    if tie is not None and kind != "other":
        if tie.get("match") is None and not att_ok:
            out.append("The file states no total and none was typed — enter the file's total, or attest why there is none.")
        elif tie.get("match") is False and not att_ok:
            out.append(f"Our total {tie.get('our_total'):,.2f} differs from the file's {tie.get('file_total'):,.2f} "
                       f"by {tie.get('difference'):,.2f} — fix the columns or the stores, or attest the difference with a reason.")
        if tie.get("file_total") == 0.0 and tie.get("our_total") == 0.0 and not att_ok:
            out.append("Both totals are $0.00 — a zero file is verified only with an attestation and a reason.")
    for e in extra or []:
        if _s(e):
            out.append(_s(e))
    return out


# ── §4 state: the rail ──────────────────────────────────────────────────────────────────────────
def default_stage_rows():
    return []


STAGE_LABELS = {"1": "Company setup", "2": "Sales & inventory", "3": "Commission statements",
                "4": "Verify everything", "5": "Done"}


def _instance_label(r):
    """A human label for a stage row from its key and payload — no lookups."""
    p = r.get("payload") or {}
    ik = _s(r.get("instance_key"))
    kind = kind_of_instance(ik)
    parts = ik.split(":")
    if ik == INVENTORY_NONE_KEY:
        return "Inventory export — none (recorded)"
    if kind == "commission":
        return f"{p.get('carrier_name') or 'carrier ' + (parts[1][:8] if len(parts) > 1 else '')} — {(parts[2] if len(parts) > 2 else '').replace('_', ' ')}"
    if kind == "other":
        return f"{p.get('name') or (parts[2] if len(parts) > 2 else 'other report').replace('_', ' ')} (other report)"
    if kind in OTHER_KINDS:
        short = {"x_report": "X-report", "merchant_payments": "Merchant settlement", "bill_payments": "Carrier bill-pay report"}
        return f"{short.get(kind, kind)} — {p.get('source_ref') or (parts[1] if len(parts) > 1 else '')}"
    return f"{SOURCE_KIND_LABELS.get(kind, kind)} — {p.get('source_ref') or (parts[1] if len(parts) > 1 else '')}"


def _stage_lamp(instances):
    if not instances:
        return STATUS_NOT_STARTED
    if all(i["status"] == STATUS_VERIFIED for i in instances):
        return STATUS_VERIFIED
    if any(i["status"] == STATUS_NEEDS_INPUT for i in instances):
        return STATUS_NEEDS_INPUT
    return STATUS_IN_PROGRESS


def company_lamp(company):
    """Stage 1 is NOT built in this flow: its lamp READS the existing company / store / carrier rows
    (design: the roster confirmed elsewhere). Verified = at least one store and one carrier."""
    c = company or {}
    n = lambda k: int(c.get(k) or 0)
    if n("stores") and n("carriers"):
        return STATUS_VERIFIED
    if n("stores") or n("carriers") or n("companies"):
        return STATUS_IN_PROGRESS
    return STATUS_NOT_STARTED


def rail(stage_rows, current_instance=None, company=None, run=None, pl_link=None):
    """The left rail as a projection of the persisted stage rows (design §0.2): every instance of
    stages 2 and 3 with its step and lamp, the stage lamps, the Stage-4 verify table and the Stage-5
    runbook. Reopening lands on the first non-verified step of the current instance."""
    instances, retired = [], []
    for r in stage_rows or []:
        st_no = _s(r.get("stage"))
        if st_no not in ("2", "3"):
            continue
        st = _s(r.get("status")) if _s(r.get("status")) in STATUSES else STATUS_IN_PROGRESS
        keys = [k for k, _ in STEPS_BY_STAGE[st_no]]
        if st == STATUS_RETIRED:
            # a mis-filed line, retired with a reason: on the record, out of the verify table / runbook / sign-off
            pl = r.get("payload") or {}
            retired.append({"instance_key": r.get("instance_key"), "stage": st_no, "kind": kind_of_instance(r.get("instance_key")),
                            "label": _instance_label(r), "reason": r.get("blocking_reason"),
                            "by": r.get("verified_by"), "at": r.get("verified_at") or r.get("updated_at"),
                            # the kept file, so the right kind can re-read it without a re-drop (use_stored + this key)
                            "file": pl.get("file") if isinstance(pl.get("file"), dict) else None, "filename": pl.get("filename"),
                            "removed": ((r.get("verified_numbers") or {}).get("retired") or {}).get("removed")})
            continue
        instances.append({"instance_key": r.get("instance_key"), "stage": st_no,
                          "kind": kind_of_instance(r.get("instance_key")),
                          "label": _instance_label(r),
                          "step": r.get("step") or keys[0],
                          "status": st, "payload": r.get("payload") or {},
                          "verified_numbers": r.get("verified_numbers"),
                          "verified_by": r.get("verified_by"), "verified_at": r.get("verified_at"),
                          "blocking_reason": r.get("blocking_reason"), "updated_at": r.get("updated_at"),
                          "current": r.get("instance_key") == current_instance})
    s2 = [i for i in instances if i["stage"] == "2"]
    s3 = [i for i in instances if i["stage"] == "3"]
    signed = bool((run or {}).get("signed_off_at"))
    all_verified = bool(instances) and all(i["status"] == STATUS_VERIFIED for i in instances)
    stages = [
        {"stage": "1", "label": STAGE_LABELS["1"], "status": company_lamp(company), "built": False,
         "note": "reads your company, store and carrier rows — set up on the company / store screens"},
        {"stage": "2", "label": STAGE_LABELS["2"], "status": _stage_lamp(s2), "built": True},
        {"stage": "3", "label": STAGE_LABELS["3"], "status": _stage_lamp(s3), "built": True},
        {"stage": "4", "label": STAGE_LABELS["4"], "built": True,
         "status": (STATUS_VERIFIED if (all_verified and signed) else
                    STATUS_IN_PROGRESS if instances else STATUS_NOT_STARTED)},
        {"stage": "5", "label": STAGE_LABELS["5"], "built": True,
         "status": STATUS_VERIFIED if (all_verified and signed) else STATUS_NOT_STARTED},
    ]
    cur = next((i for i in instances if i["current"]), None) or \
        next((i for i in instances if i["status"] != STATUS_VERIFIED), None)
    return {"stages": stages,
            "steps": [{"key": k, "label": l} for k, l in STEPS],
            "steps_by_stage": {st: [{"key": k, "label": l} for k, l in steps] for st, steps in STEPS_BY_STAGE.items()},
            "instances": instances, "retired": retired,
            "resume": {"instance_key": cur["instance_key"], "step": cur["step"], "stage": cur["stage"]} if cur else None,
            "verify_table": verify_table(instances),
            "runbook": runbook(instances, pl_link),
            "sign_off": {"signed": signed, "by": (run or {}).get("signed_off_by"),
                         "at": (run or {}).get("signed_off_at"),
                         "on_behalf": bool((run or {}).get("signed_off_on_behalf")),
                         "all_verified": all_verified}}


def _tie_of(vn):
    t = (vn or {}).get("tie") or {}
    return t.get("our_total"), t.get("file_total"), t.get("difference"), t.get("match")


def verify_table(instances):
    """Stage 4.1 — one row per source: our total, the file's total, the difference, status, who,
    when; a red row links to the step that fixes it. Numbers come from `verified_numbers` (what was
    RE-READ after landing), never from a screen."""
    rows = []
    for i in instances or []:
        vn = i.get("verified_numbers") or {}
        our, ft, diff, match = _tie_of(vn)
        p = i.get("payload") or {}
        kind = i["kind"]
        declined = i["instance_key"] == INVENTORY_NONE_KEY
        if kind == "other":
            our = None
            basis = vn.get("basis") or "received"
        elif declined:
            basis = "no inventory export — recorded by " + _s(i.get("verified_by") or "?")
        else:
            basis = vn.get("basis")
        red = i["status"] != STATUS_VERIFIED
        # the step that fixes a red row: the identity gate first, the activation gate next, the tender
        # columns (an invoice export whose tenders do not add up), then the totals, else where it stopped
        fix_step = i["step"]
        if red and i["stage"] == "2":
            br = _s(i.get("blocking_reason"))
            gate = (vn.get("activation_gate") or {}).get("blocked") or f"step {STEP_LINE_CLASS}" in br
            fix_step = ("2.4" if "unresolved" in br else STEP_LINE_CLASS if gate
                        else STEP_TENDER_COLUMNS if f"step {STEP_TENDER_COLUMNS}" in br else "2.5" if vn else i["step"])
        elif red and i["stage"] == "3":
            fix_step = "3.8" if vn else i["step"]
        rows.append({"instance_key": i["instance_key"], "stage": i["stage"], "kind": kind, "label": i["label"],
                     "period": p.get("period") or vn.get("period") or (
                         "–".join(x for x in ((vn.get("date_span") or {}).get("from"), (vn.get("date_span") or {}).get("to")) if x) or None),
                     "our_total": our, "file_total": ft, "difference": diff, "match": match,
                     "rows_landed": vn.get("rows_landed"), "status": i["status"], "red": red,
                     "verified_by": i.get("verified_by"), "verified_at": i.get("verified_at"),
                     "blocking_reason": i.get("blocking_reason"), "basis": basis, "fix_step": fix_step,
                     # Stage C: the cross-check this commit ran (bill-pay extraction / inventory-vs-activations)
                     "note": stage4_note(vn), "billpay_extract": vn.get("billpay_extract"),
                     "sold_check": vn.get("sold_check"),
                     # 2.5a — the activation split of a landed sales export (or "not yet checked")
                     "activation_note": activation_note(vn), "activation_classes": vn.get("activation_classes"),
                     "activation_gate": vn.get("activation_gate"),
                     # 2.5b — an invoice export's tender split beside the X-report, and Σ tax (owner 2026-09-21)
                     "tender_note": _invoice_tenders.stage4_tender_note(vn) if kind == "invoice" else None,
                     "tender_recon": vn.get("tender_recon") if kind == "invoice" else None})
    return rows


def lands_in(kind, payload=None):
    """Where an instance's rows land — the kind's destination, or for a bill-pay report the table its
    LAYOUT targets (recorded on the payload at commit). Free-text 'other' has none."""
    p = payload or {}
    if _s(p.get("target_table")):
        return _s(p.get("target_table"))
    return SOURCE_KIND_TARGET.get(_s(kind).lower()) or "(no destination yet — recorded only)"


def runbook(instances, pl_link=None):
    """Stage 5 — what to upload each month, generated from the instances that were configured, plus
    the two links the owner asked for (design §2 Stage 5)."""
    monthly = []
    for i in instances or []:
        if i["instance_key"] == INVENTORY_NONE_KEY:
            continue
        p = i.get("payload") or {}
        kind = i["kind"]
        monthly.append({"instance_key": i["instance_key"], "kind": kind, "label": i["label"],
                        "filename_example": p.get("filename"),
                        "lands_in": lands_in(kind, p),
                        # a matrix kind has no hand-made column map: its parser's own header rule is the mapping
                        "mapping_saved": bool(p.get("column_map")) or (kind in MATRIX_KINDS and i["status"] == STATUS_VERIFIED),
                        "status": i["status"]})
    # the two links the owner asked for (design §2 Stage 5) — DEREFERENCED from the one consumers map
    # (landing_identity.CONSUMERS, 2026-09-20): the Sales Report is the line-level table's reader, the
    # Commission Ledger the ledger's. Each monthly line also carries "shows in" from the same map.
    from app.modules.commcalc import landing_identity as _li
    links = [{"label": "Sales report", "screen": "sales_report"}, {"label": "Commissions", "screen": "commission_ledger"}]
    # `pl_link` (ledger_pnl.pl_link, loaded once by the router) names the P&L lines the ledger books —
    # the commission statement's row says "P&L Statement → Carrier commissions & incentives, …".
    for m in monthly:
        m["shows_in"] = _li.consumers_for_table(m["lands_in"], pl_link)
    # Stage C: the cross-check reports the intake feeds — listed beside the two links, never in them
    kinds = {i["kind"] for i in instances or []}
    reports = []
    if kinds & {"sales", "pos", "bill_payments"}:
        reports.append({"label": "Bill Payments report", "screen": "bill_payments",
                        "why": "bill payments extracted from the sales export beside the carrier's report, per store-day"})
    if "inventory" in kinds:
        reports.append({"label": "Inventory vs Sold", "screen": "inventory_sold_recon",
                        "why": "on-hand units that were sold, or activated but never rung out"})
    return {"links": links, "reports": reports,
            "monthly": monthly,
            "note": "Each month: drop the same exports here (stages 2–3 only). A file whose columns match the saved mapping is pre-mapped; the stores and reps you resolved are remembered."}


def next_step(step):
    keys = STEP_KEYS_STAGE2 if _s(step).startswith("2.") else STEP_KEYS
    try:
        i = keys.index(step)
    except ValueError:
        return keys[0]
    return keys[min(i + 1, len(keys) - 1)]


def now_iso():
    return datetime.utcnow().isoformat() + "Z"
