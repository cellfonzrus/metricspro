"""THE MONTH REVIEW PACK — every store, several months side by side, with its P&L.

OWNER ASK 2026-12-06, verbatim: *"i need this month over momnth pdf in the management dashboard as
an on demand pdf in the same format"*, and *"also need the p&l for each store for teh last 4
months"*. Said of the New York pack built by hand on 2026-12-05
(`/mnt/project-files/luxelink-ny-mom/`): devices, activations and accessories per store, month over
month, with the four-month trend behind them. This module is that pack as a surface every tenant
has, rather than a thing one agent produced once.

THREE FILES, THREE JOBS — the split `weekly_review` already uses, for the same reasons:
  · THIS file decides WHAT the pack says. PURE: no DB, no FastAPI, no clock, no reportlab, so it
    is provable without any of them (`harness_month_review.py`).
  · `commcalc/router.py` reads the months and injects the resolutions.
  · `notify/render.py` decides what the FILE looks like — the house's one home for "turn a payload
    into a file", which the Send bar and the scheduled sends already deliver through.

NOTHING HERE DERIVES A SALE OR A PROFIT, AND THAT IS THE POINT.
  · Per-month sale figures are `sales_comparison.tally`'s OWN output — its categories, its
    classifiers, its live-line rules. The Sales Comparison screen and this pack therefore cannot
    print two different device counts for one store-month.
  · Per-month P&L figures are `statement_engine.profit_by_store`'s OWN output — the finance
    module's producer, whose `net_income` IS that scope's statement. The report that re-derived
    profit instead is the one that told a district manager the company made $340,102.98 in a month
    the books said it lost $26,543.19 (§COMMCALC-76). This pack quotes; it does not re-answer.

THE JOIN IS THE §COMMCALC-18 JOIN. The sale feed spells a store by its ADDRESS and the books by
their canonical key, and the two spellings differ in live data ("957 Pennsylvania Avenue" against
"957 Pennsylvania Ave"). Both sides are folded through the store-identity key the router injects
(`store_identity.store_key` over `coa.store_resolver`) — never by string equality, which would put
one store on two rows with its sales on one and its profit on the other.

A FIGURE NOBODY MEASURED IS None WITH A REASON, NEVER 0, and this pack distinguishes THREE
absences, because they mean different things to a manager reading a row:
  · NOT_TRADING   — the store was not open that month. Its row is blank, not zero.
  · the P&L could not be read for that month at all — stated per month, in `coverage.profit`.
  · the FIELD the count rests on was blank — the store traded and sold, but the upload did not
    carry what the count is made of. See below; this is the one that hides.

THE COUNTS THAT REST ON A FIELD CARRY THEIR OWN COVERAGE (the defect that made the hand-built pack
uncomparable). `line_class.activation_class` reads the fields the TENANT'S OWN rules declare —
`contract_type` by house default, something else where a tenant says so. Measured on live LuxeLink
New York, those fields were blank on **94.6%** of October's lines against **60.6%** of November's,
so October's activation and BYOD counts were suppressed by the upload and not by trading. Printing
those two months beside each other without saying so is not a smaller truth, it is a wrong one: it
reads as a 564% jump in activations.

So coverage is MEASURED per month against the org's own declared fields, and a month that falls
below `COMPARABLE_FLOOR` has the field-dependent metrics — and only those — withheld, with the
reason attached. Every other metric in that month is untouched, because devices, accessories,
revenue and the P&L do not read that field. A tenant whose uploads are complete loses nothing.

THE DEVICE VOCABULARY IS THE ORG'S OWN (owner rule 2026-10-30). The pack reports whether this
tenant DECLARED its device departments or not, and a tenant that declared none is told so on the
surface rather than counted against another tenant's POS labels.
"""

# The ONE home for how long a request may run (§CORE-74). Pure, stdlib-only, imports nothing
# from this application, so this module stays the DB-free, FastAPI-free, clock-free file it says it is.
from app.core import capacity as _capacity

#: A month whose figures are missing because the store was not trading in it.
NOT_TRADING = "not_trading"

#: COMPARABILITY IS A PROPERTY OF A MONTH AGAINST ITS NEIGHBOURS, NOT AN ABSOLUTE, and getting that
#: wrong once is why these are two numbers rather than one.
#:
#: Measured on live LuxeLink New York, the share of lines carrying a classification field ran
#: **0.339 / 0.311 / 0.054 / 0.394** across August to November 2026. A single absolute floor set
#: anywhere above 0.054 and below 0.311 would have been arbitrary; set at a half — the first number
#: tried here — it withheld ALL FOUR MONTHS from the tenant that asked for the pack, which is a
#: feature that refuses to work rather than a feature that tells the truth.
#:
#: What is actually wrong with that October is not that its column is thin. It is that its column is
#: SIX TIMES thinner than the months it is being printed beside, so the fall is in the upload and
#: the page reads it as trading. So a month is comparable when it carries enough of the field to
#: mean anything AT ALL (`ABSOLUTE_FLOOR`) **and** when it is in step with the window it sits in
#: (`RELATIVE_FLOOR` of the window's median). On the live window that refuses October and keeps the
#: other three, which is the answer a human reading those four months would give.
ABSOLUTE_FLOOR = 0.10
RELATIVE_FLOOR = 0.5

#: ─── THE REQUEST BUDGET ──────────────────────────────────────────────────────────────────────────
#: A READ WHOSE COST GROWS WITH THE TENANT HAS A BUDGET, and a read that cannot finish inside it is
#: not a slow report, it is a broken one. Measured against production 2026-12-07, after the owner
#: reported the pack blank for one tenant and working for another:
#:
#: | | the sales half | ONE month's P&L | the whole 4-month pack |
#: |---|---|---|---|
#: | LuxeLink (24 stores) | 4.3s | 15.8s | **67s** — answers |
#: | Cellfonz R Us (30 stores) | 12.3s | 55.1s | **267s** — never answers |
#:
#: `backend/Dockerfile` runs gunicorn with `--timeout 120`, so a request still working after two
#: minutes has its worker KILLED. Nothing was wrong with the figures (built with no time limit the
#: pack returns all 30 stores with every month's profit and loss) and nothing was wrong with the
#: gate: the report simply could not finish, and a killed worker cannot say so, so the screen fell
#: through to "no store in this scope traded". One tenant's pack answered in 67 seconds and
#: another's never answered, which is the owner's 2026-10-30 rule in its purest form — the feature
#: was finished for exactly one company.
#:
#: So the pack spends what it MAY, says plainly which months it did not reach (through the same
#: `Unreadable` absence it already uses for a statement it could not read — never a zero), and the
#: screen asks for those months one at a time, each of which is comfortably inside the budget on
#: every tenant measured. Both decisions live HERE, pure and clock-free: the caller measures the
#: time, this module decides what may be spent. A budget in the router would be a policy in an I/O
#: function, and the next report would copy the loop without it.
#: DEREFERENCED, never copied (§CORE-74): the worker timeout this is a slice of lives in
#: `core.capacity`, so raising one without the other is now impossible rather than discouraged.
#: Until 2026-12-08 this was the literal 90.0 beside a comment naming 120, and the only thing
#: holding the two together was a harness regex over the Dockerfile.
PL_BUDGET_S = _capacity.request_budget_s(share=0.75)

