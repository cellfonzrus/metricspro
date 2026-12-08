"""TRADE-IN RETURN FEED ADAPTER — the portal that says which traded-in handsets must go back.

WHY THIS FEED EXISTS. Owner, 2026-12-07: *"we also need to create a Trade in module which will derive
its data from the trade in portal … and download the unified report … we need to create a headless
login like we download teh commission from the oweners portal"*.

WHAT IT IS, EXACTLY — AND WHAT IT IS NOT. It is the FIFTH adapter of `portal_report_pull.py`
(index §COMMCALC-07): it supplies the four contract functions and nothing else. The headless login,
the second factor, the durable session, the live-login screencast, the report calibration, the cron,
the route gate, the session-health chip, the cooldown, the honest-failure wording and the pull loop
itself are the EXISTING machinery, unchanged and NOT copied — which is the whole reason the owner's
"like we download the commission from the owners portal" is one small module rather than a second
scraper. What is new here is only: which reports to pull (the tenant's own declaration on its source
row), how a downloaded report's rows become device-return facts (`trade_in_return_feed`, PURE), and
the one table they land in.

A CONNECTOR KIND, NOT A VENDOR. `CONNECTOR = "trade_in_return"` is the `data_source.processor` of *a
portal that publishes the trade-in returns a store owes*. No vendor's name, URL, menu wording, report
name or column header appears in this repository: the portal's address is `data_source.portal_url`,
its report list is `data_source.portal_reports`, its selectors are `data_source.portal_calibration`
captured once by an operator on the live-login screencast, and its column wording is
`portal_calibration.column_synonyms`. That is RULE TWO, and it is also what makes the feed work for
EVERY tenant rather than for the first one whose export somebody looked at.

THE INGEST DERIVES NO DEADLINE. It lands what the portal SAID — `due_date`, `trade_date`, `status` —
and the "or the following Friday" rule is applied on every READ by `trade_in_return_board`, through
`trade_in_return_feed.return_due`. A deadline stored here would keep answering with the cut-off that
was in force the day the row landed, and a tenant changing their policy would need a backfill. One
fact, one home, dereferenced — never copied.

THE CONSEQUENCE IS DELIBERATE AND STATED: this connector does nothing at all until an operator
declares a portal and at least one report on a source row — and it SAYS so (`setup_hint`) rather than
pulling zero rows and looking healthy. A zero-row pull is never a green tick (§43).

Proof: `backend/harness_trade_in_return.py` (the parser, the deadline rule and this adapter's
contract, DB-free and browser-free).
"""
from app.modules.commcalc import portal_report_pull as prp
from app.modules.commcalc import trade_in_return_feed as feed

#: The `data_source.processor` value this feed serves. Spelled ONCE, here.
CONNECTOR = "trade_in_return"

#: The table these rows land in, named only by this module (the §76 convention).
TABLE = "trade_in_return"
SCHEMA = "commcalc"

#: The grain of a landed row and the natural key the upsert restates a return on. Mirrors the unique
#: index in migration 1149 — the harness reads both files and fails the build if they drift, because
#: a drift here puts the same phone on a rep's list twice on every pull.
ON_CONFLICT = "org_id,source_id,reference_key"

_LAND_COLS = ("org_id", "source_id", "portal_key", "report_key", "reference", "reference_key",
              "imei", "imei_key", "device_label", "store_code", "store_key", "store_label",
              "employee_name", "employee_key", "trade_date", "due_date", "received_date",
              "status", "status_key", "tracking", "value", "source_line")

DEFAULT_WINDOW_DAYS = 30        # a return window is weeks long, so a 7-day pull would miss re-prints
SESSION_TTL_HOURS = 8


# ── THE ADAPTER CONTRACT (portal_report_pull.REQUIRED) ───────────────────────────────────────────
def connector_keys():
    return (CONNECTOR,)


def portal_descriptor(connector=None):
    """The feed's house descriptor. `base_url` is deliberately None: the portal's address is the
    operator's declaration on the source row, not a constant in this repo (RULE TWO)."""
    if connector is not None and prp.connector(connector) != CONNECTOR:
        return None
    return {"key": CONNECTOR,
            "label": "Trade-in returns (device logistics portal)",
            "base_url": None,
            "date_window_days": DEFAULT_WINDOW_DAYS,
            "session_ttl_hours": SESSION_TTL_HOURS}


def spec_key(item):
    """WHICH report is this — §COMMCALC-39's one rule, dereferenced from `portal_report_pull`. The
    name stays here because every adapter is asked the same question and a second spelling of it is
    how a tenant's declared reports filtered themselves out."""
    return prp.report_key(item)


def report_specs(connector=None, enabled_keys=None, src_row=None):
    """The reports to pull, DECLARED on the source row (`data_source.portal_reports`, jsonb).

    Both declared shapes are accepted for the same reasons `pos_report_sweep` accepts them — a list
    of objects (`[{key, label, nav[], export}]`) or a list of bare keys, whose own words become the
    navigation hint. Deduped by key, FIRST one wins, which is the rule `report_declaration.rows`
    already applies: two homes that de-duplicated differently is how one report's rows landed under
    another's key (§CORE-67).
    """
    declared = ((src_row or {}).get("portal_reports")
                if src_row is not None else enabled_keys) or []
    if isinstance(declared, dict):
        declared = [declared]
    want = None
    if src_row is not None and enabled_keys and isinstance(enabled_keys, (list, tuple, set)):
        want = {k for k in (spec_key(item) for item in enabled_keys) if k}
    out, seen = [], set()
    for item in declared:
        if isinstance(item, str):
            key = spec_key(item)
            if not key:
                continue
            spec = {"key": key, "label": item.strip(),
                    "nav": tuple(w for w in key.split("_") if len(w) > 2),
                    "export": "csv", "grain": "device_return"}
        elif isinstance(item, dict):
            key = spec_key(item)
            if not key:
                continue
            nav = item.get("nav") or item.get("nav_hints") or ()
            spec = {"key": key, "label": str(item.get("label") or key),
                    "nav": tuple(str(w) for w in nav if str(w).strip()),
                    "export": str(item.get("export") or "csv"),
                    "grain": "device_return"}
        else:
            continue
        if want is not None and spec["key"] not in want:
            continue
        if spec["key"] in seen:
            continue
        seen.add(spec["key"])
        out.append(spec)
    return tuple(out)


