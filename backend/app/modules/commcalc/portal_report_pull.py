"""THE ONE HOME for "reach a report on a portal we are logged into, export it, and land it".

THE CLASS THIS MODULE IS THE ONE HOME FOR (index §COMMCALC-07)
--------------------------------------------------------------
Pulling a report from a portal is six steps, and only the last two are about the FEED: resolve the
window of days, reach the report, press its export control, read the download, parse it, store it.
The first four are the same for every portal on earth. They were nevertheless written INSIDE
`merchant_portal_sweep.py`, bound to card settlement by three hard-coded calls — the descriptor
lookup, the normalizer and the lander. So a second feed on the same portal mechanism (the owner's
UPS Store POS report, 2026-10-12) could only be built by copying that file and changing those three
calls, which is a second copy of the navigation, the calibration ladder, the honest-failure wording
and the cold-session restore. Four facts, duplicated, drifting from the day they were written.

The INSTANCE was "the UPS Store report has no puller". The CLASS is that **the pull loop and the
feed were one lump**, so a new feed meant a new loop. This module is the loop, exactly once; a feed
is an ADAPTER it calls. Nothing here knows what a card brand, a settlement role or a declared
category is, and nothing here names a vendor.

THE ADAPTER CONTRACT — four functions, no classes, no inheritance
-----------------------------------------------------------------
A feed adapter is a MODULE exposing the names in `REQUIRED`:

    connector_keys()                              -> tuple of data_source.processor values it serves
    portal_descriptor(connector)                  -> dict | None (needs `base_url`; may carry
                                                     `date_window_days`, `session_ttl_hours`)
    report_specs(connector, enabled_keys,
                 src_row=None)                    -> tuple of {key, label, nav, export, grain, ...}
    ingest_report(client, org_id, src_row,
                  connector, spec, payload, name) -> the per-report result dict

An adapter MAY also expose `setup_hint(src_row) -> str`, which this loop appends when the source has
declared no report — so a connector nobody has configured yet reads as unconfigured rather than as a
pull that failed. `ADAPTER_MODULES` is the registry. A connector key is never spelled here: each adapter is ASKED
which ones it serves, so the merchant keys keep living in `merchant_portals.PORTAL_KEYS` and the
POS-report key in its own module. Adding a feed is one entry in that tuple plus a
`router._SOURCE_SCRAPERS` registration — no branch in this file, and no second pull loop.

WHAT IS PROVEN AND WHAT IS CALIBRATED. Unchanged from the posture
`merchant_portal_sweep` established and stated: the PARSER is provable without the portal and is
proven by each adapter's own harness; a portal's exact DOM is not, so a report is reached by the
per-source CALIBRATION an operator captures once on the live screencast, then the adapter's visible
TEXT hints, and when neither reaches it the pull returns a NAMED, actionable failure rather than
silently delivering zero rows. A zero-row pull is never a green tick.

Proof: `backend/harness_portal_report_pull.py`. It drives the whole loop against a fake page and a
fake adapter — no browser, no database, no network.
"""
import csv
import io
import os
import re
import tempfile
from datetime import date, datetime, timedelta, timezone

from app.modules.commcalc import url_guard as _url_guard

DEFAULT_WINDOW_DAYS = 7
MAX_WINDOW_DAYS = 45          # a daily pull that re-fetches months is how a portal starts rate-limiting
_DOWNLOAD_TIMEOUT_MS = 120000

# The feed adapters, by module path. Each MUST expose every name in REQUIRED (the harness fails the
# build otherwise). Order is the resolution order; a connector key belongs to exactly one adapter.
ADAPTER_MODULES = (
    "app.modules.commcalc.merchant_portal_sweep",     # card settlement + funding (mig 955)
    "app.modules.commcalc.pos_report_sweep",          # the POS report of declared categories (mig 1078)
    "app.modules.commcalc.supplier_invoice_sweep",    # what a supplier billed us (§COMMCALC-36)
    "app.modules.commcalc.processor_backoffice_sweep",  # a processor's per-store back office (§COMMCALC-59)
    "app.modules.commcalc.trade_in_return_sweep",     # the devices a trade-in owes back (§COMMCALC-108)
)

REQUIRED = ("connector_keys", "portal_descriptor", "report_specs", "ingest_report")


class PortalPullError(Exception):
    """A named, operator-actionable portal failure. Never carries a credential."""


def _backfill():
    """The backfill one home, or None. Imported lazily because it dereferences THIS module's ceiling —
    a module-level import either way would be a cycle, and a copy of that ceiling would be a drift."""
    try:
        from app.modules.commcalc import portal_backfill as bf
        return bf
    except Exception:
        return None


def _vp():
    """Lazy import of the shared browser driver (keeps Playwright import cost off module load)."""
    from app.modules.commcalc import vidapay_sweep as vp
    return vp


# ── adapter resolution ───────────────────────────────────────────────────────────────────────────
def _load(path):
    import importlib
    try:
        return importlib.import_module(path)
    except Exception:
        return None


def adapters():
    """Every importable adapter module that satisfies the contract, in registry order."""
    out = []
    for path in ADAPTER_MODULES:
        mod = _load(path)
        if mod and all(callable(getattr(mod, n, None)) for n in REQUIRED):
            out.append(mod)
    return out


def connector(value):
    """Normalized `data_source.processor`. Case/space/dash tolerant, exactly as merchant_portals did."""
    return str(value or "").strip().lower().replace(" ", "_").replace("-", "_")


def report_key(item):
    """THE key of one declared report, whichever shape it was declared in. PURE.

    One home, because the declaration is read in several places — to build the specs, to filter them,
    to find a report's calibration entry, and (since §COMMCALC-48.13) to ask whether a report is
    asked for at all. Two spellings of "which report is this" is how every declared report once
    filtered itself out (§COMMCALC-39).

    It lives HERE rather than in an adapter because this module is the one both the pull loop and
    every adapter can see: `pos_report_sweep.spec_key` dereferences it and keeps its own name, so no
    caller changed. Deliberately NOT `connector()` — that normalizes a `data_source.processor`, a
    different fact that happens to need the same spelling rules, and folding the two together would
    make a change to one silently change the other."""
    if isinstance(item, dict):
        raw = item.get("key")
    elif isinstance(item, str):
        raw = item
    else:
        return ""
    return str(raw or "").strip().lower().replace(" ", "_").replace("-", "_")


def declared_report(src_row, key):
    """The DECLARED item for one report key, or {} — `data_source.portal_reports` is the column that
    answers "which reports", so a fact about whether a report is wanted is read from there and not
    from the calibration column that answers "how to run one". PURE."""
    want = report_key(key)
    if not want:
        return {}
    declared = (src_row or {}).get("portal_reports") or []
    if isinstance(declared, dict):
        declared = [declared]
    for item in declared:
        if report_key(item) == want:
            return dict(item) if isinstance(item, dict) else {"key": want}
    return {}


