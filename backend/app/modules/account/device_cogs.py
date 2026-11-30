"""Device / handset COGS — INVOICE-FIRST recognition (owner policy 2026-07-30 §9, ruling K3 2026-08-10).

WHY THIS MODULE EXISTS
----------------------
`coa.build_inputs` derived device cost from the POS only, as sale-line `ext_price − gp`. On a
subsidised handset that is not merely imprecise, it is the wrong sign: measured on luxelink July 2026,
`raw_sales` dept `BrandedHandset` / cat `KittedBranded` gives ext 23,289.18 − gp 25,625.51 =
**−$2,336.33**, because B2B Soft records the POST-SUBSIDY cost. So the phones a dealer buys were
absent from the books entirely (luxelink July `device_cost` = $234.00, all of it SIM kits) while the
distributor's rebate sat in income with nothing to offset.

The policy of record already resolved how to fix it and the flip was HELD as "Option C". Owner ruling
K3 released it. This module is that flip, isolated so the recognition rule is testable on its own.

THE RULE (policy §9 C1/C2/C3)
----------------------------
1. **Invoice-first.** Cost comes from the distributor invoice whenever one is in the system.
2. **Sale-time fallback.** POS `ext − gp` ONLY when no invoice covers the period.
3. **Dedup by IMEI.** One physical handset is charged to COGS exactly once.
4. **Consignment (VIP).** The amount VIP billed IS the consignment COGS; `owed_to_vip` stays a
   liability until the unit sells (that treatment is untouched here).
5. **Periodic inventory.** Period-end unsold units are a balance-sheet asset, not COGS.

CARRIER-AGNOSTIC BY DATA, NEVER BY TENANT NAME
---------------------------------------------
Same discipline as `coa`'s residual fallback: each source is tried, and whichever the org actually HAS
is the one that answers. A VidaPay tenant has `raw_ma_*`; a VIP/Boost tenant has
`asset_ledger`/`vip_invoices`. No branch anywhere reads a tenant name, and the whole module is gated by
`account_config.device_cogs_mode` (mig 621) which DEFAULTS TO 'off' — so every org is byte-identical
until a tenant is explicitly switched on.

⚠️ THE UN-LINKABLE REMAINDER IS COUNTED, NEVER ASSUMED ZERO
-----------------------------------------------------------
Policy §9 C1 carries an explicit caveat: the owner's "IMEI means never duplicate" premise fails for
rows that cannot be linked. `raw_ma_fulfillment` has **no IMEI column** — it prices by product name and
reaches an IMEI only through an activation. So every return carries `meta` reporting exactly what could
NOT be priced. luxelink July 2026, measured: 787 activation rows → **746 distinct IMEIs** (41 duplicate
rows dropped — verified same SKU, same date, i.e. a line/AAL pair that would otherwise charge one
handset twice) → **599 priced = $137,185.10**, with **147 IMEIs unpriced** (mostly
`sku='Product Not Available'`, which are SIM-only/BYOD activations carrying $0 rebate, not handsets).

📌 $137,185.10 is the IMEI-DEDUPED figure and is the policy-correct one. The $142,033.93 quoted in the
formula book §C was measured WITHOUT dedup (all 787 rows) and is $4,848.83 too high. Dedup is a policy
requirement, so the lower figure governs; see the handoff for the net-income consequence.

GRAIN — READ THIS BEFORE TRUSTING A PER-STORE DEVICE MARGIN
-----------------------------------------------------------
`raw_ma_commission` carries `merchant_account_id`, **not a store address**. MA device COGS was
therefore booked **company-wide**, exactly like PayGo and the MA residual — resolving an account id
as a store by GUESSING is the phantom-store failure PayGo taught us. The condition this paragraph
set ("until account_id → store_address is mapped") is now MET where the data provides it: the
dealer's own `raw_ma_fulfillment` sheet carries both `tspid` (the account) and `business_address`
on every order row, and mig 314 adds an owner-pinned override table
(`ma_account_store_map`). When the caller passes that index (`ma_acct_index`, built by
`ma_store_pnl.load_store_index` and gated by `commission_org_config.pl_ma_store_attribution`),
MA device cost books per store; any account the index cannot name STAYS company-wide — mapped
beats guessed, honest beats mis-attributed. No index passed ⇒ company-wide, byte-identical to
the pre-314 behaviour. (Owner spec 2026-09-02: "rebates and phone cost are not being captured
per store".)
"""
import logging

from app.modules.commcalc.calculator import safe_float
# The SAME literal honest-absence marker the MA daily-tx coverage read-out uses (mig 312 /
# §COMMCALC-11), for `ma_fulfillment_coverage` below. Dereferenced, never copied: one fact, one
# home (owner directive 2026-09-20).
from app.modules.account.ma_store_pnl import NO_RULE_REASON as _NO_RULE_REASON

_log = logging.getLogger(__name__)

# ── WHICH FULFILLMENT ROWS PRICE A HANDSET — THE ONE TEST (owner report 2026-10-19) ─────────────
# Owner, on LuxeLink September 2026: *"how come the device cost is less than the device rebate"* —
# Device cost $164,730.35 against Device purchase rebates −$180,191.91 on the Chicago company.
#
# THE CLASS, named rather than the instance. A handset's REBATE books off `raw_ma_commission`, one
# row at a time, unconditionally. Its COST books only when the same handset's `sku` can be priced
# off `raw_ma_fulfillment` — and an order-type ALLOWLIST decided, silently, which fulfillment rows
# were allowed to carry a price at all. A vendor order-type family nobody had added to it priced
# NOTHING, so every handset bought under it booked a rebate against a cost of zero and the
# contra-COGS overtook the COGS it was meant to net against. Measured on LuxeLink September 2026:
# 71 of the 77 unpriced handsets were certified-pre-owned iPhones bought under a second order-type
# family the distributor opened after the allowlist was written — $26,299.29 of real cost dropped,
# against $27,449.27 of rebate that booked regardless.
#
# So the NAME LIST IS NOT THE MECHANISM ANY MORE. A fulfillment row prices a handset when the two
# feeds AGREE that it is one: its `product_name` is a `sku` that a handset actually ACTIVATED under
# on `raw_ma_commission`. That is evidence, not vocabulary — it carries no distributor, carrier or
# tenant name (RULE TWO), it cannot drop a price the cost side would have used (a sku that is not
# activated is never looked up), and the day the distributor opens a third family it prices itself.
# Verified on LuxeLink's whole fulfillment sheet, Jun–Oct 2026: the derived test reproduces the
# allowlist exactly where the allowlist was right (917 'Branded Handset' rows: 24 of 24 product
# names matched) and supplies the family it had missed (108 rows: 8 of 8 matched), while the SIM
# kits and the charge cables match nothing and stay out, as they always did.
#
# The allowlist stays as the FALLBACK, byte-identical, for the one caller that prices without a
# commission feed to take evidence from. Evidence only ever ADDS.
_MA_DEVICE_ORDER_TYPES = {"branded handset"}


def ma_device_product_names(comm_rows):
    """PURE: `raw_ma_commission` rows -> the lowercased set of `sku`s handsets actually activated
    under. This is the evidence `ma_unit_price_from_rows` prices on; `_MA_UNKNOWN_SKU` (the
    distributor's own "we could not name it", which is a SIM-only/BYOD line and never a handset)
    is excluded, so it can never licence a price."""
    out = set()
    for r in comm_rows or []:
        sku = str((r or {}).get("sku") or "").strip().lower()
        if sku and sku != _MA_UNKNOWN_SKU:
            out.add(sku)
    return out


def ma_fulfillment_coverage(rows, device_names=None, reasons=None):
    """PURE: `raw_ma_fulfillment` rows -> every order-type family, named, with what it did.

    The fulfillment-side twin of `ma_store_pnl.ma_tx_coverage` (§COMMCALC-11), and a COVERAGE
    READ-OUT only: it re-runs the very same test `ma_unit_price_from_rows` runs and reports the
    result per family. It prices nothing and books nothing.

    `reasons` is the org's own {order_type: stated reason} — the SAME config the daily-tx coverage
    reads (`ma_store_pnl.load_unbooked_reasons`), dereferenced rather than copied — for the
    families that are deliberately not handsets. A family that prices nothing and carries no stated
    reason is the honest-absence case: it is REPORTED, with `NO_RULE_REASON`, never papered over.

    Returns {"families": [ {order_type, rows, qty, ext, device, reason}, ... ] (|ext| desc),
             "device_ext": float, "unruled_ext": float, "unruled": [order_type, ...]}
    """
    names = {str(n).strip().lower() for n in (device_names or ())}
    reasons = {str(k).strip().lower(): str(v) for k, v in (reasons or {}).items()}
    fam = {}
    for r in rows or []:
        r = r or {}
        ot = str(r.get("order_type") or "").strip()
        n = safe_float(r.get("number_ordered")) or 0.0
        p = safe_float(r.get("price")) or 0.0
        slot = fam.setdefault(ot.lower(), {"order_type": ot or "(blank)", "rows": 0, "qty": 0.0,
                                           "ext": 0.0, "priced": 0})
        slot["rows"] += 1
        slot["qty"] += n
        slot["ext"] += n * p
        if _ma_row_prices_a_device(r, names):
            slot["priced"] += 1
    out, unruled = [], []
    for low, slot in fam.items():
        slot["qty"], slot["ext"] = round(slot["qty"], 2), round(slot["ext"], 2)
        slot["device"] = bool(slot.pop("priced"))
        if slot["device"]:
            slot["reason"] = "handsets — priced into device cost"
        elif low in reasons:
            slot["reason"] = reasons[low]
        else:
            slot["reason"] = _NO_RULE_REASON
            unruled.append(slot["order_type"])
        out.append(slot)
    out.sort(key=lambda s: (-abs(s["ext"]), s["order_type"]))
    return {"families": out,
            "device_ext": round(sum(s["ext"] for s in out if s["device"]), 2),
            "unruled_ext": round(sum(s["ext"] for s in out
                                     if s["reason"] == _NO_RULE_REASON), 2),
            "unruled": sorted(unruled)}


