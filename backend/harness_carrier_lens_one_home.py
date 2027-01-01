"""HARNESS — "WHICH CARRIER IS THIS TENANT'S" HAS ONE HOME, and a report may not answer it privately.

WHAT WENT WRONG, so nobody re-derives it (owner 2026-12-06: *"fix th aparameter where the carrier is
left blacnk as it has to be same carrier as the other stores being a part of the same tenanat"*).

`GET /commcalc/sales-comparison` kept its OWN copy of the default-carrier precedence, inline in the
endpoint body, and read the carrier table into a local named `crows` — the name the COMPARE WINDOW's
sale rows were already held in. So on every call that did not name a carrier, which is the screen's
default state, the comparison month was destroyed before any arithmetic saw it: each store ×
category read `previous = 0` and `previous_txns` read the number of carrier rows. Measured on live
LuxeLink NY, 1,100 October transactions arrived as 1.

THE DEFECT IS THE DUPLICATE, NOT THE SHADOWED LOCAL. `report_labels.default_carrier` already decided
that precedence (the `is_default` row, else the sole row, else the first), and
`exec_metric_defs.default_carrier_code` already delegated to it. The endpoint was the second answer,
so it could drift — and it did, in a way no renaming discipline would have prevented: the two
spellings `total` and `total wireless` for ONE tenant's ONE carrier, depending only on whether the
caller picked the lens or left it blank. `report_labels.active_carrier_lens` is now the one home for
"the lens this report applies", normalized, and the router dereferences it.

WHAT THIS HARNESS ENFORCES
  A · `report_labels.active_carrier_lens` behaves: a picked lens is normalized; a blank lens
      resolves this tenant's own carrier; a tenant with no carrier rows gets '' — never another
      tenant's carrier and never a house 'boost' it did not pick; a dead carrier table degrades.
  B · `commcalc/router.py` holds NO private copy of the precedence outside the carrier CRUD
      endpoints, which legitimately WRITE `is_default`.
  C · A SHRINK-ONLY PIN on the second copies that still exist elsewhere. Each is named with what it
      asks, so "we know about it" is on the record rather than implied. The number may fall and may
      never rise: a NEW private copy fails the build.

  python3 backend/harness_carrier_lens_one_home.py
"""
import ast
import os
import sys
from app.core.source_segment import source_segment  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.modules.commcalc import report_labels as rl   # noqa: E402

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f"\n        {detail}" if detail else ""))


class _Client:
    """A supabase-shaped double serving one org's carrier rows."""

    def __init__(self, rows):
        self._rows = rows

    def schema(self, _s):
        return self

    def table(self, _t):
        return self

    def select(self, *_a):
        return self

    def eq(self, *_a):
        return self

    def execute(self):
        class R:
            pass
        r = R()
        r.data = self._rows
        return r


class _Dead:
    def schema(self, _s):
        raise RuntimeError("carrier table unreadable")


# ── A · the one home behaves ─────────────────────────────────────────────────────────────────────
print("A · report_labels.active_carrier_lens")

#: The LIVE LuxeLink row: a name, a NULL code, is_default true. The null code is the reason a
#: private copy reached for the NAME and produced 'total wireless'.
LUXE = [{"name": "Total Wireless", "code": None, "is_default": True}]
HOUSE = [{"name": "Boost Mobile", "code": "boost", "is_default": True}]
TWO = [{"name": "Boost Mobile", "code": "boost", "is_default": False},
       {"name": "Total Wireless", "code": None, "is_default": True}]

check("a blank lens resolves the tenant's own carrier, normalized",
      rl.active_carrier_lens(_Client(LUXE), "org-luxe") == "total")
check("a PICKED lens and a blank lens are the same string for one tenant's one carrier",
      rl.active_carrier_lens(_Client(LUXE), "org-luxe", "total")
      == rl.active_carrier_lens(_Client(LUXE), "org-luxe") == "total")
check("the tenant's own spelling of its carrier normalizes to the lens code the screen sends",
      rl.active_carrier_lens(_Client(LUXE), "org-luxe", "Total Wireless") == "total")
check("the is_default row wins when a tenant declares several carriers",
      rl.active_carrier_lens(_Client(TWO), "org-both") == "total")
check("a picked lens is honoured over the default",
      rl.active_carrier_lens(_Client(TWO), "org-both", "Boost Mobile") == "boost")
check("the house org resolves to its own carrier",
      rl.active_carrier_lens(_Client(HOUSE), "org-house") == "boost")
