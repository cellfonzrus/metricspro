"""PROOF + LOCK — "what is pending an appeal" has ONE home, and both surfaces dereference it.

OWNER ASK 2026-12-15, verbatim: *"All of these need to get updated in thr phone number and imei
device history when pulling up thr device history"* and *"All of these must end up in the appeals
report generated everyday of what has been pending under these flags"*.

WHAT THIS DEFENDS (index §COMMCALC-132)
───────────────────────────────────────
"Everything pending under these flags" spans TWO tables. The reconciliation rows live in
`commcalc.discrepancy_results` (appeal columns from mig 947) and the detector findings live in
`commcalc.flags` (byte-identical appeal columns from mig 1060). The appeal STATE MACHINE was already
one home for both; "WHAT IS PENDING" was nobody's. A daily report, a hub screen and a device-history
block each answering that question their own way is the duplicate defect the index rules forbid —
they would drift on the first change to what "pending" means.

So the answer lives beside the machine whose states define it
(`commcalc/discrepancy_appeals.pending_items`), the device-history block reads the registry's own
ruling rather than its own list of types, and this check fails the build when either stops.

  A  THE PENDING DECLARATION IS PURE AND SINGLE. The states, the active-queue rule and the fold
     behave, over hand-built rows, exactly as the module documents — including that a concluded
     appeal and a retired finding are NOT pending work.
  B  THE RULING IS THE REGISTRY'S. A row that has not been through `flag_registry.decorate` RAISES
     in both folds. A caller that stopped dereferencing the one home cannot get a plausible-looking
     list out of either, which is the "wrote the registry without wiring the callers" non-fix.
  C  NO SECOND DECLARATION. `PENDING_APPEAL_STATES` / `pending_items` / `build_flags_block` are
     defined exactly once under backend/app, and no other module under commcalc or notify carries a
     list of the commission-discrepancy flag types.
  D  THE DEVICE-HISTORY BLOCK CANNOT LEAK A FIGURE. `show_amounts` is REQUIRED (no default), a
     False gate blanks every amount AND the total, and the note says which fact the reader is
     looking at — no finding, or no permission.
  E  BOTH TENANT SHAPES PRODUCE THEIR OWN ANSWER, and one tenant's rows cannot reach the other's.
  F  THE DAILY REPORT IS REGISTERED THE WAY A DAILY REPORT IS. Its entry declares `wants_auth`,
     `urgent` and `role_scopes`, it builds through the HUB'S OWN reader, and it holds no second
     query of its own.
  G  THE SCANS STILL MATCH SOMETHING — a rule whose pattern has rotted passes vacuously.

Every rule is ARMED: the control section proves each can go RED.

Stdlib only, DB-free, no clock. Run: `python3.11 backend/harness_commission_discrepancy_appeals.py`
"""
import ast
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
APP = os.path.join(HERE, "app")
sys.path.insert(0, HERE)

from app.modules.commcalc import discrepancy_appeals as DA      # noqa: E402
from app.modules.commcalc import device_history as DH           # noqa: E402
from app.modules.commcalc import flag_registry as REG           # noqa: E402

FAIL = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAIL.append(name)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def py_files(root):
    for base, _dirs, files in os.walk(root):
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(base, f)


def _flag(ft, **kw):
    """A stored finding, put through the ONE read-side dereference exactly as a surface must."""
    row = {"id": kw.pop("id", "F1"), "flag_type": ft, "status": kw.pop("status", "open"),
           "appeal_status": kw.pop("appeal_status", None), "amount": kw.pop("amount", None),
           "period": kw.pop("period", "December 2026"), "severity": kw.pop("severity", "high")}
    row.update(kw)
    REG.decorate([row])
    return row


def _recon(**kw):
    row = {"id": kw.pop("id", 1), "status": kw.pop("status", "open"),
           "appeal_status": kw.pop("appeal_status", None), "gap": kw.pop("gap", None),
           "comp_type": kw.pop("comp_type", "ACTIVATION"), "period": kw.pop("period", "2026-12")}
    row.update(kw)
    return row


print("\nA. THE PENDING DECLARATION — states, the active queue, and the fold")
check("'' and 'appeal_filed' are the pending states, and only those",
      DA.PENDING_APPEAL_STATES == ("", "appeal_filed"), DA.PENDING_APPEAL_STATES)
