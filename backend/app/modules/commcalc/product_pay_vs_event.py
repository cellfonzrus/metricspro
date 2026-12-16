"""WHAT THE CARRIER PAID US FOR A PRODUCT, BESIDE WHAT WE SOLD OF IT — at PERIOD grain.

OWNER ASK 2026-12-16, verbatim: *"I'm curious to see what total pays for upgrades , is it for
upgrades on edge ? Since they don't declare any commission on upgrade - find and make a report for
the same in comm discrepancies dashboard ."*

Index §COMMCALC-133. PURE, stdlib only apart from one dereference of the platform's money-sign home.

★ WHY THIS IS PERIOD GRAIN AND CAN NEVER BE LINE GRAIN — measured before a line was written
─────────────────────────────────────────────────────────────────────────────────────────────
Measured live on 2026-12-16 for the one tenant whose master-agent daily feed carries this money: the
ORDER NUMBERS on the 538 upgrade EVENT rows and the ORDER NUMBERS on the 330 upgrade PAYMENT rows
have an intersection of ZERO. The carrier books a trailing upgrade payment under its own,
contemporaneous order number — the same structural fact §COMMCALC-131.2 measured for the activation
residual ladder, where every activation appears on the cash feed exactly once.

So this report answers *"what did we sell, and what did the carrier pay, in this month"* and it may
NEVER be read as *"this upgrade was paid"*. `GRAIN_NOTE` says so on the surface, and `build` returns
no per-line key at all — a shape that cannot be mistaken for one. A caller that wants a per-line
answer has to wait for a feed that carries the link, and the surface says that rather than joining on
a month.

★ THE MONEY-COLUMN TRAP, AND WHY NO COLUMN NAME APPEARS IN THIS FILE
────────────────────────────────────────────────────────────────────
On the feed this report was asked of, three columns look like money and two are not:
  · the amount column is the SIGNED money, and a NEGATIVE value is money PAID TO US;
  · the discount column is 0.00 on every order type but two;
  · and the third is an INVOICE NUMBER that `ma_product_class.is_money_column` already REFUSES as a
    money column, because summing it once reported minus $492 million of "residual".
Every one of those facts already has a home. `ma_product_class.source_def` declares WHICH column is
the money for a source report (and refuses a non-money one), and `commission_ledger.signed_amount`
is the ONE home for turning a feed's own sign into the platform's. This module dereferences both and
holds neither — `harness_product_pay_vs_event.py` §C fails the build if a column name or a sign
multiplication appears here.

★ RULE TWO, AND THE 2026-10-30 DIRECTIVE, TOGETHER
──────────────────────────────────────────────────
No carrier, tenant or product NAME appears in this file, and neither does the word for the product
being reported on: `product_key` is a REQUIRED argument and the vocabulary is a REQUIRED argument.

THE DECLARATION ALREADY EXISTED and the duplicate check found it (§COMMCALC-133.1):
`commcalc.ma_product_class_map` (mig 254) is already this platform's one home for *"what kind of
money is this product-name line"* — one row per OBSERVED product name, EXACT match after `strip()`,
per org, with a proposed/confirmed lifecycle and `unmapped` loud and never a money bucket. It is
read here and extended by nothing but three additive nullable columns (this PR's migration):

  ma_product_class.product_key       which catalog product this class of money is about
  ma_product_class.component_role    'event' (what we SOLD) or 'payment' (what the carrier PAID)
  ma_product_class_map.ladder_month  which month of a multi-month ladder this name pays

A class with no `product_key` or no `component_role` declares nothing about any product and is
simply not read here — which is why this ships without touching one existing row.

NOTHING DECLARED MEANS NOTHING IDENTIFIED, AND THE SURFACE SAYS SO. An org that has declared no
component of this product is answered with `NOTHING_DECLARED` in words and NO periods — never a zero,
because a zero here reads as "the carrier paid nothing for our upgrades", which is the plausible-
looking answer this class hides behind (owner directive 2026-10-30).

💰 MOVES NO MONEY. It sums a feed that is already stored and writes nothing. No payout path reads it.
"""
from __future__ import annotations

