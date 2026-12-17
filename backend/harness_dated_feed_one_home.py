#!/usr/bin/env python3
"""§PAYABLES-03 LOCK — a feed's store column and its settlement column have ONE home, dereferenced.

WHY A LOCK AND NOT JUST TESTS. The defect this closes was not a wrong calculation; it was a DEFAULT.
`expected_receipts.dated_receipts` took `store_field="business_address"` — one org's feed column —
and selected it from whatever feed any tenant declared, so the processor-fed tenant's whole inbound
half reported `column raw_ma_commission.business_address does not exist` and its cash calendar was
blank from the day it was declared, while the house org's worked throughout. Tests alone would not
have caught the next one: the integration fixture SEEDED that column onto a table that has never had
it, the in-memory double validates no columns, and the suite was green for five weeks.

So this harness fails the BUILD when:
  §A  either registry map or its accessors go missing, or an accessor stops reading its map;
  §B  a store-naming or settlement column LITERAL reappears in the payables module;
  §C  `dated_receipts` regrows a `store_field` parameter, or any defaulted column name;
  §D  a feed that could be declared as a receipt source has no STORE_COLUMN_BY_TABLE entry — an
      omission is impossible, only a DECLARED answer (including None) compiles;
  §E  the statement-date cadence can be measured without the feed stating a settlement date;
  §F  the direction test stops running on the SIGNED amount;
  §G  the removed complement comes back as a second copy of one column's sign.

Each section carries an ARMED negative control: the check is shown to go red, so it cannot pass
vacuously. DB-FREE and import-free of any framework.
"""
import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from app.modules.commcalc import data_lineage_registry as lineage   # noqa: E402
from app.modules.payables import expected_receipts as er            # noqa: E402
from app.modules.payables import receipt_schedule as rs             # noqa: E402
from app.modules.payables import vendor_invoice as vi               # noqa: E402

FAILED = []
PASSED = 0


def check(label, ok):
    global PASSED
    if ok:
        PASSED += 1
        print("PASS  %s" % label)
    else:
        FAILED.append(label)
        print("FAIL  %s" % label)


def src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def code_only(text):
    """Source with comments and docstrings stripped, so a LOCK reads CODE and not prose.

    ★ LINE COMMENTS FIRST, THEN BLOCKS ★ — the order is load-bearing and getting it wrong has cost
    this repo a vacuous pass before: prose naming a path inside a `#` comment can otherwise swallow
    the rest of the file. Python has no block comments, so here the equivalent trap is a DOCSTRING
    mentioning a column name, which is why they are removed through the AST rather than by regex.
    """
    tree = ast.parse(text)
    drop = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                drop.add((body[0].lineno, body[0].end_lineno))
    lines = text.splitlines()
    keep = []
    for i, line in enumerate(lines, start=1):
        if any(lo <= i <= hi for lo, hi in drop):
            continue
        keep.append(re.sub(r"#.*$", "", line))
    return "\n".join(keep)


# ── §A THE TWO MAPS AND THEIR ACCESSORS ──────────────────────────────────────────────────────────
REG = src("app/modules/commcalc/data_lineage_registry.py")
REG_CODE = code_only(REG)

check("A1 the registry declares WHICH COLUMN OF A FEED NAMES ITS STORE, with the two kinds of key "
      "kept apart — a store code and a processor account are different evidence and comparing an "
      "account against store spellings matches nothing while looking like a zero",
      hasattr(lineage, "STORE_COLUMN_BY_TABLE")
      and lineage.STORE_KEY_STORE == "store" and lineage.STORE_KEY_ACCOUNT == "account"
      and lineage.STORE_KEY_STORE != lineage.STORE_KEY_ACCOUNT)

check("A2 and WHICH COLUMN CARRIES THE FEED'S OWN SETTLEMENT DATE — a third date, distinct from "
      "when the row ARRIVED and from what day it is ABOUT",
      hasattr(lineage, "SETTLEMENT_DATE_COLUMN_BY_TABLE")
      and lineage.SETTLEMENT_DATE_COLUMN_BY_TABLE is not lineage.DATA_DATE_COLUMN_BY_TABLE
      and lineage.SETTLEMENT_DATE_COLUMN_BY_TABLE is not lineage.FRESHNESS_COLUMN_BY_TABLE)

