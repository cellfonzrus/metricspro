"""WHICH TRADED-IN PHONES MUST GO BACK, AND BY WHEN — the pure half (index §COMMCALC-104).

WHY THIS MODULE EXISTS. Owner, 2026-12-07, verbatim: *"we also need to create a Trade in module which
will derive its data from the trade in portal … and download the unified report, with our standard
filters and then update the employee dashboard with the required phones they need to send back as per
teh due date or teh fololwig friday if tehre is no due date"*.

A traded-in handset is a physical thing a store owes somebody. Until it is shipped it is a liability
that nobody in this platform could see: the money side of a trade-in has had a home since
§COMMCALC-01 (which record says a trade-in happened), and the DEVICE side had none. This module is
the device side's pure half — the parse and the deadline — and it reads no database and drives no
browser, which is what makes the deadline rule provable without a portal.

THE DEADLINE IS THE WHOLE POINT, AND IT IS ONE FUNCTION. `return_due` answers "by when must this
device be sent back" and returns a PAIR: the date and the BASIS that produced it. The pair is not
tidiness. "The portal told us 9 December" and "the portal told us nothing, so the house cut-off says
11 December" are two different facts, and a surface handed only the date prints the second as though
it were the first — a rep then misses a real deadline they were never actually given, and nobody can
tell which rows those were. The basis travels with every row, all the way to the screen and the
exported file.

A DEADLINE NOBODY COULD DERIVE IS `undated`, NEVER TODAY'S FRIDAY. A row with no due date and no
trade date carries no date at all and says `undated`. Inventing one would be the absence-is-not-a-zero
defect (§CORE-17.3i) in its most expensive form: the list would look complete, and the rows nobody
can schedule — exactly the rows a human must look at — would be the ones hiding in plain sight.

THE FOLLOWING WEEKDAY IS A POLICY, SO IT IS A HOUSE DEFAULT WITH A PER-ORG OVERRIDE. RULE TWO bans a
tenant's name in code; it does not ban a house policy. Friday is the house cut-off
(`RETURN_WEEKDAY_DEFAULT`), a tenant may declare another weekday in config, and no branch anywhere
names a tenant. The 2026-10-30 rule's BAN on house defaults is about a tenant's own VOCABULARY — the
words they use for their departments, their categories, their columns — and that ban is honoured here
too: the column vocabulary takes the tenant's declared synonyms IN FRONT of the house axes, and a
tenant's declaration never accumulates into the house table.

THE COLUMN VOCABULARY IS `report_columns`' MECHANISM AND NOTHING ELSE. `norm` is what makes 'B-1115'
and 'b 1115' one store key, and this platform has already lost a phantom store holding $289 to a
store code compared under one rule here and another rule there. A second normalizer is that defect
waiting for its second chance, so there is not one.

NOTHING DERIVED IS STORED. The landing table holds what the portal SAID (`due_date`, `trade_date`,
`status`); the effective deadline is derived on every read, by the reader
(`trade_in_return_board`). A stored `due_effective` would keep answering with last month's policy
after a tenant changed its cut-off day, and would have to be back-filled by hand — the "one fact, one
home, dereferenced, never copied" rule this house has lost three times (§19.18).

Proof: `backend/harness_trade_in_return.py` — DB-free, browser-free.
"""
from datetime import date, datetime, timedelta

from app.modules.commcalc import report_columns as rc

