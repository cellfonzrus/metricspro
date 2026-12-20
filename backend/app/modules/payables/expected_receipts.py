"""ONE read for "what money is expected to COME IN, and on which day" — the inbound mirror of
`payables/owed_read.py`.

Index §PAYABLES-02. Lock: `backend/harness_cash_calendar.py`.

WHY THIS EXISTS, and it is not tidiness. The outbound half of the owner's question already has one
home: `owed_read.dated_owed` is read by the Daily Owed surface and by the weekly roll-up alike, so the
week cannot total something the day disagrees with (§COMMCALC-34). The inbound half had no home at
all, and the obvious build gives the new calendar its own read of whichever commission feed the house
org happens to use. That is two defects in one commit:

  · a SECOND derivation of "what has the carrier not paid us yet", free to drift from the commission
    surfaces that already answer it — the duplicate defect CLAUDE.md makes a build gate; and
  · ONE TENANT'S FEED standing in for every tenant's. Measured 2026-11-09: `raw_payment_detail` holds
    rows for the house org only, and `raw_ma_commission` for the processor-fed tenant only. A reader
    that named either table would have told the other tenant it is expecting nothing — the exact
    shape of the 1,034-handsets-read-as-zero defect behind CLAUDE.md's "Every feature is for EVERY
    tenant" rule.

So the source is DECLARED per tenant, on `commcalc.receipt_source_map`, and this module reads the
declaration rather than knowing any feed's name.

WHAT IS DECLARED, AND WHAT IS DEREFERENCED
──────────────────────────────────────────
DECLARED by the tenant (one row per inbound money source):
  · `source_table`   — which relation states money the carrier/processor will pay us;
  · `amount_field`   — which column on it is the money;
  · the payout rhythm — read by `receipt_schedule.resolve_schedule`, which rules on it.

DEREFERENCED, never declared twice:
  · **which column dates a row** — `data_lineage_registry.DATA_DATE_COLUMN_BY_TABLE`, which has been
    the one home for that fact since the feed watchdog shipped. A second copy here would be the
    §19.18 divergence, and that registry's `None` entries are DECLARATIONS: a feed the registry says
    carries no single dating column cannot be a receipt source, and is refused rather than guessed
    around. A table the registry has never heard of is refused for the same reason.
  · **the store identity and the market** — the CALLER injects its resolvers, exactly as `owed_read`
    takes them, so §64 and RULE FIVE keep their own homes instead of gaining copies here.
  · **which sign means money EARNED** — `commission_ledger.SIGN_CONVENTIONS` and its
    `signed_amount`, the vocabulary the commission ledger and the onboarding intake already share.
    The tenant DECLARES which of those its money column follows (`amount_sign_convention`) and this
    module only applies it. Measured 2026-11-27: the master-agent commission feed writes money owed
    TO the dealer as a NEGATIVE, so summing that column raw reported about minus $45,000 a week of
    expected receipts — a tenant's income shown as a debt. Flipping a sign inside this read would
    have been the §19.18 copy of a convention that already has a home, and hard-coding the flip for
    that one feed would have been the per-tenant code RULE TWO forbids.

A DECLARED SOURCE THAT CANNOT BE READ IS REPORTED (§COMMCALC-29). The two outcomes "this tenant
declared nothing" and "this tenant's declaration names a column that does not exist" are the same
empty table on screen and must never be the same answer in the payload. `declared` and `error` are
separate fields for exactly that reason, and an unreadable declaration is `declared: True` with the
failure in words.

AN EMPTY RESULT IS NEVER A ZERO. `measured` is False where nothing could be placed on a day, and
`note` says which half of the setup is missing. A $0.00 total here would read as "the carrier owes us
nothing", which is a sentence about the carrier, while the truth is a sentence about the setup.

NO CARRIER, TENANT OR PRODUCT NAME (RULE TWO), and no feed name of its own.
"""
from app.modules.commcalc import commission_ledger as _ledger
from app.modules.commcalc import data_lineage_registry as _lineage
from app.modules.commcalc import date_window
from app.modules.core import feed_read as _feed_read
from app.modules.payables import receipt_schedule as _rs

#: The tenant's declaration of its own inbound money sources.
SOURCE_MAP = "receipt_source_map"

