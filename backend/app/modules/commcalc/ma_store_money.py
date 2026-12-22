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
    than quietly attributing it or quietly dropping it.

    WHY THIS READ HAS NO 1177 OF ITS OWN, stated rather than left to be re-asked. `read_tx` gained a
    per-account roll-up in Postgres (migration 1177) because its feed is six figures of rows a month
    and the figures it sums are FIXED. This read is a different shape on both counts:
      • `components` is the ORG's own `commission_catalog` amount-field list — which columns of the
        statement count as dealer earnings is config, per tenant, and has changed. A STABLE SQL
        function cannot sum a caller-chosen column set without dynamic SQL, and dynamic SQL here
        would move that rule out of config and into the database, which RULE TWO forbids.
      • the volume does not ask for it: measured live 2026-12-20 over the same 12-month window and
        the same tenant, this feed is 5,951 rows and pages in 0.96 s, against the daily-tx feed's
        118,580 rows and 20.3 s. The grain is 1.2% of the cost on 5% of the rows.
    If the row count ever grows into the same class, the honest move is a roll-up whose columns are
    FIXED by a declared contract, not a function that interpolates a column name."""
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


#: Migration 1178 — the per-(period, account, order_type, product_name) pre-fold of the month-spiff
#: rows. Named once, here, beside 1177's, because the paged fallback has to be able to say which
#: migration would remove its cost. It carries the product LABEL and not a rung: the rung stays
#: `commission_ledger.month_leg_of`'s answer, in Python, because a rung parser in SQL would be the
#: second parser this module exists to prevent.
SPIFF_ROLLUP_RPC = "commission_received_tx_spiff_rollup"

#: Migration 1177 — the per-(period, account) roll-up of this feed. Named once, here, because the
#: fallback below has to be able to say which migration would remove its cost.
TX_ACCOUNT_ROLLUP_RPC = "commission_received_tx_account_rollup"


def group_tx_rollup(rows, period_key, store_of, sign=1.0):
    """PURE: migration 1177's per-(period, account) rows -> the SAME per-(period, store) shape
    `group_tx` returns, with the org's configured sign applied in Python exactly as the paged path
    applies it (the function returns RAW sums, as 278 and mig 274 do).

    The RPC has already done the fold the raw path does row by row, so all that is left is the
    account -> store answer and the sign: two stores can share one period cell, so the accounts are
    SUMMED into it rather than overwriting each other."""
    grp = {}
    for r in rows or []:
        lab = (period_key or {}).get(str(r.get("period") or "").strip())
        if not lab:
            continue
        g = grp.setdefault((lab, store_of(r.get("account"))),
                           {"airtime_all": 0.0, "airtime_residual_orders": 0.0,
                            "residual_orders": 0.0, "n": 0, "n_residual": 0})
        g["airtime_all"] += _sf(r.get("airtime_all"))
        g["airtime_residual_orders"] += _sf(r.get("airtime_residual_orders"))
        g["residual_orders"] += _sf(r.get("residual_orders"))
        g["n"] += int(_sf(r.get("n")))
        g["n_residual"] += int(_sf(r.get("n_residual")))
    return [{"period": lab, "store": st,
             "airtime_all": g["airtime_all"],
             "airtime_residual_orders": g["airtime_residual_orders"],
             "residual_orders": g["residual_orders"] * float(sign or 1.0),
             "n": g["n"], "n_residual": g["n_residual"]}
            for (lab, st), g in grp.items()]


def read_tx(client, org_id, variants, period_key, residual_pattern, sign=1.0, index=None):
    """`raw_ma_daily_tx` for the window, grouped per (period, store). Never raises. Same contract as
    `read_commission`.

    THE COST THIS USED TO PAY, AND THE MIGRATION THAT REMOVES IT. This is the only feed here with no
    account-grained aggregate in the database — migration 278's roll-up groups by PERIOD alone — so a
    store grain meant paging every row into Python: measured live 2026-12-20, 118,580 rows and
    19.45 s for a 12-month window on the largest tenant (and the figure §COMMCALC-138 published,
    2.3 s -> 23.7 s, is the same cost seen from the endpoint). Migration **1177** adds that grain in
    Postgres and this function asks for it FIRST, exactly as `router._breakout_tx_rows` asks 278's.

    DEGRADES, NEVER GUESSES. An un-applied 1177 (or a feed column the function can no longer see)
    raises inside PostgREST, and the paged read below answers instead — the same figures, slowly. The
    fallback is not a leftover: it is the only path on any project where 1177 has not been run, so it
    stays tested (`tests/unit/test_the_account_rollup_degrades_to_the_paged_read.py`)."""
    col = account_column(_lineage.MA_DAILY_TX)
    if not col:
        return [], False, "this feed records no processor account, so its money cannot be placed on a store"
    idx = load_store_index(client, org_id) if index is None else index
    if idx is None:
        return [], False, "the processor account -> store index could not be read for this company"
    store_of = store_of_index(idx)
    try:
        agg = (client.schema("commcalc").rpc(
            TX_ACCOUNT_ROLLUP_RPC,
            {"p_org_id": org_id, "p_periods": list(variants),
             "p_residual_pattern": residual_pattern}).execute().data)
        if agg is not None:
            return group_tx_rollup(agg, period_key, store_of, sign), bool(agg), None
    except Exception as e:
        print(f"WARN {TX_ACCOUNT_ROLLUP_RPC} RPC unavailable ({e}) — paging the rows "
              f"(run migration 1177 to remove the cost)")
    try:
        raw = _feed_read.read_all(lambda: client.schema("commcalc").table(_lineage.MA_DAILY_TX)
                                  .select(f"period,{col},order_type,merchant_discount,retail_cost")
                                  .eq("org_id", org_id).in_("period", list(variants)))
    except Exception as e:
        print(f"WARN ma_store_money daily-tx read failed: {e}")
        return [], False, "the master-agent daily-transaction rows could not be read for this window"
    rows = group_tx(raw, period_key, col, store_of, residual_pattern, sign)
    return rows, bool(raw), None


# ═══ THE TRAILING RUNGS THE CARRIER ACTUALLY PAYS — per (period, store, month-of-life) ════════════
# OWNER, 2026-12-20, reading the Commission Received report: *"as per teh report are we saying that
# we are not receiving the m2-m6 for any of the stores and the rest of the commssioin we are
# receiving is for only m1"*. Measured: no. The money is in the feed and the report never read it.
#
# THE CLASS, not the instance. "Which month-of-life rung is this master-agent dollar, and out of
# which feed" has had ONE home since mig 1087 — `ma_store_pnl.month_spiff_source_for_rung` /
# `books_month_spiff_from` (the per-rung feed answer), `declared_spiff_order_types` (the org's own
# word for a month-spiff row) and `commission_ledger.month_leg_of` (the rung itself). The P&L and
# the Gross Profit report dereference all three and have carried the trailing rungs correctly for
# months. The Commission Received breakout and the commission leg trend read the SHEET's
# `spiff_m1..m6` columns alone — and on an MA/master-agent-fed tenant the carrier leaves those blank, so
# both surfaces reported ~$2,160/month of M2-M12 against ~$86,700/month the P&L had already booked
# from the cash rows (measured live, the three months to November 2026).
#
# So the read lives HERE, beside the other two master-agent reads, and both surfaces dereference it.
# NOTHING about the rung, the vocabulary or the feed choice is decided in this file: it asks
# `ma_tx_bookings` — the very classifier the P&L books with — and keeps only what that classifier
# filed as commission, with the rung it handed out. There is no second parser to drift.
CARRIER_COMM_LINE = "carrier_comm"

#: The characters a DECLARED order-type family may contain for it to be safe to write into a
#: PostgREST filter expression. An allow-list and not an escaping rule, deliberately: a declaration
#: is tenant-supplied text, and the only narrowing this file performs is one it can build from these
#: characters alone. A family holding anything else is still honoured — by reading the whole feed and
#: letting the classifier decide — so the control costs correctness nothing.
SAFE_FILTER_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 .-_/+'")


def group_spiffs(rows, period_key, store_of, pnl_cfg, cfg, leg_cfg=None):
    """PURE: raw `raw_ma_daily_tx` rows -> one row per (period label, store, rung) carrying the
    month-spiff cash THIS ORG states on THIS feed.

    Shape: `[{"period", "store", "rung", "amount", "n"}]`, `rung` being `None` for a spiff row whose
    product label names no month at all — reported as its own unlabelled rung, never guessed into
    the first month and never dropped.

    EVERY RULE COMES FROM `ma_store_pnl.ma_tx_bookings`, the very classifier the P&L books with:
      • which order-type families are month spiffs — the ORG's `declared_spiff_order_types`;
      • which rung a row is — the one `commission_ledger.month_leg_of` call that classifier makes,
        handed out through its `legs` lockstep out-parameter (never re-read from the 'M<n>' label);
      • WHICH RUNGS BELONG TO THIS FEED AT ALL — `books_month_spiff_from` (mig 1087). A rung this org
        states on the commission SHEET books nothing here, which is what keeps the caller from
        reporting one rung out of both feeds. `sheet_states_rung` below is that same predicate asked
        from the sheet's side, for the caller to suppress the other direction with.

    THE CELL FOLD COMES FIRST, and that is not an optimisation: the rows are folded to distinct
    (period, account, order_type, product_name) cells and ONE representative cell is classified, so
    the classifier runs 18x less often on the live feed AND `n` stays an exact row count on both the
    paged path and migration 1178's pre-folded one — the two paths hand this function the same
    shape, so neither can answer differently.

    `store_attribution` is forced ON for this read-out, exactly as `ma_received_month_ladder` forces
    the basis, and for the same reason: a read-out books nothing, so giving it the store grain cannot
    move a dollar — while leaving it off would silently drop every store row for an org whose BOOKS
    are company-wide. The account -> store answer is still the caller's `store_of`."""
    from app.modules.account import ma_store_pnl as _msp
    col = account_column(_lineage.MA_DAILY_TX)
    read_cfg = dict(cfg or {})
    read_cfg["store_attribution"] = True
    cells = {}
    for r in rows or []:
        r = r or {}
        lab = (period_key or {}).get(str(r.get("period") or "").strip())
        if not lab:
            continue
        key = (lab, str(r.get(col) or "").strip(), str(r.get("order_type") or ""),
               str(r.get("product_name") or ""))
        c = cells.setdefault(key, {"retail_cost": 0.0, "n": 0})
        c["retail_cost"] += _sf(r.get("retail_cost"))
        c["n"] += int(_sf(r.get("rows")) or 1)
    grp = {}
    for (lab, acct, ot, prod), c in cells.items():
        rep = {"period": lab, col: acct, "order_type": ot, "product_name": prod,
               "retail_cost": c["retail_cost"], "merchant_discount": 0.0}
        legs = []
        for (line, booked_acct, amt, _detail), (_bucket, rung) in zip(
                _msp.ma_tx_bookings([rep], pnl_cfg, read_cfg, legs=legs, leg_cfg=leg_cfg), legs):
            if line != CARRIER_COMM_LINE:
                continue
            k = (lab, store_of(booked_acct), rung)
            g = grp.setdefault(k, {"amount": 0.0, "n": 0})
            g["amount"] += _sf(amt)
            g["n"] += c["n"]
    return [{"period": lab, "store": st, "rung": rung,
             "amount": round(g["amount"], 2), "n": g["n"]}
            for (lab, st, rung), g in grp.items()]


