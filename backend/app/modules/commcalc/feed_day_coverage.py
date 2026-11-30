"""ONE home for *"which store-days of a per-store feed do we have, and which are still to fetch?"*

Index §COMMCALC-82. Lock: `backend/harness_feed_day_coverage.py`.

WHY THIS EXISTS. The processor back office is fronted by a security appliance that refuses automated
clients from every address tried (§COMMCALC-74/75), and the owner confirmed it offers no scheduled
delivery of its own. So the file arrives because a PERSON fetched it, one login per store. That is
survivable for 29 stores only if the screen says what is still outstanding, which is a question
nothing answered: the feed knew what had landed, and nobody could ask what had not.

THE DISTINCTION THIS MODULE EXISTS TO KEEP. Three states, not two:

  have     — rows landed for that store and day;
  missing  — the feed is readable and holds nothing for that store and day, so a person must fetch it;
  unknown  — the feed could not be READ, so nothing can be said about any day.

Collapsing the third into the second is the defect worth naming: an unreadable feed would render as
"every store-day missing" and send someone to download 29 files a day that are already landed. "I
could not look" and "there is nothing there" send an operator to do opposite things, so they are
never the same answer here. Same class as §PAYABLES-02's `can_date` (row count is not measurement)
and as `portal_backfill._rows` returning None rather than [] (no memory ⇒ no backfill).

NO TENANT, CARRIER, PORTAL OR STORE NAME APPEARS HERE (RULE TWO). The caller passes the stores its
own org declared and the days it wants; a store this module was not given is never a cell, which is
what makes one tenant's landed days unable to fill another's grid.
"""
from datetime import date, timedelta

#: The widest grid a screen is ever handed. A person reads a grid, and a year of columns is not a
#: grid — the catch-up is worked in pages, so the range is clamped rather than refused.
MAX_DAYS = 62

#: The window a screen opens on when the operator has named none. A WINDOW is a policy, which is the
#: one thing a house default is right for — it is nobody's vocabulary, so no tenant's words hide in it.
DEFAULT_DAYS = 14

#: A day with rows but no LINES is still a day nobody fetched: the feed holds a placeholder, not a
#: file. Spelled once, here, so no surface invents its own threshold.
MIN_LINES_FOR_HAVE = 1

HAVE, MISSING, UNKNOWN = "have", "missing", "unknown"

_UNREADABLE_NOTE = ("The settlement feed could not be read, so this grid cannot say which days are "
                    "outstanding. Nothing is reported as missing on a read that did not happen.")
_NO_STORES_NOTE = ("No store has declared a back-office login yet, so there is nothing to fetch. "
                   "Declare one login per store and its store code; the grid fills from them.")


def _day(value):
    """A 'YYYY-MM-DD' string, or None when the value is not a date. Never raises."""
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()[:10]
    if len(text) != 10:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def days_in_range(date_from, date_to):
    """The inclusive RUN of days from `date_from` to `date_to`, oldest first, clamped to MAX_DAYS.

    PURE. An unreadable or backwards range is an empty run rather than a raise or a guess: a grid
    drawn over days nobody asked for would be read as an answer about them.

    Named `days_in_range` and not `days_between` on purpose: three modules already answer "HOW MANY
    days between two dates" with an int (`ma_handset_cogs`, `device_history`, `portout_flags`), which
    is a different question. Two functions with one name is how a caller reaches for the wrong one.
    """
    a, b = _day(date_from), _day(date_to)
    if not (a and b) or a > b:
        return ()
    start, end = date.fromisoformat(a), date.fromisoformat(b)
    span = min((end - start).days + 1, MAX_DAYS)
    return tuple((start + timedelta(days=i)).isoformat() for i in range(span))


def default_range(today=None):
    """The ('YYYY-MM-DD', 'YYYY-MM-DD') window a screen opens on, ending TODAY, DEFAULT_DAYS wide.

    PURE. A caller that names its own range never reaches here; this exists so a screen opening for
    the first time shows a readable fortnight rather than either nothing or a year of columns.
    """
    end = today if isinstance(today, date) else date.today()
    return ((end - timedelta(days=DEFAULT_DAYS - 1)).isoformat(), end.isoformat())