def setup_hint(src_row=None):
    """What an operator must do before this connector can pull anything. The loop appends it when no
    report is declared, so an unconfigured source reads as unconfigured — not as a failed pull."""
    return ("No report is declared on this source yet. Open the live login, reach the returns report "
            "once, and save it on this source (its name, the menu words that reach it, and the export "
            "control) — then the scheduled pull rides the saved session.")


# ── ingest ───────────────────────────────────────────────────────────────────────────────────────
def _store_resolver(client, org_id):
    """The platform's ONE store resolver (`account/store_identity` via `coa.store_resolver`). None on
    any failure — the parse then keeps the portal's own spelling and reports the row as unplaced,
    which is the honest degradation rather than a guess."""
    try:
        from app.modules.account import coa
        return coa.store_resolver(client, org_id)
    except Exception:
        return None


def read_table(payload, filename=""):
    """Payload → list-of-lists, with the banner above the real header skipped by THIS feed's own
    synonym table (the parsing itself is the one home's)."""
    return prp.read_table(payload, filename, header_score=feed.header_score)


def _calibration(src_row, spec):
    """This report's calibration: the source's own, overlaid by the report's. One fact, one home
    (`portal_calibration`), with the narrower declaration winning."""
    cal = (src_row or {}).get("portal_calibration") or {}
    if not isinstance(cal, dict):
        return {}
    out = dict(cal)
    per_report = cal.get(spec.get("key"))
    if isinstance(per_report, dict):
        out.update(per_report)
    return out


def parse_report(connector, spec, payload, *, src_row=None, filename="", resolve_store=None):
    """One downloaded report → landable rows. No DB, no browser (the resolver is passed in, which is
    what keeps `trade_in_return_feed` pure and provable)."""
    src_row = src_row or {}
    return feed.normalize(read_table(payload, filename),
                          calibration=_calibration(src_row, spec),
                          org_id=src_row.get("org_id"), source_id=src_row.get("id"),
                          connector=prp.connector(connector), report_key=spec.get("key"),
                          resolve_store=resolve_store,
                          store_code_default=src_row.get("account_id"))


def _project(rows, org_id, source_id):
    """Rows → the table's columns, with the KEY column the upsert needs. `reference_key` is derived
    by the SAME `feed.row_key` the reader compares under — never a second normalizer, because two
    spellings of one return is the same phone on the list twice."""
    out = []
    for r in rows or []:
        d = dict(r)
        d["org_id"] = org_id
        d["source_id"] = source_id
        d["reference_key"] = feed.row_key(d) or ""
        out.append({c: d.get(c) for c in _LAND_COLS})
    return out


def store_rows(client, org_id, source_id, rows, chunk=400):
    """Upsert on the mig-1149 natural key, so a re-pull RESTATES a return instead of duplicating it.
    A portal re-prints a return when its status changes, which is exactly the case this must handle:
    the row that was outstanding last week and is received this week must become one row, not two."""
    payload = _project(rows, org_id, source_id)
    saved = 0
    for i in range(0, len(payload), chunk):
        client.schema(SCHEMA).table(TABLE).upsert(payload[i:i + chunk],
                                                 on_conflict=ON_CONFLICT).execute()
        saved += len(payload[i:i + chunk])
    return saved


def ingest_report(client, org_id, src_row, connector, spec, payload, filename=""):
    """Parse → persist ONE report. `delivered` is True only when rows actually landed, mirroring
    `router._pull_delivered`, so the live session, the data_source stamp and the UI can never
    disagree about what success meant. A row that names no device is carried up as an `unresolved`
    item for a human, never dropped, and a report that carried no date column at all says so — the
    whole list would otherwise read `undated` with nothing to explain why."""
    parsed = parse_report(connector, spec, payload, src_row=src_row, filename=filename,
                          resolve_store=_store_resolver(client, org_id))
    rows = parsed["rows"]
    saved = store_rows(client, org_id, (src_row or {}).get("id"), rows) if rows else 0
    unresolved = [{"row": s.get("row"), "why": s.get("why")} for s in (parsed.get("skipped") or [])]
    for r in rows:
        if not (r.get("store_code") or "").strip():
            item = {"store_label": r.get("store_label"),
                    "why": "this store spelling is not mapped, so the device cannot be shown to the "
                           "store that owes it"}
            if item not in unresolved:
                unresolved.append(item)
    return {"report": spec["key"], "label": spec.get("label"), "rows_parsed": len(rows),
            "rows_ingested": saved, "delivered": saved > 0,
            "warnings": parsed.get("warnings") or [],
            "header_fields": parsed.get("header_fields") or [],
            "unresolved": unresolved[:50], "unresolved_count": len(unresolved)}


def run_trade_in_return_sweep(client, org_id, src_row):
    """The SCHEDULED (cold) pull — `router._SOURCE_SCRAPERS` dispatches here. The session restore
    itself is the one loop's `run_cold_sweep`, not a copy."""
    return prp.run_cold_sweep(client, org_id, src_row)
