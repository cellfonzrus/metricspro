"""Offline proof harness — A STORE-DAY SOMEBODY STARTED AND DID NOT FINISH IS NEVER BLANK, and an
un-corrected entry never reaches a money report (index §29.12). Drives the PURE
`closing/unfinished_day` and the REAL `closing/router.closing_resume` / `_log_attempt` against the
house's shared in-memory client (`harness_intake_fakes.FakeDB`, reused — not a fourth fake client).
No live database, no network.

Run: `cd backend && python3 harness_closing_unfinished_day.py`

THE DEFECT (owner bug report 2026-10-04): *"If the stops the reform entering the 1st closing and
tells them to correct it, the rep tries again but stops at 2 or even after the 1st attempt, the
system should say to correct the entries like it does but also save the last entered data in thr
system so the system is not blank at any time like what happened with Abid"*

MEASURED LIVE FIRST (read-only, 2026-10-04). B-117 / 2026-10-01, employee "Rana": two
`closing_attempt` rows two seconds apart, both `blocked`; entered cash $2,826.00 vs POS $2,631.83
($194.17 over), entered credit $270.00 vs POS $146.59 ($123.41 over), `t_zelle` $225.00; and no
`daily_closing` row at all. The 3-try gate blocks tries 1-2 and auto-accepts the 3rd; he stopped at
two. The money was never lost — it was in the submit trail the whole time. What was wrong was that
every screen read "no closing row" as "nobody submitted", so the store-day rendered exactly like one
nobody worked, and on the DM-verify screen the store did not appear AT ALL (the card loop skips a
store where no rep clocked in or sold, and a DM covering the floor is not on that roster).

THE CLASS: "no closing row" was being read as "nobody submitted", when it can equally mean "somebody
submitted and the gate sent them back" — opposite operational facts, indistinguishable everywhere.

Proves:
  A. PURE — the state vocabulary: four states, labels for each, `OPEN_STATES`, and no
     database/table/hosting name in copy that reaches a screen (index §19.38).
  B. PURE — `state_for` is the one rule: finished beats everything; tries mean awaiting_correction;
     refused-only means turned_away; nothing means not_started.
  C. PURE — `entered_money` / `variance` / `resume_entry`: every tender key present even at zero
     (the `.get()` trap that cost the envelope receipt, §47.8), the variance is the gate's own
     recorded comparison and is `has_pos: False` rather than 0.0 when the feed had nothing.
  D. BEHAVIOURAL, THE REGRESSION — the exact Burnside shape: two blocked tries, no closing. The
     store-day reports `awaiting_correction` with $2,826 entered and $194.17 over. Before this
     package the same inputs produced no state at all.
  E. THE MONEY POINT — an unfinished day writes NO `daily_closing` row, so it cannot reach any of
     the 51 readers of that table. The owner chose "not until corrected" (2026-10-04) and this makes
     it structural rather than a rule to remember.
  F. BEHAVIOURAL — `_log_attempt` keeps the WHOLE entry (mig 1052), so a resumed form comes back
     filled in; and `closing_resume` hands back the rep's own numbers.
  G. DEGRADE pre-migration-1052 — the resume columns do not exist yet: the try is still recorded
     with its money and variance rather than lost.
  H. WIRING LOCKS — these FAIL THE BUILD if the design un-wires:
       H1  no provisional `daily_closing` row is ever written for a blocked submit;
       H2  the rep-facing resume endpoint never returns a POS figure, a variance or the gate's
           directions (the gate tells a rep the direction and never the amount);
       H3  the state is decided ONLY by unfinished_day — no caller re-derives it;
       H4  every reader that words the state has words for all four, and invents no fifth;
       H5  migration 1052 adds every column `_log_attempt` writes, and touches no money column.
"""
import sys
import os
import re
import ast
import asyncio

sys.path.insert(0, ".")

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS" if cond else "FAIL") + f"  {name}" + (f"  [{detail}]" if detail and not cond else ""))


HOUSE = "00000000-0000-0000-0000-000000000001"
ROUTER_PATH = "app/modules/closing/router.py"
ROUTER_SRC = open(ROUTER_PATH).read()
MOD_PATH = "app/modules/closing/unfinished_day.py"
MOD_SRC = open(MOD_PATH).read()
MIG_PATH = "../database/migrations/1052_closing_attempt_full_entry.sql"
VERIFY_PATH = "../frontend/src/components/DailyClosingVerify.tsx"

from harness_intake_fakes import FakeDB                      # noqa: E402
from app.modules.closing import unfinished_day as ud         # noqa: E402
import app.modules.closing.router as cr                      # noqa: E402

