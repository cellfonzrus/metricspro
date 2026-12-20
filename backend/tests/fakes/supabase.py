"""An in-memory stand-in for the Supabase/postgrest client — the ONE database double for tests.

WHY IT EXISTS. There is no staging database (project memory, 2026-10-08): every environment points
at the same live Supabase, so a test that builds a real client is one typo away from writing to
production commission money. The double gives an integration test the real FastAPI app, the real
routers and the real request cycle over rows the test itself seeded.

WHY ONE HOME AND NOT A STUB PER TEST FILE. A hand-rolled stub per test is the duplicate defect the
house rules forbid, wearing a test's hat: two doubles answering "what does .eq() do" will drift, and
the day they disagree the suite lies in the direction nobody is looking. Every double lives here and
its semantics are pinned by tests/unit/test_supabase_double.py.

WHAT IT PROMISES (and nothing beyond it — an unimplemented verb raises rather than guessing):
  • `.schema(name).table(name)` keys a relation as "schema.table"; bare `.table()` means `public`.
  • filters `.eq .neq .in_ .gte .lte .gt .lt .is_` chain and AND together, in any order.
  • `.order(col, desc=) .limit(n) .range(a, b) .single() .maybe_single()`.
  • writes `.insert .upsert .update .delete`, each returning the affected rows. An inserted row
    with no `id` is given one, because every `id` column in this schema defaults to
    `gen_random_uuid()` and the save paths read the new key back out of the response.
  • **a `.delete()` or `.update()` with NO filter is REFUSED** (OutboundWriteRefused). A rebuild
    that lost its filter emptied 11,000 live payable rows once (index §PAYABLES-01); the double will
    not let a test certify that shape as working.
  • reads return deep copies, so a caller cannot mutate the seeded store through a result.

Stdlib only. No network, no credentials, no postgrest import.
"""
from __future__ import annotations

import re
from decimal import Decimal
import copy
import uuid as _uuid
from typing import Any, Dict, Iterable, List, Optional


class OutboundWriteRefused(RuntimeError):
    """An unfiltered update/delete — the shape that empties a table. Refused, never simulated."""


class FakeResponse:
    """Mirrors postgrest's APIResponse surface as far as this codebase uses it: `.data` / `.count`."""

    def __init__(self, data: Any, count: Optional[int] = None):
        self.data = data
        self.count = count

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"FakeResponse(data={self.data!r}, count={self.count!r})"


_MISSING = object()


class _FakeRequest:
    """The one piece of a postgrest builder's request a caller here introspects: its query string."""

    def __init__(self) -> None:
        self.params: Dict[str, str] = {}


def _as_the_column_holds_it(got: Any, val: Any) -> Any:
    """A filter value as the COLUMN would hold it.

    PostgREST receives every filter as text and coerces it to the column's type, so
    `product_code.eq.1212` matches the bigint 1212. The double compares Python values, so without
    this it compared the string "1212" to the int 1212 and answered False for a filter that works in
    production — found while testing the §POS-25 product-code search, 2026-12-19. Only a numeric
    column pulls a numeric string across; everything else is left exactly as the caller wrote it.
    """
    if not isinstance(val, str) or isinstance(got, bool) or got is _MISSING or got is None:
        return val
    if isinstance(got, (int, float, Decimal)):
        try:
            return type(got)(val)
        except (ArithmeticError, TypeError, ValueError):
            return val
    return val


