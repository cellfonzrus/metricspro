"""WHICH STORE DID THIS MASTER-AGENT DOLLAR REACH — the ONE home, per (period, store).

WHY THIS FILE EXISTS (owner report 2026-12-20, verbatim): *"Commission received module over M1-M12 ,
the store filters pr market filters are not populating , it seems it shows the commission as a whole
for the month , i need a reporting per store of much we ahve received"*.

THE CLASS, not the instance. Master-agent (VidaPay/processor) money carries no store ADDRESS — it
carries the dealer's PROCESSOR ACCOUNT, and the account -> store answer has lived in
`account/ma_store_pnl.canonical_store_index` (mig 314) since 2026-09-21. `/commission-leg-trend`
learned to read it on 2026-10-15 (index §COMMCALC-12) and its SIBLING — the Commission Received
breakout, which serves the same money on the same page family — did not: it kept the retired claim
that this money "carries no store address, so it is company-wide" and EXCLUDED every dollar of it
whenever a store or market filter was active. Measured live 2026-12-20: for the tenant whose
commission is 100% master-agent money, EVERY filter on that report returned $0.00 — a report that
reads as "this store earned nothing" when the truth is "we never asked".

"One caller of a missing fact was fixed and its sibling was not" is the patchwork the house rules
forbid, so the read lives HERE and both endpoints dereference it. There is no second copy.

WHAT IS AND IS NOT DECIDED HERE:
  • The COLUMN each feed names the processor account in is `data_lineage_registry.store_account_column`
    — not spelled here, because it has already changed once.
  • The account -> store answer is `ma_store_pnl.canonical_store_index` — not re-derived here, and a
    REQUIRED argument of the pure folds, never a default with another tenant's words behind it
    (directive 2026-10-30).
  • An account the index cannot place keeps the honest `MISS_KEY` and is REPORTED as its own row by
    the caller. It is never spread over the stores and never dropped.
  • NO money rule. The bucketing, the rungs and the residual sign all stay with the callers that
    already own them; this module only adds a store grain to rows those callers already read.

PURE WHERE IT COUNTS. `group_commission` / `group_tx` are DB-free and take their rows as data, so
`harness_commission_received_store_axis.py` proves the grouping — in particular that grouping first
and bucketing second is the SAME money as bucketing the pre-aggregated period (the component sums are
linear, so the grain is strictly finer and no dollar moves). The two `read_*` functions are the only
I/O and they never raise: a feed they cannot read is reported as not-ready so the caller can say so.
"""
from app.modules.commcalc import data_lineage_registry as _lineage
from app.modules.core import feed_read as _feed_read

#: The store key for master-agent money whose processor account the org's index cannot place. The
#: same miss value `ma_store_pnl.ma_earned_month_ladder` and `_leg_store_index` use, so this file does
#: not invent a third spelling for "nobody".
MISS_KEY = ""