#: The live Burnside numbers, so the regression is the reported defect and not a toy.
BURNSIDE = {
    "org_id": HOUSE, "close_date": "2026-10-01", "period": "2026-10", "store_code": "B-117",
    "store_address": "117 E Burnside Ave", "employee_name": "Rana",
    "entered_cash": 2826.0, "entered_credit": 270.0,
    "t_cash": 2826.0, "t_credit": 0.0, "t_ext_cc": 270.0, "t_gift": 0.0,
    "t_store_acct": 0.0, "t_zelle": 225.0, "t_acima": 0.0,
    "b2b_cash": 2631.83, "b2b_credit": 146.59,
    "cash_dir": "over", "credit_dir": "over",
    "blocked": True, "accepted": False, "auto_accepted": False, "refused": False,
}


def try_row(n, **over):
    r = dict(BURNSIDE)
    r["attempt_no"] = n
    r["created_at"] = f"2026-10-01T23:34:{10 + n:02d}+00:00"
    r.update(over)
    return r


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("== A. the vocabulary ==")
check("A1 four states, all distinct", len(set(ud.STATES)) == 4)
check("A2 every state has manager-facing words", all(ud.LABELS.get(s) for s in ud.STATES))
check("A3 the three unclosed states are the open ones",
      set(ud.OPEN_STATES) == {ud.NOT_STARTED, ud.AWAITING_CORRECTION, ud.TURNED_AWAY})
check("A4 a finished day is NOT open", ud.FINISHED not in ud.OPEN_STATES)
_BANNED = ("commcalc", "storeops", "postgres", "supabase", "daily_closing", "closing_attempt",
           "jsonb", "migration", "sql", "postgrest", "vercel", "render", "table")
_bad = [s for s, m in ud.LABELS.items() if any(b in m.lower() for b in _BANNED)]
check("A5 no storage or hosting name in words that reach a screen (§19.38)", not _bad, detail=str(_bad))
check("A6 the tender columns are declared once, and are the eight the form shows",
      ud.TENDER_COLUMNS == ("t_cash", "t_credit", "t_ext_cc", "t_gift", "t_store_acct", "t_zelle", "t_acima"))
check("A7 the resume columns name what the form keeps besides money",
      set(ud.ENTRY_COLUMNS) == {"acc_sale", "upgrade_count", "new_line_count", "postpaid_count",
                                "remarks", "envelope_picture"})

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== B. state_for is the one rule ==")
check("B1 a closing exists -> finished, whatever the history",
      ud.state_for({"id": "x"}, [try_row(1), try_row(2)]) == ud.FINISHED)
check("B2 nothing at all -> not_started", ud.state_for(None, []) == ud.NOT_STARTED)
check("B3 real tries, no closing -> awaiting_correction  (THE BURNSIDE STATE)",
      ud.state_for(None, [try_row(1), try_row(2)]) == ud.AWAITING_CORRECTION)
check("B4 only refusals -> turned_away, not awaiting_correction",
      ud.state_for(None, [try_row(0, refused=True, blocked=False),
                          try_row(0, refused=True, blocked=False)]) == ud.TURNED_AWAY)
check("B5 a refusal beside a real try does not hide the real try",
      ud.state_for(None, [try_row(0, refused=True, blocked=False), try_row(1)]) == ud.AWAITING_CORRECTION)
check("B6 an EMPTY closing row is not a closing (falsy, not None)",
      ud.state_for({}, [try_row(1)]) == ud.AWAITING_CORRECTION)
check("B7 the try/refusal rule is the refusal registry's own, not a second copy",
      "submit_refusal" in MOD_SRC and "is_real_try" in MOD_SRC)
from app.modules.closing import submit_refusal as sr          # noqa: E402
check("B8 and it answers the same as the registry for both shapes",
      ud.is_real_try(try_row(1)) == sr.is_real_try(try_row(1))
      and ud.is_real_try(try_row(0, refused=True)) == sr.is_real_try(try_row(0, refused=True)))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== C. the money and the variance, read not recomputed ==")
_m = ud.entered_money(try_row(1))
check("C1 every tender key is present even at zero (never 'zero' vs 'not fetched')",
      all(k in _m for k in ud.TENDER_COLUMNS))
check("C2 the amounts are the rep's own entry", _m["t_cash"] == 2826.0 and _m["t_zelle"] == 225.0
      and _m["declared_cash"] == 2826.0 and _m["declared_credit"] == 270.0)
_v = ud.variance(try_row(1))
check("C3 the variance is declared minus POS, positive meaning OVER — the live Burnside figures",
      _v["has_pos"] and _v["cash"] == 194.17 and _v["credit"] == 123.41)
