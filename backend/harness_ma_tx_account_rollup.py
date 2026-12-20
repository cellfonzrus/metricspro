"""PROOF + LOCK — migration 1177's per-account roll-up is the SAME money as the read it replaces,
and the paged read stays the answer until it is applied (index §COMMCALC-138c).

OWNER DIRECTIVE 2026-12-20: *"Prepare the new migration"* — the cost §COMMCALC-138 stated and did
not pay: "the daily-tx feed is the one feed with no account-grained aggregate in the database (mig
278 groups by period), so the grain pages its rows — measured 2.3s -> 23.7s on a 12-month window for
the largest tenant … A per-account roll-up would remove the cost and is NOT applied: it is a
migration."

MEASURED AGAINST THE LIVE DATABASE BEFORE THIS WAS WRITTEN (12 months to November 2026):
  • largest tenant on this feed — 118,580 raw rows, 24 accounts, 11 periods; `read_tx` pages them in
    20.3 s and folds them to 118 account-months. Migration 1177's body over the SAME rows returns
    the SAME 118 cells with the SAME digest, 3d425198047b44fc423709f740c923cd, server-side execution
    304 ms (EXPLAIN ANALYZE). Identical to the cent.
  • house org — no rows on this feed in that window; its master-agent money is on
    `raw_ma_commission`, so the grain costs it nothing either way.
  The live run is `scratchpad/ma_tx_account_rollup_proof.py`; THIS program is the DB-free half CI
  runs, and it proves the identity on literal rows rather than trusting the measurement.

WHAT THIS PROVES (A–D) AND LOCKS (S):
  A. The AGGREGATED fold and the PAGED fold return the same per-(period, store) money, cell for
     cell — including an account the org's index cannot place, which keeps its own row either way.
  B. The tenant's SIGN and its residual ORDER TYPE are applied identically on both paths, and
     neither is spelled in the SQL as a tenant's own vocabulary (RULE TWO).
  C. `read_tx` asks the RPC FIRST and falls back to paging the rows when it is not there, so an
     un-applied 1177 breaks nothing — and a fallback nobody exercises is not a fallback.
  D. Two accounts that map to ONE store land in ONE cell: the RPC has already folded by account, so
     the second account must be SUMMED into the store's cell and not overwrite it.
  S. THE LOCK: the migration exists under its own number, is idempotent, carries a REVERT note and a
     grant, matches `p_periods` rather than `= period`, spells the account column the data-lineage
     registry names, and returns it under the NEUTRAL name the backend reads. Each with a negative
     control.

PURE / DB-FREE: the folds run over literal rows; the migration and the module are read as text.
Run: python3.11 harness_ma_tx_account_rollup.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.commcalc import data_lineage_registry as LIN      # noqa: E402
from app.modules.commcalc import ma_store_money as M               # noqa: E402

FAILS = []
MIG = os.path.join(HERE, "..", "database", "migrations",
                   "1177_commission_received_tx_account_rollup.sql")


def eq(name, got, want):
    if got == want:
        print(f"  ok   {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name}: got {got!r}, want {want!r}")


def check(name, cond, why=""):
    if cond:
        print(f"  ok   {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name}{(' — ' + why) if why else ''}")


SQL = open(MIG).read() if os.path.exists(MIG) else ""
#: The EXECUTABLE half, with the header prose and the COMMENT removed. RULE TWO is about what the
#: code BRANCHES on, and a lock that cannot tell a description of a feed from a branch on it is a
#: lock on documentation — the same lesson `harness_commission_received_store_axis.py` §M10 learned
#: when it fired on a comment recording the defect it had just deleted.
BODY_SQL = SQL.split("LANGUAGE sql STABLE AS $$")[-1].split("$$;")[0] if SQL else ""
MASM_SRC = open(os.path.join(HERE, "app/modules/commcalc/ma_store_money.py")).read()

#: The org's OWN account -> store map (mig 314's shape). REQUIRED, never a default: a tenant's
#: declared vocabulary is not something a caller may assume (directive 2026-10-30).
INDEX = {"170075": "2414 W Cermak Rd", "170082": "218-80 Hempstead Avenue",
         "170099": "2414 W Cermak Rd"}
STORE_OF = M.store_of_index(INDEX)
PERIOD_KEY = {"November 2026": "2026-11", "2026-11": "2026-11",
              "October 2026": "2026-10", "2026-10": "2026-10"}
PATTERN = "Postpaid Residual Order"
ACCOUNT_COL = LIN.store_account_column(LIN.MA_DAILY_TX)

#: One tenant's month of raw rows, covering every shape that matters: a residual-order row and a
#: plain one, two periods, two accounts that share a store, and an account NOBODY declared.
RAW = [
    {"period": "November 2026", ACCOUNT_COL: "170075", "order_type": "Postpaid Residual Order",
     "merchant_discount": 12.34, "retail_cost": -100.0},
    {"period": "November 2026", ACCOUNT_COL: "170075", "order_type": "Postpaid Branded MarketPlace",
     "merchant_discount": 1.66, "retail_cost": -5.0},
    {"period": "2026-11", ACCOUNT_COL: "170099", "order_type": "postpaid residual order (bulk)",
     "merchant_discount": 0.5, "retail_cost": -20.0},
    {"period": "November 2026", ACCOUNT_COL: "170082", "order_type": "Prepaid Top Up",
     "merchant_discount": 3.0, "retail_cost": 0.0},
    {"period": "October 2026", ACCOUNT_COL: "170082", "order_type": "Postpaid Residual Order",
     "merchant_discount": 7.0, "retail_cost": -70.0},
    {"period": "November 2026", ACCOUNT_COL: "999999", "order_type": "Prepaid Top Up",
     "merchant_discount": 9.0, "retail_cost": 0.0},
]


def aggregate(rows, pattern):
    """What migration 1177 RETURNS for `rows` — the per-(period, account) fold, spelled here the way
    SQL spells it (neutral output column `account`, RAW sums, no sign). This is the only place the
    SQL's behaviour is restated, and §S checks the restatement against the file itself."""
    pat = str(pattern or "").strip().lower()
    grp = {}
    for r in rows:
        key = (r["period"], str(r[ACCOUNT_COL]))
        g = grp.setdefault(key, {"airtime_all": 0.0, "airtime_residual_orders": 0.0,
                                 "residual_orders": 0.0, "n": 0, "n_residual": 0})
        d = float(r.get("merchant_discount") or 0)
        g["airtime_all"] += d
        g["n"] += 1
        if pat and pat in str(r.get("order_type") or "").lower():
            g["airtime_residual_orders"] += d
            g["residual_orders"] += float(r.get("retail_cost") or 0)
            g["n_residual"] += 1
    return [{"period": p, "account": a, **g} for (p, a), g in grp.items()]


