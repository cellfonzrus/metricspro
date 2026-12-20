#!/usr/bin/env python3
"""
PROOF HARNESS — A PAGED READ IS A READ OF THE DATA (index §19.48, §CORE-05)
========================================================================

The lock `app/modules/core/feed_read.py` has named in its own docstring since 2026-10-06 and which
did not exist until 2026-10-14.

OWNER REPORT 2026-10-14, verbatim: *"do tehy mean there is only ne accoutn for 27 lines"* — about a
Store Takeover Evaluation row claiming **27 activated lines** on one subscriber account, with the
same five IMEIs printed three times over. The account carries **nine**.

THE CLASS, not the instance:

    **`OFFSET` / `range()` paging without an `ORDER BY` pages an UNORDERED set, so the backend may
    serve one row in two pages and never serve another at all.**

Postgres promises no row order without `ORDER BY` and does not have to — each page is a fresh plan.
Measured live 2026-10-14, `commcalc.prospect_feed_row`, one prospect holding 137,374 rows:

    no ORDER BY   → 137,374 rows returned, 88,294 distinct, 49,080 duplicate copies, 49,080 never served
    order=id.asc  → 137,374 rows returned, 137,374 distinct, 0 duplicates, 0 missing

A third of the feed was invisible to every surface reading it while another third was counted twice,
and nothing reported a problem: the loop still ended on a short page and still returned a plausible
count. That is the §19.48 failure mode again — a read that is wrong QUIETLY — and worse, because a
literal ceiling at least drops the same rows every time.

WHAT THIS PROVES

 A. THE ONE HOME PAGES ON A STABLE KEY. Driven over a fake backend that models PostgREST: when a
    read is ordered it serves a sorted slice, and when it is NOT it serves an arbitrarily permuted
    one — exactly what the live measurement above found. §A2 is the ARMED detector: it FAILS against
    the pre-fix module, because an unordered loop over that backend really does duplicate and lose
    rows.

 B. IT CANNOT UN-WIRE. Source checks: one `.range(` in the module and an `.order(` before it, the
    key is a named constant rather than spelled at the call, and the module still carries no row
    ceiling (the §19.48 invariant this file also now locks).

 C. THE SIBLINGS ARE COUNTED, NOT ASSUMED AWAY. An AST scan counts every `range()` read in
    `backend/app` with no `.order()` in its chain, and `PINNED_UNORDERED` must EQUAL that count:
    a new one fails the build, and fixing one requires lowering the pin in the same commit. The
    number is the honest state of the platform, not a claim that the platform is fixed. Negative
    controls prove the detector can tell an ordered chain from an unordered one.

 D. THE DUPLICATE LOOP IS GONE. `recovery/engine.py` kept its own copy of the page loop — its own
    docstring already warned that "with no ORDER BY, WHICH rows vanished was arbitrary from one call
    to the next" and it paged without one anyway. It dereferences the one home now.

 E. A PAGE CARRIES ON FROM THE LAST ROW (owner 2026-12-09). `OFFSET n` asks the database to produce
    n rows and throw them away, so a whole-feed read costs the SQUARE of its size and no index can
    fix the shape of the question. Measured live with migration 1153's index in place, on one
    tenant's 46,099-row November `raw_mi`: page 2 is an Index Scan at 5.8 ms, page 41 is a bitmap
    scan plus an external merge Sort ON DISK at 77 ms, producing 41,000 rows to return 1,000.

    §E proves the cursor (`key > last`) reads each row ONCE over a 50-page feed, and proves the four
    shapes that CANNOT carry one — a narrow select, a key that may tie, a null key, a builder whose
    order cannot be read — still return the whole feed, by offset, in the same order. That fallback
    is not a silent degrade: both shapes answer with the same rows, so only the speed is at stake.
    Each decision has its negative control, and the fake models the real builder's query string
    (`request.params`) because a fake that cannot answer the question the module asks would prove
    the shape production does not use.

DB-free, no I/O, no network.
"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.core import feed_read as FR            # noqa: E402
from app.modules.core import module_graph as MG         # noqa: E402

APP = os.path.join(HERE, "app")
# WHICH FILE IS THE ONE HOME is not spelled here — it is read from the module graph, the one home
# for "which file answers this question". A lock carrying its own copy of that fact is the §19.18
# defect wearing a lock's hat, and the graph guard's own check H2 fails the build over it.
ONE_HOME = os.path.join(HERE, MG.FACTS["complete_feed_read"]["homes"][0])
RECOVERY = os.path.join(APP, "modules", "recovery", "engine.py")
SRC = open(ONE_HOME).read()

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ok   " if cond else "  FAIL ") + name + (("  [" + str(detail) + "]") if detail else ""))


# ══ A FAKE BACKEND THAT BEHAVES LIKE THE REAL ONE ═════════════════════════════════════════════════
# The point of the fake is the UNSTABLE case. A paged read of an unordered set is not "random" in a
# way a test can wave at — it is a different permutation per page, which is why one row comes twice
# and another never comes. `permute` models that deterministically (a rotation by page index), so the
# detector is reproducible while still being the real failure.
class FakeResp:
    def __init__(self, data):
        self.data = data


class FakeRequest:
    """The ONE piece of a postgrest builder the module introspects: its query string. Verified
    against the installed 2.34.0 — `.order('period')` puts `order='period.asc'` on
    `request.params`, and a second `.order` appends to it. A fake without this sends every check
    down the offset path, which would prove the shape production does NOT use."""

    def __init__(self):
        self.params = {}


class FakeQuery:
    """Models a postgrest builder: `.order()` APPENDS (verified against the installed library's
    `base_request_builder.order`, which concatenates onto any existing order), `.range()` sets the
    window, `.gt()` filters, `.limit()` takes a prefix, `.execute()` serves it."""

    def __init__(self, table, log):
        self.t, self.log, self.orders, self.win = table, log, [], None
        self.after, self.lim = None, None
        self.request = FakeRequest()

    def _params(self):
        req = getattr(self, "request", None)
        return getattr(req, "params", {}) if req is not None else {}

    def order(self, column, desc=False):
        self.orders.append(column)
        prev = self._params().get("order")
        term = f"{column}.{'desc' if desc else 'asc'}"
        self._params()["order"] = f"{prev},{term}" if prev else term
        self.log.append(("order", column))
        return self

    def gt(self, column, value):
        self.after = (column, value)
        self._params()[column] = f"gt.{value}"
        self.log.append(("gt", column, value))
        return self

    def limit(self, size):
        self.lim = size
        self._params()["limit"] = str(size)
        self.log.append(("limit", size))
        return self

    def range(self, a, b):
        self.win = (a, b)
        self.log.append(("range", a, b))
        return self

    def execute(self):
        at = self.t.raise_at
        if at is not None and ((self.win and self.win[0] == at)
                               or (self.after and self.t.served >= at)):
            raise RuntimeError("backend said no")
        rows = self.t.serve(self.orders, self.win, after=self.after, limit=self.lim)
        self.t.pages += 1
        self.t.served += len(rows)
        return FakeResp(rows)


class FakeTable:
    def __init__(self, rows, stable=True, raise_at=None):
        self.rows, self.stable, self.raise_at = list(rows), stable, raise_at
        self.pages, self.log = 0, []
        #: rows the backend had to PRODUCE, which is what an OFFSET charges for and a cursor does
        #: not — the whole point of §E.
        self.produced = 0
        self.served = 0

    def _ordered(self, orders):
        if orders:
            # NULLs LAST on an ascending order, as Postgres does, and never an error.
            def _k(r):
                return tuple((1, "") if r.get(c) is None else (0, r.get(c)) for c in orders)
            return sorted(self.rows, key=_k)
        if self.stable:
            return list(self.rows)
        # UNORDERED: a different permutation for every page the caller asks for.
        n = len(self.rows)
        k = (self.pages * 37 + 11) % max(1, n)
        return self.rows[k:] + self.rows[:k]

    def serve(self, orders, win, after=None, limit=None):
        body = self._ordered(orders)
        if after:
            col, val = after
            # `col > value` is NULL for a null column, so Postgres excludes that row. The fake must
            # too, or it hides the one shape a cursor cannot see.
            body = [r for r in body if r.get(col) is not None and r.get(col) > val]
        if win:
            a, b = win
            self.produced += b + 1              # an OFFSET produces and discards everything before
            return body[a:b + 1]
        if limit is not None:
            self.produced += min(limit, len(body))
            return body[:limit]
        self.produced += len(body)
        return body

    def factory(self):
        return lambda: FakeQuery(self, self.log)


def rows_of(n):
    return [{"id": i, "period": "2026-%02d" % (1 + i % 9), "v": i * 2} for i in range(n)]


print("══ A. THE ONE HOME PAGES ON A STABLE KEY ══════════════════════════════════════════════════")

t = FakeTable(rows_of(2500))
got = FR.read_all(t.factory(), page=1000)
check("A1 a stable backend: every row once, in key order, from a short final page",
      len(got) == 2500 and [r["id"] for r in got] == list(range(2500)) and t.pages == 3)

unstable = FakeTable(rows_of(2500), stable=False)
got = FR.read_all(unstable.factory(), page=1000)
ids = [r["id"] for r in got]
check("A2 ARMED — an UNORDERED backend still yields every row exactly once "
      "(this is the live 49,080-duplicate defect; it FAILS against the pre-fix module)",
      len(ids) == 2500 and len(set(ids)) == 2500,
      f"{len(ids)} rows, {len(set(ids))} distinct, {len(ids) - len(set(ids))} duplicate copies")

exact = FakeTable(rows_of(2000))
got = FR.read_all(exact.factory(), page=1000)
check("A3 a feed that is an exact multiple of the page size terminates on an empty page",
      len(got) == 2000 and exact.pages == 3)

t4 = FakeTable(rows_of(1200))
FR.read_all(t4.factory(), page=1000)
_windows = [i for i, c in enumerate(t4.log) if c[0] in ("range", "limit")]
check("A4 the order is applied BEFORE the window on every page, never after",
      bool(_windows) and all(any(c[0] == "order" for c in t4.log[:i]) for i in _windows),
      t4.log)


class PreOrdered(FakeTable):
    def factory(self):
        return lambda: FakeQuery(self, self.log).order("period")


t5 = PreOrdered(rows_of(1100))
_got5 = FR.read_all(t5.factory(), page=1000)
check("A5 a caller's own order is KEPT and the key appended after it, so its sort survives and "
      "becomes total",
      [x[1] for x in t5.log if x[0] == "order"][:2] == ["period", FR.ORDER_KEY])
check("A5b …and such a read pages by OFFSET, because the caller's order wins at the database so "
      "`key > last` is not the next page — every row still arrives exactly once",
      len(_got5) == 1100 and len({r["id"] for r in _got5}) == 1100
      and [c for c in t5.log if c[0] == "range"] and not [c for c in t5.log if c[0] == "gt"])

try:
    FR.read_all(FakeTable(rows_of(10)).factory(), order="")
    bad = True
except FR.IncompleteRead as e:
    bad, msg = False, str(e)
check("A6 a read with no order key is REFUSED, not served unordered", not bad and "stable order" in msg)

try:
    FR.read_all(FakeTable(rows_of(2500), raise_at=1000).factory(), page=1000)
    bad = True
except FR.IncompleteRead as e:
    bad, msg = False, str(e)
check("A7 a failed page raises IncompleteRead naming the offset and the key — never a short answer",
      not bad and "1000" in msg and FR.ORDER_KEY in msg and "loses rows" in msg)

check("A8 an empty feed is an empty list, not an error", FR.read_all(FakeTable([]).factory()) == [])

print("\n══ B. IT CANNOT UN-WIRE ═══════════════════════════════════════════════════════════════════")

check("B1 one window call of each shape in the one home, each with an `.order(` on its chain",
      SRC.count(".range(") == 1 and ".order(key).range(" in SRC
      and SRC.count(".order(key).limit(page)") == 1 and SRC.count(".gt(key, cursor)") == 1)
check("B2 the key is a named constant, not spelled at the call site",
      'ORDER_KEY = "id"' in SRC and "order: str = ORDER_KEY" in SRC)
_READ_ALL_SRC = SRC.split("def read_all")[1].split("\ndef ")[0]
check("B3 §19.48 still holds — the only `limit` is the PAGE SIZE, and no caller can pass a ceiling",
      "limit=" not in _READ_ALL_SRC                       # no row-ceiling parameter, ever
      and _READ_ALL_SRC.count(".limit(") == 1              # one window call…
      and ".limit(page)" in _READ_ALL_SRC                  # …and it is the page size, not a literal
      and "MAX_PAGES" in SRC)
check("B4 the live measurement is recorded where the next reader will see it",
      "88,294" in SRC and "49,080" in SRC)

print("\n══ C. THE SIBLINGS ARE COUNTED, NOT ASSUMED AWAY ══════════════════════════════════════════")


def chain_has_order(call):
    """Walk the receiver chain of a `.range(...)` call looking for `.order(...)` on it."""
    cur = call.func.value if isinstance(call.func, ast.Attribute) else None
    while cur is not None:
        if isinstance(cur, ast.Call) and isinstance(cur.func, ast.Attribute):
            if cur.func.attr == "order":
                return True
            cur = cur.func.value
        elif isinstance(cur, ast.Attribute):
            cur = cur.value
        else:
            return False
    return False


def unordered_range_sites(tree):
    out = []
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "range" and not chain_has_order(n)):
            out.append(n.lineno)
    return out


# THE PIN. Measured 2026-10-14 over `backend/app`, the one home excluded. It may only go DOWN, and
# the equality is deliberate: converting a loop to the one home means lowering this number in the
# same commit, so the count on screen is always the real one.
PINNED_UNORDERED = 94   # 95 -> 94 on 2026-12-19: payables/owed_read.vendor_rows no longer cuts its
                        # own pages — the processor-fed owed read goes through the one home
                        # (index §PAYABLES-04.5). 98 -> 95 on 2026-10-27: payables/engine.py no longer cuts its own pages —
                        # the build source read and the two store-resolution reads now go through
                        # `core/feed_read.read_all` (index §PAYABLES-01.6). 99 -> 98 on 2026-10-14:
                        # router._ad_sales no longer pages raw_sales itself (index §19.55)

sites = {}
for dirpath, _dirs, files in os.walk(APP):
    for fn in files:
        if not fn.endswith(".py"):
            continue
        p = os.path.join(dirpath, fn)
        if os.path.realpath(p) == os.path.realpath(ONE_HOME):
            continue
        try:
            tree = ast.parse(open(p).read())
        except SyntaxError:
            continue
        hits = unordered_range_sites(tree)
        if hits:
            sites[os.path.relpath(p, HERE)] = hits

total = sum(len(v) for v in sites.values())
check(f"C1 every unordered paged read in backend/app is counted — the pin is {PINNED_UNORDERED}",
      total == PINNED_UNORDERED,
      f"found {total} in {len(sites)} files"
      + ("" if total == PINNED_UNORDERED else
         " — if you FIXED one, lower PINNED_UNORDERED; if you ADDED one, it reads the feed wrong"))
# ── C5 THE SAME DEFECT WEARING AN ORDER (added 2026-12-19, index §PAYABLES-04.5) ─────────────────
# C1 counts a paged read with NO order. It does not count one ordered on a column that can have
# TIES, and that is just as wrong: `.order("payment_date").range(...)` pages an order that is only
# partial, so the rows sharing a date have no position of their own and the backend is free to put
# them in a different place on every request. MEASURED LIVE 2026-12-19 on the house org's December
# cash calendar, against a table nothing was writing to: three successive reads of the same window
# returned $291,655.15, $312,712.39 and $341,146.07. The read was drawing a different sample each
# time — serving some rows twice and never serving others — and the lock that exists to catch
# exactly this said nothing, because the chain HAD an `.order()`. A guard that counts one shape of a
# defect and not another is a guard that reports a clean build over a wrong figure (§CORE-10).
#
# `ORDER_KEY` is the only column this platform knows to be unique (see the one home's own note), so
# it is the only order that makes a paged read total. Everything else is pinned and may only shrink.
_UNIQUE_ORDERS = (FR.ORDER_KEY,)


def order_columns(call):
    """Every literal column named by an `.order(...)` on this `.range(...)` call's receiver chain."""
    cols, cur = [], call.func.value if isinstance(call.func, ast.Attribute) else None
    while cur is not None:
        if isinstance(cur, ast.Call) and isinstance(cur.func, ast.Attribute):
            if cur.func.attr == "order":
                for a in cur.args:
                    if isinstance(a, ast.Constant) and isinstance(a.value, str):
                        cols.append(a.value)
            cur = cur.func.value
        elif isinstance(cur, ast.Attribute):
            cur = cur.value
        else:
            break
    return cols


