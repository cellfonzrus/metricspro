"""Chart of Accounts — deterministic aggregation (the authoritative numbers).

Maps the app's existing money data into the confirmed chart of accounts
(CHART_OF_ACCOUNTS.md, cash basis, multi-company) and returns per-line totals,
broken out by store where the source carries a store key so the P&L / Balance
Sheet can be scoped consolidated / per-company / per-store.

Sources (columns verified against the live backend):
  • raw_mi              actual_mi_payout, actual_atu_payout, salesforce_id (per store, mig 1033)
  • raw_comp_report     business_address, compensation_type, payment_amount
  • raw_sales           department, ext_price, gp, voided, store
  • asset_ledger        owed_to_vip, reimbursement, reimbursement_date, selling_price,
                        status (== "On Inventory" ⇒ unsold), category, store, acquired_date
  • rep_commissions     total_payout, store
  • chargeback_items    amount, deduct, store
  • vip_invoices        grand_total, shipping, other_cost, status, location
  • vip_paygo_payments  amount, batch_type (pending|approved), dealer, period
  • store_expenses      amount, expense_name, expense_type, store_code  (store_code → store_address)
  • journal_entries     MANUAL P&L + Balance-Sheet lines
  • store_companies     store_address → company_id (Default Company otherwise)

Lines whose source has no usable store key (carrier comp w/o a matching store, PayGo,
an unattributed journal entry) are "company-wide": they appear in the CONSOLIDATED view
only and read 0 (with a note) under a company/store filter — honest beats mis-attributed.

The MI/ATU RESIDUAL used to sit in that sentence, wrongly: `raw_mi` names the dealer door
on every row (`salesforce_id`), so "no usable store key" was never true of it — the key was
simply not read. Mig 1033 (owner 2026-10-01) reads it, through the ONE home
`residual_subs.canonical_salesforce_store_index`. A door the org's mapping cannot place
still books company-wide, so the company total stays complete; only a genuinely unplaceable
dollar is company-wide now.
"""
import logging
from datetime import date, timedelta

from app.modules.commcalc.calculator import safe_float
from app.modules.commcalc import carrier_map
from app.modules.commcalc import epay_fee_recon as _epay_fee
from app.modules.account import _period
from app.modules.account import device_cogs as _device_cogs
# THE one home for "which store is this string?" (§13a / §64) — this module's `store_resolver` is
# its I/O wrapper and states no resolution rule of its own.
from app.modules.account import store_identity as _sid
# THE ONE HOME for "which hours is this employee paid for, and on what basis" (index §14y).
from app.modules.storeops import payroll_hours_basis as _hours_basis
# THE ONE punch/correction read on the pay path, and the interlock that gates paying from it (§14y).
from app.modules.storeops import payroll_evidence as _payevid
# THE ONE HOME for "what did this period's labour cost, per store" (§STOREOPS-10) — the door onto
# the producer the Payroll Report publishes. This module derives no wage of its own (§ACCOUNT-05).
from app.modules.storeops import labour_cost as _labour_cost
# Canonical finance period parser lives in _period; re-exported here so existing
# `coa.parse_period` callers (recon, engine, router) keep resolving unchanged.
from app.modules.account._period import parse_period  # noqa: F401


def journal_rows(client, org_id, period):
    """THE manual journal entries of a month — EVERY stored spelling (index §19.47).

    One home because there were two readers and they disagreed: `statement_engine._journal_rows`
    matched both spellings while `engine.compute_and_store` matched only the caller's, so the same
    month's hand-entered cash, fixtures and owner capital reached one statement engine and not the
    other. Both now dereference this. Never raises — a journal nobody can read is an empty journal,
    not a failed P&L."""
    try:
        return (client.schema("commcalc").table("journal_entries").select("*")
                .eq("org_id", org_id).in_("period", list(_period.period_keys(period)))
                .execute().data) or []
    except Exception:
        return []

ORG_ID = "00000000-0000-0000-0000-000000000001"

_log = logging.getLogger(__name__)


def _warn(what, exc):
    """Log a degraded source instead of swallowing it silently.

    Every source block in `build_inputs` is wrapped in `try/except: pass` so that one missing table can
    never break a whole statement — the right call, but it also hid a real defect for weeks: the
    `store_borrowings` select named three columns that do not exist, raised on every call, and pinned
    both inter-store lines at $0 for every tenant with nothing in the logs (formula book §F #7). This
    keeps the graceful degradation AND makes the next schema drift visible. NEVER raises.
    """
    try:
        _log.warning("coa: %s — %s: %s", what, type(exc).__name__, exc)
    except Exception:
        pass

# Boost taxonomy — kept ONLY as the emergency fallback for `_sales_classifier` (below). Live
# device/accessory classification is now resolved from the SAME per-tenant config the commission side
# uses (commcalc.accessory_config mig 208 + commcalc.gp_category_map mig 069), so a non-Boost tenant
# whose POS departments/categories differ (luxelink: dept 'BrandedHandset' holds both the 'KittedBranded'
# phone and the 'HandsetBranded' accessory) classifies correctly. An EMPTY config reproduces these two
# sets exactly ⇒ Boost stays byte-identical. See `_sales_classifier`.
DEVICE_DEPTS = {"Android - XP", "IPHONE - XP", "TABLET - XP"}
ACCESSORY_DEPT = "Ondigo"
# ONE HOME, DEREFERENCED (owner directive 2026-09-20). This vocabulary decides which asset-ledger
# rows are a FEE rather than a handset, and it is read by three places that must agree to the cent:
# this `vip_fees` booking, `device_cogs._vip_sold_cost` (the COGS side) and
# `balance_sheet.asset_ledger_unsold_cells` (the asset side). A literal copy here was the second one;
# it is now a dereference, and `harness_device_inventory_cogs.py` §G9 fails the build if a third
# appears anywhere in the account package.
VIP_FEE_CATS = set(_device_cogs.FEE_CATEGORIES)
# Accounting rule (user-set 2026-06-20): accessory COGS is a flat 20% of gross accessory
# sales, NOT the per-line recorded cost (B2B accessory lines often carry no cost → GP looked
# inflated). Commission payout still treats accessories as 100% of gross sales separately.
# NOTE: 0.20 is now only the DEFAULT / fallback — the live rate is resolved PER-ORG from
# commcalc.account_config (mig 611) via `_account_config`, so a tenant can carry its own accessory
# margin. An empty/absent config yields 0.20 for every org ⇒ Boost byte-identical. See build_inputs.
ACCESSORY_COGS_PCT = 0.20

# ── chart-of-accounts line specs ───────────────────────────────────────────────────────────
# section ∈ revenue|cogs|opex|other (P&L) and asset|liability|equity (Balance Sheet)
# kind: "auto" (derived here), "auto*" (derived once a dependency ships; degrades to 0),
#       "manual" (entered via journal_entries), "computed" (derived from other lines)
PL_SPEC = [
    ("carrier_comm",  "Carrier commissions & incentives",            "revenue", "auto",  "company"),
    # GRAIN, read this before believing the word "company" below (mig 1033, owner 2026-10-01).
    # These two lines are NOT company-wide by nature: BOTH residual feeds name the door on every row
    # (`raw_mi.salesforce_id`; `raw_ma_daily_tx.account_id`), and since mig 1033 / mig 314 each books
    # to the STORE that door resolves to, per org (`pl_mi_store_attribution` / `pl_ma_store_attribution`).
    # Only a row whose door the org's mapping cannot place books company-wide.
    # The 5th element still SAYS "company" for one reason: it is documentation — `engine._assemble` is
    # its only reader and discards it (`_grain`) — while `harness_royalty_pl.py` §D freezes this chart
    # against a pre-change ORACLE ("no existing line moved or changed"). Editing a string no code reads,
    # at the cost of weakening that lock, is a bad trade; the truth lives here, in
    # `residual_subs.mi_pnl_bookings`, and in index §7b. If that oracle is ever refreshed, set both to
    # "store" in the same change.
    ("mi_income",     "MI residual income",                          "revenue", "auto",  "company"),
    ("atu_income",    "ATU income",                                  "revenue", "auto",  "company"),
    # Owner spec 2026-09-01 (Phase B, mig 309): "Merchant discount for each line item goes into the
    # P&L as merchant discount, residual under residual." The MA TX airtime margin
    # (raw_ma_daily_tx.merchant_discount) gets its OWN revenue line instead of being folded into
    # ATU income — same section and sign the sum carried there (positive = dealer income in this
    # export). Per-org opt-OUT: commission_org_config.pl_merchant_discount_own_line=false keeps the
    # legacy fold byte-identically. `auto` (not auto_opt) deliberately: the owner asked for this
    # line to exist on the statement; MA residual stays on `mi_income`, whose label already says
    # residual (see the MA TX block in build_inputs).
    ("ma_merchant_discount", "Merchant discount",                    "revenue", "auto",  "company"),
    # Owner ruling 2026-08-10. These three carried no head of their own, so they were swept into
    # "MI residual income" along with the device rebate — see the MA block below for the numbers.
    ("ma_device_margin", "Device margin (Distributor/MA)",           "revenue", "auto",  "company"),
    ("fee_income",    "Fee income (Distributor/MA)",                 "revenue", "auto",  "company"),
    ("financing_income", "Consumer financing income",                "revenue", "auto",  "company"),
    # Owner spec 2026-09-02 (mig 314): "mdf should capture the market spiff of $1000/$500 per store
    # if it is part of any of the commission report on the total side." Books the raw_ma_daily_tx
    # rows whose product_name matches the org's configured pl_mdf_product_tokens (RULE TWO — the
    # tokens are per-org config; luxelink seeds ['premium store spiff'], the $1,000-per-store rows;
    # empty default books nothing). `auto_opt` ⇒ the line materialises only where it carries value,
    # so every org without MDF tokens is byte-identical. Store grain via the mig-314 account→store
    # index (ma_store_pnl). Classification is pure: ma_store_pnl.ma_tx_bookings.
    ("mdf_income",    "MDF (market spiffs)",                         "revenue", "auto_opt", "store"),
    # Owner report 2026-09-02 (mig 934): "rebate is coming in negative, it should be a positive
    # number as it is coming in." Per-org PRESENTATION of the device-purchase rebate
    # (commission_org_config.pl_rebate_presentation, resolved by ma_store_pnl.load_config /
    # rebate_route): the house default 'contra_cogs' keeps ruling K1 byte-identically (rebates net
    # against Device cost on `device_rebate`, below); 'income' books the SAME dollars POSITIVE on
    # this line instead. Gross profit and net income are identical either way — revenue and COGS
    # move together — only the section subtotals read differently. `auto_opt` ⇒ the line exists
    # only for orgs that opted in AND have rebate dollars; everyone else is byte-identical.
    ("rebate_income", "Rebates (device purchase)",                   "revenue", "auto_opt", "store"),
    ("accessory_rev", "Accessory sales revenue",                     "revenue", "auto",  "store"),
    ("device_rev",    "Device sales revenue",                        "revenue", "auto",  "store"),
    ("vip_reimb",     "Device-financing reimbursements (Distributor)", "revenue", "auto",  "store"),
    ("service_income","Service fee income (bill-pay & other fees)",  "revenue", "auto",  "store"),
    # P3 (owner directive 2026-08-20). The Boost ePay "service charge" the store collects is fee INCOME
    # and gets its OWN P&L line — NOT folded into the generic `service_income` bucket. The dollars are the
    # SAME figure the ePay fee-recon's "system" side reports (raw_sales lines matching
    # epay_fee_recon.is_fee_desc), so the books and that recon can never drift. `auto_opt` ⇒ the line
    # materializes only when it carries value, so a tenant with no ePay fees stays byte-identical.
    ("epay_fee_income","ePay service charge (fee income)",           "revenue", "auto_opt", "store"),
    # Owner directive 2026-09-02 (mig 939): "a separate box should assigned to the p&l to account
    # for the cash / credit epay assignment… billpay is deducted from it as it is not income and
    # is offset by either the cash deposited… or by the commission received." The bill-pay
    # PASS-THROUGH pair: collected (+) and its offset (−, labelled per the org's settlement
    # convention — 'remit_separate' vs 'net_from_commission', per-org config, NEVER a carrier
    # name in code). The pair nets to ZERO by construction (account/billpay_pl.py, proof
    # harness_billpay_pl.py), so gross profit and net income never move; the fee the store
    # CHARGES stays separate income on service_income/epay_fee_income above. `auto_opt` +
    # presentation 'off' default ⇒ byte-identical for every org until it opts in.
    ("billpay_collected", "Bill payments collected (pass-through)",  "revenue", "auto_opt", "store"),
    ("billpay_offset",  "Bill payments offset (pass-through)",       "revenue", "auto_opt", "store"),
    # Owner 2026-09-25 (mig 1022, index §37.3): "all sales will be captured via the royalty report". Generic
    # revenue heads a franchise royalty report's product / service lines book to through the per-org line map
    # (commcalc.royalty_line_def.pl_line_key — the mig-1009 shape), and that ANY tenant's unclaimed POS sale line
    # may be routed to through commcalc.pl_sales_line_map (account/sales_line_map.py). `auto_opt` + no map rows ⇒
    # no dollars ⇒ the lines never materialise, so every existing statement is byte-identical. The drill-down
    # detail carries the report's own line label; the head labels are per-org config (pl_line_labels, mig 314).
    ("service_sales",   "Service sales",                              "revenue", "auto_opt", "store"),
    ("shipping_sales",  "Shipping & postage sales",                   "revenue", "auto_opt", "store"),
    ("merchandise_sales", "Merchandise sales",                        "revenue", "auto_opt", "store"),
    ("commission_income", "Commission income (third-party services)", "revenue", "auto_opt", "store"),
    ("vip_device_pay","Distributor device payments (PayGo, paid)",   "cogs",    "auto",  "store"),
    ("accessory_cost","Accessory cost",                              "cogs",    "auto",  "store"),
    ("device_cost",   "Device cost",                                 "cogs",    "auto",  "store"),
    # CONTRA-COGS. OWNER RULING K1 (2026-08-10, formula book §K1) — this REVERSES `fae81a3`, which had
    # moved the MA device rebate into `vip_reimb` reimbursement income. The written ruling of record
    # stands: a device purchase rebate is an equipment subsidy on a purchased IMEI, so the purchase and
    # its rebate are two halves of ONE transaction and the rebate nets against Device cost. Carries a
    # NEGATIVE amount so it reduces the COGS subtotal while staying a visible line of its own instead
    # of vanishing inside device_cost.
    #   NET INCOME IS UNCHANGED by this ruling. What it decides is device GROSS MARGIN, which now reads
    #   as the tight margin it really is (luxelink July 2026, measured):
    #     device revenue 23,289.18 − COGS 142,033.93 + rebate contra 126,636.77 = net device COGS
    #     (15,397.16); + MA device margin 3,210.00 ⇒ device contribution +11,102.02.
    #   ⚠️ `vip_reimb` LOSES $126,636.77 and COGS falls by the same amount, so every surface quoting
    #   "reimbursement income" or gross margin MOVES. That is the ruling, not a regression.
    ("device_rebate", "Device purchase rebates (contra-COGS)",       "cogs",    "auto",  "company"),
    ("vip_fees",      "Distributor fees paid (shipping / SIM kit / processing)", "cogs", "auto", "store"),
    ("rep_comm",      "Rep commissions paid",                        "opex",    "auto",  "store"),
    ("wages",         "Wages / hourly payroll",                      "opex",    "auto",  "store"),
    # ── THE WAGES BOX (owner directive 2026-09-09) ───────────────────────────────────────────────
    # "All employees who are salaried and not attached to stores like the DM and market manager
    # shoudl have thier won seaprat line and thier salary will be divided amongs he store they
    # handle … simialry thier commission will also be a seaprate line item so at the end of the year
    # we know who got paid how much with clear distinction, all these will be a seaprate box in the
    # p&l under wages."
    #
    # TWO lines, sited immediately after `wages` so the three read as one box, and BOTH at STORE
    # grain — the owner's first sentence ("payroll needs to be attributed to each store rather than
    # the company") forbids a company-wide overhead bucket, and the company figure is the sum of
    # these store cells and nothing else. The amounts come from
    # `storeops/overhead_allocation.py`; NEITHER line derives a dollar of pay of its own (the salary
    # conversion stays `monthly_salary_equivalent`, the commission stays whatever
    # commcalc.management_incentive_payout already decided).
    #
    # `auto_opt` ⇒ the line materialises ONLY when it carries value (engine._assemble), and the
    # allocation's house default is mode='off', so every org — including the house org — is
    # BYTE-IDENTICAL until an owner turns it on. Labels are per-org config (RULE TWO); these are the
    # house defaults and are overridden onto `L[key]['label']` in build_inputs.
    ("overhead_wages", "Overhead salaries (allocated to stores)",     "opex",    "auto_opt", "store"),
    ("overhead_comm", "Overhead commission (allocated to stores)",    "opex",    "auto_opt", "store"),
    ("payroll_expenses", "Payroll Expenses",                         "opex",    "auto_opt", "store"),
    ("chargebacks",   "Chargebacks / clawbacks",                     "opex",    "auto",  "store"),
    ("store_opex",    "Store operating expenses (rent / utilities / supplies)", "opex", "auto", "store"),
    # Owner 2026-09-25 (mig 1022, index §37.3): the fees a franchise royalty report assesses on the sales subject to
    # royalty — booked from the REPORT's own fee lines (never recomputed; a cent the configured rounding rule
    # disagrees with is flagged on the report, not "corrected" here). `auto_opt` ⇒ absent for every other tenant.
    ("royalty_fee",   "Franchise royalty fee",                       "opex",    "auto_opt", "store"),
    ("marketing_fee", "Marketing fund fee",                          "opex",    "auto_opt", "store"),
    ("ad_fund_fee",   "National advertising fund fee",               "opex",    "auto_opt", "store"),
]
BS_SPEC = [
    ("cash",            "Cash / bank",                               "asset",     "manual",  None),
    ("inventory",       "Inventory — on-hand device value",          "asset",     "auto",    "store"),
    ("inter_store_recv","Inter-store receivable (lent to stores)",   "asset",     "auto*",   "store"),
    ("fixtures",        "Fixtures / equipment",                      "asset",     "manual",  None),
    ("owed_vip",        "Owed to Distributor (device financing)",    "liability", "auto",    "store"),
    ("vip_ap",          "Accounts payable — Distributor invoices unpaid", "liability", "auto",  "store"),
    # Owner ruling 2026-08-10: wallet funding is a SETTLEMENT CLEARING account — a pass-through that
    # nets against what the distributor owes. An ASSET (cash the dealer has parked with the processor
    # and has not yet consumed), sitting next to owed_vip / vip_ap so the distributor position reads
    # in one place. It is emphatically NOT income; carrying it as negative revenue understated
    # luxelink's July P&L by $26,355.61 (see the MA block in build_inputs).
    ("distributor_clearing", "Distributor settlement clearing (wallet funding)", "asset", "auto", "company"),
    ("inter_store_pay", "Inter-store payable (borrowed)",            "liability", "auto*",   "store"),
    ("chargeback_res",  "Chargeback reserve",                        "liability", "auto",    "store"),
    ("owner_capital",   "Owner capital / contributions",             "equity",    "manual",  None),
    ("retained",        "Retained earnings (accumulated net income)","equity",    "computed",None),
]
# ── THE MONTH-OF-LIFE TWIN OF THE COMMISSION LINE (owner ask 2026-10-16, §COMMCALC-15) ───────────
# *"if it sia part of teh p&l already then solit that category into two parts one whatever they ave
# righ tonw and the m2-m12 as a seaprate line"*. The commission line carries BOTH money earned on
# this month's own activations and the trailing legs of cohorts sold months ago, which is one line
# answering two questions — a store shrinking NOW and a store echoing a lost cohort read identically
# while they share it.
#
# INSERTED, NOT TYPED. The key, the trailing bucket and the suffix come from `ma_store_pnl` (which
# owns the split) and the base label and section come from the SOURCE LINE'S OWN SPEC ROW, so the two
# halves can never drift into reading like unrelated accounts, and a future ruling that renames or
# re-sections the commission line carries its twin with it.
#
# `auto_opt` is load-bearing: `engine._assemble` materialises an auto_opt line ONLY when it carries a
# value or drill-down detail, so every statement that does not ask for the split — which today is
# every live P&L, because `ma_store_pnl.split_leg_bookings` must be CALLED — is byte-identical, line
# for line, to before this shipped. When it is asked for, the dollars move from one revenue line to
# another revenue line in the same section, so no subtotal moves by one cent.
def _insert_leg_split_line(spec):
    from app.modules.account import ma_store_pnl as _msp_spec
    src = _msp_spec.carrier_comm_source_line()
    if any(row[0] == _msp_spec.CARRIER_COMM_TRAILING_LINE for row in spec):
        return spec
    for i, row in enumerate(spec):
        if row[0] != src:
            continue
        key, label, section, _kind, grain = row
        spec.insert(i + 1, (_msp_spec.CARRIER_COMM_TRAILING_LINE,
                            "%s — %s" % (label, _msp_spec.CARRIER_COMM_TRAILING_SUFFIX),
                            section, "auto_opt", grain))
        break
    return spec


_insert_leg_split_line(PL_SPEC)


