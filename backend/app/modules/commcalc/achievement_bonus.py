"""ACHIEVEMENT BONUS — a flat award a rep earns for REACHING A LEVEL on a metric. PURE (mig 1161).

OWNER DIRECTIVE 2026-12-11: *"3 is the minimum to qualify for the spiff of $10 only for the month of
December"*, said of trade-ins the day trade-ins became the eighth measured KPI (§COMMCALC-119).

Three facts about that sentence decide this module, and none of them may be spelled in code
(RULE TWO): the METRIC (trade-ins), the LEVEL (3), the AMOUNT ($10) and the WINDOW (December only)
are all one tenant's declaration. What the house knows is only the SHAPE: *reach a level on a metric
you are measured on, and be paid a flat sum once.*

WHY NOT AN EXISTING SPIFF. The duplicate check (owner directive 2026-09-02) found three mechanisms
that pay a rep extra and not one of them can express this:

  · `payout_config.custom_spiffs` — rate × the rep's UNITS of a named sales category. Per-unit, with
    no level and no end date. A $10 entry would pay $10 for every trade-in, not once at three.
  · `payout_config.trade_in_spiff` / `acima_spiff` / `upgrade_flat` — per-unit rates, same shape.
    (The house org already pays $5 a trade-in through `trade_in_spiff`; this award is ON TOP of it,
    and this module never re-pays the units.)
  · `daily_incentive` rules (`commcalc.incentive_rule`, mig 1072) — the right SHAPE at the wrong
    grain and off the wrong vocabulary: a DAY's declared closing categories
    (`closing/metric_catalog`), not a MONTH's carrier KPI metrics. Its three kinds are per_unit,
    percent_of_amount and threshold_pool; a pool is split among those who qualify, which is a
    different promise from a flat sum each.
  · `management_incentive` plans — a MANAGER's components gated by qualifiers. Its comparator IS the
    one this module uses; what it has no shape for is a flat award to a rep.

So this extends the house's existing vocabulary rather than forking it: the comparator is
`management_incentive.qualifier_pass` (THE one home for "did this number clear that level", used by
the management incentive, the daily incentive and the KPI gate), and the window arithmetic is
`kpi_failing.period_within` / `metric_in_force` (THE one home for "is this declaration in force for
this month", §COMMCALC-119).

A BOUNDED AWARD MUST STATE ITS OWN LAST MONTH. `boost_terms.config_in_force` carries a declaration
FORWARD into every month nobody re-declared (§COMMCALC-109) — correct for a rate, which stands until
changed, and ruinous for "only for the month of December", which would be paid again in January and
every month after, forever, with nobody re-declaring anything. `effective_to` is therefore not a
convenience: it is the half of the dated-declaration class that §COMMCALC-119 left open. An award
with no end is accepted and REPORTED as unbounded, never silently treated as one month.

WHICH RECORD COUNTS, when two records disagree. A bonus is MONEY, so the owner's ruling of
2026-10-12 governs it: trade-ins count **as recorded at the till**, the declared basis whose one home
is `trade_in_basis` and whose answer the pay engine has already computed by the time it asks for an
award. Measured on the house org for December 1-11 2026, the two records do NOT agree — the till
showed 55 trade-ins and 8 reps at three or more, the carrier's advocate report 49 and 7 — so reading
the carrier's score here would pay a different set of people from the one the engine pays per
trade-in, in the same row, for the same month. `PAY_BASIS_METRICS` names every metric whose money
answer is already decided elsewhere, and `value_for` prefers it over the KPI score. That is a
dereference of an existing ruling, not a second count.

MONEY POSTURE, inherited from `management_incentive` and `daily_incentive` and not weakened:
  · a level that cannot be MEASURED is not a level that was reached — a missing value fails CLOSED
    and is reported as *not measured*, never as a zero that "did not qualify" silently;
  · an award whose declaration is unfinished (no metric, no level, no amount) withholds nothing and
    pays nothing: it is reported in `ignored` with the reason, so the owner can see what he has not
    finished saying;
  · computing is not paying. The engine stores a figure; nothing here writes.

THE TIER DOES NOT TOUCH IT, THE GATE DOES. `calculator` pays `subtotal × tier`, and a flat award
placed inside the subtotal would be multiplied by the rep's KPI tier — 32 of the house org's 35
December reps sit at 0.50, so a declared $10 would have reached them as $5.00. A flat sum is a flat
sum: the award is added AFTER the tier. The KPI qualification gate (§COMMCALC-120) is the one
multiplier that still applies, because its declared meaning is whether the rep qualifies to be paid
AT ALL, and withholding the commission while paying the bonus would contradict it.
"""
from app.modules.commcalc import device_history as _dh   # THE one home for "is this the same month, however spelled"
from app.modules.commcalc import kpi_failing as _kf