def tied_order_sites(tree):
    """`.range(...)` calls ordered ONLY by columns that can have ties — the C1 defect with a
    partial order in front of it. A chain naming the unique key anywhere is sound, whatever else it
    orders by first, because the key breaks every remaining tie."""
    out = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "range"):
            continue
        cols = order_columns(n)
        if cols and not any(c in _UNIQUE_ORDERS for c in cols):
            out.append(n.lineno)
    return out


# THE SECOND PIN. Measured 2026-12-19 over `backend/app`, the one home excluded. DOWN ONLY.
PINNED_TIED_ORDER = 8   # Measured 2026-12-19, and EXCUSED RATHER THAN FIXED — said plainly, with
                        # what each one risks, because a silent excuse is how a count becomes
                        # furniture:
                        #   · asset/router.py x3 and asset/invoice_due.py — the ASSET module, which
                        #     has its own owner. The two listing pages show a row twice across a
                        #     page boundary rather than mis-totalling anything; invoice_due.py:198
                        #     walks a whole feed ordered by `due_date` and IS the same money defect
                        #     this change fixed in payables.
                        #   · pos/commcalc_feed.py x2 — the POS module; the `sale_id`+`created_at`
                        #     chain is still a partial order, because neither column is unique.
                        #   · core/encryption_backfill.py and scripts/… — one-shot backfills over
                        #     `created_at`, where a re-served row is re-encrypted idempotently and a
                        #     missed one is caught by the next run.
                        # None of them answers the question this PR's reads answer, so none is a
                        # sibling to fix here; they are reported with the measurement and this pin
                        # is what stops the class from growing while they wait. DOWN ONLY.

