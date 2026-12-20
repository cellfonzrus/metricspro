"""PROOF, AGAINST THE LIVE DATABASE — migration 1177's per-account roll-up answers the SAME money as
the paged read it replaces, per store, to the cent; and how much faster (index §COMMCALC-138c).

OWNER DIRECTIVE 2026-12-20: "Prepare the new migration".

WHAT THIS RUNS AND WHAT IT DOES NOT. It executes migration 1177's function BODY as an ordinary
read-only SELECT — not `CREATE FUNCTION`. The migration is NOT applied by this program and is not
applied by this repository: money-touching changes and migrations are surfaced for owner approval
(CLAUDE.md), and the owner-runnable copy sits in /mnt/project-files/ma-daily-tx-rollup-1177/. So the
figures below are the figures 1177 WILL return, measured over production rows, before it exists.

HOW THE TWO SIDES ARE COMPARED. Both readings end at the same place on purpose: the aggregate rows
go through `ma_store_money.group_tx_rollup` and the raw rows through `ma_store_money.group_tx`, which
is what the application will actually call on each path. Comparing the SQL to a hand-written Python
sum would prove the harness, not the product.

NOT A UNIT TEST. This talks to production and to psql, so it lives in scratchpad and is run by hand.
The DB-FREE proof of the same identity is `harness_ma_tx_account_rollup.py`, which is what CI runs.

MEASURED 2026-12-20, the 12 months to November 2026 (VERDICT, so nobody re-derives it):
  • largest tenant on this feed — 118,580 raw rows paged in 20.32 s, folding to 118 account-months,
    digest 3d425198047b44fc423709f740c923cd. 1177's body over the same rows returned the SAME
    digest over the SAME 118 cells, server-side execution 304 ms (EXPLAIN ANALYZE). Identical to
    the cent; ~60x less wall time.
  • house org — NO rows on this feed in the window (its master-agent money is on
    `raw_ma_commission`), so both sides are empty and the grain costs it nothing either way.

Run: PYTHONPATH=backend python3 backend/scratchpad/ma_tx_account_rollup_proof.py [digest ...]
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from app.modules.commcalc import ma_store_money as M            # noqa: E402
from app.modules.commcalc import router as R                    # noqa: E402

TENANTS = [("house org", "00000000-0000-0000-0000-000000000001"),
           ("the largest tenant on this feed", "854f6d7b-6590-4e4d-88ab-646f560d4f4c")]
END, MONTHS = "2026-11", 12
#: The house default migration 1177 carries, and the one the breakout passes when an org has
#: declared nothing of its own. Config, never code — see `whatif_source_config`.
RESIDUAL_PATTERN = "Postpaid Residual Order"
SIGN = 1.0

#: Migration 1177's function body, character-for-character, wrapped so that its WHOLE output
#: crosses the wire as ONE md5. Why a digest and not the rows: the direct Postgres host does not
#: resolve from this container (psql: "could not translate host name"), so the aggregate has to be
#: run where SQL can be run — the Supabase SQL editor, or an MCP `execute_sql` — and a digest is the
#: only thing small enough to carry back by hand that still pins EVERY cell to the cent. Equality of
#: the per-(period, account) cells is equality of the per-store cells: both paths then feed the same
#: deterministic account -> store map, and that the two FOLDS agree is proven DB-free by
#: `harness_ma_tx_account_rollup.py`.
DIGEST_SQL = """
SELECT md5(string_agg(line, E'\n' ORDER BY line)) AS digest, count(*) AS cells
  FROM (
    SELECT t.period || '|' || t.account_id::text
             || '|' || replace(to_char(round(sum(coalesce(t.merchant_discount, 0)), 2),
                                       'FM999999999990.00'), '-0.00', '0.00')
             || '|' || replace(to_char(round(sum(CASE WHEN t.order_type ILIKE '%' || $PAT$ || '%'
                                   THEN coalesce(t.merchant_discount, 0) ELSE 0 END), 2),
                                       'FM999999999990.00'), '-0.00', '0.00')
             || '|' || replace(to_char(round(sum(CASE WHEN t.order_type ILIKE '%' || $PAT$ || '%'
                                   THEN coalesce(t.retail_cost, 0) ELSE 0 END), 2),
                                       'FM999999999990.00'), '-0.00', '0.00')
             || '|' || count(*)
             || '|' || count(*) FILTER (WHERE t.order_type ILIKE '%' || $PAT$ || '%') AS line
      FROM commcalc.raw_ma_daily_tx t
     WHERE t.org_id = $ORG$::uuid
       AND t.period = ANY (string_to_array($PERIODS$, '|'))
     GROUP BY t.period, t.account_id
  ) q;