def _ma_row_prices_a_device(r, device_names):
    """PURE: does this fulfillment row carry a handset's price? Evidence first (the two feeds agree
    the product is something a handset activated under), the order-type allowlist as the fallback
    for a caller with no commission feed to take evidence from. ONE test, two readers."""
    name = str((r or {}).get("product_name") or "").strip().lower()
    if not name:
        return False
    if device_names:
        return name in device_names
    return str((r or {}).get("order_type") or "").strip().lower() in _MA_DEVICE_ORDER_TYPES


# A `sku` the distributor could not name. These rows are SIM-only / BYOD activations, not handsets:
# on luxelink July all 160 carry $0 rebate. Excluded from the device count AND reported in `meta`.
_MA_UNKNOWN_SKU = "product not available"

# Fee-only categories on the consignment/asset ledger. These are already booked on `vip_fees` by
# `coa` and are NOT device cost. ONE HOME, dereferenced (owner directive 2026-09-20): the ASSET side
# of the same ledger (`balance_sheet.asset_ledger_unsold_cells` / `asset_ledger_purchases`) must take
# its population over EXACTLY this vocabulary, or the asset and the expense are two readings of two
# populations and the periodic-inventory identity stops being an identity. A second literal copy of
# this tuple anywhere in the account module is a build failure
# (`harness_device_inventory_cogs.py` §G).
FEE_CATEGORIES = ("PROCESSING FEE", "SHIPPING", "SIM KIT")

# ── THE ONE DEVICE-COST BASIS (owner report 2026-10-03, mig 1041, index §42.5) ──────────────────
# Owner, verbatim: *"these are not the right numbers, these numbers come from teh asset landing -
# first check how other stores are getting thier numbers and then fix platform wide - no bandaid"*
#
# ONE question — "on what basis does this org expense a handset?" — so ONE declaration per org and
# ONE resolution of it, of exactly the shape and precedence `distributor_payable_basis` already uses
# (mig 954): ORG OVERRIDE > CARRIER PRESET > the legacy floor. Never a carrier or tenant branch.
#
#   'pos'           sale-time point-of-sale cost (`ext − gp`). What every org books today.
#   'asset_ledger'  the ACCRUAL basis the owner asked for: the distributor's own per-unit charge off
#                   the asset-landing ledger, recognised in the month the unit SOLD, with the unsold
#                   units carried as a balance-sheet asset derived from the SAME ledger.
#
# NULL/'' is NOT a third basis — it is "not declared", and it resolves to `undeclared`, which
# reproduces today's behaviour for that org byte for byte, including the known double-book it leaves
# in place. That is what makes this change inert until the owner declares a basis per org.
#
# ── THE POS-SALE BASIS — SOLD MEANS SOLD (owner decision 2026-11-30, mig 1141, index §ACCOUNT-08) ─
# OWNER, on the decision card: *"Book it at the POS sale"* — the card read: "Matches your own rule
# (sold = sold). Costs stop lagging, but it restates September, October and November, so past profit
# figures change." He has seen and accepted that past profit figures move.
#
# HIS OWN RULE, from 2026-09-29: *"cogs will be those phones which are activated and sold"*. SOLD —
# which the platform measures every day at the point of sale — not "stamped sold by the distributor",
# which is what `asset_ledger.date_sold` actually means and which lags the sale by one to three
# weeks. Measured live 2026-11-30 (§ACCOUNT-07): 325 of the 340 ledger-known handsets the POS rang
# out on 11-19…11-30 still had no `date_sold`, against 0 of 554 for the 11-01…11-18 cohort, so
# ≈$156k of November's device cost sat outside the books and the month read as a $207,645.25 profit.
#
# WHAT CHANGES AND WHAT DOES NOT. This basis changes WHEN a handset's cost is recognised — the POS
# sale instead of the distributor's stamp. It does NOT change WHERE that cost is placed: every unit
# still goes through `cost_store` (§70), the one home, so no store's figure moves for a new reason.
# And it does not change WHAT the cost IS: the amount is still the distributor's own `owed_to_vip`
# for that IMEI, read off the same ledger.
#
# DUPLICATE CHECK, STATED (build gate). The matching is NOT rebuilt. "Which units did the POS sell
# this period, net of refunds?" already has ONE home — `commcalc/inventory_sold_recon`, which detects
# exactly these units as `SOLD_NOT_CLEARED` and which the P&L's COGS simply never asked. So:
#   · `inventory_sold_recon.sales_detail_index` is the pairing (net units, last sold day, per device);
#   · `device_cost_recon.device_key` is THE cross-source device key, injected, never re-spelled;
#   · `commcalc.router._sales_rows_union_txn` is THE pay-eligible, transaction-grain feed∪archive
#     union — the only union a money path may read (its own docstring), so the open month's
#     not-yet-promoted days are never invisible;
#   · `demand_projection.is_device_line` + `device_vocabulary.declared_device_departments` decide
#     which POS lines are a HANDSET — the org's OWN declaration, a REQUIRED argument with no house
#     default (§COMMCALC-49.10: a default that is really one tenant's vocabulary is the per-tenant
#     code RULE TWO forbids);
#   · `cost_store` (§70) is the placement, `FEE_CATEGORIES` the fee exclusion, and
#     `resolve_device_cost_basis` the one declaration home this basis joins.
# No new table, no new endpoint, no new feed, no second matcher and no second union.
DEVICE_COST_BASES = ("pos", "asset_ledger", "pos_sale")
BASIS_UNDECLARED = "undeclared"

DEVICE_COST_ESTIMATE_BASES = ("none", "model_median")
ESTIMATE_NONE = "none"
ESTIMATE_MODEL_MEDIAN = "model_median"

#: WHEN a handset's cost is recognised, carried on the resolution so a reader never infers it.
RECOGNITION_POS_COST = "pos_cost"                     # `ext − gp` at the sale (the legacy basis)
RECOGNITION_DISTRIBUTOR_STAMP = "distributor_stamp"   # `asset_ledger.date_sold` (mig 1041)
RECOGNITION_POS_SALE = "pos_sale"                     # the POS sale event, ledger price (mig 1141)

#: Why a unit's cost is what it is. Carried per unit so an ESTIMATE can never read as a measurement.
PRICED_LEDGER = "ledger"              # the distributor has billed this IMEI
PRICED_ESTIMATE = "estimate"          # it has not; the org's declared estimate basis valued it
PRICED_UNKNOWN = "unpriced"           # it has not, and nothing could value it — REPORTED, never $0


def resolve_device_cost_estimate_basis(org_value, basis):
    """PURE: the estimate basis for the units the distributor has not priced yet, resolved WITH the
    cost basis — never as a switch of its own.

    Only the POS-sale basis can HAVE unpriced units: the distributor's stamp and its price arrive in
    the same snapshot, so a unit recognised on `date_sold` is always priced, and the legacy POS basis
    reads no ledger at all. So every other basis resolves to 'none', whatever the column says, and an
    org cannot be left half-switched — the §42.7 rule applied to one more consequence.

    The house default FOR THE POS-SALE BASIS is 'model_median', and that is a deliberate choice with
    a measured reason: with 'none', November 2026 recognises only the 487 already-billed handsets
    ($179,555.13) and the 363 the POS sold but the distributor has not billed are merely REPORTED,
    so the month still reads +$197,485.61 and the owner's complaint is unanswered. It is a POLICY
    default (which valuation rule to apply), not a tenant's vocabulary, which is the one thing a
    house default is right for."""
    want = str(org_value or "").strip().lower()
    if basis != "pos_sale":
        return ESTIMATE_NONE
    if want in DEVICE_COST_ESTIMATE_BASES:
        return want
    return ESTIMATE_MODEL_MEDIAN


