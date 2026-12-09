"""READ EVERY ROW — the ONE home for "give me all of this feed", with no hard-coded ceiling.

THE CLASS, NOT THE INSTANCE (owner directive 2026-09-20). The instance was "Boost's July commission
is half what the carrier paid". The class is:

    **a read with a literal row ceiling silently becomes a read of PART of the data the day the
    data outgrows the number somebody typed.**

Measured live 2026-10-06, house org: `commcalc.raw_payment_detail` holds **82,999** rows for July
2026. The commission engine's own input loader read it with `.limit(50000)`, so the pay run saw 60%
of the month and computed $60,994.46 of carrier commission where the feed holds $123,700.62 — and
12 of 122 rep logins disappeared entirely. The ceiling was hard-coded in six places with three
different values (50,000 twice, 60,000 three times), not one of them derived from anything, and the
loader wrapped the read in `except: return []` so crossing it looked exactly like an empty month.

`raw_mi` is the next one over: 46,047 rows in September and 45,280 in October, growing ~4,000 a
month. It crosses 50,000 within weeks.

WHAT THIS IS. One paged read loop. `read_all` keeps asking for the next page until a short page says
there are no more, so the row count is a property of the DATA, never of a literal. It replaces the
~20 private copies of the same `range(start, start + page - 1)` loop that already existed across
`asset/`, `account/` and `commcalc/` — each correct on its own, none of them shared, which is the
§19.18 defect in the shape of its own cure.

WHAT IT REFUSES TO DO. There is no `limit=` parameter and no default cap. A caller that genuinely
wants the top N rows is asking a different question and should order and slice explicitly; a caller
that wants "the data" gets the data. `harness_feed_read_lock.py` fails the build if a pay-path read
re-introduces a literal row ceiling.

A PAGED READ WITH NO TOTAL ORDER IS NOT A READ OF THE DATA (owner report 2026-10-14).

The instance: the Store Takeover Evaluation showed one subscriber account carrying **27 activated
lines** in June 2026, the same five IMEIs printed three times over. The account really carries
**nine**. The class is one sentence:

    **`OFFSET`/`range()` paging without an `ORDER BY` pages an UNORDERED set, so the backend may
    serve the same row in two pages and never serve another at all.**

Postgres makes no promise about row order without `ORDER BY`, and it does not have to: a second
page is a second plan on a table another session may have touched. Measured live 2026-10-14 against
`commcalc.prospect_feed_row`, one prospect, 137,374 rows:

| read | rows returned | distinct | duplicate copies | never served |
|---|---|---|---|---|
| no `ORDER BY` (what this loop used to do) | 137,374 | 88,294 | 49,080 | 49,080 |
| `order=id.asc` | 137,374 | 137,374 | 0 | 0 |

So a third of that feed was invisible to every surface reading it while another third was counted
twice, and NOTHING reported a problem: the loop still terminated on a short page and still returned
a plausible row count. This is the §19.48 failure all over again — a read that is wrong quietly —
and it is worse, because a ceiling at least drops the SAME rows every time.

`ORDER_KEY` is therefore applied on every page, and it is appended, so a caller that orders by its
own column keeps that order and gets a total one. A table whose stable key is spelled otherwise
passes `order=`; a read that cannot be ordered RAISES rather than returning a scrambled feed,
because a scrambled feed is indistinguishable from a correct one downstream.

NO DB AND NO NETWORK IN THIS MODULE. The caller hands in a factory that returns a fresh query
builder, so a proof harness drives the same loop over a fake table.

A PAGE CARRIES ON FROM THE LAST ROW — IT DOES NOT COUNT FROM THE START AGAIN (owner 2026-12-09).

`OFFSET n` asks the database to produce n rows and throw them away, so reading a whole feed in pages
costs the SQUARE of its size and no index can fix that: the cost is in the shape of the question.
Measured live 2026-12-09 on `commcalc.raw_mi`, with migration 1153's `(org_id, period, id)` index in
place and one tenant's November holding 46,099 rows:

| page | request | plan | time |
|---|---|---|---|
| 2 | `order by id offset 1000` | Index Scan, no sort | **5.8 ms** |
| 41 | `order by id offset 40000` | Bitmap scan + external merge Sort ON DISK, 41,000 rows read to return 1,000 | **77 ms** |

So the index fixed the early pages and the late ones still pay for every row before them. The ONE
home therefore remembers the last row's key and asks for the rows AFTER it — `where id > :last order
by id limit 1000` — which is a fresh index seek, the same cost on page 1,000 as on page 1, and reads
each row exactly once.

WHEN IT CANNOT, IT PAGES BY OFFSET AS BEFORE, and that is not a silent degrade: both shapes return
the same rows in the same order, so the only thing at stake is the speed. Carrying a cursor is
correct ONLY when the key is unique and is the only thing the rows are ordered by, and three real
shapes here break that:

  · **a narrow `select`** — most call sites name four columns, so the rows do not carry `id` at all
    and there is nothing to carry on from. `table_reader` adds the key to its own select so every
    read that goes through it keeps the fast path;
  · **the caller's own order** — it wins at the database, so `id > last` is not "the next page".
    Detected from the DATA (a page that is not ascending by the key cannot have been cut on it)
    rather than from a promise the caller might stop keeping;
  · **a key that is not unique** — a tie at the page boundary SKIPS every row sharing it, which is
    wrong rather than slow. Only `ORDER_KEY` is declared unique here; any other `order=` pages by
    offset.

The switch is one-way and costs nothing: both shapes read the same total order, so after N rows in
cursor mode `range(N, …)` is exactly the next window.

Proof: `backend/harness_feed_read_lock.py` — the lock this docstring has named since 2026-10-06 and
which did not exist until 2026-10-14. §E is the keyset half.
"""
from __future__ import annotations

