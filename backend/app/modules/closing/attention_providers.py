"""Retail-ops contributions to the UNIVERSAL admin-attention system (core/import_health.py).

OWNER DIRECTIVE 2026-07-26 (settings + imports audit, every module): "any required-but-missing
configuration or stale/never-delivering feed must SURFACE as an admin notification with plain-
language fix instructions." This module already has ONE self-diagnostic surface
(`GET /closing/readiness`, 2026-07-16) that a tenant has to remember to visit — the providers below
push the SAME class of finding (plus two genuinely new checks) into the login-time popup every other
module's gaps already appear in.

Registered from closing/router.py's own bottom-of-file guarded import (`try: from . import
attention_providers`), NOT from any shared file — no NEEDS CORE, no main.py change. Every provider
function does its own LAZY, call-time-only `from .router import ...` (never at module import time):
router.py imports THIS file at the very end of its own definition, so importing `.router` back at
THIS file's top level would be a real circular import; deferring the import into the function body
sidesteps it entirely (router.py is fully loaded by the time any provider actually runs).

Nothing here writes closing/store-visit data, changes a gate, or touches recon math — read-only,
same as every other provider in core/import_health.py.
"""
from datetime import datetime, timezone, timedelta

try:
    from app.modules.core.import_health import register_provider
except Exception:                      # mig 717 / import_health not present in this deployment yet
    def register_provider(*_a, **_k):
        def _deco(fn):
            return fn
        return _deco


def _now():
    return datetime.now(timezone.utc)


_SEV = {"critical": "error", "warning": "warning", "info": "info"}


@register_provider("closing_readiness", label="Daily Closing readiness", group="other", cost="heavy")
def _p_closing_readiness(client, org_id, ctx):
    """Bridges the EXISTING `/closing/readiness` self-diagnostic (module disabled, no stores, no B2B
    sales source ever, no X-report ever, tender/count-config left at the built-in default) into the
    universal attention feed, so a tenant doesn't have to know that page exists to learn Daily
    Closing isn't fully wired for them. Re-runs the SAME bounded exact-count checks
    `closing_readiness()` already exposes — no new queries invented here.

    cost='heavy' (2026-07-26 audit dispatch: "cost='cheap' ONLY for config-table reads; scans of
    daily_closing history = cost='heavy'"): `closing_readiness()` counts `commcalc.raw_sales` /
    `daily_sales_feed` / `daily_closing` — real transactional tables, not config — so this only runs
    on `deep=1` ("Run full check"), not on every login popup. The two genuinely cheap/real-time gaps
    this audit added (`closing_sweep_credentials`, and `storevisit_checklist_template`) stay
    always-on; this one is a login-time DUPLICATE of a page an admin can already visit, so deferring
    it costs nothing new."""
    try:
        from .router import closing_readiness
        rep = closing_readiness(org_id=org_id)
    except Exception:
        return []
    out = []
    for i in (rep.get("issues") or []):
        out.append({
            "group": "other", "key": f"closing_readiness:{i.get('code')}",
            "severity": _SEV.get(i.get("severity"), "info"),
            "label": "Daily Closing — " + (i.get("code") or "issue").replace("_", " "),
            "detail": i.get("message") or "",
            "count": 1, "deep_link": "/closing/readiness",
            "deep_link_label": "Open Closing Readiness",
        })
    return out


@register_provider("closing_sweep_credentials", label="Daily-closing sheet import health",
                   group="import", cost="cheap")
