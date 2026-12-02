"""Tenant-configurable closing tenders + smart value→tender mapping (migration 111).

Doctrine: an EMPTY config falls back to the hardcoded CANON_TENDERS / _canon_tender that live in
router.py, so a tenant that hasn't opted in behaves byte-for-byte identically. Used by the 3-way
recon, the sales / X-report bucketing, the closing form, and the smart-detect wizard.
"""


def load_tender_config(client, org_id, include_inactive=False):
    """(defs, map_rows) for a tenant. defs = ACTIVE tender field definitions (empty → use hardcoded);
    map_rows = the raw-label→tender rules. `include_inactive=True` is for the settings editor ONLY
    (index §29.9): it must show a switched-off tender so it can be switched back on, and so a resave does
    not silently delete it. Every reader that renders or reconciles money keeps the default."""
    try:
        q = client.schema("commcalc").table("closing_tender_def").select("*").eq("org_id", org_id)
        if not include_inactive:
            q = q.eq("is_active", True)
        defs = q.order("sort_order").execute().data or []
    except Exception:
        defs = []   # table not migrated yet → hardcoded fallback
    try:
        maps = (client.schema("commcalc").table("closing_tender_map").select("*")
                .eq("org_id", org_id).execute().data) or []
    except Exception:
        maps = []
    return defs, maps


def tender_axis(defs, canon_tenders, canon_labels):
    """The recon axis: the tenant's tender keys + labels when defined, else the hardcoded 7.
    Returns (keys, labels, recon_class_by_key, include_in_total_by_key)."""
    if defs:
        keys = [d.get("tender_key") for d in defs if d.get("tender_key")]
        labels = {d.get("tender_key"): (d.get("label") or d.get("tender_key")) for d in defs}
        rclass = {d.get("tender_key"): (d.get("recon_class") or "other") for d in defs}
        intotal = {d.get("tender_key"): bool(d.get("include_in_total", True)) for d in defs}
        return keys, labels, rclass, intotal
    keys = list(canon_tenders)
    labels = dict(canon_labels)
    # The recon classes of the built-in 7 (cash gate = cash; card gate = credit + ext_cc) are
    # DERIVED from STANDARD_DEFS below, not spelled a second time here — the seam the index named
    # under §29.15's predecessor ("tender_axis hardcodes the recon class of the built-in seven, a
    # copy of …") is closed by reading the one list this module already keeps.
    return keys, labels, dict(STANDARD_RECON_CLASS), {k: True for k in keys}


def make_resolver(map_rows, report, hardcoded, axis_keys):
    """f(raw)->tender_key for a given report leg ('x_report'|'sales'). Uses the tenant map (rules for
    this report + 'both'), tested by ascending priority (specific before generic); when no rule matches
    it falls back to `hardcoded` (the built-in _canon_tender). A fallback key not in the tenant's axis
    is dropped (None) so a custom-only tenant doesn't get phantom standard buckets."""
    axis = set(axis_keys or [])
    rules = []
    for r in map_rows:
        rep = (r.get("report") or "both")
        if rep not in (report, "both"):
            continue
        labels = [str(x).strip().lower() for x in (r.get("source_labels") or []) if str(x).strip()]
        if not labels:
            continue
        rules.append((r.get("priority") if r.get("priority") is not None else 100,
                      r.get("tender_key"), (r.get("match_mode") or "substring"), labels))
    rules.sort(key=lambda x: x[0])

    def resolve(raw):
        t = (raw or "").strip().lower()
        if not t:
            return None
        for _pri, key, mode, labels in rules:
            if mode == "exact":
                if t in labels:
                    return key
            elif any(lab in t for lab in labels):
                return key
        fb = hardcoded(raw)                     # built-in substring rules
        if fb is None:
            return None
        return fb if fb in axis else None       # only keep a fallback that exists on this tenant's axis

    return resolve


def suggest_for_labels(raw_labels, keys, labels, hardcoded):
    """Smart suggestion per distinct raw POS label → the best tender on the tenant's axis + confidence
    ('exact' = a built-in rule matched an axis tender, 'fuzzy' = label/key token overlap, '' = none).
    Mirrors column_mapping.suggest's confidence tiers so the wizard can colour the dropdowns."""
    axis = set(keys or [])
    tokens = {k: (str(labels.get(k) or k) + " " + str(k)).lower().replace("_", " ") for k in keys}
    out = []
    for raw in raw_labels:
        r = str(raw or "").strip()
        if not r:
            continue
        suggested, conf = "", ""
        fb = hardcoded(r)
        if fb and fb in axis:
            suggested, conf = fb, "exact"
        else:
            low = r.lower()
            for k in keys:
                toks = [w for w in tokens[k].split() if len(w) > 2]
                if any(w in low or low in w for w in toks):
                    suggested, conf = k, "fuzzy"
                    break
        out.append({"raw_label": r, "suggested_tender": suggested, "confidence": conf})
    return out


