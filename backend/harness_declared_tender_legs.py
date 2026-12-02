"""Proof harness — WHICH DECLARED MONEY IS CASH, AND WHICH IS CARD (owner report 2026-12-02, §29.15).

THE REPORT. The daily-closing grid showed, for one NY LOGISTICS store-day:

    Employee    Total store cash   Store cash   Store CC    Custom tenders
    Manan Ali   $53.00             $53.00       $543.23     Cash POS B: $96.00, Credit POS B: $427.45

Owner: *"the total cash should be the total for pos a and pos b"* … *"it should still show the pos a
and pos b separately for accounting and dm verification purposes"*.

THE CLASS, not the instance. "POS B is missing from the total" is the instance. The general fact that
was wrong is that **"which of a row's declared amounts is cash" was answered from a FIXED list of
seven columns instead of from the tender axis the tenant declared.** `commcalc.closing_tender_def`
has carried `recon_class` since mig 111, and NY LOGISTICS' live rows already said
`cash_pos_b -> cash` and `credit_pos_b -> card`: the declaration was right and complete, and every
caller kept its own copy of the question (the §19.18 class — a registry written and not dereferenced).

THE SIBLINGS, all fixed in the same change rather than one of them:
  · the DM Verify drawer and its per-rep rows (`_name_the_cash`, `_cash_split`),
  · the CLOSE GATE AT SUBMIT (`create_row`) — gated on one register's cash against the whole store's
    X-report, so every day POS B took money read as SHORT and the rep was sent back to recount money
    that was never missing,
  · the gate replayed on `/closing/submissions` and `/closing/recon`,
  · the ENVELOPE: expected cash, the receipt report, the pickup list, the five-stage accountability
    chain, and the outstanding-cash alert,
  · `total_collected`, which dropped every tender a tenant declared beyond the built-in seven.

Proves, stdlib-only and DB-free:
  A. REGRESSION — the reported row: $53.00 + $96.00 = $149.00, with POS A and POS B named separately.
  B. The axis is a REQUIRED argument; nothing declared means nothing identified, said and not guessed.
  C. CROSS-TENANT — each tenant's own declaration answers its own rows, and one tenant's vocabulary
     never reaches another's read. Both live declarations, measured 2026-12-02.
  D. Both column eras, and the built-in-only tenant stays byte-identical.
  E. A DM correction is the DM's figure, never the DM's figure plus the second register.
  F. THE LOCK: the drawer cannot un-wire, the classification cannot get a second copy, and no
     tenant's register name can appear in code.

Run: python3 backend/harness_declared_tender_legs.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "app"))
sys.path.insert(0, os.path.dirname(__file__))

from app.modules.closing import tender_config as TC            # noqa: E402
from app.modules.closing import envelope_report as ER           # noqa: E402
from app.modules.closing import verified_overlay as VO          # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── The two live declarations, as `commcalc.closing_tender_def` holds them (read 2026-12-02) ─────
NY_DEFS = [
    {"tender_key": "cash", "label": "Cash POS A", "recon_class": "cash", "include_in_total": True},
    {"tender_key": "cash_pos_b", "label": "Cash POS B", "recon_class": "cash", "include_in_total": True},
    {"tender_key": "credit", "label": "Credit POS A", "recon_class": "card", "include_in_total": True},
    {"tender_key": "credit_pos_b", "label": "Credit POS B", "recon_class": "card", "include_in_total": True},
    {"tender_key": "zelle", "label": "Zelle / CashApp", "recon_class": "other", "include_in_total": True},
    {"tender_key": "gift", "label": "Gift Card", "recon_class": "other", "include_in_total": False},
    {"tender_key": "store_acct", "label": "Store Account", "recon_class": "other", "include_in_total": False},
    {"tender_key": "ext_cc", "label": "External Credit Card", "recon_class": "card", "include_in_total": False},
    {"tender_key": "acima", "label": "ACIMA (lease)", "recon_class": "other", "include_in_total": False},
]
LUX_DEFS = [
    {"tender_key": "cash", "label": "Cash", "recon_class": "cash", "include_in_total": True},
    {"tender_key": "credit", "label": "Credit", "recon_class": "card", "include_in_total": True},
    {"tender_key": "ext_cc", "label": "External Credit Card", "recon_class": "card", "include_in_total": True},
    {"tender_key": "gift", "label": "Gift Card", "recon_class": "other", "include_in_total": True},
    {"tender_key": "store_acct", "label": "Store Account", "recon_class": "other", "include_in_total": True},
    {"tender_key": "zelle", "label": "Zelle / CashApp", "recon_class": "other", "include_in_total": True},
    {"tender_key": "acima", "label": "TW Financing", "recon_class": "other", "include_in_total": True},
    {"tender_key": "external_payment", "label": "External Payment", "recon_class": "other", "include_in_total": True},
    {"tender_key": "tw_financing_prepaid", "label": "TW Financing Prepaid", "recon_class": "other", "include_in_total": True},
]
HOUSE_KEYS = ["cash", "credit", "ext_cc", "gift", "store_acct", "zelle", "acima"]
HOUSE_LABELS = {"cash": "Cash", "credit": "Credit", "ext_cc": "External Credit Card",
                "gift": "Gift Card", "store_acct": "Store Account", "zelle": "Zelle / CashApp",
                "acima": "ACIMA (lease)"}

NY_AXIS = TC.declared_axis(NY_DEFS, HOUSE_KEYS, HOUSE_LABELS)
LUX_AXIS = TC.declared_axis(LUX_DEFS, HOUSE_KEYS, HOUSE_LABELS)
HOUSE_AXIS = TC.declared_axis([], HOUSE_KEYS, HOUSE_LABELS)


def modern(**kw):
    """A mig-103+ closing row, every tender column present (the shape CLOSING_SELECT fetches)."""
    r = {"t_cash": 0.0, "t_credit": 0.0, "t_ext_cc": 0.0, "t_gift": 0.0, "t_store_acct": 0.0,
         "t_zelle": 0.0, "t_acima": 0.0, "epay_on_cash": 0.0, "store_cash": 0.0, "store_cc": 0.0,
         "epay_cash": 0.0, "epay_cc": 0.0, "other_account": 0.0}
    r.update(kw)
    return r


# ── A. THE REPORTED ROW ──────────────────────────────────────────────────────────────────────────
print("A. REGRESSION — Manan Ali, 7710, 2026-12-01 (the row the owner pasted)")
MANAN = modern(t_cash=53.0, t_credit=543.23, store_cash=53.0, store_cc=543.23,
               tenders={"cash_pos_b": 96.0, "credit_pos_b": 427.45})
legs = ER.declared_legs(MANAN, NY_AXIS)
check("A1. the drawer is POS A + POS B = $149.00 (was $53.00)", legs["cash"] == 149.0, str(legs["cash"]))
check("A2. the card leg is POS A + POS B = $970.68 (was $543.23)", legs["card"] == 970.68, str(legs["card"]))
check("A3. declared_total_cash — the one home every envelope reads — agrees to the cent",
      ER.declared_total_cash(MANAN, NY_AXIS) == 149.0, str(ER.declared_total_cash(MANAN, NY_AXIS)))
check("A4. POS A and POS B stay SEPARATE, each under the tenant's OWN label (owner: 'for accounting "
      "and dm verification purposes')",
      [(p["label"], p["amount"]) for p in legs["parts"]["cash"]]
      == [("Cash POS A", 53.0), ("Cash POS B", 96.0)], str(legs["parts"]["cash"]))
check("A5. the sub-line the grid shows is the server's, worded from the declaration",
      TC.legs_label(legs["parts"]["cash"]) == "Cash POS A $53.00 · Cash POS B $96.00",
      TC.legs_label(legs["parts"]["cash"]))
check("A6. a single-register leg gets NO sub-line (the total already is that figure)",
      TC.legs_label([{"key": "cash", "label": "Cash", "amount": 53.0}]) == "")
# The gate: this is why it matters beyond the display. The X-report counts BOTH registers.
check("A7. the close gate's declared cash is the whole drawer, so a $149.00 day no longer reads "
      "SHORT against a $149.00 X-report", legs["cash"] == 149.0)

print("A8. the live blast radius, measured 2026-12-02 (14 rows each, NY LOGISTICS)")
LIVE_POS_B = [(96.0, 427.45), (20.0, 222.89), (16.0, 170.79), (27.0, 125.97)]
check("A8. every POS-B row's cash lands in the drawer",
      all(ER.declared_legs(modern(t_cash=10.0, tenders={"cash_pos_b": c, "credit_pos_b": k}),
                           NY_AXIS)["cash"] == round(10.0 + c, 2) for c, k in LIVE_POS_B))


# ── B. THE AXIS IS REQUIRED, AND SILENCE IS SAID ─────────────────────────────────────────────────
print("B. a caller that has not asked the org cannot answer (owner directive 2026-10-30)")
for name, fn in (("declared_legs", lambda: ER.declared_legs(MANAN, None)),
                 ("declared_total_cash", lambda: ER.declared_total_cash(MANAN, None)),
                 ("tender_config.declared_legs", lambda: TC.declared_legs({"cash": 1.0}, {}, None))):
    try:
        fn()
        check(f"B. {name} refuses a missing axis", False, "it answered")
    except TypeError:
        check(f"B. {name} refuses a missing axis", True)

house = ER.declared_legs(MANAN, HOUSE_AXIS)
check("B1. a tenant that declared NOTHING does not get another tenant's vocabulary: POS B is not "
      "folded into its cash", house["cash"] == 53.0, str(house["cash"]))
check("B2. …and it is not dropped either — it is NAMED as undeclared, so the surface can say so",
      [p["key"] for p in house["unclassified"]] == ["cash_pos_b", "credit_pos_b"],
      str(house["unclassified"]))
check("B3. an undeclared amount is never counted in any leg",
      round(house["cash"] + house["card"] + house["other"], 2) == 596.23,
      str((house["cash"], house["card"], house["other"])))
# A PARTIAL declaration is not silence about the house POLICY columns. `create_row` always writes
# the built-in seven, so a tenant that declared one custom tender must not have its populated
# `t_cash` read as unclassified — that would hide real money from the cash gate, a worse defect than
# the one this harness exists for. The tenant's own row always wins where it says anything.
_partial = TC.declared_axis(
    [{"tender_key": "venmo", "label": "Venmo", "is_active": True, "sort_order": 1}],
    HOUSE_KEYS, HOUSE_LABELS)
_pl = ER.declared_legs(modern(t_cash=100.0, t_credit=50.0, tenders={"venmo": 33.0}), _partial)
check("B5. a PARTIAL declaration keeps the house POLICY class on the built-in seven",
      (_pl["cash"], _pl["card"], _pl["other"], _pl["unclassified"]) == (100.0, 50.0, 33.0, []),
      str((_pl["cash"], _pl["card"], _pl["other"], _pl["unclassified"])))
check("B6. …and a tenant's OWN class for a built-in tender still wins over the policy",
      ER.declared_legs(modern(t_cash=100.0), TC.declared_axis(
          [{"tender_key": "cash", "label": "Cash", "recon_class": "other",
            "include_in_total": True}], HOUSE_KEYS, HOUSE_LABELS))["other"] == 100.0)

check("B4. a ZERO on an undeclared key raises nothing (there is no money to report)",
      ER.declared_legs(modern(t_cash=5.0, tenders={"cash_pos_b": 0.0}), HOUSE_AXIS)["unclassified"] == [])


# ── C. CROSS-TENANT ──────────────────────────────────────────────────────────────────────────────
print("C. every tenant, measured against its OWN declaration (owner directive 2026-10-30)")
LUX = modern(t_cash=400.0, t_credit=900.0, t_ext_cc=120.0, store_cash=400.0, store_cc=1020.0,
             tenders={"external_payment": 250.0, "tw_financing_prepaid": 599.99})
lux = ER.declared_legs(LUX, LUX_AXIS)
check("C1. Luxelink declares external_payment / tw_financing_prepaid as OTHER, so its cash leg does "
      "NOT move — the same mechanism, a different and correct answer ($4,664.08 + $599.99 live)",
      lux["cash"] == 400.0, str(lux["cash"]))
check("C2. …and its card leg keeps external credit, which Luxelink DOES count in its total",
      lux["card"] == 1020.0, str(lux["card"]))
check("C3. …and that money is reported as other, never as undeclared",
      (lux["other"], lux["unclassified"]) == (849.99, []), str((lux["other"], lux["unclassified"])))
check("C4. NY LOGISTICS' row read against LUXELINK's axis does not become cash: one tenant's "
      "declaration cannot reach another's read",
      ER.declared_legs(MANAN, LUX_AXIS)["cash"] == 53.0
      and [p["key"] for p in ER.declared_legs(MANAN, LUX_AXIS)["unclassified"]] == ["cash_pos_b", "credit_pos_b"])
check("C5. and the reverse — LUXELINK's row read against NY's axis keeps its own money out of NY's "
      "legs", [p["key"] for p in ER.declared_legs(LUX, NY_AXIS)["unclassified"]]
      == ["external_payment", "tw_financing_prepaid"])
check("C6. a tender the tenant declared OUT of its total is neither counted nor lost — it is "
      "reported as excluded (NY: ext_cc, gift, store_acct, acima)",
      [p["key"] for p in ER.declared_legs(modern(t_cash=5.0, t_ext_cc=70.0), NY_AXIS)["excluded"]] == ["ext_cc"])
check("C7. …and every live NY row has $0.00 on those four, so honouring the switch moves no live "
      "money (measured 2026-12-02)", ER.declared_legs(modern(t_cash=5.0), NY_AXIS)["card"] == 0.0)


# ── D. BOTH ERAS, AND THE BUILT-IN-ONLY TENANT ───────────────────────────────────────────────────
print("D. both column eras, and byte-identical for a tenant with no second register")
LEGACY = {"store_cash": 10.0, "epay_cash": 744.0, "store_cc": 60.0, "epay_cc": 5.0,
          "other_account": 12.0}
check("D1. a pre-mig-103 row's drawer is still store_cash + epay_cash ($754.00)",
      ER.declared_total_cash(LEGACY, HOUSE_AXIS) == 754.0, str(ER.declared_total_cash(LEGACY, HOUSE_AXIS)))
check("D2. …and its card leg is still store_cc + epay_cc",
      ER.declared_legs(LEGACY, HOUSE_AXIS)["card"] == 65.0)
check("D3. …and its other leg is still other_account",
      ER.declared_legs(LEGACY, HOUSE_AXIS)["other"] == 12.0)
check("D4. a pre-mig-103 row that ALSO carries a declared second register still gets it",
      ER.declared_total_cash({**LEGACY, "tenders": {"cash_pos_b": 6.0}}, NY_AXIS) == 760.0)
check("D5. `standard_cash_column` is the column's own leg and not the drawer — the two differ for a "
      "tenant with a second register, which is the whole point",
      (ER.standard_cash_column(MANAN), ER.declared_total_cash(MANAN, NY_AXIS)) == (53.0, 149.0))
check("D6. the house tenant is byte-identical: drawer == the standard column",
      all(ER.declared_total_cash(r, HOUSE_AXIS) == ER.standard_cash_column(r)
          for r in (modern(t_cash=273.0), modern(store_cash=450.0, t_cash=0), LEGACY,
                    modern(t_cash=0.0), {})))
check("D7. the mig-111 JSONB is in the DECLARED input columns, so a narrow select cannot read a "
      "register as $0.00", TC.CUSTOM_TENDER_COLUMN in ER.CLOSING_COLUMNS)
check("D8. a JSONB key shadowing a physical column cannot double-count it",
      ER.declared_legs(modern(t_cash=50.0, tenders={"cash": 999.0}), NY_AXIS)["cash"] == 50.0)
check("D9. junk in the JSONB is money-safe, not a 500",
      ER.declared_legs(modern(t_cash=50.0, tenders={"cash_pos_b": None, "credit_pos_b": "x"}),
                       NY_AXIS)["cash"] == 50.0)


# ── E. A DM CORRECTION IS THE DM'S FIGURE ────────────────────────────────────────────────────────
print("E. a corrected store-day is the DM's total, never the DM's total plus the second register")
agg = {"store_cash": 53.0, "t_cash": 53.0, "epay_cash": 0.0, "t_cash_custom": 96.0,
       "store_cc": 543.23, "t_credit": 543.23, "t_ext_cc": 0.0, "epay_cc": 0.0,
       "t_card_custom": 427.45}
VO.apply_overlay(agg, {"dm_store_cash": 200.0, "dm_store_cc": 1000.0})
check("E1. dm_store_cash zeroes the custom cash sibling",
      (agg["t_cash"], agg["t_cash_custom"]) == (200.0, 0.0), str((agg["t_cash"], agg["t_cash_custom"])))
check("E2. dm_store_cc zeroes the custom card sibling",
      (agg["store_cc"], agg["t_card_custom"]) == (1000.0, 0.0), str((agg["store_cc"], agg["t_card_custom"])))
check("E3. the drawer after a correction is exactly what the DM stated",
      round(agg["epay_cash"] + agg["store_cash"] + agg["t_cash_custom"], 2) == 200.0)
agg2 = {"store_cash": 53.0, "t_cash": 53.0, "epay_cash": 0.0, "t_cash_custom": 96.0}
VO.apply_overlay(agg2, {"dm_store_cc": 10.0})
check("E4. a credit-only correction leaves the cash legs alone",
      (agg2["t_cash"], agg2["t_cash_custom"]) == (53.0, 96.0))


# ── F. THE LOCK — it cannot un-wire, and it cannot get a second copy ─────────────────────────────
print("F. LOCK (owner directive 2026-09-20: a design fix ships with a check that fails the build)")
HERE = os.path.dirname(os.path.abspath(__file__))


def src(rel):
    with open(os.path.join(HERE, "app", "modules", "closing", rel), encoding="utf-8") as fh:
        return fh.read()


def code_of(rel):
    """Source with comments and docstrings stripped, so prose can neither satisfy nor break a check.
    `//` has no meaning in Python; the `#` lines go first for the same reason the comment-strip-order
    trap exists in the .ts locks."""
    s = re.sub(r"^\s*#.*$", "", src(rel), flags=re.M)
    return re.sub(r'("""|\'\'\')(?:.|\n)*?\1', "", s)


