"""THE FLAG REGISTRY — one home for "what kind of finding is this, how bad is it, and who reviews it".

OWNER ASK 2026-10-05, verbatim: *"Which five modules write findings and why do they write 3 different
ways"* — asked while commissioning the Management Watchdog.

THE ANSWER, AND THE DEFECT IT NAMES
───────────────────────────────────
`commcalc.flags` was created in migration 002 as `flag_type TEXT` with no registry, no enum and no
check constraint. Six modules were then given a queue on it, months apart, and each author picked the
spelling that looked right:

    commcalc/flags.py + portout_flags.py   'DUPLICATE_IMEI'                  SCREAMING_SNAKE
    commcalc/sales_recon.py                'sales_leak'                      lower_snake
    asset/router.py + asset/invoice_due.py "Hotsheet Underpayment"           a human sentence
    account/recon.py                       "Distributor credit-memo recon …" a human sentence
    payables/engine.py                     "Equipment Rebate Not Received"   a human sentence
    closing/ops_chargebacks.py             "Missed Daily Closing"            a human sentence

Nobody was wrong. There was no shared home to be right about. That is the duplicate defect the index
rules forbid, in its quietest form: not two code paths, but six private vocabularies for one column.

**The part that is not cosmetic: `severity` has three incompatible vocabularies too.**
`commcalc/flags.py` writes `HIGH` / `MEDIUM` / `LOW`, `portout_flags.py` adds `CRITICAL`, and asset /
account / payables write `critical` / `warning`. So "show me everything critical first" is physically
impossible across the table — half the rows use words the other half never writes. A management
dashboard cannot be built on that, which is why this module ships before any new detector.

WHAT THIS MODULE IS
───────────────────
PURE, stdlib only, no I/O, no framework import, so `harness_flag_registry_lock.py` proves it DB-free
and every writer can import it without dragging a router in.

  TYPES          every flag type the platform emits → its canonical key, label, AREA and severity.
  AREAS          the review areas the Management Watchdog is organised by. The dashboard's page list
                 is DERIVED from this, so a new detector appears on the board by registering here and
                 cannot drift from the rules.
  canon_type()   any stored spelling → its registered key (legacy sentences included).
  canon_sev()    any of the three stored severity vocabularies → ONE four-level scale.
  severity_for() what a WRITER should stamp, so new rows are canonical at birth.

WHAT IT DELIBERATELY DOES NOT DO
────────────────────────────────
  · **It does not rewrite stored rows.** No migration re-spells `flag_type` or `severity` on history.
    A finding is an accusation against a person with a manager's ruling attached (see
    `flag_persist.py`); re-writing it to tidy a vocabulary is exactly the erasure that module exists
    to prevent. Legacy spellings are canonicalised ON READ instead, and new writes are canonical.
  · **It does not store the area on the flag row.** The area is a property of the TYPE, not of the
    finding, so it lives here and the read path dereferences it. A column would be a second copy and
    a future divergence (CLAUDE.md, "one fact, one home, dereferenced — never copied").
  · **It invents no detection.** Every type below is one somebody already emits, plus the two new
    watchdogs commissioned in the same PR.

RULE TWO: no carrier, tenant, store or product name appears here. Per-org enable and thresholds are
config rows (`commcalc.watchdog_rule`, mig 1056) read through `rule_params()`; the house defaults
below are the fallback when no row exists.

Registered in docs/SYSTEM_DATA_FLOW_INDEX.md §53.
"""
from __future__ import annotations

# ── Severity: ONE scale, four levels, worst first. ───────────────────────────────────────────────
#: The canonical vocabulary. Nothing may invent a fifth level.
#:
#: UPPER-CASE, and that is a deliberate choice between two live spellings rather than a preference.
#: `commcalc/flags.py` + `portout_flags.py` — by far the largest writer, and the one the Flags page
#: was built for — already write `CRITICAL` / `HIGH` / `MEDIUM` / `LOW`, and that page's colour map
#: (`SEVERITY_COLORS`) is keyed on exactly those four strings. So asset / account / payables rows,
#: written as `critical` / `warning`, render GREY there today: the divergence is already visible on
#: screen. Canonicalising UP therefore fixes those rows' colour with no frontend change and no
#: regression, where canonicalising DOWN would grey out every flag the page currently colours.
CRITICAL = "CRITICAL"
HIGH = "HIGH"
MEDIUM = "MEDIUM"
LOW = "LOW"
SEVERITIES = (CRITICAL, HIGH, MEDIUM, LOW)

#: Sort rank, so a board can order by severity without re-deciding what "worse" means.
SEVERITY_RANK = {CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3}

#: Every spelling found in the table on 2026-10-05 → its canonical level.
#:
#: `warning` is the only judgement call in here. asset / account / payables use `critical` vs
#: `warning` as a TWO-level scale where critical is the worse one, so `warning` maps to MEDIUM: that
#: keeps `critical` distinct and never promotes an advisory finding above a rule that explicitly
#: asked for HIGH. Stated rather than silently chosen, because it decides board order.
_SEVERITY_ALIASES = {
    "critical": CRITICAL, "crit": CRITICAL, "severe": CRITICAL,
    "high": HIGH,
    "warning": MEDIUM, "warn": MEDIUM, "medium": MEDIUM, "med": MEDIUM,
    "low": LOW, "info": LOW, "notice": LOW,
}


def canon_sev(raw, default=MEDIUM) -> str:
    """PURE. Any stored severity spelling → one of SEVERITIES.

    An unrecognised value returns `default` rather than raising: a finding with an odd severity must
    still reach the board. Case and surrounding space are ignored.
    """
    return _SEVERITY_ALIASES.get(str(raw or "").strip().lower(), default)


def sev_rank(raw) -> int:
    """PURE. Sort key for any stored severity — lower is worse. Use for board ordering."""
    return SEVERITY_RANK[canon_sev(raw)]


