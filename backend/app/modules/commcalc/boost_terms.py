"""THE Boost KPI-tier engine's TERMS — one home for "what does this tenant's Boost config actually say".

WHY THIS MODULE EXISTS (owner directive 2026-10-05: *"give the option to create this pdf on the
incentive payout module"*, and the design-fix rule — one fact, one home, dereferenced, never copied).

MetricsPro pays through TWO engines. The configurable Commission Plans / Payout Schedules engine
(`commission_engine`) already had an employee-facing document describing it — `payout_structure.py`,
the "Incentive Payout Structure" PDF. The OTHER engine, the Boost KPI-tier model in
`calculator.calc_rep_commissions`, had none: a Boost tenant has ZERO `commission_plan` rows (measured
live 2026-10-05: org `…0001` = Cellfonz R Us = Boost, 0 plans), so that PDF described nothing their
employees are actually paid by, and the endpoint 400'd. The class defect is not "Boost has no PDF" —
it is that *the employee payout-structure document knew only one of the two pay engines*.

Fixing that needs the Boost terms in a place BOTH the engine and the document can read. Writing them
out a second time inside the document is precisely the divergence this house forbids: the document
would print a rate the engine does not pay the moment either literal moved. So the `G` dict that
`calc_rep_commissions` built inline — every rate, every spiff, every tier threshold, with its exact
`or`/`is not None` fallback — moved HERE unchanged, and the engine now dereferences it.

BYTE-IDENTICAL BY CONSTRUCTION. `resolve_terms` reproduces the engine's former expression for every
key, character for character, INCLUDING the two known quirks it is not this change's business to fix:

  ① `cfg.get('acc_rate') or 0.10` — a stored 0 falls back to 10%, it does not mean "pay nothing".
  ② `cfg.get('setup_fee_rate') or 0.10` — the same, and already REPORTED rather than fixed in the
     engine's own comment (changing it would silently move money for any tenant who stored a 0).

The `or`-vs-`is not None` split is likewise preserved per key: `upgrade_flat`, `premium_flat`,
`byod_flat` and `trade_in_spiff`/`acima_spiff` honour a stored 0, while the rates above do not.
`harness_boost_terms.py` replays the retired inline expression over the live configs and a grid of
edge-case shapes and asserts equality; `harness_boost_terms_lock.py` fails the build if the engine
stops dereferencing this module or a second copy of the defaults reappears under `backend/app`.

PURITY: stdlib only, no DB client, no reportlab, no app imports beyond the KPI definition helper the
targets are resolved against. The document builder and the pay engine both import it freely.
"""

# ── THE DEFAULTS ──────────────────────────────────────────────────────────────────────────────────
# What a key means when the tenant's `commcalc.payout_config` row does not carry it. These are the
# engine's own literals, not a fresh opinion about what Boost pays. `frontend/.../commcalc/settings`
# holds a display copy for its editor's empty state; `GET /commcalc/config/{period}` serves what is IN
# FORCE (`config_in_force` below, with its provenance), so a surface that wants the real answer asks
# rather than guessing. They are the fallback of LAST resort: since 2026-12-08 a month with no row of
# its own inherits the latest EARLIER row the org declared, and only an org that has declared nothing
# at all is paid on these.
DEFAULTS = {
    "upgrade_flat": 20,
    "premium_flat": 5,
    "byod_flat": 3,
    "byod_extra": 0,
    "trade_in_spiff": 20,
    "acima_spiff": 25,
    "acc_rate": 0.10,
    "setup_rate": 0.10,
    "acc_target_pct": 0.10,
    "t100": 7,
    "t75": 5,
    "t75pct": 0.75,
    "t50pct": 0.50,
}


