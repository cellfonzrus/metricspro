"""WHAT MUST THIS STORE SEND BACK, AND BY WHEN — the ONE reader (index §COMMCALC-107).

WHY THIS MODULE EXISTS, AND WHY IT IS NOT TWO MODULES. The owner asked for the same fact on three
surfaces: a rep's own dashboard list, a district manager's report over the stores under them, and a
company-wide report for regional managers and administrators. Three surfaces that each query the
table are three answers to one question, and they drift on the first change — which is the duplicate
defect the index rules forbid and the one this house keeps paying for. So there is one reader:
`outstanding` reaches the table and `board_rows` folds it, and the report route and the employee
dashboard both call it. A second query against `commcalc.trade_in_return` is a defect, and the lock
fails the build on one.

THE DEADLINE IS DEREFERENCED, NEVER RE-DERIVED. `trade_in_return_feed.return_due` is its one home.
Nothing here re-implements "or the following Friday": it asks, and it passes the tenant's declared
cut-off weekday in. That also means a tenant changing their cut-off restates every row's deadline at
once, because no deadline was ever stored.

THE BOUND IS THE SERVER'S AND THE PICK IS THE CALLER'S (§COMMCALC-103.4). `store_keys` is the keyset
the SERVER decided this login may see, and it is a REQUIRED argument: a caller that has not asked the
authority must not be able to answer. `None` means unrestricted and only the server may pass it. An
EMPTY set means this login may see NOTHING, and it is served nothing — never "no filter was asked
for", which is the falsy-empty-set leak that read a bounded manager as an administrator. The answer
carries `bounded` so a surface can tell "none of yours are outstanding" from "you are not bound to
any store", because those two need different sentences and only one of them is good news.

A DEVICE WE CANNOT PLACE IS STILL A DEVICE WE OWE. An unplaced row (the portal's store spelling
resolved to nothing) is NOT silently dropped into a bounded caller's list and NOT hidden from an
unbounded one: it is reported in its own count and reaches the company-wide read, where somebody can
map the spelling. A bounded caller cannot be shown it, because we cannot say it is theirs.

Proof: `backend/harness_trade_in_return.py` (the fold) · `backend/tests/integration/
test_trade_in_returns.py` (the route, the dashboard and both tenants).
"""
from datetime import date

from app.modules.commcalc import trade_in_return_feed as feed

SCHEMA = "commcalc"
TABLE = "trade_in_return"

#: The org config column a tenant declares its own cut-off weekday in (Monday=0). Spelled ONCE.
WEEKDAY_COLUMN = "trade_in_return_due_weekday"
CONFIG_TABLE = "accessory_config"

#: What a read returns per row, beside the stored facts. DERIVED, never stored (see the module note).
DERIVED_FIELDS = ("due_effective", "due_basis", "due_declared", "due_state", "days_left")

#: How many rows one read will fold. A send-back list is a worklist, not an archive; a bigger window
#: is a narrower filter's job, and the answer says when it was reached rather than quietly truncating.
MAX_ROWS = 5000


def due_weekday(config):
    """THE tenant's return cut-off weekday (Monday=0), or the house default.

    A POLICY with a house default, which RULE TWO permits and the 2026-10-30 vocabulary ban does not
    touch: this is a rule about when we ship, not a word a tenant uses for their own things. An
    out-of-range or unreadable declaration falls back to the default rather than producing no deadline
    at all — refusing here would turn one bad config cell into an entire tenant's list reading
    `undated`, which is a worse answer than the house cut-off.
    """
    try:
        v = (config or {}).get(WEEKDAY_COLUMN)
    except Exception:                                        # pragma: no cover - purity guard
        return feed.RETURN_WEEKDAY_DEFAULT
    if v is None or isinstance(v, bool):
        return feed.RETURN_WEEKDAY_DEFAULT
    try:
        n = int(v)
    except (TypeError, ValueError):
        return feed.RETURN_WEEKDAY_DEFAULT
    return n if 0 <= n <= 6 else feed.RETURN_WEEKDAY_DEFAULT


def _in_bound(row, store_keys):
    """Is this row inside the caller's bound? `None` = unrestricted. Written as an explicit
    `is None` test and never as `if store_keys:` — an empty set is FALSY, and reading that as "no
    filter" is precisely how a bounded caller is served everybody's rows."""
    if store_keys is None:
        return True
    return feed.norm(row.get("store_key") or row.get("store_code")) in store_keys


def in_window(row, since=None, until=None) -> bool:
    """Is this device inside the window the caller asked for?

    A ROW WITH NO TRADE DATE IS NOT A ROW OUTSIDE THE WINDOW. It is a row whose date we do not have,
    and it survives every window — because a filter that drops it removes precisely the devices
    whose deadline could not be derived, which are the ones a human has to look at. A SQL `gte` on a
    NULL column answers False and would have done the opposite; see `read_rows` for the measurement.
    """
    d = feed.as_date((row or {}).get("trade_date"))
    if d is None:
        return True
    lo, hi = feed.as_date(since), feed.as_date(until)
    if lo is not None and d < lo:
        return False
    if hi is not None and d > hi:
        return False
    return True