# ── Areas: how management reviews findings. ──────────────────────────────────────────────────────
# ONE row per area, in board order. `blurb` reaches the screen, so it carries no table, column or
# hosting name (index §19.38).
AREAS: tuple[tuple[str, str, str], ...] = (
    ("cash", "Cash & Closing",
     "Drawer and credit variances on store-days that were accepted, auto-accepted while still "
     "mismatched, or submitted and never corrected."),
    ("voids", "Voids, Returns & Waived Fees",
     "Transactions that were reversed or had a fee waived — who reversed them, how often, and "
     "whether the same device was sold and voided."),
    ("commission", "Carrier Commission",
     "Commission the carrier owes us and has not paid, has paid short, has taken back, or has "
     "stopped paying on a line it began paying."),
    # ADDED 2026-12-16 (OWNER DIRECTIVE: "take out sales leak from commission discrepancy and make it
    # its own"). The three findings moved here compare the tenant's OWN daily sales feed against its
    # OWN month-end sales file. No carrier commission feed is read at any point by the detector that
    # writes them, so they were answering a different question under a commission heading. The
    # heading they needed is about the sales RECORD, and this is it.
    ("sales_record", "Sales Records & Month-End Files",
     "Sales the daily feed and the month-end sales file disagree about, and closed months whose "
     "month-end file never arrived — gaps that make every figure read off that month wrong."),
    ("fraud", "Fraud & Identity",
     "One device or identity used where it should appear once, and activation patterns that do not "
     "look like retail selling."),
    # ADDED 2026-10-09 (index §61). The low-port-in finding below used to sit under `churn`, which it
    # was never evidence about: it reads the carrier's PORT-IN share, so it says a store is not
    # WINNING numbers, not that it is losing them. It needed a heading about selling, and this is it.
    ("sales", "Sales & Sell-through",
     "Stores and reps whose own sell-through is behind what the same traffic produced elsewhere — "
     "numbers not ported in, and accessories not attached to the boxes that were sold."),
    ("churn", "Port-outs & Churn",
     "Subscribers that left, were transferred out, or were suspended, by how soon after the sale."),
    ("inventory", "Inventory & Assets",
     "Units the ledger and the shelf disagree about, and device costs or reimbursements that came "
     "back short."),
    ("distributor", "Distributor & Payables",
     "Invoices, credit memos and rebates where what we were billed, received or promised do not "
     "agree."),
    ("feed", "Feed & Data Integrity",
     "A store or payment type the platform received data for but cannot place — a gap that makes "
     "every other number for that store wrong."),
)

#: Area keys in board order.
AREA_KEYS = tuple(k for k, _l, _b in AREAS)
AREA_LABELS = {k: l for k, l, _b in AREAS}
AREA_BLURBS = {k: b for k, _l, b in AREAS}

#: Where a finding goes when its type is not registered. It is COUNTED AND NAMED, never dropped —
#: the §19.26 rule ("missing beats wrong") applied to the board: a manager must be able to tell
#: "nothing open" from "something open that nobody classified".
UNASSIGNED = "unassigned"
UNASSIGNED_LABEL = "Unclassified"


