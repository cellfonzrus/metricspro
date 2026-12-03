"""A CREDIT IN A COST SECTION MUST HAVE A COST TO OFFSET — or the statement says so.

Owner report 2026-12-03: *"teh p&l is showing sept as 295000 gross profit which is wrong"*. The
figures were, to the cent, what the bookings said: revenue 72,497.61, device cost 0.00, device
purchase rebates (contra-COGS) −229,055.80, distributor fees 6,781.78 ⇒ COGS −222,274.02 ⇒ gross
profit 294,771.63. Four times all revenue, and the report said nothing.

THE CLASS, not the instance (index §ACCOUNT-08)
───────────────────────────────────────────────
A CONTRA line is a credit that only means anything as a reduction of a cost. The platform booked
it, subtotalled it into the cost section and published the difference as gross profit WITHOUT EVER
ASKING WHETHER THE COST IT OFFSETS WAS THERE. So a month whose cost side never landed renders
exactly like a profitable one. The general fact that was wrong is *"a derived total was published
without its own meaning being tested"* — true of every contra line, every cost section and every
tenant, not of one org's device rebate.

That is why this module judges the ASSEMBLED STATEMENT rather than any feed: whatever an org's own
chart of accounts declares (`coa.pl_spec_for`), a credit sitting in one of its cost sections is
weighed against the cost in that same statement. A tenant with no device feed, a tenant presenting
rebates as income, a tenant on the device-margin block and a tenant nobody has configured yet are
all judged by their OWN sections, and nothing here reads a tenant's vocabulary (owner directive
2026-10-30: a declaration is never defaulted to another tenant's words — here there is no tenant
vocabulary to default, because the test is structural).

WHY A NOTE, AND NOT A REFUSAL TO COMPUTE GROSS PROFIT
─────────────────────────────────────────────────────
Both were on the table. Gross profit is dereferenced by the snapshots, retained earnings, the trend
and projection engines, the royalty and valuation reads and the finance hub; a None there would
turn one wrong-LOOKING number into a dozen missing ones, and any caller that coerces it to 0.0
would hide the defect HARDER than the note does. The number also is not arithmetically wrong — it
is correctly computed from bookings whose cost half has not arrived, which is exactly what a reader
must be told. So the figure stays, as booked, and the statement says in plain words that it is not
a margin. This is the shape the house already uses for a measurement that cannot be trusted:
`labour_coverage.coverage_note` ("Salary for September 2026 is NOT measured…") and
`device_cogs.unpriced_handsets_note`.

DISPLAY ONLY — NOT ONE DOLLAR MOVES. `annotate` adds `integrity` to the payload and a `note` to the
offending line, through the two passthroughs the P&L already renders. If an amount is misclassified
that is REPORTED, never silently rebooked (P&L line amounts belong to the commission/finance
booking paths, not to a diagnosis).

ONE HOME, DEREFERENCED. `engine._assemble` (the statement) and `statement_filter.aggregate` (the
market/store-filtered statement) are the two paths in the platform that publish a gross profit, and
both call `annotate` — neither carries a copy of the test. Locked by
`backend/harness_contra_needs_a_cost_lock.py`; proved by `backend/harness_contra_needs_a_cost.py`.
"""
from app.modules.commcalc.calculator import safe_float
# WHICH P&L LINE IS THE CONTRA ONE is already declared — `REBATE_ROUTES` carries each presentation's
# line key AND its sign (mig 934, ruling K1). Dereferenced, never copied: one fact, one home (owner
# directive 2026-09-20).
from app.modules.account.ma_store_pnl import REBATE_ROUTES

# ── POLICY (house, every tenant — a rate/threshold, not a tenant's vocabulary) ───────────────────
#: A credit or a cost below this is rounding, not a finding.
MATERIAL = 1.00
#: The statement sections that hold COSTS. A credit here is a contra: it has meaning only against a
#: cost. (Revenue sections are excluded by construction — a negative revenue line is a refund or a
#: pass-through offset, judged by the netting pair that owns it, not here.)
COST_SECTIONS = ("cogs", "opex", "other")

VERDICT_OK = "ok"
VERDICT_CONTRA_WITHOUT_COST = "contra_without_cost"
VERDICT_SECTION_IS_A_CREDIT = "cost_section_is_a_credit"
VERDICT_NOT_MEASURED = "not_measured"

STATE_NO_COST = "no_cost"
STATE_EXCEEDS_COST = "exceeds_cost"
STATE_SECTION_IS_A_CREDIT = "section_is_a_credit"

BASIS_DECLARED = "declared"
BASIS_SECTION = "section"


def _contra_lines_from_routes():
    """The contra line keys the rebate ROUTES declare — the entries booked with a negative sign.
    Derived, so a presentation added to `REBATE_ROUTES` arrives here without an edit."""
    return tuple(line for line, sign in (REBATE_ROUTES or {}).values() if safe_float(sign) < 0)


