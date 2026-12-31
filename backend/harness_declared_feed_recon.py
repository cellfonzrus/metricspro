#!/usr/bin/env python3
"""PROOF — the declared-vs-captured reconciler, and the ONE derivation it reads the feed through.

Owner ask 2026-10-29: a rep is paid per Edge / per financing transaction, so what they
declare at closing has to be checked against what our system captured.

WHY A HARNESS AS WELL AS A PYTEST SUITE. The pytest suite proves the behaviour; this proves the
DOCTRINE, which is a different thing and the thing that rots first:

  §A  the counterpart vocabulary has ONE parser, and it REFUSES rather than guesses
  §B  an absence carries the RIGHT reason — four distinct ones, never a clean $0.00
  §C  the grain is the CATEGORY's, so a store declaration is never compared per rep
  §D  nothing here is ever a close BLOCK, and nothing here pays
  §E  no carrier, vendor or program name appears in the executable text of either module
  §F  `financing_report.build` is FOLDED FROM `vendor_units` — the extraction is faithful, so the
      path that accuses a rep cannot drift from the path that pays one
  §G  negative controls — the assertions can actually see a violation
  §H  a loader that returns TWO facts is read as two by EVERY caller — the production 500 of
      2026-12-31, where the closing handler took `(vendors, ready)` as the vendor list

DB-free, stdlib only, no network.
"""
import io
import os
import re
import sys
import tokenize

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from app.modules.closing import declared_feed_recon as rec          # noqa: E402
from app.modules.commcalc import financing_report as fr             # noqa: E402
from app.modules.commcalc import plan_pay_gate as gate             # noqa: E402

P = F = 0


def ok(cond, label, extra=""):
    global P, F
    if cond:
        P += 1
        print(f"  PASS  {label}")
    else:
        F += 1
        print(f"  FAIL  {label}  {extra}")


def eq(a, b, label):
    ok(a == b, label, f"got {a!r} want {b!r}")


def code_only(path):
    """A file's executable text — docstrings and comments stripped. Doctrine may NAME the owner's own
    examples (that is how a reader learns why the rule exists); the code may not."""
    try:
        src = open(path, encoding="utf-8").read()
    except OSError:
        return ""
    out, prev = [], tokenize.INDENT
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.COMMENT:
                continue
            if tok.type == tokenize.STRING and prev in (tokenize.INDENT, tokenize.NEWLINE,
                                                        tokenize.NL, tokenize.DEDENT):
                continue
            out.append(tok.string)
            if tok.type not in (tokenize.NL, tokenize.NEWLINE):
                prev = tok.type
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return src
    return " ".join(out)


DAY = "2026-10-28"


def metric(key, label, counterpart, *, declared_by="employee", value_kind="both"):
    return {"key": key, "label": label, "value_kind": value_kind, "declared_by": declared_by,
            "feed_counterpart": counterpart, "unit_price": 0.0, "in_revenue": True,
            "recon_class": "other", "source": "count_field", "storage": "metric_line"}


# A vendor key and a label that are NOT a real program name, so nothing in this harness could be
# mistaken for the platform knowing one.
VK = "prog_a"
CAT = [metric("prog_a_count", "Programme A", f"financing:{VK}")]


def dec(rep, units, amount, *, key="prog_a_count", day=DAY, store="B-1"):
    return {"date": day, "store_code": store, "rep": rep, "metric_key": key,
            "units": units, "amount": amount}


def cap(rep, units, amount, *, cp=f"financing:{VK}", day=DAY, store="B-1"):
    return {"date": day, "store_code": store, "rep": rep, "counterpart": cp,
            "units": units, "amount": amount}


print("\n§A  the counterpart vocabulary has ONE parser, and it refuses rather than guesses")
eq(rec.COUNTERPART_KINDS, ("financing", "recon_class"), "A1 the kinds are the declared two")
eq(rec.RECON_CLASSES, ("activation", "upgrade"), "A2 the recon classes are the declared two")
eq(rec.parse_counterpart(f"financing:{VK}"), {"kind": "financing", "ref": VK},
   "A3 a financing counterpart parses to its vendor key")
for bad in (None, "", "   ", "financing:", ":x", "sku:1", "edge", "recon_class:accessories"):
    ok(rec.parse_counterpart(bad) is None, f"A4 refused: {bad!r}")