class _Query:
    """One request builder. Filters accumulate; `.execute()` applies them to the seeded rows."""

    def __init__(self, store: Dict[str, List[dict]], key: str, verb: str, payload: Any = None,
                 reads: Optional[List[tuple]] = None, on_conflict: Optional[str] = None):
        self._store = store
        self._key = key
        self._verb = verb
        self._reads = reads
        self._payload = payload
        # THE COLUMNS AN UPSERT CONFLICTS ON, as PostgREST is told them. Honouring this is what makes
        # a write-then-read test real: a route that upserts a per-org config row `on_conflict=org_id`
        # updates that row in production, and a double that matched on `id` alone APPENDED a second
        # row instead — so the later read answered from the stale one and the test passed on a
        # behaviour production does not have.
        self._on_conflict = [c.strip() for c in (on_conflict or "").split(",") if c.strip()]
        self._filters: List[tuple] = []
        self._order: Optional[tuple] = None
        self.request = _FakeRequest()
        self._limit: Optional[int] = None
        self._range: Optional[tuple] = None
        self._single = False
        self._maybe_single = False

    # ── filters ──────────────────────────────────────────────────────────────────────────────
    def eq(self, col: str, val: Any) -> "_Query":
        self._filters.append(("eq", col, val)); return self

    def neq(self, col: str, val: Any) -> "_Query":
        self._filters.append(("neq", col, val)); return self

    def gt(self, col: str, val: Any) -> "_Query":
        self._filters.append(("gt", col, val)); return self

    def gte(self, col: str, val: Any) -> "_Query":
        self._filters.append(("gte", col, val)); return self

    def lt(self, col: str, val: Any) -> "_Query":
        self._filters.append(("lt", col, val)); return self

    def lte(self, col: str, val: Any) -> "_Query":
        self._filters.append(("lte", col, val)); return self

    def in_(self, col: str, vals: Iterable[Any]) -> "_Query":
        self._filters.append(("in", col, list(vals))); return self

    def is_(self, col: str, val: Any) -> "_Query":
        self._filters.append(("is", col, val)); return self

    def like(self, col: str, pattern: str) -> "_Query":
        self._filters.append(("like", col, pattern)); return self

    def ilike(self, col: str, pattern: str) -> "_Query":
        """PostgREST's case-insensitive LIKE. `%` is the only wildcard this codebase uses.

        Added 2026-11-29 while testing the aging report's carrier gate: `asset/router.get_aging`
        composes `.ilike("category", "%On Inventory%")` and the double raised AttributeError, which
        the endpoint surfaced as a 500. A read that works in production must not fail here.
        """
        self._filters.append(("ilike", col, pattern)); return self

    @property
    def not_(self) -> "_Not":
        """PostgREST's negation: `.not_.is_("trans_ts", "null")` = "and it is NOT null".

        The real client exposes `not_` as a PROPERTY returning a builder whose operators negate, so
        the double does the same — a method would pass a test and fail the app. Added 2026-10-31
        while testing the Productivity Insights fix: `commcalc/router._tx` composes exactly this
        call, the double raised AttributeError, and the endpoint's `except` swallowed it into "no
        transaction-time data yet". A read that works in production must not read as absent here.
        """
        return _Not(self)

    def or_(self, expr: str, **_kw) -> "_Query":
        """PostgREST's `or=(a.eq.1,b.is.null)` — a comma-separated list of `col.op.value` terms, of
        which ONE must hold. The real client takes it as the raw string the caller composed, so the
        double parses that same string rather than inventing a kinder signature: a test that proves
        a route works has to prove it works with what the route actually sends.

        A term may also be a nested `and(a.gte.1,a.lte.9)` group, which PostgREST reads as "all of
        these hold" — the product search composes one range group per code width (§POS-25), so a
        double that could not read them would send every product-search test down a path production
        never takes.

        Only the term forms this codebase composes are understood (`eq`, `neq`, `is`, `in`, `like`,
        `ilike`, `gt`, `gte`, `lt`, `lte` and `and(...)`); an unknown one raises rather than quietly
        matching nothing, which is how a row filter that stopped filtering would otherwise pass a
        suite.
        """
        self._filters.append(("or", None, self._or_terms(str(expr or "")))); return self

    @staticmethod
    def _split_top_level(expr: str) -> List[str]:
        """`expr` on its TOP-LEVEL commas — the ones outside any parentheses. A plain `split(",")`
        tears `and(a.gte.1,a.lte.9)` in half and reads the halves as two broken terms."""
        parts, depth, start = [], 0, 0
        for i, ch in enumerate(expr):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 0:
                parts.append(expr[start:i]); start = i + 1
        parts.append(expr[start:])
        return [p for p in (p.strip() for p in parts) if p]

    def _or_terms(self, expr: str) -> List[tuple]:
        """The `or=` list as (op, col, value) tuples `_term` can evaluate. A nested `and(...)` group
        becomes ("and", None, [inner terms])."""
        terms = []
        for part in self._split_top_level(expr):
            if part.startswith("and(") and part.endswith(")"):
                terms.append(("and", None, self._or_terms(part[4:-1])))
                continue
            bits = part.split(".", 2)
            if len(bits) != 3:
                raise NotImplementedError(f"the Supabase double cannot read or_ term {part!r}")
            col, op, raw = bits
            if op == "is":
                terms.append(("is", col, None if raw == "null" else raw))
            elif op in ("eq", "neq", "like", "ilike", "gt", "gte", "lt", "lte"):
                # PostgREST's own grammar: a value carrying a SPACE, a comma or a dot is written
                # inside double quotes, and the quotes are delimiters, not part of the value. The
                # double used to compare them literally, so a filter that works in production
                # matched nothing here — `ma_store_money.read_spiffs` composes exactly this call,
                # over order-type families whose names are several words (§COMMCALC-139), and a
                # double that cannot read them sends every such test down a path production never
                # takes (the §CORE-71 lesson, again). `in` below already stripped them.
                terms.append((op, col, raw[1:-1] if len(raw) > 1 and raw[0] == raw[-1] == '"'
                              else raw))
            elif op == "in":
                terms.append(("in", col, [v.strip('"') for v in raw.strip("()").split(",")]))
            else:
                raise NotImplementedError(f"the Supabase double cannot read or_ operator {op!r}")
        return terms

    # ── shaping ──────────────────────────────────────────────────────────────────────────────
    def order(self, col: str, desc: bool = False, **_kw) -> "_Query":
        self._order = (col, desc)
        # THE QUERY STRING, because a caller may READ it. `core/feed_read` asks the builder whether
        # it already carries an order before it decides to page by cursor (`request.params['order']`
        # on postgrest 2.34.0), so a double that cannot answer sends every test down the offset
        # path and the shape production really uses goes untested — the §CORE-71 lesson that a
        # fixture which cannot occur in production hides the defect that can.
        prev = self.request.params.get("order")
        term = f"{col}.{'desc' if desc else 'asc'}"
        self.request.params["order"] = f"{prev},{term}" if prev else term
        return self

    def limit(self, n: int) -> "_Query":
        self._limit = n; return self

    def range(self, start: int, end: int) -> "_Query":
        self._range = (start, end); return self

    def single(self) -> "_Query":
        self._single = True; return self

    def maybe_single(self) -> "_Query":
        self._maybe_single = True; return self

    # ── execution ────────────────────────────────────────────────────────────────────────────
    def _rows(self) -> List[dict]:
        return self._store.setdefault(self._key, [])

    def _matches(self, row: dict) -> bool:
        for op, col, val in self._filters:
            if op == "or":
                if not any(self._term(row, *t) for t in val):
                    return False
                continue
            if op == "not":
                inner_op, inner_col, inner_val = val
                if self._term(row, inner_op, inner_col, inner_val):
                    return False
                continue
            if not self._term(row, op, col, val):
                return False
        return True

    def _term(self, row: dict, op: str, col: str, val: Any) -> bool:
        """One `col op value` test. Shared by the AND chain and by `or_`, so the two can never
        disagree about what `is null` or `eq` means."""
        if op == "and":
            # A nested `and(...)` group inside an `or=` list: every term in it must hold.
            return all(self._term(row, *t) for t in val)
        got = row.get(col, _MISSING)
        val = _as_the_column_holds_it(got, val)
        if op == "eq":
            return got == val
        if op == "neq":
            return got != val
        if op == "in":
            return got in val
        if op == "is":
            # PostgREST spells IS NULL as the literal `is.null`, and that is the spelling every
            # caller in this codebase uses — `.is_("store_code", "null")`, not `.is_(…, None)`
            # (app/modules/asset/router.py, commcalc/epay_ingest.py, account/statement_engine.py).
            # The double used to compare the STRING "null" to the column and so answered False for
            # every NULL row, silently returning [] for a read that works in production. Found while
            # testing the §POS-17 settings fix, 2026-10-30.
            if val is None or (isinstance(val, str) and val.strip().lower() == "null"):
                return got in (None, _MISSING)
            if isinstance(val, str) and val.strip().lower() in ("true", "false"):
                return bool(got) is (val.strip().lower() == "true")
            return got == val
        if op in ("like", "ilike"):
            if got is _MISSING or got is None:
                return False
            hay, pat = str(got), str(val)
            if op == "ilike":
                hay, pat = hay.lower(), pat.lower()
            # `%` is the wildcard; everything else is literal. `fnmatch` would also treat `*`, `?`
            # and `[...]` as wildcards, which PostgREST does not.
            return re.fullmatch("".join("." + "*" if ch == "%" else re.escape(ch) for ch in pat),
                                hay, re.S) is not None
        if op in ("gt", "gte", "lt", "lte"):
            if got is _MISSING or got is None:
                return False
            if op == "gt":
                return got > val
            if op == "gte":
                return got >= val
            if op == "lt":
                return got < val
            return got <= val
        raise NotImplementedError(f"the Supabase double does not implement filter '{op}'")

    def execute(self) -> FakeResponse:
        if self._verb == "select":
            # One `.execute()` on a select IS one round trip to PostgREST. Recording it is what
            # lets a test assert a COST (index §CORE-22: a page load never queries once per item).
            if self._reads is not None:
                self._reads.append((self._key, tuple(self._filters)))
            out = [copy.deepcopy(r) for r in self._rows() if self._matches(r)]
            if self._order:
                col, desc = self._order
                out.sort(key=lambda r: (r.get(col) is None, r.get(col)), reverse=desc)
            if self._range:
                a, b = self._range
                out = out[a:b + 1]
            if self._limit is not None:
                out = out[: self._limit]
            if self._single:
                if len(out) != 1:
                    raise ValueError(f"single() expected exactly 1 row for {self._key}, got {len(out)}")
                return FakeResponse(out[0], count=1)
            if self._maybe_single:
                return FakeResponse(out[0] if out else None, count=len(out))
            return FakeResponse(out, count=len(out))

        if self._verb in ("insert", "upsert"):
            payload = self._payload if isinstance(self._payload, list) else [self._payload]
            rows = self._rows()
            written = []
            for rec in payload:
                rec = copy.deepcopy(rec)
                if self._verb == "upsert":
                    cols = self._on_conflict or ["id"]
                    existing = next(
                        (r for r in rows
                         if all(c in rec for c in cols)
                         and all(r.get(c) == rec.get(c) for c in cols)), None)
                    if existing is not None:
                        existing.update(rec)
                        written.append(copy.deepcopy(existing))
                        continue
                # POSTGRES GENERATES THE KEY, and a double that does not is a double that lies
                # about the shape of a create. Every `id` column in this schema carries
                # `default gen_random_uuid()`, and the backend's save paths READ the id back out of
                # the insert response (or out of a follow-up select) to attach children to it. A
                # record inserted without one therefore gets one here — modelling the column
                # default, not guessing a verb. An `id` the caller supplied is left exactly as it is.
                if "id" not in rec:
                    rec["id"] = str(_uuid.uuid4())
                rows.append(rec)
                written.append(copy.deepcopy(rec))
            return FakeResponse(written, count=len(written))

        if self._verb == "update":
            if not self._filters:
                raise OutboundWriteRefused(
                    f"update on {self._key} with no filter would rewrite every row — refused")
            touched = []
            for r in self._rows():
                if self._matches(r):
                    r.update(copy.deepcopy(self._payload))
                    touched.append(copy.deepcopy(r))
            return FakeResponse(touched, count=len(touched))

        if self._verb == "delete":
            if not self._filters:
                raise OutboundWriteRefused(
                    f"delete on {self._key} with no filter would empty the table — refused "
                    "(see index §PAYABLES-01)")
            rows = self._rows()
            removed = [copy.deepcopy(r) for r in rows if self._matches(r)]
            self._store[self._key] = [r for r in rows if not self._matches(r)]
            return FakeResponse(removed, count=len(removed))

        raise NotImplementedError(f"the Supabase double does not implement '{self._verb}'")