# The 7 built-in tenders as seedable definitions (recon_class drives the cash/credit gate + 2-way recon).
STANDARD_DEFS = [
    ("cash", "Cash", "cash", True), ("credit", "Credit", "card", True),
    ("ext_cc", "External Credit Card", "card", True), ("gift", "Gift Card", "other", True),
    ("store_acct", "Store Account", "other", True), ("zelle", "Zelle / CashApp", "other", True),
    ("acima", "ACIMA (lease)", "other", True),
]


# THE HOUSE POLICY for the built-in seven, derived from the list above rather than written twice.
# A recon class for `cash` / `credit` / `ext_cc` is a POLICY (which gate the money answers to), not a
# tenant's vocabulary, so a house default is right here — the 2026-10-30 directive bans a house
# default only where it stands in for a tenant's OWN words, which is what the custom tender keys are.
STANDARD_RECON_CLASS = {k: c for (k, _l, c, _t) in STANDARD_DEFS}
STANDARD_TENDER_KEYS = tuple(k for (k, _l, _c, _t) in STANDARD_DEFS)


# ── Step-2 sample-file leg detection (2026-07-15 fix) ───────────────────────────────────────────
# BUG: the tender-config wizard's "upload a sample" always dumped every distinct value into the SALES
# leg — a tenant with no ingested X-report data (e.g. a new/incompletely-onboarded tenant like Luxelink)
# had NO way to map the x_report leg at all, since x_labels could only ever come from already-ingested
# commcalc.pos_tender_summary rows. Fixed by making Step 2 leg-aware: classify the uploaded sample by
# its OWN column shape (reusing the real X-Report importer's signature) instead of assuming 'sales'.
_SALES_SIG = {"salesperson", "trans id"}          # mirrors commcalc.router.SIGNATURES['sales']
_XR_STORE_K = {"store", "location", "store_name", "storename", "site", "register"}
_XR_TENDER_K = {"tender_type", "tender type", "tender", "payment_type", "payment type",
                "payment", "type", "media"}
_XR_AMT_K = {"amount", "total", "value", "net", "net amount", "amt"}


def classify_sample_file(content: bytes, filename: str, leg: str = "auto"):
    """Classify an uploaded tender-config sample as the 'sales' leg or the 'x_report' leg and pull the
    distinct raw tender values out of it, so Step 2's "Upload a sample" can populate EITHER leg — not
    just sales.

    Detection tiers (checked in order for leg='auto'; an explicit leg skips straight to its own tier
    but still degrades sanely if the file doesn't actually match):
      1. The REAL B2B Soft X-Report: a multi-sheet workbook, one sheet per store, each holding a
         'Tendered Amounts' matrix. Reuses `commcalc.router._parse_xreport` verbatim (lazy import —
         mirrors the existing commcalc<->closing lazy-import boundary used for `_send_alert` /
         `classify_contract_type`) so a sample is classified EXACTLY the way the real ingest path
         (`POST /commcalc/upload/x_report`) would treat it — same filename date-range validation, same
         'Tender Types'/'Net'/'Refunds|Sub Net' header signature.
      2. The Sales Transaction Details signature (Salesperson + Trans ID columns — mirrors
         commcalc.router.SIGNATURES['sales']) -> 'sales'.
      3. A flat/generic single-sheet X-report export (any POS) — a Tender-ish column PLUS a
         Store-ish or Amount-ish column, and NOT the sales signature -> 'x_report'. Mirrors the
         flexible column names the generic (non-B2B-Soft) X-report importer in commcalc.router
         accepts, kept local here as a detection-only heuristic (not itself an ingest path).
      4. Anything else with a bare 'tender'-named column -> 'sales' (today's original behaviour,
         byte-identical for a plain tender-column file with no X-report signature).

    `leg` ('sales'|'x_report'|'auto') lets the caller force a leg (Step 2's explicit upload buttons);
    an unrecognized value falls back to 'auto'. Returns (detected_leg, {raw_label, ...}, detail_str).
    Raises ValueError only for a genuinely bad file (unreadable, or an X-Report filename covering more
    than one day — the same validation the real ingest enforces)."""
    leg = (leg or "auto").strip().lower()
    if leg not in ("sales", "x_report"):
        leg = "auto"
    fn = filename or ""

    if leg in ("auto", "x_report"):
        try:
            from app.modules.commcalc.router import _parse_xreport  # lazy: avoids a commcalc<->closing cycle
        except Exception:
            _parse_xreport = None
        if _parse_xreport is not None:
            try:
                xr = _parse_xreport(content, fn, fallback_date=None)
            except ValueError:
                raise   # a real X-Report shape with a bad (multi-day) filename range — surface it
            except Exception:
                xr = []
            if xr:
                store_labels = {str(t).strip() for (_s, _d, t, _a) in xr if str(t).strip()}
                stores = {s for (s, _d, _t, _a) in xr}
                return "x_report", store_labels, f"B2B multi-sheet X-Report ({len(stores)} store sheet(s))"

    import pandas as pd
    import io
    try:
        from app.modules.commcalc.router import _xlsx_read   # the ONE tolerant workbook reader (2026-09-20)
        df = (_xlsx_read(content, fn)[0] if fn.lower().endswith((".xlsx", ".xls"))
              else pd.read_csv(io.BytesIO(content)))
    except Exception as e:
        raise ValueError(f"could not read sample file: {e}")
    cols = [str(c).strip() for c in df.columns]
    lcols = {c.lower() for c in cols}
    tcol = next((c for c in cols if "tender" in c.lower()), None)

    is_sales_shape = _SALES_SIG.issubset(lcols)
    is_flat_xreport_shape = (not is_sales_shape) and bool(_XR_TENDER_K & lcols) and \
        bool((_XR_STORE_K | _XR_AMT_K) & lcols)

    if leg == "x_report" or (leg == "auto" and is_flat_xreport_shape):
        if tcol is None:
            tcol = next((c for c in cols if c.lower() in _XR_TENDER_K), None)
        labels = ({str(v).strip() for v in df[tcol].dropna().unique() if str(v).strip()}
                  if tcol is not None else set())
        detail = ("flat X-report-shaped columns" if is_flat_xreport_shape else
                   ("no Tender-like column found" if tcol is None else "explicit X-Report leg"))
        return "x_report", labels, detail

    labels = ({str(v).strip() for v in df[tcol].dropna().unique() if str(v).strip()}
              if tcol is not None else set())
    detail = ("Sales Transaction Details columns" if is_sales_shape else
               ("Tender column (no X-report signature)" if tcol is not None else "no Tender column found"))
    return "sales", labels, detail


