"""THE day-end count of a register, and the cash declared when it opened (owner ask 2026-12-19,
index §POS-22).

Owner, verbatim: *"create a cash register open and close process for all stores with tender count at
the end of the day and cash declare at the beginning of the day"*.

**WHAT WAS ALREADY THERE, and what was not.** `pos.register_sessions` (mig 725) has carried the
opening declaration since the register shipped — `opening_float` with `opening_denominations`, which
IS the cash declared at the beginning of the day. The CLOSE was the half that did not exist: it took
ONE number, `p_counted`, compared it against opening float + cash payments, and wrote a single
`variance`. Every other tender the till had taken that day — the card batch, the checks, the
external terminal — was closed with nothing counted and nothing compared, so a card total that did
not match the processor's batch was invisible at the one moment a human is standing at the drawer.

**THE CLASS, named rather than the instance.** "A register was closed" was recorded as a fact about
CASH, while "which tenders may this register take" has been a declared vocabulary since §POS-15.
A count that asks about one tender out of six is not a count of the register; it is a count of the
drawer, and the two are different facts. So this module asks the vocabulary WHICH tenders exist for
this org and produces one row per tender — the same shape whatever an org declares, whatever its
business type, with no tender word spelled anywhere in this file.

**`offered` IS A REQUIRED ARGUMENT, and that is the 2026-10-30 rule, not fussiness.** The tenders a
register shows are resolved from the org's OWN `pos.pos_settings` (card processing suspended, terms
switched off). A default here would be one tenant's set of buttons answering another tenant's close,
and zero is the plausible-looking answer. A caller that has not asked the org cannot produce a count
sheet at all.

**WHICH LEG CARRIES THE OPENING FLOAT is a vocabulary fact, not an inference.** `in_drawer` is
declared on `tender_vocabulary.REGISTER_TENDERS` — the float sits in the physical drawer, so only
the tender whose money lands there has it added to its expected figure. Nothing here tests a key
against a string; `drawer_keys()` asks the vocabulary.

**A TENDER THAT SETTLES LATER IS NOT COUNTED.** `settles_now` is already declared, and a sale on
account is money OWED: asking a cashier to count it would invite them to put a number against cash
that is not in the building. Those tenders are reported with `countable: False` and their day's
total, so the sheet still SAYS what was rung on them — silence would read as "none".

**A PAYMENT METHOD THE VOCABULARY DOES NOT OFFER IS REPORTED, NEVER DROPPED.** A till that recorded
a tender this org no longer offers (it was switched off mid-day, or a sale was imported) has real
money against it. Folding that into nothing would make a short drawer look balanced, so it comes
back as `unrecognised` rows and the surface says so. ★ Absence is not zero, and neither is a word we
do not know. ★

PURE: no IO, no database, no app config, no HTTP. The caller resolves the org's offered tenders, the
session's opening float and the day's payment rows, and gets a decision back.
"""
from __future__ import annotations

# NO IMPORT OF THE VOCABULARY, and that is the design rather than an omission. This module is handed
# the org's offered tenders and reads only the facts DECLARED on them (`settles_now`, `in_drawer`),
# so it cannot reach for a house default even by accident — which is what makes `offered` a real
# required argument. The one place that resolves the vocabulary is `pos.router._register_offered`,
# and the module graph pins it there. A dead import here would be exactly what the graph's §C check
# calls it: a caller that has gone back to deriving the fact itself.

#: A counted leg this far from its expected figure is called out. One cent of float rounding is not a
#: discrepancy; a dollar is. Declared once so the screen and the server cannot word it differently.
VARIANCE_TOLERANCE = 0.005