class _Not:
    """The negating half of `_Query.not_`. One operator call, then control returns to the query.

    It owns no state of its own: each operator records a ("not", None, (op, col, val)) filter on the
    query it wraps and hands the QUERY back, so `.not_.is_(…).eq(…).limit(1)` chains exactly the way
    the real builder does and only the one negated term is inverted. An operator the double does not
    implement raises rather than matching everything — the failure mode a test must never pass under.
    """

    _OPS = ("eq", "neq", "gt", "gte", "lt", "lte", "is_", "in_")

    def __init__(self, query: "_Query"):
        self._query = query

    def _add(self, op: str, col: str, val: Any) -> "_Query":
        self._query._filters.append(("not", None, (op, col, val)))
        return self._query

    def eq(self, col: str, val: Any) -> "_Query":
        return self._add("eq", col, val)

    def neq(self, col: str, val: Any) -> "_Query":
        return self._add("neq", col, val)

    def gt(self, col: str, val: Any) -> "_Query":
        return self._add("gt", col, val)

    def gte(self, col: str, val: Any) -> "_Query":
        return self._add("gte", col, val)

    def lt(self, col: str, val: Any) -> "_Query":
        return self._add("lt", col, val)

    def lte(self, col: str, val: Any) -> "_Query":
        return self._add("lte", col, val)

    def is_(self, col: str, val: Any) -> "_Query":
        return self._add("is", col, val)

    def in_(self, col: str, vals: Iterable[Any]) -> "_Query":
        return self._add("in", col, list(vals))

    def like(self, col: str, pattern: str) -> "_Query":
        return self._add("like", col, pattern)

    def ilike(self, col: str, pattern: str) -> "_Query":
        return self._add("ilike", col, pattern)

    def __getattr__(self, name: str):
        raise NotImplementedError(
            f"the Supabase double does not implement not_.{name}() — implement it here, in the one "
            f"home, rather than stubbing it in a test"
        )