def db_sales_tender_labels(client, org_id):
    """Distinct raw Tender Type values already ingested for the SALES leg, org-scoped. UNIONs
    commcalc.raw_sales (the monthly authoritative upload) with commcalc.daily_sales_feed (mig 047, the
    daily B2B email feed a feed-only tenant like Luxelink relies on) — previously read raw_sales ONLY,
    so a tenant whose sales live solely in the daily feed got an empty sales leg with nothing to map.
    Each table read is independently guarded so one failing/un-migrated table doesn't blank the other."""
    labels = set()
    for table in ("raw_sales", "daily_sales_feed"):
        try:
            rows = (client.schema("commcalc").table(table).select("tender_type")
                    .eq("org_id", org_id).limit(20000).execute().data) or []
            labels |= {str(r.get("tender_type")).strip() for r in rows if str(r.get("tender_type") or "").strip()}
        except Exception:
            pass
    return labels


# ── WHICH DECLARED MONEY IS CASH, AND WHICH IS CARD (owner report 2026-12-02) ────────────────────
#
# Owner, verbatim: *"the total cash should be the total for pos a and pos b"* … *"it should still
# show the pos a and pos b separately for accounting and dm verification purposes"*.
#
# THE CLASS, named rather than the instance. The instance was NY LOGISTICS: a store-day showed
# "Total store cash $53.00" while the Custom tenders cell beside it read "Cash POS B: $96.00" —
# $149.00 in the drawer, $53.00 on the total. The GENERAL fact that was wrong is not "POS B is
# missing": it is that **"which of a row's declared amounts is cash" was answered from a FIXED list
# of seven columns, not from the tender axis the tenant declared.** `closing_tender_def` has carried
# `recon_class` since mig 111 and NY LOGISTICS' rows already said `cash_pos_b -> cash` and
# `credit_pos_b -> card` — the declaration was right; every caller had its own copy of the question
# and none of them dereferenced it (the §19.18 class, for the fourth time).
#
# So the money legs of ONE submitted row are answered HERE, beside the declaration, and the callers
# (the close gate at submit, the DM Verify drawer, the envelope's expected cash, the per-store
# totals) READ this instead of adding up columns they chose themselves.
#
# `axis` is a REQUIRED argument (owner directive 2026-10-30): a caller that has not asked the org
# which tenders it declared must not be able to answer this question, and a declared amount on a key
# the org has NOT declared is reported as `unclassified` — never silently added to a leg and never
# silently dropped.
RECON_CLASSES = ("cash", "card", "other")