#: WHY A SLICE AND NOT THE WHOLE 120s: the pack still has to fold, serialise and travel after the
#: last statement lands. A budget equal to the worker timeout just moves the kill to the response.
#: Locked by a unit test, because a later edit raising this to 120 would restore the defect.

#: The reason a month that the budget did not reach carries. It says the request ran out of room —
#: NOT that anything is wrong with the books — because the remedy is to ask again for that month,
#: and a reader sent to check an upload for this would be sent to the wrong place.
BUDGET_SPENT = ("this month's profit and loss takes longer than one request may spend, so it was "
                "not worked out on this run — ask for this month on its own")


def pl_order(months, asked=""):
    """WHICH months' P&L a request may compute, NEWEST FIRST. PURE.

    Newest first because the newest month is the one somebody opened the report to see, so a budget
    spent part-way through leaves the most useful column computed rather than the oldest one.

    `asked` is a caller's CSV subset — how the screen fills the columns in, one request per month.
    Blank means every month in the window. A month outside the window is never computed: the budget
    belongs to the window being shown, and a figure nothing displays is spend with no reader.
    """
    window = [str(m).strip() for m in (months or []) if str(m).strip()]
    wanted = {x.strip() for x in str(asked or "").split(",") if x.strip()}
    picked = [m for m in window if (not wanted or m in wanted)]
    return sorted(set(picked), reverse=True)


def may_start_another(*, elapsed_s, last_cost_s, budget_s=PL_BUDGET_S):
    """Is there room for ONE MORE statement? PURE — the caller owns the clock.

    Judged on what the LAST statement actually cost, which is the only honest predictor available
    and needs no per-tenant configuration. The FIRST is always allowed (`last_cost_s is None`):
    nothing has been measured, so nothing can be predicted, and a tenant whose single month is
    slower than the whole budget must still be served that month rather than handed a pack with no
    profit and loss in it at all.
    """
    if budget_s is None:
        # OFF THE REQUEST (§COMMCALC-103.8, the background build). Nothing is waiting on an HTTP
        # response, so there is no worker to kill and every month is computed. Explicit, because
        # `float(None)` raises and a budget that raises refuses EVERYTHING — which would leave the
        # background build with no profit and loss in it at all.
        return True
    if last_cost_s is None:
        return True
    try:
        spent = float(elapsed_s or 0.0) + float(last_cost_s or 0.0)
        return spent <= float(budget_s)
    except (TypeError, ValueError):
        return False


#: The metrics whose counts come from `line_class`, i.e. from the org's declared classification
#: FIELDS. Everything else in `METRICS` is counted from a department vocabulary or read from the
#: statement, and is therefore unaffected by a blank classification column.
FIELD_DEPENDENT_METRICS = ("activation", "byod")

#: WHAT THE PACK SERVES, declared ONCE — the key, the words a human reads, and what the number
#: MEANS, so a renderer formats it without keeping an opinion per column and a screen and a PDF
#: cannot label one figure two ways. `source` says which producer answered, because a reader who
#: asks "where did this come from" should not have to read the router.
METRICS = (
    # THE PACK'S HEADLINE, and the two figures the delivered NY pack led with. They are the WHOLE
    # store-month's POS money, not the sum of the categories we could place: §COMMCALC-80 settled
    # that those are two different questions, and this is the second one. The caller measures them
    # off the same rows it tallied and passes them through `revenue_scope.unclassified_addend`
    # BEFORE this module sees them, so the policy switch is read in exactly one place and the fold
    # cannot re-decide it next to the money (the shape `daily_incentive` settled on).
    {"key": "revenue", "label": "POS revenue", "kind": "money", "source": "sales"},
    {"key": "gross_profit", "label": "POS gross profit", "kind": "money", "source": "sales"},
    {"key": "phone", "label": "Devices", "kind": "count", "source": "sales"},
    {"key": "activation", "label": "Activations", "kind": "count", "source": "sales"},
    {"key": "byod", "label": "BYOD", "kind": "count", "source": "sales"},
    {"key": "tablet", "label": "Tablets", "kind": "count", "source": "sales"},
    {"key": "accessory_units", "label": "Accessory units", "kind": "count", "source": "sales"},
    {"key": "accessory_rev", "label": "Accessory $", "kind": "money", "source": "sales"},
    {"key": "accessory_gp", "label": "Accessory GP", "kind": "money", "source": "sales"},
    {"key": "txns", "label": "Receipts", "kind": "count", "source": "sales"},
    {"key": "pl_revenue", "label": "Revenue", "kind": "money", "source": "pl"},
    {"key": "pl_gross_profit", "label": "Gross profit", "kind": "money", "source": "pl"},
    {"key": "pl_opex", "label": "Operating cost", "kind": "money", "source": "pl"},
    {"key": "pl_net_income", "label": "Net income", "kind": "money", "source": "pl"},
)

METRIC_KEYS = tuple(m["key"] for m in METRICS)
#: The metrics the CALLER measures and hands over, rather than ones read out of the tally. Named
#: here so a caller that measured nothing produces an absence for exactly these and no others.
MONEY_METRICS = ("revenue", "gross_profit")
PL_METRICS = tuple(m["key"] for m in METRICS if m["source"] == "pl")

#: `profit_by_store`'s field name for each P&L metric this pack serves. One place, so a renamed
#: statement field is a one-line change rather than a hunt.
PL_FIELD_OF = {"pl_revenue": "revenue", "pl_gross_profit": "gross_profit",
               "pl_opex": "opex", "pl_net_income": "net_income"}


class Unreadable(str):
    """A half that could not be read, carrying WHY — never an empty result standing in for it.

    Subclasses `str` so a caller that prints it gets the reason, and `isinstance` tells a caller
    that does arithmetic to stop. The same device `weekly_review.Unreadable` uses."""

    __slots__ = ()


