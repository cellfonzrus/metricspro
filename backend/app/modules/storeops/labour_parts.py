"""THE ONE HOME for "WHICH PEOPLE make up this store's labour figure" (index §STOREOPS-20).

OWNER REPORT 2026-12-16, verbatim: *"what is the break up of the salary for lincoln heights for
november, it shows 6884, the salaries should have a brakdown if it is clicked on it to get the full
details what is making up those salaries on all p&l , gross profit , finance dashboard , the drill
down should take to the loest level"*.

WHY THIS IS A LEDGER AND NOT A REPORT
─────────────────────────────────────
`storeops/labour_cost` (§STOREOPS-10) is already the one door onto "what did this store's labour
cost", and the producer behind it — `GET /storeops/payroll-by-store` — accumulated ONE dollar per
store and then forgot which people it was made of. A drill-down could have re-read the shifts, the
punches, the corrections, the lunch deductions and the salary override and derived the people
itself. ***THAT IS THE SIBLING DERIVATION THE INDEX RULES FORBID***: two paths answering "whose pay
is in this figure", and the day one of them learns a rule the other does not (a per-rep pay-from-
schedule tick, an inactive employee's real activity, a manager's covered-store split) the rows stop
adding up to the figure they explain — which is the exact class [[one-labour-authority-gp-vs-pl]]
and §ACCOUNT-03 already cost this platform once.

So there is no second derivation. The producer RECORDS each contribution into this ledger at the
same statements that move `by_store[...]['hours']` and `['amount']`, and every reader — the P&L, the
Gross Profit report, the finance dashboard — reads the ledger. **The parts cannot drift from the
figure because they ARE the additions the figure was made of.**

WHAT THIS MODULE OWNS, AND WHAT IT DOES NOT
───────────────────────────────────────────
It owns the ledger shape, the footing check, and the row fold a reader renders. It derives NO hours,
NO rate, NO salary, NO tenant word and no store name (RULE TWO). It does not decide who may see pay
(`storeops/pay_visibility`), nor who may open a drill-down (`account/report_gates`); it is handed
those answers.

Pure and DB-free throughout — stdlib only, no fastapi, no database — so the proof harness and the
unit tests run it without production.

Proof + lock: `backend/harness_salary_parts_one_home.py`,
`backend/tests/unit/test_a_salary_figure_names_its_people.py`.
"""
from typing import Any, Dict, Optional, Tuple

#: THE KEY a contribution belonging to no store folds under. Dereferenced from the door that already
#: owns the question (`labour_cost.is_unattributed` knows the producer's TWO spellings — an empty
#: code and the `Unassigned` sentinel), so this module re-spells neither.
NO_STORE = ""

#: The word a row carries when nothing told us which relation answered for its hours. A row is still
#: counted: an unlabelled contribution is a fact about our bookkeeping, not about the person.
UNSTATED = "unstated"


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _store_key(store_code) -> str:
    """The ledger's store key. DEREFERENCES `labour_cost.is_unattributed` — the one home for "this
    pay belongs to no store" — instead of testing for an empty string or the sentinel here."""
    from app.modules.storeops import labour_cost as _lc
    code = str(store_code or "").strip()
    return NO_STORE if _lc.is_unattributed(code) else code


def cell(parts, store_code, employee_id) -> Dict[str, Any]:
    """The ledger cell for one (store, person), created empty if new."""
    key: Tuple[str, str] = (_store_key(store_code), str(employee_id or ""))
    return parts.setdefault(key, {"store_code": key[0], "employee_id": key[1],
                                  "hours": 0.0, "amount": 0.0, "by_basis": {},
                                  "basis_of_amount": None, "unpriced_hours": 0.0})


def add(parts, store_code, employee_id, *, hours=0.0, amount=0.0, basis=None,
        priced: bool = True) -> None:
    """Record ONE contribution. Called beside every statement that moves the store figure.

    `basis` is the producer's own word for which relation answered for these hours (the time clock, a
    typed correction, the schedule, a derived salary) — TALLIED per word rather than overwritten, so
    a month that is half measured and half planned says so on its own row instead of one word
    standing in for a fortnight (the §CORE-17.3 doctrine, dereferenced not restated)."""
    h, a = _num(hours), _num(amount)
    if not h and not a:
        # A CONTRIBUTION OF NOTHING IS NOT A PART. The producer walks rows that deliberately
        # contribute zero (a shift whose day was paid from the punch instead), and a row reading
        # "0.0 h · $0.00" beside somebody's name would say they worked and earned nothing — the
        # accusation `absence is never zero` exists to prevent. The person still appears the moment
        # any leg contributes.
        return
    c = cell(parts, store_code, employee_id)
    if not priced:
        # ★ HOURS WITH NO PRICE ARE NOT HOURS THAT COST NOTHING ★ (owner report 2026-12-16).
        # The roster holds no usable rate or salary for this person, so their hours were multiplied
        # by zero — measured live that November: 1,113.84 hours at one tenant and 342.44 at another,
        # every one of them in a store figure that printed as if it were complete. A figure built
        # partly from unpriced hours is UNDERSTATED, and the only honest thing a producer can do is
        # SAY SO — inventing a rate would be worse than the silence it replaces.
        c["unpriced_hours"] += h
    c["hours"] += h
    c["amount"] += a
    word = str(basis or UNSTATED)
    if h:
        c["by_basis"][word] = c["by_basis"].get(word, 0.0) + h
    if a and not c["basis_of_amount"]:
        c["basis_of_amount"] = word