#: WHICH COST LINES CARRY THE COST A CONTRA LINE OFFSETS — the ONE home for that fact.
#: Keys are house chart-of-accounts line keys (`coa.PL_SPEC`), never a tenant's words. A contra line
#: that is NOT in here is still judged, against the cost in its own section (see `findings`), so
#: coverage never depends on somebody remembering to add a row: the declaration only makes the
#: diagnosis more precise ("device cost is 0.00" instead of "this section holds little cost").
CONTRA_BASIS = {line: ("device_cost", "vip_device_pay") for line in _contra_lines_from_routes()}


def contra_line_keys():
    """PURE: the declared contra line keys. The P&L's own `device_rebate` arrives here through
    `REBATE_ROUTES`, so this module spells no line name of its own."""
    return tuple(sorted(CONTRA_BASIS))


def _money(x):
    return round(safe_float(x), 2)


def _fmt(x):
    return "${:,.2f}".format(abs(_money(x)))


def _lines_by_key(sections):
    out = {}
    for s in sections or []:
        for ln in s.get("lines") or []:
            out[ln.get("key")] = ln
    return out


# ── the test ────────────────────────────────────────────────────────────────────────────────────
def findings(sections, gross_profit=None, revenue=None):
    """PURE: the assembled P&L's sections -> every finding, in reading order.

    Two signals, deliberately different in cost and in precision:

      LINE   a credit in a cost section weighed against the cost it offsets — the declared basis
             when the line is declared, otherwise the positive cost in its own section. `no_cost`
             when that basis is immaterial, `exceeds_cost` when the credit is bigger than it.
      TOTAL  a cost SECTION that nets to a credit. Cheap, declaration-free, and it is exactly the
             condition that makes gross profit exceed revenue, so it catches a shape no single line
             explains (two small credits, a journal entry, a future contra line nobody declared).

    `gross_profit` / `revenue` are REPORTED in the finding and in the note when the caller passes
    the payload's own figures. They are never recomputed here — one home for that arithmetic
    (`engine._assemble` / `statement_filter.aggregate`), never a second derivation.
    """
    out = []
    for sec in sections or []:
        if (sec.get("type") or "") not in COST_SECTIONS:
            continue
        lines = sec.get("lines") or []
        by_key = _lines_by_key(sections)
        positive = _money(sum(max(_money(l.get("amount")), 0.0) for l in lines))
        for ln in lines:
            amt = _money(ln.get("amount"))
            if amt >= -MATERIAL:
                continue                      # not a credit
            credit = _money(-amt)
            keys = CONTRA_BASIS.get(ln.get("key"))
            # A DECLARED BASIS THAT THIS ORG'S CHART DOES NOT CARRY IS NOT AN ANSWER. If none of the
            # declared cost lines is on THIS statement, the declaration can say nothing about it, so
            # the section rule decides — never "no cost" on the strength of lines the org never had.
            present = tuple(k for k in (keys or ()) if k in by_key)
            if present:
                basis_keys = present
                basis = _money(sum(max(_money(by_key[k].get("amount")), 0.0) for k in basis_keys))
                source = BASIS_DECLARED
            else:
                # Undeclared credit: the cost in its OWN section, minus itself (it is negative, so
                # it never counted), is the only honest basis available.
                basis_keys = tuple(l.get("key") for l in lines
                                   if _money(l.get("amount")) > 0 and l is not ln)
                basis, source = positive, BASIS_SECTION
            state = STATE_NO_COST if basis < MATERIAL else (
                STATE_EXCEEDS_COST if credit - basis > MATERIAL else None)
            if not state:
                continue
            out.append({"scope": "line", "section": sec.get("type"), "key": ln.get("key"),
                        "label": ln.get("label"), "credit": credit, "basis": basis,
                        "basis_keys": basis_keys, "basis_labels": tuple(
                            (by_key.get(k) or {}).get("label") or k for k in basis_keys),
                        "basis_source": source, "shortfall": _money(credit - basis),
                        "state": state})
        if _money(sec.get("subtotal")) < -MATERIAL:
            out.append({"scope": "total", "section": sec.get("type"),
                        "key": sec.get("type"), "label": sec.get("name"),
                        "subtotal": _money(sec.get("subtotal")),
                        "credits": _money(sum(-_money(l.get("amount")) for l in lines
                                              if _money(l.get("amount")) < 0)),
                        "costs": positive, "gross_profit": gross_profit, "revenue": revenue,
                        "state": STATE_SECTION_IS_A_CREDIT})
    return out


