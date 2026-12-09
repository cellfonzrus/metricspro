"""Offline proof harness for the Cash Pickup market-filter fix (OWNER BUG REPORT 2026-07-29, Abid/
Ismail: "when you go to cash pick up and choose a date, there are no dates available to show cash
pickup ... there is no way to save the cash pickup if it is even for the same day but not for a day
other than today").

Root cause (issues 2+3, unified): `GET /closing/pickups` predates retail-ops-14's bucket-aware market
fix (`_market_bucket`/`_resolve_market_filter`, already applied to /closing/summary, /closing/rollup,
/closing/ops-chargebacks/dm-verify) and was never retrofitted — it did a raw exact-string match, so
ANY envelope whose store hadn't resolved a market (blank/mismatched) was silently dropped the instant
a market filter was active. This page auto-applies the logged-in DM's OWN market
(`useEffect` in pickup/page.tsx), so a market-scoped DM lost every envelope at an unresolved-market
store — for ANY date, though which specific dates are affected depends on which days' rows happen to
have a resolvable market, which is why it read as "today works, no other day does" rather than "every
day is broken the same way." With zero envelopes ever shown for the picked date, there was nothing to
check off — hence "no way to save" too (POST /closing/pickup itself has no date restriction at all;
proven directly below).

Run: `cd backend && python3 harness_cash_pickup.py`

No live DB/network — same fake-Supabase-chain-client convention as harness_dmverify_parity.py /
harness_closing_submissions.py, driving the REAL `closing_pickups` / `confirm_pickup` functions.
"""
import re
import sys
from types import SimpleNamespace

sys.path.insert(0, ".")

PASS, FAIL = [], []


# ── THE TENDER AXIS (§29.14, owner report 2026-12-02) ───────────────────────────────────────────
# "How much cash did this row declare" is now answered from the TENANT'S declared tender axis, not
# from a fixed list of seven columns, so every money reader takes the axis as a REQUIRED argument.
# These fixtures are house-shaped (the tenant declares nothing beyond the built-in seven), so they
# carry the HOUSE axis — and `harness_declared_tender_legs.py` is where a tenant with a second
# declared register is proved.
# The house keys and labels come off `tender_config.STANDARD_DEFS` — the same list the closing axis
# is DERIVED from — and NOT off `closing.router.CANON_TENDERS`: importing the router would pull in
# fastapi, and these harnesses run in a CI job that installs nothing (harness_ci_pipefail_lock).
from app.modules.closing.tender_config import (  # noqa: E402
    STANDARD_DEFS as _SD, declared_axis as _declared_axis)

HOUSE_AXIS = _declared_axis([], [k for (k, _l, _c, _t) in _SD],
                            {k: l for (k, l, _c, _t) in _SD})


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS" if cond else "FAIL") + f"  {name}" + (f"  [{detail}]" if detail and not cond else ""))


HOUSE = "00000000-0000-0000-0000-000000000001"


class Q:
    def __init__(self, store, table):
        self.s, self.t = store, table
        self.op, self.payload, self.on_conflict = "select", None, None
        self.filters = []
        self._limit = None

    def select(self, *a, **k): self.op = "select"; return self
    def insert(self, rows, **k): self.op = "insert"; self.payload = rows; return self
    def upsert(self, rows, on_conflict=None, **k):
        self.op = "upsert"; self.payload = rows; self.on_conflict = on_conflict; return self
    def update(self, patch, **k): self.op = "update"; self.payload = patch; return self
    def delete(self, **k): self.op = "delete"; return self
    def eq(self, c, v): self.filters.append((c, "eq", v)); return self
    def in_(self, c, v): self.filters.append((c, "in", list(v))); return self
    def gte(self, c, v): self.filters.append((c, "gte", v)); return self
    def lte(self, c, v): self.filters.append((c, "lte", v)); return self
    def order(self, *a, **k): return self
    def limit(self, n, *a, **k): self._limit = n; return self

    def _match(self, row):
        for c, kind, v in self.filters:
            rv = row.get(c)
            if kind == "eq" and rv != v: return False
            if kind == "in" and rv not in v: return False
            if kind == "gte" and not (rv is not None and str(rv) >= str(v)): return False
            if kind == "lte" and not (rv is not None and str(rv) <= str(v)): return False
        return True

    def execute(self):
        rows = self.s.setdefault(self.t, [])
        if self.op == "select":
            matched = [dict(r) for r in rows if self._match(r)]
            if self._limit is not None:
                matched = matched[: self._limit]
            return SimpleNamespace(data=matched)
        if self.op == "insert":
            payload = self.payload if isinstance(self.payload, list) else [self.payload]
            out = []
            for r in payload:
                r = dict(r); r.setdefault("id", f"id-{len(rows) + 1}")
                rows.append(r); out.append(dict(r))
            return SimpleNamespace(data=out)
        if self.op == "upsert":
            payload = self.payload if isinstance(self.payload, list) else [self.payload]
            key_cols = [c.strip() for c in (self.on_conflict or "").split(",") if c.strip()]
            out = []
            for r in payload:
                r = dict(r)
                existing = None
                if key_cols:
                    for row in rows:
                        if all(row.get(c) == r.get(c) for c in key_cols):
                            existing = row; break
                if existing is not None:
                    existing.update(r); out.append(dict(existing))
                else:
                    r.setdefault("id", f"id-{len(rows) + 1}")
                    rows.append(r); out.append(dict(r))
            return SimpleNamespace(data=out)
        if self.op == "update":
            out = []
            for r in rows:
                if self._match(r):
                    r.update(self.payload); out.append(dict(r))
            return SimpleNamespace(data=out)
        return SimpleNamespace(data=[])


class FakeClient:
    def __init__(self, store): self.store = store
    def schema(self, _n): return self
    def table(self, name): return Q(self.store, name)


def fresh_store():
    return {"daily_closing": [], "cash_pickup": [], "stores": [], "store_mapping": [],
            "cash_pickup_config": []}


import app.modules.closing.router as cr   # noqa: E402


def wire(store):
    fake = FakeClient(store)
    cr.sb = lambda: fake
    cr.get_supabase = lambda: fake
    cr._signed_envelope = lambda path: (f"signed://{path}" if path else None)
    return fake


def dc_row(**kw):
    r = {"org_id": HOUSE, "close_date": "2026-07-15", "store_code": "S1", "store_name": "1 Main St",
         "employee_name": "Jane Rep", "store_cash": 90.0, "epay_cash": 0.0, "envelope_picture": None}
    r.update(kw)
    return r


# ═══ 1. THE BUG, reproduced: an unresolved-market store's envelope vanishes for ANY filtered date ═══
# Two stores: S1 resolves to "Texas" (the DM's own market); S2 has NO row in storeops.stores at all
# (an unmapped/renamed store — its market can never resolve). A market-scoped DM (this page
# auto-applies their own market) picks up envelopes on TWO different days; S2's envelope on day 2
# happens to be the one affected — exactly the "today [day 1, S1 only] works, day 2 doesn't" shape of
# the owner's report.
st = fresh_store(); wire(st)
st["stores"] = [{"org_id": HOUSE, "store_code": "S1", "address": "1 Main St", "market": "Texas", "is_active": True}]
st["daily_closing"] = [
    dc_row(id="d1", store_code="S1", close_date="2026-07-14", store_cash=50.0),
    dc_row(id="d2", store_code="S2", store_name="2 Oak Ave", close_date="2026-07-15",
           employee_name="Mo Rep", store_cash=70.0),
]
resp_today = cr.closing_pickups(date="2026-07-14", market="Texas", org_id=HOUSE)
check("1a. day 1 (S1, resolves to Texas): envelope visible under the DM's own market filter",
      len(resp_today["envelopes"]) == 1 and resp_today["envelopes"][0]["store_code"] == "S1",
      str(resp_today["envelopes"]))

resp_other_day = cr.closing_pickups(date="2026-07-15", market="Texas", org_id=HOUSE)
check("1b. FIX: day 2 (S2, store NOT in the roster -> unresolved market) — envelope now VISIBLE under "
      "the same market filter (was silently dropped before this fix, reproducing 'no dates available')",
      len(resp_other_day["envelopes"]) == 1 and resp_other_day["envelopes"][0]["store_code"] == "S2",
      str(resp_other_day["envelopes"]))

# ═══ 2. A market filter still correctly EXCLUDES a real, different, resolved market (not a blanket
#         bypass — the fix is bucket-aware, not "market filter no longer does anything") ═══════════
st2 = fresh_store(); wire(st2)
st2["stores"] = [
    {"org_id": HOUSE, "store_code": "S1", "address": "1 Main St", "market": "Texas", "is_active": True},
    {"org_id": HOUSE, "store_code": "S3", "address": "3 Elm Rd", "market": "Ohio", "is_active": True},
]
st2["daily_closing"] = [
    dc_row(id="tx", store_code="S1", close_date="2026-07-15", store_cash=10.0),
    dc_row(id="oh", store_code="S3", store_name="3 Elm Rd", employee_name="Ana Rep",
           close_date="2026-07-15", store_cash=20.0),
]
resp_tx = cr.closing_pickups(date="2026-07-15", market="Texas", org_id=HOUSE)
check("2. market=Texas -> ONLY the real Texas store shown; a REAL, different, resolved market (Ohio) "
      "is still correctly excluded (this is not a blanket bypass)",
      [e["store_code"] for e in resp_tx["envelopes"]] == ["S1"], str(resp_tx["envelopes"]))

# ═══ 3. No market filter at all -> both envelopes, byte-identical to before this fix ═══════════════
resp_all = cr.closing_pickups(date="2026-07-15", org_id=HOUSE)
check("3. no market filter -> both stores' envelopes visible (unchanged baseline)",
      sorted(e["store_code"] for e in resp_all["envelopes"]) == ["S1", "S3"], str(resp_all["envelopes"]))

# ═══ 4. The "not_closed" stragglers list gets the SAME bucket-aware fix ════════════════════════════
st3 = fresh_store(); wire(st3)
st3["stores"] = [
    {"org_id": HOUSE, "store_code": "S1", "address": "1 Main St", "market": "Texas", "is_active": True},
    {"org_id": HOUSE, "store_code": "S4", "address": "4 Pine St", "market": "", "is_active": True},
]
st3["daily_closing"] = [dc_row(id="x", store_code="S1", close_date="2026-07-15")]
resp_nc = cr.closing_pickups(date="2026-07-15", market="Texas", org_id=HOUSE)
check("4. not_closed stragglers: a blank-market store (S4) is not silently hidden the moment a market "
      "filter is active, either (never dropped by _market_bucket's '(no market)' bucketing)",
      any(s["store_code"] == "S4" for s in resp_nc["not_closed"]), str(resp_nc["not_closed"]))