# ── The types. ───────────────────────────────────────────────────────────────────────────────────
# key      the canonical flag_type a writer stamps.
# label    what a manager reads. No table/column names (index §19.38).
# area     which Management Watchdog page it is reviewed on.
# sev      the severity a writer stamps when it has no sharper judgement of its own. A detector that
#          grades its own findings (asset's critical-vs-warning, port-out's day bands) passes an
#          override to `severity_for` and this is only the fallback.
# writer   the module that emits it — so a reader of the board can find the rule.
# grain    'transaction' (names one sale/line/unit), 'store_day', 'rep_period' or 'store_period'.
#          The grain is what tells a manager whether they can click through to a single transaction;
#          it is also the honest answer to "why can't I see which sale this was".
# legacy   other spellings the same finding has been stored under. Read-path only.
# prefix   True when the stored value is this key plus a trailing detail (asset's dynamic types).
TYPES: dict[str, dict] = {
    # ── Cash & Closing ──────────────────────────────────────────────────────────────────────────
    # New in this PR. The signals all come from `commcalc.closing_attempt`, which has carried them
    # since migration 103 with nothing watching them.
    "CASH_OVER": {
        "label": "Drawer over the point-of-sale figure",
        "area": "cash", "sev": HIGH, "writer": "closing/cash_watchdog.py", "grain": "store_day",
    },
    "CASH_SHORT": {
        "label": "Drawer short of the point-of-sale figure",
        "area": "cash", "sev": CRITICAL, "writer": "closing/cash_watchdog.py", "grain": "store_day",
    },
    "CREDIT_VARIANCE": {
        "label": "Card total does not match the point-of-sale figure",
        "area": "cash", "sev": HIGH, "writer": "closing/cash_watchdog.py", "grain": "store_day",
    },
    "CASH_AUTO_ACCEPTED": {
        "label": "Closing accepted on the final try while still mismatched",
        "area": "cash", "sev": CRITICAL, "writer": "closing/cash_watchdog.py", "grain": "store_day",
    },
    "CASH_AWAITING_CORRECTION": {
        "label": "Cash entered, sent back to recount, never returned",
        "area": "cash", "sev": CRITICAL, "writer": "closing/cash_watchdog.py", "grain": "store_day",
    },
    "CASH_REPEAT_VARIANCE": {
        "label": "Same person present on repeated variance days",
        "area": "cash", "sev": HIGH, "writer": "closing/cash_watchdog.py", "grain": "rep_period",
    },
    "Missed Daily Closing": {
        "label": "Daily closing never submitted",
        "area": "cash", "sev": MEDIUM, "writer": "closing/ops_chargebacks.py", "grain": "store_day",
    },

    # ── Voids, Returns & Waived Fees ────────────────────────────────────────────────────────────
    # New in this PR, except SETUP_FEE_MISSING which already existed and belongs with them: a waived
    # fee and a reversed sale are the same family of "the transaction did not stand as written".
    "VOID_RATE_HIGH": {
        "label": "Void rate above the allowed share of lines",
        "area": "voids", "sev": HIGH, "writer": "commcalc/void_watchdog.py", "grain": "rep_period",
    },
    "RETURN_RATE_HIGH": {
        "label": "Return rate above the allowed share of lines",
        "area": "voids", "sev": MEDIUM, "writer": "commcalc/void_watchdog.py", "grain": "rep_period",
    },
    "VOID_AFTER_SALE": {
        "label": "Same device both sold and voided",
        "area": "voids", "sev": CRITICAL, "writer": "commcalc/void_watchdog.py",
        "grain": "transaction",
    },
    "VOID_UNATTRIBUTED": {
        "label": "Voided lines with nobody named on them",
        "area": "voids", "sev": HIGH, "writer": "commcalc/void_watchdog.py", "grain": "store_period",
    },
    "SETUP_FEE_MISSING": {
        "label": "Activation with no setup fee charged",
        "area": "voids", "sev": MEDIUM, "writer": "commcalc/flags.py", "grain": "rep_period",
    },

    # ── Sales Records & Month-End Files ─────────────────────────────────────────────────────────
    # OWNER DIRECTIVE 2026-12-16: *"take out sales leak from commission discrepancy and make it its
    # own and redefine sales leak by what it really does than a name sales leak which does not mean
    # anything to the user"*. All three types below are written by `sales_recon`, which compares the
    # tenant's daily sales feed against its own month-end sales file at transaction grain — it reads
    # NO carrier commission feed, so none of them can be evidence about commission the carrier owes.
    # The stored `flag_type` spellings are unchanged (they are inside the identity hash); what moved
    # is the AREA, which is a property of the type and is never stored on a row, and the LABEL.
    "sales_leak": {
        "label": "Sale in the daily feed, missing from the month-end sales file",
        "area": "sales_record", "sev": HIGH, "writer": "commcalc/sales_recon.py",
        "grain": "transaction", "commission_discrepancy": False,
    },
    "sales_amount_mismatch": {
        "label": "Sale totals disagree between the daily feed and the month-end file",
        "area": "sales_record", "sev": HIGH, "writer": "commcalc/sales_recon.py",
        "grain": "transaction", "commission_discrepancy": False,
    },
    # ONE condition for a closed month whose month-end archive never arrived — NOT one finding per
    # transaction. The per-transaction `sales_leak` is a claim about a sale; this is a claim about a
    # FILE, so its grain is the period and exactly one row exists per period (owner 2026-10-06:
    # September raised 11,233 criticals for a single missing archive). See sales_recon.comparability.
    "sales_basis_not_loaded": {
        "label": "Closed month has no month-end sales archive",
        "area": "sales_record", "sev": HIGH, "writer": "commcalc/sales_recon.py",
        "grain": "period", "commission_discrepancy": False,
    },
    "CHARGEBACK": {
        "label": "Commission discrepancy — commission clawed back",
        "area": "commission", "sev": HIGH, "writer": "commcalc/flags.py", "grain": "transaction",
        "commission_discrepancy": True,
    },
    # ── THE RESIDUAL GAP (owner ask 2026-12-15, §COMMCALC-131) ──────────────────────────────────
    # ONE mechanism, two verdicts: `commcalc/residual_gap.assess`. Both are about money the CARRIER
    # owes US on a line it has already paid for once, which is why both carry the owner's wording.
    # `transaction` grain is honest here: each finding names ONE phone line a manager can look up.
    "RESIDUAL_STOPPED_AFTER_FIRST": {
        "label": "Commission discrepancy — paid at activation, then nothing in any later month",
        "area": "commission", "sev": HIGH, "writer": "commcalc/residual_gap.py",
        "grain": "transaction", "commission_discrepancy": True,
    },
    "RESIDUAL_NEVER_RECEIVED": {
        "label": "Commission discrepancy — paid for the activation, residual never received",
        "area": "commission", "sev": HIGH, "writer": "commcalc/residual_gap.py",
        "grain": "transaction", "commission_discrepancy": True,
    },
    # ── THE REMITTANCE THE SETTLEMENT REPORT NEVER CARRIED (owner ask 2026-12-15, answered
    # 2026-12-16: "The store paid the carrier"; §COMMCALC-134) ───────────────────────────────────
    # `store_period` grain and it is the HONEST one: a bill payment carries no phone number, no
    # device and no subscriber, so a reviewer cannot click through to a transaction and the grain
    # says so rather than implying otherwise. See `commcalc/billpay_settlement_gap.py` for why this
    # is not a row in `residual_gap._VERDICT_RULES`.
    "BILLPAY_REMITTED_NOT_SETTLED": {
        "label": "Commission discrepancy — bill payment remitted to the carrier, never settled back",
        "area": "commission", "sev": HIGH, "writer": "commcalc/billpay_settlement_gap.py",
        "grain": "store_period", "commission_discrepancy": True,
    },
    "INSTALLMENT_WITHHELD_UNPAID": {
        "label": "Installment withheld because the line stopped paying",
        "area": "commission", "sev": MEDIUM, "writer": "commcalc/sale_installment_engine.py",
        "grain": "transaction", "commission_discrepancy": False,
    },
    "SOLD_LINE_NOT_PAYING": {
        "label": "Sold line not paying, so the rep's commission is gated",
        "area": "commission", "sev": MEDIUM, "writer": "commcalc/sale_installment_engine.py",
        "grain": "transaction", "commission_discrepancy": False,
    },

    # ── Fraud & Identity ────────────────────────────────────────────────────────────────────────
    "DUPLICATE_IMEI": {
        "label": "One device used on several lines",
        "area": "fraud", "sev": HIGH, "writer": "commcalc/flags.py", "grain": "transaction",
    },
    "RSK_ACTIVATIONS": {
        "label": "Activation pattern flagged as risky",
        "area": "fraud", "sev": HIGH, "writer": "commcalc/flags.py", "grain": "rep_period",
    },
    # SEVERAL HANDSETS TO ONE BUYER IN ONE DAY (owner ask 2026-10-12, index COMMCALC-04). Grouped
    # ACROSS receipts on purpose: 191 of the 501 live cases are split over several sales and a
    # per-receipt test cannot see them (worst: 16 handsets on 8 receipts, all $0.00). `transaction`
    # grain would be wrong — the finding IS a SET of transactions, not one. `store_day` is the
    # honest fit in this registry's existing vocabulary: the case is keyed on the store and the day
    # and a manager drills into that store-day, with the buyer and the receipt split inside the
    # evidence. It was first written as a new word, `buyer_day`, and rule D4 rejected it — correctly:
    # a fifth grain nobody renders is how a shared vocabulary rots.
    "MULTI_HANDSET_ONE_BUYER": {
        "label": "Several handsets to one buyer in one day",
        "area": "fraud", "sev": HIGH, "writer": "commcalc/multi_handset_day.py",
        "grain": "store_day",
    },
    # A BYOD ACTIVATION AND AN UPGRADE ON ONE NUMBER IN ONE DAY (owner ask 2026-10-28, index
    # §COMMCALC-43). `store_day` for the same reason the row above carries it: the finding IS a set
    # of transactions keyed on the store and the day — a manager drills into that store-day and the
    # phone line and the receipt split sit inside the evidence — so `transaction` would promise a
    # single sale to click through to that does not exist. The unit counted is an ACTIVATION EVENT
    # (`line_class.activation_events`), never a line: every line of a receipt carries the receipt's
    # contract type, so counting lines read 456 live number-days where counting events reads 95.
    "BYOD_AND_UPGRADE_SAME_NUMBER": {
        "label": "A brought device and an upgrade on one number in one day",
        "area": "fraud", "sev": HIGH, "writer": "commcalc/byod_upgrade_day.py",
        "grain": "store_day",
    },

    # ── Port-outs & Churn ───────────────────────────────────────────────────────────────────────
    "PORT_OUT_30DAY": {
        "label": "Ported out within 30 days of the sale",
        "area": "churn", "sev": CRITICAL, "writer": "commcalc/portout_flags.py",
        "grain": "transaction",
    },
    "PORT_OUT_60DAY": {
        "label": "Ported out within 60 days of the sale",
        "area": "churn", "sev": HIGH, "writer": "commcalc/portout_flags.py", "grain": "transaction",
    },
    "PORT_OUT_90PLUS": {
        "label": "Ported out after 90 days",
        "area": "churn", "sev": LOW, "writer": "commcalc/portout_flags.py", "grain": "transaction",
    },
    "PORT_OUT_NODATE": {
        "label": "Ported out, sale date unknown",
        "area": "churn", "sev": LOW, "writer": "commcalc/portout_flags.py", "grain": "transaction",
    },
    "RESIDUAL_TRANSFER_OUT": {
        "label": "Subscriber transferred to another dealer",
        "area": "churn", "sev": MEDIUM, "writer": "commcalc/portout_flags.py",
        "grain": "transaction",
    },
    "INVOLUNTARY_SUSPENDED": {
        "label": "Subscriber suspended for non-payment",
        "area": "churn", "sev": MEDIUM, "writer": "commcalc/portout_flags.py",
        "grain": "transaction",
    },
    # RE-KEYED 2026-10-09 (index §61). This was registered as `HIGH_PORT_OUT_RATE`, "store port-out
    # rate above the allowed share" — and the detector behind it never measured a port-out. It read
    # `raw_dlar_store.port_pct`, which the feed fills from the carrier's `port_ins` (the share of a
    # store's activations WON from another carrier), multiplied an already-percent value by 100, and
    # flagged everything above 15 — so it fired on every store with a single port-in, and called the
    # estate's best porting doors a churn risk. There is no port-out figure on that feed at all.
    # The finding that column CAN support is the opposite one, and it is what the owner asked to see
    # on 2026-10-09 ("who are porting in less numbers — the logic is built but not displayed"). The
    # old spelling stays declared as `legacy` so the stored history still canonicalises and no
    # manager's past ruling is orphaned (flag_persist.py's rule), and the area moves from `churn`,
    # which it was never evidence about, to `sales`.
    "LOW_PORT_IN_RATE": {
        "label": "Carrier reports few numbers ported in to this store",
        "area": "sales", "sev": MEDIUM, "writer": "commcalc/flags.py", "grain": "store_period",
        "legacy": ("HIGH_PORT_OUT_RATE",),
    },

    # ── Inventory & Assets ──────────────────────────────────────────────────────────────────────
    # `Inventory mismatch — <kind>` is written as an f-string, so its stored value is unbounded.
    # `prefix` is how a registry covers a type whose author chose to spell the detail into the name;
    # the base key is what the board groups on.
    "Inventory mismatch": {
        "label": "Ledger and shelf disagree",
        "area": "inventory", "sev": MEDIUM, "writer": "asset/router.py", "grain": "transaction",
        "prefix": True,
    },
    "Hotsheet Underpayment": {
        "label": "Device reimbursed below the published rate",
        "area": "inventory", "sev": MEDIUM, "writer": "asset/router.py", "grain": "transaction",
    },
    "Asset Appeal / Denied Payment": {
        "label": "Device payment denied on appeal",
        "area": "inventory", "sev": CRITICAL, "writer": "asset/router.py", "grain": "transaction",
    },
    "RMA Reimbursement Gap": {
        "label": "Returned device never reimbursed",
        "area": "inventory", "sev": MEDIUM, "writer": "asset/router.py", "grain": "transaction",
    },
    "Device Undercharge": {
        "label": "Device sold below its cost",
        "area": "inventory", "sev": MEDIUM, "writer": "asset/router.py", "grain": "transaction",
    },

    # ── Distributor & Payables ──────────────────────────────────────────────────────────────────
    "Upcoming VIP Invoice Due": {
        "label": "Distributor invoice due soon",
        "area": "distributor", "sev": MEDIUM, "writer": "asset/invoice_due.py", "grain": "transaction",
    },
    "VIP Invoice Overdue": {
        "label": "Distributor invoice overdue",
        "area": "distributor", "sev": CRITICAL, "writer": "asset/invoice_due.py",
        "grain": "transaction",
    },
    "Distributor credit-memo recon (company-wide)": {
        "label": "Credit memos do not reconcile, company-wide",
        "area": "distributor", "sev": MEDIUM, "writer": "account/recon.py", "grain": "store_period",
    },
    "Distributor credit-memo recon (store)": {
        "label": "Credit memos do not reconcile for a store",
        "area": "distributor", "sev": MEDIUM, "writer": "account/recon.py", "grain": "store_period",
    },
    "Equipment Rebate Not Received": {
        "label": "Rebate earned but never received",
        "area": "distributor", "sev": MEDIUM, "writer": "payables/engine.py", "grain": "transaction",
    },
    # Owner report 2026-10-08 (§19.52): the carrier statement and the distributor's reimbursement
    # ledger are the SAME money, so the distributor claiming more than the carrier paid means it says
    # it was reimbursed and the carrier never paid it. Store-month grain because the paid side is a
    # statement total with no device grain — a manager cannot click through to a device on that side
    # and this registry says so rather than letting them try.
    "DEVICE_REIMB_CLAIMED_NOT_PAID": {
        "label": "Distributor claims a device reimbursement the carrier never paid",
        "area": "distributor", "sev": HIGH, "writer": "commcalc/device_reimb_recon.py",
        "grain": "store_period", "commission_discrepancy": False,
    },

    # ── Feed & Data Integrity ───────────────────────────────────────────────────────────────────
    "MISSING_STORE_SALES": {
        "label": "Store in the sales feed that cannot be placed",
        "area": "feed", "sev": MEDIUM, "writer": "commcalc/flags.py", "grain": "store_period",
    },
    "MISSING_STORE_PAYMENT": {
        "label": "Store in the payment feed that cannot be placed",
        "area": "feed", "sev": MEDIUM, "writer": "commcalc/flags.py", "grain": "store_period",
    },
    "UNMAPPED_PAYMENT_TYPE": {
        "label": "Payment type the platform does not recognise",
        "area": "feed", "sev": LOW, "writer": "commcalc/flags.py", "grain": "store_period",
    },
    # The other half of §19.52, and the half that protects a real person's store: a store-month whose
    # carrier statement arrived short, or whose device-financing money is not classified, is reported
    # HERE — as something to settle in the feed or the configuration — instead of as a shortfall
    # finding against the store. An absence is never a zero, and it is never an accusation either.
    "DEVICE_REIMB_NOT_MEASURED": {
        "label": "Device reimbursement could not be reconciled for this store-month",
        "area": "feed", "sev": MEDIUM, "writer": "commcalc/device_reimb_recon.py",
        "grain": "store_period",
    },
}