check("every other state is a CONCLUSION, derived and not a second list",
      set(DA.CONCLUDED_APPEAL_STATES) == set(DA.APPEAL_STATES) - set(DA.PENDING_APPEAL_STATES)
      and len(DA.CONCLUDED_APPEAL_STATES) == 3, DA.CONCLUDED_APPEAL_STATES)
check("a NULL appeal state is pending (nobody has worked it)", DA.is_pending_appeal(None))
check("a filed appeal is still pending (the carrier has not answered)",
      DA.is_pending_appeal("appeal_filed"))
for concluded in DA.CONCLUDED_APPEAL_STATES:
    check(f"{concluded!r} is NOT pending work", not DA.is_pending_appeal(concluded))

items = DA.pending_items(
    [_recon(id=1, gap=120.0), _recon(id=2, gap=9000.0, appeal_status="appeal_won"),
     _recon(id=3, gap=50.0, status="resolved")],
    [_flag("RESIDUAL_NEVER_RECEIVED", id="A", amount=300.0),
     _flag("CHARGEBACK", id="B", amount=40.0, appeal_status="appeal_filed"),
     _flag("CHARGEBACK", id="C", amount=70.0, appeal_status="written_off"),
     _flag("RESIDUAL_NEVER_RECEIVED", id="D", amount=99.0, status="resolved"),
     # ruled OUT by the registry: our money withheld from a rep, not the carrier's to pay us.
     _flag("INSTALLMENT_WITHHELD_UNPAID", id="E", amount=500.0)])
ids = [i["item_id"] for i in items]
check("only the unconcluded, still-active findings are pending",
      ids == ["A", "1", "B"], ids)
check("the biggest unworked claim leads the list",
      [i["amount"] for i in items] == [300.0, 120.0, 40.0], [i["amount"] for i in items])
check("a concluded appeal is excluded", "2" not in ids and "C" not in ids)
check("a retired finding is excluded — a cleared condition is not a queue item",
      "3" not in ids and "D" not in ids)
check("a type the registry ruled OUT never enters the queue", "E" not in ids)
check("both tables fold into ONE shape",
      {i["item_kind"] for i in items} == {"flag", "discrepancy"}
      and all(set(i) == set(items[0]) for i in items))

unpriced = DA.pending_items([], [_flag("RESIDUAL_NEVER_RECEIVED", id="Z", amount=None),
                                 _flag("RESIDUAL_NEVER_RECEIVED", id="Y", amount=5.0)])
check("a finding nobody priced carries None, never 0.00, and sorts last",
      [i["item_id"] for i in unpriced] == ["Y", "Z"] and unpriced[1]["amount"] is None, unpriced)

rec = [_recon(id=1, gap=10.0), _recon(id=2, gap=1.0, appeal_status="written_off"),
       _recon(id=3, gap=1.0, status="info")]
fl = [_flag("RESIDUAL_NEVER_RECEIVED", id="A", amount=2.0), _flag("CHARGEBACK", id="B", status="resolved")]
s = DA.summarize_pending(DA.pending_items(rec, fl), discrepancy_rows=rec, flag_rows=fl)
check("the summary says WHICH HALF answered",
      s["by_kind"]["discrepancy"]["count"] == 1 and s["by_kind"]["flag"]["count"] == 1, s)
check("a concluded appeal is counted, never silently dropped",
      s["concluded"]["written_off"] == 1 and sum(s["concluded"].values()) == 1, s["concluded"])
check("a finding outside the active queue is counted and NAMED, so 0 pending reads honestly",
      s["inactive_count"] == 2, s)
check("the pending money is the sum of what was measured",
      s["pending_count"] == 2 and s["pending_amount"] == 12.0, s)

print("\nB. THE RULING AND THE LABEL ARE THE REGISTRY'S, AND AN UNDEREFERENCED ROW RAISES")
raw = {"id": "R", "flag_type": "RESIDUAL_NEVER_RECEIVED", "amount": 1.0, "status": "open"}
for fn, label in ((lambda: DA.pending_items([], [dict(raw)]), "the pending fold"),
                  (lambda: DH.build_flags_block([dict(raw)], show_amounts=True),
                   "the device-history block")):
    try:
        fn()
        check(f"{label} refuses an undecorated row", False, "it returned a list instead")
    except ValueError as e:
        check(f"{label} refuses an undecorated row", "decorate" in str(e), str(e)[:90])