def report_requested(src_row, key):
    """Does the tenant want this report PULLED? DECLARED per report, absence meaning yes.

    NOT DERIVED, and the contrast with `is_per_day` is the point. "Run this once per day" follows
    from the declaration — a report whose filters mention `{date}` IS a per-day report — so a flag
    beside it could only disagree with it. "We need this report" follows from nothing in the
    declaration: a store may have fifteen reports declared, with their menu words and line maps
    worth keeping, and want two of them pulled. Deriving it from completeness was considered and
    rejected — it would stop pulling a report that works today the moment a field was cleared.

    Absence is YES so that every declaration written before this field existed pulls exactly what it
    pulled before."""
    item = declared_report(src_row, key)
    if PULL_FIELD not in item:
        return True
    return bool(item.get(PULL_FIELD))


def adapter_for(processor):
    """The adapter that serves this connector, or None. Asking each adapter which keys it serves is
    what keeps the keys in ONE place per feed — this module re-spells none of them."""
    key = connector(processor)
    if not key:
        return None
    for mod in adapters():
        try:
            if key in tuple(mod.connector_keys() or ()):
                return mod
        except Exception:
            continue
    return None


def is_pullable(processor):
    return adapter_for(processor) is not None


def descriptor(processor):
    mod = adapter_for(processor)
    if not mod:
        return None
    try:
        return mod.portal_descriptor(connector(processor))
    except Exception:
        return None


# ── pure helpers ─────────────────────────────────────────────────────────────────────────────────
def window_days(src_row, processor):
    """How many days back one pull re-fetches. Per-source config first, then the feed's house default,
    clamped to MAX_WINDOW_DAYS. Portals restate recent days (a correction, a late batch), so a daily
    pull deliberately re-fetches a few days and the upsert restates them in place."""
    for v in (((src_row or {}).get("portal_window_days")),
              ((descriptor(processor) or {}).get("date_window_days"))):
        try:
            n = int(v)
        except (TypeError, ValueError):
            continue
        if n > 0:
            return min(n, MAX_WINDOW_DAYS)
    return DEFAULT_WINDOW_DAYS


def date_range(src_row, processor, today=None):
    """(from_iso, to_iso) for a pull. Ends YESTERDAY by default: a business day is not final until it
    closes, so pulling today's partial figures would hand a recon a number that changes under it."""
    t = today or date.today()
    if isinstance(t, datetime):
        t = t.date()
    end = t - timedelta(days=1)
    start = end - timedelta(days=max(0, window_days(src_row, processor) - 1))
    return start.isoformat(), end.isoformat()


def read_table(payload, filename="", header_score=None):
    """Report payload → list-of-lists (header row first). PURE.

    Accepts CSV/TSV text or bytes (what every portal here exports), an already-parsed list of lists,
    a WORKBOOK (.xlsx/.xls bytes → the platform's one tolerant workbook reader,
    `xlsx_tolerant.read_rows`) AND a PDF (→ `pdf_table.read_rows`, the one home for a PDF's ruled
    table). This function's job is to never let an encoding, a delimiter quirk or a container format
    become a parsing bug that reaches money.

    THE WORKBOOK BRANCH IS HERE AND NOT AT EACH CALL SITE (§COMMCALC-07.7). This docstring used to
    say XLSX was "delegated to the call site" — and NO call site did it, so an .xlsx report (what a
    back-office portal emails) decoded as latin-1 and raised `_csv.Error` out of the csv reader: an
    uncaught 500 on the upload door and a swallowed failure in the sweep. "Which container is this
    payload in" is one question with one answer for every adapter, so it is answered once, here,
    where every adapter already asks for its table.

    `header_score(row) -> int` is how a FEED says which row is the real header: portals commonly
    print a title/date banner above it, and "how many cells look like my columns" is the only
    reliable test. It is the feed's own synonym table, passed in rather than imported, so this module
    stays ignorant of any feed's vocabulary. Omitted ⇒ the first row is the header.
    """
    if payload is None:
        return []
    if isinstance(payload, (list, tuple)):
        return [list(r) for r in payload]
    if isinstance(payload, (bytes, bytearray)):
        # BOUNDED HERE TOO, not only in each container's reader (security pass 2026-12-03, §CORE-67).
        # This is the one place every adapter asks for its table, so it is the one place that can
        # refuse a payload whose CONTAINER is irrelevant — a 200 MB CSV costs the same as a 200 MB
        # workbook. The ceiling is dereferenced from `app/core/body_limit`, never declared here, and
        # the sentence is that module's own so a person reads the same words at every door.
        from app.core import body_limit as _bounds
        _cap = _bounds.max_payload_bytes()
        if _cap and len(payload) > _cap:
            raise ValueError(_bounds.too_large_note("report file", len(payload), _cap))
        # BY SIGNATURE, never by filename — see `xlsx_tolerant.looks_like_workbook`. A workbook's
        # bytes decode "successfully" as latin-1, so the text path below cannot be trusted to notice.
        from app.modules.commcalc import pdf_table as _pdf
        from app.modules.commcalc import xlsx_tolerant as _xl
        if _xl.looks_like_workbook(bytes(payload)):
            return _header_first(_xl.read_rows(bytes(payload)), header_score)
        if _pdf.looks_like_pdf(bytes(payload)):
            return _header_first(_pdf.read_rows(bytes(payload)), header_score)
    if isinstance(payload, bytes):
        for enc in ("utf-8-sig", "utf-8", "latin-1"):
            try:
                payload = payload.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            return []
    text = str(payload).lstrip("﻿")
    if not text.strip():
        return []
    sample = "\n".join(text.splitlines()[:5])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = "\t" if (filename or "").lower().endswith((".tsv", ".txt")) and "\t" in sample else ","
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim)]
    return _header_first(rows, header_score)


def _header_first(rows, header_score=None) -> list:
    """Drop whatever a portal printed ABOVE the real header row. ONE copy of that rule, because both
    containers need it and a workbook carries the same banner the CSV export does."""
    rows = [list(r) for r in (rows or [])]
    if header_score is None:
        return rows
    for i, r in enumerate(rows[:12]):
        try:
            if int(header_score(r) or 0) >= 2:
                return rows[i:]
        except Exception:
            continue
    return rows


# ── browser navigation (calibration-first, hints-second, honest failure third) ───────────────────
def calibrated(src_row, report_key, field):
    cal = ((src_row or {}).get("portal_calibration") or {}).get(report_key) or {}
    v = cal.get(field) if isinstance(cal, dict) else None
    return v if isinstance(v, str) and v.strip() else None


