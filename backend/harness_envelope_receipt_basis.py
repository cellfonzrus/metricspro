#!/usr/bin/env python3
"""Management Envelope Receipt — WHICH cash, and WHO counted (index §47).

TWO OWNER ASKS, 2026-10-01, verbatim:
  1. "Management Envelope Receipt should have both reports epay and store cash , use a radio button
     or select box to choose"
  2. "yes include countedby"  — on the gap reported with §44/§45: `counted_by` was the literal string
     "management", so a count recorded THAT management counted and never WHO, while the pickup side
     named the person.

WHY A BASIS, AND WHY IT IS NOT A NEW FORMULA. "The cash figure a basis reconciles against" already had
exactly ONE home — `deposit_recon.cash_for_basis` — with these three formulas:
    total_cash        = t_cash                            the whole drawer   (the historical default)
    store_cash        = max(t_cash - epay_on_cash, 0)      register cash, bill-pay excluded
    bill_payment_cash = epay_on_cash                       the ePay cash only
`envelope_report.expected_cash` now DEREFERENCES that function instead of keeping its own
`t_cash or store_cash` rule, so the receipt and the deposit recon can never disagree about what a
basis means. On the owner's own row (B-559 2026-09-06: t_cash 100 of which epay_on_cash 100) the three
read 100 / 0 / 100 — which is the answer to the "store cash 100 and epay 100, so is it 200?" question:
it was never 200, and store-cash-net is 0.

WHY `counted_by` IS A UUID AND NOT A NAME. §19.34: actor identity is the signed-in uid or NULL, never a
sentinel, from the ONE home `_caller_uid`. Storing a name would reintroduce the sentinel class. But
§19.34 never gave anyone a way to DISPLAY it — every surface renders the raw value through
`actorLabel`, which returns the string unchanged, so actor columns show a RAW UUID
(`/commcalc/daily-commission` "Recorded by", `plan-installments` "by …", `ingest-guard`,
`commission-discrepancy`). `app/core/actors.py` is the missing join, once: uid -> person from
`storeops.app_users`, org-scoped, best-effort, name-only.

AND WHY THE SELECTOR STILL READ ZERO (owner bug 2026-10-02, index §47.8). All of the above shipped
correct, and the receipt showed bill-payment cash 0.00 on every line with store cash carrying the whole
drawer — because BOTH callers of `expected_cash` hand-spelled a `daily_closing` column list that omitted
`epay_on_cash`, the split's one input. `.get()` cannot tell "0 dollars" from "never fetched", so nothing
failed. The class is §19.18's again in its quietest form: the unwired thing was a SELECT LIST. The
columns a pure reader dereferences now live beside it (`envelope_report.CLOSING_COLUMNS`) and every
caller selects that declaration — sections H1-H3 below.

WHAT FAILS THE BUILD HERE: a second basis formula; a basis word or label spelled on the screen or in
the router; the default drifting off the historical figure; an unknown basis folding to 'manual' (which
would render a whole receipt as zeros); the legacy store_cash fallback being lost; the count math
leaving `count_fields`; `counted_by` carrying a sentinel again or not using the one home; a second
uid->name resolver; `core.actors` reading a column it has no business reading, dropping its org scope,
or raising; a caller hand-spelling a daily_closing column list again; the pure module reading a closing
column the contract does not declare; the counted basis not reaching the save handler; a basis without
a column on the screen.

Stdlib only — the pure modules are import-free and exec'd directly; the router is read as text/AST.
"""
import ast
import os
import re
import sys
import types
from app.core.source_segment import source_segment  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROUTER = os.path.join(HERE, "app", "modules", "closing", "router.py")
PAGE = os.path.join(os.path.dirname(HERE), "frontend", "src", "app", "(platform)",
                    "closing", "envelope-report", "page.tsx")

_p = _f = 0


# ── THE TENDER AXIS (§29.15, owner report 2026-12-02) ───────────────────────────────────────────
# "How much cash did this row declare" is now answered from the TENANT'S declared tender axis, not
# from a fixed list of seven columns, so every money reader takes the axis as a REQUIRED argument.
# These fixtures are house-shaped (the tenant declares nothing beyond the built-in seven), so they
# carry the HOUSE axis — and `harness_declared_tender_legs.py` is where a tenant with a second
# declared register is proved.
# The house keys and labels come off `tender_config.STANDARD_DEFS` — the same list the closing axis
# is DERIVED from — and NOT off `closing.router.CANON_TENDERS`: importing the router would pull in
# fastapi, and these harnesses run in a CI job that installs nothing (harness_ci_pipefail_lock).
from app.modules.closing.tender_config import (  # noqa: E402
    STANDARD_DEFS as _SD, declared_axis as _declared_axis)

HOUSE_AXIS = _declared_axis([], [k for (k, _l, _c, _t) in _SD],
                            {k: l for (k, l, _c, _t) in _SD})


def check(name, got, want=None):
    global _p, _f
    ok = bool(got) if want is None else (got == want)
    if ok:
        _p += 1
        print("  PASS  %s" % name)
    else:
        _f += 1
        print("  ✗ %s" % name)
        if want is not None:
            print("        want: %r" % (want,))
        print("        got : %r" % (got,))
    return ok