class _Table:
    def __init__(self, store: Dict[str, List[dict]], key: str,
                 reads: Optional[List[tuple]] = None):
        self._store = store
        self._key = key
        self._reads = reads

    def select(self, *_cols, **_kw) -> _Query:
        return _Query(self._store, self._key, "select", reads=self._reads)

    def insert(self, payload: Any, **_kw) -> _Query:
        return _Query(self._store, self._key, "insert", payload, reads=self._reads)

    def upsert(self, payload: Any, **kw) -> _Query:
        return _Query(self._store, self._key, "upsert", payload, reads=self._reads,
                      on_conflict=kw.get("on_conflict"))

    def update(self, payload: dict, **_kw) -> _Query:
        return _Query(self._store, self._key, "update", payload, reads=self._reads)

    def delete(self, **_kw) -> _Query:
        return _Query(self._store, self._key, "delete", reads=self._reads)


class _Rpc:
    """What `rpc()` returns: a builder that does nothing until `.execute()`.

    DELIBERATELY NOT the response itself. The real postgrest client returns a builder here, so every
    caller in this codebase writes `.rpc(...).execute()`; a double that answered `.data` straight
    away would let a caller that forgot `.execute()` pass its tests and fail in production. The
    handler is not run until `.execute()` either, so a route that builds a call and abandons it
    writes nothing — which is what the real client does.
    """

    def __init__(self, handler: Any, params: dict):
        self._handler = handler
        self._params = params

    def execute(self) -> "FakeResponse":
        return FakeResponse(self._handler(self._params))