check("C4 and carries the gate's own recorded directions",
      _v["cash_dir"] == "over" and _v["credit_dir"] == "over")
_vn = ud.variance(try_row(1, b2b_cash=None, b2b_credit=None))
check("C5 no POS for the day -> has_pos False, variances None, NEVER 0.0",
      _vn["has_pos"] is False and _vn["cash"] is None and _vn["credit"] is None)
check("C6 latest_try is the last REAL try by attempt order",
      ud.latest_try([try_row(1), try_row(2), try_row(0, refused=True)])["attempt_no"] == 2)
check("C7 latest_try of nothing real is empty, not an exception",
      ud.latest_try([try_row(0, refused=True)]) == {} and ud.latest_try([]) == {})
_r = ud.resume_entry(try_row(1, acc_sale=434.0, upgrade_count=3, remarks="4 trade ins"))
check("C8 resume_entry hands back the tenders AND the rest of the form",
      _r["t_cash"] == 2826.0 and _r["acc_sale"] == 434.0 and _r["upgrade_count"] == 3
      and _r["remarks"] == "4 trade ins")
check("C9 a column the try does not carry is ABSENT, not a fabricated zero",
      "postpaid_count" not in _r and "envelope_picture" not in _r)
check("C10 resume_entry reveals NO POS figure or variance",
      not any(k in _r for k in ("b2b_cash", "b2b_credit", "cash_dir", "credit_dir",
                                "declared_cash", "declared_credit")))
check("C11 configured (custom) tenders resume too",
      ud.resume_entry(try_row(1, tenders={"crypto": 10.0}))["tenders"] == {"crypto": 10.0})

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== D. THE REGRESSION — the reported store-day is no longer blank ==")
_d = ud.describe(None, [try_row(1), try_row(2)])
check("D1 B-117 / 2026-10-01 reports awaiting_correction", _d["state"] == ud.AWAITING_CORRECTION)
check("D2 with manager-facing words, not a code", _d["label"] == "Entered, awaiting correction")
check("D3 the day is still OPEN — entering something is not closing it", _d["is_open"] is True)
check("D4 both tries are counted, and none was a refusal", _d["tries"] == 2 and _d["turned_away"] == 0)
check("D5 the money he entered is on it", _d["entered"]["declared_cash"] == 2826.0)
check("D6 and the variance somebody must act on", _d["variance"]["cash"] == 194.17)
check("D7 and who entered it", _d["employee_name"] == "Rana")
check("D8 and when they last tried", str(_d["last_try_at"]).startswith("2026-10-01T23:34"))
_dn = ud.describe(None, [])
check("D9 a day nobody touched stays plainly 'not submitted' — the nag's one true case",
      _dn["state"] == ud.NOT_STARTED and _dn["label"] == "Not submitted" and "entered" not in _dn)
_df = ud.describe({"id": "x"}, [try_row(1)])
check("D10 a finished day carries no entered/variance block to mislead a reader",
      _df["state"] == ud.FINISHED and "entered" not in _df and "variance" not in _df)
_sum = ud.summarize([_d, _dn, _df])
check("D11 summarize counts every state, including the zeroes",
      _sum == {ud.NOT_STARTED: 1, ud.AWAITING_CORRECTION: 1, ud.TURNED_AWAY: 0, ud.FINISHED: 1})

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== E. THE MONEY POINT — an un-corrected entry reaches no money report ==")
check("E1 is_finished is the predicate, and an unfinished day is not finished",
      ud.is_finished({"id": "x"}) is True and ud.is_finished(None) is False and ud.is_finished({}) is False)
check("E2 the module writes nothing at all — no insert/update/upsert anywhere in it",
      not re.search(r"\.(insert|update|upsert|delete)\(", MOD_SRC))
check("E3 and performs no I/O: it imports no client, no framework, no network",
      not re.search(r"^\s*(import|from)\s+(fastapi|httpx|requests|supabase)", MOD_SRC, re.M))
# E4 is about COUPLING, not wording: the module explains the closings table in prose (it must, to
# say why it deliberately writes nothing there) but may never reach a table through a client.
check("E4 the module touches no table through any client — it cannot write a provisional row",
      not re.search(r"\.(table|schema|rpc)\(", MOD_SRC))
check("E5 and takes no client: every function is handed rows the caller already read",
      not re.search(r"def \w+\(\s*client", MOD_SRC))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== F. the real endpoint hands back what the rep typed ==")