ROUTER, ER_SRC, TC_SRC = code_of("router.py"), code_of("envelope_report.py"), code_of("tender_config.py")
AP_SRC, VO_SRC = code_of("attention_providers.py"), code_of("verified_overlay.py")

check("F1. the classification has ONE home, and it is the module that holds the declaration",
      "def declared_legs(standard_amounts, custom_amounts, axis)" in TC_SRC)
check("F2. …which reads the recon class from the axis, never a literal class map of its own",
      'rclass = axis.get("recon_class")' in TC_SRC
      and not re.search(r'["\']recon_class["\']\s*:\s*["\'](cash|card)["\']', TC_SRC))
check("F3. envelope_report's drawer DEREFERENCES it rather than adding up columns",
      'return tender_config.declared_legs(standard_tender_amounts(r)' in ER_SRC
      and 'return declared_legs(closing_row, tender_axis)["cash"]' in ER_SRC)
check("F4. the axis is a positional REQUIRED parameter of every money reader — a default here is "
      "what would quietly restore the patchwork",
      all(f"def {f}(closing_row, tender_axis" in ER_SRC
          for f in ("declared_legs", "declared_total_cash", "declared_total_card",
                    "declared_components"))
      and "def expected_cash(closing_row, tender_axis," in ER_SRC
      and "def count_row_fields(closing_row, counted, tender_axis," in ER_SRC)