# ═══ 5. POST /closing/pickup (confirm_pickup) has NO today-only restriction — proven directly by
#         saving a pickup for a date well in the past, once the envelope is visible ═════════════════
st4 = fresh_store(); wire(st4)
st4["stores"] = [{"org_id": HOUSE, "store_code": "S1", "address": "1 Main St", "market": "Texas", "is_active": True}]
st4["daily_closing"] = [dc_row(id="past", store_code="S1", close_date="2026-01-05", store_cash=40.0)]
import asyncio   # noqa: E402
async def _notify_stub(*a, **k):
    return []
cr._notify_pickup = _notify_stub
resp_past_pick = cr.closing_pickups(date="2026-01-05", org_id=HOUSE)
check("5a. envelope for a date FAR from today is visible pre-save", len(resp_past_pick["envelopes"]) == 1)
save_resp = asyncio.new_event_loop().run_until_complete(cr.confirm_pickup(
    {"date": "2026-01-05", "picked_up_by": "DM Test",
     "items": [{"store_code": "S1", "store_name": "1 Main St", "employee_name": "Jane Rep",
                "close_date": "2026-01-05", "amount": 40.0, "note": ""}]},
    org_id=HOUSE))
check("5b. POST /closing/pickup SAVES successfully for a non-today date (no code path rejects it)",
      save_resp.get("ok") is True and save_resp.get("count") == 1, str(save_resp))
resp_after = cr.closing_pickups(date="2026-01-05", org_id=HOUSE)
check("5c. after saving, the envelope shows picked_up=True for that SAME non-today date",
      resp_after["envelopes"][0]["picked_up"] is True, str(resp_after["envelopes"]))

# ═══ 6. ACTUAL CASH PICKED FROM ENVELOPE (owner 2026-09-04; mig 949) — the truth table ═══════════
# The DM confirming a pickup records the ACTUAL cash physically taken beside the declared snapshot.
# Storage: cash_pickup.actual_picked_amount (never envelope_count.counted_amount — that's
# MANAGEMENT's later count). Money posture: declared relieves the cash movement UNLESS the org's
# pickup_actual_relieves_cash knob (default false) is flipped.
from app.modules.closing import pickup_actual as _pa   # noqa: E402

st6 = fresh_store(); wire(st6)
st6["stores"] = [{"org_id": HOUSE, "store_code": "S1", "address": "1 Main St", "market": "Texas", "is_active": True}]
st6["daily_closing"] = [dc_row(id="d6", store_code="S1", close_date="2026-09-01", store_cash=100.0)]
cr._notify_pickup = _notify_stub
r6 = asyncio.new_event_loop().run_until_complete(cr.confirm_pickup(
    {"date": "2026-09-01", "picked_up_by": "DM Six",
     "items": [{"store_code": "S1", "store_name": "1 Main St", "employee_name": "Jane Rep",
                "close_date": "2026-09-01", "amount": 100.0, "actual_amount": 90.0}]},
    org_id=HOUSE))
row6 = st6["cash_pickup"][0]
check("6a. confirm with actual: actual_picked_amount saved BESIDE the declared snapshot "
      "(amount unchanged = 100, actual = 90)",
      row6.get("amount") == 100.0 and row6.get("actual_picked_amount") == 90.0, str(row6))
check("6b. confirm response summarizes: actual_total 90, one SHORT variance",
      r6.get("actual_total") == 90.0 and r6.get("variance_short") == 1 and r6.get("variance_over") == 0,
      str(r6))

lp6 = cr.closing_pickups(date="2026-09-01", org_id=HOUSE)
e6 = lp6["envelopes"][0]
check("6c. GET /pickups exposes the new column + variance (envelope-report short/over language: "
      "variance = actual - declared = -10, status 'short')",
      e6.get("actual_picked_amount") == 90.0 and e6.get("pickup_variance") == -10.0
      and e6.get("pickup_variance_status") == "short", str(e6))
check("6d. KNOB OFF (house default): the DECLARED figure still relieves cash on hand — by_store "
      "= 100 declared - 100 declared-outflow = 0, BYTE-IDENTICAL to pre-949",
      lp6["by_store"][0]["cash_on_hand"] == 0.0, str(lp6["by_store"]))

st6["cash_pickup_config"] = [{"org_id": HOUSE, "pickup_actual_relieves_cash": True}]
lp6on = cr.closing_pickups(date="2026-09-01", org_id=HOUSE)
check("6e. KNOB ON (pickup_actual_relieves_cash, owner-gated seed): the ACTUAL relieves the "
      "movement — cash on hand = 100 - 90 = 10 (the short 10 is still sitting in the store)",
      lp6on["by_store"][0]["cash_on_hand"] == 10.0, str(lp6on["by_store"]))

# no-actual fallback: a second envelope confirmed WITHOUT the input keeps declared semantics even
# with the knob on (absence of a count is not evidence of zero cash)
st6["daily_closing"].append(dc_row(id="d7", store_code="S1", close_date="2026-09-02", store_cash=50.0))
asyncio.new_event_loop().run_until_complete(cr.confirm_pickup(
    {"date": "2026-09-02", "picked_up_by": "DM Six",
     "items": [{"store_code": "S1", "store_name": "1 Main St", "employee_name": "Jane Rep",
                "close_date": "2026-09-02", "amount": 50.0}]},
    org_id=HOUSE))
row7 = [r for r in st6["cash_pickup"] if str(r.get("close_date")) == "2026-09-02"][0]
lp7 = cr.closing_pickups(date="2026-09-02", org_id=HOUSE)
check("6f. confirm WITHOUT actual: nothing stored (no fake 0), variance honestly None, and — knob "
      "still ON — the declared 50 relieves that envelope (fallback), total = 150 - 90 - 50 = 10",
      "actual_picked_amount" not in row7
      and lp7["envelopes"][0].get("pickup_variance_status") is None
      and lp7["by_store"][0]["cash_on_hand"] == 10.0,
      f"{row7} / {lp7['by_store']}")

# blank actual clears to None (edit-safe re-confirm), never coerces to 0
asyncio.new_event_loop().run_until_complete(cr.confirm_pickup(
    {"date": "2026-09-01", "picked_up_by": "DM Six",
     "items": [{"store_code": "S1", "store_name": "1 Main St", "employee_name": "Jane Rep",
                "close_date": "2026-09-01", "amount": 100.0, "actual_amount": ""}]},
    org_id=HOUSE))
row6b = [r for r in st6["cash_pickup"] if str(r.get("close_date")) == "2026-09-01"][0]
check("6g. re-confirm with a BLANK actual clears it to None (not recorded ≠ picked zero dollars)",
      row6b.get("actual_picked_amount") is None, str(row6b))

# billpay mirror (mig 942 shared machinery — the sibling gets the column for free)
r6bp = asyncio.new_event_loop().run_until_complete(cr.billpay_confirm_pickup(
    {"date": "2026-09-01", "picked_up_by": "DM Six",
     "items": [{"store_code": "S1", "store_name": "1 Main St", "employee_name": "Jane Rep",
                "close_date": "2026-09-01", "amount": 40.0, "actual_amount": 42.0}]},
    org_id=HOUSE))
bprow = st6["billpay_pickup"][0]
check("6h. BILLPAY MIRROR: same parameterized confirm stores the actual on billpay_pickup "
      "(actual 42 vs declared 40 -> one OVER variance)",
      bprow.get("actual_picked_amount") == 42.0 and r6bp.get("variance_over") == 1, str(bprow))

# pure gates directly: outflow_amount + pickup_totals_by_store_day(actual_wins)
check("6i. pickup_actual.outflow_amount: knob off -> declared ALWAYS (identity); knob on -> "
      "actual where present, declared where not",
      _pa.outflow_amount({"amount": 100.0, "actual_picked_amount": 90.0}, False) == 100.0
      and _pa.outflow_amount({"amount": 100.0, "actual_picked_amount": 90.0}, True) == 90.0
      and _pa.outflow_amount({"amount": 50.0}, True) == 50.0
      and _pa.outflow_amount({"amount": 50.0, "actual_picked_amount": None}, True) == 50.0)
from app.modules.closing.billpay_pickup import pickup_totals_by_store_day as _bptot   # noqa: E402
_bp_rows = [{"store_code": "S1", "close_date": "2026-09-01", "amount": 40.0,
             "actual_picked_amount": 42.0, "picked_up": True}]
check("6j. billpay pickup_totals_by_store_day: default byte-identical (40), actual_wins=True "
      "folds the actual (42)",
      _bptot(_bp_rows)[0] == {"S1": {"2026-09-01": 40.0}}
      and _bptot(_bp_rows, actual_wins=True)[0] == {"S1": {"2026-09-01": 42.0}})

# ═══ 7. The REP filter can only match names the picker can offer (owner report 2026-09-07) ═══════
# "It does not hold sort by rep." `employees=` is an EXACT match, and the picker offered ONLY
# storeops.employees — but 252 of the org's 1,729 closing rows since May carry a name in no roster
# ('Waleed', 'Syed 117', 'Abdul K', 'arif', 'Naima', 'Asad Umar', 'Yasir', 'David', 'Venkata
# Penumatcha'), usually a short form of a real person. Those reps were UNPICKABLE: absent from the
# dropdown, and unmatched by the roster spelling of the same person. The endpoint now returns the rep
# names the DATA carries, which the page unions into the picker. The MATCH rule is unchanged.
st = fresh_store(); wire(st)
st["stores"] = [
    {"org_id": HOUSE, "store_code": "S1", "address": "1 Main St", "market": "Texas", "is_active": True},
    {"org_id": HOUSE, "store_code": "S2", "address": "2 Oak Ave", "market": "Ohio", "is_active": True},
]
st["daily_closing"] = [
    dc_row(id="r1", store_code="S1", employee_name="Jane Rep", store_cash=50.0),
    dc_row(id="r2", store_code="S1", employee_name="Waleed", store_cash=60.0),
    dc_row(id="r3", store_code="S2", employee_name="Syed 117", store_cash=70.0),
]
_all = cr.closing_pickups(date="2026-07-15", org_id=HOUSE)
check("7a. every rep with an envelope is offered — including the ones no roster knows "
      "(pre-fix these were invisible in the picker and unmatchable by the roster spelling)",
      _all.get("employee_options") == ["Jane Rep", "Syed 117", "Waleed"],
      str(_all.get("employee_options")))
_one = cr.closing_pickups(date="2026-07-15", employees="Waleed", org_id=HOUSE)
check("7b. picking that rep now actually filters (1 envelope, $60)",
      [e["employee_name"] for e in _one["envelopes"]] == ["Waleed"]
      and _one["envelopes"][0]["cash"] == 60.0,
      str(_one["envelopes"]))
check("7c. …and the option list does NOT shrink to the filtered rep — the names are collected "
      "BEFORE the employee filter, so the next pick is still possible",
      _one.get("employee_options") == ["Jane Rep", "Syed 117", "Waleed"],
      str(_one.get("employee_options")))