# ── A SIGNED-IN CALLER, because §CORE-72 gated this read ─────────────────────────────────────────
# `closing_resume` now asks `_require_own_person` → `_closer_verdict` whose closing this is (index
# §CORE-72, the access probe's run 342). A harness that called the endpoint with NO token was
# answered `403 NO_CALLER_MESSAGE` — correctly: a caller nobody can identify is refused BEFORE the
# pure rule is asked. So §F signs in, as Rana, and resumes HER OWN day; the gate is exercised, not
# relaxed. The two facts the gate resolves are supplied the way production supplies them — a token
# that maps to an `app_users` row, and a `roles` row carrying that role's permissions — so the real
# `_caller_perms`, the real name lookup and the pure `closer_pick.verdict` all run.
RANA, OTHER = "Bearer rana", "Bearer someone-else"
_USERS = {
    "uid-rana":  {"org_id": HOUSE, "role": "sales_rep", "super_admin": False,
                  "full_name": "Rana Bilal", "employee_id": "E1"},
    "uid-other": {"org_id": HOUSE, "role": "sales_rep", "super_admin": False,
                  "full_name": "Abid Hussain", "employee_id": "E2"},
}
_UID = {RANA: "uid-rana", OTHER: "uid-other"}


def sign_in_callers():
    """Point the two identity readers the gate uses at the fixtures above. Patched on the modules the
    gate imports them FROM, because it imports inside the call."""
    import app.modules.core.router as core_router
    import app.core.tenant_middleware as tmw
    core_router._uid_from_token = lambda a: _UID.get((a or "").strip())
    tmw.caller_app_user = lambda uid, _cols="": _USERS.get(uid)


sign_in_callers()


def db_with(tries, closing=None, resume_cols=True):
    db = FakeDB()
    cols = ["id", "org_id", "close_date", "period", "store_code", "store_address", "sfid",
            "employee_name", "attempt_no", "entered_cash", "entered_credit",
            "t_cash", "t_credit", "t_ext_cc", "t_gift", "t_store_acct", "t_zelle", "t_acima",
            "b2b_cash", "b2b_credit", "cash_dir", "credit_dir",
            "blocked", "accepted", "auto_accepted", "refused", "refusal_code", "refusal_detail",
            "tenders", "created_at"]
    if resume_cols:
        cols += list(ud.ENTRY_COLUMNS)
    db.declared["closing_attempt"] = cols
    db.declared["daily_closing"] = ["id", "org_id", "close_date", "store_code", "employee_name",
                                    "t_cash", "released_at", "correction_count", "dedup_key"]
    db.tables["closing_attempt"] = [dict(t) for t in tries]
    db.tables["daily_closing"] = [dict(closing)] if closing else []
    # The store-identity tables the REAL resolver reads (account.coa.store_resolver), so the
    # store-day key under test is the platform's own answer and not a harness stand-in. The
    # B-1800 / '1800 Great Neck Rd' pair is the live shape measured 2026-10-04.
    db.declared["store_mapping"] = ["org_id", "store_code", "store_address"]
    db.declared["store_aliases"] = ["org_id", "alias", "store_code"]
    db.tables["store_mapping"] = [
        {"org_id": HOUSE, "store_code": "B-117", "store_address": "117 E Burnside Ave"},
        {"org_id": HOUSE, "store_code": "B-1800", "store_address": "1800 Great Neck Rd"},
    ]
    db.tables["store_aliases"] = [
        {"org_id": HOUSE, "alias": "1800 Great Neck rd", "store_code": "B-1800"},
    ]
    # The §CORE-72 gate's own two reads. `scope: self` is the CONFINED rep — so
    # `closer_pick.may_pick_any` is False and the caller must be the person named, which is the
    # question under test. A role with no scope recorded would read as company-wide and pass
    # everybody, hiding the gate.
    db.declared["roles"] = ["org_id", "name", "permissions"]
    db.declared["employees"] = ["org_id", "employee_id", "name"]
    db.tables["roles"] = [{"org_id": HOUSE, "name": "sales_rep",
                           "permissions": {"scope": "self"}}]
    db.tables["employees"] = [{"org_id": HOUSE, "employee_id": "E1", "name": "Rana"},
                              {"org_id": HOUSE, "employee_id": "E2", "name": "Abid"}]
    cr.sb = lambda: db
    cr.get_supabase = lambda: db
    return db


db_with([try_row(1, acc_sale=434.0, upgrade_count=3, remarks="4 trade ins"), try_row(2)])
_res = cr.closing_resume(authorization=RANA, store_code="B-117", employee_name="Rana", close_date="2026-10-01")
check("F1 the endpoint reports awaiting_correction for the reported store-day",
      _res["state"] == ud.AWAITING_CORRECTION)
