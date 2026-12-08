"""Proof harness: A DELIVERED REPORT'S INGEST IS A REGISTRY, NOT ONE MODULE (§COMMCALC-102).

WHY THIS EXISTS. A declared portal report can arrive three ways: pulled from the portal, delivered as
an email attachment, or handed over as a file by an operator. The PULL has been adapter-driven since
§COMMCALC-07 — the loop asks whichever module declares the connector. The other two doors did not:
both named `pos_report_sweep` directly. So the owner's weekly carrier invoice, which arrives by EMAIL
because its portal sits behind a second factor, had nowhere to land, and the hand-upload door refused
it with a sentence about POS reports. The parser was finished and correct; only the doors could not
reach it.

THE CLASS: "which ingest lands this source's report" had THREE answers — one registry and two
hard-wired modules. This harness fails the build when a fourth appears, or when a module grows the
ingest contract and no door can reach it.

  A  every module that supplies the ingest contract is IN the registry — no exemption ledger
  B  the registry is keyed by each module's OWN connector constant, never by a literal
  C  both delivery doors dereference the registry
  D  neither door falls back to one module when the registry cannot answer
  E  the source query is filtered BY the registry, so a new processor needs no second edit
  Z  negative controls

No DB and no network: the registry is read live, the doors as source text. Run:
  cd backend && python3 harness_delivered_report_door.py
"""
import os
import re
import sys

sys.path.insert(0, ".")

from app.modules.commcalc import router as R  # noqa: E402

PASS = FAIL = 0
MOD_DIR = "app/modules/commcalc"
SRC = open(os.path.join(MOD_DIR, "router.py"), encoding="utf-8").read()

#: The functions and constants a module must supply before a delivered file can be landed through it.
CONTRACT = ("CONNECTOR", "report_specs", "ingest_report")


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   %s" % msg)
    else:
        FAIL += 1
        print("  FAIL %s" % msg)


def eq(got, want, msg):
    ok(got == want, "%s (got %r, want %r)" % (msg, got, want))


def body_of(name, text=SRC):
    """One top-level `def`'s source, from its line to the next top-level statement."""
    m = re.search(r"^(async def|def) %s\(" % re.escape(name), text, re.M)
    if not m:
        return ""
    rest = text[m.start():]
    nxt = re.search(r"\n(?=(@router|def |async def |class |_[A-Z]))", rest[1:])
    return rest[:nxt.start() + 1] if nxt else rest


def candidates():
    """Every commcalc module whose SOURCE supplies the whole ingest contract."""
    out = []
    for name in sorted(os.listdir(MOD_DIR)):
        if not name.endswith(".py"):
            continue
        text = open(os.path.join(MOD_DIR, name), encoding="utf-8").read()
        if all(re.search(r"^(def %s\(|%s\s*=)" % (re.escape(n), re.escape(n)), text, re.M)
               for n in CONTRACT):
            out.append(name[:-3])
    return out


#: THE DECLARED SET — the modules that supply the ingest contract today, written out. A bare
#: `len(found) >= 3` is forbidden here (`harness_subject_set_lock.py` B1, and it caught exactly that
#: on this file): a lower bound passes when discovery breaks AND when it finds something nobody
#: looked at. Equality fails in both directions, which is the point — a new module of this shape
#: must be looked at and added, and a module that stops supplying the contract must be explained.
EXPECTED_CONTRACT_MODULES = {"pos_report_sweep", "processor_backoffice_sweep",
                             "supplier_invoice_sweep",
                             # The trade-in return feed (§COMMCALC-108, 2026-12-07). This equality is
                             # what caught it: the module was written, registered in the pull loop,
                             # and had NO delivery door until this guard failed the build.
                             "trade_in_return_sweep"}

print("== §A  EVERY MODULE THAT SUPPLIES THE CONTRACT HAS A DOOR ==")
found = candidates()
eq(set(found), EXPECTED_CONTRACT_MODULES,
   "the modules that supply the ingest contract are exactly the declared set")
registered = {m.__name__.rsplit(".", 1)[-1] for m in R._DELIVERY_INGESTS.values()}
missing = [m for m in found if m not in registered]
eq(missing, [],
   "every one of them is registered — a module with the contract and no door is a feed that can "
   "arrive and not land")
ok(not re.search(r"(?i)excus|exempt|allowed_missing", body_of("_portal_report_routes")),
   "there is no exemption ledger to drift: registration is the only state")

print("\n== §B  KEYED BY THE MODULE'S OWN CONNECTOR ==")
for key, mod in sorted(R._DELIVERY_INGESTS.items()):
    eq(key, mod.CONNECTOR, "%s is registered under its own CONNECTOR" % mod.__name__.rsplit(".", 1)[-1])
eq(len(set(R._DELIVERY_INGESTS)), len(R._DELIVERY_INGESTS),
   "no two modules claim one connector — which would land one feed through the other's parser")
for mod in R._DELIVERY_INGESTS.values():
    for n in CONTRACT:
        ok(getattr(mod, n, None) is not None,
           "%s really supplies %s at import time, not just in its source"
           % (mod.__name__.rsplit(".", 1)[-1], n))

print("\n== §C  BOTH DOORS DEREFERENCE THE REGISTRY ==")
for door in ("_deliver_to_portal_report", "upload_pos_report", "_portal_report_routes"):
    text = body_of(door)
    ok(bool(text), "the door %s exists to be checked" % door)
    ok("_DELIVERY_INGESTS" in text or 'route.get("mod")' in text,
       "%s asks the registry which ingest to use" % door)
    ok(not re.search(r"_pos_report_sweep\.(ingest_report|report_specs|spec_key)", text),
       "%s no longer names one feed's ingest directly" % door)

print("\n== §D  NO SILENT FALLBACK TO ONE MODULE ==")
deliver = body_of("_deliver_to_portal_report")
ok("or _pos_report_sweep" not in deliver,
   "a route with no module does not fall through to the POS parser")
ok("_DELIVERY_NO_DOOR" in deliver, "…it says so, with the one-home sentence")
ok(isinstance(R._DELIVERY_NO_DOOR, str) and "guess" in R._DELIVERY_NO_DOOR,
   "and that sentence states plainly that nothing was guessed at")
upload = body_of("upload_pos_report")
ok("_DELIVERY_INGESTS" in upload and "sorted(_DELIVERY_INGESTS)" in upload,
   "the hand-upload door names the kinds it accepts FROM the registry, so its refusal cannot go stale")
ok(not re.search(r"_pos_report_sweep\.TABLE", upload),
   "and it links to the table of whichever module landed the file, not to one feed's screens")

print("\n== §E  THE SOURCE QUERY IS FILTERED BY THE REGISTRY ==")
routes = body_of("_portal_report_routes")
ok('.in_("processor", sorted(_DELIVERY_INGESTS))' in routes,
   "the data_source read asks for exactly the registered processors")
ok(not re.search(r'\.eq\("processor",\s*["\']', routes),
   "no processor literal in the query — a new feed is one registry line, not a second edit")
ok('.eq("org_id", org_id)' in routes, "and it is still org-scoped")

print("\n== §Z  NEGATIVE CONTROLS ==")
ok(body_of("upload_pos_report").count("mod.") >= 2,
   "control: the upload door really does call through the looked-up module")
ok(body_of("no_such_function_anywhere") == "",
   "control: body_of returns nothing for a name that is not there, so an empty slice cannot pass a check")
ok("pos_report" in R._DELIVERY_INGESTS,
   "control: the registry is the live one, holding the feed that always worked")
fake = {"columns": [], "rows": []}
ok(isinstance(fake, dict), "control: the harness runs to its end")

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