#: A declaration's keys, so every surface spells them the same way.
FIELDS = ("label", "metric_key", "op", "level", "amount", "effective_from", "effective_to")

#: The comparison a declaration may ask for. Dereferenced from the house comparator — this module
#: adds no sixth operator and implements none of the five.
OPS = ("gte", "gt", "lte", "lt", "eq")
OP_DEFAULT = "gte"

#: metric_key → the pay engine's OWN already-computed count for that metric. Where a metric appears
#: here, the money answer has a declared basis with its own home and THAT is what an award is judged
#: on; the carrier's KPI score is not consulted. Adding a key here is a ruling about which record
#: pays, so it belongs in the index, not in a caller.
PAY_BASIS_METRICS = {
    "tradein": "trade_ins",      # `trade_in_basis` (owner ruling 2026-10-12: the till) — §COMMCALC-01
}


def _num(v, d=None):
    try:
        if v is None or (isinstance(v, str) and not v.strip()):
            return d
        return float(v)
    except (TypeError, ValueError):
        return d


def resolve_op(raw=None):
    """A stored operator → one of `OPS`. PURE. An unrecognised operator reads as the default, which
    is the direction every level in the owner's sentence points ("3 is the minimum")."""
    v = str(raw or "").strip().lower()
    return v if v in OPS else OP_DEFAULT


def resolve_awards(declarations=None, period=None, metric_keys=None):
    """The awards in force for `period`, and the ones that are not. PURE, never raises.

    Returns `(awards, ignored)`. Each award is a normalised dict carrying every key of `FIELDS` plus
    `unbounded` (True when it names no last month). Each `ignored` entry carries the declaration and a
    `reason` in words.

    `metric_keys` is the tenant's OWN measured vocabulary — the keys of its KPI definitions. It is a
    REQUIRED kind of argument in the sense the house rules mean (owner directive 2026-10-30): passing
    None means *the question was not asked* and no metric is checked against a vocabulary, which is
    what a caller that has no definitions to hand must get; passing a set means an award naming a
    metric the tenant does not measure is REPORTED rather than paid on a number nobody computes.
    There is no house list of metric names behind it.
    """
    awards, ignored = [], []
    known = None
    if metric_keys is not None:
        known = {str(k).strip().lower() for k in (metric_keys or []) if str(k or "").strip()}

    for raw in (declarations or []):
        if not isinstance(raw, dict):
            ignored.append({"declaration": raw, "reason": "not a declaration"})
            continue
        key = str(raw.get("metric_key") or "").strip().lower()
        level = _num(raw.get("level"))
        amount = _num(raw.get("amount"))
        label = str(raw.get("label") or "").strip() or key
        ef = str(raw.get("effective_from") or "").strip()
        et = str(raw.get("effective_to") or "").strip()

        if not key:
            ignored.append({"declaration": raw, "reason": "names no metric"})
            continue
        if level is None:
            ignored.append({"declaration": raw, "reason": "names no level to reach"})
            continue
        if amount is None:
            ignored.append({"declaration": raw, "reason": "names no amount"})
            continue
        if known is not None and key not in known:
            ignored.append({"declaration": raw,
                            "reason": "names a metric this tenant is not measured on"})
            continue
        if not _kf.period_within(ef, et, period):
            ignored.append({"declaration": raw, "reason": "not in force for this period"})
            continue

        awards.append({
            "label": label, "metric_key": key, "op": resolve_op(raw.get("op")),
            "level": level, "amount": amount,
            "effective_from": ef or None, "effective_to": et or None,
            "unbounded": not et,
        })
    return awards, ignored