def _sf(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def account_column(table):
    """The column `table` names the processor account in — dereferenced, never spelled."""
    return _lineage.store_account_column(table)


def store_of_index(index):
    """PURE: an account -> store-key callable over the org's OWN `canonical_store_index`.

    `index` is REQUIRED (directive 2026-10-30: a tenant's declared vocabulary is never a default).
    `None` means the org declared no account map at all, and then NOTHING is identified: every row
    keeps `MISS_KEY` and the caller says so, rather than falling back to another answer."""
    idx = dict(index or {})

    def store_of(account):
        return str(idx.get(str(account or "").strip()) or MISS_KEY)

    return store_of


def group_commission(rows, period_key, account_col, store_of, components):
    """PURE: raw `raw_ma_commission` rows -> one row per (period label, store) carrying the SUM of
    each component column.

    The caller buckets those sums with its own `legcls.ma(...)` exactly as it buckets the per-period
    roll-up's: that function is linear in the component sums, so Σ(per-store buckets) == the
    per-period buckets to the cent. That identity is why the store grain needs no schema change —
    `commission_leg_ma_rollup` drops the account column, but the ROWS carry it."""
    comps = list(components or [])
    grp = {}
    for r in rows or []:
        lab = (period_key or {}).get(str(r.get("period") or "").strip())
        if not lab:
            continue
        key = (lab, store_of(r.get(account_col)))
        g = grp.setdefault(key, {})
        for c in comps:
            g[c] = g.get(c, 0.0) + _sf(r.get(c))
    return [{"period": lab, "store": st, **sums} for (lab, st), sums in grp.items()]


def group_tx(rows, period_key, account_col, store_of, residual_pattern, sign=1.0):
    """PURE: raw `raw_ma_daily_tx` rows -> one row per (period label, store) in exactly the shape
    migration 278's per-period roll-up returns, one grain finer.

    `residual_pattern` is the ORG's own configured residual order type (never a literal here) and
    `sign` its configured sign — both resolved by the caller from `commission_org_config`, so the
    rule stays config. The three figures are the roll-up's three, for the same stated reason: two
    shipped surfaces disagree about what "residual" is and naming the overlap is the honest answer."""
    pat = str(residual_pattern or "").strip().lower()
    grp = {}
    for r in rows or []:
        lab = (period_key or {}).get(str(r.get("period") or "").strip())
        if not lab:
            continue
        g = grp.setdefault((lab, store_of(r.get(account_col))),
                           {"airtime_all": 0.0, "airtime_residual_orders": 0.0,
                            "residual_orders": 0.0, "n": 0, "n_residual": 0})
        d = _sf(r.get("merchant_discount"))
        g["airtime_all"] += d
        g["n"] += 1
        if pat and pat in str(r.get("order_type") or "").strip().lower():
            g["airtime_residual_orders"] += d
            g["residual_orders"] += _sf(r.get("retail_cost"))
            g["n_residual"] += 1
    out = []
    for (lab, st), g in grp.items():
        out.append({"period": lab, "store": st,
                    "airtime_all": g["airtime_all"],
                    "airtime_residual_orders": g["airtime_residual_orders"],
                    "residual_orders": g["residual_orders"] * float(sign or 1.0),
                    "n": g["n"], "n_residual": g["n_residual"]})
    return out


def load_store_index(client, org_id):
    """The org's OWN processor-account -> store index, from the one home (mig 314). `None` when it
    cannot be read — which is NOT an empty index: the caller must be able to tell "this org declares
    no accounts" from "we could not ask"."""
    try:
        from app.modules.account import ma_store_pnl as _msp
        return _msp.canonical_store_index(client, org_id) or {}
    except Exception as e:                                   # pragma: no cover - reported, not raised
        print(f"WARN ma_store_money account index unavailable: {e}")
        return None


def read_commission(client, org_id, variants, period_key, components, index=None):
    """`raw_ma_commission` for the window, grouped per (period, store). Never raises.

    Returns `(rows, ready, note)`. `ready` False means the money could not be given a store grain at
    all, and `note` says why in words the page can print — the caller EXCLUDES it and SAYS SO rather
    than quietly attributing it or quietly dropping it."""
    col = account_column(_lineage.MA_COMMISSION)
    if not col:
        return [], False, "this feed records no processor account, so its money cannot be placed on a store"
    idx = load_store_index(client, org_id) if index is None else index
    if idx is None:
        return [], False, "the processor account -> store index could not be read for this company"
    try:
        sel = ",".join(["period", col] + list(components or []))
        raw = _feed_read.read_all(lambda: client.schema("commcalc").table(_lineage.MA_COMMISSION)
                                  .select(sel).eq("org_id", org_id).in_("period", list(variants)))
    except Exception as e:
        print(f"WARN ma_store_money commission read failed: {e}")
        return [], False, "the master-agent commission rows could not be read for this window"
    rows = group_commission(raw, period_key, col, store_of_index(idx), components)
    return rows, bool(raw), None


def read_tx(client, org_id, variants, period_key, residual_pattern, sign=1.0, index=None):
    """`raw_ma_daily_tx` for the window, grouped per (period, store). Never raises. Same contract as
    `read_commission`.

    COST, STATED: this is the only feed here with no account-grained aggregate in the database —
    migration 278's roll-up groups by period alone — so a store grain means paging the rows (measured
    2026-12-20: 98,434 rows / 15s for a six-month window on the largest tenant). The caller therefore
    asks for it only when a store axis or a store/market filter actually needs it."""
    col = account_column(_lineage.MA_DAILY_TX)
    if not col:
        return [], False, "this feed records no processor account, so its money cannot be placed on a store"
    idx = load_store_index(client, org_id) if index is None else index
    if idx is None:
        return [], False, "the processor account -> store index could not be read for this company"
    try:
        raw = _feed_read.read_all(lambda: client.schema("commcalc").table(_lineage.MA_DAILY_TX)
                                  .select(f"period,{col},order_type,merchant_discount,retail_cost")
                                  .eq("org_id", org_id).in_("period", list(variants)))
    except Exception as e:
        print(f"WARN ma_store_money daily-tx read failed: {e}")
        return [], False, "the master-agent daily-transaction rows could not be read for this window"
    rows = group_tx(raw, period_key, col, store_of_index(idx), residual_pattern, sign)
    return rows, bool(raw), None