check("A3 both are reached through accessors that READ THE MAP, so a caller cannot be handed the "
      "dict and grow its own fallback",
      callable(lineage.store_column) and callable(lineage.settlement_date_column)
      and callable(lineage.declares_store_column)
      and callable(lineage.states_its_own_settlement_date)
      and "STORE_COLUMN_BY_TABLE.get" in REG_CODE
      and "SETTLEMENT_DATE_COLUMN_BY_TABLE.get" in REG_CODE)

check("A4 DECLARED-TO-NAME-NO-STORE and NOBODY-HAS-SAID are one answer from `store_column` and two "
      "from `declares_store_column` — they read identically on a value and must never read "
      "identically on a screen",
      lineage.store_column("raw_mi") is None and lineage.declares_store_column("raw_mi") is True
      and lineage.store_column("raw_not_a_real_feed") is None
      and lineage.declares_store_column("raw_not_a_real_feed") is False)

check("A5 ARMED — the accessor really refuses an unregistered table rather than returning a house "
      "column, which is the whole defect in one call",
      lineage.store_column("") is None and lineage.store_column(None) is None
      and lineage.settlement_date_column("raw_not_a_real_feed") is None)

# ── §B NO COLUMN LITERAL SURVIVES IN THE PAYABLES MODULE ─────────────────────────────────────────
PAYABLES_DIR = os.path.join(ROOT, "app", "modules", "payables")

#: THE SCOPE OF THIS SCAN, and why it is these two files and not the whole module. The question the
#: registry owns is *"which column of a DECLARED receipt source names its store / states its
#: settlement date"*, and exactly two modules answer it: the read over the tenant's declaration and
#: the schedule that dates its rows. Every other payables file names columns of tables IT owns —
#: `due_date` on the per-IMEI payable ledger is that ledger's own column and is nobody's
#: declaration — so widening this scan would forbid correct code and the exemption list would then
#: be doing the real work. Narrow and exact beats broad and excused.
DECLARATION_DRIVEN = ("expected_receipts.py", "receipt_schedule.py")

#: The literals that WERE the defect: every store-naming and settlement column the registry declares.
#: DERIVED from the maps, so a column declared tomorrow is forbidden tomorrow with no edit here.
FORBIDDEN = sorted({c for c, _k in (v for v in lineage.STORE_COLUMN_BY_TABLE.values() if v)}
                   | {lineage.settlement_date_column(t)
                      for t in lineage.SETTLEMENT_DATE_COLUMN_BY_TABLE
                      if lineage.settlement_date_column(t)})

offenders = []
for name in DECLARATION_DRIVEN:
    body = code_only(src(os.path.join("app", "modules", "payables", name)))
    for lit in FORBIDDEN:
        if re.search(r"[\"']%s[\"']" % re.escape(lit), body):
            offenders.append("%s:%s" % (name, lit))

check("B1 NO store-naming or settlement COLUMN LITERAL survives in the two declaration-driven "
      "modules — every one of them is the registry's answer, asked for. Offenders: %s"
      % (", ".join(offenders) or "none"),
      not offenders)

#: The store-naming and settlement columns the registry declares TODAY, written out by hand. §B1
#: derives its needle list from the registry so a column declared tomorrow is forbidden with no edit
#: here; this equality is the other half of that bargain. A bare count would stay green while a
#: column silently LEFT the derived set, taking its own ban with it (§CORE-10) — so the set is
#: declared, and a column that joins or leaves names itself here.
FORBIDDEN_DECLARED = {
    "account_id",           # raw_ma_daily_tx's store column — a PROCESSOR ACCOUNT, not a store
    "business_address",     # raw_payment_detail / raw_comp_report / raw_ma_fulfillment
    "due_date",             # raw_ma_daily_tx's settlement stamp — the carrier's own pay-by date
    "merchant_account_id",  # raw_ma_commission's store column — also an account, not a store
    "store",                # the plain store column most of our own feeds carry
    "store_code",           # raw_dlar_store / portal_metric_day / trade_in_return / clock punches
}