def _num(v):
    """A number, or None. A blank, a string that is not a number and a None are all None — never 0,
    which is a measurement."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f


def _round(v):
    return None if v is None else round(v + 0.0, 2)


# ── the month window ─────────────────────────────────────────────────────────────────────────────
def months_window(period, count):
    """The `count` months ENDING at `period`, oldest first, as 'YYYY-MM'. PURE.

    The month arithmetic is `sales_comparison`'s — its parser (which is `expenses_effective`'s, the
    §19.50 home, so 'November 2026' and '2026-11' are one month to every surface) and its
    `shift_month`. A month spelled in a way nothing can parse returns NO window: a pack must not
    silently answer about today when it was asked about something else."""
    from app.modules.commcalc import sales_comparison as _sc
    try:
        count = int(count)
    except (TypeError, ValueError):
        return []
    if count < 1:
        return []
    ym = _sc.period_ym(period)
    if not ym:
        return []
    y, m = ym
    out = []
    for back in range(count - 1, -1, -1):
        by, bm = _sc.shift_month(y, m, back)
        out.append(f"{by}-{bm:02d}")
    return out


# ── coverage of the fields the counts rest on ────────────────────────────────────────────────────
def default_period(today):
    """THE month a pack ENDS at when the caller named none: the last month that CLOSED.

    Found in the first live run, 2026-12-07. Asked for "this month" on the 7th, the pack set seven
    days of December beside the whole of November and announced revenue **-83%** and net income
    -$84,814. Every figure was right and the sentence was a lie: the month had not collapsed, it
    had not finished. A month-over-month pack whose default compares a part-month with a whole one
    is a report that is wrong by default, which is the worst kind.

    `today` is a date or an ISO day — handed in, because this module does not read the clock.
    A day it cannot read returns "" rather than guessing, and the caller refuses."""
    raw = str(getattr(today, "isoformat", lambda: today)() or "")[:10]
    try:
        y, m = int(raw[0:4]), int(raw[5:7])
    except (TypeError, ValueError):
        return ""
    if not (1 <= m <= 12) or y < 1900:
        return ""
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def field_coverage(rows, fields):
    """PURE: how many of `rows` carry at least one of `fields` populated.

    `fields` is the org's OWN declared classification fields (`line_class.resolve_rules()['fields']`
    — `('contract_type',)` by house default). Asking a hard-coded column would be exactly the
    one-tenant-vocabulary defect the 2026-10-30 rule forbids."""
    fields = tuple(f for f in (fields or ()) if f)
    rows = list(rows or [])
    populated = 0
    for r in rows:
        for f in fields:
            if str((r or {}).get(f) or "").strip():
                populated += 1
                break
    return {"fields": fields, "rows": len(rows), "populated": populated}


def _coverage_ratio(raw):
    """One month's populated share, or None when nobody measured it."""
    raw = raw or {}
    rows, populated = raw.get("rows"), raw.get("populated")
    if isinstance(rows, int) and rows > 0 and isinstance(populated, int):
        return populated / rows
    return None


def _median(values):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def _coverage_cells(months, raw_by_month):
    """Every month's coverage, each with its verdict against the WINDOW it sits in.

    A month nobody measured is UNKNOWN and therefore not comparable: an unmeasured coverage that
    read as comparable would be the fake-zero class wearing a hat."""
    raw_by_month = raw_by_month or {}
    ratios = {m: _coverage_ratio(raw_by_month.get(m)) for m in months}
    median = _median(ratios.values())
    out = {}
    for m in months:
        raw = raw_by_month.get(m) or {}
        ratio = ratios[m]
        if ratio is None:
            comparable, why = False, "the classification fields were not measured for this month"
        elif ratio < ABSOLUTE_FLOOR:
            comparable, why = False, (
                f"the fields these counts are made of are blank on "
                f"{(1 - ratio) * 100:.1f}% of this month's lines, so what they would show is the "
                f"upload rather than the trading")
        elif median and ratio < RELATIVE_FLOOR * median:
            comparable, why = False, (
                f"this month's classification fields are {median / ratio:.1f}x thinner than the "
                f"other months in the window, so a change here would be the upload, not trading")
        else:
            comparable, why = True, None
        out[m] = {"fields": tuple(raw.get("fields") or ()), "rows": raw.get("rows"),
                  "populated": raw.get("populated"), "ratio": ratio,
                  "window_median": median, "comparable": comparable, "why": why}
    return out


def _classification_note(classification):
    """The sentence a surface prints about the months it may not compare. None when every month is
    comparable — a pack should not warn about a thing that did not happen."""
    bad = sorted(m for m, c in (classification or {}).items() if not c["comparable"])
    if not bad:
        return None
    names = ", ".join(bad)
    labels = " and ".join(m["label"] for m in METRICS if m["key"] in FIELD_DEPENDENT_METRICS)
    fields = sorted({f for c in classification.values() for f in (c["fields"] or ())})
    field_text = ", ".join(fields) if fields else "the classification fields"
    return (f"{labels} are not shown for {names}: the upload left {field_text} blank on most of "
            f"those months' lines, so the counts would read as a change in trading when they are a "
            f"change in the file. Every other figure for those months is measured and comparable.")


def _vocabulary_cell(device_vocabulary):
    """What this tenant declared its device departments to be, and whether it declared them at all.

    `device_vocabulary` is `(departments, basis)` straight from
    `device_vocabulary.declared_device_departments_with_basis`. NOT_DECLARED means nothing was
    identified, and the pack SAYS so — it never falls back to another tenant's POS labels."""
    departments, basis = (device_vocabulary or ((), "not_declared"))
    declared = str(basis or "").strip().lower() == "declared" and bool(departments)
    note = None
    if not declared:
        note = ("This tenant has not declared which POS departments are a device, so device counts "
                "cannot be identified from its own vocabulary. Declare them under Accessory "
                "settings; until then the device figures on this pack are not this tenant's.")
    return {"declared": declared, "departments": tuple(departments or ()), "note": note}


# ── the fold ─────────────────────────────────────────────────────────────────────────────────────
def _cell_from_tally(entry):
    """One store-month's SALE figures out of `sales_comparison.tally`'s own entry."""
    cats = (entry or {}).get("cats") or {}

    def cat(key, field="units"):
        m = cats.get(key)
        return None if m is None else _num(m.get(field))

    return {
        "phone": int(cat("phone") or 0) if cats.get("phone") else 0,
        "activation": int(cat("activation") or 0) if cats.get("activation") else 0,
        "byod": int(cat("byod") or 0) if cats.get("byod") else 0,
        "tablet": int(cat("tablet") or 0) if cats.get("tablet") else 0,
        "accessory_units": int(cat("accessory") or 0) if cats.get("accessory") else 0,
        "accessory_rev": _round(cat("accessory", "revenue") or 0.0) if cats.get("accessory") else 0.0,
        "accessory_gp": _round(cat("accessory", "gp") or 0.0) if cats.get("accessory") else 0.0,
        "txns": int((entry or {}).get("txns") or 0),
        "other_units": int((entry or {}).get("other_units") or 0),
    }


