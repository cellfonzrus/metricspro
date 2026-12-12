"""THE KPI QUALIFICATION GATE — one home for "does this rep qualify to be paid commission at all,
and what does a missed gate cost them".

OWNER DIRECTIVE 2026-12-11, verbatim: *"a new performance structure will be created which will ale
selected kpis to be achieved at a certain level to even qualify to get paid the commission , and once
they qualify they will get their 50% 75% or 100% - this is applicable to Cellfonz r us as kpi but the
gate to qualify will apply to all as an option if any tenant wants to use it"*.

WHAT IT IS, in one sentence. A tenant may NAME some of its own KPIs as QUALIFIERS with a level each;
a rep who does not clear every one of them does not reach the tier ladder at all. The ladder itself is
untouched — once a rep qualifies, the existing count-of-KPIs tiers (`boost_terms` `t100`/`t75`, the
0.50 / 0.75 / 1.00 multipliers) decide their percentage exactly as they do today.

THE DUPLICATE CHECK (CLAUDE.md build gate), stated here because the PR must state it:

  · "DOES A MEASURED NUMBER CLEAR A DECLARED THRESHOLD" already has a home — the management-incentive
    qualifier gate (`management_incentive.qualifier_pass`, the DM/manager pay gate, index §9). That is
    the SAME question at a different grain, so this module DEREFERENCES it rather than writing a
    second comparator, and the gate row shape ({metric_key, op, threshold}) is deliberately the
    qualifier shape so the two cannot drift in what an operator may write.
  · "WHICH `payout_config` ROW GOVERNS THIS MONTH" has a home — `boost_terms.config_in_force`. The
    gate is read off the governing row, so a tenant that declared the gate in January 2027 and did not
    re-declare it in February is still gated in February (the §COMMCALC-109 carry-forward), and a month
    BEFORE the declaration is never gated retroactively.
  · "WHAT IS THIS KPI'S TARGET THIS MONTH" has a home — `boost_terms.resolve_kpi_targets`. A gate row
    that names no level of its own therefore means "clear the KPI's own target", resolved there. The
    gate never stores a second copy of a target.
  · "WHICH METRICS IS THIS TENANT SCORED ON" has a home — the tenant's own KPI registry through
    `kpi_failing.resolve_defs`. A gate row naming a metric this tenant does not score on is an
    UNFINISHED declaration, reported by name, never silently passed and never silently withheld.
  · THE PER-LINE pay gate (`plan_pay_gate`) is a different question — which matched sale LINE pays.
    This is a per-rep-MONTH question, so it is not an extension of that gate; it is applied to the
    rep's month after the line engines have produced it.

EVERY TENANT, NOT ONE (owner directive 2026-10-30). The gate is config on `payout_config`, so every
tenant has it and none is named in code. It is OFF unless a tenant switches it on: with
`kpi_gate_enabled` false — which is every row in production today — `applies` is False, `gated_tier`
returns the tier it was given, `row_multiplier` returns 1.0, and every payout is byte-identical. The
KPIs it may name are the TENANT'S OWN declared metrics; there is no house list of KPI words here, and
a caller that has not resolved the tenant's own defs cannot resolve a threshold (the one place the
"house default" pattern is banned).

THE TWO KINDS OF "CANNOT ANSWER", which pull in OPPOSITE money directions and are therefore named
apart rather than collapsed into one flag:

  ① THE REP'S NUMBER DID NOT ARRIVE (`unmeasured`). The gate names a metric the tenant scores on, and
     this rep has no value for it. The house posture everywhere else — `daily_incentive._gate`,
     `management_incentive.qualifier_pass`, the MI qualifiers of §9 — is that a gate you cannot verify
     FAILS CLOSED, and that is the default here (`kpi_gate_unmeasured = 'block'`). A tenant may
     declare `'skip'` instead, which treats an unmeasured qualifier as nothing to fail. Either way the
     metric is listed in `unmeasured`, because "nobody fed this KPI" is a defect to REPORT and never
     a rep's failure (§19.28: a missing measurement is `no_data`, never a measured zero).

  ② THE DECLARATION IS UNFINISHED (`incomplete`). The gate is switched on and names no metric, or
     names a metric this tenant does not score on, or names one with no level and no target. That is
     an ADMIN's unfinished item, not a rep's miss, and it may NEVER withhold pay: the verdict carries
     `incomplete` with a sentence naming what is missing, `multiplier` is None and the caller leaves
     the tier alone. Withholding a month's pay because a config row was half-written is the "a missed
     gate is not a zero" defect wearing an admin's hat (index §COMMCALC-81).

WHAT A MISSED GATE COSTS. `kpi_gate_floor_pct` — the multiplier a non-qualifier is paid at, default
0.0, which is the plain reading of "to even qualify to get paid the commission". A tenant that wants
the gate to block only the upper tiers declares 0.50 and keeps the floor. It is a POLICY number with a
house default, which is exactly where a house default stays legitimate under the 2026-10-30 directive.

PURITY: stdlib only, no DB client, no app import but the two pure one-homes it dereferences. Proof
`backend/harness_kpi_gate.py`; the build lock is `backend/harness_kpi_gate_lock.py`.
"""
# THE SHARED COMPARATOR IS IMPORTED LAZILY, inside the one function that uses it. Not a style
# choice: `management_incentive` imports `commission_engine`, which imports `calculator`, which
# imports THIS module — a module-level import here is a circular import that breaks every pay path
# (caught by `harness_kpi_vintage` the moment it was written). The dereference is unchanged and the
# build lock reads the call site, not the import line.
def _qualifier_pass(op, value, threshold):
    """`management_incentive.qualifier_pass` — the house gate comparator, dereferenced not copied."""
    from app.modules.commcalc import management_incentive as _mi
    return _mi.qualifier_pass(op, value, threshold)


