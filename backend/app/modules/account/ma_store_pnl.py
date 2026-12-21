"""MA/VidaPay → P&L STORE ATTRIBUTION + line-label config (owner spec 2026-09-02, mig 314).

The owner's words, verbatim: "it shows company wide vida commission, it should show store wise
commission for all M1 thru M12, also it should say Residual on Total side and Mi on boost side,
there is no numbers for the residual in the p&l on the luxelink side, mdf should capture the market
spiff of $1000/$500 per store if it is part of any of the commission report on the total side,
rebates and phone cost are not being captured per store, none of these are hard coded, they should
be as a part of the design".

WHAT WAS WRONG (measured, luxelink August 2026)
-----------------------------------------------
Every MA dollar in `coa.build_inputs` was booked COMPANY-WIDE (store=None): residual $28,370.84,
merchant discount $14,421.56, spiffs $7,521.85, rebates −$71,512.83. `engine._scoped` shows
company-wide money ONLY in the Consolidated scope, so the company:"Luxlink Wireless" and every
per-store P&L read $0.00 on all of them — that is the "no numbers for the residual on the luxelink
side" and the "company wide vida commission" in one root cause.

THE MAP THE OLD CODE SAID DIDN'T EXIST — DOES
---------------------------------------------
`device_cogs.py`'s docstring ruled per-store MA money out "until account_id → store_address is
mapped". It is mapped, in the dealer's own data: `raw_ma_fulfillment` carries BOTH the processor
account (`tspid`) and the store's `business_address` on every order row. Measured on luxelink
(all periods): 19 distinct tspids, ZERO ambiguous, covering 13/13 `raw_ma_daily_tx.account_id`s and
17/18 `raw_ma_commission.merchant_account_id`s (170405 has no fulfillment row → stays company-wide,
honest). A per-org override table (`commcalc.ma_account_store_map`, mig 314) wins over the derived
map so the owner can pin the stragglers; addresses run through coa's `store_resolver` so spellings
("4640a" vs "4640-A", "21880" vs "218-80") collapse onto the canonical store.

CONFIG, NEVER CODE (RULE TWO — mig 314 columns on commcalc.commission_org_config)
---------------------------------------------------------------------------------
  pl_ma_store_attribution   bool   — master switch; FALSE/absent ⇒ every org byte-identical to
                                     today (all MA money company-wide).
  pl_ma_month_spiff_source  text   — 'commission_sheet' (default, today's behaviour: book
                                     raw_ma_commission.spiff_m1..m6 at the ACTIVATION month) or
                                     'daily_tx' (cash basis: book the raw_ma_daily_tx month-spiff
                                     rows in the month PAID, M1..M12+ via the shared
                                     commission_ledger.month_leg_of resolver, and STOP booking
                                     the sheet's spiff columns so the same dollar can never book at
                                     both the activation month and the cash month).
  pl_ma_spiff_order_types   jsonb  — which daily-tx order_type families are month spiffs. THE ORG'S
                                     OWN WORDS: there is no house default behind it in code
                                     (directive 2026-10-30), so a caller that has not asked this
                                     org identifies nothing and SAYS SO. Only read when some rung
                                     is sourced from the cash feed. Mig 314 still writes the
                                     column's DB default on a new row; the code adds nothing.
  pl_mdf_product_tokens     jsonb  — product_name tokens whose rows book to the `mdf_income` P&L
                                     line (default [] = line never materialises; luxelink seeds
                                     ['premium store spiff'] — the $1,000-per-store market spiff
                                     rows on the Total side).
  pl_line_labels            jsonb  — per-org DISPLAY label per P&L/BS line key (the mechanism
                                     `engine._assemble` already honours via inputs[key]['label'],
                                     same as the "Gross Payroll" relabel). luxelink seeds
                                     {"mi_income": "Residual"}; Boost keeps "MI residual income".

EVERY function that decides where a dollar books is PURE (rows + resolved config in, bookings out)
— proof: backend/harness_ma_store_pnl.py. Money columns stay guarded: only `merchant_discount` and
`retail_cost` are read as money off raw_ma_daily_tx (residual_subs.assert_money_columns), and the
comm-sheet components are the audited `_MA_COMPONENTS`. A retail_cost books AT MOST ONCE per row
(precedence residual → MDF → month-spiff); merchant_discount is separate money and always books.
"""
from app.modules.commcalc.calculator import safe_float
from app.modules.commcalc.commission_ledger import month_leg_of, LEG_LABELS as _LEG_LABELS
from app.modules.account import residual_subs as _rs
# The platform's ONE home for the month-of-life rung convention and the three leg
# buckets (§4a.2). Imported module-wide because the month-of-life SPLIT of a commission
# line below is decided by `bucket_for_leg` and keyed by `ladder_key` — never by a local
# rule, and never by a month count.
from app.modules.commcalc import commission_legs as _legs
from app.core import column_tolerant as _ct      # the ONE reading rule for a config row (§4b.1)
# WHICH COLUMN NAMES THE DEALER ACCOUNT on each master-agent feed. Dereferenced, never spelled here:
# the three spellings used to be hand-written once per booking function below, and the takeover
# evaluation needed the same answer to split a prospect's uploads by store. One fact, one home.
from app.modules.commcalc.data_lineage_registry import (store_account_column as _store_col,
                                                        MA_DAILY_TX as _MA_DAILY_TX_TABLE)

# ── comm-sheet component → P&L head (moved verbatim from coa.build_inputs' inline map so the pure
# booking function below is the ONE place the routing lives; coa imports it). Owner rulings
# 2026-08-10 (component re-filing) and K1 (rebate = contra-COGS, sign −1) unchanged.
MA_COMMISSION_HEADS = {
    "rebate":             ("device_rebate",    -1),
    "device_margin":      ("ma_device_margin",  1),
    "fees_margin":        ("fee_income",        1),
    "consumer_financing": ("financing_income",  1),
    "consumer_margin":    ("ma_device_margin",  1),
    "spiff_m1": ("carrier_comm", 1), "spiff_m2": ("carrier_comm", 1),
    "spiff_m3": ("carrier_comm", 1), "spiff_m4": ("carrier_comm", 1),
    "spiff_m5": ("carrier_comm", 1), "spiff_m6": ("carrier_comm", 1),
}
MA_HEAD_DETAIL = {"carrier_comm": "SPIFF / bounty",
                  "device_rebate": "Device purchase rebates (Distributor/MA)",
                  "rebate_income": "Device purchase rebates (Distributor/MA)"}
# ── mig 934 (owner report 2026-09-02: "rebate is coming in negative, it should be a positive
# number as it is coming in"). WHERE the rebate dollar presents, per org:
#   'contra_cogs' (house default, ruling K1 2026-08-10 unchanged) → `device_rebate`, booked
#       NEGATIVE inside COGS so it nets against Device cost;
#   'income' → `rebate_income` (PL_SPEC auto_opt revenue line), booked POSITIVE — money coming in
#       reads as a positive number. Net income AND gross profit are IDENTICAL either way (revenue
#       and COGS both move by the same amount); only the section subtotals move. Config, never
#       code: the routing is data-driven off the resolved org config, no tenant branch anywhere.
REBATE_ROUTES = {"contra_cogs": ("device_rebate", -1), "income": ("rebate_income", 1)}
# ── mig 996 (owner directive 2026-09-09: "what we need to book as profit in p&L is not the device
# rebate but it should be a seaprate set of columns which represent the device margin which is equal
# to selling price + device rebate - device cost"). See the DEVICE MARGIN section at the foot of
# this module for the block, its columns and the gross-profit identity.
DEVICE_MARGIN_ROUTES = ("off", "margin_block")
# ── mig 1013 (owner 2026-09-21: "p&l is not showing the commission received, it shows in the
# commission ledger but not populating the p&l - check platform wide not bandaid"). WHICH SOURCE books
# the P&L's commission lines, per org — the vocabulary lives HERE beside the other P&L source-of-truth
# switches; the resolution lives in account/ledger_pnl.resolve_source (the ONE resolver):
#   'feeds'             (house default) today's bookings from the feed tables — byte-identical;
#   'ledger'            book from commcalc.commission_ledger by bucket -> commission_bucket.pl_line_key,
#                       suppressing the commission-FEED bookings for the same lines (never both);
#   'ledger_else_feeds' per period: the ledger when it holds lines for the period, else the feeds.
COMMISSION_SOURCE_FEEDS, COMMISSION_SOURCE_LEDGER, COMMISSION_SOURCE_LEDGER_ELSE_FEEDS = (
    "feeds", "ledger", "ledger_else_feeds")
COMMISSION_SOURCES = (COMMISSION_SOURCE_FEEDS, COMMISSION_SOURCE_LEDGER, COMMISSION_SOURCE_LEDGER_ELSE_FEEDS)


def rebate_route(cfg):
    """PURE: (line_key, sign) the org's rebate dollars book with. Feed/ledger convention is
    unchanged — callers still compute `sign * -feed_value` (MA sheet, negative = paid to dealer)
    or `sign * ledger_amount * -1` equivalents — so 'contra_cogs' is byte-identical to pre-934
    and 'income' flips ONLY the rebate's line + sign, nothing else."""
    key = (cfg or {}).get("rebate_presentation") if isinstance(cfg, dict) else None
    return REBATE_ROUTES.get(key or "contra_cogs", REBATE_ROUTES["contra_cogs"])
# The comm-sheet spiff columns — suppressed when the org books month spiffs from the daily-tx cash
# rows instead ('daily_tx'), so one payment can never book at both the activation month (sheet
# column, back-filled by the monthly re-pull) and the cash month (MONTH-n tx row).
SPIFF_COMPONENTS = frozenset(c for c, (h, _s) in MA_COMMISSION_HEADS.items() if h == "carrier_comm")

MDF_LINE = "mdf_income"
_SPIFF_OTHER_DETAIL = "Spiff (other)"

# ── WHICH ORDER-TYPE FAMILIES ARE MONTH SPIFFS — THE ORG'S OWN WORDS, NEVER THE HOUSE'S ──────────
# OWNER DIRECTIVE 2026-10-30: *"all features should be for all tenanats"* — and the one place the
# house-default pattern is BANNED is a vocabulary a tenant DECLARES. This constant used to read
# `("PostPaid Additional Spiff",)`: one carrier's product wording, standing behind every caller that
# had not asked the org, which is the per-tenant code RULE TWO forbids wearing a default's hat. A
# POLICY (the sourcing switch, a rate, a window) still has a house default; a tenant's own words do
# not. Nothing declared means nothing identified, and the surface SAYS SO (`spiff_vocabulary_note`)
# rather than quietly reading another tenant's vocabulary and answering $0.00 with confidence.
#
# This is inert for the live estate and that is MEASURED, not assumed: every `commission_org_config`
# row carries its own `pl_ma_spiff_order_types` (mig 314 writes the column on every row), so the
# declaration is always read from the org. The empty tuple bites only where the row or the column
# cannot be reached at all — exactly the case that must not answer.
_SPIFF_ORDER_TYPES_DEFAULT = ()


def declared_spiff_order_types(cfg=None):
    """PURE — **THE ONE HOME**: the order-type families THIS ORG declares as month spiffs, lower-cased
    and deduplicated, or `frozenset()` when it has declared none.

    Every caller that needs to know whether a daily-transaction row is a month-spiff row asks HERE:
    `ma_tx_bookings` (the P&L), `ma_tx_coverage` (the "everything has a reason" read-out) and
    `commcalc/ma_store_money.group_spiffs` (the Commission Received breakout and the leg trend).
    There is no second copy and no literal to drift from."""
    return frozenset(str(t).strip().lower()
                     for t in ((cfg or {}).get("spiff_order_types") or ())
                     if str(t).strip())


def spiff_vocabulary_note(cfg=None):
    """PURE: the sentence a surface prints when this org states month-spiff money on the cash feed
    and has declared no order-type family to recognise it by — `None` when there is nothing to say.

    A feed read that identifies nothing looks exactly like a feed that sent nothing, which is how a
    whole rung family hides (§COMMCALC-49.10). So the absence is NAMED."""
    if BASIS_RECEIVED not in month_spiff_feeds_used(cfg):
        return None
    if declared_spiff_order_types(cfg):
        return None
    return ("This company states some month-of-life rungs on the daily-transaction feed but has "
            "declared no order-type family that names a month spiff, so NOTHING on that feed is "
            "identified as one. Declare the families in Settings -> P&L sources "
            "(commission_org_config.pl_ma_spiff_order_types) — nothing is assumed on its behalf.")