from app.modules.commcalc import commission_ledger as _ledger

#: The two things a declared class can be ABOUT. A class whose role is neither is not read here.
ROLE_EVENT = "event"
ROLE_PAYMENT = "payment"
ROLES = (ROLE_EVENT, ROLE_PAYMENT)

#: Printed beside every figure. The measurement behind it is in the module docstring; this is the
#: sentence a manager reads, and it carries no table or column name (index §19.38).
GRAIN_NOTE = (
    "This compares what was SOLD in a month with what the carrier PAID in that month. It does not say "
    "that any one sale was paid: the carrier books an upgrade payment under its own order number, and "
    "measured against this company's own records not one payment names the order the upgrade was sold "
    "on. Read the columns side by side, never as a per-sale settlement.")

#: Said when the org has declared nothing for the product asked about.
NOTHING_DECLARED = (
    "This company has not declared which of the carrier's payment lines belong to this product, so "
    "none can be identified. That is NOT the same as the carrier paying nothing for it — nobody has "
    "said either way. Declare the product's lines under the MA product classes screen and this report "
    "fills in.")

#: Said when the org declared the product's PAYMENTS but no line that counts as a SALE of it, or the
#: other way round. Half an answer, named as half an answer.
HALF_DECLARED = (
    "Only one side of this product is declared, so only one column can be filled. A month with "
    "payments and no sales — or sales and no payments — may mean the other side has simply never "
    "been declared.")


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def declared_vocabulary(class_rows, map_rows, *, product_key, confirmed_only=True):
    """PURE. The org's OWN declaration of this product's feed lines.

    `class_rows`  `commcalc.ma_product_class` rows — the class vocabulary, which is where
                  `product_key` and `component_role` are declared.
    `map_rows`    `commcalc.ma_product_class_map` rows — one per OBSERVED product name.
    `product_key` REQUIRED. Which catalog product to answer for. There is no default, because a
                  default here would be one tenant's product word answering another's question.

    `confirmed_only` mirrors `ma_class_wiring.confirmed_index`: a PROPOSED mapping classifies nothing
    and is counted separately, so a proposal can never quietly become a figure on a money screen.

    Returns a vocabulary dict. `events` and `payments` map the EXACT stored product name to the class
    that claimed it; matching is byte equality after `strip()` and nothing else, which is
    `ma_product_class.match`'s own rule and the reason a financing tender spelled like a handset model
    is not billed as one.
    """
    pk = _s(product_key)
    if not pk:
        raise ValueError(
            "product_key is required: which product this report is about is the caller's question "
            "and there is no house default for it (owner directive 2026-10-30)")
    by_class: dict[str, dict] = {}
    for r in class_rows or ():
        if not isinstance(r, dict) or r.get("is_active") is False:
            continue
        key = _s(r.get("class_key"))
        if not key or _s(r.get("product_key")) != pk:
            continue
        role = _s(r.get("component_role")).lower()
        if role not in ROLES:
            continue
        by_class[key] = {"class_key": key, "role": role,
                         "label": _s(r.get("label")) or key,
                         "sort_order": r.get("sort_order", 500)}
    events: dict[str, dict] = {}
    payments: dict[str, dict] = {}
    proposed = 0
    for r in map_rows or ():
        if not isinstance(r, dict):
            continue
        name = _s(r.get("product_name"))
        cls = by_class.get(_s(r.get("product_class")))
        if not name or cls is None:
            continue
        if confirmed_only and _s(r.get("status")).lower() != "confirmed":
            proposed += 1
            continue
        month = r.get("ladder_month")
        try:
            month = int(month) if month not in (None, "") else None
        except (TypeError, ValueError):
            month = None
        entry = {"product_name": name, "class_key": cls["class_key"],
                 "family": cls["class_key"], "family_label": cls["label"],
                 "sort_order": cls["sort_order"], "ladder_month": month}
        (events if cls["role"] == ROLE_EVENT else payments)[name] = entry
    families = sorted(
        {e["family"]: (e["sort_order"], e["family_label"]) for e in payments.values()}.items(),
        key=lambda kv: (kv[1][0], kv[0]))
    notice = ""
    if not events and not payments:
        notice = NOTHING_DECLARED
    elif not events or not payments:
        notice = HALF_DECLARED
    return {
        "product_key": pk,
        "events": events,
        "payments": payments,
        "families": [{"family": k, "label": v[1]} for k, v in families],
        "ladder_months": sorted({e["ladder_month"] for e in payments.values()
                                 if e["ladder_month"] is not None}),
        # A family IS a ladder once any of its names declares a month. Derived, so a surface cannot
        # disagree with the declaration about which families have one.
        "ladder_families": sorted({e["family"] for e in payments.values()
                                   if e["ladder_month"] is not None}),
        "declared_classes": len(by_class),
        "declared_names": len(events) + len(payments),
        "proposed_names": proposed,
        "notice": notice,
        "answers": bool(events or payments),
    }