#: Types `commcalc/flags.py`'s docstring names that the code does NOT emit: MRC_IMEI_MISMATCH,
#: ACCESSORY_LOSS, RSK_NON_PAYMENT, HIGH_CHURN_RATE. They are left OUT of TYPES on purpose. The
#: registry is a record of what the platform actually writes, and registering a type nobody emits
#: would put a permanently-empty row on the management board — the fake-zero this house forbids. The
#: stale docstring is reported, not papered over (see the PR body).
DOCUMENTED_NOT_EMITTED = ("MRC_IMEI_MISMATCH", "ACCESSORY_LOSS", "RSK_NON_PAYMENT",
                          "HIGH_CHURN_RATE")

#: Prefix types, longest first, so `canon_type` matches the most specific one.
_PREFIX_KEYS = tuple(sorted((k for k, m in TYPES.items() if m.get("prefix")),
                            key=len, reverse=True))

#: Legacy spelling → canonical key. Built from each type's own `legacy` list so there is exactly one
#: place a second spelling is ever declared.
_LEGACY: dict[str, str] = {}
for _k, _m in TYPES.items():
    for _alias in _m.get("legacy") or ():
        _LEGACY[str(_alias).strip().lower()] = _k

#: Canonical key, case-folded → key. A writer that lower-cased its own type still resolves.
_FOLDED = {k.strip().lower(): k for k in TYPES}