# ── THE STORED DECLARATION — `commcalc.payout_config` columns (migration 1158) ───────────────────
COL_ENABLED = "kpi_gate_enabled"          # BOOLEAN, default false → the whole feature is inert
COL_METRICS = "kpi_gate_metrics"          # JSONB [{metric_key, op?, threshold?, label?}, …]
COL_UNMEASURED = "kpi_gate_unmeasured"    # TEXT 'block' | 'skip'
COL_FLOOR = "kpi_gate_floor_pct"          # NUMERIC — what a non-qualifier is paid at

# an unmeasured qualifier: fails CLOSED (the house posture) or is skipped, by declaration
UNMEASURED_BLOCK = "block"
UNMEASURED_SKIP = "skip"
UNMEASURED_POSTURES = (UNMEASURED_BLOCK, UNMEASURED_SKIP)
UNMEASURED_DEFAULT = UNMEASURED_BLOCK

FLOOR_DEFAULT = 0.0
OP_DEFAULT = "gte"
# the operators an operator may write — the management-incentive qualifier's own set, not a second one
OPS = ("lt", "lte", "gt", "gte", "eq")

THRESHOLD_DECLARED = "declared"      # the gate row carried its own level
THRESHOLD_TARGET = "kpi_target"      # the gate row said "clear this KPI's own target"

# the columns this module stamps on a `commcalc.rep_commissions` row (migration 1158, probed by the
# writer so an un-applied migration can never break the insert)
ROW_QUALIFIED = "kpi_gate_qualified"
ROW_MULTIPLIER = "kpi_gate_multiplier"
ROW_DETAIL = "kpi_gate_detail"
ROW_FIELDS = (ROW_QUALIFIED, ROW_MULTIPLIER, ROW_DETAIL)


def _num(v, d=None):
    try:
        if v is None or (isinstance(v, str) and not v.strip()):
            return d
        return float(v)
    except (TypeError, ValueError):
        return d


def _key(v):
    return str(v or "").strip()


def resolve_posture(raw=None):
    """A stored `kpi_gate_unmeasured` → one of `UNMEASURED_POSTURES`. PURE.

    An unrecognised value is NOT obeyed (§19.26, missing beats wrong on a money gate): it resolves to
    the house posture, which is the same fail-closed rule every sibling gate already uses."""
    v = _key(raw).lower()
    return v if v in UNMEASURED_POSTURES else UNMEASURED_DEFAULT


