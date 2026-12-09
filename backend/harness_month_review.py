"""HARNESS — THE MONTH REVIEW PACK: every store, several months, side by side, with its P&L.

OWNER ASK 2026-12-06, verbatim: *"i need this month over momnth pdf in the management dashboard as
an on demand pdf in the same format"* and *"also need the p&l for each store for teh last 4
months"*. Said of the New York pack built by hand on 2026-12-05
(`/mnt/project-files/luxelink-ny-mom/`), which this module turns into a surface every tenant has.

PURE: no DB, no FastAPI, no clock, no reportlab. The router reads the months and hands them in; this
file decides what the pack SAYS; `notify/render` decides what it LOOKS like. Three jobs, three
files — the same split `weekly_review` / `weekly_review_deck` / `render` already uses.

NOTHING HERE DERIVES A SALE OR A PROFIT. The per-month sale figures are
`sales_comparison.tally`'s own output (the categories, classifiers and live-line rules the Sales
Comparison screen already applies) and the per-month P&L is `statement_engine.profit_by_store`'s
(the finance module's own producer, whose `net_income` IS that scope's statement). A second
derivation of either would be the duplicate defect, and the one it would most resemble is the Gross
Profit report's `net_profit`, which read +$340,102.98 in a month the books said −$26,543.19.

WHAT THIS HARNESS PROVES
  A · the month window is this report's only month arithmetic, and it dereferences
      `sales_comparison`'s period parser rather than re-spelling a month.
  B · the fold joins SALES (spelled by store ADDRESS) to the P&L (spelled by the books' canonical
      key) through the store-identity fold, never by string equality — the §COMMCALC-18 join.
  C · A FIGURE NOBODY MEASURED IS None WITH A REASON, NEVER 0. A store that did not trade in a
      month, a month with no P&L, and a month whose classification fields are blank are three
      different absences and the pack says which.
  D · THE ACTIVATION COUNTS CARRY THEIR OWN COVERAGE, measured against the fields THIS TENANT'S
      rules read — not a hard-coded 'contract_type'. This is the live defect that made the hand
      pack's October uncomparable: 94.6% of LuxeLink's October New York lines had a blank contract
      type against 60.6% in November, so October's activations were suppressed by the upload and
      not by trading. A pack that prints those two side by side without saying so is wrong.
  E · the device vocabulary is the ORG'S OWN, and a tenant that declared none is told so rather
      than counted against another tenant's words (owner rule 2026-10-30).

  python3 backend/harness_month_review.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.modules.commcalc import month_review as mr   # noqa: E402

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f"\n        {detail}" if detail else ""))


# ── A · the month window ─────────────────────────────────────────────────────────────────────────
print("A · the month window")

check("four months back from November 2026 ends at November",
      mr.months_window("2026-11", 4) == ["2026-08", "2026-09", "2026-10", "2026-11"])
check("the window crosses a year boundary",
      mr.months_window("2027-01", 4) == ["2026-10", "2026-11", "2026-12", "2027-01"])
check("a spelled month is the same month as its number form (the §19.50 parser, not a second one)",
      mr.months_window("November 2026", 4) == mr.months_window("2026-11", 4))
check("a month that cannot be parsed returns no window rather than guessing today",
      mr.months_window("whenever", 4) == [])
check("a count below one is refused", mr.months_window("2026-11", 0) == [])

# ── A2 · a month still being traded is not a month that collapsed ────────────────────────────────
print("\nA2 · the month in progress is named as partial, never read as a fall")

#: FOUND IN THE FIRST LIVE RUN, 2026-12-07. Asked for "this month" on the 7th, the pack compared
#: seven days of December against the whole of November and announced revenue **-83%** and net
#: income -$84,814 in its headline. Every figure was right and the sentence was a lie: the month
#: had not collapsed, it had not finished. Two answers, and both are needed — the window must END
#: at the last COMPLETE month by default, and a caller that asks for the month in progress anyway
#: must be told which month that is.
check("asked for the month in progress, the default window ends at the month BEFORE it",
      mr.default_period("2026-12-07") == "2026-11")
check("on the first of a month, the default is still the month that closed",
      mr.default_period("2027-01-01") == "2026-12")
check("a day it cannot read gives nothing rather than guessing a month",
      mr.default_period("whenever") == "")

PARTIAL = mr.fold(["2026-11", "2026-12"], {"2026-11": {}, "2026-12": {}}, {},
                  store_key_of=lambda v: v, field_coverage={},
                  company_label="X", partial_months=["2026-12"])
check("a pack asked for the month in progress names it",
      PARTIAL["coverage"]["partial_months"] == ["2026-12"])
check("...in a sentence that says the comparison is not like for like",
      "part" in (PARTIAL["coverage"]["partial_note"] or "").lower()
      and "December 2026" in (PARTIAL["coverage"]["partial_note"] or ""),
      f"got {PARTIAL['coverage'].get('partial_note')!r}")
check("the warning reaches the PDF, where nobody can hover a cell for it",
      any("part" in str(b).lower()
          for sec in mr.pdf_payload(PARTIAL, scope_label="NY", generated="x")["sections"]
          for b in (sec.get("items") or []) + ([sec.get("text")] if sec.get("text") else [])))


# ── the fixture: two stores, four months, one of them not yet open ───────────────────────────────
MONTHS = ["2026-08", "2026-09", "2026-10", "2026-11"]


def _cats(phone=0, byod=0, activation=0, tablet=0, acc_units=0, acc_rev=0.0, acc_gp=0.0):
    out = {}
    if phone:
        out["phone"] = {"units": phone, "revenue": phone * 500.0, "gp": phone * 100.0}
    if byod:
        out["byod"] = {"units": byod, "revenue": 0.0, "gp": 0.0}
    if activation:
        out["activation"] = {"units": activation, "revenue": 0.0, "gp": 0.0}
    if tablet:
        out["tablet"] = {"units": tablet, "revenue": tablet * 200.0, "gp": tablet * 40.0}
    if acc_units:
        out["accessory"] = {"units": acc_units, "revenue": acc_rev, "gp": acc_gp}
    return out


#: `sales_comparison.tally`'s own shape, per month, keyed by the SALE FEED's spelling of a store.
TALLY = {
    "2026-08": {"957 Pennsylvania Avenue": {"cats": _cats(60, 2, 40, 5, 89, 3923.60, -2306.40),
                                            "txns": 300, "other_units": 4}},
    "2026-09": {"957 Pennsylvania Avenue": {"cats": _cats(61, 3, 41, 4, 84, 4150.80, -2317.16),
                                            "txns": 290, "other_units": 2}},
    "2026-10": {"957 Pennsylvania Avenue": {"cats": _cats(67, 1, 9, 6, 112, 6622.69, -172.92),
                                            "txns": 265, "other_units": 3}},
    "2026-11": {"957 Pennsylvania Avenue": {"cats": _cats(56, 4, 44, 7, 88, 3889.84, 25.44),
                                            "txns": 247, "other_units": 1},
                "64 Graham Ave": {"cats": _cats(22, 1, 18, 1, 36, 1524.68, 1140.00),
                                  "txns": 111, "other_units": 0}},
}

#: `statement_engine.profit_by_store`'s own shape, per month, keyed by the BOOKS' canonical store.
#: Note the spelling: the books say "957 Pennsylvania Ave", the sale feed says "...Avenue".
PROFIT = {
    m: {"stores": [{"store": "957 Pennsylvania Ave", "store_label": "957 Pennsylvania Ave",
                    "store_code": "957", "market": "NY", "revenue": 21944.0, "cogs": 3000.0,
                    "opex": 19000.0, "gross_profit": 18944.0, "net_income": -56.0}],
        "consolidated": {"net_income": -56.0}}
    for m in MONTHS
}
PROFIT["2026-11"]["stores"].append(
    {"store": "64 Graham Ave", "store_label": "64 Graham Ave Brooklyn", "store_code": "Graham",
     "market": "NY", "revenue": 7099.0, "cogs": 900.0, "opex": 8000.0,
     "gross_profit": 6199.0, "net_income": -1801.0})
#: September's statement could not be read at all — a whole month absent, not a month of zeros.
PROFIT["2026-09"] = mr.Unreadable("the statement engine refused September")

#: THE STORE-IDENTITY FOLD the router injects (`store_identity.store_key` over `coa.store_resolver`).
#: Both spellings of 957 fold to one key; everything else is itself.
CANON = {"957 Pennsylvania Avenue": "957 Pennsylvania Ave"}


def fold_key(raw):
    return CANON.get(str(raw or "").strip(), str(raw or "").strip())


#: Coverage of the fields THIS tenant's activation rules read, per month — what the router measures
#: off the same rows it tallied. October is the live LuxeLink shape.
COVERAGE = {"2026-08": {"fields": ("contract_type",), "rows": 2543, "populated": 862},
            "2026-09": {"fields": ("contract_type",), "rows": 2517, "populated": 784},
            "2026-10": {"fields": ("contract_type",), "rows": 2441, "populated": 133},
            "2026-11": {"fields": ("contract_type",), "rows": 3351, "populated": 1321}}

#: THE STORE-MONTH'S WHOLE POS MONEY, as the ROUTER hands it over: already passed through
#: `revenue_scope.unclassified_addend`, so this module never sees the switch and cannot re-decide
#: the policy next to the money (the shape `daily_incentive` settled on, §COMMCALC-84). Keyed by the
#: SALE FEED's spelling, like TALLY, so the same fold key joins both.
MONEY = {
    "2026-08": {"957 Pennsylvania Avenue": {"revenue": 77217.26, "gross_profit": 5654.02}},
    "2026-09": {"957 Pennsylvania Avenue": {"revenue": 79178.11, "gross_profit": 7543.38}},
    "2026-10": {"957 Pennsylvania Avenue": {"revenue": 78582.49, "gross_profit": 13479.22}},
    "2026-11": {"957 Pennsylvania Avenue": {"revenue": 99057.90, "gross_profit": 24541.11},
                "64 Graham Ave": {"revenue": 5981.20, "gross_profit": 1140.00}},
}

PACK = mr.fold(MONTHS, TALLY, PROFIT, store_key_of=fold_key, field_coverage=COVERAGE,
               device_vocabulary=(("Handset", "BrandedHandset"), "declared"),
               company_label="Luxelink Wireless LLC", money_by_month=MONEY)

#: The SAME pack with no money handed over — a caller that did not measure the POS money must get
#: an absence for it, not a zero.
PACK_NO_MONEY = mr.fold(MONTHS, TALLY, PROFIT, store_key_of=fold_key, field_coverage=COVERAGE,
                        device_vocabulary=(("Handset", "BrandedHandset"), "declared"),
                        company_label="Luxelink Wireless LLC")


def store(key):
    return next((r for r in PACK["stores"] if r["store_key"] == key), None)


# ── B · the join ─────────────────────────────────────────────────────────────────────────────────
print("\nB · sales and the P&L meet on the store-identity key")

check("the two spellings of 957 are ONE row, not two",
      len([r for r in PACK["stores"] if "957" in r["store_key"]]) == 1,
      f"stores: {[r['store_key'] for r in PACK['stores']]}")
penn = store("957 Pennsylvania Ave")
check("that row carries BOTH the sale figures and the P&L figures",
      penn["months"]["2026-11"]["phone"] == 56
      and penn["months"]["2026-11"]["pl"]["net_income"] == -56.0)
check("the declared code and market come from the books' own row, not from a second resolution",
      penn["store_code"] == "957" and penn["market"] == "NY")
check("a store the books name and the feed does not still appears",
      store("64 Graham Ave") is not None)


# ── B2 · the two headline figures of the pack the owner asked us to reproduce ─────────────────────
print("\nB2 · POS revenue and gross profit are the pack's headline, and they are the CALLER'S")

check("POS revenue and gross profit lead the sale half, as they do on the delivered pack",
      [m["key"] for m in mr.METRICS if m["source"] == "sales"][:2] == ["revenue", "gross_profit"])
check("they are money, not counts",
      all(m["kind"] == "money" for m in mr.METRICS
          if m["key"] in ("revenue", "gross_profit")))
check("the figure is the one the caller measured, to the cent",
      store("957 Pennsylvania Ave")["months"]["2026-11"]["revenue"] == 99057.90
      and store("957 Pennsylvania Ave")["months"]["2026-11"]["gross_profit"] == 24541.11)
check("both spellings of one store fold onto the SAME money row",
      store("957 Pennsylvania Ave")["months"]["2026-08"]["revenue"] == 77217.26)
check("a month the store was not trading carries no money, not zero money",
      store("64 Graham Ave")["months"]["2026-08"]["revenue"] is None
      and store("64 Graham Ave")["months"]["2026-08"]["gross_profit"] is None)
check("the month it DID trade carries the money",
      store("64 Graham Ave")["months"]["2026-11"]["revenue"] == 5981.20)
check("the company total is the sum of the stores' measured money",
      abs(PACK["totals"]["months"]["2026-11"]["revenue"] - (99057.90 + 5981.20)) < 1e-6,
      f"got {PACK['totals']['months']['2026-11']['revenue']}")
check("the change between two measured months is stated",
      PACK["totals"]["change"]["revenue"]["previous"] == 78582.49)
check("A CALLER THAT DID NOT MEASURE THE MONEY GETS AN ABSENCE, NEVER A ZERO",
      all(r["months"][m]["revenue"] is None
          for r in PACK_NO_MONEY["stores"] for m in MONTHS),
      "a pack with no money handed over must not publish $0 revenue for every store")
check("...and its company total is absent too, rather than a measured nothing",
      PACK_NO_MONEY["totals"]["months"]["2026-11"]["revenue"] is None)


# ── B3 · a store the BOOKS name and the feed never does ──────────────────────────────────────────
print("\nB3 · a store with books and no sales is NAMED, never merged away")

#: MEASURED LIVE on LuxeLink NY, 2026-12-07. `commcalc.store_mapping` carries TWO rows for one
#: store — "957 Pennsylvania Ave" (code 957) and "957 Pennsylvania Avenue" (code LUX-NY-PENN) — so
#: the store resolver, correctly, answers each spelling as itself and November's statement money
#: SPLITS: $7,590.57 beside the sales and a further -$753.18 stranded on a row with no sales at
#: all. 902 Ave U splits the same way (-726.90 / +243.40). The pack must not merge them: that would
#: be guessing that two declared stores are one, and the repair is a mapping row the owner owns.
#: What it MUST do is say which rows have books and no sales, so a reader cannot misread the pair.
#: `CANON` deliberately folds the two 957 spellings, so the SPLIT is staged on the other live pair:
#: "902 Ave U" (code Ave U) carries books, "902 Avenue U" (code LUX-NY-AVENUEU) carries the sales,
#: and no mapping row joins them.
BOOKS_ONLY = {m: {"stores": [
    {"store": "902 Ave U", "store_label": "902 Ave U", "store_code": "Ave U",
     "market": "NY", "revenue": 0.0, "cogs": 0.0, "opex": 753.18, "gross_profit": 0.0,
     "net_income": -753.18}]} for m in MONTHS}
PACK_SPLIT = mr.fold(MONTHS, TALLY, BOOKS_ONLY, store_key_of=fold_key, field_coverage=COVERAGE,
                     device_vocabulary=(("Handset",), "declared"),
                     company_label="Luxelink Wireless LLC", money_by_month=MONEY)

check("the books-only store gets a row of its own rather than being dropped",
      any(r["store_key"] == "902 Ave U" for r in PACK_SPLIT["stores"]))
check("the pack REPORTS it as a store the sale feed never names",
      PACK_SPLIT["coverage"]["books_only_stores"] == ["902 Ave U"],
      f"got {PACK_SPLIT['coverage'].get('books_only_stores')}")
check("...with a sentence a reader can act on, naming the mapping rows",
      "mapping" in (PACK_SPLIT["coverage"]["books_only_note"] or "").lower()
      and "902 Ave U" in (PACK_SPLIT["coverage"]["books_only_note"] or ""),
      f"got {PACK_SPLIT['coverage'].get('books_only_note')!r}")
check("NOTHING IS MERGED: its figures are not added to the store that does have sales",
      PACK_SPLIT["totals"]["months"]["2026-11"]["pl_net_income"] == -753.18,
      "the pack must report the split, never guess the two rows are one store")
check("a pack with no such store says so with an empty list and no note",
      PACK["coverage"]["books_only_stores"] == []
      and not PACK["coverage"]["books_only_note"])
check("a pack of CLOSED months says nothing about partial months either",
      PACK["coverage"]["partial_months"] == [] and not PACK["coverage"]["partial_note"])
check("and the note reaches the PDF's method page, where the reader of the file sees it",
      any("mapping" in str(b).lower()
          for sec in mr.pdf_payload(PACK_SPLIT, scope_label="NY", generated="read today")["sections"]
          for b in (sec.get("items") or []) + ([sec.get("text")] if sec.get("text") else [])),
      "a finding that only reaches the screen is invisible to whoever is handed the PDF")


# ── C · three different absences ─────────────────────────────────────────────────────────────────
print("\nC · a figure nobody measured is None with a reason, never 0")

graham = store("64 Graham Ave")
check("a store that did not trade in a month has no figures for it",
      graham["months"]["2026-08"]["phone"] is None,
      "a store that was not open must not read as a store that sold nothing")
check("and the pack says which absence it is",
      graham["months"]["2026-08"]["absent"] == mr.NOT_TRADING)
check("the month a store DID trade is a measured figure", graham["months"]["2026-11"]["phone"] == 22)
check("a month whose statement could not be read carries no P&L for any store",
      penn["months"]["2026-09"]["pl"] is None)
check("and names the reason rather than a zero",
      "September" in (penn["months"]["2026-09"]["pl_reason"] or ""),
      f"got {penn['months']['2026-09']['pl_reason']!r}")
check("that month's sale figures are untouched by the P&L failure",
      penn["months"]["2026-09"]["phone"] == 61)
check("the pack's own coverage names the unreadable month",
      PACK["coverage"]["profit"]["2026-09"]["measured"] is False
      and PACK["coverage"]["profit"]["2026-11"]["measured"] is True)
check("a month-over-month change against a month with no figure is None, never a fall from zero",
      graham["change"]["phone"]["pct"] is None and graham["change"]["phone"]["previous"] is None)
check("a change between two measured months is stated",
      penn["change"]["phone"]["current"] == 56 and penn["change"]["phone"]["previous"] == 67
      and penn["change"]["phone"]["delta"] == -11)


# ── D · the activation counts carry their coverage ───────────────────────────────────────────────
print("\nD · the counts that rest on a field say how full that field was")

cov = PACK["coverage"]["classification"]
check("coverage is measured per month against the fields the TENANT'S rules read",
      cov["2026-10"]["fields"] == ("contract_type",)
      and abs(cov["2026-10"]["ratio"] - 133 / 2441) < 1e-9)
check("a month out of step with its window is marked not comparable",
      cov["2026-10"]["comparable"] is False)
check("the months whose fields are populated are comparable",
      cov["2026-11"]["comparable"] is True and cov["2026-08"]["comparable"] is True)
check("the metrics that REST on those fields are named, and only those",
      set(mr.FIELD_DEPENDENT_METRICS) == {"activation", "byod"},
      f"got {mr.FIELD_DEPENDENT_METRICS}")
check("the pack states, in words, which months may not be compared on them",
      "2026-10" in (PACK["coverage"]["classification_note"] or ""),
      f"got {PACK['coverage']['classification_note']!r}")
check("a field-dependent metric is suppressed for an uncomparable month",
      penn["months"]["2026-10"]["activation"] is None
      and penn["months"]["2026-10"]["absent"] is None,
      "the store traded — it is the FIELD that was blank, which is a different absence")
check("and names that absence as the field, not the trading",
      penn["months"]["2026-10"]["suppressed"] == ("activation", "byod"))
check("a metric that does NOT rest on the field is untouched in the same month",
      penn["months"]["2026-10"]["phone"] == 67
      and penn["months"]["2026-10"]["accessory_rev"] == 6622.69)
check("the change for a suppressed metric is None rather than a cliff",
      penn["change"]["activation"]["previous"] is None)
check("a tenant whose fields are full everywhere has every month comparable",
      all(m["comparable"] for m in mr.fold(
          MONTHS, TALLY, PROFIT, store_key_of=fold_key,
          field_coverage={m: {"fields": ("contract_type",), "rows": 100, "populated": 100}
                          for m in MONTHS},
          device_vocabulary=(("Handset",), "declared"),
          company_label="x")["coverage"]["classification"].values()))
#: THE LIVE WINDOW, measured on LuxeLink New York 2026-12-05 — the four months this mechanism
#: exists for. An ABSOLUTE floor cannot separate these: October is thin, but so is every month.
#: What marks October is that it is six times thinner than the window it is printed beside.
LIVE = {"2026-08": {"fields": ("contract_type",), "rows": 2543, "populated": 862},
        "2026-09": {"fields": ("contract_type",), "rows": 2517, "populated": 784},
        "2026-10": {"fields": ("contract_type",), "rows": 2441, "populated": 133},
        "2026-11": {"fields": ("contract_type",), "rows": 3351, "populated": 1321}}
live = mr.fold(MONTHS, TALLY, PROFIT, store_key_of=fold_key, field_coverage=LIVE,
               device_vocabulary=(("Handset",), "declared"),
               company_label="x")["coverage"]["classification"]
check("the LIVE window refuses October and keeps August, September and November",
      [live[m]["comparable"] for m in MONTHS] == [True, True, False, True],
      f"got {[(m, round(live[m]['ratio'], 3), live[m]['comparable']) for m in MONTHS]}")
check("the refusal says WHY, in a sentence a manager can act on",
      live["2026-10"]["why"] and "upload" in live["2026-10"]["why"],
      f"got {live['2026-10']['why']!r}")
check("a kept month carries no excuse", live["2026-11"]["why"] is None)
check("a window where EVERY month is nearly blank keeps none of them — being equally useless is "
      "not being comparable",
      not any(c["comparable"] for c in mr.fold(
          MONTHS, TALLY, PROFIT, store_key_of=fold_key,
          field_coverage={m: {"fields": ("contract_type",), "rows": 1000, "populated": 20}
                          for m in MONTHS},
          device_vocabulary=(("Handset",), "declared"),
          company_label="x")["coverage"]["classification"].values()))

check("coverage that was never measured reads as unknown, not as full",
      mr.fold(MONTHS, TALLY, PROFIT, store_key_of=fold_key, field_coverage={},
              device_vocabulary=(("Handset",), "declared"),
              company_label="x")["coverage"]["classification"]["2026-10"]["ratio"] is None)


# ── E · the vocabulary is the org's own ──────────────────────────────────────────────────────────
print("\nE · the device vocabulary is this tenant's")

check("a declared vocabulary is reported as declared",
      PACK["coverage"]["device_vocabulary"]["declared"] is True
      and PACK["coverage"]["device_vocabulary"]["departments"] == ("Handset", "BrandedHandset"))
undeclared = mr.fold(MONTHS, TALLY, PROFIT, store_key_of=fold_key, field_coverage=COVERAGE,
                     device_vocabulary=((), "not_declared"), company_label="x")
check("a tenant that declared none is TOLD so — never counted against another tenant's words",
      undeclared["coverage"]["device_vocabulary"]["declared"] is False
      and undeclared["coverage"]["device_vocabulary"]["departments"] == ())
check("and the pack carries a note a surface can print",
      bool(undeclared["coverage"]["device_vocabulary"]["note"]))


# ── totals ───────────────────────────────────────────────────────────────────────────────────────
print("\nF · the totals are the rows, added up")

check("the market total for a month is the sum of its stores' measured figures",
      PACK["totals"]["months"]["2026-11"]["phone"] == 56 + 22)
check("a total skips an unmeasured figure rather than adding a zero for it",
      PACK["totals"]["months"]["2026-08"]["phone"] == 60)
check("the P&L total for an unreadable month is None",
      PACK["totals"]["months"]["2026-09"]["pl_net_income"] is None)
check("the P&L total for a readable month is the statement's OWN company figure",
      PACK["totals"]["months"]["2026-11"]["pl_net_income"] == -56.0)
check("a payload with NO company scope falls back to the sum of the rows, and SAYS it is a sum",
      (lambda _p: _p["totals"]["months"]["2026-11"]["pl_net_income"] == -1857.0
       and _p["coverage"]["profit"]["2026-11"]["company_total_is_a_sum"] is True)(
          mr.fold(MONTHS, TALLY,
                  {m: {"stores": v["stores"]} if not isinstance(v, mr.Unreadable) else v
                   for m, v in PROFIT.items()},
                  store_key_of=fold_key, field_coverage=COVERAGE, company_label="L")))

# ── L · A TOTAL IS QUOTED FROM THE AUTHORITY THAT PRODUCED IT (owner ruling 2026-12-09) ──────────
# Measured on production 2026-12-08: this pack's company net income read 195,378.59 for Cellfonz
# November where `statement()` says 195,378.11, because the total row re-added figures the producer
# had already rounded to the cent. The deeper half is that `profit_by_store` publishes a
# `reconciliation` block BECAUSE the store rows need not sum to consolidated — the books hold P&L
# lines placed at no store — so a sum silently drops them.
_QUOTED = {m: {"stores": [{"store": "957 Pennsylvania Ave", "revenue": 100.004,
                           "gross_profit": 100.004, "opex": 0.0, "net_income": 100.004},
                          {"store": "902 Ave U", "revenue": 100.004,
                           "gross_profit": 100.004, "opex": 0.0, "net_income": 100.004}],
               "consolidated": {"scope": "consolidated", "revenue": 200.01, "gross_profit": 200.01,
                                "opex": 40.0, "net_income": 160.01},
               "reconciliation": {"reconciles": False, "unexplained": -40.0,
                                  "why": ["1 P&L line(s) hold money the books place at NO store"]}}
           for m in MONTHS}
_qpack = mr.fold(MONTHS, TALLY, _QUOTED, store_key_of=fold_key, field_coverage=COVERAGE,
                 company_label="Luxelink Wireless LLC")
_qtot = _qpack["totals"]["months"]["2026-11"]
check("L1 the company row is the STATEMENT's own figure, not the sum of its rounded parts",
      _qtot["pl_net_income"] == 160.01 and _qtot["pl_revenue"] == 200.01)
check("L2 ...including money the books place at NO store, which a sum would drop entirely",
      _qtot["pl_opex"] == 40.0)
check("L3 the STORE rows are untouched — each is still its own row in the statement",
      sorted(r["months"]["2026-11"]["pl_net_income"] for r in _qpack["stores"]
             if r["months"]["2026-11"]["pl_net_income"] is not None) == [100.0, 100.0])
check("L4 the pack records that the company row was QUOTED",
      _qpack["coverage"]["profit"]["2026-11"]["company_total_is_a_sum"] is False)
check("L5 the producer's own verdict that the gap is unexplained is CARRIED, never dropped",
      _qpack["coverage"]["profit"]["2026-11"]["company_total_reconciles"] is False
      and _qpack["coverage"]["profit"]["2026-11"]["company_total_why"])
check("L6 ...and said in words a manager can act on, naming the month",
      "November" in _qpack["coverage"]["company_total_note"]
      and "store rows" in _qpack["coverage"]["company_total_note"])
check("L7 the DOCUMENT carries that caveat too, so the PDF cannot read tidier than the pack",
      any("do not add up to the company row" in c
          for c in mr._caveats(_qpack)))
check("L8 a month that reconciles raises NO caveat (a warning about nothing teaches a reader to "
      "skip the list)",
      not mr.fold(MONTHS, TALLY,
                  {m: {"stores": [{"store": "957 Pennsylvania Ave", "net_income": 10.0}],
                       "consolidated": {"net_income": 10.0},
                       "reconciliation": {"reconciles": True, "why": []}} for m in MONTHS},
                  store_key_of=fold_key, company_label="X")["coverage"]["company_total_note"])
check("L9 the SALE-feed totals are still sums — there is no company producer for them",
      _qtot["phone"] == 56 + 22)
check("the pack names its own window and company",
      PACK["months"] == MONTHS and PACK["latest"] == "2026-11"
      and PACK["previous"] == "2026-10" and PACK["company"] == "Luxelink Wireless LLC")
check("every metric the pack serves is declared once, with its kind",
      [m["key"] for m in mr.METRICS][:4] == ["revenue", "gross_profit", "phone", "activation"]
      and {m["kind"] for m in mr.METRICS} == {"count", "money"})

# ── G · the pack as a DOCUMENT ───────────────────────────────────────────────────────────────────
print("\nG · the pack becomes a document, and the document says what the pack says")

PAYLOAD = mr.pdf_payload(PACK, scope_label="NY", generated="read 7 December 2026")

check("the payload asks for the DESIGNED renderer by name, so no existing caller changes",
      PAYLOAD["kind"] == "pack")
check("it declares only sections notify/render knows",
      set(s["type"] for s in PAYLOAD["sections"])
      <= {"cover", "tiles", "prose", "bullets", "heading", "table", "bars", "break"},
      f'got {sorted(set(s["type"] for s in PAYLOAD["sections"]))}')
check("the filename names the tenant, the scope and the month",
      "Luxelink" in PAYLOAD["filename"] and "NY" in PAYLOAD["filename"]
      and "2026-11" in PAYLOAD["filename"].replace("_", "-"),
      f'got {PAYLOAD["filename"]!r}')
check("the scope the caller filtered to is stated on the document, never inferred by the pack",
      "NY" in PAYLOAD["footer"] and "NY" in PAYLOAD["title"])

_prose = [s for s in PAYLOAD["sections"] if s["type"] == "prose"]
_headline = _prose[0]["body"]
check("the headline paragraph is DERIVED — it quotes the pack's own change figures",
      "$3,889" not in _headline and "-11" not in _headline
      and "56" in _headline and "67" in _headline,
      f"got {_headline[:200]!r}")
check("it names the store that opened mid-window rather than calling it growth",
      "64 Graham Ave" in _headline)

_bullets = [s for s in PAYLOAD["sections"] if s["type"] == "bullets"][0]["items"]
check("the caveats name the withheld month", any("2026-10" in b for b in _bullets))
check("the caveats name the unreadable statement month",
      any("September 2026" in b for b in _bullets))
check("the caveats always end with the dash rule", "never a zero" in _bullets[-1])
check("a pack with nothing to warn about carries only the dash rule",
      len(mr.pdf_payload(mr.fold(
          MONTHS, TALLY,
          {m: PROFIT["2026-11"] for m in MONTHS}, store_key_of=fold_key,
          field_coverage={m: {"fields": ("contract_type",), "rows": 100, "populated": 90}
                          for m in MONTHS},
          device_vocabulary=(("Handset",), "declared"), company_label="x"),
          scope_label="x")["sections"][-1]["items"]) == 2,
      "a store still opened mid-window in this fixture, so two: the openings and the dash rule")

_tables = [s for s in PAYLOAD["sections"] if s["type"] == "table"]
check("there are four tables: the numbers, the accessories, the P&L and the trend",
      len(_tables) == 4, f"got {len(_tables)}")
_pl = next(t for t in _tables if any(c["field"].startswith("ni_") for c in t["columns"]))
check("the NUMBERS table leads with POS revenue and gross profit, the pack's headline",
      [c["field"] for c in _tables[0]["columns"]][:5]
      == ["store", "rev_c", "rev_p", "gp_c", "gp_p"],
      f'got {[c["field"] for c in _tables[0]["columns"]][:5]}')
check("the ACCESSORY table is its own table rather than more columns on a page that cannot hold them",
      [c["field"] for c in _tables[1]["columns"]]
      == ["store", "acu_c", "acu_p", "acr_c", "acr_p", "acg_c", "acg_p"])
check("no table is wider than a landscape page can set without overprinting its own headings",
      all(len(t["columns"]) <= 14 for t in _tables),
      f'widest is {max(len(t["columns"]) for t in _tables)} columns')
check("the P&L table carries a revenue AND a net income column for every month",
      sum(1 for c in _pl["columns"] if c["field"].startswith("rev_")) == len(MONTHS)
      and sum(1 for c in _pl["columns"] if c["field"].startswith("ni_")) == len(MONTHS))
check("every table ends with an emphasised Total row",
      all(t["rows"][t["emphasis"][-1]]["store"].strip() == "Total" for t in _tables))
check("an unmeasured cell reaches the renderer as None, never as 0",
      _pl["rows"][0]["rev_2026-09"] is None)

from app.modules.notify import render as _render   # noqa: E402
check("a chart series keeps an unmeasured month as a GAP, never a bar at zero — the fake zero "
      "would be redrawn in the first place a reader looks",
      [s for s in PAYLOAD["sections"] if s["type"] == "bars"][0]["series"][2]["values"][1] is None,
      "September has no statement, so its net income bar must not exist")
check("the renderer prints None as a dash and a measured zero as a zero",
      _render.pack_cell_text(None, "money") == "\u2014"
      and _render.pack_cell_text(0, "money") == "$0"
      and _render.pack_cell_text(0, "count") == "0")

_pdf, _name, _mime = _render.render(PAYLOAD, "pdf")
check("the pack renders to a real PDF", _pdf[:5] == b"%PDF-" and len(_pdf) > 8000,
      f"{len(_pdf)} bytes")
check("and is served with the pack's own filename and the PDF media type",
      _name == PAYLOAD["filename"] + ".pdf" and _mime == "application/pdf")
check("a SHEETS payload still reaches the old renderer, byte for byte",
      _render.render({"title": "t", "filename": "f",
                      "sheets": [{"name": "s", "columns": [{"header": "A", "key": "a"}],
                                  "rows": [{"a": 1}]}]}, "pdf")[0][:5] == b"%PDF-")


print("\nH · every figure the pack prints names the rows behind it")

from app.modules.commcalc import month_review_drilldown as mrd   # noqa: E402
from app.modules.commcalc.processor_money_drilldown import (      # noqa: E402
    sales_union_tables as _pmd_sales_union_tables)
from app.modules.core import report_drilldown as rd             # noqa: E402

DRILL = mrd.drilldowns(PACK, sales_meta={"primary": "raw_sales", "primary_rows": 98})

check("H1 the sales half of every month opens to the store rows it was folded from",
      all(mrd.month_key(m, "revenue") in DRILL for m in MONTHS),
      sorted(DRILL)[:6])
check("H2 and the panel's rows are this report's own store rows, one each",
      len(DRILL[mrd.month_key(MONTHS[-1], "revenue")]["rows"]) == len(PACK["stores"]),
      f'{len(DRILL[mrd.month_key(MONTHS[-1], "revenue")]["rows"])} rows '
      f'vs {len(PACK["stores"])} stores')
check("H3 THE TIE-OUT IS REAL — the rows add up to the total the pack printed",
      DRILL[mrd.month_key(MONTHS[-1], "revenue")]["tie_out"]["ties"] is True,
      DRILL[mrd.month_key(MONTHS[-1], "revenue")]["tie_out"].get("words"))
check("H4 and it is computed by the shared home, not by a fold of this module's own",
      DRILL[mrd.month_key(MONTHS[-1], "revenue")]["schema"] == rd.SCHEMA)
check("H5 a money figure carries the money unit and a count carries the count unit",
      DRILL[mrd.month_key(MONTHS[-1], "revenue")]["figure"]["unit"] == rd.UNIT_MONEY
      and DRILL[mrd.month_key(MONTHS[-1], "phone")]["figure"]["unit"] == rd.UNIT_COUNT)
check("H6 every row names where it was read from, through the ONE sales-union home",
      all(o.get("table") == "raw_sales"
          for r in DRILL[mrd.month_key(MONTHS[-1], "revenue")]["rows"]
          for o in (r.get("origins") or ())),
      "the tables must come from processor_money_drilldown.sales_union_tables")
check("H7 and this module holds NO copy of that resolver",
      mrd.sales_union_tables is _pmd_sales_union_tables)

check("H8 A STORE THAT WAS NOT TRADING IS SHOWN WITH ITS REASON, never counted as nothing",
      any(r.get("measured") is False and r.get("reason")
          for r in DRILL[mrd.month_key(MONTHS[0], "revenue")]["rows"]),
      "the four November openings have no August row")
check("H9 a month whose classification fields were too blank serves NO activation panel — "
      "the pack withheld the figure, so there are no rows to show for it",
      mrd.month_key("2026-10", "activation") not in DRILL
      and mrd.month_key(MONTHS[-1], "activation") in DRILL)

print("\nH2 · a figure this pack cannot honestly explain is REFUSED, in writing")

check("H10 the four P&L figures get no panel",
      all(mrd.month_key(MONTHS[-1], k) not in DRILL for k in mr.PL_FIELD_OF),
      [k for k in mr.PL_FIELD_OF if mrd.month_key(MONTHS[-1], k) in DRILL])
check("H11 and each refusal carries a WRITTEN reason a reader is shown — an excuse nobody "
      "wrote down is indistinguishable from an oversight",
      all(isinstance(mrd.why_no_panel(k), str) and len(mrd.why_no_panel(k)) > 40
          for k in mr.PL_FIELD_OF))
check("H12 that reason names the report that DOES explain them, so the refusal is a direction "
      "rather than a dead end",
      all("/accounts/pl" in mrd.why_no_panel(k) for k in mr.PL_FIELD_OF))
check("H13 a sales figure is NOT refused — the refusal list cannot quietly grow to cover "
      "everything",
      mrd.why_no_panel("revenue") is None)
check("H14 every metric the pack prints is either served or refused, never neither",
      all((mrd.month_key(MONTHS[-1], k) in DRILL) != (mrd.why_no_panel(k) is not None)
          or k in mr.FIELD_DEPENDENT_METRICS
          for k in mr.METRIC_KEYS),
      [k for k in mr.METRIC_KEYS
       if (mrd.month_key(MONTHS[-1], k) in DRILL) == (mrd.why_no_panel(k) is not None)])
check("H15 a pack with no stores drills to nothing rather than to an empty panel",
      mrd.drilldowns(mr.fold(MONTHS, {}, {}, store_key_of=fold_key)) == {})
check("H16 control: the witness is not vacuous — the catalogue really covers every sales "
      "metric the pack prints",
      {m["key"] for m in mr.METRICS if m["source"] == "sales"}
      == {s["metric"] for s in mrd.CATALOGUE})


# ══ I. THE MARKET BOUND: a bound and a filter are two facts ══════════════════════════════════════
#
# WHAT WENT WRONG, named as a class so the next report cannot repeat it. Two separate things decide
# which markets a pack may print: the BOUND the gate decided, and the PICK the caller asked for.
# PR #832 collapsed them into one argument —
#
#     eff_markets = markets or (",".join(sorted(covered)) if covered else "")
#
# — so a manager bounded to one market typed another into the URL and was served it, in JSON and
# inside the PDF, where nothing downstream reads to notice. The Weekly Performance Review had the
# intersection RIGHT but kept it inline, which is precisely how this report copied that gate
# without it. The intersection is now ONE home, `app.core.scope.bounded_markets`, and this section
# fails the build if either route stops dereferencing it or if the replacement shape comes back.
#
# The block is sliced between its own sentinels: a lock that reads past its subject mis-attributes
# somebody else's code, which is the mistake `harness_weekly_review.py` made and documents.
print("\n── I. the market bound (the 2026-12-07 security pass) ──")
import re as _re                                                            # noqa: E402
from app.core import scope as _scope                                        # noqa: E402

_RSRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "app", "modules", "commcalc", "router.py")).read()
_START = "# ── THE MONTH REVIEW PACK (owner 2026-12-06"
_END = "# END THE MONTH REVIEW PACK"
check("I1 the block is BOUNDED by its own sentinels, so this section cannot audit another "
      "report's routes and blame this one",
      _RSRC.count(_START) == 1 and _RSRC.count(_END) == 1
      and _RSRC.index(_START) < _RSRC.index(_END))
BLOCK = _RSRC[_RSRC.index(_START):_RSRC.index(_END)]

# EVERY DOOR IN THE BLOCK, so a FOURTH cannot be added without the bound. The split is on the
# decorator itself and takes POST as well as GET: the background build (§COMMCALC-103.8) added a
# door that WRITES, and a sweep that only read `@router.get(` would have let it in unaudited.
_doors = [b for b in _re.split(r"\n@router\.(?:get|post)\(", BLOCK)[1:]]
_names = [d.split("\n")[0].strip() for d in _doors]
# A door either BUILDS the pack (and bounds it where it is built) or RESOLVES THE SCOPE for the
# queue — two shapes, one intersection, and every door must be one of them.
_pack_doors = [d for d in _doors if "_month_review_pack(" in d]
_scope_doors = [d for d in _doors if "_month_review_pack(" not in d]
check("I2 the block really holds every door — the two that build the pack (JSON and PDF) and the "
      "two that drive the background build — so the sweep below is not vacuous",
      len(_doors) == 4 and len(_pack_doors) == 2 and len(_scope_doors) == 2
      and any('"/month-review"' in n for n in _names)
      and any('"/month-review/pdf"' in n for n in _names)
      and any('"/month-review/pdf/request"' in n for n in _names)
      and any('"/month-review/pdf/status"' in n for n in _names), _names)
for _r in _pack_doors:
    _name = _r.split("\n")[0].strip()
    check(f"I3 {_name}: the gate's bound is passed as its OWN argument, never folded into the "
          f"caller's filter",
          "only_markets=covered" in _r and "markets=markets," in _r)
    check(f"I5 {_name}: the scope it PRINTS is read off the pack it built, never off the request",
          "_month_review_scope_label(pack," in _r)
for _r in _scope_doors:
    _name = _r.split("\n")[0].strip()
    check(f"I3b {_name}: it resolves the caller's scope through the SHARED resolver, so a queued "
          f"document cannot cover a market the caller was never granted",
          "_month_review_scope(" in _r and "covered" in _r)
    check(f"I5b {_name}: ...and it gets `covered` from the gate itself, in the same breath",
          _re.search(r"_require_weekly_review\(authorization, org_id\)", _r) is not None)
for _r in _doors:
    _name = _r.split("\n")[0].strip()
    check(f"I4 {_name}: the replacement shape that leaked is GONE and cannot come back",
          not _re.search(r"markets\s+or\s+\(", _r)
          and "eff_markets = markets" not in _r)

# THE SHARED RESOLVER IS THE SAME INTERSECTION, not a second one. A resolver that answered
# "whose document is this" its own way would be §COMMCALC-103.4 all over again, one layer along.
_sc = BLOCK[BLOCK.index("def _month_review_scope("):BLOCK.index("def _month_review_job(")]
check("I2b the queue's scope resolver dereferences the ONE home and derives no bound of its own",
      "bounded_markets(covered, markets)" in _sc
      and not _re.search(r"markets\s+or\s+\(", _sc))

check("I6 the builder intersects through the ONE home, in the argument order that makes the "
      "bound the bound",
      bool(_re.search(r"bounded_markets\(\s*only_markets\s*,\s*markets\s*\)", BLOCK)))
check("I7 ...and it decides WHETHER a filter applies from the pair's flag, never from the "
      "TRUTHINESS of the set — an empty set means 'no market is visible', and `if sel_markets:` "
      "reads that as 'nothing was asked for' and serves the lot",
      "market_filter = not _unbounded" in BLOCK
      and not _re.search(r"if\s+sel_markets\s*:", BLOCK)
      and not _re.search(r"if\s+not\s+sel_markets\b", BLOCK))

# THE SECOND HALF OF THE FINDING: the P&L branch rebuilt `kept` from the ORG-WIDE statement, so a
# manager bounded to two of a market's five stores was handed all five.
_pl = BLOCK[BLOCK.index("profit_by_store(client, org_id, m)"):]
_pl = _pl[:_pl.index("profit_by_month[m] = {**pbs")]
check("I8 the P&L market branch is ADDITIVE to the keyset, never a rebuild from the whole "
      "statement: it APPENDS rescued rows and tests the RBAC keyset and the store pick on each",
      "kept +=" in _pl and "_in_ks(" in _pl and "_in_stores(" in _pl
      # EXACTLY ONE assignment of `kept`, and it happens BEFORE the market branch. A second one
      # inside that branch is the rebuild-from-the-whole-statement that dropped the keyset.
      and len(_re.findall(r"^\s*kept\s*=\s", _pl, _re.M)) == 1
      and _pl.index("kept =") < _pl.index("if market_filter:"),
      [_pl.count("kept ="), "kept +=" in _pl])
check("I9 ...and the rescue is keyed on the BOOKS' own market, which is why it exists at all "
      "(the sale-feed resolver cannot name the market of a store that never sold)",
      '_mcmp(r.get("market"))' in _pl)

# THE PACK CARRIES ITS OWN SCOPE, so the label, the params echo and the PDF cover cannot name a
# market the figures did not come from.
check("I10 the pack reports the EFFECTIVE scope it was built for",
      'pack["effective_markets"] = sorted(sel_markets)' in BLOCK
      and 'pack["market_filter"] = bool(market_filter)' in BLOCK)
check("I11 ...and the `params` echo the caller reads back is the EFFECTIVE set, never what they "
      "asked for",
      'eff_markets = ",".join(pack.get("effective_markets") or [])' in BLOCK)

# BEHAVIOUR, not only text — and a control that must stay red-shaped forever.
check("I12 a market outside the bound comes back EMPTY, and emptiness is NOT 'unbounded'",
      _scope.bounded_markets(["NY"], "IL") == (frozenset(), False))
check("I13 a mixed pick keeps only the held market",
      _scope.bounded_markets(["NY", "NJ"], "IL,NY")[0] == {"NY"})
check("I14 an administrator (no bound, no pick) is genuinely unbounded",
      _scope.bounded_markets(None, "") == (frozenset(), True))
_leak = lambda bound, asked: asked or (",".join(sorted(bound)) if bound else "")   # noqa: E731
check("I15 CONTROL — the shipped defect and the fix DISAGREE on the reported case, so I12–I14 "
      "are testing something and a rewrite back to `asked or bound` cannot pass",
      _leak(["NY"], "IL") == "IL"
      and _scope.bounded_markets(["NY"], "IL")[0] == frozenset())



# ── J. THE REQUEST BUDGET (owner report 2026-12-07: the pack was blank for one tenant) ───────────
#
# `statement_engine.profit_by_store` costs what the tenant's books cost — measured against
# production: LuxeLink 15.8s a month (4-month pack 67s), Cellfonz R Us 55.1s a month (4-month pack
# **267s**). `backend/Dockerfile` runs gunicorn with `--timeout 120`, so the second was KILLED every
# time and the owner was shown an empty report. The figures and the gate were both right; the read
# could not finish, and a killed worker cannot say so.
#
# THE CLASS: a read whose cost grows with the tenant has a BUDGET, and a read that cannot finish
# inside it is not a slow report, it is a broken one. This section fails the build if the budget is
# removed, widened to the worker's whole timeout, moved out of the pure home into the router, or
# stops being published — and if the absence it produces ever becomes a zero.
print("\n── J. the request budget (the 2026-12-07 blank pack) ──")

check("J1 the budget is declared in the PURE home, as a number of seconds",
      isinstance(mr.PL_BUDGET_S, (int, float)) and mr.PL_BUDGET_S > 0)
check("J2 and it is a SLICE of the worker's 120s timeout, never the whole of it — the pack still "
      "has to fold, serialise and travel after the last statement lands, so a budget equal to the "
      "timeout just moves the kill to the response",
      0 < mr.PL_BUDGET_S <= 100, f"PL_BUDGET_S={mr.PL_BUDGET_S}")
_DOCKER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "backend", "Dockerfile")
_dsrc = open(_DOCKER).read() if os.path.isfile(_DOCKER) else ""
_m = _re.search(r"--timeout\s+(\d+)", _dsrc)
check("J3 THE TIMEOUT THIS BUDGET IS A SLICE OF IS REALLY WHAT THE SERVER RUNS — raise the one "
      "without the other and the lock above is measuring nothing",
      bool(_m) and mr.PL_BUDGET_S < int(_m.group(1)),
      f"Dockerfile --timeout={_m.group(1) if _m else '(none)'} budget={mr.PL_BUDGET_S}")

check("J4 the first statement is ALWAYS allowed: nothing has been measured, so nothing can be "
      "predicted, and a tenant must never be handed a pack with no profit and loss at all",
      mr.may_start_another(elapsed_s=0.0, last_cost_s=None) is True
      and mr.may_start_another(elapsed_s=119.0, last_cost_s=None) is True)
check("J5 THE REPORTED CASE: Cellfonz's 12.3s of sales then 55.1s a month — the first month is "
      "served and the second is refused at 67.4s, because it would land at 122.5s, which is where "
      "the worker was killed",
      mr.may_start_another(elapsed_s=12.3, last_cost_s=None) is True
      and mr.may_start_another(elapsed_s=67.4, last_cost_s=55.1) is False)
check("J6 ...while the faster tenant still gets all four in one request, so the budget costs a "
      "tenant nothing it could afford (LuxeLink: 4.3s + 4 x 15.8s = 67.5s)",
      all(mr.may_start_another(elapsed_s=4.3 + i * 15.8, last_cost_s=(None if i == 0 else 15.8))
          for i in range(4)))
check("J7 CONTROL — the SHIPPED DEFECT and the fix DISAGREE on the reported case, so J5 is not "
      "vacuous: the old loop had no decision at all and would have started the fourth statement",
      mr.may_start_another(elapsed_s=122.5, last_cost_s=55.1) is False)
check("J8 junk in is a refusal, not an exception — a budget that raises is a budget that kills the "
      "request it exists to save",
      mr.may_start_another(elapsed_s="soon", last_cost_s=1.0) is False)

check("J9 the months are computed NEWEST FIRST, so a budget spent part-way leaves the month "
      "somebody opened the report to see",
      mr.pl_order(["2026-08", "2026-09", "2026-10"], "") == ["2026-10", "2026-09", "2026-08"])
check("J10 a caller may ask for ONE month — the mechanism the whole fix rests on",
      mr.pl_order(["2026-08", "2026-09"], "2026-08") == ["2026-08"])
check("J11 a month OUTSIDE the window is never computed: the budget belongs to the window being "
      "shown, and a figure nothing displays is spend with no reader",
      mr.pl_order(["2026-08", "2026-09"], "2026-07,2027-01") == []
      and set(mr.pl_order(["2026-08"], "2026-08,2026-12")) == {"2026-08"})
check("J12 no window means nothing to compute, and nothing raises",
      mr.pl_order(None, "") == [] and mr.pl_order([], "2026-08") == []
      and mr.pl_order(["2026-08"], None) == ["2026-08"])

check("J13 A SPENT BUDGET IS AN ABSENCE WITH A REASON, through the pack's EXISTING `Unreadable` "
      "device — not a second spelling of absence, and never a zero",
      issubclass(mr.Unreadable, str) and isinstance(mr.BUDGET_SPENT, str) and mr.BUDGET_SPENT)
_bp = mr.fold(["2026-10", "2026-11"],
              {"2026-10": {}, "2026-11": {}},
              {"2026-11": {"stores": [{"store": "1 Main St", "revenue": 9.0, "net_income": 3.0}]},
               "2026-10": mr.Unreadable(mr.BUDGET_SPENT)},
              store_key_of=lambda v: str(v or "").strip(), company_label="T")
_brow = next(r for r in _bp["stores"] if r["store_key"] == "1 Main St")
check("J14 the month it reached carries its figure and the month it did not carries None + the "
      "reason, in the SAME pack",
      _brow["months"]["2026-11"]["pl_net_income"] == 3.0
      and _brow["months"]["2026-10"]["pl_net_income"] is None
      and _brow["months"]["2026-10"]["pl"] is None
      and mr.BUDGET_SPENT in str(_brow["months"]["2026-10"]["pl_reason"]))
check("J15 the reason says the REQUEST ran out of room, not that the books are wrong — the remedy "
      "is to ask again, and a reader sent to check an upload is sent to the wrong place",
      "error" not in mr.BUDGET_SPENT.lower()
      and "unreadable" not in mr.BUDGET_SPENT.lower()
      and ("again" in mr.BUDGET_SPENT.lower() or "longer" in mr.BUDGET_SPENT.lower()))

# ── THE BUILDER IS REALLY WIRED TO IT, inside the block's own sentinels ──────────────────────────
check("J16 the builder takes `pl_months`, so the screen can ask month by month",
      "pl_months" in BLOCK and "def _month_review_pack(" in BLOCK)
check("J17 the builder DEREFERENCES the pure decisions and keeps no copy of them — a budget "
      "re-derived in the router is the §19.18 second copy, and the next report would inherit the "
      "loop without it",
      "_mrev.may_start_another(" in BLOCK and "_mrev.pl_order(" in BLOCK
      and "def may_start_another" not in BLOCK and "PL_BUDGET_S =" not in BLOCK)
check("J18 the cost of each statement is recorded in a `finally`, so a statement that RAISED still "
      "counts the time it spent — leaving that path unmeasured puts the kill back",
      _re.search(r"finally:\s*\n\s*#[^\n]*\n(\s*#[^\n]*\n)*\s*_pl_last_cost = ", BLOCK)
      is not None)
check("J19 BOTH PACK doors take the parameter: a document cannot be filled in month by month, so "
      "the one thing it must be able to do is say what it lacks",
      all("pl_months" in r for r in _pack_doors),
      f"{[('pl_months' in r) for r in _pack_doors]}")
check("J20 the pack PUBLISHES which months it computed and which are pending, so a screen asks for "
      "the right ones instead of inferring them from empty cells",
      '"pl_computed"' in BLOCK and '"pl_pending"' in BLOCK and '"pl_budget_s"' in BLOCK)
check("J21 ...and the two are built from the SAME `profit_by_month` the fold was given, so the "
      "pack cannot claim to have computed a month whose cells are empty",
      "profit_by_month.items()" in BLOCK)
check("J23 THE STATEMENTS RUN IN `pl_order`'S ORDER, NOT THE WINDOW'S — a separate pass, because "
      "the sales loop must stay in window order (`sales_metas` is positional). The first version "
      "folded the two together and spent a 30-store tenant's whole budget on AUGUST, serving a "
      "blank November: measured on production, `computed=['2026-08']`",
      _re.search(r"for m in _pl_order:", BLOCK) is not None
      and BLOCK.index("for m in _pl_order:") < BLOCK.index("_stmt.profit_by_store("))
check("J24 ...and every month starts as NOT REACHED before that pass, so a month the request never "
      "attempts says so by construction rather than by a branch somebody can forget",
      _re.search(r"profit_by_month\[m\] = _mrev\.Unreadable\(_mrev\.BUDGET_SPENT\)\s*\n\s*\n"
                 r"\s*for m in _pl_order:", BLOCK) is not None)
check("J25 a statement that RAISED is a THIRD state, not a pending month: asking again will not "
      "help, so its reason is the statement's own and it is absent from `pl_pending`",
      "could not be read (" in BLOCK
      and 'str(v) == _mrev.BUDGET_SPENT' in BLOCK)
check("J22 `with_pl=false` is kept APART from a spent budget — \"you did not ask for it\" is not "
      "\"we ran out of time\", and a reader told the wrong one looks in the wrong place",
      "the profit and loss was not asked for on this run" in BLOCK)



# ── K. THE DOCUMENT BUILT OFF THE REQUEST (owner choice 2026-12-07) ──────────────────────────────
#
# Shown three ways to get a COMPLETE four-month PDF for a tenant whose books cost nearly a minute a
# month, the owner chose **"Build it in the background"**: *"You press Download, it is prepared and
# then delivered. Nothing is held up."* §J bounded the READ so the SCREEN can fill its columns one
# month at a time; a DOCUMENT needs the whole pack at once, so it is queued and a poller builds it.
#
# WHAT THIS SECTION FAILS THE BUILD FOR, each of which has a live defect behind it:
#   · the queue's decisions moving into the router (§19.18: a registry nobody dereferences);
#   · `BackgroundTasks`, which Starlette runs on the REQUEST'S OWN event loop — the whole point is
#     that nothing is waiting on an HTTP response;
#   · the stored pack being served on the strength of its KEY alone (a key is not a capability);
#   · the budget being switched off anywhere but the background build;
#   · the scope being left out of the key, or the queue growing a second table;
#   · the merge landing before migration 1152 and 500ing instead of degrading.
print("\n── K. the document built off the request (§COMMCALC-103.8) ──")

from datetime import datetime as _dt, timezone as _tz                       # noqa: E402

from app.modules.commcalc import month_review_build as mb                   # noqa: E402

_HERE = os.path.dirname(os.path.abspath(__file__))
_BSRC = open(os.path.join(_HERE, "app", "modules", "commcalc", "month_review_build.py")).read()
_MAIN = open(os.path.join(_HERE, "app", "main.py")).read()
_NOW_ISO = _dt.now(_tz.utc).isoformat()

check("K1 the queue has ONE home, and it is the pure module — the router holds no copy of what a "
      "job is, who may build it, or what the person is told",
      all(hasattr(mb, n) for n in ("job_key", "claimable", "build_order", "view", "is_fresh",
                                   "unavailable", "request_build", "claim", "finish", "fail")))
check("K2 ...and the router DEREFERENCES it rather than re-deriving any of that",
      "_mbuild.job_key(" in BLOCK and "_mbuild.view(" in BLOCK
      and "_mbuild.is_fresh(" in BLOCK and "_mbuild.request_build(" in BLOCK
      and "def job_key" not in BLOCK and "STALE_CLAIM_S" not in BLOCK)
check("K3 THE SCOPE IS IN THE KEY. A stored pack is a scoped document at rest, so two managers of "
      "one tenant must never meet on one key",
      mb.job_key(org_id="o", months=["2026-11"], markets=["NY"], stores=[])
      != mb.job_key(org_id="o", months=["2026-11"], markets=["NJ"], stores=[])
      and mb.job_key(org_id="a", months=["2026-11"], markets=[], stores=[])
      != mb.job_key(org_id="b", months=["2026-11"], markets=[], stores=[]))
check("K4 ...and the key is order-free and spelling-insensitive, or the SAME ask would be built "
      "(and paid for, at 267 seconds) twice",
      mb.job_key(org_id="o", months=["2026-10", "2026-11"], markets=["NY", "NJ"], stores=[])
      == mb.job_key(org_id="o", months=["2026-11", "2026-10"], markets=[" nj ", "Ny"], stores=[]))
check("K5 THE KEY IS NOT A CAPABILITY: the download re-resolves the asking caller's own bound and "
      "refuses a stored pack whose scope falls outside it, even though the key matched",
      "def _month_review_stored_pack(" in BLOCK and "caller_bound" in BLOCK
      and _re.search(r"bounded_markets\(caller_bound,", BLOCK) is not None)
check("K6 ...and the PDF door really goes through that check before it serves stored bytes",
      _re.search(r"_month_review_stored_pack\(client, org_id, scope,\s*caller_bound=covered\)",
                 BLOCK) is not None)
check("K7 THE POLLER IS A DAEMON THREAD, never `BackgroundTasks` — Starlette runs those on the "
      "request's own event loop, which is the very thing this feature exists to get off",
      "threading.Thread" in _BSRC and "daemon=True" in _BSRC
      # The name is only allowed where this file EXPLAINS why it is not used, so the check looks
      # for the import and the call rather than the word.
      and _re.search(r"import[^\n]*BackgroundTasks|BackgroundTasks\(", _BSRC) is None)
check("K8 ...and it can be switched off by configuration, the way `auto_calc`'s can",
      "MONTH_REVIEW_POLLER" in _BSRC)
check("K9 ...and it is started where every other poller in this app is started, so a deploy "
      "really runs it",
      "month_review_build" in _MAIN and "start_poller" in _MAIN)
check("K10 EXACTLY ONE PROCESS BUILDS A JOB: the claim is a conditional UPDATE on the row's own "
      "status, re-judged by the pure rule immediately before the write",
      '.eq("status", str(row.get("status")))' in _BSRC
      and "if not claimable(row" in _BSRC)
check("K11 ...and a claim that DIED is reclaimable, or a worker restart would leave somebody "
      "waiting for a document nobody is making",
      mb.claimable({"status": "building", "claimed_at": None}) is True
      and mb.claimable({"status": "queued"}) is True)
check("K12 ...while a claim that is still RUNNING is left alone — the slowest measured build is "
      "267s, so the stale window must be comfortably longer than a real one",
      mb.STALE_CLAIM_S > 267
      and mb.claimable({"status": "building", "claimed_at": _NOW_ISO}) is False)
check("K13 THE BUDGET IS OFF ONLY ON THE BACKGROUND PATH. `budget_s=None` means nothing is waiting "
      "on an HTTP response; on a request it would put the killed worker straight back",
      mr.may_start_another(elapsed_s=10_000.0, last_cost_s=5_000.0, budget_s=None) is True
      # ...and it is PASSED only there: the router may explain it in prose (every occurrence in
      # the block is inside a backquote) but may never hand it to the pack builder.
      and _re.search(r"budget_s=None[,)]", _BSRC) is not None
      and _re.search(r"[^`]budget_s=None[,)]", BLOCK) is None)
check("K14 ...and the poller builds EVERY month of the stored window, not the ones a budget would "
      "have reached",
      'pl_months=",".join(months)' in _BSRC)
check("K15 IT STORES THE PACK, NOT THE BYTES: rendering a finished pack is milliseconds and the "
      "statements are the whole cost, so a second download and a later format cost nothing",
      '"pack"' in _BSRC and "build_pack_pdf(" not in _BSRC)
check("K16 A FINISHED PACK GOES STALE. Figures move under it — an upload lands, a statement is "
      "corrected — and a document presented as today's must not be last week's",
      mb.FRESH_FOR_S > 0
      and mb.is_fresh({"status": "ready", "months": ["2026-11"], "pack": {"stores": []},
                       "built_at": "2020-01-01T00:00:00+00:00"}, months=["2026-11"]) is False)
check("K17 ...and the WINDOW is checked as well as the age: serving the wrong four months is the "
      "one failure a reader cannot detect from the document in their hand",
      mb.is_fresh({"status": "ready", "months": ["2026-10"], "pack": {"stores": []},
                   "built_at": _NOW_ISO}, months=["2026-11"]) is False
      and mb.is_fresh({"status": "ready", "months": ["2026-11"], "pack": {"stores": []},
                       "built_at": _NOW_ISO}, months=["2026-11"]) is True)
check("K18 A READY ROW WITH NO PACK IS A FAILURE, never a document — it is the one state that "
      "would hand the renderer nothing and call it ready",
      mb.view({"status": "ready", "pack": None})["state"] == "failed"
      and mb.view({"status": "ready", "pack": None})["ready"] is False)
check("K19 ...and STALE is kept APART from EMPTY on the status door, or that failure would be "
      "reported as 'nobody has asked yet' and hide for ever",
      'and bool(row.get("pack"))' in BLOCK)
check("K20 NOBODY HAS ASKED is not a failure: a screen must be able to tell it from a build that "
      "broke, because one says press the button and the other says press it again",
      mb.view(None)["state"] == "none" and mb.view(None)["ready"] is False)
check("K21 ASKING TWICE DOES NOT BUILD IT TWICE, which on the larger tenant is four minutes of a "
      "two-worker API",
      'in ("queued", "building")' in _BSRC and "existing = read_job(" in _BSRC)
check("K22 IT DEGRADES WHILE MIGRATION 1152 WAITS: every read and write here is wrapped and the "
      "sentence says so, because the merge lands before the owner applies the migration",
      "not switched on" in mb.unavailable() and _BSRC.count("except Exception") >= 6)
check("K23 ...and the live budgeted PDF is still served when there is no stored pack, so the "
      "download never DEPENDS on the queue being on",
      "stored = (" in BLOCK and "if stored" in BLOCK)
check("K24 THE QUEUE IS ONE TABLE, registered in migration 1152, and this module names no other",
      mb.TABLE == "month_review_pack_run"
      and set(_re.findall(r"\.table\((\w+)\)", _BSRC)) <= {"TABLE"})
_MIG = os.path.join(os.path.dirname(_HERE), "database", "migrations",
                    "1152_month_review_pack_run.sql")
_msrc = open(_MIG).read() if os.path.isfile(_MIG) else ""
check("K25 ...and that migration GRANTS what it creates (§CORE-13: from 2026-10-30 Supabase no "
      "longer grants a new table to the role the backend reaches it with) and carries its undo",
      "grant select, insert, update, delete" in _msrc.lower()
      and "service_role" in _msrc and "-- REVERT:" in _msrc
      and " anon" not in _msrc.lower())
check("K26 THE POLLER'S SCAN IS THE ONLY READ HERE THAT IS NOT ORG-SCOPED, for the reason "
      "`auto_calc`'s is not — there is no caller whose org could scope it — and every other "
      "function here takes an org_id",
      _re.search(r"def pending\(client, limit=\d+\)", _BSRC) is not None
      and all(f"def {fn}(client, org_id" in _BSRC
              for fn in ("read_job", "request_build", "claim", "finish", "fail")))
check("K27 ...and each job is then built with THE SCOPE THE REQUEST STORED, so nothing the poller "
      "does can widen what a document covers",
      'row.get("scope")' in _BSRC or '(row or {}).get("scope")' in _BSRC)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