def canon_type(raw) -> str | None:
    """PURE. Any stored `flag_type` → its registered key, or None when nothing covers it.

    Exact match, then case-folded, then a declared legacy spelling, then a prefix type. None is a
    real answer and the caller must keep it (see UNASSIGNED) — guessing an area for an unknown
    finding would put it under a heading its rule never meant.
    """
    s = str(raw or "").strip()
    if not s:
        return None
    if s in TYPES:
        return s
    low = s.lower()
    if low in _FOLDED:
        return _FOLDED[low]
    if low in _LEGACY:
        return _LEGACY[low]
    for p in _PREFIX_KEYS:
        if low.startswith(p.strip().lower()):
            return p
    return None


def area_of(raw) -> str:
    """PURE. Which Management Watchdog area a stored `flag_type` is reviewed on.

    UNASSIGNED when the type is not registered — counted and named on the board, never dropped.
    """
    k = canon_type(raw)
    return TYPES[k]["area"] if k else UNASSIGNED


def label_of(raw) -> str:
    """PURE. What a manager reads for a stored `flag_type`. Falls back to the stored value itself,
    so an unregistered finding shows the words its author wrote rather than a blank."""
    k = canon_type(raw)
    return TYPES[k]["label"] if k else str(raw or "").strip()


#: ── "COMMISSION DISCREPANCY" — the owner's own word for the findings about INCOMING money ───────
#:
#: OWNER ASK 2026-12-15, verbatim: *"Rename all these flags as commission discrepancy if they a re
#: related to incoming commissions"*.
#:
#: ★ THE RENAME IS A LABEL CHANGE AND CAN NEVER BE ANYTHING ELSE. `flag_type` is INSIDE the identity
#: hash — `flag_persist._material` builds `v1|<YYYYMM>|<FLAG_TYPE>|…`, mirrored byte-for-byte by
#: `commcalc.flag_key_material` (mig 287) — so re-spelling a stored type orphans every manager's
#: ruling and re-raises every finding as new. The rule at the top of this file already said so; this
#: is the first change that had to obey it at scale. 25,058 live rows carry the three renamed types
#: (23,151 `sales_leak`, 1,907 `CHARGEBACK`, 0 `sales_amount_mismatch`, measured 2026-12-16) and not
#: one of them is rewritten.
#:
#: THE PRINCIPLE, stated so the next type does not need a ruling: **is this money the carrier owes
#: US for selling or activating?** Not the area it happens to sit in, and not merely "money we are
#: owed".
#:
#: IN, and why:
#:   CHARGEBACK                    commission the carrier TOOK BACK. Same money, pointing backwards.
#:   RESIDUAL_STOPPED_AFTER_FIRST  the trailing months of a commission the carrier began paying.
#:   RESIDUAL_NEVER_RECEIVED       the residual on a line the carrier paid an activation for.
#:   BILLPAY_REMITTED_NOT_SETTLED  a bill payment the counter took and passed to the carrier that the
#:                                 carrier's settlement report has no record of. RULED IN 2026-12-16,
#:                                 and the reasoning is meant to be read rather than assumed from the
#:                                 heading. Taking a customer's bill payment IS a transaction the
#:                                 dealer is paid for by the carrier; what it is paid rides the
#:                                 settlement report, and a remittance that report never carried has
#:                                 had NOTHING paid on it, because the settlement record is the only
#:                                 place the payment exists on the carrier's side. Same payer, same
#:                                 direction (incoming), same question — "did the carrier pay us what
#:                                 it owes for a transaction we performed". It is NOT the
#:                                 `DEVICE_REIMB_CLAIMED_NOT_PAID` case: nothing here reimburses a
#:                                 cost we bore, and no device money moves. The one thing that could
#:                                 overturn it is a company that earns nothing at all on bill
#:                                 payments — and such a company declares the bucket NOT APPLICABLE,
#:                                 which stops the detector before a finding is ever raised.
#:
#: OUT, and why — each one judged on the principle, not on its heading:
#:   sales_leak                    ★ RULED OUT 2026-12-16, having been ruled IN on 2026-12-15. The
#:   sales_amount_mismatch         2026-12-15 ruling read the registry's own label, which said "sale
#:                                 the commission feed never carried". The CODE says otherwise:
#:                                 `sales_recon.sync_recon_flags` compares the daily sales feed to
#:                                 the month-end sales file and never opens a commission feed, so
#:                                 neither finding is evidence that a carrier owes us anything. The
#:                                 23,151 live findings worth $1,805,776.64 (measured 2026-12-16) are
#:                                 month-end files that did not match the daily feed. A description
#:                                 is not a measurement, and this is what it cost: a whole family of
#:                                 findings spent a day in the wrong queue because the label was
#:                                 believed over the detector. Both moved to the `sales_record` area.
#:   sales_basis_not_loaded        a claim about a FILE, not about money. The month-end archive never
#:                                 arrived; nothing is owed, something is missing. Calling it a
#:                                 commission discrepancy would hide a data gap inside a money queue.
#:   INSTALLMENT_WITHHELD_UNPAID   OUR money, withheld from a REP. The direction is outbound: the
#:   SOLD_LINE_NOT_PAYING          carrier owes us nothing on either of these.
#:   DEVICE_REIMB_CLAIMED_NOT_PAID the carrier not paying a device REIMBURSEMENT. Incoming carrier
#:                                 money, but not commission — it reimburses a COST. Renaming it
#:                                 would force the same rename on `Equipment Rebate Not Received`,
#:                                 `RMA Reimbursement Gap` and `Hotsheet Underpayment`, which are
#:                                 device money by anyone's reading, and would move a `distributor`
#:                                 finding under a commission heading its reviewer does not work.
#:                                 This is the judgement call of the set and it is stated, not hidden.
#:
#: A NEW TYPE MUST DECIDE. `harness_flag_label_one_home.py` §B fails the build when a type in the
#: `commission` area carries no `commission_discrepancy` key at all, so the next detector cannot be
#: shipped without someone ruling on it either way.
COMMISSION_DISCREPANCY_PREFIX = "Commission discrepancy"