def resolve_op(raw=None):
    """A stored comparison operator → one the shared qualifier understands. PURE. An unrecognised
    operator resolves to `gte` ("reach this level"), the only reading of the owner's words."""
    v = _key(raw).lower()
    return v if v in OPS else OP_DEFAULT


def policy(cfg=None):
    """ONE period's governing `payout_config` row → the gate policy. PURE, never raises.

    `cfg` is the row `boost_terms.config_in_force` says governs the period (its `config`), so a month
    inherits the gate the tenant last declared and nothing is applied before the first declaration.

    Returns `{"enabled", "metrics": (…), "unmeasured", "floor", "dropped": (…)}`. A metric entry with
    no `metric_key` cannot be checked and is `dropped` (reported, never obeyed); a repeated metric_key
    keeps the first entry, so one KPI is never two gates."""
    cfg = cfg or {}
    rows, seen, dropped = [], set(), []
    raw = cfg.get(COL_METRICS)
    if isinstance(raw, dict):            # a single qualifier written as an object
        raw = [raw]
    for item in (raw or ()):
        if not isinstance(item, dict):
            dropped.append(item if isinstance(item, str) else repr(item)[:80])
            continue
        k = _key(item.get("metric_key") or item.get("key"))
        if not k:
            dropped.append(repr(item)[:80])
            continue
        if k in seen:
            continue
        seen.add(k)
        rows.append({"metric_key": k,
                     "label": _key(item.get("label")) or k,
                     "op": resolve_op(item.get("op")),
                     "threshold": _num(item.get("threshold"))})
    return {"enabled": bool(cfg.get(COL_ENABLED, False)),
            "metrics": tuple(rows),
            "unmeasured": resolve_posture(cfg.get(COL_UNMEASURED)),
            "floor": (FLOOR_DEFAULT if _num(cfg.get(COL_FLOOR)) is None
                      else max(0.0, min(1.0, _num(cfg.get(COL_FLOOR))))),
            "dropped": tuple(dropped)}


def _incomplete(pol, rows, reason):
    return {"applies": True, "qualified": None, "incomplete": True, "reason": reason,
            "multiplier": None, "floor": pol["floor"], "rows": tuple(rows),
            "failed": (), "unmeasured": (), "unmeasured_posture": pol["unmeasured"]}


def unscored(pol, reason):
    """THE VERDICT WHEN THE REP WAS NOT KPI-SCORED AT ALL — straight-line mode (`straight_line`) pays
    every rep 100% and resolves no KPI value, so a gate declared beside it has nothing to measure.

    That is an unfinished DECLARATION, not a rep's miss: it is `incomplete`, it withholds nothing, and
    it is STAMPED with this sentence so the contradiction is visible on the row instead of the gate
    silently doing nothing (or silently zeroing a tenant's whole payroll)."""
    pol = pol or policy({})
    if not pol.get("enabled"):
        return verdict(pol)
    return _incomplete(pol, (), reason)


