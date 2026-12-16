"""Offline proof harness — THE ONE HOME for "does this store still accept new operational entry?"
(`app/modules/core/store_open_for_entry.py`, index §CORE-94).

Run:  cd backend && python3 harness_store_open_for_entry.py

OWNER 2026-12-16: *"close 103 and 1750 but keep trackling thier commisison without expenses or
schdule"*. Closing a store on the roster already stops SCHEDULING (`schedule_week_api` reads
§CORE-45) and already keeps COMMISSION (a closed store keeps its identity, §ACCOUNT-04, so its money
stays keyable and every past month reports exactly as before). It did NOT stop EXPENSES:
`GET /closing/stores` never looked at the active flag at all — it built its option list straight from
`storeops.stores` — so a closed store was still offered on the Daily Closing form, and the write
endpoints behind it asked nothing either. Hiding a picker option would not have been enough: the
POST is reachable without the picker, and "never trust the frontend" is item 3 of the house
checklist.

THE CLASS: **"this store is closed" is one fact, and every surface that acts on it must ask the same
question.** §CORE-45 owns the predicate (is the row active, with NULL meaning active); this module
owns what FOLLOWS from it for a WRITE — and says so in one sentence a submitter can act on, exactly
as `closing/closing_source.refusal_message` does for the store whose closing comes from the feed.

Sections:
  A. accepts_entry — dereferences §CORE-45, including NULL-means-active and the string "false".
  B. open_index — one read per request, folded on the store code's own case (§CORE-33 case rule).
  C. refusal_for — the question a caller actually asks; UNKNOWN IS NOT CLOSED.
  D. The sentence — names the store and what to do, and never names a person.
  E. Every tenant — one org's roster never decides another org's store.
"""
import sys

sys.path.insert(0, ".")

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print(f"  ok   {name}")
    else:
        FAIL.append(f"{name} :: {detail}")
        print(f"  FAIL {name} :: {detail}")


HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "00000000-0000-0000-0000-0000000000bb"

from app.modules.core import store_open_for_entry as soe  # noqa: E402
from app.modules.core import roster_visibility as rv      # noqa: E402


class FakeTable:
    def __init__(self, rows):
        self._rows, self._eq = rows, {}
        self.reads = 0

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self._eq[col] = val
        return self

    def limit(self, *_a):
        return self

    def execute(self):
        self.reads += 1
        out = [r for r in self._rows
               if all(str(r.get(k)) == str(v) for k, v in self._eq.items())]
        return type("R", (), {"data": out})()


class FakeClient:
    def __init__(self, rows):
        self.rows, self.tables = rows, []

    def schema(self, _s):
        return self

    def table(self, _name):
        t = FakeTable(self.rows)
        self.tables.append(t)
        return t

    @property
    def reads(self):
        return sum(t.reads for t in self.tables)


ROSTER = [
    {"org_id": HOUSE, "store_code": "B-1115", "is_active": True},
    {"org_id": HOUSE, "store_code": "B-103", "is_active": False},
    {"org_id": HOUSE, "store_code": "B-1750", "is_active": False},
    {"org_id": HOUSE, "store_code": "B-NULL", "is_active": None},
    {"org_id": HOUSE, "store_code": "B-WIRE", "is_active": "false"},   # off a CSV / a form post
    {"org_id": OTHER, "store_code": "B-103", "is_active": True},       # same code, another tenant
]


def section_predicate():
    print("\n-- A. accepts_entry dereferences the one home --")
    ok("A1 an active store accepts entry", soe.accepts_entry({"is_active": True}) is True)
    ok("A2 a closed store does not", soe.accepts_entry({"is_active": False}) is False)
    ok("A3 NULL means active, as the column's own DEFAULT does",
       soe.accepts_entry({"is_active": None}) is True)
    ok("A4 a missing flag means active", soe.accepts_entry({}) is True)
    ok("A5 the STRING 'false' is not active (it is truthy in Python)",
       soe.accepts_entry({"is_active": "false"}) is False)
    ok("A6 None is not a crash", soe.accepts_entry(None) is True)
    ok("A7 it is §CORE-45's answer, not a second copy of it",
       all(soe.accepts_entry(r) is rv.is_active(r) for r in ROSTER), "diverged from roster_visibility")