tied = {}
for dirpath, _dirs, files in os.walk(APP):
    for fn in files:
        if not fn.endswith(".py"):
            continue
        p = os.path.join(dirpath, fn)
        if os.path.realpath(p) == os.path.realpath(ONE_HOME):
            continue
        try:
            tree = ast.parse(open(p).read())
        except SyntaxError:
            continue
        hits = tied_order_sites(tree)
        if hits:
            tied[os.path.relpath(p, HERE)] = hits

tied_total = sum(len(v) for v in tied.values())
check(f"C5 every paged read ordered ONLY on a column that can have ties is counted — the pin is "
      f"{PINNED_TIED_ORDER}", tied_total == PINNED_TIED_ORDER,
      f"found {tied_total} in {len(tied)} files: "
      + "; ".join(f"{k}:{v}" for k, v in sorted(tied.items()))
      + ("" if tied_total == PINNED_TIED_ORDER else
         " — a partial order is not an order; page on the table's unique key"))
check("C6 ARMED: the tie detector really tells a unique order from a partial one",
      tied_order_sites(ast.parse('q.order("payment_date").range(0, 999)')) == [1]
      and tied_order_sites(ast.parse('q.order("id").range(0, 999)')) == []
      and tied_order_sites(ast.parse('q.order("tx_date").order("id").range(0, 999)')) == []
      and tied_order_sites(ast.parse('q.range(0, 999)')) == [])