# THE SAME DEFAULTS, KEYED BY THE `payout_config` COLUMN that stores each one. `DEFAULTS` above is
# keyed by the RESOLVED term name the engine uses (`setup_rate`, `t100`); a surface that works in
# stored-column space (the what-if simulator's rate template) needs the identical numbers under the
# column names. Derived from `DEFAULTS`, never written out again, so the two cannot drift — a second
# copy in column space is what `whatif._RATE_DEFAULTS` was until 2026-12-08.
COLUMN_DEFAULTS = {
    "upgrade_flat": DEFAULTS["upgrade_flat"],
    "premium_flat": DEFAULTS["premium_flat"],
    "byod_flat": DEFAULTS["byod_flat"],
    "byod_extra_spiff": DEFAULTS["byod_extra"],
    "trade_in_spiff": DEFAULTS["trade_in_spiff"],
    "acima_spiff": DEFAULTS["acima_spiff"],
    "acc_rate": DEFAULTS["acc_rate"],
    "setup_fee_rate": DEFAULTS["setup_rate"],
    "acc_target_pct": DEFAULTS["acc_target_pct"],
    "tier_100_min_kpis": DEFAULTS["t100"],
    "tier_75_min_kpis": DEFAULTS["t75"],
    "tier_75_pct": DEFAULTS["t75pct"],
    "tier_50_pct": DEFAULTS["t50pct"],
    # Not a rate: the switch that turns the KPI ladder off. Stored as a boolean column, and OFF is
    # the house posture (`resolve_terms` reads it with the same `bool(cfg.get(...), False)` rule).
    "straight_line": False,
}


def resolve_terms(cfg):
    """The Boost engine's resolved terms for ONE period's `payout_config` row. PURE.

    Returns the dict `calc_rep_commissions` used to build inline as `G`. Same keys, same order, same
    fallbacks — see this module's header for why the two `or`-quirks are preserved deliberately.
    """
    cfg = cfg or {}
    return {
        'upgrade_flat':     cfg.get('upgrade_flat') if cfg.get('upgrade_flat') is not None else 20,
        'premium_flat':     cfg.get('premium_flat') if cfg.get('premium_flat') is not None else 5,
        'byod_flat':        cfg.get('byod_flat') if cfg.get('byod_flat') is not None else 3,
        'byod_extra':       cfg.get('byod_extra_spiff') or 0,
        'trade_in_spiff':   cfg.get('trade_in_spiff') if cfg.get('trade_in_spiff') is not None else 20,
        'acima_spiff':      cfg.get('acima_spiff') if cfg.get('acima_spiff') is not None else 25,
        'acc_rate':         cfg.get('acc_rate') or 0.10,
        # The employee's share of the set-up fee COLLECTED. `payout_config.setup_fee_rate` remains the
        # source of truth for this (Boost) engine and still wins, so Boost pay is unchanged; the
        # per-carrier `setup_fee_pay` config (mig 263) is what the PLAN engine reads for every other
        # carrier. `or 0.10` is preserved verbatim, including its known quirk that a stored 0 falls back
        # to 10% — changing that here would silently move money for any tenant who stored a 0, so it is
        # REPORTED in the park record instead of fixed in the same breath as everything else.
        'setup_rate':       cfg.get('setup_fee_rate') or 0.10,
        'acc_target_on':    bool(cfg.get('acc_target_enabled', False)),
        'acc_target_pct':   cfg.get('acc_target_pct') or 0.10,
        'custom_spiffs':    cfg.get('custom_spiffs') or [],
        # A list of ACHIEVEMENT AWARDS (mig 1161) — flat sums for reaching a level on a metric.
        # Resolved, dated and judged by `achievement_bonus`; this home only carries the raw list so
        # the engine has ONE place it reads a period's terms from.
        'achievement_bonuses': cfg.get('achievement_bonuses') or [],
        'straight':         bool(cfg.get('straight_line', False)),
        't100':             int(cfg.get('tier_100_min_kpis') or 7),
        't75':              int(cfg.get('tier_75_min_kpis') or 5),
        't75pct':           float(cfg.get('tier_75_pct') or 0.75),
        't50pct':           float(cfg.get('tier_50_pct') or 0.50),
    }


def resolve_kpi_targets(cfg, kpi_defs):
    """{metric_key: target} for the metrics this tenant is SCORED on. PURE.

    Lifted verbatim from the pay engine, where it was the loop that built `KPI`. Its two rules matter
    enough to restate, because the employee document now prints the same map:

    * The per-period `payout_config` column wins over the KPI definition's own default. The `or dflt`
      fallback is preserved verbatim, including its known quirk that a stored 0 falls back to the
      default.
    * **A FALSY TARGET IS NO TARGET**, not a target of zero that every value "meets" — a metric with
      neither a stored target nor a default is left OUT of the map on purpose, and
      `kpi_failing.evaluate` then skips it, because a metric with no target cannot fail anyone. The
      document must leave it out for the same reason: printing "target 0" would tell an employee they
      have already met a bar nobody set.

    `kpi_defs` is `kpi_failing.resolve_defs(...)` output — (key, label, payout_config_col, default).
    """
    cfg = cfg or {}
    out = {}
    for (_k, _label, _col, _dflt) in (kpi_defs or ()):
        _t = cfg.get(_col)
        if not _t:
            _t = _dflt
        try:
            _t = float(_t) if _t is not None else None
        except (TypeError, ValueError):
            _t = None
        if _t:
            out[_k] = _t
    return out