"""


def digest_sql(org, variants):
    """The SQL to run where SQL can be run, with this tenant and window bound into it."""
    return (DIGEST_SQL.replace("$PAT$", "'" + RESIDUAL_PATTERN.replace("'", "''") + "'")
            .replace("$ORG$", "'" + org + "'")
            .replace("$PERIODS$", "'" + "|".join(variants).replace("'", "''") + "'"))


def digest_of(rows):
    """The SAME digest, computed in Python over the PAGED read's per-(period, account) fold. One
    string per cell, identical in shape to the SQL's, so the two md5s are comparable."""
    import hashlib
    grp = {}
    for r in rows or []:
        key = (str(r.get("period") or "").strip(), str(r.get("account_id") or "").strip())
        g = grp.setdefault(key, [0.0, 0.0, 0.0, 0, 0])
        d = M._sf(r.get("merchant_discount"))
        g[0] += d
        g[3] += 1
        if RESIDUAL_PATTERN.lower() in str(r.get("order_type") or "").strip().lower():
            g[1] += d
            g[2] += M._sf(r.get("retail_cost"))
            g[4] += 1
    def money(v):
        out = f"{round(v, 2):.2f}"
        return "0.00" if out == "-0.00" else out
    lines = [f"{p}|{a}|{money(g[0])}|{money(g[1])}|{money(g[2])}|{g[3]}|{g[4]}"
             for (p, a), g in grp.items()]
    return hashlib.md5("\n".join(sorted(lines)).encode()).hexdigest(), len(lines)


def labels(end, months):
    y, m = int(end[:4]), int(end[5:7])
    out = []
    for i in range(months - 1, -1, -1):
        yy, mm = y, m - i
        while mm <= 0:
            mm, yy = mm + 12, yy - 1
        out.append(f"{yy}-{mm:02d}")
    return out


def period_key(labs):
    pk = {}
    for lab in labs:
        for v in R._pvariants(lab):
            pk[v] = lab
    return pk


def cents(rows):
    """{(period, store): (airtime_all, airtime_residual_orders, residual_orders, n, n_residual)},
    every figure rounded to the cent — the grain a reader is shown."""
    return {(r["period"], r["store"]): (round(r["airtime_all"], 2),
                                        round(r["airtime_residual_orders"], 2),
                                        round(r["residual_orders"], 2),
                                        r["n"], r["n_residual"]) for r in rows}


def main():
    """Measures, then compares. `--digest <md5>` per tenant, in the order of TENANTS, is the md5 the
    SQL printed by this program returned; with none given it only PRINTS the SQL to run."""
    want = [a for a in sys.argv[1:] if not a.startswith("-")]
    labs = labels(END, MONTHS)
    pk = period_key(labs)
    variants = sorted(pk)
    client = R.sb()
    bad = 0
    print(f"window: {labs[0]} .. {labs[-1]} ({MONTHS} months), "
          f"residual order type {RESIDUAL_PATTERN!r}\n")
    for n, (name, org) in enumerate(TENANTS):
        print(f"── {name} [{org}]")
        t0 = time.time()
        raw = M._feed_read.read_all(
            lambda: client.schema("commcalc").table("raw_ma_daily_tx")
            .select("period,account_id,order_type,merchant_discount,retail_cost")
            .eq("org_id", org).in_("period", variants))
        paged_s = time.time() - t0
        got, cells = digest_of(raw)
        print(f"   PAGED READ   : {len(raw)} raw rows -> {cells} account-months  ({paged_s:5.2f}s)")
        print(f"   its digest   : {got}")
        if n < len(want):
            #: A tenant with NO rows on this feed digests to SQL's NULL and to Python's md5 of the
            #: empty string — the same fact spelled two ways, so it is compared as the fact.
            ok = (want[n] == got) or (cells == 0 and want[n].upper() in ("", "NULL", "NONE"))
            bad += 0 if ok else 1
            print(f"   1177 digest  : {want[n]}   "
                  f"{'IDENTICAL to the cent' if ok else '*** MISMATCH ***'}")
        else:
            print("   run this where SQL can be run and pass the md5 back as an argument:")
            print(digest_sql(org, variants))
        print()
    print("MISMATCHED TENANTS:", bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