_scoped = cr.closing_pickups(date="2026-07-15", stores="S1", org_id=HOUSE)
check("7d. the option list RESPECTS the store/market/keyset narrowing — one scope never leaks "
      "another scope's rep names into the picker",
      _scoped.get("employee_options") == ["Jane Rep", "Waleed"],
      str(_scoped.get("employee_options")))
_miss = cr.closing_pickups(date="2026-07-15", employees="Waleed Ahmed", org_id=HOUSE)
check("7e. matching is STILL exact — a roster spelling that no envelope carries matches nothing, "
      "rather than the filter silently widening",
      _miss["envelopes"] == [], str(_miss["envelopes"]))

# ═══ 8. The STORE filter must filter the WHOLE screen, not just the envelope list ════════════════
# Owner 2026-09-07: "the data gets lost when the store is picked and the filter does not work as a
# proper filter" — and earlier, "result screen change to all stores in few second". Both are the same
# defect: `store_set` narrowed the ENVELOPE list but was never applied to `not_closed` (the "stores
# that did not submit a closing" list), so picking ONE store emptied the envelopes while that list
# still showed EVERY store. The screen looked like it had reset to "all stores" exactly when it had
# been filtered hardest.
#
# It bites hardest on a store that has filed nothing — 13 of the 33 stores the picker offers have no
# daily_closing rows at all — because then the envelope list is legitimately empty and the unfiltered
# straggler list is the ONLY thing on screen.
st = fresh_store(); wire(st)
st["stores"] = [
    {"org_id": HOUSE, "store_code": "S1", "address": "1 Main St", "market": "Texas", "is_active": True},
    {"org_id": HOUSE, "store_code": "S2", "address": "2 Oak Ave", "market": "Texas", "is_active": True},
    {"org_id": HOUSE, "store_code": "S3", "address": "3 Elm Rd", "market": "Texas", "is_active": True},
]
st["daily_closing"] = [dc_row(id="e1", store_code="S1", employee_name="Jane Rep", store_cash=90.0)]
_all = cr.closing_pickups(date="2026-07-15", org_id=HOUSE)
check("8a. with NO store filter, both stores that did not close are listed (S2, S3)",
      sorted(x["store_code"] for x in _all["not_closed"]) == ["S2", "S3"],
      str(_all["not_closed"]))
_one = cr.closing_pickups(date="2026-07-15", stores="S2", org_id=HOUSE)
check("8b. picking S2 narrows the straggler list to S2 — it no longer shows every store "
      "(THE BUG: this used to return S2 AND S3 while the envelope list went empty)",
      [x["store_code"] for x in _one["not_closed"]] == ["S2"], str(_one["not_closed"]))
check("8c. …and picking a store that filed NOTHING gives an empty envelope list beside a straggler "
      "row that says so — the screen answers the question instead of looking broken",
      _one["envelopes"] == [] and len(_one["not_closed"]) == 1,
      f"envelopes={_one['envelopes']} not_closed={_one['not_closed']}")
_s1 = cr.closing_pickups(date="2026-07-15", stores="S1", org_id=HOUSE)
check("8d. picking the store that DID close shows its envelope and no stragglers",
      [e["store_code"] for e in _s1["envelopes"]] == ["S1"] and _s1["not_closed"] == [],
      f"envelopes={_s1['envelopes']} not_closed={_s1['not_closed']}")
_multi = cr.closing_pickups(date="2026-07-15", stores="S2,S3", org_id=HOUSE)
check("8e. a multi-store pick ORs them (S2 and S3), it does not intersect to nothing",
      sorted(x["store_code"] for x in _multi["not_closed"]) == ["S2", "S3"],
      str(_multi["not_closed"]))
_lower = cr.closing_pickups(date="2026-07-15", stores="s2", org_id=HOUSE)
check("8f. the store match stays case-insensitive on this list too",
      [x["store_code"] for x in _lower["not_closed"]] == ["S2"], str(_lower["not_closed"]))
check("8g. the market filter still works alongside it (unchanged)",
      len(cr.closing_pickups(date="2026-07-15", market="Ohio", org_id=HOUSE)["not_closed"]) == 0)

# ══ 9. THE FILTERED ANSWER MUST NOT BE OVERWRITTEN BY A STALE ONE ════════════════════════════════
# OWNER BUG REPORT 2026-09-08, with the screen: Cash Pickup filtered to "103 Fulton Ave" showed the
# filtered rows "for a few seconds then all stores came back as results" — while the filter chip
# stayed on. Section 8 above proves the SERVER filter is right (and a live org-scoped read on
# 2026-09-08 confirmed all 539 August closing rows carry a real store_code, so nothing was slipping
# through the deliberate "never drop an unresolved row" bypass either). The defect was in the page:
# every filter change fires a fetch, and the responses were applied in the order they RETURNED, so a
# slower earlier request landing last replaced the filtered rows with everything.
#
# STATIC ON PURPOSE (the §24 rule): the page compiled, rendered, and simply showed the wrong rows —
# neither tsc nor a build can see a promise resolving out of order. This pins the guard's presence in
# BOTH pickup pages, so removing it fails here instead of in front of a DM.
import os as _os                                                                    # noqa: E402
_FE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "frontend", "src", "app",
                    "(platform)", "closing")
for _page, _fetch in (("pickup", "/api/v1/closing/pickups"),
                      ("billpay-pickup", "/api/v1/closing/billpay-pickups")):
    _path = _os.path.join(_FE, _page, "page.tsx")
    try:
        _src = open(_path).read()
    except Exception as _e:
        check(f"9. {_page}/page.tsx is readable", False, str(_e))
        continue
    check(f"9a[{_page}] the fetch carries a request ticket",
          "const ticket = ++reqSeq.current" in _src and "useRef(0)" in _src)
    check(f"9b[{_page}] a stale response can never call setData",
          "if (ticket === reqSeq.current) setData(d)" in _src)
    check(f"9c[{_page}] nor clear the spinner out from under the live request",
          "if (ticket === reqSeq.current) setLoading(false)" in _src)
    check(f"9d[{_page}] the un-guarded `.then(setData)` shape is gone",
          f"api(`{_fetch}?${{qs}}`).then(setData)" not in _src)
    check(f"9e[{_page}] the store filter is still SENT (a guard must not mask a dropped param)",
          "stores=${encodeURIComponent(" in _src)

# ══ 10. THE ENVELOPE NETS OUT THE BILL-PAY CASH COLLECTED ON THE OTHER SCREEN ════════════════════
# OWNER DIRECTIVE 2026-09-08: "on the cash pick up it shows the full amount but it should only show
# the store cash amount to be picked up, as the epay amount is being declared and picked up on a
# different menu — this is duplicating the total cash", and, asked which figure: "not as declared by
# the employee but as CALCULATED BY THE POS".
#
# Section 10 drives the REAL endpoint. The split rule itself is proven separately and exhaustively in
# harness_billpay_netting.py; what is pinned here is the WIRING: the switch, the source precedence,
# and that the number the DM is told to collect actually changes.
st = fresh_store(); wire(st)
st["stores"] = [{"org_id": HOUSE, "store_code": "S1", "address": "1 Main St", "market": "Texas",
                 "is_active": True}]
st["daily_closing"] = [
    dc_row(id="n1", store_code="S1", close_date="2026-07-20", employee_name="Jane Rep",
           store_cash=1000.0, t_cash=1000.0, epay_on_cash=600.0),
    dc_row(id="n2", store_code="S1", close_date="2026-07-20", employee_name="Mo Rep",
           store_cash=500.0, t_cash=500.0, epay_on_cash=200.0),
]

def _with_netting(on, pos_cash):
    """Run the endpoint with the tenant switch `on` and the POS sales leg reporting `pos_cash`."""
    _e, _s = cr.billpay_netting_enabled, cr._sales_billpay_for_days
    cr.billpay_netting_enabled = lambda *_a, **_k: on
    cr._sales_billpay_for_days = (lambda *_a, **_k: (
        ({("S1", "2026-07-20"): {"cash": pos_cash}}, "sales_tx", (lambda x: x))
        if pos_cash is not None else ({}, "none", (lambda x: x))))
    _p = cr._pos_billpay_for_days
    cr._pos_billpay_for_days = lambda *_a, **_k: ({}, "none", (lambda x: x))
    try:
        return cr.closing_pickups(date="2026-07-20", org_id=HOUSE)
    finally:
        cr.billpay_netting_enabled, cr._sales_billpay_for_days, cr._pos_billpay_for_days = _e, _s, _p

_by = lambda r: {e["employee_name"]: e for e in r["envelopes"]}

r_off = _with_netting(False, 800.0)
e_off = _by(r_off)
check("10a. switch OFF -> the envelopes are untouched (byte-identical to before this feature)",
      e_off["Jane Rep"]["cash"] == 1000.0 and e_off["Mo Rep"]["cash"] == 500.0,
      str([(k, v["cash"]) for k, v in e_off.items()]))
check("10b. and they say so, rather than claiming to be netted",
      all(e["billpay_basis"] == "off" and e["billpay_note"] is None for e in e_off.values()))

r_on = _with_netting(True, 800.0)
e_on = _by(r_on)
check("10c. switch ON -> the POS $800 comes out, split 3:1 on the reps' own declarations",
      e_on["Jane Rep"]["billpay_netted"] == 600.0 and e_on["Mo Rep"]["billpay_netted"] == 200.0,
      str([(k, v["billpay_netted"]) for k, v in e_on.items()]))
check("10d. the DM is told to collect the NET, not the drawer",
      e_on["Jane Rep"]["cash"] == 400.0 and e_on["Mo Rep"]["cash"] == 300.0,
      str([(k, v["cash"]) for k, v in e_on.items()]))
check("10e. the gross is kept beside it, so nothing is hidden",
      e_on["Jane Rep"]["cash_gross"] == 1000.0 and e_on["Mo Rep"]["cash_gross"] == 500.0)
check("10f. the source is named — this is 'as calculated by the POS', and it says which POS figure",
      all(e["billpay_basis"] == "pos" and str(e["billpay_source"]).startswith("sales:")
          for e in e_on.values()), str([e["billpay_source"] for e in e_on.values()]))
check("10g. and the envelope carries one plain sentence for the DM",
      "bill-pay screen" in (e_on["Jane Rep"]["billpay_note"] or ""), e_on["Jane Rep"]["billpay_note"])

# THE AMOUNT IS THE POS'S, NEVER THE DECLARATION. Same rows, same $800 declared between them, but the
# POS says only $300 of bill-pay cash actually passed through.
r_small = _with_netting(True, 300.0)
e_small = _by(r_small)
check("10h. the reps declared $800 between them but the POS says $300 — $300 is what comes out",
      round(sum(e["billpay_netted"] for e in e_small.values()), 2) == 300.0,
      str([(k, v["billpay_netted"]) for k, v in e_small.items()]))
check("10i. leaving $1,200 of the $1,500 drawer to collect",
      round(sum(e["cash"] for e in e_small.values()), 2) == 1200.0)