def resolve_device_cost_basis(org_basis, carrier_preset_basis=None, legacy_cogs_mode=None,
                             org_estimate_basis=None):
    """PURE. The WHOLE device-cost decision, as one dict, from one declaration.

    `org_basis`            the org's own `account_config.device_cost_basis` (mig 1041). None/'' =
                           NOT DECLARED (fall through), exactly like mig 954.
    `carrier_preset_basis` the basis the org's CARRIER declares, read through the ONE carrier-preset
                           store (`statement_engine.carrier_finance_preset`, key 'device_cost') — the
                           same lazy auto-assign mig 945/953/954 use, so a new tenant that picks its
                           carrier at onboarding is correct with no setup hook.
    `legacy_cogs_mode`     the org's pre-existing `account_config.device_cogs_mode` (mig 621). Read
                           ONLY here, so no caller can branch on it and reach a different answer.

    WHY ONE DICT AND NOT A FLAG. The accrual basis has three inseparable consequences, and shipping
    them as three config rows is how the platform would acquire a half-switched org: a tenant on
    accrual COGS whose cash line still books double-expenses every handset (index §42.1, ~$400k a
    month on the house org), and a tenant on accrual COGS without the asset side relieves an
    inventory nothing ever booked (§42.3). So the resolution returns all three together and
    `harness_device_inventory_cogs.py` §G fails the build if they can ever disagree:

      accrual              → recognise the distributor's per-unit charge, at `date_sold` on the
                             'asset_ledger' basis and at the POINT OF SALE on 'pos_sale' (mig 1141).
                             `recognition` says WHICH, so no caller ever has to infer it from the
                             basis name, and `estimate_basis` rides with it because only the POS-sale
                             recogniser can meet a unit the distributor has not billed yet.
      suppress_cash_cogs   → `vip_device_pay` (the PayGo cash settlement) leaves COGS. It is not
                             lost: the liability it settles is already carried on `owed_vip`, so
                             cash paid against a booked payable is a settlement, not an expense.
      ledger_inventory     → the BS `inventory` line is the as-of unsold value of the SAME ledger,
                             overriding `inventory_basis`, so the unit leaves inventory in the same
                             month and at the same cost basis it enters COGS.

    `cogs_mode` is what `device_cogs.resolve` is handed. On the accrual basis it is 'invoice', never
    'auto': when the landing report has not swept (live, 2026-10-03: the ledger's newest
    `acquired_date`/`date_sold` are both September) the month must render a DECLARED zero through the
    existing ruling-K3(b) `honest_zero` → `L['device_cost']['note']` passthrough, never a POS figure
    silently substituted for a stale feed and never a measured-looking $0.

    NEVER RAISES. Returns the undeclared resolution for anything it cannot read."""
    def _norm(v):
        v = str(v or "").strip().lower()
        return v if v in DEVICE_COST_BASES else ""

    basis, source = _norm(org_basis), "org override"
    if not basis:
        basis, source = _norm(carrier_preset_basis), "carrier preset"
    if not basis:
        legacy = str(legacy_cogs_mode or "off").strip().lower()
        if legacy not in ("off", "pos", "auto", "invoice"):
            legacy = "off"
        return {
            "basis": BASIS_UNDECLARED, "source": "legacy device_cogs_mode (no basis declared)",
            "cogs_mode": legacy, "accrual": False,
            "suppress_cash_cogs": False, "ledger_inventory": False,
            # An undeclared org on 'auto'/'invoice' already recognises the distributor's charge at
            # the distributor's own stamp — said out loud rather than left to be inferred.
            "recognition": (RECOGNITION_DISTRIBUTOR_STAMP if legacy in ("auto", "invoice")
                            else RECOGNITION_POS_COST),
            "estimate_basis": ESTIMATE_NONE,
            "legacy_cogs_mode": legacy,
            # An org left undeclared on 'auto'/'invoice' recognises the distributor's charge AND
            # still books the cash settlement in COGS. REPORTED on every statement rather than
            # silently corrected, because correcting it unasked would restate that org's books.
            "double_book_risk": legacy in ("auto", "invoice"),
        }
    # BOTH ledger bases are accrual and carry the SAME three inseparable consequences — only the
    # recognition EVENT differs. Writing it as a membership test rather than an equality is the
    # whole point: a third basis cannot be added that is accrual in COGS but not on the cash line
    # or the balance sheet, which is the half-switched org §42.7 exists to prevent.
    accrual = basis in ("asset_ledger", "pos_sale")
    recognition = (RECOGNITION_POS_SALE if basis == "pos_sale"
                   else RECOGNITION_DISTRIBUTOR_STAMP if basis == "asset_ledger"
                   else RECOGNITION_POS_COST)
    return {
        "basis": basis, "source": source,
        "cogs_mode": "invoice" if accrual else "off",
        "accrual": accrual,
        "suppress_cash_cogs": accrual,
        "ledger_inventory": accrual,
        "recognition": recognition,
        # Resolved HERE, with the basis, never as a switch of its own.
        "estimate_basis": resolve_device_cost_estimate_basis(org_estimate_basis, basis),
        "legacy_cogs_mode": str(legacy_cogs_mode or "").strip().lower() or None,
        "double_book_risk": False,
    }


# ── WHICH STORE CARRIES A HANDSET'S COST (owner directive 2026-10-10, index §70) ─────────────────
# OWNER, on the decision card: *"Move the cost"* — move device cost to the store the carrier paid,
# for the proven transfers.
#
# THE CLASS, named before the fix. "Which store does this handset's cost belong to?" had TWO
# authorities and nothing reconciled them per device: the distributor ledger books the cost to the
# STOCKING store (`asset_ledger.store`, the row this module reads), and the carrier statement pays
# the ACTIVATING store. A phone stocked at one door and sold at another therefore charged one store
# a cost whose reimbursement the carrier paid another — measured live (house org, Jun-Oct 2026): 468
# devices and $195,155.32 of cost, nets to $0.00 company-wide and restates per-store gross profit.
#
# ONE FACT, ONE HOME, DEREFERENCED. "Where was this device activated" is NOT answered here. It is
# §65's per-device verdict (`commcalc/device_reimb_recon.device_lines` -> `.activation_store_moves`),
# the same reconciliation the owner reads on the report, and this module takes its answer as DATA.
# A second opinion here — a join of its own, a store guess from the sale row — is the duplicate
# defect the index rules forbid, and it would let the report and the books disagree about where one
# phone was sold. `cost_store` below is the ONLY place a caller may turn that answer into a store.
#
# DECLARED, NEVER INFERRED, and OFF until declared: `account_config.device_cost_store_basis`
# (migration 1069). NULL/'' is not a third basis, it is "not declared", and it resolves to
# `stocking`, which is byte-identical to every figure this module produced before today.
DEVICE_COST_STORE_BASES = ("stocking", "activating")
STORE_BASIS_STOCKING = "stocking"
STORE_BASIS_ACTIVATING = "activating"
#: Why a device's cost sits where it does. Carried on every placement so a reader never has to guess
#: whether a store's cost moved, stayed, or could not be judged.
PLACED_LEDGER = "distributor_ledger_store"
PLACED_ACTIVATION = "carrier_paid_store"
PLACED_WITHHELD = "unmeasured_stays_put"


def resolve_device_cost_store_basis(org_value):
    """PURE. The whole "which store" decision, from one declaration. NEVER RAISES.

    `org_value` the org's own `account_config.device_cost_store_basis`. None/'' = NOT DECLARED.

    Returns `{"basis", "move", "source"}`. `move` is the single boolean every caller reads — kept
    with the basis rather than derived beside it, the same reason `resolve_device_cost_basis` returns
    its three consequences together: a caller that recomputes "should I move?" from the basis string
    is a second copy of this rule and will drift from it."""
    v = str(org_value or "").strip().lower()
    if v not in DEVICE_COST_STORE_BASES:
        return {"basis": STORE_BASIS_STOCKING, "move": False,
                "source": "house default (no basis declared)"}
    return {"basis": v, "move": v == STORE_BASIS_ACTIVATING, "source": "org declaration"}


def load_device_cost_store_basis(client, org_id):
    """The one READ of the one declaration. Each column its own defensive read (the mig-954 pattern):
    a pre-1069 database has no `device_cost_store_basis` column, every org stays undeclared, and
    every figure is byte-identical. NEVER raises."""
    raw = None
    try:
        rows = (client.schema("commcalc").table("account_config")
                .select("device_cost_store_basis").eq("org_id", org_id).limit(1).execute().data) or []
        if rows:
            raw = rows[0].get("device_cost_store_basis")
    except Exception:
        raw = None
    return resolve_device_cost_store_basis(raw)