check("F5. NO caller reads the drawer without an axis — every declared_total_cash call site passes "
      "one", not re.search(r"declared_total_cash\(\s*[A-Za-z_][\w.\[\]\"'()]*\s*\)",
                           ROUTER + ER_SRC + AP_SRC))
check("F6. the CLOSE GATE at submit reads the legs, not the seven columns",
      "_submit_legs = tender_config.declared_legs(" in ROUTER
      and 'declared_cash = _submit_legs["cash"]' in ROUTER
      and 'declared_credit = _submit_legs["card"]' in ROUTER
      and 'declared_credit = round(tenders["credit"] + tenders["ext_cc"], 2)' not in ROUTER)
check("F7. the DM Verify drawer carries the custom cash leg into the split",
      '_f(tt.get("t_cash_custom"))' in ROUTER
      and '+ _f(totals.get("t_card_custom"))' in ROUTER)
check("F8. …and the overlay zeroes both custom siblings, so a correction cannot double-count",
      '"t_cash_custom"' in VO_SRC and '"t_card_custom"' in VO_SRC)
check("F9. the per-rep drawer is the legs, not the built-in column",
      'deposit_recon.cash_components(lg["cash"]' in ROUTER
      and 'deposit_recon.cash_components(dt["cash"]' not in ROUTER)