def _p_closing_sweep_credentials(client, org_id, ctx):
    """The generic 'imports overdue' check (core/import_health.py, feed `sweep:closing`) treats ANY
    completed sweep RUN as fresh evidence even when it FAILED — `core.import_evidence()`'s 'sweep' rows
    report `closing_sweep_config.last_run_at` as the success timestamp regardless of `last_status`.
    A Google-service-account credential that has expired keeps "running" (and refreshing
    `last_run_at`) on schedule while importing zero rows, so that generic check stays silent forever.
    This provider reads the sweep config directly and catches exactly that failure mode, plus the two
    purely-config-level breakages that would ALSO look identical to the generic check: the server has
    no Google credentials at all, and (implicitly, via `last_status`) the sheet not being shared with
    the service account."""
    try:
        from .router import _closing_cfg
        from . import gsheet
    except Exception:
        return []
    try:
        cfg = _closing_cfg(client, org_id) or {}
    except Exception:
        return []
    sheet_id = (cfg.get("sheet_id") or "").strip()
    enabled = bool(cfg.get("enabled"))
    if not sheet_id and not enabled:
        return []                                          # tenant has never touched this connector
    out = []
    try:
        sa_present = gsheet.sa_info() is not None
    except Exception:
        sa_present = False
    if sheet_id and not sa_present:
        out.append({
            "group": "import", "key": "closing_sweep_no_sa", "severity": "error",
            "label": "Daily-closing sheet import has no Google credentials",
            "detail": ("A Google Sheet id is configured for the daily-closing auto-import, but the "
                       "Google service-account key is not installed on the server — the import can "
                       "never run. Contact support to install it, then share the sheet with the "
                       "service account's email on Closing → Auto-Import."),
            "count": 1, "deep_link": "/closing/imports", "deep_link_label": "Open Closing Auto-Import",
        })
    elif sheet_id and (cfg.get("last_status") or "").strip().lower() == "error":
        try:
            sa_email = gsheet.sa_email() or "the service account"
        except Exception:
            sa_email = "the service account"
        out.append({
            "group": "import", "key": "closing_sweep_error", "severity": "error",
            "label": "Daily-closing sheet import is failing",
            "detail": (f"The last run failed: {(cfg.get('last_detail') or 'no detail recorded')[:220]}. "
                       f"Common causes: the sheet isn't shared with {sa_email}, the sheet id/tab was "
                       f"changed or deleted, or the service-account credentials expired. Fix it on "
                       f"Closing → Auto-Import, then use 'Run now' to confirm."),
            "count": 1, "deep_link": "/closing/imports", "deep_link_label": "Open Closing Auto-Import",
        })
    return out


@register_provider("closing_stale_stores", label="Stores selling but not submitting closings",
                   group="other", cost="heavy")