check("F2 and hands back the money the rep entered", _res["resume"]["t_cash"] == 2826.0
      and _res["resume"]["t_zelle"] == 225.0)
check("F3 and how many tries they made", _res["tries"] == 2)
check("F4 THE REP IS NEVER SHOWN THE POS FIGURE OR THE VARIANCE",
      not any(k in str(_res) for k in ("b2b_cash", "b2b_credit", "2631.83", "146.59", "194.17", "123.41")))
check("F5 nor the gate's over/short direction",
      "cash_dir" not in str(_res) and "credit_dir" not in str(_res))

db_with([try_row(1)], closing={"id": "c1", "org_id": HOUSE, "close_date": "2026-10-01",
                               "store_code": "B-117", "employee_name": "Rana"})
_res2 = cr.closing_resume(authorization=RANA, store_code="B-117", employee_name="Rana", close_date="2026-10-01")
check("F6 a day already closed offers nothing to resume",
      _res2["state"] == ud.FINISHED and _res2["resume"] == {})

db_with([try_row(0, refused=True, blocked=False)])
_res3 = cr.closing_resume(authorization=RANA, store_code="B-117", employee_name="Rana", close_date="2026-10-01")
check("F7 a submit turned away before the gate has nothing of the rep's to hand back",
      _res3["state"] == ud.TURNED_AWAY and _res3["resume"] == {})

db_with([])
check("F8 no store or no name -> a clean not_started, never an exception",
      cr.closing_resume(authorization=RANA, store_code=None, employee_name=None)["state"] == ud.NOT_STARTED)
check("F9 a store-day nobody touched -> not_started",
      cr.closing_resume(authorization=RANA, store_code="B-117", employee_name="Rana",
                        close_date="2026-10-01")["state"] == ud.NOT_STARTED)

# ── THE GATE ITSELF (index §CORE-72, access probe run 342) ───────────────────────────────────────
# These are the reason §F needed a caller at all, and they are asserted here rather than left to the
# source-text lock in harness_closing_closer_pick: the name arrives in the QUERY STRING, so without
# the gate this endpoint answered "whoever you typed" — the probe read a colleague's state, and a
# colleague mid-correction would have handed back their typed accessory sale, counts, remarks and
# envelope photo. A harness that only proved the happy path would go green the day the gate is
# removed.
from fastapi import HTTPException as _HTTPException                              # noqa: E402

db_with([try_row(1, acc_sale=434.0, remarks="4 trade ins"), try_row(2)])
try:
    cr.closing_resume(authorization=OTHER, store_code="B-117", employee_name="Rana",
                      close_date="2026-10-01")
    check("F10 a COLLEAGUE cannot resume this rep's day", False, "no refusal")
except _HTTPException as e:
    check("F10 a COLLEAGUE cannot resume this rep's day", e.status_code == 403, e.status_code)
    check("F11 and the refusal never names the person asked about",
          "Rana" not in str(e.detail) and "rana" not in str(e.detail).lower())

try:
    cr.closing_resume(authorization="", store_code="B-117", employee_name="Rana",
                      close_date="2026-10-01")
    check("F12 a caller nobody can identify is refused, not defaulted to company-wide", False,
          "no refusal")
except _HTTPException as e:
    check("F12 a caller nobody can identify is refused, not defaulted to company-wide",
          e.status_code == 403, e.status_code)

# NO LOCKOUT, the other direction: a DM may still resume somebody else's day, so gating the read
# did not take the correction screen away from the person whose job it is.
_USERS["uid-dm"] = {"org_id": HOUSE, "role": "dm", "super_admin": False,
                    "full_name": "Ismail Khan", "employee_id": "E9"}
_UID["Bearer dm"] = "uid-dm"
_db = db_with([try_row(1, acc_sale=434.0, remarks="4 trade ins"), try_row(2)])
_db.tables["roles"].append({"org_id": HOUSE, "name": "dm", "permissions": {"scope": "market"}})
check("F13 ★ NO LOCKOUT ★ a district manager still resumes the rep's day",
      cr.closing_resume(authorization="Bearer dm", store_code="B-117", employee_name="Rana",
                        close_date="2026-10-01")["state"] == ud.AWAITING_CORRECTION)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== G. degrade — migration 1052 not run ==")
db = db_with([], resume_cols=False)
_tenders = {"cash": 2826.0, "credit": 0.0, "ext_cc": 270.0, "gift": 0.0, "store_acct": 0.0,
            "zelle": 225.0, "acima": 0.0}