# ── WHICH FEED, AND WHICH EVENT ON IT, DOES EACH GROSS-PROFIT LINE REST ON? (owner 2026-11-30) ───
# ONE home for the fact the device-pair defect turned on (index §77, the full measurement is in
# `feed_day_coverage.period_depth`'s own note): a P&L line's amount is recognised on a particular
# feed's particular DATE COLUMN, and when that column has not reached the period's horizon the
# amount is incomplete. November 2026 priced the same handsets off two feeds nine days apart —
# `vip_reimb` from the carrier statement (deep to 11-27) against `device_cost` from the distributor's
# `date_sold` stamp (11-18) — and nothing on the statement said so.
#
# TABLE NAMES ARE DEREFERENCED, NEVER SPELLED. Every table below is a `data_lineage_registry`
# constant, because "which relation is this feed" is already that registry's one fact and a literal
# here would be the copy it exists to prevent (§19.18). What this map adds that the registry cannot
# is the EVENT: `DATA_DATE_COLUMN_BY_TABLE` holds ONE column per table — the day a row is ABOUT —
# and a single feed can be asked two different questions by two different lines. The distributor
# ledger is exactly that case: `acquired_date` is when the unit was billed to us (what the registry
# declares, and what `vip_fees` books on) while `date_sold` is when it became COGS, and on
# 2026-11-30 those two columns stood 6 days apart. So the pair, not the table, is the fact.
#
# CONFIG, NEVER CODE. Two lines rest on a feed the ORG's own declaration chooses, so this is resolved
# from the already-resolved bases rather than keyed to a tenant: `device_cost` follows
# `account_config.device_cost_basis` (mig 1041, §42.7) and `vip_reimb` follows
# `commission_org_config.pl_device_reimb_source` (mig 1062, §58.4). No carrier, tenant or account
# name appears here, and an undeclared org resolves to the legacy POS/claim feeds it already books on.
#
# SCOPE, STATED SO IT IS NOT MISTAKEN FOR AN OMISSION: the GROSS-PROFIT block only — revenue and
# COGS, where two feeds price one transaction. The lines below gross profit already have their own
# coverage mechanisms and re-answering them here would be the sibling defect the index rules forbid:
# labour is `labour_coverage` (three states, never a silent $0.00), the entered sheet is
# `expenses_effective.carried_from`, and both already say when a month is speaking for another.
#
# OMISSION DOES NOT COMPILE. Every `auto`/`auto_opt` revenue or COGS line of `PL_SPEC` must appear in
# `pl_line_feeds()` or in `PL_LINE_FEED_UNDATED` with its reason, and
# `harness_feed_period_coverage.py` §B fails the build on a line that is in neither — so a NEW
# gross-profit line cannot ship without someone saying what it is recognised on.
PL_LINE_FEED_UNDATED = {
    # The MI/ATU residual report is ONE SNAPSHOT PER MONTH, replaced not appended — the registry
    # declares no data-date column for it (`DATA_DATE_COLUMN_BY_TABLE[MI_RESIDUAL] is None`), so no
    # row names a day and a depth inside the period is not a measurable thing.
    "mi_income": "period-keyed residual snapshot (one per month, replaced whole) — no row names a day",
    "atu_income": "period-keyed residual snapshot (one per month, replaced whole) — no row names a day",
    # The weekly distributor lending batches carry the period an operator approved them under, not a
    # day. (This line also LEAVES COGS entirely under the accrual basis — §42.7.)
    "vip_device_pay": "period-keyed approved payment batches — no per-day column on the feed",
    # The bill-pay pair nets to ZERO by construction (account/billpay_pl, proof harness_billpay_pl),
    # so however deep its feed has landed it cannot move gross profit or net income by one cent.
    # Excused because the question does not arise, not because the answer is unknown.
    "billpay_collected": "pass-through pair that nets to zero by construction — depth cannot move GP",
    "billpay_offset": "pass-through pair that nets to zero by construction — depth cannot move GP",
}


def pl_line_feeds(device_cost_basis=None, device_reimb_source=None):
    """PURE: {line_key: ((table, date_column), ...)} — the day-dated feed events each gross-profit
    line's amount is recognised on, for an org with these resolved bases.

    A line may rest on more than one dated feed, in which case it is only as complete as its
    SHALLOWEST source, and `feed_line_depths` takes the minimum. Table names dereference
    `data_lineage_registry`; `None`/unknown bases resolve to the legacy feeds the org already books on.
    """
    from app.modules.commcalc import data_lineage_registry as _dlr
    pos = ((_dlr.LIVE_SALES_FEED, "trans_date"),)
    comp = ((_dlr.COMP_REPORT, "begin_date"),)
    ma_comm = ((_dlr.MA_COMMISSION, "tx_date"),)
    ma_tx = ((_dlr.MA_DAILY_TX, "tx_date"),)
    feeds = {
        # ── POS-derived, from the sales UNION. The monthly archive (`MONTHLY_SALES`) is declared
        # PERIOD-GRAIN by the registry itself (`PERIOD_GRAIN_REASONS`), so the live feed is what can
        # carry a depth; a fully-promoted month has identical days on both sides anyway.
        "accessory_rev": pos, "device_rev": pos, "service_income": pos, "epay_fee_income": pos,
        "accessory_cost": pos,
        "service_sales": pos, "shipping_sales": pos, "merchandise_sales": pos,
        "commission_income": pos,
        # ── the carrier's own compensation statement, on the window IT declares
        "carrier_comm": comp,
        # ── the master-agent money feeds
        "ma_merchant_discount": ma_tx, "mdf_income": ma_tx,
        "ma_device_margin": ma_comm, "fee_income": ma_comm, "financing_income": ma_comm,
        "rebate_income": ma_comm, "device_rebate": ma_comm,
        # ── the distributor ledger's FEE categories, booked in the month the fee was assessed
        "vip_fees": ((_dlr.ASSET_LEDGER, "acquired_date"),),
    }
    # The month-of-life twin of the commission line is recognised on the SAME feed as the line it was
    # split out of — asked of the module that owns the split, never re-keyed here, so a future ruling
    # that re-sources the commission line carries its twin with it.
    try:
        # The SAME alias this module already binds `ma_store_pnl` under elsewhere. A second alias for
        # one home is a second binding of one fact, which the module graph refuses (and rightly).
        from app.modules.account import ma_store_pnl as _msp
        _src = _msp.carrier_comm_source_line()
        if _src in feeds:
            feeds[_msp.CARRIER_COMM_TRAILING_LINE] = feeds[_src]
    except Exception:
        pass
    # ── THE TWO CONFIG-RESOLVED LINES ───────────────────────────────────────────────────────────
    # Device cost: the accrual basis recognises the distributor's charge at `date_sold` (§42.7); every
    # other resolution books it off the POS at the sale.
    feeds["device_cost"] = (((_dlr.ASSET_LEDGER, "date_sold"),)
                            if str(device_cost_basis or "") == "asset_ledger" else pos)
    # Device-financing reimbursement: `carrier_paid` books what the CARRIER paid, off the statement;
    # `distributor_claim` (the house default) books the distributor's claim at its own receipt date.
    feeds["vip_reimb"] = (comp if str(device_reimb_source or "") == "carrier_paid"
                          else ((_dlr.ASSET_LEDGER, "reimbursement_date"),))
    return feeds


def gross_profit_auto_lines(spec=None):
    """PURE: every `auto`/`auto_opt` revenue or COGS line key of the chart — the lines a feed depth is
    owed for. Derived from the spec, never hand-listed, so a new line joins the set by existing."""
    return tuple(key for key, _lbl, section, kind, _grain in (spec or PL_SPEC)
                 if section in ("revenue", "cogs") and str(kind).startswith("auto"))


def undeclared_feed_lines(spec=None, device_cost_basis=None, device_reimb_source=None):
    """PURE: the gross-profit lines that declare NEITHER a dated feed NOR a reason they have none.
    Empty is the only passing answer; `harness_feed_period_coverage.py` §B is the lock."""
    feeds = pl_line_feeds(device_cost_basis, device_reimb_source)
    return tuple(k for k in gross_profit_auto_lines(spec)
                 if k not in feeds and k not in PL_LINE_FEED_UNDATED)


def feed_line_depths(client, org_id, period, device_cost_basis=None, device_reimb_source=None):
    """I/O: {line_key: depth entry} for `feed_day_coverage.period_depth`, read ONE aggregate per
    distinct (table, column) rather than one per line — the newest day each feed holds INSIDE the
    period, org-scoped on every read.

    A read that FAILS answers `measured: False` for the lines resting on it, which `period_depth`
    renders as "nothing is claimed" and never as "complete" or "short". The month's own first and
    last calendar day come from `feed_period.month_days`, so the filter does not depend on how a
    feed happens to spell the period.
    """
    from app.modules.commcalc import feed_period as _fp
    from app.modules.commcalc import feed_day_coverage as _fdc
    days = _fp.month_days(period)
    feeds = pl_line_feeds(device_cost_basis, device_reimb_source)
    out = {}
    for key, reason in PL_LINE_FEED_UNDATED.items():
        out[key] = {"declared": False, "measured": False, "through": None, "source": reason}
    if not days:
        for key, pairs in feeds.items():
            out[key] = {"declared": True, "measured": False, "through": None,
                        "source": ".".join(pairs[0]) if pairs else ""}
        return out
    start, end = days[0], days[-1]

    cache = {}

    def _newest(table, column):
        """The newest `column` value in [start, end] for this org, or ('unread', None) on failure."""
        if (table, column) in cache:
            # cached per statement: several lines share one feed, so one aggregate serves them all
            return cache[(table, column)]
        try:
            rows = (client.schema("commcalc").table(table).select(column)
                    .eq("org_id", org_id).gte(column, start).lte(column, end)
                    .order(column, desc=True).limit(1).execute().data) or []
            val = _fdc._day(rows[0].get(column)) if rows else None
            ans = (True, val)
        except Exception as e:
            _warn("feed depth unreadable for %s.%s — nothing is claimed for its lines"
                  % (table, column), e)
            ans = (False, None)
        cache[(table, column)] = ans
        return ans

    for key, pairs in feeds.items():
        measured, through, sources = True, None, []
        for table, column in pairs:
            ok, val = _newest(table, column)
            sources.append("%s.%s" % (table, column))
            if not ok:
                measured = False
                continue
            # A line is only as complete as its SHALLOWEST dated source.
            if val is None:
                through = None
                break
            through = val if through is None else min(through, val)
        out[key] = {"declared": True, "measured": measured, "through": through,
                    "source": " + ".join(sources)}
    return out


# ── THE PER-ORG P&L LINES — one home, dereferenced, never copied (owner ask 2026-11-13) ─────────
# `PL_SPEC` above is the chart every tenant shares. Some lines, though, EXIST PER ORG because the
# org declared them: the owner's 2026-11-13 ask — *"if we add another level the expense report should
# automatically add they level"* — means a wages line per level `storeops.org_levels` holds, named in
# that tenant's own words. A static list cannot carry a line a tenant invents after the deploy.
#
# So `build_inputs` DECLARES those rows on the inputs dict under `DYNAMIC_PL_SPEC`, as 6-tuples
# (key, label, section, kind, grain, after), and every assembler builds its P&L from
# `pl_spec_for(inputs)` instead of reading `PL_SPEC` directly. ONE home, dereferenced by both
# callers (`engine.compute`, `statement_engine._assemble_scope`); the lock in
# harness_overhead_level_lines.py fails the build if a P&L assembly goes back to reading `PL_SPEC`.
#
# `inputs` already carries non-cell side entries (`_unbooked_sales`, `_royalty_coverage`) and every
# reader guards with `isinstance(ln, dict)`, so a LIST side entry is the established shape here.
# No org declaring any ⇒ `pl_spec_for` returns `PL_SPEC` itself and every statement is
# byte-identical, line for line.
DYNAMIC_PL_SPEC = "_dynamic_pl_spec"


def pl_spec_for(inputs=None):
    """THE chart a P&L is assembled from: the shared `PL_SPEC` plus whatever lines THIS org
    declared, each inserted immediately after its `after` anchor (appended when the anchor is
    absent). Deterministic, de-duplicated, and never mutates `PL_SPEC`."""
    extra = (inputs or {}).get(DYNAMIC_PL_SPEC) if isinstance(inputs, dict) else None
    if not extra:
        return PL_SPEC
    spec = list(PL_SPEC)
    have = {row[0] for row in spec}
    for row in extra:
        try:
            key, label, section, kind, grain, after = row
        except (TypeError, ValueError):
            continue
        if not key or key in have:
            continue
        have.add(key)
        at = next((i for i, r in enumerate(spec) if r[0] == after), None)
        cell = (key, label, section, kind, grain)
        if at is None:
            spec.append(cell)
        else:
            # After the anchor AND after any sibling already inserted behind it, so declared order
            # (rank order, for the level lines) is preserved rather than reversed.
            j = at + 1
            while j < len(spec) and spec[j][0] in have and spec[j][0] not in {r[0] for r in PL_SPEC}:
                j += 1
            spec.insert(j, cell)
    return spec


def stores_in_inputs(inputs):
    """Every store code/address any LINE CELL of `inputs` mentions — the one home for that walk.

    `inputs` is not only line cells: it carries SIDE ENTRIES beside them (`_royalty_coverage`,
    `_unbooked_sales`, and `DYNAMIC_PL_SPEC`, which is a LIST of declared chart rows). Both
    assemblers used to walk the dict themselves and only ONE of them knew that — `engine`'s copy did
    `ln["by_store"]` unguarded, which raises TypeError on a list side entry and would have taken the
    whole persisted compute down for the first tenant to declare an org level. One home, so a side
    entry added later cannot teach only half the readers."""
    out = set()
    for ln in (inputs or {}).values():
        if isinstance(ln, dict):
            out.update((ln.get("by_store") or {}).keys())
    return out


def pl_label_for(inputs=None):
    """`PL_LABEL` extended with the per-org lines' labels. Same posture: no declarations ⇒ the
    shared map itself."""
    spec = pl_spec_for(inputs)
    if spec is PL_SPEC:
        return PL_LABEL
    return {k: lbl for k, lbl, *_ in spec}


PL_LABEL = {k: lbl for k, lbl, *_ in PL_SPEC}
BS_LABEL = {k: lbl for k, lbl, *_ in BS_SPEC}
# {line_key: section} — what a booking's SIGN on the line is decided from (ledger_pnl.line_sign, mig 1013)
PL_SECTION = {k: sec for k, _lbl, sec, *_ in PL_SPEC}


def _norm_store(s):
    return (str(s or "").strip()) or None


def _in_period(date_str, pm, py):
    """date_str like 'YYYY-MM-DD...' (or 'MM/DD/YYYY' / 'MM/DD/YY') falls in period (pm,py)?"""
    s = str(date_str or "").strip()
    if not s:
        return False
    try:
        if "-" in s[:10] and s[:4].isdigit():
            y, m = int(s[:4]), int(s[5:7])
        elif "/" in s:
            a, b, c = (s[:10].split("/") + ["", "", ""])[:3]
            cc = "".join(ch for ch in c if ch.isdigit())
            if not a.isdigit() or not cc:
                return False
            m, y = int(a), int(cc)
            if y < 100:            # 2-digit year ('26' → 2026); previously dropped (never matched a 4-digit py)
                y += 2000
        else:
            return False
        return m == pm and y == py
    except Exception:
        return False


def _fetch_all(client, table, select, eqs=None, page=1000, cap=200000, ilike=None):
    """Paginated select of an entire (org-scoped) table — supabase caps a query at 1000 rows.
    A list/tuple/set filter value becomes an IN (...) clause (used for multi-spelling period).
    `ilike` is an optional (column, pattern) pair for a case-insensitive LIKE — used to match the
    MA feed's residual product_name label FAMILY rather than one literal (see residual_subs)."""
    out, start = [], 0
    while start < cap:
        q = client.schema("commcalc").table(table).select(select)
        for k, v in (eqs or {}).items():
            q = q.in_(k, list(v)) if isinstance(v, (list, tuple, set)) else q.eq(k, v)
        if ilike:
            q = q.ilike(ilike[0], ilike[1])
        rows = (q.range(start, start + page - 1).execute().data) or []
        out.extend(rows)
        if len(rows) < page:
            break
        start += page
    return out


def _sales_union_rows(client, org_id, period_keys):
    """The P&L's sales source: raw_sales UNION daily_sales_feed for the period, deduped by trans_id
    (raw_sales wins). This is what makes a tenant's GP correct WHETHER OR NOT the daily feed has been
    promoted into raw_sales yet (luxelink, 2026-07): the commission engine already reads the feed for
    the open month, so without this the books and the payout disagreed on what "sales" means.

    Boost-neutral proof: for a CLOSED / fully-promoted month every feed trans_id already exists in
    raw_sales, so the dedup drops every feed row → the merged set == raw_sales, byte-identical to the
    prior raw_sales-only read. A trans_id present in BOTH tables is therefore counted exactly once
    (raw_sales' copy). Only feed rows carrying a trans_id NOT in raw_sales (the not-yet-promoted days)
    are added, and a row with no trans_id can't be verified non-overlapping so it is only trusted from
    raw_sales — never pulled off the feed on top of a populated raw_sales. When raw_sales is EMPTY for
    the period (promote never ran) the whole feed is used. NEVER raises: a feed read failure degrades
    to raw_sales alone. Mirrors commcalc's `_read_sales`/`_sales_rows_union` union intent."""
    # `category` + `product_desc` are carried so the P&L device/accessory classifier can use the
    # CATEGORY discriminator (the luxelink case) — both columns exist on raw_sales AND daily_sales_feed
    # (only `sku` is feed-absent; see commcalc._q). A missing column on the feed degrades to raw-only.
    cols = "trans_id,department,category,product_desc,ext_price,gp,voided,store"
    raw = _fetch_all(client, "raw_sales", cols, {"org_id": org_id, "period": period_keys})
    try:
        feed = _fetch_all(client, "daily_sales_feed", cols, {"org_id": org_id, "period": period_keys})
    except Exception:
        feed = []
    if not raw:
        return feed
    if not feed:
        return raw
    seen = {str(r.get("trans_id") or "").strip() for r in raw if str(r.get("trans_id") or "").strip()}
    merged = list(raw)
    for r in feed:
        tid = str(r.get("trans_id") or "").strip()
        if tid and tid not in seen:          # feed-only trans (unpromoted) — add once; never double-count
            merged.append(r)
    return merged


# ── CANONICAL COMPANY/ENTITY ENUMERATION (owner directive 2026-09-04: "fix this as a system,
# not a band aid" — LuxeLink's Nova Wave / Luxlink companies surfaced in the cellfonz Cash Flow
# scope dropdown). A tenant's entity list may contain ITS OWN companies and nothing else, ever.
# `org_companies` is the ONE read of `commcalc.companies` for the whole finance module (CI-pinned:
# harness_org_scope_guard.py entity-enumeration section fails the build on any other select against
# the table), and `own_entities`/`filter_org_scopes` are its PURE fail-closed cores
# (harness_finance_entity_enumeration.py). House-org semantics: house-default inheritance applies to
# CONFIG only — tenant ENTITIES are never inherited, so the house org gets ONLY its own companies
# through the exact same predicate as every other org. ─────────────────────────────────────────────
def own_entities(rows, org_id):
    """PURE fail-closed core of org_companies: keep ONLY rows whose org_id == org_id.

    • blank/None org_id → ValueError (a scope-less enumeration must never silently return rows);
    • a row with a missing or foreign org_id is DROPPED (defense-in-depth over the query's own
      .eq('org_id', …) — a poisoned client, view, or cache can still never hand a tenant another
      tenant's entities);
    • no house fallback of any kind: entities are per-org data, not config."""
    if not org_id:
        raise ValueError("org_id required for entity enumeration (fail closed)")
    want = str(org_id)
    return [r for r in (rows or [])
            if isinstance(r, dict) and str(r.get("org_id") or "") == want]


def org_companies(client, org_id, cols="id,name"):
    """THE canonical org-scoped enumeration of a tenant's companies (legal entities), ordered by
    name for stable dropdowns. Always selects org_id alongside `cols` so the pure `own_entities`
    double-filter can verify every returned row. Raises on a blank org_id (fail closed)."""
    if not org_id:
        raise ValueError("org_id required for entity enumeration (fail closed)")
    want = {c.strip() for c in str(cols).split(",") if c.strip()}
    sel = "*" if "*" in want else ",".join(sorted(want | {"org_id"}))
    rows = (client.schema("commcalc").table("companies").select(sel)
            .eq("org_id", org_id).order("name").execute().data) or []
    return own_entities(rows, org_id)


def filter_org_scopes(scopes, own_company_ids, key="scope_key"):
    """PURE: drop any `company:<id>` scope whose id is NOT in the org's own canonical company
    inventory (`own_company_ids` — ids from org_companies). Non-company scopes (consolidated,
    store:, market:) pass through untouched. This makes every scope DROPDOWN fail closed even
    against a stale or poisoned snapshot: a foreign entity's scope row can exist in storage and
    still never render in another tenant's picker. A malformed 'company:' scope (empty id) is
    dropped too — it can never be a real entity of this org."""
    own = {str(i) for i in (own_company_ids or set())}
    out = []
    for s in (scopes or []):
        sk = str((s.get(key) if isinstance(s, dict) else s) or "")
        if sk.startswith("company:"):
            if sk[len("company:"):] not in own or not sk[len("company:"):]:
                continue
        out.append(s)
    return out


# ── THE ONE HOME for a scope's DISPLAY NAME (owner report 2026-10-03) ────────────────────────────
# Owner (verbatim): "the app shows the company id not the name of the company in the settings to
# choose the company to work in."
#
# THE CLASS (not the instance). A scope's display name was a COPY: `commcalc.account_statements`
# .scope_label is written once at COMPUTE time and every finance surface rendered
# `scope_label || scope_key`. `scope_key` for a company scope is the literal string
# `company:<uuid>`, so the moment the copy was missing or stale — a company renamed after the
# snapshot, a snapshot computed before the company was named, a hand-written row — the user was
# shown a raw uuid. The fix is not "repair the P&L page": a display name for an entity is a
# DEREFERENCE of the canonical company inventory (§13b `org_companies`), with the stored copy only
# as a fallback, and the raw key NEVER rendered to a human. One home, every caller wired, locked by
# `backend/harness_scope_label_lock.py` so a new `scope_label || scope_key` cannot reappear.
#
# RULE TWO: the table below is keyed by scope FAMILY, never by tenant, company or carrier. A family
# whose identifier is opaque (a uuid) may never render that identifier; a family whose identifier is
# itself the human name (a store address, a profit-center code) may.
SCOPE_FAMILIES = {
    # family: (identifier is human-readable, generic fallback word)
    "company": (False, "Unnamed company"),
    "store": (True, "Store"),
    "profit_center": (True, "Profit center"),
}
# Scope keys that are not `family:ident` at all — the whole key IS the family.
SCOPE_SINGLETONS = {
    "consolidated": "Consolidated (all companies)",
    "filtered": "Filtered",
}
SCOPE_UNKNOWN = "Unknown scope"


