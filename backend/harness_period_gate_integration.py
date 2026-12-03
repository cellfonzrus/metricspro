#!/usr/bin/env python3
"""INTEGRATION — the REAL landing path refuses a month with no year, and WRITES NOTHING (§CORE-66).

The companion to `harness_period_one_spelling.py`, split from it by DEPENDENCY, not by subject.
That file is **stdlib only** and runs in the dependency-free guard job; these checks drive the real
`commcalc.router._ledger_land_rows` and the real `core.period_gate.landing_period`, both of which
import FastAPI, so they belong in a job that installs the backend's dependencies (index §19.25 — a
harness placed in the no-deps job dies on `import fastapi` before check one, and `pipefail` is what
makes that visible instead of green). Keeping them here rather than stubbing the framework proves
the SHIPPED function instead of a stand-in.

WHY AN INTEGRATION TEST AT ALL, when §I already proves the rule. Because the reported defect was a
landing that reported **SUCCESS**: 1,320 rows and $255,756.67 went in under the literal `'october'`
and the upload said it had worked. So the claim that has to be proved is not the refusal sentence —
it is **"not one row was written, and no month was emptied on the way"**. A refusal that fires after
the family-scoped wipe would leave the month emptier than it found it, and would look, to every
report, exactly like the defect it replaced.

Still DB-FREE: the in-memory Supabase client from `harness_intake_fakes`. No network, no database.

AND IT HAS TO BE PINNED THAT WAY, not merely intended. `_ledger_land_rows` takes its client as an
argument, so passing the fake looks like enough — but `_write_upload_trace` takes NO client and
calls `sb()` itself, so the first draft of this file reached the LIVE database and left six rows in
`commcalc.upload_trace` before anyone noticed. `sb` is replaced below for the whole run, and §D
fails the build if a path in the lander is added that calls it without going through the fake. A
harness that can reach production is not DB-free because its docstring says so.

Run: `python3 backend/harness_period_gate_integration.py` from `backend/`.
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from app.modules.account import _period as _PD                               # noqa: E402
from app.modules.core.period_gate import landing_period as _lp               # noqa: E402
from fastapi import HTTPException                                            # noqa: E402

ok = fail = 0


def check(label, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  ok   {label}")
    else:
        fail += 1
        print(f"  FAIL {label}" + (f" — {detail}" if detail else ""))


# ═══ A. THE GATE, through the real import path every door uses ════════════════════════════════
print("\nA. the shared gate")
try:
    _lp("october")
    check("A1 a month with no year is REFUSED at the gate", False, "it was accepted")
except HTTPException as e:
    check("A1 a month with no year is REFUSED at the gate", e.status_code == 400, str(e.detail))
    check("A2 the refusal says nothing was imported", "Nothing was imported" in str(e.detail))
    check("A3 and it names the spelling to type", "October " in str(e.detail), str(e.detail))
check("A4 the month that was MEANT lands, under the canonical spelling",
      _lp("October 2026") == "October 2026" and _lp("oct 2026") == "October 2026"
      and _lp("2026-10") == "October 2026")
check("A5 a blank period still lands periodless (nothing new is refused)", _lp("") == "")
check("A6 a non-period still passes through untouched", _lp("Q3") == "Q3")
for raw in ("sept", "Dec", "may"):
    try:
        _lp(raw)
        check(f"A7 {raw!r} is refused too — the class, not the one spelling", False, "accepted")
    except HTTPException:
        check(f"A7 {raw!r} is refused too — the class, not the one spelling", True)


# ═══ B. THE REAL LEDGER LANDING ════════════════════════════════════════════════════════════════
print("\nB. the real landing refuses, and writes nothing")
_ORG = "00000000-0000-0000-0000-0000000000a1"     # a real uuid: the trace insert checks one
_LEDGER_COLS = ["id", "org_id", "period", "source_report", "account_id", "account_name", "store",
                "rep_user", "order_number", "order_type", "product_name", "trans_date", "due_date",
                "payment_month", "category", "commission", "spiff", "equipment_rebate",
                "residual_monthly", "autopay_residual", "payout_total", "raw_amount", "is_payout",
                "created_at", "origin", "source_table", "source_row_id", "synced_at"]
_ROWS = [{"org_id": _ORG, "product_name": "Activation", "payout_total": 100.0,
          "category": "commission", "is_payout": True},
         {"org_id": _ORG, "product_name": "Upgrade", "payout_total": 155656.67,
          "category": "commission", "is_payout": True}]


def _fake():
    from harness_intake_fakes import FakeDB
    db = FakeDB()
    _ACTIVE["db"] = db
    db.declared["commission_ledger"] = list(_LEDGER_COLS)
    db.declared["upload_log"] = ["id", "org_id", "file_type", "period", "filename", "rows_saved"]
    # mig 202's real shape, read off the live schema — a short guess here made the trace insert
    # fail on a column the fake had not declared, and the lander SWALLOWS that failure, so the
    # assertion about the trace quietly tested nothing
    db.declared["upload_trace"] = ["id", "org_id", "created_at", "source", "filename",
                                   "upload_type", "target_table", "rows_in", "rows_saved",
                                   "status", "skipped", "guard", "periods", "date_counts",
                                   "duration_ms", "note", "error"]
    return db


from app.modules.commcalc import router as _ccr                              # noqa: E402

# EVERY door into a real client is the fake's, for the whole run — see the docstring. `_sb_calls`
# counts the helpers that reach for a client of their own instead of taking one, which §D reports.
_sb_calls = []
_ACTIVE = {"db": None}


def _fake_sb(*_a, **_kw):
    _sb_calls.append(1)
    db = _ACTIVE["db"]
    if db is None:
        raise AssertionError("sb() was called before a fake database was installed")
    return db


_ccr.sb = _fake_sb

LAND = getattr(_ccr, "_ledger_land_rows", None)
check("B0 the real landing function is reachable (the lock's subject is live)", LAND is not None)

if LAND is not None:
    db = _fake()
    try:
        LAND(db, _ORG, [dict(r) for r in _ROWS], "carrier__commission_statement", "october",
             filename="CommissionDetails.xlsx", source="onboarding-intake", meta={})
        check("B1 the REAL ledger landing refuses the month", False, "it landed")
    except HTTPException as e:
        check("B1 the REAL ledger landing refuses the month", e.status_code == 400, str(e.detail))
    landed = db.tables.get("commission_ledger") or []
    check("B2 not one row was written", len(landed) == 0, f"{len(landed)} row(s)")
    check("B3 and no month was emptied on the way — the wipe never ran",
          not (db.tables.get("upload_log") or []) and not (db.tables.get("upload_trace") or []),
          "a refusal after the delete leaves the month emptier than it found it")

    # THE REGRESSION: the month as it was MEANT lands, once, under the spelling every reader uses
    db2, meta = _fake(), {}
    saved = LAND(db2, _ORG, [dict(r) for r in _ROWS], "carrier__commission_statement",
                 "october 2026", filename="CommissionDetails.xlsx",
                 source="onboarding-intake", meta=meta)
    check("B4 'october 2026' lands", saved == 2, f"{saved}")
    check("B5 stored under the ONE canonical spelling", meta.get("period") == "October 2026",
          f"{meta.get('period')!r}")
    stored = {str(r.get("period")) for r in (db2.tables.get("commission_ledger") or [])}
    check("B6 every landed row carries that spelling", stored == {"October 2026"}, f"{stored}")
    check("B7 and a reader of October 2026 matches it",
          meta.get("period") in _PD.period_keys("October 2026"))
    traces = db2.tables.get("upload_trace") or []
    # §CORE-10 — the EXACT count, not a lower bound: one landing writes one trace, and a second
    # one appearing would mean the landing had started double-reporting the same upload.
    check("B8 the landing wrote EXACTLY one trace (this was vacuous until sb() was captured)",
          len(traces) == 1, f"{len(traces)}")
    check("B9 and it reports the canonical month, not the typed one",
          all(str((r.get("periods") or {})) in ("{'October 2026': 2}", "{\"October 2026\": 2}")
              or "October 2026" in str(r.get("periods"))
              for r in traces if r.get("periods")),
          f'{[r.get("periods") for r in traces]}')
    # a period that is NOT a month at all still lands, exactly as before this change
    db3, meta3 = _fake(), {}
    saved3 = LAND(db3, _ORG, [dict(r) for r in _ROWS], "carrier__commission_statement", "",
                  filename="CommissionDetails.xlsx", source="onboarding-intake", meta=meta3)
    check("B10 a blank period still lands periodless — nothing new is refused", saved3 == 2,
          f"{saved3}")


# ═══ C. THE COMPANION IS STILL THE ONE THAT HOLDS THE RULE ════════════════════════════════════
# A split by dependency must not become a split by SUBJECT: if this file ever grew its own copy of
# the rule, the two would drift. It asserts the rule's home and defers to it.
print("\nC. this file proves the shipped path, never a second copy of the rule")
with open(os.path.join(ROOT, "harness_period_one_spelling.py")) as f:
    companion = f.read()
check("C1 the stdlib companion exists and still owns §I–§K (the rule itself)",
      "I. a month with no year is an INCOMPLETE period" in companion)
check("C2 the companion stays stdlib-only — it must not import FastAPI back in",
      "from fastapi import" not in companion and "import fastapi" not in companion,
      "that is what put this file in the installing job")
# The needles are ASSEMBLED, never written as literals: a check that spells out what it forbids
# matches its own source and then reports on itself. That is how C3/C4 first "failed" here.
me = open(os.path.abspath(__file__)).read()
_month = '"' + "Sept" + "ember" + '"'
_shape = "period" + "_shape"
check("C3 this file carries no month-name table of its own", _month not in me, _month)
check("C4 and no copy of the shape rule — it calls the gate", _shape not in me, _shape)


# ═══ D. THE PIN — nothing in the landing path may reach a client this harness did not give it ══
print("\nD. the landing cannot reach a real database")
check("D1 the lander did reach for a client of its own — which is why sb() is captured",
      len(_sb_calls) > 0,
      "if this ever reads zero, the capture is no longer needed and this file should say so")
check("D2 and every such call got the FAKE, so no row can leave this process",
      _ACTIVE["db"] is not None)

print(f"\n{'─' * 78}\n{ok} ok, {fail} FAIL\n{'─' * 78}")
sys.exit(1 if fail else 0)
