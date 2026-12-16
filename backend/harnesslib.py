"""Shared source-reading helpers for the static (frontend-asserting) harnesses.

NAMED SO THE SUITE RUNNER DOES NOT COUNT IT. CI and the local sweep run `for f in harness_*.py`; a
module that merely imports cleanly would pass trivially and inflate "N harnesses green" by one. This
is a library, not a proof, so it sits outside that glob.

WHY THIS EXISTS. A harness that proves something about a TSX/TS file has to read that file as TEXT —
neither tsc nor a build can see a screen that renders a wrong WORD. But the comment right above the
fixed line almost always QUOTES THE DEFECT ("this used to read `need > 0 ? … : 'on track'`"), because
that is what a good comment does. A raw substring search then matches the explanation and the harness
fails on a file that is correct.

That has now happened three separate times in this repo (harness_pickup_entered_work's `setSel({})`,
harness_cash_pickup's 11s/11t, harness_target_state's 'on track'), and each time the fix was another
private copy of the same six-line stripper. Three copies of one idea is the duplicate this house calls
a defect, so it lives here once.

A GUARD THAT A TRUTHFUL COMMENT CAN BREAK IS A GUARD THAT GETS DELETED. Read code; let comments say
whatever they need to say.
"""
import os
import re

# ── ONE HOME: WHICH FILE RENDERS A GIVEN SCREEN (OWNER DIRECTIVE 2026-12-16, index §CORE-95) ──────
#
# A Next.js ROUTE GROUP is not part of a page's address: `(platform)/admin/tenants/page.tsx` and
# `(operator)/admin/tenants/page.tsx` both serve `/admin/tenants`, and which group holds it decides
# only which chrome wraps it. So "where does this screen live on disk" is a fact that MOVES while the
# screen's address does not.
#
# WHY THIS IS HERE. When the platform's own eleven screens moved out of the company application and
# into the console, FOUR harnesses crashed with FileNotFoundError — each had spelled
# `(platform)/admin/<x>/page.tsx` itself. A lock that holds its own copy of where a page lives cannot
# witness the page moving; it just dies, and a dead harness proves nothing. One home, dereferenced.
ROUTE_GROUPS = ("(platform)", "(operator)")


def page_file(repo_root, href, groups=ROUTE_GROUPS):
    """Absolute path of the `page.tsx` rendering `href`, or None if no route group holds it."""
    app = os.path.join(repo_root, "frontend", "src", "app")
    for grp in groups:
        cand = os.path.join(app, grp, href.strip("/"), "page.tsx")
        if os.path.isfile(cand):
            return cand
    return None


def page_source(repo_root, href, groups=ROUTE_GROUPS):
    """The text of that page, or "" when nothing renders the href. A caller that needs to tell
    "missing" from "empty" asks `page_file` first; most callers only search the text."""
    p = page_file(repo_root, href, groups)
    if not p:
        return ""
    with open(p, encoding="utf-8") as f:
        return f.read()


def js_code_only(js: str) -> str:
    """JS/TS/TSX source with `//` line comments and `/* … */` blocks removed.

    Deliberately simple and deliberately CONSERVATIVE: it strips a `//` comment only when it starts
    the line (leading whitespace allowed), so a `https://…` inside a string literal survives and no
    assertion silently loses the code it meant to read. JSX `{/* … */}` comments are covered by the
    block rule, which is what most of these files use.
    """
    js = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    return re.sub(r"^\s*//.*$", "", js, flags=re.M)


def py_code_only(src: str) -> str:
    """Python source with `#` comments and every docstring / triple-quoted block removed.

    THE SAME REASON `js_code_only` exists, on the Python side, and it bit immediately: a lock asserting
    "the `else 0` expression is gone from the sweep" failed on the replacement function's own docstring,
    which QUOTES the retired expression so a reader knows what was fixed. A guard a truthful comment can
    break is a guard that gets deleted — so locks read CODE.

    Conservative, like its JS sibling: triple-quoted blocks go first (that covers docstrings wherever
    they sit), then `#` comments, and only when the `#` starts the line so a `#` inside a surviving
    string literal cannot silently remove real code.
    """
    src = re.sub(re.escape('"""') + r".*?" + re.escape('"""'), "", src, flags=re.S)
    src = re.sub(re.escape("'''") + r".*?" + re.escape("'''"), "", src, flags=re.S)
    return re.sub(r"^\s*#.*$", "", src, flags=re.M)