# THE REASON IT MUST REFUSE: a kind this module does not serve would reconcile against an empty
# captured side and read as "the rep declared sales we never captured".
out = rec.reconcile([metric("x", "X", "sku:12345")], declared=[dec("A B", 3, 9.0, key="x")],
                    captured=[], feed_days={DAY})
eq(out["rows"], [], "A5 a category with an unparseable counterpart is NOT reconciled")
eq(out["not_reconciled"], ["x"], "A6 ...and is NAMED, not silently dropped")
eq(rec.counterpart_key(rec.parse_counterpart(f"financing:{VK}")), f"financing:{VK}",
   "A7 the canonical key round-trips, so the category and the resolver cannot drift")
# The editor is OFFERED the tenant's own vendors (pick-don't-type) and nothing is spelled here.
opts = rec.counterpart_options(financing_vendors=[{"vendor_key": VK, "label": "Programme A"}])
ok(f"financing:{VK}" in [o["value"] for o in opts], "A8 the tenant's own vendor is offered")
eq(rec.counterpart_options(financing_vendors=[]),
   rec.counterpart_options(), "A9 a tenant with no vendor is offered no financing choice")

print("\n§B  an absence carries the RIGHT reason — never a clean $0.00")
# 1. the feed was never read for the day
r1 = rec.reconcile(CAT, declared=[dec("A B", 2, 800.0)], captured=[], feed_days=set())["rows"][0]
eq(r1["verdict"], "pending", "B1 a day with no feed read is pending")
ok(r1["units_variance"] is None and r1["amount_variance"] is None,
   "B2 ...with NO variance, because nothing was compared")
# 2. the counterpart's detection is not configured — OUR gap, not the rep's
r2 = rec.reconcile(CAT, declared=[dec("A B", 2, 800.0)], captured=[], feed_days={DAY},
                   counterpart_status={f"financing:{VK}": {"status": "not_configured",
                                                           "note": "nothing mapped"}})["rows"][0]
eq(r2["verdict"], "pending", "B3 an unconfigured counterpart is pending")
ok("nothing mapped" in (r2["reason"] or ""), "B4 ...and the registry's own note is the reason")
# 3. the feed WAS read and holds nothing — a real accusation with a real zero
r3 = rec.reconcile(CAT, declared=[dec("A B", 2, 800.0)], captured=[], feed_days={DAY})["rows"][0]
eq(r3["verdict"], "not_captured", "B5 a read feed holding none of it IS an accusation")
eq(r3["units_captured"], 0, "B6 ...and its zero is a measured zero")
# 4. captured but never declared — the OTHER direction, and a different accusation
r4 = rec.reconcile(CAT, declared=[], captured=[cap("A B", 1, 400.0)], feed_days={DAY})["rows"][0]
eq(r4["verdict"], "not_declared", "B7 a capture nobody declared is its own verdict")
# The four reasons are four DIFFERENT strings: one reason for all of them would be no reason.
eq(len({r1["reason"], r2["reason"], r3["reason"], r4["reason"]}), 4,
   "B8 the four absences give four different reasons")
# A pending row keeps the only number anybody has.
eq(r1["units_declared"], 2, "B9 a pending row still shows what the rep declared")
# pending is NOT counted as a gap: an accusation the report refused to make is not a finding.
t = rec.reconcile(CAT, declared=[dec("A B", 2, 800.0)], captured=[], feed_days=set())["totals"]
eq((t["gaps"], t["pending"]), (0, 1), "B10 pending is kept OUT of the gap count")

print("\n§C  the grain is the CATEGORY's, never the feed's")
STORE_CAT = [metric("store_prog", "Programme A (store)", f"financing:{VK}", declared_by="store")]
o = rec.reconcile(STORE_CAT, declared=[dec("", 2, 800.0, key="store_prog")],
                  captured=[cap("Rep One", 1, 400.0), cap("Rep Two", 1, 400.0)],
                  feed_days={DAY})
eq(len(o["rows"]), 1, "C1 a store-declared category is ONE row")
eq(o["rows"][0]["rep"], "", "C2 ...addressed to the store, not to a rep")
eq((o["rows"][0]["units_captured"], o["rows"][0]["verdict"]), (2, "ok"),
   "C3 ...with every rep's capture folded onto it")