# ── WHICH FEED STATES WHICH RUNG — THE ONE HOME (owner decision 2026-10-16, mig 1087) ───────────
# Owner, 2026-10-16: *"something is wrong on teh m1 commmission it cannot be that low, jsut a rule
# of thumb , if the store does 100 activation and an mrc of 50, teh first month payout is 25, so the
# month shoudl have 2500 plus any spiff etc, recheck"* — and, on the decision that followed the
# measurement (index §COMMCALC-17): **"Earned first month"**, the first month reported on the
# commission SHEET (earned at activation) while the trailing months stay on the daily cash feed.
#
# THE CLASS, named rather than the instance: `pl_ma_month_spiff_source` (mig 314) answered "which
# feed is this org's month-spiff money" with ONE answer for ALL rungs, on the assumption that both
# feeds carry the same money at the same time. MEASURED, they do not — they are complementary by
# rung and lagged by rung: the sheet states the first month at activation and almost nothing else
# (Sep 2026: 410 of 482 rows carry `spiff_m1`, 26 carry any of `spiff_m2..m6`), the cash feed states
# the trailing months promptly and the first month RETROACTIVELY (cumulatively 60.8% of the earned
# first month, never above it — the same money with a lag). So a single-feed switch drops a whole
# rung whichever way it is set, and the right answer is unreachable under either (§COMMCALC-17.4).
#
# THE FIX IS THE QUESTION ITSELF: "which feed states this org's money" is only answerable PER RUNG,
# so that is the only form the question is asked in now. `month_spiff_source_for_rung` is the ONE
# home; the mig-314 scalar is its fallback, so an org that declares no per-rung sourcing gets its
# scalar for every rung and books byte-identically to before. No caller compares the switch to a
# feed name any more (locked by `harness_ma_income_one_home_guard.py` CHECK 2d).
#
# WHOLESALE, PER RUNG — and that is measured, not preferred. Of the 2,661 first-month cash rows,
# ZERO carry an `order_number` that appears as an `activation_order` on any of the 5,495 sheet rows:
# the carrier files a spiff payment under its own transaction number, so the two feeds cannot be
# matched row to row and no row-level de-duplication is possible (§COMMCALC-17.5, harness §G16-G17).
# A rung is therefore sourced from one feed and the OTHER feed's rows for that rung book NOTHING —
# which is what keeps the retroactive first-month cash from booking a second time.
#
# RULE TWO: no carrier, tenant, product or month COUNT appears here. The rung keys are the ladder
# and bucket vocabulary `commission_legs` already owns, and the map is a config row.
BASIS_EARNED = "commission_sheet"
BASIS_RECEIVED = "daily_tx"
# The two feeds a month-spiff rung can be stated on, named once. A value outside this tuple is a
# typo and is ignored (the org keeps its scalar) — a typo may never silently restate a P&L line.
MONTH_SPIFF_SOURCES = (BASIS_EARNED, BASIS_RECEIVED)
BASIS_LABELS = {
    BASIS_EARNED: "earned (activation month, from the MA commission sheet's spiff columns)",
    BASIS_RECEIVED: "received (cash month, from the daily-transaction rows)",
}
# What the BOOKED basis is called when the rungs do not share one feed. It is not a third feed: it
# is the honest name for "read the per-rung map", and `booked_basis` builds its label from the map
# so a surface can never spell the owner's policy in its own words.
BASIS_PER_RUNG = "per_rung"
# The key a per-rung map uses for "every rung not named above". Spelled once.
RUNG_SOURCE_DEFAULT_KEY = "default"


def month_spiff_rung_sources(cfg=None):
    """PURE: the org's declared {rung key: feed} map, normalised — `{}` when nothing is declared.

    Keys are the vocabulary `commission_legs` already owns, so no surface invents a second spelling
    of a rung: a LADDER key (`'1'`, `'2'`, … `'12'`, `'13'`…, or `ladder_key`'s unknown key), a
    BUCKET name (`'m1'` / `'trailing'` / `'unsplit'`), or `RUNG_SOURCE_DEFAULT_KEY`. A value that is
    not one of `MONTH_SPIFF_SOURCES` is dropped, never guessed — the rung then falls back exactly as
    if it had not been named, which is the same fail-to-the-scalar posture every other switch on
    this config row takes."""
    raw = (cfg or {}).get("month_spiff_source_by_rung")
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in raw.items():
        key = str(k or "").strip().lower()
        val = str(v or "").strip().lower()
        if key and val in MONTH_SPIFF_SOURCES:
            out[key] = val
    return out


def month_spiff_source_for_rung(cfg=None, leg_month=None, leg_cfg=None):
    """PURE — **THE ONE HOME**: which FEED states this month-of-life rung's commission for this org.

    Resolution, most specific first: the exact rung (`'1'`) → its bucket (`'m1'` / `'trailing'` /
    `'unsplit'`) → the map's `default` → the mig-314 scalar `month_spiff_source` → the house default.
    `leg_month=None` is a spiff row whose label states no month at all; it resolves through the
    `unsplit` bucket, never guessed into the first month.

    With no per-rung map this returns the scalar for EVERY rung, which is why switching the callers
    to it moved nothing: one feed for all rungs is the degenerate case of per-rung sourcing."""
    scalar = str((cfg or {}).get("month_spiff_source") or "").strip().lower()
    if scalar not in MONTH_SPIFF_SOURCES:
        scalar = BASIS_EARNED
    by_rung = month_spiff_rung_sources(cfg)
    if not by_rung:
        return scalar
    for key in (_legs.ladder_key(leg_month), _legs.bucket_for_leg(leg_month, leg_cfg),
                RUNG_SOURCE_DEFAULT_KEY):
        got = by_rung.get(str(key or "").strip().lower())
        if got:
            return got
    return scalar


def books_month_spiff_from(feed, cfg=None, leg_month=None, leg_cfg=None):
    """PURE: does THIS feed state THIS rung for this org? The predicate both booking functions ask.

    Exactly one feed answers yes for a given rung, which is the no-double-count invariant stated as
    code rather than as a comment: the sheet column books only when the rung is sourced from the
    sheet, and the cash row books only when it is sourced from the cash feed."""
    return month_spiff_source_for_rung(cfg, leg_month, leg_cfg) == feed


def month_spiff_feeds_used(cfg=None):
    """PURE: the feeds ANY rung of this org is sourced from — the gate a feed-wide read uses before
    it bothers classifying rows at all (`ma_tx_bookings`'s order-type families, mig 314, are only
    read when some rung is on the cash feed)."""
    by_rung = month_spiff_rung_sources(cfg)
    if not by_rung:
        return frozenset([month_spiff_source_for_rung(cfg)])
    return frozenset([month_spiff_source_for_rung(cfg)]) | frozenset(by_rung.values())


def booked_basis(cfg=None):
    """PURE: `(basis_key, basis_label)` — the name of the basis the org's books are on, for every
    surface that reports it. One feed for all rungs keeps that feed's own key and label, so a
    payload is byte-identical for an org that declared nothing; a per-rung org reads
    `BASIS_PER_RUNG` with the map spelled out in the label, built from `BASIS_LABELS` so no surface
    writes the owner's policy in its own words."""
    by_rung = month_spiff_rung_sources(cfg)
    feeds = month_spiff_feeds_used(cfg)
    if not by_rung or len(feeds) == 1:
        one = sorted(feeds)[0] if feeds else BASIS_EARNED
        return one, BASIS_LABELS.get(one, one)
    parts = ["%s: %s" % (k, BASIS_LABELS.get(v, v)) for k, v in sorted(by_rung.items())]
    parts.append("every other rung: %s" % BASIS_LABELS.get(month_spiff_source_for_rung(cfg),
                                                           month_spiff_source_for_rung(cfg)))
    return BASIS_PER_RUNG, "per month-of-life rung — " + "; ".join(parts)


def rung_source_gaps(cfg=None, feeds_present=None):
    """PURE: the declared rungs whose FEED supplied no rows at all for this period.

    `feeds_present` — `{feed: bool}`, the caller's own two row lists. Returns one entry per declared
    rung sourced from a feed that sent NOTHING, so a rung the org deliberately moved onto the other
    feed cannot read $0.00 in silence (§COMMCALC-16: a figure a feed did not send is not a zero).
    This REPORTS; it never falls back to the other feed, because the two feeds carry the same money
    at a lag and a silent fallback would double-count the rung across periods (§COMMCALC-17).
    `[]` for an org that declares no per-rung sourcing — there is then nothing to be absent."""
    by_rung = month_spiff_rung_sources(cfg)
    if not by_rung:
        return []
    present = {str(k): bool(v) for k, v in (feeds_present or {}).items()}
    out = []
    for key, feed in sorted(by_rung.items()):
        if present.get(feed, True):
            continue
        out.append({"rung": key, "feed": feed, "feed_label": BASIS_LABELS.get(feed, feed),
                    "reason": "this org states rung %s on the %s feed (mig 1087) and that feed "
                              "supplied no rows for this period — the rung is UNREPORTED here, "
                              "not zero" % (key, feed)})
    return out


def booked_month_ladder(earned, received, cfg=None, leg_cfg=None):
    """PURE: the month ladder the org's BOOKS carry, taken rung by rung from the feed that states it.

    `earned` / `received` are the two labelled read-outs (`ma_earned_month_ladder` /
    `ma_received_month_ladder`); this picks between them per rung instead of choosing one wholesale,
    which is what keeps "the ladder explains the Commission column" true under per-rung sourcing.
    With no per-rung map it returns the chosen read-out ITSELF (the same object), so every
    single-feed org's payload is byte-identical to before."""
    basis, label = booked_basis(cfg)
    if basis != BASIS_PER_RUNG:
        return received if basis == BASIS_RECEIVED else earned
    out = {"basis": basis, "basis_label": label, "months": {}, "total": 0.0, "by_store": {}}
    for feed, lad in ((BASIS_EARNED, earned or {}), (BASIS_RECEIVED, received or {})):
        for key, amt in (lad.get("months") or {}).items():
            if month_spiff_source_for_rung(cfg, _rung_of_key(key), leg_cfg) != feed:
                continue
            out["months"][key] = round(out["months"].get(key, 0.0) + amt, 2)
            out["total"] = round(out["total"] + amt, 2)
        for store, cell in (lad.get("by_store") or {}).items():
            per = out["by_store"].setdefault(store, {"months": {}, "total": 0.0})
            for key, amt in (cell.get("months") or {}).items():
                if month_spiff_source_for_rung(cfg, _rung_of_key(key), leg_cfg) != feed:
                    continue
                per["months"][key] = round(per["months"].get(key, 0.0) + amt, 2)
                per["total"] = round(per["total"] + amt, 2)
    return out


def _rung_of_key(ladder_key):
    """PURE: the month-of-life a ladder KEY names, or None for the unknown rung. The inverse of
    `commission_legs.ladder_key`, kept here next to its only caller: a ladder is keyed by string and
    the source question is asked by rung."""
    try:
        return int(ladder_key)
    except (TypeError, ValueError):
        return None

# ── THE MONTH-OF-LIFE SPLIT OF A COMMISSION LINE (owner ask 2026-10-16, index §COMMCALC-15) ──────
# Owner, verbatim: *"the first month and m2-m12 commission should sow the m2-m12 as a part of the
# p&l , if it sia part of teh p&l already then solit that category into two parts one whatever they
# ave righ tonw and the m2-m12 as a seaprate line"*.
#
# THE CLASS, named rather than the instance: a P&L line that mixes money earned on THIS month's
# activations with money owed on cohorts already sold is ONE line answering TWO questions. A store
# whose 1st-month commission is falling is shrinking now; a store whose 1st month holds while its
# M4-M6 fall lost its cohort months ago. Both read as "carrier commission fell" while the two
# families share a line, and §COMMCALC-12 measured the difference as 96% of a 41% fall on a
# takeover prospect and -17.9% of the house estate's own -19.4%.
#
# CARRIER-NEUTRAL BY CONSTRUCTION. Nothing here names a carrier, a tenant or a product: the SOURCE
# line is derived from `MA_COMMISSION_HEADS` (the one home for "which line does a month spiff book
# to"), the DESTINATION is one declared key, and the bucket comes from
# `commission_legs.bucket_for_leg` — the platform's one home for "is this rung the first month".
# There is no month COUNT here and no `range(1, 13)`: "M2-M12" is the owner's NAME for the trailing
# bucket (`commission_ledger.LEG_LABELS['trailing']`), never a bound this code enforces, so an M13
# that arrives books on the trailing line the day it does.
#
# IT MOVES NO MONEY. The trailing dollars leave one revenue line and land on another revenue line in
# the same section, so every subtotal — revenue, gross profit, expenses, net income — is identical
# to the cent with the split on and off. `harness_prospect_eval.py` §V asserts exactly that by name
# (V2 `no_total_moved`), and it is the whole reason this is a re-pointing of existing bookings rather
# than a second derivation of the money.
CARRIER_COMM_TRAILING_LINE = "carrier_comm_trailing"
# The LEG bucket this line carries, in the vocabulary that already owns the three buckets. The LABEL
# the line reads is `coa.PL_SPEC`'s, built from `commission_ledger.LEG_LABELS` so the P&L line, the
# ladder card and the per-store block cannot spell the bucket three ways.
CARRIER_COMM_TRAILING_BUCKET = _legs.TRAILING
# HOW THE LINE READS, derived from the vocabulary that already names the three buckets — the owner's
# own "M2–M12" — so the P&L line, the month-of-life card and the per-store block cannot spell it
# three ways. `coa.PL_SPEC` appends this to the SOURCE line's own label.
CARRIER_COMM_TRAILING_SUFFIX = "%s (trailing legs, activated in an earlier month)" % (
    _LEG_LABELS.get(_legs.TRAILING, "M2-M12"),)
# Why this line exists, in one sentence, for every surface that shows it (§COMMCALC-15).
CARRIER_COMM_TRAILING_BASIS = (
    "Commission on lines activated in an EARLIER month — the trailing legs of cohorts already sold. "
    "It keeps arriving for a while and then stops, so it is not recurring revenue; the line above it "
    "is the money this month's own activations earned.")