check("a tenant with NO carrier rows gets '' — never another tenant's carrier, never a house one",
      rl.active_carrier_lens(_Client([]), "org-new") == "",
      "an org that has not picked a carrier must read as 'no lens applied'")
check("an unreadable carrier table degrades to '' rather than raising",
      rl.active_carrier_lens(_Dead(), "org-x") == "")
check("carrier_rows degrades to [] rather than raising", rl.carrier_rows(_Dead(), "org-x") == [])


# ── the scan both B and C read ───────────────────────────────────────────────────────────────────
BACKEND = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(BACKEND, "app")


def _private_copies():
    """Every function that BOTH reads the carrier table AND picks a row by `is_default` — i.e. holds
    its own copy of the precedence `report_labels.default_carrier` owns."""
    found = []
    for dirpath, _dirs, files in os.walk(APP):
        for fn in files:
            if not fn.endswith(".py"):
                continue
            path = os.path.join(dirpath, fn)
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            if "is_default" not in src or "carrier" not in src:
                continue
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                seg = source_segment(src, node) or ""
                reads = "table('carrier')" in seg or 'table("carrier")' in seg \
                    or ('"carrier"' in seg and "_rows(" in seg)
                picks = ".get('is_default')" in seg or '.get("is_default")' in seg
                if reads and picks:
                    found.append((os.path.relpath(path, BACKEND), node.name))
    return sorted(set(found))


COPIES = _private_copies()

# ── B · the router that broke carries none ───────────────────────────────────────────────────────
print("\nB · commcalc/router.py holds no private copy")

#: The carrier CRUD endpoints are not a second ANSWER — they are the writers of `is_default`, so a
#: function that maintains the flag must of course name it. Excused by name, never by pattern.
CRUD_WRITERS = {("app/modules/commcalc/router.py", "update_carrier"),
                ("app/modules/commcalc/router.py", "get_device_history")}

router_copies = [c for c in COPIES
                 if c[0] == "app/modules/commcalc/router.py" and c not in CRUD_WRITERS]
check("no report endpoint in commcalc/router.py re-answers the default-carrier precedence",
      not router_copies,
      f"private copies: {router_copies} — call _active_carrier_lens(client, org_id, carrier)")
check("sales_comparison in particular does not",
      ("app/modules/commcalc/router.py", "sales_comparison") not in COPIES,
      "this is the endpoint whose comparison window the private copy destroyed")


# ── C · the shrink-only pin on the siblings ──────────────────────────────────────────────────────
print("\nC · the second copies that still exist (shrink-only)")

#: WHAT EACH ONE ASKS, written down so the pin is a record and not a number. Every entry here is a
#: function answering "which carrier is this tenant's" for itself. None of them was reached by the
#: 2026-12-06 repair, which fixed the one that had a defect; they are listed so the next change to
#: any of them has the one home named in front of it.
KNOWN = {
    ("app/modules/asset/attention.py", "_is_boost_mode"):
        "asks whether the tenant's default carrier is Boost, to pick an attention vocabulary",
    ("app/modules/commcalc/import_audit.py", "p_pay_config"):
        "names the default carrier in the pay-config audit line",
    ("app/modules/commcalc/router.py", "update_carrier"):
        "WRITES is_default — the maintainer of the flag, not a second reader of it",
    ("app/modules/commcalc/router.py", "get_device_history"):
        "picks the default carrier row to label a device's history",
    ("app/modules/commcalc/sale_installment_engine.py", "_carrier_mode_map"):
        "maps each carrier to its installment mode and marks the default",
    ("app/modules/commcalc/whatif.py", "_carrier_ctx"):
        "picks the carrier a what-if is run under",
    ("app/modules/core/router.py", "_me_payload"):
        "tells the signed-in browser which carrier lens to open with",
}

new = [c for c in COPIES if c not in KNOWN]
check("no NEW private copy of the precedence has appeared", not new,
      f"unpinned: {new} — dereference report_labels.active_carrier_lens instead")
check(f"the pin may only shrink (now {len(COPIES)}, pinned {len(KNOWN)})",
      len(COPIES) <= len(KNOWN),
      "remove the entry from KNOWN in the same PR that removes the copy")

gone = [c for c in KNOWN if c not in COPIES]
check("every pinned copy still exists — a stale pin hides a regression", not gone,
      f"pinned but not found: {gone} — delete these entries from KNOWN")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