check("C2 the one home itself is not on that list", not any(
    os.path.realpath(os.path.join(HERE, f)) == os.path.realpath(ONE_HOME) for f in sites))

_NEG_ORDERED = "rows = q.order('id').range(start, start + page - 1).execute().data"
_NEG_UNORDERED = "rows = q.range(start, start + page - 1).execute().data"
_NEG_ORDER_LAST = "rows = q.range(0, 99).order('id').execute().data"
check("C3 negative controls — the detector tells an ordered chain from an unordered one, and does "
      "not accept an order applied AFTER the window",
      unordered_range_sites(ast.parse(_NEG_ORDERED)) == []
      and len(unordered_range_sites(ast.parse(_NEG_UNORDERED))) == 1
      and len(unordered_range_sites(ast.parse(_NEG_ORDER_LAST))) == 1)
check("C4 …and a plain `range(10)` loop is not mistaken for a paged read",
      unordered_range_sites(ast.parse("for i in range(10):\n    pass\n")) == [])

print("\n══ D. THE DUPLICATE LOOP IS GONE ══════════════════════════════════════════════════════════")

REC = open(RECOVERY).read()
check("D1 recovery/engine.py has no page loop of its own left",
      ".range(" not in REC and "while start" not in REC and "start += page" not in REC)
