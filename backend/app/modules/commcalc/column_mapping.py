"""Generic, config-driven column mapping — the "any-carrier" ingestion spine (SaaS framework A2).

A new carrier's export uses different column headers than Boost's. Rather than hard-code a
map_*_row per report, commcalc.column_mapping stores the mapping as DATA: source spreadsheet
header -> canonical target field (+ a transform). This module is the engine over that table.

ADDITIVE + SAFE: the legacy hard-coded upload branches (router.upload_file) are untouched and stay
the proven path for the seeded Boost reports. The generic importer (router.upload_mapped) uses this
engine for NEW connector reports. TARGET_FIELDS below also seeds sensible defaults (the existing
Boost layouts) so every report shows up editable in the mapping UI from day one.
"""
from datetime import datetime, timezone


def _sf(v):
    from app.modules.commcalc.calculator import safe_float
    return safe_float(v)


# ── value transforms ─────────────────────────────────────────────────────────────────────────
def _t_text(v):   return "" if v is None else str(v).strip()
def _t_number(v): return _sf(v)
def _t_int(v):
    f = _sf(v)
    return int(f) if f else None
def _t_date10(v):
    s = "" if v is None else str(v).strip()
    return s[:10] or None
def _t_mdn(v):    return ("" if v is None else str(v)).replace(".0", "").strip()
def _t_upper(v):  return _t_text(v).upper()
def _t_lower(v):  return _t_text(v).lower()
def _t_bool(v):   return str(v).strip().lower() in ("1", "true", "yes", "y", "t")


def _t_date_auto(v):
    """Any common date/datetime spelling → ISO 'YYYY-MM-DD', else None.

    `date10` truncates to 10 characters, which is right only when the cell is ALREADY ISO. A POS that
    spells its date column 'MM/DD/YYYY HH:MM:SS' stored '06/27/2025' — not ISO, and ambiguous with
    DD/MM on every row whose day is <= 12. This delegates to merchant_portals.iso_date (the PURE
    parser the merchant-portal feeds already use) rather than adding a second date parser that could
    disagree with it. Returns None — never a guessed day — when the cell holds no date."""
    from app.modules.commcalc.merchant_portals import iso_date
    return iso_date(v)


def _t_category_top(v):
    """Top level of a hierarchical category cell (' >> A >> B >> C ' → 'A'). Lets one source column
    feed BOTH the full-path `category` and the human `department` without a second upload."""
    from app.modules.commcalc.feed_shape import category_path
    return category_path(v)[0]


def _t_category_leaf(v):
    """Leaf of a hierarchical category cell (' >> A >> B >> C ' → 'C')."""
    from app.modules.commcalc.feed_shape import category_path
    return category_path(v)[1]


def _t_period_year(v):
    """'July 2026' -> '2026'. A period with no YEAR answers '' (§CORE-66).

    A per-entity workbook keys its rows by a month NAME in one cell, so a feed that stores the year
    and the month as separate columns has to read both out of it. The rule itself is not re-derived
    here: `account/_period.parse_period` is the canonical parser (index §19.47 / §30.15), and it
    already accepts the abbreviated and numeric spellings this would otherwise miss. An unparseable
    or year-less cell returns EMPTY rather than a guessed year — the month-with-no-year defect of
    §CORE-66 is exactly a reader dating a period nobody stated, and where the field is required the
    row is then refused instead of landing under an invented year.
    """
    from app.modules.account._period import parse_period as _pp
    _m, y = _pp(str(v or ""))
    return str(y) if y else ""


def _t_period_month(v):
    """'July 2026' -> '7'. A cell naming no month answers '' (see `_t_period_year`).

    A month WITHOUT a year still answers its month here, because this transform states only what it
    read; it is the year's absence that refuses the row, through the required field it leaves empty.
    """
    from app.modules.account._period import parse_period as _pp
    m, _y = _pp(str(v or ""))
    return str(m) if m else ""


TRANSFORMS = {
    "text": _t_text, "number": _t_number, "int": _t_int, "date10": _t_date10,
    "mdn": _t_mdn, "upper": _t_upper, "lower": _t_lower, "bool": _t_bool,
    "date_auto": _t_date_auto, "category_top": _t_category_top,
    "category_leaf": _t_category_leaf,
    "period_year": _t_period_year, "period_month": _t_period_month,
}
TRANSFORM_KEYS = list(TRANSFORMS.keys())


def apply_transform(val, transform):
    return TRANSFORMS.get(transform or "text", _t_text)(val)