# NO POS FIGURE IS NOT A ZERO.
r_none = _with_netting(True, None)
e_none = _by(r_none)
check("10j. switch ON but no POS figure for the store-day -> NOTHING is netted",
      all(e["billpay_basis"] == "none" and e["billpay_netted"] == 0.0 for e in e_none.values()))
check("10k. the envelope keeps its full amount AND says why it was not netted",
      e_none["Jane Rep"]["cash"] == 1000.0
      and "No POS bill-pay figure" in (e_none["Jane Rep"]["billpay_note"] or ""),
      e_none["Jane Rep"]["billpay_note"])

# THE 27.3% OF LIVE ROWS THAT DECLARE MORE BILL-PAY THAN THEY HOLD (owner: flag them for the DM).
st["daily_closing"].append(dc_row(id="n3", store_code="S1", close_date="2026-07-20",
                                  employee_name="Impossible Rep", store_cash=0.0, t_cash=0.0,
                                  epay_on_cash=891.0, envelope_picture="e.jpg"))
r_flag = _by(_with_netting(True, 300.0))
check("10l. a rep declaring $891 of bill-pay against $0.00 of cash is FLAGGED",
      r_flag["Impossible Rep"]["billpay_declared_exceeds_cash"] is True, str(r_flag.get("Impossible Rep")))
check("10m. and their honest neighbours are not",
      r_flag["Jane Rep"]["billpay_declared_exceeds_cash"] is False
      and r_flag["Mo Rep"]["billpay_declared_exceeds_cash"] is False)
check("10n. an envelope with no cash can never be netted below zero",
      r_flag["Impossible Rep"]["cash"] == 0.0 and r_flag["Impossible Rep"]["billpay_netted"] == 0.0)
check("10o. the flag stands even with netting switched OFF — it is a data-entry defect, not a "
      "netting one",
      _by(_with_netting(False, None))["Impossible Rep"]["billpay_declared_exceeds_cash"] is True)

_src_cr = open("app/modules/closing/router.py").read()
check("10p. the switch is per-org config, not a code branch (RULE TWO)",
      "def billpay_netting_enabled" in _src_cr and "pickup_nets_pos_billpay_cash" in _src_cr)
check("10q. it defaults OFF, so an un-migrated database is unchanged",
      "except Exception:\n        return False" in _src_cr)

# ═══ 11. THE OPENED-ENVELOPE CHECKBOX + THE SHORT COUNT THAT WAS NEVER RECORDED ═════════════════
#         (owner bug reports 2026-09-08, mig 990)
#
# Owner (1): "if the declared cash pick by the dm is less then the sheet does not update the actual
#             cash picked up, it only shows the envelope amount"
# Owner (2): "it should have a check box asking if the cash envelope was opened"
#
# ONE defect, two halves. mig 949 gave the DM somewhere to record the actual count but never asked
# for it, and the input LOOKED pre-filled (its placeholder was the envelope amount), so a DM who
# opened an envelope and found it short could type nothing, confirm, and leave actual_picked_amount
# NULL — after which the row reads "not recorded" and only the declared envelope amount stands.
# The checkbox is the DM's assertion; the count is the evidence; the gate binds them.
st11 = fresh_store(); wire(st11)
st11["stores"] = [{"org_id": HOUSE, "store_code": "S1", "address": "1 Main St", "market": "Texas", "is_active": True}]
st11["daily_closing"] = [dc_row(id="d11", store_code="S1", close_date="2026-09-08", store_cash=312.0)]
cr._notify_pickup = _notify_stub


def _item11(**kw):
    return dict({"store_code": "S1", "store_name": "1 Main St", "employee_name": "Jane Rep",
                 "close_date": "2026-09-08", "amount": 312.0}, **kw)


# ── 11a-i: the pure gate (pickup_actual.opened_without_count / gate_items / gate_message) ────────
check("11a. NOT opened + no count -> allowed (a sealed envelope needs no count; the declared "
      "snapshot stands, which is how every pickup before today behaved)",
      _pa.opened_without_count({"amount": 312.0}) is False
      and _pa.opened_without_count({"amount": 312.0, "envelope_opened": False}) is False)
check("11b. OPENED + no count -> BLOCKED (this is the exact hole the owner reported)",
      _pa.opened_without_count({"amount": 312.0, "envelope_opened": True}) is True)
check("11c. OPENED + a count -> allowed, on BOTH wire shapes (actual_amount from the page, "
      "actual_picked_amount from a direct caller) — the gate can never disagree with what stores",
      _pa.opened_without_count({"envelope_opened": True, "actual_amount": 300.0}) is False
      and _pa.opened_without_count({"envelope_opened": True, "actual_picked_amount": 300.0}) is False)
check("11d. OPENED + a count of 0.00 -> ALLOWED. On an opened envelope zero is a real and serious "
      "finding ('I opened it and it was empty'), not an absence — it must not be blocked as blank",
      _pa.opened_without_count({"envelope_opened": True, "actual_amount": 0.0}) is False)
check("11e. OPENED + an empty-string/None count -> BLOCKED (a blank input is not a count)",
      _pa.opened_without_count({"envelope_opened": True, "actual_amount": ""}) is True
      and _pa.opened_without_count({"envelope_opened": True, "actual_amount": None}) is True)
check("11f. envelope_opened reads the string forms a form round-trip produces, so a JSON boolean "
      "and a stringified one can never disagree; absent/None = NOT opened (the pre-990 default)",
      _pa.envelope_opened({"envelope_opened": "true"}) is True
      and _pa.envelope_opened({"envelope_opened": "false"}) is False
      and _pa.envelope_opened({"envelope_opened": "1"}) is True
      and _pa.envelope_opened({}) is False and _pa.envelope_opened({"envelope_opened": None}) is False)
_off = _pa.gate_items([_item11(), _item11(envelope_opened=True),
                       _item11(envelope_opened=True, actual_amount=300.0)])
check("11g. gate_items returns EVERY offender with its index, not a bool — a DM confirming twenty "
      "envelopes must be told which ones, not merely that one is wrong",
      [i for i, _ in _off] == [1], str(_off))
check("11h. gate_message names the rep and the day so the DM knows which box to fill in",
      "Jane Rep" in _pa.gate_message(_off) and "2026-09-08" in _pa.gate_message(_off),
      _pa.gate_message(_off) or "")
check("11i. nothing to say when nothing is blocked", _pa.gate_message([]) is None)

# ── 11j-o: the gate ON THE REAL ENDPOINT ────────────────────────────────────────────────────────
_blocked = None
try:
    asyncio.new_event_loop().run_until_complete(cr.confirm_pickup(
        {"date": "2026-09-08", "picked_up_by": "DM Eleven",
         "items": [_item11(envelope_opened=True)]}, org_id=HOUSE))
except Exception as _e:
    _blocked = _e
check("11j. THE REGRESSION: confirming an envelope marked OPENED with no count is REFUSED (400) — "
      "the short cash can no longer be recorded as a blank",
      _blocked is not None and getattr(_blocked, "status_code", None) == 400, str(_blocked))
check("11k. and NOTHING was written — a blocked confirm never lands a partial pickup",
      st11["cash_pickup"] == [], str(st11["cash_pickup"]))

st11["cash_pickup"] = []
st11["daily_closing"].append(dc_row(id="d11b", store_code="S1", close_date="2026-09-08",
                                    employee_name="Mo Rep", store_cash=200.0))
_blocked2 = None
try:
    asyncio.new_event_loop().run_until_complete(cr.confirm_pickup(
        {"date": "2026-09-08", "picked_up_by": "DM Eleven",
         "items": [_item11(actual_amount=312.0),
                   _item11(employee_name="Mo Rep", amount=200.0, envelope_opened=True)]},
        org_id=HOUSE))
except Exception as _e:
    _blocked2 = _e
check("11l. a MIXED batch is refused WHOLE — the good envelope is not half-committed",
      _blocked2 is not None and st11["cash_pickup"] == [], str(st11["cash_pickup"]))

r11 = asyncio.new_event_loop().run_until_complete(cr.confirm_pickup(
    {"date": "2026-09-08", "picked_up_by": "DM Eleven",
     "items": [_item11(envelope_opened=True, actual_amount=300.0),
               _item11(employee_name="Mo Rep", amount=200.0)]}, org_id=HOUSE))
_r11 = {r.get("employee_name"): r for r in st11["cash_pickup"]}
check("11m. with the count supplied the batch confirms, the flag is stored beside it, and the "
      "SHORTAGE IS RECORDED (312 declared, 300 counted) instead of vanishing",
      _r11["Jane Rep"].get("envelope_opened") is True
      and _r11["Jane Rep"].get("actual_picked_amount") == 300.0
      and r11.get("variance_short") == 1 and r11.get("opened_count") == 1, str(_r11))
check("11n. the SEALED envelope in the same batch writes NO envelope_opened key and no count. "
      "NULL and FALSE are ONE state by design (mig 990: 'FALSE/NULL — collected sealed'), so an "
      "untouched checkbox costs no write and a pre-990 database needs no retry — 11o proves the "
      "read collapses them to False",
      "envelope_opened" not in _r11["Mo Rep"]
      and _r11["Mo Rep"].get("actual_picked_amount") is None
      and _pa.envelope_opened(_r11["Mo Rep"]) is False, str(_r11["Mo Rep"]))
_l11 = cr.closing_pickups(date="2026-09-08", org_id=HOUSE)
_e11 = {e["employee_name"]: e for e in _l11["envelopes"]}
check("11o. GET /pickups exposes envelope_opened, and the short row now reads its COUNT and "
      "variance rather than 'not recorded' with only the envelope amount",
      _e11["Jane Rep"]["envelope_opened"] is True
      and _e11["Jane Rep"]["actual_picked_amount"] == 300.0
      and _e11["Jane Rep"]["pickup_variance"] == -12.0
      and _e11["Jane Rep"]["pickup_variance_status"] == "short"
      and _e11["Mo Rep"]["envelope_opened"] is False, str(_e11))

# ── 11p: BYTE-IDENTITY for a client that never sends the flag (the pre-990 posture) ─────────────
st11["cash_pickup"] = []
asyncio.new_event_loop().run_until_complete(cr.confirm_pickup(
    {"date": "2026-09-08", "picked_up_by": "DM Eleven", "items": [_item11(actual_amount=312.0)]},
    org_id=HOUSE))
check("11p. an older frontend that never sends envelope_opened writes NO such key — an "
      "un-migrated database is byte-identical and the gate never fires",
      "envelope_opened" not in st11["cash_pickup"][0], str(st11["cash_pickup"][0]))

# ── 11q: the billpay sibling inherits the gate from the ONE shared writer (mig 942) ─────────────
_bp_blocked = None
try:
    asyncio.new_event_loop().run_until_complete(cr.billpay_confirm_pickup(
        {"date": "2026-09-08", "picked_up_by": "DM Eleven",
         "items": [_item11(amount=40.0, envelope_opened=True)]}, org_id=HOUSE))
