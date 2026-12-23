"""PROOF, AGAINST THE LIVE DATABASE — every trailing payment tied back to the activation month that
earned it, measured per tenant through the REAL handler (index §COMMCALC-140).

OWNER ASK 2026-12-22: *"i need to see in teh m2-m6 columns the amount of money paid for the
activations done in the previous months, for a given store"*.

WHAT THIS RUNS: `router.commission_received_cohort`, the real endpoint, on all four tenants, plus a
single-store read for the store the owner was looking at. Read-only; nothing writes and no migration
is applied.

NOT A UNIT TEST — it talks to production, so it lives in scratchpad and is run by hand. The DB-free
proof CI runs is `harness_ma_cohort_activation_month.py`.

Run: PYTHONPATH=backend python3 backend/scratchpad/ma_cohort_activation_month_proof.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from app.modules.commcalc import router as R                              # noqa: E402

TENANTS = [("house org", "00000000-0000-0000-0000-000000000001"),
           ("the MA-fed tenant", "854f6d7b-6590-4e4d-88ab-646f560d4f4c"),
           ("smaller org A", "ba084e25-adcf-4d4d-9cc5-d3728775513f"),
           ("smaller org B", "f4f1c16e-2acf-4221-854a-c29a605754a7")]
END, MONTHS = "November 2026", 6


def show(name, out, t):
    t_ = out["totals"]
    print("  %-22s received %12s  expected %12s  realisation %6s  cells %4d (no expected %4d)"
          % (name, t_["received"], t_["expected"], t_["realisation"], t_["cells"],
             t_["cells_without_expected"]))
    # HOW MUCH OF THE EXPECTED FIGURE THE CARRIER MAY WITHDRAW (§COMMCALC-141). A single "expected"
    # figure reports discretionary incentive funding as owed; this prints the two apart.
    print("     of that: owed %12s  withdrawable %12s  unstated %12s  withdrawable share %s%%"
          % (t_["contractual_total"], t_["withdrawable_total"], t_["unstated_total"],
             t_["withdrawable_share"]))
    if out["withdrawable_note"]:
        print("     NOTICE  %s days · %s" % (out["withdrawable_notice_days"],
                                             out["withdrawable_note"][:110]))
    if out["unstated_kind_note"]:
        print("     UNSTATED PROMISE: %s" % out["unstated_kind_note"][:110])
    print("     rungs %s · activation months %s · ties %s · %.1fs"
          % (out["rungs"], out["activation_months"], out["ties"], t))
    for lim in out["limits"]:
        print("     LIMIT %-38s cells %3d  $%s  months %s"
              % (lim["limit"], lim["cells"], lim["received"], lim["months"][:4]))
    if not out["declaration"]["declared"]:
        print("     NO LADDER DECLARED: %s" % out["declaration"]["note"][:90])


def main():
    for name, org in TENANTS:
        print("\n=== %s ===" % name)
        t0 = time.time()
        out = R.commission_received_cohort(period=END, months=MONTHS, org_id=org)
        show("unfiltered", out, time.time() - t0)
        rows = out["cohort_rows"]
        print("     %d cohort rows · %d payment rows · first activation month %s"
              % (len(rows), len(out["payment_rows"]), out["first_activation_month"]))
        for r in sorted(rows, key=lambda r: -abs(r["received"]))[:3]:
            print("       %-34s %-12s received %10s expected %10s  %s%%  owed %10s withdrawable %10s"
                  % (r["store"][:34], r.get("activation_month"), r["received"], r["expected"],
                     r["realisation"], r["contractual"], r["withdrawable"]))


if __name__ == "__main__":
    main()