def companies_by_id(companies):
    """PURE: {company id (str): current name} from a `org_companies` result. A blank name is NOT an
    entry — an entity nobody has named yet must fall through to the stored label / generic word
    rather than render an empty option."""
    out = {}
    for c in (companies or []):
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or "").strip()
        name = str(c.get("name") or "").strip()
        if cid and name:
            out[cid] = name
    return out


def scope_display_label(scope_key, stored_label=None, companies=None):
    """PURE — THE ONE answer to "what do we call this scope on screen?".

    Resolution order, for every surface in finance (dropdowns, page titles, export covers,
    scheduled-report titles, drill-down headers):
      1. the CANONICAL registry for the scope's family — for `company:<id>`, the org's own current
         entity name from `org_companies` (pass its rows as `companies`);
      2. the stored `scope_label` copy, when it is non-blank AND not just the key echoed back;
      3. the key's own identifier, but ONLY for a family whose identifier is human-readable by
         construction (a store address, a profit-center code);
      4. a generic family word ("Unnamed company"), never a raw key or uuid.

    `companies` may be omitted by a pure caller that has no registry at hand; the result then
    degrades to step 2+ and still never returns `company:<uuid>`.
    """
    key = str(scope_key or "").strip()
    label = str(stored_label or "").strip()
    if label == key:          # a snapshot that stored the key as its own label carries no name
        label = ""
    if not key:
        return label or SCOPE_UNKNOWN
    if key in SCOPE_SINGLETONS:
        return label or SCOPE_SINGLETONS[key]
    family, sep, ident = key.partition(":")
    ident = ident.strip()
    if not sep:
        return label or SCOPE_SINGLETONS.get(family) or SCOPE_UNKNOWN
    human_ident, generic = SCOPE_FAMILIES.get(family, (False, SCOPE_UNKNOWN))
    if family == "company" and ident:
        name = companies_by_id(companies).get(ident)
        if name:
            return name
    if label:
        return label
    if human_ident and ident:
        return ident
    return generic


def label_scopes(scopes, companies=None, key="scope_key", stored="scope_label",
                 out="scope_display"):
    """PURE: stamp `out` on every scope dict with `scope_display_label`. The helper every API
    response that ships a scope list calls, so no renderer has to know the rule."""
    for s in (scopes or []):
        if isinstance(s, dict):
            s[out] = scope_display_label(s.get(key), s.get(stored), companies)
    return scopes


def store_company_map(client, org_id):
    """store_address (normalized) -> company_id, plus a default-company id."""
    companies = org_companies(client, org_id)   # the canonical entity enumeration (fail closed)
    default_id = next((c["id"] for c in companies if c["name"] == "Default Company"),
                      (companies[0]["id"] if companies else None))
    mp = {}
    for r in (_fetch_all(client, "store_companies", "store_address,company_id", {"org_id": org_id})):
        sa = _norm_store(r.get("store_address"))
        if sa:
            mp[sa.upper()] = r.get("company_id")
    return mp, default_id, companies


# ── store → company attribution (owner bug 2026-09-02: "when you select the companies the proper
# information is not being displayed") ────────────────────────────────────────────────────────────
def _squash_key(v):
    """UPPER alphanumeric-only spelling key — dereferenced from the one home (store_identity), not
    a fourth copy of the folding rule."""
    return _sid.squash_key(v)


def _lead_num_key(v):
    """Leading street number, digits only — dereferenced from the one home (store_identity), which
    also documents why a leading token is never an identity on its own."""
    return _sid.lead_num_key(v)


def build_company_matcher(assign_rows, default_id):
    """PURE (harness: harness_pl_filter_semantics.py): fn(store_key) -> company_id.

    WHY: `store_companies.store_address` and the P&L's store keys (canonicalized sales spellings)
    drift — live house evidence: the Aug 2026 snapshot store '1115 Liberty Ave Brooklyn, NY 11208'
    ($3,786.27 revenue) is assigned to Supernova Wireless as '1115 Liberty Ave', but the old
    exact-UPPER lookup missed it, so the money silently booked to 'Default Company' and the
    company P&L views mis-stated BOTH companies. Match chain (first hit wins, fail to DEFAULT):
      1. exact (case-insensitive) store_address match — the historical rule, byte-identical
         wherever it used to match;
      2. squashed-spelling match (case/punctuation/whitespace drift);
      3. UNAMBIGUOUS leading street number (digits-only; a number claimed by 2+ assignments —
         or by assignments of 2+ companies — never matches), the same documented precedence
         store_resolver / the GP report's street-number join already use;
      4. the org's default company (a genuinely-unassigned store books there, as before)."""
    exact, squash, nums = {}, {}, {}
    for r in (assign_rows or []):
        sa = _norm_store((r or {}).get("store_address"))
        cid = (r or {}).get("company_id")
        if not sa or not cid:
            continue
        exact[sa.upper()] = cid
        squash.setdefault(_squash_key(sa), cid)
        nk = _lead_num_key(sa)
        if nk:
            nums.setdefault(nk, set()).add(cid)
    num_map = {n: next(iter(c)) for n, c in nums.items() if len(c) == 1}

    def company_of(store):
        s = _norm_store(store)
        if not s:
            return default_id
        cid = exact.get(s.upper())
        if cid:
            return cid
        cid = squash.get(_squash_key(s))
        if cid:
            return cid
        nk = _lead_num_key(s)
        if nk and nk in num_map:
            return num_map[nk]
        return default_id

    return company_of


def company_assignment(client, org_id):
    """The ONE org-scoped store→company attribution: (company_of(store)->company_id, default_id,
    companies). Shared by engine.compute_and_store (which company snapshot a store's money lands in)
    and statement_filter (which stores a company scope covers when composing with the store/market
    filter) so the two can never disagree. Never raises — a read failure degrades to
    'everything → default company', the pre-existing fail-closed posture."""
    _mp, default_id, companies = store_company_map(client, org_id)
    try:
        rows = _fetch_all(client, "store_companies", "store_address,company_id", {"org_id": org_id})
    except Exception:
        rows = []
    return build_company_matcher(rows, default_id), default_id, companies


_SALARY_BASES = ("weekly", "monthly", "annual")   # storeops payroll_salary.SALARY_BASES vocabulary


def monthly_salary_equivalent(pay_basis, pay_amount):
    """PURE: one calendar month of a SALARIED employee's pay, or None for an hourly/unknown basis or
    a non-positive amount. monthly → amount; annual → amount/12; weekly → amount×52/12 (the standard
    monthly equivalent of the storeops payroll_salary conversion table). Cents rounding."""
    b = str(pay_basis or "").strip().lower()
    amt = safe_float(pay_amount)
    if b not in _SALARY_BASES or amt <= 0:
        return None
    if b == "monthly":
        m = amt
    elif b == "annual":
        m = amt / 12.0
    else:
        m = amt * 52.0 / 12.0
    return round(m, 2)


# ── THE SECOND DERIVATION IS GONE (owner report 2026-11-16, index §ACCOUNT-05) ──────────────────
# `derive_wage_cells` / `derive_wage_cells_with_basis` USED TO LIVE HERE: a shifts x rate wage
# derivation of this module's own, which is what the P&L, the Gross Profit report and the dashboard
# booked. The Payroll Report derives the same fact its own way, and the two had drifted at EVERY
# store of EVERY tenant (measured live, October 2026: Cellfonz R Us $72,905.30 vs $0.00, LuxeLink
# $121,632.66 vs $116,826.26, Vzone $20,449.79 vs $20,010.00, NY LOGISTICS $20,160.28 vs
# $18,328.79) — because each copy knew something the other did not. The Payroll Report applies the
# salaried pay-basis override, the lunch auto-deduction and an inactive employee's real activity;
# this copy read the per-employee `pay_from_schedule` tick and the clock-evidence verdict.
#
# THE CLASS: "what did this store's labour cost this month" is ONE fact, and a fact every caller
# needs lives in ONE home and is DEREFERENCED. That home is `storeops/labour_cost` (§STOREOPS-10),
# the door onto the producer the Payroll Report itself publishes. `_wage_measurement` below reads it.
# `harness_labour_cost_one_home.py` fails the build if a shifts x rate derivation reappears here.
#
# `monthly_salary_equivalent` above STAYS: it is the platform's one weekly/monthly/annual conversion
# and `storeops/overhead_allocation` dereferences it. It is a conversion, not a second measurement.


def wages_by_store(client, org_id, period, verdict=None):
    """THE PAYROLL REPORT'S OWN per-store figure for the period → {store_address: wages}
    (None key = labour attributable to no store, booked company-wide).

    It is not computed here and no rule about hours, rates or salary is stated here: the figure is
    the one `GET /storeops/payroll-by-store` publishes, read through `storeops/labour_cost`
    (§STOREOPS-10). Store codes are mapped to canonical addresses through this module's own
    `store_code_to_address`, which is `store_identity`'s fold (§64) — the key space is finance's,
    the money is payroll's. A period whose clock evidence may not be paid from RAISES
    `payroll_evidence.EvidenceRefused` rather than returning zeros (§14y)."""
    return _wage_measurement(client, org_id, period, None, verdict=verdict)


def wages_by_code(client, org_id, period, verdict=None):
    """THE SAME measurement as `wages_by_store`, keyed by the shift's own `store_code` instead of the
    canonical store ADDRESS — for a reader that books in code space (the GP report, index
    §ACCOUNT-02). ONE figure, two key spaces: the shaping in `storeops/labour_cost` takes the
    code→address map as an argument, so handing it an EMPTY map keys each cell by its own code. A
    reverse address→code lookup is what this exists to avoid: it is many-to-one (§ACCOUNT-01's
    fold), so inverting it would pay one measurement to two codes."""
    return _wage_measurement(client, org_id, period, {}, verdict=verdict)


def _wage_measurement(client, org_id, period, code2addr, verdict=None):
    """I/O core of `wages_by_store` / `wages_by_code` — one evidence verdict, one DEREFERENCE.
    `code2addr=None` means "read the org's canonical map" (the address space the P&L books in);
    an explicit map (including `{}`, the GP report's own code space) is used as handed over.

    THE FIGURE IS NOT DERIVED HERE (§ACCOUNT-05). It is the one the Payroll Report publishes, read
    through `storeops/labour_cost` — so the dashboard, the Gross Profit report and the P&L show the
    per-store payroll cost that screen shows, by construction rather than by agreement.
    """
    pm, py = parse_period(period)
    if not pm or not py:
        return {}
    month = f"{py:04d}-{pm:02d}"
    nxt = f"{py + 1:04d}-01-01" if pm == 12 else f"{py:04d}-{pm + 1:02d}-01"
    so = client.schema("storeops")
    if code2addr is None:
        code2addr = store_code_to_address(client, org_id)
    # ── THE EVIDENCE, AND WHAT IS SAID ABOUT IT (owner ruling 2026-11-16, index §14y) ─────────
    # OWNER, answering "should Cellfonz R Us book its October payroll, or keep refusing it?" with
    # the Payroll Report already publishing $72,905.30 against books carrying $0.00:
    # *"Book it — report the coverage"*.
    #
    # SO THE FIGURE BOOKS AND THE COVERAGE IS STATED. Withholding the line did not protect anyone:
    # it published $0.00 of payroll, which reads like a counted figure and makes every store look
    # profitable — the dangerous direction (§19.50) — while the report beside it showed the money.
    # One question must not have two answers depending on which screen asks it.
    #
    # NOTHING IS LOWERED AND NOTHING IS HIDDEN. `payroll_evidence.refusal` is unchanged and is still
    # the answer for a path that is about to PAY; this path BOOKS a figure payroll already
    # published, so it carries the other sentence — what the figure rests on — back to its caller
    # through `verdict`, and the statement prints it. A thin month stays visible by name.
    emps = (so.table("employees").select("*").eq("org_id", org_id).execute().data) or []
    shifts = (so.table("shifts")
              .select("employee_id,store_code,scheduled_hours,actual_hours,shift_date,is_deleted")
              .eq("org_id", org_id).eq("is_deleted", False).gte("shift_date", f"{month}-01").lt("shift_date", nxt)
              .range(0, 9999).execute().data) or []
    _res = _payevid.period_evidence(so, org_id, f"{month}-01", nxt, shifts, employee_rows=emps,
                                    cfg=_hours_basis.load_config(so, org_id))
    _ref = _payevid.refusal(_res)
    if isinstance(verdict, dict):
        verdict.update({"refusal": _ref, "coverage": _res.get("coverage") or {},
                        "note": _payevid.coverage_sentence(_res)})
    # THE DEREFERENCE. `so` is handed over so the producer reads the SAME database this statement
    # is being built from — never a second client, and never a second derivation.
    cells = _labour_cost.per_store(org_id, start=f"{month}-01",
                                   end=(date.fromisoformat(nxt) - timedelta(days=1)).isoformat(),
                                   so=so)
    if code2addr:
        return _labour_cost.cells_by_address(cells, code2addr, norm=_norm_store)
    # The GP report's space: the shift's own `store_code`, un-remapped. An employee attributable to
    # no store still carries `None` so the caller can book it company-wide rather than lose it.
    return _labour_cost.cells_by_address(cells, {}, norm=_norm_store)


def store_code_to_address(client, org_id):
    """store_expenses keys by store_code; map it to the canonical store_address.

    I/O ONLY since 2026-11-11. The MAP itself — and the fold that decides whether a code written in
    another case is the same store — lives in `account.store_identity.build_code_index` /
    `.code_key`, the one home `store_resolver` already resolves a code through. This function used
    to build its own `{code: address}` dict keyed on the code EXACTLY as typed, which is a second
    and weaker copy of that question: LuxeLink's October shift rows carry `GRAND`, `DIVERSEY`,
    `CICERO`, `LAWRENCE` where `store_mapping` declares `Grand`, `Diversey`, `Cicero`, `lawrence`,
    so eighteen rows matched nothing, `payroll_auth_stores` could not see those stores, and
    $1,928.85 of hours was booked on top of their already-authoritative entered payroll — the whole
    of the October salary line. `build_code_index` returns a `dict` in every respect a present
    caller uses, so every `code2addr.get(code, code)` site in the backend is fixed at once rather
    than one call at a time. Proof: `harness_store_code_case.py`. Lock:
    `harness_store_identity_lock.py` §F. Index §ACCOUNT-01."""
    return _sid.build_code_index(
        _fetch_all(client, "store_mapping", "store_code,store_address", {"org_id": org_id}))


def _account_config(client, org_id):
    """Per-org finance/accounting config (commcalc.account_config, mig 611). Currently one knob:
    accessory_cogs_pct. Returns a dict of resolved values with the historical code defaults filled
    in, so a tenant with NO config row (and any tenant before mig 611 runs) is byte-identical to the
    old hard-coded behaviour. NEVER raises — a missing table/row degrades to the defaults."""
    cfg = {"accessory_cogs_pct": ACCESSORY_COGS_PCT,
           "service_fee_products": set(), "service_fee_products_list": [],
           # K2 (mig 621). EMPTY defaults ⇒ every org byte-identical until a name is explicitly picked.
           "payroll_expense_names": set(), "payroll_expense_names_list": [],
           "payroll_expense_routes": {},
           # mig 994 (owner directive 2026-09-08). 'org' = the pre-992 ORG-WIDE suppression flag,
           # byte-identical for every tenant; 'store' = per-store authority (see build_inputs).
           "payroll_authority_grain": "org",
           # WHICH SOURCE IS THE SALARY AUTHORITY (owner decision 2026-11-16, §ACCOUNT-06). The
           # value is RESOLVED by the one home, never compared here, and the house default is the
           # Payroll Report — so a tenant with no row, and a database without the column, behave
           # identically. 'entered' restores ruling K2 for a tenant that asks for it.
           "payroll_authority_source": _lcov_mod().HOUSE_PAYROLL_AUTHORITY,
           # mig 994. Expense names that carry commission ALREADY booked from rep_commissions.
           # EMPTY default ⇒ nothing is claimed and no org changes.
           "labour_commission_expense_names": set(),
           "labour_commission_expense_names_list": [],
           # mig 997 (owner directive 2026-09-09). Overhead staff attached to no store. NONE default
           # ⇒ storeops.overhead_allocation resolves mode='off' and books nothing (byte-identical).
           "overhead_config": None,
           # K3 (mig 621). 'off' ⇒ POS-only device cost, i.e. pre-621 behaviour.
           "device_cogs_mode": "off",
           # DISTRIBUTOR CHARGEBACKS (owner directive 2026-09-11, "159106.76 is an expense").
           # EMPTY vocabulary + booking 'off' ⇒ every org, house org included, is BYTE-IDENTICAL
           # until an owner seeds the config row. See account/distributor_chargebacks.py.
           "distributor_chargeback_config": None}
    try:
        rows = (client.schema("commcalc").table("account_config")
                .select("accessory_cogs_pct").eq("org_id", org_id).limit(1).execute().data) or []
        if rows and rows[0].get("accessory_cogs_pct") is not None:
            pct = safe_float(rows[0]["accessory_cogs_pct"])
            if 0 <= pct <= 1:
                cfg["accessory_cogs_pct"] = pct
    except Exception:
        pass
    # SERVICE-FEE products (mig 613) — its OWN defensive query, exactly like the commcalc config
    # resolver: a missing column (pre-613) can never disturb the rate above, it just falls back to an
    # EMPTY list, and an empty list books nothing (every tenant byte-identical).
    try:
        srows = (client.schema("commcalc").table("account_config")
                 .select("service_fee_products").eq("org_id", org_id).limit(1).execute().data) or []
        if srows and isinstance(srows[0].get("service_fee_products"), list):
            picked = [str(p).strip() for p in (srows[0].get("service_fee_products") or []) if str(p).strip()]
            cfg["service_fee_products_list"] = picked
            cfg["service_fee_products"] = {p.lower() for p in picked}
    except Exception:
        pass
    # DISTRIBUTOR CHARGEBACKS — its OWN defensive query, the same pattern as every knob above: a
    # missing column can never disturb them, and a missing/empty config books nothing at all.
    try:
        crows = (client.schema("commcalc").table("account_config")
                 .select("distributor_chargeback_locations,distributor_chargeback_one_off_names,"
                         "distributor_chargeback_recurring_names,distributor_chargeback_booking")
                 .eq("org_id", org_id).limit(1).execute().data) or []
        if crows:
            r0 = crows[0]
            cfg["distributor_chargeback_config"] = {
                "locations": r0.get("distributor_chargeback_locations") or [],
                "one_off_names": r0.get("distributor_chargeback_one_off_names") or [],
                "recurring_names": r0.get("distributor_chargeback_recurring_names") or [],
                "booking": r0.get("distributor_chargeback_booking") or "off"}
    except Exception:
        pass
    # PAYROLL AUTHORITY (mig 621, owner ruling K2 2026-08-10) — its OWN defensive query, same pattern as
    # the two above: a missing column (pre-621) can never disturb them, it just falls back to an EMPTY
    # list, and an empty list changes nothing for any tenant.
    #
    # RULE TWO: no expense name and no tenant appears in this file. The tenant supplies its own
    # vocabulary, picked from the expense names already present in its `store_expenses` rows (RULE
    # THREE). `payroll_expense_routes` is an OPTIONAL per-name P&L line override; a name that is in
    # `payroll_expense_names` but absent from the route map keeps whatever route it already had
    # (store_opex for a hand-entered row) — which is the presentation ruling K2's target figures use.
    # Routing only moves a dollar between two OPEX lines; it never changes net income.
    try:
        prows = (client.schema("commcalc").table("account_config")
                 .select("payroll_expense_names,payroll_expense_routes")
                 .eq("org_id", org_id).limit(1).execute().data) or []
        if prows:
            names = prows[0].get("payroll_expense_names")
            if isinstance(names, list):
                picked = [str(n).strip() for n in names if str(n).strip()]
                cfg["payroll_expense_names_list"] = picked
                cfg["payroll_expense_names"] = {n.lower() for n in picked}
            routes = prows[0].get("payroll_expense_routes")
            if isinstance(routes, dict):
                # only the two payroll OPEX lines are legal targets — a typo must not invent a line
                # key that `L` has no bucket for (that would KeyError inside `add`).
                cfg["payroll_expense_routes"] = {
                    str(k).strip().lower(): str(v).strip()
                    for k, v in routes.items()
                    if str(v).strip() in ("wages", "payroll_expenses") and str(k).strip()}
    except Exception:
        pass
    # PAYROLL AUTHORITY GRAIN + the commission-expense vocabulary (mig 994, owner directive
    # 2026-09-08). Same defensive shape as every block above: a pre-992 column set falls back to
    # 'org' + an empty list, which is byte-identical to the behaviour that shipped before it.
    try:
        grows = (client.schema("commcalc").table("account_config")
                 .select("payroll_authority_grain,labour_commission_expense_names")
                 .eq("org_id", org_id).limit(1).execute().data) or []
        if grows:
            grain = str(grows[0].get("payroll_authority_grain") or "").strip().lower()
            if grain in ("org", "store"):
                cfg["payroll_authority_grain"] = grain
            cnames = grows[0].get("labour_commission_expense_names")
            if isinstance(cnames, list):
                cpicked = [str(n).strip() for n in cnames if str(n).strip()]
                cfg["labour_commission_expense_names_list"] = cpicked
                cfg["labour_commission_expense_names"] = {n.lower() for n in cpicked}
    except Exception:
        pass
    # WHICH SOURCE IS THIS TENANT'S SALARY AUTHORITY (mig 1122, owner ruling 2026-11-16) — its OWN
    # defensive query, and that is not tidiness: a column added to the block above would take that
    # block's OTHER columns down with it on a pre-1122 schema (PostgREST fails the whole select),
    # silently returning every tenant to the house grain and an empty commission vocabulary. One
    # new column, one new query, nothing else disturbed.
    try:
        arows = (client.schema("commcalc").table("account_config")
                 .select("payroll_authority_source")
                 .eq("org_id", org_id).limit(1).execute().data) or []
        if arows:
            # RESOLVED by the one home. An unrecognised value is the house default, so a typo in
            # the column can never put a tenant in a third state.
            cfg["payroll_authority_source"] = _lcov_mod().resolve_payroll_authority(
                arows[0].get("payroll_authority_source"))
    except Exception:
        pass
    # OVERHEAD ALLOCATION (mig 997, owner directive 2026-09-09) — its OWN defensive query, same
    # shape as every block above, so a pre-997 column set can never disturb them. A missing column,
    # a missing row or a malformed JSON value all land on None, which `overhead_allocation
    # .resolve_config` reads as the house default mode='off' — nothing derived, nothing booked,
    # every org byte-identical.
    try:
        orows = (client.schema("commcalc").table("account_config")
                 .select("overhead_config").eq("org_id", org_id).limit(1).execute().data) or []
        if orows and isinstance(orows[0].get("overhead_config"), dict):
            cfg["overhead_config"] = orows[0]["overhead_config"]
    except Exception:
        pass
    # DEVICE COGS MODE (mig 621, owner ruling K3) — same defensive shape; 'off' keeps pre-621 behaviour.
    try:
        drows = (client.schema("commcalc").table("account_config")
                 .select("device_cogs_mode").eq("org_id", org_id).limit(1).execute().data) or []
        if drows and str(drows[0].get("device_cogs_mode") or "").strip() in ("off", "auto", "invoice", "pos"):
            cfg["device_cogs_mode"] = str(drows[0]["device_cogs_mode"]).strip()
    except Exception:
        pass
    # ── THE LABOUR VOCABULARY, DEREFERENCED (owner report 2026-10-07, index §4e) ─────────────────
    # Owner: "the finance module is doubling the salaries, it is appearing in the store expenses and
    # also in separate line as the wages/ hourly payroll".
    #
    # The four knobs resolved above the tenant's own way — payroll names, commission names, the
    # authority grain and the route map — are ONE decision ("which expense rows are labour this
    # statement already books from its own source?"), and they shipped with EMPTY defaults, so the
    # platform's own auto-filled rows were counted twice for every tenant that had not typed them in.
    # That decision now has ONE HOME, `commcalc/labour_vocabulary.resolve`, which this is the only
    # reader of in this file. A non-empty tenant list still wins wholesale; `mode='off'` restores
    # the pre-2026-10-07 behaviour per org. `harness_labour_vocabulary.py` fails the build if this
    # dereference is removed or a second copy of the vocabulary appears.
    #
    # `labour_vocabulary_mode` is read in its OWN defensive query, the same shape as every block
    # above, so the fix works TODAY on a schema where that column does not exist yet (absent ⇒
    # 'house', the correct default). Nothing here raises.
    _lv_mode = None
    try:
        mrows = (client.schema("commcalc").table("account_config")
                 .select("labour_vocabulary_mode").eq("org_id", org_id).limit(1).execute().data) or []
        if mrows:
            _lv_mode = mrows[0].get("labour_vocabulary_mode")
    except Exception:
        pass
    try:
        from app.modules.commcalc import labour_vocabulary as _lv
        # THE STORED ROUTE MAP GOES IN, SO THE WHOLE ROUTE DECISION COMES OUT (2026-11-11). It used
        # to be made HERE — `if not cfg["payroll_expense_routes"]` — which left the one home
        # answering only half the question and this file holding the other half. That half was the
        # owner's October defect: `resolve` returned routes only for a HOUSE vocabulary, so
        # LuxeLink's declared salary booked under "rent / utilities / supplies" while its salary line
        # read $1,928.85. A tenant's own map still wins wholesale; the home now says so.
        # THE SALARY AUTHORITY GOES IN TOO (§ACCOUNT-06), so it travels with the vocabulary to
        # every reader that resolves one — the Gross Profit report reads this very dict.
        _vocab = _lv.resolve(cfg["payroll_expense_names_list"],
                             cfg["labour_commission_expense_names_list"],
                             cfg["payroll_authority_grain"], _lv_mode,
                             cfg["payroll_expense_routes"],
                             cfg["payroll_authority_source"])
        cfg["labour_vocabulary"] = _vocab
        cfg["payroll_authority_source"] = _vocab["payroll_authority_source"]
        cfg["payroll_expense_names_list"] = list(_vocab["payroll_names"])
        cfg["payroll_expense_names"] = {n.lower() for n in _vocab["payroll_names"]}
        cfg["labour_commission_expense_names_list"] = list(_vocab["commission_names"])
        cfg["labour_commission_expense_names"] = {n.lower() for n in _vocab["commission_names"]}
        cfg["payroll_authority_grain"] = _vocab["grain"]
        # One decision, one home: `resolve` was given the tenant's own map and has already applied
        # the rule "a stored map wins wholesale, otherwise the salary line".
        cfg["payroll_expense_routes"] = dict(_vocab["payroll_routes"])
    except Exception as e:
        _warn("labour vocabulary unresolved — the stored per-org lists are used as-is", e)
    return cfg