def _blank_cell():
    return {k: None for k in METRIC_KEYS}


def _profit_index(profit_month, store_key_of):
    """One month's P&L rows, folded onto the store-identity key. `Unreadable` → (None, reason)."""
    if isinstance(profit_month, Unreadable):
        return None, str(profit_month)
    rows = (profit_month or {}).get("stores")
    if rows is None:
        return None, "no statement was produced for this month"
    out = {}
    for r in rows or []:
        key = store_key_of(r.get("store"))
        if not key:
            continue
        out[key] = r
    return out, None


def _company_pl(profit_month):
    """A month's COMPANY P&L figures as the statement itself published them, plus its own
    reconciliation — or (None, …) when there is no consolidated scope to quote.

    THE CLASS (owner ruling 2026-12-09, *"the source has to be the same for all"*): **a total is
    QUOTED from the authority that produced it, never re-derived by summing the parts it was
    decomposed into.** Measured on production 2026-12-08: this pack's company net income read
    195,378.59 for Cellfonz November where `statement()` says 195,378.11, because the total row was
    `sum(per-store figure)` and each part had already been rounded to the cent.

    Forty-eight cents is the small half. The large half is that `profit_by_store` publishes a
    `reconciliation` block precisely BECAUSE the store rows need not sum to consolidated: the books
    hold P&L lines placed at NO store, and journal entries kept above store grain. Summing the rows
    silently DROPS those, so a report can show a company earning more than its own P&L says.
    """
    if isinstance(profit_month, Unreadable) or not profit_month:
        return None, None, []
    cons = (profit_month or {}).get("consolidated")
    if not isinstance(cons, dict) or not cons:
        return None, None, []          # an older payload: the caller falls back to the sum, and says so
    rec = (profit_month or {}).get("reconciliation") or {}
    cells = {k: _round(_num(cons.get(field))) for k, field in PL_FIELD_OF.items()}
    reconciles = rec.get("reconciles")
    return cells, (None if reconciles is None else bool(reconciles)), [str(w) for w in (rec.get("why") or [])]


def _company_total_note(profit_cov, months):
    """One sentence for the months whose store rows do NOT add up to the company figure, or nothing.

    The pack does not hide the difference and does not quietly repair it either: the company row is
    the books' own total, the store rows are the books' own rows, and where the producer says the
    gap is unexplained a reader is told which month to look at."""
    bad = [m for m in (months or []) if (profit_cov.get(m) or {}).get("company_total_reconciles") is False]
    if not bad:
        return ""
    names = ", ".join(month_label(m) for m in bad)
    many = len(bad) > 1
    return (f"In {names} the store rows do not add up to the company row, and the books do not "
            f"explain the whole difference. The company figure is the one the profit and loss "
            f"statement itself publishes, so read it as the month's answer and treat "
            f"{'those store breakdowns' if many else 'that store breakdown'} as incomplete.")


def fold(months, tally_by_month, profit_by_month, *, store_key_of,
         field_coverage=None, device_vocabulary=None, company_label="",
         money_by_month=None, partial_months=None, label_of=None, market_of=None):
    """THE PACK. PURE apart from the injected `store_key_of(raw)` store-identity fold.

    `tally_by_month`  — {month: `sales_comparison.tally` output}, keyed by the SALE FEED's spelling.
    `profit_by_month` — {month: `statement_engine.profit_by_store` output, or `Unreadable`}, keyed
                        by the BOOKS' canonical spelling.
    `field_coverage`  — {month: `field_coverage()` output} for the org's declared classification
                        fields. A month missing from it is UNKNOWN, never assumed full.
    `money_by_month`  — {month: {feed store: {"revenue": x, "gross_profit": y}}}, the store-month's
                        WHOLE POS money, already passed through `revenue_scope.unclassified_addend`
                        by the caller. OMITTED means nobody measured it, and the pack then reports
                        an ABSENCE for those two metrics — never $0, which would publish "this
                        store took nothing" for every store in the estate.
    `partial_months`  — months in the window that are still being traded. The caller knows the day;
                        this module does not read the clock. Named in the pack and in the PDF, so a
                        part-month beside a whole one is never read as a fall.
    """
    months = [str(m) for m in (months or [])]
    tally_by_month = tally_by_month or {}
    profit_by_month = profit_by_month or {}
    money_by_month = money_by_month if money_by_month is not None else None
    fold_key = store_key_of or (lambda v: str(v or "").strip())

    classification = _coverage_cells(months, field_coverage)
    vocabulary = _vocabulary_cell(device_vocabulary)

    profit_idx, profit_cov, company_pl = {}, {}, {}
    for m in months:
        idx, reason = _profit_index(profit_by_month.get(m), fold_key)
        profit_idx[m] = idx
        cells, reconciles, why = _company_pl(profit_by_month.get(m))
        company_pl[m] = cells
        profit_cov[m] = {"measured": idx is not None, "reason": reason,
                         "stores": len(idx or {}),
                         # the company row: QUOTED from the statement, or (older payload) a sum
                         "company_total_is_a_sum": cells is None,
                         "company_total_reconciles": reconciles,
                         "company_total_why": why}

    # ── the caller's money, folded onto the SAME key, so two spellings of one store add up once ──
    money_idx = None
    if money_by_month is not None:
        money_idx = {}
        for m in months:
            per_key = {}
            for raw, vals in (money_by_month.get(m) or {}).items():
                k = fold_key(raw)
                bucket = per_key.setdefault(k, {})
                for mk in MONEY_METRICS:
                    v = _num((vals or {}).get(mk))
                    if v is not None:
                        bucket[mk] = _round((bucket.get(mk) or 0.0) + v)
            money_idx[m] = per_key

    # ── every store either side knows about, on ONE key ──
    keys, meta = [], {}
    for m in months:
        for raw in sorted((tally_by_month.get(m) or {}).keys()):
            k = fold_key(raw)
            if k and k not in meta:
                keys.append(k)
                meta[k] = {"label": str(raw or "").strip(), "store_code": None, "market": None}
        for k, r in sorted((profit_idx.get(m) or {}).items()):
            if k not in meta:
                keys.append(k)
                meta[k] = {"label": str(r.get("store_label") or r.get("store") or k).strip(),
                           "store_code": None, "market": None}
    # the DECLARED code and market come from the books' own row — never a second resolution here
    for m in months:
        for k, r in (profit_idx.get(m) or {}).items():
            if k in meta:
                meta[k]["store_code"] = meta[k]["store_code"] or (
                    str(r.get("store_code") or "").strip() or None)
                meta[k]["market"] = meta[k]["market"] or (
                    str(r.get("market") or "").strip() or None)

    stores = []
    for k in keys:
        by_month = {}
        for m in months:
            entry = None
            for raw, e in (tally_by_month.get(m) or {}).items():
                if fold_key(raw) == k:
                    entry = e
                    break
            traded = entry is not None
            cell = _cell_from_tally(entry) if traded else _blank_cell()
            cell["absent"] = None if traded else NOT_TRADING

            # THE CALLER'S MONEY. Absent when nobody measured it, and absent for a month the store
            # was not trading — a store that was not open is not a store that took nothing.
            for mk in MONEY_METRICS:
                cell[mk] = (None if (money_idx is None or not traded)
                            else _num((money_idx.get(m) or {}).get(k, {}).get(mk)))

            # the P&L half, from the statement — None with a reason, never 0
            prow = (profit_idx.get(m) or {}).get(k) if profit_idx.get(m) is not None else None
            for key_, field in PL_FIELD_OF.items():
                cell[key_] = _round(_num((prow or {}).get(field))) if prow else None
            cell["pl"] = ({f: _round(_num((prow or {}).get(f)))
                           for f in ("revenue", "cogs", "opex", "gross_profit", "net_income")}
                          if prow else None)
            cell["pl_reason"] = None if prow else (
                profit_cov[m]["reason"] or "this store carries no row in the month's statement")

            # THE FIELD-DEPENDENT COUNTS, withheld for a month whose fields were mostly blank
            suppressed = None
            if traded and not classification[m]["comparable"]:
                suppressed = FIELD_DEPENDENT_METRICS
                for key_ in FIELD_DEPENDENT_METRICS:
                    cell[key_] = None
            cell["suppressed"] = suppressed
            by_month[m] = cell
        stores.append({"store_key": k, "label": meta[k]["label"],
                       "store_code": meta[k]["store_code"], "market": meta[k]["market"],
                       "months": by_month,
                       "change": _change(by_month, months)})

    stores.sort(key=lambda r: (str(r.get("market") or "~"), str(r.get("label") or "")))

    totals_months = {m: _total_cell(stores, m, company_pl.get(m)) for m in months}
    books_only = _books_only(stores, months)
    _partial = [m for m in months if m in set(partial_months or ())]
    return {
        "company": company_label or "",
        "months": months,
        "latest": months[-1] if months else None,
        "previous": months[-2] if len(months) > 1 else None,
        "metrics": [dict(m) for m in METRICS],
        "stores": stores,
        "markets": sorted({r["market"] for r in stores if r.get("market")}),
        "totals": {"months": totals_months, "change": _change(totals_months, months)},
        "coverage": {"classification": classification,
                     "classification_note": _classification_note(classification),
                     "device_vocabulary": vocabulary,
                     "profit": profit_cov,
                     "books_only_stores": books_only,
                     "books_only_note": _books_only_note(books_only),
                     "partial_months": _partial,
                     "partial_note": _partial_note(_partial),
                     "company_total_note": _company_total_note(profit_cov, months)},
    }