# ── canonical target-field registry per report_key ───────────────────────────────────────────
# Each field: (target_field, label, transform, required, default_source_header, [aliases...])
# default_source_header + aliases drive both seeding (POST /column-mapping/seed) and the
# upload-sample auto-suggest. Derived verbatim from the existing map_*_row functions.
TARGET_FIELDS = {
    "comp_report": [
        ("begin_date", "Begin date", "date10", True, "Begin Date", ["BeginDate"]),
        ("end_date", "End date", "date10", False, "End Date", ["EndDate"]),
        ("retailer_account", "Retailer account", "text", False, "Retailer Account", ["RetailerAccount"]),
        ("owner_id", "Owner ID", "text", False, "OwnerID", ["Owner ID"]),
        ("terminal_id", "Terminal ID", "text", False, "TerminalID", ["Terminal ID"]),
        ("account_id", "Account ID", "text", False, "AccountID", ["Account ID"]),
        ("business_name", "Business name", "text", False, "Business Name", ["BusinessName"]),
        ("business_address", "Business address", "text", False, "Business Address", ["BusinessAddress"]),
        ("compensation_type", "Compensation type", "text", True, "Compensation Type", ["CompensationType", "category"]),
        ("brand", "Brand", "text", False, "Brand", []),
        ("salesforce_id", "Salesforce ID", "text", False, "SalesForce ID", ["Salesforce ID", "SalesForceID"]),
        ("quantity", "Quantity", "number", False, "Quantity", []),
        ("payment_amount", "Payment amount", "number", True, "Payment Amount", ["PaymentAmount", "amount"]),
        ("external_reference_id", "External reference ID", "text", False, "ExternalReferenceID", ["External Reference ID"]),
        ("has_payment_detail", "Has payment detail", "text", False, "HasPaymentDetail", ["Has Payment Detail"]),
        ("internal_brand", "Internal brand", "text", False, "InternalBrand", ["Internal Brand"]),
    ],
    # ── THE B2B CLOCK IN / CLOCK OUT REPORT (mig 1073, owner ask 2026-10-10, index §14z) ──
    # RULE TWO: not one carrier, POS or tenant word appears below. The default source headers and
    # aliases are the generic spellings a clock export uses; a tenant whose report spells a column
    # differently maps it on the Column Mapping page like every other report — no code change.
    # `business_date` is the only REQUIRED field besides the two identity strings: a row we cannot
    # place on a day cannot be compared against anything, and `feed_day_hours` reports it rather
    # than guessing a day.
    "clock_punch": [
        ("store_raw", "Store (as the report spells it)", "text", True, "Store",
         ["Store Name", "Location", "Store Code", "Site"]),
        ("employee_raw", "Employee (as the report spells it)", "text", True, "Employee",
         ["Employee Name", "Name", "Associate", "User", "Salesperson"]),
        ("business_date", "Business date", "date10", True, "Date",
         ["Work Date", "Business Date", "Shift Date", "Clock In Date"]),
        ("clock_in", "Clock in", "text", False, "Clock In", ["Time In", "In", "Start"]),
        ("clock_out", "Clock out", "text", False, "Clock Out", ["Time Out", "Out", "End"]),
        ("hours", "Hours", "number", False, "Hours",
         ["Total Hours", "Hours Worked", "Worked Hours", "Duration"]),
    ],
    "mr_retention": [
        # THE ACCOUNT IS REQUIRED, AND THAT IS A FINDING, NOT A PREFERENCE. The carrier sends this
        # file as one TAB PER SELLING LOCATION, and in one of the two live workbooks every tab's
        # first cell reads "Sheet 1" rather than the account number — so the TAB NAME is the only
        # link from a figure to a store, and a tab name is not something an upload can be trusted to
        # read. The tenant flattens the workbook and names the account in a column. Required, so a
        # file without one is REFUSED rather than landing as retention belonging to nobody.
        ("account_id", "Account / location ID", "text", True, "Account ID", ["AccountID", "Account", "Sub Agent ID", "SubAgentID"]),
        ("location_label", "Location name", "text", False, "Location", ["Store", "Store Name"]),
        ("activation_year", "Activation year", "number", True, "Year", ["Activation Year"]),
        ("activation_month", "Activation month", "number", True, "Month", ["Activation Month"]),
        ("total_activations", "Total activations", "number", True, "Total Activations", ["Activations", "Total Activation"]),
        # THE SHARES ARE FRACTIONS. A file that states 70.83 instead of 0.7083 is REFUSED by
        # `mr_retention_feed.count_at` rather than multiplied, because a location reported at
        # seventy times its size reads as a triumph and not as an error.
        ("mr_02", "2 replenishments", "number", False, "2MR", ["2 MR"]),
        ("mr_03", "3 replenishments", "number", False, "3MR", ["3 MR"]),
        ("mr_04", "4 replenishments", "number", False, "4MR", ["4 MR"]),
        ("mr_05", "5 replenishments", "number", False, "5MR", ["5 MR"]),
        ("mr_06", "6 replenishments", "number", False, "6MR", ["6 MR"]),
        ("mr_07", "7 replenishments", "number", False, "7MR", ["7 MR"]),
        ("mr_08", "8 replenishments", "number", False, "8MR", ["8 MR"]),
        ("mr_09", "9 replenishments", "number", False, "9MR", ["9 MR"]),
        ("mr_10", "10 replenishments", "number", False, "10MR", ["10 MR"]),
        ("mr_11", "11 replenishments", "number", False, "11MR", ["11 MR"]),
        ("mr_12", "12 replenishments", "number", False, "12MR", ["12 MR"]),
        ("port_in_share", "Port-in share", "number", False, "Port In Mix", ["Port-In Mix"]),
        ("statement_date", "Statement date", "date10", False, "Statement Date", []),
    ],
    "mi_report": [
        ("salesforce_id", "Salesforce ID", "text", True, "SalesForceID", ["Salesforce ID"]),
        ("subscriber_id", "Subscriber ID", "text", False, "SubscriberID", ["Subscriber ID"]),
        ("subscriber_status", "Subscriber status", "text", True, "Subscriber Status", []),
        ("phone_number", "Phone number", "mdn", False, "Phone Number", ["MDN"]),
        ("device_serial", "Device serial", "mdn", False, "Device Serial", ["IMEI", "Serial"]),
        ("mi_activation_date", "MI activation date", "date10", False, "MI Activation Date", []),
        ("mi_deactivation_date", "MI deactivation date", "date10", False, "MI Deactivation Date", []),
        ("residual_transfer_in_date", "Residual transfer-in date", "date10", False, "Residual Transfer In Date", []),
        ("residual_transfer_out_date", "Residual transfer-out date", "date10", False, "Residual Transfer Out Date", []),
        ("customer_plan", "Customer plan", "text", False, "Customer Plan", []),
        ("base_mrc", "Base MRC", "number", False, "Base MRC Amount", []),
        ("commissionable_mrc", "Commissionable MRC", "number", False, "Commissionable MRC Amount", []),
        ("actual_mi_payout", "Actual MI payout", "number", False, "Actual MI Payout Amount", []),
        ("actual_atu_payout", "Actual ATU payout", "number", False, "Actual ATU Payout Amount", []),
        ("rep_username", "Rep username", "text", False, "Rep Username", []),
        ("door_type", "Door type", "text", False, "Door Type", []),
        ("report_month", "Report month", "text", False, "Report Month", []),
    ],
    "payment_detail": [
        ("business_address", "Business address", "text", False, "Business Address", []),
        ("payment_type", "Payment type", "text", True, "Payment Type", []),
        ("amount", "Amount", "number", True, "Amount", []),
        ("mdn", "MDN / phone", "mdn", False, "Phone Number", ["MDN"]),
        ("imei", "IMEI", "mdn", False, "IMEI", []),
        ("payment_date", "Payment date", "date10", False, "Payment Date", []),
        ("rep_username", "Rep username", "text", False, "Rep Username", []),
    ],
    # ── THE LINE-LEVEL SALES EXPORT (→ raw_sales) — "Sales report with IMEI and phone number". ANY
    #    POS's one-row-per-sale-line export maps through this layout: the aliases carry the second POS
    #    shape's spellings (invoice / sold-by / sold-on / tracking #) beside the first's, and the three
    #    optional fields raw_sales has carried since mig 1004 (sku / quantity / total_cost) are mapped
    #    when the export has them. `trans_date` parses through `date_auto` (merchant_portals.iso_date):
    #    ISO and 'YYYY-MM-DD HH:MM:SS' give exactly what the 10-char truncation gave; a US 'MM/DD/YYYY
    #    HH:MM:SS' cell now parses instead of being stored as an ambiguous string (mig 1004's rule).
    #    A saved column_mapping row keeps its own transform — nothing existing re-parses.
    "sales": [
        ("store", "Store", "text", False, "Store", ["Invoiced At", "Location"]),
        ("salesperson", "Salesperson", "text", True, "Salesperson", ["Sold By"]),
        ("user_login", "User login", "text", False, "User Login", ["Tendered By"]),
        ("contract_type", "Contract type", "text", False, "Contract Type", []),
        # `category_top` on a plain cell is the cell itself (feed_shape.category_path: no separator →
        # whole), so a first-shape Department column reads exactly as before; a hierarchical category
        # path from the second shape gives its top level, as the product layout already did.
        ("department", "Department", "category_top", False, "Department", ["Category"]),
        ("category", "Category", "text", False, "Category", []),
        ("product_desc", "Product description", "text", False, "Product Desc", ["Product Description", "Product Name"]),
        ("product_id", "Product ID", "int", False, "Product ID", []),
        ("gp", "Gross profit", "number", False, "GP", ["Gross Profit"]),
        ("ext_price", "Ext price", "number", False, "Ext Price", ["Total Price"]),
        ("trans_id", "Transaction ID", "text", True, "Trans ID", ["Invoice #", "Invoice No"]),
        ("trans_date", "Transaction date", "date_auto", False, "Trans Date Time", ["Trans Date", "Sold On", "Invoice Date"]),
        ("mdn", "Mobile number", "mdn", False, "Activated Mobile Number", ["Primary Account Number", "Mobile Number", "Phone Number"]),
        ("serial_1", "Serial", "text", False, "Serial 1", ["Tracking #", "IMEI", "Serial"]),
        ("register", "Register", "text", False, "Register", []),
        ("tender_type", "Tender type", "text", False, "Tender Type", []),
        ("voided", "Voided", "text", False, "Voided", ["Refund"]),
        ("trans_type", "Transaction type", "text", False, "Trans Type", []),
        ("customer", "Customer", "text", False, "Customer", []),
        ("email", "Email", "text", False, "Email", []),
        ("customer_no", "Customer #", "mdn", False, "Customer #", ["Customer No"]),
        ("sku", "Product SKU", "text", False, "Product SKU", ["SKU"]),
        ("quantity", "Quantity", "number", False, "Quantity", []),
        ("total_cost", "Total cost", "number", False, "Total Cost", []),
        # the contract number a line belongs to (raw_sales.contract_no since mig 1004) — the receipt's
        # 'Contract Details' pairs it with the line's tracking # (pos/sales_from_reports, §30.14)
        ("contract_no", "Contract #", "text", False, "Contract #", ["Contract No"]),
    ],
    # ── POS LINE-LEVEL SALES (→ raw_sales). The second shape a POS sells lines in: one row per
    #    invoice LINE, a US date-time, a refund flag instead of a void flag, and a hierarchical
    #    category path. Money columns in this shape are heavily redundant (Unit Price / Selling
    #    Price / Adjusted Price / Net Sales / Sold For all carry the SAME number as Total Price, and
    #    Net Profit the same as Gross Profit — verified equal to the cent across 48,875 rows), so
    #    exactly ONE of each is mapped; mapping the aliases too would book the same money twice.
    #    `voided` takes the refund flag: both mean "this line reverses a sale", and every downstream
    #    reader already tests `voided`.
    "pos_product_sales": [
        ("trans_id", "Invoice #", "text", True, "Invoice #", ["Invoice No", "Invoice"]),
        ("store", "Store / location", "text", False, "Invoiced At", ["Location", "Invoiced By", "Store"]),
        ("salesperson", "Sold by", "text", False, "Sold By", ["Salesperson"]),
        ("user_login", "Tendered by", "text", False, "Tendered By", []),
        ("trans_date", "Sold on", "date_auto", False, "Sold On", ["Invoice Date", "Trans Date"]),
        ("customer", "Customer", "text", False, "Customer", []),
        ("sku", "Product SKU", "text", False, "Product SKU", ["SKU"]),
        ("serial_1", "Serial / IMEI", "text", False, "Tracking #", ["IMEI", "Serial"]),
        ("product_desc", "Product name", "text", False, "Product Name", ["Product Desc"]),
        ("category", "Category (full path)", "text", False, "Category", []),
        ("department", "Department (top of category path)", "category_top", False, "Category", []),
        ("ext_price", "Total price", "number", False, "Total Price", ["Net Sales", "Sold For"]),
        ("gp", "Gross profit", "number", False, "Gross Profit", ["Net Profit"]),
        ("voided", "Refund flag", "text", False, "Refund", ["Voided"]),
        ("quantity", "Quantity", "number", False, "Quantity", []),
        ("total_cost", "Total cost", "number", False, "Total Cost", []),
        ("pricing_discounts", "Pricing discounts", "number", False, "Pricing Discounts", ["Discounts"]),
        ("contract_no", "Contract #", "text", False, "Contract #", ["Contract No"]),
    ],
    # ── SALES BY INVOICE with the tender types (→ raw_sales_invoice, mig 1012; owner 2026-09-21: "sales by
    #    invoice report also has the tender types on the report, need to capture that as well — tender
    #    types is in columns"). ONE ROW PER INVOICE: who / where / when, the invoice's money columns, the
    #    total tax. The TENDER COLUMNS are NOT here on purpose — a POS names them per tenant and per
    #    register set-up (a brand, its non-integrated twin, a debit PIN column, a vendor rebate), so they
    #    are DECLARED at intake step 2.5b (commcalc/invoice_tenders) and landed one row per (invoice,
    #    column) in the child table CHILD_TABLE_MAP names, carrying the column's canonical tender class
    #    (closing.router.TENDER_VOCAB — one home). A jurisdiction tax column rides the same child grain.
    #    `trans_id` is the same invoice number the line-level export carries — the link to raw_sales.
    #    `trans_date` is the first date field (period_source_field): each row books to its own month.
    "sales_by_invoice": [
        ("trans_id", "Invoice #", "text", True, "Invoice #", ["Invoice No", "Invoice"]),
        ("trans_date", "Invoice date", "date_auto", False, "Created On", ["Invoice Date", "Invoiced On", "Sold On", "Date"]),
        ("store", "Store / location", "text", False, "Invoiced At", ["Location", "Store"]),
        ("invoiced_by", "Invoiced by", "text", False, "Invoiced By", []),
        ("salesperson", "Sold by", "text", False, "Sold By", ["Salesperson"]),
        ("salesperson_login", "Sold by (login)", "text", False, "Sold By Username", []),
        ("tendered_by", "Tendered by", "text", False, "Tendered By", []),
        ("tendered_by_login", "Tendered by (login)", "text", False, "Tendered By Username", []),
        ("customer", "Customer", "text", False, "Customer", []),
        ("channel", "Channel", "text", False, "Channel", []),
        ("region", "Region", "text", False, "Region", []),
        ("district", "District", "text", False, "District", []),
        ("subtotal", "Invoice subtotal", "number", False, "Invoice Subtotal", ["Subtotal"]),
        ("adjustments", "Adjustments", "number", False, "Adjustments", []),
        ("net_sales", "Net sales", "number", False, "Net Sales", []),
        ("sales", "Sales", "number", False, "Sales", []),
        ("total_cost", "Total cost", "number", False, "Total Cost", []),
        ("gp", "Gross profit", "number", False, "Gross Profit", ["Net Profit"]),
        ("extra_charges", "Extra charges", "number", False, "Extra Charges", []),
        ("donations", "Donations", "number", False, "Total Donations", ["Donations"]),
        ("invoice_total", "Invoice total", "number", False, "Invoice Total", ["Total"]),
        ("coupons", "Coupons", "number", False, "Total Coupons", ["Coupons"]),
        ("gift_card_sales", "Gift card sales", "number", False, "Gift Card Sales", []),
        ("non_revenue_sales", "Non-revenue sales", "number", False, "Non-Revenue Sales", []),
        ("tax", "Total tax", "number", False, "TotalTaxPaidAmount", ["Total Tax", "Sales Tax", "Tax"]),
    ],
    # ── POS ON-HAND INVENTORY (→ inventory_aging_device, mig 216 — the EXISTING per-device inventory
    #    table, extended rather than duplicated). `sku` is the required identity (100% filled): a
    #    serial is NOT required, because rows a dealer has ordered but not yet received legitimately
    #    carry none, and they must not be mistaken for the file's totals row.
    "pos_inventory_listing": [
        ("sku", "Product SKU", "text", True, "Product SKU", ["SKU"]),
        ("imei", "IMEI / tracking #", "text", False, "Tracking #", ["IMEI", "Serial"]),
        ("serial", "Serial", "text", False, "Tracking #", ["Serial"]),
        ("item", "Product name", "text", False, "Product Name", ["Item", "Product Desc"]),
        ("store", "Location", "text", False, "Location", ["Store"]),
        ("unit_cost", "Unit cost", "number", False, "Unit Cost", []),
        ("total_cost", "Total cost", "number", False, "Total Cost", []),
        ("quantity", "Quantity", "number", False, "Quantity", []),
        ("status", "Status", "text", False, "Status", []),
        ("category", "Category (full path)", "text", False, "Category", []),
    ],
    # GENERIC carrier commission STATEMENT (Total Wireless / VidaPay, Cricket, …). Defaults match Total's
    # "MA - Commission Details"; any carrier maps the columns it has — unmapped amount fields stay 0.
    "carrier_commission": [
        ("rep_name", "Rep name", "text", True, "User Name", ["Rep Name", "Sales Rep", "User"]),
        ("rep_user_id", "Rep user id", "text", False, "User Id", ["UserId"]),
        ("store", "Store / merchant account", "text", False, "MerchantAccountId", ["Merchant Account Id", "BAN", "Account ID"]),
        ("account_id", "Account id", "text", False, "BAN", ["Account ID", "AccountId"]),
        ("carrier_name", "Carrier name", "text", False, "Carrier Name", []),
        ("trans_date", "Date", "date10", False, "Date", ["Transaction Date", "Date of Transaction"]),
        ("activation_type", "Activation type", "text", False, "Activation Type", ["Activation Type 2", "Order Type"]),
        ("sub_type", "Sub type", "text", False, "Sub Type", []),
        ("sku", "SKU", "text", False, "SKU", []),
        ("imei", "IMEI", "mdn", False, "IMEI", []),
        ("mdn", "MDN", "mdn", False, "MDN", ["Phone Number"]),
        ("order_id", "Order id", "text", False, "Activation Order", ["Order Number", "POS Invoice"]),
        ("device_margin", "Device margin", "number", False, "Device Margin", []),
        ("consumer_margin", "Consumer margin", "number", False, "Consumer Margin", []),
        ("rebate", "Rebate", "number", False, "Rebate", []),
        ("mrc_net_discount", "MRC net discount", "number", False, "MRC Net Discount", []),
        ("fees_margin", "Fees margin", "number", False, "Fees Margin", ["Fees"]),
        ("spiff_m1", "1st month spiff", "number", False, "1st Month Spiff", []),
        ("spiff_m2", "2nd month spiff", "number", False, "2nd Month Spiff", []),
        ("spiff_m3", "3rd month spiff", "number", False, "3rd Month Spiff", []),
        ("spiff_m4", "4th month spiff", "number", False, "4th Month Spiff", []),
        ("spiff_m5", "5th month spiff", "number", False, "5th Month Spiff", []),
        ("spiff_m6", "6th month spiff", "number", False, "6th Month Spiff", []),
        ("residual", "Residual", "number", False, "Residual", ["Residual Amount"]),
        ("other_amount", "Other amount", "number", False, "Other", []),
    ],
    # CANONICAL commission/payout LEDGER source (Total/MA Daily Tx + any carrier). The single signed
    # amount (raw_amount) is classified into the five canonical buckets by commission_ledger.classify();
    # the bucket columns are DERIVED, not mapped. Defaults match the MA Daily Tx headers.
    "commission_ledger": [
        ("account_id", "Account id", "text", False, "Account ID", ["AccountId"]),
        ("account_name", "Account name", "text", False, "Account Name", ["Direct MA Name"]),
        ("store", "Store / dealer", "text", False, "Direct MA Name", ["Account Name", "Top MA Name"]),
        ("rep_user", "Rep / user", "text", False, "User", ["Rep", "Salesperson", "User Name"]),
        ("order_number", "Order number", "text", False, "Order Number", ["Order Id", "Order #"]),
        ("order_type", "Order type", "text", False, "Order Type", ["Transaction Type", "Type"]),
        ("product_name", "Product / description", "text", True, "Product Name", ["Description", "Product Desc"]),
        ("trans_date", "Transaction date", "date10", False, "Date of Transaction", ["Trans Date", "Date"]),
        ("due_date", "Due date", "date10", False, "Date Due", ["Due Date"]),
        ("raw_amount", "Amount (signed — declare which sign is money earned)", "number", True, "Retail Cost", ["Amount", "Net Amount", "Payout", "Gross"]),
    ],
    # ── THE RESIDUAL STATEMENT — the same ledger, its OWN mapping key (owner 2026-09-20: "also add
    # the residual mapping"). The key is `<commission_ledger>__<statement type>` = what
    # `commission_ledger.mapping_report_key('residual statement')` derives (the ONE derivation); it is
    # spelled here only because this dict IS the layout registry. A second statement type from the
    # SAME carrier therefore keeps its own column map AND its own sign convention (the `raw_amount`
    # row of THIS key) instead of overwriting the commission statement's. Lands in the same table
    # (TABLE_MAP below) and classifies through the same rules under its own `source_report`.
    # Generic English aliases only — no carrier's spelling (RULE TWO). The ledger has no mobile-number
    # column, so the LINE identity (account or mobile number) maps to `account_id`.
    "commission_ledger__residual": [
        ("account_id", "Account / mobile number (the line the residual is for)", "text", False, "Account",
         ["Account ID", "Account Number", "Subscriber ID", "Subscriber", "MDN", "Mobile Number", "Phone Number",
          "CTN", "Line", "Wireless Number"]),
        ("account_name", "Account / customer name", "text", False, "Account Name", ["Customer Name", "Customer", "Subscriber Name"]),
        ("store", "Store / dealer", "text", False, "Store", ["Dealer", "Location", "Dealer Name", "Store Name", "Dealer Code", "Store Code"]),
        ("rep_user", "Rep / user", "text", False, "Rep", ["Salesperson", "User", "Agent", "Sales Rep"]),
        ("order_number", "Order / transaction id", "text", False, "Order Number", ["Order Id", "Order #", "Transaction ID", "Reference", "Reference Number"]),
        ("order_type", "Residual type", "text", False, "Residual Type", ["Type", "Compensation Type", "Payment Type", "Category"]),
        ("product_name", "Plan / product", "text", True, "Plan", ["Plan Name", "Product", "Product Name", "Rate Plan", "Price Plan", "Description", "Feature"]),
        ("trans_date", "Service month / period", "date_auto", False, "Service Month",
         ["Service Period", "Period", "Bill Month", "Billing Month", "Month", "Cycle Date", "Service Date"]),
        ("raw_amount", "Residual amount (signed — declare which sign is money earned)", "number", True, "Residual",
         ["Residual Amount", "Residual Payout", "Amount", "Net Amount", "Payout", "Commission", "Total"]),
    ],
    # ── PER-LINE VENDOR REBATE / COMMISSION HISTORY (mig 1005) ───────────────────────────────────
    # The FEED SHAPE, not a carrier: one row per rebate COMPONENT per line per invoice. Measured on
    # the first real export — 47,252 data rows, 6,094 invoices, 6,449 device IMEIs, 258 distinct
    # component names — a single activated device carries ~7 rows. WHICH tenant is offered it is
    # decided by report_definitions.carrier_id (mig 291), never by a branch (RULE TWO).
    #
    # EARNED, NOT COLLECTED. earned/collected/balance are three SEPARATE fields on purpose: on the
    # first file `Collected` is $0.00 on every row while `Balance` carries the whole $6,748,358.09.
    # Landing them apart is what makes "does an earned rebate book as a receivable?" a later config
    # decision instead of a re-ingest. Nothing reads these into money today.
    #
    # ⚠ THREE HEADERS IN THIS SHAPE LIE, AND A NAME MATCH GETS ALL THREE WRONG. The default_source_
    # header below is therefore a PROPOSAL the human confirms against the sample VALUES that
    # /column-mapping/detect returns beside it — never an auto-applied mapping:
    #   · 'Invoiced At'             holds the STORE (name + code), not a timestamp.
    #   · 'Related Tracking Number' holds the 15-digit IMEI; 'Tracking Number' holds the activated
    #     line's 10-digit number. Only the VALUE tells them apart.
    #   · 'Region'                  holds a PERSON's name, not a geography — hence `region_label`.
    # Aliases are deliberately sparse for exactly these fields: a wrong confident match is worse than
    # no match, because the operator then has nothing prompting them to look.
    "vendor_rebate_history": [
        # identity. invoice_no + rebate_name are the REQUIRED pair, which is also what makes the
        # grand-total FOOTER row detectable by shape (feed_shape.is_footer_row): the footer leaves
        # both blank while repeating every numeric column. Ingested it would DOUBLE the file's total —
        # measured: $13,496,716.18 against a true $6,748,358.09, exactly 2x.
        ("invoice_no", "Invoice number", "text", True, "Invoice Number", ["Invoice #", "Invoice No"]),
        ("rebate_name", "Rebate / commission component", "text", True, "Product Name", []),
        ("mdn", "Activated line number", "mdn", False, "Tracking Number", []),
        ("original_invoice_no", "Original invoice number", "text", False, "Original Invoice Number", []),
        # SOLD ON MUST STAY THE FIRST DATE-TYPED FIELD: period_source_field() returns the first one,
        # and that is what books each row to the month of its own sale (the file spans 20 months).
        ("sold_on", "Sold on", "date_auto", False, "Sold On", []),
        # what was rebated
        ("rebate_sku", "Rebate SKU", "text", False, "Product SKU", []),
        ("quantity", "Quantity (-1 on a reversal)", "number", False, "Quantity", ["Qty"]),
        ("unit_amount", "Unit rebate (unsigned rate)", "number", False, "Unit Rebate", []),
        ("earned_amount", "Earned — what the carrier OWES", "number", False, "Total Rebate", []),
        ("collected_amount", "Collected — what the carrier PAID", "number", False, "Collected", []),
        ("balance_amount", "Balance — still outstanding", "number", False, "Balance", []),
        ("tax_amount", "Tax amount", "number", False, "Tax Amount", []),
        # the device the rebate is against (repeated on EVERY component row for that device)
        ("device_sku", "Device SKU", "text", False, "Related Product SKU", []),
        ("device_name", "Device", "text", False, "Related Product Name", []),
        ("imei", "Device IMEI", "mdn", False, "Related Tracking Number", []),
        ("device_cost", "Device cost (repeated per row)", "number", False, "Related Unit Cost", []),
        ("device_price", "Device selling price (repeated per row)", "number", False, "Related Selling Price", []),
        # the sale
        ("rate_plan", "Rate plan", "text", False, "Rate Plan", []),
        ("term_code", "Term code", "text", False, "Term Code", []),
        ("customer_name", "Customer", "text", False, "Customer", []),
        ("customer_ref", "Customer identifier", "text", False, "Customer Identifier", []),
        ("postal_code", "ZIP / postal code", "text", False, "ZIP/Postal Code", ["Zip Code", "Postal Code"]),
        ("port_number", "Ported-in number", "mdn", False, "Port Number", []),
        ("contract_no", "Contract number", "text", False, "Contract Number", ["Contract #"]),
        ("soc_code", "SOC code", "text", False, "SOC Code", []),
        ("salesperson", "Sales person", "text", False, "Sales Person", []),
        ("salesperson_id", "Sales person ID", "text", False, "Sales Person ID", []),
        # where / whose. `store` is the slice-replace partition (ingest_slice), so mapping it wrong
        # does not just mis-attribute the file — it makes the next upload delete the wrong store.
        ("store", "Store (from the data)", "text", False, "Invoiced At", []),
        ("invoiced_by", "Invoiced by", "text", False, "Invoiced By", []),
        ("vendor_account", "Vendor account / rebate program", "text", False, "Vendor Account Name", []),
        ("channel", "Channel", "text", False, "Channel", []),
        ("district", "District", "text", False, "District", []),
        ("region_label", "Region label (feed's own cell)", "text", False, "Region", []),
        # statement state, as the feed spells it
        ("charge_back", "Charge back", "text", False, "Charge Back", []),
        ("adjusted", "Adjusted", "text", False, "Adjusted", []),
        ("reconciled", "Reconciled", "text", False, "Reconciled", []),
        ("flagged", "Flagged", "text", False, "Flagged", []),
    ],
    # ── PROCESSOR DAILY TRANSACTION DETAIL (→ raw_epay_daily_tx, mig 903). The other processor
    #    bill-pay feed the mig-939 coverage recon resolves between (its sibling `ma_daily_tx` is derived
    #    from report_pull above). Registered here so the onboarding intake can take a carrier bill-pay
    #    report through the SAME column proposal + footer rules as every other layout and land it
    #    through epay_ingest.ingest (idempotent on transaction id) — the feed's own writer, not a
    #    second insert. Field spellings = epay_ingest.COLUMNS; nothing here names a carrier.
    "epay_daily_tx": [
        ("transaction_id", "Transaction ID", "text", True, "TransactionID", ["Transaction ID"]),
        ("transaction_source_id", "Transaction source", "text", False, "TransactionSourceID", ["Transaction Source ID"]),
        ("invoice_id", "Invoice ID", "text", False, "InvoiceID", ["Invoice ID"]),
        ("settlement_date", "Settlement date", "date10", False, "SettlementDate", ["Settlement Date", "Settlement Day"]),
        ("terminal_id", "Terminal ID", "text", False, "TerminalID", ["Terminal ID", "Terminal"]),
        ("user_name", "User name", "text", False, "UserName", ["User Name", "User"]),
        ("product", "Product code", "text", False, "Product", []),
        ("product_title", "Product title", "text", False, "ProductTitle", ["Product Title", "Product Description"]),
        ("tx_type", "Transaction type", "text", False, "Type", ["Transaction Type"]),
        ("host_timestamp", "Host timestamp", "text", False, "HostTimeStamp", ["Host Time Stamp"]),
        ("control_number", "Control number", "text", False, "ControlNumber", ["Control Number"]),
        ("retail", "Retail", "number", False, "Retail", ["Retail Amount", "Amount"]),
        ("discount", "Discount", "number", False, "Discount", []),
        ("cost", "Cost", "number", False, "Cost", []),
        ("commission", "Commission", "number", False, "Commission", []),
    ],
    # ── THE ONE OUTBOUND KEY (owner ask 2026-12-16, §COMMCALC-133) ───────────────────────────────
    # Every key above maps a carrier's file INTO our tables. This one maps our claim lines OUT into
    # the carrier's own columns, which is the same fact — which column carries which field — read the
    # other way, and migration 1006 already settled that such a fact belongs on this table rather
    # than on a sibling. The field list is NOT spelled here: it is
    # `claim_export_layout.CLAIM_FIELDS`, so the canonical claim fields have ONE home and the
    # wizard, the suggester and the exporter cannot disagree about them.
    #   `source_header` on these rows is the CARRIER'S column heading and `priority` is the column
    #   ORDER in the exported file. See claim_export_layout's docstring for the whole scheme.
    "carrier_claim_export": None,     # filled in below from claim_export_layout.CLAIM_FIELDS
}