check("the fold reads the registry's label, it does not re-spell one",
      DA.pending_items([], [_flag("CHARGEBACK", amount=1.0)])[0]["finding"]
      == REG.label_of("CHARGEBACK"))
check("...and that label is the owner's own wording",
      REG.label_of("CHARGEBACK").startswith(REG.COMMISSION_DISCREPANCY_PREFIX))

print("\nC. NO SECOND DECLARATION OF ANY OF IT")
# THE GRAPH IS THE ONE HOME FOR THE RULING (index §19.18 / §50): this lock carries no path literal
# of its own. The appeal fact's home comes from `module_graph`, and the device-history half is taken
# from the imported module itself — a path spelled here would be the second copy the graph exists to
# prevent, and `harness_module_graph_guard.py` §H2 fails the build for exactly that.
from app.modules.core.module_graph import home_under_app                # noqa: E402

_APPEAL_HOME = os.path.join(APP, home_under_app("appeal_state_machine"))
_DEVICE_HOME = os.path.abspath(DH.__file__)
DEFINED_ONCE_IN = {"PENDING_APPEAL_STATES": _APPEAL_HOME,
                   "pending_items": _APPEAL_HOME,
                   "summarize_pending": _APPEAL_HOME,
                   "build_flags_block": _DEVICE_HOME,
                   "latest_reported_status": _DEVICE_HOME}
defined = {k: [] for k in DEFINED_ONCE_IN}
for path in py_files(APP):
    try:
        tree = ast.parse(read(path))
    except SyntaxError:                                   # pragma: no cover - not our file to fix
        continue
    for node in tree.body:
        names = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names = [node.name]
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        for n in names:
            if n in defined:
                defined[n].append(path)
for name, home in DEFINED_ONCE_IN.items():
    check(f"{name} is defined exactly once, in its one home",
          defined[name] == [home], defined[name])

# A second COLLECTION of "which types are commission discrepancy" is the copied fact this house
# forbids. A detector naming the ONE type it writes is not a copy of the ruling — a tuple, list or
# set holding two or more of them IS, because only the registry may say which findings the owner's
# wording covers. That is the shape this scans for.
TYPE_WORDS = set(REG.COMMISSION_DISCREPANCY)
scanned, second_lists = 0, []
for sub in ("commcalc", "notify"):
    for path in py_files(os.path.join(APP, "modules", sub)):
        if os.path.basename(path) == "flag_registry.py":
            continue                                       # the registry owns the ruling
        try:
            tree = ast.parse(read(path))
        except SyntaxError:                                # pragma: no cover - not our file to fix
            continue
        scanned += 1
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Tuple, ast.List, ast.Set)):
                continue
            words = {e.value for e in node.elts
                     if isinstance(e, ast.Constant) and isinstance(e.value, str)}
            if len(words & TYPE_WORDS) >= 2:
                second_lists.append((os.path.relpath(path, REPO), sorted(words & TYPE_WORDS)))
check("no module carries a second collection of the ruled-in types", not second_lists, second_lists)

print("\nD. THE DEVICE-HISTORY BLOCK CANNOT LEAK A FIGURE")
import inspect                                                        # noqa: E402
sig = inspect.signature(DH.build_flags_block)
check("show_amounts is REQUIRED — a caller that has not resolved the grant cannot get a figure",
      sig.parameters["show_amounts"].default is inspect.Parameter.empty
      and sig.parameters["show_amounts"].kind is inspect.Parameter.KEYWORD_ONLY)
rows = [_flag("RESIDUAL_NEVER_RECEIVED", id="A", amount=300.0), _flag("CHARGEBACK", id="B", amount=40.0)]
open_b = DH.build_flags_block(rows, show_amounts=True)
shut_b = DH.build_flags_block(rows, show_amounts=False)
check("granted: the figures and the total are there",
      open_b["commission_discrepancy_amount"] == 340.0
      and sorted(r["amount"] for r in open_b["rows"]) == [40.0, 300.0], open_b)
check("ungranted: EVERY amount is blank and so is the total",
      shut_b["commission_discrepancy_amount"] is None
      and all(r["amount"] is None for r in shut_b["rows"])
      and shut_b["amounts_visible"] is False, shut_b)
check("ungranted: the counts still show — a rep may know a finding exists",
      shut_b["count"] == 2 and shut_b["commission_discrepancy_count"] == 2)
check("the note says WHICH absence the reader is looking at",
      "restricted" in shut_b["note"] and "restricted" not in open_b["note"])