def section_index():
    print("\n-- B. open_index — one read, case-folded --")
    c = FakeClient(ROSTER)
    idx = soe.open_index(c, HOUSE)
    ok("B1 one read for the whole roster", c.reads == 1, c.reads)
    ok("B2 the open store is open", idx.get("B-1115") is True, idx)
    ok("B3 the closed stores are closed", idx.get("B-103") is False and idx.get("B-1750") is False, idx)
    ok("B4 a NULL flag is open", idx.get("B-NULL") is True, idx)
    ok("B5 a 'false' string is closed", idx.get("B-WIRE") is False, idx)
    ok("B6 another tenant's row is not in this org's index", len(idx) == 5, sorted(idx))
    ok("B7 an unreadable roster is EMPTY, never a map of refusals",
       soe.open_index(None, HOUSE) == {})


def section_refusal_for():
    print("\n-- C. refusal_for — the question a caller asks --")
    idx = soe.open_index(FakeClient(ROSTER), HOUSE)
    ok("C1 an open store is not refused", soe.refusal_for("B-1115", idx) is None)
    ok("C2 a closed store is refused", bool(soe.refusal_for("B-103", idx)))
    ok("C3 ★ UNKNOWN IS NOT CLOSED ★ — a code the roster does not hold is never refused",
       soe.refusal_for("B-NEVER-SEEN", idx) is None,
       "a feed spelling or an alias must not be mistaken for a closure")
    ok("C4 an empty store code is not refused here (identity is a different check)",
       soe.refusal_for("", idx) is None and soe.refusal_for(None, idx) is None)
    ok("C5 the store code's own case does not decide it (§CORE-33)",
       bool(soe.refusal_for("b-103", idx)) and bool(soe.refusal_for(" B-103 ", idx)))
    ok("C6 an EMPTY index refuses nothing — an unreadable roster must not shut the door",
       soe.refusal_for("B-103", {}) is None and soe.refusal_for("B-103", None) is None)


def section_sentence():
    print("\n-- D. the sentence --")
    msg = soe.refusal_message("B-103")
    ok("D1 it names the store", "B-103" in msg, msg)
    ok("D2 it says what the state IS", "closed" in msg.lower(), msg)
    ok("D3 it says what to do about it", "reopen" in msg.lower(), msg)
    # Never spell a person's name as a needle here: harness_owner_name_not_in_declarations (§CORE-73)
    # allowlists that literal only inside the security locks whose CONTROL it is, and this is not one
    # of them. The attribution words are enough, and they are what a declaration would actually use.
    ok("D4 it attributes the rule to nobody (owner instruction 2026-12-09)",
       not any(w in msg.lower() for w in ("owner", "directive", "per ")), msg)
    ok("D5 it is one sentence a submitter can act on, not a bare code",
       len(msg) > 40 and msg.endswith("."), msg)
    ok("D6 a blank code still yields a usable sentence", bool(soe.refusal_message("")))


def section_every_tenant():
    print("\n-- E. every tenant (owner directive 2026-10-30) --")
    c = FakeClient(ROSTER)
    house, other = soe.open_index(c, HOUSE), soe.open_index(c, OTHER)
    ok("E1 B-103 is closed for the house org", house.get("B-103") is False)
    ok("E2 the SAME code is open for the other tenant", other.get("B-103") is True)
    ok("E3 so one org's closure never refuses another org's store",
       soe.refusal_for("B-103", other) is None and bool(soe.refusal_for("B-103", house)))
    ok("E4 an org with no roster rows refuses nothing",
       soe.open_index(FakeClient([]), HOUSE) == {})


def main():
    section_predicate()
    section_index()
    section_refusal_for()
    section_sentence()
    section_every_tenant()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        print("\nFAILED:")
        for f in FAIL:
            print(" -", f)
        sys.exit(1)
    print("ALL PROOFS HOLD — 0 check(s) failed")


if __name__ == "__main__":
    main()