def build(rows, vocabulary, *, name_field, amount_field, period_field, convention=None,
          period_key=None):
    """PURE. The report: one row per PERIOD, with what was sold and what was paid, by family.

    `rows`        feed rows, already org-scoped and read by the caller.
    `vocabulary`  `declared_vocabulary`'s output. REQUIRED — a caller that has not asked the org
                  cannot be allowed to answer (owner directive 2026-10-30).
    `name_field` / `amount_field` / `period_field`
                  the source report's OWN columns, from `ma_product_class.source_def`. They are
                  arguments and not literals so that no column name lives in this file, and so that a
                  second source report is onboarded by a config row rather than a branch.
    `period_key`  how to order the periods, when the feed spells a month in words. The ONE home for
                  that is `device_history.period_sort_key`, which the caller passes in rather than
                  this module keeping a second month-name table (a feed writes "May 2026" and a plain
                  string sort puts April after August).
    `convention`  the feed's declared sign convention (`commission_ledger.convention_from_mapping`).
                  None is the platform default, which is exactly what every reader had before the
                  convention existed.

    MONEY IS SIGNED THROUGH THE ONE HOME. `commission_ledger.signed_amount` turns the feed's own sign
    into the platform's (positive = earned); this module never multiplies by a sign of its own.
    """
    if vocabulary is None:
        raise ValueError(
            "vocabulary is required: which feed lines belong to this product is the org's own "
            "declaration and there is no house default for it (owner directive 2026-10-30)")
    conv = _ledger.normalise_convention(convention) if convention else dict(_ledger.DEFAULT_CONVENTION)
    events = vocabulary.get("events") or {}
    payments = vocabulary.get("payments") or {}
    out: dict[str, dict] = {}
    ladder_families = set(vocabulary.get("ladder_families") or ())
    ladder_gap = 0.0
    ladder_gap_rows = 0
    examined = 0
    charged_on_event = {"rows": 0, "amount": 0.0}
    for r in rows or ():
        if not isinstance(r, dict):
            continue
        name = _s(r.get(name_field))
        if not name:
            continue
        ev = events.get(name)
        pay = payments.get(name)
        if ev is None and pay is None:
            continue
        examined += 1
        period = _s(r.get(period_field))
        bucket = out.setdefault(period, {
            "period": period, "events": 0, "paid_total": 0.0,
            "by_family": {}, "ladder": {}, "event_charges": 0.0, "event_charge_rows": 0,
        })
        amount = _ledger.signed_amount(r.get(amount_field), conv)
        if ev is not None:
            bucket["events"] += 1
            # ★ REPORTED, NEVER NETTED. An EVENT line is the sale, not a payment — but the feed does
            # carry a non-zero amount on some of them (measured live: 53 of 538, +$823.32 against us).
            # Folding that into "what the carrier paid" would overstate or understate the answer; it
            # is carried as its own figure and named on the surface instead.
            if amount:
                bucket["event_charges"] += amount
                bucket["event_charge_rows"] += 1
                charged_on_event["rows"] += 1
                charged_on_event["amount"] += amount
            continue
        bucket["paid_total"] += amount
        fam = bucket["by_family"].setdefault(
            pay["family"], {"family": pay["family"], "label": pay["family_label"],
                            "rows": 0, "amount": 0.0})
        fam["rows"] += 1
        fam["amount"] += amount
        if pay["ladder_month"] is not None:
            lad = bucket["ladder"].setdefault(
                pay["ladder_month"], {"month": pay["ladder_month"], "rows": 0, "amount": 0.0})
            lad["rows"] += 1
            lad["amount"] += amount
        elif pay["family"] in ladder_families:
            # A DECLARATION GAP, REPORTED. This family pays by month on its other lines and this one
            # declares no month, so the money is real and lands in no month column. Named rather than
            # dropped into a total where nobody would look for it.
            ladder_gap += amount
            ladder_gap_rows += 1
    periods = []
    key = period_key if callable(period_key) else (lambda p: p)
    for period in sorted(out, key=key):
        b = out[period]
        b["paid_total"] = round(b["paid_total"], 2)
        b["event_charges"] = round(b["event_charges"], 2)
        b["by_family"] = [dict(f, amount=round(f["amount"], 2))
                          for f in sorted(b["by_family"].values(),
                                          key=lambda f: (-abs(f["amount"]), f["family"]))]
        b["ladder"] = [dict(l, amount=round(l["amount"], 2))
                       for l in sorted(b["ladder"].values(), key=lambda l: l["month"])]
        # Paid per sale is a RATIO of two month totals, not a per-sale price, and it is None — never
        # 0.00 — when nothing was sold that month (§COMMCALC-22: a zero reads as "nothing is owed").
        b["paid_per_event"] = round(b["paid_total"] / b["events"], 2) if b["events"] else None
        # THE SORT KEY TRAVELS WITH THE ROW, so the browser's Month header sorts chronologically
        # without the browser knowing what a month is. A display period is a month NAME and a year, so
        # a locale compare puts them in alphabetical order of the name — the eighth month ahead of the
        # second. The one home for this order is the `period_key` the caller passed, and carrying its
        # answer on the row is what keeps the surface from re-deriving it (owner directive 2026-08-10
        # — the headers sort, through ONE comparison home).
        b["period_sort"] = key(period)
        periods.append(b)
    totals = {
        "events": sum(b["events"] for b in periods),
        "paid_total": round(sum(b["paid_total"] for b in periods), 2),
        "event_charges": round(charged_on_event["amount"], 2),
        "event_charge_rows": charged_on_event["rows"],
        "rows_examined": examined,
        "ladder_gap_amount": round(ladder_gap, 2),
        "ladder_gap_rows": ladder_gap_rows,
    }
    totals["paid_per_event"] = (round(totals["paid_total"] / totals["events"], 2)
                                if totals["events"] else None)
    return {
        "product_key": vocabulary.get("product_key"),
        "answers": bool(vocabulary.get("answers")),
        "notice": vocabulary.get("notice") or "",
        "grain_note": GRAIN_NOTE,
        "families": list(vocabulary.get("families") or ()),
        "ladder_months": list(vocabulary.get("ladder_months") or ()),
        "sign_convention": conv,
        "periods": periods,
        "totals": totals,
        "declared": {"classes": vocabulary.get("declared_classes", 0),
                     "names": vocabulary.get("declared_names", 0),
                     "proposed_names": vocabulary.get("proposed_names", 0)},
    }


def event_charge_note(totals) -> str:
    """PURE. The sentence shown when the feed charged us on lines that are supposed to be sales.

    Empty when it did not. This is a REPORTED live condition, not a repaired one: the amount is shown
    as its own figure and never folded into what the carrier paid (CLAUDE.md — a defect found in live
    data is reported, never hidden by code).
    """
    n = int((totals or {}).get("event_charge_rows") or 0)
    if not n:
        return ""
    amt = float((totals or {}).get("event_charges") or 0.0)
    return ("%d of the sale lines in this range carry money of their own (%s$%.2f in total). A sale "
            "line is a record that something was sold, so this is shown on its own and is NOT counted "
            "as what the carrier paid. Check it against the carrier's statement."
            % (n, "-" if amt < 0 else "", abs(amt)))