def carrier_comm_source_line():
    """PURE: the P&L line a month spiff books to — DERIVED from `MA_COMMISSION_HEADS`, never spelled.

    This is the line the split divides. Deriving it is the point: if a future ruling re-files month
    spiffs onto another line, the split follows them instead of quietly splitting a line that no
    longer carries them."""
    heads = {h for c, (h, _s) in MA_COMMISSION_HEADS.items() if c in SPIFF_COMPONENTS}
    assert len(heads) == 1, (
        "month-spiff components book to more than one P&L line (%r) — the month-of-life split has no "
        "single source line to divide" % sorted(heads))
    return heads.pop()


def leg_split_routes(cfg=None):
    """PURE: {source line: trailing line} the month-of-life split re-points, or {} when it is off.

    CONFIG, NEVER CODE: `pl_carrier_comm_leg_split` (mig 1086) switches it per org. The HOUSE answer
    is ON — the split is the platform's own answer to the owner's ask, and a tenant that wants one
    commission line declares `false`. That default cannot move a live book, because the only caller
    is the surface that asks for the split; see `split_leg_bookings`."""
    cfg = cfg if cfg is not None else default_config()
    if not bool(cfg.get("carrier_comm_leg_split", True)):
        return {}
    return {carrier_comm_source_line(): CARRIER_COMM_TRAILING_LINE}


def split_leg_bookings(bookings, legs, cfg=None, leg_cfg=None):
    """PURE: re-point the TRAILING-rung dollars of a split line onto the trailing line.

    `bookings` — what `ma_commission_bookings` / `ma_tx_bookings` emitted.
    `legs`     — the lockstep `(bucket, leg_month)` tags those same calls appended. ONE derivation:
                 the tag comes from the booking function's own `ma_field_leg` / `month_leg_of` call,
                 so nothing here (and nothing in any caller) re-reads a column, re-parses a label or
                 slices an 'M' off a detail string to decide a month-of-life.

    Returns `(bookings, report)`. `report` carries `moved` (the trailing dollars), `kept`, `by_rung`,
    `source_total` and `identity_ok` — Σ(out) == Σ(in) on the source + trailing pair, which is the
    proof that splitting a line moved no money. A booking with no leg tag (a rebate, a fee margin, a
    residual, a dollar booked by another commission engine) is untouched and stays where it books:
    the owner's "whatever they have right now" is everything that is not a trailing rung."""
    routes = leg_split_routes(cfg)
    rep = {"routes": dict(routes), "moved": 0.0, "kept": 0.0, "source_total": 0.0,
           "by_rung": {}, "identity_ok": True, "bucket": CARRIER_COMM_TRAILING_BUCKET,
           "basis": CARRIER_COMM_TRAILING_BASIS}
    rows = list(bookings or ())
    tags = list(legs or ())
    if not routes:
        return rows, rep
    out = []
    for i, bk in enumerate(rows):
        line, acct, amt, detail = bk[0], bk[1], bk[2], bk[3] if len(bk) > 3 else None
        dest = routes.get(line)
        bucket, month = (tags[i] if i < len(tags) else (None, None)) or (None, None)
        if dest is None:
            out.append(bk)
            continue
        rep["source_total"] = round(rep["source_total"] + safe_float(amt), 2)
        # A ZERO IS NEVER RE-POINTED. The component loop emits a booking per declared component, so
        # a sheet row with no M4 still emits an M4 of $0.00; moving those would put empty trailing
        # bookings in the stream for every row and make "this line was touched" unreadable.
        if bucket == CARRIER_COMM_TRAILING_BUCKET and safe_float(amt):
            key = _legs.ladder_key(month)
            rep["by_rung"][key] = round(rep["by_rung"].get(key, 0.0) + safe_float(amt), 2)
            rep["moved"] = round(rep["moved"] + safe_float(amt), 2)
            out.append((dest, acct, amt, detail))
            continue
        rep["kept"] = round(rep["kept"] + safe_float(amt), 2)
        out.append(bk)
    rep["identity_ok"] = abs(round(rep["moved"] + rep["kept"] - rep["source_total"], 2)) < 0.01
    return out, rep



def default_config():
    """Mig-314 defaults — what every org gets before the migration runs / with no config row.
    All switches OFF ⇒ byte-identical to the pre-314 books for every tenant."""
    return {
        "store_attribution": False,
        # mig 1033 — the raw_mi residual's STORE GRAIN (owner 2026-10-01). False (here and on any
        # pre-1033 DB) reproduces the pre-1033 books byte-identically: every MI/ATU residual dollar
        # books company-wide, as it has since the first statement. See
        # `residual_subs.mi_pnl_bookings`.
        "mi_store_attribution": False,
        "month_spiff_source": BASIS_EARNED,
        # mig 1087 — PER-RUNG sourcing of the month-spiff money (owner decision 2026-10-16,
        # §COMMCALC-17). EMPTY is the house answer: every rung reads the scalar above, which is
        # exactly what mig 314 has always done, so no org's books move until it declares a map.
        "month_spiff_source_by_rung": {},
        "spiff_order_types": list(_SPIFF_ORDER_TYPES_DEFAULT),
        "mdf_product_tokens": [],
        "line_labels": {},
        "rebate_presentation": "contra_cogs",
        "device_margin_presentation": "off",
        "commission_source": COMMISSION_SOURCE_FEEDS,
        # mig 1086 — the MONTH-OF-LIFE SPLIT of the commission line (owner ask 2026-10-16,
        # §COMMCALC-15). ON by default, and that default cannot move a live book: splitting is done
        # by `split_leg_bookings`, which a caller must ASK for, and the trailing dollars land on
        # another line of the same section so every subtotal is identical either way.
        "carrier_comm_leg_split": True,
        # what the reader found absent on the org's row (2026-09-22): [] until read, or complete
        "config_columns_missing": [],
        "config_migrations_missing": [],
    }


# THE COLUMNS THIS READER TAKES FROM THE ORG'S ROW, each with the migration that adds it — ONE list,
# the home of "which P&L switches exist" (ledger_pnl dereferences the mig-1013 entry). Read through
# core.column_tolerant.read_row: `select("*")`, take what is there, REPORT what is not. The former
# newest-first column-set ladder (1013 → 996 → 934 → 314) let one missing OLDER column hide every
# NEWER one — on the live tenant a missing mig-996 column made the mig-1013 switch read `feeds` after
# the owner had chosen `ledger` (2026-09-22). Migrations are applied by hand and not always in order.
PL_CONFIG_COLUMNS = (
    ("pl_ma_store_attribution", "314_pl_ma_store_attribution.sql"),
    ("pl_ma_month_spiff_source", "314_pl_ma_store_attribution.sql"),
    ("pl_ma_spiff_order_types", "314_pl_ma_store_attribution.sql"),
    ("pl_mdf_product_tokens", "314_pl_ma_store_attribution.sql"),
    ("pl_line_labels", "314_pl_ma_store_attribution.sql"),
    ("pl_rebate_presentation", "934_pl_rebate_presentation.sql"),
    ("pl_device_margin_presentation", "996_pl_device_margin_presentation.sql"),
    ("pl_commission_source", "1013_pl_commission_source.sql"),
    ("pl_mi_store_attribution", "1033_pl_mi_store_attribution.sql"),
    ("pl_carrier_comm_leg_split", "1086_pl_carrier_comm_leg_split.sql"),
    ("pl_ma_month_spiff_source_by_rung", "1087_pl_ma_month_spiff_source_by_rung.sql"),
)
PL_CONFIG_MIGRATION = dict(PL_CONFIG_COLUMNS)


def config_migrations_missing(columns_missing):
    """PURE: the migration files (deduped, in column order) that add the missing columns."""
    out = []
    for c in columns_missing or ():
        m = PL_CONFIG_MIGRATION.get(c)
        if m and m not in out:
            out.append(m)
    return out


def load_config(client, org_id):
    """Per-org MA store-attribution config (commcalc.commission_org_config, mig 314), org-scoped,
    ADAPTIVE: missing table/columns (pre-314) or row ⇒ `default_config()`. NEVER raises. Values are
    validated — an unknown spiff source or non-list/non-dict value keeps the default.

    ANY SUBSET OF COLUMNS (2026-09-22): the row is read whole (`select("*")`) and each switch is taken
    when its column is present, so no column's absence can hide another's value. What is absent is
    REPORTED on `config_columns_missing` / `config_migrations_missing` so the panel and the P&L can
    say "apply migration X" instead of silently reading a default."""
    cfg = default_config()
    try:
        rd = _ct.read_row(lambda: client.schema("commcalc").table("commission_org_config"),
                          lambda q: q.eq("org_id", org_id),
                          expected=[c for c, _m in PL_CONFIG_COLUMNS])
        cfg["config_columns_missing"] = list(rd.missing)
        cfg["config_migrations_missing"] = config_migrations_missing(rd.missing)
        r = rd.row
        if r:
            if isinstance(r.get("pl_ma_store_attribution"), bool):
                cfg["store_attribution"] = r["pl_ma_store_attribution"]
            src = str(r.get("pl_ma_month_spiff_source") or "").strip().lower()
            if src in MONTH_SPIFF_SOURCES:
                cfg["month_spiff_source"] = src
            # mig 1087 — the PER-RUNG map. Normalised through the one home, so an unknown rung key
            # or a feed name that is a typo is dropped and that rung keeps the scalar above: a typo
            # can never silently restate the first month on the other feed. A non-dict value is
            # ignored entirely, the same posture every other switch on this row takes.
            by_rung = month_spiff_rung_sources(
                {"month_spiff_source_by_rung": r.get("pl_ma_month_spiff_source_by_rung")})
            if by_rung:
                cfg["month_spiff_source_by_rung"] = by_rung
            if isinstance(r.get("pl_ma_spiff_order_types"), list):
                # explicit [] honoured: 'daily_tx' with no families books no month spiffs at all
                cfg["spiff_order_types"] = [str(t).strip() for t in r["pl_ma_spiff_order_types"]
                                            if str(t).strip()]
            if isinstance(r.get("pl_mdf_product_tokens"), list):
                cfg["mdf_product_tokens"] = [str(t).strip() for t in r["pl_mdf_product_tokens"]
                                             if str(t).strip()]
            if isinstance(r.get("pl_line_labels"), dict):
                cfg["line_labels"] = {str(k).strip(): str(v).strip()
                                      for k, v in r["pl_line_labels"].items()
                                      if str(k).strip() and str(v).strip()}
            reb = str(r.get("pl_rebate_presentation") or "").strip().lower()
            if reb in REBATE_ROUTES:
                cfg["rebate_presentation"] = reb
            dmp = str(r.get("pl_device_margin_presentation") or "").strip().lower()
            if dmp in DEVICE_MARGIN_ROUTES:
                cfg["device_margin_presentation"] = dmp
            # mig 1013 — an unknown value keeps the house default ('feeds'): a typo can never move
            # a P&L line off the feed tables silently.
            cs = str(r.get("pl_commission_source") or "").strip().lower()
            if cs in COMMISSION_SOURCES:
                cfg["commission_source"] = cs
            # mig 1033 — the raw_mi residual's store grain. A non-boolean keeps the default (OFF),
            # so a typo can never silently re-grain a booked statement.
            if isinstance(r.get("pl_mi_store_attribution"), bool):
                cfg["mi_store_attribution"] = r["pl_mi_store_attribution"]
            # mig 1086 — the month-of-life split. A non-boolean keeps the house answer (ON), the
            # same posture every other switch here takes: a typo can never silently restate a line.
            if isinstance(r.get("pl_carrier_comm_leg_split"), bool):
                cfg["carrier_comm_leg_split"] = r["pl_carrier_comm_leg_split"]
    except Exception:
        pass
    return cfg


# ── account → store index ────────────────────────────────────────────────────────────────────────
def account_store_index(fulfillment_rows, override_rows=None):
    """PURE: {processor account id -> store address}. Sources, in precedence order:
      1. `override_rows` — per-org config rows (commcalc.ma_account_store_map, mig 314):
         {account_id, store_address}. An owner-pinned mapping always wins.
      2. `fulfillment_rows` — raw_ma_fulfillment {tspid, business_address}: the dealer's own order
         sheet names both the account and the store on every row.
    A tspid seen with TWO different addresses in the fulfillment data is AMBIGUOUS and is dropped
    from the derived map (booked company-wide — honest beats mis-attributed; the phantom-store
    lesson from PayGo) unless an override pins it. Addresses are returned RAW — the caller resolves
    them through coa's `store_resolver` so spellings collapse onto the canonical store."""
    derived, ambiguous = {}, set()
    for r in fulfillment_rows or []:
        r = r or {}
        acct = str(r.get(_store_col("raw_ma_fulfillment")) or "").strip()
        addr = str(r.get("business_address") or "").strip()
        if not acct or not addr:
            continue
        prev = derived.get(acct)
        if prev is None:
            derived[acct] = addr
        elif prev.lower() != addr.lower():
            ambiguous.add(acct)
    for a in ambiguous:
        derived.pop(a, None)
    for r in override_rows or []:
        r = r or {}
        acct = str(r.get(_store_col(_MA_DAILY_TX_TABLE)) or "").strip()
        addr = str(r.get("store_address") or "").strip()
        if acct and addr:
            derived[acct] = addr
    return derived