#: THE AXES OF A DEVICE RETURN — never one portal's headers. Each field is a QUESTION about a
#: traded-in handset that any such portal must answer somehow; the words are the common spellings,
#: and a tenant whose export says something else declares it in
#: `portal_calibration.column_synonyms` (RULE TWO: an unseen header is a config row, not a commit).
COLUMN_SYNONYMS = {
    # WHICH RETURN IS THIS. The portal's own per-trade identifier. One of this or the IMEI must be
    # present or the row cannot be identified at all, and an unidentifiable row is skipped and
    # reported rather than landed as a second copy of something on every re-pull.
    "reference": ("reference number", "reference", "claim number", "claim id", "claim",
                  "transaction id", "transaction number", "trade in id", "order number", "order id",
                  "rma number", "rma", "ticket number", "ticket", "id"),
    # WHICH HANDSET. The device identity a warehouse scans; also the fallback identity of the row.
    "imei": ("imei", "imei number", "serial number", "serial", "device id", "device serial",
             "esn", "meid"),
    "device_label": ("device model", "device description", "device", "model", "make and model",
                     "description", "item description", "item"),
    # WHOSE SHELF IT IS ON. Resolved through the platform's one store resolver; the portal's own
    # spelling is kept beside it, because a device we cannot place is still a device we owe.
    "store_code": ("store number", "store code", "store id", "store", "location code", "location id",
                   "location", "dealer code", "dealer id", "center number", "site id", "site"),
    "store_label": ("store name", "location name", "dealer name", "center name", "site name"),
    # WHO TOOK IT IN. Shown on the rep's own list so a device has a person beside it, never used to
    # pay or dock anybody — the money side is §COMMCALC-01's and is not read or written here.
    "employee_name": ("sales person", "salesperson", "employee name", "employee", "associate",
                      "rep name", "rep", "sold by", "user name", "user"),
    # WHEN IT WAS TAKEN IN — the day the house cut-off counts forward from.
    "trade_date": ("trade in date", "trade date", "transaction date", "activity date", "sale date",
                   "date created", "created date", "date"),
    # WHEN IT IS DUE BACK — the portal's own deadline, when it gives one.
    "due_date": ("return due date", "due date", "return by", "ship by", "send by", "return deadline",
                 "deadline", "expiration date", "expires", "due"),
    # WHEN IT GOT THERE. A device the portal has received is OFF the send-back list, and that is the
    # only thing that takes a row off it — see `is_outstanding`.
    "received_date": ("date received", "received date", "receipt date", "processed date",
                      "date processed", "received"),
    "status": ("shipment status", "return status", "status", "state", "disposition"),
    "tracking": ("tracking number", "tracking", "airbill", "air bill", "waybill", "label number"),
    # WHAT IT IS WORTH. Carried so a report can say what is at risk; no money path reads this table
    # (the P&L and till side of a trade-in is §COMMCALC-01's and the ePay spiff thread's).
    "value": ("trade in value", "promised value", "quoted value", "device value", "credit amount",
              "credit", "value", "amount"),
}

#: The fields that must be mapped for a report to be readable at all. Without an identity there is no
#: row; without a date of some kind there is no deadline to derive.
REQUIRE = ("reference", "imei")

# ── THE DEADLINE BASES — an ALLOWLIST ────────────────────────────────────────────────────────────
# §66's rule (`component_is_evidence`) in another place: a surface asking "did the portal declare
# this deadline?" must get a NO for a basis invented after it was written, not an accidental yes.
DUE_DECLARED = "declared"        # the portal gave a due date, and this is it
DUE_FOLLOWING = "following"      # it gave none, so the house cut-off after the trade date
DUE_UNDATED = "undated"          # it gave neither, so there is NO deadline to show
DUE_BASES = (DUE_DECLARED, DUE_FOLLOWING, DUE_UNDATED)

#: Was this deadline the portal's own word? Read this, never `basis == "declared"` spelled again.
DECLARED_BASES = (DUE_DECLARED,)

#: THE HOUSE CUT-OFF WEEKDAY, Monday=0 — Friday, per the owner's sentence. A POLICY with a house
#: default (RULE TWO permits exactly this and forbids a tenant's name beside it). The per-tenant
#: override is read by `trade_in_return_board.due_weekday` from the org's config row.
RETURN_WEEKDAY_DEFAULT = 4

# ── WHAT STATE A DEADLINE IS IN ──────────────────────────────────────────────────────────────────
STATE_OVERDUE = "overdue"
STATE_TODAY = "due_today"
STATE_WEEK = "due_this_week"
STATE_LATER = "scheduled"
STATE_UNKNOWN = "no_deadline"
DUE_STATES = (STATE_OVERDUE, STATE_TODAY, STATE_WEEK, STATE_LATER, STATE_UNKNOWN)

#: Which statuses mean the device has ARRIVED. Normalized spellings; a status this does not recognize
#: leaves the row ON the list, which is the safe direction: a phone wrongly shown is a question, a
#: phone wrongly hidden is a chargeback.
RECEIVED_STATUS = ("received", "receipt confirmed", "delivered", "complete", "completed", "closed",
                   "processed", "redeemed", "fulfilled", "settled")
#: ...and which mean nobody is waiting for it any more for another reason.
CLOSED_STATUS = ("cancelled", "canceled", "void", "voided", "expired", "declined", "rejected",
                 "returned to customer")


def norm(v) -> str:
    """THE normalized matching spelling — `report_columns.norm`, dereferenced, never re-implemented.
    A second normalizer is one store that exists twice."""
    return rc.norm(v)


def column_vocabulary(extra=None):
    """The house axes with THIS TENANT'S declared synonyms in front of them.

    In front, not behind: a tenant who declares a word is telling us what their own export calls the
    thing, and a house word that also matches must not outrank them. PURE, and `COLUMN_SYNONYMS` is
    never mutated — a caller that accumulated one tenant's vocabulary into the house table would leak
    one tenant's words into the next tenant's read, which the 2026-10-30 rule names outright.
    """
    return rc.merge_synonyms(COLUMN_SYNONYMS, extra if isinstance(extra, dict) else None)


