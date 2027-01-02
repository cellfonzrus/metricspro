"""DB-FREE PROOF: a retention SHARE becomes a COUNT in exactly one place (index §COMMCALC-146).

THE DEFECT THIS LOCKS OUT, and it has already happened by hand in this project's analysis. The
carrier states retention as a share of each activation month, rounded to four decimals; the rule is
a COUNT of customer accounts. 48 x 0.7083 = 33.9984 where the true count is 34. One working sheet
rounded and another truncated, and the truncating one reported a live location as 'cannot be reached
in time' against a gap of four lines it actually held.

§F is the part that matters most: it reads the SOURCE of every module that touches this feed and
fails the build if a second rounding of a share appears, or if a caller stops dereferencing the one
conversion. A registry written without its callers wired to it is not a fix (§19.18), and this is
the check that keeps them wired.

No client, no network, no clock.
"""
import ast
import inspect
import pathlib

from app.modules.commcalc import mr_retention_feed as mrf

P = F = 0


def ck(label, cond):
    global P, F
    if cond:
        P += 1
        print("  ok   %s" % label)
    else:
        F += 1
        print("  FAIL %s" % label)


def raises(exc, fn):
    try:
        fn()
    except exc:
        return True
    except Exception:
        return False
    return False


SRC = pathlib.Path(inspect.getsourcefile(mrf)).read_text()
HERE = pathlib.Path(inspect.getsourcefile(mrf)).parent

# ===================================================================== §A the arithmetic
print("\n§A  A SHARE BECOMES A COUNT BY ROUNDING — the line the defect was")

ROW = {"total_activations": 48, "mr_03": 0.7083, "mr_04": 0.6250, "mr_07": 0.5000}

ck("A1 48 x 0.7083 reads as 34, the count the carrier rendered as that share",
   mrf.count_at(ROW, 3) == 34)
ck("A2 truncation would have answered 33 — stated so this check cannot pass vacuously",
   int(48 * 0.7083) == 33)
ck("A3 a count never exceeds the month's own activations",
   mrf.count_at({"total_activations": 10, "mr_02": 1.0}, 2) == 10)
ck("A4 the activation total is already a count and is not multiplied",
   mrf.activations(ROW) == 48)

# ===================================================================== §B absence
print("\n§B  A DEPTH NOT REACHED YET IS ABSENT, NEVER ZERO")

ck("B1 a depth the file does not carry answers None",
   mrf.count_at(ROW, 12) is None)
ck("B2 a NULL column is absent from the shares, not present as 0.0",
   12 not in mrf.shares_from_row({"mr_07": 0.5, "mr_12": None}))
ck("B3 a depth nobody asked for is not invented",
   set(mrf.resolver_rows([dict(ROW, org_id="o", activation_year=2026, activation_month=2,
                               account_id="A")], replenishments=[7])[0]["reached"]) == {7})

# ===================================================================== §C the mis-mapped column
print("\n§C  A PERCENTAGE IN A FRACTION'S COLUMN IS REFUSED, NEVER MULTIPLIED")

ck("C1 a share above one is refused — 70.83 would report a location at seventy times its size",
   raises(ValueError, lambda: mrf.count_at({"total_activations": 48, "mr_03": 70.83}, 3)))
ck("C2 a negative share is refused too",
   raises(ValueError, lambda: mrf.count_at({"total_activations": 48, "mr_03": -0.1}, 3)))
ck("C3 and it is REFUSED rather than clamped — a clamp makes a mis-mapped column plausible",
   "min(max(" not in SRC)

# ===================================================================== §D org safety
print("\n§D  ANOTHER TENANT'S ACTIVATIONS NEVER ENTER THIS TENANT'S DENOMINATOR")

MIXED = [
    {"org_id": "a", "account_id": "A", "activation_year": 2026, "activation_month": 2,
     "total_activations": 10, "mr_07": 0.5},
    {"org_id": "b", "account_id": "A", "activation_year": 2026, "activation_month": 2,
     "total_activations": 900, "mr_07": 1.0},
]
ck("D1 rows of several orgs with none named are REFUSED, never folded",
   raises(mrf.MixedOrgs, lambda: mrf.resolver_rows(MIXED, replenishments=[7])))
ck("D2 naming the org keeps only that org's rows",
   sum(r["activations"] for r in mrf.resolver_rows(MIXED, replenishments=[7], org_id="a")) == 10)
ck("D3 and the refusal is not resolved by taking the first row",
   "[0]" not in SRC.split("def resolver_rows")[1].split("return out")[0])

# ===================================================================== §E the month is kept
print("\n§E  A MONTH WITH NO ACTIVATIONS IS CARRIED, NOT DROPPED")

ck("E1 a zero-activation month still appears — dropping it shortens the denominator",
   (2026, 4) in [(r["year"], r["month"]) for r in mrf.resolver_rows(
       [{"org_id": "o", "account_id": "A", "activation_year": 2026, "activation_month": 4,
         "total_activations": 0}], replenishments=[7])])

# ===================================================================== §F the source locks
print("\n§F  SOURCE LOCKS — one conversion, and every caller still dereferences it")

_tree = ast.parse(SRC)
_rounds = [n for n in ast.walk(_tree)
           if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "round"]
ck("F1 this module rounds a share in exactly ONE place",
   len(_rounds) == 1)
_trunc = [n for n in ast.walk(_tree)
          if isinstance(n, ast.Call) and isinstance(getattr(n.func, "attr", None), str)
          and n.func.attr in ("floor", "trunc")]
ck("F2 and it never truncates one — `int()` here only coerces an already-rounded value",
   not _trunc)