def _install_claim_export_fields():
    """The outbound key's fields are `claim_export_layout.CLAIM_FIELDS` — dereferenced, never copied.

    Done at import so every existing reader (`_base_fields`, `suggest`, `default_mapping`,
    `known_report_keys`) serves the outbound key with no change of its own.
    `harness_claim_export_layout.py` §A fails the build if the two lists ever diverge."""
    from app.modules.commcalc.claim_export_layout import CLAIM_FIELDS, REPORT_KEY
    TARGET_FIELDS[REPORT_KEY] = list(CLAIM_FIELDS)


_install_claim_export_fields()


# Amount fields summed into carrier_commission.total_commission (the rep's statement commission).
CARRIER_COMMISSION_AMOUNTS = ("device_margin", "consumer_margin", "rebate", "mrc_net_discount",
                              "fees_margin", "spiff_m1", "spiff_m2", "spiff_m3", "spiff_m4",
                              "spiff_m5", "spiff_m6", "residual", "other_amount")

# Target table for the seeded report keys. New report keys resolve their target_table from
# report_definitions (the endpoint passes it in).
TABLE_MAP = {
    "comp_report": "raw_comp_report",
    "mi_report": "raw_mi",
    "mr_retention": "raw_mr_retention",
    "payment_detail": "raw_payment_detail",
    "sales": "raw_sales",
    "carrier_commission": "carrier_commission",
    "commission_ledger": "commission_ledger",
    "commission_ledger__residual": "commission_ledger",      # a statement TYPE of the same ledger
    # MA reports (Total/VidaPay). Seeds + target table are DERIVED from report_pull below so the
    # onboarding /upload-mapped path is pre-mapped for MA files (previously: NO seed → load_rules
    # returned [] → the onboarding import 400'd "No column mapping configured" = nothing uploaded).
    "ma_commission": "raw_ma_commission",
    "ma_daily_tx": "raw_ma_daily_tx",
    "ma_marketplace_orders": "raw_ma_fulfillment",
    # POS line-level sales + on-hand inventory exports (the shape iQmetrix RQ emits, which is what a
    # Wireless-Zone-style dealer runs). NOT carrier-named: any tenant whose POS exports these shapes
    # maps to them, and which tenant is OFFERED them is decided by report_definitions.carrier_id
    # (mig 291), never by a branch here. Both reuse EXISTING tables — raw_sales (§2) and
    # inventory_aging_device (mig 216) — rather than standing up sibling raw_* tables.
    # 2026-09-20 (owner decision): the BY-PRODUCT aggregate lands in its OWN table. Landed beside the
    # line-level rows it double-counts when summed, and — measured on org f4f1c16e… — its slice replace
    # (store × dates) deleted 48,875 line-level rows. `raw_sales_product` is created by mig 1011
    # (written, NOT applied): until it runs, a landing to it is REFUSED naming the file, never
    # redirected into raw_sales. THIS entry is the one home of that fact — onboarding_intake's
    # SOURCE_KIND_TARGET and every reader dereference it (landing_identity; the lock pins it).
    "pos_product_sales": "raw_sales_product",
    # Sales by invoice with the tender types (mig 1012, owner 2026-09-21): ONE ROW PER INVOICE in its
    # own table — never raw_sales (a line-level table; the same file mis-carded as the by-product
    # aggregate landed there on 2026-09-20 and replaced 48,875 line-level rows) and never
    # raw_sales_product (a line grain; the invoice grain does not fit it). Its tender split lands in
    # the child table CHILD_TABLE_MAP names.
    "sales_by_invoice": "raw_sales_invoice",
    "pos_inventory_listing": "inventory_aging_device",
    # Per-line vendor rebate/commission history (mig 1005). A LANDING table read by no money path:
    # this feed is EARNED, not collected, and whether an earned rebate books as a receivable is an
    # open owner decision. Deliberately NOT raw_ma_commission (device_cogs prices its IMEIs into MA
    # COGS and residual_subs counts its rows as subscribers — this feed's grain is ~7 rows per
    # device) and deliberately NOT activation_rebate_ledger (that one BOOKS to the P&L).
    "vendor_rebate_history": "raw_vendor_rebate",
    # Processor daily transaction detail (mig 903) — the ePay-shaped bill-pay feed the mig-939 coverage
    # recon reads; landed by epay_ingest.ingest (idempotent upsert), NEVER by the slice replace.
    "epay_daily_tx": "raw_epay_daily_tx",
    # The B2B CLOCK IN / CLOCK OUT report (mig 1073, owner ask 2026-10-10, index §14z). Lands in the
    # storeops schema — the only entry here that does — because the clock belongs to the workforce
    # module, not to commcalc, and a feed about employees has no business in the commission tables.
    # The ingest reads the schema off TABLE_SCHEMA below rather than assuming commcalc.
    # NOT storeops.timelog: this is a CLAIM about the day, our punches are a MEASUREMENT of it, and
    # `storeops/clock_variance.py` is the one home for the difference.
    "clock_punch": "raw_clock_punch",
}