check("D2 …it dereferences the one home instead",
      "feed_read" in REC and "read_all(" in REC)
check("D3 …and all three appeal evidence reads are still org-scoped",
      REC.count("org_id=org_id") == 3)

print("\n══ E. A PAGE CARRIES ON FROM THE LAST ROW ═════════════════════════════════════════════════")
# Measured live 2026-12-09 with migration 1153's (org_id, period, id) index in place, one tenant's
# November raw_mi = 46,099 rows: page 2 (`offset 1000`) is an Index Scan at 5.8 ms; page 41
# (`offset 40000`) is a bitmap scan plus an external merge Sort ON DISK at 77 ms, producing 41,000
# rows to return 1,000. `OFFSET n` charges for n rows by definition, so the fix is the cursor.

deep = FakeTable(rows_of(50_000))
got = FR.read_all(deep.factory(), page=1000)
check("E1 a 50-page feed reads each row ONCE (an offset would produce 1,275,000 to serve 50,000)",
      len(got) == 50_000 and deep.produced == 50_000, f"{deep.produced} rows produced")
check("E2 …and every row arrives exactly once, in key order",
      [r["id"] for r in got] == list(range(50_000)))

t_cur = FakeTable(rows_of(2500))
FR.read_all(t_cur.factory(), page=1000)
check("E3 the second page asks for the rows AFTER the first page's last key, with no window",
      ("gt", FR.ORDER_KEY, 999) in t_cur.log and not [c for c in t_cur.log if c[0] == "range"],
      t_cur.log[:6])