#: Types the owner's wording covers, in registry order. DERIVED from the declaration on each type —
#: a second hand-written list is the copied fact this house forbids.
COMMISSION_DISCREPANCY = tuple(k for k, m in TYPES.items() if m.get("commission_discrepancy"))

#: Types RULED OUT explicitly, so "nobody looked" and "looked and said no" are different states.
#: Their rows carry `commission_discrepancy: False` — the absence of the key is not a ruling.
COMMISSION_DISCREPANCY_RULED_OUT = tuple(
    k for k, m in TYPES.items() if m.get("commission_discrepancy") is False)


def is_commission_discrepancy(raw) -> bool:
    """PURE. Is a stored `flag_type` one of the findings about incoming carrier commission?"""
    k = canon_type(raw)
    return bool(k and TYPES[k].get("commission_discrepancy"))


def grain_of(raw) -> str | None:
    """PURE. 'transaction' | 'store_day' | 'rep_period' | 'store_period' for a stored type, else None.

    This is the honest answer to "why can't I click through to the sale": a `rep_period` finding
    counts transactions it did not keep, so there is nothing to click.
    """
    k = canon_type(raw)
    return TYPES[k]["grain"] if k else None


def types_in_area(area) -> tuple[str, ...]:
    """PURE. The canonical keys reviewed on one area's page, in registry order."""
    a = str(area or "").strip()
    return tuple(k for k, m in TYPES.items() if m["area"] == a)


def severity_for(flag_type, override=None) -> str:
    """PURE. The severity a WRITER stamps, so new rows are canonical at birth.

    `override` is for a detector that grades its own findings — asset's critical-vs-warning, the
    port-out day bands — and is canonicalised through the same scale, so a writer cannot introduce a
    fifth level by passing one. With no override the registered default is used; an unregistered type
    falls back to MEDIUM rather than raising, because refusing to write a finding is worse than
    writing it at the middle level.
    """
    if override not in (None, ""):
        return canon_sev(override)
    k = canon_type(flag_type)
    return TYPES[k]["sev"] if k else MEDIUM