# ── COA NO-MOVEMENT: what a "coa.py is byte-identical" guard was really protecting ────────────────
# Several proof harnesses pinned `account/coa.py` byte-identical to the branch point. That was a
# PROXY for the claim that actually matters — *this work did not re-attribute booked money* — and it
# held only while nothing else legitimately edited the file. On 2026-09-11 something did: the owner
# ruled a distributor chargeback is an expense ("159106.76 is an expense"), which books in
# `build_inputs`. A proxy that has become wrong gets switched off or ignored, which is the one thing
# a money guard must never be, so it is re-expressed here as the real claim and made STRICTER in the
# part that counts: the resolver and attribution functions must be byte-identical, and the set of
# functions that changed at all must be exactly the sanctioned set. Nothing unexplained may move.
COA_ATTRIBUTION_FUNCS = (
    "store_resolver", "build_company_matcher", "company_assignment", "store_company_map",
    "org_companies", "store_code_to_address", "_norm_store", "_squash_key", "_lead_num_key",
)


def function_sources(src):
    """{qualified name: exact source text} for every function in a Python module source."""
    import ast
    out, lines = {}, src.split("\n")

    def walk(node, prefix=""):
        for child in getattr(node, "body", []):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + child.name
                seg = "\n".join(lines[child.lineno - 1:child.end_lineno])
                out[name] = seg
                walk(child, name + ".")
            elif isinstance(child, ast.ClassDef):
                walk(child, prefix + child.name + ".")

    walk(ast.parse(src))
    return out


# THE §64 SANCTION (owner directive 2026-10-09, "chase trhew street number matching"). The store
# RESOLUTION CHAIN moved OUT of coa.py into its one home, `app/modules/account/store_identity.py`:
# `store_resolver` is now only the I/O wrapper that reads `store_mapping` + `store_aliases` and
# hands them to `build_store_resolver`, and `_squash_key` / `_lead_num_key` delegate instead of
# holding copies. The two nested helpers inside the old `store_resolver` are therefore gone.
#
# A caller that includes this sanction is saying: "the chain moving to its home does not move MY
# number." That claim was MEASURED before it was made — old chain vs new, over every distinct live
# store string in raw_sales / raw_payment_detail / raw_comp_report / rep_commissions /
# store_mapping / store_aliases / store_expenses: RE-MEASURED live 2026-10-09 at merge time, house
# org 1 divergence of 92 — the reported relocation defect, `'2778 Mt Ephraim Ave Camden, NJ 08104'`
# resolving to `'1598 Mount Ephraim Ave'` instead of to itself — and the other three tenants 0 of 43.
# (An earlier run read 1 of 71 and 0 of 49: the feeds carry more spellings now, the divergence set is
# the same single string.) What the chain now IS, and that coa keeps no second copy of it,
# is locked by `harness_store_identity_lock.py`.
COA_STORE_IDENTITY_SANCTION = (
    "store_resolver", "_squash_key", "_lead_num_key",
    "store_resolver._num_key", "store_resolver.resolve",      # nested, removed with the chain
    # EXTENDED 2026-10-10 (§70). The identity I/O twin that answers "may these two addresses be one
    # store" for the per-device reconciliation. `ambiguous_store_keys` was its first shape and
    # tested the wrong fact — a per-ADDRESS ambiguity flag, which withheld 23 true findings because
    # the resolver already folds both codes of one address onto one key — so it is REMOVED and
    # `shared_store_identity_pairs` (a PAIR relation, derived in the one identity home) replaces it.
    # Both names are sanctioned here because this is the §64 chain moving again, in the same module,
    # for the same reason. Every resolver and attribution function stays pinned byte-identical.
    "ambiguous_store_keys", "shared_store_identity_pairs",
)