# ── the shapes a cursor CANNOT cut. Each must still return the whole feed, by offset. ───────────
narrow = FakeTable([{"amount": i} for i in range(2500)])
got = FR.read_all(narrow.factory(), page=1000)
check("E4 rows that do not carry the key (a narrow `select`) page by offset, whole",
      len(got) == 2500 and [c for c in narrow.log if c[0] == "range"])

ties = FakeTable([{"period": "2026-%02d" % (1 + i % 9), "v": i} for i in range(2500)])
got = FR.read_all(ties.factory(), page=1000, order="period")
check("E5 a key that is not the declared unique one pages by offset — a tie at the boundary would "
      "SKIP every row sharing it, which is wrong rather than slow",
      len(got) == 2500 and not [c for c in ties.log if c[0] == "gt"])


class NullsFirst(FakeTable):
    def _ordered(self, orders):
        if not orders:
            return list(self.rows)
        return sorted(self.rows, key=lambda r: (0, 0) if r.get(orders[0]) is None
                      else (1, r[orders[0]]))


_nrows = rows_of(2500)
_nrows[10]["id"] = None
nulls = NullsFirst(_nrows)
got = FR.read_all(nulls.factory(), page=1000)
check("E6 a null key seen in a page ends the cursor — `key > x` is NULL for it, so a cursor would "
      "drop that row from every later page",
      len(got) == 2500 and [c for c in nulls.log if c[0] == "range"])