def stamp(rows):
    """THE WRITE-SIDE DEREFERENCE. Canonicalise `severity` on every finding, IN PLACE, and return it.

    This is the one line each of the six writers calls before handing its rows on, and it is what
    makes the registry a dereference rather than a document. A writer keeps its own judgement — the
    value it already wrote is passed through as the `override`, so asset's critical-vs-warning and
    the port-out day bands survive — but it comes out on the ONE scale, so the board can order by it.

    `harness_flag_registry_lock.py` fails the build if a writer of `commcalc.flags` does not call
    this, which is what stops the seventh module inventing a fifth vocabulary.

    A row with no `flag_type` is left alone: stamping a severity onto a finding with no kind would be
    inventing a judgement about something we cannot classify.
    """
    for r in rows or ():
        if not isinstance(r, dict):
            continue
        ft = r.get("flag_type")
        if not str(ft or "").strip():
            continue
        r["severity"] = severity_for(ft, r.get("severity"))
    return rows


#: ── THE READ-SIDE DEREFERENCE (owner ask 2026-12-15) ─────────────────────────────────────────────
#: The names of the fields `decorate` adds. Declared so a surface and this module cannot drift about
#: what the label field is called, and so the lock harness can assert on it by identity.
LABEL_FIELD = "type_label"
DECORATED_FIELDS = (LABEL_FIELD, "area", "grain", "is_commission_discrepancy")


def decorate(rows):
    """THE READ-SIDE DEREFERENCE. Stamp the registry's words onto findings, IN PLACE, and return them.

    `stamp()` is the write-side twin (it canonicalises severity as a finding is born); this is what
    every surface that SHOWS a finding calls, and it is what makes the label a dereference rather
    than four copies of a string.

    ★ WHY THIS EXISTS, and what it cost to find out. `label_of` had exactly ONE caller — the
    Management Watchdog pages. The three other surfaces that print a flag's kind each printed the RAW
    stored `flag_type` with the underscores swapped for spaces: the All Flags page, the employee's own
    widget, and the EMAILED flags report. So renaming a label in this registry would have changed the
    words on one screen of four, which is the "wrote the registry without wiring the callers" non-fix
    CLAUDE.md records as having happened three times here. All four now call THIS, and
    `harness_flag_label_one_home.py` fails the build if any of them stops.

    A row with no `flag_type` is left with the raw value as its label rather than a blank — the same
    posture `label_of` already takes, because an unregistered finding must still be readable.
    """
    for r in rows or ():
        if not isinstance(r, dict):
            continue
        ft = r.get("flag_type")
        r[LABEL_FIELD] = label_of(ft)
        r["area"] = area_of(ft)
        r["grain"] = grain_of(ft)
        r["is_commission_discrepancy"] = is_commission_discrepancy(ft)
        if str(r.get("severity") or "").strip():
            r["severity"] = canon_sev(r.get("severity"))
    return rows


def unregistered_types(rows) -> list[str]:
    """PURE. The distinct `flag_type` values in `rows` that this registry does not cover, sorted.

    Used by the board (to NAME its unclassified bucket) and by the guard (to report a type somebody
    shipped without registering). Returns the values as STORED, because that is what somebody has to
    search the code for.
    """
    out = set()
    for r in rows or ():
        ft = str((r or {}).get("flag_type") or "").strip()
        if ft and canon_type(ft) is None:
            out.add(ft)
    return sorted(out)


# ── Per-org rules (RULE TWO). ────────────────────────────────────────────────────────────────────
# A watchdog's thresholds are CONFIG, never code. The house defaults live here; a tenant overrides
# them with a `commcalc.watchdog_rule` row (mig 1056), which `rule_params` merges over the default.
# No tenant, carrier or store name appears in either.
#
# Every default was chosen to be deliberately quiet on arrival: a watchdog that flags a third of
# store-days on day one is the alert noise §19.17 removed, and a manager who mutes a board never
# un-mutes it. The thresholds are the tenant's to tighten.
DEFAULT_PARAMS: dict[str, dict] = {
    # Dollars of variance before a drawer day is a finding. Coin-level rounding is not a watchdog.
    "CASH_OVER": {"tolerance": 20.0},
    "CASH_SHORT": {"tolerance": 20.0},
    "CREDIT_VARIANCE": {"tolerance": 20.0},
    # Size-independent: being accepted while still mismatched IS the finding.
    "CASH_AUTO_ACCEPTED": {"tolerance": 0.0},
    "CASH_AWAITING_CORRECTION": {},
    # How many variance days by one person, inside the window, before the pattern is the finding.
    "CASH_REPEAT_VARIANCE": {"min_days": 3},
    # Share of a person's lines, and the floor below which a share means nothing.
    "VOID_RATE_HIGH": {"max_share": 0.05, "min_lines": 20},
    "RETURN_RATE_HIGH": {"max_share": 0.08, "min_lines": 20},
    "VOID_AFTER_SALE": {},
    "VOID_UNATTRIBUTED": {"min_lines": 1},
    # How many handsets to ONE buyer at ONE store in ONE day before a human should look. EXCLUSIVE
    # (3 flags, 2 does not). 2 is the owner's own number for the same question on an uploaded
    # carrier statement (index COMMCALC-03), kept identical here so one question has one answer
    # across both feeds; a tenant moves it with a watchdog_rule row, never a code change.
    "MULTI_HANDSET_ONE_BUYER": {"max_handsets": 2},
    # WHICH ACTIVATION CLASSES MUST BOTH APPEAR on one phone line at one store on one day before a
    # human should look. The owner's question is byod + upgrade; the pair is a config row rather
    # than a code branch so a tenant who wants byod + port, or all three, edits a row (RULE TWO) —
    # and the words are `line_class` CLASS names, which are the platform's own vocabulary and name
    # no carrier, tenant or product. A "must be on separate receipts" key was written here and
    # REMOVED the same day: `activation_events` keys an event on (invoice, phone line), so a pair is
    # always on two receipts already and the key could never change an outcome. The reasoning is kept
    # on `byod_upgrade_day.CLASSES_KEY` so nobody adds it back.
    "BYOD_AND_UPGRADE_SAME_NUMBER": {"classes": ["byod", "upgrade"]},
    # ── THE RESIDUAL GAP (§COMMCALC-131) ────────────────────────────────────────────────────────
    # `min_months_after` — how many months of residual reporting must have PASSED before a missing
    # residual is a finding rather than "too early to tell". 1 is the quietest number that can mean
    # anything: a line activated in the month being reported has had no later month to be paid in.
    #
    # `live_statuses` — the carrier status words THIS COMPANY declares as "the line is still live".
    # ★ EMPTY ON PURPOSE AND IT MUST STAY EMPTY. A status word is a tenant's vocabulary, and a house
    # default here would be one company's words answering another company's question — the one place
    # the house-default pattern is BANNED (owner directive 2026-10-30). Nothing is lost by leaving it
    # empty: `residual_gap.line_live` answers from the feed's own STRUCTURE (an end date on the line,
    # and whether the carrier still reported it in the latest month loaded) and publishes which test
    # it used. A tenant that declares words gets them obeyed ahead of the structural test.
    # `harness_flag_label_one_home.py` §D fails the build if a status word appears here.
    "RESIDUAL_STOPPED_AFTER_FIRST": {"min_months_after": 1, "live_statuses": []},
    "RESIDUAL_NEVER_RECEIVED": {"min_months_after": 1, "live_statuses": []},
    # ── THE REMITTANCE GAP (§COMMCALC-134) ──────────────────────────────────────────────────────
    # `min_unsettled_amt` — dollars of a store's remittances, across the whole period, that the
    # settlement report has no record of before it is worth a manager's time. EXCLUSIVE, and a
    # POLICY rather than a vocabulary, which is why a house default is right here: it names nobody's
    # words. The per-store-day $1 tolerance of the recon this reads is a separate, finer question
    # and is NOT re-decided here.
    # `min_store_days` — how many store-days both reports must have answered for before a difference
    # between them means anything. One answered day is enough to be a real difference; the key exists
    # so a tenant can demand more without a code change (RULE TWO).
    # ★ NO VOCABULARY KEY LIVES HERE. Which lines are bill payments, and which report settles them,
    # are DECLARATIONS a company makes in its own config — never a threshold and never a default
    # (owner directive 2026-10-30). `harness_billpay_settlement_gap.py` §D fails the build if a
    # vocabulary key appears in this row.
    "BILLPAY_REMITTED_NOT_SETTLED": {"min_unsettled_amt": 25.0, "min_store_days": 1},
}