except Exception as _e:
    _bp_blocked = _e
check("11q. BILLPAY MIRROR: the same parameterized confirm enforces the same gate — one rule, "
      "not two that can drift",
      _bp_blocked is not None and getattr(_bp_blocked, "status_code", None) == 400, str(_bp_blocked))

# ── 11r-u: THE FRONTEND HALVES OF THE OWNER'S REPORT (source assertions) ────────────────────────
# These are the two lines that actually produced "it only shows the envelope amount". Neither is
# reachable from Python, so they are pinned at the source: a harness that proves the backend while
# the screen keeps eating the DM's input proves nothing (index 24, the proof-harness audit).
_pg = open("../frontend/src/app/(platform)/closing/pickup/page.tsx").read()


def _code_only(js):
    """Thin alias over harnesslib.js_code_only — THE shared stripper (2026-09-10).

    11s and 11t once pinned an exact line SHAPE and went red on a page whose behaviour was correct,
    because PR #216 made the surrounding code STRICTER. They assert the property now, over code
    rather than prose — the comments explaining the removals quote the removed calls verbatim."""
    from harnesslib import js_code_only
    return js_code_only(js)


_pg_code = _code_only(_pg)
_confirm_btn = "".join(l for l in _pg_code.splitlines(True) if "onClick={confirm}" in l)
check("11r. HALF ONE — the actual-picked input no longer puts the ENVELOPE AMOUNT inside itself as "
      "a placeholder. It read `placeholder={String(e.cash ?? '')}`, so an empty box looked already "
      "filled in and the DM typed nothing",
      "placeholder={String(e.cash ?? '')}" not in _pg
      and "placeholder={mustCount ? 'required' : 'count'}" in _pg)
check("11s. HALF TWO — load() no longer wipes the DM's typed counts. It called `setActuals({})` on "
      "EVERY refetch, and the async store-roster landing is itself a refetch, so counts typed "
      "before it returned were silently discarded before Confirm",
      "setActuals({})" not in _pg_code and "setNotes({})" not in _pg_code
      and "setSel({})" not in _pg_code and "setOpened({})" not in _pg_code
      and "setLoading(true)" in _pg_code)
check("11t. the checkbox is wired to the count requirement on screen too, so the DM is stopped "
      "before the round-trip (the server stays the authority — 11j proves it)",
      "openedNoCount" in _pg_code and "envelope_opened: true" in _pg_code
      and "disabled={" in _confirm_btn and "busy" in _confirm_btn
      and "!selectedKeys.length" in _confirm_btn
      and "openedNoCount.length > 0" in _confirm_btn)
check("11u. and the sales-cash column renders its BASIS, so a POS-calculated split never looks like "
      "one derived from a rep's own declaration (owner 2026-09-08, renamed 2026-10-02)",
      "Cash from sales" in _pg and "cash_sales_basis" in _pg
      and "'POS'" in _pg and "'DECLARED'" in _pg)


# ══ 12. THE ACTUAL PICKED IS TOTALLED, AND UNCOUNTED IS NOT ABSORBED ═════════════════════════════
# OWNER 2026-09-08: "does the cash pick up show the actual pick up and total that at the bottom" —
# it did not. `collected_cash` is the DECLARED envelope figure, which a short pickup does not change,
# so on its own it can never show a shortfall however carefully the DM counts.
#
# The trap this pins: an envelope that was picked up but NOT counted must be neither added in at its
# declared value (which manufactures agreement) nor treated as 0.00 (which manufactures a 100%
# shortfall). It is counted separately and reported — the same silent-zero rule the rest of this file
# lives by.
st = fresh_store(); wire(st)
st["stores"] = [{"org_id": HOUSE, "store_code": "S1", "address": "1 Main St", "market": "Texas",
                 "is_active": True}]
st["daily_closing"] = [
    dc_row(id="t1", store_code="S1", close_date="2026-07-25", employee_name="Jane Rep",
           store_cash=500.0, t_cash=500.0),
    dc_row(id="t2", store_code="S1", close_date="2026-07-25", employee_name="Mo Rep",
           store_cash=300.0, t_cash=300.0),
    dc_row(id="t3", store_code="S1", close_date="2026-07-25", employee_name="Ann Rep",
           store_cash=200.0, t_cash=200.0),
]
st["cash_pickup"] = [
    # picked up AND counted, $40 short
    {"org_id": HOUSE, "store_code": "S1", "close_date": "2026-07-25", "employee_name": "Jane Rep",
     "amount": 500.0, "actual_picked_amount": 460.0, "picked_up": True},
    # picked up, NOT counted
    {"org_id": HOUSE, "store_code": "S1", "close_date": "2026-07-25", "employee_name": "Mo Rep",
     "amount": 300.0, "picked_up": True},
    # Ann Rep's envelope is still out there — not picked up at all
]
r12 = cr.closing_pickups(date="2026-07-25", org_id=HOUSE)
check("12a. the declared totals are unchanged (this is additive, not a redefinition)",
      r12["total_cash"] == 1000.0 and r12["collected_cash"] == 800.0 and r12["ready_cash"] == 200.0,
      f"total={r12['total_cash']} collected={r12['collected_cash']} ready={r12['ready_cash']}")
check("12b. the ACTUAL total covers only the envelope that was actually counted",
      r12["collected_actual"] == 460.0, str(r12["collected_actual"]))
check("12c. it does NOT absorb the uncounted envelope at its declared $300 — that would "
      "manufacture agreement",
      r12["collected_actual"] != 760.0)
check("12d. nor treat it as 0.00 — that would manufacture a 100% shortfall",
      r12["collected_actual_variance"] == -40.0, str(r12["collected_actual_variance"]))
check("12e. the uncounted one is REPORTED, so the total is readable rather than merely correct",
      r12["collected_actual_envelopes"] == 1 and r12["collected_actual_missing"] == 1,
      f"counted={r12['collected_actual_envelopes']} missing={r12['collected_actual_missing']}")
check("12f. an envelope not picked up at all is in neither bucket",
      r12["collected_actual_envelopes"] + r12["collected_actual_missing"] == r12["collected"] == 2)
check("12g. the equipment/accessory split is totalled too",
      r12["total_cash_sales"] == 1000.0, str(r12["total_cash_sales"]))
# NOBODY counted anything -> the total must be an honest zero-with-no-coverage, not a big shortfall.
st["cash_pickup"] = [
    {"org_id": HOUSE, "store_code": "S1", "close_date": "2026-07-25", "employee_name": "Jane Rep",
     "amount": 500.0, "picked_up": True},
]
r12b = cr.closing_pickups(date="2026-07-25", org_id=HOUSE)
check("12h. no counts recorded at all -> zero coverage and ZERO variance, never a $500 shortfall",
      r12b["collected_actual"] == 0.0 and r12b["collected_actual_envelopes"] == 0
      and r12b["collected_actual_variance"] == 0.0 and r12b["collected_actual_missing"] == 1,
      str({k: r12b[k] for k in ("collected_actual", "collected_actual_envelopes",
                                "collected_actual_variance", "collected_actual_missing")}))
# An OVER count is reported as over, not netted into a comfortable-looking small number.
st["cash_pickup"] = [
    {"org_id": HOUSE, "store_code": "S1", "close_date": "2026-07-25", "employee_name": "Jane Rep",
     "amount": 500.0, "actual_picked_amount": 460.0, "picked_up": True},
    {"org_id": HOUSE, "store_code": "S1", "close_date": "2026-07-25", "employee_name": "Mo Rep",
     "amount": 300.0, "actual_picked_amount": 340.0, "picked_up": True},
]
r12c = cr.closing_pickups(date="2026-07-25", org_id=HOUSE)
check("12i. a $40 short and a $40 over across two envelopes nets to 0 on the DAY total — which is "
      "why the per-envelope short/over stays on the row",
      r12c["collected_actual_variance"] == 0.0 and r12c["collected_actual"] == 800.0,
      str(r12c["collected_actual_variance"]))
_src_pg = open("../frontend/src/app/(platform)/closing/pickup/page.tsx").read()
check("12j. the page has a footer TOTAL row (the owner asked for it at the bottom)",
      "<tfoot>" in _src_pg and "footTotals" in _src_pg)
# 12k WAS a literal match on `}, [envelopes])`, and it went stale — and not only in its spelling.
# The footer now PREFERS the server's own `data.totals`, which are computed over the same filtered
# query the rows came from and which apply the uncounted-envelope rule server-side (the comment above
# `footTotals` says so). Summing the rows on screen is the FALLBACK. The rule the check protects is
# unchanged — the footer can never total something the screen did not show — so it is asserted
# against what is now true: both branches present, and the memo recomputing when the rows change.
check("12k. the footer is the SERVER's filter-scoped totals when it has them, and otherwise sums "
      "the rows ON SCREEN — either way it can never total something off-screen",
      "const t = data?.totals" in _src_pg and "for (const e of envelopes)" in _src_pg
      and "[envelopes, data]" in _src_pg)
check("12l. the footer never absorbs an uncounted envelope",
      "if (e.actual_picked_amount == null) { missingCount++; continue }" in _src_pg)
check("12m. 'Collected' is relabelled 'Collected (declared)' so it cannot be read as the counted one",
      "Collected (declared)" in _src_pg and "Actually picked" in _src_pg)

# ══ 13. TOTAL CASH AND CASH FROM SALES — OWNER BUG REPORT 2026-10-02 ═════════════════════════════
# OWNER, verbatim: "the column in daily closing is updated but the cash pick up should show total
# store cash and sales cash, right now it shows for 2612 0903 cash pick up 258 short but 258 is epay
# cash which appears on the next report for epay pick up, this cash pick up report should not show
# anything short since 15 is declared as store cash and 258 as epay and the total is 273 — cash pick
# up should only show the cash from sales and a column for total cash".
#
# Reproduced against live data first: B-2612 / 2026-09-03 / Kashif — daily_closing t_cash 273.00,
# epay_on_cash 258.00; cash_pickup amount 273.00, actual_picked_amount 15.00 → variance −258.00,
# exactly the bill-pay cash the bill-pay screen collects. The fixture below is that store-day.
print("\n== 13. the two cash figures the owner asked for, on the real endpoint ==")
st = fresh_store(); wire(st)
st["stores"] = [{"org_id": HOUSE, "store_code": "B-2612", "address": "2612 Broadway",
                 "market": "NY", "is_active": True}]