# The built-in seven live in their own physical columns; everything a tenant declares beyond them
# lives in the `commcalc.daily_closing.tenders` JSONB (mig 111 — see `create_row`).
CUSTOM_TENDER_COLUMN = "tenders"


def declared_axis(defs, canon_tenders, canon_labels):
    """The tenant's tender axis as ONE value a money reader can carry: keys, labels, recon_class,
    include_in_total — and whether any of it was DECLARED at all.

    Built by `tender_axis` above (the one home for the declared-or-house axis), never a second copy
    of the fallback rule, so an un-opted-in tenant keeps behaving byte-for-byte as it does today."""
    keys, labels, rclass, intotal = tender_axis(defs, canon_tenders, canon_labels)
    # A PARTIAL declaration (a tenant that declared one custom tender and said nothing about the
    # built-in seven) must not turn the house POLICY columns into unclassified money: `create_row`
    # always writes those seven, so reading a populated `t_cash` as "not declared as cash" would
    # hide real money from the cash gate — a worse defect than the one §29.15 fixes. The tenant's own
    # row always wins; this only fills a key the declaration is SILENT about.
    _rclass = dict(STANDARD_RECON_CLASS)
    _rclass.update({k: v for k, v in rclass.items() if v})
    _intotal = {k: True for k in STANDARD_TENDER_KEYS}
    _intotal.update(intotal)
    _labels = {k: l for (k, l, _c, _t) in STANDARD_DEFS}
    _labels.update(dict(canon_labels or {}))
    _labels.update({k: v for k, v in labels.items() if v})
    return {"keys": list(keys) + [k for k in STANDARD_TENDER_KEYS if k not in keys],
            "labels": _labels, "recon_class": _rclass,
            "include_in_total": _intotal, "declared": bool(defs)}


def declared_legs(standard_amounts, custom_amounts, axis):
    """PURE. THE one answer to "which of this row's declared money is cash, which is card".

    `standard_amounts` — the era-robust amounts for the built-in seven
      (`envelope_report.standard_tender_amounts`, the one home for the two column eras).
    `custom_amounts`   — the row's `tenders` JSONB (anything the tenant declared beyond the seven).
    `axis`             — REQUIRED, from `declared_axis`. No default: see the note above.

    Returns, every figure rounded to the cent:
      {"cash": t, "card": t, "other": t,
       "parts": {"cash": [{"key","label","amount"}, …], "card": […], "other": […]},
       "excluded":     [parts the tenant declared with include_in_total = false and a non-zero amount],
       "unclassified": [parts carrying money on a key the org has NOT declared]}

    A part is listed in `parts` only when its amount is non-zero, so the breakdown a surface shows is
    the registers that actually took money that day. The leg TOTALS are the sum of those parts.
    """
    if axis is None:
        raise TypeError("declared_legs needs the org's tender axis (tender_config.declared_axis); "
                        "a caller that has not asked the org cannot answer which tenders are cash")
    rclass = axis.get("recon_class") or {}
    labels = axis.get("labels") or {}
    intotal = axis.get("include_in_total") or {}
    legs = {c: 0.0 for c in RECON_CLASSES}
    parts = {c: [] for c in RECON_CLASSES}
    excluded, unclassified = [], []
    amounts = dict(standard_amounts or {})
    for k, v in (custom_amounts or {}).items():
        if k in amounts:          # a JSONB key shadowing a physical column would double-count
            continue
        amounts[k] = v
    for key, raw in amounts.items():
        amt = round(_amt(raw), 2)
        part = {"key": key, "label": labels.get(key) or key, "amount": amt}
        cls = rclass.get(key)
        if cls not in RECON_CLASSES:
            if amt:
                unclassified.append(part)
            continue
        if not intotal.get(key, True):
            if amt:
                excluded.append(part)
            continue
        legs[cls] = round(legs[cls] + amt, 2)
        if amt:
            parts[cls].append(part)
    for c in RECON_CLASSES:
        parts[c].sort(key=lambda p: (axis.get("keys").index(p["key"])
                                     if p["key"] in (axis.get("keys") or []) else 99, p["key"]))
    out = {c: legs[c] for c in RECON_CLASSES}
    out.update({"parts": parts, "excluded": excluded, "unclassified": unclassified})
    return out


def legs_label(parts):
    """"A $53.00 · B $96.00" — the per-register sub-line beside a leg total, for accounting and DM
    verification (owner 2026-12-02). Empty string when the leg has no non-zero part, and never shown
    for a single part (the total already IS that figure)."""
    ps = [p for p in (parts or []) if p.get("amount")]
    if len(ps) < 2:
        return ""
    return " · ".join(f"{p['label']} ${p['amount']:,.2f}" for p in ps)


def _amt(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0
