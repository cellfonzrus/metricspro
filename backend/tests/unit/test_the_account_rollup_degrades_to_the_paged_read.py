"""`ma_store_money.read_tx` asks migration 1177 first and PAGES THE ROWS when it is not there
(index §COMMCALC-138c).

Migration 1177 adds the per-(period, account) grain `commcalc.raw_ma_daily_tx` has never had —
measured live 2026-12-20: 118,580 rows paged in 20.3 s for a 12-month window on the largest tenant,
against 304 ms server-side for the same figures. It is NOT applied (migrations are surfaced for
owner approval), so until it runs on a given project the paged read is the only path there is.

A fallback nobody exercises is not a fallback, which is the whole reason this file exists: the three
states — the RPC answers, the RPC is absent, the RPC answers nothing at all — are asserted here with
no database, through a double that records which door was opened.
"""
import pytest

from app.modules.commcalc import ma_store_money as M

pytestmark = pytest.mark.unit

PERIOD_KEY = {"November 2026": "2026-11", "2026-11": "2026-11"}
PATTERN = "Postpaid Residual Order"
INDEX = {"170075": "2414 W Cermak Rd"}
COL = M.account_column("raw_ma_daily_tx")

RAW = [{"period": "November 2026", COL: "170075", "order_type": PATTERN,
        "merchant_discount": 12.34, "retail_cost": -100.0},
       {"period": "November 2026", COL: "170075", "order_type": "Prepaid Top Up",
        "merchant_discount": 1.66, "retail_cost": 0.0}]
#: What migration 1177 returns for exactly those rows — the account under its NEUTRAL output name.
AGG = [{"period": "November 2026", "account": "170075", "airtime_all": 14.0,
        "airtime_residual_orders": 12.34, "residual_orders": -100.0, "n": 2, "n_residual": 1}]


class _Client:
    """A Supabase double that records which door the module opened."""

    def __init__(self, agg=None, rpc_error=None, raw=None):
        self._agg, self._rpc_error, self._raw = agg, rpc_error, raw or []
        self.doors = []

    # ── the schema client ───────────────────────────────────────────────────────────────────────
    def schema(self, _name):
        return self

    def rpc(self, name, params):
        self.doors.append(("rpc", name, tuple(sorted(params))))
        if self._rpc_error:
            raise self._rpc_error
        return _Exec(self._agg)

    def table(self, name):
        self.doors.append(("table", name))
        return self

    def select(self, *_a, **_k):
        return self

    def eq(self, *_a, **_k):
        return self

    def in_(self, *_a, **_k):
        return self

    def range(self, *_a, **_k):
        return self

    def limit(self, *_a, **_k):
        return self

    def order(self, *_a, **_k):
        return self

    def execute(self):
        return _Exec(self._raw)


class _Exec:
    def __init__(self, data):
        self.data = data

    def execute(self):
        return self


def _read(client):
    return M.read_tx(client, "org-1", ["November 2026", "2026-11"], PERIOD_KEY, PATTERN,
                     sign=1.0, index=INDEX)


def test_the_rpc_is_asked_first_and_its_answer_is_used():
    c = _Client(agg=AGG)
    rows, ready, note = _read(c)
    assert ready and note is None
    assert c.doors[0][0] == "rpc"
    assert c.doors[0][1] == M.TX_ACCOUNT_ROLLUP_RPC
    assert [(r["store"], round(r["airtime_all"], 2)) for r in rows] == [("2414 W Cermak Rd", 14.0)]
    assert not any(d[0] == "table" for d in c.doors), "the rows must not be paged as well"


def test_the_rpc_is_passed_the_period_variants_and_the_orgs_own_pattern():
    c = _Client(agg=AGG)
    _read(c)
    assert c.doors[0][2] == ("p_org_id", "p_periods", "p_residual_pattern")


def test_an_unapplied_1177_falls_back_to_paging_the_rows():
    """THE REGRESSION FOR THE DEGRADATION. PostgREST answers PGRST202 for a function that is not in
    the schema cache; the figures must be the same, only slower."""
    c = _Client(rpc_error=RuntimeError("PGRST202 Could not find the function"), raw=RAW)
    rows, ready, note = _read(c)
    assert ready and note is None
    assert c.doors[0][0] == "rpc" and any(d[0] == "table" for d in c.doors)
    assert [(r["store"], round(r["airtime_all"], 2)) for r in rows] == [("2414 W Cermak Rd", 14.0)]


def test_both_paths_return_the_identical_cells():
    fast, _, _ = _read(_Client(agg=AGG))
    slow, _, _ = _read(_Client(rpc_error=RuntimeError("nope"), raw=RAW))
    key = lambda rows: sorted((r["period"], r["store"], round(r["airtime_all"], 2),  # noqa: E731
                               round(r["airtime_residual_orders"], 2),
                               round(r["residual_orders"], 2), r["n"], r["n_residual"])
                              for r in rows)
    assert key(fast) == key(slow)


def test_an_rpc_that_answers_nothing_at_all_is_not_read_as_an_empty_month():
    """`None` is "no answer" and `[]` is "no rows" — different facts. A None must page the rows."""
    c = _Client(agg=None, raw=RAW)
    rows, ready, _ = _read(c)
    assert any(d[0] == "table" for d in c.doors)
    assert ready and rows


def test_a_feed_with_no_rows_is_reported_as_not_ready_rather_than_as_zero():
    rows, ready, note = _read(_Client(agg=[]))
    assert rows == [] and ready is False and note is None


def test_an_org_that_declares_no_accounts_identifies_nothing_and_borrows_nothing():
    """Directive 2026-10-30: nothing declared means nothing identified. An org with no account map
    gets the honest MISS row on the FAST path too — never another tenant's store."""
    rows, ready, _ = M.read_tx(_Client(agg=AGG), "org-1", ["2026-11"], PERIOD_KEY, PATTERN,
                               index={})
    assert ready
    assert {r["store"] for r in rows} == {M.MISS_KEY}


def test_an_index_that_could_not_be_read_is_not_an_empty_index(monkeypatch):
    """`None` from `load_store_index` is "we could not ask", which a reader must be able to tell
    from "this org declares no accounts" — so the read refuses and SAYS why, on the fast path as
    well as on the paged one, and never asks the RPC at all."""
    monkeypatch.setattr(M, "load_store_index", lambda *_a, **_k: None)
    c = _Client(agg=AGG)
    rows, ready, note = M.read_tx(c, "org-1", ["2026-11"], PERIOD_KEY, PATTERN)
    assert rows == [] and ready is False
    assert note and "could not be read" in note
    assert c.doors == [], "nothing is asked when the answer could not be placed anyway"


def test_neither_path_spells_the_feeds_account_column():
    """The column has already changed once; both paths dereference the registry for it."""
    src = open(M.__file__).read()
    assert f'"{COL}"' not in src and f"'{COL}'" not in src