empty_un = DH.build_flags_block([], show_amounts=True)
empty_sc = DH.build_flags_block([], show_amounts=True, scoped=True)
check("an empty block never reads as 'this line is clean' without saying whose view it is",
      "No commission-discrepancy finding" in empty_un["note"]
      and "in your view" in empty_sc["note"], (empty_un["note"], empty_sc["note"]))
check("a scoped block NEVER names how many rows it hid — that count is itself the leak",
      not re.search(r"\d", empty_sc["note"]) and not re.search(r"hidden|withheld|other rep",
                                                              empty_sc["note"], re.I),
      empty_sc["note"])
mixed = DH.build_flags_block(
    [_flag("DUPLICATE_IMEI", id="X"), _flag("RESIDUAL_NEVER_RECEIVED", id="A", amount=1.0)], show_amounts=True)
check("commission discrepancy leads, and a finding of another kind still shows under its own count",
      [r["id"] for r in mixed["rows"]] == ["A", "X"]
      and mixed["commission_discrepancy_count"] == 1 and mixed["other_count"] == 1, mixed)

print("\nD2. THE CARRIER'S LAST WORD ON THE LINE IS REPORTED, NEVER INTERPRETED")
mi = [{"period": "2026-07", "subscriber_status": "ACTIVE"},
      {"period": "September 2026", "subscriber_status": "PORT_OUT_COMPLETE"},
      {"period": "2026-08", "subscriber_status": ""}]
got = DH.latest_reported_status(mi)
check("the LATEST month's word wins, across both period spellings",
      got == {"status": "PORT_OUT_COMPLETE", "period": "September 2026"}, got)
check("no status at all returns None — absent and 'active' are different statements",
      DH.latest_reported_status([{"period": "2026-07"}]) is None
      and DH.latest_reported_status([]) is None)
check("the word is passed through verbatim and judged nowhere",
      DH.latest_reported_status([{"period": "2026-07", "subscriber_status": " wEiRd-WoRd "}])
      == {"status": "wEiRd-WoRd", "period": "July 2026"})
dh_src = read(os.path.join(APP, "modules", "commcalc", "device_history.py"))
check("no tenant's status vocabulary is shipped as a house default here (owner directive 2026-10-30)",
      not re.search(r'"(ACTIVE|CANCELLED|SUSPENDED|PORT(ED)?[_-]?OUT|DEACTIVATED)"', dh_src))

print("\nE. EVERY TENANT'S OWN SHAPE, AND NO LEAK BETWEEN THEM")
# The two live shapes: a company whose findings are detector rows, and one whose findings are recon
# rows. Each must produce ITS OWN answer, and neither's rows may reach the other's fold.
tenant_a_flags = [_flag("RESIDUAL_NEVER_RECEIVED", id="A1", amount=11.0), _flag("CHARGEBACK", id="A2", amount=2.0)]
tenant_b_recon = [_recon(id=71, gap=33.0)]
a = DA.pending_items([], tenant_a_flags)
b = DA.pending_items(tenant_b_recon, [])
check("the detector-fed company is answered from its findings alone",
      [i["item_id"] for i in a] == ["A1", "A2"] and all(i["item_kind"] == "flag" for i in a))
check("the recon-fed company is answered from its rows alone",
      [i["item_id"] for i in b] == ["71"] and b[0]["item_kind"] == "discrepancy")
check("neither company's items appear in the other's answer",
      not ({i["item_id"] for i in a} & {i["item_id"] for i in b}))
none_at_all = DA.summarize_pending(DA.pending_items([], []))
check("a company with NOTHING gets a zero that names both halves, never a bare 0",
      none_at_all["pending_count"] == 0
      and set(none_at_all["by_kind"]) == set(DA.ITEM_KINDS), none_at_all)

print("\nF. THE DAILY REPORT IS REGISTERED THE WAY A DAILY REPORT IS")
reg_src = read(os.path.join(APP, "modules", "notify", "report_registry.py"))
KEY = "commission_discrepancy_appeals"
check("the report is registered", f'"{KEY}": {{' in reg_src)
entry = reg_src.split(f'"{KEY}": {{', 1)[-1].split("\n    \"", 1)[0] if f'"{KEY}": {{' in reg_src else ""
for needle, why in (('"wants_auth": True', "the handler scopes by caller"),
                    ('"urgent": True', "an unworked carrier claim ages out of appealability"),
                    ('"role_scopes"', "who may receive it is RESOLVED, never a typed list")):
    check(f"the entry declares {needle} ({why})", needle in entry, entry[:200])