def _partial_note(partial):
    """One sentence naming the month that has not finished, or nothing."""
    if not partial:
        return ""
    names = ", ".join(month_label(m) for m in partial)
    many = len(partial) > 1
    return (f"{names} {'are' if many else 'is'} still being traded, so "
            f"{'those months are' if many else 'that month is'} a PART month beside whole ones. "
            f"Read the change as "
            f"\"{'these months' if many else 'this month'} so far\", never as a fall.")


def _books_only(stores, months):
    """Store rows the BOOKS name and the sale feed never does, in any month of the window.

    MEASURED LIVE on LuxeLink NY 2026-12-07: `commcalc.store_mapping` carries two rows for one
    store ("957 Pennsylvania Ave" code 957, and "957 Pennsylvania Avenue" code LUX-NY-PENN), so the
    store resolver — correctly — answers each spelling as itself, and November's statement money
    SPLIT: $7,590.57 beside the sales and a further -$753.18 stranded on a row with no sales at all.
    902 Ave U splits the same way.

    The pack does NOT merge them. Two rows the tenant declared are two stores as far as this report
    is concerned, and guessing otherwise would be the report deciding a mapping question that only
    the owner can settle — and silently restating a store's profit while doing it. What it does
    instead is NAME them, because a pair of rows where one has no sales is exactly what a reader
    misreads as a store that stopped selling."""
    out = []
    for r in stores or []:
        cells = [(r.get("months") or {}).get(m) or {} for m in months or []]
        traded = any(c.get("absent") is None for c in cells)
        has_books = any(c.get("pl") is not None for c in cells)
        if has_books and not traded:
            out.append(r.get("store_key") or r.get("label") or "")
    return sorted(x for x in out if x)


def _books_only_note(books_only):
    """One sentence a reader can act on, or nothing. A warning about a thing that did not happen
    teaches a reader to skip the whole list."""
    if not books_only:
        return ""
    names = ", ".join(books_only)
    many = len(books_only) > 1
    return (f"{names} {'carry' if many else 'carries'} profit and loss figures but no sales in any "
            f"month shown. That is usually a DUPLICATE store mapping row — the same store spelled "
            f"two ways, with the books on one row and the sales on the other — so "
            f"{'these rows' if many else 'this row'} and the store "
            f"{'they belong' if many else 'it belongs'} to should be read together until the "
            f"mapping is merged. The figures are reported as they are stored and nothing has been "
            f"merged here.")


def _change(by_month, months):
    """Latest against the month before it, per metric. A side that was not measured makes the whole
    change None — a fall from a figure nobody measured is not a fall."""
    if len(months) < 2:
        return {k: {"current": None, "previous": None, "delta": None, "pct": None}
                for k in METRIC_KEYS}
    cur, prev = by_month.get(months[-1]) or {}, by_month.get(months[-2]) or {}
    out = {}
    for k in METRIC_KEYS:
        c, p = _num(cur.get(k)), _num(prev.get(k))
        delta = _round(c - p) if (c is not None and p is not None) else None
        pct = (round((c - p) / abs(p) * 100.0, 1)
               if (c is not None and p not in (None, 0)) else None)
        out[k] = {"current": _round(c), "previous": _round(p), "delta": delta, "pct": pct}
    return out


def _total_cell(stores, month, company_pl=None):
    """A month's totals: the sum of the figures that WERE measured. A None contributes nothing and
    does not make the total zero — but a metric NO store measured stays None, because adding
    nothing is not the same as measuring nothing.

    `company_pl` is the month's COMPANY figures as the statement published them (`_company_pl`).
    Where it is given, the P&L metrics are QUOTED from it instead of summed — see `_company_pl` for
    why that is a correctness fix and not a rounding tidy-up. The SALE-feed metrics are still sums:
    there is no company-level producer for them, so a sum of the store tallies IS the company
    tally."""
    out = {}
    for k in METRIC_KEYS:
        if company_pl is not None and k in PL_FIELD_OF:
            out[k] = company_pl.get(k)
            continue
        vals = [_num((r["months"].get(month) or {}).get(k)) for r in stores]
        vals = [v for v in vals if v is not None]
        out[k] = _round(sum(vals)) if vals else None
    return out