_body = {"store_code": "B-117", "store_address": "117 E Burnside Ave", "sfid": "SF1",
         "employee_name": "Rana", "acc_sale": 434.0, "upgrade_count": 3, "remarks": "4 trade ins"}
cr._log_attempt(db, HOUSE, "2026-10-01", _body, _tenders, 2826.0, 270.0,
                {"cash": 2631.83, "card": 146.59}, {"cash": "over", "credit": "over"},
                attempt_no=1, blocked=True, accepted=False, auto_accepted=False)
_logged = db.tables["closing_attempt"]
check("G1 the try is STILL RECORDED when the resume columns do not exist — degrade, never drop",
      len(_logged) == 1, detail=str(len(_logged)))
check("G2 and it keeps the money and the variance the gate acted on",
      _logged[0]["t_cash"] == 2826.0 and _logged[0]["b2b_cash"] == 2631.83
      and _logged[0]["blocked"] is True)
check("G3 the non-money fields are simply absent, so the form falls back to empty",
      not any(k in _logged[0] for k in ud.ENTRY_COLUMNS))
_res4 = cr.closing_resume(authorization=RANA, store_code="B-117", employee_name="Rana", close_date="2026-10-01")
check("G4 and the state is still right pre-migration", _res4["state"] == ud.AWAITING_CORRECTION)

db = db_with([])
cr._log_attempt(db, HOUSE, "2026-10-01", _body, _tenders, 2826.0, 270.0,
                {"cash": 2631.83, "card": 146.59}, {"cash": "over", "credit": "over"},
                attempt_no=1, blocked=True, accepted=False, auto_accepted=False)
_logged = db.tables["closing_attempt"]
check("G5 WITH the migration the whole entry is kept (mig 1052)",
      _logged[0].get("acc_sale") == 434.0 and _logged[0].get("upgrade_count") == 3
      and _logged[0].get("remarks") == "4 trade ins")
check("G6 a blocked try writes NO closing row — the money point, through the real logger",
      db.tables["daily_closing"] == [])

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== H. the locks: the design cannot quietly un-wire ==")
_tree = ast.parse(ROUTER_SRC)
_lines = ROUTER_SRC.splitlines()


def fn_src(name):
    n = next((x for x in ast.walk(_tree)
              if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == name), None)
    if n is None:
        return ""
    return "\n".join(_lines[n.lineno - 1:(n.end_lineno or n.lineno)])


# H1 — no provisional closing row. `create_row` must still return before its write when the gate
#      blocks: a half-finished closing row would put known-wrong money in front of all 51 readers of
#      daily_closing, and the owner's answer on 2026-10-04 was "not until corrected".
_create = fn_src("create_row")
check("H1a create_row still returns on a blocked submit, before any closing is written",
      re.search(r"if not accept:\s*\n(?:\s*#.*\n)*\s*return \{\"accepted\": False", _create) is not None)
_after_gate = _create.split("if not accept:", 1)
check("H1b nothing writes to the closings table before that return",
      not re.search(r'table\("daily_closing"\)\s*\.\s*(insert|upsert)', _after_gate[0]))
check("H1c and the unfinished-state module is never asked to write one",
      "unfinished" not in _create.split("if not accept:")[0].replace("_unfinished.describe", ""))

# H2 — the rep-facing endpoint reveals nothing the gate withholds.
_resume_src = fn_src("closing_resume")
check("H2a the resume endpoint exists", bool(_resume_src))
check("H2b it never calls unfinished_day.variance",
      "_unfinished.variance" not in _resume_src and ".variance(" not in _resume_src)
check("H2c it returns no POS or direction column by name",
      not any(k in _resume_src.split('"""', 2)[-1] for k in ("b2b_cash", "b2b_credit", "cash_dir", "credit_dir")))

# H3 — the state has ONE home. No caller may re-derive "no closing row means nobody submitted".
_mod_fns = ("state_for", "describe", "resume_entry", "latest_try", "entered_money", "variance",
            "is_finished", "summarize")
check("H3a the router dereferences the registry rather than restating the rule",
      "_unfinished.describe(" in ROUTER_SRC and "_unfinished.state_for(" in ROUTER_SRC)
_spelled = [s for s in ud.STATES if f'"{s}"' in ROUTER_SRC or f"'{s}'" in ROUTER_SRC]
check("H3b the router spells no state string of its own — it uses the module's constants",
      not _spelled, detail=str(_spelled))
for _f in ("_closing_summary_for_date", "closing_rollup", "_run_closing_missing_alerts"):
    _s = fn_src(_f)
    check(f"H3c {_f} asks unfinished_day for the state", "_unfinished." in _s)