def click_text(page, words, timeout_ms=15000):
    """Click the first VISIBLE control whose text matches any of `words`. Mirrors epay_sweep's
    _click_visible (portal grids render hidden duplicate controls too — a bare text= selector clicks
    the first node, often an invisible one, and the report silently never runs)."""
    waited = 0
    while waited <= timeout_ms:
        for w in words:
            try:
                loc = page.get_by_text(w, exact=False)
                for i in range(min(loc.count(), 12)):
                    el = loc.nth(i)
                    try:
                        if el.is_visible():
                            el.click()
                            return w
                    except Exception:
                        continue
            except Exception:
                continue
        try:
            page.wait_for_timeout(500)
        except Exception:
            return None
        waited += 500
    return None


# ── the report's own FILTERS, declared (index §COMMCALC-37) ──────────────────────────────────────
# Owner, 2026-10-27, asked for fourteen UPS Store reports "by the day with all regular filters we have
# been using", Item Sales "in detail and pulled for every item". The loop reached a report and pressed
# Export — it never set a date, a class, a category or a detail toggle, and never pressed Run. So it
# exported whatever that page happened to default to.
#
# THE CLASS: a report is not identified by its PAGE, it is identified by its page AND the parameters it
# was run with. Exporting the page's default silently answers a different question from the one asked,
# and the row that lands carries no sign of it — the defect a recon would inherit without ever seeing.
# So: the parameters are DECLARED per report (config, never code — RULE TWO), and a report whose
# declared parameters could not be applied is NOT exported. Refusing is the honest outcome; an
# unfiltered export is not.
#: The declared "pull this report" field on a `portal_reports` item. Spelled ONCE (§COMMCALC-48.13).
#: How many report names one status sentence spells out before it says "and N more". The COUNT is
#: always stated, so a longer list can never read as a shorter failure.
_NAMES_SHOWN = 4

PULL_FIELD = "pull"

PARAM_KINDS = ("fill", "select", "check", "uncheck", "click")
# A declared value may name the day the run covers. Spelled once, here, and substituted by
# `resolve_param_value` — the only place a date becomes a form value.
DATE_TOKENS = ("{date}", "{date_from}", "{date_to}")


def report_params(src_row, report_key):
    """THE declared "what must be set on this report's page before exporting", as a tuple of
    normalized steps. Read from `portal_calibration[<report_key>]["params"]`.

    Each step is {selector, kind, value, label}. PURE and it never raises: a malformed entry is
    DROPPED rather than guessed at, because a half-understood filter is how the wrong figures land.
    An entry dropped here simply is not declared — it can never become an unannounced default,
    since `apply_report_params` refuses on anything it was asked for and could not set."""
    cal = ((src_row or {}).get("portal_calibration") or {}).get(report_key) or {}
    raw = cal.get("params") if isinstance(cal, dict) else None
    if isinstance(raw, dict):
        raw = [raw]
    out = []
    for item in (raw or []):
        if not isinstance(item, dict):
            continue
        sel = str(item.get("selector") or "").strip()
        kind = str(item.get("kind") or "fill").strip().lower()
        if not sel or kind not in PARAM_KINDS:
            continue
        val = item.get("value")
        out.append({"selector": sel, "kind": kind,
                    "value": None if val is None else str(val),
                    "label": str(item.get("label") or sel)[:80]})
    return tuple(out)


def resolve_param_value(value, day=None, d_from=None, d_to=None):
    """A declared value with its date tokens filled in. PURE. A token with nothing to put in it is
    left standing, so `apply_report_params` sets a visibly wrong value rather than a plausible one —
    which the operator sees, instead of a silently shifted date."""
    if value is None:
        return None
    out = str(value)
    for tok, repl in (("{date}", day), ("{date_from}", d_from), ("{date_to}", d_to)):
        if repl is not None:
            out = out.replace(tok, str(repl))
    return out


def is_per_day(src_row, report_key):
    """Does this report run once PER DAY? DERIVED, never a second switch: a report whose declared
    parameters reference `{date}` is by definition a per-day report, and one that does not is not.
    A flag beside the declaration could disagree with it; this cannot."""
    for step in report_params(src_row, report_key):
        if "{date}" in str(step.get("value") or ""):
            return True
    return False


def pull_days(d_from, d_to, limit=MAX_WINDOW_DAYS):
    """THE days one per-day report covers, oldest first. PURE. Bounded by the same ceiling the window
    already has, so a mis-declared range can never become a month of portal requests."""
    try:
        a = date.fromisoformat(str(d_from))
        b = date.fromisoformat(str(d_to))
    except (TypeError, ValueError):
        return ()
    if b < a:
        return ()
    out, cur = [], a
    while cur <= b and len(out) < max(1, int(limit)):
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return tuple(out)


PARAM_TIMEOUT_MS = 20000


def failure_reason(exc, limit=140):
    """THE one-line reason a browser action failed, in ONE home. PURE.

    A Playwright error is a paragraph: a first line that says what went wrong, then a `Call log:`
    transcript of everything it waited for. Only the first line is the answer, and the rest buries it.

    WHY THIS EXISTS. `apply_report_params` used to append the step's LABEL alone, so a pull that
    could not set a filter reported `could not set Date` and threw the reason away — and "the box is
    not on the page", "the box will not accept typed text" and "the dropdown has no such option" are
    three different fixes wearing one sentence. Measured on NY LOGISTICS 2026-12-07: a pull reached
    the report, could not set its one date box, and nobody could tell which of the three it was. The
    class is §CORE-17.3i, absence reported without its reason.
    """
    text = str(exc or "").strip()
    if not text:
        return type(exc).__name__ if exc is not None else "no reason given"
    for line in text.splitlines():
        line = line.strip()
        if line and not line.lower().startswith("call log"):
            return line[:limit]
    return text[:limit]


# Setting a control's value the way a WIDGET does, for the boxes that refuse to be typed into.
#
# WHY THIS EXISTS. A report date box backed by a calendar picker is `readonly`: the widget writes the
# value, the operator never types it. Playwright's `fill` is right to refuse a readonly input — it is
# protecting us from pretending a human typed something a human could not — but the form still POSTs
# `value`, and a calendar's own click does exactly what this does. So a readonly box is not "a filter
# we cannot set"; it is a filter set through the widget's door instead of the keyboard's.
#
# It is a FALLBACK, never the first move: `fill` is tried first on every control, so a normal box is
# driven exactly as before and nothing here can mask a selector that does not match. And it answers
# with a REASON rather than a boolean, so a box that cannot be set this way either still names why.
_SET_VALUE_JS = r"""([sel, val]) => {
  let el = null;
  try { el = document.querySelector(sel); } catch (e) { return 'the selector is not valid CSS'; }
  if (!el) return 'nothing on the page matches this selector';
  if (el.disabled) return 'the control is disabled';
  try { el.focus(); } catch (e) { /* a focus a page refuses is not the answer */ }
  el.value = val;
  el.dispatchEvent(new Event('input', {bubbles: true}));
  el.dispatchEvent(new Event('change', {bubbles: true}));
  try { el.blur(); } catch (e) { /* same */ }
  return (String(el.value) === String(val))
    ? '' : 'the control did not keep the value it was given';
}"""


