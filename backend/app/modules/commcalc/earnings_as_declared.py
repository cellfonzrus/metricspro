"""A REP'S EARNINGS, LAID OUT EXACTLY AS THE PLAN DECLARES THEM — line by line. PURE.

OWNER, 2026-12-09, verbatim: *"Rep Incentive Report does not clearly give how much comm a sales rep
has enerned based on the pdf we geenrated, make it simple exactly as we declared the commission it
should be displayed the same way"*.

★ THE CLASS: the statement was a list of WHAT HAPPENED TO PAY, not a reading of the DECLARATION. ★

`payout_structure.build_doc` already turns a plan's configuration into the document an employee is
handed: one item per rule, in the plan's own order, with its condition, rate and frequency in settled
English. The per-rep statement then listed that rep's earnings and

  1. DROPPED every item that paid nothing, so a declared item the rep simply sold none of VANISHED.
     "I sold none of that" and "that is not in my plan" became the same blank.
  2. listed what remained in the ENGINE's order — payout DESCENDING — so item 1 of the handout could
     be anywhere on the statement.
  3. never showed the declared items that are tracked but do NOT pay, which the handout prints in a
     section of its own.

Not one figure was wrong. The page still could not answer the owner's question, because the LAYOUT
belonged to the engine rather than to the declaration.

═══ WHAT THIS MODULE IS, AND WHAT IT REFUSES TO BE ════════════════════════════════════════════════

**THE WORDS ARE THE DECLARATION'S, COPIED — NEVER RE-DERIVED.** The document model already holds the
condition / rate / frequency sentences, so this module calls none of `payout_structure`'s
`describe_*` helpers. A rate cannot read one way on the handout and another on the statement, because
there is one string and both pages print it.

**THE NUMBERS ARE THE ENGINE'S, JOINED ON `rule_id`.** Never on the label: two rules may carry the
same label, and a renamed rule must keep its money. `build_doc` carries the id for exactly this.

**THE ORDER IS THE DECLARATION'S.** Nothing here sorts by amount. That is the whole ask.

**★ NOTHING IS DROPPED, IN EITHER DIRECTION ★** A declared item with no activity is PRESENT at zero.
An earned rule the declaration does not describe is reported as `undeclared` — money with no
declaration is a defect to surface, never to hide, and it is the one thing this layout can discover
that neither side could see alone.

**IT NARRATES MONEY; IT DOES NOT PRICE IT.** No rate, percentage or per-unit amount is recomputed
here. It ADDS the engine's own figures and applies the one factor the engine itself applies — the
tier multiplier — in a single place.

**AND IT RECONCILES OUT LOUD.** The engine pays `base + tiered × multiplier` (+ a set-up fee), so the
layout carries both subtotals, the multiplier as its own LINE rather than as an invisible factor, and
`ties` / `discrepancy`. Handed no engine total, `ties` is **None, never True**: a check nobody ran is
not a check that passed. A total that does not add up SAYS SO, because a statement that cannot be
checked is worse than one that admits a gap.

RULE TWO: no tenant, carrier, market or product name appears here. Every label, rate and threshold on
the page is the tenant's own declaration, read through.

Locked by `backend/harness_earnings_as_declared.py`. Index §COMMCALC-117.
"""


def _f(v):
    """A float from anything, 0.0 when it is not a number. PURE."""
    try:
        if v is None or v == "":
            return 0.0
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _cents(v):
    """Rounded to the cent, so a sum of the engine's own rounded figures stays comparable. PURE."""
    return round(_f(v) + 0.0, 2)


def _by_rule_id(rule_rows):
    """{rule_id -> engine row}. A row with no id cannot be joined and is handed back separately, so
    it is reported rather than silently attributed to whichever item happens to be first. PURE."""
    keyed, unkeyed = {}, []
    for r in (rule_rows or []):
        rid = str((r or {}).get("rule_id") or "").strip()
        if rid:
            keyed[rid] = r
        else:
            unkeyed.append(r)
    return keyed, unkeyed


def _units_of(row):
    """The count a rep reads beside an amount: the units that QUALIFIED, falling back to the lines
    that matched. PURE — the engine decided both; this picks which one the page shows."""
    r = row or {}
    for k in ("qualifying_units", "matched_lines"):
        if r.get(k) is not None:
            return int(_f(r.get(k)))
    return 0