# H4 — every reader that words the state has words for all four and invents no fifth.
_verify = open(VERIFY_PATH).read() if os.path.exists(VERIFY_PATH) else ""
check("H4a the DM-verify screen reads the state the server sends", "unfinished?.state" in _verify)
_worded = {s for s in ud.STATES if f"'{s}'" in _verify}
check("H4b it words every state a store-day with no closing can be in",
      {ud.AWAITING_CORRECTION, ud.TURNED_AWAY, ud.NOT_STARTED} <= _worded,
      detail=str(sorted(_worded)))
_invented = set(re.findall(r"unfinished\?\.state === '([a-z_]+)'", _verify)) - set(ud.STATES)
check("H4c and words no state the server cannot send", not _invented, detail=str(_invented))
check("H4d the screen shows the rep's entered cash on an awaiting-correction day",
      "unfinished.entered?.declared_cash" in _verify)

# H5 — the migration matches what the code writes, and moves no money.
_mig = open(MIG_PATH).read() if os.path.exists(MIG_PATH) else ""
check("H5a migration 1052 exists", bool(_mig))
for _c in ud.ENTRY_COLUMNS:
    check(f"H5b migration 1052 adds the column the logger writes: {_c}",
          re.search(rf"add column if not exists\s+{_c}\b", _mig) is not None)
check("H5c every statement is additive and idempotent — no drop, no destructive rewrite",
      not re.search(r"^\s*(drop|truncate|delete)\s", _mig, re.M | re.I))
check("H5d it writes no row and updates no money column",
      not re.search(r"^\s*(update|insert)\s+", _mig, re.M | re.I))
check("H5e it carries REVERT notes", _mig.count("-- REVERT") >= 2)
check("H5f it never touches the closings table",
      "alter table commcalc.daily_closing" not in _mig.lower())

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== I. one store-day, one key — the submit trail and the closing row spell stores "
      "differently ==")
# MEASURED LIVE 2026-10-04, after mig 1052 was applied. Seven house store-days had an ACCEPTED
# closing under `B-1800` and the attempt rows for the same submit, to the second, under
# `1800GreatNeckRd`: the owner-run store_identity_merge runbook re-keyed the closings onto the
# canonical code and left the audit trail on the spelling the picker sent. Joining the two tables on
# the raw string therefore called seven FINISHED days AWAITING_CORRECTION — money already accepted
# and banked, shown to a manager as a correction to chase. That is this section.

check("I1 the module declares the key", callable(getattr(ud, "store_key", None)))
check("I1b and it is pure — the resolver is handed in, never fetched",
      "def store_key(resolve, store_code)" in MOD_SRC)

_r8 = store_resolver_for_test = None
from app.modules.account.coa import store_resolver as _real_resolver          # noqa: E402
_idb = db_with([])
_rs = _real_resolver(_idb, HOUSE)
check("I2 the two live spellings of one store collapse to ONE key",
      ud.store_key(_rs, "1800GreatNeckRd") == ud.store_key(_rs, "B-1800") != "")
check("I2b and two DIFFERENT stores never collapse",
      ud.store_key(_rs, "B-117") != ud.store_key(_rs, "B-1800"))
check("I2c case alone is not a second store (the b-1115 phantom, index §13)",
      ud.store_key(_rs, "b-117") == ud.store_key(_rs, "B-117"))
check("I2d a store the resolver cannot place keeps its own raw code, never someone else's",
      ud.store_key(_rs, "B-NOPE") == "B-NOPE")
check("I3 no resolver at all degrades to the raw code rather than raising",
      ud.store_key(None, " B-117 ") == "B-117")
check("I3b a resolver that RAISES degrades the same way",
      ud.store_key(lambda _: (_ for _ in ()).throw(RuntimeError("boom")), "B-117") == "B-117")
check("I3c a blank store code keys to blank, never to a real store",
      ud.store_key(_rs, None) == "" and ud.store_key(_rs, "  ") == "")

# THE REGRESSION. The closing is filed under the canonical code, the tries under the twin spelling.
# Before this key, /closing/resume saw no closing and offered the rep a finished day to redo.
#
# The caller here is the DM, not Rana: this section asks about LESLIE MARTINEZ's day, and §CORE-72
# means Rana may not read it — correctly. A DM covering the floor is exactly who meets a
# store-spelling mismatch (the defect was reported off the DM-verify screen), so DM is the faithful
# caller rather than a convenience.
DM = "Bearer dm"
_db = db_with([try_row(1, store_code="1800GreatNeckRd", employee_name="Leslie Martinez",
                       blocked=False, accepted=True)],
              closing={"id": "c1", "org_id": HOUSE, "close_date": "2026-10-01",
                       "store_code": "B-1800", "employee_name": "Leslie Martinez",
                       "t_cash": 418.0})