def replace_amount(parts, store_code, employee_id, amount, *, basis=None) -> None:
    """SET a person's dollars at a store, leaving their hours alone.

    The salary override (`payroll_salary.apply_to_by_store`) does not add to the figure, it REPLACES
    a salaried person's hourly dollars with their share of a derived salary — while `hours` stays the
    hourly-basis figure the report displays. A drill-down that kept adding would show dollars the
    figure no longer contains, so the ledger moves in the same pass."""
    c = cell(parts, store_code, employee_id)
    c["amount"] = _num(amount)
    if basis:
        c["basis_of_amount"] = str(basis)


def drop_store(parts, store_code) -> None:
    """Forget every part at a store. For a producer that narrows its rows to a caller's keyset after
    accumulating them — the ledger must narrow with it, never serve a store the rows left behind."""
    k = _store_key(store_code)
    for key in [key for key in parts if key[0] == k]:
        parts.pop(key, None)


def totals(parts) -> Dict[str, Dict[str, float]]:
    """{store_code: {'hours', 'amount'}} — Σ of the parts, ROUNDED ONCE AT THE TOTAL.

    Rounding each part first and summing accumulates error; the owner ruled on exactly this basis
    (2026-12-09, §ACCOUNT-09: "round once, at the total")."""
    out: Dict[str, Dict[str, float]] = {}
    for (store, _eid), c in (parts or {}).items():
        t = out.setdefault(store, {"hours": 0.0, "amount": 0.0})
        t["hours"] += _num(c.get("hours"))
        t["amount"] += _num(c.get("amount"))
        t["unpriced_hours"] = t.get("unpriced_hours", 0.0) + _num(c.get("unpriced_hours"))
    return {s: {"hours": round(t["hours"], 2), "amount": round(t["amount"], 2),
                "unpriced_hours": round(t.get("unpriced_hours", 0.0), 2)}
            for s, t in out.items()}


def foots(parts, by_store, *, tolerance: float = 0.01) -> Dict[str, Any]:
    """Do the parts add up to the figures they explain?

    ***A DRILL-DOWN THAT SILENTLY EXPLAINS LESS THAN ITS FIGURE IS WORSE THAN NO DRILL-DOWN***: the
    reader adds the rows, gets a different number and reports a correct figure as a defect. So the
    disagreement is PUBLISHED on the payload rather than hidden — `ok`, and the per-store dollars no
    part accounts for."""
    mine = totals(parts)
    unexplained: Dict[str, float] = {}
    for code, row in (by_store or {}).items():
        want = _num((row or {}).get("amount"))
        got = _num((mine.get(_store_key(code)) or {}).get("amount"))
        diff = round(want - got, 2)
        if abs(diff) > tolerance:
            unexplained[code] = diff
    for code, t in mine.items():
        if code not in {_store_key(c) for c in (by_store or {})} and abs(t["amount"]) > tolerance:
            unexplained[code] = round(-t["amount"], 2)
    return {"ok": not unexplained, "unexplained": unexplained,
            "tolerance": tolerance, "stores": len(mine)}