st["daily_closing"] = [
    dc_row(id="k1", store_code="B-2612", store_name="2612 Broadway", close_date="2026-09-03",
           employee_name="Kashif", t_cash=273.0, store_cash=273.0, epay_cash=0.0,
           epay_on_cash=258.0),
]
st["cash_pickup"] = [
    {"org_id": HOUSE, "store_code": "B-2612", "close_date": "2026-09-03",
     "employee_name": "Kashif", "amount": 273.0, "actual_picked_amount": 15.0, "picked_up": True},
]
r13 = cr.closing_pickups(date="2026-09-03", org_id=HOUSE)
e13 = r13["envelopes"][0]
check("13a. BOTH figures are on the envelope — the owner asked for the sales cash AND a column for "
      "the total",
      e13.get("cash_sales") == 15.0 and e13.get("cash_gross") == 273.0,
      f"sales={e13.get('cash_sales')} total={e13.get('cash_gross')}")
check("13b. and the sales cash says WHICH figure it was derived from, so a number taken from a "
      "rep's declaration never looks like a POS-calculated one",
      e13.get("cash_sales_basis") == "declared", str(e13.get("cash_sales_basis")))
check("13c. the drawer is read through the ONE home, so it is the whole drawer either era",
      e13["cash_gross"] == cr.envelope_report_mod.declared_total_cash(st["daily_closing"][0], HOUSE_AXIS))
check("13d. the totals carry the sales-cash figure under its own name",
      r13["total_cash_sales"] == 15.0, str(r13.get("total_cash_sales")))
check("13e. with the netting switch OFF the amount collected is still the drawer — turning it on is "
      "money-touching and stays the owner's call (mig 989/1038)",
      e13["cash"] == 273.0 and e13["billpay_basis"] == "off")

# The SAME store-day with the tenant's switch on and the declared source chosen (mig 1038).
st["cash_pickup_config"] = [{"org_id": HOUSE, "pickup_nets_pos_billpay_cash": True,
                             "pickup_billpay_net_source": "declared"}]
r13b = cr.closing_pickups(date="2026-09-03", org_id=HOUSE)
e13b = r13b["envelopes"][0]
check("13f. REGRESSION: with the switch on and the declared source, the envelope asks for the "
      "$15.00 of sales cash — not $273.00",
      e13b["cash"] == 15.0, str(e13b["cash"]))
# THE STORED ROW IS NOT REWRITTEN. This pickup's $273.00 was recorded when the drawer was what the
# DM was asked for, so its variance against the $15.00 counted is still −$258.00 — that IS what
# happened, and re-scoring it against today's basis would rewrite what a DM was asked to collect.
# What the screen owes the reader is the STATEMENT that the basis has changed, which is what mig 1039
# exists for. Every pickup recorded from here on carries the netted amount and reads level (13f).
check("13g. the stored pickup's own variance is NOT silently re-scored — $273.00 is what the DM was "
      "asked for that day and −$258.00 is what happened",
      e13b["pickup_variance"] == -258.0 and e13b["pickup_variance_status"] == "short",
      f"{e13b['pickup_variance']} / {e13b['pickup_variance_status']}")
check("13g2. instead the row SAYS its basis is no longer the one in force, so nobody reads that "
      "−$258.00 as a shortage of sales cash",
      e13b["amount_basis"]["stale"] is True and e13b["amount_basis"]["in_force"] == "declared"
      and "measured against what the DM was asked for" in e13b["amount_basis"]["stale_note"],
      str(e13b["amount_basis"]))
check("13g3. and a row whose basis MATCHES the one in force is not flagged stale",
      cr.pickup_basis_label("declared", "declared")["stale"] is False
      and cr.pickup_basis_label("off", "off")["stale"] is False)
check("13g4. control: were 'stale' hard-coded false, 13g2 would read the −$258.00 with no "
      "explanation at all",
      cr.pickup_basis_label(None, "declared")["stale"] is True
      and cr.pickup_basis_label(None, "off")["stale"] is False)
check("13h. and the whole drawer is STILL shown beside it — nothing was hidden to make it balance",
      e13b["cash_gross"] == 273.0 and e13b["billpay_netted"] == 258.0)
check("13i. the basis is named on the row, so the screen can say which cash this is",
      e13b["billpay_basis"] == "declared" and e13b["billpay_net_source"] == "declared")
check("13j. the default source leaves this store-day un-netted (no POS figure) and SAYS so, rather "
      "than netting a fabricated zero",
      (lambda: (st["cash_pickup_config"].__setitem__(0, {"org_id": HOUSE,
                "pickup_nets_pos_billpay_cash": True, "pickup_billpay_net_source": "pos"}),
                cr.closing_pickups(date="2026-09-03", org_id=HOUSE)["envelopes"][0])[1])()
      ["billpay_basis"] == "none")

# ── WHICH CASH A STORED PICKUP IS (mig 1039) ──────────────────────────────────────────────────────
st["cash_pickup_config"] = [{"org_id": HOUSE, "pickup_nets_pos_billpay_cash": True,
                             "pickup_billpay_net_source": "declared"}]
check("13k. the basis a pickup written RIGHT NOW would record comes from the config in force, "
      "server-side — not from anything the client asserts",
      cr.pickup_amount_basis(cr.sb(), HOUSE) == "declared")
st["cash_pickup_config"] = []
check("13l. and with no config at all it is 'off' — the drawer, which is what the amount then is",
      cr.pickup_amount_basis(cr.sb(), HOUSE) == "off")
check("13m. a stored row that recorded no basis is read as UN-RECORDED, never backfilled into a "
      "claim somebody made (the mig-1036 rule, same house rule)",
      cr.pickup_basis_label(None)["recorded"] is False
      and "not recorded" in cr.pickup_basis_label(None)["label"]
      and cr.pickup_basis_label(None)["basis"] == "off")
check("13n. every basis the vocabulary has is worded, and a word it does not have degrades rather "
      "than raising",
      all(cr.pickup_basis_label(b)["recorded"] and cr.pickup_basis_label(b)["label"]
          for b in cr.billpay_netting.PICKUP_BASES)
      and cr.pickup_basis_label("drawer")["recorded"] is False)
check("13o. the pickup list READS the stored basis back, so a span of history can be interpreted "
      "after a source change",
      r13["envelopes"][0]["amount_basis"] is not None
      and r13["envelopes"][0]["amount_basis"]["recorded"] is False)
check("13p. an envelope nobody has picked up carries no basis at all — there is no amount yet to "
      "have a basis",
      cr.closing_pickups(date="2026-09-03", org_id=HOUSE, employee="nobody")["envelopes"] == [])

# ── THE PRE-MIG-103 ERA (the sibling the same report exposed) ──────────────────────────────────────
# A closing row from before mig 103 spells the drawer as store_cash + epay_cash, two REAL separate
# amounts, and has no epay_on_cash at all. Live 2026-10-02: 89 such rows, 78 of them with epay_cash
# > 0 (one $744.00). Every site that read `epay_on_cash` raw reported $0.00 of bill-pay cash for
# them, and every site that read `t_cash` alone reported a $0.00 drawer.
st2 = fresh_store(); wire(st2)
st2["stores"] = [{"org_id": HOUSE, "store_code": "B-652", "address": "652 Elm",
                  "market": "NY", "is_active": True}]
st2["daily_closing"] = [
    {"org_id": HOUSE, "id": "L1", "close_date": "2026-07-01", "store_code": "B-652",
     "store_name": "652 Elm", "employee_name": "Sunethri", "t_cash": None,
     "store_cash": 10.0, "epay_cash": 744.0, "envelope_picture": None},
]
r14 = cr.closing_pickups(date="2026-07-01", org_id=HOUSE)
check("13q. a pre-mig-103 envelope's TOTAL cash is the whole $754.00 drawer, not the $10.00 the "
      "`t_cash` column does not hold",
      r14["envelopes"] and r14["envelopes"][0]["cash_gross"] == 754.0,
      str(r14["envelopes"][0]["cash_gross"] if r14["envelopes"] else None))
check("13r. and its SALES cash is $10.00 — the legacy `epay_cash` leg is recognised as bill-pay "
      "cash, where it used to read $0.00 and make the whole drawer look like sales",
      r14["envelopes"][0]["cash_sales"] == 10.0 and r14["envelopes"][0]["cash_billpay_used"] == 744.0,
      f"sales={r14['envelopes'][0]['cash_sales']} billpay={r14['envelopes'][0]['cash_billpay_used']}")
check("13s. the bill-pay envelope for that same row is $744.00, not the $0.00 it reported before",
      cr.envelope_report_mod.declared_billpay_cash(st2["daily_closing"][0]) == 744.0)

# ── CONTROLS ──────────────────────────────────────────────────────────────────────────────────────
check("13t. control: the mig-103+ era is UNCHANGED by the era rule — the drawer is still `t_cash`",
      cr.envelope_report_mod.declared_total_cash(
          {"t_cash": 273.0, "store_cash": 273.0, "epay_cash": 0.0}, HOUSE_AXIS) == 273.0)
check("13u. control: were the era test dropped, 13q would read $10.00 (the bare `store_cash`) and "
      "13r would read $754.00 of sales cash",
      cr.envelope_report_mod.declared_total_cash({"t_cash": None, "store_cash": 10.0,
                                                  "epay_cash": 744.0}, HOUSE_AXIS) != 10.0)

# ── THE SCREEN SAYS BOTH, AND SAYS WHICH IS BEING COLLECTED ───────────────────────────────────────
_pg13 = open("../frontend/src/app/(platform)/closing/pickup/page.tsx").read()
check("13v. both columns are on the page under the owner's own words",
      "'Cash from sales'" in _pg13 and "'Total cash'" in _pg13)
check("13w. and the page marks WHICH of the two is the amount being collected, so a DM never has to "
      "guess which number to count against",
      "COLLECTING" in _pg13 and "const collecting = " in _pg13)
check("13x. the page does not re-derive the netting rule — it compares the server's own amount",
      "e.cash_sales) < 0.005" in _pg13 and "pickup_nets" not in _pg13)
check("13y. the basis badge rides the sales-cash column (POS vs declared vs no bill-pay)",
      "cash_sales_basis" in _pg13 and "'POS'" in _pg13 and "'DECLARED'" in _pg13)
check("13z. and the export carries both figures, which is collected, and the recorded basis",
      "'Cash from sales'" in _pg13 and "'Collecting'" in _pg13
      and "'Recorded basis (collected)'" in _pg13)
check("13aa. the old single-name key is gone from the page — one fact, one name",
      "cash_equip_acc" not in _pg13)
check("13ab. and a pickup recorded on a basis the screen no longer uses SAYS so beside its "
      "variance, rather than the variance being re-scored or left unexplained",
      "amount_basis?.stale" in _pg13 and "collected on " in _pg13
      and "stale_note" in _pg13)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# 14. A DISPOSITION IS SCORED AGAINST ITS OWN ENVELOPE (owner report 2026-12-05, index §48.9)
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# *"Rajiv just tried to update the cash at 5135 before picking up and corrected the amount but the
# share did not correct the amount and it took around 668 as it was showing earlier and went to the
# management step"*.
#
# Measured live before the fix: eight envelopes opened and counted on 2026-12-05 were handed to
# management, and the hand-over stored the WHOLE DECLARED DRAWER as the figure to score them
# against ($1,340.00 against a $661.84 envelope the DM had counted at $370.00). Seven of the eight
# were flagged as a mismatch; not one was. The expected figure had two homes and the writer used
# the wrong one.
#
# This section fails the build if the writer stops dereferencing the one home, if a second
# tolerance literal appears, if the drawer fallback escapes the no-envelope branch, or if a screen
# claims the expected figure back.
print("\n== 14. a deposit/hand-over is scored against the envelope, never a re-derived drawer ==")