def line_note(f):
    """PURE: one finding -> the sentence that goes on the LINE, or '' when it is not a line."""
    if (f or {}).get("scope") != "line":
        return ""
    named = ", ".join(str(x) for x in (f.get("basis_labels") or ()) if x)
    if f.get("state") == STATE_NO_COST:
        where = (("the cost it nets against (%s) is $0.00 on this statement" % named) if named
                 else "this section carries no cost for it to net against")
        return ("This line is a CREDIT of %s against a cost of %s: %s, so it is NOT margin — it is "
                "a cost that has not landed. The credit is still booked exactly as entered; what is "
                "missing is the purchase cost it belongs to. Check that the period's cost feed has "
                "landed and covers the whole month before reading gross profit."
                % (_fmt(f.get("credit")), _fmt(f.get("basis")), where))
    return ("This line is a CREDIT of %s against only %s of cost%s, so %s of it reduces no cost at "
            "all and reads as margin. The credit is booked as entered; the cost side is short. "
            "Check the period's cost feed before reading gross profit."
            % (_fmt(f.get("credit")), _fmt(f.get("basis")),
               (" (%s)" % named) if named else "", _fmt(f.get("shortfall"))))


def statement_note(f):
    """PURE: one TOTAL finding -> the sentence that goes on the STATEMENT, or '' otherwise."""
    if (f or {}).get("scope") != "total":
        return ""
    head = ("%s for this period totals a CREDIT of %s: %s of credits are booked against %s of cost."
            % (f.get("label") or (f.get("section") or "This cost section").title(),
               _fmt(f.get("subtotal")), _fmt(f.get("credits")), _fmt(f.get("costs"))))
    tail = ""
    if f.get("section") == "cogs" and f.get("gross_profit") is not None:
        tail = (" Gross profit (%s) is therefore NOT a margin — it is larger than all revenue (%s), "
                "which no month can be." % (_fmt(f.get("gross_profit")), _fmt(f.get("revenue"))))
    return (head + tail + " Nothing has been changed: the figures are as booked, and it is the cost "
            "side of this period that is missing. Do not read this period's gross profit, or "
            "anything built on it, until that cost has landed.")


def statement_verdict(sections, gross_profit=None, revenue=None):
    """PURE: the verdict for one assembled P&L. (Named `statement_verdict`, not `integrity`: the
    platform already has exactly one `def integrity`, the inventory-sold reconciliation's, and
    `harness_inventory_integrity_lock.py` holds it to exactly one — a second function of that name
    anywhere in the backend fails the build, which is the uniqueness rule working as intended.)

    `ok` is None — never True — for a payload with no sections, the same distinction
    `analysis.statement_crosscheck` draws: "never judged" must not read as "judged and fine"."""
    if not (sections or []):
        return {"verdict": VERDICT_NOT_MEASURED, "ok": None, "findings": [], "notes": [],
                "reason": "the payload carries no sections, so no cost section can be judged"}
    fs = findings(sections, gross_profit=gross_profit, revenue=revenue)
    notes = [n for n in (statement_note(f) for f in fs) if n]
    if any(f.get("scope") == "line" for f in fs):
        verdict = VERDICT_CONTRA_WITHOUT_COST
    elif fs:
        verdict = VERDICT_SECTION_IS_A_CREDIT
    else:
        verdict = VERDICT_OK
    return {"verdict": verdict, "ok": not fs, "findings": fs, "notes": notes, "reason": ""}


def section_subtotal(payload, section_type):
    """PURE: a payload's section subtotal as the assembler wrote it (0.0 when absent). Read, never
    recomputed."""
    for s in (payload or {}).get("sections") or []:
        if (s.get("type") or "") == section_type:
            return _money(s.get("subtotal"))
    return 0.0


def annotate(payload):
    """Attach the verdict to an assembled P&L payload and return it. A balance sheet / cash flow is
    returned untouched.

    Adds `payload['integrity']` and, on each offending line, the `note` the P&L already renders —
    appended to any note the line already carries, never replacing it. NO AMOUNT IS TOUCHED."""
    if not isinstance(payload, dict) or (payload.get("statement_type") or "pl") != "pl":
        return payload
    sections = payload.get("sections") or []
    integ = statement_verdict(sections, gross_profit=payload.get("gross_profit"),
                              revenue=section_subtotal(payload, "revenue"))
    payload["integrity"] = integ
    by_key = _lines_by_key(sections)
    for f in integ["findings"]:
        note = line_note(f)
        ln = by_key.get(f.get("key"))
        if note and ln is not None:
            existing = str(ln.get("note") or "").strip()
            ln["note"] = (existing + " " + note).strip() if existing else note
    # THE ON-DEMAND PATH SETS NO `notes` OF ITS OWN (`statement_engine.statement` returns the
    # payload as assembled), so a statement-level sentence left only inside `integrity` would never
    # reach the screen that renders `notes`. Seeded here when the payload carries none; a caller
    # that builds its own list MERGES these through `statement_notes` instead of overwriting them.
    # Empty for a healthy statement ⇒ the key does not appear and the payload is byte-identical.
    if integ["notes"] and not payload.get("notes"):
        payload["notes"] = list(integ["notes"])
    return payload


def statement_notes(payload):
    """PURE: the statement-level sentences for a payload `annotate` has already judged — what a
    caller assembling `payload['notes']` must include. Empty when the statement is fine, so a
    healthy month's notes list is byte-identical to before."""
    return list(((payload or {}).get("integrity") or {}).get("notes") or [])