#: The sign a money column is read with when the tenant has declared none: ITS FACE VALUE — a
#: positive number is money coming in. Deliberately NOT `commission_ledger`'s own default, which is
#: `payout_negative` because that is what the master-agent STATEMENTS it was written for do. On this
#: side the declaration describes an arbitrary column of an arbitrary feed, and the only default that
#: asserts nothing about a carrier's export convention is to take the column at its word. A feed that
#: writes earnings negative therefore has to say so — which is what the first such tenant did.
DEFAULT_SIGN_CONVENTION = _ledger.SIGN_PAYOUT_POSITIVE

GRAIN_STATEMENT_LINE = "statement_line"

PAGE = 1000
#: A hard stop so a runaway page loop cannot hang a request. Reached means INCOMPLETE, and the caller
#: is told rather than handed a short total that looks whole.
MAX_PAGES = 60

#: The one place each setup state is put into words.
NOT_DECLARED_NOTE = ("No inbound money source is declared for this tenant, so there is nothing to "
                     "expect on a day. Declare which feed states what the carrier will pay us, "
                     "which column is the money, and the payout cycle.")
NO_TABLE_NOTE = ("The table that holds these declarations does not exist yet, so nothing can have "
                 "been declared. Apply migration 1115_receipt_source_map.sql, then declare each "
                 "tenant's inbound money source and payout cycle.")
NO_DATE_COLUMN_NOTE = ("The declared source has no column that names the day a row is about, so its "
                       "money cannot be placed on a calendar. Declare a day-grain source instead.")
SCHEMA_BEHIND_NOTE = ("These declarations are being read without the several-pay-days and "
                      "money-sign columns, because migration 1133_payout_weekdays_and_sign.sql has not been "
                      "applied. Everything already declared still answers; a carrier that pays on "
                      "more than one weekday, or whose feed writes earnings as a negative, cannot "
                      "be declared until it runs.")
UNREADABLE_NOTE = ("An inbound money source IS declared for this tenant but could not be read. This "
                   "is a setup fault, not an empty month — the figures below are incomplete.")
INCOMPLETE_NOTE = ("More rows exist than this read will page through, so the total below is a floor "
                   "rather than the whole amount.")


def earning_date_field(source_table):
    """Which column on `source_table` names the day its row is about — DEREFERENCED from the lineage
    registry, which is that fact's one home.

    Returns None for a relation the registry has never heard of AND for one it declares has no single
    dating column. Both are refusals rather than guesses: the registry's `None` is a stated fact, and
    an unregistered table is one nobody has stated anything about. A reader that fell back to a
    literal column name would be the second copy this function exists to prevent.
    """
    tbl = str(source_table or "").strip()
    if not tbl:
        return None
    return _lineage.DATA_DATE_COLUMN_BY_TABLE.get(tbl) or None


def settlement_date_field(source_table):
    """Which column carries this feed's OWN statement of when the money settles — DEREFERENCED from
    the lineage registry (§PAYABLES-03), which is that fact's one home.

    NOT the same column as `earning_date_field`, and the whole defect was that it used to be. The
    earning column says what day the money was made; this one says what day it moves. A feed that
    states no settlement date answers None, and the `statement_date` cadence is then REFUSED on it
    rather than quietly reading the earning day and calling it a payment date.
    """
    return _lineage.settlement_date_column(source_table)


def store_naming_field(source_table):
    """Which column of this feed names its store, and what KIND of key it holds — DEREFERENCED from
    the lineage registry (§PAYABLES-03). `(column, kind)` or None.

    ★ THERE IS NO DEFAULT, AND THE DEFAULT IS WHAT BROKE ★. This module used to take
    `store_field="business_address"` as a keyword default and select that column from whatever feed
    a tenant declared. `business_address` is a column of ONE org's feed; the processor-fed tenant's
    commission sheet names its store `merchant_account_id` and has no address column of any spelling,
    so all twelve of that tenant's declarations failed to read with
    `column raw_ma_commission.business_address does not exist`, the inbound half reported a setup
    fault, and the measured OWED half was blanked with it because an unmeasured side refuses to net.
    Its calendar had been empty since the day it was declared; the house org's worked throughout.
    That is a house default carrying ONE TENANT'S VOCABULARY, which `CLAUDE.md` bans outright: a
    default is right for a POLICY and wrong for a tenant's own words.
    """
    return _lineage.store_column(source_table)


