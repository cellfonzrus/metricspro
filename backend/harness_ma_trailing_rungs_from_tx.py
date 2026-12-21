"""PROOF + LOCK — the trailing rungs the carrier ACTUALLY pays reach every surface that answers
"what did we receive, by month-of-life" (index §COMMCALC-139).

OWNER, 2026-12-20, reading the Commission Received report: *"as per teh report are we saying that we
are not receiving the m2-m6 for any of the stores and the rest of the commssioin we are receiving is
for only m1"*.

THE ANSWER, MEASURED LIVE BEFORE ANYTHING WAS BUILT (three months to November 2026, the MA/VidaPay-fed
tenant): no. The carrier pays the trailing rungs as CASH ROWS on `raw_ma_daily_tx`, with the rung
written into the product label — 24,963 such rows and $550,346.82 across eleven months. The report
showed **$6,486.26** of M2-M12 for that window, and the $6,486.26 was RIGHT for what it read: the
commission SHEET's `spiff_m2..m6` columns, which that carrier leaves blank (`spiff_m3`/`m5`/`m6` are
literally 0.00 every month). The carrier paid **$263,331.61**, and the P&L had already booked every
cent of it. The REPORT never asked.

THE CLASS, not the instance. Every fact needed to answer this already had exactly one home:
  • `commission_ledger.month_leg_of`              — which rung a product label states;
  • `ma_store_pnl.declared_spiff_order_types`     — the ORG's own word for a month-spiff row;
  • `ma_store_pnl.books_month_spiff_from`         — WHICH FEED states a given rung (mig 1087).
The P&L and the Gross Profit report dereference all three. Two surfaces did not ask any of them and
read the sheet's six columns instead — so this is not a new derivation, it is two callers learning to
read an answer that was already correct, through ONE shared reader
(`ma_store_money.group_spiffs` / `read_spiffs`).

WHAT THIS PROGRAM PROVES (A-E) AND LOCKS (L):
  A. The rung, the vocabulary and the feed choice all come from the one home — never a second parser.
  B. A rung is reported out of ONE feed: the sheet's column is suppressed exactly when the cash feed
     states that rung, so one rung can never be counted twice out of two lagged feeds.
  C. THE MEASURED GAP, reproduced as a regression: the sheet-only reading against the cash reading.
  D. Every tenant answers from its OWN declaration, and one tenant's vocabulary cannot be reached
     from another tenant's read (directive 2026-10-30). Nothing declared = nothing identified, said.
  E. What the data cannot answer is REPORTED: an unlabelled spiff row keeps its own rung and a
     residual order is not swept in as trailing commission.
  L. THE LOCK, with a negative control for every check: the build FAILS if a caller stops
     dereferencing the shared answer, if the carrier's words reappear in code as a literal or a
     default, or if a second rung parser appears.

DB-FREE. Run: PYTHONPATH=backend python3 backend/harness_ma_trailing_rungs_from_tx.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.account import ma_store_pnl as MSP                       # noqa: E402
from app.modules.commcalc import commission_ledger as CL                  # noqa: E402
from app.modules.commcalc import commission_legs as LEGS                  # noqa: E402
from app.modules.commcalc import commission_received as CR                # noqa: E402
from app.modules.commcalc import ma_store_money as MASM                   # noqa: E402

FAILS = []


def check(name, cond, why=""):
    if cond:
        print(f"  ok   {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name}{(' — ' + why) if why else ''}")


ROUTER = open(os.path.join(HERE, "app/modules/commcalc/router.py")).read()
RECEIVED = open(os.path.join(HERE, "app/modules/commcalc/commission_received.py")).read()
MASM_SRC = open(os.path.join(HERE, "app/modules/commcalc/ma_store_money.py")).read()
MSP_SRC = open(os.path.join(HERE, "app/modules/account/ma_store_pnl.py")).read()

COL = MASM.account_column("raw_ma_daily_tx")
PKEY = {"November 2026": "November 2026", "2026-11": "November 2026"}
INDEX = {"170075": "2414 W Cermak Rd", "170405": "4640-A W Diversey Ave"}

#: The MA-fed tenant's own declaration, as production holds it (measured 2026-12-20).
CASH_CFG = dict(MSP.default_config(), store_attribution=True,
                month_spiff_source=MSP.BASIS_RECEIVED,
                month_spiff_source_by_rung={"m1": MSP.BASIS_EARNED},
                spiff_order_types=["PostPaid Additional Spiff", "Retroactive Postpaid Spiff"])
#: A second tenant, on the same feed, with words of its own and nothing in common.
OTHER_CFG = dict(MSP.default_config(), store_attribution=True,
                 month_spiff_source=MSP.BASIS_RECEIVED,
                 spiff_order_types=["Loyalty Bonus Payout"])
#: A tenant that states every rung on the sheet — three of the four live orgs.
SHEET_CFG = dict(MSP.default_config(), store_attribution=True,
                 spiff_order_types=["PostPaid Additional Spiff"])


def row(account, order_type, product, retail):
    return {"period": "November 2026", COL: account, "order_type": order_type,
            "product_name": product, "retail_cost": retail, "merchant_discount": 0.0}


ROWS = [row("170075", "PostPaid Additional Spiff", "TBV MONTH 2 New Activation Commission", -100.0),
        row("170075", "PostPaid Additional Spiff", "TBV MONTH 3 New Activation SPF", -50.0),
        row("170405", "Retroactive Postpaid Spiff", "TBV MONTH 6 New Activation SPF", -25.0),
        row("170075", "PostPaid Additional Spiff",
            "Total Wireless 5G $55 New Activation Commission", -999.0),
        row("170075", "PostPaid Additional Spiff", "Premium Store Spiff", -40.0),
        row("170075", "Postpaid Residual Order", "Total Wireless Residual", -1000.0),
        row("170075", "Loyalty Bonus Payout", "TBV MONTH 4 Bonus", -77.0)]


def group(cfg=CASH_CFG, rows=None):
    return MASM.group_spiffs(rows if rows is not None else ROWS, PKEY,
                             MASM.store_of_index(INDEX), None, cfg)


def by_rung(rows):
    out = {}
    for r in rows:
        k = LEGS.ladder_key(r["rung"])
        out[k] = round(out.get(k, 0.0) + r["amount"], 2)
    return out


# ── A. ONE HOME FOR THE RUNG, THE VOCABULARY AND THE FEED ───────────────────────────────────────
print("\nA. the rung, the vocabulary and the feed come from the one home")
check("A1 the rung resolver is `commission_ledger.month_leg_of` itself",
      MSP.month_leg_of is CL.month_leg_of)
check("A2 'TBV MONTH 3 New Activation SPF' -> 3", CL.month_leg_of("TBV MONTH 3 New Activation SPF") == 3)
check("A3 an activation label with no token is still the first month",
      CL.month_leg_of("Total Wireless 5G $55 New Activation Commission") == 1)
check("A4 a label stating no month at all is None, never 1",
      CL.month_leg_of("Premium Store Spiff") is None)
check("A5 the rung key and its label are commission_legs'",
      LEGS.ladder_key(None) == LEGS.LADDER_UNKNOWN
      and LEGS.ladder_label(LEGS.LADDER_UNKNOWN) == LEGS.LADDER_UNKNOWN_LABEL)
check("A6 the trailing bucket is `bucket_for_leg`'s answer, not a month count",
      LEGS.bucket_for_leg(2) == LEGS.TRAILING and LEGS.bucket_for_leg(13) == LEGS.TRAILING
      and LEGS.bucket_for_leg(1) == LEGS.M1)
check("A7 group_spiffs reads the trailing rungs off the cash feed",
      by_rung(group()) == {"2": 100.0, "3": 50.0, "6": 25.0, LEGS.LADDER_UNKNOWN: 40.0},
      repr(by_rung(group())))
check("A8 the account column is dereferenced, not spelled",
      COL and f'"{COL}"' not in MASM_SRC.split("def group_spiffs")[1].split("def sheet_states")[0])

# ── B. A RUNG IS REPORTED OUT OF ONE FEED ───────────────────────────────────────────────────────
print("\nB. one rung, one feed (mig 1087's no-double-count invariant, from both sides)")
check("B1 a rung this org states on the SHEET books nothing on the cash side",
      "1" not in by_rung(group()))
check("B2 with no per-rung map every rung comes off the cash feed",
      by_rung(group(dict(CASH_CFG, month_spiff_source_by_rung={})))["1"] == 999.0)
_sheet = MASM.sheet_states_rung(CASH_CFG)
check("B3 `sheet_states_rung` is `books_month_spiff_from` asked from the sheet's side",
      _sheet(1) is True and _sheet(2) is False and _sheet(None) is False)
_kept, _dropped = CR.ma_sheet_components(
    ["device_margin", "rebate", "fees_margin", "spiff_m1", "spiff_m2", "spiff_m3", "spiff_m4",
     "spiff_m5", "spiff_m6"], LEGS.default_classifier(), _sheet)
check("B4 exactly the cash-stated spiff columns are dropped from the sheet fold",
      set(_dropped) == {"spiff_m2", "spiff_m3", "spiff_m4", "spiff_m5", "spiff_m6"}, repr(_dropped))
check("B5 a column that is no rung at all is NEVER dropped",
      {"device_margin", "rebate", "fees_margin", "spiff_m1"} <= set(_kept))
check("B6 a caller that asks nothing keeps every column (byte-identical to before)",
      CR.ma_sheet_components(["spiff_m2"], LEGS.default_classifier(), None) == (["spiff_m2"], []))
check("B7 a sheet tenant keeps every rung",
      CR.ma_sheet_components(["spiff_m2"], LEGS.default_classifier(),
                             MASM.sheet_states_rung(SHEET_CFG)) == (["spiff_m2"], []))
check("B8 exactly one feed answers for any rung this org states",
      all((MSP.books_month_spiff_from(MSP.BASIS_EARNED, CASH_CFG, n)
           != MSP.books_month_spiff_from(MSP.BASIS_RECEIVED, CASH_CFG, n))
          for n in (1, 2, 3, 6, 13, None)))

# ── C. THE MEASURED GAP, AS A REGRESSION ────────────────────────────────────────────────────────
print("\nC. the measured gap (live, three months to November 2026)")
COMPONENTS = ["device_margin", "consumer_margin", "consumer_financing", "rebate", "wallet_funding",
              "fees_margin", "spiff_m1", "spiff_m2", "spiff_m3", "spiff_m4", "spiff_m5", "spiff_m6"]
#: The sheet, as the carrier files it — three months, summed. This IS the $6,486.26.
SHEET_ROWS = [{"period": "November 2026", "store": "2414 W Cermak Rd", "n": 3636,
               "spiff_m1": -69025.32, "spiff_m2": -2913.25, "spiff_m3": 0.0,
               "spiff_m4": -3573.01, "spiff_m5": 0.0, "spiff_m6": 0.0}]
#: The cash rows, as the carrier pays them — the figure the P&L already books.
CASH_ROWS = [{"period": "November 2026", "store": "2414 W Cermak Rd", "rung": n, "amount": a,
              "n": 1}
             for n, a in ((2, 66603.89), (3, 55979.88), (4, 56488.65), (5, 42206.44),
                          (6, 38852.75), (None, 3200.00))]


def breakout(**kw):
    return CR.build_breakout(["November 2026"], LEGS.default_classifier(), components=COMPONENTS,
                             period_key=PKEY, **kw)


def group_total(out, key, g=CR.G_COMMISSION):
    return next((x[key] for x in out["groups"] if x["group"] == g), 0.0)


_before = breakout(ma_rows=SHEET_ROWS)
_after = breakout(ma_rows=SHEET_ROWS, ma_spiff_rows=CASH_ROWS, sheet_states_rung=_sheet)
check("C1 the sheet-only reading is the $6,486.26 the owner was shown",
      group_total(_before, "m2_12") == 6486.26, str(group_total(_before, "m2_12")))
check("C2 the carrier's own trailing rungs are $260,131.61",
      group_total(_after, "m2_12") == 260131.61, str(group_total(_after, "m2_12")))
check("C3 the first month does not move and still comes off the sheet",
      group_total(_before, "m1") == group_total(_after, "m1") == 69025.32)
check("C4 the sheet's own M2/M4 are suppressed, so no rung is counted twice",
      next(s for s in _after["streams"] if s["key"] == "comm_ma")["m2_12"] == 0.0)
check("C5 the group total is the first month plus the rungs plus what names no month",
      group_total(_after, "total") == round(69025.32 + 260131.61 + 3200.00, 2),
      str(group_total(_after, "total")))
check("C6 every stream's ladder re-sums to its own total", _after["identity_ok"], repr(_after["identity"]))
check("C7 the cash stream is IN the commission total and named as its own stream",
      CR.STREAMS["comm_ma_tx"]["in_total"] is True
      and CR.STREAMS["comm_ma_tx"]["group"] == CR.G_COMMISSION
      and "comm_ma_tx" in CR.STREAM_ORDER)
_axis = CR.build_breakout(["November 2026"], LEGS.default_classifier(), components=COMPONENTS,
                          period_key=PKEY, ma_spiff_rows=CASH_ROWS, by_store=True,
                          sheet_states_rung=_sheet)
check("C8 the store axis carries the cash rungs",
      _axis["by_store_series"][CR.G_COMMISSION][0]["by_store"]["2414 W Cermak Rd"]["ladder"]["2"]
      == 66603.89)

# ── D. EVERY TENANT ANSWERS FROM ITS OWN DECLARATION ────────────────────────────────────────────
print("\nD. every tenant answers from its OWN declaration (directive 2026-10-30)")
check("D1 the house default is no carrier's words",
      MSP.declared_spiff_order_types(MSP.default_config()) == frozenset())
check("D2 a tenant with other words identifies nothing in the first tenant's rows",
      by_rung(group(OTHER_CFG)) == {"4": 77.0}, repr(by_rung(group(OTHER_CFG))))
check("D3 and the first tenant does not read the second's family",
      "4" not in by_rung(group(CASH_CFG)))
check("D4 the family match is case-insensitive, like the classifier it narrows for",
      by_rung(group(CASH_CFG, [row("170075", "postpaid ADDITIONAL spiff", "TBV MONTH 2 x", -3.0)]))
      == {"2": 3.0})
check("D5 nothing declared means nothing identified",
      group(dict(CASH_CFG, spiff_order_types=[])) == [])
_note = MSP.spiff_vocabulary_note(dict(CASH_CFG, spiff_order_types=[]))
check("D6 ...and the surface SAYS SO, naming the declaration that would fix it",
      bool(_note) and "pl_ma_spiff_order_types" in _note)
check("D7 a tenant off the cash feed is told nothing it does not need",
      MSP.spiff_vocabulary_note(dict(SHEET_CFG, spiff_order_types=[])) is None)
check("D8 a tenant on the cash feed WITH words is told nothing either",
      MSP.spiff_vocabulary_note(CASH_CFG) is None)
check("D9 the declaration is read whole, trimmed and deduplicated",
      MSP.declared_spiff_order_types({"spiff_order_types": [" A ", "a", ""]}) == frozenset({"a"}))

# ── E. WHAT THE DATA CANNOT ANSWER IS REPORTED, NEVER SWEPT IN ──────────────────────────────────
print("\nE. what the data cannot answer is reported")
check("E1 an unlabelled spiff row keeps its own rung",
      by_rung(group())[LEGS.LADDER_UNKNOWN] == 40.0)
check("E2 ...and lands in Unsplit, never in the first month",
      next(s for s in _after["streams"] if s["key"] == "comm_ma_tx")["unsplit"] == 3200.0
      and next(s for s in _after["streams"] if s["key"] == "comm_ma_tx")["m1"] == 0.0)
check("E3 a residual order is not trailing commission",
      all(abs(r["amount"]) != 1000.0 for r in group()))
check("E4 an account the org's index cannot name keeps the honest miss key",
      [(r["store"], r["rung"]) for r in
       group(rows=[row("999999", "PostPaid Additional Spiff", "TBV MONTH 4 x", -5.0)])]
      == [(MASM.MISS_KEY, 4)])
check("E5 the index is REQUIRED — no index means nothing is identified, not another answer",
      [r["store"] for r in MASM.group_spiffs(
          [row("170075", "PostPaid Additional Spiff", "TBV MONTH 2 x", -1.0)], PKEY,
          MASM.store_of_index(None), None, CASH_CFG)] == [MASM.MISS_KEY])
check("E7 a declared family is ALLOW-LISTED before it reaches a filter expression — never escaped",
      set("PostPaid Additional Spiff") <= MASM.SAFE_FILTER_CHARS
      and not set('x","y') <= MASM.SAFE_FILTER_CHARS
      and not set("a&select=*") <= MASM.SAFE_FILTER_CHARS
      and not set("a(b)") <= MASM.SAFE_FILTER_CHARS
      and not set("a\nb") <= MASM.SAFE_FILTER_CHARS)
check("E8 ...and refusing to narrow is the control: the read is composed only from those characters",
      re.search(r"all\(set\(t\) <= SAFE_FILTER_CHARS for t in _want\)", MASM_SRC) is not None,
      "a family holding anything else is honoured by reading the whole feed, never by escaping")
check("E6 the cell fold keeps the row count exact",
      [(r["rung"], r["amount"], r["n"]) for r in group(
          rows=[row("170075", "PostPaid Additional Spiff", "TBV MONTH 2 x", -7.0)] * 3)]
      == [(2, 21.0, 3)])

# ── L. THE LOCK ─────────────────────────────────────────────────────────────────────────────────
print("\nL. the lock (each with its negative control)")

#: The carrier's own product wording. It is DATA — a `commission_org_config` row and the migration
#: that seeds the column — and it may not appear as a literal in the code that reads it. Spelled
#: here, in the lock, because a lock whose needle is removed passes vacuously.
CARRIER_WORDS = ("PostPaid Additional Spiff", "Retroactive Postpaid Spiff", "TBV MONTH")
#: WHERE those words are allowed to appear, each with the reason. Explicit, and asserted non-stale.
WORD_ALLOWLIST = {
    "harness_ma_trailing_rungs_from_tx.py": "this lock's own needle — removing it removes the control",
    # A SEED OF PROPOSALS, not a rule. `ma_product_class.DEFAULT_PROPOSALS` is the owner's own sample
    # of real distinct product names, every row landing `status='proposed'` for a human to confirm;
    # nothing classifies by it and no money reads it. It answers "what might this product be",
    # which is a different question from "which month-of-life rung is this", and it predates this
    # change. NAMED with its reason rather than silently skipped.
    "ma_product_class.py": "a seed of PROPOSALS a human confirms, not a classification rule",
}
_mods = []
for _root, _dirs, _files in os.walk(os.path.join(HERE, "app")):
    for _fn in sorted(_files):
        if _fn.endswith(".py"):
            _mods.append(os.path.join(_root, _fn))


def _value_strings(path):
    """Every string CONSTANT a module evaluates, minus its docstrings. PROSE may quote the carrier
    to explain a measurement — that is how the measurement stays readable — and a VALUE may not,
    because a value is what the code compares against. `ast` is the only way to tell the two apart
    reliably: a docstring is a string statement, a literal is anything else."""
    import ast
    tree = ast.parse(open(path).read())
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                docs.add(id(body[0].value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


_offenders = []
for _path in _mods:
    if os.path.basename(_path) in WORD_ALLOWLIST:
        continue
    for _v in _value_strings(_path):
        for _w in CARRIER_WORDS:
            if _w.lower() in _v.lower():
                _offenders.append((os.path.relpath(_path, HERE), _w))
check("L1 the carrier's words appear in NO application string VALUE (prose may explain them)",
      not _offenders, repr(sorted(set(_offenders))))
check("L1-neg the sweep can go red (it finds the needle in a value, not in prose)",
      any(_w.lower() in _v.lower()
          for _v in _value_strings(os.path.join(HERE, "harness_ma_trailing_rungs_from_tx.py"))
          for _w in CARRIER_WORDS))
_allow_paths = {os.path.basename(m): m for m in _mods}
_allow_paths["harness_ma_trailing_rungs_from_tx.py"] = os.path.join(
    HERE, "harness_ma_trailing_rungs_from_tx.py")
check("L2 the allowlist is not stale — every entry exists and still holds those words",
      all(_f in _allow_paths
          and any(_w.lower() in open(_allow_paths[_f]).read().lower() for _w in CARRIER_WORDS)
          for _f in WORD_ALLOWLIST),
      repr([_f for _f in WORD_ALLOWLIST if _f not in _allow_paths]))

check("L3 no module defaults the spiff vocabulary to a carrier's words",
      not re.search(r"_SPIFF_ORDER_TYPES_DEFAULT\s*=\s*\(\s*['\"]", MSP_SRC),
      "the one place a house default is BANNED is a vocabulary a tenant declares")
check("L3-neg the pattern it forbids is the one that used to be there",
      bool(re.search(r"_SPIFF_ORDER_TYPES_DEFAULT\s*=\s*\(\s*['\"]",
                     '_SPIFF_ORDER_TYPES_DEFAULT = ("PostPaid Additional Spiff",)')))

# READING the vocabulary (`cfg["spiff_order_types"]` / `cfg.get(...)`) is what must go through the
# one home. NAMING the column — a comment, a config-comparison spec, a settings form — is not a read
# and is not an offence, which is the distinction a useful lock has to make.
_vocab_readers = []
for _m in _mods:
    _src_m = open(_m).read()
    if re.search(r"""(get\(\s*["']spiff_order_types["']|\[\s*["']spiff_order_types["']\s*\])""",
                 _src_m) and "def declared_spiff_order_types" not in _src_m \
            and "declared_spiff_order_types(" not in _src_m:
        _vocab_readers.append(os.path.relpath(_m, HERE))
check("L4 every READER of the spiff vocabulary dereferences the one home",
      not _vocab_readers, repr(_vocab_readers))
check("L4-neg the sweep recognises a read, and the one home answers it",
      bool(re.search(r"""get\(\s*["']spiff_order_types["']""", 'cfg.get("spiff_order_types")'))
      and MSP.declared_spiff_order_types({"spiff_order_types": ["x"]}) == frozenset({"x"}))

#: The ONE home for the month token, and the ONE declared sibling. `discrepancy_engine` has parsed
#: the ePay payment-type token since the first commission build — `commission_legs`' own docstring
#: names it — and it answers about an ePay PAYMENT TYPE, not about a master-agent product label, so
#: it is not a second copy of this rung question. Named, with its reason, rather than silently
#: skipped; the staleness of the excuse is asserted below.
_PARSER_EXCUSED = {"commission_ledger.py": "the one home for the month token",
                   "discrepancy_engine.py": "the ePay payment-type token, predating this question "
                                            "and named in commission_legs' own docstring"}
_second_parsers = []
for _path in _mods:
    _src = open(_path).read()
    if os.path.basename(_path) in _PARSER_EXCUSED:
        continue
    # A rung sliced back out of a detail string, or a private MONTH-token regex. Either is the
    # second derivation §COMMCALC-15 forbids by name.
    if re.search(r"""re\.(search|match|compile)\(\s*r?['"][^'"]*MONTH\s*\\?s?\*?\\?\(?\\?d""",
                 _src, re.I):
        _second_parsers.append(os.path.relpath(_path, HERE))
    if re.search(r"""int\(\s*d\[1:\]\s*\)|detail\[1:\]\.isdigit\(\)""", _src):
        _second_parsers.append(os.path.relpath(_path, HERE))
check("L5 no second rung parser, and no rung sliced back out of an 'M<n>' label",
      not _second_parsers, repr(_second_parsers))
check("L5-excuse the excused siblings really still hold such a parser (non-stale)",
      all(re.search(r"""re\.(search|match|compile)\(\s*r?['\"][^'\"]*MONTH""",
                    open(os.path.join(HERE, "app/modules/commcalc", _f)).read(), re.I)
          for _f in _PARSER_EXCUSED))
check("L5-neg the sweep recognises the shape this change deleted",
      bool(re.search(r"""int\(\s*d\[1:\]\s*\)""", 'month = int(d[1:]) if x else None')))

check("L6 the received ladder takes the rung from the booking's own lockstep out-parameter",
      "legs=legs" in MSP_SRC.split("def ma_received_month_ladder")[1].split("def gp_carrier_income")[0])
check("L6-neg ...and the function under test is really the one checked",
      "def ma_received_month_ladder" in MSP_SRC)

_fold = [os.path.relpath(m, HERE) for m in _mods
         if re.search(r"def group_spiffs\(", open(m).read())
         and os.path.basename(m) != "ma_store_money.py"]
check("L7 the (period, store, rung) fold exists in exactly ONE module", not _fold, repr(_fold))
check("L7-neg the one module really holds it", "def group_spiffs(" in MASM_SRC)

check("L8 BOTH surfaces dereference the shared reader — neither keeps a copy",
      ROUTER.count("_ma_spiff_cash_rows(") == 3                     # one def + two callers
      and ROUTER.count("_ma_store_money.read_spiffs(") == 1,        # read in exactly one place
      "one resolver, called by the breakout and by the leg trend")
check("L8-neg the resolver is defined where the lock looks", "\ndef _ma_spiff_cash_rows(" in ROUTER)

check("L9 the report's cash stream is accumulated by the shared pure folder, not in the router",
      "def add_ma_spiff_rows(" in RECEIVED and "add_ma_spiff_rows(" in RECEIVED
      and "accs[\"comm_ma_tx\"]" in RECEIVED and "comm_ma_tx" not in ROUTER)
check("L9-neg the stream key really exists", "comm_ma_tx" in RECEIVED)

check("L10 no month COUNT bounds the rungs anywhere in this path",
      not re.search(r"range\(\s*1\s*,\s*(7|13)\s*\)", MASM_SRC + RECEIVED),
      "an M7 must be a column the day it arrives")
check("L10-neg the sweep recognises the bound it forbids",
      bool(re.search(r"range\(\s*1\s*,\s*(7|13)\s*\)", "for n in range(1, 7):")))

# ── SIBLINGS: named and answered, never silently skipped ────────────────────────────────────────
# Every other surface that answers "what did we receive, by month-of-life", measured 2026-12-20:
#   • account/coa.py + ma_store_pnl.split_leg_bookings (the P&L's M2-M12 trailing line) — ALREADY
#     CORRECT: it books `ma_tx_bookings`, which is the very classifier this reader now asks. The
#     live trailing figure did not move by one cent (measured through gp_carrier_income).
#   • the Gross Profit "Commission by month-of-life" card (`gp_carrier_income`) — ALREADY CORRECT,
#     same reason, same measurement.
#   • /commcalc/commission-received-breakout and /commission-leg-trend (+ its per-store pivot) —
#     the two that were WRONG, fixed here, both through the one reader.
#   • prospect_eval.commission_leg_store_months — ALREADY reads `ma_received_month_ladder`, so it
#     already answered; it is IMPROVED by L6 (the rung is the booking's own now).
#   • /commcalc/carrier-vs-pay — EXCUSED: it answers carrier-earned vs employee-paid per REP and
#     carries no month-of-life rung at all, so there is no rung for it to get wrong.
SIBLINGS = {
    "app/modules/account/coa.py": "ma_tx_bookings",
    "app/modules/account/ma_store_pnl.py": "books_month_spiff_from",
    "app/modules/commcalc/prospect_eval.py": "ma_received_month_ladder",
}
check("S1 every sibling that answers this question still dereferences the shared answer",
      all(needle in open(os.path.join(HERE, f)).read() for f, needle in SIBLINGS.items()),
      repr({f: needle for f, needle in SIBLINGS.items()
            if needle not in open(os.path.join(HERE, f)).read()}))

print()
if FAILS:
    print("FAILED (%d): %s" % (len(FAILS), "; ".join(FAILS)))
    sys.exit(1)
print("OK — the trailing rungs the carrier pays reach the report, each rung out of exactly one "
      "feed, on every tenant's own declared vocabulary.")
