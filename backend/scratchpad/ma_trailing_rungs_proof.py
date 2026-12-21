"""PROOF, AGAINST THE LIVE DATABASE — the trailing rungs the carrier actually pays, measured before
and after, on every tenant and every affected surface (index §COMMCALC-139).

OWNER, 2026-12-20, reading the Commission Received report: *"as per teh report are we saying that we
are not receiving the m2-m6 for any of the stores and the rest of the commssioin we are receiving is
for only m1"*.

WHAT THIS RUNS. The REAL handlers — `router.commission_received_breakout` and
`router._commission_leg_trend_compute` — plus `ma_store_pnl.gp_carrier_income`, which is what the
P&L and the Gross Profit report book from. Read-only: nothing here writes, and nothing applies a
migration.

NOT A UNIT TEST. It talks to production, so it lives in scratchpad and is run by hand. The DB-free
proof is `harness_ma_trailing_rungs_from_tx.py`, which is what CI runs.

MEASURED 2026-12-20, the three months September–November 2026 (the VERDICT, so nobody re-derives it)
------------------------------------------------------------------------------------------------
Commission Received breakout, commission group, M2-M12:
    MA-fed tenant        $6,486.26  ->  $260,131.61        (+$253,645.35 = +$84,548/month)
    house org          $231,305.35  ->  $231,305.35        (byte-identical — ePay feed, not this one)
    two smaller orgs      no rows in the window, before or after
Commission leg trend (the sibling), M2-M12:
    MA-fed tenant        $6,486.26  ->  $260,131.61        house org: byte-identical

THE FIGURE WAS ALREADY RIGHT IN THE BOOKS, WHICH IS THE WHOLE POINT. `gp_carrier_income` over the
same rows and the same org config reports the trailing rungs as $94,604.01 / $83,046.87 / $82,480.73
for the three months — $260,131.61 — and has done since mig 1087. The P&L's trailing line and the
Gross Profit month-of-life card therefore DO NOT MOVE by one cent; only the two reports that never
asked do. After the fix the breakout's commission group totals $334,206.93, which is exactly the
Commission figure the books carry ($119,540.41 + $106,064.60 + $108,601.92).

WHY THE FIRST MONTH DOES NOT MOVE. That tenant declares `{"m1": "commission_sheet"}` — the first
month is reported as EARNED on the commission sheet and the trailing months as RECEIVED on the cash
feed (mig 1087). So M1 stays $69,025.32 from the sheet, the sheet's own (near-empty) `spiff_m2..m6`
is suppressed, and no rung is reported out of both feeds.

COST. The spiff read is narrowed to the org's declared order-type families: 13,343 of 134,173 rows,
2.2 s for a three-month window, and the unfiltered breakout went 1.8 s -> 7.0 s. Migration 1178
(PREPARED, NOT APPLIED) pre-folds those rows to 805 cells for the same window.

Run: PYTHONPATH=backend python3 backend/scratchpad/ma_trailing_rungs_proof.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from app.modules.account import ma_store_pnl as MSP                       # noqa: E402
from app.modules.account import residual_subs as RS                       # noqa: E402
from app.modules.commcalc import router as R                              # noqa: E402
from app.modules.core import feed_read as FR                                      # noqa: E402

TENANTS = [("house org", "00000000-0000-0000-0000-000000000001"),
           ("the MA-fed tenant", "854f6d7b-6590-4e4d-88ab-646f560d4f4c"),
           ("smaller org A", "ba084e25-adcf-4d4d-9cc5-d3728775513f"),
           ("smaller org B", "f4f1c16e-2acf-4221-854a-c29a605754a7")]
END, MONTHS = "November 2026", 3
PERIODS = ["September 2026", "October 2026", "November 2026"]


def _group(payload, key, group="commission"):
    return next((g[key] for g in payload["groups"] if g["group"] == group), 0.0)


def main():
    for name, org in TENANTS:
        print("\n=== %s ===" % name)
        t0 = time.time()
        out = R.commission_received_breakout(period=END, months=MONTHS, by_store=0, org_id=org)
        print("  breakout %.1fs  M1 %12.2f  M2-M12 %12.2f  unsplit %10.2f  total %12.2f"
              % (time.time() - t0, _group(out, "m1"), _group(out, "m2_12"),
                 _group(out, "unsplit"), _group(out, "total")))
        for s in out["streams"]:
            if s["group"] == "commission":
                print("    %-12s m1 %11.2f  m2_12 %11.2f  unsplit %9.2f"
                      % (s["key"], s["m1"], s["m2_12"], s["unsplit"]))
        for n in out["notes"]:
            print("    NOTE:", n)

        trend = R._commission_leg_trend_compute(R.sb(), org, period=END, months=MONTHS)
        print("  leg trend        M1 %12.2f  M2-M12 %12.2f  rungs %s"
              % (sum(d["m1"] for d in trend["company"]),
                 sum(d["m2_12"] for d in trend["company"]), trend["ladder_months"]))

        # WHAT THE BOOKS ALREADY CARRY — the figure neither report could see.
        try:
            client = R.sb()
            cfg = MSP.load_config(client, org)
            pnl_cfg = RS.load_ma_pnl_config(client, org)
            idx = MSP.canonical_store_index(client, org)
            booked_m1 = booked_trail = 0.0
            for per in PERIODS:
                comm = FR.read_all(lambda: client.schema("commcalc").table("raw_ma_commission")
                                   .select("*").eq("org_id", org).eq("period", per))
                tx = FR.read_all(lambda: client.schema("commcalc").table("raw_ma_daily_tx")
                                 .select("*").eq("org_id", org).eq("period", per))
                if not comm and not tx:
                    continue
                gi = MSP.gp_carrier_income(comm, tx, pnl_cfg, cfg, idx)
                months = gi["months"]
                booked_m1 += months.get("1", 0.0)
                booked_trail += sum(v for k, v in months.items() if k not in ("1", "unknown"))
            print("  the BOOKS        M1 %12.2f  M2-M12 %12.2f  basis %s"
                  % (booked_m1, round(booked_trail, 2), MSP.booked_basis(cfg)[0]))
        except Exception as e:
            print("  the BOOKS        could not be read: %s: %s" % (type(e).__name__, e))


if __name__ == "__main__":
    main()