def _p_closing_stale_stores(client, org_id, ctx):
    """HEAVY (scans recent B2B sales + daily_closing history): a store with recent B2B sales activity
    but no daily_closing row in the last N days is either not closing its books at all, or closing
    under a store_code this module can't match to its sales — either way, cash/tender recon has been
    blind for that store the whole time with nothing saying so. N is tenant-configurable
    (storeops.tenants.closing_stale_alert_days, migration 505, default 3, 0 = disabled) via
    /closing/cash-config; falls back to the same default 3 if the migration hasn't run yet."""
    now = ctx.get("now") or _now()
    try:
        rows = (client.schema("storeops").table("tenants").select("closing_stale_alert_days")
                .eq("org_id", org_id).limit(1).execute().data) or []
        n_days = int(rows[0].get("closing_stale_alert_days")) if rows and rows[0].get("closing_stale_alert_days") is not None else 3
    except Exception:
        n_days = 3
    if n_days <= 0:
        return []                                          # tenant explicitly disabled this check
    n_days = min(n_days, 14)                                # bound the scan regardless of a huge config value
    try:
        from .router import _b2b_day
    except Exception:
        return []
    sold_stores = set()
    for i in range(1, n_days + 1):
        day = (now - timedelta(days=i)).date().isoformat()
        try:
            d = _b2b_day(client, org_id, day)
        except Exception:
            continue
        sold_stores |= {c for c, v in (d.get("by_store") or {}).items() if v.get("total")}
    if not sold_stores:
        return []                                          # no B2B data loaded at all → nothing to compare
    since_close = (now - timedelta(days=n_days)).date().isoformat()
    try:
        closed_rows = (client.schema("commcalc").table("daily_closing").select("store_code")
                       .eq("org_id", org_id).gte("close_date", since_close).limit(5000).execute().data) or []
    except Exception:
        return []
    closed_stores = {(r.get("store_code") or "").strip() for r in closed_rows}
    stale = sorted(s for s in sold_stores if s not in closed_stores)
    if not stale:
        return []
    # WHO PRODUCES THIS STORE'S CLOSING (owner 2026-10-02, mig 1035) — dereference the registry rather
    # than assuming a rep. "Selling but not submitting" is the wrong DIAGNOSIS for a store the tenant
    # put on the sales feed: nobody there was ever supposed to submit, so the real fault is that the
    # derivation sweep has not written the day (POST /closing/derive-due). Both are still reported —
    # the recon is equally blind either way — but each under the cause an admin can actually act on.
    try:
        from .router import _closing_source_map
        from . import closing_source as _cs
        srcmap = _closing_source_map(client, org_id, stale)
    except Exception:
        srcmap, _cs = {}, None
    if _cs is not None:
        derived = sorted(s for s in stale if _cs.is_derived(srcmap.get(s, _cs.HOUSE_DEFAULT)))
        stale = [s for s in stale if s not in set(derived)]
    else:
        derived = []
    from app.modules.commcalc import report_labels as _report_labels
    pos = _report_labels.pos_term(client, org_id)   # the tenant's POS name in copy — never a vendor spelled here
    out = []
    if stale:
        eg = ", ".join(stale[:5]) + (f" +{len(stale) - 5} more" if len(stale) > 5 else "")
        out.append({
            "group": "other", "key": "closing_stale_stores", "severity": "warning",
            "label": "Stores selling but not submitting daily closings",
            "detail": (f"{len(stale)} store(s) had {pos} sales in the last {n_days} day(s) but no "
                      f"daily closing submission in that window — cash/tender recon has been blind for "
                      f"them: {eg}. Check that the store is actually able to close (kiosk/app access, an "
                      f"assigned closer) or that its store code matches what the {pos} sales feed uses "
                      f"(Store Mapping)."),
            "count": len(stale), "deep_link": "/closing/management",
            "deep_link_label": "Open Management Review",
        })
    if derived:
        eg = ", ".join(derived[:5]) + (f" +{len(derived) - 5} more" if len(derived) > 5 else "")
        out.append({
            "group": "other", "key": "closing_derivation_stale", "severity": "warning",
            "label": "Feed-derived stores with no closing written",
            "detail": (f"{len(derived)} store(s) take their daily closing from the {pos} sales feed and "
                      f"had sales in the last {n_days} day(s), but no closing was written for them: "
                      f"{eg}. Nobody at these stores submits a closing, so this is the automatic daily "
                      f"closing not having run, or the sales feed landing without a cash/card split. "
                      f"Check the store's daily closing setting in Store Setup."),
            "count": len(derived), "deep_link": "/storeops/setup/stores",
            "deep_link_label": "Open Store Setup",
        })
    return out


# ── Envelope cash that nobody has closed the loop on (owner 2026-09-07) ──────────────────────────
# Owner, verbatim: *"We need to spend more time to fix the envelope checking issues. This the forth
# month I have no control on envelopes."* The evidence behind this provider, live at the time it was
# written: since 2026-05-01 the org declared 1,666 envelopes worth $595,470.29; 1,474 of them
# ($540,344.38) had NO pickup record at all, and 183 of the 192 that WERE collected had no
# disposition — 9 envelopes reached "deposited" in four months.
#
# None of that was a missing report. `/closing/envelope-report`, `/closing/pickup` and the
# deposit-accountability board all show it on demand. What did not exist, in any of the 49 registered
# attention providers, was anything that TELLS YOU without being asked. Every other blind spot in
# this platform — overdue imports, unmapped stores, stale closings, expiring documents — pushes
# itself into the login popup; outstanding cash did not.
#
# TWO DELIBERATE CHOICES, both learned from the check that should have caught the sibling problem:
#
#   1. cost="cheap", so it runs on EVERY attention call — the login popup included.
#      `closing_stale_stores` next door is correct, enabled and has named the right nine stores all
#      along, but it is cost="heavy", and heavy providers only run under deep=True. The only
#      automatic deep run is the daily control-box check, which had never run. A check that is right
#      and never runs is worth nothing. This one stays cheap on purpose: three date-bounded reads,
#      no per-day loop, no sales scan.
#   2. It nets EEP the same way the pickup screen does (`envelope.approved_expense_totals` /
#      `withdrawal_totals` / `net_row`), so an envelope whose cash was legitimately spent on an
#      approved expense is NOT reported as outstanding. Re-deriving "what is left in the envelope"
#      here would be a second answer to a question `/closing/pickups` already answers, and the two
#      would drift — the exact defect CLAUDE.md's duplicate-check gate exists to stop.
#
# Thresholds are per-org config with a house default (RULE TWO), read from the same
# `storeops.tenants` row as `closing_stale_alert_days`. The columns are OPTIONAL: a deployment that
# has not run the migration adding them falls back to the code defaults and this check still works.
ENVELOPE_UNCOLLECTED_DEFAULT_DAYS = 2      # cash sitting in a store, nobody has collected it
ENVELOPE_UNDISPOSED_DEFAULT_DAYS = 2       # a DM took it; no record of where it went
ENVELOPE_LOOKBACK_DAYS = 60                # how far back to look at all — bounds the scan, always