def moves_money_in(amount, convention) -> bool:
    """Is this amount, AFTER the tenant's declared sign convention is applied, money ARRIVING?

    THE ORDER MATTERS AND IS THE POINT. The direction test runs on the SIGNED amount, never on the
    column as written, or it would be answering about the file's spelling instead of about the money.

    THE DEFECT (measured live 2026-12-17). An inbound source summed its declared column whatever the
    sign, and one declared column on the processor-fed tenant is a FUNDING line — money the dealer
    puts IN to the wallet. Under that tenant's declared `payout_negative` convention November's
    funding read as **minus $44,916.65 of expected income**, on the one report whose entire purpose
    is to say what is arriving. Money moving the other way on an inbound source is a real fact and is
    REPORTED beside the receipts (`outbound_amount`), never netted into them and never dropped.

    ZERO IS NOT MONEY IN. A line that moves nothing belongs on no cash calendar — the same ruling
    `vendor_invoice.is_credit_line` makes for the wallet's own zero-value rows.

    `convention` is a `commission_ledger` convention NAME or the resolved dict; a name is resolved
    through that home's own `convention_named` rather than being re-parsed here. The arithmetic is
    `signed_amount` and is not restated.
    """
    conv = (_ledger.convention_named(convention) if isinstance(convention, str) else convention)
    signed = _ledger.signed_amount(amount, conv)
    try:
        return float(signed or 0) > 0
    except (TypeError, ValueError):
        return False


#: WHAT THE SURFACE SAYS when a declared source names a store by a key this read cannot compare with
#: a store. Said in words rather than silently returning everything (which would ignore the filter) or
#: nothing (which would read as "this store has nothing coming").
NO_STORE_COLUMN_NOTE = ("This feed names no store — the carrier bills and pays the dealer account, "
                        "not a door — so a store or market filter cannot narrow it. Its money is "
                        "shown in full and belongs to the company rather than to one store.")
UNDECLARED_STORE_COLUMN_NOTE = ("Nobody has declared which column of this feed names a store, so a "
                                "store or market filter cannot be applied to it. Its money is shown "
                                "in full; register the feed's store column to narrow it.")
ACCOUNT_KEYED_NOTE = ("This feed names a processor ACCOUNT rather than a store. Accounts are "
                      "resolved to stores through the account-to-store index; an account that index "
                      "does not carry is reported rather than filed under no store.")
OUTBOUND_ON_INBOUND_NOTE = ("Some rows on a declared inbound source move money the OTHER way (a "
                            "funding or a clawback line). They are reported separately and are not "
                            "netted into the expected receipts, because a negative receipt is not a "
                            "receipt.")


#: Every column a declaration is read with, and the subset that existed before migration 1133. TWO
#: LISTS ON PURPOSE: a landed migration number says nothing about the one below it (the 1093/1094
#: lesson), so this read asks for the newer columns and, if the schema has not caught up, falls back
#: to the older set and SAYS SO — rather than failing a working report over a column nobody has added
#: yet. The fallback is never silent and never the first attempt.
SELECT_COLS = ("label,source_table,amount_field,payout_cadence,payout_weekday,payout_weekdays,"
               "payout_days,payout_day_of_month,payout_net_days,amount_sign_convention,is_active")
SELECT_COLS_PRE_1133 = ("label,source_table,amount_field,payout_cadence,payout_weekday,"
                        "payout_days,payout_day_of_month,payout_net_days,is_active")


def amount_convention(src):
    """The SIGN CONVENTION the tenant declared for one money column, as a convention dict.

    DEREFERENCED from `commission_ledger`: the vocabulary ("is money you earned positive or negative
    in this file") and the arithmetic both already have a home shared by the ledger and the
    onboarding intake, and a second spelling of either here would be the §19.18 divergence. An
    undeclared or unrecognised value reads as `DEFAULT_SIGN_CONVENTION` — the column at face value —
    rather than as the ledger's own statement-shaped default; see that constant for why.
    """
    declared = str((src or {}).get("amount_sign_convention") or "").strip().lower()
    return _ledger.convention_named(declared if declared in _ledger.SIGN_CONVENTIONS
                                    else DEFAULT_SIGN_CONVENTION)