def load_store_index(client, org_id):
    """I/O: build the account→store index for an org (override table ∪ fulfillment-derived).
    NEVER raises — any failure degrades to {} (= everything company-wide, the pre-314 grain)."""
    ful, ovr = [], []
    try:
        start, page = 0, 1000
        while start < 200000:
            chunk = (client.schema("commcalc").table("raw_ma_fulfillment")
                     .select("tspid,business_address").eq("org_id", org_id)
                     .range(start, start + page - 1).execute().data) or []
            ful.extend(chunk)
            if len(chunk) < page:
                break
            start += page
    except Exception:
        ful = []
    try:
        ovr = (client.schema("commcalc").table("ma_account_store_map")
               .select("account_id,store_address").eq("org_id", org_id)
               .limit(2000).execute().data) or []
    except Exception:
        ovr = []  # mig 314 table not present yet — derived map alone still works
    try:
        return account_store_index(ful, ovr)
    except Exception:
        return {}


def canonical_store_index(client, org_id):
    """I/O: {processor account id -> CANONICAL store_address} — `load_store_index` with every raw
    address collapsed onto the org's canonical store spelling through coa's `store_resolver`
    ("4640a" → "4640-A", "21880" → "218-80"), which is the normalization mig 314 itself prescribes.

    ONE canonical account→store answer for the whole platform (duplicate-check 2026-09-04): this is
    the step-3 map `payables.engine.ma_store_resolution` used to build inline and the
    residual-per-subscriber report now resolves its processor accounts through — extracted here, in
    the mig-314 module that owns the index, rather than copied a third time. NEVER raises: a missing
    index or an unreadable store vocabulary degrades to {} (callers then render "(Unassigned)",
    never a guessed store)."""
    try:
        raw = load_store_index(client, org_id) or {}
    except Exception as e:                          # pragma: no cover - I/O guard
        print(f"WARN ma_store_pnl canonical_store_index index read failed: {e}")
        return {}
    if not raw:
        return {}
    try:
        from app.modules.account import coa as _coa
        resolve_addr = _coa.store_resolver(client, org_id)
    except Exception as e:                          # pragma: no cover - I/O guard
        print(f"WARN ma_store_pnl canonical_store_index store_resolver failed: {e}")
        return dict(raw)
    return {a: (resolve_addr(addr) or addr) for a, addr in raw.items()}


# ── what a processor account is CALLED (owner ask 2026-12-15) ────────────────────────────────────
# Owner, of /commcalc/ma-overview-recon: "MA Overview — cross-check has store id in the drop down
# list of account and not the store name".
#
# THE CLASS: "what is this processor account called to a human" had TWO private answers, and the
# module that OWNS the account→store index held neither. `/ma-commission/summary` folded
# {id: store or account_name or id} inline in the router (right answer, private copy);
# `ma_overview.compute` folded {id: account_name or id} and never read the index at all — which is
# the bare-id picker the owner reported. The transaction feed's `account_name` is the LEGAL ENTITY,
# not the store: measured live 2026-12-15, SIX of the tenant's 24 accounts all read "Novawave
# Communications INC", so a picker labelled from it names no store whatsoever. All 24 resolve
# through the mig-314 index and all 24 bind a roster option.
#
# So the fold lives HERE, next to the index it dereferences, and both surfaces read it. This decides
# NAMING ONLY: no money, no payout, and not the store-ATTRIBUTION question (`account_store_index`'s,
# gated by `pl_ma_store_attribution`) — a picker must be readable whether or not an org books per
# store, and a label can never move a dollar.
def account_display_label(account_id, store=None, account_name=None) -> str:
    """PURE: the words a picker shows for ONE processor account.

    Precedence, deliberate and documented rather than guessed:
      1. the canonical STORE the mig-314 index resolves — the only one of the three that is this
         account's own place, and the one the owner asked for;
      2. the processor's own entity name WITH the id in brackets — a legal entity is shared across
         stores, so it is never allowed to pass itself off as one (it names the company, and the id
         is what still identifies the account);
      3. the account id itself — honest, and never a blank, because a blank option cannot be ticked.
    A blank id is not an account and gets no label at all."""
    acct = str(account_id or "").strip()
    st = str(store or "").strip()
    nm = str(account_name or "").strip()
    if not acct:
        return ""
    if st:
        return st
    if nm:
        return f"{nm} ({acct})"
    return acct


def account_display_options(accounts, store_index=None, account_names=None, market_of=None) -> list:
    """PURE: the ids a surface holds → the option rows a picker renders, one per account.

    `store_index` is the ORG's own `canonical_store_index`; `account_names` its own
    {id: account_name}. BOTH DEFAULT TO NOTHING AND NEVER TO A HOUSE VOCABULARY (owner directive
    2026-10-30): an unreadable index degrades to ids, never to another tenant's words. An account
    the index cannot resolve is still OFFERED, flagged `resolved: False` — dropping it would make
    its rows unfilterable, and that is the opposite of what a filter is for.

    `market_of` is an OPTIONAL resolver (`core.scope.store_market_resolver`) applied to the resolved
    store. It may raise — an index read sits behind it — and a market that cannot be resolved is
    None, never a guess and never a reason for the picker to fail."""
    idx = store_index or {}
    names = account_names or {}
    seen, out = set(), []
    for a in (accounts or ()):
        acct = str(a or "").strip()
        if not acct or acct in seen:
            continue
        seen.add(acct)
        store = str(idx.get(acct) or "").strip() or None
        nm = str(names.get(acct) or "").strip() or None
        market = None
        if store and market_of:
            try:
                market = str(market_of(store) or "").strip() or None
            except Exception as e:                              # pragma: no cover - resolver guard
                print(f"WARN ma_store_pnl account_display_options market resolver failed: {e}")
                market = None
        out.append({"id": acct, "label": account_display_label(acct, store, nm),
                    "store": store, "account_name": nm, "market": market,
                    "resolved": bool(store)})
    out.sort(key=lambda o: (str(o["label"]).casefold(), o["id"]))
    return out


def load_account_display_options(client, org_id, accounts, account_names=None,
                                 with_market=False) -> list:
    """I/O twin: the same option rows off the org's own index. NEVER raises — an unreadable index
    degrades to ids (the picker still works, it just cannot name a store), which is the same
    posture `canonical_store_index` itself takes."""
    try:
        idx = canonical_store_index(client, org_id) or {}
    except Exception as e:                                      # pragma: no cover - I/O guard
        print(f"WARN ma_store_pnl load_account_display_options index read failed: {e}")
        idx = {}
    resolver = None
    if with_market:
        try:
            from app.core import scope as _scope
            # `store_market_resolver` answers with a PAIR — (resolve, the markets it can bind) — and
            # only the first half is a resolver. Passing the tuple itself silently produced `market:
            # None` on every option, which the endpoint test caught and the unit tests could not.
            resolver, _markets = _scope.store_market_resolver(client, org_id)
        except Exception as e:                                  # pragma: no cover - I/O guard
            print(f"WARN ma_store_pnl load_account_display_options market resolver failed: {e}")
            resolver = None
    return account_display_options(accounts, store_index=idx, account_names=account_names,
                                   market_of=resolver)


# ── pure booking functions ───────────────────────────────────────────────────────────────────────
def ma_commission_bookings(rows, cfg=None, legs=None, leg_cfg=None):
    """PURE: raw_ma_commission rows + resolved mig-314 config → ordered bookings
    [(line_key, account_id_or_None, amount, detail_label), ...] for coa's `add()`.

    Byte-identity: with `default_config()` this emits exactly what coa's old inline loop emitted —
    same component order (`_MA_COMPONENTS`), same sign conventions (feed negative = paid TO the
    dealer, so heads get `sign * -value`; wallet_funding NOT flipped → `distributor_clearing`),
    same per-row-per-component granularity (incremental 2-dp rounding in add() unchanged) — with
    account None (company-wide). Differences are config-gated:
      • store_attribution → account = row's merchant_account_id (caller maps it to a store);
      • month_spiff_source='daily_tx' → the spiff_m1..m6 columns are NOT booked here (the daily-tx
        cash rows book them instead, see ma_tx_bookings) — everything else still books.

    `legs` — an OPTIONAL list this function appends a `(bucket, leg_month)` tag to, ONE PER EMITTED
    BOOKING, in lockstep. Pass nothing and the emitted sequence is byte-identical to before, which is
    why this is an out-parameter and not a shape change: every existing caller unpacks a 4-tuple.
    The tag is the booking's own month-of-life, taken from `commission_legs.ma_field_leg` — the one
    home for "which spiff column is which month" — at the moment the dollar is placed. That is the
    whole design: a booking's month-of-life is a fact about the booking, so the splitter downstream
    (`split_leg_bookings`) never re-derives it and no caller may (§COMMCALC-15). A booking with no
    month-of-life concept — a rebate, a margin, a fee, the wallet clearing — is tagged
    `(None, None)`, never guessed into a rung."""
    cfg = cfg if cfg is not None else default_config()
    attribute = bool(cfg.get("store_attribution"))
    reb_route = rebate_route(cfg)   # mig 934: ('device_rebate', -1) default / ('rebate_income', 1)
    out = []

    def _tag(bucket, month):
        if legs is not None:
            legs.append((bucket, month))

    for r in rows or []:
        r = r or {}
        acct = (str(r.get(_store_col("raw_ma_commission")) or "").strip()
                or None) if attribute else None
        for c in _rs._MA_COMPONENTS:
            if c == "wallet_funding":
                # Balance sheet clearing (owner ruling 2026-08-10) — settlement is entity-level
                # cash, so it stays company-wide even under store attribution.
                out.append(("distributor_clearing", None, safe_float(r.get(c)), None))
                _tag(None, None)
                continue
            head_sign = reb_route if c == "rebate" else MA_COMMISSION_HEADS.get(c)
            if not head_sign:
                continue
            # THE RUNG, asked of the one home BEFORE the dollar is placed — because for a month-spiff
            # column the rung decides whether it is placed at all. Only a month-spiff component HAS a
            # month-of-life; everything else is tagged as having none.
            spiff_leg = _legs.ma_field_leg(c, leg_cfg) if c in SPIFF_COMPONENTS else (None, None)
            # PER-RUNG SOURCING (mig 1087, §COMMCALC-17): a sheet spiff column books here only when
            # THIS org states THIS rung on the sheet. With no per-rung map that is the mig-314 scalar
            # for every rung, so `commission_sheet` books all six columns and `daily_tx` books none —
            # byte-identical to the single `skip_spiffs` gate this replaces.
            if c in SPIFF_COMPONENTS and not books_month_spiff_from(BASIS_EARNED, cfg,
                                                                    spiff_leg[1], leg_cfg):
                continue
            head, sign = head_sign
            out.append((head, acct, sign * -safe_float(r.get(c)), MA_HEAD_DETAIL.get(head)))
            _tag(*spiff_leg)
    return out