#: SANCTIONED 2026-10-12 (index §14y.1, mig 1076, owner ruling *"Payroll from clack in should be
#: from Oct 4 th onwards which would be the new cycle"*). THE P&L WAGE LINE NOW READS THE PUNCHES.
#:
#: Why these three functions changed, and why it is a FIX and not a drift. `wages_by_store` called
#: `payroll_hours_basis.resolve_shift_row` with NO evidence, so the one home could only answer from
#: `shifts.actual_hours` — the dead column (7 of 7,740 live rows). Under the house org's live
#: `clocked_only` + `pay_from_schedule_default = false` config, every shift row therefore resolved
#: `not_measured_unpaid` = ZERO and the wage line booked $374,733.02 -> $0.00 across Jun–Oct 2026
#: (measured on live data 2026-10-12) while the punches sat unread in `storeops.timelog`.
#:
#: `wages_by_store` now reads the period's punches + corrections through the ONE pay-path read
#: (`storeops/payroll_evidence.period_evidence`), consults `payroll_hours_basis.interlock`, and
#: RAISES `EvidenceRefused` rather than returning a dict of zeros when the period may not be paid
#: from. `derive_wage_cells` / `derive_wage_cells_with_basis` take that evidence and ask the one
#: home for the DAY's hours, allocated back across that day's shift rows in the proportions those
#: rows already had.
#:
#: ★ EVERY STORE AND COMPANY RESOLVER IN coa.py IS STILL PINNED BYTE-IDENTICAL. ★ Nothing here
#: changes WHICH store or WHICH company money books to — only HOW MANY HOURS a day is worth, which
#: is `payroll_hours_basis`'s decision and not coa's. Locked by
#: `backend/harness_payroll_hours_basis_lock.py` §H (a caller that stops passing evidence, or stops
#: consulting the interlock, fails the build) and proven by `harness_payroll_hours_basis.py` §P/§Q.
COA_PAID_HOURS_EVIDENCE_SANCTION = (
    "wages_by_store", "derive_wage_cells", "derive_wage_cells_with_basis",
)

#: SANCTIONED 2026-11-11 (index §ACCOUNT-01, owner report *"not pulling the employee salaries in for
#: all stores for the p&l for the month of October"*). THE CODE→ADDRESS MAP MOVED TO ITS ONE HOME.
#:
#: `store_code_to_address` IS an attribution function, which is why it is pinned, and it is listed
#: here because it attributed WRONGLY. It built its own `{store_code: store_address}` dict keyed on
#: the code exactly as a feed typed it — a second and weaker copy of the question
#: `store_identity.build_store_resolver` has always answered with a fold (`code.upper()`). One
#: tenant's October shift rows spell four of its twenty declared codes in CAPITALS (`GRAND`,
#: `DIVERSEY`, `CICERO`, `LAWRENCE` against declared `Grand`, `Diversey`, `Cicero`, `lawrence`), so
#: eighteen rows matched no address: `payroll_auth_stores` could not see those stores, their hours
#: were added on top of their already-authoritative entered payroll, and the month's whole salary
#: line was the $1,928.85 that fell through onto four stores that exist nowhere in the org.
#:
#: It now returns `store_identity.build_code_index(...)` — the one home's map, whose `get` / `in`
#: fold through `code_key`. WHAT MOVED, MEASURED LIVE 2026-11-11 over every tenant and every month
#: Jun–Nov 2026, running `coa.wages_by_store` against production before and after:
#:
#:   · the reporting tenant: Jul 21→21, Aug 21→21, Sep 25→21 stores, Oct 24→20, Nov 24→20 —
#:     every monthly TOTAL identical to the cent ($105,109.69 in October both sides), the dollars
#:     moving off four undeclared keys onto the four declared addresses that own them;
#:   · the house org, and the two remaining tenants: not one store key and not one cent changed in
#:     any month (the house org's Oct/Nov are a clock-coverage refusal both sides, unchanged).
#:
#: So no money is created, lost or re-attributed BETWEEN stores: a phantom's dollars go to the store
#: whose shifts earned them. Locked by `harness_store_identity_lock.py` §F (a second code map, or
#: this function ceasing to dereference the home, fails the build) and proven with the live
#: regression by `harness_store_code_case.py`.
COA_STORE_CODE_INDEX_SANCTION = (
    "store_code_to_address",
)