def sheet_states_rung(cfg, leg_cfg=None):
    """A predicate `(leg_month) -> bool`: does THIS org state this rung on the commission SHEET?

    The caller folds the sheet's `spiff_mN` columns and must drop exactly the columns whose rung it
    is about to report out of the CASH feed instead — otherwise one rung is reported twice, from two
    feeds that carry the same money at a lag. This is `books_month_spiff_from` asked from the sheet's
    side; it is NOT a second rule, and a caller that cannot resolve the config at all keeps the
    sheet (the pre-fix behaviour), never silently loses it."""
    from app.modules.account import ma_store_pnl as _msp
    if cfg is None:
        return lambda _leg: True
    return lambda leg: _msp.books_month_spiff_from(_msp.BASIS_EARNED, cfg, leg, leg_cfg)


def read_spiffs(client, org_id, variants, period_key, pnl_cfg, cfg, index=None, leg_cfg=None):
    """`raw_ma_daily_tx` month-spiff cash for the window, per (period, store, rung). Never raises.

    Same `(rows, ready, note)` contract as `read_commission` / `read_tx`: `ready` False means the
    rungs could not be read at all and `note` says why in words a page can print, so the caller
    EXCLUDES the money and SAYS SO rather than reporting a silent zero for a rung the carrier paid.

    THE COST, AND THE MIGRATION THAT WOULD REMOVE IT. The rung lives in the row's product label, so
    no per-period aggregate can carry it and this read pages the feed (measured 2026-12-20: 134,173
    rows for the largest tenant). Migration **1178** adds `commission_received_tx_spiff_rollup`, the
    per-(period, account, order_type, product_name) pre-fold — 18x fewer cells on the same tenant —
    and this function asks for it FIRST, exactly as `read_tx` asks 1177's. The rung is still decided
    in Python from the label the roll-up returns: putting a rung parser in SQL would be the second
    parser this module exists to avoid."""
    from app.modules.account import ma_store_pnl as _msp
    col = account_column(_lineage.MA_DAILY_TX)
    if not col:
        return [], False, "this feed records no processor account, so its money cannot be placed on a store"
    if _msp.BASIS_RECEIVED not in _msp.month_spiff_feeds_used(cfg):
        # This org states every rung on the commission SHEET. That is correct isolation, not a gap:
        # nothing is read, nothing is said, and the sheet keeps every rung it had.
        return [], False, None
    if not _msp.declared_spiff_order_types(cfg):
        # On the cash feed WITH no vocabulary to recognise a month spiff by: the one state that must
        # be named, because a read that identifies nothing looks exactly like a feed that sent
        # nothing (directive 2026-10-30).
        return [], False, _msp.spiff_vocabulary_note(cfg)
    idx = load_store_index(client, org_id) if index is None else index
    if idx is None:
        return [], False, "the processor account -> store index could not be read for this company"
    store_of = store_of_index(idx)
    raw = None
    try:
        agg = (client.schema("commcalc").rpc(
            SPIFF_ROLLUP_RPC,
            {"p_org_id": org_id, "p_periods": list(variants),
             "p_order_types": sorted(_msp.declared_spiff_order_types(cfg))}).execute().data)
        if agg is not None:
            # The roll-up returns the account under the NEUTRAL name `account`; the classifier reads
            # the FEED's own column, so it is restored here rather than spelled in the migration.
            raw = [{"period": r.get("period"), col: r.get("account"),
                    "order_type": r.get("order_type"), "product_name": r.get("product_name"),
                    "retail_cost": r.get("retail_cost"), "merchant_discount": 0.0,
                    "rows": r.get("n")}
                   for r in agg]
    except Exception as e:
        print(f"WARN {SPIFF_ROLLUP_RPC} RPC unavailable ({e}) — paging the rows "
              f"(run migration 1178 to remove the cost)")
    if raw is None:
        try:
            # NARROWED BY THE ORG'S OWN DECLARATION, which is what makes this affordable before
            # migration 1178 exists: only the order-type families this company calls a month spiff
            # can produce a rung, so only those rows are fetched — measured 2026-12-20, 13,343 of
            # 134,173 rows on the largest tenant, 20.4 s -> 2.2 s. The classifier still decides: a
            # row that is really a residual or an MDF row books nothing here, exactly as in the
            # P&L, so this can only remove rows the rule would have ignored anyway.
            #
            # `ilike` and not `in_`, because the rule it narrows for compares CASE-INSENSITIVELY and
            # a server-side filter stricter than its own rule drops rows silently. (`ilike_any_of`
            # was MEASURED returning zero rows for a family containing spaces — a narrowing that
            # fails closed is worse than none, so it is not used.)
            #
            # A DECLARED FAMILY IS TENANT-SUPPLIED TEXT GOING INTO A FILTER GRAMMAR, so it is
            # ALLOW-LISTED rather than escaped: a family is only narrowed on when every character of
            # it is one `SAFE_FILTER_CHARS` names. Anything else — a quote, a comma, a parenthesis, a
            # `&`, a control character — and NOTHING is narrowed: the whole feed is read and the
            # classifier decides, which is slower and exactly as correct. Refusing to build the
            # expression is the control; there is no escaping rule here to get wrong.
            _want = sorted({str(t).strip() for t in ((cfg or {}).get("spiff_order_types") or ())
                            if str(t).strip()})
            _narrow = (",".join('order_type.ilike."%s"' % t for t in _want)
                       if _want and all(set(t) <= SAFE_FILTER_CHARS for t in _want) else None)

            def _page():
                q = (client.schema("commcalc").table(_lineage.MA_DAILY_TX)
                     .select(f"period,{col},order_type,product_name,retail_cost,merchant_discount")
                     .eq("org_id", org_id).in_("period", list(variants)))
                return q.or_(_narrow) if _narrow else q

            raw = _feed_read.read_all(_page)
        except Exception as e:
            print(f"WARN ma_store_money spiff read failed: {e}")
            return [], False, "the master-agent daily-transaction rows could not be read for this window"
    rows = group_spiffs(raw, period_key, store_of, pnl_cfg, cfg, leg_cfg)
    return rows, bool(raw), None