def _item(declared, engine_row, *, pays):
    """ONE line of the statement: the declaration's words, the engine's figures. PURE."""
    d = declared or {}
    out = {
        "rule_id": str(d.get("rule_id") or "").strip() or None,
        # ── the declaration's own strings, copied through ──────────────────────────────────────────
        "what": d.get("what"),
        "condition": d.get("condition"),
        "rate": d.get("rate"),
        "frequency": d.get("frequency"),
        "scope": d.get("scope"),
        "tiered": bool(d.get("tiered")),
        "pays": bool(pays),
        "why": d.get("why"),
        # ── the engine's own figures ───────────────────────────────────────────────────────────────
        "units": _units_of(engine_row),
        "amount": _cents((engine_row or {}).get("payout")),
        # measured, and found to be nothing, is NOT the same fact as not declared — so the page can
        # say "none sold" where the rep earned zero on something their plan really does pay for.
        "earned": bool(engine_row is not None and _cents((engine_row or {}).get("payout")) != 0.0),
        "measured": engine_row is not None,
    }
    return out


def lay_out(declared_plan, rule_rows, *, tier_multiplier=None, setup_fee=0.0, engine_total=None):
    """The statement model: every DECLARED item, in the DECLARATION'S order, with this rep's figures.

    `declared_plan`  one entry of `payout_structure.build_doc(...)["plans"]` — the declaration.
    `rule_rows`      the engine's own per-rule rows (`preview`'s `by_rep[].rules`, which the
                     drill-down passes through unchanged). Joined on `rule_id`.
    `tier_multiplier` the factor the ENGINE resolved, or None. None applies nothing: an unmeasured
                     tier is not a tier of 1.0 quietly applied (the §COMMCALC-116 lesson).
    `setup_fee`      the set-up / activation-fee component, carried as its OWN line and never blended
                     into an item's amount.
    `engine_total`   the engine's `total_payout`, when the caller has it, so the layout can state
                     whether it TIES. Omitted => `ties` is None.

    Returns `{plan_name, items, undeclared, totals, ties, discrepancy}`.
    """
    d = declared_plan or {}
    keyed, unkeyed = _by_rule_id(rule_rows)
    seen = set()

    items = []
    for decl in (d.get("pay_items") or []):
        rid = str(decl.get("rule_id") or "").strip()
        row = keyed.get(rid) if rid else None
        if rid:
            seen.add(rid)
        items.append(_item(decl, row, pays=True))
    # The declared items that are TRACKED BUT DO NOT PAY come after the paying ones, exactly as the
    # handout orders them. They are on the page because they are in the declaration; a rep who sold
    # one and sees nothing has no way to learn that it was never going to pay.
    for decl in (d.get("no_pay_items") or []):
        rid = str(decl.get("rule_id") or "").strip()
        row = keyed.get(rid) if rid else None
        if rid:
            seen.add(rid)
        items.append(_item(decl, row, pays=False))

    # ★ MONEY WITH NO DECLARATION. Reported, never folded in — this is the one defect the join can
    # find that neither the declaration nor the engine could see alone, and a page that hid it would
    # be arithmetically complete and still wrong about what the plan says.
    undeclared = []
    for rid, row in keyed.items():
        if rid in seen:
            continue
        undeclared.append({"rule_id": rid, "what": row.get("label"),
                           "units": _units_of(row), "amount": _cents(row.get("payout")),
                           "tiered": bool(row.get("tiered")),
                           "why": "Paid, but this plan's declaration does not describe it."})
    for row in unkeyed:
        undeclared.append({"rule_id": None, "what": row.get("label"),
                           "units": _units_of(row), "amount": _cents(row.get("payout")),
                           "tiered": bool(row.get("tiered")),
                           "why": "Paid, but it carries no rule identity to match to the declaration."})
    undeclared.sort(key=lambda u: (str(u.get("rule_id") or ""), str(u.get("what") or "")))

    # THE SPLIT THE ENGINE ITSELF MAKES: what the multiplier scales, and what it does not.
    base = _cents(sum(_f(i["amount"]) for i in items + undeclared if not i.get("tiered")))
    tiered = _cents(sum(_f(i["amount"]) for i in items + undeclared if i.get("tiered")))
    mult = None if tier_multiplier is None else _f(tier_multiplier)
    # THE ONE MULTIPLICATION IN THIS MODULE, and it is the engine's own factor, not a price.
    scaled = tiered if mult is None else _cents(tiered * mult)
    fee = _cents(setup_fee)
    declared_total = _cents(base + scaled + fee)

    ties, diff = None, None
    if engine_total is not None:
        diff = _cents(_cents(engine_total) - declared_total)
        ties = (diff == 0.0)

    return {
        "plan_name": d.get("name"),
        "items": items,
        "undeclared": undeclared,
        "totals": {
            "base": base,
            "tiered": tiered,
            "tiered_scaled": scaled,
            "tier_multiplier": mult,
            "setup_fee": fee,
            "declared": declared_total,
            "engine_total": None if engine_total is None else _cents(engine_total),
        },
        # A CHECK NOBODY RAN IS NOT A CHECK THAT PASSED: None, never True, with no total to compare.
        "ties": ties,
        "discrepancy": diff,
    }