def validate(declarations=None, metric_keys=None):
    """What is WRONG with a list of declarations, in words, independent of any period. PURE.

    Returns a list of `{"index": n, "problem": "..."}`. The WRITE refuses on a non-empty list, which
    is deliberate: `resolve_awards` is forgiving at calculation time because a stored declaration must
    never be able to crash a pay run, but a SAVE that accepts "pay $10 for reaching nothing" stores a
    promise that can never pay and tells nobody. A rule the owner cannot see is broken is a rule he
    cannot fix (§69.7).

    An award with no `effective_to` is NOT a problem — a standing award is a legitimate thing to
    declare. It is reported as `unbounded` by `resolve_awards` so a surface can say so.
    """
    problems = []
    known = None
    if metric_keys is not None:
        known = {str(k).strip().lower() for k in (metric_keys or []) if str(k or "").strip()}
    for i, raw in enumerate(declarations or []):
        if not isinstance(raw, dict):
            problems.append({"index": i, "problem": "is not a declaration"})
            continue
        key = str(raw.get("metric_key") or "").strip().lower()
        if not key:
            problems.append({"index": i, "problem": "names no metric to measure"})
        elif known is not None and key not in known:
            problems.append({"index": i, "problem":
                             "names '%s', which this tenant is not measured on" % key})
        if _num(raw.get("level")) is None:
            problems.append({"index": i, "problem": "names no level to reach"})
        if _num(raw.get("amount")) is None:
            problems.append({"index": i, "problem": "names no amount to pay"})
        elif _num(raw.get("amount")) < 0:
            problems.append({"index": i, "problem":
                             "pays a negative amount — an award is a payment, not a deduction"})
        for field in ("effective_from", "effective_to"):
            v = str(raw.get(field) or "").strip()
            if v and _dh.period_sort_key(v) >= 10 ** 9:
                problems.append({"index": i, "problem":
                                 "%s is not a month this system can place ('%s')" % (field, v)})
        ef, et = (str(raw.get("effective_from") or "").strip(),
                  str(raw.get("effective_to") or "").strip())
        # ONLY when both months can be PLACED: an unplaceable date is already reported above, and
        # comparing it would add "ends before it starts" to a date nobody could read in the first
        # place, which sends the owner looking for the wrong mistake.
        if (ef and et and _dh.period_sort_key(ef) < 10 ** 9 and _dh.period_sort_key(et) < 10 ** 9
                and _dh.period_sort_key(et) < _dh.period_sort_key(ef)):
            problems.append({"index": i, "problem": "ends before it starts"})
    return problems


def value_for(metric_key, kpi_values=None, pay_counts=None):
    """The number an award for `metric_key` is judged on, or None when nothing measured it. PURE.

    THE PAY BASIS WINS (see this module's header). A metric named in `PAY_BASIS_METRICS` is read from
    the engine's own count; every other metric is read from the KPI score. A value of 0 IS a measured
    value and is returned as 0.0 — it is "did not reach the level", which is a different fact from
    "nobody measured it" and must not collapse into it.
    """
    key = str(metric_key or "").strip().lower()
    field = PAY_BASIS_METRICS.get(key)
    if field:
        v = _num((pay_counts or {}).get(field))
        if v is not None:
            return v
    return _num((kpi_values or {}).get(key))