# ── WHICH ROW GOVERNS THIS MONTH — because a DECLARATION must not evaporate when a month turns over ──
# MEASURED DEFECT, production, 2026-12-08 (owner report: *"For Cellfonz rus the upgrade commission by
# default comes at $20 per upgrade we need that to be zero by default for all coming months going
# forward and also for November"*). `payout_config` is keyed (org_id, period) and every caller read the
# ONE row for the period it was asked about. Cellfonz R Us declared `upgrade_flat = 0` in April, June,
# July, August, September AND October 2026 — and had no NOVEMBER row, because nobody re-declares a rate
# that has not changed. `GET /config/November 2026` therefore returned `{}`, `resolve_terms({})` gave
# the DEFAULTS above, and November was calculated at the house $20: $9,420.00 of upgrade commission on
# 471 upgrade acts across 37 reps, where October's 655 acts paid $0.00. `trade_in_spiff` moved the same
# way ($1,940.00 at 20 against $485.00 at the declared 5).
#
# THE CLASS, not the instance (CLAUDE.md 2026-09-20). "Which terms govern this month" had TWO answers —
# the row for that exact month, or the house CODE LITERALS when none existed — and the second one
# CONTRADICTS every month the tenant actually declared. Inserting a November row would copy October's
# declaration into data (the role_home/landing anti-pattern, §CORE-56) and December would break
# identically, every month, forever. A rate is a POLICY: it stands until it is changed. So the question
# gets ONE home, here, and the answer is the LATEST DECLARATION AT OR BEFORE the period — the shape
# `kpi_failing.basis_in_force` already uses for ONE COLUMN of this same table, generalised to the ROW.
#
# WHAT IS DELIBERATELY NOT CHANGED:
#   · the DEFAULTS above stay the house policy for a tenant that has declared NOTHING (Luxelink, Vzone
#     and NY LOGISTICS hold zero rows: their read is byte-identical to before this existed);
#   · a month EARLIER than every declared row keeps the DEFAULTS, so no closed month is re-scored
#     backwards by shipping this (the property the per-period row was added for);
#   · an EXACT row always wins, so declaring a month still overrides what it would have inherited.
#
# PERIOD COMPARISON GOES THROUGH THE PERIOD ONE HOME (`account/_period`, index §19.47 / §CORE-66). This
# module does not parse a month: ordering months with a private parser is how 'Sept 2026' and '2026-9'
# became orphans elsewhere, and a month name with NO YEAR ('november') is REFUSED here rather than
# ordered — `parse_period` answers (11, 0) for it, which would sort before every real month and quietly
# hand back the DEFAULTS instead of saying the period is unusable.
IN_FORCE_EXACT = "exact"            # the month declared its own row
IN_FORCE_INHERITED = "inherited"    # carried forward from the latest earlier declaration
IN_FORCE_NONE = "none"              # nothing declared at or before it → DEFAULTS
IN_FORCE_REFUSED = "refused"        # a month name with no year — unusable, never ordered


def _in_force_answer(basis, config, declared_in, period, refusal=""):
    return {"basis": basis, "config": dict(config or {}), "declared_in": declared_in,
            "period": period, "refusal": refusal}