def cost_store(ledger_store, device_id, activation):
    """PURE. THE ONE PLACE a device's cost is given a store. NEVER RAISES.

    `ledger_store`  the store the distributor ledger books this unit to (already resolved).
    `device_id`     the unit's identifier on that same row; falsy means no move is possible.
    `activation`    what `load_activation_index` returned — `{"move": bool, "move_to": {...},
                    "withheld": {...}}`, whose `move_to` is §65's own per-device verdict.

    Returns `{"store", "basis", "moved_from", "withheld"}`. `basis` names WHY, from the three
    PLACED_* reasons, so a caller can report the placement instead of inferring it. On the stocking
    basis, on a device §65 proved nothing about, and on any unreadable input, the answer is the ledger
    store — the figure this module has always produced. A cost is never left unplaced."""
    st = (str(ledger_store).strip() if ledger_store is not None else "") or None
    out = {"store": st, "basis": PLACED_LEDGER, "moved_from": None, "withheld": False}
    a = activation if isinstance(activation, dict) else {}
    if not a.get("move") or not st:
        return out
    dev = str(device_id or "").strip()
    if not dev:
        return out
    if dev in (a.get("withheld") or {}):
        out["basis"], out["withheld"] = PLACED_WITHHELD, True
        return out
    mv = (a.get("move_to") or {}).get(dev)
    to = str((mv or {}).get("to") or "").strip()
    if not to or to == st:
        return out
    return {"store": to, "basis": PLACED_ACTIVATION, "moved_from": st, "withheld": False}


def load_basis(client, org_id, carrier_preset=None):
    """The one READ of the one declaration. Every caller (coa.build_inputs, statement_engine,
    account/router) dereferences THIS — nothing else reads `device_cost_basis` or branches on
    `device_cogs_mode` (§G locks that). Each column is its own defensive read, the mig-954 pattern:
    a pre-1041 database simply has no `device_cost_basis` column and every org stays undeclared,
    i.e. byte-identical. NEVER raises."""
    org_basis, legacy, org_estimate = None, "off", None
    try:
        rows = (client.schema("commcalc").table("account_config")
                .select("device_cost_basis").eq("org_id", org_id).limit(1).execute().data) or []
        if rows:
            org_basis = rows[0].get("device_cost_basis")
    except Exception:
        org_basis = None
    # Its own defensive read (the mig-954 pattern): a pre-1141 database has no
    # `device_cost_estimate_basis` column, every org reads None, and the resolution is byte-identical.
    try:
        rows = (client.schema("commcalc").table("account_config")
                .select("device_cost_estimate_basis").eq("org_id", org_id).limit(1)
                .execute().data) or []
        if rows:
            org_estimate = rows[0].get("device_cost_estimate_basis")
    except Exception:
        org_estimate = None
    try:
        rows = (client.schema("commcalc").table("account_config")
                .select("device_cogs_mode").eq("org_id", org_id).limit(1).execute().data) or []
        if rows and str(rows[0].get("device_cogs_mode") or "").strip():
            legacy = str(rows[0]["device_cogs_mode"]).strip().lower()
    except Exception:
        legacy = "off"
    if carrier_preset is None:
        try:
            from app.modules.account import statement_engine as _se
            carrier_preset = _se.carrier_finance_preset(client, org_id, "device_cost")
        except Exception:
            carrier_preset = ""
    return resolve_device_cost_basis(org_basis, carrier_preset, legacy,
                                     org_estimate_basis=org_estimate)


def load_activation_index(client, org_id, period, basis=None):
    """The one READ of "where did the carrier activate each device this period".

    I/O ONLY. It dereferences §65's own assembly (`commcalc.router._device_line_reimb_run`, the one
    place that reads the carrier's per-line feed over the reimbursement lag window and reconciles it
    against the distributor ledger per device) and §65's own pure verdict reader
    (`device_reimb_recon.activation_store_moves`). It reconciles nothing itself and reads neither
    feed directly — a second assembly here would be two paths answering one question.

    Returns `{"move", "move_to", "withheld", "totals", "basis", "reason"}` — the shape
    `cost_store` consumes. NEVER RAISES, and it fails in the SAFE direction: on the stocking basis,
    or when the reconciliation cannot be read, `move` is False with the reason recorded, so every
    cost books exactly where it books today rather than half-moving on a partial answer."""
    res = basis if isinstance(basis, dict) else load_device_cost_store_basis(client, org_id)
    out = {"move": False, "move_to": {}, "withheld": {}, "totals": {},
           "basis": res.get("basis"), "basis_source": res.get("source"), "reason": ""}
    if not res.get("move"):
        out["reason"] = ("device cost books to the distributor ledger's store — no activating-store "
                         "basis is declared for this org")
        return out
    if not str(period or "").strip():
        out["reason"] = "no period to reconcile — cost books to the distributor ledger's store"
        return out
    try:
        from app.modules.commcalc import router as _crouter
        from app.modules.commcalc import device_reimb_recon as _drr
        run = _crouter._device_line_reimb_run(client, org_id, period)
        if not (run or {}).get("configured"):
            out["reason"] = ("the org declares no device-financing routing, so no device activation "
                             "is proven — cost books to the distributor ledger's store")
            return out
        moves = _drr.activation_store_moves((run or {}).get("rows") or [])
    except Exception as e:
        _log.warning("device_cogs: activation index unavailable — %s: %s", type(e).__name__, e)
        out["reason"] = ("the per-device reimbursement reconciliation could not be read (%s), so no "
                         "cost was moved this run — reported, never guessed" % type(e).__name__)
        return out
    out.update({"move": True, "move_to": moves["move_to"], "withheld": moves["withheld"],
                "totals": moves["totals"],
                "reason": ("device cost follows the store the carrier paid, for the %d device(s) the "
                           "per-device reconciliation proved; %d unmeasured device(s) worth %.2f stay "
                           "on the distributor ledger's store"
                           % (moves["totals"]["devices"], moves["totals"]["withheld_devices"],
                              moves["totals"]["withheld_cost"]))})
    return out


def _page(client, table, select, eqs=None, page=1000, cap=200000):
    """Paginated org-scoped select. Mirrors `coa._fetch_all` (supabase caps a query at 1000 rows).
    A list/tuple/set filter value becomes an IN (...) clause — used for the period-spelling duality."""
    out, start = [], 0
    while start < cap:
        q = client.schema("commcalc").table(table).select(select)
        for k, v in (eqs or {}).items():
            q = q.in_(k, list(v)) if isinstance(v, (list, tuple, set)) else q.eq(k, v)
        rows = (q.range(start, start + page - 1).execute().data) or []
        out.extend(rows)
        if len(rows) < page:
            break
        start += page
    return out


def ma_unit_price_from_rows(rows, device_names=None):
    """PURE: handset fulfillment rows → {product_name(lower) -> unit cost}.

    FACTORED OUT of `ma_unit_price_map` below (2026-10-12, §COMMCALC-03) so the takeover evaluation
    prices a PROSPECT's handsets with this exact arithmetic instead of a second copy of it. The I/O
    wrapper is the only caller that reads a table; the rule lives here and is proved DB-free
    (`harness_prospect_eval.py` §D asserts the two agree over one fixture).

    `device_names` is the EVIDENCE a caller holds that a product is a handset — the skus its
    commission feed shows handsets activating under (`ma_device_product_names`). Passing it is how
    a second order-type family gets priced without anyone naming it in code (2026-10-19). Omitting
    it is byte-identical to the pre-2026-10-19 behaviour: the order-type allowlist decides.
    """
    qty, ext = {}, {}
    names = {str(n).strip().lower() for n in (device_names or ())}
    for r in rows or []:
        r = r or {}
        if not _ma_row_prices_a_device(r, names):
            continue
        name = (r.get("product_name") or "").strip().lower()
        if not name:
            continue
        n = safe_float(r.get("number_ordered")) or 0.0
        p = safe_float(r.get("price")) or 0.0
        if n <= 0 or p <= 0:
            continue
        qty[name] = qty.get(name, 0.0) + n
        ext[name] = ext.get(name, 0.0) + (p * n)
    return {k: round(ext[k] / qty[k], 2) for k in qty if qty[k]}


def ma_unit_price_map(client, org_id, device_names=None):
    """{product_name(lower) -> unit cost} from the distributor's handset fulfillment sheet.

    ALL dates, deliberately: a device ordered in June and activated in July must still be priced, and
    the sheet is a price list as much as a purchase log. Unit = Σ(price × qty) / Σ(qty), which is a
    weighted average when the same model was bought at two prices. Measured spot-checks on luxelink:
    iPhone 16e $599.99, Galaxy Tab A11+ $279.99, A16 $129.99, TCL Tab 10 $219.99 — and the VidaPay
    wallet charges (`raw_ma_daily_tx` 'Postpaid Branded MarketPlace') are at EXACTLY those prices, so
    the two independent sources agree and either could have sourced this.

    The arithmetic is `ma_unit_price_from_rows` above — this reads the rows and nothing else.
    """
    return ma_unit_price_from_rows(_page(
        client, "raw_ma_fulfillment",
        "product_name,number_ordered,price,order_type", {"org_id": org_id}), device_names)