def verdict(pol, values=None, targets=None, defs=None):
    """DOES THIS REP QUALIFY → the full verdict dict. PURE, never raises.

    `pol`     — `policy(cfg)` above.
    `values`  — the rep's measured KPI values, `kpi_failing.rep_kpi_values`' own output ({key: value|None}).
                `None` is a MEASUREMENT THAT DID NOT ARRIVE and is never read as a zero.
    `targets` — the targets in force, `boost_terms.resolve_kpi_targets`' own output. A gate row with no
                level of its own means "clear this KPI's target", which is resolved HERE from this map
                and never copied into the gate's own config.
    `defs`    — the tenant's own KPI definitions (`kpi_failing.resolve_defs` output), used ONLY to say
                whether a named metric is one this tenant scores on at all. Optional: when it is not
                supplied, a metric with a resolvable level is still checked (the measurement decides).

    Returns::

        {"applies":   False when the tenant has not switched the gate on → caller changes nothing,
         "qualified": True / False / None (None = not answerable, see `incomplete`),
         "incomplete": the DECLARATION is unfinished → an admin's item, pay is NEVER withheld,
         "reason":    the sentence a surface shows for an incomplete or failed gate,
         "multiplier": the multiplier a non-qualifier is paid at, else None (qualified / not applicable),
         "floor":     the declared floor, for a surface that wants to show what a miss costs,
         "rows":      one per qualifier — metric_key, label, op, threshold, threshold_source, value,
                      measured, passed — so every surface can show the SAME why-trail,
         "failed":    the metric_keys the rep did not clear,
         "unmeasured": the metric_keys nothing fed (reported whatever the posture does with them),
         "unmeasured_posture": 'block' | 'skip'}
    """
    pol = pol or policy({})
    if not pol.get("enabled"):
        return {"applies": False, "qualified": None, "incomplete": False, "reason": "",
                "multiplier": None, "floor": pol.get("floor", FLOOR_DEFAULT), "rows": (),
                "failed": (), "unmeasured": (), "unmeasured_posture": pol.get("unmeasured",
                                                                              UNMEASURED_DEFAULT)}
    vals = values if isinstance(values, dict) else {}
    tgts = targets if isinstance(targets, dict) else {}
    # ── THE TENANT'S OWN METRICS ARE A REQUIRED ARGUMENT (owner directive 2026-10-30) ─────────────
    # *"A vocabulary a tenant declares is a REQUIRED argument, never a default with house words
    # behind it. A caller that has not asked the org must not be able to answer."* So a gate can only
    # be CHECKED against the set of metrics this tenant is scored on, and a caller that passes none
    # gets `incomplete` — never a verdict read off whatever the gate row happened to name. An EMPTY
    # set is "this tenant declares nothing", which identifies nothing and says so; it is NOT silence
    # meaning "allow anything" (caught by this module's own cross-tenant test, which passed `()`).
    if defs is None:
        return _incomplete(pol, (), "The qualification gate could not be checked because the KPIs "
                                    "this business is scored on were not resolved. Nothing is "
                                    "withheld. This is a platform fault, not a rep's miss.")
    scored = {_key(d[0]) for d in defs if d and _key(d[0])}

    if not pol["metrics"]:
        return _incomplete(pol, (), "The qualification gate is switched on but names no KPI, so "
                                    "nobody can be measured against it. Pay is unaffected until a "
                                    "KPI is named under Payout Settings -> Qualification gate.")

    rows, failed, unmeasured, missing_decl = [], [], [], []
    for m in pol["metrics"]:
        k = m["metric_key"]
        thr, src = m["threshold"], THRESHOLD_DECLARED
        if thr is None:
            thr, src = _num(tgts.get(k)), THRESHOLD_TARGET
        undeclared = k not in scored
        if thr is None or undeclared:
            missing_decl.append(k)
            rows.append({"metric_key": k, "label": m["label"], "op": m["op"], "threshold": None,
                         "threshold_source": None, "value": None, "measured": False, "passed": None})
            continue
        raw_val = vals.get(k)
        measured = raw_val is not None and _num(raw_val) is not None
        val = _num(raw_val)
        if not measured:
            unmeasured.append(k)
            passed = (pol["unmeasured"] == UNMEASURED_SKIP)
        else:
            # THE SHARED COMPARATOR — the management-incentive qualifier gate, not a second one.
            passed = _qualifier_pass(m["op"], val, thr)
        if not passed:
            failed.append(k)
        rows.append({"metric_key": k, "label": m["label"], "op": m["op"], "threshold": thr,
                     "threshold_source": src, "value": val, "measured": measured, "passed": passed})

    if missing_decl:
        return _incomplete(
            pol, rows,
            "The qualification gate names %s, which this business does not score on or has set no "
            "level for, so the gate could not be checked. Pay is unaffected until an administrator "
            "finishes it." % ", ".join(missing_decl))

    qualified = not failed
    return {"applies": True, "qualified": qualified, "incomplete": False,
            "reason": ("" if qualified else _failure_sentence(rows, failed, unmeasured, pol)),
            "multiplier": (None if qualified else pol["floor"]),
            "floor": pol["floor"], "rows": tuple(rows), "failed": tuple(failed),
            "unmeasured": tuple(unmeasured), "unmeasured_posture": pol["unmeasured"]}