class Opaque(FakeQuery):
    def __init__(self, table, log):
        super().__init__(table, log)
        del self.request


class OpaqueTable(FakeTable):
    def factory(self):
        return lambda: Opaque(self, self.log)


op = OpaqueTable(rows_of(2500))
got = FR.read_all(op.factory(), page=1000)
check("E7 a builder that cannot say what it orders by gets the SLOW shape, not the benefit of the "
      "doubt",
      len(got) == 2500 and [c for c in op.log if c[0] == "range"]
      and not [c for c in op.log if c[0] == "gt"])

check("E8 the fallback returns the same rows as the cursor would, in the same order",
      [r["v"] for r in FR.read_all(FakeTable(rows_of(2500)).factory(), page=1000)]
      == [r["v"] for r in FR.read_all(OpaqueTable(rows_of(2500)).factory(), page=1000)])

# ── the three decisions, each with its negative control ─────────────────────────────────────────
check("E9 only the declared key may carry a cursor",
      FR.may_carry_on(FR.ORDER_KEY) is True and FR.may_carry_on("period") is False
      and FR.may_carry_on("") is False)
check("E10 `cursor_of` reads the DATA: ascending and complete yields the last value; a null, a "
      "descent, mixed types, no key and an empty page all refuse",
      FR.cursor_of([{"id": 1}, {"id": 7}], "id") == (True, 7)
      and FR.cursor_of([{"id": 1}, {"id": None}], "id")[0] is False
      and FR.cursor_of([{"id": 7}, {"id": 1}], "id")[0] is False
      and FR.cursor_of([{"id": 1}, {"id": "x"}], "id")[0] is False
      and FR.cursor_of([{"amount": 1}], "id")[0] is False
      and FR.cursor_of([], "id")[0] is False)
_q_plain = FakeQuery(FakeTable([]), [])
_q_ordered = FakeQuery(FakeTable([]), []).order("period")
check("E11 `cuts_its_own_order` reads the REQUEST, and anything it cannot read answers None (which "
      "pages by offset)",
      FR.cuts_its_own_order(_q_plain) is False
      and FR.cuts_its_own_order(_q_ordered) is True
      and FR.cuts_its_own_order(object()) is None)

check("E12 `table_reader` names the key in its own select, once, and leaves `*` alone",
      FR.with_key("imei,amount") == "imei,amount," + FR.ORDER_KEY
      and FR.with_key("*") == "*" and FR.with_key("") == "*"
      and FR.with_key("imei,id") == "imei,id"
      and FR.with_key("id") == "id")


class SelectSpy:
    """A client stand-in that records the select list `table_reader` really asks for."""

    def __init__(self):
        self.selects = []

    def schema(self, _s):
        return self

    def table(self, _t):
        return self

    def select(self, cols):
        self.selects.append(cols)
        return self


_spy = SelectSpy()
FR.table_reader(_spy, "commcalc", "raw_payment_detail", "imei,amount")()()
check("E13 …and that is what reaches the client, so a narrow read keeps the fast path",
      _spy.selects == ["imei,amount," + FR.ORDER_KEY], _spy.selects)

check("E14 the one-way switch is in the source: a read that has fallen back never returns to the "
      "cursor, so a feed is never paged two ways at once",
      "carry_on = ok" in SRC and SRC.count("carry_on = False") == 1)

print("\n" + "=" * 98)
print(f"{len(PASS)} passed / {len(FAIL)} failed")
if FAIL:
    for f in FAIL:
        print("  FAILED: " + f)
    sys.exit(1)
print("A paged read is a read of the data: one stable key, every row once, the pages cut by carrying "
      "on from the last row where that is sound and by offset where it is not, and the loops that "
      f"still page without any order are counted ({PINNED_UNORDERED}), not assumed away.")