def _ma_sold_cost(client, org_id, period_keys, ma_acct_index=None):
    """Cost of the devices ACTIVATED (= sold) in the period, from the distributor's own records.

    `raw_ma_commission` is one row per activated line and carries the `imei` and the `sku`. Dedup by
    IMEI first (a line/AAL pair repeats the same handset), then price each distinct IMEI off the
    fulfillment sheet. Grain: per store where `ma_acct_index` names the row's merchant account
    (mig 314 — see the module docstring), company-wide for everything else. No index ⇒ all
    company-wide, byte-identical to pre-314.
    """
    # The COMMISSION rows come first: they carry the evidence of which products are handsets at
    # all (`ma_device_product_names`), and without it a fulfillment family nobody named prices
    # nothing while its rebate books in full — the 2026-10-19 defect.
    rows = _page(client, "raw_ma_commission", "imei,sku,activation_type,merchant_account_id",
                 {"org_id": org_id, "period": period_keys})
    names = ma_device_product_names(rows)
    # ONE read of the fulfillment sheet answers BOTH questions — what a model costs, and what each
    # order-type family did. Reading it twice would let the price list and its coverage read-out
    # drift, which is the divergence this whole mechanism exists to stop.
    _ful = _page(client, "raw_ma_fulfillment", "product_name,number_ordered,price,order_type",
                 {"org_id": org_id})
    out = ma_sold_cost_from_rows(rows, ma_unit_price_from_rows(_ful, names), ma_acct_index)
    out["meta"]["fulfillment_coverage"] = ma_fulfillment_coverage(
        _ful, names, _unbooked_reasons(client, org_id))
    return out


def _unbooked_reasons(client, org_id):
    """The org's own {order_type: stated reason}, through the daily-tx coverage's ONE loader —
    never a second copy of the same config read. ADAPTIVE: any failure degrades to {}."""
    try:
        from app.modules.account.ma_store_pnl import load_unbooked_reasons
        return load_unbooked_reasons(client, org_id)
    except Exception:                                             # pragma: no cover - defensive
        return {}


def ma_sold_cost_from_rows(rows, price, ma_acct_index=None, skip_imeis=None):
    """PURE: the body of `_ma_sold_cost` above — commission rows × a price map → device cost.

    FACTORED OUT 2026-10-12 (§COMMCALC-03) so the takeover evaluation costs a PROSPECT's activated
    devices through this one answer rather than a second copy. `_ma_sold_cost` is now the I/O wrapper
    and is byte-identical to its pre-factoring self (`harness_prospect_eval.py` §D).

    `skip_imeis` is the ONLY addition, and it is inert for every existing caller (`None` ⇒ the
    pre-existing behaviour exactly): the takeover report's "take these phones out of profitability"
    sub-report drops the handsets sitting on a flagged multi-line account, and a dropped line's
    handset has to leave the COGS side too or its revenue would be measured against a cost that
    stayed. What was skipped is COUNTED on `meta.skipped_imeis`, never silent.
    """
    idx = ma_acct_index or {}
    skip = {str(i).strip() for i in (skip_imeis or ()) if str(i).strip()}
    by_imei = {}
    no_imei = 0
    for r in rows:
        imei = (r.get("imei") or "").strip()
        if not imei:
            no_imei += 1
            continue
        # first row wins; a repeat of the same IMEI is the SAME physical handset
        by_imei.setdefault(imei, ((r.get("sku") or "").strip(),
                                  str(r.get("merchant_account_id") or "").strip()))
    cost, priced, unknown_sku, unpriced, skipped = 0.0, 0, 0, 0, 0
    detail, by_store, unpriced_detail = {}, {}, {}
    for imei, (sku, acct) in by_imei.items():
        if imei in skip:
            skipped += 1
            continue
        low = sku.lower()
        if not sku or low == _MA_UNKNOWN_SKU:
            unknown_sku += 1
            continue
        unit = price.get(low)
        if unit is None:
            unpriced += 1
            # NAMED, not just counted (owner report 2026-10-19). A bare count cannot be acted on:
            # the models are what say whether a price list is missing a family or a month.
            unpriced_detail[sku] = unpriced_detail.get(sku, 0) + 1
            continue
        cost += unit
        priced += 1
        detail[sku] = round(detail.get(sku, 0.0) + unit, 2)
        addr = idx.get(acct)
        if addr:
            by_store[addr] = round(by_store.get(addr, 0.0) + unit, 2)
    return {
        "cost": round(cost, 2),
        "detail": detail,
        # per-store slice of `cost` (the remainder is company-wide); {} without an index
        "by_store": by_store,
        "meta": {"source": "raw_ma_commission x raw_ma_fulfillment",
                 "rows": len(rows), "distinct_imei": len(by_imei), "dedup_dropped": len(rows) - len(by_imei),
                 "priced": priced, "unknown_sku": unknown_sku, "unpriced_sku": unpriced,
                 "rows_without_imei": no_imei, "price_list_skus": len(price),
                 "skipped_imeis": skipped, "unpriced_sku_detail": unpriced_detail,
                 "store_mapped_accounts": len(idx)},
    }


def _vip_sold_cost(client, org_id, pm, py, in_period, resolve_store, activation=None):
    """Consignment COGS: the amount the distributor BILLED for each unit, recognised when the unit
    SOLD (policy §9 C2). Per-store, because `asset_ledger` carries a store.

    Dedup by `esn_imei` for the same reason as the MA path. Fee-only categories are excluded — those
    are already booked on `vip_fees` by `coa` and are not device cost.

    WHICH store a unit's cost lands on is NOT decided here: every unit goes through `cost_store`
    (§70), the one home, with `activation` carrying §65's per-device verdict. Undeclared, that
    returns the ledger's own store for every unit and this function is byte-identical. `moved` counts
    what changed hands and `withheld` what stayed put unmeasured, both reported on `meta` so a
    restated store figure is never silent.
    """
    _FEE_CATS = {c.strip().upper() for c in FEE_CATEGORIES}      # ONE HOME, dereferenced
    rows = _page(client, "asset_ledger",
                 "esn_imei,store,category,owed_to_vip,date_sold", {"org_id": org_id})
    seen, by_store, detail = set(), {}, {}
    sold, dup = 0, 0
    moved = {"devices": 0, "amount": 0.0, "pairs": set()}
    held = {"devices": 0, "amount": 0.0}
    for r in rows:
        cat = (r.get("category") or "").strip().upper()
        if cat in _FEE_CATS:
            continue
        if not in_period(r.get("date_sold"), pm, py):
            continue
        imei = (r.get("esn_imei") or "").strip()
        if imei:
            if imei in seen:
                dup += 1
                continue
            seen.add(imei)
        owed = safe_float(r.get("owed_to_vip"))
        if not owed:
            continue
        st = resolve_store(r.get("store")) if r.get("store") else None
        placed = cost_store(st, imei, activation)
        if placed["basis"] == PLACED_ACTIVATION:
            moved["devices"] += 1
            moved["amount"] = round(moved["amount"] + owed, 2)
            moved["pairs"].add((placed["moved_from"], placed["store"]))
        elif placed["withheld"]:
            held["devices"] += 1
            held["amount"] = round(held["amount"] + owed, 2)
        key = placed["store"] or "(company-wide)"
        by_store[key] = round(by_store.get(key, 0.0) + owed, 2)
        label = (r.get("category") or "Consignment device").strip()
        detail[label] = round(detail.get(label, 0.0) + owed, 2)
        sold += 1
    total = round(sum(by_store.values()), 2)
    return {
        "cost": total,
        "by_store": by_store,
        "detail": detail,
        "meta": {"source": "asset_ledger (consignment, billed=COGS)",
                 "rows": len(rows), "sold_in_period": sold, "dedup_dropped": dup,
                 # The restatement, stated: what moved to the activating store, between how many
                 # store pairs, and what stayed put because §65 could not measure it.
                 "cost_store_basis": (activation or {}).get("basis") or STORE_BASIS_STOCKING,
                 "cost_store_reason": (activation or {}).get("reason") or "",
                 "moved_to_activating_store": {"devices": moved["devices"],
                                               "amount": moved["amount"],
                                               "store_pairs": len(moved["pairs"])},
                 "unmeasured_stayed_put": {"devices": held["devices"], "amount": held["amount"]}},
    }