def ma_tx_bookings(rows, pnl_cfg=None, cfg=None, legs=None, leg_cfg=None):
    """PURE: raw_ma_daily_tx rows + mig-309 config (`residual_subs.load_ma_pnl_config`) + mig-314
    config → ordered bookings [(line_key, account_id_or_None, amount, detail_label), ...].

    SUPERSET of `residual_subs.ma_tx_pnl_bookings` — with `default_config()` the emitted
    (line, amount) sequence is byte-identical to it (proof: harness_ma_store_pnl.py), so the mig-309
    behaviour is preserved exactly for every org that hasn't opted in. Per row:
      • +merchant_discount → 'Merchant discount' (or the legacy atu_income fold) — ALWAYS; airtime
        margin is its own money, independent of what retail_cost is.
      • −retail_cost books AT MOST ONCE, precedence:
          1. RESIDUAL (the mig-309 union matcher, unchanged) → `mi_income`;
          2. MDF — product_name contains any cfg['mdf_product_tokens'] token (case-insensitive)
             → `mdf_income`, detail = the trimmed product_name (so "$1,000 Premium Store Spiff ×12
             stores" reads as itself in the drill-down);
          3. MONTH SPIFF (only when month_spiff_source='daily_tx') — order_type ∈
             cfg['spiff_order_types'] (case-insensitive) → `carrier_comm`, detail 'M<n>' via THE
             shared commission_ledger.month_leg_of resolver ('TBV MONTH 4', 'M1 Proration',
             'SPF Month 1' all parse; no month token → 'Spiff (other)'). M1..M12+ come from the
             data, never from a hardcoded count.

    `legs` — the same lockstep out-parameter `ma_commission_bookings` carries, for the same reason:
    the month-of-life of a cash spiff row is decided HERE, by the `month_leg_of` call this function
    already makes, and handed out so the month-of-life split never parses an 'M<n>' detail string
    back into a number (§COMMCALC-15). Omitted ⇒ byte-identical to before."""
    pnl_cfg = pnl_cfg if pnl_cfg is not None else _rs.default_ma_pnl_config()
    cfg = cfg if cfg is not None else default_config()
    match = _rs.ma_residual_row_matcher(pnl_cfg)
    disc_line = (_rs._MA_PNL_DISCOUNT_LINE if pnl_cfg.get("merchant_discount_own_line", True)
                 else _rs._MA_PNL_LEGACY_DISCOUNT_LINE)
    attribute = bool(cfg.get("store_attribution"))
    mdf_tokens = [t.lower() for t in (cfg.get("mdf_product_tokens") or [])]
    # The mig-314 order-type families are read when ANY rung is sourced from the cash feed; WHICH
    # rungs actually book is then decided per row below, by the one home.
    # THE ORG'S OWN DECLARATION, dereferenced (directive 2026-10-30) — never a house literal.
    spiff_types = (declared_spiff_order_types(cfg)
                   if BASIS_RECEIVED in month_spiff_feeds_used(cfg) else frozenset())
    out = []

    def _tag(bucket, month):
        if legs is not None:
            legs.append((bucket, month))

    for r in rows or []:
        r = r or {}
        acct = (str(r.get(_store_col(_MA_DAILY_TX_TABLE)) or "").strip()
                or None) if attribute else None
        out.append((disc_line, acct, safe_float(r.get("merchant_discount")), None))
        _tag(None, None)
        prod = str(r.get("product_name") or "")
        if match(r.get("product_name"), r.get("order_type")):
            out.append((_rs._MA_PNL_RESIDUAL_LINE, acct, -safe_float(r.get("retail_cost")), None))
            _tag(None, None)
        elif mdf_tokens and any(t in prod.lower() for t in mdf_tokens):
            out.append((MDF_LINE, acct, -safe_float(r.get("retail_cost")), prod.strip() or None))
            _tag(None, None)
        elif spiff_types and str(r.get("order_type") or "").strip().lower() in spiff_types:
            # THE leg question, asked of the one home — not the month-token parser. A carrier
            # states the first month in two forms and only one carries a token; asking for the
            # token alone is what read August's M1 as $2,300.40 against a real $6,049.96.
            n = month_leg_of(prod)
            # PER-RUNG SOURCING (mig 1087, §COMMCALC-17). A cash row books only when THIS org states
            # THIS rung on the cash feed. When the rung is stated on the SHEET instead, this row
            # books NOTHING: the retroactive first-month cash is the same money with a lag
            # (cumulatively 60.8% of the earned first month, never above it), so booking both would
            # double-count it, and the two feeds cannot be matched row to row to net them off
            # (ZERO of 2,661 first-month cash rows join a sheet activation — harness §G16).
            if books_month_spiff_from(BASIS_RECEIVED, cfg, n, leg_cfg):
                detail = ("M%d" % n) if n else _SPIFF_OTHER_DETAIL
                out.append(("carrier_comm", acct, -safe_float(r.get("retail_cost")), detail))
                # The SAME `n` the detail label is built from, handed out as the booking's rung
                # rather than left for a downstream reader to slice back out of the string.
                _tag(_legs.bucket_for_leg(n, leg_cfg), n)
    return out


# ── "everything has a reason" — MA TX booking COVERAGE (owner directive 2026-09-08) ──────────────
# The owner's words: "all items should match and there should be nothing in unsplit, everything has
# a reason and everything is assigned to the code".
#
# `ma_tx_bookings` books a row's `retail_cost` to at most one line — residual → MDF → month spiff —
# and books NOTHING for every other order-type family. That silence is how $3,794.56 of August-2026
# 'Retroactive Postpaid Spiff' cash reached no P&L line at all without anyone noticing: the org's
# `pl_ma_spiff_order_types` names only 'PostPaid Additional Spiff', and a family nobody configured
# is indistinguishable from a family deliberately left to another feed.
#
# So the unbooked money gets NAMED, per order-type family, with its reason. Reasons are CONFIG
# (`commission_org_config.pl_ma_unbooked_reasons`, {order_type: reason}); a family with no
# configured reason carries `ma_recon.NO_RULE_REASON` — the SAME literal honest-absence marker the
# MA activation recon already uses for "sold, unpaid, nothing explains it" (mig 312). Absence of a
# rule is REPORTED, never papered over and never guessed at.
#
# This is a COVERAGE READ-OUT, not a second booking path: it re-runs the very same classification
# `ma_tx_bookings` runs (same matcher, same precedence, same config) and reports what fell through.
# It moves no dollar.
NO_RULE_REASON = "no business rule configured"     # = commcalc.ma_recon.NO_RULE_REASON (mig 312)


def load_unbooked_reasons(client, org_id):
    """Per-org {order_type: stated reason} for MA daily-tx families that book to no P&L line
    (commcalc.commission_org_config, org-scoped). ADAPTIVE — a missing column/table/row degrades to
    {} (= every unbooked family reported as `NO_RULE_REASON`). NEVER raises."""
    try:
        rows = (client.schema("commcalc").table("commission_org_config")
                .select("pl_ma_unbooked_reasons").eq("org_id", org_id).limit(1).execute().data) or []
        val = rows[0].get("pl_ma_unbooked_reasons") if rows else None
        if isinstance(val, dict):
            return {str(k).strip().lower(): str(v).strip()
                    for k, v in val.items() if str(k).strip() and str(v).strip()}
    except Exception:
        pass
    return {}


def ma_tx_coverage(rows, pnl_cfg=None, cfg=None, reasons=None):
    """PURE: raw_ma_daily_tx rows + the SAME two configs `ma_tx_bookings` resolves → coverage.

    Returns {"booked": {line_key: amount}, "unbooked": [ {order_type, rows, amount, reason}, ... ],
             "unbooked_total": float, "unexplained_total": float}
    where `unexplained_total` is the part of `unbooked_total` whose family carries no configured
    reason (i.e. the literal NO_RULE_REASON). `unbooked` is ordered by |amount| descending so the
    biggest silent family is the first thing read.

    `merchant_discount` is separate money that ALWAYS books, so it never appears as unbooked; only
    `retail_cost` — the column that books at most once — is accounted for here."""
    pnl_cfg = pnl_cfg if pnl_cfg is not None else _rs.default_ma_pnl_config()
    cfg = cfg if cfg is not None else default_config()
    reasons = {str(k).strip().lower(): str(v) for k, v in (reasons or {}).items()}
    match = _rs.ma_residual_row_matcher(pnl_cfg)
    mdf_tokens = [t.lower() for t in (cfg.get("mdf_product_tokens") or [])]
    # THE ORG'S OWN DECLARATION, dereferenced (directive 2026-10-30) — never a house literal.
    spiff_types = (declared_spiff_order_types(cfg)
                   if BASIS_RECEIVED in month_spiff_feeds_used(cfg) else frozenset())
    disc_line = (_rs._MA_PNL_DISCOUNT_LINE if pnl_cfg.get("merchant_discount_own_line", True)
                 else _rs._MA_PNL_LEGACY_DISCOUNT_LINE)
    booked, unbooked, elsewhere = {}, {}, {}
    for r in rows or []:
        r = r or {}
        prod = str(r.get("product_name") or "")
        ot = str(r.get("order_type") or "").strip()
        md = safe_float(r.get("merchant_discount"))
        amt = -safe_float(r.get("retail_cost"))
        # The key is recorded even when the sum is 0.00: a line these rows DID classify into and
        # measured as zero must stay distinguishable from a line no row ever reached (three states,
        # not two). The same reason `booked[key]` below is written unconditionally.
        booked[disc_line] = booked.get(disc_line, 0.0) + md
        if match(r.get("product_name"), r.get("order_type")):
            key = _rs._MA_PNL_RESIDUAL_LINE
        elif mdf_tokens and any(t in prod.lower() for t in mdf_tokens):
            key = MDF_LINE
        elif spiff_types and ot.lower() in spiff_types:
            # The SAME per-rung gate `ma_tx_bookings` applies (mig 1087). A rung this org states on
            # the commission SHEET books nothing from the cash feed, and that is not an unbooked
            # family — it is money reported by the other feed, NAMED here with the rung and the
            # feed that states it, so "everything has a reason" stays true under per-rung sourcing.
            n = month_leg_of(prod)
            if not books_month_spiff_from(BASIS_RECEIVED, cfg, n):
                rung = _legs.ladder_key(n)
                slot = elsewhere.setdefault((ot, rung), {
                    "order_type": ot, "rung": rung, "rows": 0, "amount": 0.0,
                    "reason": "rung %s is stated on the other feed for this org — %s (mig 1087)"
                              % (_legs.ladder_label(rung),
                                 BASIS_LABELS.get(month_spiff_source_for_rung(cfg, n),
                                                  BASIS_EARNED))})
                slot["rows"] += 1
                slot["amount"] += amt
                continue
            key = "carrier_comm"
        else:
            slot = unbooked.setdefault(ot, {"order_type": ot, "rows": 0, "amount": 0.0})
            slot["rows"] += 1
            slot["amount"] += amt
            continue
        booked[key] = booked.get(key, 0.0) + amt
    out = []
    for ot, slot in unbooked.items():
        slot["amount"] = round(slot["amount"], 2)
        slot["reason"] = reasons.get(ot.lower()) or NO_RULE_REASON
        out.append(slot)
    out.sort(key=lambda s: (-abs(s["amount"]), s["order_type"]))
    other = []
    for slot in elsewhere.values():
        slot["amount"] = round(slot["amount"], 2)
        other.append(slot)
    other.sort(key=lambda s: (-abs(s["amount"]), s["order_type"], s["rung"]))
    return {"booked": {k: round(v, 2) for k, v in booked.items()},
            "unbooked": out,
            "unbooked_total": round(sum(s["amount"] for s in out), 2),
            "unexplained_total": round(sum(s["amount"] for s in out
                                           if s["reason"] == NO_RULE_REASON), 2),
            # EMPTY for every org that declares no per-rung map, so this is additive (mig 1087).
            "sourced_elsewhere": other,
            "sourced_elsewhere_total": round(sum(s["amount"] for s in other), 2)}


# ── DEVICE MARGIN IS THE PROFIT, NOT THE REBATE (owner directive 2026-09-09, mig 996) ────────────
# Owner, verbatim: "what we need to book as profit in p&L is not the device rebate but it should be
# a seaprate set of columns which represent the device margin which is equal to selling price +
# device rebate - device cost".
#
# ❶ THE CARRIER'S OWN `device_margin` COLUMN IS **NOT** THAT FORMULA — MEASURED, NOT ASSUMED.
#   `commcalc.raw_ma_commission.device_margin`, org 854f6d7b…, August 2026: 354 non-zero rows of
#   1,248, taking exactly TWO values — −20.00 (262 rows) and −10.00 (92 rows) — summing to −6,160.00
#   (feed convention: negative = paid TO the dealer). A flat $20/$10 per-unit allowance the master
#   agent pays on a device sale. It cannot be "selling price + rebate − cost": it does not vary with
#   the handset (an iPhone 17 Pro Max carrying a −1,199.99 rebate and an iPhone 16e carrying −575.00
#   both show −20.00), and the sheet's `consumer_value` / `consumer_margin` (the only price-shaped
#   columns) are 0.00 for the whole month. So it is KEPT WHERE IT IS — its own `ma_device_margin`
#   revenue line, dollars unchanged — and the owner's device margin is a DIFFERENT, computed thing.
#   `carrier_device_margin_profile()` below is the pure read-out that establishes this per period,
#   so no future month is assumed to behave like August.
#
# ❷ THE OWNER'S DEVICE MARGIN IS ALREADY IN THE BOOKS — SPREAD ACROSS THREE LINES IN TWO SECTIONS.
#   selling price = `device_rev` (POS device sales revenue) · device rebate = the rebate route's
#   line (`device_rebate` contra-COGS, house default, or `rebate_income`) · device cost =
#   `device_cost` (device_cogs.resolve, invoice-first). August 2026, measured:
#       80.81 + 251,946.31 − 260,206.80 = −8,179.68
#   which is EXACTLY what the device leg already contributes to gross profit today. The owner is not
#   asking for a new dollar; he is asking for that dollar to be presented as ONE margin with its
#   components as columns, instead of a $251,946.31 rebate that reads like profit next to a
#   $260,206.80 cost.
#
# ❸ SO THE BLOCK REPLACES ITS COMPONENTS — IT NEVER SITS BESIDE THEM. `margin_block` books the three
#   component amounts onto ONE line (`device_margin`) as three named COLUMNS (the drill-down detail),
#   and the lines it supersedes (`device_margin_supersedes()`) must carry nothing. Adding the block
#   while leaving the components booked would double-count the device leg — that is the single
#   dangerous mistake here, so `device_margin_gp_delta()` exists to prove the swap is GP-neutral and
#   the harness pins it at 0.00.
#
# RULE TWO: one per-org knob, `commission_org_config.pl_device_margin_presentation`
# ('off' = house default, byte-identical for every org | 'margin_block'), no carrier or tenant name.
DEVICE_MARGIN_LINE = "device_margin"
# (column key, display label, component name, sign against the component amount as it is booked to
#  the legacy line). `device_rebate` is passed in the ROUTE'S OWN sign — negative under
#  'contra_cogs' (contra-COGS), positive under 'income' — and normalised here, so the block reads
#  the same under either rebate route.
DEVICE_MARGIN_COLUMNS = (
    ("device_margin_price",  "Device selling price", "selling_price"),
    ("device_margin_rebate", "Device rebate",        "device_rebate"),
    ("device_margin_cost",   "Device cost",          "device_cost"),
)
DEVICE_MARGIN_COLUMN_KEYS = tuple(k for k, _l, _c in DEVICE_MARGIN_COLUMNS)
# The P&L lines whose dollars the block ABSORBS. Under 'margin_block' every one of these must book
# nothing (see ❸); under 'off' the block books nothing and these are untouched.
# (the two rebate lines are `REBATE_ROUTES`' own line keys — BOTH, so the block is complete under
#  either rebate route; the harness pins that equality rather than letting the two lists drift.)
DEVICE_MARGIN_SUPERSEDES = ("device_rev", "device_cost") + tuple(
    line for line, _sign in REBATE_ROUTES.values())