def declared_sources(client, org_id):
    """The tenant's ACTIVE inbound money declarations, and whether the declaration table is reachable.

    Returns {rows, error, table_missing, schema_behind}. Nothing raises: a platform where the
    migration has not been applied must REPORT that, not 500 on a report.

    THE TABLE BEING ABSENT IS NOT A BAD DECLARATION, and the two must not collapse into one answer.
    If the declaration table does not exist, nobody has been able to declare anything — so that is
    `declared: False` with the migration named, the same answer as a tenant who simply has not set up
    yet. A declaration that EXISTS and cannot be read is the §COMMCALC-29 case and stays
    `declared: True`.
    """
    def _read(cols):
        return (client.schema("commcalc").table(SOURCE_MAP).select(cols)
                .eq("org_id", org_id).limit(200).execute().data or [])

    behind = False
    try:
        rows = _read(SELECT_COLS)
    except Exception as exc:                      # noqa: BLE001 — a setup fault is reported, not raised
        try:
            rows = _read(SELECT_COLS_PRE_1133)
            behind = True
        except Exception:                         # noqa: BLE001 — the real fault is the first one
            return {"rows": [], "table_missing": True, "schema_behind": False,
                    "error": "%s.%s is not readable: %s" % ("commcalc", SOURCE_MAP, exc)}
    # An INACTIVE declaration is not a declaration: a tenant can switch one off without deleting the
    # row that records what it was.
    return {"rows": [r for r in rows if r.get("is_active") is not False],
            "error": None, "table_missing": False, "schema_behind": behind}


def _source_rows(client, org_id, src, win, date_field, extra_fields=()):
    """Every row of ONE declared source inside the window, paged. Raises on a bad declaration, which
    the caller turns into a reported setup fault.

    `extra_fields` are the OTHER columns this read needs — the feed's own store-naming column and its
    settlement column, both DEREFERENCED by the caller from the lineage registry. A literal column
    name stood here and selected one org's address column from every tenant's feed (§PAYABLES-03);
    an empty `extra_fields` now means "this feed carries neither", which is a true statement about
    the feed rather than a column request that cannot be served.
    """
    table = str(src.get("source_table") or "").strip()
    amount_field = str(src.get("amount_field") or "").strip()
    cols = ",".join(sorted({date_field, amount_field} | {f for f in extra_fields if f}))

    def make_query():
        q = (client.schema("commcalc").table(table)
             .select(_feed_read.with_key(cols)).eq("org_id", org_id))
        return date_window.apply_window(q, date_field, win) if win else q

    # PAGED THROUGH THE §CORE-05 ONE HOME, and the loop it replaces was WRONG ON LIVE DATA.
    # It cut its pages with `.range()` over `.order(date_field)` alone — and a payment date is not
    # unique, so the rows sharing a date have no order of their own. PostgREST served a different
    # slice of each boundary on every call: measured on the house org, three successive reads of
    # December 2026 returned $291,655.15, $312,712.39 and $341,146.07 from a table nothing was
    # writing to. The figure was not drifting with the feed; the READ was drawing a different
    # sample each time, serving some rows twice and never serving others. `read_all` pages on the
    # table's own unique key, has no ceiling that silently truncates, and RAISES rather than
    # returning a partial feed — which this function's caller already turns into a reported setup
    # fault, the only safe answer about money nobody managed to read.
    return _feed_read.read_all(make_query), False