def unpriced_handsets_note(meta):
    """PURE: the device-cost `meta` -> the sentence a reader needs, or None when nothing was dropped.

    RULING K3(b) GENERALISED (owner directive 2026-09-20, "one fact, one home, dereferenced"). A
    declared zero already had to say so on the statement because `meta` alone never reaches a
    reader — `engine._assemble` rebuilds each line from key/label/amount/kind/detail. A handset
    whose cost could not be priced is the SAME shape and was silent: its REBATE books regardless,
    so the contra-COGS stands against a cost that is short by exactly the dropped handsets. That is
    how LuxeLink September 2026 came to show −$180,191.91 of rebates against $164,730.35 of cost.

    Says the count, the money it cannot name (it has no price — that is the point), and the models,
    so the fix is visible as a missing price list rather than as a negative cost of goods.
    """
    ma = (meta or {}).get("ma") or {}
    n = int(ma.get("unpriced_sku") or 0)
    if not n:
        return None
    det = ma.get("unpriced_sku_detail") or {}
    models = sorted(det.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
    named = ", ".join("%s x%d" % (m, c) for m, c in models)
    more = len(det) - len(models)
    if named and more > 0:
        named = " Biggest: %s, and %d more model(s)." % (named, more)
    elif named:
        named = " Biggest: %s." % named
    return ("%s handset(s) activated this period are NOT on the distributor's fulfillment sheet, so "
            "they book NO device cost while their purchase rebate books in full — device cost is "
            "understated by whatever those handsets cost, and the rebate line is not short by the "
            "same amount.%s Upload the fulfillment sheet covering them to measure it."
            % ("{:,}".format(n), named))


# ══ THE POS-SALE RECOGNISER (mig 1141, index §ACCOUNT-08) ════════════════════════════════════════
# PURE below, I/O in `load_pos_sold_index` / `_vip_pos_sale_cost`. The pairing, the device key, the
# sales union and the device vocabulary are all DEREFERENCED, never rebuilt — see the module header.


def model_median_prices(ledger_rows, model_field="device_model", amount_field="owed_to_vip"):
    """PURE: {model: median realised cost} over the PRICED ledger rows — the 'model_median' estimate.

    The median, not the mean: a re-bill or a credit memo puts outliers at both ends of this column,
    and one $0.01 amendment should not drag a model's estimate. A model with no priced row at all
    gets NO entry, so the caller reports the unit as unpriced rather than valuing it at $0.00.
    Fee rows are the caller's to exclude (`FEE_CATEGORIES`) — this function values what it is given.
    """
    buckets = {}
    for r in ledger_rows or ():
        model = str((r or {}).get(model_field) or "").strip()
        amt = safe_float((r or {}).get(amount_field))
        if not model or amt <= 0:
            continue
        buckets.setdefault(model, []).append(amt)
    out = {}
    for model, amounts in buckets.items():
        amounts.sort()
        n = len(amounts)
        mid = n // 2
        out[model] = round(amounts[mid] if n % 2 else (amounts[mid - 1] + amounts[mid]) / 2.0, 2)
    return out


def _ledger_by_device(ledger_rows, device_key, fee_categories):
    """PURE: {device key: the ONE ledger row that prices this handset}, fee rows excluded.

    The live feed carries AMENDMENT rows — the same IMEI re-billed, or billed then credited — and one
    handset carries one charge, ever (the rule `_vip_sold_cost` already applies by IMEI-deduping).
    The PRICED row wins over an unpriced one, because a unit the distributor has since billed is a
    unit with a price; between two priced rows the FIRST is kept and the rest counted, exactly as the
    sale-time recogniser counts its drops. Returns (index, dropped, fee_rows) so nothing is silent.
    """
    fees = {str(c).strip().upper() for c in (fee_categories or ())}
    index, dropped, fee_rows = {}, 0, 0
    for r in ledger_rows or ():
        r = r or {}
        if str(r.get("category") or "").strip().upper() in fees:
            fee_rows += 1
            continue
        key = device_key(r.get("esn_imei"))
        if not key:
            continue
        have = index.get(key)
        if have is None:
            index[key] = r
            continue
        dropped += 1
        if safe_float(have.get("owed_to_vip")) <= 0 < safe_float(r.get("owed_to_vip")):
            index[key] = r          # an unpriced row is superseded by the billed one
    return index, dropped, fee_rows


def pos_sale_bookings(ledger_rows, sold_index, *, device_key, resolve_store=None,
                      estimate_basis=ESTIMATE_NONE, model_medians=None, activation=None,
                      period_month=None):
    """PURE: the POS-SALE device COGS — what the distributor charges for the handsets THIS PERIOD'S
    POINT OF SALE actually sold, net of refunds. The owner's own rule: sold means sold.

    `ledger_rows`  the org's asset ledger (the same read the sale-time recogniser does).
    `sold_index`   `inventory_sold_recon.sales_detail_index` over the period's DEVICE sale lines,
                   keyed by `device_cost_recon.device_key` — THE pairing, injected, never rebuilt.
                   Its `net` is units net of refunds, so a sold-then-returned handset nets to zero
                   and books nothing.
    `device_key`   the one cross-source key normaliser, injected.
    `resolve_store` / `activation`  the store and §70's per-device verdict; placement is `cost_store`.
    `estimate_basis` / `model_medians`  how to value a unit the distributor has not billed YET.
    `period_month` 'YYYY-MM', used only to COUNT how many units this basis re-times out of the month
                   the distributor's own stamp would have put them in — the restatement, made visible.

    THREE KINDS OF UNIT, and the third is why this function reports as much as it books:
      · PRICED    the ledger has billed this IMEI → `owed_to_vip`, a MEASUREMENT.
      · ESTIMATED it has not, and the org's declared estimate basis can value it → booked and
                  COUNTED SEPARATELY, so an estimate never passes as a measurement on any surface.
      · UNPRICED  it has not, and nothing can value it → books NOTHING and is REPORTED. Valuing it at
                  $0.00 would be the silent zero this house forbids (ruling K3(b)).
    A handset the POS sold that the ledger does not know at all is `sold_not_in_ledger` — a trade-in,
    a brought device or a feed gap, never an estimate: this basis prices the distributor's units and
    says so about everything else.

    LIMIT, STATED RATHER THAN GUESSED AT. Recognition is "net POS sales for this unit are positive IN
    THIS PERIOD". A unit sold, returned in a LATER period and resold would be recognised in both, and
    this function cannot see other periods to net that across. It is not papered over with a guess:
    the class already has a home that measures it — `inventory_sold_recon.integrity`'s
    `returned_commission_kept` / `duplicate_on_hand` — and the owner reads it there. Measured on the
    live house feed, Sep–Nov 2026: 23 IMEIs of ~3,100 appear in more than one month (0.7%).

    NEVER RAISES on a shape it does not recognise: a sale entry with no `net` books nothing.
    """
    index, dropped, fee_rows = _ledger_by_device(ledger_rows, device_key, FEE_CATEGORIES)
    medians = model_medians or {}
    by_store, detail = {}, {}
    priced_units, priced_cost = 0, 0.0
    est_units, est_cost, unpriced_units = 0, 0.0, 0
    unpriced_models, restated, matched = {}, 0, 0
    moved = {"devices": 0, "amount": 0.0, "pairs": set()}
    held = {"devices": 0, "amount": 0.0}

    for key, sale in sorted((sold_index or {}).items()):
        if safe_float((sale or {}).get("net")) <= 0:
            continue                      # refunded to zero: nothing went out of the door
        row = index.get(key)
        if row is None:
            continue                      # counted below as sold_not_in_ledger
        matched += 1
        owed = safe_float(row.get("owed_to_vip"))
        model = str(row.get("device_model") or "").strip()
        if owed > 0:
            amount, kind = owed, PRICED_LEDGER
        elif estimate_basis == ESTIMATE_MODEL_MEDIAN and medians.get(model):
            amount, kind = float(medians[model]), PRICED_ESTIMATE
        else:
            unpriced_units += 1
            if model:
                unpriced_models[model] = unpriced_models.get(model, 0) + 1
            continue
        st = (resolve_store(row.get("store")) if (resolve_store and row.get("store"))
              else row.get("store"))
        placed = cost_store(st, key, activation)
        if placed["basis"] == PLACED_ACTIVATION:
            moved["devices"] += 1
            moved["amount"] = round(moved["amount"] + amount, 2)
            moved["pairs"].add((placed["moved_from"], placed["store"]))
        elif placed["withheld"]:
            held["devices"] += 1
            held["amount"] = round(held["amount"] + amount, 2)
        bucket = placed["store"] or "(company-wide)"
        by_store[bucket] = round(by_store.get(bucket, 0.0) + amount, 2)
        label = ("Consignment device" if kind == PRICED_LEDGER
                 else "Consignment device (cost ESTIMATED — not yet billed)")
        detail[label] = round(detail.get(label, 0.0) + amount, 2)
        if kind == PRICED_LEDGER:
            priced_units += 1
            priced_cost = round(priced_cost + amount, 2)
        else:
            est_units += 1
            est_cost = round(est_cost + amount, 2)
        # The restatement, made visible: this unit's cost would have landed in the month the
        # DISTRIBUTOR stamped it (or in no month at all, while it stayed unstamped).
        if period_month and str(row.get("date_sold") or "")[:7] != str(period_month)[:7]:
            restated += 1

    sold_keys = {k for k, v in (sold_index or {}).items() if safe_float((v or {}).get("net")) > 0}
    not_in_ledger = sold_keys - set(index)
    total = round(sum(by_store.values()), 2)
    return {
        "cost": total,
        "by_store": by_store,
        "detail": detail,
        "meta": {
            "source": "asset_ledger priced at the POS SALE (owner decision 2026-11-30)",
            "recognition": RECOGNITION_POS_SALE,
            "estimate_basis": estimate_basis,
            "ledger_rows": len(ledger_rows or ()), "ledger_fee_rows": fee_rows,
            "ledger_dedup_dropped": dropped,
            "sold_units": len(sold_keys), "matched_units": matched,
            "priced_units": priced_units, "priced_cost": priced_cost,
            "estimated_units": est_units, "estimated_cost": est_cost,
            "unpriced_units": unpriced_units, "unpriced_models": unpriced_models,
            "sold_not_in_ledger": len(not_in_ledger),
            "restated_units": restated,
            "cost_store_basis": (activation or {}).get("basis") or STORE_BASIS_STOCKING,
            "cost_store_reason": (activation or {}).get("reason") or "",
            "moved_to_activating_store": {"devices": moved["devices"], "amount": moved["amount"],
                                          "store_pairs": len(moved["pairs"])},
            "unmeasured_stayed_put": {"devices": held["devices"], "amount": held["amount"]},
        },
    }


def pos_sale_note(meta):
    """PURE: the device-cost `meta` -> the sentence a reader needs when any of this period's handsets
    was ESTIMATED or could not be priced, or None when every recognised unit was billed.

    RULING K3(b)'s discipline, applied to a figure that is PART measurement and PART estimate: the
    amount alone cannot say which, and `engine._assemble` rebuilds a line from key/label/amount/
    kind/detail, so `meta` never reaches a reader. This goes on the line through the SAME single
    `note` passthrough the declared zero and the §70 restatement use — appended, never replacing.
    """
    m = meta or {}
    if (m.get("recognition") or "") != RECOGNITION_POS_SALE:
        return None
    est_n = int(m.get("estimated_units") or 0)
    unp_n = int(m.get("unpriced_units") or 0)
    nil_n = int(m.get("sold_not_in_ledger") or 0)
    if not (est_n or unp_n or nil_n):
        return None
    bits = ["Device cost is recognised when the POINT OF SALE sold the handset, not when the "
            "distributor got round to stamping it sold."]
    if est_n:
        bits.append("{n:,} of this period's handset(s), worth ${a:,.2f}, are NOT YET BILLED by the "
                    "distributor and their cost is an ESTIMATE on the '{b}' basis, not a "
                    "measurement; it is replaced by the billed amount when the ledger carries it."
                    .format(n=est_n, a=float(m.get("estimated_cost") or 0.0),
                            b=m.get("estimate_basis") or "none"))
    if unp_n:
        models = sorted((m.get("unpriced_models") or {}).items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        named = ", ".join("%s x%d" % (mm, c) for mm, c in models)
        bits.append("{n:,} handset(s) could not be priced at all and book NOTHING — device cost is "
                    "understated by whatever they cost, which is reported rather than valued at "
                    "$0.00.{m}".format(n=unp_n, m=(" Biggest: %s." % named) if named else ""))
    if nil_n:
        bits.append("{n:,} handset(s) the point of sale rang out are not on the distributor's ledger "
                    "at all (a trade-in, a brought device, or a feed that has not landed); this "
                    "basis prices the distributor's units and deliberately estimates nothing for "
                    "these.".format(n=nil_n))
    return " ".join(bits)


#: The sale-line columns the pairing needs, and every one of them exists in BOTH tables of the union.
#:
#: `quantity` IS DELIBERATELY NOT HERE, for two measured reasons. (1) `daily_sales_feed` does not
#: carry the column at all, and selecting a feed-absent column THROWS — which would have degraded
#: this money path to the monthly archive alone, and the house org has no archive row for September,
#: October or November 2026, so it would have recognised NOTHING. (2) Even where the column exists it
#: cannot carry the sign. RE-MEASURED 2026-11-30 (read-only, whole table, correcting an earlier note
#: here that said Return lines carry a POSITIVE quantity — they do not, and the truth is worse):
#: on the house org EVERY `raw_sales` row has `quantity` NULL — Sale 155,101, Return 562,
#: Exchange 14, zero non-null values — so the column carries no sign whatsoever. Platform-wide the
#: 7,931 rows that DO hold a negative quantity all have a NULL `trans_type`, i.e. a different
#: population from the one a return is identified by. Either way quantity-based netting would
#: recognise a refunded handset's cost TWICE instead of netting it to zero. Do not reach for a
#: `coalesce` here: there is no value to coalesce.
#:
#: So the SIGN comes from the one home that already decides what a return is
#: (`gp_report.countable_sale_skip_reason`), and the netting arithmetic stays
#: `inventory_sold_recon.net_sold`'s. A serialised handset is ONE unit per line, because the line
#: names one serial.
POS_SALE_COLUMNS = ("serial_1", "trans_id", "trans_date", "department", "category",
                    "trans_type", "voided", "salesperson", "store")

#: The field name the signed unit is written under before the pairing is asked. Local to this leg.
SIGNED_UNITS_FIELD = "_signed_units"


def load_pos_sold_index(client, org_id, period, depts=None):
    """The one READ of "which handsets did THIS ORG'S point of sale sell this period, net of refunds".

    I/O ONLY. Every question it asks is answered by an existing home, dereferenced:
      · the sale rows        `commcalc.router._sales_rows_union_txn` — THE pay-eligible,
                             transaction-grain feed∪archive union. Reading `raw_sales` alone is what
                             made November's not-yet-promoted days invisible to a money path.
      · voided / a RETURN     `commcalc.gp_report.countable_sale_skip_reason` — the canonical
                              "is this a countable sale line, and if not why". A voided line is
                              dropped; a RETURN is kept with a NEGATIVE unit so the pairing nets it
                              (see `POS_SALE_COLUMNS` for why the sign cannot come from `quantity`);
                              an UNATTRIBUTED line is kept at full value, because a handset rung out
                              by an admin pseudo-rep still left the door and still cost what it cost.
      · which line is a phone `demand_projection.is_device_line` over
                              `device_vocabulary.declared_device_departments` — the ORG'S OWN words,
                              required, with no house default behind them (§COMMCALC-49.10).
      · the device key        `device_cost_recon.device_key`.
      · the pairing           `inventory_sold_recon.sales_detail_index`.

    `depts` lets a caller INJECT the org's declared departments instead of having them read here;
    None reads the one home. It exists so the fail-closed branch below can be proved without a
    database, and so a caller that has ALREADY asked the org does not ask twice.

    Returns `{"index", "ok", "reason", "meta"}`. NEVER RAISES, and it fails CLOSED: `ok` False with
    the reason recorded means the caller recognises NOTHING on this basis rather than recognising a
    partial month as if it were whole. An org that has declared no device vocabulary is exactly that
    case — nothing declared means nothing identified, and the surface says so.

    ⚠ A REPORTED PLATFORM DEFECT THIS BRANCH CANNOT CURRENTLY BE REACHED THROUGH (2026-11-30).
    `device_vocabulary.declared_device_departments` promises in its own docstring that `()` is an
    honest answer and that it is "NOT backfilled with another tenant's vocabulary". It is, one layer
    down: `commcalc.router._accessory_config` falls back to the code constant `_BOX_DEPTS`
    (`commcalc/router.py`) — the house org's three XP department labels, spelled THERE and
    deliberately not repeated here, because a vocabulary-copy lock reads this file as raw text and a
    quoted example would read as a fourth copy of the declaration — for every org that has declared
    no `accessory_config.box_departments`. So an undeclared tenant is silently measured against
    another tenant's words, which is the exact class of
    §COMMCALC-49.10, and it reaches every caller of that function (`asset/purchase_orders`,
    `payables/router`, `commcalc/router`, and this one). It is REPORTED, not coded around: this
    branch is written to be correct the moment the fallback is removed, and
    `harness_device_pos_sale_cogs.py` §G carries a tripwire that reddens when it is.
    """
    out = {"index": {}, "ok": False, "reason": "", "meta": {}}
    try:
        from app.modules.commcalc import device_vocabulary as _dv
        from app.modules.commcalc import demand_projection as _dp
        from app.modules.commcalc import device_cost_recon as _dcr
        from app.modules.commcalc import inventory_sold_recon as _isr
        from app.modules.commcalc import gp_report as _gp
        from app.modules.commcalc import router as _crouter
    except Exception as e:                                        # pragma: no cover - defensive
        out["reason"] = ("the point-of-sale pairing could not be loaded (%s), so no handset is "
                         "recognised on the POS-sale basis this run" % type(e).__name__)
        return out
    if depts is None:
        depts = ()
        try:
            depts = _dv.declared_device_departments(client, org_id)
        except Exception as e:                                    # pragma: no cover - defensive
            _log.warning("device_cogs: device vocabulary unreadable — %s: %s", type(e).__name__, e)
    depts = tuple(d for d in (depts or ()) if str(d).strip())
    if not depts:
        out["reason"] = ("this org has declared no device departments, so NO point-of-sale line can "
                         "be identified as a handset — nothing is recognised and this is reported "
                         "rather than read as a month with no device sales. Declare the device/box "
                         "departments in the admin screen to measure it.")
        out["meta"] = {"declared_departments": 0}
        return out
    try:
        rows, union_meta = _crouter._sales_rows_union_txn(
            client, org_id, period, cols=",".join(POS_SALE_COLUMNS))
    except Exception as e:
        _log.warning("device_cogs: POS sales union unavailable — %s: %s", type(e).__name__, e)
        out["reason"] = ("the point-of-sale feed could not be read (%s), so no handset is recognised "
                         "on the POS-sale basis this run — reported, never guessed" % type(e).__name__)
        return out
    device_rows, voided, returns, unattributed = [], 0, 0, 0
    for r in rows or ():
        r = r or {}
        reason = ""
        try:
            reason = _gp.countable_sale_skip_reason(r) or ""
        except Exception:                                         # pragma: no cover - defensive
            reason = ""
        if reason == "voided":
            voided += 1
            continue
        if not _dp.is_device_line(r.get("department"), r.get("category"), depts):
            continue
        if reason == "return":
            returns += 1
        elif reason == "unattributed":
            unattributed += 1
        device_rows.append(dict(r, **{SIGNED_UNITS_FIELD: -1.0 if reason == "return" else 1.0}))
    out["index"] = _isr.sales_detail_index(device_rows, _dcr.device_key,
                                           qty_field=SIGNED_UNITS_FIELD)
    out["ok"] = True
    out["meta"] = {"declared_departments": len(depts),
                   "sale_rows": len(rows or ()), "device_sale_lines": len(device_rows),
                   "voided_dropped": voided, "returns_signed_negative": returns,
                   "unattributed_kept": unattributed, "devices_paired": len(out["index"]),
                   "union": {k: (union_meta or {}).get(k)
                             for k in ("primary", "other", "primary_rows", "other_rows")}}
    return out


def _vip_pos_sale_cost(client, org_id, period, resolve_store, activation=None,
                       estimate_basis=ESTIMATE_NONE, depts=None):
    """The POS-SALE sibling of `_vip_sold_cost`: the SAME ledger, the SAME per-unit charge, the SAME
    placement — recognised when the POINT OF SALE sold the handset (mig 1141).

    I/O ONLY: it reads the ledger through the one paged reader and the sale pairing through
    `load_pos_sold_index`, then hands both to the PURE `pos_sale_bookings`. Nothing is derived here.
    """
    sold = load_pos_sold_index(client, org_id, period, depts=depts)
    rows = _page(client, "asset_ledger",
                 "esn_imei,store,category,owed_to_vip,date_sold,device_model", {"org_id": org_id})
    if not sold["ok"]:
        return {"cost": 0.0, "by_store": {}, "detail": {},
                "meta": {"source": "asset_ledger priced at the POS SALE (owner decision 2026-11-30)",
                         "recognition": RECOGNITION_POS_SALE, "estimate_basis": estimate_basis,
                         "ledger_rows": len(rows), "pairing_unavailable": sold["reason"],
                         "pos": sold["meta"]}}
    medians = (model_median_prices(rows) if estimate_basis == ESTIMATE_MODEL_MEDIAN else {})
    from app.modules.commcalc import device_cost_recon as _dcr
    out = pos_sale_bookings(rows, sold["index"], device_key=_dcr.device_key,
                            resolve_store=resolve_store, estimate_basis=estimate_basis,
                            model_medians=medians, activation=activation, period_month=period)
    out["meta"]["pos"] = sold["meta"]
    out["meta"]["estimate_models_priced"] = len(medians)
    return out


def resolve(client, org_id, period_keys, pm, py, in_period, resolve_store, mode,
            ma_acct_index=None, period=None, recognition=None, estimate_basis=None):
    """The one entry point `coa.build_inputs` calls.

    Returns a dict:
      {"active": bool,          # did an INVOICE source answer? (False ⇒ caller keeps POS cost)
       "company_wide": float,   # MA device cost the account→store index could not place
       "by_store": {store: amt},# VIP consignment cost + mig-314 store-mapped MA cost
       "detail": {label: amt},
       "meta": {...}}           # always populated, including the un-linkable remainder

    `mode` comes from `account_config.device_cogs_mode` (mig 621):
      'off' / 'pos'  → returns active=False immediately; caller books POS cost. PRE-621 BEHAVIOUR.
      'auto'         → invoice-first; caller falls back to POS only if no invoice source answered.
      'invoice'      → invoice only; caller NEVER books POS cost (correct where POS cost is negative).

    `period` is the period SPELLING. It asks §65 where each device was activated (§70), and on the
    POS-sale basis it is also the period whose point-of-sale lines are paired. None means no
    activation index is read and every cost books to the distributor ledger's store — the pre-§70
    behaviour.

    `recognition` / `estimate_basis` come from `resolve_device_cost_basis` and are NOT re-derived
    here: they are two fields of the one resolution, passed through. None means the distributor's
    own `date_sold` stamp, which is every org's behaviour before mig 1141 — byte-identical.

    NEVER RAISES. Any failure degrades to active=False, i.e. exactly the pre-621 POS behaviour, with
    the reason recorded in `meta` so a silent $0 is never mistaken for a real zero.
    """
    out = {"active": False, "company_wide": 0.0, "by_store": {}, "detail": {},
           "meta": {"mode": mode}}
    if mode not in ("auto", "invoice"):
        out["meta"]["skipped"] = "mode=%s (POS recognition)" % mode
        return out

    # WHERE each device was activated, read ONCE for the period through the one home (§70). On the
    # undeclared default this is a cheap no-op that moves nothing; the expensive reconciliation runs
    # only for an org that has declared the activating basis.
    _act = {"move": False}
    try:
        _act = load_activation_index(client, org_id, period)
    except Exception as e:                                        # pragma: no cover - defensive
        _log.warning("device_cogs: activation index unavailable — %s: %s", type(e).__name__, e)
    out["meta"]["cost_store"] = {k: _act.get(k) for k in ("basis", "basis_source", "move", "reason")}
    out["meta"]["cost_store"]["totals"] = _act.get("totals") or {}

    ma, vip = None, None
    try:
        ma = _ma_sold_cost(client, org_id, period_keys, ma_acct_index=ma_acct_index)
    except Exception as e:
        _log.warning("device_cogs: MA/VidaPay invoice source unavailable — %s: %s", type(e).__name__, e)
        out["meta"]["ma_error"] = "%s: %s" % (type(e).__name__, e)
    try:
        # WHICH EVENT recognises the charge is the one declaration's answer, dereferenced — never a
        # basis-name comparison in this function's own words (RULE TWO; §G locks it).
        if recognition == RECOGNITION_POS_SALE:
            vip = _vip_pos_sale_cost(client, org_id, period, resolve_store, activation=_act,
                                     estimate_basis=estimate_basis or ESTIMATE_NONE)
        else:
            vip = _vip_sold_cost(client, org_id, pm, py, in_period, resolve_store, activation=_act)
    except Exception as e:
        _log.warning("device_cogs: VIP consignment source unavailable — %s: %s", type(e).__name__, e)
        out["meta"]["vip_error"] = "%s: %s" % (type(e).__name__, e)

    if ma and ma["cost"]:
        # per-store slice first (mig 314, only when an account→store index was passed);
        # whatever the index could not name stays company-wide — total unchanged either way.
        _ma_store = ma.get("by_store") or {}
        _store_total = round(sum(_ma_store.values()), 2)
        for st, amt in _ma_store.items():
            out["by_store"][st] = round(out["by_store"].get(st, 0.0) + amt, 2)
        out["company_wide"] = round(ma["cost"] - _store_total, 2)
        for k, v in ma["detail"].items():
            out["detail"][k] = round(out["detail"].get(k, 0.0) + v, 2)
        out["meta"]["ma"] = ma["meta"]
        out["active"] = True
    elif ma:
        out["meta"]["ma"] = ma["meta"]

    if vip and vip["cost"]:
        for st, amt in vip["by_store"].items():
            if st == "(company-wide)":
                out["company_wide"] = round(out["company_wide"] + amt, 2)
            else:
                out["by_store"][st] = round(out["by_store"].get(st, 0.0) + amt, 2)
        for k, v in vip["detail"].items():
            out["detail"][k] = round(out["detail"].get(k, 0.0) + v, 2)
        out["meta"]["vip"] = vip["meta"]
        out["active"] = True
    elif vip:
        out["meta"]["vip"] = vip["meta"]

    # 'invoice' mode suppresses the POS fallback even when no invoice answered — the caller must not
    # book a NEGATIVE POS device cost just because the distributor sheet is missing for a month. That
    # is the honest-zero-with-reason ruling K3(b) requires for the pre-`raw_ma_commission` months.
    if mode == "invoice" and not out["active"]:
        out["active"] = True
        # A ZERO HAS TWO DIFFERENT REASONS AND THEY MUST NOT WEAR THE SAME SENTENCE. On the POS-sale
        # basis the cost can be zero because the PAIRING could not be read (no declared device
        # vocabulary, an unreadable sales union) rather than because no invoice covers the period.
        # Saying "upload the distributor's sheets" to an org whose real problem is an undeclared
        # vocabulary would send the owner to fix the wrong thing.
        _pair_gap = ((out["meta"].get("vip") or {}).get("pairing_unavailable")) or ""
        out["meta"]["honest_zero"] = (_pair_gap or (
            "mode=invoice and no invoice source produced a cost for this period — device COGS is $0.00 "
            "BY DECLARATION, not by measurement. The POS fallback is deliberately NOT used because POS "
            "cost on a subsidised handset is negative."))
    return out