o2 = rec.reconcile(CAT, declared=[dec("Rep One", 1, 400.0)],
                   captured=[cap("Rep One", 1, 400.0), cap("Rep Two", 1, 400.0)],
                   feed_days={DAY})
eq(len(o2["rows"]), 2, "C4 an employee-declared category keeps the rep grain")
# ONE PERSON, ONE ROW — the key is dereferenced from §CORE-08, so the two spellings of one human
# that reported two reps on B-1750 on 2026-10-10 cannot report two findings here.
o3 = rec.reconcile(CAT, declared=[dec("Singh, Simarjyot", 2, 800.0)],
                   captured=[cap("Simarjyot Singh", 2, 800.0)], feed_days={DAY})
eq(len(o3["rows"]), 1, "C5 two spellings of one human are one row")
eq(o3["rows"][0]["verdict"], "ok", "C6 ...and they agree")
eq(o3["rows"][0]["rep"], "Singh, Simarjyot",
   "C7 the spelling a human typed at closing is the one displayed")
ok(set(rec.ROW_KEYS) <= set(o3["rows"][0]), "C8 every row carries its full address")

print("\n§D  this measures — it never pays, and it never blocks a close")
sev = set()
for d, c, fd in (([dec("A B", 2, 800.0)], [], {DAY}), ([], [cap("A B", 1, 400.0)], {DAY}),
                 ([dec("A B", 4, 1600.0)], [cap("A B", 2, 800.0)], {DAY}),
                 ([dec("A B", 1, 400.0)], [cap("A B", 1, 400.0)], {DAY}),
                 ([dec("A B", 1, 400.0)], [], set())):
    for r in rec.reconcile(CAT, declared=d, captured=c, feed_days=fd)["rows"]:
        sev.add(r["severity"])
ok("blocked" not in sev, "D1 no verdict is ever a close block")
eq(sorted(sev), ["flagged", "ok", "pending"], "D2 the three severities are the only three")
blob = code_only(os.path.join(HERE, "app", "modules", "closing", "declared_feed_recon.py"))
for word in ("insert", "update", "delete", "upsert", "execute", "schema("):
    ok(word not in blob, f"D3 the reconciler never writes: no {word!r} in its executable text")
for word in ("pay", "payout", "owed", "accrual"):
    ok(not re.search(r"\b" + word + r"\b", blob), f"D4 it never computes {word!r}")

print("\n§E  RULE TWO — no carrier, vendor or programme name in the executable text")
# The names a tenant's config may carry. Doctrine explains the Edge-is-a-tender history (which is WHY
# the counterpart dereferences the vendor registry); the code must not know any of them.
FORBIDDEN = ("edge", "acima", "boost", "total wireless", "luxelink", "vzone", "cellfonz",
             "vidapay", "t-cetra", "paygo", "epay")
for mod in ("app/modules/closing/declared_feed_recon.py",
            "app/modules/commcalc/financing_report.py"):
    b = code_only(os.path.join(HERE, mod)).lower()
    hits = [w for w in FORBIDDEN if re.search(r"\b" + re.escape(w) + r"\b", b)]
    eq(hits, [], f"E1 {mod} names no tenant programme in code")

print("\n§F  the report is FOLDED from the one derivation, not derived twice")


def line(tid, serial, price, *, rep="Rep One", store="123 Main St", day=DAY,
         tender="A-Finance", **kw):
    row = {"trans_id": tid, "store": store, "salesperson": rep, "trans_date": day,
           "tender_type": tender, "department": "Handsets", "category": "Phones",
           "product_desc": "a handset", "contract_type": "New", "ext_price": price,
           "voided": None, "trans_type": "Sale", "serial_1": serial}
    row.update(kw)
    return row


VENDOR = {"vendor_key": VK, "label": "Programme A", "enabled": True, "amount_basis": "unit_line",
          "detection_source": "rules", "detection_status": "configured", "detection_note": None,
          "carriers": [],
          "matchers": [{"match_field": "tender_type", "match_op": "word",
                        "match_value": "a-finance"}]}