def set_control_value(page, sel, val):
    """Set one control's value through the page, as a calendar widget would. Returns "" when the
    control now holds the value, else the one-line reason it does not. Never raises."""
    try:
        why = page.evaluate(_SET_VALUE_JS, [sel, "" if val is None else str(val)])
    except Exception as e:                      # noqa: BLE001 — a page that will not answer IS the reason
        return failure_reason(e)
    return str(why or "")


def apply_report_params(page, steps, day=None, d_from=None, d_to=None):
    """Set every declared parameter on the report's page. Returns, for each parameter that could NOT
    be set, the operator's own label for it AND the reason — `Date (nothing on the page matches this
    selector)` — because the label alone names three different fixes.

    Never raises — a Playwright failure IS the "could not set" answer. The caller refuses to export
    when anything comes back, which is the whole point: the filters were asked for, so a report
    exported without them is the wrong report.
    """
    failed = []
    for step in (steps or ()):
        why = _apply_one_param(page, step, day, d_from, d_to)
        if why:
            failed.append("%s (%s)" % (step["label"], why))
    return failed


def _apply_one_param(page, step, day=None, d_from=None, d_to=None):
    """One declared parameter: "" when it is set, else the one-line reason it is not. Never raises."""
    sel, kind = step["selector"], step["kind"]
    val = resolve_param_value(step.get("value"), day, d_from, d_to)
    try:
        if kind == "fill":
            page.fill(sel, "" if val is None else val, timeout=PARAM_TIMEOUT_MS)
        elif kind == "select":
            page.select_option(sel, val, timeout=PARAM_TIMEOUT_MS)
        elif kind == "check":
            page.check(sel, timeout=PARAM_TIMEOUT_MS)
        elif kind == "uncheck":
            page.uncheck(sel, timeout=PARAM_TIMEOUT_MS)
        else:
            page.click(sel, timeout=PARAM_TIMEOUT_MS)
        return ""
    except Exception as e:                      # noqa: BLE001 — the failure is the answer, not an error
        typed = failure_reason(e)
    if kind != "fill":
        return typed
    # A readonly, calendar-backed box refuses the keyboard and accepts the widget's door. Only a
    # value-setting verb gets this: a dropdown, a tick box or a button that would not respond is a
    # different fact, and pretending otherwise is how a wrong report gets exported.
    widget = set_control_value(page, sel, val)
    if not widget:
        return ""
    return "%s; and %s" % (typed, widget)


def run_report(page, src_row, report_key):
    """Press the report's declared Run control, if it has one. A portal that renders on Run exports
    the PREVIOUS run's grid without this — the stalest possible way to be wrong. Best-effort by
    design: a report with nothing declared here is one that needs no Run press."""
    vp = _vp()
    sel = calibrated(src_row, report_key, "run_selector")
    if not sel:
        return True
    try:
        page.click(sel, timeout=30000)
    except Exception:
        return False
    try:
        vp._wait_settle(page)
    except Exception:
        pass
    return True


# ── READING A REPORT PAGE'S OWN CONTROLS (the calibration capture) ───────────────────────────────
# WHY THIS EXISTS. §COMMCALC-37 made a report's filters DECLARED, and refuses to export a report whose
# declared filters could not be set. That is right, and it moved the whole problem onto one question:
# where does the declaration come from? Not from guessing. The owner's portal is ASP.NET WebForms, so a
# date box's real id is `ctl00_ContentPlaceHolder1_txtFromDate`, not `#DateFrom` — a guessed selector
# makes the report refuse to export (correctly) and leaves nobody knowing which guess was wrong.
#
# So the declaration is written from what the page ACTUALLY SAYS. This reads a report page's own form
# controls through the already-authenticated session, with the label printed beside each one, and
# SUGGESTS the declaration an operator confirms. It is one pass per report, permanent, and it is what
# makes the next tenant of the same kind a config row rather than a setup job.
#
# IT SUGGESTS AND NEVER WRITES. Nothing here touches `portal_calibration`: a capture is evidence about
# a page, not a decision about a tenant's config, and a capture that silently rewrote a working
# declaration would be the worst kind of helpful.

# The label words that identify a control's PURPOSE, house defaults, longest-first. A tenant whose page
# words it differently declares `portal_calibration.control_words` (RULE TWO) — no portal's wording,
# and no vendor, lives in this file.
CONTROL_WORDS = {
    "date_from": ("from date", "start date", "begin date", "date from", "beginning", "from", "start"),
    "date_to": ("to date", "end date", "thru date", "through date", "date to", "ending", "to", "end"),
    "date": ("business date", "report date", "as of date", "date"),
    "detail": ("detail", "show detail", "itemized", "every item", "all items", "line detail",
               "expand"),
    "run": ("run report", "run", "generate", "view report", "submit", "display", "refresh", "go"),
    "export": ("export", "download", "csv", "excel", "save as"),
}

# Which HTML control kind becomes which declared verb. A control kind we have no verb for is REPORTED,
# never mapped to the nearest-looking verb — the suggestion is meant to be confirmable, and a wrong
# verb is harder to spot than a missing one.
_KIND_FOR = {"text": "fill", "date": "fill", "textarea": "fill", "select": "select",
             "checkbox": "check", "radio": "check", "button": "click", "submit": "click",
             "link": "click"}

# What the page is asked for, in ONE place, so the shape the pure suggester reads is the shape the
# browser produces. Returns a list of plain dicts — no Playwright handles escape this function, which
# is what keeps `suggest_params` provable without a browser.
_CONTROLS_JS = r"""() => {
  const vis = (el) => {
    const r = el.getBoundingClientRect();
    const st = window.getComputedStyle(el);
    return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none';
  };
  const labelFor = (el) => {
    const byFor = el.id ? document.querySelector('label[for="' + el.id + '"]') : null;
    if (byFor && byFor.innerText) return byFor.innerText;
    const wrap = el.closest('label');
    if (wrap && wrap.innerText) return wrap.innerText;
    const cell = el.closest('td');
    if (cell && cell.previousElementSibling && cell.previousElementSibling.innerText) {
      return cell.previousElementSibling.innerText;
    }
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
    if (el.getAttribute('placeholder')) return el.getAttribute('placeholder');
    if (el.getAttribute('title')) return el.getAttribute('title');
    if (el.value && (el.type === 'submit' || el.type === 'button')) return el.value;
    if (el.tagName === 'BUTTON' && el.innerText) return el.innerText;
    if (el.tagName === 'A' && el.innerText) return el.innerText;
    return '';
  };
  const out = [];
  const nodes = document.querySelectorAll(
    'input, select, textarea, button, a[href*="javascript"], a[onclick]');
  for (const el of nodes) {
    if (el.type === 'hidden' || !vis(el)) continue;
    const tag = el.tagName.toLowerCase();
    const kind = tag === 'select' ? 'select'
               : tag === 'textarea' ? 'textarea'
               : tag === 'button' ? 'button'
               : tag === 'a' ? 'link'
               : (el.type || 'text').toLowerCase();
    const opts = tag === 'select'
      ? Array.from(el.options).slice(0, 40).map(o => String(o.text || '').trim())
      : [];
    out.push({id: el.id || '', name: el.getAttribute('name') || '', kind: kind,
              label: String(labelFor(el) || '').replace(/\s+/g, ' ').trim().slice(0, 120),
              options: opts});
    if (out.length >= 300) break;
  }
  return out;
}"""