def _cell(landed, store, day):
    """One store-day, from the landed map. `landed` is None for "could not read"."""
    if landed is None:
        return {"day": day, "state": UNKNOWN}
    got = landed.get((store, day)) or {}
    try:
        lines = int(got.get("lines") or 0)
    except (TypeError, ValueError):
        lines = 0
    if lines < MIN_LINES_FOR_HAVE:
        # Deliberately carries NO figures: a missing day has no money, and printing 0.00 beside it
        # would read as a measured zero rather than as a file nobody has fetched.
        return {"day": day, "state": MISSING}
    return {"day": day, "state": HAVE, "lines": lines,
            "payment": got.get("payment"), "fee": got.get("fee")}


def grid(stores, days, landed):
    """The store-by-day grid a person works from, and the counts beside it.

    PURE. `stores` are the store codes the caller's own org declared, `days` a run from
    `days_in_range`, and `landed` the feed's own {(store, day): {payment, fee, lines}} map — or None
    when the feed could not be read, which is reported as `measured: False` with every cell UNKNOWN.

    `undeclared_stores` names store codes the feed holds rows for that nobody declared, because a
    file uploaded under a mis-keyed store must be visible rather than dropped.
    """
    stores = tuple(s for s in (stores or ()) if str(s or "").strip())
    days = tuple(d for d in (days or ()) if _day(d))
    measured = landed is not None
    rows, have, missing = [], 0, 0
    for store in stores:
        cells = [_cell(landed, store, d) for d in days]
        s_have = sum(1 for c in cells if c["state"] == HAVE)
        s_missing = sum(1 for c in cells if c["state"] == MISSING)
        have += s_have
        missing += s_missing
        rows.append({"store": store, "days": cells, "have": s_have, "missing": s_missing,
                     "complete": bool(days) and measured and s_missing == 0})
    declared = set(stores)
    undeclared = sorted({s for (s, _d) in (landed or {}) if s and s not in declared})
    note = ""
    if not measured:
        note = _UNREADABLE_NOTE
    elif not stores:
        note = _NO_STORES_NOTE
    return {"stores": rows, "days": list(days), "have": have, "missing": missing,
            "measured": measured, "note": note, "undeclared_stores": undeclared}


def coverage(client, org_id, stores, date_from, date_to):
    """The grid for one org over one range, read through the feed's OWN per-store-day home.

    The read is `epay_ingest.per_store_day`, which is also the portal leg of the fee reconciliation —
    this module adds no second query over the settlement table, so the grid cannot disagree with the
    recon about what landed. A read that fails answers None there, which becomes `measured: False`
    here rather than a grid full of missing days.
    """
    from app.modules.commcalc import epay_ingest as _epay
    days = days_in_range(date_from, date_to)
    codes = tuple(s for s in (stores or ()) if str(s or "").strip())
    if not days:
        return grid(codes, (), {})
    landed = _epay.per_store_day(client, org_id, days[0], days[-1], store_codes=codes or None)
    return grid(codes, days, landed)


# ── HOW DEEP INTO A PERIOD HAS THIS LINE'S FEED LANDED? (owner report 2026-11-30) ────────────────
# THE DEFECT, measured live read-only on the house org 2026-11-30. The P&L showed that tenant a
# November net income of +$207,645.25 against October's −$28,443.17, and almost the whole swing was
# ONE pair of lines pricing the SAME handsets out of TWO feeds that had landed to different depths:
#
#   revenue  `vip_reimb`   ← commcalc.raw_comp_report `begin_date`   — swept daily, deep to 11-27
#   cost     `device_cost` ← commcalc.asset_ledger   `date_sold`     — distributor's stamp, 11-18
#
# `asset_ledger.date_sold` is a CLIFF, not a taper: 14–44 units a day through 11-18 and then exactly
# zero for twelve consecutive days, while the carrier statement carried $85,014 of revenue dated
# 11-19…11-27 and the POS rang 250–332 lines a day throughout. Joined by IMEI, 325 of the 340
# ledger-known handsets the POS sold on 11-19…11-30 still had no `date_sold`, so they carried no
# COGS at all (the 11-01…11-18 cohort stamps at 100%). ≈$102k–113k of device cost was not in the
# books and NOTHING on the statement said so. The same lag mis-stated a CLOSED month: September's
# accrual device cost was measured at $274,482.69 on 2026-09-29 and again on 2026-10-03 (index
# §42.4/§42.7) and the identical derivation now reads $419,348.87 — $144,866.18 arrived late.
#
# THE CLASS, not the instance. *A P&L line whose feed has not reached the period's own horizon is
# rendered as a measured number, because nothing compares feed DEPTH to the period.* The statement
# already declares a FULL zero (`device_cogs` meta `honest_zero` → the single `note` passthrough,
# ruling K3(b)), a §70 restatement and unpriced handsets — and had no case at all for "this line's
# feed covers only part of this period", so a partial month was indistinguishable from a finished one.
#
# WHY IT LIVES HERE AND NOT IN A SIBLING. This module already owns "what has this feed got, and what
# has it not", and its three-state discipline (have / missing / unknown — "I could not look" is never
# "there is nothing there") is the same distinction a depth needs. The MONTH authority is not
# re-derived either: OPEN/CLOSED and a month's calendar days are `feed_period.month_state` /
# `month_days`, dereferenced below.
#
# WHAT THIS DELIBERATELY DOES NOT ANSWER. Holes INSIDE a landed window — a feed that holds 11-01 and
# 11-18 but not 11-09 — are `pay_data_quality.statement_month_coverage`'s question, and it already
# names and PRICES them against the same two authorities (calendar for a closed month, what has
# demonstrably arrived for an open one). This answers only DEPTH, which a max-date read measures in
# one aggregate per feed instead of a day set per line, and a caller that wants the holes calls that
# one. Two functions, two questions, one authority between them — never a second rule about months.