from app.modules.closing import pickup_actual as _pa14  # noqa: E402


def _env14(amount, basis="off", counted=None):
    r = {"amount": amount, "amount_basis": basis}
    if counted is not None:
        r["actual_picked_amount"] = counted
    return r


# ── 14a-g: the pure home ───────────────────────────────────────────────────────────────────────────
check("14a. the expected figure for a disposition is the ENVELOPE's own amount",
      _pa14.disposition_expected(_env14(661.84, "pos"), "cash_pickup")["amount"] == 661.84)
check("14b. and it names where it came from, so a reply can be honest about it",
      _pa14.disposition_expected(_env14(5.0), "cash_pickup")["source"]
      == _pa14.EXPECTED_FROM_ENVELOPE)
check("14c. an envelope with no row, and one with no snapshot, have NO expected figure — never 0.00",
      _pa14.disposition_expected(None, "cash_pickup")["amount"] is None
      and _pa14.disposition_expected({"amount_basis": "off"}, "cash_pickup")["amount"] is None)
check("14d. the count already recorded on the envelope rides with it, so the correction can be "
      "offered instead of asked for again",
      _pa14.disposition_expected(_env14(661.84, "pos", 370.0), "cash_pickup")["counted"] == 370.0)
check("14e. a POS-netted envelope cannot be scored, and the verdict REFUSES rather than accuses "
      "(the live defect: seven true hand-overs flagged)",
      (lambda v: v["flagged"] is False and v["matched"] is None and bool(v["reason"]))(
          _pa14.disposition_match(
              _pa14.disposition_expected(_env14(661.84, "pos", 370.0), "cash_pickup"), 370.0)))
check("14f. a real shortage on a comparable basis is STILL flagged, to the cent",
      (lambda v: v["flagged"] is True and v["variance"] == -6.52)(
          _pa14.disposition_match(
              _pa14.disposition_expected(_env14(274.52, "off", 268.0), "cash_pickup"), 268.0)))
check("14g. the bill-pay envelope has no basis column by construction and is NOT refused for it "
      "(the sibling a basis guard breaks if it asks for a column)",
      _pa14.disposition_expected({"amount": 500.0}, "billpay_pickup")["comparable"] is True)

# ── 14h-k: what a pickup summary SAYS ─────────────────────────────────────────────────────────────
check("14h. a counted envelope is reported at its COUNT, not at the figure the count replaced",
      _pa14.reported_figures({"amount": 661.84, "actual_amount": 370})["figure"] == 370.0)
check("14i. an uncounted envelope is reported at its snapshot, and says it was not counted",
      (lambda f: f["figure"] == 661.84 and f["counted"] is None and f["counted_wins"] is False)(
          _pa14.reported_figures({"amount": 661.84})))
check("14j. a counted $0.00 is a count ('I opened it and it was empty'), never an absence",
      _pa14.reported_figures({"amount": 100, "actual_amount": 0})["counted_wins"] is True)
check("14k. nobody counting anything is ABSENCE, never a zero counted total",
      _pa14.reported_total([{"amount": 5.0}])["counted_total"] is None)
check("14l. the two totals are reported separately, neither standing for the other (tonight's real "
      "batch was $3,089.00 declared against $1,732.00 counted in 8 of 23 envelopes)",
      (lambda t: t["counted_rows"] == 2 and t["counted_total"] == 638.0
       and t["declared_total"] == 936.36)(
          _pa14.reported_total([{"amount": 661.84, "actual_amount": 370},
                                {"amount": 274.52, "actual_amount": 268}])))

# ── 14m-s: THE WRITER IS WIRED TO THE HOME (source locks) ─────────────────────────────────────────
_rt14 = open("app/modules/closing/router.py").read()


def _fn_body(src, name):
    """The source of one top-level function — from its own `def` to the next top-level one. Both
    spellings, because `_notify_pickup` is `async def` and a lock that only knows one of them reads
    an absent function as a passing check."""
    i = min(k for k in (src.find(f"\ndef {name}("), src.find(f"\nasync def {name}(")) if k >= 0)
    nxt = [k for k in (src.find("\ndef ", i + 1), src.find("\nasync def ", i + 1)) if k > 0]
    return src[i:(min(nxt) if nxt else len(src))]


_dep14 = _fn_body(_rt14, "_record_deposit_impl")
check("14m. the deposit/hand-over writer READS the envelope row it is about",
      '.table(table).select("*")' in _dep14 and '.eq("employee_name", emp)' in _dep14)
check("14n. and takes its expected figure from the one home",
      "_pickup_actual.disposition_expected(" in _dep14)
check("14o. and its verdict from the same home — no second tolerance literal in the writer",
      "_pickup_actual.disposition_match(" in _dep14 and "<= 1.0" not in _dep14)
check("14p. the tolerance itself has ONE home",
      "DISPOSITION_TOLERANCE" in open("app/modules/closing/pickup_actual.py").read())
check("14q. the drawer/claimed fallback is reachable ONLY where the envelope has no figure of its "
      "own — otherwise the two answers diverge again",
      _dep14.count("declared_fn(") == 1 and _dep14.count("payload.declared_amount") == 1
      and "if declared is None:" in _dep14)
check("14r. the reply states which figure was used, whether it could be scored, and the count "
      "already on the envelope",
      '"expected_source"' in _dep14 and '"comparable"' in _dep14
      and '"counted_at_pickup"' in _dep14)
check("14s. the pickup summary that goes to management dereferences the same home for its figures",
      (lambda b: "_pickup_actual.reported_total(" in b and "_pickup_actual.reported_figures(" in b)(
          _fn_body(_rt14, "_notify_pickup")))

# ── 14t-v: THE SCREENS (source locks — the correction must reach the human too) ───────────────────
_dr14 = open("../frontend/src/app/(platform)/closing/deposit-recon/page.tsx").read()
check("14t. the hand-over box starts from the count already recorded on the envelope",
      "handoverPrefill" in _dr14 and "actual_picked_amount" in _dr14)
check("14u. and the row shows that count beside the expected figure, so nobody retypes blind",
      "already counted" in _dr14)
for _pg14 in ("pickup", "billpay-pickup"):
    _src14 = open(f"../frontend/src/app/(platform)/closing/{_pg14}/page.tsx").read()
    check(f"14v. the {_pg14} page no longer CLAIMS the expected figure — the server resolves it "
          "from the envelope",
          "declared_amount: dep.e.cash" not in _src14)


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# §15. WHAT WAS COLLECTED ASKS EVERY DOOR, AND ONE HOME ANSWERS (owner report 2026-12-07)
#
# "when Rajiv updates that he picked up 190 instead of 210 the system still captures 210 and the
# 3 way recon reflects 210 whereas the 3 way recon and all related reports should show the actual
# cash picked by the dm or the management … check and fix platform wide."
#
# The figure was stored (`cash_pickup.deposit_amount` = 190.00 on B-559 / 2026-11-24) and every
# reader asked `actual_picked_amount` alone, so it read as absent and the declaration stood in.
# These checks fail the build if a reader stops dereferencing `collected_figures`/`collected_total`,
# if the door order stops being a declared value, or if the basis gate on the difference is lost.
# ═════════════════════════════════════════════════════════════════════════════════════════════════
_pa15 = open("app/modules/closing/pickup_actual.py").read()
_rt15 = open("app/modules/closing/router.py").read()
_da15 = open("app/modules/closing/deposit_accountability.py").read()
_er15 = open("app/modules/closing/envelope_report.py").read()

check("15a. the collected figure has ONE home, and it is pure",
      "def collected_figures(" in _pa15 and "def collected_total(" in _pa15)
check("15b. every door is a declared VALUE, not a literal spelled at a call site",
      all(k in _pa15 for k in ("COLLECTED_FROM_PICKUP_COUNT", "COLLECTED_FROM_MGMT_COUNT",
                               "COLLECTED_FROM_DEPOSIT", "COLLECTED_FROM_DECLARED"))
      and "COLLECTED_MEASURED_SOURCES" in _pa15)
check("15c. the ORDER the doors answer in is declared once, so no caller re-ranks them",
      _pa15.count("COLLECTED_MEASURED_SOURCES = ") == 1
      and "for s in COLLECTED_MEASURED_SOURCES if s in doors" in _pa15)
check("15d. a declaration is never reported as a measurement",
      '"measured": source != COLLECTED_FROM_DECLARED' in _pa15)
check("15e. the DIFFERENCE is basis-gated by the one home for that judgement, never re-decided",
      "count_comparable(" in _pa15 and 'if f["comparable"]:' in _pa15)
check("15f. and a refused row is COUNTED, not dropped in silence",
      '"incomparable_rows": incomparable_rows' in _pa15)
check("15g. a stored zero is a measurement and a blank is not — one predicate for every door",
      "def _recorded(v):" in _pa15 and _pa15.count("_recorded(") >= 5)
check("15h. a total over no envelopes is ABSENT, never a zero that reads as empty bags",
      '"collected_total": None' in _pa15)
check("15i. the short/over verdict still asks the pickup count ALONE — a deposit is not a count "
      "of the bag, and 5 live rows carry both figures with different values",
      "def has_actual(row):" in _pa15
      and 'v = (row or {}).get("actual_picked_amount")' in _pa15)
check("15j. management's count is indexed ONCE, by its owning module, at the envelope's grain",
      "def mgmt_counted_by_envelope(" in _er15 and "def mgmt_count_key(" in _er15)
check("15k. and that key FOLDS CASE, or the join silently finds nothing",
      "casefold()" in _er15.split("def mgmt_count_key(")[1][:400])
check("15l. the cash pickup list dereferences the home for every envelope AND its totals",
      _rt15.count("_pickup_actual.collected_figures(") >= 2
      and _rt15.count("_pickup_actual.collected_total(") >= 2)
check("15m. the pickup list passes management's index to BOTH, or the row and the total disagree",
      _rt15.count("mgmt_by_key=_mgmt_counted") >= 1
      and "envelope_report_mod.mgmt_counted_by_envelope(" in _rt15)
check("15n. the four count-only tiles ask has_actual rather than re-deriving it with their own "
      "`is not None` — that re-derivation is how the question got a second answer",
      'e["picked_up"] and _pickup_actual.has_actual(e)' in _rt15
      and 'e.get("actual_picked_amount") is not None), 2),' not in _rt15)