def rows_for_store(parts, store_code, *, names=None, rates=None, can_see_pay: bool = True,
                   home_stores=None, active=None) -> list:
    """The drill-down rows for ONE store: one per person, biggest contribution first.

    `names` / `rates` / `home_stores` / `active` are the caller's roster maps — handed over, never
    looked up here, so this module owns no identity rule (§64). A person the roster does not name
    carries `name: None`: the dollars are in the figure either way, and NAMING SOMEBODY ELSE or
    dropping the row would both be worse than saying we do not know who this is.

    `can_see_pay=False` WITHHOLDS the money (`None` + `withheld: True`), never zeroes it — a $0.00
    beside somebody's name says they worked and earned nothing, which is an accusation with nothing
    behind it (§CORE-17.3i, absence is never zero)."""
    k = _store_key(store_code)
    nm, rt = (names or {}), (rates or {})
    hs, ac = (home_stores or {}), (active or {})
    rows = []
    for (store, eid), c in (parts or {}).items():
        if store != k:
            continue
        hours = round(_num(c.get("hours")), 2)
        amount = round(_num(c.get("amount")), 2)
        rows.append({
            "employee_id": eid,
            "name": nm.get(eid),
            "pay_rate": (round(_num(rt[eid]), 4) if (can_see_pay and eid in rt) else None),
            "hours": hours,
            "amount": (amount if can_see_pay else None),
            "withheld": (not can_see_pay) or None,
            "basis_of_amount": c.get("basis_of_amount"),
            "hours_by_basis": {w: round(_num(h), 2) for w, h in (c.get("by_basis") or {}).items()},
            "unpriced_hours": round(_num(c.get("unpriced_hours")), 2),
            #: TRUE when this person's hours were costed at nothing because the roster holds no
            #: usable rate or salary for them. The reader must be able to tell that apart from
            #: somebody who genuinely earned nothing.
            "unpriced": bool(_num(c.get("unpriced_hours"))),
            "home_store": hs.get(eid),
            "is_active": ac.get(eid),
            #: The implied average rate, stated only where BOTH halves are real — a reader comparing
            #: it with `pay_rate` can see a salary share for what it is.
            "effective_rate": (round(amount / hours, 4) if (can_see_pay and hours) else None),
        })
    rows.sort(key=lambda r: (-(_num(r.get("amount"))), -(_num(r.get("hours"))),
                             str(r.get("name") or ""), str(r.get("employee_id"))))
    return rows


def rows_for_stores(parts, store_codes, **kw) -> list:
    """The drill-down rows for SEVERAL store keys folded as ONE store, one row per person.

    ★ A STORE THE READER CLICKED IS ONE STORE, HOWEVER THE FEEDS SPELL IT ★ (§CORE-87's class).
    The P&L renders a labour figure under the canonical ADDRESS and the shifts carry the roster code
    — and a physical store routinely has several codes (a carrier code, a second mapping row, the
    roster's own). Comparing letter-for-letter answers one surface and returns NOTHING on the other,
    which reads as "nobody was paid here". WHICH spellings are one store is not decided here: the
    caller resolves it through `account/store_identity` and hands the set over."""
    codes = [_store_key(c) for c in (store_codes or ())]
    if not codes:
        return []
    merged: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for (store, eid), c in (parts or {}).items():
        if store not in codes:
            continue
        m = merged.setdefault((codes[0], eid), {"store_code": codes[0], "employee_id": eid,
                                                "hours": 0.0, "amount": 0.0, "by_basis": {},
                                                "basis_of_amount": None, "unpriced_hours": 0.0})
        m["hours"] += _num(c.get("hours"))
        m["amount"] += _num(c.get("amount"))
        m["unpriced_hours"] += _num(c.get("unpriced_hours"))
        m["basis_of_amount"] = m["basis_of_amount"] or c.get("basis_of_amount")
        for w, h in (c.get("by_basis") or {}).items():
            m["by_basis"][w] = m["by_basis"].get(w, 0.0) + _num(h)
    return rows_for_store(merged, codes[0], **kw)


def all_rows(parts, **kw) -> Dict[str, list]:
    """{store_code: rows} for every store the ledger holds — the whole-company drill."""
    return {store: rows_for_store(parts, store, **kw)
            for store in {k[0] for k in (parts or {})}}


def unpriced_summary(parts, *, names=None) -> Dict[str, Any]:
    """WHAT THE FIGURES DO NOT CONTAIN: the hours in this ledger that were costed at nothing.

    Published beside every labour figure this ledger explains, so a surface can state that a total
    is understated instead of printing it as complete. Names the people and the stores; derives NO
    dollar, because the dollar is exactly what is not known (a guessed rate would turn a visible gap
    into an invisible error)."""
    nm = names or {}
    by_store: Dict[str, float] = {}
    by_person: Dict[str, Dict[str, Any]] = {}
    total = 0.0
    for (store, eid), c in (parts or {}).items():
        h = _num(c.get("unpriced_hours"))
        if not h:
            continue
        total += h
        by_store[store] = round(by_store.get(store, 0.0) + h, 2)
        p = by_person.setdefault(eid, {"employee_id": eid, "name": nm.get(eid), "hours": 0.0,
                                       "stores": []})
        p["hours"] = round(p["hours"] + h, 2)
        if store not in p["stores"]:
            p["stores"].append(store)
    return {"hours": round(total, 2), "by_store": by_store,
            "people": sorted(by_person.values(), key=lambda r: -r["hours"]),
            "note": ("These hours are counted in the figure's hours and cost it nothing, because the "
                     "roster holds no pay rate or salary for the person. The money figure is "
                     "UNDERSTATED by whatever those hours are worth — no rate is assumed here.")}