# ═══ THE ACTIVATIONS A TRAILING PAYMENT WAS EARNED BY — one read, two callers ══════════════════════
# OWNER ASK 2026-12-22 (§COMMCALC-140): *"i need to see in teh m2-m6 columns the amount of money paid
# for the activations done in the previous months, for a given store"*. A cohort view needs the
# ACTIVATION side of the same money this module already reads the payment side of.
#
# IT WAS ALREADY WRITTEN ONCE. `payables/router._activation_rows` (§PAYABLES-04) reads exactly this —
# the activations that have a dated, priced line — to project what is still coming. Writing a second
# read for the cohort view would be two paths answering one question off one feed, which the house
# rules call a defect because they will drift. So the read moved HERE, beside the other master-agent
# store reads, and BOTH callers dereference it: the forward projection and the backward cohort.
#
# NOTHING IS SPELLED IN IT. The DATE column, the STORE column and its KIND, and the MRC column and
# its BASIS are four facts with four one-homes in `data_lineage_registry`; the net -> list conversion
# is `payables.projected_receipts.list_mrc`'s, which refuses rather than guessing a gross-up nobody
# declared. `account_keyed_note` is the CALLER'S words, injected, so this module does not reach into
# a payables vocabulary to describe a payables condition.
def read_activations(client, org_id, feed, *, gross_up, want_store=None, want_markets=None,
                     market_of=None, store_of=None, since=None, until=None,
                     account_keyed_note=None):
    """Activations with a dated, priced line, from the feed that states both. Returns (rows, meta).

    An account-keyed store reaches a store only through the injected `store_of`; a filter that cannot
    be applied narrows NOTHING and says so, because dropping the rows would read as "this store
    activated none". Never raises: a read it cannot make is REPORTED on `meta['error']` and never
    returned as an empty month.
    """
    from app.modules.payables import projected_receipts as _proj
    table, mrc_col, basis = feed
    date_col = _lineage.data_date_column(table)
    store_dec = _lineage.store_column(table)
    store_col = store_dec[0] if store_dec else None
    cols = ",".join(sorted({c for c in (date_col, mrc_col, store_col) if c}))
    meta = {"table": table, "date_column": date_col, "mrc_column": mrc_col, "mrc_basis": basis,
            "store_column": store_col, "unpriced_rows": 0, "undated_rows": 0,
            "filter_note": None, "truncated": False, "error": None}
    if basis == _lineage.MRC_BASIS_NET and _proj._f(gross_up) is None:
        meta["basis_note"] = _lineage.MRC_NET_BASIS_NOTE

    def make_query():
        q = (client.schema("commcalc").table(table)
             .select(_feed_read.with_key(cols)).eq("org_id", org_id))
        if since:
            q = q.gte(date_col, since)
        if until:
            q = q.lte(date_col, until)
        return q

    rows = []
    try:
        # PAGED THROUGH THE §CORE-05 ONE HOME.
        for r in _feed_read.read_all(make_query):
            st = (str(r.get(store_col) or "").strip() if store_col else "")
            if store_dec and store_dec[1] == _lineage.STORE_KEY_ACCOUNT:
                st = (store_of(st) or "") if store_of else ""
                if not st and (want_store or want_markets):
                    # The account could not be placed. Keeping the row is the conservative answer: a
                    # figure short by the stores it failed to resolve would read as a smaller
                    # business rather than as an unresolved account.
                    meta["filter_note"] = account_keyed_note
            if st and want_store and not want_store(st):
                continue
            mkt = market_of(st) if (market_of and st) else None
            if want_markets and st and str(mkt or "").lower() not in want_markets:
                continue
            listed = _proj.list_mrc(r.get(mrc_col), basis=basis, gross_up=gross_up)
            rows.append({"date": r.get(date_col), "mrc": listed, "count": 1,
                         "store": st or None, "market": mkt})
    except Exception as e:                        # noqa: BLE001 — reported, never read as "no sales"
        print(f"WARN ma_store_money activation read failed: {e}")
        meta["error"] = str(e)
        return [], meta
    return rows, meta