#: SANCTIONED 2026-11-16 (index §STOREOPS-10 / §ACCOUNT-05, owner report *"The payroll for luxelink
#: is being calculated properly but it is not reflecting per store expenses in dashboard, gross
#: profit or p&l ... fix the platform wide issue not for just this tenant"*). THE WAGE DERIVATION
#: MOVED OUT OF coa.py ALTOGETHER.
#:
#: coa was a SECOND shifts × rate derivation of a question the Payroll Report already answers
#: (`GET /storeops/payroll-by-store`), and it is the copy the dashboard, the Gross Profit report and
#: the P&L booked. Measured live, October 2026, EVERY store of EVERY tenant disagreed with the
#: report its own payroll screen prints: the house org $72,905.30 report vs $0.00 booked (a refusal
#: nothing honoured), and $121,632.67 vs $116,826.26, $20,449.79 vs $20,010.00, $20,160.28 vs
#: $18,328.79 at the other three. Each copy knew something the other did not, so neither was the
#: answer.
#:
#: `derive_wage_cells` / `derive_wage_cells_with_basis` and their two nested helpers are therefore
#: REMOVED, not edited: coa derives no wage of its own any more. `wages_by_store` and the new
#: `wages_by_code` are thin twins over `_wage_measurement`, which keeps coa's evidence read and its
#: refusal line for line and then dereferences the ONE home, `storeops/labour_cost.per_store`.
#:
#: ★ EVERY STORE AND COMPANY RESOLVER IN coa.py IS STILL PINNED BYTE-IDENTICAL. ★ Nothing here
#: changes WHICH store money books to — `labour_cost.cells_by_address` folds through the same
#: `_norm_store` key space coa always used, and the "no attributable store" bucket books
#: company-wide exactly as before. What changes is HOW MANY DOLLARS, and they are now the Payroll
#: Report's own, store for store and cent for cent across four tenants × Sep/Oct/Nov 2026.
#:
#: Locked by `harness_labour_cost_one_home.py` (a second derivation, a `pay_rate` multiplication in
#: coa, or a caller that stops dereferencing the home, fails the build) and proven end to end by
#: `harness_wages_salary_basis.py`.
COA_LABOUR_COST_ONE_HOME_SANCTION = (
    "wages_by_store", "wages_by_code", "_wage_measurement",
    "derive_wage_cells", "derive_wage_cells_with_basis",
    "derive_wage_cells_with_basis._add",                   # nested, removed with the derivation
    "derive_wage_cells_with_basis.addr_for",               # nested, removed with the derivation
)


def coa_movement(base_src, now_src, sanctioned=()):
    """Compare two revisions of coa.py. Returns (removed, changed_outside_sanction, attribution_moved).

    All three must be empty for the no-movement claim to hold. `sanctioned` names the functions a
    given package is allowed to have edited (or, since the §64 chain move, to have REMOVED when the
    name is in that package's sanction) — everything else, including every resolver, must be
    identical."""
    base, now = function_sources(base_src), function_sources(now_src)
    sanctioned = set(sanctioned)
    removed = sorted((set(base) - set(now)) - sanctioned)
    changed = {k for k in set(base) & set(now) if base[k] != now[k]}
    outside = sorted(changed - sanctioned)
    moved = sorted(f for f in COA_ATTRIBUTION_FUNCS
                   if f not in sanctioned and f in base and f in now and base[f] != now[f])
    return removed, outside, moved


# ── THE STRINGS OF A PYTHON SOURCE — ONE HOME, F-STRINGS INCLUDED (§CORE-32) ─────────────────────
# WHY THIS IS HERE. Two readers of "the string expressions of a Python source" lived in
# `harness_carrier_vocab_guard.py`, 500 lines apart. **PEP 701 (Python 3.12) stopped making an
# f-string one `tokenize.STRING` token** — it is `FSTRING_START` / `FSTRING_MIDDLE` / `FSTRING_END`
# with the interpolations tokenised between them. One of those two readers had been taught the new
# shape; the other had not, so on 3.12+ it saw NO f-string at all, and silently dropped the
# interpolated half of the commonest shape a setup hint takes:
#
#     raise HTTPException(500, "could not save (is migration "
#                              f"{MIG} applied?): {e}")
#
# CI pins 3.11, so the suite stayed green: a guard over customer-facing copy was one interpreter
# upgrade away from reading past every f-string in the codebase and reporting nothing. One fact, one
# home, dereferenced — and the same fact had already been FIXED in one of the two copies, which is
# the house's own §19.18 defect in its most expensive direction.
#
# VERSION-INDEPENDENT BY CONTRACT: an f-string yields ONE text on every supported interpreter, its
# interpolations reduced to `{}` (`py_string_parts`) or to the `placeholder` (`py_string_expressions`).
# A caller never branches on the Python version, and `tests/unit/test_py_string_expressions.py`
# proves the reader on whichever interpreter runs the suite.

_LOG_CALL = re.compile(r"\bprint\s*\(|\blog(?:ger)?\.(?:info|warning|warn|error|debug|exception)\s*\(")
_BRACE_OR_PERCENT = re.compile(r"\{[^{}]*\}|%[sdr]")