class _Schema:
    def __init__(self, store: Dict[str, List[dict]], schema: str, rpc_handlers: Dict[str, Any],
                 reads: Optional[List[tuple]] = None):
        self._store = store
        self._schema = schema
        self._rpc = rpc_handlers
        self._reads = reads

    def table(self, name: str) -> _Table:
        return _Table(self._store, f"{self._schema}.{name}", reads=self._reads)

    from_ = table

    def schema(self, name: str) -> "_Schema":
        """Switch schema again, the way the real client does — a NEW handle, never a mutation.

        postgrest-py's `schema()` builds a fresh client sharing the session, so a caller handed a
        schema-bound client (`root.schema("storeops")`) can reach another schema without re-pointing
        the handle it was given. Code that does exactly that is real: `digest_delivery` is handed a
        storeops-bound client and files a `core` inbox item through it. A double that mutated here
        would let that pass while production misdirected every later query (or the reverse).
        """
        return _Schema(self._store, name, self._rpc, reads=self._reads)

    def rpc(self, name: str, params: Optional[dict] = None):
        handler = self._rpc.get(f"{self._schema}.{name}", self._rpc.get(name))
        if handler is None:
            raise NotImplementedError(
                f"no rpc handler seeded for {self._schema}.{name}() — seed one with "
                "FakeSupabase(..., rpc={'name': lambda params: rows}) or seed_rpc()")
        return _Rpc(handler, params or {})