def _failure_sentence(rows, failed, unmeasured, pol):
    by_key = {r["metric_key"]: r for r in rows}
    parts = []
    for k in failed:
        r = by_key.get(k) or {}
        if k in unmeasured:
            parts.append("%s was not measured" % (r.get("label") or k))
        else:
            parts.append("%s %s (needs %s)" % (r.get("label") or k, _fmt(r.get("value")),
                                               _fmt(r.get("threshold"))))
    pct = pol["floor"] * 100.0
    return ("Did not qualify: %s. Commission for the month pays at %s%%."
            % ("; ".join(parts), ("%g" % pct)))


def _fmt(v):
    n = _num(v)
    if n is None:
        return "no value"
    return ("%g" % n)


def gated_tier(tier, v):
    """THE TIER AFTER THE GATE. PURE. The ONE place the gate becomes money.

    Returns the tier it was given unless the gate applies, is complete and the rep did not qualify —
    then the declared floor (0.0 by default), and never ABOVE the tier the ladder already gave them."""
    t = _num(tier, 1.0)
    v = v or {}
    if not v.get("applies") or v.get("incomplete") or v.get("qualified") is not False:
        return t
    return min(t, _num(v.get("multiplier"), FLOOR_DEFAULT))


def stamp(row, v):
    """Record the verdict ON the pay row (in place) so every surface reads the SAME answer instead of
    re-deciding it, and so a rep can be told WHY a month paid nothing. Writes nothing when the gate
    does not apply, which keeps every existing row byte-identical."""
    v = v or {}
    if not v.get("applies"):
        return row
    row[ROW_QUALIFIED] = (None if v.get("incomplete") else bool(v.get("qualified")))
    row[ROW_MULTIPLIER] = (1.0 if (v.get("incomplete") or v.get("qualified"))
                           else _num(v.get("multiplier"), FLOOR_DEFAULT))
    row[ROW_DETAIL] = {"qualified": row[ROW_QUALIFIED], "incomplete": bool(v.get("incomplete")),
                       "reason": v.get("reason") or "", "floor": v.get("floor"),
                       "unmeasured_posture": v.get("unmeasured_posture"),
                       "failed": list(v.get("failed") or ()),
                       "unmeasured": list(v.get("unmeasured") or ()),
                       "metrics": [dict(r) for r in (v.get("rows") or ())]}
    return row


def row_multiplier(row):
    """THE GATE'S MULTIPLIER FOR AN ALREADY-STAMPED PAY ROW → float. PURE.

    This is what the PLAN engine's payout is scaled by (`router._apply_engine_components_to_row`): a
    plan replaces the rep's spiff subtotal, so the ladder's `tier` never reached it and the gate has to
    be applied where the plan amount lands. It reads ONLY the gate's own stamp — never `tier` — so a
    row this gate never touched returns 1.0 and every existing payout is byte-identical."""
    r = row or {}
    if r.get(ROW_QUALIFIED) is not False:
        return 1.0
    return max(0.0, min(1.0, _num(r.get(ROW_MULTIPLIER), FLOOR_DEFAULT)))


def drop_unsupported_fields(rows, supported=None):
    """Remove the gate's stamp from rows whose table does not carry it yet (in place, returns `rows`).

    A FEATURE MUST DEGRADE UNTIL ITS MIGRATION LANDS: code deploys on merge and migration 1158 is
    applied by hand, so between the two an insert carrying `kpi_gate_*` would 400 the whole pay write.
    `supported` is the writer's probe ({column: bool}); the money is still gated — only the RECORD of
    why waits for the column.

    THE DROP ITSELF IS `column_tolerant.drop_optional` — the one home, since §COMMCALC-122 gave
    `rep_commissions` a second feature with an optional stamp. This keeps the gate's own field list
    where the gate declares it, and borrows nothing else."""
    from app.core import column_tolerant as _ct
    return _ct.drop_optional(rows, ROW_FIELDS, supported)


def sentence(row):
    """The one-line plain-language answer for a stored pay row → "" when the gate said nothing. PURE.
    Every surface that explains a rep's month prints THIS rather than composing its own wording."""
    d = (row or {}).get(ROW_DETAIL)
    if isinstance(d, dict) and d.get("reason"):
        return str(d["reason"])
    return ""