def _closing_columns():
    """The declared input columns for the drawer — `envelope_report.CLOSING_SELECT`, the one list
    (owner report 2026-12-02). Function-level import keeps this module's import list unchanged."""
    from app.modules.closing import envelope_report as _er
    return _er.CLOSING_SELECT


def _envelope_alert_days(client, org_id):
    """(uncollected_days, undisposed_days). Per-org config > house default. 0 disables that half.

    A read failure returns the DEFAULTS, never "disabled" — a config table that cannot be read must
    not silently switch off a money alarm."""
    unc, und = ENVELOPE_UNCOLLECTED_DEFAULT_DAYS, ENVELOPE_UNDISPOSED_DEFAULT_DAYS
    try:
        rows = (client.schema("storeops").table("tenants")
                .select("envelope_uncollected_alert_days,envelope_undisposed_alert_days")
                .eq("org_id", org_id).limit(1).execute().data) or []
    except Exception:
        return unc, und            # column/table absent (migration not run) → house defaults
    if rows:
        r = rows[0] or {}
        if r.get("envelope_uncollected_alert_days") is not None:
            try:
                unc = int(r["envelope_uncollected_alert_days"])
            except Exception:
                pass
        if r.get("envelope_undisposed_alert_days") is not None:
            try:
                und = int(r["envelope_undisposed_alert_days"])
            except Exception:
                pass
    return unc, und


@register_provider("closing_envelope_outstanding",
                   label="Envelope cash not collected / not accounted for",
                   group="other", cost="cheap")