class FakeSupabase:
    """Seed with {"schema.table": [rows]} and optionally {"fn": callable} for rpc().

    `rows` is the test's own data. Nothing is shared between FakeSupabase instances, so one test
    cannot leak state into another.
    """

    def __init__(self, tables: Optional[Dict[str, List[dict]]] = None,
                 rpc: Optional[Dict[str, Any]] = None):
        self._store: Dict[str, List[dict]] = {k: copy.deepcopy(v) for k, v in (tables or {}).items()}
        self._rpc = dict(rpc or {})
        #: every select that reached `.execute()`, as (schema.table, filters) — one entry per
        #: PostgREST round trip, so a test can assert what a page COSTS, not only what it returns.
        self.reads: List[tuple] = []

    @property
    def read_count(self) -> int:
        """Round trips made since the last `reset_reads()`."""
        return len(self.reads)

    def reset_reads(self) -> None:
        self.reads.clear()

    def schema(self, name: str) -> _Schema:
        return _Schema(self._store, name, self._rpc, reads=self.reads)

    def table(self, name: str) -> _Table:
        return self.schema("public").table(name)

    def from_(self, name: str) -> _Table:
        return self.table(name)

    def rpc(self, name: str, params: Optional[dict] = None):
        return self.schema("public").rpc(name, params)

    # ── test affordances (not part of the real client) ───────────────────────────────────────
    def rows(self, key: str) -> List[dict]:
        """Read the seeded store directly, to assert on what a route WROTE."""
        return copy.deepcopy(self._store.get(key, []))

    def seed(self, key: str, rows: List[dict]) -> None:
        self._store[key] = copy.deepcopy(rows)

    def seed_rpc(self, name: str, handler: Any) -> None:
        """Seed an `rpc()` handler after construction, the way `seed` does for a table.

        A fixture that builds the double before it knows which function a test needs could otherwise
        only reach into `_rpc`. `name` may be bare or schema-qualified, matching the lookup in
        `_Schema.rpc`; `handler` takes the params dict and returns whatever the function returns.
        """
        self._rpc[name] = handler