def cells(rows):
    return {(r["period"], r["store"]): (round(r["airtime_all"], 2),
                                        round(r["airtime_residual_orders"], 2),
                                        round(r["residual_orders"], 2),
                                        r["n"], r["n_residual"]) for r in rows}


# ── A. THE SAME MONEY, CELL FOR CELL ─────────────────────────────────────────────────────────────
print("A. the aggregate and the paged read are the same money")
paged = M.group_tx(RAW, PERIOD_KEY, ACCOUNT_COL, STORE_OF, PATTERN, 1.0)
rolled = M.group_tx_rollup(aggregate(RAW, PATTERN), PERIOD_KEY, STORE_OF, 1.0)
eq("A1 every per-(month, store) cell is identical", cells(rolled), cells(paged))
eq("A2 ... and there are no extra or missing cells", len(rolled), len(paged))
check("A3 the account nobody declared keeps its own row on both paths",
      ("2026-11", M.MISS_KEY) in cells(paged) and ("2026-11", M.MISS_KEY) in cells(rolled),
      "it is never spread over the stores and never dropped")
eq("A4 ... carrying its own money, not somebody else's",
   cells(rolled)[("2026-11", M.MISS_KEY)], (9.0, 0.0, 0.0, 1, 0))
eq("A5 Sum(airtime over every cell) is the feed's own sum",
   round(sum(v[0] for v in cells(rolled).values()), 2),
   round(sum(float(r["merchant_discount"]) for r in RAW), 2))