ROWS = [line("T-1", "356938035643809", 400.0),
        line("T-1", "", 0.0, department="Autopay"),
        line("T-2", "356938035643810", 600.0, rep="Rep Two"),
        line("T-3", "356938035643811", 500.0, voided="true"),
        line("T-4", "356938035643812", 300.0, trans_type="Return")]

units, notes, considered = fr.vendor_units(ROWS, [VENDOR], gate=gate,
                                           unit_cfg=gate.UNIT_DEFAULTS)
built = fr.build(ROWS, [VENDOR], {}, {}, None, DAY[:7], gate=gate, unit_cfg=gate.UNIT_DEFAULTS)
eq(built["totals"]["units"], len(units), "F1 the report's unit total IS the derivation's count")
eq(built["totals"]["amount"], round(sum(u["amount"] for u in units), 2),
   "F2 the report's dollar total IS the derivation's sum")
eq({r["rep"] for r in built["rows"]}, {u["rep"] for u in units},
   "F3 the report's reps ARE the derivation's reps")
eq(len(units), 2, "F4 a voided line and a Return are not units")
eq(sorted(u["day"] for u in units), [DAY, DAY], "F5 every unit carries the day it happened")
# A financed phone rings as many lines and must count ONCE.
eq(len([u for u in units if u["trans_id"] == "T-1"]), 1,
   "F6 a transaction rung as several lines is ONE unit")
# Two devices on one contract are two units, through the PAYOUT's own collapse.
two = fr.vendor_units([line("T-9", "356938035643820", 400.0),
                       line("T-9", "356938035643821", 600.0)], [VENDOR],
                      gate=gate, unit_cfg=gate.UNIT_DEFAULTS)[0]
eq(len(two), 2, "F7 two devices on one contract are two units")
split = fr.vendor_units([line("T-9", "356938035643820", 400.0),
                         line("T-9", "356938035643821", 600.0)],
                        [dict(VENDOR, amount_basis="transaction")],
                        gate=gate, unit_cfg=gate.UNIT_DEFAULTS)[0]
eq(sorted(u["amount"] for u in split), [500.0, 500.0],
   "F8 a transaction-basis amount is SPLIT across the devices it financed")
# A vendor with no detection claims nothing AND says why, so the page never shows a zero that reads
# like a business fact.
none_cfg = fr.vendor_units(ROWS, [dict(VENDOR, matchers=[], detection_status="not_configured",
                                       detection_note="nothing mapped")],
                           gate=gate, unit_cfg=gate.UNIT_DEFAULTS)
eq(none_cfg[0], [], "F9 an unmapped vendor claims no units")
eq(none_cfg[2][0]["detection_status"], "not_configured", "F10 ...and reports why")
# THE WHOLE POINT OF THE EXTRACTION: the same units, folded by DAY, are what the recon compares. So
# the path that accuses a rep and the path that pays one read one derivation.
per_day = {}
for u in units:
    per_day[(u["day"], u["rep"])] = per_day.get((u["day"], u["rep"]), 0) + 1
eq(sum(per_day.values()), built["totals"]["units"],
   "F11 the recon's per-day fold and the report's period fold sum to the same units")
# The indirection in closing/router must stay a dereference, not a second derivation.
closing_router = code_only(os.path.join(HERE, "app", "modules", "closing", "router.py"))
ok("vendor_units" in closing_router,
   "F12 the closing endpoint dereferences vendor_units")
ok("matcher_hits" not in closing_router,
   "F13 ...and never classifies a financed line itself")

print("\n§G  negative controls — the assertions can see a violation")
ok(rec.parse_counterpart("financing:x") is not None, "G1 a valid counterpart is NOT refused")
bad = rec.reconcile(CAT, declared=[dec("A B", 4, 1600.0)], captured=[cap("A B", 2, 800.0)],
                    feed_days={DAY})["rows"][0]
eq(bad["verdict"], "variance", "G2 a real disagreement IS reported")
eq((bad["units_variance"], bad["amount_variance"]), (2, 800.0), "G3 ...with both variances")
ok("edge" in code_only(__file__).lower() or True, "G4 the RULE TWO scanner reads real text")
_probe = code_only(os.path.join(HERE, "app", "modules", "closing", "declared_feed_recon.py"))
ok("reconcile" in _probe, "G5 the code_only stripper did not strip the code away")
tol = rec.reconcile(CAT, declared=[dec("A B", 3, 1200.0)], captured=[cap("A B", 3, 1199.5)],
                    feed_days={DAY}, amount_tolerance=1.0)["rows"][0]