# ── WHICH SCHEMA A LAYOUT'S TABLE LIVES IN ───────────────────────────────────────────────────────
# Every table in TABLE_MAP is in `commcalc` except where this map says otherwise. Declared once, so a
# landing can never be pointed at the wrong schema by a caller that assumed the default (mig 1073).
TABLE_SCHEMA = {
    "raw_clock_punch": "storeops",
}


def table_schema(table: str) -> str:
    """The schema a landing table lives in. THE one home of that fact; a caller reads it, never
    repeats it."""
    return TABLE_SCHEMA.get((table or "").strip(), "commcalc")


# A layout whose landing writes a SECOND, child-grain table beside its own (one row per invoice ×
# declared column): the ONE home of "which child table", dereferenced by the intake's landing, the
# re-reads, landing_identity.KIND_STAMP and ingest_slice.INGEST_PARTITION (which spell the table
# because they are stdlib-only, and the lock pins the three agree). The child rows are stamped with
# the SAME report kind as the parent (they were written by the same landing).
CHILD_TABLE_MAP = {
    "sales_by_invoice": "raw_sales_invoice_tender",
}


# ── MA report seeds — DERIVED from report_pull.DEFAULT_REPORT_SPECS (ONE source of truth) ─────────
# The MA reports never had a static TARGET_FIELDS entry, so the onboarding column-mapper showed "new
# report key (no default field registry)" and /upload-mapped had no rules → it 400'd and no MA data
# uploaded. Rather than hand-copy the column list (drift risk vs the raw_ma_* schema), we derive the
# seed fields from the SAME column_map report_pull.py already proves against the raw_ma_* tables and the
# ma-upload wizard reuses. report_pull does not import this module, so the lazy import can't cycle.
_MA_REPORT_KEYS = ("ma_commission", "ma_daily_tx", "ma_marketplace_orders")
_MA_TYPE_TO_TRANSFORM = {"date": "date10", "num": "number", "text": "text"}