# ── B. CONFIG, NEVER CODE ────────────────────────────────────────────────────────────────────────
print("\nB. the sign and the order type are the ORG's, on both paths")
for sign in (1.0, -1.0, 0.5):
    a = cells(M.group_tx(RAW, PERIOD_KEY, ACCOUNT_COL, STORE_OF, PATTERN, sign))
    b = cells(M.group_tx_rollup(aggregate(RAW, PATTERN), PERIOD_KEY, STORE_OF, sign))
    eq(f"B1 sign {sign} is applied identically", b, a)
check("B2 the sign is applied in PYTHON, not in the SQL",
      "sign" not in BODY_SQL.lower(),
      "RAW sums only — the posture of mig 278 and mig 274")
_other = "Monthly Residual Settlement"
_alt_raw = [{**r, "order_type": _other if "Residual" in str(r["order_type"]) else r["order_type"]}
            for r in RAW]
eq("B3 another tenant's residual order type works the same way",
   cells(M.group_tx_rollup(aggregate(_alt_raw, _other), PERIOD_KEY, STORE_OF, 1.0)),
   cells(M.group_tx(_alt_raw, PERIOD_KEY, ACCOUNT_COL, STORE_OF, _other, 1.0)))
check("B4 the pattern is a PARAMETER of the function, with the house default",
      "p_residual_pattern text DEFAULT 'Postpaid Residual Order'" in SQL,
      "the same default migration 278 carries, and a tenant's own word overrides it")
check("B5 an org that declares no account index identifies NOTHING",
      all(r["store"] == M.MISS_KEY
          for r in M.group_tx_rollup(aggregate(RAW, PATTERN), PERIOD_KEY,
                                     M.store_of_index(None), 1.0)),
      "never another tenant's answer (directive 2026-10-30)")

# ── C. THE FALLBACK IS THE ANSWER UNTIL 1177 IS APPLIED ──────────────────────────────────────────
print("\nC. an un-applied 1177 breaks nothing")
_body = re.search(r"\ndef read_tx\(.*?\n(?=\n\n|\Z)", MASM_SRC, re.S).group(0)
check("C1 the RPC is asked FIRST", _body.index("TX_ACCOUNT_ROLLUP_RPC") < _body.index("read_all"),
      "exactly as `router._breakout_tx_rows` asks migration 278's")
check("C2 ... and a failure falls through to the paged read rather than raising",
      "except Exception as e:" in _body and "group_tx(raw," in _body)
check("C3 the paged read is still there, with the feed's column dereferenced",
      "account_column(_lineage.MA_DAILY_TX)" in _body and f'"{ACCOUNT_COL}"' not in _body,
      "the column name has already changed once; this module must not spell it")
check("C4 the warning names the migration that removes the cost",
      "migration 1177" in _body)
check("C5 an RPC that answers NOTHING is not read as an empty month",
      "if agg is not None:" in _body,
      "None is 'no answer'; [] is 'no rows', and the two are different facts")

# ── D. TWO ACCOUNTS, ONE STORE ───────────────────────────────────────────────────────────────────
print("\nD. two accounts of one store land in one cell")
_two = [{"period": "2026-11", "account": "170075", "airtime_all": 10.0,
         "airtime_residual_orders": 0.0, "residual_orders": 0.0, "n": 2, "n_residual": 0},
        {"period": "2026-11", "account": "170099", "airtime_all": 5.0,
         "airtime_residual_orders": 1.0, "residual_orders": -20.0, "n": 1, "n_residual": 1}]
_out = M.group_tx_rollup(_two, PERIOD_KEY, STORE_OF, 1.0)
eq("D1 one cell, not two", len(_out), 1)
eq("D2 the money is SUMMED, not overwritten", round(_out[0]["airtime_all"], 2), 15.0)
eq("D3 ... and so are the row counts", _out[0]["n"], 3)