def read_page_controls(page):
    """The report page's own visible form controls — id, name, kind, the label printed beside it, and a
    dropdown's option words. Never raises: a page that will not answer returns no controls, which reads
    as "nothing captured" rather than as an empty page."""
    try:
        got = page.evaluate(_CONTROLS_JS)
    except Exception:
        return []
    out = []
    for c in (got or []):
        if not isinstance(c, dict):
            continue
        out.append({"id": str(c.get("id") or ""), "name": str(c.get("name") or ""),
                    "kind": str(c.get("kind") or "").lower(),
                    "label": str(c.get("label") or "")[:120],
                    "options": [str(o) for o in (c.get("options") or [])][:40]})
    return out


def control_selector(control):
    """THE selector a declaration should use for one control. PURE.

    `#id` when the control has an id, else `[name="…"]`. Both are escaped for the CSS that ASP.NET
    actually produces: WebForms ids contain `$` in the name and `_` in the id, and a bare `#a$b` is
    not a valid selector, so an unescaped suggestion would be a selector that never matches and a
    filter that always refuses."""
    cid = str((control or {}).get("id") or "").strip()
    if cid:
        return "#" + re.sub(r'([^A-Za-z0-9_-])', r'\\\1', cid)
    nm = str((control or {}).get("name") or "").strip()
    if not nm:
        return None
    return '[name="%s"]' % nm.replace('\\', '\\\\').replace('"', '\\"')


_CAMEL_RUN = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _split_identifier(v):
    """`"GoButton"` → `"Go Button"`. An identifier is a list of words written without the spaces.

    A framework's generated control id is the only name many portal controls have — the page prints
    a label beside the box, not on it — so an id has to be read as words or it is one long token.
    Harmless on a human label: `"Amount before tax"` has no camel run to split, so the column side
    of §COMMCALC-38 sees exactly what it saw before."""
    return _CAMEL_RUN.sub(" ", str(v or ""))


def control_haystack(control):
    """The words this control is known by — label, id and name, read as words. PURE.

    Split before normalizing, because `report_columns.norm` collapses punctuation and lowercases but
    cannot know that `DropDown` is two words; and normalizing first would destroy the capital that
    says where one ends."""
    return _norm_words(" ".join(_split_identifier((control or {}).get(f))
                                for f in ("label", "id", "name")))


def _says(word, hay):
    """Does `hay` SAY `word` — as a word or a run of words, not as letters inside one? PURE.

    THE defect this exists for (owner's own report page, measured 2026-11-26): the test used to be
    `word in hay`, a plain substring, over a vocabulary that contains two-letter words. So "go" fired
    inside "Cate**go**ry" and "to" inside "Bu**tto**n" — the Product Category dropdown was declared
    as the report's RUN control and the real `Go` button was read as the To-date box. Every portal,
    every tenant: a capture is only worth confirming if its guesses are the operator's own words."""
    w = _norm_words(word)
    if not w:
        return False
    return (" %s " % w) in (" %s " % hay)


def control_purpose(control, words=None):
    """What this control is FOR, by the words printed beside it — or None. PURE.

    Longest phrase first, so "from date" beats "date" and "run report" beats "run". A control whose
    label matches nothing returns None and is reported as unrecognised: the operator sees it and
    declares it, which is strictly better than this function picking the closest-looking purpose.

    Matched on WORD boundaries over the control's words — see `_says` for the defect that is.
    """
    syn = dict(CONTROL_WORDS)
    for purpose, extra in (words or {}).items():
        if not extra:
            continue
        if isinstance(extra, str):
            extra = (extra,)
        syn[purpose] = tuple(extra) + tuple(syn.get(purpose, ()))
    hay = control_haystack(control)
    if not hay:
        return None
    pairs = sorted(((len(_norm_words(w)), w, p) for p, ws in syn.items() for w in ws), reverse=True)
    for _n, w, purpose in pairs:
        if _says(w, hay):
            return purpose
    return None


def _norm_words(v):
    """Matching spelling for a control's words — the ONE normalizer (§COMMCALC-38), dereferenced so a
    label compared here and a header compared there cannot drift apart."""
    from app.modules.commcalc.report_columns import norm
    return norm(v)


def suggest_params(controls, words=None):
    """A report page's controls → a DECLARATION an operator can confirm. PURE, no browser.

    Returns `{"params": [...], "run_selector": str|None, "export_selector": str|None,
    "unrecognised": [...]}`.

    Three rules, each of which exists because its opposite is worse:
      · the DATE boxes are declared with the tokens, not with today's date — a captured literal date
        would pull one day forever and look like it was working;
      · a detail / itemized tick box is declared TICKED, because the owner asked for every item and an
        untouched tick box is the page's default, which §COMMCALC-37 exists to stop trusting;
      · the Run and Export controls are returned under their OWN keys, not as params, because the loop
        presses them at a fixed point in its order and a param pressing Run early would export the
        previous run's grid.
    Anything whose purpose the page's own words do not state is returned in `unrecognised` — named for
    a human, never guessed into a param.
    """
    params, run_sel, exp_sel, unknown = [], None, None, []
    for c in (controls or []):
        sel = control_selector(c)
        kind = _KIND_FOR.get(str(c.get("kind") or "").lower())
        purpose = control_purpose(c, words)
        if not sel or not kind:
            if sel:
                unknown.append({"selector": sel, "label": c.get("label") or "",
                                "why": "this control kind has no declared verb"})
            continue
        if purpose == "run":
            run_sel = run_sel or sel
            continue
        if purpose == "export":
            exp_sel = exp_sel or sel
            continue
        if purpose in ("date_from", "date_to", "date") and kind == "fill":
            token = {"date_from": "{date_from}", "date_to": "{date_to}", "date": "{date}"}[purpose]
            params.append({"selector": sel, "kind": "fill", "value": token,
                           "label": (c.get("label") or purpose)[:80]})
            continue
        if purpose == "detail" and kind == "check":
            params.append({"selector": sel, "kind": "check", "value": None,
                           "label": (c.get("label") or "detail")[:80]})
            continue
        unknown.append({"selector": sel, "label": c.get("label") or "", "kind": kind,
                        "options": c.get("options") or [],
                        "why": "the page's own words do not say what this is for"})
    return {"params": params, "run_selector": run_sel, "export_selector": exp_sel,
            "unrecognised": unknown[:40]}