# ── THE PACK AS A DOCUMENT ───────────────────────────────────────────────────────────────────────
# PURE, and it knows nothing about reportlab: it declares SECTIONS out of `notify/render`'s generic
# vocabulary, and that file decides what a section looks like. Same split as the weekly deck.
#
# THE WORDS ARE DERIVED, NEVER TYPED. Every sentence below is built from the pack's own figures and
# its own coverage, so the paragraph a manager reads and the table under it cannot describe one
# month two ways — and a caveat appears only when the thing it warns about actually happened.

MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August",
               "September", "October", "November", "December")


def month_label(ym, short=False):
    """'2026-11' → 'November 2026' (or 'Nov'). PURE; never raises on a junk month."""
    try:
        y, m = str(ym).split("-")[:2]
        name = MONTH_NAMES[int(m) - 1]
        return name[:3] if short else f"{name} {y}"
    except (ValueError, IndexError):
        return str(ym)


def _money(v, dp=0):
    if v is None:
        return "—"
    return ("-" if v < 0 else "") + "$" + format(abs(round(v, dp)), f",.{dp}f")


def _count(v):
    return "—" if v is None else format(int(round(v)), ",d")


def _pct_words(change):
    pct = (change or {}).get("pct")
    if pct is None:
        return "—"
    return f"{pct:+.0f}%"


def _tile(label, value, sub):
    return {"label": label, "value": value, "sub": sub}


def pdf_payload(pack, *, scope_label="", generated=""):
    """The pack as `notify/render`'s section vocabulary. PURE.

    `scope_label` names what the pack covers (a market, a company, "all stores") — the pack itself
    does not decide its own scope; the caller that applied the filters does, and says so here so
    the document can never claim a wider scope than the figures in it."""
    months = pack.get("months") or []
    latest, previous = pack.get("latest"), pack.get("previous")
    totals = (pack.get("totals") or {}).get("months") or {}
    tchange = (pack.get("totals") or {}).get("change") or {}
    cov = pack.get("coverage") or {}
    classification = cov.get("classification") or {}
    stores = pack.get("stores") or []
    company = pack.get("company") or ""
    scope = scope_label or "All stores"

    cur = totals.get(latest) or {}
    prev = totals.get(previous) or {}

    def ch(key):
        return tchange.get(key) or {}

    def sub(key, fmt):
        c = ch(key)
        if c.get("previous") is None:
            return f"no comparable {month_label(previous)}" if previous else ""
        return f"{_pct_words(c)} vs {month_label(previous, short=True)} · {fmt(c['previous'])}"

    sections = [
        {"type": "cover",
         "title": f"{company} — {scope}".strip(" —"),
         "subtitle": (f"Month-over-month store performance · **{month_label(latest)} vs "
                      f"{month_label(previous)}** · {len(months)}-month trend · sales, "
                      f"accessories and profit and loss")},
        {"type": "tiles", "items": [
            _tile("REVENUE (P&L)", _money(cur.get("pl_revenue")), sub("pl_revenue", _money)),
            _tile("GROSS PROFIT", _money(cur.get("pl_gross_profit")),
                  sub("pl_gross_profit", _money)),
            _tile("NET INCOME", _money(cur.get("pl_net_income")), sub("pl_net_income", _money)),
            _tile("DEVICES SOLD", _count(cur.get("phone")), sub("phone", _count)),
            _tile("ACCESSORY $", _money(cur.get("accessory_rev")), sub("accessory_rev", _money)),
            _tile("STORES TRADING", _count(sum(
                1 for r in stores if (r["months"].get(latest) or {}).get("absent") is None)),
                f"of {len(stores)} in the window"),
        ]},
        {"type": "prose", "heading": "The month in one paragraph",
         "body": _headline_paragraph(pack)},
        {"type": "bars", "heading": "Revenue, gross profit and net income by month",
         "categories": [month_label(m, short=True) for m in months],
         "series": [{"label": "Revenue", "values": [(totals.get(m) or {}).get("pl_revenue")
                                                    for m in months]},
                    {"label": "Gross profit",
                     "values": [(totals.get(m) or {}).get("pl_gross_profit") for m in months]},
                    {"label": "Net income",
                     "values": [(totals.get(m) or {}).get("pl_net_income") for m in months]}],
         "height": 180},
        {"type": "break"},
        {"type": "heading", "text": "Store by store — the numbers",
         "note": (f"{month_label(latest)} against {month_label(previous)}. POS revenue and POS "
                  f"gross profit are EVERY line the store rang in the month, classified or not — "
                  f"not the sum of the categories beside them, which is a different question."),},
    ] + _sales_table(pack) + [
        {"type": "break"},
        {"type": "heading", "text": "Store by store — profit and loss",
         "note": (f"Every month in the window, from the platform's own statement. "
                  f"Revenue, cost of goods, operating cost and net income are the figures the P&L "
                  f"carries for that store scope — not a second derivation.")},
        _pl_table(pack),
        {"type": "break"},
        {"type": "heading", "text": f"{len(months)}-month trend by store",
         "note": "A dash means the figure was not measured for that month."},
    ] + _trend_tables(pack) + [
        {"type": "break"},
        {"type": "heading", "text": "Method and caveats"},
        {"type": "prose", "heading": "Where every figure comes from", "body": _method_paragraph()},
        {"type": "bullets", "heading": "Read these before quoting a number",
         "items": _caveats(pack)},
    ]

    return {
        "kind": "pack",
        "title": f"{company} {scope} — month over month".strip(),
        "filename": _filename(company, scope, latest),
        "generated": generated or "",
        "footer": (f"{company} · {scope} · month over month · "
                   f"{month_label(latest)} vs {month_label(previous)}").strip(" ·"),
        "sections": [s for s in sections if s],
    }


def _filename(company, scope, latest):
    bits = [b for b in (company, scope, str(latest or "")) if b]
    raw = "_".join(bits)
    # A SLUG, NOT AN IDENTITY: every character that is not alphanumeric is SUBSTITUTED, never
    # dropped, so nothing is ever matched on the result — it names a file. Written in exactly the
    # substituting shape `harness_payroll_hours_basis_lock.py` §E4/§E5b recognises, because a fold
    # that DROPS characters would skip `account.store_identity.fold_accents`, the one home for
    # folding a name that something is then joined on, and that lock exists to catch it.
    out = "".join(c if c.isalnum() else "_" for c in raw)
    while "__" in out:
        out = out.replace("__", "_")
    return (out.strip("_") or "month_review") + "_month_over_month"