# ── S. THE LOCK ──────────────────────────────────────────────────────────────────────────────────
print("\nS. the lock (each with its negative control)")
check("S1 the migration exists under its own number", bool(SQL), MIG)
check("S2 it is idempotent", "CREATE OR REPLACE FUNCTION" in SQL)
check("S3 it changes no schema and no data",
      not re.search(r"\b(ALTER TABLE|CREATE TABLE|DROP TABLE|INSERT INTO|UPDATE |DELETE FROM|"
                    r"CREATE POLICY|CREATE INDEX)\b", SQL, re.I),
      "numbered, idempotent, additive — reporting only")
check("S4 it carries a REVERT note", "-- REVERT:" in SQL)
check("S5 it states what it needs instead of inheriting it",
      re.search(r"GRANT EXECUTE ON FUNCTION\s+commcalc\.commission_received_tx_account_rollup"
                r"\([^)]*\)\s*\n?\s*TO service_role;", SQL) is not None,
      "service_role only — the browser never calls this")
check("S6 it matches the period VARIANTS, never `= period`",
      "t.period = ANY (p_periods)" in SQL and not re.search(r"t\.period\s*=\s*p_period\b", SQL),
      "a `= period` silently returns zero rows — the recurring bug class in this module")
check("S7 the account column is the one the data-lineage registry names",
      ACCOUNT_COL and f"t.{ACCOUNT_COL}::text" in SQL,
      f"registry says {ACCOUNT_COL!r}; the file and the registry must not drift apart")
check("S8 ... and it is returned under the NEUTRAL name the backend reads",
      re.search(r"RETURNS TABLE \(period text,\s*\n\s*account text,", SQL) is not None
      and '"account"' in MASM_SRC.split("def group_tx_rollup")[1].split("def read_tx")[0],
      "so a rename of the feed column touches the migration and not the consumer")
check("S9 the aggregate expressions are migration 278's, unchanged",
      SQL.count("coalesce(p_residual_pattern, 'Postpaid Residual Order')") == 3
      and "sum(coalesce(t.merchant_discount, 0))" in SQL,
      "Sum(per-account) == 278's per-period row BY CONSTRUCTION, not by a second derivation")
check("S10 it groups by BOTH the period and the account", "GROUP BY 1, 2;" in SQL)
check("S11 no tenant, carrier or market NAME is BRANCHED ON",
      not re.search(r"\b(boost|vidapay|total wireless|cellfonz|luxelink|metro)\b",
                    BODY_SQL, re.I),
      "RULE TWO — the residual order type is a parameter, not a branch")
check("S11b NEGATIVE CONTROL — S11's detector fires on a carrier name in the body",
      re.search(r"\b(boost|vidapay|total wireless|cellfonz|luxelink|metro)\b",
                "WHERE t.order_type ILIKE '%VidaPay%'", re.I) is not None)
check("S11c ... and the executable half was really found, not an empty string",
      "FROM commcalc.raw_ma_daily_tx t" in BODY_SQL and "REVERT" not in BODY_SQL)
# Negative controls: every sweep above must be able to go red.
check("S12 NEGATIVE CONTROL — S6's detector fires on a `= period`",
      "t.period = ANY (p_periods)" not in "WHERE t.org_id = p_org_id AND t.period = p_periods[1]")
check("S13 NEGATIVE CONTROL — S7's detector fires when the file and the registry disagree",
      f"t.{ACCOUNT_COL}::text" not in "SELECT t.period, t.merchant_account_id::text")
check("S14 NEGATIVE CONTROL — S5's detector fires on a missing grant",
      re.search(r"GRANT EXECUTE ON FUNCTION", "CREATE OR REPLACE FUNCTION x() ...") is None)
check("S15 NEGATIVE CONTROL — A1's comparison can fail",
      cells(M.group_tx_rollup(aggregate(RAW, PATTERN), PERIOD_KEY, STORE_OF, 1.0))
      != cells(M.group_tx(RAW, PERIOD_KEY, ACCOUNT_COL, STORE_OF, "A Different Order Type", 1.0)),
      "if the folds agreed whatever they were handed, A1 would be vacuous")

print()
if FAILS:
    print("FAILED (%d): %s" % (len(FAILS), "; ".join(FAILS)))
    sys.exit(1)
print("OK — migration 1177 returns the money the paged read returns, to the cent, and the paged "
      "read remains the answer on every project where 1177 has not been applied.")
