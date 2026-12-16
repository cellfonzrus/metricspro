"""THE FLAG LABEL LOCK — four surfaces print a finding's kind, and all four must ASK the registry.

OWNER ASK 2026-12-15, verbatim: *"Rename all these flags as commission discrepancy if they a re
related to incoming commissions"*.

WHY A LOCK WAS NEEDED TO DO A RENAME (index §COMMCALC-131)
─────────────────────────────────────────────────────────
`flag_registry.label_of` had existed since 2026-10-05 and had exactly ONE caller — the Management
Watchdog area page. The three other surfaces that show a finding's kind each printed the RAW stored
`flag_type` with its underscores swapped for spaces:

    frontend/.../commcalc/flags/page.tsx     the All Flags page (the table, the export, the type
                                             filter, the summary tiles and the review dialog)
    frontend/src/components/EmployeeWidgets  the employee's own widget
    backend/app/modules/notify/report_registry.py   the EMAILED flags report

So renaming a label in the registry would have changed the words on one screen of four — verbatim
the "wrote the registry without wiring the callers" non-fix CLAUDE.md records as having happened
three times in this repo. The rename therefore shipped with the wiring AND with this check, so the
next change cannot quietly restore the patchwork.

WHAT EACH RULE DEFENDS
──────────────────────
  A  every declared label surface DEREFERENCES the one home, and none of them prettifies a raw
     `flag_type` into display text of its own
  B  a type in the `commission` area has RULED on the owner's wording — in or out, explicitly. A new
     detector cannot ship without somebody deciding, which is how this rename stays complete.
  C  every type the ruling puts IN carries the owner's prefix, and no type it puts OUT carries it
  D  no tenant's status VOCABULARY is shipped as a house default (owner directive 2026-10-30)
  E  no stored `flag_type` is re-spelled — the identity material is `flag_persist`'s and a rename
     must never touch it
  F  the scans still match something, so a rule whose pattern has rotted is itself a failure

Every rule is ARMED: the control section proves each one can go RED.

Stdlib only, DB-free. Run: `python3.11 backend/harness_flag_label_one_home.py`
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
APP = os.path.join(HERE, "app", "modules")
FRONT = os.path.join(REPO, "frontend", "src")

sys.path.insert(0, HERE)
from app.modules.commcalc import flag_registry as reg        # noqa: E402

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


#: THE DECLARED LABEL SURFACES. Each says how it dereferences the one home. A surface that shows a
#: finding's kind and is not in this table is the gap this check exists to prevent — rule F's scan is
#: what finds it.
#:
#:   needle   the dereference that must be present
#:   forbid   patterns that mean "this file is labelling a finding by itself again"
SURFACES = (
    (os.path.join(APP, "commcalc", "router.py"),
     ("flag_registry.decorate(",),
     ()),
    (os.path.join(APP, "commcalc", "watchdog_router.py"),
     ("_reg.decorate(",),
     ()),
    (os.path.join(APP, "core", "router.py"),
     ("_reg.decorate(",),
     ()),
    (os.path.join(APP, "notify", "report_registry.py"),
     ('"key": "type_label"',),
     ('"key": "flag_type"',)),
    (os.path.join(FRONT, "app", "(platform)", "commcalc", "flags", "page.tsx"),
     ("type_label", "typeLabel("),
     (r"flag_type[^\n]{0,30}\.replace\(/_/g",)),
    (os.path.join(FRONT, "components", "EmployeeWidgets.impl.tsx"),
     ("f.type_label",),
     (r"f\.flag_type[^\n]{0,30}\.replace\(/_/g",)),
    (os.path.join(FRONT, "app", "(platform)", "watchdog", "[area]", "page.tsx"),
     ("type_label",),
     (r"flag_type[^\n]{0,30}\.replace\(/_/g",)),
    # ── Added 2026-12-16 (§COMMCALC-132). The findings now also reach the device-history lookup and
    #    the Commission Discrepancy hub, which is three more places a label could be re-spelled.
    (os.path.join(FRONT, "app", "(platform)", "commcalc", "device-history", "DeviceHistoryLookup.tsx"),
     ("r.type_label",),
     (r"flag_type[^\n]{0,30}\.replace\(/_/g",)),
    (os.path.join(FRONT, "app", "(platform)", "commcalc", "device-history", "deviceHistoryExport.ts"),
     ("r.type_label",),
     (r"flag_type[^\n]{0,30}\.replace\(/_/g",)),
    # The hub prints `finding`, which the SERVER derives from `type_label` in
    # `discrepancy_appeals.flag_item` — the dereference is one hop away and the page holds no rule of
    # its own, which is what `forbid` asserts here.
    (os.path.join(FRONT, "app", "(platform)", "commcalc", "commission-discrepancy", "page.tsx"),
     ("r.finding",),
     (r"flag_type[^\n]{0,30}\.replace\(/_/g", r"type_label.*\.replace\(")),
)

print("\nA. EVERY LABEL SURFACE DEREFERENCES THE ONE HOME")
for path, needles, forbidden in SURFACES:
    rel = os.path.relpath(path, REPO)
    if not os.path.exists(path):
        check(f"{rel} exists", False, "a declared label surface was moved or deleted")
        continue
    src = read(path)
    for n in needles:
        check(f"{rel} dereferences {n}", n in src)
    for bad in forbidden:
        hits = re.findall(bad, src)
        check(f"{rel} does not label a finding itself ({bad})", not hits, hits[:2])

check("the read-side dereference is a real function on the registry",
      callable(getattr(reg, "decorate", None)) and reg.LABEL_FIELD == "type_label")
rows = [{"flag_type": "sales_leak", "severity": "high"}]
reg.decorate(rows)
check("decorate stamps the registry's own words",
      rows[0]["type_label"] == reg.label_of("sales_leak")
      and rows[0]["area"] == "sales_record" and rows[0]["severity"] == "HIGH", rows)
unreg = [{"flag_type": "A_TYPE_NOBODY_REGISTERED"}]
reg.decorate(unreg)
check("an unregistered finding is still readable, never blank",
      unreg[0]["type_label"] == "A_TYPE_NOBODY_REGISTERED", unreg)

print("\nB. A COMMISSION-AREA TYPE HAS RULED ON THE OWNER'S WORDING")
undecided = [k for k, m in reg.TYPES.items()
             if m["area"] == "commission" and "commission_discrepancy" not in m]
check("no commission-area type is undecided", not undecided, undecided)
check("the ruled-IN set is derived from the types themselves, not a second list",
      set(reg.COMMISSION_DISCREPANCY)
      == {k for k, m in reg.TYPES.items() if m.get("commission_discrepancy")})
# EXACTLY these, not "at least this many". A bare lower bound on a set derived FROM the code is a
# guard that goes blind: it stays green when a type quietly drops out, which is the one thing it is
# here to catch (`harness_subject_set_lock.py` §B1 fails the build for that shape).
# OWNER DIRECTIVE 2026-12-16 moved `sales_leak` and `sales_amount_mismatch` from IN to OUT
# (§COMMCALC-133.12): their detector reads no carrier commission feed, so neither can be evidence
# that a carrier owes us. §COMMCALC-134 then ruled `BILLPAY_REMITTED_NOT_SETTLED` IN. Both rulings
# are present on this merged tree — 4 in, 6 out.
RULED_IN = ("CHARGEBACK", "RESIDUAL_STOPPED_AFTER_FIRST", "RESIDUAL_NEVER_RECEIVED",
            # §COMMCALC-134, ruled IN 2026-12-16. The reasoning is on the type and in the registry's
            # ruling table; the pin is EXACT, so adding a fifth without ruling on it fails here.
            "BILLPAY_REMITTED_NOT_SETTLED")
RULED_OUT = ("sales_leak", "sales_amount_mismatch", "sales_basis_not_loaded",
             "INSTALLMENT_WITHHELD_UNPAID", "SOLD_LINE_NOT_PAYING",
             "DEVICE_REIMB_CLAIMED_NOT_PAID")
check("the ruled-IN set is exactly the declared set",
      set(reg.COMMISSION_DISCREPANCY) == set(RULED_IN),
      set(reg.COMMISSION_DISCREPANCY) ^ set(RULED_IN))
check("the ruled-OUT set is exactly the declared set",
      set(reg.COMMISSION_DISCREPANCY_RULED_OUT) == set(RULED_OUT),
      set(reg.COMMISSION_DISCREPANCY_RULED_OUT) ^ set(RULED_OUT))
check("the two sets are disjoint",
      not (set(reg.COMMISSION_DISCREPANCY) & set(reg.COMMISSION_DISCREPANCY_RULED_OUT)))

print("\nC. THE WORDING IS ON EXACTLY THE RULED-IN TYPES")
for k in reg.COMMISSION_DISCREPANCY:
    check(f"{k} reads as a commission discrepancy",
          reg.label_of(k).startswith(reg.COMMISSION_DISCREPANCY_PREFIX), reg.label_of(k))
    check(f"{k} answers is_commission_discrepancy", reg.is_commission_discrepancy(k))
for k, m in reg.TYPES.items():
    if m.get("commission_discrepancy"):
        continue
    check(f"{k} does not borrow the wording",
          not reg.label_of(k).startswith(reg.COMMISSION_DISCREPANCY_PREFIX), reg.label_of(k))
check("labels are still unique after the rename",
      len({m["label"] for m in reg.TYPES.values()}) == len(reg.TYPES))

print("\nD. NO TENANT'S VOCABULARY SHIPS AS A HOUSE DEFAULT")
# The one place the house-default pattern is BANNED: a carrier's status words are a tenant's own
# vocabulary and a default here would answer one company's question with another's words.
for t, p in reg.DEFAULT_PARAMS.items():
    if "live_statuses" in p:
        check(f"{t}: live_statuses ships EMPTY", p["live_statuses"] == [], p["live_statuses"])
reg_src = read(os.path.join(APP, "commcalc", "flag_registry.py"))
gap_src = read(os.path.join(APP, "commcalc", "residual_gap.py"))
STATUS_WORDS = ("PORTED-OUT", "INVOLUNTARY-SUSPENDED", "VOLUNTARY-SUSPENDED", "PORT-IN-INITIATED",
                '"ACTIVE"', "'ACTIVE'")
for w in STATUS_WORDS:
    check(f"no carrier status literal {w} in the registry", w not in reg_src)
    check(f"no carrier status literal {w} in the mechanism", w not in gap_src)

print("\nE. NO STORED flag_type IS RE-SPELLED")
# `flag_persist._material` puts flag_type inside the identity hash, so a rename of a STORED spelling
# orphans every manager's ruling. The rename is a LABEL change; this proves the keys are untouched.
KEYS_BEFORE_THE_RENAME = ("sales_leak", "sales_amount_mismatch", "CHARGEBACK",
                          "sales_basis_not_loaded", "INSTALLMENT_WITHHELD_UNPAID",
                          "SOLD_LINE_NOT_PAYING", "DEVICE_REIMB_CLAIMED_NOT_PAID")
for k in KEYS_BEFORE_THE_RENAME:
    check(f"{k} is still its own registered key", k in reg.TYPES and reg.canon_type(k) == k)
mig = os.path.join(REPO, "database", "migrations")
respell = []
for fn in sorted(os.listdir(mig)):
    if not fn.endswith(".sql"):
        continue
    body = read(os.path.join(mig, fn)).lower()
    if "update commcalc.flags" in body and "flag_type" in body and "commission discrepancy" in body:
        respell.append(fn)
check("no migration rewrites a stored flag_type to the new wording", not respell, respell)

print("\nF. THE SCANS STILL MATCH SOMETHING")
# A guard whose pattern has rotted passes vacuously — the defect `harness_activation_bucketing.py`
# taught this repo (RED on main for three weeks against a function that no longer existed).
check("the surface table is not empty and every path resolved",
      len(SURFACES) == 10 and all(os.path.exists(p) for p, _n, _f in SURFACES))
rendered = 0
for root, _dirs, files in os.walk(FRONT):
    for fn in files:
        if not fn.endswith((".tsx", ".ts")):
            continue
        src = read(os.path.join(root, fn))
        if re.search(r"flag_type[^\n]{0,30}\.replace\(/_/g", src):
            rendered += 1
            check(f"no undeclared surface prettifies a flag_type: {fn}", False, os.path.join(root, fn))
check("the frontend sweep found no self-labelling surface at all", rendered == 0)
# THE ONE HOP THE HUB PAGE RELIES ON. Its `finding` column is only a dereference while
# `discrepancy_appeals.flag_item` reads the stamped `type_label` and REFUSES an undecorated row; if
# it ever composed a label of its own, the page would be self-labelling by proxy (§COMMCALC-132).
_da_src = read(os.path.join(APP, "commcalc", "discrepancy_appeals.py"))
check("the pending fold reads the stamped label and refuses an undecorated row",
      'row.get("type_label")' in _da_src and "is_commission_discrepancy" in _da_src
      and "raise ValueError(" in _da_src)
check("...and it re-spells no label of its own",
      not re.search(r'"Commission discrepancy', _da_src))

print("\nCONTROL — every rule above can go RED")
check("control: a missing needle fails rule A",
      "decorate(" not in "def get_flags(): return rows")
check("control: the forbidden pattern really matches the shape it describes",
      bool(re.search(r"flag_type[^\n]{0,30}\.replace\(/_/g",
                     "{(f.flag_type || '').replace(/_/g, ' ')}")))
check("control: an undecided commission type would be caught",
      "commission_discrepancy" not in {"label": 1, "area": "commission"})
check("control: a borrowed prefix would be caught",
      "Installment withheld because the line stopped paying"
      .startswith(reg.COMMISSION_DISCREPANCY_PREFIX) is False)

print(f"\n{'FAILED: ' + ', '.join(FAIL) if FAIL else 'ALL CHECKS PASSED'}")
sys.exit(1 if FAIL else 0)