_db.tables["roles"].append({"org_id": HOUSE, "name": "dm", "permissions": {"scope": "market"}})
_res = cr.closing_resume(authorization=DM, store_code="1800GreatNeckRd", employee_name="Leslie Martinez",
                         close_date="2026-10-01", org_id=HOUSE)
check("I4 a day CLOSED under the canonical code reads as finished from the twin spelling",
      _res.get("state") == ud.FINISHED, detail=str(_res))
check("I4b and nothing of the rep's is offered back for a day that is already closed",
      not _res.get("resume"))
# ...and the converse still works: a genuinely unfinished day is still offered back.
_db = db_with([try_row(1, store_code="1800GreatNeckRd", employee_name="Leslie Martinez",
                       acc_sale=120.0)])
_db.tables["roles"].append({"org_id": HOUSE, "name": "dm", "permissions": {"scope": "market"}})
_res2 = cr.closing_resume(authorization=DM, store_code="B-1800", employee_name="Leslie Martinez",
                          close_date="2026-10-01", org_id=HOUSE)
check("I4c while a day with tries and no closing is still resumable from EITHER spelling",
      _res2.get("state") == ud.AWAITING_CORRECTION and _res2["resume"].get("acc_sale") == 120.0,
      detail=str(_res2))

# THE LOCK. Every reader that joins the two tables must go through the key. A raw-string compare
# is how this defect got in, so it fails the build rather than being left to review.
for _f in ("_closing_summary_for_date", "closing_rollup", "_run_closing_missing_alerts",
           "closing_resume"):
    _s = fn_src(_f)
    check(f"I5 {_f} keys the store-day through unfinished_day.store_key",
          "_unfinished.store_key(" in _s or "_sd_key(" in _s, detail=_f)
check("I5b every reader asks unfinished_day for the state through the key",
      all("_unfinished.store_key(" in fn_src(f) or "_sd_key(" in fn_src(f)
          for f in ("_closing_summary_for_date", "closing_rollup", "_run_closing_missing_alerts",
                    "closing_resume")))

# THE NARROW LOCK, on exactly what can un-wire: the maps that GROUP attempt rows by store-day, and
# the sets of closed store-days they are matched against, are BUILT from the key and nothing else.
# If a later change groups them on a raw `store_code` again — which is how this defect got in — the
# build fails here rather than the screen quietly calling a finished day unfinished. Names are
# matched on word boundaries and are deliberately unique in this file (`_by_sd` was not: a dozen
# unrelated envelope and deposit maps share that suffix).
_KEYED_MAPS = ("_att_by_store", "_att_by_sd", "_att_by_sc", "_closed_att_sd", "_closed_keys")
_bad_keyed = []
for _ln in ROUTER_SRC.splitlines():
    _l = _ln.strip()
    if _l.startswith("#"):
        continue
    if not any(re.search(rf"\b{m}\b", _l) for m in _KEYED_MAPS):
        continue
    # Only lines that WRITE a key into one of them: a declaration, an iteration or a membership
    # test keys nothing, and a lookup is covered by I4/I4c driving the real endpoint.
    if ".setdefault(" not in _l and not re.search(r"\b(?:" + "|".join(_KEYED_MAPS) + r")\s*=", _l):
        continue
    if re.search(r"=\s*\{\s*\}\s*$", _l) or re.search(r"=\s*\{\},\s*\{\}\s*$", _l):
        continue
    if not ("store_key(" in _l or "_sd_key(" in _l or "_k," in _l or "(_k)" in _l):
        _bad_keyed.append(_l)
check("I5b-lock the attempt-by-store-day maps are BUILT from the key and nothing else",
      not _bad_keyed, detail=" | ".join(_bad_keyed))
check("I5b-lock2 and those map names are unique to this path, so the lock cannot miss one",
      all(ROUTER_SRC.count(m) >= 2 for m in _KEYED_MAPS))
check("I5c closing_resume no longer filters the two tables on the SENT spelling",
      fn_src("closing_resume").count('.eq("store_code"') == 0)
check("I5d the resolver is built by ONE helper, not inline per reader",
      ROUTER_SRC.count("def _store_key_resolver") == 1
      and ROUTER_SRC.count("from app.modules.account.coa import store_resolver") == 1)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    print("FAILED:", FAIL)
    sys.exit(1)