def map_headers(header_row, synonyms=None, bindings=None):
    """{field: column index} — `report_columns`' mapper, with this feed's vocabulary."""
    return rc.map_headers(header_row, COLUMN_SYNONYMS, synonyms, bindings)


def header_score(row, synonyms=None) -> int:
    """How much this row looks like the header — used by `read_table` to tell the real header from
    the title banner a portal prints above it."""
    return rc.header_score(row, COLUMN_SYNONYMS, synonyms)


def as_date(v):
    """A cell as a `date`, or None when it is not one. Never raises, and never falls back to today:
    a date we could not read is a date we do not have (§CORE-66's posture — refuse, never respell)."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v or "").strip()
    if not s:
        return None
    s = s.split("T")[0].split(" ")[0].strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%m/%d/%y", "%Y/%m/%d", "%m-%d-%Y", "%d-%b-%Y",
                "%b %d, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def following_weekday(after, weekday=None):
    """The next `weekday` STRICTLY AFTER `after` — never `after` itself.

    Strictly after, and that is a decision rather than an off-by-one. "The following Friday" of a
    trade taken on a Friday is the NEXT Friday: a deadline falling on the day the device was taken in
    is a deadline already gone by the time anybody reads the list, and the one thing this feature
    exists to prevent is a rep learning about a shipment after it was due.
    """
    d = as_date(after)
    if d is None:
        return None
    wd = weekday if isinstance(weekday, int) and 0 <= weekday <= 6 else RETURN_WEEKDAY_DEFAULT
    delta = (wd - d.weekday()) % 7
    return d + timedelta(days=delta or 7)


def return_due(due_date, *, trade_date=None, weekday=None):
    """THE ONE ANSWER to "by when must this device be sent back" — `(date|None, basis)`.

    The owner's sentence, as a function: the portal's due date when it gave one, otherwise the
    following cut-off weekday after the day the device was taken in, otherwise NOTHING.

    Three callers read this and none of them re-derives it: the report route, the employee dashboard
    widget, and the reader both go through (`trade_in_return_board`). The ingest deliberately does
    NOT — a deadline stored at ingest is a deadline that keeps answering with the policy that was in
    force the day the row landed.

    PURE. `weekday` is the tenant's declared cut-off, resolved by `board.due_weekday`; passing None
    means the house default, which is the right answer for a POLICY and would be the wrong answer for
    a vocabulary.
    """
    declared = as_date(due_date)
    if declared is not None:
        return declared, DUE_DECLARED
    derived = following_weekday(trade_date, weekday)
    if derived is not None:
        return derived, DUE_FOLLOWING
    return None, DUE_UNDATED


def due_state(due, today=None):
    """Which state a deadline is in, relative to a day HANDED IN.

    The day is an argument because "what day is it where this portal lives" is the tenant's own fact
    (§COMMCALC-53) — a module reading the server clock answers a different question after midnight
    UTC, which is how a list read in New York at 8pm showed tomorrow's deadlines as today's.

    No deadline has NO state. It is deliberately not `scheduled`, which reads as handled.
    """
    d = as_date(due)
    t = as_date(today) or date.today()
    if d is None:
        return STATE_UNKNOWN
    if d < t:
        return STATE_OVERDUE
    if d == t:
        return STATE_TODAY
    if (d - t).days <= 7:
        return STATE_WEEK
    return STATE_LATER


def status_key(value) -> str:
    """The portal's status word, normalized. '' when it said nothing — which is NOT 'pending': a
    report that carries no status column tells us nothing about any row's progress."""
    return norm(value)


def is_received(row) -> bool:
    """Has the far end got this device? A received date, or a status word that says so.

    A status this does not recognize leaves the row ON the list. That direction is chosen: a phone
    wrongly shown costs somebody a question, a phone wrongly hidden costs a chargeback.
    """
    if as_date((row or {}).get("received_date")) is not None:
        return True
    return status_key((row or {}).get("status_key") or (row or {}).get("status")) in RECEIVED_STATUS


def is_closed(row) -> bool:
    """Has this return been closed WITHOUT the device arriving (cancelled, expired, declined)?
    Off the send-back list, and counted separately from the ones that arrived, because "nobody is
    waiting for it" and "we shipped it" are different outcomes and only one of them is good news."""
    return status_key((row or {}).get("status_key") or (row or {}).get("status")) in CLOSED_STATUS


def is_outstanding(row) -> bool:
    """Must this device still be sent back? Everything that is neither received nor closed."""
    return not is_received(row) and not is_closed(row)


def row_key(row) -> str:
    """A landed row's identity: the portal's reference, else the IMEI. Normalized by the one rule, so
    a portal that prints its reference spaced differently on the next pull RESTATES the row instead
    of putting the same phone on a rep's list twice."""
    r = row or {}
    return norm(r.get("reference")) or norm(r.get("imei")) or ""