def device_margin_presentation(cfg):
    """PURE: the org's device-margin presentation — 'off' (house default; the block books nothing
    and every existing line is byte-identical) or 'margin_block'. An unknown/absent value is 'off',
    never a guess."""
    key = (cfg or {}).get("device_margin_presentation") if isinstance(cfg, dict) else None
    key = str(key or "").strip().lower()
    return key if key in DEVICE_MARGIN_ROUTES else "off"


def device_margin_supersedes(cfg):
    """PURE: the P&L line keys the block absorbs under this org's config — () when 'off'. Finance
    suppresses exactly these while the block is on; anything left booked would double-count."""
    return DEVICE_MARGIN_SUPERSEDES if device_margin_presentation(cfg) == "margin_block" else ()


def device_margin_columns(selling_price=0.0, device_rebate=0.0, device_cost=0.0):
    """PURE: the owner's formula, as its columns. `device_rebate` is accepted in EITHER rebate-route
    sign (negative contra-COGS or positive income) and is normalised to money-in; `device_cost` is a
    positive COGS figure and enters the margin negatively.

    Returns {"columns": [(key, label, amount), …], "net": float} where
        net = selling price + device rebate − device cost.
    August-2026 org 854f6d7b…: 80.81 + 251,946.31 − 260,206.80 = −8,179.68."""
    price = round(safe_float(selling_price), 2)
    rebate = round(abs(safe_float(device_rebate)), 2)
    cost = round(safe_float(device_cost), 2)
    amounts = {"device_margin_price": price,
               "device_margin_rebate": rebate,
               "device_margin_cost": -cost}
    cols = [(k, label, amounts[k]) for k, label, _c in DEVICE_MARGIN_COLUMNS]
    return {"columns": cols, "net": round(price + rebate - cost, 2)}


def device_margin_bookings(components_by_store, cfg=None):
    """PURE: {store_or_None: {selling_price, device_rebate, device_cost}} + resolved config →
    ordered bookings [(line_key, store_or_None, amount, column_label), …] for coa's `add()`.

    'off' ⇒ [] (byte-identical: nothing books, the three existing lines keep their dollars).
    'margin_block' ⇒ per store the THREE columns book to the ONE `device_margin` line, so the line
    total is the margin and its drill-down is the owner's formula, term by term. Stores are emitted
    in a stable order (company-wide `None` last) so the incremental 2-dp rounding in `add()` is
    deterministic."""
    if device_margin_presentation(cfg) != "margin_block":
        return []
    out = []
    keys = sorted((k for k in (components_by_store or {}) if k is not None), key=str)
    if None in (components_by_store or {}):
        keys.append(None)
    for st in keys:
        comp = (components_by_store or {}).get(st) or {}
        block = device_margin_columns(comp.get("selling_price"), comp.get("device_rebate"),
                                      comp.get("device_cost"))
        for key, label, amt in block["columns"]:
            out.append((DEVICE_MARGIN_LINE, st, amt, label))
    return out


def device_margin_gp_delta(components_by_store, cfg=None):
    """PURE: what switching an org to 'margin_block' does to GROSS PROFIT, in dollars.

    Legacy presentation contributes `selling_price − (device_cost − device_rebate)` to GP (the
    rebate nets against cost under 'contra_cogs', or adds to revenue under 'income' — identical
    either way, mig 934). The block contributes its net. The two are the same arithmetic, so this
    is 0.00 whenever the block supersedes its components as it must; a non-zero result means a
    caller left a superseded line booked and the device leg is being counted twice."""
    legacy = block = 0.0
    for comp in (components_by_store or {}).values():
        comp = comp or {}
        price = safe_float(comp.get("selling_price"))
        rebate = abs(safe_float(comp.get("device_rebate")))
        cost = safe_float(comp.get("device_cost"))
        legacy += price - (cost - rebate)
        block += device_margin_columns(price, rebate, cost)["net"]
    return round(block - legacy, 2)


def carrier_device_margin_profile(rows, column="device_margin"):
    """PURE: what the CARRIER's own margin column actually is, for a set of raw_ma_commission rows.
    Establishes ❶ per period instead of assuming August's shape holds forever.

    Returns {"rows", "nonzero_rows", "total", "distinct_values" (sorted), "flat_per_unit" (bool),
             "matches_owner_formula" (None — undecidable from this column alone)}.
    `flat_per_unit` True means the column takes so few distinct values that it cannot be a
    price-derived margin: it is a per-unit allowance, and the owner's device margin must be
    COMPUTED (device_margin_columns) rather than read off the sheet."""
    vals, total, nonzero, n = {}, 0.0, 0, 0
    for r in rows or []:
        n += 1
        v = round(safe_float((r or {}).get(column)), 2)
        total += v
        if v:
            nonzero += 1
            vals[v] = vals.get(v, 0) + 1
    return {"rows": n, "nonzero_rows": nonzero, "total": round(total, 2),
            "distinct_values": sorted(vals), "value_counts": dict(vals),
            "flat_per_unit": 0 < len(vals) <= 3,
            "matches_owner_formula": None}


# ── "rebate received is not commission" (owner directive 2026-09-08) ─────────────────────────────
# "dont count any rebate received in the commission — it reflects in the balance sheet towards gross
# sales but not in gross profit."
#
# A device-purchase rebate is the vendor giving back part of what the dealer PAID for a handset. It
# is not the carrier paying the dealer for producing a subscriber, so it must never be summed into
# "commission received" on any surface. Measured (org 854f6d7b…, Aug-2026): `pl_rebate_presentation`
# = 'income' put $251,946.31 of rebate on the `rebate_income` REVENUE line — three times the whole
# month's real MA commission — while the master agent's own back-office P&L carries no rebate line
# at all. Switching the org back to the house default 'contra_cogs' takes those dollars out of
# revenue and nets them against Device cost where the purchase sits; gross profit and net income are
# identical either way (revenue and COGS move together), so this changes what the number IS CALLED,
# not what the dealer earned.
#
# The list below is the checked invariant: no rebate line may ever be part of the commission-received
# family. Pinned by harness_commission_backoffice_recon.py so a future edit cannot re-file a rebate
# as commission by accident.
COMMISSION_RECEIVED_LINES = (
    "carrier_comm",           # M1..M12+ month spiffs / bounties paid by the carrier
    CARRIER_COMM_TRAILING_LINE,   # …and its M2-M12 half once the line is split (§COMMCALC-15):
                                  # still commission received, so neither this definition nor the
                                  # Gross-Profit commission column moves when the split is on
    "mi_income",              # residual (labelled "Residual" on the MA side)
    "atu_income",             # legacy airtime fold (pre-mig-309 orgs)
    "ma_merchant_discount",   # airtime margin — its own line since mig 309
    "mdf_income",             # MDF / market spiffs (the $1,000-per-store premium store spiff)
    "fee_income",             # fee margin from the commission sheet
)
REBATE_LINES = tuple(line for line, _sign in REBATE_ROUTES.values())
# Owner directive 2026-09-09 makes the device margin a BOOKED PROFIT line. That does NOT make it
# commission: it is selling price + rebate − cost on handsets the dealer bought and sold, and the
# rebate the owner explicitly excluded is one of its three columns. The block's line and all three
# of its column keys are therefore excluded from "commission received" for exactly the reason the
# rebate is — pinned by harness_commission_backoffice_recon.py §F and harness_device_margin_block.py
# so no future edit can re-file device profit as commission earned.
NON_COMMISSION_DEVICE_LINES = ((DEVICE_MARGIN_LINE, "ma_device_margin", "device_rev", "device_cost")
                               + DEVICE_MARGIN_COLUMN_KEYS + REBATE_LINES)


def commission_received_lines():
    """PURE: the P&L line keys that make up "commission received" from the carrier / master agent.
    Deliberately EXCLUDES every rebate line (`REBATE_LINES`), the device-margin block and its
    columns, the carrier's own per-unit device margin and device revenue
    (`NON_COMMISSION_DEVICE_LINES`) — a rebate is money back on a purchase, and a device margin is
    trading profit on a handset; neither is commission earned for producing a subscriber."""
    return COMMISSION_RECEIVED_LINES


# ── "a hypothesis must reproduce the stores, not just the total" (owner directive 2026-09-09) ────
# Reverse-calculating a back-office line is only finished when it lands STORE BY STORE. Two
# different money families can total the same month to the dollar and still be different money, so
# a total-only agreement is not evidence — it is a coincidence waiting to be found out. This is the
# shared comparator the back-office recon uses to say so out loud, rather than each investigation
# re-deciding what "matches" means.
AGREEMENT_REPRODUCES = "reproduces"          # total AND every store, within tolerance
AGREEMENT_TOTAL_ONLY = "total only"          # the coincidence case — explicitly NOT a match
AGREEMENT_NO = "does not reproduce"


def per_store_agreement(ours, theirs, tol=0.01):
    """PURE: {store: amount} ours vs theirs → how well a candidate reproduces a target, per store.

    Returns {"stores", "stores_exact", "total_ours", "total_theirs", "total_diff", "max_abs_diff",
             "worst_store", "verdict"}. `verdict` is AGREEMENT_REPRODUCES only when the total AND
    every store agree within `tol`; a candidate that ties on the month but misses stores is
    AGREEMENT_TOTAL_ONLY — named, so it can never be reported as a match."""
    keys = sorted(set(ours or {}) | set(theirs or {}))
    diffs = {k: round(safe_float((ours or {}).get(k)) - safe_float((theirs or {}).get(k)), 2)
             for k in keys}
    exact = sum(1 for k in keys if abs(diffs[k]) <= tol)
    to = round(sum(safe_float(v) for v in (ours or {}).values()), 2)
    tt = round(sum(safe_float(v) for v in (theirs or {}).values()), 2)
    worst = max(keys, key=lambda k: abs(diffs[k])) if keys else None
    total_ok = abs(round(to - tt, 2)) <= tol
    verdict = (AGREEMENT_REPRODUCES if total_ok and exact == len(keys) and keys
               else AGREEMENT_TOTAL_ONLY if total_ok else AGREEMENT_NO)
    return {"stores": len(keys), "stores_exact": exact, "total_ours": to, "total_theirs": tt,
            "total_diff": round(to - tt, 2),
            "max_abs_diff": round(max((abs(d) for d in diffs.values()), default=0.0), 2),
            "worst_store": worst, "verdict": verdict}


def apply_line_labels(lines, labels):
    """PURE: set the per-line display label override (`lines[key]['label']`) for each configured
    key that exists — the SAME passthrough `engine._assemble` already honours for 'Gross Payroll'.
    Unknown keys are ignored (a typo cannot invent a P&L line); empty labels are ignored. Mutates
    and returns `lines`. This is what puts 'Residual' on the Total side while Boost keeps
    'MI residual income' — per-org config, no carrier branch anywhere."""
    for key, label in (labels or {}).items():
        k, v = str(key).strip(), str(label).strip()
        if k and v and k in (lines or {}):
            lines[k]["label"] = v
    return lines


# ── A SPIFF PAID LATE BELONGS TO THE ACTIVATION THAT EARNED IT (owner directive 2026-09-09) ──────
# Owner, verbatim: "not sure what retrto active post paid spiff is im assuming spiff paid later but
# it must be assigned to a phone number or imei or order actiavted at a certain store".
#
# He is right about the principle, and the data answers only half of it. MEASURED, org 854f6d7b…,
# August 2026, the 230 `'Retroactive Postpaid Spiff'` rows ($3,794.56, which now book to
# `carrier_comm` because the owner added the family to `pl_ma_spiff_order_types`):
#   • STORE — YES. All 230 carry `account_id`, and all 230 resolve to a store through the mig-314
#     account→store index. Nothing is company-wide; nothing is allocated by a formula.
#   • REP — YES. All 230 carry `user_name` (42 distinct clerk logins).
#   • WHEN PAID — YES. All 230 carry `tx_date`, all inside August.
#   • THE ACTIVATION — NO. Every product_name is a MONTH-1 "… New Activation Commission", i.e. an
#     activation-month spiff arriving late, exactly as the owner assumed. But the row cannot be
#     pointed AT that activation: `raw_ma_daily_tx` has no imei and no mdn, and its `order_number`
#     matches NOTHING — not `raw_ma_commission.activation_order` (0 of 230 against all 2,522
#     activation orders we hold, June–September), not `merchant_invoice`, `platform_tx_id`,
#     `pos_invoice` or `external_ref` (0 each), and not any other daily-tx row: each of the 230
#     order numbers appears exactly once in 56,515 rows spanning February–September.
#     ⚠ This is NOT special to the retroactive family — it is how the whole PAYOUT side of this feed
#     is keyed. `order_number` matches an activation order ONLY on `'Activation Order'` rows (1,735
#     of 4,995); across `Postpaid Residual Order` (19,790), `PostPaid Additional Spiff` (11,060),
#     `Sales Order` (10,758), `Postpaid Promo Order` (3,707) and every other family the match rate
#     is 0.0%. So the mig-308 hop-2 premise ("one order = activation row + MONTH-n rows +
#     adjustments", `sale_installment_engine.build_ma_tx_index`) does not hold for this tenant's
#     export: each payout row carries its own transaction id, so `build_ma_tx_index[order]['months']`
#     can never be populated for an order whose activation row the same index holds. REPORTED as a
#     live-data fact, not worked around in code.
#
# WHAT THE FEED WOULD HAVE TO CARRY: the activation's own identifier on the payout row — the same id
# space as `raw_ma_commission.activation_order` / the `'Activation Order'` rows' `order_number` — or
# an `imei`/`mdn` column. With either, the month a late spiff belongs to becomes a lookup and the
# `activation_period` below stops being None. WITHOUT it, matching a $15.00 retroactive row to one
# of a store's month-old $15.00 activations by amount+plan is a GUESS, and a guess that looks
# precise is worse than a stated absence — so this function never makes one.
ATTRIBUTION_NO_ACTIVATION_REASON = (
    "activation not identifiable — the payout row carries no imei/mdn and its order_number "
    "matches no activation order in any feed")