def _ma_field_tuples(report_key):
    """Field tuples for an MA report_key derived from report_pull's default column_map, in the same
    (target_field, label, transform, required, default_source_header, aliases) shape as TARGET_FIELDS.
    Returns [] if report_pull is unavailable or the key isn't a wizard-covered MA report — so every
    caller degrades byte-for-byte to today's behaviour for non-MA keys."""
    if report_key not in _MA_REPORT_KEYS:
        return []
    try:
        from app.modules.commcalc import report_pull
    except Exception:
        return []
    spec = next((s for s in getattr(report_pull, "DEFAULT_REPORT_SPECS", [])
                 if s.get("report_key") == report_key), None)
    if not spec:
        return []
    out, seen = [], set()
    for src_h, spec_v in (spec.get("column_map") or {}).items():
        if isinstance(spec_v, dict):
            col, typ = spec_v.get("col"), (spec_v.get("type") or "text")
        else:
            col, typ = spec_v, "text"
        if not col or col in seen:
            continue
        seen.add(col)
        label = str(col).replace("_", " ").strip().capitalize()
        transform = _MA_TYPE_TO_TRANSFORM.get(str(typ).lower(), "text")
        out.append((col, label, transform, False, src_h, []))
    return out


# ── VARIANT report keys: `<base>__<variant>` ──────────────────────────────────────────────────────
# One layout, several STATEMENT TYPES (owner 2026-09-20). A commission-family statement type is a
# VARIANT of the ledger's report key: `commission_ledger` for the default type, `commission_ledger__
# residual` for the residual statement, `commission_ledger__<token>` for a type a registry row adds
# later. The mapping table is keyed by report_key, so a variant key is what gives a second statement
# type from the same carrier ITS OWN column map and ITS OWN sign convention (the `raw_amount` row of
# the variant key) instead of overwriting the first's. The blank / default variant IS the base key —
# byte-identical to every key saved before variants existed, so nothing is re-keyed.
REPORT_KEY_VARIANT_SEP = "__"


def variant_report_key(base_key, variant=""):
    """`<base>` for a blank variant, else `<base>__<variant>`. PURE. Commission-family callers do
    not call this directly: `commission_ledger.mapping_report_key` is the ONE derivation that maps a
    statement type (free text) onto the variant token — this is the mechanism it uses."""
    b = str(base_key or "").strip()
    v = str(variant or "").strip()
    return f"{b}{REPORT_KEY_VARIANT_SEP}{v}" if v else b


def split_report_key(report_key):
    """(base, variant) of a report key — ('commission_ledger', 'residual'); ('sales', '') for a key
    with no variant. PURE."""
    k = str(report_key or "").strip()
    if REPORT_KEY_VARIANT_SEP in k:
        b, v = k.split(REPORT_KEY_VARIANT_SEP, 1)
        return b, v
    return k, ""


def _base_fields(report_key):
    """The seed field tuples for a report_key: the hard-coded TARGET_FIELDS entry, else the derived MA
    seeds, else — for a VARIANT key with no entry of its own — the base key's fields (a statement type
    a registry row adds later needs no code: it maps through the family's layout until someone gives
    it one), else []. This is the ONE seed source _registry_overlay / default_mapping / known_report_keys /
    suggest all read, so MA reports become pre-mapped everywhere the wizard uses them."""
    base = TARGET_FIELDS.get(report_key)
    if base is not None:
        return list(base)
    ma = _ma_field_tuples(report_key)
    if ma:
        return ma
    b, v = split_report_key(report_key)
    if v and b in TARGET_FIELDS:
        return list(TARGET_FIELDS[b])
    return []