def strip_interpolations(text: str) -> str:
    """`'{a} vs {f((b or {}))}'` → `'{} vs {}'` — brace-depth aware, so a nested expression is
    dropped whole and a variable NAME can never be mistaken for copy a customer is shown."""
    out, depth = [], 0
    for ch in text:
        if ch == "{":
            if depth == 0:
                out.append("{")
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                out.append("}")
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def _string_runs(src):
    """[[(line, text), …], …] — one inner list per STRING EXPRESSION, its implicitly concatenated
    parts in order. Docstrings and the strings of `print()` / logger calls are left out: operator
    output is not copy anybody is shown. An f-string is ONE part with `{}` where its interpolations
    were, on every interpreter. Source that does not parse yields nothing rather than raising, so a
    guard can never be taken down by the file it is reading."""
    import io
    import tokenize
    try:
        toks = [t for t in tokenize.generate_tokens(io.StringIO(src).readline)
                if t.type not in (tokenize.COMMENT, tokenize.NL)]
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return []
    lines = src.split("\n")
    FS_START = getattr(tokenize, "FSTRING_START", None)
    FS_MID = getattr(tokenize, "FSTRING_MIDDLE", None)
    FS_END = getattr(tokenize, "FSTRING_END", None)

    runs, run, prev_sig = [], [], None
    fs = None          # the f-string being assembled under PEP 701: {"line", "parts", "depth"}

    def flush():
        if run:
            runs.append(list(run))
        run.clear()

    for t in toks:
        # ── PEP 701 (3.12+): an f-string arrives as START … MIDDLE/code … END ──
        if fs is not None:
            if FS_MID is not None and t.type == FS_MID:
                # Literal text only. Inside an interpolation (`depth` > 0) a MIDDLE token is the
                # FORMAT SPEC — `03d` of `{n:03d}` — which is code the reader must not read as copy.
                if not fs["depth"]:
                    fs["parts"].append(t.string)
                continue
            if t.type == tokenize.OP and t.string == "{":
                fs["depth"] += 1
                if fs["depth"] == 1:
                    fs["parts"].append("{}")
                continue
            if t.type == tokenize.OP and t.string == "}" and fs["depth"]:
                fs["depth"] -= 1
                continue
            if FS_END is not None and t.type == FS_END and not fs["depth"]:
                text = "".join(fs["parts"])
                if not fs["skip"]:
                    run.append((fs["line"], text))
                fs = None
                prev_sig = t
                continue
            continue        # the interpolated EXPRESSION is code, not copy
        if FS_START is not None and t.type == FS_START:
            ln = lines[t.start[0] - 1] if t.start[0] - 1 < len(lines) else ""
            fs = {"line": t.start[0], "parts": [], "depth": 0, "skip": bool(_LOG_CALL.search(ln))}
            if fs["skip"]:
                flush()
            continue
        if t.type == tokenize.STRING:
            body = t.string.lstrip("rRbBuUfF")
            triple = body[:3] in ('"""', "'''")
            docstring = prev_sig is None and not run and triple
            text = body[3:-3] if triple else body[1:-1]
            if "f" in t.string[:2].lower():          # pre-3.12: the whole f-string is one STRING
                text = strip_interpolations(text)
            ln = lines[t.start[0] - 1] if t.start[0] - 1 < len(lines) else ""
            if docstring or _LOG_CALL.search(ln):
                flush()
                prev_sig = t
                continue
            run.append((t.start[0], text))
            prev_sig = t
            continue
        flush()
        prev_sig = None if t.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT) else t
    flush()
    return runs


def py_string_parts(src):
    """[(line, text)] per string LITERAL of a Python source — the parts, unjoined. An f-string is one
    part carrying `{}` where each interpolation was. Docstrings and log lines are left out."""
    return [(ln, text) for run in _string_runs(src) for ln, text in run]


def py_string_expressions(src, placeholder="000"):
    """[(line, text)] per string EXPRESSION of a Python source: implicitly concatenated parts JOINED
    (the text a client actually receives), each `{…}` and `%s` read as `placeholder` — because the
    value interpolated after the word "migration" is a migration id or file name, and a guard that
    reads only the half before it sees nothing to object to. The line is where the expression starts."""
    out = []
    for run in _string_runs(src):
        text = "".join(t for _ln, t in run)
        out.append((run[0][0], _BRACE_OR_PERCENT.sub(placeholder, text)))
    return out