def group_activations(rows, *, miss_key=MISS_KEY):
    """PURE: activation rows -> {(store key, 'YYYY-MM'): {lines, list_mrc, priced_lines}}.

    The cohort grain of the activation side, and the shape `commission_cohort.fold` takes as its
    `cohorts`. A row with no usable date belongs to no month and is counted as such by the caller
    rather than placed on one; a row whose plan price could not be converted to list still COUNTS as
    an activation, because the cohort's size is a fact even when its price is not — and a cohort with
    lines but no priced line is reported as unpriced rather than as unexpected zero.
    """
    from app.modules.commcalc import commission_cohort as _cohort
    out = {}
    for r in rows or []:
        ym = _cohort.month_key(str((r or {}).get("date") or "")[:7])
        if not ym:
            continue
        key = (str(r.get("store") or miss_key), ym)
        g = out.setdefault(key, {"lines": 0, "list_mrc": 0.0, "priced_lines": 0})
        n = int(_sf(r.get("count")) or 1)
        g["lines"] += n
        if r.get("mrc") is not None:
            g["list_mrc"] = round(g["list_mrc"] + _sf(r.get("mrc")) * n, 2)
            g["priced_lines"] += n
    for g in out.values():
        if not g["priced_lines"]:
            g["list_mrc"] = None
    return out


def first_activation_month(client, org_id, feed):
    """The EARLIEST month the activation statement carries for this org ('YYYY-MM'), or None.

    WHY A REPORT NEEDS IT, and why it is read rather than assumed. A cohort view reaches back as far
    as the PAYMENT feed goes, but its expected side can only reach as far back as the feed that
    records activations — so a cohort older than this month has payments with no activation record to
    sit against, and reading that as a shortfall would invent one. Measured live 2026-12-22 on the
    MA-fed tenant: the statement's earliest month holds roughly a quarter of a normal month's rows,
    which is why that month is FLAGGED and not merely bounded.

    One row, ordered on the feed's own declared date column. Never raises."""
    table, _mrc, _basis = feed
    col = _lineage.data_date_column(table)
    if not col:
        return None
    try:
        rows = (client.schema("commcalc").table(table).select(col).eq("org_id", org_id)
                .not_.is_(col, "null").order(col).limit(1).execute().data) or []
    except Exception as e:                        # pragma: no cover - reported, not raised
        print(f"WARN ma_store_money first activation month unavailable: {e}")
        return None
    if not rows:
        return None
    from app.modules.commcalc import commission_cohort as _cohort
    return _cohort.month_key(str(rows[0].get(col) or "")[:7])