# PostgREST serves at most 1,000 rows per request on the hosted tier, so this is the PAGE SIZE —
# how much comes back per round trip — and never a limit on the total. Verified live 2026-10-06:
# an explicit `limit=200000` really does return all 73,678 `raw_comp_report` rows, so the ceiling
# that broke July was ours, not the platform's.
PAGE = 1000

# A page loop must terminate even if a backend keeps serving full pages forever. At PAGE=1000 this
# allows 20 million rows — four orders of magnitude above anything this platform holds — so it can
# only ever fire on a bug, and when it fires it RAISES rather than returning a short answer.
MAX_PAGES = 20_000


class IncompleteRead(RuntimeError):
    """A paged read could not be completed. Raised, never swallowed: a partial feed read must not
    be mistaken for a smaller feed. This is the whole point of the module — the failure mode that
    cost July $62,700 was a read that failed quietly and looked like less data."""


# THE COLUMN THAT MAKES THE PAGING TOTAL. Every table read through this module carries it (verified
# live 2026-10-14: raw_mi, raw_sales, raw_comp_report, raw_payment_detail, store_expenses,
# payment_categories, asset_ledger, prospect_feed_row, carrier_category_map, account_statements all
# have `id`). It is a KEY, not a sort the caller asked for, so it is appended after any order the
# caller set rather than replacing it.
ORDER_KEY = "id"


def may_carry_on(key: str) -> bool:
    """Whether pages may be cut by carrying on from the last value of `key`.

    Only `ORDER_KEY` qualifies. A cursor skips every row that shares the boundary value, so a key
    that can have TIES turns a slow read into a wrong one — and uniqueness is a fact about the
    table, which this module knows for exactly one column (see `ORDER_KEY`). Anything else pages by
    offset, which is slower and always right.
    """
    return str(key or "").strip() == ORDER_KEY


def cuts_its_own_order(q) -> bool | None:
    """Whether the caller's builder ALREADY carries an order: True / False / `None` for cannot tell.

    A caller's own order wins at the database, so `key > last` is then not "the next page" — and
    this is a fact about the REQUEST, which is why it is read from the request rather than guessed
    from the rows that come back. `postgrest`'s builder keeps its query string on `request.params`
    (verified against the installed 2.34.0: `.order('period')` puts `order='period.asc'` there).
    Anything this cannot read answers `None`, and `None` pages by offset — the slow answer, never
    the wrong one.
    """
    try:
        return bool(q.request.params.get("order"))
    except Exception:  # noqa: BLE001 - a builder shaped otherwise is simply not introspectable
        return None