#: A line's own feed reaches the period's horizon — nothing is owed and nothing is said.
DEPTH_MEASURED = "measured"
#: A line's feed stops SHORT of the horizon. The amount is incomplete and the statement must say so.
DEPTH_SHORT = "short"
#: The feed holds no day in the period at all. "The feed has not arrived" and "the feed arrived
#: short" are different facts (the §PAYABLES-02 / `can_date` distinction this module opens with), and
#: a full absence is already the DECLARED-ZERO case the statement handles on its own note.
DEPTH_NOT_LANDED = "not_landed"
#: The feed could not be READ. Nothing is claimed about the line — never "complete", never "short".
DEPTH_UNREAD = "unread"
#: The line rests on no day-dated feed (a period-keyed snapshot replaced whole, or a pair that nets
#: to zero by construction). Depth is not measurable, so it is not asserted.
DEPTH_UNDATED = "undated"

#: Which authority the horizon came from, so a reader never has to guess what "short" is short OF.
BASIS_CALENDAR = "calendar"
BASIS_DEEPEST_FEED = "deepest feed behind this statement"


def _depth_state(entry):
    """PURE: the state of one line's declared depth, before any horizon comparison."""
    if not entry or not entry.get("declared", True):
        return DEPTH_UNDATED
    if not entry.get("measured"):
        return DEPTH_UNREAD
    return DEPTH_MEASURED if _day(entry.get("through")) else DEPTH_NOT_LANDED