def _norm_order(v):
    """Trim + strip an Excel-float trailing '.0'. The SAME normalization the mig-308 join owner
    (`sale_installment_engine._norm_order`) applies to `activation_order` ↔ `order_number`; it is
    restated here as two lines rather than importing that heavy module, so this stays a pure,
    DB-free read-out. NOT digit-only — order numbers can be alphanumeric."""
    s = str(v or "").strip()
    return s[:-2] if s.endswith(".0") else s


def ma_payout_attribution(rows, activation_orders=None, store_index=None, activation_period=None):
    """PURE: raw_ma_daily_tx payout rows → what each order-type family CAN honestly be attributed
    to, and what it cannot.

    A READ-OUT beside `ma_tx_bookings` / `ma_tx_coverage` — not a second join and not a second
    booking path. It reports which rows the EXISTING mig-308 activation_order ↔ order_number linkage
    reaches, and names the absence for the rest. It moves no dollar.

      rows              — raw_ma_daily_tx dicts (order_type, order_number, account_id, user_name,
                          tx_date, retail_cost).
      activation_orders — known activation order ids (`raw_ma_commission.activation_order` ∪ the
                          `'Activation Order'` rows' `order_number`). None/empty ⇒ nothing links.
      store_index       — {account_id: store} (`canonical_store_index`). None ⇒ no store is claimed
                          for any row; a store is NEVER inferred from anything else.
      activation_period — {activation_order: period} so a linked late spiff can be reported against
                          the month it was EARNED in. Absent ⇒ no period is claimed.

    Returns {"families": [{order_type, rows, amount, stores, reps, dated, linked_rows,
                           linked_amount, unlinked_rows, unlinked_amount, store_resolved_rows,
                           store_unresolved_rows, activation_periods, reason}, …],
             "rows", "amount", "linked_amount", "unlinked_amount", "store_resolved_amount"}
    ordered biggest-|amount| first. `amount` is money TO the dealer (−retail_cost) — the same sign
    convention `ma_tx_bookings` books with. `reason` is set only for a family with unlinked rows."""
    known = {_norm_order(o) for o in (activation_orders or [])} - {""}
    idx = {str(k).strip(): v for k, v in (store_index or {}).items() if str(k).strip()}
    per = {}
    for r in rows or []:
        r = r or {}
        ot = str(r.get("order_type") or "").strip()
        fam = per.setdefault(ot, {"order_type": ot, "rows": 0, "amount": 0.0,
                                  "stores": set(), "reps": set(), "dated": 0,
                                  "linked_rows": 0, "linked_amount": 0.0,
                                  "unlinked_rows": 0, "unlinked_amount": 0.0,
                                  "store_resolved_rows": 0, "store_unresolved_rows": 0,
                                  "activation_periods": set()})
        amt = -safe_float(r.get("retail_cost"))
        fam["rows"] += 1
        fam["amount"] += amt
        store = idx.get(str(r.get(_store_col(_MA_DAILY_TX_TABLE)) or "").strip())
        if store:
            fam["stores"].add(store)
            fam["store_resolved_rows"] += 1
        else:
            fam["store_unresolved_rows"] += 1
        rep = str(r.get("user_name") or "").strip()
        if rep:
            fam["reps"].add(rep)
        if str(r.get("tx_date") or "").strip():
            fam["dated"] += 1
        order = _norm_order(r.get("order_number"))
        if order and order in known:
            fam["linked_rows"] += 1
            fam["linked_amount"] += amt
            p = (activation_period or {}).get(order)
            if p:
                fam["activation_periods"].add(str(p))
        else:
            fam["unlinked_rows"] += 1
            fam["unlinked_amount"] += amt
    out = []
    for fam in per.values():
        fam["stores"] = sorted(fam["stores"])
        fam["reps"] = sorted(fam["reps"])
        fam["activation_periods"] = sorted(fam["activation_periods"])
        for k in ("amount", "linked_amount", "unlinked_amount"):
            fam[k] = round(fam[k], 2)
        fam["reason"] = ATTRIBUTION_NO_ACTIVATION_REASON if fam["unlinked_rows"] else None
        out.append(fam)
    out.sort(key=lambda fm: (-abs(fm["amount"]), fm["order_type"]))
    return {"families": out,
            "rows": sum(fm["rows"] for fm in out),
            "amount": round(sum(fm["amount"] for fm in out), 2),
            "linked_amount": round(sum(fm["linked_amount"] for fm in out), 2),
            "unlinked_amount": round(sum(fm["unlinked_amount"] for fm in out), 2),
            "store_resolved_amount": round(
                sum(fm["amount"] for fm in out if not fm["store_unresolved_rows"]), 2)}


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE GROSS-PROFIT REPORT READS THE SAME BOOKINGS THE P&L BOOKS (owner bug report 2026-09-21)
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# Owner, verbatim: "for lucelink why does the gross profit report and the p&l entries dont match,
# the m1 commision is different in both and also the gross profit shows company level commission it
# shoudl show store level as it is paid on store level".
#
# MEASURED (org 854f6d7b…, August 2026), the two reports shared LITERALLY NO DOLLARS:
#
#   GP Commission column                         241,853.82   ← −Σ raw_ma_commission components
#     − rebate            → P&L contra-COGS     −251,946.31
#     − wallet funding    → P&L balance sheet    +43,445.63
#     − device margin     → its own P&L line      −6,160.00
#     − consumer financing→ its own P&L line        −599.99
#     − sheet spiff_m1..m6 (SUPPRESSED in P&L)   −26,593.15
#     ───────────────────────────────────────────────────
#     dollars in common with P&L carrier_comm          0.00
#   P&L carrier_comm (daily-tx cash)              98,656.37   ← a feed the GP column never opened
#
#   GP "1st Month" $23,271.90  vs  P&L "M1" $2,300.40   — a $20,971.50 gap on the owner's own tile.
#
# THREE facts were involved and ALL THREE already had a home here; the GP path just never read them:
#   · WHICH BASIS the org books — `pl_ma_month_spiff_source` (mig 314). GP had no basis switch at
#     all, so the tenant's stated policy was honoured in one report and ignored in the other.
#   · WHAT COUNTS AS COMMISSION — `commission_received_lines()`. The GP column carried the device
#     rebate and the wallet funding the owner had already ruled out of the P&L (2026-09-08 "dont
#     count any rebate received in the commission", mig 992; 2026-08-10 wallet funding → the
#     `distributor_clearing` balance-sheet line). One report was fixed, its sibling was not.
#   · WHICH STORE a dollar belongs to — the mig-314 account→store index. Every August sheet row
#     carries `merchant_account_id` and 20 of 20 accounts resolve through `canonical_store_index`;
#     the company-wide row was never a data limitation, only a stale code path.
#
# SO THE MONEY NOW COMES FROM THE BOOKINGS THEMSELVES. `gp_carrier_income` runs the very functions
# `coa.build_inputs` runs — `ma_commission_bookings` + `ma_tx_bookings`, same config, same
# precedence, same signs — and FILES each booking into the Gross Profit column that already means
# that thing. It re-sums no feed. A dollar the P&L books and a dollar the GP report shows are now
# the SAME dollar, by construction, and the parity is pinned by
# `backend/harness_gp_pnl_commission_parity.py` under BOTH basis settings.
#
# BOTH BASES, LABELLED (owner decision 2026-09-21). The money column is the basis the org BOOKS, so
# GP and the P&L agree to the cent. The other basis rides alongside as a labelled read-out that
# books nothing — `ma_earned_month_ladder` (what the sheet says was EARNED at activation) and
# `ma_received_month_ladder` (what the cash rows say was RECEIVED). The received ladder is the one
# that can reach M7..M12+: the sheet has six spiff columns and structurally never can.

# A P&L line key → the Gross-Profit column that already means the same thing. These are P&L line
# keys (structural), never carrier or tenant names — RULE TWO is untouched.
GP_INCOME_COLUMNS = {
    "carrier_comm":         "comm",   # M1..M12+ month spiffs / bounties
    # The trailing-leg half of the same money (§COMMCALC-15). It is the SAME commission in the SAME
    # GP column: splitting the P&L line must not move one dollar of Gross-Profit revenue, and a
    # revenue line this map does not know would land in the honest `unmapped` column instead.
    "carrier_comm_trailing": "comm",
    "fee_income":           "comm",   # fee margin — commission_received_lines() counts it as commission
    "mi_income":            "mi",     # residual (labelled "Residual" on the MA side)
    "atu_income":           "atu",    # legacy airtime fold (pre-mig-309 orgs)
    "ma_merchant_discount": "atu",    # airtime margin — its own P&L line since mig 309
    "mdf_income":           "mdf",    # MDF / market spiffs
}
# A revenue line the Gross Profit report has no column for lands HERE — the report's existing
# "money that arrived and no bucket claims it" column. It is counted in Total Rev, so GP revenue
# still equals the P&L's MA revenue to the cent, and it is NAMED in `filed` below rather than
# quietly folded into a column that would mean something else.
GP_INCOME_FALLBACK_COLUMN = "unmapped"
# Why a booking is NOT Gross-Profit revenue at all. Each is an owner ruling already applied to the
# P&L; this is the same ruling reaching the second report, not a new rule.
GP_NOT_REVENUE_REASONS = {
    "device_rebate": ("device-purchase rebate — nets against Device cost inside COGS, never "
                      "commission (owner 2026-09-08)"),
    "distributor_clearing": ("wallet funding — an entity-level settlement that books to the balance "
                             "sheet, not revenue (owner ruling 2026-08-10)"),
}
GP_NOT_REVENUE_DEFAULT_REASON = "not a P&L revenue line"
# The two month-of-life bases are named ONCE, at the head of this module beside the switch that
# chooses between them and the per-rung resolver that reads it (`BASIS_EARNED` / `BASIS_RECEIVED` /
# `BASIS_LABELS` / `BASIS_PER_RUNG`, §COMMCALC-17). They used to be declared here as well — two
# copies of one fact, which is how a surface comes to name a basis the books are not on.
# The unknown-rung key is commission_legs' to define; this alias exists so the existing readers of
# `MONTH_UNKNOWN` in this module keep working, and it DEREFERENCES rather than restates it (§4a.2).
from app.modules.commcalc.commission_legs import LADDER_UNKNOWN as MONTH_UNKNOWN


def pl_revenue_lines():
    """The P&L line keys in the REVENUE section, read from `coa.PL_SPEC` — the ONE place the
    statement's shape is declared. Deliberately NOT a literal copy: a line that moves section in
    coa must move here with it, or the two would drift exactly the way GP and the P&L drifted."""
    from app.modules.account.coa import PL_SPEC
    return tuple(spec[0] for spec in PL_SPEC if len(spec) > 2 and spec[2] == "revenue")


def gp_income_column(line, revenue_lines=None):
    """PURE: (gp_column, reason_not_revenue) for one booked P&L line key.

    A revenue line lands in the GP column that means the same thing, or in the honest fallback.
    A non-revenue line lands NOWHERE and carries the ruling that says why."""
    rev = set(revenue_lines if revenue_lines is not None else pl_revenue_lines())
    if line not in rev:
        return None, GP_NOT_REVENUE_REASONS.get(line, GP_NOT_REVENUE_DEFAULT_REASON)
    return GP_INCOME_COLUMNS.get(line, GP_INCOME_FALLBACK_COLUMN), None


def assert_commission_column_is_commission(revenue_lines=None):
    """The checked invariant behind the owner's two rulings: nothing outside
    `commission_received_lines()` may reach the Gross-Profit COMMISSION column, and in particular no
    rebate line and no device-margin line may. Raises AssertionError naming the offender — so a
    future edit cannot re-file a rebate as commission the way the GP report had."""
    commission = set(commission_received_lines())
    for line, col in GP_INCOME_COLUMNS.items():
        if col == "comm":
            assert line in commission, (
                "GP_INCOME_COLUMNS files %r into the Commission column, but it is not in "
                "commission_received_lines()" % line)
    for line in set(REBATE_LINES) | set(NON_COMMISSION_DEVICE_LINES):
        assert GP_INCOME_COLUMNS.get(line) != "comm", (
            "%r is a rebate / device line and may never reach the Commission column "
            "(owner 2026-09-08)" % line)
    return True