def default_params(flag_type) -> dict:
    """PURE. The house thresholds for a type — a COPY, so a caller cannot mutate the defaults."""
    k = canon_type(flag_type) or str(flag_type or "").strip()
    return dict(DEFAULT_PARAMS.get(k) or {})


def rule_params(flag_type, rows=None) -> dict:
    """PURE. The thresholds in force for a type: the house defaults with a tenant's row merged over.

    `rows` is what the caller read from `commcalc.watchdog_rule` for ITS OWN org — this module does
    no I/O and never sees an org id, so it cannot leak one tenant's config into another's run. A row
    whose `params` is not an object is ignored rather than trusted, and a key the house does not
    declare is ignored too: a typo in config must not silently disable a threshold.
    """
    out = default_params(flag_type)
    k = canon_type(flag_type) or str(flag_type or "").strip()
    for r in rows or ():
        if str((r or {}).get("flag_type") or "").strip() != k:
            continue
        p = (r or {}).get("params")
        if isinstance(p, dict):
            for pk, pv in p.items():
                if pk in out:
                    out[pk] = pv
    return out


def is_enabled(flag_type, rows=None, default=True) -> bool:
    """PURE. Whether a watchdog runs for this org. Absent row = the house default (on).

    A tenant switches a watchdog off with `enabled = false`; `enabled` NULL on the row means "no
    opinion", which is the house default, not off — an operator clearing a cell must not silently
    stop a cash check.
    """
    k = canon_type(flag_type) or str(flag_type or "").strip()
    for r in rows or ():
        if str((r or {}).get("flag_type") or "").strip() != k:
            continue
        v = (r or {}).get("enabled")
        if v is None:
            return default
        return bool(v)
    return default


def area_summary(flag_rows) -> list[dict]:
    """PURE. The Management Watchdog board: one row per area, with its open findings counted.

    `flag_rows` are the caller's already-org-scoped `commcalc.flags` rows. Every area in AREAS is
    returned even at zero, so the board is a complete statement of what is watched rather than a list
    of today's bad news. UNASSIGNED is appended ONLY when something landed in it.
    """
    counts: dict[str, int] = {k: 0 for k in AREA_KEYS}
    worst: dict[str, int] = {}
    unassigned = 0
    unassigned_worst = None
    for r in flag_rows or ():
        ft = (r or {}).get("flag_type")
        a = area_of(ft)
        rank = sev_rank((r or {}).get("severity"))
        if a == UNASSIGNED:
            unassigned += 1
            unassigned_worst = rank if unassigned_worst is None else min(unassigned_worst, rank)
            continue
        counts[a] = counts.get(a, 0) + 1
        worst[a] = rank if a not in worst else min(worst[a], rank)
    out = [{"area": k, "label": AREA_LABELS[k], "blurb": AREA_BLURBS[k],
            "open_count": counts.get(k, 0),
            "worst_severity": SEVERITIES[worst[k]] if k in worst else None,
            "types": list(types_in_area(k))}
           for k in AREA_KEYS]
    if unassigned:
        out.append({"area": UNASSIGNED, "label": UNASSIGNED_LABEL,
                    "blurb": "Findings whose kind is not registered yet. Counted here so the board "
                             "is never read as complete when it is not.",
                    "open_count": unassigned,
                    "worst_severity": SEVERITIES[unassigned_worst]
                    if unassigned_worst is not None else None,
                    "types": []})
    return out


if __name__ == "__main__":  # pragma: no cover - smoke
    assert canon_sev("HIGH") == HIGH and canon_sev("warning") == MEDIUM
    assert area_of("Inventory mismatch — on-hand") == "inventory"
    assert area_of("nonsense") == UNASSIGNED
    assert severity_for("CASH_SHORT") == CRITICAL
    print("flag_registry self-test OK —", len(TYPES), "types in", len(AREAS), "areas")