def capture_report_calibration(page, src_row, spec, words=None):
    """Reach one report and SUGGEST its declaration. Writes nothing.

    The navigation is `navigate_to_report`'s — the same ladder the pull uses, so a capture that
    reaches the page proves the pull will reach it too, and a capture that cannot says which report
    needs its navigation declared first.
    """
    if not navigate_to_report(page, src_row, spec):
        return {"report": spec.get("key"), "label": spec.get("label"), "reached": False,
                "error": "Could not reach this report — declare its menu words or its address first."}
    controls = read_page_controls(page)
    out = suggest_params(controls, words)
    out.update({"report": spec.get("key"), "label": spec.get("label"), "reached": True,
                "controls_seen": len(controls)})
    # THE ADDRESS IT ARRIVED AT, suggested like everything else here (owner, 2026-11-04). The menu
    # words are a hint and `navigate_to_report` tries a declared address FIRST, so on a portal whose
    # reports all render on one page — the owner's reporting portal is a single `*.aspx` — the address
    # is the only one of the two that identifies anything. The capture is the one caller that knows
    # it, because it is standing on the page. Suggested, never decided: `merge_suggestion` keeps a
    # human's answer over it.
    try:
        here = str(page.url or "")
    except Exception:
        here = ""
    if here.startswith(("http://", "https://")):
        out["report_url"] = here
    if not controls:
        out["error"] = ("Reached the page but it offered no readable controls. It may render inside a "
                        "frame, or the report may still have been loading.")
    return out


def navigate_to_report(page, src_row, spec):
    """Reach one report. Calibrated selector first (authoritative once an operator captured it on the
    live screencast), then a calibrated URL, then the spec's text hints. True when we believe we
    arrived."""
    vp = _vp()
    sel = calibrated(src_row, spec["key"], "nav_selector")
    if sel:
        try:
            page.click(sel, timeout=20000)
            vp._wait_settle(page)
            return True
        except Exception:
            pass                                  # a stale calibration falls back to the hints
    url = calibrated(src_row, spec["key"], "report_url")
    if url:
        try:
            # GUARDED (§COMMCALC-133). This address is operator-writable through
            # `PUT /data-sources/{sid}/reports` and reached `page.goto` with no URL guard — the
            # gap a security pass noted on 2026-12-09 and nobody owned. One home, `url_guard`.
            url = _url_guard.assert_safe_url(url, what="report address")
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            vp._wait_settle(page)
            return True
        except Exception:
            pass
    hit = False
    for word in (spec.get("nav") or ()):
        if click_text(page, [word.title(), word.upper(), word], timeout_ms=8000):
            hit = True
            try:
                vp._wait_settle(page)
            except Exception:
                pass
    return hit


def download_report(page, src_row, spec, dest_dir):
    """Trigger the report's export and return (path, filename), or (None, None). Prefers the
    calibrated export control; otherwise tries the usual export words. Uses Playwright's download
    interception — the file the portal itself generates, not a scrape of the rendered grid."""
    export_sel = calibrated(src_row, spec["key"], "export_selector")
    words = ["Export", "Download", "CSV", "Export to CSV", "Excel", "Export Report"]
    try:
        with page.expect_download(timeout=_DOWNLOAD_TIMEOUT_MS) as dl:
            if export_sel:
                page.click(export_sel, timeout=20000)
            elif not click_text(page, words, timeout_ms=20000):
                raise PortalPullError("no export control found")
        d = dl.value
        name = d.suggested_filename or "report.csv"
        path = os.path.join(dest_dir, name)
        d.save_as(path)
        return path, name
    except Exception:
        return None, None


def _read_download(path):
    with open(path, "rb") as fh:
        return fh.read()


# ── THE pull loop ────────────────────────────────────────────────────────────────────────────────
def pull_one_report(client, org_id, src_row, page, mod, proc, spec, tmp,
                    d_from, d_to, days, should_stop=None):
    """One report, over the days it covers. ONE result dict, whatever the number of days.

    The order is the operator's own: reach the page, set every declared parameter, press Run, export.
    A day whose declared parameters could not all be set is NOT exported and is named in the error —
    exporting it anyway would land the page's default under the day the operator asked for, which is
    the wrong figures wearing the right date (§COMMCALC-37)."""
    steps = report_params(src_row, spec["key"])
    rows, errors, ran = 0, [], 0
    unresolved, delivered_any = [], False
    for day in (days or (None,)):
        if should_stop is not None and should_stop():
            break
        if not navigate_to_report(page, src_row, spec):
            return {"report": spec["key"], "label": spec["label"], "rows_ingested": 0,
                    "delivered": False, "unreachable": True,
                    "error": "Could not reach this report — calibrate it on the live login."}
        missed = apply_report_params(page, steps, day=day, d_from=d_from, d_to=d_to)
        if missed:
            errors.append("%s: could not set %s" % (day or "the window", ", ".join(missed[:3])))
            continue
        if not run_report(page, src_row, spec["key"]):
            errors.append("%s: the Run control did not respond" % (day or "the window"))
            continue
        path, name = download_report(page, src_row, spec, tmp)
        if not path:
            return {"report": spec["key"], "label": spec["label"], "rows_ingested": rows,
                    "delivered": delivered_any, "unreachable": True,
                    "error": "Reached the report but found no export control — calibrate "
                             "export_selector for this source on the live login."}
        ran += 1
        try:
            one = mod.ingest_report(client, org_id, src_row, proc, spec,
                                    _read_download(path), name)
        except Exception as e:
            # The merchant feed's own wording, kept verbatim: the operator reads one sentence for
            # this failure whichever feed produced it, and the harness locks the phrase.
            errors.append("%s: Ingest failed: %s" % (day or "the window", str(e)[:120]))
            continue
        rows += one.get("rows_ingested") or 0
        delivered_any = delivered_any or bool(one.get("delivered"))
        for u in (one.get("unresolved") or one.get("unresolved_merchants") or []):
            if u not in unresolved:
                unresolved.append(u)
    out = {"report": spec["key"], "label": spec["label"], "rows_ingested": rows,
           "delivered": bool(rows) and delivered_any, "days_run": ran}
    if unresolved:
        out["unresolved"] = unresolved
    if errors:
        # Named, never swallowed: a report that covered only some of its days says which, so a gap in
        # the data is visible as a gap rather than as a smaller number.
        out["error"] = "; ".join(errors[:4])
    return out