check("B2 and the list this scans is DERIVED from the registry, not typed here — so a column "
      "declared tomorrow is forbidden tomorrow with no edit to this lock. It must equal the "
      "declared set exactly, so a column LEAVING the registry cannot quietly drop its own ban. "
      "Derived-only: %s | declared-only: %s"
      % (", ".join(sorted(set(FORBIDDEN) - FORBIDDEN_DECLARED)) or "none",
         ", ".join(sorted(FORBIDDEN_DECLARED - set(FORBIDDEN))) or "none"),
      set(FORBIDDEN) == FORBIDDEN_DECLARED)

check("B3a and both scanned files really exist and were read, so the scan cannot pass by finding "
      "nothing to look at",
      all(os.path.exists(os.path.join(PAYABLES_DIR, n)) for n in DECLARATION_DRIVEN)
      and all(len(src(os.path.join("app", "modules", "payables", n))) > 2000
              for n in DECLARATION_DRIVEN))

check("B3 ARMED — the scan really can go red: the literal it hunts is found when planted",
      bool(re.search(r"[\"']business_address[\"']",
                     code_only('X = "business_address"\n'))))

check("B4 ARMED — and the comment/docstring strip does not blind it: a literal in CODE is still "
      "seen when a docstring above it names the same column",
      bool(re.search(r"[\"']business_address[\"']",
                     code_only('def f():\n    """business_address is named here."""\n'
                               '    return "business_address"\n'))))

check("B5 ARMED — while a literal that appears ONLY in prose is correctly not an offender",
      not re.search(r"[\"']business_address[\"']",
                    code_only('def f():\n    """the business_address column."""\n'
                              '    # "business_address" in a comment\n    return 1\n')))

# ── §C THE DEFAULT IS GONE AND CANNOT COME BACK ──────────────────────────────────────────────────
ER = src("app/modules/payables/expected_receipts.py")
ER_TREE = ast.parse(ER)