def _registry_overlay(report_key, client=None, org_id=None):
    """Hard-coded field tuples for report_key, with the per-tenant target_field_registry (migration 070)
    overlaid: a registry row OVERRIDES a default with the same target_field (relabel/alias/transform), and
    registry-only fields are APPENDED. Pure defaults when no client/org_id or the table is absent — so
    every caller below degrades byte-for-byte to today's behaviour. The merge mirrors
    commission_catalog.merged_target_fields but generalised to ANY report_key (C-Phase2)."""
    base = _base_fields(report_key)
    if client is None or not org_id:
        return base
    try:
        from app.modules.commcalc import target_registry
        reg = target_registry.registry_tuples(client, org_id, report_key)
    except Exception:
        return base
    if not reg:
        return base
    by_tf = {t[0]: t for t in base}
    order = [t[0] for t in base]
    for t in reg:
        if t[0] not in by_tf:
            order.append(t[0])
        by_tf[t[0]] = t
    return [by_tf[tf] for tf in order]


def known_report_keys(client=None, org_id=None):
    """The seeded report keys, plus any report_key a tenant introduced via the registry (so a brand-new
    report type appears in the mapping picker + readiness matrix). Pure list when no client/org_id."""
    keys = list(TARGET_FIELDS.keys()) + [k for k in _MA_REPORT_KEYS if k not in TARGET_FIELDS]
    if client is not None and org_id:
        try:
            from app.modules.commcalc import target_registry
            for k in target_registry.registry_report_keys(client, org_id):
                if k not in keys:
                    keys.append(k)
        except Exception:
            pass
        # one mapping key per commission-family STATEMENT TYPE the report-kind registry names (mig
        # 1010; the mirror before it) — a type added as a registry row appears in the picker with no code
        try:
            from app.modules.commcalc import commission_ledger, report_kinds
            for k in commission_ledger.mapping_report_keys(report_kinds.load_registry(client, org_id)[0]):
                if k not in keys:
                    keys.append(k)
        except Exception:
            pass
    return keys


def target_fields(report_key, client=None, org_id=None):
    """The canonical field registry for a report_key, as a list of dicts for the UI. When (client, org_id)
    are passed, the per-tenant registry is merged on top of the hard-coded defaults."""
    out = []
    for (tf, label, transform, required, default_src, aliases) in _registry_overlay(report_key, client, org_id):
        out.append({"target_field": tf, "label": label, "transform": transform,
                    "required": required, "default_source": default_src, "aliases": aliases})
    return out


def default_mapping(report_key, client=None, org_id=None):
    """Seed rows (target_field -> default source header) from the known layout, registry merged in."""
    return [{"target_field": tf, "source_header": default_src, "transform": transform, "priority": 100}
            for (tf, label, transform, required, default_src, aliases) in _registry_overlay(report_key, client, org_id)]


# ── rule loading + application ────────────────────────────────────────────────────────────────
def load_rules(client, org_id, report_key, carrier_id=None):
    """Effective mapping rules for (org, report_key, carrier): carrier-specific rules override the
    NULL/global rules for the same target_field. Returns a list of rule dicts."""
    q = (client.schema("commcalc").table("column_mapping").select("*")
         .eq("org_id", org_id).eq("report_key", report_key).eq("is_active", True))
    return resolve_rules(q.execute().data or [], carrier_id)


def resolve_rules(rows, carrier_id=None):
    """The effective rule per target field, from raw `column_mapping` rows for ONE report key. PURE.

    The ONE home of that resolution: `load_rules` reads a single key through it and
    `rules_by_report_key` reads every key through it, so a bulk read can never resolve a rule
    differently from the single read the upload itself used."""
    by_field = {}
    # global (carrier_id NULL) first, then carrier-specific overrides win
    for r in sorted(rows or [], key=lambda x: (x.get("carrier_id") is not None, x.get("priority") or 100)):
        cid = r.get("carrier_id")
        if cid and carrier_id and cid != carrier_id:
            continue          # a different carrier's override — ignore
        if cid and not carrier_id:
            continue          # carrier-specific rule but no carrier context — ignore
        by_field[r["target_field"]] = r
    return list(by_field.values())


def rules_by_report_key(client, org_id, carrier_id=None, exclude=None):
    """{report_key: effective rules} for every key this org has active mappings for, in ONE query.

    For the diagnosis path, which asks "whose columns ARE these?" and would otherwise issue a query
    per known report key on a file that landed nothing. Resolution is `resolve_rules`, the same one
    `load_rules` uses. Returns {} on any read error — a diagnosis is never worth a 500."""
    try:
        rows = ((client.schema("commcalc").table("column_mapping")
                 .select("report_key,target_field,source_header,transform,priority,carrier_id")
                 .eq("org_id", org_id).eq("is_active", True)).execute().data or [])
    except Exception:
        return {}
    grouped = {}
    for r in rows:
        k = str(r.get("report_key") or "").strip()
        if k and k != (exclude or None):
            grouped.setdefault(k, []).append(r)
    return {k: resolve_rules(v, carrier_id) for k, v in grouped.items()}


def candidate_rules(client, org_id, carrier_id=None, exclude=None, keys=None):
    """{report_key: rules} for the feeds a mis-paired file could actually belong to — the ONE builder
    the diagnosis path uses, so every caller offers the same candidates.

    A key the tenant has configured reads its CONFIGURED rules (so a remapped feed is diagnosed
    against the tenant's own column names, never a built-in layout); a key it has not configured
    reads the built-in layout, because a feed nobody has mapped yet is still a feed the file may
    belong to — and that is exactly the case on a brand-new prospect. `keys` narrows the offer to a
    caller's own list (a picker with three feeds should not name a fourth); omitted, every known key
    is on offer. One query for the configured rows."""
    configured = rules_by_report_key(client, org_id, carrier_id, exclude=exclude)
    try:
        offer = list(keys) if keys is not None else known_report_keys(client, org_id)
    except Exception:
        offer = list(configured)
    out = {}
    for k in offer:
        if exclude and k == exclude:
            continue
        r = configured.get(k)
        if not r:
            try:
                r = default_mapping(k, client, org_id)
            except Exception:
                r = []
        if r:
            out[k] = r
    for k, r in configured.items():
        out.setdefault(k, r)
    return out


# ── WHICH MAPPING APPLIES TO THIS STATEMENT — ONE answer, every route (owner 2026-09-24; index §30.17a) ─
# THE CLASS: "which column mapping reads this statement" had TWO answers. The onboarding intake maps a
# carrier's statement with that CARRIER's own saved set (it prefills from, saves to and verifies against
# the carrier-scoped rows only). The Commission Ledger page's import sent no carrier, so `load_rules`
# returned the org's GLOBAL (carrier-NULL) rows — an older setup's answer. Measured live (2026-09-24): one
# org holds 7 carrier rows and 5 global rows under the same key, disagreeing on the label / sub-label
# columns and on which sign is money earned — the same file mapped two ways depending on the page. And
# `load_rules(carrier)` MERGES the two per field, a third answer neither setup gave. Now:
#     the carrier has its own set  →  that set, whole (never topped up field-by-field from the global set)
#     otherwise                    →  the global set (today's answer, byte-for-byte)
# `carrier_rules` is the ONE "the carrier's own set" filter (the intake's prefill and its read-back use it);
# `statement_rules` is the ONE resolver every ledger import / preview / convention read dereferences.
# harness_ledger_batch_lock.py fails the build on a ledger mapping read that bypasses it.
def carrier_rules(rules, carrier_id):
    """The rules that belong to THIS carrier (carrier_id set and equal). [] for no carrier. PURE."""
    cid = str(carrier_id or "").strip()
    return [r for r in rules or [] if cid and str(r.get("carrier_id") or "") == cid]


def statement_rules(rules, carrier_id):
    """(rules, source) — THE mapping that reads a statement from `carrier_id`, given the effective rules
    `load_rules(client, org, report_key, carrier_id)` returned: the carrier's own set when it has one
    (source 'carrier'), else the global set (source 'global'), else [] (source 'none' — the caller falls
    back to the built-in layout). With no carrier, or a carrier with no rows of its own, this is exactly
    what `load_rules` returned. PURE."""
    own = carrier_rules(rules, carrier_id)
    if own:
        return own, "carrier"
    glob = [r for r in rules or [] if not r.get("carrier_id")]
    return glob, ("global" if glob else "none")


def match_key(header):
    """THE key a header is matched by, and the ONE home of that fact (owner directive 2026-10-13).

    `apply_mapping` matches a rule's `source_header` against a file's column by this key and nothing
    else, so anything that wants to ANSWER FOR the mapper — "would it have found this column?" —
    must ask the same question the same way or its answer is a guess. `header_fit` and
    `no_rows_diagnosis` below dereference this; `harness_mapping_diagnosis.py` fails the build if a
    second spelling of it appears beside them.

    Deliberately NOT `report_kinds.norm_header`, which collapses punctuation to match a header
    LOOSELY for layout detection. Loose is right for "which report is this"; it is wrong here,
    because a looser key would report a column as found that the mapper then does not read. PURE."""
    return str(header or "").strip().lower()


