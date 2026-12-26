"""Integration (§CORE-66.7): the finance READS refuse a period that names no month, through the app.

The unit proof pins the gate and its sentences. This pins what a REAL request lands on, in the
production shape: **the store RAISES when its filter grammar cannot carry the value**, exactly as
PostgREST does for `in.(' or 1=1--)`. If a read still hands the caller's literal to the store, the
double raises and the response is a 500 — the defect, reproduced.

Measured on production `92588d9` 2026-12-26 (access probe run 361, module `account`), signed in as
the probe's own tenant admin, before the fix:

    GET /api/v1/account/credit-memos/october       -> 200  {"credit_memos": [], "count": 0}
    GET /api/v1/account/pl/abc                     -> 200  {"computed": false, ... every figure 0}
    GET /api/v1/account/credit-memos/' or 1=1--    -> 500  {"detail":"A system error ..."}
    GET /api/v1/account/journal/' or 1=1--         -> 500   (same, 5 more paths)

and, for contrast, the sibling that already dereferenced the one home:

    GET /api/v1/account/pl-range?period_from=' or 1=1--
        -> 400 {"detail":"not a month period: \\"' or 1=1--\\" (use YYYY-MM)"}

★ NO LOCKOUT ★ is asserted the only way it can be — by what the store was actually ASKED, not by the
status code: a readable month must still reach the store after the gate.
"""
import pytest

ORG = "00000000-0000-0000-0000-000000000001"
HEAD = {"Authorization": "Bearer admin"}

# Every spelling below was sent to production on 2026-12-26 and answered 200-with-zeros or a 500.
UNREADABLE = ("abc", "null", "Q3", "-1", "99999999", "2026-13", "' or 1=1--")
NO_YEAR = ("october",)
READABLE = ("2026-11", "November 2026")


class _Query:
    """A store that behaves like PostgREST: an `in.(…)` filter whose value its own grammar cannot
    carry unquoted is REFUSED, and every other read answers empty. Reaching the raise IS the defect."""

    asked = []          # every period filter the app actually put to the store

    def __init__(self):
        self._rows = []

    def in_(self, column, values):
        if column == "period":
            vals = list(values or [])
            _Query.asked.append(tuple(vals))
            for v in vals:
                if isinstance(v, str) and " " in v and "--" in v:
                    raise RuntimeError('PostgREST: "failed to parse filter (%s)"' % v)
        return self

    def eq(self, _column, _value):
        return self

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def execute(self):
        from types import SimpleNamespace
        return SimpleNamespace(data=list(self._rows))


class _Store:
    def table(self, _name):
        return _Query()

    def schema(self, _name):
        return self

    def __getattr__(self, _name):
        return lambda *a, **k: _Query()


@pytest.fixture
def finance_admin(monkeypatch):
    """Somebody the finance gate already let in — the question here is the PERIOD, not the gate."""
    monkeypatch.setattr("app.modules.account.router.require_finance_access",
                        lambda *a, **k: None, raising=False)
    monkeypatch.setattr("app.modules.account.router.sb", lambda: _Store(), raising=False)
    return HEAD


# The two reads whose whole body is one period-filtered query — the cleanest reproduction, and the
# two the probe measured answering both wrong ways.
PERIOD_READS = ("/api/v1/account/credit-memos/%s", "/api/v1/account/journal/%s")


@pytest.mark.parametrize("template", PERIOD_READS)
@pytest.mark.parametrize("period", UNREADABLE)
def test_a_period_that_names_no_month_is_refused_not_asked(api_client, finance_admin, template,
                                                           period):
    _Query.asked.clear()
    r = api_client.get(template % period, headers=finance_admin, params={"org_id": ORG})
    assert r.status_code == 400, f"{template % period} -> {r.status_code} {r.text[:200]}"
    assert "YYYY-MM" in r.text
    assert not _Query.asked, (
        "a period that names no month was handed to the store anyway: %r" % (_Query.asked,))


@pytest.mark.parametrize("template", PERIOD_READS)
@pytest.mark.parametrize("period", NO_YEAR)
def test_a_month_with_no_year_is_refused_with_the_landing_sentence(api_client, finance_admin,
                                                                   template, period):
    r = api_client.get(template % period, headers=finance_admin, params={"org_id": ORG})
    assert r.status_code == 400
    assert "names a month but no year" in r.text


@pytest.mark.parametrize("template", PERIOD_READS)
@pytest.mark.parametrize("period", READABLE)
def test_a_readable_month_still_reaches_the_store(api_client, finance_admin, template, period):
    """★ NO LOCKOUT ★ — proved by what the store was asked, because both answers are 200."""
    _Query.asked.clear()
    r = api_client.get(template % period, headers=finance_admin, params={"org_id": ORG})
    assert r.status_code == 200, r.text[:200]
    assert _Query.asked, f"{period!r} was refused without the store ever being asked — a lockout"
    assert "November 2026" in _Query.asked[0], _Query.asked[0]


def test_the_filter_the_store_is_asked_still_carries_every_spelling(api_client, finance_admin):
    """The gate must not narrow `period_keys` — a month is still looked up under BOTH spellings."""
    _Query.asked.clear()
    api_client.get("/api/v1/account/credit-memos/2026-11", headers=finance_admin,
                   params={"org_id": ORG})
    assert _Query.asked, "the read never reached the store"
    keys = _Query.asked[0]
    assert "November 2026" in keys and "2026-11" in keys, keys


def test_the_refusal_is_the_same_whichever_read_is_asked(api_client, finance_admin):
    """One gate, one sentence: two reads of the same module cannot disagree about what a month is."""
    bodies = {api_client.get(t % "abc", headers=finance_admin, params={"org_id": ORG}).text
              for t in PERIOD_READS}
    assert len(bodies) == 1, bodies


# ── the payroll siblings §CORE-105 reported on 2026-12-20 and left for their own PR ──────────────
# Re-measured on production 2026-12-26 as the tenant admin, BEFORE wiring: all three answered
# `500 {"detail":"A system error occurred. Reference: …"}` to `abc` AND to `' or 1=1--`, which is a
# step worse than the account reads (those answered a $0 statement to `abc`). The home is shared, so
# the remaining work was the dereference; this pins that the gather is never even reached.
PAYROLL_READS = [
    ("/api/v1/storeops/pto-accrual/%s", "_pto_gather"),
    ("/api/v1/storeops/payroll-expenses/%s", "_payex_gather"),
    ("/api/v1/storeops/salary-advance/additional-payroll/%s", "_additional_payroll_gather"),
]


@pytest.mark.parametrize("template,gather", PAYROLL_READS)
@pytest.mark.parametrize("period", ("abc", "' or 1=1--", "october"))
def test_a_payroll_read_refuses_before_it_computes_anything(api_client, monkeypatch, template,
                                                            gather, period):
    called = []

    def _never(*a, **k):
        called.append(a)
        raise AssertionError("the gather ran for a period that names no month")

    monkeypatch.setattr(f"app.modules.storeops.router.{gather}", _never, raising=True)
    r = api_client.get(template % period, headers=HEAD, params={"org_id": ORG})
    assert r.status_code == 400, f"{template % period} -> {r.status_code} {r.text[:200]}"
    assert not called, "the period was handed to the live payroll computation anyway"