# Every module in commcalc that names this feed's columns must IMPORT the one conversion, not merely
# mention it. The first draft of this check asked only whether the module's text contained the
# string "mr_retention_feed", and `column_mapping.py` satisfied it FROM A COMMENT — the
# lock-anchored-on-a-name trap this repo has paid for before (§CORE-53). An import is a wiring; a
# sentence is not.
#
# ALLOWED, explicitly and with its reason: `column_mapping.py` is where the landing columns are
# DECLARED for the mapped upload. It has to name them — that declaration is what makes the feed
# loadable — and it reads no share, so it cannot round one. Anything else naming them is reading
# them, and must read them through the one home.
_DECLARES_THE_COLUMNS = {"column_mapping.py"}
_IMPORT_NEEDLES = ("from app.modules.commcalc import mr_retention_feed",
                   "from app.modules.commcalc.mr_retention_feed import",
                   "import mr_retention_feed")
_offenders = []
for path in sorted(HERE.glob("*.py")):
    if path.name == "mr_retention_feed.py" or path.name in _DECLARES_THE_COLUMNS:
        continue
    text = path.read_text()
    if any(("mr_%02d" % d) in text for d in mrf.STORED_DEPTHS) \
            and not any(n in text for n in _IMPORT_NEEDLES):
        _offenders.append(path.name)
ck("F3 no other module names this feed's columns without IMPORTING the one home (a mention is not "
   "a wiring)", not _offenders)
if _offenders:
    print("       F3 offenders: %s" % _offenders)

_cm = (HERE / "column_mapping.py").read_text()
ck("F3a the allowance is not stale — the one allowed file really does declare those columns",
   all((HERE / n).exists() and any(("mr_%02d" % d) in (HERE / n).read_text()
                                   for d in mrf.STORED_DEPTHS)
       for n in _DECLARES_THE_COLUMNS))
ck("F3b and it reads no share: the allowed declaration file performs no rounding of its own",
   "round(" not in _cm.split("mr_02")[1].split("]")[0])

ck("F4 the column name for a depth is DERIVED, so a depth is spelled in one place",
   mrf.share_column(7) == "mr_07" and mrf.share_column(12) == "mr_12")
ck("F5 the registry of stored depths is a range, not a hand-typed list that can fall behind",
   list(mrf.STORED_DEPTHS) == list(range(min(mrf.STORED_DEPTHS), max(mrf.STORED_DEPTHS) + 1)))
ck("F6 RULE TWO — no carrier, tenant or product name is written in this module",
   not [w for w in ("Total Wireless", "Boost", "VidaPay", "LuxeLink", "Novawave", "Verizon")
        if w.lower() in SRC.lower()])

# ===================================================================== §G negative controls
print("\n§G  NEGATIVE CONTROLS — each proves a check above can go red")

ck("G1 a different share really gives a different count, so §A is measuring something",
   mrf.count_at({"total_activations": 48, "mr_03": 0.5}, 3) != mrf.count_at(ROW, 3))
ck("G2 the rounding really is what makes A1 pass: truncating this share gives a different answer",
   int(48 * 0.7083) != mrf.count_at(ROW, 3))
ck("G3 a planted second rounding WOULD be seen by F1",
   len([n for n in ast.walk(ast.parse("def f(x):\n    return round(x), round(x)\n"))
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "round"]) == 2)
ck("G4 a planted bare column name WOULD be seen by F3",
   "mr_07" in "a module that spells mr_07 itself"
   and not any(n in "a module that spells mr_07 itself" for n in _IMPORT_NEEDLES))
ck("G4a (control) A MENTION IN PROSE NO LONGER SATISFIES F3 — the trap the first draft fell into",
   not any(n in "# refused by mr_retention_feed.count_at, see the module" for n in _IMPORT_NEEDLES))
ck("G5 the fixture's own depths differ, so §A and §B cannot agree by coincidence",
   len({mrf.count_at(ROW, d) for d in (3, 4, 7)}) == 3)


# ===================================================================== §H the funnel's own depths
print("\n§H  A FUNNEL NEEDS THE SHALLOWER COLUMNS, AND THE LIST OF THEM HAS ONE HOME")

ck("H1 every stored depth below the deepest one required is carried — the pools a planner spends "
   "are DIFFERENCES between two of the file's columns, and with only the required depth there is "
   "nothing to subtract", set(mrf.funnel_depths([7])) >= set(d for d in mrf.STORED_DEPTHS if d < 7))
ck("H2 the deepest required depth is itself carried", 7 in mrf.funnel_depths([7]))
ck("H3 nothing deeper than anything required is carried — nobody asked a question it could answer",
   not [d for d in mrf.funnel_depths([7]) if d > 7])
ck("H4 nothing required means nothing carried, never a house list",
   mrf.funnel_depths([]) == [] and mrf.funnel_depths(None) == [])
ck("H5 the shallower depths are READ from STORED_DEPTHS, not spelled a second time",
   "STORED_DEPTHS" in inspect.getsource(mrf.funnel_depths))
_CALLERS = [pathlib.Path("app/modules/commcalc/router.py")]
for _f in _CALLERS:
    _src = _f.read_text()
    ck("H6 %s asks for the funnel's depths through that home wherever it plans" % _f.name,
       "funnel_depths(" in _src)
ck("H7 (control) the required depth alone really is a shorter list, so §H1 is measuring something",
   len(mrf.funnel_depths([7])) > len([7]))

print("\n%d passed, %d failed" % (P, F))
raise SystemExit(1 if F else 0)