# ── A DATABASE DOUBLE FOR THE PAY PATH (2026-11-16, index §STOREOPS-09) ─────────────────────────
# Three harnesses now prove something that runs END TO END through `GET /storeops/payroll-by-store`
# — because that is where "what did this store's labour cost this month" lives since the finance
# module's own second derivation was deleted (§ACCOUNT-05). Each needed a client double, and three
# copies of one idea is the duplicate this house calls a defect, so it lives here once.
#
# Deliberately small: a flat table store and exactly the filters these paths use. An unimplemented
# verb RAISES rather than matching everything, which is the failure mode a proof must never pass
# under.
class _FakeQuery:
    def __init__(self, store, table):
        self._s, self._t, self._f, self._lim = store, table, [], None

    def select(self, *_a, **_k):
        return self

    def eq(self, k, v):
        self._f.append(("eq", k, v)); return self

    def neq(self, k, v):
        self._f.append(("neq", k, v)); return self

    def gte(self, k, v):
        self._f.append(("gte", k, v)); return self

    def gt(self, k, v):
        self._f.append(("gt", k, v)); return self

    def lte(self, k, v):
        self._f.append(("lte", k, v)); return self

    def lt(self, k, v):
        self._f.append(("lt", k, v)); return self

    def in_(self, k, vals):
        self._f.append(("in", k, set(vals))); return self

    def is_(self, k, v):
        self._f.append(("is", k, v)); return self

    def order(self, *_a, **_k):
        return self

    def limit(self, n):
        self._lim = n; return self

    def range(self, a, b):
        self._lim = b - a + 1; return self

    def __getattr__(self, name):
        raise NotImplementedError(f"the pay-path double does not implement {name!r}")

    def _ok(self, r):
        for op, k, v in self._f:
            rv = r.get(k)
            if op == "eq" and rv != v:
                return False
            if op == "neq" and rv == v:
                return False
            if op == "in" and rv not in v:
                return False
            if op == "is" and v == "null" and rv is not None:
                return False
            if op in ("gte", "gt", "lte", "lt"):
                if rv is None:
                    return False
                a, b = str(rv), str(v)
                if (op == "gte" and not a >= b) or (op == "gt" and not a > b) \
                        or (op == "lte" and not a <= b) or (op == "lt" and not a < b):
                    return False
        return True

    def execute(self):
        rows = [dict(r) for r in self._s.get(self._t, []) if self._ok(r)]
        return type("R", (), {"data": rows[:self._lim] if self._lim else rows})()


class FakeDB:
    """A schema-flat client double: `FakeDB({"employees": [...], "shifts": [...]})`."""

    def __init__(self, store=None):
        self.store = store if store is not None else {}

    def seed(self, table, rows):
        self.store[table] = list(rows)
        return self

    def schema(self, _name):
        return self

    def table(self, name):
        return _FakeQuery(self.store, name)

    def from_(self, name):
        return _FakeQuery(self.store, name)


def group_shell_file(repo_root, group):
    """Absolute path of a route group's own SHELL — the `layout.tsx` that wraps everything in it.

    Same fact as `page_file`, asked of a layout, and it moves for the same reason: the console's
    shell was `(operator)/operator/layout.tsx` until the eleven screens arrived under
    `(operator)/admin/...`, at which point it had to move up to `(operator)/layout.tsx` to wrap them
    (index §CORE-95). A lock that spelled the old path did not go red on that — it DIED, which is
    worse, because a dead check is read as a broken harness rather than as a finding.

    Returns the group-root layout when it exists, else the shallowest `layout.tsx` inside the group,
    else None. Shallowest, because that is the one whose refusals every page inherits.
    """
    base = os.path.join(repo_root, "frontend", "src", "app", group)
    root = os.path.join(base, "layout.tsx")
    if os.path.isfile(root):
        return root
    best = None
    for dirpath, _dirs, files in os.walk(base):
        if "layout.tsx" in files:
            cand = os.path.join(dirpath, "layout.tsx")
            if best is None or cand.count(os.sep) < best.count(os.sep):
                best = cand
    return best


def group_shell_source(repo_root, group):
    """The text of `group_shell_file`, or "" when the group has no shell at all."""
    f = group_shell_file(repo_root, group)
    if not f:
        return ""
    with open(f, "r", encoding="utf-8") as fh:
        return fh.read()