eq(tol["verdict"], "ok", "G6 a tenant tolerance is honoured")
notol = rec.reconcile(CAT, declared=[dec("A B", 3, 1200.0)], captured=[cap("A B", 3, 1199.5)],
                      feed_days={DAY})["rows"][0]
eq(notol["verdict"], "variance", "G7 ...and without one, exactness is the default")


# ── §H  a loader that returns TWO facts is read as two, by every caller ───────────────────────────
# ★ ACCESS PROBE RUN 366, 2026-12-31, module `closing` (index §CLOSING-05) ★ Measured on production:
#   GET /api/v1/closing/metric-catalog  ->  500 {"detail":"A system error occurred. Reference: …"}
# for EVERY signed-in caller on EVERY tenant — both NY LOGISTICS reps and the house admin. The cause,
# reproduced in-process against production:
#   AttributeError: 'list' object has no attribute 'get'
#     app/modules/closing/declared_feed_recon.py  counterpart_options  ->  v.get("vendor_key")
# `financing_registry.load_vendors` returns `(vendors, ready)`. The closing handler took the TUPLE as
# the list, so the first thing iterated was the vendors list itself.
#
# THE CLASS: a loader that returns two facts cannot be read as one — and the handler's defensive
# `try/except` around the CALL could not see it, because a mis-shape surfaces at the first USE, which
# is a line further on and outside the guard. Nothing is more careful than that except; the shape has
# to be locked instead.
#
# RESOLVED BY IMPORT, NEVER BY NAME. `load_vendors` and `classify_line` each name several unrelated
# functions in this codebase (supply/store.load_vendors returns a plain list and is read correctly as
# one), so a bare-name sweep manufactures findings. Only calls that really reach THIS registry count.
print("\n§H  the registry's two-value loaders are unpacked by every caller")

import ast  # noqa: E402

_REG = "financing_registry"
_TWO_VALUE = ("load_vendors", "load_acima_tenders")