def apply_mapping(row, rules, base):
    """Build a target-table row from a source spreadsheet row using the mapping rules.
    Header match is case-insensitive (see `match_key`). `base` carries org_id + period fields."""
    idx = {match_key(k): v for k, v in row.items()}
    out = dict(base)
    for rule in rules:
        val = idx.get(match_key(rule.get("source_header")))
        out[rule["target_field"]] = apply_transform(val, rule.get("transform"))
    return out


# ── A DECLARED SIGN CONVENTION IS HONOURED ON EVERY LANDING, NOT JUST THE LEDGER'S ────────────
# Owner 2026-12-03, on a UPS Store sales export whose every line reads negative: the tenant can
# DECLARE what their file's sign means — `commcalc.column_mapping.sign_convention` (mig 1006), the
# intake's 3.4 question — and that declaration was read in exactly ONE place: the commission
# ledger's own import, through `commission_ledger.convention_from_mapping`. Every other landing
# that goes through this engine (the generic `/upload-mapped` ingest, the custom-report dataset
# binding, the prospect evaluation) mapped the amount column RAW and ignored the declaration
# completely. So a tenant could answer the question on the screen, see it saved, and have it mean
# nothing — a fact with one home and only one of its callers dereferencing it, which is the exact
# defect class the house rules name (one fact, one home, DEREFERENCED, never copied and never
# half-wired).
#
# WHAT IS AND IS NOT CHANGED. The flip happens here, in `map_records`, and NOT in `apply_mapping`:
# the ledger path (`router._ledger_map_records`, `ledger_ma_sync`) calls `apply_mapping` row by row
# and applies `commission_ledger.signed_amount` itself downstream, so putting it in the shared
# primitive would turn its money twice. One flip per row, in the mapper each generic landing uses.
#
# NOTHING DECLARED CHANGES NOTHING. A rule with no `sign_convention` — which is every row on the
# platform until somebody answers the question — leaves the value byte-identical to today. This is
# deliberately NOT the ledger's default: on a commission statement "negative is earned" is the
# house default because that is what those feeds do, but a SALES feed writes what it writes, and
# defaulting a tenant's own file shape to one party's convention is the banned pattern. Absent a
# declaration the platform does not claim to know, so it leaves the number alone.
def declared_conventions(rules):
    """target_field → the sign convention ITS OWN MAPPING ROW DECLARES, for the fields that declare
    one at all. `{}` when nothing is declared, which is the no-op case.

    DEREFERENCES `commission_ledger`'s named vocabulary rather than listing the names here: the
    conventions a tenant may declare are that module's answer and a second list would drift. A name
    the vocabulary does not know (stale config, a typo, a convention retired later) is treated as
    NOT DECLARED and the column is left alone — never passed through on the grounds that it looks
    plausible, and never silently mapped onto the ledger's default, which would flip a tenant's
    numbers on the strength of a misspelling."""
    from app.modules.commcalc import commission_ledger
    out = {}
    for r in rules or []:
        name = str((r or {}).get("sign_convention") or "").strip().lower()
        field = str((r or {}).get("target_field") or "").strip()
        if field and name in commission_ledger.SIGN_CONVENTIONS:
            out[field] = commission_ledger.convention_named(name)
    return out


def apply_declared_signs(row, conventions):
    """One mapped row with every DECLARED money column turned the platform's way up. PURE.

    Applies `commission_ledger.signed_amount`, the one home of "a feed's own sign becomes the
    platform's", rather than multiplying by -1 here — a second copy of that multiplication is how
    the two paths would come to disagree.

    Only a value that is ALREADY A NUMBER is touched. `signed_amount` coerces through `_sf`, so a
    text column carrying a declaration (nothing offers that today, but a stale row could) would be
    rewritten to 0.0 — turning a declaration about a sign into data loss. A sign is a fact about a
    number; where there is no number there is nothing to turn."""
    if not conventions:
        return row
    from app.modules.commcalc import commission_ledger
    for field, conv in conventions.items():
        val = row.get(field)
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            continue
        row[field] = commission_ledger.signed_amount(val, conv)
    return row


def map_records(records, rules, base):
    """Map a list of source rows; drop rows that produced nothing but the base (org_id/period).

    A money column whose mapping row DECLARES a sign convention is turned the platform's way up on
    the way through (see the block above). Resolved ONCE per call, not per row."""
    org_id = base.get("org_id")
    keys = set(base.keys())
    convs = declared_conventions(rules)
    out = []
    for r in records:
        mapped = apply_declared_signs(apply_mapping(r, rules, base), convs)
        if any(v for k, v in mapped.items() if k not in keys and v not in (None, "", 0, 0.0)):
            out.append(mapped)
    return out


# ── WHY A FILE PRODUCED NO ROWS (owner report 2026-10-13) ─────────────────────────────────────
# A refusal that says "that file produced no rows" states a fact about the FILE when the thing that
# was actually wrong is usually the PAIRING: a Commission Details export was handed to the Daily
# Transactions reader, whose fifteen columns it shares none of, so every row mapped to nothing and
# was dropped. The owner was sent looking for a problem in his spreadsheet; there was none.
#
# THE CLASS: a mapper that knows which columns it looked for and which ones the file carries must
# not report "no rows" without naming the difference. These two functions are the ONE home of that
# answer, pure and DB-free, and every caller of `map_records` dereferences them rather than writing
# its own sentence (`harness_mapping_diagnosis.py` fails the build if one stops).


def header_fit(headers, rules):
    """Which of `rules`' source headers this file actually carries. PURE.

    {found, missing, expected, extra, fraction} — `found`/`missing` are the ORIGINAL spellings so a
    message can quote the file and the mapping back verbatim. Matched by `match_key`, the mapper's
    own key, so `found` means "the mapper would read this column" and nothing looser."""
    have = {match_key(h): str(h).strip() for h in (headers or []) if str(h or "").strip()}
    want, found, missing = [], [], []
    for r in rules or []:
        src = str((r or {}).get("source_header") or "").strip()
        if not src or src in want:
            continue
        want.append(src)
        (found if match_key(src) in have else missing).append(src)
    claimed = {match_key(w) for w in want}
    return {"found": found, "missing": missing, "expected": want,
            "extra": [v for k, v in have.items() if k not in claimed],
            "fraction": (len(found) / len(want)) if want else 0.0}


def no_rows_diagnosis(headers, rules, n_records, n_mapped, n_footers=0, candidates=None, labels=None):
    """WHY a file produced no rows, as a reason token and a sentence a person can act on. PURE.

    The stages are asked in the order the pipeline runs them, so the FIRST thing that was wrong is
    the thing reported:
      `file_empty`           — nothing was read at all;
      `no_data_rows`         — a header row and nothing under it;
      `no_columns_match`     — none of the columns this feed reads are in the file (the pairing is
                               wrong); with `candidates` the feed whose columns the file DOES carry
                               is named, which is the whole answer in one line;
      `rows_blank_in_columns`— the columns are there and every row is blank in all of them;
      `all_rows_are_totals`  — every row read as a grand-total footer.
    `candidates` is {feed_key: rules} — the caller names which feeds are on offer, so no feed is
    named in this module (RULE TWO); `labels` is its {key: display name}, because the person reading
    the sentence picked "MA Daily Transactions" from a list, not `ma_daily_tx`. Returns None when
    nothing is wrong (n_mapped > 0), so a caller cannot print a diagnosis over a successful upload."""
    if n_mapped:
        return None
    fit = header_fit(headers, rules)
    cols = ", ".join(fit["expected"][:12]) + ("…" if len(fit["expected"]) > 12 else "")
    seen = ", ".join(str(h).strip() for h in (headers or []) if str(h or "").strip())[:400] or "(none)"
    out = {"columns_expected": fit["expected"], "columns_found": fit["found"],
           "columns_missing": fit["missing"], "columns_in_file": fit["extra"], "better_fit": None}
    if not headers and not n_records:
        return {**out, "reason": "file_empty",
                "sentence": "That file had no columns and no rows — it is empty, or it is not a "
                            "readable export. Nothing was written and nothing was removed."}
    if not n_records:
        return {**out, "reason": "no_data_rows",
                "sentence": "That file has a header row and no rows under it. Nothing was written "
                            "and nothing was removed — an empty file never empties a period."}
    if not fit["found"]:
        best = None
        for key, krules in (candidates or {}).items():
            f = header_fit(headers, krules)
            rank = (len(f["found"]), f["fraction"])
            if f["found"] and (best is None or rank > (len(best[1]["found"]), best[1]["fraction"])):
                best = (key, f)
        tail = ""
        if best:
            out["better_fit"] = {"key": best[0], "matched": best[1]["found"],
                                 "fraction": round(best[1]["fraction"], 3)}
            tail = (f" Its columns match a different feed — "
                    f"{(labels or {}).get(best[0]) or best[0]} — which carries "
                    f"{', '.join(best[1]['found'][:6])}. Upload it there instead.")
        return {**out, "reason": "no_columns_match",
                "sentence": f"That file does not carry any of the {len(fit['expected'])} columns this "
                            f"feed reads ({cols}), so every one of its {n_records} rows mapped to "
                            f"nothing. Its own columns are: {seen}.{tail} Nothing was written and "
                            f"nothing was removed."}
    if n_footers and not n_mapped:
        return {**out, "reason": "all_rows_are_totals",
                "sentence": f"Every one of that file's {n_footers} rows read as a grand-total row — "
                            f"blank in every column that identifies a record. Nothing was written, "
                            f"because a totals row ingested as data doubles every figure."}
    return {**out, "reason": "rows_blank_in_columns",
            "sentence": f"That file carries the columns this feed reads ({', '.join(fit['found'][:6])}) "
                        f"but all {n_records} of its rows are blank in every one of them. Nothing was "
                        f"written and nothing was removed."}


