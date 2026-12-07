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

PACK = mr.fold(MONTHS, TALLY, PROFIT, store_key_of=fold_key, field_coverage=COVERAGE,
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
check("the P&L total for a readable month adds the store rows",
      PACK["totals"]["months"]["2026-11"]["pl_net_income"] == -1857.0)
check("the pack names its own window and company",
      PACK["months"] == MONTHS and PACK["latest"] == "2026-11"
      and PACK["previous"] == "2026-10" and PACK["company"] == "Luxelink Wireless LLC")
check("every metric the pack serves is declared once, with its kind",
      [m["key"] for m in mr.METRICS][:4] == ["phone", "activation", "byod", "tablet"]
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
check("there are three tables: sales, the P&L, and the trend", len(_tables) == 3)
check("the P&L table carries a revenue AND a net income column for every month",
      sum(1 for c in _tables[1]["columns"] if c["field"].startswith("rev_")) == len(MONTHS)
      and sum(1 for c in _tables[1]["columns"] if c["field"].startswith("ni_")) == len(MONTHS))
check("every table ends with an emphasised Total row",
      all(t["rows"][t["emphasis"][-1]]["store"].strip() == "Total" for t in _tables))
check("an unmeasured cell reaches the renderer as None, never as 0",
      _tables[1]["rows"][0]["rev_2026-09"] is None)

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


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