def store_resolver(client, org_id):
    """Return resolve(raw) -> canonical store_address, mirroring the app's existing store
    canonicalization so one physical store never appears under two spellings.

    Every source table carries the store in its own form (raw_sales.store, asset_ledger.store,
    vip_invoices.location, vip_paygo.dealer, raw_comp_report.business_address, a store_code, …).
    Resolution chain (same precedence the rest of the app uses):
    I/O ONLY. The CHAIN lives in `account.store_identity.build_store_resolver` (its pure twin, and
    THE one home for store identity since 2026-10-09): exact address → exact alias → the raw string
    as a store_code → squashed address → squashed alias → unambiguous leading street number of an
    address → unambiguous leading street number of an alias → the cleaned raw string. This function
    reads the two config tables (`store_mapping`, `store_aliases`) and hands them over; it states no
    resolution rule of its own, so no caller can get a different answer from a second copy.

    Only steps that land on an address already in store_mapping merge variants, so this can never
    invent a merge between two distinct stores — it just collapses spellings of a known one."""
    mapping_rows = _fetch_all(client, "store_mapping", "store_code,store_address",
                              {"org_id": org_id})
    try:
        alias_rows = _fetch_all(client, "store_aliases", "alias,store_code", {"org_id": org_id})
    except Exception:
        alias_rows = []   # store_aliases (migration 023) not yet run → chain works without it
    return _sid.build_store_resolver(mapping_rows, alias_rows)


def shared_store_identity_pairs(client, org_id, resolve=None):
    """Return the pairs of canonical store addresses that MAY be one physical store.

    I/O ONLY, the twin of `store_resolver` above: it reads the one config table and hands the rows to
    the ONE identity home (`account.store_identity.shared_identity_pairs`, §64), which decides what
    "may be one store" means. No caller gets a different answer from a second copy, and nothing here
    derives a store key or a pair.

    A report dereferences this to WITHHOLD a cross-address verdict that only holds if the two
    addresses are two different stores — e.g. "the carrier paid a different store for this device"
    (§65). It REPLACED a per-address ambiguity read that tested the wrong fact and withheld 23 true
    findings; `store_identity.shared_identity_pairs` carries that history.

    Never raises: an unreadable config degrades to the empty set, which withholds nothing. That is
    the right direction to fail in — the report then states what it measured, naming the evidence,
    rather than silently calling 23 real transfers unmeasurable."""
    try:
        mapping_rows = _fetch_all(client, "store_mapping",
                                  "store_code,store_address,salesforce_id,is_active",
                                  {"org_id": org_id})
    except Exception as e:
        _warn("shared store identity unresolved — no two addresses are treated as one store", e)
        return set()
    try:
        return _sid.shared_identity_pairs(mapping_rows, resolve)
    except Exception as e:
        _warn("shared store identity unresolved — no two addresses are treated as one store", e)
        return set()


def _sales_classifier(client, org_id):
    """Device-vs-accessory classification for the P&L sales lines, resolved from the SAME per-tenant
    config the commission side uses — converging the classifiers instead of adding a divergent one
    (see [[accessory-flow-divergences]]). Returns (is_accessory(dept, category, product), is_device(dept)).

      • accessory ← commcalc `_accessory_config` / `_is_accessory` (per-org commcalc.accessory_config,
        mig 208, keyed on org_id; PLUS the gp_category_map 'accessory' department bridge, mig 069).
        Matches on DEPARTMENT **or** CATEGORY **or** product keyword — CATEGORY is the discriminator
        where a department is ambiguous (luxelink: dept 'BrandedHandset' holds the 'KittedBranded' phone
        AND the 'HandsetBranded' accessory; dept 'Handset' holds 'SimMarketplace' + 'Accessories').
      • device    ← THE ONE HOME for "is this a device department": commcalc
        `gp_report.device_department_test` over the org's `gp_category_map` (mig 069) AND its own
        `accessory_config.box_departments` DECLARATION (mig 218). Owner decision 2026-10-19
        ("branded handset is he device device dpet move it"), index §4a.4. Before it, this read the
        category map ALONE and never the declaration, so a department the owner had declared a box
        department but not also mapped was device revenue on the GP report and `_unbooked_sales` here
        — $111,464.09 across Mar-Oct 2026 on the org that surfaced it. A `gp_category_map` row still
        WINS (it may say a declared box department is 'accessory'), and the accessory-FIRST
        precedence at the call site still lets CATEGORY peel the accessory lines off a shared
        department before the department is treated as device.

    BOOST BYTE-IDENTICAL: an empty accessory_config falls back to department 'Ondigo' and an empty
    gp_category_map falls back to the built-in DEVICE_DEPTS — so with NO tenant config the two resolvers
    reproduce the old `dept == 'Ondigo'` / `dept in DEVICE_DEPTS` buckets exactly (the accessory match is
    case-insensitive, a superset that never *loses* a Boost 'Ondigo' row). `box_departments` resolves to
    the house labels for an org that has declared none (`router._accessory_config`), which are the same
    labels `DEVICE_DEPTS` holds — so the declaration cannot move an undeclared org either. NEVER raises:
    any failure degrades to the hard-coded Boost taxonomy so classification can never regress."""
    try:
        from app.modules.commcalc.router import _accessory_config, _is_accessory
        from app.modules.commcalc.gp_report import device_department_test
        acfg = _accessory_config(client, org_id)
        try:
            gp_map = (client.schema("commcalc").table("gp_category_map")
                      .select("department,category").eq("org_id", org_id).limit(1000).execute().data) or []
        except Exception:
            gp_map = []
        is_device_dept = device_department_test(gp_map, acfg.get("box_departments"))
        return (lambda dept, category, product: _is_accessory(dept, category, product, acfg),
                is_device_dept)
    except Exception:
        # Hard fallback — the historical Boost taxonomy, so a resolver/import failure never regresses P&L.
        return (lambda dept, category, product: (dept or "").strip() == ACCESSORY_DEPT,
                lambda dept: (dept or "").strip() in DEVICE_DEPTS)


# ── store_expenses system-line routing (source_key → the P&L line it books into) ───────────────
# `store_expenses.source_key` (mig 206) is NULL for a hand-entered expense and a PRODUCER-CONTRACT
# token for an AUTO ("system") line pushed through POST /commcalc/expenses/{period}/system-line.
# This table is the single place that decides which P&L line each producer's token lands on.
#
# RULE TWO note — why a code table and not a config table: a source_key is a PROTOCOL constant
# agreed between two modules (like an HTTP header name), not tenant data. The tenant-authored part
# of a closing expense is its CATEGORY NAME, which travels in `expense_name` and is used only as the
# drill-down label — so a tenant adding/renaming an expense category never needs a code change here.
#
#   'payroll_gross'      → `wages`             the EXACT gross paid (mod-people). AUTHORITATIVE:
#                                              suppresses the shifts×rate estimate (see below).
#   'payroll_expenses'   → `payroll_expenses`  employer burden (tax / unemployment / WC), mod-people.
#   'additional_payroll' → `payroll_expenses`  EEP 2026-08-04: the excess of envelope CASH salary
#                                              advanced over what the employee actually earned
#                                              (mod-people). It is payroll COST, so it does not
#                                              belong in generic store_opex; it is NOT the clock-in
#                                              gross, so it must never touch `wages`.
#   'closing_expense:<category-id>'
#                        → `store_opex`        EEP 2026-08-04: the per-(period, store, category)
#                                              rollup of expense-KIND daily-closing expenses
#                                              (mod-retail-ops). Drill label = the category name.
#                                              This is the P&L auto-fill the owner asked for.
#   anything else (NULL / 'pto_accrual' / a future producer)
#                        → `store_opex`        unchanged pre-existing behaviour, drill = expense_name.
#
# Second element = the FALLBACK drill label, used only when the row carries no expense_name.
# None = this line carries no drill-down (the wages line is one exact figure, not a breakdown).
_EXPENSE_ROUTES = {
    "payroll_gross":      ("wages", None),
    "payroll_expenses":   ("payroll_expenses", "Payroll Expenses"),
    "additional_payroll": ("payroll_expenses", "Additional Payroll"),
}
_EXPENSE_PREFIX_ROUTES = (
    ("closing_expense:", ("store_opex", "Store expense")),
)
_DEFAULT_EXPENSE_ROUTE = ("store_opex", "Expense")

# ONLY these source_keys carry the EXACT gross payroll and therefore SUPPRESS the StoreOps
# shifts×rate wages fallback. 'additional_payroll' must NEVER be added here: it is an excess ON TOP
# of the clock-in gross, so treating it as authoritative would DELETE the wages line for any tenant
# that pays a cash advance but does not push a payroll_gross line. (Double-count guard, EEP.)
_WAGES_AUTHORITATIVE_KEYS = {"payroll_gross"}


def route_expense_line(source_key):
    """PURE: a `store_expenses.source_key` → (P&L line key, fallback drill label).

    Exact match first, then prefix match (the closing-expense family carries the category id in the
    key: 'closing_expense:<uuid>'), then the historical default (`store_opex`). Never raises; a
    None/blank key is the manual-expense case and takes the default, so pre-mig-206 rows and
    hand-entered expenses behave exactly as they always have."""
    sk = (source_key or "").strip()
    if sk in _EXPENSE_ROUTES:
        return _EXPENSE_ROUTES[sk]
    for prefix, route in _EXPENSE_PREFIX_ROUTES:
        if sk.startswith(prefix):
            return route
    return _DEFAULT_EXPENSE_ROUTE


def accrue_detail(line, store_key, label, amt):
    """PURE: record one drill-down dollar at BOTH grains on ONE line (owner report 2026-10-07).

    THE ONE accumulation of drill-down detail. `line` is a `build_inputs` line dict; `store_key` is
    the canonical store address, or None for a dollar attributable to no store.

      · `line['detail']`               — the org-wide roll-up, exactly as it has always been, so a
                                         consolidated statement is byte-identical.
      · `line['detail_by_store'][s]`   — the SAME dollar at the grain the statement is scoped by, so
                                         a company / store / market read can explain its own number.
      · `line['detail_company_wide']`  — the unattributable remainder, added by a scope that
                                         includes company-wide dollars.

    THE IDENTITY, which is why there is one function and not two call sites:
        Σ detail_by_store + detail_company_wide == detail
    It holds by construction because every grain is incremented by this one `+=`. The previous code
    incremented only the first, which is why `engine._scoped` had nothing to give a scoped read and
    stored `detail: {}` for every scope but consolidated — the owner's "the details are missing".
    Proof: `harness_pl_drill_detail.py` §A. Never raises; a line dict missing either per-grain key
    gains it."""
    if not label or not amt:
        return
    line["detail"][label] = round(line["detail"].get(label, 0.0) + amt, 2)
    if store_key:
        bucket = line.setdefault("detail_by_store", {}).setdefault(store_key, {})
    else:
        bucket = line.setdefault("detail_company_wide", {})
    bucket[label] = round(bucket.get(label, 0.0) + amt, 2)


def _lcov_mod():
    """The shared labour/commission derivation (`commcalc/labour_coverage.py`) — the SAME module the
    GP report reads, so the salary-coverage banner and the commission-suppression decision are one
    derivation with two surfaces. Imported lazily and in ONE place here so both users in this file
    bind the same module and the account→commcalc import stays where every other one in this file
    is (inside the call), never at module scope where it could cycle."""
    from app.modules.commcalc import labour_coverage as _lcov
    return _lcov


# ── per-line aggregation: each store-keyed line → {store_address: amount}; company-wide → scalar
# ── A SIDE ENTRY IS NOT A P&L LINE (the convention, named once) ──────────────────────────────────
# `build_inputs` returns the statement's LINES plus a few `_`-prefixed SIDE ENTRIES carrying the
# evidence a classified figure rests on (`_carrier_class_coverage`, `_distributor_reimb_claim`).
# `engine._assemble` never trips over them because it builds the statement from `PL_SPEC`, but every
# OTHER reader that walks the mapping has to know the convention — and one that assumed every entry
# was a line (a proof harness reading `v["detail"]`) died the day the first side entry shipped.
# So the convention gets a name and a predicate; callers ask instead of spelling a `_` test.
SIDE_ENTRY_PREFIX = "_"


def is_side_entry(key):
    """PURE: is this `build_inputs` key a SIDE ENTRY (evidence) rather than a P&L line?"""
    return str(key or "").startswith(SIDE_ENTRY_PREFIX)


def statement_lines(inputs):
    """PURE: `{line_key: cell}` for the P&L LINES only — side entries left out. The one way to walk
    `build_inputs`' output as lines."""
    return {k: v for k, v in (inputs or {}).items() if not is_side_entry(k)}