def compute(awards=None, kpi_values=None, pay_counts=None):
    """What this rep earned in awards. Returns `(total, rows)`. PURE, never raises.

    Every award gets a row whether it paid or not, because an award is a promise the rep was told
    about and "you did not reach it" is an answer they are owed. `measured` is False when nothing
    produced a number, and such a row pays nothing — a gate that cannot be verified fails closed.
    """
    total, rows = 0.0, []
    for a in (awards or []):
        val = value_for(a.get("metric_key"), kpi_values, pay_counts)
        earned = _qualifier_pass(a.get("op"), val, a.get("level"))
        paid = float(a.get("amount") or 0.0) if earned else 0.0
        total += paid
        rows.append({
            "label": a.get("label"), "metric_key": a.get("metric_key"),
            "op": a.get("op"), "level": a.get("level"), "amount": a.get("amount"),
            "value": val, "measured": val is not None,
            "earned": bool(earned), "paid": round(paid, 2),
        })
    return round(total, 2), rows


def _qualifier_pass(op, value, level):
    """THE house comparator, dereferenced. Imported inside the function on purpose: at module scope
    `management_incentive` → `commission_engine` → `calculator` → here is a cycle (the same reason
    `kpi_gate` imports it this way). A local reimplementation of five comparisons would be the second
    copy the house rules forbid — and the one that drifts on the day `eq` grows a tolerance."""
    from app.modules.commcalc import management_incentive as _mi
    return _mi.qualifier_pass(op, value, level)


# ── THE RECORD ON THE PAY ROW ─────────────────────────────────────────────────────────────────────
# The columns this module stamps on a `commcalc.rep_commissions` row (migration 1161, probed by the
# writer exactly like the gate's own stamp, so the pay write cannot 400 between the merge and the
# migration being applied).
ROW_AMOUNT = "bonus_comm"
ROW_AWARDS = "bonus_detail"
ROW_FIELDS = (ROW_AMOUNT, ROW_AWARDS)

#: The `payout_config` column that holds a tenant's declarations (migration 1161).
CONFIG_COLUMN = "achievement_bonuses"


def stamp(row, total=0.0, rows=None, multiplier=1.0):
    """Record the awards ON the pay row (in place). Writes NOTHING when the tenant declared none, so
    every existing row stays byte-identical and no tenant acquires a $0.00 line it never asked for.

    `multiplier` is the KPI qualification gate's (§COMMCALC-120), and it is applied HERE so that the
    stored record and the stored money cannot disagree: each award's `paid` is scaled by it and
    `withheld` names the difference in words. The gate is the one multiplier that touches an award —
    the KPI TIER deliberately does not (see this module's header).
    """
    if not rows:
        return row
    m = _num(multiplier, 1.0)
    m = 1.0 if m is None else max(0.0, min(1.0, m))
    scaled = [dict(r, paid=round(float(r.get("paid") or 0.0) * m, 2)) for r in rows]
    row[ROW_AMOUNT] = round(sum(r["paid"] for r in scaled), 2)
    row[ROW_AWARDS] = {
        "total": row[ROW_AMOUNT],
        "earned": round(float(total or 0.0), 2),
        "gate_multiplier": m,
        "withheld": ("" if m >= 1.0 else
                     "The KPI qualification gate withheld part of this award because the rep did not "
                     "qualify to be paid this month."),
        "awards": scaled,
    }
    return row


def row_amount(row):
    """THE AWARD ALREADY STAMPED ON A PAY ROW → float. PURE.

    What the PLAN engine adds to a plan rep's payout (`router._apply_engine_components_to_row`): a
    plan REPLACES the spiff subtotal, so the Boost branch's own addition never reached it. It reads
    only this module's stamp, so a row no award ever touched returns 0.0 and every existing payout is
    byte-identical. Negative is refused — an award is a payment, never a deduction."""
    v = _num((row or {}).get(ROW_AMOUNT), 0.0)
    return max(0.0, v if v is not None else 0.0)


def drop_unsupported_fields(rows, supported=None):
    """Remove this module's stamp from rows whose table does not carry it yet (in place).

    THE DROP IS `column_tolerant.drop_optional` — the one home, shared with the KPI gate's identical
    need. The MONEY is not dropped with it: `total_payout` already carries the award, because the
    engine added it before any column was probed. Only the record of WHICH award waits."""
    from app.core import column_tolerant as _ct
    return _ct.drop_optional(rows, ROW_FIELDS, supported)