def _amount(value) -> float:
    try:
        return round(float(value or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _keys(offered) -> list[str]:
    return [str(t.get("key") or "") for t in (offered or ()) if t.get("key")]


def countable(offered) -> list[dict]:
    """The tenders this close sheet asks a human to COUNT — the ones whose money is at the till when
    the receipt prints. Dereferences `settles_now`; spells no tender key."""
    return [t for t in (offered or ()) if t.get("settles_now")]


def deferred(offered) -> list[dict]:
    """The offered tenders that settle later. Shown with their day's total and no count box."""
    return [t for t in (offered or ()) if not t.get("settles_now")]


def drawer_keys(offered) -> list[str]:
    """Which offered tenders put physical money in the drawer, so the opening float belongs to their
    expected figure. A vocabulary fact (`in_drawer`), never a key comparison."""
    return [str(t.get("key")) for t in (offered or ()) if t.get("in_drawer") and t.get("key")]


def totals_by_method(payments) -> dict[str, float]:
    """What the day's recorded payments come to, per `pos.sale_payments.payment_method`. Rows with no
    method are summed under the empty key so a caller can SEE them rather than lose them."""
    out: dict[str, float] = {}
    for p in (payments or ()):
        if not isinstance(p, dict):
            continue
        key = str(p.get("payment_method") or "").strip()
        out[key] = round(out.get(key, 0.0) + _amount(p.get("amount")), 2)
    return out


def unrecognised(offered, payments) -> list[dict]:
    """Money recorded against a method this org's register does not offer. Reported so a close can
    say so; never folded into another leg and never dropped."""
    known = set(_keys(offered))
    rows = []
    for key, amount in sorted(totals_by_method(payments).items()):
        if key in known:
            continue
        rows.append({"key": key, "label": key or "(no tender recorded)", "taken": amount})
    return rows


def clean_counts(raw, offered) -> dict[str, float]:
    """What a human typed, narrowed to the tenders they were asked to count. A negative count is
    REFUSED (a register cannot hold less than nothing); an absent key stays ABSENT, because "not
    counted yet" and "counted zero" are different answers and a zero would hide the first."""
    askable = set(str(t.get("key")) for t in countable(offered))
    out: dict[str, float] = {}
    for key, value in (raw or {}).items():
        k = str(key or "").strip()
        if k not in askable or value is None or value == "":
            continue
        amount = _amount(value)
        if amount < 0:
            raise ValueError("a counted amount cannot be negative")
        out[k] = amount
    return out


def expected_legs(offered, opening_float, payments) -> dict[str, float]:
    """What each offered tender SHOULD come to — the day's payments on it, plus the opening float on
    whichever leg holds the drawer. Required `offered`: see the module docstring."""
    if offered is None:
        raise ValueError("the tenders this org offers are required — ask the org, never assume")
    taken = totals_by_method(payments)
    floats = set(drawer_keys(offered))
    opening = _amount(opening_float)
    out = {}
    for key in _keys(offered):
        out[key] = round(taken.get(key, 0.0) + (opening if key in floats else 0.0), 2)
    return out


def drawer_expected(offered, opening_float, payments) -> float:
    """Cash that should be IN the drawer right now — the figure the max-in-drawer rule and the close
    sheet both need, derived here once instead of at each caller."""
    legs = expected_legs(offered, opening_float, payments)
    return round(sum(legs.get(k, 0.0) for k in drawer_keys(offered)), 2)


def row(tender, expected, counted=None) -> dict:
    """One line of the count sheet. `counted` None means NOT COUNTED — the variance is None too, so
    nothing downstream can read an uncounted leg as a balanced one."""
    exp = _amount(expected)
    out = {"key": str(tender.get("key") or ""), "label": tender.get("label") or "",
           "icon": tender.get("icon") or "", "countable": bool(tender.get("settles_now")),
           "in_drawer": bool(tender.get("in_drawer")), "expected": exp,
           "counted": None, "variance": None, "over_short": None}
    if counted is None:
        return out
    got = _amount(counted)
    var = round(got - exp, 2)
    out["counted"] = got
    out["variance"] = var
    out["over_short"] = "balanced" if abs(var) < VARIANCE_TOLERANCE else ("over" if var > 0 else "short")
    return out


def sheet(offered, opening_float, payments, counts=None) -> dict:
    """THE close sheet: one row per offered tender, what the day says each should be, what was
    counted, and the difference. Also the opening declaration it is measured from, so a reader never
    has to find it on another screen."""
    if offered is None:
        raise ValueError("the tenders this org offers are required — ask the org, never assume")
    expected = expected_legs(offered, opening_float, payments)
    given = clean_counts(counts, offered) if counts else {}
    rows = [row(t, expected.get(str(t.get("key")), 0.0), given.get(str(t.get("key"))))
            for t in (offered or ())]
    counted_rows = [r for r in rows if r["counted"] is not None]
    return {
        "opening_float": _amount(opening_float),
        "drawer_expected": drawer_expected(offered, opening_float, payments),
        "rows": rows,
        "unrecognised": unrecognised(offered, payments),
        "expected_total": round(sum(r["expected"] for r in rows if r["countable"]), 2),
        "counted_total": round(sum(r["counted"] for r in counted_rows), 2),
        "variance_total": round(sum(r["variance"] for r in counted_rows), 2),
        "counted_all": bool(rows) and all(r["counted"] is not None for r in rows if r["countable"]),
    }


def blockers(offered, counts, *, require_every_tender=False) -> list[str]:
    """Why this close may not be recorded yet — each a SENTENCE written once, so the screen and the
    endpoint cannot refuse in different words. A tenant that has not asked for a full tender count
    gets the register's long-standing behaviour: the drawer alone is enough."""
    try:
        given = clean_counts(counts, offered)
    except ValueError as exc:
        return [str(exc)]
    missing = [t for t in countable(offered) if str(t.get("key")) not in given]
    if require_every_tender and missing:
        return ["count every tender before closing — still to count: "
                + ", ".join(str(t.get("label") or t.get("key")) for t in missing)]
    undrawered = [k for k in drawer_keys(offered) if k not in given]
    if undrawered:
        return ["count the cash in the drawer before closing"]
    return []


def sentence(sheet_view) -> str:
    """One plain line a human reads at the drawer, and the same line the record keeps."""
    var = _amount((sheet_view or {}).get("variance_total"))
    if not (sheet_view or {}).get("rows"):
        return "Nothing to count — this register offers no tender."
    if abs(var) < VARIANCE_TOLERANCE:
        return "Counted and balanced."
    return ("Counted ${:,.2f} over what the day says.".format(var) if var > 0
            else "Counted ${:,.2f} short of what the day says.".format(abs(var)))