def build_inputs(client, org_id, period):
    """Aggregate every chart-of-accounts line for `period`. Returns a dict:
       { line_key: {"by_store": {store: amt}, "company_wide": amt, "detail": {label: amt}} }
       'detail' carries drill-down sub-lines (e.g. each expense name)."""
    pm, py = parse_period(period)
    # Upload paths store the period inconsistently — the daily-sales upload writes the month-name
    # form ("June 2026") while compute is invoked with "2026-06". Query BOTH spellings (via the
    # shared finance helper) so the period-string sources (raw_sales/raw_mi/comp/rep_commissions/...)
    # aren't silently empty. See _period.period_keys for the single source of truth.
    period_keys = _period.period_keys(period)
    code2addr = store_code_to_address(client, org_id)
    resolve_store = store_resolver(client, org_id)
    acct_cfg = _account_config(client, org_id)           # per-org finance knobs (mig 611); default = Boost
    accessory_cogs_pct = acct_cfg["accessory_cogs_pct"]  # 0.20 default ⇒ Boost byte-identical
    service_fee_products = acct_cfg["service_fee_products"]   # mig 613; empty ⇒ nothing booked
    payroll_names = acct_cfg["payroll_expense_names"]         # mig 621 K2; empty ⇒ nothing changes
    payroll_routes = acct_cfg["payroll_expense_routes"]       # mig 621 K2; optional line override
    # ── THE ONE DEVICE-COST BASIS (mig 1041, owner report 2026-10-03, index §42.5) ──────────────
    # `device_cogs_mode` (mig 621) is NOT read here any more. It is read in ONE place —
    # `device_cogs.load_basis` → `resolve_device_cost_basis` — which returns the whole decision:
    # which basis, which cogs_mode, whether the PayGo CASH line leaves COGS, and whether the BS
    # inventory line comes from the same ledger. Those three cannot be set independently, so they
    # cannot drift apart (harness_device_inventory_cogs.py §G fails the build if a caller stops
    # dereferencing this, or branches on `device_cogs_mode` on its own).
    # UNDECLARED (every org today) reproduces the pre-1041 behaviour byte for byte.
    try:
        _basis = _device_cogs.load_basis(client, org_id)
    except Exception as _e:
        _warn("device-cost basis unreadable — the legacy POS basis is kept", _e)
        _basis = {"basis": "undeclared", "source": "unreadable", "cogs_mode": "off",
                  "accrual": False, "suppress_cash_cogs": False, "ledger_inventory": False,
                  "legacy_cogs_mode": None, "double_book_risk": False}
    device_cogs_mode = _basis["cogs_mode"]

    # ── mig 314 (owner spec 2026-09-02): MA store attribution + per-org P&L line labels ─────────
    # Loaded for EVERY org (the label override applies to Boost too); all defaults OFF ⇒
    # byte-identical books until an org's config row opts in. NEVER raises.
    _ma314_cfg, _ma_acct_index = None, {}
    try:
        from app.modules.account import ma_store_pnl as _msp
        _ma314_cfg = _msp.load_config(client, org_id)
        if _ma314_cfg.get("store_attribution"):
            # processor account id → store address (override table ∪ raw_ma_fulfillment tspid map);
            # unmapped accounts stay company-wide — mapped beats guessed.
            _ma_acct_index = _msp.load_store_index(client, org_id) or {}
    except Exception as e:
        _msp = None
        _warn("mig-314 MA store-attribution config unavailable — company-wide grain kept", e)

    # mig 934 — WHERE rebate dollars present: ('device_rebate', -1) contra-COGS (house default,
    # ruling K1, byte-identical) or ('rebate_income', +1) positive revenue (owner report
    # 2026-09-02). One resolved route used by BOTH rebate sources (the MA commission sheet via
    # ma_store_pnl.ma_commission_bookings, and the activation-rebate ledger below) so the two can
    # never present differently.
    try:
        _reb_line, _reb_sign = _msp.rebate_route(_ma314_cfg) if _msp else ("device_rebate", -1)
    except Exception:
        _reb_line, _reb_sign = ("device_rebate", -1)

    def _ma_store(acct):
        """Processor account id → store address (None ⇒ company-wide, exactly as before mig 314)."""
        return _ma_acct_index.get(str(acct or "").strip()) or None

    # ── WHY `detail_by_store` EXISTS (owner report 2026-10-07, index §4e) ────────────────────────
    # Owner: *"the details are missing and the details with the drop down does not tie any
    # information which appears on the summary line … each line should be able to drill down to get
    # to each level and finally down to the line level"*.
    #
    # THE CLASS: a drill-down was accumulated at ONE grain (org-wide) while the statement it explains
    # is rendered at MANY grains (consolidated, per company, per store, per market filter). So every
    # scope but `consolidated` stored `detail: {}` — `engine._scoped` had nothing per-store to give
    # it and said so in a comment ("detail is company-wide; only meaningful consolidated"). Measured
    # live 2026-10-07, house org: of 40 stored August P&L scopes, exactly ONE carried any drill
    # detail. A store's drill-down was therefore empty, and a filtered read (which sums the per-store
    # snapshots) could only ever sum empty dicts.
    #
    # THE FIX, one grain for both: detail is accumulated PER STORE, by the same `add()` every
    # booking already goes through, and each reader SUMS the stores in its own scope. `detail` stays
    # the org-wide roll-up so consolidated is byte-identical and nothing else has to change;
    # `statement_filter.aggregate` already summed `detail` across matched snapshots and needed no
    # change at all — it was summing empty dicts. One accumulation, every surface.
    L = {k: {"by_store": {}, "company_wide": 0.0, "detail": {},
             "detail_by_store": {}, "detail_company_wide": {}} for k, *_ in PL_SPEC + BS_SPEC}
    if _reb_line == "rebate_income":
        # Rebates present as income for this org, so the contra-COGS line receives no dollars;
        # suppress its 0.00 row (engine._assemble passthrough, mig 934) rather than showing an
        # empty "contra-COGS" line next to the positive rebate line the owner asked for.
        L["device_rebate"]["suppress_zero"] = True

    def add(key, store, amt, detail_label=None):
        amt = round(safe_float(amt), 2)
        if not amt:
            return
        # canonicalize the store key so one physical store never splits across spellings
        s = resolve_store(store) if store else None
        if s:
            L[key]["by_store"][s] = round(L[key]["by_store"].get(s, 0.0) + amt, 2)
        else:
            L[key]["company_wide"] = round(L[key]["company_wide"] + amt, 2)
        if detail_label:
            accrue_detail(L[key], s, detail_label, amt)

    # ── THE P&L COMMISSION SOURCE (owner 2026-09-21, mig 1013) ──────────────────────────────────
    # "p&l is not showing the commission received, it shows in the commission ledger but not
    # populating the p&l - check platform wide not bandaid." Which source books the commission lines
    # is per-org CONFIG (commission_org_config.pl_commission_source, read by ma_store_pnl.load_config
    # above) resolved by ONE function (ledger_pnl.resolve_source). Under 'ledger' the lines the org's
    # bucket registry names (ledger_pnl.covered_lines — DERIVED from commission_bucket.pl_line_key,
    # never a list here) book from commcalc.commission_ledger below, and the commission-FEED bookings
    # for those same lines are dropped by `add_comm` (recorded for the drill-down, never silent) so a
    # line is never booked from both. House default 'feeds' ⇒ `add_comm` IS `add` ⇒ byte-identical.
    # The ledger is read under every source so the P&L can show Σ feeds vs Σ ledger per line (the
    # divergence a tenant reads before flipping the switch). NEVER raises.
    _lp, _lp_buckets, _lp_rows, _lp_src, _lp_covered = None, [], [], "feeds", frozenset()
    _lp_feed_tally, _lp_feed_booked, _lp_suppressed = {}, set(), {}
    try:
        from app.modules.account import ledger_pnl as _lp
        from app.modules.commcalc import commission_ledger as _cl
        _lp_buckets, _lp_bmeta = _cl.load_buckets_meta(client, org_id)     # THE one registry reader
        _lp_rows = _lp.load_ledger_rows(client, org_id, period_keys)
        _lp_src = _lp.resolve_source((_ma314_cfg or {}).get("commission_source"), bool(_lp_rows))
        if _lp_src == _lp.SOURCE_LEDGER:
            _lp_covered = frozenset(_lp.covered_lines(_lp_buckets, PL_SECTION, _ma314_cfg))
    except Exception as e:
        _lp, _lp_src, _lp_covered = None, "feeds", frozenset()
        _warn("P&L commission source unavailable — feed tables book, as before", e)

    def add_comm(key, store, amt, detail_label=None):
        """THE GUARDED ADDER for the COMMISSION-FEED paths (raw_mi, raw_ma_commission,
        raw_ma_daily_tx, raw_comp_report, activation_rebate_ledger's commission and rebate). Tallies
        what the feeds book per line; under 'ledger' drops a booking whose line the ledger covers
        (tallied as suppressed) instead of adding it. Non-commission sources use `add` directly and
        are never touched by the source switch."""
        a = round(safe_float(amt), 2)
        if not a:
            return
        _lp_feed_tally[key] = round(_lp_feed_tally.get(key, 0.0) + a, 2)
        if key in _lp_covered:
            _lp_suppressed[key] = round(_lp_suppressed.get(key, 0.0) + a, 2)
            return
        _lp_feed_booked.add(key)
        add(key, store, amt, detail_label)

    # raw_mi — MI + ATU residual income (company-wide). CARRIER-AGNOSTIC, mirroring the shipped
    # residual-per-sub report (residual_subs._aggregate, dcb0807): Boost is the primary source
    # (raw_mi); a tenant with NO raw_mi for the period falls through to the VidaPay/MA tables so its
    # residual income is not silently $0 on the books. Source chosen by which data EXISTS per org —
    # never by tenant name. BOOST BYTE-IDENTICAL: a Boost org always has raw_mi for the period, so the
    # MA fallback never fires (and MA tables are empty for a Boost org regardless). Each MA source is
    # read exactly once → no double-count. See the MONEY-TOUCHING note in the finance handoff.
    # ── mig 1033 (owner report 2026-10-01): the residual's STORE GRAIN ─────────────────────
    # Owner, verbatim: "there is no dta for september residual for boost for individual stores since
    # the begininig it only shows the consilidated mi and atu residual, need to assign the residual
    # at the store level in the p&l and all reports".
    #
    # THE CLASS: a P&L line's GRAIN was a CONSTANT in the spec, not a fact about the feed. This loop
    # selected only the two money columns and booked them with `store=None`, so every residual dollar
    # landed in `company_wide` — which `engine._scoped` includes for the CONSOLIDATED scope ALONE.
    # Every company / store / market / profit-center view therefore read $0 residual by construction,
    # since the first statement, even though `raw_mi.salesforce_id` names the dealer door on every
    # single row. The MA/VidaPay half of these SAME two lines was given its store grain by mig 314;
    # this half was not (see `residual_subs.mi_pnl_bookings` for the full class note).
    #
    # WHICH STORE owns a raw_mi row is ONE home's answer —
    # `residual_subs.canonical_salesforce_store_index` (store_mapping.salesforce_id ∘
    # coa.store_resolver), the twin of `ma_store_pnl.canonical_store_index` — and WHICH LINE each
    # payout column books is `residual_subs.mi_pnl_bookings` (PURE, provable without a DB:
    # harness_mi_residual_store_grain.py). Neither fact is spelled here.
    #
    # CONFIG, NEVER CODE (RULE TWO): `commission_org_config.pl_mi_store_attribution`. OFF — the code
    # default and any pre-1033 DB — yields `store=None` on every booking, so the books are
    # BYTE-IDENTICAL to before this change for every tenant; merging the code moves no money. ON, the
    # CONSOLIDATED statement is unchanged too (`_scoped` sums by_store ∪ company_wide there) and the
    # per-store / per-company / market-filtered views gain the residual they were reporting as $0.
    # An unplaceable or blank door still books — company-wide — so the company total stays complete.
    had_raw_mi = False
    _mi_sf_index = {}
    try:
        if (_ma314_cfg or {}).get("mi_store_attribution"):
            from app.modules.account import residual_subs as _rs_mi_idx
            _mi_sf_index = _rs_mi_idx.canonical_salesforce_store_index(client, org_id) or {}
            if not _mi_sf_index:
                _warn("raw_mi store attribution is ON but no salesforce_id→store mapping resolved "
                      "— residual stays company-wide",
                      ValueError("empty salesforce store index"))
    except Exception as e:
        _mi_sf_index = {}
        _warn("raw_mi salesforce→store index unavailable — company-wide grain kept", e)
    try:
        from app.modules.account import residual_subs as _rs_mi
        try:
            _mi_rows = _fetch_all(client, "raw_mi", ",".join(_rs_mi.MI_PNL_COLUMNS),
                                  {"org_id": org_id, "period": period_keys})
        except Exception as e:
            # The store key is a column like any other: if this DB cannot serve it, the RESIDUAL
            # still books (company-wide, exactly as before mig 1033) instead of vanishing from the
            # P&L. Silently losing MI income would be far worse than losing its grain.
            _warn("raw_mi store key unreadable — residual books company-wide", e)
            _mi_sf_index = {}
            _mi_rows = _fetch_all(client, "raw_mi", ",".join(_rs_mi.MI_PNL_MONEY_COLUMNS),
                                  {"org_id": org_id, "period": period_keys})
        had_raw_mi = bool(_mi_rows)
        for _line, _sf, _amt in _rs_mi.mi_pnl_bookings(_mi_rows, _ma314_cfg):
            add_comm(_line, (_mi_sf_index.get(_sf) if _sf else None), _amt)
    except Exception:
        had_raw_mi = False
    if not had_raw_mi:
        # VidaPay/MA residual (Total, luxelink). SAME two figures the shipped /ma-commission/summary +
        # residual-per-sub report use (mig 083): MI-equivalent = MA Commission Details payable
        # (raw_ma_commission, sign-flipped Σ components — positive = money the dealer receives);
        # ATU-equivalent = airtime margin (raw_ma_daily_tx.merchant_discount). MA rows carry no
        # store_address (only a processor merchant/account id), so — like PayGo — this is booked
        # COMPANY-WIDE (store=None) rather than inventing a phantom per-store bucket keyed by an
        # account id. Empty MA tables (data not yet ingested) → $0, correct. NEVER raises.
        # OWNER RULING 2026-08-10 — the 12 raw_ma_commission components are NOT all residual, and the
        # real residual was not among them. luxelink July 2026 booked $124,043.34 of "MI residual
        # income" made up of: rebate 126,636.77 · spiff_m1–m6 15,914.70 · device_margin 3,210.00 ·
        # fees_margin 3,087.50 · consumer_financing 1,549.98 · consumer_margin 0 · wallet_funding
        # −26,355.61. Every component is a different kind of money and only the label said otherwise.
        # Each now goes to the head it belongs to (the arithmetic is unchanged per component — this
        # re-files them, it does not re-compute them):
        # Component → head routing now lives in ma_store_pnl.MA_COMMISSION_HEADS (moved verbatim,
        # mig 314) so the pure booking function is the ONE place the rules live. The rulings carried
        # with it, unchanged: K1 2026-08-10 (rebate = equipment subsidy → contra-COGS, sign −1, see
        # PL_SPEC's `device_rebate` note); component re-filing 2026-08-10 (each of the 12
        # raw_ma_commission components goes to the head it belongs to — spiffs are carrier bounty on
        # `carrier_comm`, the same money Boost's carrier_comm collects); wallet_funding stays OFF
        # the P&L (a NEGATIVE-revenue fold understated luxelink July by $26,355.61) and books the
        # `distributor_clearing` balance-sheet asset instead, NOT sign-flipped (a positive feed
        # value is cash the dealer paid in). Feed convention on every other component: NEGATIVE =
        # paid TO the dealer, so heads book `sign * -value` exactly as before.
        #   Mig 314 adds, config-gated (defaults preserve all of the above byte-identically):
        #   • pl_ma_store_attribution → each booking lands on the row's merchant account's STORE
        #     (fulfillment tspid map ∪ ma_account_store_map; unmapped → company-wide, honest) — the
        #     owner's "rebates … not being captured per store" / "store wise commission";
        #   • pl_ma_month_spiff_source='daily_tx' → the sheet's spiff_m1..m6 columns are NOT booked
        #     here (the daily-tx MONTH-n cash rows book below instead), so a month's payment can
        #     never book at both the activation month and the cash month.
        try:
            from app.modules.account.residual_subs import _MA_COMPONENTS
            if _msp is not None:
                _comm_rows = _fetch_all(
                    client, "raw_ma_commission",
                    ",".join(_MA_COMPONENTS) + ",merchant_account_id",
                    {"org_id": org_id, "period": period_keys})
                for _line, _acct, _amt, _dlabel in _msp.ma_commission_bookings(
                        _comm_rows, _ma314_cfg):
                    add_comm(_line, _ma_store(_acct), _amt, detail_label=_dlabel)
        except Exception as e:
            _warn("raw_ma_commission P&L booking failed", e)
        # ── MA TX → P&L (Phase B, owner spec 2026-09-01, mig 309): "Merchant discount for each line
        # item goes into the P&L as merchant discount, residual under residual." ONE org-scoped scan
        # of raw_ma_daily_tx books both figures; the per-row classification is PURE
        # (residual_subs.ma_tx_pnl_bookings — provable without a DB, harness_ma_tx_pnl.py):
        #   • +merchant_discount → "Merchant discount" (`ma_merchant_discount`) by default, or the
        #     legacy `atu_income` fold when the org sets pl_merchant_discount_own_line=false. Per-row
        #     bookings keep add()'s incremental rounding byte-identical to the old sweep either way.
        #   • −retail_cost → RESIDUAL for rows matching the UNION of the product_name '%residual%'
        #     label family (residual_subs._MA_RESIDUAL_LABEL_MATCH, the residual-per-sub report's
        #     filter — books and report still cannot diverge) and the configured order_type family
        #     (pl_ma_residual_order_types, default ['Postpaid Residual Order']). Each row books ONCE
        #     however many criteria hit. DESTINATION DECISION: the residual stays on `mi_income`
        #     because PL_SPEC's label of record — "MI residual income" — already names residual; a
        #     dedicated "Residual" line would split one figure across two heads for no reader gain.
        #     luxelink July 2026 label-family residual = $24,004.11 (see the pre-309 note in git
        #     history); a residual row's merchant_discount is $0.00 so nothing double-counts, and a
        #     mixed row (order-type residual WITH airtime margin) legitimately books both columns —
        #     they are different money. Config resolution is org-scoped + adaptive (pre-mig-309 ⇒
        #     defaults); merchant_discount + retail_cost are the ONLY columns read as money
        #     (residual_subs.assert_money_columns — merchant_invoice is an identifier, never summed).
        #   Mig 314 widens this same scan, config-gated (defaults byte-identical to mig 309):
        #   • store attribution — each booking lands on the row's account_id's store;
        #   • `mdf_income` — rows whose product_name matches pl_mdf_product_tokens book the market
        #     spiff to the MDF line (luxelink Aug 2026: 12 × $1,000 'Premium Store Spiff' rows);
        #   • month spiffs (pl_ma_month_spiff_source='daily_tx') — the pl_ma_spiff_order_types
        #     families book to carrier_comm with M1..M12+ detail via THE shared
        #     commission_ledger.parse_payment_month regex (never a second one).
        #   A retail_cost books AT MOST ONCE (precedence residual → MDF → month-spiff); the pure
        #   classifier is ma_store_pnl.ma_tx_bookings (proof: harness_ma_store_pnl.py).
        try:
            from app.modules.account import residual_subs as _rs
            _ma_pnl_cfg = _rs.load_ma_pnl_config(client, org_id)
            _tx_cols = "product_name,order_type,account_id,"
            try:
                _tx_rows = _fetch_all(
                    client, "raw_ma_daily_tx",
                    _tx_cols + ",".join(_rs._MA_PNL_MONEY_COLUMNS),
                    {"org_id": org_id, "period": period_keys})
            except Exception:
                # order_type/account_id column absent (older feed schema): the label family alone
                # still books, company-wide — the pre-314/pre-309 posture.
                _tx_rows = _fetch_all(
                    client, "raw_ma_daily_tx",
                    "product_name," + ",".join(_rs._MA_PNL_MONEY_COLUMNS),
                    {"org_id": org_id, "period": period_keys})
            if _msp is not None:
                for _line, _acct, _amt, _dlabel in _msp.ma_tx_bookings(
                        _tx_rows, _ma_pnl_cfg, _ma314_cfg):
                    add_comm(_line, _ma_store(_acct), _amt, detail_label=_dlabel)
            else:
                # ma_store_pnl unavailable — keep the mig-309 booking so the books never regress.
                for _line, _amt in _rs.ma_tx_pnl_bookings(_tx_rows, _ma_pnl_cfg):
                    add_comm(_line, None, _amt)
        except Exception as e:
            _warn("raw_ma_daily_tx P&L booking failed", e)

    # ── raw_comp_report — EVERY CARRIER DOLLAR, CLASSIFIED IN ONE HOME (owner report 2026-10-08) ──
    # OWNER: *"the commission is over stated as the device reimbursement is being added in the
    # commision and also in device reimbursement … example is 103 fulton street ↳ Commission (promo)
    # $7,583.96 / Device-financing reimbursements (Distributor) $7,999.93 … the report which pays us
    # is same as what is reported in commision 7583.96"*, then *"need to move that amount from
    # commssiomn to teh device reimbursement"*.
    #
    # WHAT WAS WRONG WAS NOT THESE THREE ROWS. Two maps answered one question and disagreed, and the
    # one this block read never saw the org's own word: `carrier_category_map`'s generic keyword
    # ladder called every period-renamed carrier offer COMMISSION, while `payment_categories` — the
    # org's OWN declaration — calls those same offers a reimbursement, several on the EXACT same
    # spelling. $2,784,846.76 of house carrier money (Mar–Oct 2026) was on the commission line
    # against the org's own declaration; $775,198.35 more was labelled SPIFF against it.
    #
    # The classification now has ONE home — `commcalc.carrier_dollar_class` — which this block
    # DEREFERENCES and never re-implements (lock: harness_carrier_dollar_class.py). The declaration
    # wins; a period-renamed twin is used but travels LABELLED as an inference; the keyword ladder is
    # the fallback for an undeclared type; and an undeclared type is REPORTED either way. Where each
    # component books is per-org config (`carrier_component_lines`) — never a branch in this file —
    # and the house default routes REIMBURSEMENT to the device-financing reimbursement line, which is
    # the owner's "move that amount from commission to the device reimbursement".
    #
    # `_carrier_class_coverage` carries the whole accounting (by component, by basis, the inferred
    # dollars named with their twin, the undeclared dollars named per type, and `balances`), so a
    # figure resting on an inference can never be read as the org's own declaration.
    _cc_tally = None
    # Resolved ONCE and reused by the asset-ledger block below, so the carrier side and the
    # distributor side can never read a different posture within one statement.
    try:
        from app.modules.commcalc import carrier_dollar_class as _cdc
        _cdc_cfg = _cdc.load_config(client, org_id)
    except Exception as e:
        _cdc, _cdc_cfg = None, None
        _warn("carrier-dollar classification config unavailable", e)
    try:
        if _cdc is None:
            raise RuntimeError("carrier_dollar_class unavailable")
        try:
            _cc_rules = carrier_map.load_rules(client, org_id)
        except Exception:
            _cc_rules = []
        _cc_decl = _cdc.load_declarations(client, org_id)
        _cc_rows = _fetch_all(client, "raw_comp_report",
                              "business_address,payment_amount,period,compensation_type",
                              {"org_id": org_id, "period": period_keys})
        _cc_seen = {}
        for r in _cc_rows:
            _ct_raw = r.get("compensation_type")
            _c = _cc_seen.get(_ct_raw)
            if _c is None:
                _c = _cc_seen[_ct_raw] = _cdc.classify(_cc_decl, _cc_rules, _ct_raw, _cdc_cfg)
            _line = _cdc.component_line(_c["component"], _cdc_cfg.get("component_lines"),
                                        "carrier_comm")
            # The drill label is the component vocabulary's own word, DEREFERENCED (§69). This
            # block kept a four-entry dict and called anything else "Undeclared", so the first
            # component added to the vocabulary rendered the org's DECLARED money under the word
            # for money nobody declared.
            add_comm(_line, _norm_store(r.get("business_address")), r.get("payment_amount"),
                     detail_label=_cdc.component_label(_c["component"]))
        _cc_tally = _cdc.tally(_cc_rows, _cc_decl, _cc_rules, _cdc_cfg)
    except Exception as e:
        _warn("raw_comp_report carrier classification failed", e)

    # activation-report feed (commcalc.activation_rebate_ledger, migration 867) — a DEDICATED,
    # collision-free source so this never shares raw_comp_report's wholesale per-period replace.
    # Commission → carrier_comm (revenue). For the financed devices this report covers, the tenant's
    # SALES feed does NOT book the device (receipt-import sales write no sale_items, so no device cost
    # reaches the P&L — verified 2026-08), so we book BOTH sides here or the rebate would read as pure
    # phantom gross profit:
    #   • device cost (report's Related Cost) → device_cost (COGS, positive)
    #   • rebate → device_rebate (CONTRA-COGS, negative, owner ruling K1)
    # Net device COGS = cost − rebate, so device gross profit = rebate − cost (owner's P&L rule). The
    # customer down payment is a financing pass-through (balance sheet), NOT device margin, so it is
    # deliberately not on the P&L here. Additive: a tenant with no ledger rows is byte-identical.
    try:
        for r in _fetch_all(client, "activation_rebate_ledger",
                            "business_address,period,commission_amount,device_rebate_amount,device_cost",
                            {"org_id": org_id, "period": period_keys}):
            st = _norm_store(r.get("business_address"))
            add_comm("carrier_comm", st, safe_float(r.get("commission_amount")),
                     detail_label="Activation report commission")
            # the device COST is the device leg, not commission — the ledger never carries it, so it
            # books through the plain adder under every source
            add("device_cost", st, safe_float(r.get("device_cost")),
                detail_label="Device cost (activation report)")
            # mig 934: ledger amounts are positive money-in, so `sign * amount` books negative
            # contra-COGS by default (byte-identical to the pre-934 `-amount`) and positive
            # revenue under pl_rebate_presentation='income'.
            add_comm(_reb_line, st, _reb_sign * safe_float(r.get("device_rebate_amount")),
                     detail_label="Device rebate (activation report)")
    except Exception:
        pass

    # ── COMMISSION FROM THE LEDGER (mig 1013) — after every commission-feed path above ─────────
    # Under 'ledger': Σ per bucket per store (commission_ledger.summarize — the ledger's own
    # summarizer, the finance boundary) lands on the line the org's registry names, per store through
    # the same store resolver `add` uses (unresolvable → the P&L's existing company-wide convention),
    # with a detail row per bucket so the drill-down says where it came from. Under every source the
    # per-line divergence (Σ feeds vs Σ ledger, in words) rides on `commission_source` (engine
    # passthrough). The DOUBLE-BOOKING GUARD runs outside the try: a covered line that still took a
    # feed booking is an honest failure, never a doubled statement.
    _lb = None
    if _lp is not None:
        try:
            _lb = _lp.ledger_bookings(_lp_rows, _lp_buckets, PL_SECTION, _ma314_cfg)
            if _lp_src == _lp.SOURCE_LEDGER:
                for _line, _store, _amt, _dlabel, _bucket in _lb["bookings"]:
                    add(_line, _store, _amt, detail_label=_dlabel)
            for _line, _m in _lp.divergence(
                    _lp_feed_tally, _lb["by_line"], _lp_src, _lp_covered,
                    configured=(_ma314_cfg or {}).get("commission_source"),
                    unbooked=_lb["unbooked"], by_source_report=_lb["by_source_report"],
                    ledger_line_count=_lb["line_count"], conflicts=_lb.get("conflicts"),
                    config_columns_missing=(_ma314_cfg or {}).get("config_columns_missing")).items():
                if _line in L:
                    L[_line]["commission_source"] = _m
        except Exception as e:
            _warn("commission-ledger P&L booking failed", e)
    if _lp is not None and _lp_src == _lp.SOURCE_LEDGER:
        _dbl = _lp.double_booked(_lp_feed_booked, {b[0] for b in (_lb or {}).get("bookings") or ()})
        if _dbl:
            raise RuntimeError("P&L commission double-booking: line(s) booked from both the ledger and "
                               f"a feed for org {org_id} / {period}: {', '.join(_dbl)}")

    # sales — accessory/device revenue + cost (store). UNIFIED source: raw_sales ∪ daily_sales_feed
    # (dedup by trans_id, raw_sales wins) so GP is correct whether or not the daily feed was promoted
    # into raw_sales — see _sales_union_rows for the Boost-neutral / no-double-count proof.
    # ── FRANCHISE ROYALTY REPORT → P&L (owner 2026-09-25, mig 1022, index §37.3) ────────────────────────
    # "all sales will be captured via the royalty report". Each stored report line books to the line its
    # per-org vocabulary row names (royalty_line_def.pl_line_key — the mig-1009 shape; the REPORT's own
    # figures, the adjusted amount where one is printed); a line with no key books nothing and is REPORTED
    # (`excluded` with its configured reason, or `unmapped`) on the `_royalty_coverage` side entry. An org
    # with no royalty rows for the period reads one empty result and books nothing ⇒ byte-identical.
    _roy_covered = set()
    _roy_side = None
    try:
        from app.modules.account import royalty as _roy
        _roy_reps = _roy.load_reports(client, org_id, period_keys)
        if _roy_reps:
            _roy_cfg = _roy.load_config(client, org_id)
            _roy_vocab, _ = _roy.load_vocab(client, org_id, _roy.tenant_vertical_key(client, org_id))
            _roy_bk, _roy_cov = _roy.pl_bookings(_roy_reps, _roy_vocab, set(PL_SECTION))
            if _roy_cfg["book_pl"]:
                for _k, _st, _amt, _dl in _roy_bk:
                    add(_k, _st, _amt, detail_label=_dl)
                    _roy_covered.add(_k)
                _cw = sorted({_c for _c in (r.get("center_code") for r in _roy_reps if not r.get("store_ref")) if _c})
                for _k in _roy_covered:
                    L[_k]["note"] = ("Booked from the franchise royalty report" +
                                     (f"; center(s) {', '.join(_cw)} have no store mapped, so their lines are company-wide"
                                      if _cw else ""))
            _roy_side = {"by_store": {}, "company_wide": 0.0, "detail": {}, "book_pl": _roy_cfg["book_pl"],
                         "reports": len(_roy_reps), **_roy_cov}
    except Exception as e:
        _warn("franchise royalty P&L booking skipped", e)
    if _roy_side is not None:
        L["_royalty_coverage"] = _roy_side

    # ── the sale line NO classifier claims (index §37.4, the class, every tenant) ───────────────────────
    # Per-org config (commcalc.pl_sales_line_map) may route it to a revenue line; whatever still books nothing
    # is TALLIED and carried on the `_unbooked_sales` side entry (statement meta `unbooked_sales`). No map rows
    # ⇒ nothing is booked that was not booked before ⇒ byte-identical for every tenant.
    # THE BASIS a rule books on (owner ruling 2026-10-20, mig 1088, index §37.11) rides on the rule
    # row. The select is COLUMN-TOLERANT for the same reason every other P&L config read is (§4b.1):
    # a pre-1088 schema must keep working, and it does — a missing column resolves to the house
    # 'ext' default through `sales_line_map.resolve_basis`, which is byte-identical to before.
    from app.modules.account import sales_line_map as _slm
    _slm_tally = _slm.Tally()
    _slm_idx = {}
    for _slm_cols in ("match_field,match_value,pl_line_key,is_active,amount_basis",
                      "match_field,match_value,pl_line_key,is_active"):
        try:
            _slm_rows = _fetch_all(client, "pl_sales_line_map", _slm_cols, {"org_id": org_id})
        except Exception:
            continue
        try:
            if _slm_rows:
                _slm_idx, _ = _slm.normalise_rules(
                    _slm_rows, {k for k, _l, sec, *_ in PL_SPEC if sec == "revenue"})
        except Exception:
            _slm_idx = {}
        break

    is_accessory, is_device = _sales_classifier(client, org_id)
    pos_device_cost = {}          # staged POS device cost — settled after the scan (ruling K3)
    try:
        for r in _sales_union_rows(client, org_id, period_keys):
            if str(r.get("voided") or "").strip().lower() in ("true", "yes", "1", "voided", "void"):
                continue
            dept = (r.get("department") or "").strip()
            cat, prod = r.get("category"), r.get("product_desc")
            ext, gp = safe_float(r.get("ext_price")), safe_float(r.get("gp"))
            st = _norm_store(r.get("store"))
            # Classify device vs accessory from the SAME per-tenant config the commission side uses.
            # ACCESSORY-FIRST: CATEGORY discriminates accessory lines inside an otherwise-device
            # department (luxelink). Empty config ⇒ Boost byte-identical (Ondigo→accessory, *-XP→device).
            # SERVICE FEE first (mig 613, owner 2026-08-09): a fee the store CHARGES is income, and it
            # is identifiable only by product — its department holds the pass-through bill payments too.
            # EXACT match, never containment: "ePay Service Charge" must not also catch the refill line
            # it rides on. Booked at full price with NO COGS — the store incurs no cost to collect it.
            # It is checked BEFORE accessory/device because an explicit owner pick outranks a taxonomy.
            if service_fee_products and str(prod or "").strip().lower() in service_fee_products:
                add("service_income", st, ext, detail_label=str(prod or "").strip() or None)
            elif _epay_fee.is_fee_desc(prod):
                # P3 (owner 2026-08-20): the Boost ePay service charge is fee INCOME on its OWN line, at
                # full price with NO COGS (a fee costs the store nothing to collect). SAME matcher the
                # fee-recon's system side uses (epay_fee_recon.is_fee_desc) so books & recon can't drift.
                # Ordered AFTER the explicit service_fee_products pick (a tenant that already routed this
                # product into `service_income` keeps that, no double-count) and BEFORE accessory/device
                # so the fee is never miscounted as an accessory sale carrying a phantom 20% cost.
                add("epay_fee_income", st, ext, detail_label="ePay service charge")
            elif is_accessory(dept, cat, prod):
                add("accessory_rev", st, ext)
                add("accessory_cost", st, ext * accessory_cogs_pct)
            elif is_device(dept):
                add("device_rev", st, ext)
                # OWNER RULING K3 (2026-08-10) — device COST is no longer booked straight off the POS.
                # It is STAGED here and settled after the scan, because the invoice-first rule can only
                # be applied once we know whether a distributor invoice covered this period at all.
                # `ext − gp` on a subsidised handset is NEGATIVE (luxelink July: −$2,336.33), so the POS
                # is a last resort, not a source. With device_cogs_mode='off' (the default) this stages
                # and then books the identical figure ⇒ byte-identical to pre-621 for every tenant.
                pos_device_cost[st] = round(pos_device_cost.get(st, 0.0) + (ext - gp), 2)
            elif _slm.line_money(ext, gp):
                # No classifier claimed this line (index §37.4). The org's map may route it; what it does not
                # is reported, never silently dropped. A target the royalty report already books this period
                # is suppressed (the report is the revenue of record — never both).
                #
                # MONEY IS THE GROSS **OR** THE MARGIN (owner ruling 2026-10-20, index §37.11). This gate
                # gated on ext_price ALONE, so a line whose only money is its `gp` — a plan activation the customer
                # pays the carrier for — was neither booked nor even tallied. And what a rule books is now
                # the rule's own declared BASIS, dereferenced from `sales_line_map.rule_amount`: a wallet
                # refill's gross is the customer's pass-through money and only its `gp` is the store's.
                # Both amounts go to the tally either way, so the report says what it passed over in full.
                _hit = _slm.match(_slm_idx, dept, cat, prod) if _slm_idx else None
                if _hit and _hit[0] in _roy_covered:
                    _slm_tally.suppressed_by_royalty(
                        _hit[0], dept, cat, _slm.rule_amount(_hit[3], ext, gp), st, gp)
                elif _hit:
                    _slm_amt = _slm.rule_amount(_hit[3], ext, gp)
                    add(_hit[0], st, _slm_amt, detail_label=_hit[2])
                    _slm_tally.booked_by_map(_hit[0], _hit[1], _hit[2], _slm_amt, st, gp)
                else:
                    _slm_tally.unclaimed(dept, cat, ext, st, gp)
    except Exception:
        pass
    L[_slm.SIDE_KEY] = _slm_tally.side_line()

    # ── DEVICE COGS SETTLEMENT — OWNER RULING K3 (2026-08-10) = the released "Option C" flip ────────
    # Policy of record (owner 2026-07-30, docs/designs/device-cost-ledger.md §9 C1): cost comes from the
    # INVOICE when one is in the system, and the POS sale-time figure is a FALLBACK only. `device_cogs`
    # resolves the invoice side carrier-agnostically (raw_ma_* for VidaPay, asset_ledger consignment for
    # VIP) — chosen by which data the org HAS, never by tenant name — and dedups by IMEI so one handset
    # is charged once.
    #
    # BYTE-IDENTICAL DEFAULT: `device_cogs_mode` is 'off' unless a tenant is explicitly switched on in
    # `account_config` (mig 621), and 'off' returns active=False, so the staged POS figure books exactly
    # as it always did. Nothing moves for any org — including the house org, whose VIP consignment
    # ledger WOULD produce a cost under 'auto' and therefore needs its own owner GO.
    #
    # `meta` (including the un-linkable remainder — unpriced SKUs, dropped duplicate IMEIs) is attached
    # to the line so a $0 is never mistaken for a measurement. See device_cogs.py for the figures.
    _dev = {"active": False, "meta": {"mode": device_cogs_mode}}
    try:
        # `period` is passed for ONE purpose: §70 asks §65 where each device was ACTIVATED, so a
        # handset stocked at one store and sold at another expenses where the carrier paid. Inert
        # until an org declares the activating basis.
        _dev = _device_cogs.resolve(client, org_id, period_keys, pm, py,
                                    _in_period, resolve_store, device_cogs_mode,
                                    ma_acct_index=_ma_acct_index, period=period)
    except Exception as e:
        _warn("device COGS invoice source unavailable — falling back to POS", e)
    if _dev.get("active"):
        if _dev.get("company_wide"):
            add("device_cost", None, _dev["company_wide"])
        for _st, _amt in (_dev.get("by_store") or {}).items():
            add("device_cost", _st, _amt)
        # DELIBERATE EXCLUSION from the per-store drill grain (index §4e): the device-cost basis
        # reports its detail as org-wide label totals with no store attached, while its DOLLARS are
        # booked per store above. Pushing those labels through `accrue_detail` with no store would
        # file them as company-wide and a store scope would then show a breakdown that is not its
        # own. So this stays the consolidated-only roll-up it has always been — a scope shows no
        # device-cost breakdown, exactly as before, rather than a wrong one. Fixing it properly means
        # the basis reporting its detail per store, which is a device-cost change, not a drill change.
        for _lbl, _amt in (_dev.get("detail") or {}).items():
            L["device_cost"]["detail"][_lbl] = round(
                L["device_cost"]["detail"].get(_lbl, 0.0) + _amt, 2)
        # The displaced POS figure is recorded, never silently dropped — it is what makes the
        # before/after ledger auditable for the mass recompute ruling K3(a) demands.
        L["device_cost"]["displaced_pos_cost"] = round(sum(pos_device_cost.values()), 2)
    else:
        for _st, _amt in pos_device_cost.items():
            add("device_cost", _st, _amt)
    L["device_cost"]["meta"] = {**(_dev.get("meta") or {}), "device_cost_basis": _basis}
    # RULING K3(b) — a DECLARED zero must say so on the statement. `meta` alone never reached a reader
    # (`engine._assemble` rebuilds each line from key/label/amount/kind/detail, and `_scoped` drops
    # zero-valued detail), so an honest zero rendered identically to a measured one. `note` is the
    # passthrough; it is set ONLY here and ONLY in this case, so every other line stays byte-identical.
    # §70 — AND THE SAME LESSON APPLIES TO A RESTATEMENT. `meta` alone never reaches a reader
    # (`engine._assemble` rebuilds each line from key/label/amount/kind/detail), so a store whose
    # device cost MOVED would show a different figure with nothing on the statement saying why. The
    # note says it, in the same passthrough and only when a move actually happened. The honest zero
    # wins where both could apply: a month with no invoice at all has no cost to have moved.
    _moved_meta = (((_dev.get("meta") or {}).get("vip") or {}).get("moved_to_activating_store")) or {}
    if not (_dev.get("meta") or {}).get("honest_zero") and _moved_meta.get("devices"):
        _held_meta = (((_dev.get("meta") or {}).get("vip") or {}).get("unmeasured_stayed_put")) or {}
        L["device_cost"]["note"] = (
            "Device cost follows the store the carrier paid. {d:,} handset(s) worth ${a:,.2f} moved "
            "to the store that activated them, across {p:,} store pair(s) — the company total is "
            "unchanged, each store's figure restates.".format(
                d=_moved_meta["devices"], a=float(_moved_meta.get("amount") or 0.0),
                p=_moved_meta.get("store_pairs") or 0)
            + ((" {d:,} handset(s) worth ${a:,.2f} stayed on the stocking store because the "
                "per-device reconciliation could not measure where they were activated; they are "
                "listed on the Equipment Reimbursement by Device report.").format(
                    d=_held_meta["devices"], a=float(_held_meta.get("amount") or 0.0))
               if _held_meta.get("devices") else ""))
    if (_dev.get("meta") or {}).get("honest_zero"):
        L["device_cost"]["note"] = (
            "No distributor invoice covers this period, so device cost is $0.00 BY DECLARATION, not by "
            "measurement. The point-of-sale figure is deliberately not used as a fallback because it "
            "records cost AFTER the carrier subsidy and is negative on a subsidised handset. Upload the "
            "distributor's commission/fulfillment sheets for this period to measure it.")
    # A handset whose cost could not be priced books its REBATE anyway, so the contra-COGS stands
    # against a cost that is short by exactly those handsets — the LuxeLink September 2026 report
    # ("how come the device cost is less than the device rebate"). `meta` alone never reaches a
    # reader, so it is said on the line, in the one passthrough, through the one home
    # (`device_cogs.unpriced_handsets_note`). APPENDED, never replacing: the honest zero and the
    # §70 restatement are separate facts and all of them are true at once.
    _unpriced_note = _device_cogs.unpriced_handsets_note(_dev.get("meta") or {})
    if _unpriced_note:
        L["device_cost"]["note"] = ((L["device_cost"].get("note") or "") + " " + _unpriced_note).strip()

    # asset_ledger — the distributor's reimbursement CLAIM, VIP fees (COGS), inventory value (BS),
    # owed-to-VIP (BS). One scan, multiple lines.
    #
    # ── ONE PAYMENT, TWO SIDES (owner 2026-10-08) ─────────────────────────────────────────────────
    # OWNER: *"distributors payments are not in additon to the reimbursement they are the same
    # payments but the discrepancy nbetween them shows that the distributor claims it was paid bunt
    # epay never paid it"*.
    #
    # So this ledger's `reimbursement` is NOT a second receipt. The carrier statement is the money;
    # this column is the distributor's CLAIM about that same money. Booking both — which is what
    # happened until today — recognises the same dollars twice: at 103 Fulton in September the books
    # carried the claim ($7,999.93) AND the carrier money misfiled as commission ($7,583.96), and
    # the $415.97 gap is money the distributor says was paid that the carrier never paid — a
    # receivable/exception, never income.
    #
    # Under `device_reimb_source='carrier_paid'` the claim therefore books NO revenue and is HELD on
    # `_distributor_reimb_claim`: visible, counted per store and per period, with the carrier figure
    # beside it and the difference named. Nothing is silently dropped. The RECONCILIATION of that
    # difference and its management-dashboard flag are deliberately NOT built here (separate owner,
    # separate PR — this file must not grow a second reconciliation).
    #
    # THE HOUSE DEFAULT IS STILL `'distributor_claim'`, the pre-2026-10-08 posture, byte-identical —
    # because de-recognising the claim REDUCES booked revenue and a P&L restatement is a money move
    # only the owner approves. Mig `1062` is what flips it (surfaced, not applied); index §58.4 has
    # the measured figures. `'distributor_claim'` also remains correct, permanently, for any org
    # whose distributor ledger IS its receipt of record.
    _dist_claim_books_revenue = ((_cdc_cfg or {}).get("device_reimb_source") or "distributor_claim") \
        == "distributor_claim"
    # `by_store` / `company_wide` stay EMPTY on every side entry: `engine.compute_and_store` walks
    # `ln["by_store"]` over every value of L, so dollars under those keys would be bookable. The
    # claim's own per-store figures live under `claim_by_store`, which no booking path reads.
    _dist_claim = {"by_store": {}, "company_wide": 0.0, "rows": 0,
                   "claim_by_store": {}, "claim_company_wide": 0.0,
                   "books_revenue": _dist_claim_books_revenue}
    try:
        for r in _fetch_all(client, "asset_ledger",
                            "store,category,status,owed_to_vip,reimbursement,reimbursement_date,selling_price,acquired_date",
                            {"org_id": org_id}):
            st = _norm_store(r.get("store"))
            cat = (r.get("category") or "").strip().upper()
            status = (r.get("status") or "").strip()
            owed = safe_float(r.get("owed_to_vip"))
            reimb = safe_float(r.get("reimbursement"))
            unsold = status.lower() == "on inventory"
            # the distributor's claim — recognized in the period it says it was received
            if reimb and _in_period(r.get("reimbursement_date"), pm, py):
                _dist_claim["rows"] += 1
                if st:
                    _dist_claim["claim_by_store"][st] = round(
                        _dist_claim["claim_by_store"].get(st, 0.0) + reimb, 2)
                else:
                    _dist_claim["claim_company_wide"] = round(
                        _dist_claim["claim_company_wide"] + reimb, 2)
                if _dist_claim_books_revenue:
                    add("vip_reimb", st, reimb)
            # VIP fee categories — book ONCE, in the month the fee was assessed (the ledger charge
            # date = acquired_date / the "Date" column). Was unfiltered ("count all on the books") →
            # re-booked in every period computed, so this month's COGS carried every prior month's fees.
            if cat in VIP_FEE_CATS and _in_period(r.get("acquired_date"), pm, py):
                add("vip_fees", st, owed, detail_label=cat.title())
            # Balance Sheet (point-in-time, current): unsold on-hand value + outstanding payable
            if unsold:
                add("inventory", st, r.get("selling_price"))
                add("owed_vip", st, owed)
    except Exception:
        pass

    # vip_invoices — VIP fees paid (shipping + other_cost) + unpaid AP (BS)
    try:
        for r in _fetch_all(client, "vip_invoices", "location,shipping,other_cost,grand_total,status,period",
                            {"org_id": org_id, "period": period_keys}):
            st = _norm_store(r.get("location"))
            add("vip_fees", st, safe_float(r.get("shipping")) + safe_float(r.get("other_cost")),
                detail_label="Invoice shipping/other")
        for r in _fetch_all(client, "vip_invoices", "location,grand_total,status", {"org_id": org_id}):
            status = (r.get("status") or "").strip().lower()
            if status not in ("paid in full", "voided", "paid", "void"):
                add("vip_ap", _norm_store(r.get("location")), r.get("grand_total"))
    except Exception:
        pass

    # The cash settlement this period that the accrual basis took OUT of COGS. Reported on the line
    # (never silently dropped) so the owner can see what moved and reconcile it against `owed_vip`.
    _suppressed_cash = 0.0

    # vip_paygo_payments — cash paid to VIP this period (approved batches), a COGS line. Company-wide.
    # NOTE: the PayGo `dealer` field is the VIP DEALER ACCOUNT (one legal entity — e.g. "Cellular
    # Services Dot net LLC (228 N Wood Ave, Syosset, NY 11791)"), NOT a retail store: 176/178 batches
    # carry that single account string. Resolving it as a store made it a PHANTOM per-store bucket that
    # wrecked per-store / per-company P&L — the device-lending bill is settled at the dealer-account
    # (company) level, and the batch grain has no per-store split. So book it COMPANY-WIDE (store=None).
    # Per-store allocation would require joining each PayGo line to the lent devices' stores via
    # asset_ledger — a future enhancement, not an alias.
    # owed_vip (BS liability) — PayGo-pending batches ARE a real, standalone amount owed to VIP for
    # device lending (weekly billing not yet settled). USER-CONFIRMED 2026-06-25: this does NOT
    # double-count the asset_ledger on-inventory owed (which nets ~$0 — those devices carry no owed)
    # nor the VIP-invoices-unpaid AP line. Booked company-wide (same dealer-account grain as the COGS
    # line above), so it shows on the consolidated BS, not as a phantom per-store bucket.
    try:
        for r in _fetch_all(client, "vip_paygo_payments", "dealer,amount,amount_overdue,batch_type,period",
                            {"org_id": org_id, "period": period_keys}):
            if (r.get("batch_type") or "").lower() == "approved":
                # SUPPRESSED BY THE SAME RESOLUTION that turned the accrual basis on — never by a
                # second config row anybody can forget (index §42.5 ⑴). On the accrual basis the
                # handset is expensed ONCE, at sale, from the asset landing; this cash is the
                # SETTLEMENT of the `owed_vip` liability the same ledger already books, so taking it
                # out of COGS loses no money — it moves from an expense to a payable relief.
                if not _basis["suppress_cash_cogs"]:
                    add("vip_device_pay", None, r.get("amount"))
                else:
                    _suppressed_cash = round(_suppressed_cash + safe_float(r.get("amount")), 2)
        for r in _fetch_all(client, "vip_paygo_payments", "dealer,amount,batch_type", {"org_id": org_id}):
            if (r.get("batch_type") or "").lower() == "pending":
                add("owed_vip", None, r.get("amount"))
    except Exception:
        pass

    if _basis["suppress_cash_cogs"]:
        L["vip_device_pay"]["meta"] = {
            "device_cost_basis": _basis["basis"], "suppressed_cash_settlement": _suppressed_cash}
        if _suppressed_cash:
            L["vip_device_pay"]["note"] = (
                "$%s of distributor device payments settled this period is NOT expensed here. On the "
                "asset-landing (accrual) basis the handset is expensed once, in the month it sold, on "
                "Device cost. This cash settles the Owed to distributor liability the same ledger "
                "books, so it relieves a payable rather than adding an expense."
                % ("{:,.2f}".format(_suppressed_cash)))

    # rep_commissions — rep commissions paid (opex)
    try:
        for r in _fetch_all(client, "rep_commissions", "store,total_payout,period",
                            {"org_id": org_id, "period": period_keys}):
            add("rep_comm", _norm_store(r.get("store")), r.get("total_payout"))
    except Exception:
        pass

    # chargeback_items — clawbacks (opex) + reserve (BS, expected/undeducted)
    try:
        for r in _fetch_all(client, "chargeback_items", "store,amount,deduct,decided_at,period",
                            {"org_id": org_id, "period": period_keys}):
            st = _norm_store(r.get("store"))
            amt = safe_float(r.get("amount"))
            if r.get("deduct"):
                add("chargebacks", st, amt)
            if not r.get("decided_at"):
                add("chargeback_res", st, amt)
    except Exception:
        pass

    # ── DISTRIBUTOR CHARGEBACKS (owner directive 2026-09-11) ────────────────────────────────────
    # Owner, asked directly whether the big one belongs on the balance sheet: "159106.76 is an
    # expense". So BOTH legs book to THIS EXISTING opex line in the month each was billed — a
    # one-off charge once, and a recurring charge every time it recurs. No new COA line, no
    # balance-sheet key, nothing cumulative: `balance_sheet.py` and `statement_engine.py` are not
    # involved at all.
    #
    # THIS IS THE ONE BOOKING IN THIS PACKAGE THAT MOVES AN EXISTING FIGURE, and only once a tenant
    # seeds its config row. The money is on no statement today: the distributor-invoice HEADER read
    # above books `vip_fees` from shipping + other_cost, and these invoices carry $0.00 of both, so
    # their LINES have never reached the P&L. Booking them RECOGNISES money that was never on the
    # books rather than reclassifying money that was.
    #
    # SCOPE IS LOCATION **AND** NAME, and that is not fussiness: matching on the chargeback NAME
    # alone also captures three retail stores' $30.00 chargebacks billed the same day, 19 "early
    # life churn" lines and one commission chargeback — $571.05 of unrelated money on the live feed.
    # The vocabulary is per-org config with an EMPTY house default (RULE TWO), so no tenant books a
    # cent until it opts in, and the derivation is pure and proven in
    # backend/harness_distributor_chargebacks.py.
    try:
        _dc_cfg = acct_cfg.get("distributor_chargeback_config")
        if _dc_cfg and str(_dc_cfg.get("booking") or "off").strip().lower() == "expense":
            from app.modules.account import distributor_chargebacks as _dc
            _dc_rows = _fetch_all(client, "vip_invoice_lines", "location,name,total,period",
                                  {"org_id": org_id, "period": period_keys})
            for _loc, _amt in _dc.expense_in_period(_dc_rows, _dc_cfg, lambda _r: True).items():
                add("chargebacks", _norm_store(_loc), _amt,
                    detail_label="Distributor chargeback")
    except Exception:
        pass

    # store_expenses — operating expenses (opex), drill by expense_name; key by store_code→address.
    # source_key (mig 206) SPLITS the system lines OUT of generic opex so each producer's cost is
    # booked in its OWN P&L line exactly once (no double-count). The routing table + the reasoning
    # live in `_EXPENSE_ROUTES` / `route_expense_line` above; in short:
    #   'payroll_gross'      → `wages`            (exact gross; SUPPRESSES the StoreOps estimate below)
    #   'payroll_expenses'   → `payroll_expenses` (employer burden)
    #   'additional_payroll' → `payroll_expenses` (EEP: cash-advance excess over earned — NOT wages)
    #   'closing_expense:*'  → `store_opex`       (EEP: daily-closing expense categories — the auto-fill)
    #   NULL (manual) / 'pto_accrual' / anything else → `store_opex`, unchanged.
    # Degrades to pre-mig-206 behaviour (every row → store_opex, byte-identical) if source_key is absent.
    #
    # ⚠️ DOUBLE-COUNT GUARD (EEP 2026-08-04): this table is the ONLY door the envelope-expense wave
    # opens into the P&L. The envelope CASH ledgers — commcalc.envelope_withdrawal,
    # commcalc.commission_payout_ledger, storeops.salary_advance_ledger — are cash MOVEMENTS against
    # already-booked costs (clock-in wages, rep_commissions) and are deliberately NOT read anywhere
    # in this module. Reading them here would double-count every dollar. Salary/commission-KIND
    # closing-expense lines are likewise never posted as system lines by the producer.
    has_payroll_gross = False
    # mig 994 (owner directive 2026-09-08) gave this reader a per-STORE authority set built inline
    # from the rows below (`payroll_auth_stores`). It is GONE: the same question is answered for
    # every reader by `labour_coverage.measured_fill`, dereferenced where the estimate is booked, and
    # a second copy of it here is the duplicate defect that let the Gross Profit report disagree with
    # this statement for a month (index §ACCOUNT-03). `has_payroll_gross` — "an authoritative payroll
    # figure exists SOMEWHERE this period" — is still set below, and still only relabels the line.
    _exp_carried_from = None
    # The commission double-book plan (owner decision 2026-09-08), resolved inside the try below and
    # initialised here so an unreadable expense feed leaves it None — no plan, no suppression, and
    # the statement is exactly what it is today.
    _comm_plan = None
    #: DECLARED AT FUNCTION LEVEL, because the block that fills them lives inside the expense `try`
    #: below and a reader two hundred lines down must not depend on that try having got that far.
    #: `None` means the plan was never reached — NOT that it measured nothing (§19.50).
    _grain = acct_cfg.get("payroll_authority_grain", "org")
    _wage_verdict, _wage_cells, _fill_plan = {}, None, None
    try:
        # STICKY expenses (owner 2026-09-02, systematic fix): read through the ONE shared
        # carry-forward rule the Expenses sheet displays with (commcalc.expenses_effective) — a month
        # with NO saved store_expenses rows books the latest prior month's MANUAL rows (never a
        # system line), exactly what the sheet has been SHOWING the tenant. Before this, August's
        # P&L `store_opex` read $0.00 (July: $225,080.58 live house evidence) and the hand-entered
        # salary rows that suppress the wages estimate vanished with it. A month WITH its own rows
        # is byte-identical to the old read.
        from app.modules.commcalc.expenses_effective import effective_expense_rows
        # THE CARRY SELECTION TAKES THE LABOUR VOCABULARY (owner directive 2026-10-20: *"salary and
        # commisson shoudl be derived from the actuals"*). A carried month no longer inherits the
        # rows the platform derives, so the stale figure cannot reach these books at all. NOTHING is
        # put back here and nothing needs to be: this statement derives `wages` from the SAME StoreOps
        # hours and `rep_comm` from the SAME `rep_commissions` for the month it is reporting, a few
        # hundred lines below. Where the suppression plan was already dropping those carried rows the
        # money does not move; where it was not, the month's own derivation replaces last month's
        # figure, which is the whole point of the directive. See commcalc/labour_actuals.
        from app.modules.commcalc import labour_vocabulary as _lvoc
        exp_rows, _exp_carried_from = effective_expense_rows(
            client, org_id, period, list(period_keys),
            "store_code,expense_name,expense_type,amount,period,source_key",
            _lvoc.derived_row_names(acct_cfg.get("labour_vocabulary")))
        # ── WHOSE SALARY FIGURE BOOKS THIS STORE-MONTH (owner ruling 2026-11-16: *"the typer
        # paytol was only for reference take it out, only use that if the store is not running
        # payroll"*) ──────────────────────────────────────────────────────────────────────────────
        # The plan is resolved HERE, before a single expense row is booked, because under the
        # Payroll Report's authority it decides which TYPED rows stop booking — and that has to be
        # known while the loop below is still running. It used to be computed afterwards, when the
        # only thing it could withhold was the measurement.
        #: WHAT THIS PERIOD'S WAGE FIGURE RESTS ON, carried to the line's note below (owner ruling
        #: 2026-11-16 *"Book it — report the coverage"*, index §ACCOUNT-05). The figure BOOKS and the
        #: coverage is STATED. Withholding the line did not protect anyone: it published $0.00 of
        #: payroll, which reads like a counted figure and makes every store look profitable, while the
        #: Payroll Report beside it showed the money. `wages_by_store` fills this dict; the sentence is
        #: `payroll_evidence.coverage_sentence`'s, not one written here.
        #: THE MEASUREMENT, kept so the note below can be CHECKED against the entered figures that
        #: suppressed it (owner report 2026-11-12, §ACCOUNT-02) — the same dict the branches below book
        #: from, never a second read of it. `None` means it was never read (the org-grain authoritative
        #: path does not need it to book) and is NOT the same fact as "read, and it measured nothing".
        #: THE PLAN — the ONE answer to "whose labour figure books this store-month", DEREFERENCED from
        #: `commcalc/labour_coverage.measured_fill` and never re-derived here (owner report 2026-11-14,
        #: index §ACCOUNT-03). This statement used to decide it inline (`if st in payroll_auth_stores`)
        #: and was right; the Gross Profit report never decided it at all and summed the Expenses sheet
        #: — which HOLDS the approved salary rows — then added the measured payroll ON TOP. Live LuxeLink
        #: October 2026: $86,369.22 of one month's labour booked twice at 15 of 19 measured stores, `Diversey`
        #: reading $27,789.02 against this statement's $15,403.41. One question, one home, both readers.
        try:
            _wage_cells = wages_by_store(client, org_id, period, verdict=_wage_verdict)
        except Exception as e:
            _warn("payroll figure unavailable for this period", e)
        if _wage_cells is not None:
            try:
                _fill_plan = _lcov_mod().measured_fill(
                    exp_rows, _wage_cells, payroll_names, grain=_grain,
                    authority=acct_cfg.get("payroll_authority_source"),
                    key_of=lambda c: code2addr.get(_norm_store(c), _norm_store(c)))
            except Exception as e:
                _warn("labour fill plan skipped", e)
        # ── COMMISSION DOUBLE-BOOK SUPPRESSION (owner decision 2026-09-08: "Rep commision should
        # go in p&l") ─────────────────────────────────────────────────────────────────────────────
        # Rep commission reaches these books by TWO routes: `rep_comm` (fed from
        # commcalc.rep_commissions.total_payout, booked ABOVE and untouched — that is the
        # authoritative one) and, for a tenant that also types it into the expense sheet, an
        # ordinary opex row landing on `store_opex`. Same labour dollars, subtracted twice.
        #
        # The DECISION is `commcalc/labour_coverage.suppression_plan`, shared verbatim with the GP
        # report (`gp_report.calc_gp_report`, whose `exp_total` carries the same rows inside the
        # same net-profit line) so the two surfaces can never suppress differently.
        # Gated on `account_config.labour_commission_expense_names` — HOUSE DEFAULT '{}' ⇒ the plan
        # is inert, `suppresses_row` is always False and every org's statement is BYTE-IDENTICAL
        # until its owner names its own label (RULE TWO: no tenant or expense name in code).
        #
        # NEVER a silent deletion: suppression happens per STORE-MONTH and only where
        # `rep_comm` actually books something for that store to replace it. A store with the
        # expense row and NO rep commission for the month KEEPS its row (removing it would delete a
        # real cost and book nothing back) and is named in the note instead. The pairing runs in
        # THIS reader's key space — canonical store address, exactly what `add()` keys by — so what
        # the plan pairs is what the statement books.
        _comm_plan, _comm_idx = None, (frozenset(), frozenset())
        _comm_suppresses = lambda idx, name, key: False    # noqa: E731 — inert until resolved
        try:
            _lcov = _lcov_mod()
            _comm_plan = _lcov.suppression_plan(
                exp_rows, dict(L["rep_comm"]["by_store"]),
                acct_cfg.get("labour_commission_expense_names_list") or [],
                key_of=lambda c: resolve_store(code2addr.get(_norm_store(c), _norm_store(c))))
            _comm_idx = _lcov.suppression_index(_comm_plan)
            _comm_suppresses = _lcov.suppresses_row
        except Exception as e:
            _warn("commission double-book suppression skipped", e)
        for r in exp_rows:
            sa = code2addr.get(_norm_store(r.get("store_code")), _norm_store(r.get("store_code")))
            sk = (r.get("source_key") or "").strip()
            # The expense-side copy of a commission this statement already books on `rep_comm`.
            # Skipped entirely rather than booked at $0.00 — a zero would read as a measurement.
            # What was removed, and what `rep_comm` books in its place, is reported per store in
            # `_comm_plan` and summarised on the `rep_comm` line's note below.
            if _comm_suppresses(_comm_idx, r.get("expense_name"), resolve_store(sa) if sa else None):
                continue
            line_key, fallback_label = route_expense_line(sk)
            # ── OWNER RULING K2 (2026-08-10) — a HAND-ENTERED payroll row is authoritative too ──────
            # The old guard keyed ONLY on the producer token `payroll_gross`, so a tenant that types its
            # payroll into the expense sheet got the manual rows AND a StoreOps shifts×rate estimate on
            # top: luxelink July 2026 booked $145,358.27 of estimate beside $108,430.59 of manual
            # salaries, penny-identical per store for 8 of 20 stores. Same dollars, twice.
            #
            # A name listed in `payroll_expense_names` now (a) makes payroll AUTHORITATIVE — suppressing
            # the estimate exactly as `payroll_gross` does — and (b) optionally re-routes to a payroll
            # OPEX line. With no route configured the row stays on `store_opex`, so the ONLY figure that
            # moves is the suppressed estimate. Net income is identical whichever line holds it.
            #
            # Ordering: an explicit producer `source_key` always wins. This clause is for MANUAL rows,
            # and it can only ever apply to a row that would otherwise have gone to `store_opex`.
            #
            # The amount must be NON-ZERO. Suppression is triggered by a real payroll figure existing
            # for the period, and a $0.00 placeholder row is not one — without this guard a tenant that
            # pre-creates its expense rows at zero would zero out `wages` AND lose the estimate,
            # overstating net income by the entire payroll. A NEGATIVE row (a correction) still counts:
            # money was keyed by hand either way. This matches the settings-card wording exactly —
            # "when any of them has an amount for a month".
            ename = (r.get("expense_name") or "").strip()
            is_manual_payroll = bool(
                payroll_names and not sk and ename and ename.lower() in payroll_names
                and safe_float(r.get("amount")))
            # ── THE TYPED ROW IS REFERENCE, NOT THE BOOK (owner ruling 2026-11-16) ───────────────
            # *"the typer paytol was only for reference take it out, only use that if the store is
            # not running payroll"*. Under this tenant's authority the Payroll Report's own figure
            # books, so the typed row for a MEASURED store stops booking — skipped entirely rather
            # than booked at $0.00, which would read as a measurement. A store the Payroll Report
            # did NOT measure is exactly the case the owner kept the typed figure for, and
            # `measured_fill` never supersedes one: its row books on, unchanged.
            # The DECISION is the plan's, never re-derived here, and the same plan the Gross Profit
            # report reads — so the two surfaces cannot drop different dollars.
            # THE PLAN'S OWN KEY SPACE — `measured_fill` was handed `code -> code2addr.get(...)`,
            # which is exactly what `sa` is, so the test is made in the space the decision was made
            # in. Resolving it further here would be the second key space §ACCOUNT-03 exists to
            # stop. WHICH rows count is `labour_coverage.superseded_row`, not a rule restated here.
            if _fill_plan and _lcov_mod().superseded_row(
                    _fill_plan, expense_name=ename, source_key=sk,
                    key=((str(sa).strip() or None) if sa else None)):
                continue
            if is_manual_payroll:
                # AUTHORITATIVE regardless of which line it books to — the point is that a real,
                # tenant-entered payroll figure exists for this period, so the estimate must not be
                # added on top of it.
                has_payroll_gross = True
                routed = payroll_routes.get(ename.lower())
                if routed:
                    line_key = routed
                    fallback_label = "Payroll"
            if line_key == "wages":
                # A row the PRODUCER sent (`payroll_gross`) is one exact figure, not a breakdown, so
                # it carries no drill label — unchanged. A MANUAL row routed here by the labour
                # vocabulary (owner report 2026-10-07) does carry its own name, so the salary line
                # drills to the rows behind it ("Employee Salaries", "Owner / Mgmt Salaries") instead
                # of being an unexplained total. Same rule as every other line: the drill row IS the
                # expense_name the tenant typed.
                add("wages", sa, r.get("amount"),
                    detail_label=((r.get("expense_name") or "").strip() or None) if not sk else None)
                # ONLY an authoritative exact-gross key suppresses the shifts×rate fallback.
                if sk in _WAGES_AUTHORITATIVE_KEYS:
                    has_payroll_gross = True
            else:
                # Drill label = the row's own expense_name (the tenant's category name for a closing
                # expense, 'Additional Payroll' for the payroll excess), falling back to the route's
                # default only when the producer sent none. store_opex's fallback is the historical
                # "Expense", so manual rows are byte-identical.
                label = (r.get("expense_name") or "").strip() or fallback_label
                add(line_key, sa, r.get("amount"), detail_label=label)
    except Exception:
        pass

    # ── THE SWAP, stated on the line that won (owner decision 2026-09-08) ─────────────────────────
    # A bottom line that moved with no explanation is the thing this house does not ship. When
    # commission expense rows stop booking, the `rep_comm` line says HOW MUCH left `store_opex` and
    # how much it books in their place — two figures, never one, because they are NOT equal (a flat
    # per-store expense against the real payout). Any store whose row was KEPT because rep
    # commission could not replace it is named in the same sentence, with its dollars.
    # Reuses ruling K3(b)'s `note` passthrough (`engine._assemble`) — the same honesty channel the
    # wages line and the declared-zero device-cost line already speak through, not a third one.
    # The per-store table is NOT attached here: the GP payload's `labour_commission_suppressed`
    # already serves it from this same plan, and a nested dict on an inputs line would ride into
    # every snapshot for no gain (the same call made for the labour-coverage report below).
    try:
        if _comm_plan and _comm_plan.get("note"):
            L["rep_comm"]["note"] = _comm_plan["note"]
    except Exception as e:
        _warn("commission suppression note skipped", e)

    # Gross Payroll — reuses the `wages` line. AUTHORITATIVE source = the payroll_gross system line
    # (the EXACT gross paid to employees, pushed by mod-people) booked just above. Only FALL BACK to the
    # StoreOps shifts×rate ESTIMATE when NO payroll_gross line exists — booking BOTH double-counts the
    # gross. Relabel to "Gross Payroll" when the exact figure is present; keep "Wages / hourly payroll"
    # (byte-identical) for the estimate so a tenant without the payroll job is unchanged from today.
    # `has_payroll_gross` now means "an AUTHORITATIVE payroll figure exists for this period", from
    # either the `payroll_gross` producer token or a tenant-configured manual payroll name (K2).
    #
    # ── PER-STORE AUTHORITY (mig 994, owner directive 2026-09-08) ──────────────────────────────
    # "if we have the actual hours then the salary is based on actual hours, if not then the salary
    # is based on scheduled hours for that month". That rule is per STORE per MONTH, but the flag
    # above is one boolean for the whole org: the moment ONE store had an entered payroll figure,
    # every OTHER store's estimate was suppressed too and booked $0.00 — a silent zero that reads
    # exactly like "this store paid nobody". Live LuxeLink July 2026: three of twenty stores have no
    # employee-salary row at all, so their labour cost is simply missing from the P&L.
    #
    # `payroll_authority_grain` = 'org' (HOUSE DEFAULT, byte-identical to every statement computed
    # before this) or 'store'. Under 'store' a store's own entered figure suppresses only ITS OWN
    # estimate; a store with none falls back to its hours exactly as an org with no payroll rows at
    # all always has. The COMPANY-WIDE estimate cell (an employee attributable to no store) is
    # deliberately NOT booked in the mixed case: it cannot be proven absent from the entered store
    # figures, and booking a dollar we cannot prove is un-duplicated is worse than reporting it.
    _est_added, _est_skipped_cw = {}, 0.0
    if _fill_plan is not None:
        # The COMPANY-WIDE cell (an employee attributable to no store) carries no key, so the plan
        # never holds it, and the rule it books under is unchanged: booked only where NO entered
        # payroll figure exists anywhere this period — otherwise it cannot be shown to be absent from
        # the entered store figures, and it is REPORTED on the note (`_est_skipped_cw`) instead.
        _cw = _fill_plan["unattributed_amount"]
        for st, amt in (_fill_plan["fill"] or {}).items():
            add("wages", st, amt)
            if has_payroll_gross:
                _est_added[st] = amt        # this line MIXES entered payroll with an estimate
        if has_payroll_gross:
            _est_skipped_cw = _cw
        elif _cw:
            add("wages", None, _cw)
    if has_payroll_gross:
        # Only relabel when the line actually carries money. Under ruling K2's default presentation the
        # authoritative salaries stay on `store_opex`, so `wages` is legitimately $0.00 — calling an
        # empty line "Gross Payroll" would be a lie, and `auto` lines render even at zero.
        # A line that MIXES entered figures with hours estimates is not an exact gross either, so it
        # keeps the estimate label and says so in its note.
        if (L["wages"]["by_store"] or L["wages"]["company_wide"]) and not _est_added:
            L["wages"]["label"] = "Gross Payroll"

    # ── SILENT ZERO GUARD on the salary line (owner directive 2026-09-08) ──────────────────────
    # Three states, never two: MEASURED, genuinely zero, and NOT MEASURED. A store with no payroll
    # figure and no hours on either column must not render $0.00 as though somebody had counted it,
    # and a month showing the PREVIOUS month's carried rows must say whose dollars they are. Reuses
    # ruling K3(b)'s `note` passthrough (`engine._assemble`) — the same channel the declared-zero
    # device-cost line already speaks through, so there is one honesty mechanism, not two. This
    # block moves NO figure; if it fails entirely the statement is byte-identical.
    try:
        _lcov = _lcov_mod()
        _cov_stores = (client.schema("storeops").table("stores").select("store_code,is_active")
                       .eq("org_id", org_id).limit(50000).execute().data) or []
        _cov_shifts = _lcov.load_shift_hours(client, org_id, period)
        # THE PUNCH EVIDENCE + THE INTERLOCK (owner directive 2026-10-12, §14y) — the SAME one read
        # `wages_by_store` above used, so the note and the money cannot disagree about what was
        # measured. DISPLAY-ONLY here: this block still moves no figure.
        _cov_ev = _lcov.load_hours_evidence(client, org_id, period, _cov_shifts) or {}
        # ENTERED vs MEASURED (owner report 2026-11-12, §ACCOUNT-02). An entered payroll row
        # SUPPRESSES this estimate, so the two figures can diverge without limit and no surface said
        # so: LuxeLink October booked $54,044.69 against $105,109.69 measurable. The measurement is
        # the one `_wage_cells` above already holds — re-read ONLY on the org-grain authoritative
        # path, which never needed it to book. A refusal stays a refusal: `None` is handed over and
        # the comparison reports that it was not checked, never a $0.00 agreement.
        _measured_by_key = None
        if _wage_cells is None and not _wage_verdict.get("note"):
            try:
                _wage_cells = wages_by_store(client, org_id, period)
            except Exception as e:
                _warn("entered-vs-measured salary check skipped — no measurement", e)
        if _wage_cells is not None:
            _measured_by_key = {}
            for _mk, _mv in _wage_cells.items():
                _rk = resolve_store(_norm_store(_mk)) if _mk else None
                if not _rk:
                    continue                    # company-wide pay pairs with no store's entry
                _measured_by_key[_rk] = round(_measured_by_key.get(_rk, 0.0) + safe_float(_mv), 2)
        _cov = _lcov.labour_coverage(
            [s.get("store_code") for s in _cov_stores], exp_rows, _cov_shifts,
            acct_cfg.get("payroll_expense_names_list") or [], period,
            carried_from=_exp_carried_from,
            active_codes=[s.get("store_code") for s in _cov_stores
                          if s.get("is_active") is not False],
            hours_basis_cfg=_cov_ev.get("cfg"), evidence=_cov_ev.get("evidence"),
            hours_interlock=_cov_ev.get("interlock"),
            measured_by_code=_measured_by_key,
            # The P&L books its store lines by canonical ADDRESS, so the entered rows are folded
            # into that space with the SAME key_of this function books with (§ACCOUNT-01's one fold)
            # rather than a second spelling of it.
            measured_key_of=lambda c: resolve_store(code2addr.get(_norm_store(c), _norm_store(c))),
            # WHICH SOURCE WON, so the banner's sentence runs the same way as the booking it
            # describes (§ACCOUNT-06). The report still moves no figure.
            authority=acct_cfg.get("payroll_authority_source"))
        # Only the NOTE is attached to the line. The full per-store coverage report is served by the
        # GP payload (`labour_coverage`), which is where a reader drills; putting a nested dict on an
        # inputs line would ride into every snapshot for no gain.
        _bits = [b for b in (_cov.get("note"),) if b]
        if _wage_verdict.get("note"):
            # REPORTED, NOT HIDDEN (CLAUDE.md: a defect found in live data is reported, never
            # "fixed" by writing code that hides it). The figure IS on this line — the owner ruled
            # on 2026-11-16 that it books — and the reader is told what it rests on, in the one
            # home's own sentence. A thin month is visible by name rather than absorbed.
            _bits.append(_wage_verdict["note"])
        if _est_added:
            _bits.append(
                f"{len(_est_added)} store(s) with no payroll figure of their own are shown at their "
                f"hours (actual where clocked, otherwise scheduled), so this line MIXES entered "
                f"payroll with an estimate.")
        if _est_skipped_cw:
            _bits.append(
                f"${_est_skipped_cw:,.2f} of salaried pay could not be attributed to any store and is "
                f"NOT booked here — it cannot be shown to be absent from the entered store figures. "
                f"Set a home store for those employees to place it.")
        if _bits:
            L["wages"]["note"] = " ".join(_bits)
    except Exception as e:
        _warn("labour coverage note skipped", e)

    # ── THE OVERHEAD BOX (owner directive 2026-09-09) ─────────────────────────────────────────────
    # "All employees who are salaried and not attached to stores like the DM and market manager
    # shoudl have thier won seaprat line and thier salary will be divided amongs he store they
    # handle … simialry thier commission will also be a seaprate line item."
    #
    # Such a person is exactly the one the payroll producer can only key as company-wide, and the
    # store-grain block above deliberately does NOT book a company-wide cell (`_est_skipped_cw`) —
    # so today their pay lands nowhere at all. This block gives it a home, at STORE grain, on its
    # own two lines. It derives NO dollar of pay: the salary conversion is the same
    # `monthly_salary_equivalent` the wages estimate uses, and the commission is whatever
    # `commcalc.management_incentive_payout` already decided (§9). The spread itself lives in
    # `storeops/overhead_allocation.py` (pure; proof harness_overhead_allocation.py).
    #
    # BYTE-IDENTICAL BY DEFAULT: `overhead_config` is NULL for every org, `resolve_config` reads
    # that as mode='off', `gather` returns a skipped shell, both lines stay empty and `auto_opt`
    # drops them. Nothing about any existing statement moves until an owner opts in.
    #
    # COMPANY IS THE SUM OF STORES: every cell added here is a STORE cell. There is no
    # `add("overhead_wages", None, …)` anywhere, and a person whose covered stores cannot be
    # resolved is REPORTED on the note with their dollars rather than booked company-wide.
    try:
        from app.modules.storeops import overhead_allocation as _oa
        _ovh_cfg = _oa.resolve_config(acct_cfg.get("overhead_config"))
        if _ovh_cfg["mode"] == "derive":
            _ovh = _oa.gather(client, org_id, period, _ovh_cfg,
                              code_to_key=lambda c: resolve_store(code2addr.get(_norm_store(c),
                                                                               _norm_store(c))))
            if not _ovh.get("skipped"):
                for _st, _amt in (_ovh.get("wages_by_store") or {}).items():
                    add("overhead_wages", _st, _amt)
                for _st, _amt in (_ovh.get("commission_by_store") or {}).items():
                    add("overhead_comm", _st, _amt)
                L["overhead_wages"]["label"] = _ovh_cfg["wages_label"]
                L["overhead_comm"]["label"] = _ovh_cfg["commission_label"]
                # ── ONE LINE PER ORG LEVEL (owner ask 2026-11-13) ─────────────────────────────
                # "add a line in the expenses with the name dm salary and rm salary or mm salary ,
                # if we add another level the expense report should automatically add they level
                # and then divide the salary based on the people who report to them"
                #
                # The lines, their keys and their LABELS all come from `overhead_allocation`, which
                # read them from THIS org's `storeops.org_levels`. Nothing here knows a level name,
                # and no list of level names exists for it to fall back to — an org that declares
                # none books exactly the one combined line it books today and the note says why.
                #
                # THE SAME CELLS, GROUPED. `wages_by_store` above is replaced, not supplemented:
                # each dollar moves from the combined line onto its level's line, so the opex
                # subtotal and net income do not move by one cent. The combined line keeps only the
                # people whose level could not be identified.
                _lv = _ovh.get("levels") or {}
                _lv_rows = _oa.level_spec_rows(_lv.get("lines"))
                if _lv_rows:
                    L["overhead_wages"]["by_store"] = {}
                    for _st, _amt in (_lv.get("combined_by_store") or {}).items():
                        add("overhead_wages", _st, _amt)
                    for _row, _line in zip(_lv_rows, _lv.get("lines") or []):
                        L.setdefault(_row[0], {"by_store": {}, "company_wide": 0.0, "detail": {},
                                               "detail_by_store": {}, "detail_company_wide": {}})
                        L[_row[0]]["label"] = _row[1]
                        for _st, _amt in (_line.get("by_store") or {}).items():
                            add(_row[0], _st, _amt)
                    L.setdefault(DYNAMIC_PL_SPEC, []).extend(_lv_rows)
                # The gap between what the roster explains and what the tenant already types in by
                # hand. REPORTED on the line, never acted on: the manual rows are the larger and
                # more complete figure, so suppressing them on the strength of a smaller derived
                # number would delete real cost and book nothing back.
                _recon = _oa.reconcile_manual(
                    _ovh.get("wages_by_store") or {}, exp_rows, _ovh_cfg,
                    key_of=lambda c: resolve_store(code2addr.get(_norm_store(c), _norm_store(c))))
                _n = _oa.line_note(_ovh, _recon)
                if _n:
                    # THE NOTE MUST RIDE A LINE THAT RENDERS. `overhead_wages` is `auto_opt`, so once
                    # the per-level lines carry every dollar the combined line is DROPPED by
                    # `engine._assemble` — and the note went with it, taking the manual-gap report and
                    # the unallocated-pay report with it exactly when they are hardest to notice
                    # missing. It is attached to the combined line when that line still books, and
                    # otherwise to the FIRST per-level line, which is the one the box reads from.
                    _note_key = ("overhead_wages" if (L["overhead_wages"].get("by_store")
                                                      or L["overhead_wages"].get("company_wide"))
                                 else (_lv_rows[0][0] if _lv_rows else "overhead_wages"))
                    L[_note_key]["note"] = _n
    except Exception as e:
        _warn("overhead allocation skipped", e)

    # #6 inter-store borrowings (auto*, migration 018) — receivable/payable. Degrade to 0 if absent.
    # BUG FIX 2026-08-10 (formula book §F #7): this select asked for `from_store,to_store,amount,repaid`
    # and THREE of those four columns do not exist. The real schema is
    #   id, org_id, borrower_store, lender_store, market, amount, borrowed_date, note, created_at
    # — there is no `repaid` column at all. Every call therefore raised and was swallowed by the bare
    # `except: pass` below, pinning BOTH inter-store lines at $0 for every tenant, forever. The table is
    # empty today so no figure moves; without this fix the lines would have stayed silently dead the
    # moment a borrowing was entered. With no `repaid` column the outstanding amount IS `amount`
    # (settlement is recorded by deleting the row); if a repayment column is added later, subtract it
    # here. The exception is now LOGGED instead of silently swallowed so the next schema drift is loud.
    try:
        bor = _fetch_all(client, "store_borrowings",
                         "borrower_store,lender_store,amount", {"org_id": org_id})
        for r in bor:
            amt = safe_float(r.get("amount"))
            if amt <= 0:
                continue
            add("inter_store_recv", _norm_store(r.get("lender_store")), amt)    # lender is owed
            add("inter_store_pay", _norm_store(r.get("borrower_store")), amt)   # borrower owes
    except Exception as e:
        _warn("store_borrowings inter-store lines skipped", e)

    # Inventory value — real-time on-hand $ value from the b2bsoft Inventory Aging sweep,
    # EDITABLE. Overrides the asset_ledger-derived inventory line above on a per-store basis:
    # manual_value (a hand-entered correction) wins over swept_value. Stores with no
    # inventory_value row keep the asset_ledger fallback so coverage never regresses.
    # Degrades silently (keeps the asset_ledger value) if migration 026 hasn't been run.
    try:
        for r in _fetch_all(client, "inventory_value", "store,swept_value,manual_value",
                            {"org_id": org_id}):
            st = resolve_store(_norm_store(r.get("store")))
            if not st:
                continue
            mv, sv = r.get("manual_value"), r.get("swept_value")
            eff = mv if mv is not None else sv
            if eff is None:
                continue
            L["inventory"]["by_store"][st] = round(safe_float(eff), 2)
    except Exception:
        pass

    # ── bill-pay pass-through carve-out (mig 939, owner directive 2026-09-02 item 5) ────────────
    # The reps' declared ePay/VidaPay split on the daily closing sheet (epay_on_cash +
    # epay_on_credit; the DM's VERIFIED correction winning at store-day grain) books the matched
    # ± pass-through pair — collected volume visible, net income untouched. presentation 'off'
    # (house default) books nothing; classification + config are PURE in account/billpay_pl.py.
    try:
        from app.modules.account import billpay_pl as _billpay_pl
        _bp_cfg = _billpay_pl.load_config(client, org_id)
        if _bp_cfg["presentation"] == "carveout":
            _bp_rows = _fetch_all(client, "daily_closing",
                                  "store_code,close_date,epay_on_cash,epay_on_credit",
                                  {"org_id": org_id, "period": period_keys})
            _bp_vers = {}
            try:
                _bp_days = sorted({str(r.get("close_date") or "")[:10] for r in _bp_rows
                                   if r.get("close_date")})
                if _bp_days:
                    for v in _fetch_all(client, "daily_closing_verification",
                                        "store_code,close_date,verified,dm_epay_cash,dm_epay_cc",
                                        {"org_id": org_id, "close_date": _bp_days}):
                        _bp_vers[(v.get("store_code"), str(v.get("close_date"))[:10])] = v
            except Exception as _bpe:
                _warn("bill-pay carve-out verification overlay skipped", _bpe)
            _bp_cells, _bp_meta = _billpay_pl.billpay_cells(_bp_rows, _bp_vers)
            _bp_bookings, _bp_label = _billpay_pl.billpay_bookings(_bp_cells, _bp_cfg)
            for _key, _st, _amt, _detail in _bp_bookings:
                add(_key, resolve_store(_st) or _st, _amt, detail_label=_detail)
            if _bp_label and (L[_billpay_pl.OFFSET_KEY]["by_store"]
                              or L[_billpay_pl.OFFSET_KEY]["company_wide"]):
                L[_billpay_pl.OFFSET_KEY]["label"] = _bp_label
    except Exception as e:
        _warn("bill-pay pass-through carve-out skipped", e)

    # ── THE CARRIER-DOLLAR SIDE ENTRIES (owner 2026-10-08) — see `is_side_entry` ─────────────────
    # Neither of these is a P&L line: `engine._assemble` builds the statement from PL_SPEC, so a
    # `_`-prefixed entry rides alongside as evidence. They exist because a classified figure must be
    # able to say what it rests on, and a de-recognised claim must stay VISIBLE.
    #
    #   `_carrier_class_coverage` — every carrier dollar by component and by BASIS, the inferred
    #     dollars named with the earlier-period declaration each inference came from, the undeclared
    #     dollars named per payment type, what the keyword ladder alone would have said, and
    #     `balances`. An org that declares its whole vocabulary shows `undeclared_total` 0.00.
    #   `_distributor_reimb_claim` — the distributor's reimbursement claim for the period, per store,
    #     beside what the carrier actually paid, with the difference named. Under
    #     `device_reimb_source='carrier_paid'` the claim books no revenue, so this entry is the only
    #     place it appears and dropping it would be exactly the silent loss this is here to prevent.
    if _cc_tally is not None:
        L["_carrier_class_coverage"] = dict(_cc_tally, by_store={}, company_wide=0.0)
    if _dist_claim["rows"] or _dist_claim["claim_company_wide"] or _dist_claim["claim_by_store"]:
        _carrier_paid = 0.0
        _carrier_paid_by_store = {}
        if _cc_tally is not None:
            # WHICH component is the device-financing side, and where it books, are §58's own
            # facts — asked, never spelled here (§69).
            _reimb_line = None
            try:
                _reimb_line = _cdc.device_reimb_line(
                    (_cdc_cfg or {}).get("component_lines"), "carrier_comm")
            except Exception:
                _reimb_line = None
            for _c in _cc_tally.get("by_component") or ():
                if _c.get("component") == _cdc.DEVICE_FINANCING_COMPONENT:
                    _carrier_paid = _c.get("amount") or 0.0
            if _reimb_line and _reimb_line != "carrier_comm" and _reimb_line in L:
                _carrier_paid_by_store = dict(L[_reimb_line].get("by_store") or {})
        _claim_total = round(_dist_claim["claim_company_wide"]
                             + sum(_dist_claim["claim_by_store"].values()), 2)
        _dist_claim.update({
            "claim_total": _claim_total,
            "carrier_paid_total": round(_carrier_paid, 2),
            "difference": round(_claim_total - _carrier_paid, 2),
            "carrier_paid_by_store": _carrier_paid_by_store,
            "status": "booked_as_revenue" if _dist_claim["books_revenue"] else "held_unreconciled",
            "note": ("The distributor's reimbursement figure is a CLAIM about the money the carrier "
                     "paid, not a second receipt, so it books no revenue. A positive difference is "
                     "money the distributor says was paid that the carrier statement does not show "
                     "— a receivable or an exception to chase, never income. Reconciling it line by "
                     "line, and flagging it, is a separate mechanism and deliberately not done here."
                     if not _dist_claim["books_revenue"] else
                     "This org's distributor ledger is its receipt of record "
                     "(device_reimb_source='distributor_claim'), so the claim books revenue as it "
                     "always has."),
        })
        L["_distributor_reimb_claim"] = _dist_claim
    # THE LABEL MUST STOP NAMING THE WRONG PAYER. PL_SPEC's label of record says "(Distributor)",
    # which was true while the line carried the distributor's claim and is false once it carries
    # what the carrier paid. This is the SAME `label` passthrough `engine._assemble` already honours
    # for 'Gross Payroll' and the bill-pay offset — set only in this case, so every other org and
    # every other line is byte-identical, and overridable per org by `pl_line_labels` (applied after
    # this, so the owner's word always wins).
    try:
        _reimb_dest = None
        if _cdc is not None:
            _reimb_dest = _cdc.device_reimb_line(
                (_cdc_cfg or {}).get("component_lines"), "carrier_comm")
        if (_reimb_dest and _reimb_dest != "carrier_comm" and _reimb_dest in L
                and not _dist_claim["books_revenue"]):
            L[_reimb_dest]["label"] = "Device-financing reimbursements (carrier-paid)"
    except Exception:
        pass

    # ── per-org P&L/BS line labels (mig 314, owner spec 2026-09-02: "it should say Residual on
    # Total side and Mi on boost side") — the SAME `label` passthrough engine._assemble already
    # honours for 'Gross Payroll'. Config, never code: luxelink's row sets
    # {"mi_income": "Residual"}; an org with no labels (every Boost tenant) is byte-identical.
    # Applied LAST so a data-driven relabel ('Gross Payroll') composes: config wins if both set a
    # key, which is the point — the owner picked the word.
    try:
        if _msp is not None and _ma314_cfg:
            _msp.apply_line_labels(L, _ma314_cfg.get("line_labels"))
    except Exception as e:
        _warn("mig-314 line-label override skipped", e)

    # ── IS THIS LINE'S FEED AS DEEP AS THE PERIOD? (owner report 2026-11-30, index §77) ──────────
    # The fourth case beside the declared zero. `honest_zero` says a $0.00 was DECLARED; the §70
    # passthrough says a figure MOVED; `unpriced_handsets_note` says a cost is short by handsets
    # nothing could price. None of them could say *this amount covers only part of this period*, so
    # November 2026 rendered 18 days of device cost against 27 days of the reimbursement revenue it
    # pays for and read as a $207,645.25 profit.
    #
    # DISPLAY ONLY — NOT ONE NUMBER MOVES. The rule (`feed_day_coverage.period_depth`) reads no
    # dollar, and this block only APPENDS to the existing `note` passthrough and writes `meta`, the
    # same two channels the three cases above use. `_feed_period_coverage` is a `_`-prefixed SIDE
    # ENTRY with empty `by_store` / `company_wide`, because `engine.compute_and_store` walks
    # `ln["by_store"]` over every value of L and dollars under those keys would be bookable.
    try:
        from app.modules.commcalc import feed_day_coverage as _fdc
        _depths = feed_line_depths(client, org_id, period, _basis.get("basis"),
                                   (_cdc_cfg or {}).get("device_reimb_source"))
        _cov = _fdc.period_depth(period, _depths)
        for _k in _cov["short"]:
            if _k not in L:
                continue
            _line_note = _fdc.line_depth_note(_k, _cov["lines"][_k], _cov["horizon"], _cov["basis"])
            if not _line_note:
                continue
            # APPENDED, never replacing: a declared zero, a restatement and an incomplete feed are
            # separate facts and more than one can be true of the same line at once.
            L[_k]["note"] = ((L[_k].get("note") or "") + " " + _line_note).strip()
            L[_k]["meta"] = {**(L[_k].get("meta") or {}), "feed_coverage": _cov["lines"][_k]}
        L["_feed_period_coverage"] = dict(_cov, by_store={}, company_wide=0.0)
    except Exception as e:
        _warn("feed-depth coverage skipped — every line keeps its figure and says nothing", e)

    return L