def ma_sheet_component_total(rows_or_sums):
    """PURE: the MA commission SHEET's payable total — money the dealer RECEIVES (positive).

    Accepts either the raw rows or an already-summed {component: value} map, and iterates the ONE
    audited component list (`residual_subs._MA_COMPONENTS`) with the feed's own sign convention
    (negative on the export = paid to the dealer). Every surface that used to write
    `-sum(... _MA_COMPONENTS)` for itself calls this instead."""
    if isinstance(rows_or_sums, dict):
        return round(-sum(safe_float(rows_or_sums.get(c)) for c in _rs._MA_COMPONENTS), 2)
    return round(-sum(sum(safe_float((r or {}).get(c)) for c in _rs._MA_COMPONENTS)
                      for r in (rows_or_sums or [])), 2)


def ma_commission_components(cfg=None):
    """PURE: ({components that ARE commission received}, {components that are NOT}).

    Derived from the SAME two facts the P&L books with — `MA_COMMISSION_HEADS` (which line each
    component books to, with the org's rebate route) and `commission_received_lines()` (which lines
    are commission received). No surface needs its own list of "the commission columns" again; the
    2026-09-08 ruling that a rebate is not commission, and the 2026-08-10 ruling that wallet funding
    is a balance-sheet settlement, both reach every caller through this one function."""
    cfg = cfg if cfg is not None else default_config()
    reb_line, _sign = rebate_route(cfg)
    commission = set(commission_received_lines())
    yes, no = [], []
    for c in _rs._MA_COMPONENTS:
        if c == "wallet_funding":
            line = "distributor_clearing"           # balance sheet, never revenue
        elif c == "rebate":
            line = reb_line
        else:
            line = (MA_COMMISSION_HEADS.get(c) or (None, None))[0]
        (yes if line in commission else no).append(c)
    return tuple(yes), tuple(no)


def ma_sheet_spiff_total(row_or_sums):
    """PURE: the MA commission SHEET's spiff total — money the dealer RECEIVES (positive) — over
    `SPIFF_COMPONENTS`, which is itself derived from `MA_COMMISSION_HEADS`. No caller counts the
    sheet's spiff columns with a hardcoded `range(1, 7)` any more: that count is why no
    sheet-fed surface could ever display M7..M12, and it is a second copy of a fact this module
    already holds. Accepts one row, a list of rows, or an already-summed {component: value} map."""
    if isinstance(row_or_sums, dict):
        return round(-sum(safe_float(row_or_sums.get(c)) for c in SPIFF_COMPONENTS), 2)
    return round(-sum(sum(safe_float((r or {}).get(c)) for c in SPIFF_COMPONENTS)
                      for r in (row_or_sums or [])), 2)


def _ladder_add(dst, month, amount, store=None):
    """Tally one dollar into a {month-key: amount} ladder (+ the per-store ladder). PURE."""
    from app.modules.commcalc import commission_legs as _legs
    key = _legs.ladder_key(month)      # ONE home for the rung key (commission_legs, §4a.2)
    dst["months"][key] = round(dst["months"].get(key, 0.0) + amount, 2)
    dst["total"] = round(dst["total"] + amount, 2)
    per = dst["by_store"].setdefault(store or "", {"months": {}, "total": 0.0})
    per["months"][key] = round(per["months"].get(key, 0.0) + amount, 2)
    per["total"] = round(per["total"] + amount, 2)


def _empty_ladder(basis):
    return {"basis": basis, "basis_label": BASIS_LABELS.get(basis, basis),
            "months": {}, "total": 0.0, "by_store": {}}


def ma_earned_month_ladder(rows, cfg=None, store_index=None, leg_cfg=None):
    """PURE read-out (books NOTHING): what the MA commission SHEET says was EARNED, by month-of-life
    and by store.

    The month of a spiff column is decided by `commission_legs.ma_field_leg` — the module that
    already owns "which column is which month" for the whole platform — so this cannot invent a
    second mapping. Amounts use the same sign flip the bookings use. Store grain comes from the
    caller's `canonical_store_index`; an account the index does not know keeps the honest ''
    (company-wide) key, exactly as the P&L leaves it company-wide."""
    from app.modules.commcalc import commission_legs as _legs
    cfg = cfg if cfg is not None else default_config()
    attribute = bool(cfg.get("store_attribution"))
    idx = {str(k).strip(): v for k, v in (store_index or {}).items() if str(k).strip()}
    out = _empty_ladder(BASIS_EARNED)
    for r in rows or []:
        r = r or {}
        store = idx.get(str(r.get(_store_col("raw_ma_commission")) or "").strip(),
                        "") if attribute else ""
        for c in SPIFF_COMPONENTS:
            amt = -safe_float(r.get(c))
            if not amt:
                continue
            _bucket, month = _legs.ma_field_leg(c, leg_cfg)
            _ladder_add(out, month, amt, store)
    return out


def ma_received_month_ladder(rows, pnl_cfg=None, cfg=None, store_index=None):
    """PURE read-out (books NOTHING): what the daily-transaction CASH rows say was RECEIVED, by
    month-of-life and by store.

    Runs `ma_tx_bookings` — the same classifier, the same precedence, the same shared
    `commission_ledger.month_leg_of` — with `month_spiff_source` forced to 'daily_tx' so the
    ladder EXISTS even for an org that books the sheet basis. Forcing it here can never move money:
    this function returns a read-out and books nothing. M1..M12+ come from the data, so this is the
    only one of the two bases that can reach M7 and beyond."""
    cfg = dict(cfg if cfg is not None else default_config())
    cfg["month_spiff_source"] = BASIS_RECEIVED
    # …and the per-rung map is cleared with it (mig 1087). A rung this org books from the SHEET is
    # suppressed in the BOOKS, not in this read-out: the whole point of carrying both bases is that
    # the other feed's figure stays visible beside the booked one.
    cfg["month_spiff_source_by_rung"] = {}
    idx = {str(k).strip(): v for k, v in (store_index or {}).items() if str(k).strip()}
    attribute = bool(cfg.get("store_attribution"))
    out = _empty_ladder(BASIS_RECEIVED)
    # THE RUNG IS THE BOOKING'S OWN, handed out in lockstep — never sliced back out of the 'M<n>'
    # DETAIL STRING. Parsing the label this module just wrote is a second derivation of the rung
    # (§COMMCALC-15 forbids it by name), and it silently loses every rung whose detail is not that
    # shape. `legs[i]` is `(bucket, month)` for `bookings[i]`, from the one `month_leg_of` call
    # `ma_tx_bookings` already makes.
    legs = []
    for (line, acct, amt, _detail), (_bucket, month) in zip(
            ma_tx_bookings(rows, pnl_cfg, cfg, legs=legs), legs):
        if line != "carrier_comm" or not amt:
            continue
        store = idx.get(str(acct or "").strip(), "") if attribute else ""
        _ladder_add(out, month, amt, store)
    return out


def gp_carrier_income(comm_rows, tx_rows, pnl_cfg=None, cfg=None, store_index=None,
                      revenue_lines=None, leg_cfg=None):
    """PURE: the Gross-Profit report's MA/VidaPay carrier income, READ OUT OF THE BOOKINGS the P&L
    books — never a second sum of the raw feeds.

      comm_rows / tx_rows — raw_ma_commission / raw_ma_daily_tx dicts, the SAME selects
                            `coa.build_inputs` makes.
      pnl_cfg             — `residual_subs.load_ma_pnl_config` (mig 309).
      cfg                 — `load_config` (mig 314/934/996). Its `month_spiff_source` decides which
                            basis is MONEY; both bases are reported either way.
      store_index         — `canonical_store_index` ({account: canonical store address}). Absent, or
                            an account it does not know, keeps the honest '' company-wide key.

    Returns:
      by_store  {store or '': {comm, mi, atu, mdf, unmapped, months, m1, trailing, unsplit}}
      totals    the same keys, summed
      months    the BOOKED basis's month ladder, which explains `comm` exactly
      basis / basis_label / earned / received     — both bases, labelled
      filed     [{line, amount, column}]          — where every revenue dollar went
      excluded  [{line, amount, reason}]          — what is NOT GP revenue, and the ruling that says so
      lines     {line: amount} for every MA booking, so nothing is anonymous

    IDENTITY (pinned by harness_gp_pnl_commission_parity.py): for every store,
    m1 + trailing + unsplit == comm, and Σ(booked-basis months) + fee_income == comm."""
    assert_commission_column_is_commission(revenue_lines)
    cfg = cfg if cfg is not None else default_config()
    rev = tuple(revenue_lines if revenue_lines is not None else pl_revenue_lines())
    idx = {str(k).strip(): v for k, v in (store_index or {}).items() if str(k).strip()}
    attribute = bool(cfg.get("store_attribution"))
    basis, basis_label = booked_basis(cfg)
    columns = ("comm", "mi", "atu", "mdf", GP_INCOME_FALLBACK_COLUMN)

    by_store, totals, lines = {}, {c: 0.0 for c in columns}, {}
    filed, excluded = {}, {}
    fee_by_store = {}

    def _cell(store):
        return by_store.setdefault(store or "", {c: 0.0 for c in columns})

    for line, acct, amt, _detail in (list(ma_commission_bookings(comm_rows, cfg))
                                     + list(ma_tx_bookings(tx_rows, pnl_cfg, cfg))):
        amt = round(safe_float(amt), 2)
        if not amt:
            continue
        lines[line] = round(lines.get(line, 0.0) + amt, 2)
        col, why = gp_income_column(line, rev)
        if col is None:
            e = excluded.setdefault(line, {"line": line, "amount": 0.0, "reason": why})
            e["amount"] = round(e["amount"] + amt, 2)
            continue
        store = idx.get(str(acct or "").strip(), "") if attribute else ""
        cell = _cell(store)
        cell[col] = round(cell[col] + amt, 2)
        totals[col] = round(totals[col] + amt, 2)
        f = filed.setdefault(line, {"line": line, "amount": 0.0, "column": col})
        f["amount"] = round(f["amount"] + amt, 2)
        if line == "fee_income":
            fee_by_store[store] = round(fee_by_store.get(store, 0.0) + amt, 2)

    earned = ma_earned_month_ladder(comm_rows, cfg, idx, leg_cfg)
    received = ma_received_month_ladder(tx_rows, pnl_cfg, cfg, idx)
    # The ladder the BOOKS carry, rung by rung from the feed that states it (mig 1087). With one
    # feed for all rungs this IS the chosen read-out, so the payload does not move for an org that
    # declared nothing; under per-rung sourcing it is the mix, which is what keeps "the ladder
    # explains the Commission column" true (the identity asserted below).
    booked = booked_month_ladder(earned, received, cfg, leg_cfg)

    # The month ladder explains the Commission column. `fee_income` carries no month-of-life at all,
    # so it sits in the SAME honest `unsplit` bucket the GP leg split has always used for money whose
    # source states no month — never guessed into M1.
    for store, cell in by_store.items():
        months = dict((booked["by_store"].get(store) or {}).get("months") or {})
        cell["months"] = months
        cell["m1"] = round(months.get("1", 0.0), 2)
        cell["trailing"] = round(sum(v for k, v in months.items()
                                     if k != MONTH_UNKNOWN and k != "1"), 2)
        cell["unsplit"] = round(cell["comm"] - cell["m1"] - cell["trailing"], 2)

    # WHAT IS IN `unsplit`, named. The GP page renders this beside the two legs so an unexplained
    # pile of money can never sit next to the numbers the owner reads. Under the old contract this
    # was the six margin columns; under this one the margins are not in the column at all, and the
    # only money without a month-of-life is an unlabelled spiff row and the fee margin.
    unsplit_fields = []
    if booked["months"].get(MONTH_UNKNOWN):
        unsplit_fields.append("%s (spiff rows whose label names no month)" % _SPIFF_OTHER_DETAIL)
    if lines.get("fee_income"):
        unsplit_fields.append("fee_income (fee margin carries no month-of-life)")

    return {
        "by_store": by_store,
        "totals": totals,
        "unsplit_fields": unsplit_fields,
        "months": dict(booked["months"]),
        "basis": basis,
        "basis_label": basis_label,
        # WHICH FEED states each rung, for a surface that must explain a mixed basis (mig 1087).
        # `{}` for an org on one feed for all rungs.
        "rung_sources": month_spiff_rung_sources(cfg),
        # …and a declared rung whose feed sent NOTHING this period, named rather than read as 0.00.
        "rung_source_gaps": rung_source_gaps(cfg, {BASIS_EARNED: bool(comm_rows),
                                                   BASIS_RECEIVED: bool(tx_rows)}),
        "earned": earned,
        "received": received,
        "filed": sorted(filed.values(), key=lambda f: (-abs(f["amount"]), f["line"])),
        "excluded": sorted(excluded.values(), key=lambda e: (-abs(e["amount"]), e["line"])),
        "lines": lines,
        "store_attributed": attribute,
        "company_wide": {c: round((by_store.get("") or {}).get(c, 0.0), 2) for c in columns},
        "stores_resolved": sorted(s for s in by_store if s),
    }