def _headline_paragraph(pack):
    """The paragraph that says what the month did — derived from the pack's own change figures, so
    it can never describe a direction the table under it does not show."""
    months = pack.get("months") or []
    latest, previous = pack.get("latest"), pack.get("previous")
    tch = (pack.get("totals") or {}).get("change") or {}
    stores = pack.get("stores") or []

    def word(key):
        c = tch.get(key) or {}
        if c.get("current") is None or c.get("previous") is None:
            return None
        return c

    rev, gp, ni = word("pl_revenue"), word("pl_gross_profit"), word("pl_net_income")
    dev, acc = word("phone"), word("accessory_rev")

    bits = []
    if rev:
        bits.append(f"Revenue moved **{_pct_words(rev)}** to **{_money(rev['current'])}**")
    if gp:
        bits.append(f"gross profit **{_pct_words(gp)}** to **{_money(gp['current'])}**")
    if ni:
        bits.append(f"net income is **{_money(ni['current'])}** against "
                    f"{_money(ni['previous'])}")
    opening = (", ".join(bits) + "." if bits else
               f"No month-over-month comparison was possible between {month_label(previous)} "
               f"and {month_label(latest)}.")

    second = ""
    if dev:
        second = (f" Devices went {_count(dev['previous'])} to {_count(dev['current'])} "
                  f"({_pct_words(dev)})")
        if acc:
            second += (f" and accessory dollars {_money(acc['previous'])} to "
                       f"{_money(acc['current'])} ({_pct_words(acc)})")
        second += "."

    opened = [r["label"] for r in stores
              if (r["months"].get(latest) or {}).get("absent") is None
              and previous and (r["months"].get(previous) or {}).get("absent") == NOT_TRADING]
    closed = [r["label"] for r in stores
              if previous and (r["months"].get(previous) or {}).get("absent") is None
              and (r["months"].get(latest) or {}).get("absent") == NOT_TRADING]
    third = ""
    if opened:
        third += (f" {len(opened)} store{'s' if len(opened) > 1 else ''} began trading in "
                  f"{month_label(latest)} ({', '.join(opened)}), so part of any rise is new "
                  f"doors rather than the same doors doing more.")
    if closed:
        third += (f" {len(closed)} store{'s' if len(closed) > 1 else ''} stopped trading "
                  f"({', '.join(closed)}).")

    fourth = ""
    best = _biggest_mover(pack, "pl_net_income")
    if best:
        fourth = (f" The largest single move in net income is {best['label']}, "
                  f"{_money(best['previous'])} to {_money(best['current'])}.")

    return (f"Across {len(months)} months to {month_label(latest)}. " + opening + second
            + third + fourth)


def _biggest_mover(pack, key):
    """The store whose figure moved furthest. A delta of exactly zero is not a move, and naming it
    as "the largest" because it is the only one measurable reads as a finding when it is silence."""
    best = None
    for r in pack.get("stores") or []:
        c = (r.get("change") or {}).get(key) or {}
        if not c.get("delta"):
            continue
        if best is None or abs(c["delta"]) > abs(best["delta"]):
            best = {"label": r["label"], "delta": c["delta"], "current": c["current"],
                    "previous": c["previous"]}
    return best


def _store_rows(pack, fields):
    """One row per store plus a total row, in the pack's own order. Returns (rows, emphasis)."""
    latest, previous = pack.get("latest"), pack.get("previous")
    totals = (pack.get("totals") or {}).get("months") or {}
    rows = []
    for r in pack.get("stores") or []:
        row = {"store": r["label"] + (f"  ({r['market']})" if r.get("market") else "")}
        for name, (key, month) in fields.items():
            m = latest if month == "latest" else previous
            row[name] = (r["months"].get(m) or {}).get(key)
        rows.append(row)
    total = {"store": "Total"}
    for name, (key, month) in fields.items():
        m = latest if month == "latest" else previous
        total[name] = (totals.get(m) or {}).get(key)
    rows.append(total)
    return rows, [len(rows) - 1]


def _sales_table(pack):
    """THE SALE HALF, in TWO tables rather than one of fifteen columns.

    The first live render put every sale metric side by side and the headings overprinted each
    other — a metric and a month is a long heading, and fifteen of them do not fit a landscape
    page however the widths are shared. Splitting on the owner's own two words for this pack,
    *"numbers and accessories"*, is both narrower and the way a reader reads it. Returns a LIST of
    sections, so the caller splices rather than nests."""
    fields = {"rev_c": ("revenue", "latest"), "rev_p": ("revenue", "previous"),
              "gp_c": ("gross_profit", "latest"), "gp_p": ("gross_profit", "previous"),
              "dev_c": ("phone", "latest"), "dev_p": ("phone", "previous"),
              "tab_c": ("tablet", "latest"), "tab_p": ("tablet", "previous"),
              "txn_c": ("txns", "latest"), "txn_p": ("txns", "previous"),
              "act_c": ("activation", "latest"), "byod_c": ("byod", "latest"),
              "acu_c": ("accessory_units", "latest"), "acu_p": ("accessory_units", "previous"),
              "acr_c": ("accessory_rev", "latest"), "acr_p": ("accessory_rev", "previous"),
              "acg_c": ("accessory_gp", "latest"), "acg_p": ("accessory_gp", "previous")}
    rows, emphasis = _store_rows(pack, fields)
    cur, prev = month_label(pack.get("latest"), True), month_label(pack.get("previous"), True)
    note = (pack.get("coverage") or {}).get("classification_note")

    def pair(head, a, b, kind, w=1.0):
        return [{"header": f"{head} {cur}", "field": a, "kind": kind, "width": w},
                {"header": f"{head} {prev}", "field": b, "kind": kind, "width": w}]

    numbers = [{"header": "Store", "field": "store", "kind": "text", "width": 2.4}]
    numbers += pair("POS revenue", "rev_c", "rev_p", "money", 1.15)
    numbers += pair("POS gross profit", "gp_c", "gp_p", "money", 1.15)
    numbers += pair("Devices", "dev_c", "dev_p", "count")
    numbers += pair("Tablets", "tab_c", "tab_p", "count", 0.85)
    numbers += pair("Receipts", "txn_c", "txn_p", "count", 0.95)
    numbers += [{"header": f"Activations {cur}", "field": "act_c", "kind": "count", "width": 1.15},
                {"header": f"BYOD {cur}", "field": "byod_c", "kind": "count", "width": 0.85}]

    accessories = [{"header": "Store", "field": "store", "kind": "text", "width": 2.4}]
    accessories += pair("Accessory units", "acu_c", "acu_p", "count", 1.1)
    accessories += pair("Accessory $", "acr_c", "acr_p", "money", 1.1)
    accessories += pair("Accessory GP", "acg_c", "acg_p", "money", 1.1)

    return [
        {"type": "table", "columns": numbers, "rows": rows, "emphasis": emphasis, "note": note},
        {"type": "break"},
        {"type": "heading", "text": "Store by store — accessories",
         "note": ("Every accessory LINE on a receipt, with the money and the margin the POS "
                  "recorded against it — the Sales Comparison's own accessory test, over this "
                  "company's own declared accessory departments.")},
        {"type": "table", "columns": accessories, "rows": rows, "emphasis": emphasis},
    ]