def config_in_force(rows, org_id, period):
    """WHICH `commcalc.payout_config` row governs `period` for `org_id` → dict. PURE, never raises.

    `rows` = payout_config rows (any order, any period spelling, ANY org — this filters). Returns::

        {"basis":       IN_FORCE_EXACT | IN_FORCE_INHERITED | IN_FORCE_NONE | IN_FORCE_REFUSED,
         "config":      the governing row as a COPY ({} when nothing governs → resolve_terms DEFAULTS),
         "declared_in": the canonical period whose row it is ('October 2026'), or None,
         "period":      the canonical spelling of the period asked about,
         "refusal":     the sentence a surface refuses with (IN_FORCE_REFUSED only), else ''}

    THE RULES, stated once so no caller re-decides them:

      · `org_id` is REQUIRED and is matched on the row (owner directive 2026-10-30): a caller that has
        not asked WHICH TENANT must not be able to answer, and a row carrying no `org_id` — or another
        tenant's — can never become this tenant's rates.
      · an EXACT row for the period wins. Where a month is stored under BOTH spellings, the CANONICAL
        'Month YYYY' row wins deterministically regardless of row order (the rule `_calc_inputs` used
        to apply privately).
      · otherwise the row for the latest STRICTLY EARLIER period the org declared is carried forward,
        and `declared_in` names it so no surface can show it as this month's own declaration.
      · a row whose period cannot be read as a month can never win — neither exactly nor by carry.
      · nothing at or before the period → `{}`, which `resolve_terms` reads as the house DEFAULTS. This
        is byte-identical to what every caller got before this function existed.
      · a month name with NO YEAR is REFUSED (§CORE-66) and carries the one home's own sentence.
      · 'Q3' / '' / None are not month-periods at all: left alone, exactly as before (IN_FORCE_NONE).
    """
    from app.modules.account import _period as _pd

    raw = "" if period is None else str(period).strip()
    if _pd.period_shape(raw) == _pd.SHAPE_MONTH_NO_YEAR:
        return _in_force_answer(IN_FORCE_REFUSED, {}, None, raw,
                                _pd.incomplete_period_reason(raw))
    asked = _pd.canonical_period(raw)
    asked_m, asked_y = _pd.parse_period(raw)
    if not (1 <= asked_m <= 12 and asked_y):
        return _in_force_answer(IN_FORCE_NONE, {}, None, asked)
    asked_key = asked_y * 100 + asked_m

    exact, exact_canon_spelling = None, False
    best, best_key, best_canon = None, None, None
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        if str(row.get("org_id") or "") != str(org_id or "\0"):
            continue
        rp = str(row.get("period") or "").strip()
        rm, ry = _pd.parse_period(rp)
        if not (1 <= rm <= 12 and ry):
            continue                      # a period this platform cannot place never governs a month
        key = ry * 100 + rm
        canon = _pd.canonical_period(rp)
        if key == asked_key:
            # Both spellings of one month may be stored. The canonical row wins, in either order.
            if exact is None or (rp == canon and not exact_canon_spelling):
                exact, exact_canon_spelling = row, (rp == canon)
        elif key < asked_key and (best_key is None or key > best_key):
            best, best_key, best_canon = row, key, canon
    if exact is not None:
        return _in_force_answer(IN_FORCE_EXACT, exact, asked, asked)
    if best is not None:
        return _in_force_answer(IN_FORCE_INHERITED, best, best_canon, asked)
    return _in_force_answer(IN_FORCE_NONE, {}, None, asked)


def read_config_in_force(client, org_id, period):
    """THE ONE READ of "this org's governing payout_config row for this period" → `config_in_force`'s
    answer. The only impure function here: the Supabase client is INJECTED (this module imports no DB
    driver), so the proof harness drives it with a fake.

    It fetches the org's rows WITHOUT a period filter on purpose — the carry-forward above needs the
    org's declaration history, and a `.in_("period", …)` read of one month is precisely the private
    answer this home replaces. Org-scoped IN THE QUERY (`.eq("org_id", …)`) as well as in the resolver.
    A failing read degrades to "nothing declared", never raises: a config read has never been allowed
    to 500 a pay page, and `{}` is the behaviour every caller already had on failure.
    """
    from app.modules.core import relation_home as _relation_home

    try:
        rows = (_relation_home.reader(client, "payout_config")
                .eq("org_id", org_id).limit(500).execute().data) or []
    except Exception:
        rows = []
    return config_in_force(rows, org_id, period)


def cfg_in_force(client, org_id, period):
    """Just the governing row (`read_config_in_force(...)["config"]`) — for the callers that need the
    rates and not the provenance. A surface that SHOWS the terms to a human uses the full answer, so it
    can say the row was inherited and from which month."""
    return read_config_in_force(client, org_id, period)["config"]