def cursor_of(chunk, key: str):
    """`(ok, value)` — the value to carry on from after this page, or `ok=False` when these rows
    cannot be a cursor.

    Read from the DATA, so it holds whatever the caller does: rows that do not carry the key (a
    narrow `select`), a key that is null on any row, a page that is not ascending by the key (so it
    was cut on some other order the caller asked for first), or values that cannot be compared at
    all. Each of those means the next page is NOT `key > this value`.
    """
    if not chunk:
        return (False, None)
    try:
        vals = [r.get(key) for r in chunk]
    except AttributeError:            # not dict-shaped rows
        return (False, None)
    if any(v is None for v in vals):
        return (False, None)
    try:
        for i in range(len(vals) - 1):
            if vals[i + 1] < vals[i]:
                return (False, None)
    except TypeError:                 # mixed types: no order to carry on from
        return (False, None)
    return (True, vals[-1])


def read_all(make_query, page: int = PAGE, order: str = ORDER_KEY):
    """Every row `make_query()` matches, as one list, oldest page first.

    `make_query()` must return a FRESH query builder each call — postgrest builders carry the range
    they were last given, so reusing one silently re-requests the same window forever.

    `order` is the stable key the pages are cut on (`ORDER_KEY` by default), APPENDED to whatever
    the caller already ordered by. Without it the pages are cut out of an unordered set and rows
    duplicate and vanish — see the module docstring for the live measurement. Passing a falsy
    `order` is refused: there is no such thing as a correct unordered paged read.

    Pages are cut by carrying on from the last row's key (`key > that value`) where that is sound,
    and by offset where it is not — see the module docstring for which shapes cannot carry a cursor
    and why the two answers are the same rows either way.

    Raises `IncompleteRead` rather than returning a partial list, so no caller can mistake a failed
    read for an empty feed, or a scrambled one for the feed.
    """
    page = max(1, int(page or PAGE))
    key = str(order or "").strip()
    if not key:
        raise IncompleteRead(
            "a paged read needs a stable order key — paging an unordered set serves some rows "
            "twice and others never (see this module's docstring); pass order='<column>'")
    out: list = []
    carry_on = may_carry_on(key)      # cut the pages on the key itself where that is sound
    cursor = None
    for _ in range(MAX_PAGES):
        start = len(out)              # the rows already read ARE the offset: the total order is the
                                      # same in both shapes, so switching mid-read loses nothing
        try:
            q = make_query()
            if carry_on and cursor is None and cuts_its_own_order(q) is not False:
                carry_on = False      # the caller orders by its own column first, or the builder
                                      # cannot say: either way `key > last` is not the next page
            if carry_on:
                if cursor is not None:
                    q = q.gt(key, cursor)
                resp = q.order(key).limit(page).execute()
            else:
                resp = q.order(key).range(start, start + page - 1).execute()
        except Exception as e:  # noqa: BLE001 - re-raised as IncompleteRead, never swallowed
            raise IncompleteRead(
                f"paged read failed at offset {start} after {len(out)} rows, ordered by "
                f"'{key}': {e} — if this table has no '{key}' column, pass the column that is its "
                f"stable key; do NOT drop the order, an unordered paged read loses rows") from e
        chunk = resp.data or []
        out.extend(chunk)
        if len(chunk) < page:
            return out
        if carry_on:
            ok, cursor = cursor_of(chunk, key)
            # Not a cursor after all (a narrow select, the caller's own order, a null key). Finish
            # by offset from the rows already in hand — correct, just slower. ONE-WAY: a read never
            # goes back to the cursor, so a feed is never paged two ways at once.
            carry_on = ok
    raise IncompleteRead(
        f"paged read exceeded {MAX_PAGES} pages ({len(out)} rows) — refusing to return a partial feed")


def table_reader(client, schema: str, table: str, select: str = "*"):
    """A `make_query` factory for a Supabase table: `read_all(table_reader(...))`.

    `apply` is an optional callable that adds the filters (`lambda q: q.eq('org_id', org).in_(...)`).
    Kept here so a caller never has to re-type the schema/table/select triple beside its own copy of
    the page loop.
    """
    cols = with_key(select)
    def _factory(apply=None):
        def _make():
            q = client.schema(schema).table(table).select(cols)
            return apply(q) if apply else q
        return _make
    return _factory


def with_key(select: str, key: str = ORDER_KEY) -> str:
    """A select list that names the key, so the rows can carry a cursor (see the module docstring).

    `*` already names it. A narrow list gains it, once, at the end — adding a column to a select
    adds a field to the rows and takes nothing away, so no caller reads less than it asked for.
    """
    cols = str(select or "*").strip()
    if cols in ("", "*") or key in [c.strip() for c in cols.split(",")]:
        return cols or "*"
    return f"{cols},{key}"