def dated_receipts(client, org_id, win, *, want_store=None, want_markets=None, market_of=None,
                   store_of=None):
    """The money expected to come IN, grouped onto the DAYS the declared payout cycle says it lands.

    Returns {days, total, source, sources, grain, declared, measured, error, note, unplaced_rows,
    unplaced_amount, bases, schema_behind}.

    `want_store` / `market_of` are the CALLER'S resolvers — store identity (§64) and the market home
    (RULE FIVE) keep their own homes rather than gaining copies here, the same contract
    `owed_read.ledger_rows` has.

    ORG-SCOPED ON EVERY READ, including the declaration itself. The cross-tenant leak this guards
    against is not hypothetical: two tenants' rows sit in the same physical tables, so an unscoped
    read of a declared source would hand one tenant another's money.

    ★ NO `store_field` ARGUMENT, AND THAT IS THE FIX ★ (§PAYABLES-03). Which column names a feed's
    store is a fact ABOUT THE FEED and is dereferenced per source from the lineage registry. It used
    to be a keyword default holding one org's column name, which made this read unserviceable for
    every tenant whose feed spells it differently. `store_of` is the CALLER'S resolver for turning a
    processor ACCOUNT into a store, injected exactly as `want_store` and `market_of` are, so the
    account-to-store index keeps its own home (mig 314) instead of gaining a copy here.
    """
    dec = declared_sources(client, org_id)
    blank = {"days": [], "total": None, "source": None, "sources": [], "grain": None,
             "measured": False, "unplaced_rows": 0, "unplaced_amount": 0.0, "bases": {},
             "table_missing": bool(dec.get("table_missing")),
             "schema_behind": bool(dec.get("schema_behind"))}
    if dec.get("table_missing"):
        return dict(blank, declared=False, error=dec["error"], note=NO_TABLE_NOTE)
    if dec["error"]:
        return dict(blank, declared=True, error=dec["error"], note=UNREADABLE_NOTE)
    if not dec["rows"]:
        return dict(blank, declared=False, error=None, note=NOT_DECLARED_NOTE)

    by_day, bases, errors, notes = {}, {}, [], []
    answered, unplaced_n, unplaced_amt, truncated = [], 0, 0.0, False
    outbound_n, outbound_amt = 0, 0.0
    narrowing = bool(want_store) or want_markets is not None

    for src in dec["rows"]:
        table = str(src.get("source_table") or "").strip()
        amount_field = str(src.get("amount_field") or "").strip()
        date_field = earning_date_field(table)
        if not table or not amount_field:
            errors.append("a declaration is missing its source table or amount column")
            continue
        if not date_field:
            errors.append("%s: %s" % (table, NO_DATE_COLUMN_NOTE))
            continue
        # BOTH EXTRA COLUMNS ARE THE REGISTRY'S ANSWER, NEVER A LITERAL (§PAYABLES-03). A feed that
        # declares neither is read with neither, which is a true statement about the feed.
        settle_field = settlement_date_field(table)
        store_dec = store_naming_field(table)
        store_col = store_dec[0] if store_dec else None
        store_kind = store_dec[1] if store_dec else None
        try:
            rows, trunc = _source_rows(client, org_id, src, win, date_field,
                                       extra_fields=(store_col, settle_field))
        except Exception as exc:                  # noqa: BLE001 — §COMMCALC-29: reported, never swallowed
            errors.append("%s.%s could not be read: %s" % (table, amount_field, exc))
            continue
        truncated = truncated or trunc

        # A FILTER THAT CANNOT BE APPLIED SAYS SO, in words, and narrows NOTHING. Dropping every row
        # would read as "this store has nothing coming in" — a plausible-looking zero over a feed
        # that simply does not name doors — and silently keeping them would let a reader believe the
        # pick had been honoured. Which of the two refusals it is matters: a feed DECLARED to name no
        # store is a fact about the carrier; an unregistered feed is a gap in the registry.
        src_note = None
        if narrowing and not store_col:
            src_note = (NO_STORE_COLUMN_NOTE if _lineage.declares_store_column(table)
                        else UNDECLARED_STORE_COLUMN_NOTE)
        kept = []
        for r in rows:
            if store_col:
                raw = str(r.get(store_col) or "").strip()
                # An ACCOUNT names a store only through the caller's index; with no index injected
                # the account cannot be turned into a store and the row is not narrowed away on the
                # strength of a comparison that was never possible.
                if store_kind == _lineage.STORE_KEY_ACCOUNT:
                    st = str((store_of(raw) if (store_of and raw) else "") or "").strip()
                    if not st and narrowing and src_note is None:
                        src_note = ACCOUNT_KEYED_NOTE
                else:
                    st = raw
                if want_store and not want_store(st):
                    continue
                if want_markets is not None:
                    mkt = market_of(st) if market_of else None
                    if str(mkt or "").lower() not in want_markets:
                        continue
            kept.append(r)

        schedule = _rs.resolve_schedule(src)
        conv = amount_convention(src)

        # ── THE DIRECTION SPLIT. An inbound source may carry lines moving money the OTHER way (a
        # wallet funding, a clawback). They are REPORTED beside the receipts, never netted into
        # them: a negative receipt is not a receipt, and one live declaration turned a tenant's own
        # funding into minus $44,916.65 of "expected income" (§PAYABLES-03).
        coming_in, going_out = [], []
        for r in kept:
            (coming_in if moves_money_in(r.get(amount_field), conv) else going_out).append(r)
        for r in going_out:
            moved = _ledger.signed_amount(r.get(amount_field), conv)
            try:
                moved = float(moved or 0)
            except (TypeError, ValueError):
                moved = 0.0
            if moved:                              # a zero line moves nothing and is reported as nothing
                outbound_n += 1
                outbound_amt += abs(moved)

        roll = _rs.roll_up(coming_in, schedule, date_field=date_field,
                           settlement_field=settle_field,
                           amount_of=lambda r, _f=amount_field, _c=conv:
                           _ledger.signed_amount(r.get(_f), _c))
        answered.append({"label": str(src.get("label") or table), "source_table": table,
                         "cadence": roll["cadence"], "cadence_declared": roll["cadence_declared"],
                         "total": roll["total"], "measured": roll["measured"],
                         "unplaced_amount": roll["unplaced_amount"],
                         "store_column": store_col, "store_key_kind": store_kind,
                         "settlement_column": settle_field,
                         "note": roll["note"] or src_note})
        if roll["note"]:
            notes.append(roll["note"])
        if src_note:
            notes.append(src_note)
        unplaced_n += roll["unplaced_rows"]
        unplaced_amt += roll["unplaced_amount"]
        for b, n in roll["bases"].items():
            bases[b] = bases.get(b, 0) + n
        for d in roll["days"]:
            e = by_day.setdefault(d["date"], {"date": d["date"], "count": 0, "amount": 0.0,
                                              "basis": d["basis"], "label": d["label"]})
            e["count"] += d["count"]
            e["amount"] += d["amount"]
            # Two sources landing on one day is one day with two rhythms behind it. The day names the
            # bases it really has rather than keeping whichever arrived first.
            if e["basis"] != d["basis"]:
                e["basis"] = "mixed"
                e["label"] = "more than one payout cycle lands today"

    days = [dict(v, amount=round(v["amount"], 2)) for v in by_day.values()]
    days.sort(key=lambda x: x["date"])
    if truncated:
        notes.append(INCOMPLETE_NOTE)
    if dec.get("schema_behind"):
        notes.append(SCHEMA_BEHIND_NOTE)
    note = next((n for n in notes if n), None)
    if errors and not note:
        note = UNREADABLE_NOTE
    measured_any = any(s["measured"] for s in answered)
    return {"days": days,
            # A total is a figure only where something could be measured. Under a complete
            # declaration an empty read really is $0.00; otherwise it is None, never a zero.
            "total": (round(sum(d["amount"] for d in days), 2) if measured_any else None),
            # The single `source` names the relation that answered when exactly one did, so the
            # existing "the response names its source" contract holds; `sources` carries them all.
            "source": (answered[0]["source_table"] if len(answered) == 1 and answered[0]["measured"]
                       else (answered[0]["source_table"] if len(answered) == 1 and days else None)),
            "sources": answered, "grain": (GRAIN_STATEMENT_LINE if days else None),
            # MEASURED means a declaration could date a dollar, NOT that one happened to be there.
            # A store filter that matches nothing is a real $0.00 under a complete declaration; an
            # undeclared (or incompletely declared) carrier is an unknown. Those are different
            # answers and the surface prints them differently.
            "declared": True, "measured": any(s["measured"] for s in answered),
            "table_missing": False, "schema_behind": bool(dec.get("schema_behind")),
            "error": ("; ".join(errors) if errors else None), "note": note,
            "unplaced_rows": unplaced_n, "unplaced_amount": round(unplaced_amt, 2), "bases": bases,
            # MONEY MOVING THE OTHER WAY ON AN INBOUND SOURCE — named, never netted, never dropped.
            "outbound_rows": outbound_n, "outbound_amount": round(outbound_amt, 2),
            "outbound_note": (OUTBOUND_ON_INBOUND_NOTE if outbound_n else None)}