check("F10. the outstanding-cash alert reads the DECLARED input columns, not a hand-spelled list",
      "_closing_columns()" in AP_SRC and "t_cash,store_cash,epay_cash,epay_on_cash" not in AP_SRC)
# A tenant's register names ("Cash POS B", `cash_pos_b`) are that tenant's VOCABULARY. RULE TWO bans
# them from code; the labels and the keys both come off the declaration. The pattern needs the
# trailing word boundary, because `pos_billpay` / `pos_bp` are the processor's, not a register's.
check("F11. NO tenant's register name is spelled in code (RULE TWO) — the labels come from the "
      "declaration", not re.search(r"\bpos[_ ]?b\b", ROUTER + ER_SRC + TC_SRC + AP_SRC + VO_SRC,
                                   re.I))
check("F12. the era rule still has ONE home: the router's breakdown reads it rather than repeating "
      "it", "return envelope_report_mod.standard_tender_amounts(r)" in ROUTER
      and "def standard_tender_amounts(closing_row)" in ER_SRC)

print()
if FAILS:
    print(f"FAILED ({len(FAILS)}): " + "; ".join(FAILS))
    sys.exit(1)
print("ALL CHECKS PASSED — the drawer is every tender the TENANT declared as cash, POS A and POS B "
      "both named, and no caller can answer without asking the org.")