def normalize(table, *, calibration=None, org_id=None, source_id=None, connector=None,
              report_key=None, resolve_store=None, store_code_default=None):
    """One downloaded report (list-of-lists) → landable rows + what could not be read.

    PURE: the store resolver is HANDED IN (the platform's one resolver, §64), which is what keeps
    this module provable without a database. `None` for it keeps the portal's own store spelling and
    reports the row as unplaced — the honest degradation, never a guess.

    Returns `{rows, skipped, warnings, header_fields}`. A row that cannot be IDENTIFIED is skipped
    with its reason; a row that cannot be PLACED still lands, because a device we cannot attribute to
    a store is still a device we owe somebody.
    """
    cal = calibration if isinstance(calibration, dict) else {}
    syn = cal.get("column_synonyms") if isinstance(cal.get("column_synonyms"), dict) else None
    binds = cal.get("column_bindings") if isinstance(cal.get("column_bindings"), dict) else None
    rows_in = [r for r in (table or []) if isinstance(r, (list, tuple))]
    if not rows_in:
        return {"rows": [], "skipped": [], "warnings": ["the export carried no rows at all"],
                "header_fields": []}
    # THE HEADER is the best-scoring row in the first few, not row 0 — a portal prints a title banner
    # above it, and `header_score` is the one mechanism that tells them apart.
    best_i, best_n = 0, -1
    for i, row in enumerate(rows_in[:12]):
        n = header_score(row, syn)
        if n > best_n:
            best_i, best_n = i, n
    header = rows_in[best_i]
    idx = map_headers(header, syn, binds)
    warnings = []
    if not any(f in idx for f in REQUIRE):
        warnings.append("no column of this export could be read as a return's reference or IMEI, so "
                        "no row can be identified — map the columns on this report's declaration")
    if "due_date" not in idx and "trade_date" not in idx:
        warnings.append("this export carries neither a due date nor a trade-in date, so no deadline "
                        "can be derived for any row and every row will read as undated")
    rows, skipped = [], []
    for raw in rows_in[best_i + 1:]:
        def g(field, default=None):
            return rc.cell(raw, idx.get(field), default)
        ref = str(g("reference") or "").strip()
        imei = str(g("imei") or "").strip()
        if not ref and not imei:
            cells = [str(c).strip() for c in raw if str(c).strip()]
            if cells:
                skipped.append({"row": cells[:6],
                                "why": "no reference and no IMEI, so this row names no device"})
            continue
        code = str(g("store_code") or "").strip() or str(store_code_default or "").strip()
        label = str(g("store_label") or "").strip()
        resolved = None
        if resolve_store is not None:
            try:
                resolved = resolve_store(code or label)
            except Exception:                                   # pragma: no cover - purity guard
                resolved = None
        if isinstance(resolved, dict):
            code = resolved.get("store_code") or code
            label = resolved.get("store_label") or label
        elif isinstance(resolved, str) and resolved.strip():
            code = resolved.strip()
        due = as_date(g("due_date"))
        traded = as_date(g("trade_date"))
        received = as_date(g("received_date"))
        rows.append({
            "org_id": org_id, "source_id": source_id,
            "portal_key": connector, "report_key": report_key,
            "reference": ref or None, "reference_key": norm(ref) or norm(imei),
            "imei": imei or None, "imei_key": norm(imei),
            "device_label": str(g("device_label") or "").strip() or None,
            "store_code": code or None, "store_key": norm(code or label),
            "store_label": label or None,
            "employee_name": str(g("employee_name") or "").strip() or None,
            "employee_key": norm(g("employee_name")),
            "trade_date": traded.isoformat() if traded else None,
            "due_date": due.isoformat() if due else None,
            "received_date": received.isoformat() if received else None,
            "status": str(g("status") or "").strip() or None,
            "status_key": status_key(g("status")),
            "tracking": str(g("tracking") or "").strip() or None,
            "value": rc.money_or_none(g("value")),
            "source_line": {str(header[i]) if i < len(header) else str(i): raw[i]
                            for i in range(len(raw))},
        })
    deduped = dedupe(rows)
    if len(deduped) != len(rows):
        warnings.append("%d row(s) of this export named a device already in it; the LAST one wins, "
                        "because a portal re-prints a return when its status changes"
                        % (len(rows) - len(deduped)))
    return {"rows": deduped, "skipped": skipped, "warnings": warnings,
            "header_fields": sorted(idx)}


def dedupe(rows):
    """One row per device-return, LAST one winning — a portal re-prints a return when its status
    changes, and the later print is the newer truth. Order is preserved so a reader of the raw parse
    sees the export's own sequence."""
    out, seen = [], {}
    for r in rows or []:
        k = row_key(r)
        if not k:
            continue
        if k in seen:
            out[seen[k]] = r
        else:
            seen[k] = len(out)
            out.append(r)
    return out