def pull_reports_on_page(client, org_id, src_row, page, should_stop=None):
    """Pull EVERY enabled report for this source on an ALREADY-AUTHENTICATED page.

    This is the single pull implementation. Both entry points reach it:
      • the LIVE session (live_login's pull_fn) — runs on the very browser that passed the portal's
        second factor, which is why the durable-session approach works at all on portals that
        re-challenge a cold restore;
      • the SCHEDULED pull — a cold context restored from the saved storage_state (below).
    One implementation, so the daily result can never differ from what the operator saw.
    """
    src_row = dict(src_row or {})
    proc = connector(src_row.get("processor"))
    mod = adapter_for(proc)
    if not mod:
        return {"ok": False, "delivered": False, "rows_ingested": 0,
                "error": "No report feed is registered for this connector."}
    specs = specs_for(src_row, proc)
    if not specs:
        return {"ok": False, "delivered": False, "rows_ingested": 0,
                "error": ("No reports are enabled for this portal source. " + setup_hint(mod, src_row)).strip()}
    # THE WINDOW THIS PULL COVERS. The recent window is still the default and still the clamp; a
    # source that DECLARED where its history starts is handed the oldest span it still owes instead
    # (`portal_backfill`, index §COMMCALC-59 — one home, imported here because the window is computed
    # in exactly one place and a second place to widen a pull is the duplicate defect). Guarded: with
    # nothing declared, no backlog table, or nothing owed, this is byte-identical to before.
    d_from, d_to = date_range(src_row, proc)
    bf, is_backfill = _backfill(), False
    if bf is not None:
        try:
            d_from, d_to, is_backfill = bf.window_for(client, org_id, src_row, (d_from, d_to))
        except Exception:
            d_from, d_to = date_range(src_row, proc)
    results, total = [], 0
    with tempfile.TemporaryDirectory() as tmp:
        for spec in specs:
            if should_stop is not None and should_stop():
                break
            # A REPORT THE TENANT HAS NOT ASKED FOR IS NOT A FAILURE (§COMMCALC-48.13). It is not
            # navigated to, so it cannot be "not reached", and it is carried in the answer under its
            # own reason rather than left out — a report that silently stopped being pulled is how
            # "my figures never arrive" becomes a mystery.
            if not report_requested(src_row, spec["key"]):
                results.append({"report": spec["key"], "label": spec["label"],
                                "rows_ingested": 0, "delivered": False, "not_requested": True,
                                "error": "Not pulled — this report is not switched on for this "
                                         "login. Tick it on the Reports editor to pull it."})
                continue
            # A report whose declared parameters name `{date}` is run ONCE PER DAY (§COMMCALC-37);
            # one that declares none is run once for the whole window, exactly as before.
            days = (pull_days(d_from, d_to) if is_per_day(src_row, spec["key"]) else (None,))
            res = pull_one_report(client, org_id, src_row, page, mod, proc, spec, tmp,
                                  d_from, d_to, days, should_stop)
            results.append(res)
            total += res.get("rows_ingested") or 0
    # THE OUTCOME LISTS ARE DERIVED FROM THE RESULTS, never accumulated beside them. Each result
    # already carries its own reason (`unreachable`, `not_requested`), so a loop that also kept
    # tallies held the same fact twice and could put a report in the wrong one — which is how a
    # report nobody asked for would have been reported as a report that could not be reached
    # (§COMMCALC-48.13).
    out = summarize(results, total, d_from, d_to)
    # RECORD WHAT HAPPENED TO A HISTORY WINDOW, so the next run asks for the next one and a window
    # that failed is retried rather than skipped. The state is DERIVED from this very answer, never
    # asserted beside it. Best-effort: a backlog that cannot be written must not fail landed rows.
    if bf is not None:
        try:
            if is_backfill:
                out["backfill"] = bf.record(client, org_id, src_row.get("id"), (d_from, d_to), out)
            prog = bf.progress_for(client, org_id, src_row)
            if prog:
                out["backfill_progress"] = prog
                if prog.get("note"):
                    out["status"] = (out.get("status") or "") + " " + prog["note"]
        except Exception:
            pass
    return out


def specs_for(src_row, proc=None):
    """THE reports this source has declared, resolved through its adapter. One home: the pull asks it
    and so does the calibration capture, because a capture that read a different set from the one the
    pull will run would calibrate a report nobody pulls and miss one somebody does."""
    src_row = dict(src_row or {})
    proc = proc or connector(src_row.get("processor"))
    mod = adapter_for(proc)
    if not mod:
        return ()
    try:
        return tuple(mod.report_specs(proc, src_row.get("portal_reports"), src_row=src_row) or ())
    except Exception:
        return ()


def setup_hint_for(src_row, proc=None):
    """The adapter's setup words for this SOURCE (rather than for an adapter the caller already
    holds), or "". The same one home, reached the way a caller that only has a row can reach it."""
    mod = adapter_for(proc or connector((src_row or {}).get("processor")))
    return setup_hint(mod, src_row) if mod else ""


def setup_hint(mod, src_row):
    """The adapter's own words for "what must an operator declare before this can pull", or "". A feed
    that needs configuration says what configuration, where the operator is already looking."""
    fn = getattr(mod, "setup_hint", None)
    if not callable(fn):
        return ""
    try:
        return str(fn(src_row) or "")
    except Exception:
        return ""


def summarize(results, total, d_from, d_to, unreachable=None, skipped=None):
    """The pull's answer. HONEST outcome: `delivered` only when rows actually landed — a zero-row pull
    is never a green tick, which is exactly how a dead connector used to look healthy. An adapter may
    attach `unresolved` items (anything a human must map before the rows count); they are carried up
    with the count, never swallowed."""
    # DERIVED from the results unless a caller states them: a result says why it landed nothing, and
    # that reason is the fact. An explicit list is still accepted so a caller holding labels the
    # results do not carry can say so, but the loop passes none.
    if unreachable is None:
        unreachable = [r.get("label") or r.get("report") for r in (results or [])
                       if r.get("unreachable")]
    if skipped is None:
        skipped = [r.get("label") or r.get("report") for r in (results or [])
                   if r.get("not_requested")]
    unresolved = []
    for r in results:
        for u in (r.get("unresolved") or r.get("unresolved_merchants") or []):
            if u not in unresolved:
                unresolved.append(u)
    status = ("Imported %d row(s) across %d report(s) for %s..%s."
              % (total, sum(1 for r in results if r.get("delivered")), d_from, d_to))
    if unreachable:
        # THE COUNT FIRST, then the names it has room for. Naming four and dropping the rest in
        # silence understates the failure by however many it hid: the owner's own pull reported four
        # unreached reports out of fifteen attempted, and the one report that was fully mapped to his
        # declared categories was among the eleven the sentence left out (§COMMCALC-48.13).
        names = [str(n) for n in unreachable]
        more = len(names) - _NAMES_SHOWN
        status += (" Not reached: %d — %s%s."
                   % (len(names), ", ".join(names[:_NAMES_SHOWN]),
                      (" and %d more" % more) if more > 0 else ""))
    if skipped:
        names = [str(n) for n in skipped]
        more = len(names) - _NAMES_SHOWN
        status += (" Not asked for: %d — %s%s."
                   % (len(names), ", ".join(names[:_NAMES_SHOWN]),
                      (" and %d more" % more) if more > 0 else ""))
    if unresolved:
        status += (" %d item(s) are not mapped yet — map them in setup or their figures stay out of "
                   "the store totals." % len(unresolved))
    out = {"ok": True, "delivered": total > 0, "rows_ingested": total, "status": status,
           "date_from": d_from, "date_to": d_to, "reports": results,
           "unreachable": [str(n) for n in unreachable],
           "not_requested": [str(n) for n in (skipped or ())],
           "unresolved": unresolved[:50]}
    # The merchant feed's own spelling, kept so its UI and harness keep reading the same key. One
    # value, two names on ONE dict is not a second home — it is a rename with a migration path.
    out["unresolved_merchants"] = out["unresolved"]
    return out