def _pl_table(pack):
    months = pack.get("months") or []
    rows, emphasis = [], []
    totals = (pack.get("totals") or {}).get("months") or {}
    for r in pack.get("stores") or []:
        row = {"store": r["label"] + (f"  ({r['market']})" if r.get("market") else "")}
        for m in months:
            cell = r["months"].get(m) or {}
            row[f"rev_{m}"] = cell.get("pl_revenue")
            row[f"ni_{m}"] = cell.get("pl_net_income")
        rows.append(row)
    total = {"store": "Total"}
    for m in months:
        total[f"rev_{m}"] = (totals.get(m) or {}).get("pl_revenue")
        total[f"ni_{m}"] = (totals.get(m) or {}).get("pl_net_income")
    rows.append(total)
    emphasis = [len(rows) - 1]
    cols = [{"header": "Store", "field": "store", "kind": "text", "width": 2.2}]
    for m in months:
        cols += [{"header": f"Revenue {month_label(m, True)}", "field": f"rev_{m}",
                  "kind": "money", "width": 1.0},
                 {"header": f"Net income {month_label(m, True)}", "field": f"ni_{m}",
                  "kind": "money", "width": 1.0}]
    return {"type": "table", "columns": cols, "rows": rows, "emphasis": emphasis,
            "note": ("Net income is the store scope's own figure from the platform's profit and "
                     "loss statement. A dash is a month whose statement could not be read, or a "
                     "store that carries no row in it — never a zero.")}


#: The metrics the trend pages show, in the order a reader wants them. Declared here so the pages
#: and their headings cannot disagree with `METRICS`.
TREND_KEYS = ("phone", "accessory_rev", "accessory_gp", "pl_revenue", "pl_net_income")


def _trend_tables(pack):
    """The window, one block per metric, as ONE table — so a store's rows line up down the page.

    The month columns carry several KINDS down the page (devices are a count, accessory dollars are
    money), so each block's cells are formatted here, where the block's metric is known, and the
    column kind is plain text. Formatting them in the renderer would need the renderer to know what
    a metric is, which is the line this split exists to keep."""
    months = pack.get("months") or []
    stores = pack.get("stores") or []
    totals = (pack.get("totals") or {}).get("months") or {}
    label_of = {m["key"]: m["label"] for m in METRICS}
    kind_of = {m["key"]: m["kind"] for m in METRICS}

    rows, emphasis = [], []
    for key in TREND_KEYS:
        fmt = _money if kind_of.get(key) == "money" else _count
        rows.append({"store": label_of.get(key, key), **{m: None for m in months}})
        emphasis.append(len(rows) - 1)
        for r in stores:
            cells = {m: (r["months"].get(m) or {}).get(key) for m in months}
            rows.append({"store": "   " + r["label"],
                         **{m: (None if v is None else fmt(v)) for m, v in cells.items()}})
        trow = {m: (totals.get(m) or {}).get(key) for m in months}
        rows.append({"store": "   Total",
                     **{m: (None if v is None else fmt(v)) for m, v in trow.items()}})
        emphasis.append(len(rows) - 1)

    cols = [{"header": "Store", "field": "store", "kind": "text", "width": 2.4}]
    for m in months:
        cols.append({"header": month_label(m, True), "field": m, "kind": "text", "width": 1.0})
    return [{"type": "table", "columns": cols, "rows": rows, "emphasis": emphasis, "pad": 2.2}]


def _method_paragraph():
    return ("Every figure is read from this platform's own producers, live, when the pack is "
            "generated. The per-store sale figures are the **Sales Comparison** report's own "
            "categories and classifiers, so this pack and that screen cannot show two different "
            "device counts for one store-month. The per-store profit and loss is the **finance "
            "module's statement** for that store scope — the same figure the P&L screen shows — "
            "never a second derivation of profit. Sales are spelled by store address and the books "
            "by their own canonical key, so the two are joined on the store identity rather than "
            "by matching text.")


def _caveats(pack):
    """Only the caveats that apply. A warning about a thing that did not happen teaches a reader to
    skip the whole list."""
    out = []
    cov = pack.get("coverage") or {}
    note = cov.get("classification_note")
    if note:
        out.append("**Some months' activation counts are withheld.** " + note)
    vocab = cov.get("device_vocabulary") or {}
    if vocab.get("note"):
        out.append("**No device vocabulary is declared.** " + vocab["note"])
    unreadable = sorted(m for m, c in (cov.get("profit") or {}).items() if not c.get("measured"))
    if unreadable:
        reasons = {(cov.get("profit") or {}).get(m, {}).get("reason") for m in unreadable}
        reasons = ", ".join(sorted(r for r in reasons if r)) or "the statement could not be read"
        out.append(f"**No profit and loss for {', '.join(month_label(m) for m in unreadable)}.** "
                   f"Those months show a dash rather than a zero ({reasons}).")
    opened = [r["label"] for r in pack.get("stores") or []
              if any((r["months"].get(m) or {}).get("absent") == NOT_TRADING
                     for m in (pack.get("months") or []))
              and (r["months"].get(pack.get("latest")) or {}).get("absent") is None]
    if opened:
        out.append("**Not every store traded in every month of the window.** "
                   f"{', '.join(opened)} {'are' if len(opened) > 1 else 'is'} blank in the months "
                   "before trading began, so a month-over-month rise that includes them is partly "
                   "new doors rather than the same doors doing more.")
    if cov.get("partial_note"):
        out.append("**A month in this window has not finished.** " + cov["partial_note"])
    if cov.get("books_only_note"):
        out.append("**A store here has books and no sales.** " + cov["books_only_note"])
    if cov.get("company_total_note"):
        out.append("**The store rows do not add up to the company row.** "
                   + cov["company_total_note"])
    out.append("**A dash is never a zero.** Every blank cell in this pack is a figure nobody "
               "measured — a store that was not open, a statement that could not be read, or a "
               "count whose field the upload left empty. A measured zero prints as a zero.")
    return out
