"""AS OF WHEN WAS THIS FEED SLICE TRUE — the one home for a MONTH-TO-DATE feed's vintage.

PURE, stdlib only (`calendar`), no app imports, so any calculator can read it without dragging a
sweep's HTTP stack in behind it. That is why this module exists at all: the four functions below
lived in `dlar_sweep`, which imports `requests` and BeautifulSoup, so the DB-free GP calculator
could not reach them and the residual feed went without the mechanism for three months.

WHY THE QUESTION EXISTS (owner defect 2026-09-26, §19.28). A month-to-date carrier report filed
under a month is FROZEN at whatever day it was last pulled, forever — the sweep only ever files the
period the portal is currently serving. So a month pulled on the 9th holds nine days of a month and
is indistinguishable, on screen, from a finalised one.

THREE FEEDS, ONE CONTRACT. `raw_dlar_rep` and `raw_dlar_store` got this in §19.28. The RESIDUAL feed
is the third and got it on 2026-12-10, after the owner reported *"Mi is not showing accuratley for
october"*: that month's residual report was pulled on the 9th, so 38,519 of 45,510 rows carried a
zero payout and the figure read $34,766.13 against about $130,000 either side. Measured across the
year, the DAY OF THE MONTH the file was pulled predicts the total almost exactly — June (23rd)
$83,221, July (8th) $23,156, August (24th) $83,860, against ~$128,000 for every month pulled after
its own month closed.

***PROVISIONAL-VS-FINALISED IS DERIVED FROM THE PULL DATE, NEVER A FLAG SOMEBODY HAS TO SET.*** A
flag is a fact that rots; the pull date is already on the row and already decides it.

Keep the THREE outcomes distinct and never collapse two of them: the whole month, short by N days,
and cannot tell. `complete is None` means absent, never assumed — an empty slice is not a finalised
month, and a figure of 0.00 off no rows at all means nothing was READ, not that nothing was earned.
"""
import calendar as _calendar


def as_of_date(import_date):
    """'08/24/2026' → '2026-08-24' (an ISO date string), or None when the portal sent no date. PURE."""
    s = str(import_date or "").strip()
    try:
        m, d, y = s.split("/")
        return "%04d-%02d-%02d" % (int(y), int(m), int(d))
    except Exception:
        return None


def vintage(period, as_of):
    """AS OF WHEN WAS THIS TRUE — the fact this feed used to throw away (owner defect 2026-09-26).

    → `{"as_of", "period_last_day", "complete", "days_short"}`; `complete` is None when the as-of date
    is unknown or unparseable (absent, never assumed). PURE, stdlib only.

    WHY IT EXISTS. Both DLAR reports are MONTH-TO-DATE for the portal's current period, and the sweep
    only ever files the period it is currently serving — so once a month rolls over, that month's slice
    is frozen at whatever day the last pull of it happened to be, forever. Measured live, house org:
    `raw_dlar_store` August 2026 was written 2026-09-02 (final) while `raw_dlar_rep` August 2026 was
    written **2026-08-24** — seven days short — and the pay engine scored one rep on the stale rep
    grain (ATU / Protect / BYOD / Boost App) and the fresh store grain (Family Plan / 3MR / AAL) in the
    SAME row, with nothing anywhere saying either number had an as-of date at all. Neither table had a
    column for it; the only copy was a sentence in `dlar_sweep_config.last_detail`, overwritten hourly."""
    # accept either spelling: the portal's MM/DD/YYYY, or an ISO date already stored on a row
    raw = str(as_of or "").strip()
    iso = raw if (len(raw) == 10 and raw[4] == "-" and raw[7] == "-") else as_of_date(raw)
    out = {"as_of": iso, "period_last_day": None, "complete": None, "days_short": None}
    try:
        name, _y = str(period or "").strip().split()
        month = list(_calendar.month_name).index(name.capitalize())
        year = int(_y)
        last = _calendar.monthrange(year, month)[1]
        out["period_last_day"] = "%04d-%02d-%02d" % (year, month, last)
    except Exception:
        return out
    if not iso:
        return out
    try:
        y2, m2, d2 = (int(x) for x in iso.split("-"))
    except Exception:
        return out
    if (y2, m2) != (year, month):
        # a slice filed under a period the report's own date does not describe — never "complete"
        out["complete"] = False
        out["days_short"] = None
        return out
    last = int(out["period_last_day"][8:])
    out["complete"] = d2 >= last
    out["days_short"] = max(0, last - d2)
    return out


def vintage_of_row(period, row):
    """AS OF WHEN was THIS stored row true → the `vintage()` dict plus `basis` and `written_at`.

    Prefers the row's own `as_of_date` (the report's own date, stamped by this sweep from mig 1026 on).
    For a row written BEFORE that column existed the report's date was never recorded, and this refuses
    to invent one: it reports `basis='write_date'` and treats `created_at` as an UPPER BOUND — the
    numbers cannot be newer than the day they were written, but they may well be older. Saying
    "as of ≤ 2026-08-24, and we did not record the report's own date" is the honest answer; back-filling
    `as_of_date = created_at` would have manufactured exactly the kind of fact this whole change removes.
    PURE."""
    r = row or {}
    stamp = r.get("as_of_date")
    if stamp:
        out = vintage(period, stamp)
        out["basis"] = "as_of_date"
        out["written_at"] = str(r.get("created_at") or "")[:10] or None
        out["upper_bound"] = False
        return out
    written = str(r.get("created_at") or "")[:10] or None
    out = vintage(period, written)
    out["basis"] = "write_date" if written else "unknown"
    out["written_at"] = written
    out["upper_bound"] = bool(written)
    # A write AFTER the period's last day means the month-to-date report was pulled once the month had
    # closed, so the slice does cover the whole month — INFERRED from the write date, not recorded, which
    # is what `upper_bound` says. `vintage()` alone can only call that "not within the period".
    if written and out.get("period_last_day") and written > out["period_last_day"]:
        out["complete"] = True
        out["days_short"] = 0
    return out


def rows_vintage(period, rows):
    """AS OF WHEN WAS THIS WHOLE SLICE TRUE — `vintage_of_row` folded over a period's rows, where the
    OLDEST as-of governs, plus `rows`. PURE.

    THE ONE HOME for *"was this month-to-date feed pulled before the month ended"*, for ANY feed whose
    rows carry a date. It was extracted from `slice_vintage` (which now dereferences it) when the
    RESIDUAL feed turned out to be the third month-to-date feed with the same contract — owner report
    2026-12-10, *"Mi is not showing accuratley for october"*: that month's residual report was pulled
    on the 9th, so 38,519 of 45,510 rows carried a zero payout and the figure read $34,766.13 against
    ~$130,000 either side, with nothing anywhere saying it was provisional.

    `complete` is None for an empty slice — absent, never assumed, because no rows is not a finalised
    month. Keep the three outcomes distinct: whole month / short by N days / cannot tell."""
    rows = list(rows or [])
    if not rows:
        return {"rows": 0, "as_of": None, "complete": None, "basis": "no_rows"}
    v = vintage_of_row(period, rows[0])
    for r in rows[1:]:                            # the OLDEST as-of in the slice governs it
        w = vintage_of_row(period, r)
        if (w.get("as_of") or "9999") < (v.get("as_of") or "9999"):
            v = w
    v["rows"] = len(rows)
    return v