def _p_closing_envelope_outstanding(client, org_id, ctx):
    """Envelope cash that has gone unclosed: declared but never collected, or collected and never
    dispositioned. Read-only; nets EEP exactly as `/closing/pickups` does."""
    now = ctx.get("now") or _now()
    unc_days, und_days = _envelope_alert_days(client, org_id)
    if unc_days <= 0 and und_days <= 0:
        return []                                       # tenant disabled both halves
    since = (now - timedelta(days=ENVELOPE_LOOKBACK_DAYS)).date().isoformat()
    try:
        rows = (client.schema("commcalc").table("daily_closing")
                # The drawer's INPUT COLUMNS are a fact of `envelope_report`, not of this caller:
                # `CLOSING_SELECT` is the one list, and reading it here instead of spelling a column
                # set by hand is what makes the mig-111 `tenders` JSONB arrive with the row (owner
                # report 2026-12-02 — a column not asked for reads as $0.00 and is indistinguishable
                # from a register that took no cash).
                .select(_closing_columns())
                .eq("org_id", org_id).gte("close_date", since).limit(20000).execute().data) or []
    except Exception:
        return []
    if not rows:
        return []
    try:
        picks = (client.schema("commcalc").table("cash_pickup")
                 .select("close_date,store_code,employee_name,picked_up,disposition")
                 .eq("org_id", org_id).gte("close_date", since).limit(20000).execute().data) or []
    except Exception:
        picks = []
    pick_by = {((p.get("store_code") or ""), (p.get("employee_name") or ""),
                str(p.get("close_date"))): p for p in picks}

    # SAME netting as the pickup screen — an envelope emptied by an approved expense or a recorded
    # withdrawal is not outstanding and must not be reported as if it were. If the EEP module cannot
    # be reached the check still runs on GROSS cash: over-reporting outstanding money is a tolerable
    # failure here, silently under-reporting it is not.
    try:
        from . import envelope as _env
    except Exception:
        _env = None
    exp_by_row, wd_by_row = {}, {}
    if _env is not None:
        days = sorted({str(r.get("close_date")) for r in rows if r.get("close_date")})
        lo, hi = (days[0], days[-1]) if days else (None, None)
        try:
            exp_by_row, _ = _env.approved_expense_totals(client, org_id, date_from=lo, date_to=hi)
            wd_by_row, _ = _env.withdrawal_totals(client, org_id, date_from=lo, date_to=hi)
        except Exception:
            exp_by_row, wd_by_row = {}, {}

    def _num(v):
        try:
            return float(v or 0)
        except Exception:
            return 0.0

    # The org's DECLARED tender axis — the required argument for "how much cash is in this envelope"
    # (§29.15, owner report 2026-12-02). Read ONCE here, not per row: an alert that measured only the
    # built-in cash column would under-report a tenant's second declared register, and silently
    # under-reporting outstanding cash is the failure this provider exists to prevent.
    from app.modules.closing.router import _org_tender_axis as _axis_of
    _axis = _axis_of(client, org_id)

    def _net(r):
        # THE DRAWER, from the one home (owner bug 2026-10-02): this alert used to spell the
        # pre-mig-103 sum itself, which agreed with a mig-103+ row's `t_cash` only because
        # `create_row` zeroes the legacy columns — an invariant nothing held it to.
        from app.modules.closing import envelope_report as _er
        gross = _er.declared_total_cash(r, _axis)
        return _env.net_row(gross, r.get("id"), exp_by_row, wd_by_row) if _env is not None else gross

    unc_cut = (now - timedelta(days=max(unc_days, 0))).date().isoformat()
    und_cut = (now - timedelta(days=max(und_days, 0))).date().isoformat()
    uncollected, undisposed = [], []
    for r in rows:
        day = str(r.get("close_date") or "")
        if not day:
            continue
        cash = _net(r)
        if cash <= 0:
            continue                                    # nothing left in it — not outstanding
        p = pick_by.get(((r.get("store_code") or ""), (r.get("employee_name") or ""), day))
        if not (p and p.get("picked_up")):
            if unc_days > 0 and day <= unc_cut:
                uncollected.append((day, r.get("store_code") or "?", cash))
        elif not (p.get("disposition") or "").strip():
            if und_days > 0 and day <= und_cut:
                undisposed.append((day, r.get("store_code") or "?", cash))

    out = []
    if uncollected:
        total = round(sum(c for _d, _s, c in uncollected), 2)
        oldest = min(d for d, _s, _c in uncollected)
        stores = sorted({s for _d, s, _c in uncollected})
        eg = ", ".join(stores[:5]) + (f" +{len(stores) - 5} more" if len(stores) > 5 else "")
        out.append({
            "group": "other", "key": "closing_envelope_uncollected", "severity": "warning",
            "label": "Envelope cash declared but never collected",
            "detail": (f"{len(uncollected)} envelope(s) worth ${total:,.2f} across {len(stores)} "
                       f"store(s) were declared at closing more than {unc_days} day(s) ago and have "
                       f"no pickup recorded — the cash is still sitting in the store as far as this "
                       f"system knows. Oldest: {oldest}. Stores: {eg}. Amounts are net of approved "
                       f"expenses and withdrawals, the same figure the Cash Pickup screen shows."),
            "count": len(uncollected), "deep_link": "/closing/pickup",
            "deep_link_label": "Open Cash Pickup",
        })
    if undisposed:
        total = round(sum(c for _d, _s, c in undisposed), 2)
        oldest = min(d for d, _s, _c in undisposed)
        stores = sorted({s for _d, s, _c in undisposed})
        eg = ", ".join(stores[:5]) + (f" +{len(stores) - 5} more" if len(stores) > 5 else "")
        out.append({
            "group": "other", "key": "closing_envelope_undisposed", "severity": "warning",
            "label": "Envelope cash collected but not accounted for",
            "detail": (f"{len(undisposed)} envelope(s) worth ${total:,.2f} across {len(stores)} "
                       f"store(s) were marked picked up more than {und_days} day(s) ago but carry no "
                       f"disposition — no deposit, no hand-off, no record of where the money went. "
                       f"Oldest: {oldest}. Stores: {eg}. Record the deposit or the hand-off on the "
                       f"Cash Pickup screen."),
            "count": len(undisposed), "deep_link": "/closing/pickup",
            "deep_link_label": "Open Cash Pickup",
        })
    return out