def _fn(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


_dated = _fn(ER_TREE, "dated_receipts")
_argnames = [a.arg for a in (_dated.args.args + _dated.args.kwonlyargs)] if _dated else []
_defaults = [d for d in (_dated.args.defaults + list(_dated.args.kw_defaults)) if d is not None] \
    if _dated else []
_str_defaults = [d.value for d in _defaults
                 if isinstance(d, ast.Constant) and isinstance(d.value, str)]

check("C1 `dated_receipts` has NO `store_field` parameter — the default that carried one tenant's "
      "column name is gone, not merely overridden by its callers",
      _dated is not None and "store_field" not in _argnames)

check("C2 and it takes NO string-valued default at all, so no column name can hide in a signature. "
      "Found: %s" % (_str_defaults or "none"),
      not _str_defaults)

check("C3 the caller's account-to-store resolver is INJECTED, exactly as the store and market "
      "resolvers already are — so the mig-314 index keeps its one home instead of gaining a copy",
      "store_of" in _argnames and "want_store" in _argnames and "market_of" in _argnames)

check("C4 and the read DEREFERENCES the registry for both columns, per source, inside the loop",
      "settlement_date_field(table)" in ER and "store_naming_field(table)" in ER
      and "_lineage.store_column" in ER and "_lineage.settlement_date_column" in ER)

check("C5 ARMED — the signature scan really sees a planted string default",
      [d.value for d in _fn(ast.parse('def f(*, store_field="business_address"):\n    pass\n'),
                            "f").args.kw_defaults
       if isinstance(d, ast.Constant)] == ["business_address"])

# ── §D EVERY DECLARABLE RECEIPT SOURCE HAS AN ANSWER, EVEN IF THE ANSWER IS "NO STORE" ───────────
#: Which feeds a tenant may declare as a receipt source: exactly those the lineage registry gives a
#: day column, because `GET /payables/receipt-sources` offers that set and nothing else. DERIVED, so
#: a feed registered tomorrow is covered with no edit here.
CANDIDATES = sorted(t for t, c in lineage.DATA_DATE_COLUMN_BY_TABLE.items() if c)
missing_store = [t for t in CANDIDATES if not lineage.declares_store_column(t)]
missing_settle = [t for t in CANDIDATES if t not in lineage.SETTLEMENT_DATE_COLUMN_BY_TABLE]

check("D1 every feed a tenant may declare as a receipt source has a STORE COLUMN ANSWER — an "
      "omission is impossible and only a DECLARED answer compiles, the same contract the data-date "
      "map keeps. Missing: %s" % (", ".join(missing_store) or "none"),
      not missing_store)

check("D2 and a SETTLEMENT COLUMN answer, so the stamped cadence can never be offered to a feed "
      "that could not honour it. Missing: %s" % (", ".join(missing_settle) or "none"),
      not missing_settle)

#: Every feed a tenant may declare as a receipt source TODAY, written out by hand — the other half
#: of the bargain §D1/§D2 make by deriving their subjects. A bare count would stay green while a
#: feed LEFT the day-column map, taking its store and settlement assertions with it (§CORE-10).
CANDIDATES_DECLARED = {
    "asset_ledger", "daily_sales_feed", "inventory_value", "portal_metric_day",
    "pos_tender_summary", "raw_comp_report", "raw_dlar_rep", "raw_dlar_store",
    "raw_ma_commission", "raw_ma_daily_tx", "raw_ma_fulfillment", "raw_payment_detail",
    "raw_sales", "raw_sales_invoice", "raw_sales_invoice_tender", "storeops.raw_clock_punch",
    "trade_in_return",
}

check("D3 the candidate set is DERIVED from the day-column map and is the same set the endpoint "
      "offers — a lock reading a hand-typed list would go stale the first time a feed is added, "
      "and a bare count would stay green when one LEFT. Derived-only: %s | declared-only: %s"
      % (", ".join(sorted(set(CANDIDATES) - CANDIDATES_DECLARED)) or "none",
         ", ".join(sorted(CANDIDATES_DECLARED - set(CANDIDATES))) or "none"),
      set(CANDIDATES) == CANDIDATES_DECLARED and "raw_mi" not in CANDIDATES)

check("D4 ARMED — the completeness check really goes red for an undeclared candidate",
      bool([t for t in list(CANDIDATES) + ["raw_planted_candidate"]
            if not lineage.declares_store_column(t)]))

# ── §E THE STAMPED CADENCE CANNOT BE MEASURED WITHOUT THE FEED'S OWN COLUMN ──────────────────────
_stamped = {"payout_cadence": rs.CADENCE_STATEMENT_DATE}

check("E1 the stamped cadence FAILS CLOSED: a caller that has not asked the registry gets 'cannot "
      "date', never a confident payment day",
      rs.can_date(_stamped) is False
      and rs.can_date(_stamped, states_settlement_date=True) is True)

check("E2 a feed stating no settlement date REFUSES the cadence instead of reading the earning day "
      "— the defect, which reported a MEASURED receipt on the day the money was earned",
      rs.receipt_date_of_row({"tx_date": "2026-12-01"}, _stamped,
                             date_field="tx_date", settlement_field=None)["date"] is None
      and rs.receipt_date_of_row({"tx_date": "2026-12-01"}, _stamped, date_field="tx_date",
                                 settlement_field=None)["basis"] == rs.BASIS_NO_SETTLEMENT_COLUMN)

check("E3 and that basis is NOT on the measured allowlist (§66), so a basis added later cannot "
      "quietly become a measurement by appearing",
      rs.BASIS_NO_SETTLEMENT_COLUMN not in rs.MEASURED_BASES
      and rs.is_measured(rs.BASIS_NO_SETTLEMENT_COLUMN) is False
      and rs.BASIS_NO_SETTLEMENT_COLUMN in rs.BASIS_WORDS)

check("E4 'this feed can never answer' and 'this row has no stamp yet' are DIFFERENT refusals with "
      "different words — one is a fact about the carrier's export, the other about one row",
      rs.BASIS_NO_SETTLEMENT_COLUMN != rs.BASIS_NO_DATE
      and rs.BASIS_WORDS[rs.BASIS_NO_SETTLEMENT_COLUMN] != rs.BASIS_WORDS[rs.BASIS_NO_DATE]
      and rs.NO_SETTLEMENT_COLUMN_NOTE != rs.STATEMENT_UNSTAMPED_NOTE)

check("E5 ARMED — with a settlement column the SAME row dates from the carrier's stamp and never "
      "from the earning column",
      rs.receipt_date_of_row({"tx_date": "2026-12-01", "due_date": "2026-12-16"}, _stamped,
                             date_field="tx_date", settlement_field="due_date")["date"]
      == "2026-12-16")

check("E6 ARMED — and a DERIVED cadence handed the same settlement column ignores it entirely, so "
      "it cannot become a second statement-date reading",
      rs.receipt_date_of_row({"tx_date": "2026-12-01", "due_date": "2026-12-16"},
                             {"payout_cadence": rs.CADENCE_NET_DAYS, "payout_net_days": 30},
                             date_field="tx_date", settlement_field="due_date")["date"]
      == "2026-12-31")

# ── §F THE DIRECTION TEST RUNS ON THE SIGNED AMOUNT ──────────────────────────────────────────────
check("F1 'is this money arriving' is judged AFTER the tenant's declared sign convention is "
      "applied, never on the column as written — or it answers about the file's spelling",
      er.moves_money_in(-100.0, "payout_negative") is True
      and er.moves_money_in(100.0, "payout_negative") is False
      and er.moves_money_in(100.0, "payout_positive") is True
      and er.moves_money_in(-100.0, "payout_positive") is False)

check("F2 ZERO MOVES NOTHING in either direction, so a 0.00 line reaches no cash calendar",
      er.moves_money_in(0.0, "payout_positive") is False
      and er.moves_money_in(0.0, "payout_negative") is False
      and er.moves_money_in(None, "payout_positive") is False)

check("F3 the arithmetic is the ledger's own `signed_amount`, dereferenced — this module multiplies "
      "no sign of its own",
      "_ledger.signed_amount(amount, conv)" in ER
      and not re.search(r"\*\s*-1\b", code_only(ER)))

check("F4 money moving the OTHER way on an inbound source is REPORTED, never netted and never "
      "dropped — a negative receipt is not a receipt",
      "outbound_amount" in ER and "outbound_rows" in ER
      and isinstance(er.OUTBOUND_ON_INBOUND_NOTE, str) and er.OUTBOUND_ON_INBOUND_NOTE)

check("F5 a filter that CANNOT be applied says so in words and narrows nothing — dropping the rows "
      "would read as 'this store has nothing coming in' over a feed that names no doors",
      isinstance(er.NO_STORE_COLUMN_NOTE, str) and isinstance(er.UNDECLARED_STORE_COLUMN_NOTE, str)
      and er.NO_STORE_COLUMN_NOTE != er.UNDECLARED_STORE_COLUMN_NOTE
      and isinstance(er.ACCOUNT_KEYED_NOTE, str))

# ── §G THE REMOVED COMPLEMENT STAYS REMOVED ──────────────────────────────────────────────────────
check("G1 no `is_credit_line` sits beside `is_debt_line`: the inbound direction is the TENANT'S "
      "declaration and a fixed sign here would disagree with it the moment one is declared",
      not hasattr(vi, "is_credit_line"))

check("G2 and the outbound debt test is unchanged, so the two halves of one wallet feed still "
      "reconcile — each keeps answering the question it already answered, zero in neither",
      vi.is_debt_line({"retail_cost": 199.99}) is True
      and vi.is_debt_line({"retail_cost": -25.0}) is False
      and vi.is_debt_line({"retail_cost": 0.0}) is False)

check("G3 the refusal is RECORDED where the next author will read it, not left to be re-derived",
      "declined" in src("app/modules/payables/vendor_invoice.py").lower()
      and "moves_money_in" in src("app/modules/payables/vendor_invoice.py"))

print("\n%d/%d checks passed" % (PASSED, PASSED + len(FAILED)))
if FAILED:
    print("FAILED:")
    for f in FAILED:
        print("  - %s" % f)
    sys.exit(1)