def board_rows(rows, *, store_keys, today=None, weekday=None, states=None, include_done=False,
               since=None, until=None):
    """PURE fold: landed rows → the send-back list, soonest deadline first, plus its counts.

    `store_keys` and the day are REQUIRED keywords for the same reason: the bound belongs to the
    server and the day belongs to the tenant's zone (§COMMCALC-53), and a caller that has not asked
    either authority must not be able to answer.
    """
    t = feed.as_date(today) or date.today()
    wd = weekday if isinstance(weekday, int) and 0 <= weekday <= 6 else feed.RETURN_WEEKDAY_DEFAULT
    want = {str(s) for s in states} if states else None
    out = []
    received = closed = undated = unplaced = overdue = 0
    for raw in rows or []:
        r = dict(raw or {})
        if not _in_bound(r, store_keys):
            continue
        if not in_window(r, since, until):
            continue
        if feed.is_received(r):
            received += 1
            if not include_done:
                continue
        elif feed.is_closed(r):
            closed += 1
            if not include_done:
                continue
        due, basis = feed.return_due(r.get("due_date"), trade_date=r.get("trade_date"), weekday=wd)
        state = feed.due_state(due, today=t)
        if basis == feed.DUE_UNDATED:
            undated += 1
        if state == feed.STATE_OVERDUE:
            overdue += 1
        if not (r.get("store_code") or "").strip():
            unplaced += 1
        r["due_effective"] = due.isoformat() if due else None
        r["due_basis"] = basis
        # The WORD a surface prints, folded once here so the screen, the export and the dashboard
        # cannot describe one deadline three ways (§COMMCALC-103's words rule).
        r["due_declared"] = basis in feed.DECLARED_BASES
        r["due_state"] = state
        r["days_left"] = (due - t).days if due else None
        if want is not None and state not in want:
            continue
        out.append(r)
    # Soonest first, and a row with NO deadline sorts LAST rather than first. Sorting it first would
    # put the rows nobody can schedule at the top of a worklist ordered by urgency, which is a
    # different claim from the one it is: that they need a human, not that they need shipping today.
    out.sort(key=lambda r: (r["due_effective"] is None, r["due_effective"] or "", r.get("reference") or ""))
    return {"rows": out[:MAX_ROWS], "truncated": len(out) > MAX_ROWS, "total": len(out),
            "bounded": store_keys is not None, "received": received, "closed": closed,
            "undated": undated, "unplaced": unplaced, "overdue": overdue,
            "weekday": wd, "today": t.isoformat()}


def org_config(client, org_id):
    """The org's own trade-in config row, or {}. Guarded: a config read that raises must not take the
    whole list down, and the house default is the documented answer when there is no row."""
    try:
        got = (client.schema(SCHEMA).table(CONFIG_TABLE).select("*")
               .eq("org_id", org_id).limit(1).execute().data) or []
        return got[0] if got else {}
    except Exception:
        return {}


def read_rows(client, org_id, *, source_id=None):
    """The landed rows for one org, through the platform's shared paged read.

    Paged through `core.feed_read` because a private loop here would be the unordered-paging defect
    §CORE-05 exists to prevent — a third of a feed served twice and a third never. `table_reader`
    hands it a FRESH builder per page, which is the half of that contract a hand-written loop gets
    wrong (a reused postgrest builder re-requests one window forever).

    THE WINDOW IS DELIBERATELY NOT APPLIED HERE, and this is a defect found by this feature's own
    integration tests before it shipped. The first cut filtered `trade_date` with `gte`/`lte` in the
    query, and SQL comparison against NULL is never true — so every device whose trade date the
    portal did not give was silently dropped from a windowed read. Those are exactly the devices
    whose deadline cannot be derived: the rows that most need a human were the ones the filter
    removed, and the list looked complete. The window now belongs to the fold, where "a row with no
    date is not a row OUTSIDE the window" can be stated, tested and read.
    """
    from app.modules.core import feed_read as fr

    def _apply(q):
        q = q.eq("org_id", org_id)
        if source_id:
            q = q.eq("source_id", source_id)
        return q

    return fr.read_all(fr.table_reader(client, SCHEMA, TABLE)(_apply))


def outstanding(client, org_id, *, store_keys, today=None, since=None, until=None, states=None,
                include_done=False, source_id=None):
    """THE answer both surfaces read: which devices this caller's stores must still send back.

    Called by `commcalc.router` (the report) and by `core.router.employee_dashboard` (the rep's own
    widget). Neither queries the table itself — see the module note for why that is the whole point.

    Never raises: a table that is not there yet (the migration has not been applied) answers as an
    empty list with `available: False`, because a feature must degrade until its migration lands and
    a rep's dashboard may not 500 on it.
    """
    cfg = org_config(client, org_id)
    try:
        rows = read_rows(client, org_id, source_id=source_id)
        available = True
    except Exception as exc:
        rows, available = [], False
        note = str(exc)
    res = board_rows(rows, store_keys=store_keys, today=today, weekday=due_weekday(cfg),
                     states=states, include_done=include_done, since=since, until=until)
    res["available"] = available
    if not available:
        # NAMED, never a silent empty list: "nothing to send back" and "we could not read the table"
        # are different answers and the second one is an operator's job.
        # NO INTERNALS IN THE SENTENCE A TENANT READS. An earlier draft named the migration number
        # here, and the setup-internals boundary (§19.36) refused it: a key the boundary does not
        # read cannot carry platform internals, because nothing would strip them on the way out. The
        # operator-facing specifics go in `detail`, which IS a message key and IS neutralized.
        res["unavailable_reason"] = ("this list could not be read just now, so it is not a "
                                     "measurement — nothing here means nothing is outstanding")
        res["detail"] = note[:200]
    return res