# ── auto-suggest from an uploaded sample's headers ────────────────────────────────────────────
def suggest(headers, report_key, existing_rules=None, client=None, org_id=None):
    """For each canonical target field, suggest the best-matching header from the uploaded file.
    Confidence: 'mapped' (already configured) > 'exact' > 'alias' > 'fuzzy' > '' (no match).
    (client, org_id) merge the per-tenant registry so user-added fields are auto-suggested too."""
    existing = {r["target_field"]: r for r in (existing_rules or [])}
    hmap = {match_key(h): str(h).strip() for h in headers if str(h).strip()}
    out = []
    for (tf, label, transform, required, default_src, aliases) in _registry_overlay(report_key, client, org_id):
        suggested, conf = "", ""
        if tf in existing and match_key(existing[tf].get("source_header")) in hmap:
            suggested, conf = hmap[match_key(existing[tf]["source_header"])], "mapped"
        else:
            candidates = [default_src] + list(aliases) + [label]
            for c in candidates:                       # exact header match
                if match_key(c) in hmap:
                    suggested, conf = hmap[match_key(c)], ("exact" if c == default_src else "alias")
                    break
            if not suggested:                          # fuzzy: header contains the field token
                token = tf.replace("_", "")
                for low, orig in hmap.items():
                    if token and token in low.replace(" ", "").replace("_", ""):
                        suggested, conf = orig, "fuzzy"
                        break
        row = {"target_field": tf, "label": label, "transform": transform, "required": required,
               "suggested_source": suggested, "confidence": conf}
        # AN AMOUNT COLUMN ALSO CARRIES A SIGN CONVENTION (mig 1006): which sign of this column is
        # money EARNED. Echoed back so the wizard renders what is already declared instead of
        # silently defaulting. Blank/absent = not declared = the long-standing negative-is-payout
        # reading; no other field type is asked the question.
        if (transform or "") == "number":
            row["sign_convention"] = (existing.get(tf) or {}).get("sign_convention") or ""
        out.append(row)
    return out


def now_iso():
    return datetime.now(timezone.utc).isoformat()


# ── FEED-SHAPE post-steps (mig 1004) ─────────────────────────────────────────────────────────
# Two properties of a FILE that the header→field map alone cannot express. Both are driven by the
# report's OWN registry (its required fields, its date field) — never by a carrier branch (RULE TWO)
# — and both are no-ops unless the shape is actually present, so every existing feed is unchanged.
_DATE_TRANSFORMS = ("date_auto", "date10")


def required_fields(report_key, client=None, org_id=None):
    """The report's REQUIRED identity fields — a real record carries at least one."""
    return [tf for (tf, _l, _t, req, _d, _a) in _registry_overlay(report_key, client, org_id) if req]


def period_source_field(report_key, client=None, org_id=None):
    """The target field a row's PERIOD is derived from: the report's first date-typed field, or None
    when it has none (then per-row derivation cannot and does not fire)."""
    for (tf, _l, transform, _r, _d, _a) in _registry_overlay(report_key, client, org_id):
        if (transform or "") in _DATE_TRANSFORMS:
            return tf
    return None


def identity_fields(report_key, client=None, org_id=None):
    """The report's required fields MINUS its money columns — i.e. what actually identifies a RECORD.

    `required` carries two meanings at once: "the wizard must not let you leave this unmapped" and
    "a real row carries one of these". For most reports they coincide. For a report that declares its
    AMOUNT required (the canonical ledger declares raw_amount, because a line with no amount is not a
    line), they do not: a grand-total footer row carries exactly the amount and nothing else, so
    testing it against a list that INCLUDES the amount can never identify it — which is how a
    statement's own total row was ingested as a 522nd data line (owner bug report 2026-09-20).
    So: every NON-NUMERIC target field the report declares. Deliberately the WIDEST such list, not
    the required ones only — `is_footer_row` fires only when EVERY listed field is blank, so naming
    more fields makes the test STRICTER, and a real line that happens to leave one identifier blank
    can never be mistaken for a total. Falls back to the required list for a report whose fields are
    all numeric, so this can never return nothing and silently disable the rule."""
    defs = _registry_overlay(report_key, client, org_id)
    ident = [tf for (tf, _l, transform, _r, _d, _a) in defs if (transform or "") != "number"]
    return ident or [tf for (tf, _l, _t, req, _d, _a) in defs if req]


def split_incomplete_rows(mapped, report_key, client=None, org_id=None, base=None):
    """Set aside the mapped rows that are missing a REQUIRED field. Returns (kept, set_aside, columns).

    §COMMCALC-97 generalised from one column to every required one, 2027-01-02. That section already
    established the principle on the period column — *"the database is the right LAST line of defence
    and the wrong first one: it names no column and it fires only after the whole file has been
    read"* — and a row with an empty required cell is the same failure: Postgres answers 23502, the
    whole batch dies, and the operator is shown a generic "something went wrong".

    It is a SET-ASIDE, not a refusal, and the count is REPORTED — the shape `split_footer_rows` above
    already uses. A file's good rows still land; what must never happen is that the incomplete ones
    vanish without a number, because an unreported drop is how a partial import reads as a complete
    one.

    Which fields are required is the REPORT'S OWN declaration (`required_fields`), never a list here,
    so this asks each tenant's registry rather than holding one tenant's idea of a complete row. A
    report declaring nothing required sets nothing aside.
    """
    req = [f for f in (required_fields(report_key, client, org_id) or ()) if f]
    if not req:
        return list(mapped or ()), [], []
    keys = set((base or {}).keys())
    req = [f for f in req if f not in keys]      # a field the caller supplies is never the row's to carry
    if not req:
        return list(mapped or ()), [], []
    kept, aside, cols = [], [], set()
    for row in mapped or ():
        missing = [f for f in req if str((row or {}).get(f) or "").strip() == ""]
        if missing:
            aside.append(row)
            cols.update(missing)
        else:
            kept.append(row)
    return kept, aside, sorted(cols)


def split_footer_rows(mapped, report_key, base=None, client=None, org_id=None, fields=None):
    """Separate FOOTER/TOTALS rows from data rows. Returns (kept, footers).

    THE SAME predicate `drop_footer_rows` has always used (`feed_shape.is_footer_row`) — this is the
    one implementation, and `drop_footer_rows` is the shape that only needs the count. The footer
    rows themselves are returned because on some feeds a trailer is a CHECKSUM, not noise: the B2B
    clock report's last row is blank except `Duration = '249:10'`, which equals the sum of its own
    rows exactly, and `storeops/clock_feed.trailer_tie_out` REJECTS a file that does not tie. A
    predicate that could only throw the trailer away was throwing away free integrity on a feed that
    decides pay."""
    from app.modules.commcalc.feed_shape import is_footer_row
    req = list(fields) if fields is not None else required_fields(report_key, client, org_id)
    if not req or not mapped:
        return mapped, []
    base_keys = set((base or {}).keys())
    kept, footers = [], []
    for m in mapped:
        (footers if is_footer_row(m, req, base_keys) else kept).append(m)
    return kept, footers


def drop_footer_rows(mapped, report_key, base=None, client=None, org_id=None, fields=None):
    """Remove FOOTER/TOTALS rows. Returns (kept, dropped_count).

    A grand-total row repeats every numeric column while leaving the row's identity blank; ingested
    as data it doubles every sum. Identified by shape via feed_shape.is_footer_row against the
    report's declared required fields — a report that declares none is returned untouched.
    `fields` names the identity list explicitly (see identity_fields); omitted, the required list is
    used, which is byte-identical to every call this function has ever served. Delegates to
    `split_footer_rows` — one predicate, never a second copy."""
    kept, footers = split_footer_rows(mapped, report_key, base, client, org_id, fields)
    return kept, len(footers)


def blank_keys_to_null(mapped, table):
    """Turn a blank unique-key column into NULL. Returns (rows, n_changed).

    apply_transform yields the EMPTY STRING for a blank text cell, and Postgres treats '' as a real
    value — so a feed where the key column is legitimately blank on several rows violates that
    table's unique index on the SECOND one and the whole import dies. Delegates to
    feed_shape.blank_keys_to_null, which holds the table -> unique-key-field map; a table with none
    registered is returned untouched. Thin wrapper so router.py reaches every feed-shape rule through
    THIS module, exactly as it does for the footer and period rules."""
    from app.modules.commcalc.feed_shape import blank_keys_to_null as _bk
    return _bk(mapped, table)


def derive_row_periods(mapped, report_key, client=None, org_id=None):
    """Stamp period/period_month/period_year on each row FROM ITS OWN DATE. Returns (rows, n_stamped).

    Only called when the caller supplied NO period — a caller that names one keeps today's behaviour
    byte-for-byte. Without this a history file spanning many months lands entirely under one label
    and every period-scoped report reads it wrong. A row whose date will not parse is left unstamped
    rather than booked to a guessed month; the caller reports those rather than silently dropping."""
    from app.modules.commcalc.feed_shape import period_fields
    src = period_source_field(report_key, client, org_id)
    if not src or not mapped:
        return mapped, 0
    n = 0
    for m in mapped:
        pf = period_fields(m.get(src))
        if pf:
            m.update(pf)
            n += 1
    return mapped, n