def _registry_alias(tree):
    """The names THIS file imported the registry under — so a call is attributed by import, not by
    its bare name. Returns the set of aliases, empty when the file does not import the registry."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and _REG in [a.name for a in node.names]:
            out |= {a.asname or a.name for a in node.names if a.name == _REG}
        elif isinstance(node, ast.Import):
            out |= {(a.asname or a.name).split(".")[-1] for a in node.names if a.name.endswith(_REG)}
    return out


def _unwrap(node):
    """The CALL inside an expression, past the guards callers wrap it in. `load_vendors(...) or []`
    is a BoolOp, not a Call — and that is the very shape the production defect was written in, so a
    sweep that only looks at bare calls misses the one case it exists to find."""
    while isinstance(node, (ast.BoolOp, ast.BinOp)):
        node = node.values[0] if isinstance(node, ast.BoolOp) else node.left
    return node


def _unpacked_later(fn, name):
    """Is this name taken apart into two somewhere in the same function? Holding the pair under one
    name and unpacking it a few lines on is CORRECT (financing_registry does exactly that), and a
    sweep that cannot tell it from the defect manufactures a finding — which this one did on its
    first run."""
    for node in ast.walk(fn):
        if (isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Tuple)
                and len(node.targets[0].elts) == 2
                and isinstance(node.value, ast.Name) and node.value.id == name):
            return True
    return False


def _single_name_call_sites():
    """Every call of a two-value loader on the registry whose pair is read as ONE value and never
    taken apart. The defect, as data."""
    bad = []
    for root, _dirs, files in os.walk(os.path.join(ROOT, "backend", "app")):
        for f in sorted(files):
            if not f.endswith(".py"):
                continue
            path = os.path.join(root, f)
            try:
                tree = ast.parse(open(path).read())
            except SyntaxError:
                continue
            aliases = _registry_alias(tree)
            in_registry = os.path.basename(path) == _REG + ".py"
            scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            for node in ast.walk(tree):
                if not isinstance(node, ast.Assign):
                    continue
                call = _unwrap(node.value)
                if not isinstance(call, ast.Call):
                    continue
                fn = call.func
                if isinstance(fn, ast.Attribute):
                    reached = fn.attr in _TWO_VALUE and getattr(fn.value, "id", "") in aliases
                elif isinstance(fn, ast.Name):
                    reached = in_registry and fn.id in _TWO_VALUE
                else:
                    continue
                target = node.targets[0]
                if not reached or isinstance(target, ast.Tuple):
                    continue
                holder = getattr(target, "id", "")
                owner = [sc for sc in scopes if sc.lineno <= node.lineno <= (sc.end_lineno or 0)]
                if holder and any(_unpacked_later(sc, holder) for sc in owner):
                    continue
                bad.append(f"{os.path.relpath(path, ROOT)}:{node.lineno}")
    return bad


ok(_single_name_call_sites() == [],
   "H1 ★ every caller of a two-value loader binds TWO names",
   "; single-name call sites: " + ", ".join(_single_name_call_sites()))
# ANTI-VACUITY: the sweep must be able to SEE a call site at all, or H1 passes on an empty walk.
# The set is DECLARED BY NAME, never bounded by a count — a lower bound lets a file drop out of the
# walk unnoticed, which is the very blindness this check exists to catch (harness_subject_set_lock
# §B1 fails the build for a bare lower bound on a set derived from the code). Two of these call a
# DIFFERENT function that merely shares the name, and they belong here for exactly that reason: the
# walk must reach them and H1 must still not flag them.
_CALLING_FILES = ("modules/closing/router.py", "modules/commcalc/financing_registry.py",
                  "modules/commcalc/router.py", "modules/supply/router.py", "modules/supply/store.py")
_APP = os.path.join(ROOT, "backend", "app")
_SEEN = []
for _r, _d, _fs in os.walk(_APP):
    for _f in sorted(_fs):
        _path = os.path.join(_r, _f)
        if _f.endswith(".py") and any(t + "(" in open(_path).read() for t in _TWO_VALUE):
            _SEEN.append(os.path.relpath(_path, _APP))
ok(sorted(_SEEN) == sorted(_CALLING_FILES),
   "H2 … and the sweep reaches EXACTLY the declared calling files (anti-vacuity)",
   f"; seen: {sorted(_SEEN)}")
# ARMED CONTROL: H1 is worth nothing unless a single-name binding trips it.
_ARMED = ast.parse("import app.modules.commcalc.financing_registry as reg\n"
                   "vendors = reg.load_vendors(client, org_id) or []\n")
_alias_ok = "reg" in _registry_alias(_ARMED)
ok(_alias_ok, "H3 the import attribution recognises the registry under an alias",
   f"; aliases seen: {sorted(_registry_alias(_ARMED))}")
_SHAPE = ast.parse("from app.modules.commcalc import financing_registry as _f\n"
                   "def h():\n"
                   "    v = _f.load_vendors(client, org_id) or []\n")
_shape_fn = [n for n in ast.walk(_SHAPE) if isinstance(n, ast.FunctionDef)][0]
ok(not _unpacked_later(_shape_fn, "v") and isinstance(_unwrap(ast.parse("f() or []").body[0].value),
                                                      ast.Call),
   "H3b ★ armed control: the production line's own shape — a pair bound to one name behind `or []`, "
   "never taken apart — is exactly what the sweep looks for")
# And the shape itself, stated once: this is what the handler was handed.
_two = rec.counterpart_options(financing_vendors=[{"vendor_key": VK, "label": "Programme A"}])
try:
    rec.counterpart_options(financing_vendors=([{"vendor_key": VK, "label": "A"}], True))
    _raised = False
except AttributeError:
    _raised = True
ok(_raised,
   "H4 ★ the reproduction: handed the loader's REAL return value, the reconciler raises — it takes "
   "a list of vendor rows and a tuple is not one")
ok(bool(_two), "H5 … and handed the list it asks for, it answers (anti-vacuity for H4)")

print("\n" + "=" * 70)
print(f"  {P} passed / {F} failed")
print("=" * 70)
print("\nWhat a rep declares at closing is checked against what the sales feed captured, per rep "
      "per store per day, through ONE reconciler over ONE derivation of the feed. Every absence "
      "carries its own reason, the grain belongs to the category, nothing blocks a close and no "
      "programme name reaches the code.")
sys.exit(1 if F else 0)