def make_pull_fn(client, org_id, src_row):
    """The `pull_fn` live_login.start_session() already accepts — so a portal pull runs on the LIVE
    browser that just passed the second factor, and again on every '▶ Pull now'. Accepts the optional
    should_stop (live_login inspects arity), so an operator's Cancel stops between reports."""
    def _pull(page, should_stop=None):
        return pull_reports_on_page(client, org_id, src_row, page, should_stop)
    return _pull


# ── WHICH PAGE PROVES A SAVED SESSION IS STILL ALIVE? (§COMMCALC-133, measured 2026-12-16) ────────
#
# MEASURED ON PRODUCTION, and the numbers are the whole argument. On the trade-in login at
# 2026-12-16 17:00 UTC: `_unattended_relogin` signed in headlessly and stamped `auth_status =
# authenticated`, which IS `vidapay_sweep._classify(page) == "authenticated"` on the page the portal
# lands on after login (17:00:33). The sweep then retried the pull with that same fresh session —
# `relogin["row"]` carries the new `storage_state` — this function navigated to the row's
# `portal_url`, the BARE DOMAIN, and `_classify` did not return authenticated, so the pull raised
# "The saved portal session is no longer accepted". `last_status` carries the OUTER handler's
# `error: ` prefix, which is how we know it was the RETRY that raised.
#
# ONE SESSION, TWO VERDICTS, SECONDS APART, and the only difference is the URL. A single-page app
# serves a signed-out shell at its root and renders the signed-in view only on an in-app route, so
# "load the front door and look for the word logout" asks a question the front door cannot answer.
#
# THE CLASS: A LIVENESS CHECK MUST PROBE WHAT THE WORK NEEDS, not the cheapest URL to hand. Every
# connector whose reports declare a `report_url` was judged on the front door, so this is not one
# portal's fix.
def session_check_url(src_row, base_url):
    """The page this source's session should be judged on. PURE — no page, no clock, no database.

    The FIRST REPORT THE TENANT ACTUALLY ASKS FOR, at its own declared address, because that is a
    page the pull will really visit; `base_url` when no such address is declared, which is exactly
    today's behaviour for every source that declares none.

    Dereferenced, never re-derived: `specs_for` is the one home for "which reports has this source
    declared", `report_requested` for "does the tenant want it pulled" (absence means yes), and
    `calibrated` for reading one declared field.

    A declared address that `url_guard` refuses is SKIPPED rather than fetched. `report_url` is
    operator-writable through `PUT /data-sources/{sid}/reports` and until now reached `page.goto`
    with no guard at all; a probe is the last place that should be the first fetch of an unsafe
    address.
    """
    for spec in specs_for(src_row):
        key = (spec or {}).get("key")
        if not key or not report_requested(src_row, key):
            continue
        raw = calibrated(src_row, key, "report_url")
        if not raw:
            continue
        try:
            return _url_guard.assert_safe_url(raw, what="report address")
        except Exception:
            continue
    return base_url


def run_cold_sweep(client, org_id, src_row):
    """The SCHEDULED (cold) pull — restores the durable session saved by the live login and pulls.

    Raises vidapay_sweep.VidaPayAuthError when there is no usable session, which run_data_source
    already turns into an auth_status=needs_2fa prompt (a human is asked to re-link) rather than a
    hard error. That is the whole second-factor story for the daily run: no code is ever needed while
    the session holds."""
    vp = _vp()
    src_row = dict(src_row or {})
    proc = connector(src_row.get("processor"))
    mod = adapter_for(proc)
    desc = descriptor(proc)
    if not mod or desc is None:
        raise PortalPullError("Unknown report portal: %s" % proc)
    state = src_row.get("session_state")
    if not state:
        raise vp.VidaPayAuthError(
            "This portal has never been linked. Open the live login and complete the portal's second "
            "factor once; the saved session then drives the daily pull.")
    url = vp._norm_url(src_row.get("portal_url"), desc.get("base_url"))
    if not str(url or "").strip():
        # A feed whose address is config (as it should be) cannot be pulled before an operator
        # declares it. Say so, with the feed's own setup words — never open a browser at nothing.
        raise PortalPullError(
            ("This source has no portal address declared. " + setup_hint(mod, src_row)).strip())
    from app.core.service_role import assert_browser_allowed
    assert_browser_allowed()
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = vp._launch(p)
        try:
            ctx = vp._new_context(browser, storage_state=state,
                                  proxy=vp._proxy_arg(src_row.get("proxy_url")))
            page = ctx.new_page()
            # JUDGED ON A PAGE THE PULL NEEDS (§COMMCALC-133), not on the portal's front door.
            check_url = session_check_url(src_row, url)
            page.goto(check_url, wait_until="domcontentloaded", timeout=60000)
            vp._wait_settle(page)
            if vp._classify(page) != "authenticated":
                # The portal invalidated the durable session. This is the ONE moment a human is needed
                # again — surfaced as needs_2fa so the session-health chip turns actionable and the
                # owner is notified, instead of the pull quietly returning nothing night after night.
                # WHICH page was judged is part of the reason. Without it, a session that is
                # perfectly good and a probe page that cannot show it read identically — which is
                # exactly how §COMMCALC-133 stayed hidden.
                raise vp.VidaPayAuthError(
                    "The saved portal session is no longer accepted at %s — re-link this source on "
                    "the live login (the portal will ask for its second factor once)." % check_url)
            res = pull_reports_on_page(client, org_id, src_row, page)
            try:
                res["storage_state"] = vp.capture_session_state(page, ctx)
            except Exception:
                pass
            return res
        finally:
            try:
                browser.close()
            except Exception:
                pass


def session_ttl_hint(processor):
    """Best-effort expiry to stamp when a portal publishes none. Deliberately conservative: assuming a
    long life is how a dead session hides until a recon has a hole in it."""
    return int((descriptor(processor) or {}).get("session_ttl_hours") or 8)


def next_expiry(processor, now=None):
    now = now or datetime.now(timezone.utc)
    return (now + timedelta(hours=session_ttl_hint(processor))).isoformat()