check("15o. the 3-WAY RECON carries the collected leg",
      '_collected_by_store' in _rt15 and 's_out["collected"] = {' in _rt15)
check("15p. and its first three legs are untouched — the drawer really did hold 210.00",
      '"closing": cv, "x_report": xv, "sales": sv' in _rt15)
check("15q. the recon's leg counts only envelopes that LEFT the store",
      'if not _r.get("picked_up"):' in _rt15)
check("15r. the accountability board reports the same figure per envelope and per day",
      "_collected_figures(r)" in _da15 and "_collected_total([r for r in rs" in _da15)
check("15s. the new leg is named in sources_present, so an empty one reads as absent",
      '"collected": bool(_collected_by_store)' in _rt15)

# ── 15t-w: THE SCREENS (source locks — the figure must reach the human) ───────────────────────────
_pu15 = open("../frontend/src/app/(platform)/closing/pickup/page.tsx").read()
_3w15 = open("../frontend/src/app/(platform)/closing/tender-recon-3way/page.tsx").read()
check("15t. the pickup page shows the collected figure and WHICH door it came in by",
      "Collected (actual)" in _pu15 and "collected_source" in _pu15)
check("15u. the door wording is declared ONCE on that page, not re-worded per surface",
      _pu15.count("COLLECTED_DOOR") >= 2 and _pu15.count("'counted at pickup'") == 1)
check("15v. the 3-way recon page shows the collected leg beside the three declared ones",
      "s.collected" in _3w15 and "collected —" in _3w15)
check("15w. and says how many envelopes carry a recorded figure, so a declared fallback is visible",
      "measured_envelopes" in _3w15 and "not counted" in _3w15)

# ── 15x: THE CONTROL. These locks must be able to FAIL. ──────────────────────────────────────────
check("15x. control — the anchors above are really present in the sources read "
      "(a lock that reads an absent file passes vacuously)",
      len(_pa15) > 5000 and len(_rt15) > 100000 and len(_er15) > 5000
      and "collected" in _pu15 and "collected" in _3w15)


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# §16. A COLUMN NAMED FOR AN EVENT REPORTS WHAT WAS RECORDED AT THAT EVENT — AND A GAP NAMES THE
#      SIDE IT IS MEASURED AGAINST (owner report 2026-12-08)
#
# "Check cash pick for 559! from 11/5 it shows collecting declared 25.94 vs declared — what does
# that mean I don't see a figure of 25.94 on dm verify I see 25.94 under handed over under cash
# deposit recon - what is going on"
#
# MEASURED (B-559 / 2026-11-05, house org): `amount` 25.94 (`amount_basis` 'pos'), `disposition`
# 'handed_to_mgmt', `deposit_amount` 0.00 — the hand-over record said $0.00 and the column headed
# "Handed over" showed $25.94. Two instances of one class:
#   (1) the pickup screen's chip WORDED the comparison itself ("vs declared"), written when 'pos'
#       was the only basis, so on the declared basis it named the side the figure already was;
#   (2) the accountability board summed the DECLARED snapshot into every disposition state.
# These checks fail the build if either copy comes back.
# ═════════════════════════════════════════════════════════════════════════════════════════════════
_bn16 = open("app/modules/closing/billpay_netting.py").read()
_da16 = open("app/modules/closing/deposit_accountability.py").read()
_rt16 = open("app/modules/closing/router.py").read()
_pu16 = open("../frontend/src/app/(platform)/closing/pickup/page.tsx").read()
_dr16 = open("../frontend/src/app/(platform)/closing/deposit-recon/page.tsx").read()

check("16a. the gap's counterpart is worded in ONE home, keyed by the basis in force",
      "def pos_gap_phrase(" in _bn16 and "GAP_COUNTERPART = {" in _bn16
      and _bn16.count("GAP_COUNTERPART = ") == 1)
check("16b. and that home refuses to word a gap that does not exist",
      'if not res.get("pos_disagrees") or res.get("pos_gap") is None:' in _bn16)
check("16c. `pos_gap` itself keeps its single definition — only the WORDS follow the basis",
      _bn16.count('out["pos_gap"] = _r2(_declared_sum - pos)') == 1)
check("16d. the pickup list SENDS the phrase",
      'e["billpay_pos_gap_phrase"] = billpay_netting.pos_gap_phrase(_res)' in _rt16)
check("16e. and the screen RENDERS it instead of wording the comparison itself",
      "{fmt(Math.abs(e.billpay_pos_gap))} {e.billpay_pos_gap_phrase" in _pu16
      and "Math.abs(e.billpay_pos_gap))} vs declared" not in _pu16)
check("16f. each disposition state's collected total comes from the one home, per state",
      all(k in _da16 for k in ("deposited_collected = _collected_total(",
                               "handed_collected = _collected_total(",
                               "undisposed_collected = _collected_total("))
      and "state_rows[st].append(r)" in _da16)
check("16g. the state rows are the ones that LEFT the store — an unpicked envelope is in none",
      'state_rows = {k: [] for k in agg}' in _da16
      and _da16.count("state_rows[st].append(r)") == 1
      and 'if st != "unpicked":' in _da16)
check("16h. the DECLARED totals are untouched beside them — the envelope really was declared to "
      "hold that, and `picked_total` stays the declared movement figure",
      '"handed_total": round(agg["handed_confirmed"] + agg["handed_unconfirmed"], 2)' in _da16
      and '"picked_total": round(picked_total, 2)' in _da16)
check("16i. a range where nobody recorded a figure reads as ABSENT, never as empty bags",
      "def sum_collected_total(rows, key):" in _da16 and "return round(sum(vals), 2) if vals else None" in _da16)
check("16j. the endpoint's own summary DEREFERENCES that fold rather than re-summing it",
      '_da.sum_collected_total(out, "handed_collected")' in _rt16
      and '_da.sum_collected_total(out, "deposited_collected")' in _rt16)
check("16k. the board shows the recorded figure in both columns, through ONE renderer",
      "recordedFigure(r.handed_collected, r.handed_total)" in _dr16
      and "recordedFigure(r.deposited_collected, r.deposited_total)" in _dr16
      and _dr16.count("function recordedFigure(") == 1)
check("16l. and an uncounted figure is labelled, so a declaration never wears a measurement's "
      "clothes",
      "const measured = (b?.measured_rows || 0) > 0" in _dr16 and "· declared" in _dr16)
check("16m. the GREEN rule is still about disposition, not about an amount",
      "green = picked_n > 0 and unaccounted == 0" in _da16)
check("16n. control — the anchors above are really present in the sources read",
      len(_bn16) > 5000 and len(_da16) > 5000 and len(_rt16) > 100000
      and len(_pu16) > 10000 and len(_dr16) > 10000)


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# §17. A DIFFERENCE MUST BE TRACEABLE TO ITS PARTS, AND THE PARTS HAVE ONE DERIVATION
#      (owner report 2026-12-09)
#
# "Check the cash deposit reconciliation for 11/09 for 559 I just entered 1256 from Rajiv's login as
# the cash picked up thr system still shows 1335.63 , 2 issues why is it not saving the amount
# entered as what was picked up and second the system should show where the discrepancy is coming
# from not just 79.63 short , the details of cash should be listed below where it is store cash or
# epay cash"
#
# MEASURED: `cash_pickup` row b234875d (B-559 / 2026-11-09) holds `actual_picked_amount` 1256.0 —
# the count SAVED, and the board's "Picked up" column was reporting the declared envelope (§48.11,
# one column over). The second ask needs the PARTS of the expected figure, which are derived in
# exactly one place: the pickup list, through `billpay_netting.net_store_day`. These checks fail the
# build if the board starts deriving them itself, or if an absent part becomes a zero.
# ═════════════════════════════════════════════════════════════════════════════════════════════════
_da17 = open("app/modules/closing/deposit_accountability.py").read()
_rt17 = open("app/modules/closing/router.py").read()
_dr17 = open("../frontend/src/app/(platform)/closing/deposit-recon/page.tsx").read()

check("17a. the fold has one home and the parts it folds are a declared value",
      "def expected_breakdown(rows):" in _da17 and "EXPECTED_PARTS = (" in _da17
      and _da17.count("EXPECTED_PARTS = ") == 1)
check("17b. an absent part is ABSENT, never a zero — 'no bill-pay figure' is not '$0.00'",
      "sums = {k: None for k in EXPECTED_PARTS}" in _da17
      and ("if v is None:" + chr(10) + " " * 16 + "continue") in _da17)
check("17c. and the fold says how many envelopes it could NOT explain",
      '"missing_parts": missing' in _da17)
check("17d. the day's breakdown covers only the envelopes that LEFT the store",
      ('"expected_breakdown": expected_breakdown(' in _da17
       and '[r for r in rs if envelope_state(r) != "unpicked"])' in _da17))
check("17e. each envelope carries the parts it was GIVEN and never invents them",
      '"expected_parts": (r.get("expected_parts")' in _da17
      and 'if isinstance(r.get("expected_parts"), dict) else None)' in _da17)
check("17f. the board READS the pickup list's derivation instead of re-deriving the envelope",
      "_pu_payload = closing_pickups(" in _rt17
      and _rt17.count("billpay_netting.net_store_day(") == 1)
check("17g. the envelope key is ONE home and case-folded (a second spelling has made a phantom "
      "store here before)",
      "def _envelope_parts_key(" in _rt17 and _rt17.count("def _envelope_parts_key(") == 1
      and _rt17.count("_envelope_parts_key(") >= 3 and ".strip().casefold()" in _rt17)
check("17h. and it FAILS SOFT — a traceability panel must never take the board down",
      "WARN deposit-accountability expected parts unavailable" in _rt17)
check("17i. the screen lists the three parts the owner named, per rep",
      all(t in _dr17 for t in ("Total cash declared", "${procName} cash",
                               "Store cash expected", "DM counted"))
      # RULE TWO: the processor's name is the TENANT's word, read through the one home — never
      # spelled here. The house org's is "ePay", which is exactly why it may not be a literal.
      and "term('processor', 'Bill-pay')" in _dr17)
check("17j. a part nobody recorded reads as 'not recorded', never as a zero",
      "not recorded" in _dr17 and "v === null || v === undefined" in _dr17)
check("17k. and it names WHICH basis the bill-pay figure came from",
      "from the POS" in _dr17 and "as declared" in _dr17 and "none declared" in _dr17)
check("17l. the Picked up column reports what the DM recorded, through the same one renderer",
      "recordedFigure(r.collected, r.picked_total)" in _dr17)
check("17m. control — the anchors above are really present in the sources read",
      len(_da17) > 5000 and len(_rt17) > 100000 and len(_dr17) > 10000)


# ── Summary ──────────────────────────────────────────────────────────────────────────────────────
print(f"\n{len(PASS)}/{len(PASS) + len(FAIL)} checks passed")
if FAIL:
    print("FAILED:")
    for f in FAIL:
        print("  -", f)
    sys.exit(1)