def period_depth(period, depths, today=None):
    """PURE: how deep into `period` each P&L line's own feed has landed, and which lines are SHORT.

    `period` a month spelling. `depths` is {line_key: entry}, where an entry is

        {"through": 'YYYY-MM-DD' | None,   # newest day this line's feed holds INSIDE the period
         "measured": True | False,         # False ⇒ the feed could not be read; nothing is claimed
         "declared": True | False,         # False ⇒ the line rests on no day-dated feed
         "source": "table.column"}         # for the note; never parsed

    `today` is injected so a proof stands on a fixed date.

    THE HORIZON, per month state (`feed_period.month_state` — the one home, never re-derived):
      · CLOSED — the month's LAST CALENDAR DAY (`feed_period.month_days`). The only authority that
        does not come from a feed, which is why a closed month is judged against it: September 2026
        was quoted as final while $144,866.18 of its own COGS had not arrived.
      · OPEN   — the DEEPEST day any declared, readable feed behind this statement has reached. A
        month in progress is not owed days that have not happened, and judging it against the
        calendar would cry wolf every morning of every month.
      · UNKNOWN — not a month spelling, so there is no horizon and nothing is measured.

    A line is SHORT by the whole-day distance from its own depth to that horizon. Nothing is said
    about a line that is UNDATED, UNREAD or NOT_LANDED — the first two cannot be measured and the
    third is already the statement's declared-zero case.

    Returns the per-line verdicts, the horizon and its basis, the short lines worst-first, and a note
    in words. No dollar is read, computed or moved anywhere in this module: the verdict is DISPLAY,
    and a caller that ignores it gets byte-identical numbers.
    """
    from app.modules.commcalc import feed_period as _fp
    state = _fp.month_state(period, today)
    days = _fp.month_days(period)
    period_end = days[-1] if days else None

    lines, deepest = {}, None
    for key, entry in sorted((depths or {}).items()):
        st = _depth_state(entry)
        through = _day((entry or {}).get("through")) if st == DEPTH_MEASURED else None
        # A feed may hold a day past the period (a snapshot read with a loose filter); the period's
        # own end is the deepest a PERIOD's coverage can be, so it is clamped rather than believed.
        if through and period_end and through > period_end:
            through = period_end
        lines[key] = {"state": st, "through": through, "days_short": 0,
                      "source": (entry or {}).get("source") or ""}
        if through and (deepest is None or through > deepest):
            deepest = through

    if state == _fp.UNKNOWN or not period_end:
        return {"period": period, "month_state": state, "horizon": None, "basis": None,
                "lines": lines, "short": [], "measured": False,
                "note": ("%s is not a month, so there is no period to measure a feed's depth "
                         "against — nothing was measured." % (period or "This period"))}

    if state == _fp.CLOSED:
        horizon, basis = period_end, BASIS_CALENDAR
    else:
        horizon, basis = deepest, BASIS_DEEPEST_FEED

    short = []
    if horizon:
        h = date.fromisoformat(horizon)
        for key, row in lines.items():
            if row["state"] != DEPTH_MEASURED or not row["through"]:
                continue
            gap = (h - date.fromisoformat(row["through"])).days
            if gap > 0:
                row["state"] = DEPTH_SHORT
                row["days_short"] = gap
                short.append(key)
    short.sort(key=lambda k: (-lines[k]["days_short"], k))

    return {"period": period, "month_state": state, "horizon": horizon, "basis": basis,
            "lines": lines, "short": short, "measured": bool(horizon),
            "note": coverage_depth_note(period, state, horizon, basis, lines, short)}


def coverage_depth_note(period, month_state, horizon, basis, lines, short):
    """PURE: the statement-level sentence. Says what the horizon IS and where it came from, because
    "short" is meaningless without naming what it is short of."""
    from app.modules.commcalc import feed_period as _fp
    where = ("the last day of the closed month" if basis == BASIS_CALENDAR
             else "the deepest day any feed behind this statement has reached")
    if not horizon:
        return ("No feed behind this statement has landed a dated row in %s, so the completeness of "
                "its lines was not measured. That is an absent feed, not a finished month."
                % (period or "this period"))
    if not short:
        n = sum(1 for r in lines.values() if r["state"] in (DEPTH_MEASURED, DEPTH_SHORT))
        return ("Every one of the %d dated line(s) in this statement has landed through %s (%s)."
                % (n, horizon, where))
    worst = max(lines[k]["days_short"] for k in short)
    named = ", ".join("%s (through %s, %d day%s short%s)"
                      % (k, lines[k]["through"], lines[k]["days_short"],
                         "" if lines[k]["days_short"] == 1 else "s",
                         "; " + lines[k]["source"] if lines[k]["source"] else "")
                      for k in short[:4])
    tail = ", …" if len(short) > 4 else ""
    closed = month_state == _fp.CLOSED
    return ("%d of this statement's lines have not landed through %s (%s): %s%s. Their amounts are "
            "INCOMPLETE by up to %d day%s of this period, so gross profit and net income are "
            "overstated or understated by whatever those days hold%s."
            % (len(short), horizon, where, named, tail, worst, "" if worst == 1 else "s",
               " — and this month has CLOSED, so what is short is late rather than pending"
               if closed else ""))


def line_depth_note(line_key, row, horizon, basis):
    """PURE: the sentence that goes on ONE short line, through the statement's existing single `note`
    passthrough. Names the figure's own feed, its depth, the horizon and what is therefore missing —
    the `honest_zero` discipline (a declared figure must say so) applied to a PARTIAL one."""
    if not row or row.get("state") != DEPTH_SHORT:
        return ""
    where = ("the last day of this closed month" if basis == BASIS_CALENDAR
             else "the deepest day any feed behind this statement has reached")
    src = (" (%s)" % row["source"]) if row.get("source") else ""
    return ("This figure is INCOMPLETE, not measured: its feed%s has landed only through %s, while "
            "this period reaches %s — %s. %d day%s of this period carry no %s at all, so the amount "
            "will rise as the feed fills in. It is not a smaller month."
            % (src, row["through"], horizon, where, row["days_short"],
               "" if row["days_short"] == 1 else "s", line_key))