def code_only(path):
    """The module's CODE, with comments AND docstrings removed.

    A rule of the form "this arithmetic must appear nowhere" has to be able to tell prose from code,
    or the explanation of why the arithmetic is wrong becomes a build failure. Comments are stripped
    by regex; docstrings are blanked by their own AST spans, so an ordinary string literal the code
    actually uses (a column name, a label) is left alone.
    """
    src = read(path)
    tree = ast.parse(src)
    spans = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = getattr(node, "body", None) or []
        if (body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            spans.append((body[0].lineno, body[0].end_lineno))
    lines = src.split("\n")
    for a, b in spans:
        for i in range(a - 1, min(b, len(lines))):
            lines[i] = ""
    return re.sub(r"(?m)^\s*#.*$", "", "\n".join(lines))


def read(p):
    with open(p, "r", encoding="utf-8") as fh:
        return fh.read()


def main():
    # DB-free: stub the one I/O import core.actors needs, then import the pure modules for real.
    m = types.ModuleType("app.core.database")
    m.get_supabase = lambda: (_ for _ in ()).throw(RuntimeError("no db in a harness"))
    sys.modules["app.core.database"] = m
    from app.modules.closing import envelope_report as ER
    from app.modules.closing import deposit_recon as DR
    from app.core import actors as A

    rsrc = read(ROUTER)
    page = read(PAGE)
    # Comments stripped for the "must not appear" rules: this change's own comments legitimately NAME
    # the retired sentinel and the basis keys while explaining them, and a rule that cannot tell prose
    # from code would force the explanation out of the codebase. (Same posture as
    # harness_screen_link_guard's `_CC`.) Rules about what the code must DO read the full source.
    rcode = re.sub(r"(?m)^\s*#.*$", "", rsrc)
    pcode = re.sub(r"(?m)^\s*(//|\*|/\*).*$", "", page)
    pcode = re.sub(r"\{/\*.*?\*/\}", "", pcode, flags=re.S)

    print("=" * 96)
    print("MANAGEMENT ENVELOPE RECEIPT — WHICH CASH, AND WHO COUNTED (index §47)")
    print("=" * 96)

    # ── A. the basis is DEREFERENCED, never a second formula ─────────────────────────────────────
    print("\nA. the basis vocabulary has one home and the receipt dereferences it")
    esrc = read(os.path.join(HERE, "app", "modules", "closing", "envelope_report.py"))
    mig = read(os.path.join(os.path.dirname(HERE), "database", "migrations",
                            "1036_envelope_count_basis.sql"))
    # Bound the body at the NEXT top-level def — not at the first blank line, which falls inside the
    # docstring and truncated the very call this rule exists to find (caught by this harness's own
    # run, 2026-10-01).
    i = esrc.index("def expected_cash(")
    _m = re.search(r"\n(?=def )", esrc[i + 10:])
    body = esrc[i:i + 10 + _m.start()]
    check("expected_cash calls deposit_recon.cash_for_basis", "cash_for_basis(" in body)
    check("...and spells no formula of its own (no bare t_cash - epay arithmetic)",
          re.search(r"t_cash.*-.*epay", body) is None)
    check("every offered basis is one deposit_recon already defines",
          all(b in DR.BASIS_VALUES for b in ER.ENVELOPE_BASES))
    check("'manual' is NOT offered (it has no formula; cash_for_basis returns 0.0 for it)",
          "manual" not in ER.ENVELOPE_BASES)

    # ── B. the owner's own numbers ───────────────────────────────────────────────────────────────
    print("\nB. the owner's live rows")
    row0906 = {"t_cash": 100.0, "store_cash": 100.0, "epay_on_cash": 100.0}
    check("B-559 09/06 total_cash  = 100 (the whole drawer)",
          ER.expected_cash(row0906, HOUSE_AXIS, "total_cash"), 100.0)
    check("B-559 09/06 store_cash  = 0   (all of it was bill-pay cash)",
          ER.expected_cash(row0906, HOUSE_AXIS, "store_cash"), 0.0)
    check("B-559 09/06 bill_payment_cash = 100",
          ER.expected_cash(row0906, HOUSE_AXIS, "bill_payment_cash"), 100.0)
    row0907 = {"t_cash": 1002.0, "store_cash": 1002.0, "epay_on_cash": 230.0}
    check("B-559 09/07 store_cash = 772 — the equip/acc figure the DM actually collected",
          ER.expected_cash(row0907, HOUSE_AXIS, "store_cash"), 772.0)
    check("...and the three bases reconcile: store + billpay == total",
          round(ER.expected_cash(row0907, HOUSE_AXIS, "store_cash")
                + ER.expected_cash(row0907, HOUSE_AXIS, "bill_payment_cash"), 2),
          ER.expected_cash(row0907, HOUSE_AXIS, "total_cash"))

    # ── C/D/E. the default, the degrade, the legacy fallback ─────────────────────────────────────
    print("\nC. the default is the historical figure, and a bad basis degrades to it")
    check("no basis == total_cash == the pre-selector behaviour",
          ER.expected_cash(row0907, HOUSE_AXIS), ER.expected_cash(row0907, HOUSE_AXIS, "total_cash"))
    check("the module's declared default is total_cash", ER.ENVELOPE_BASIS_DEFAULT, "total_cash")
    for bad in ("", None, "manual", "nonsense", "STORE CASH"):
        check("an unrecognised basis %r degrades to the DEFAULT, not to 0" % (bad,),
              ER.expected_cash(row0907, HOUSE_AXIS, bad), 1002.0)
    check("CONTRAST: deposit_recon's own normalizer would have folded it to 'manual'",
          DR._normalize_basis("nonsense"), "manual")
    check("...which would have rendered the receipt as zeros",
          DR.cash_for_basis(1002.0, 230.0, "nonsense"), 0.0)
    legacy = {"store_cash": 250.0, "epay_on_cash": 40.0}
    check("a legacy row with no t_cash keeps the store_cash fallback (total)",
          ER.expected_cash(legacy, HOUSE_AXIS, "total_cash"), 250.0)
    check("...and the fallback feeds the other bases too (store)",
          ER.expected_cash(legacy, HOUSE_AXIS, "store_cash"), 210.0)

    # ── F. the short/over math stays in ONE place ────────────────────────────────────────────────
    print("\nD. the short/over math follows the basis from one place")
    rr = ER.report_row({"id": "r", "close_date": "2026-09-07", "store_code": "B-559",
                        **row0907}, None, None, None, "NJ", HOUSE_AXIS, basis="store_cash")
    check("report_row reports the basis it used", rr["basis"], "store_cash")
    check("declared_cash follows the basis", rr["declared_cash"], 772.0)
    check("both components are reported beside it (so 'why 0?' is answerable)",
          (rr["declared_total_cash"], rr["declared_billpay_cash"]), (1002.0, 230.0))
    cf = ER.count_fields(ER.expected_cash(row0907, HOUSE_AXIS, "store_cash"), 772.0)
    check("counting 772 on the store_cash basis is a MATCH, not a $230 shortage",
          (cf["variance"], cf["status"]), (0.0, "match"))
    cf2 = ER.count_fields(ER.expected_cash(row0907, HOUSE_AXIS, "total_cash"), 772.0)
    check("...while on the whole drawer it reads short by exactly the bill-pay cash",
          (cf2["variance"], cf2["status"]), (-230.0, "short"))

    # ── G. the screen and the router spell no basis word ────────────────────────────────────────
    print("\nE. no basis word or label is spelled outside the pure module")
    check("the endpoint normalizes through the pure module",
          "envelope_report_mod.normalize_envelope_basis(basis)" in rsrc)
    check("the endpoint serves the option list from the pure module, built there",
          "envelope_report_mod.basis_options(" in rsrc)
    check("...and never indexes the label dict itself (the wording stays in ONE place)",
          "ENVELOPE_BASIS_LABELS[" not in rsrc)

    # ── THE PROCESSOR'S NAME IS RESOLVED, NEVER SPELLED (harness_carrier_vocab_guard's class) ────
    # The first cut of this selector wrote 'ePay' into the label, so a Total-side reader would have been
    # told their drawer held "Bill payments (ePay)". The brand has ONE home — the report_labels
    # `processor` term (mig 953) — and these rules keep it there.
    brands = set()
    for mg in sorted(os.listdir(os.path.join(os.path.dirname(HERE), "database", "migrations"))):
        if "_carrier_vocab" in mg or mg.startswith("953"):
            txt = open(os.path.join(os.path.dirname(HERE), "database", "migrations", mg),
                       encoding="utf-8").read()
            brands |= {m.group(1) for m in re.finditer(r"'report_term:\w+',\s*'\w+',\s*'([^']+)'", txt)}
    check("the mig-953 brand list was actually derived (not an empty set that can never fail)",
          len(brands) >= 3 and any(b for b in brands))
    lbl_src = " ".join(ER.ENVELOPE_BASIS_LABELS.values())
    check("no carrier brand is spelled in the pure module's basis labels",
          [b for b in sorted(brands) if b.lower() in lbl_src.lower()], [])
    check("the bill-payment label carries the {processor} SLOT instead", "{processor}" in lbl_src)
    check("the term key is the registry's own, not a new one", ER.ENVELOPE_BASIS_TERM_KEY, "processor")
    check("a resolved term fills the slot",
          ER.basis_label("bill_payment_cash", "ePay"), "Bill payments (ePay) cash only")
    check("...an unresolved term DROPS the parenthetical, never leaving a raw slot",
          ER.basis_label("bill_payment_cash", ""), "Bill payments cash only")
    check("...and never guesses a brand",
          [b for b in sorted(brands) if b.lower() in ER.basis_label("bill_payment_cash", "").lower()], [])
    check("basis_options covers every basis, in order",
          [o["key"] for o in ER.basis_options("ePay")], list(ER.ENVELOPE_BASES))
    check("the endpoint resolves the term through the ONE home",
          "_carrier_term(client, org_id, envelope_report_mod.ENVELOPE_BASIS_TERM_KEY)" in rsrc)
    ct = rsrc[rsrc.index("def _carrier_term("):]
    ct = ct[:ct.index("\n\n\n")] if "\n\n\n" in ct else ct[:600]
    check("..._carrier_term dereferences report_labels.carrier_term, not a hand-rolled lookup",
          "report_labels.carrier_term(client, org_id, key)" in ct.replace("_report_labels.", "report_labels."))
    check("the screen spells no carrier brand at all",
          [b for b in sorted(brands) if b.lower() in pcode.lower()], [])
    for word in ("total_cash", "store_cash", "bill_payment_cash"):
        check("the screen does not hardcode the basis key %r" % word, word not in pcode)
    check("the screen renders the SERVER's option list", "data?.basis_options" in page)

    # ── THE COLUMN THE MATH NEEDS MUST BE THE COLUMN THE QUERY FETCHES (owner bug 2026-10-02) ───
    # The defect: `epay_on_cash` was read by expected_cash and NOT selected by the endpoint, so every
    # row saw None -> 0.0; the ePay basis read $0 everywhere and the store basis read the whole drawer.
    # These rules are BEHAVIOURAL, not spelling checks: a row built from ONLY the columns the endpoint
    # fetches must still produce three DIFFERENT, correct bases. Drop a needed column from the one home
    # and they go red (control I3 proves it).
    print("\nE2. the columns the basis math needs are the columns the endpoint fetches")
    # One spelling of the dereference, for BOTH closing-row readers: `CLOSING_SELECT` is the joined
    # form of CLOSING_COLUMNS (pinned identical in section H1), so a caller cannot re-join the tuple
    # its own way either. H1 names each reader and requires it; this rule is the module-wide floor.
    check("the endpoint builds its select FROM the pure module's column list",
          "envelope_report_mod.CLOSING_SELECT" in rsrc)
    check("...and no longer spells a daily_closing column list of its own",
          '"t_cash,store_cash,envelope_picture,remarks"' not in rsrc)
    for col in ER.BASIS_INPUT_COLUMNS:
        check("the basis input %r is in CLOSING_COLUMNS" % col, col in ER.CLOSING_COLUMNS)
    # THE REGRESSION, exactly as reported: a row as the endpoint would hand it over.
    full = {"id": "r1", "close_date": "2026-09-07", "store_code": "B-559", "store_name": "B-559",
            "store_address": "559 Broadway", "employee_name": "Radhika", "t_cash": 1002.0,
            "store_cash": 1002.0, "epay_on_cash": 230.0, "envelope_picture": None, "remarks": ""}
    fetched = {k: full.get(k) for k in ER.CLOSING_COLUMNS}
    check("a row FETCHED THROUGH CLOSING_COLUMNS still carries the bill-pay figure",
          fetched.get("epay_on_cash"), 230.0)
    check("...total basis = the whole drawer", ER.expected_cash(fetched, HOUSE_AXIS, "total_cash"), 1002.0)
    check("...store basis EXCLUDES bill pay (the reported defect: it read 1002)",
          ER.expected_cash(fetched, HOUSE_AXIS, "store_cash"), 772.0)
    check("...bill-pay basis is the bill-pay cash (the reported defect: it read 0)",
          ER.expected_cash(fetched, HOUSE_AXIS, "bill_payment_cash"), 230.0)
    check("...and the three reconcile: store + billpay == total",
          round(ER.expected_cash(fetched, HOUSE_AXIS, "store_cash") + ER.expected_cash(fetched, HOUSE_AXIS, "bill_payment_cash"), 2),
          ER.expected_cash(fetched, HOUSE_AXIS, "total_cash"))
    check("the three bases are genuinely DIFFERENT on this row (not silently collapsed)",
          len({ER.expected_cash(fetched, HOUSE_AXIS, b) for b in ER.ENVELOPE_BASES}), 3)
    check("every column in CLOSING_COLUMNS is actually read by the module (no dead fetch)",
          [c for c in ER.CLOSING_COLUMNS if ('r.get("%s")' % c) not in esrc and ('"%s"' % c) not in esrc], [])

    # ── H. counted_by ───────────────────────────────────────────────────────────────────────────
    print("\nF. counted_by is the real actor, never a sentinel")
    j = rsrc.index("def save_envelope_count(")
    hbody = rsrc[j:rsrc.index("\n@router", j)]
    check("the handler takes the Authorization header", "authorization: str = Header" in hbody)
    check("it stamps the ONE home _caller_uid", "_caller_uid(authorization)" in hbody)
    check("...imported, not re-implemented",
          "from app.modules.commcalc.router import _caller_uid" in hbody)
    check("it never writes the old 'management' sentinel",
          '"management"' not in re.sub(r"(?m)^\s*#.*$", "", hbody))
    check("an unresolved actor is None (the database's own unknown), not a word",
          re.search(r'"counted_by":\s*\(_caller_uid\(authorization\)\s*or\s*prior\.get\("counted_by"\)\s*or\s*None\)', hbody) is not None)
    check("a prior counter is preserved when this save cannot resolve one",
          'prior.get("counted_by")' in hbody)

    print("\nG. uid -> person has ONE home, and it is safe")
    class FC:
        def __init__(s, rows, raise_it=False):
            s.rows, s.raise_it, s.seen = rows, raise_it, {}
        def schema(s, x): s.seen["schema"] = x; return s
        def table(s, x): s.seen["table"] = x; return s
        def select(s, x): s.seen["select"] = x; return s
        def eq(s, k, v): s.seen[k] = v; return s
        def in_(s, k, v): s.seen["in_" + k] = v; return s
        def execute(s):
            if s.raise_it:
                raise RuntimeError("boom")
            org = s.seen.get("org_id")
            keep = [r for r in s.rows if r.get("org_id") == org]
            return types.SimpleNamespace(data=[{k: v for k, v in r.items() if k != "org_id"} for r in keep])

    U1 = "11111111-1111-1111-1111-111111111111"
    U2 = "22222222-2222-2222-2222-222222222222"
    U3 = "33333333-3333-3333-3333-333333333333"
    rows = [{"org_id": "A", "auth_id": U1, "full_name": "A Person", "email": "a@x.com"},
            {"org_id": "A", "auth_id": U2, "full_name": "", "email": "noname@x.com"},
            {"org_id": "B", "auth_id": U3, "full_name": "Other Org", "email": "o@y.com"}]
    c = FC(rows)
    got = A.actor_names([U1, U2, U3], "A", client=c)
    check("the name wins", got.get(U1), "A Person")
    check("email is the fallback only when there is no name", got.get(U2), "noname@x.com")
    check("ANOTHER ORG's uid never resolves (org-scoped)", U3 in got, False)
    check("only the asked uids are read (no table scan)",
          sorted(c.seen.get("in_auth_id") or []), sorted([U1, U2, U3]))
    check("it reads ONLY the name columns", c.seen.get("select"), "auth_id,full_name,email")
    check("from storeops.app_users", (c.seen.get("schema"), c.seen.get("table")),
          ("storeops", "app_users"))
    check("no uids / no org short-circuits without a read",
          A.actor_names([], "A", client=c) == {} and A.actor_names([U1], "", client=c) == {})
    check("a failed read degrades to {} and never raises",
          A.actor_names([U1], "A", client=FC(rows, raise_it=True)), {})
    check("name_for falls back to the uid rather than printing None",
          (A.name_for(U1, got), A.name_for(U3, got), A.name_for(None, got)),
          ("A Person", U3, None))
    others = [p for p in os.listdir(os.path.join(HERE, "app", "core")) if p.endswith(".py")]
    dupes = [p for p in others if p != "actors.py"
             and "def actor_names(" in read(os.path.join(HERE, "app", "core", p))]
    check("no second uid->name resolver under app/core: %s" % (dupes or "none"), dupes, [])

    # ── THE WIRING (owner bug 2026-10-02) ───────────────────────────────────────────────────────
    # The selector above shipped CORRECT and read 0 anyway: `expected_cash` dereferences
    # `epay_on_cash`, and BOTH of its callers hand-spelled a daily_closing column list that did not
    # include it. `.get()` cannot tell "0 dollars" from "never fetched", so the receipt showed
    # bill-payment cash 0.00 on every line and store cash as the whole drawer, and nothing failed.
    # The class is §19.18's again, in its quietest form: the unwired thing was a SELECT LIST. So the
    # columns a pure reader dereferences are DECLARED beside it and every caller selects that
    # declaration — a reader that starts reading a new column fails this build until the tuple names
    # it, and every caller then fetches it.
    print("\nH1. the columns the basis split reads are DECLARED, and every caller selects them")
    check("CLOSING_COLUMNS is the one column contract, and declares the split's whole input",
          ("epay_on_cash" in ER.CLOSING_COLUMNS and "t_cash" in ER.CLOSING_COLUMNS
           and "store_cash" in ER.CLOSING_COLUMNS), True)
    check("CLOSING_SELECT is DERIVED from it, never a second hand-written list",
          ER.CLOSING_SELECT, ",".join(ER.CLOSING_COLUMNS))
    # THE LOCK: every closing-row key the pure module reads must be in the tuple. `r` is bound to
    # `closing_row or {}` in exactly the functions that take a closing row, so the scan is exact.
    etree = ast.parse(read(os.path.join(HERE, "app", "modules", "closing", "envelope_report.py")))
    row_fns = [n for n in ast.walk(etree)
               if isinstance(n, ast.FunctionDef) and any(a.arg == "closing_row" for a in n.args.args)]
    check("the closing-row readers are discoverable by their `closing_row` parameter",
          {"declared_total_cash", "expected_cash", "report_row"} <= {f.name for f in row_fns}, True)
    undeclared = sorted({
        c.args[0].value
        for f in row_fns for c in ast.walk(f)
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "get"
        and isinstance(c.func.value, ast.Name) and c.func.value.id in ("r", "closing_row")
        and c.args and isinstance(c.args[0], ast.Constant) and isinstance(c.args[0].value, str)
        and c.args[0].value not in ER.CLOSING_COLUMNS})
    check("no closing-row column is read without being declared (add it to CLOSING_COLUMNS): %s"
          % (undeclared or "none"), undeclared, [])
    # THE LOCK: no caller hand-spells a column list for the rows it feeds to those readers.
    rtree = ast.parse(rsrc)
    callers = [n for n in ast.walk(rtree)
               if isinstance(n, ast.FunctionDef)
               and any(isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                       # `count_row_fields` (mig 1036) is how the save handler now dereferences the
                       # basis math — the rename must not make that handler invisible to this lock.
                       and c.func.attr in ("report_row", "expected_cash", "declared_components",
                                           "count_row_fields")
                       and isinstance(c.func.value, ast.Name)
                       and c.func.value.id == "envelope_report_mod"
                       for c in ast.walk(n))]
    check("the router's envelope-receipt handlers are discoverable",
          {"envelope_report", "save_envelope_count"} <= {f.name for f in callers}, True)
    for f in callers:
        body = source_segment(rsrc, f) or ""
        if 'table("daily_closing")' not in body:
            continue        # a handler that reads no closing row has no column list to get wrong
        check("`%s` selects envelope_report.CLOSING_SELECT" % f.name,
              "envelope_report_mod.CLOSING_SELECT" in body, True)
        rest = body.replace("envelope_report_mod.CLOSING_SELECT", "")
        check("`%s` spells no daily_closing money column of its own" % f.name,
              [c for c in ("t_cash", "epay_on_cash", "store_cash") if '"%s,' % c in rest
               or ',%s"' % c in rest or ',%s,' % c in rest], [])
    # The SIBLING consumer of the same formulas must fetch the same column — one of the two paths
    # fixed and the other not is the same defect wearing a hat.
    check("deposit_recon's own query carries the split's input too",
          'select("store_code,close_date,t_cash,store_cash,epay_on_cash")'
          in read(os.path.join(HERE, "app", "modules", "closing", "deposit_recon.py")), True)

    print("\nH2. a count is scored on the basis the counter was looking at")
    # Counting the bill-payment or store basis against the whole drawer reads as a huge shortage —
    # and a shortage can become a CHARGEBACK against the rep. The basis has to reach the handler.
    check("EnvelopeCountIn accepts a basis",
          re.search(r"class EnvelopeCountIn\(LaxModel\):(.|\n)*?\n\n", rsrc).group(0).count("basis") >= 1, True)
    check("the save handler hands the basis to the pure module, never scoring it itself",
          "count_row_fields(crow, payload.counted_amount,\n" in hbody
          and "_org_tender_axis(client, org_id),\n" in hbody
          and "payload.tolerance, payload.basis)" in hbody
          and "payload.basis)" in hbody, True)
    check("...and no longer composes expected_cash + count_fields on its own (one call, mig 1036)",
          [x for x in ("expected_cash(", "count_fields(") if x in hbody], [])
    check("an absent basis still means the historical default (every stored count keeps its meaning)",
          ER.expected_cash(row0907, HOUSE_AXIS, None), ER.expected_cash(row0907, HOUSE_AXIS, "total_cash"))
    check("the screen sends the basis it is showing",
          "basis," in page.split("api('/api/v1/closing/envelope-count'")[1][:900], True)

    print("\nH3. every basis stands beside the chosen one, on screen and in the export")
    rr3 = ER.report_row({"id": "r", **row0907}, None, None, None, "NJ", HOUSE_AXIS, basis="bill_payment_cash")
    check("report_row carries a figure per basis, keyed by basis",
          rr3["declared"], {"total_cash": 1002.0, "store_cash": 772.0, "bill_payment_cash": 230.0})
    check("the flat keys the payload has carried since 2026-10-01 still answer",
          (rr3["declared_total_cash"], rr3["declared_billpay_cash"]), (1002.0, 230.0))
    check("basis_options carries the column-header form of the same words",
          [o["short"] for o in ER.basis_options("ePay")],
          ["Total cash", "Store cash", "Bill payments (ePay)"])
    check("...with the same slot rule — an unresolved term drops the parenthetical",
          [o["short"] for o in ER.basis_options("")][2], "Bill payments")
    check("the screen renders a column per SERVER option, spelling no basis key",
          "basisCols" in pcode and "r.declared?.[b.key]" in pcode, True)

    # ── THE CASH IS NAMED FOR WHAT IT IS (owner 2026-10-02, index §47.9) ───────────────────────
    # Owner: "Store cash in DM Verify is the total cash in the store, need one more field which shows
    # the store cash - which is total store cash - epay cash as declared by the users". The day-1
    # `store_cash` column holds the WHOLE drawer for a mig103+ row and EXCLUDES the bill-payment cash
    # for a pre-mig103 one — one column, two meanings — while the rest of the platform already defines
    # store cash as the NET figure. A surface that has to show both must not be the place that decides
    # what either one is, so the SPLIT has one home beside the formulas and every surface reads it.
    print("\nI1. the cash split has ONE home, and every surface dereferences it")
    check("deposit_recon.cash_components is the split, and it IS cash_for_basis",
          all(DR.cash_components(1002.0, 230.0)[b] == DR.cash_for_basis(1002.0, 230.0, b)
              for b in DR.DERIVED_BASES), True)
    check("...covering every basis that has a formula, and no 'manual'",
          sorted(DR.cash_components(1002.0, 230.0)), sorted(DR.DERIVED_BASES))
    check("the envelope receipt dereferences it (not its own loop over expected_cash)",
          "deposit_recon.cash_components(" in read(
              os.path.join(HERE, "app", "modules", "closing", "envelope_report.py")), True)
    check("/closing/summary dereferences it too — one derivation, two screens",
          rsrc.count("deposit_recon.cash_components(") >= 2, True)
    # THE LOCK: nobody re-derives the net. An AST scan for "a cash total MINUS something ePay" —
    # comments and docstrings legitimately explain the formula (that is where the one home is named),
    # so the scan is over expressions, not text. The bill-pay recon's own `declared - processor`
    # variances are a different question and do not match (their LEFT side is the ePay figure).
    def net_derivations_in(src):
        out = []
        for n in ast.walk(ast.parse(src)):
            if not (isinstance(n, ast.BinOp) and isinstance(n.op, ast.Sub)):
                continue
            left = (source_segment(src, n.left) or "").lower()
            right = (source_segment(src, n.right) or "").lower()
            if "epay" in right and any(w in left for w in ("t_cash", "store_cash", "total", "drawer")):
                out.append(source_segment(src, n))
        return out

    def net_derivations(path):
        return net_derivations_in(read(path))

    _closing = os.path.join(HERE, "app", "modules", "closing")
    check("the ONE home derives the net, and it is cash_for_basis",
          net_derivations(os.path.join(_closing, "deposit_recon.py")), ["_f(t_cash) - _f(epay_cash)"])
    for mod in ("router.py", "envelope_report.py", "verified_overlay.py", "pickup_actual.py"):
        check("`closing/%s` does not derive the net itself" % mod,
              net_derivations(os.path.join(_closing, mod)), [])
    check("...and money_recon reads the named drawer instead of repeating its expression",
          'closing_cash = totals["total_store_cash"]' in rsrc, True)

    print("\nI2. DM Verify names the drawer and shows the net beside it")
    dmv = read(os.path.join(os.path.dirname(HERE), "frontend", "src", "components",
                            "DailyClosingVerify.tsx"))
    dmv_code = re.sub(r"(?m)^\s*(//|\*|/\*).*$", "", dmv)
    dmv_code = re.sub(r"\{/\*.*?\*/\}", "", dmv_code, flags=re.S)
    # THE RULE, stated as what must NOT be on the screen: the raw `store_cash` field is the column
    # with two meanings (the drawer for a modern row, the net for a legacy one), so DM Verify must
    # never RENDER it — every figure it shows comes from the server's named keys. Spelled as the
    # render expressions themselves so the rule cannot be satisfied by the phrase existing elsewhere
    # in the file (which is exactly how a looser first cut of this check failed to bite).
    _raw_renders = [x for x in ("fmt(t.store_cash)", "fmt(r.store_cash)", "=> r.store_cash ",
                                "r.totals?.store_cash ", "r.totals_original.store_cash",
                                "totals_original ? r.totals_original.store_cash")
                    if x in dmv_code]
    check("DM Verify renders the two-meaning `store_cash` column NOWHERE: %s" % (_raw_renders or "none"),
          _raw_renders, [])
    check("the drawer is labelled as a TOTAL and read from the named key",
          '"Total store cash" value={fmt(t.total_store_cash)}' in dmv_code, True)
    check("the net figure has its own column, read from the server's named key",
          '"Store cash" value={fmt(t.store_cash_net)}' in dmv_code, True)
    check("the per-rep table reads the server's split, not the raw column",
          "_cash_split?.total_cash" in dmv_code and "_cash_split?.store_cash" in dmv_code, True)
    check("the screen derives NEITHER figure itself",
          [x for x in ("- t.epay_on_cash", "- r.epay_on_cash", "-t.epay_on_cash")
           if x in dmv_code.replace(" ", " ")], [])
    check("the DM's correction field is named for what it corrects (the cash TOTAL)",
          'Lbl t="Total store cash"' in dmv_code, True)
    check("...and prefills from the drawer, so a legacy store's DM is not shown the net as a total",
          "t.total_store_cash ?? t.store_cash" in dmv_code, True)

    print("\nI3. the live-form mirror cannot drift, and is the only copy on the frontend")
    # A half-filled SUBMIT form has no server figure to read, so the net is computed in the browser
    # (owner 2026-10-02: "add the store cash box on the daily closing also, which will be calculated
    # and greyed out"). That is the ONE legitimate frontend derivation, so it has one home and this
    # rule keeps it honest against deposit_recon's.
    FE = os.path.join(os.path.dirname(HERE), "frontend", "src")
    mirror = read(os.path.join(FE, "lib", "cash-basis.ts"))
    check("the mirror names the backend home it mirrors",
          "deposit_recon.cash_components" in mirror, True)
    check("the mirror's bases are deposit_recon's, exactly",
          sorted(re.findall(r"^\s{4}(\w+):", mirror, re.M)), sorted(DR.DERIVED_BASES))
    check("the mirror's net is max(total - billPay, 0) — the same formula, floored the same way",
          "Math.max(total - billPay, 0)" in mirror, True)
    check("...and the total / bill-payment legs are pass-throughs, as they are in the one home",
          "total_cash: total" in mirror and "bill_payment_cash: billPay" in mirror, True)
    check("the mirror rounds to cents like the backend's _f",
          "Math.round(" in mirror and "100) / 100" in mirror, True)
    # THE LOCK: no SECOND copy of this arithmetic anywhere under frontend/src. Comments may explain it.
    second_copies = []
    for root, _dirs, files in os.walk(FE):
        for fn in files:
            if not fn.endswith((".ts", ".tsx")) or fn == "cash-basis.ts":
                continue
            fp = os.path.join(root, fn)
            body = re.sub(r"(?m)^\s*(//|\*|/\*).*$", "", read(fp))
            body = re.sub(r"\{/\*.*?\*/\}", "", body, flags=re.S)
            # The operand char class allows parens/spaces so `enteredCash - (parseFloat(x) || 0)`
            # matches too — a first cut stopped at the `(` and the rule missed exactly that shape.
            for mm in re.finditer(r"(?:t_cash|total_cash|enteredCash|total_store_cash)"
                                  r"[\w.?\[\]'\"() |]*\s-\s[\w.?\[\]'\"() |]*epay", body):
                second_copies.append("%s: %s" % (os.path.relpath(fp, FE), mm.group(0)))
    check("no second copy of the net subtraction under frontend/src: %s" % (second_copies or "none"),
          second_copies, [])
    submit = read(os.path.join(FE, "components", "ClosingSubmitForm.tsx"))
    check("the daily-closing form READS the mirror",
          "from '@/lib/cash-basis'" in submit and "storeCashNet(" in submit, True)
    check("...and shows it read-only (calculated, greyed — never a field the rep can type into)",
          re.search(r"Store cash \(total cash less bill payments[^<]*<div style=\{\{ \.\.\.inp,"
                    r" background: 'var\(--surface2\)'", submit, re.S) is not None, True)
    check("...and never SUBMITS it (the server recomputes from t_cash and epay_on_cash)",
          "store_cash:" not in re.sub(r"(?m)^\s*//.*$", "", submit), True)

    print("\nI4. a row rebuilt from ONLY the fetched columns still answers all three bases")
    # The behavioural form of H1's rule, and the one that would have caught the 2026-10-02 defect on
    # its own: take the column contract, build a row from NOTHING ELSE, and the bases must differ.
    _fetched_row = {c: {"t_cash": 1002.0, "epay_on_cash": 230.0}.get(c, None) for c in ER.CLOSING_COLUMNS}
    check("a row carrying only CLOSING_COLUMNS yields three DIFFERENT, reconciling bases",
          ER.declared_components(_fetched_row, HOUSE_AXIS),
          {"total_cash": 1002.0, "store_cash": 772.0, "bill_payment_cash": 230.0})
    check("...and nothing the contract fetches is unread by the module",
          [c for c in ER.CLOSING_COLUMNS
           if c not in read(os.path.join(HERE, "app", "modules", "closing", "envelope_report.py"))], [])

    # ── I. armed negative controls ──────────────────────────────────────────────────────────────
    # ── A STORED COUNT SAYS WHICH CASH IT COUNTED (owner 2026-10-02, mig 1036, index §47.10) ──
    # The item #348 reported open rather than fixed. H2 above fixed the SCORING; the row itself
    # stayed silent about its basis, so two rows reading "short $230" could be shortages in two
    # different cashes — each self-consistent, both indistinguishable on a report.
    #
    # THE CLASS: a row recorded an AMOUNT without the QUESTION it answered. The fix is not a field
    # added at the call site — it is that the amounts and the basis come from ONE call, so a stored
    # amount CANNOT be written without its basis. And the absent basis of a pre-migration row is
    # resolved in ONE place that says it was never recorded, instead of being backfilled into a
    # claim nobody made.
    print("\nK1. the amounts and the basis are written by ONE call")
    k_row = {"t_cash": 1002.0, "epay_on_cash": 230.0}
    kf = ER.count_row_fields(k_row, 772.0, HOUSE_AXIS, 0.0, "store_cash")
    check("count_row_fields scores on the basis given",
          (kf["expected_amount"], kf["variance"], kf["status"]), (772.0, 0.0, "match"))
    check("...and records WHICH basis, under the column's own name",
          kf[ER.COUNT_BASIS_COLUMN], "store_cash")
    check("the amounts are still count_fields' own verdict, not a second truth table",
          {k: v for k, v in kf.items() if k != ER.COUNT_BASIS_COLUMN},
          ER.count_fields(ER.expected_cash(k_row, HOUSE_AXIS, "store_cash"), 772.0))
    check("the SAME count on the whole drawer is a $230 shortage — the two questions differ",
          ER.count_row_fields(k_row, 772.0, HOUSE_AXIS, 0.0, "total_cash")["variance"], -230.0)
    check("...and each row now says which of them it was",
          (ER.count_row_fields(k_row, 772.0, HOUSE_AXIS, 0.0, "total_cash")[ER.COUNT_BASIS_COLUMN],
           ER.count_row_fields(k_row, 772.0, HOUSE_AXIS, 0.0, "store_cash")[ER.COUNT_BASIS_COLUMN]),
          ("total_cash", "store_cash"))
    check("an absent basis still means the historical default — stored meanings are unchanged",
          ER.count_row_fields(k_row, 772.0, HOUSE_AXIS)[ER.COUNT_BASIS_COLUMN], ER.ENVELOPE_BASIS_DEFAULT)
    check("an unrecognised basis degrades to the default, never to a formula-less word",
          ER.count_row_fields(k_row, 772.0, HOUSE_AXIS, 0.0, "manual")[ER.COUNT_BASIS_COLUMN],
          ER.ENVELOPE_BASIS_DEFAULT)
    check("count_fields itself is UNCHANGED — the shared truth table carries no basis key",
          "basis" in ER.count_fields(100.0, 100.0), False)
    check("...which is why the credit-recon and pickup_actual callers are unaffected",
          sorted(ER.count_fields(100.0, 90.0)),
          ["counted_amount", "expected_amount", "status", "variance"])

    print("\nK2. a NULL basis is resolved in one place, and never backfilled into a claim")
    check("a recorded basis reads back as recorded",
          ER.counted_basis({"basis": "bill_payment_cash"}),
          {"basis": "bill_payment_cash", "recorded": True, "label": "bill_payment_cash"})
    check("a pre-migration row resolves to the historical default and says it was NOT recorded",
          ER.counted_basis({"counted_amount": 500.0}),
          {"basis": ER.ENVELOPE_BASIS_DEFAULT, "recorded": False,
           "label": ER.ENVELOPE_BASIS_DEFAULT})
    check("a SQL NULL reads the same as a missing key (both are 'nobody recorded this')",
          ER.counted_basis({"basis": None}), ER.counted_basis({}))
    check("an unknown word is not passed through as though it were a basis",
          ER.counted_basis({"basis": "whatever"})["recorded"], False)
    check("the resolver never invents a basis the math has no formula for",
          ER.counted_basis({"basis": "whatever"})["basis"] in ER.ENVELOPE_BASES, True)
    check("the migration does NOT backfill the column (absence is never a guess)",
          [w for w in ("UPDATE commcalc.envelope_count", "SET basis") if w in mig], [])
    check("...and the column is nullable, so a row may honestly record nothing",
          "ADD COLUMN IF NOT EXISTS basis TEXT" in mig and "NOT NULL" not in mig.split("ADD COLUMN")[1].split("\n")[0],
          True)

    print("\nK3. the database cannot hold a basis the math cannot compute")
    check("the migration constrains the column to the bases that have formulas",
          sorted(re.findall(r"'(total_cash|store_cash|bill_payment_cash)'", mig)) ==
          sorted(ER.ENVELOPE_BASES), True)
    check("...and the CHECK admits NULL, which is how 'not recorded' is spelled",
          "basis IS NULL OR basis IN" in mig)
    check("the CHECK and ENVELOPE_BASES cannot drift apart (this rule is the tie)",
          {b for b in re.findall(r"basis IN \(([^)]*)\)", mig)[0].replace("'", "").split(", ")},
          set(ER.ENVELOPE_BASES))
    check("the migration is additive and idempotent, as the house requires",
          ("IF NOT EXISTS" in mig and "-- REVERT:" in mig
           and "DROP TABLE" not in mig.split("-- REVERT:")[0]), True)

    print("\nK4. the receipt shows which basis a count used — and when it is worth saying")
    rrk = ER.report_row({"id": "r", **k_row},
                        {"counted_amount": 772.0, "expected_amount": 772.0, "variance": 0.0,
                         "status": "match", "basis": "store_cash"},
                        None, None, "NJ", HOUSE_AXIS, basis="total_cash")
    check("a counted row carries the STORED count's basis",
          rrk.get("counted_basis"), {"basis": "store_cash", "recorded": True, "label": "store_cash"})
    check("...distinct from the basis the LINE is being viewed on (they differ here)",
          (rrk["basis"], (rrk.get("counted_basis") or {}).get("basis")), ("total_cash", "store_cash"))
    check("an UNCOUNTED row carries no basis at all — never a default pretending to be one",
          ER.report_row({"id": "r", **k_row}, None, None, None, "NJ", HOUSE_AXIS).get("counted_basis") is None
          # ...and the key EXISTS, so a reader cannot mistake "uncounted" for "this build
          # stopped carrying the basis" — the two are different facts.
          and "counted_basis" in ER.report_row({"id": "r", **k_row}, None, None, None, "NJ", HOUSE_AXIS))
    check("a counted row with no stored basis says so on the row",
          (ER.report_row({"id": "r", **k_row}, {"counted_amount": 1.0}, None, None, "NJ", HOUSE_AXIS)
           .get("counted_basis") or {}).get("recorded"), False)
    check("the screen reads the stored basis off the row, not out of its own head",
          "r.counted_basis" in pcode)
    check("...and words it with the SERVER's label for that key, spelling no basis word",
          "basisCols.find(b => b.key === key)" in pcode)
    check("it is shown exactly when it differs from the view, or was never recorded",
          "!r.counted_basis.recorded || r.counted_basis.basis !== basis" in pcode)
    check("the export carries the basis AND whether it was recorded, as separate columns",
          "'Counted on'" in pcode and "'Counted on — recorded'" in pcode, True)

    print("\nK5. an unapplied migration degrades loudly, never silently")
    check("the save retries without the basis rather than failing a working screen",
          "COUNT_BASIS_COLUMN not in str(e)" in hbody and "raise" in hbody, True)
    check("...and only for THAT error — any other upsert failure still raises",
          hbody.count("raise\n") >= 1, True)
    check("the reply SAYS whether the basis was stored (never a silent omission)",
          '"basis_stored": basis_stored' in hbody)
    check("the warning names the migration to run",
          "run migration 1036" in hbody)

    print("\nJ. CONTROLS — each rule goes RED with the defect patched back in")
    check("CONTROL: the pre-fix handler's sentinel would be caught",
          '"management"' in '"counted_by": (payload.counted_by or prior or "management"),')
    check("CONTROL: a hand-written basis formula instead of the dereference → RED",
          re.search(r"t_cash.*-.*epay", "    return max(_f(r.get('t_cash')) - _f(r.get('epay_on_cash')), 0)") is not None)
    check("CONTROL: a basis key hardcoded on the screen → RED",
          "store_cash" in '<option value="store_cash">Store cash</option>')
    check("CONTROL: folding an unknown basis to deposit_recon's 'manual' would zero a receipt",
          DR.cash_for_basis(1002.0, 230.0, DR._normalize_basis("typo")), 0.0)
    check("CONTROL: a resolver that ignored org_id would leak another org's person",
          [r for r in rows if r["auth_id"] == U3][0]["full_name"], "Other Org")
    # The brand rules, armed: the label as it SHIPPED (and as the vocab guard caught it) must trip them.
    shipped = "Bill payments (ePay) cash only"
    check("CONTROL: the brand written into the label → RED",
          [b for b in sorted(brands) if b.lower() in shipped.lower()] != [])
    check("CONTROL: a label that kept the slot unfilled → RED (a raw {processor} reaches the reader)",
          "{processor}" in ER.ENVELOPE_BASIS_LABELS["bill_payment_cash"].replace("{processor}", "{processor}")
          and "{processor}" not in ER.basis_label("bill_payment_cash", "ePay"))
    check("CONTROL: the endpoint going back to indexing the label dict → RED",
          "ENVELOPE_BASIS_LABELS[" in 'x = envelope_report_mod.ENVELOPE_BASIS_LABELS[b]')
    # The WIRING rules, armed with the select list exactly as it shipped on 2026-10-01.
    shipped_select = ('.select("id,close_date,store_code,store_name,store_address,employee_name,"\n'
                      '        "t_cash,store_cash,envelope_picture,remarks")')
    check("CONTROL: the hand-spelled select list → RED",
          "envelope_report_mod.CLOSING_SELECT" not in shipped_select
          and [c for c in ("t_cash", "epay_on_cash", "store_cash")
               if '"%s,' % c in shipped_select or ',%s,' % c in shipped_select] != [])
    check("CONTROL: and it is exactly what the owner saw — bill-pay 0, store cash = the whole drawer",
          (ER.expected_cash({"t_cash": 1002.0}, HOUSE_AXIS, "bill_payment_cash"),
           ER.expected_cash({"t_cash": 1002.0}, HOUSE_AXIS, "store_cash")), (0.0, 1002.0))
    check("CONTROL: a reader that starts reading an undeclared column → RED",
          "dm_epay_cash" not in ER.CLOSING_COLUMNS)
    # The naming rules, armed with the label and the derivation exactly as they stood on 2026-10-01.
    # The naming rules, armed against the screen exactly as it stood before this change.
    _shipped_tile = '<Stat label="Store cash" value={fmt(t.store_cash)} />'
    check("CONTROL: the shipped tile rendered the two-meaning column → RED",
          [x for x in ("fmt(t.store_cash)",) if x in _shipped_tile] != [])
    check("CONTROL: ...and it is not the named drawer the rule requires",
          '"Total store cash" value={fmt(t.total_store_cash)}' not in _shipped_tile)
    check("CONTROL: a screen deriving the net itself → RED",
          [x for x in ("- t.epay_on_cash",) if x in "{fmt(t.store_cash - t.epay_on_cash)}"] != [])
    check("CONTROL: the scan SEES a caller that sneaks the subtraction back in",
          net_derivations_in('x = totals["store_cash"] - totals["epay_on_cash"]'),
          ['totals["store_cash"] - totals["epay_on_cash"]'])
    check("CONTROL: ...and leaves the bill-pay recon's own declared-vs-processor variance alone",
          net_derivations_in("v = closing_epay - pos_billpay"), [])
    check("CONTROL: a form inlining the subtraction instead of the mirror → RED",
          [x for x in (re.search(r"(?:t_cash|total_cash|enteredCash|total_store_cash)"
                                 r"[\w.?\[\]'\"() |]*\s-\s[\w.?\[\]'\"() |]*epay",
                                 "{fmt(enteredCash - (parseFloat(f.epay_on_cash) || 0))}"),)
           if x] != [])
    check("CONTROL: a row built WITHOUT the contract collapses the bases (the shipped defect)",
          ER.declared_components({"t_cash": 1002.0}, HOUSE_AXIS),
          {"total_cash": 1002.0, "store_cash": 1002.0, "bill_payment_cash": 0.0})
    check("CONTROL: the legacy column read as a total is WRONG for a legacy row, and the split says so",
          DR.cash_components(round(80.0 + 30.0, 2), 30.0),
          {"total_cash": 110.0, "store_cash": 80.0, "bill_payment_cash": 30.0})
    # I3 — the owner's bug, reproduced: drop the column from the fetch and watch the two non-default
    # bases collapse onto the whole drawer and zero, which is exactly what was on screen.
    _broken = {k: full.get(k) for k in ER.CLOSING_COLUMNS if k != "epay_on_cash"}
    check("CONTROL: epay_on_cash missing from the fetch → store basis reads the WHOLE DRAWER",
          ER.expected_cash(_broken, HOUSE_AXIS, "store_cash"), 1002.0)
    check("CONTROL: ...and the ePay basis reads ZERO on every envelope",
          ER.expected_cash(_broken, HOUSE_AXIS, "bill_payment_cash"), 0.0)
    check("CONTROL: ...while the DEFAULT basis stays right, which is why it shipped unnoticed",
          ER.expected_cash(_broken, HOUSE_AXIS, "total_cash"), 1002.0)

    # K's controls — the shipped-silent row, and each way the fix could un-wire.
    check("CONTROL: the handler composing the pair itself again → RED",
          [x for x in ("expected_cash(", "count_fields(")
           if x in '_b = normalize_envelope_basis(payload.basis)\n'
                   'expected = envelope_report_mod.expected_cash(crow, _b)\n'
                   'cf = envelope_report_mod.count_fields(expected, payload.counted_amount)'] != [])
    check("CONTROL: a stored row that records no basis is NOT reported as a recorded one",
          ER.counted_basis({"counted_amount": 500.0})["recorded"], False)
    check("CONTROL: the shipped row was silent — the column it needs did not exist on it",
          ER.COUNT_BASIS_COLUMN in {"expected_amount", "counted_amount", "variance", "status"}, False)
    check("CONTROL: a backfill statement in the migration → RED",
          [w for w in ("UPDATE commcalc.envelope_count", "SET basis")
           if w in "UPDATE commcalc.envelope_count SET basis = 'total_cash' WHERE basis IS NULL;"] != [])
    check("CONTROL: the CHECK drifting off ENVELOPE_BASES → RED",
          {b for b in re.findall(r"basis IN \(([^)]*)\)",
                                 "CHECK (basis IS NULL OR basis IN ('total_cash', 'manual'))")[0]
           .replace("'", "").split(", ")} == set(ER.ENVELOPE_BASES), False)
    check("CONTROL: a bare `except Exception: pass` around the upsert → RED (a silent omission)",
          "COUNT_BASIS_COLUMN not in str(e)" in
          "try:\n    saved = _ec.upsert(body).execute()\nexcept Exception:\n    pass", False)
    check("CONTROL: the screen spelling a basis word instead of asking the server → RED",
          [w for w in ER.ENVELOPE_BASES
           if w in "{r.counted_basis.basis === 'store_cash' ? 'Store cash' : 'Total cash'}"] != [])
    check("CONTROL: showing the basis on EVERY row (noise) is not what the rule accepts",
          "!r.counted_basis.recorded || r.counted_basis.basis !== basis" in
          "{r.counted_basis && <div>counted on {basisShort(r.counted_basis.basis)}</div>}", False)

    # ══ L. ONE DRAWER RULE, DEREFERENCED — AND LOCKED SO IT CANNOT UN-WIRE ══════════════════════
    # OWNER BUG REPORT 2026-10-02 (Cash Pickup read a $258 shortage that was the bill-pay cash).
    # Behind it: "how much cash did this row declare, and how much of it was bill payments" was
    # re-derived by hand at six call sites, each carrying its own version of the mig-103 era rule —
    # three of them answered for one era only, so all 89 pre-mig-103 rows declared $0.00 of bill-pay
    # cash while 78 of them hold a real `epay_cash` leg (one $744.00).
    #
    # §19.18's lesson is that writing the shared home and leaving callers unwired is not a fix at
    # all. So these rules fail the BUILD if a caller stops dereferencing it, or if a seventh copy
    # appears. They read the comment-stripped source, so the prose above may still name the columns.
    print("\n── L. the declared drawer / bill-pay split has ONE home, and every caller reads it ──")
    _mod = lambda n: os.path.join(HERE, "app", "modules", "closing", n)          # noqa: E731
    _ap_src, _bp_src = code_only(_mod("attention_providers.py")), code_only(_mod("billpay_pickup.py"))
    _r_code, _er_code = code_only(_mod("router.py")), code_only(_mod("envelope_report.py"))
    check("the era test itself is the pure module's, over every mig-103 column",
          ER.is_modern_row({"epay_on_cash": 1.0}) is True
          and ER.is_modern_row({"t_zelle": 0.0}) is True
          and ER.is_modern_row({"store_cash": 99.0, "epay_cash": 1.0}) is False)
    check("the drawer is the whole drawer in BOTH eras — the 2026-10-02 regression",
          (ER.declared_total_cash({"t_cash": 273.0, "store_cash": 273.0, "epay_cash": 0.0,
                                   "epay_on_cash": 258.0}, HOUSE_AXIS),
           ER.declared_total_cash({"store_cash": 10.0, "epay_cash": 744.0}, HOUSE_AXIS)), (273.0, 754.0))
    check("and so is the bill-pay subset of it — where every raw `epay_on_cash` read $0.00",
          (ER.declared_billpay_cash({"t_cash": 273.0, "epay_on_cash": 258.0}),
           ER.declared_billpay_cash({"store_cash": 10.0, "epay_cash": 744.0})), (258.0, 744.0))
    check("the mig-103+ era is untouched: the day-1 `store_cash` fallback still applies",
          ER.declared_total_cash({"t_cash": 0, "store_cash": 450.0, "epay_on_cash": 1.0}, HOUSE_AXIS), 450.0)
    # NO CALLER RE-DERIVES THE SUM. `store_cash + epay_cash` is the pre-mig-103 drawer; the only
    # place that arithmetic may appear is inside `declared_total_cash` itself.
    # ADDING the two legacy cash columns is the signature of a hand-rolled era rule. A line that
    # merely LISTS them (a column tuple, a SELECT, an allowed-keys set) is not arithmetic and is not
    # matched; a line that adds them is, wherever it is.
    _legacy_sum = re.compile(
        r"(store_cash[^\n]{0,60}\+[^\n]{0,60}epay_cash|epay_cash[^\n]{0,60}\+[^\n]{0,60}store_cash)")
    # ── EXPLICITLY EXCUSED, with the reason — the house rule is "fixed or explicitly excused", and
    #    an excuse that is not written down is just an un-wired caller waiting to be found again.
    #    Each entry is a code fragment that MUST still be present; if one disappears the rule below
    #    fails, so a stale excuse cannot sit here forever pretending to protect something.
    _excused = {
        # create_row's WRITE-TIME fold: the inbound payload may carry either era's field names, and
        # this is where the two are reconciled INTO `t_cash`. It is the origin of the invariant the
        # read-side home relies on, not a second reading of a stored row.
        '_money(payload.get("store_cash")) + _money(payload.get("epay_cash"))':
            "create_row: the write-time fold that establishes t_cash",
        # /closing/summary's named cash split operates on an AGGREGATED totals dict, not a row, so
        # the row-level home does not apply. Σ(store_cash) + Σ(epay_cash) IS Σ(declared_total_cash)
        # in both eras — the legacy columns are zeroed per row by create_row for a mig-103+ row and
        # hold the real split for a pre-mig-103 one — so this agrees with the home by construction.
        'round(_f(tt.get("epay_cash")) + _f(tt.get("store_cash")) + _f(tt.get("t_cash_custom")), 2)':
            "/closing/summary: the same sum over a totals dict, which the home cannot take",
        # …and since 2026-12-02 that sum carries the THIRD term the tenant's declaration adds:
        # Σ(t_cash_custom) is the declared cash leg outside the built-in column, so the aggregate is
        # Σ(declared_total_cash) in both eras AND for a tenant with a second register (§29.15).
    }
    for _label, _src in (("closing/router", _r_code), ("closing/attention_providers", _ap_src),
                         ("closing/billpay_pickup", _bp_src)):
        _hits = [ln.strip() for ln in _src.splitlines()
                 if _legacy_sum.search(ln) and not any(x in ln for x in _excused)]
        check("%s adds the two legacy cash columns nowhere of its own" % _label, _hits, [])
    for _frag, _why in sorted(_excused.items()):
        check("the excuse for %r is still real (the code it excuses is still there)" % _why,
              _frag in _r_code)
    check("control: that scan really bites — the line a re-wired caller would write is caught",
          bool(_legacy_sum.search('cash = _f(r.get("store_cash")) + _f(r.get("epay_cash"))')))
    check("control: and a LIST of the two columns is correctly NOT treated as arithmetic",
          _legacy_sum.search('"t_cash,store_cash,epay_cash,epay_on_cash"') is None)
    check("the home is where the legacy bill-pay leg is actually read into the drawer",
          '_f(r.get("epay_cash"))' in _er_code and "def declared_total_cash" in _er_code)
    # NO CALLER READS THE SUBSET COLUMN RAW for a declared-bill-pay figure. The two sites that may
    # name it are the pure home and the router's per-tender display helper, which reads it through
    # the home and keeps `has_t` only for the other six tenders.
    # The floor is THREE drawer reads in the router since 2026-12-02, not four: the fourth was the
    # per-tender display helper, whose era body MOVED INTO the home as `standard_tender_amounts`
    # (§29.15) — the count fell because a caller stopped having its own copy, which is this lock's
    # own purpose. The helper's dereference is asserted below so the move cannot become a rewrite.
    check("the pickup envelope, the bill-pay envelope, the recon declared figure, the alert and the "
          "store-day position ALL dereference the home",
          (_r_code.count("envelope_report_mod.declared_total_cash(") >= 3,
           _r_code.count("envelope_report_mod.declared_billpay_cash(") >= 3,
           "declared_total_cash(r, _axis)" in _ap_src,
           "envelope_report.declared_billpay_cash(r)" in _bp_src),
          (True, True, True, True))
    check("…and the per-tender display helper reads the home's era rule rather than repeating it",
          ("return envelope_report_mod.standard_tender_amounts(r)" in _r_code,
           "def standard_tender_amounts(closing_row)" in _er_code), (True, True))
    # The era TEST has one home too. A caller may still NAME a tender column (the per-tender display
    # helper returns all seven), but no caller may ask "is this row modern?" with a tuple of its own.
    # Scoped to a test over a daily_closing ROW. `create_row` asks the same shape of question of the
    # inbound PAYLOAD — "did the client send this era's field names?" — which is the write-time
    # decision that establishes the invariant, not a second reading of a stored row.
    def _era_tests(src):
        return [ln.strip() for ln in src.splitlines()
                if "t_ext_cc" in ln and ("is not None" in ln or "for k in" in ln)
                and "payload.get" not in ln]
    check("no caller re-implements the era test with a tender tuple of its own",
          {n: _era_tests(m) for n, m in (("router", _r_code), ("attention_providers", _ap_src),
                                         ("billpay_pickup", _bp_src)) if _era_tests(m)}, {})
    check("control: the era test itself lives in the one module that owns it, as a named tuple the "
          "callers ask through rather than copy",
          "MODERN_COLUMNS = TENDER_COLUMNS" in _er_code
          and "for k in MODERN_COLUMNS" in _er_code
          and "t_ext_cc" in _er_code)
    check("control: and the rule would catch a caller that copied it back",
          bool(_era_tests('has_t = any(r.get(k) is not None for k in ("t_cash", "t_ext_cc"))')))
    check("...and the router asks the home instead",
          _r_code.count("envelope_report_mod.is_modern_row(") >= 2)
    check("the column list carries BOTH eras' inputs, so neither can read as $0.00 for want of "
          "being selected (the §47.8 class this file exists for)",
          [c for c in ("t_cash", "store_cash", "epay_cash", "epay_on_cash")
           if c not in ER.CLOSING_COLUMNS], [])
    check("...and BASIS_INPUT_COLUMNS names them all, so adding one adds it to every query",
          sorted(ER.BASIS_INPUT_COLUMNS),
          sorted(("t_cash", "store_cash", "epay_cash", "epay_on_cash")))

    print("\n" + "=" * 96)
    print("RESULT: %d passed, %d failed" % (_p, _f))
    print("=" * 96)
    if _f:
        print("FAIL  the receipt's basis or its counted-by attribution has regressed")
        return 1
    print("OK  one basis vocabulary, dereferenced; counted_by is the real actor, shown as a person")
    return 0


if __name__ == "__main__":
    sys.exit(main())