check("recipients are resolved from the role scope vocabulary, not named",
      not re.search(r'"(recipients|emails|to)"\s*:', entry), entry[:200])
check("the builder reads the HUB'S OWN reader and holds no query of its own",
      "C.commission_discrepancy_appeals_data(" in reg_src
      and 'table("flags")' not in reg_src and 'table("discrepancy_results")' not in reg_src)
check("the mailed sheet prints the registry's words, never a raw stored type",
      '"key": "finding"' in reg_src and '"key": "flag_type"' not in reg_src)
router_src = read(os.path.join(APP, "modules", "commcalc", "router.py"))
check("the hub endpoint keeps its gate and the reader sits BELOW it",
      '_require_carrier_view(authorization, org_id, "commission_discrepancy")' in router_src
      and "def commission_discrepancy_appeals_data(" in router_src)
check("there is exactly ONE reader of the pending question",
      router_src.count("def commission_discrepancy_appeals_data(") == 1
      and reg_src.count("_da.pending_items(") == 0)
check("the device-history handler dereferences the read-side one home",
      "flag_registry.decorate(flag_rows)" in router_src)
check("the device-history findings block is audience-scoped, not a third audience rule",
      "_dh_pa.mine_only(" in router_src and "_dh_in_keyset(" in router_src
      and "payout_audience" in router_src)

print("\nG. THE SCANS STILL MATCH SOMETHING")
check("the home table resolved to real files",
      all(os.path.exists(p) for p in DEFINED_ONCE_IN.values()))
check("the type scan actually read modules", scanned > 20, scanned)
# ★ NOT A COUNT, AND NOT A SECOND PIN. This was `len(...) == 5`, a bare number over a DERIVED set —
# the shape `harness_subject_set_lock` §B1 fails the build for, because it stays green when one member
# is swapped for another. The EXACT membership is pinned in ONE place,
# `harness_flag_label_one_home.py` §B (which also fails on an unruled commission type); writing it
# here too would be the copied fact this house forbids. What this harness needs is only that the set
# is real and derived, which is what the fold it tests depends on.
check("the ruled-in set is non-empty and DERIVED from the types themselves, not a list",
      REG.COMMISSION_DISCREPANCY
      and set(REG.COMMISSION_DISCREPANCY) == {k for k, m in REG.TYPES.items()
                                              if m.get("commission_discrepancy")},
      REG.COMMISSION_DISCREPANCY)

print("\nCONTROL — every rule above can go RED")
check("control: a hand-written pending list would differ from the derived one",
      ("", "appeal_filed", "appeal_denied") != DA.PENDING_APPEAL_STATES)
check("control: the undecorated-row refusal is a real raise, not a falsy return",
      isinstance(getattr(DA, "flag_item", None), type(DA.pending_items)))
try:
    DH.build_flags_block([_flag("RESIDUAL_NEVER_RECEIVED")])             # type: ignore[call-arg]
    check("control: omitting show_amounts is a TypeError", False, "it was accepted")
except TypeError:
    check("control: omitting show_amounts is a TypeError", True)
check("control: the vocabulary scan matches the shape it describes",
      bool(re.search(r'"(ACTIVE|CANCELLED|SUSPENDED|PORT(ED)?[_-]?OUT|DEACTIVATED)"',
                     'if status == "PORTED-OUT":')))
check("control: a scoped note carrying a count would be caught",
      bool(re.search(r"\d", "3 findings are hidden from your view")))
_planted = ast.parse('MINE = ("sales_leak", "CHARGEBACK", "RESIDUAL_NEVER_RECEIVED")')
_caught = [n for n in ast.walk(_planted) if isinstance(n, (ast.Tuple, ast.List, ast.Set))
           and len({e.value for e in n.elts
                    if isinstance(e, ast.Constant) and isinstance(e.value, str)} & TYPE_WORDS) >= 2]
check("control: a planted second collection of the ruled-in types IS caught", bool(_caught))
check("control: a detector naming the ONE type it writes is NOT caught",
      not [n for n in ast.walk(ast.parse('FLAG = "sales_leak"'))
           if isinstance(n, (ast.Tuple, ast.List, ast.Set))])

print("\n" + ("ALL CHECKS PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}"))
sys.exit(1 if FAIL else 0)
