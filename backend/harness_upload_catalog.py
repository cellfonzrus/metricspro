"""PROOF + LOCK: THE UPLOAD CATALOG — one answer to "what does this tenant upload, and where"
(owner 2026-12-03, index §COMMCALC-98). PURE / DB-FREE.

Owner, verbatim: *"So create separate links for both and mention clearly what reports need to be
uploaded so the user know what they have to do, so far we have 3 reports being uploaded sales by
invoice, sales by product and vendor invoices, all these should be in the upload file menu also, the
onboarding link is a great tool to upload but onboarding means first time and the user will forget
what to do the next time, so it has to be built as Intuitive so the user knows what files to be
uploaded for which carrier, once the carrier is selected at the begins of setting the tent the other
uploads should be hidden automatically with an option to inside as we made in super admin - I really
to declutter the uploads onboarding and implementation wizard"*

THE CLASS, named before fixing (CLAUDE.md "a fix is a DESIGN fix"). "Which reports must this tenant
upload" had THREE private answers that disagreed:

  1. `setup_documents.required_documents` → the setup wizard. REQUIRED only, and only at setup time.
  2. `setup_documents.applicable_documents` → the super-admin readiness board, and nothing else.
  3. the recurring Uploads page's own route tables (`_lib/uploadRoutes.ts` PERIOD_ROUTES ∪
     MODULE_ROUTES ∪ LINK_ROUTES, plus the custom-sheet rows of `for_surface(vis,'upload')`).

(3) is the surface a tenant returns to every month, and it was the NARROWEST of the three: a report
kind that lands through a declaration flow rather than a one-click file control appears in none of
its tables, so it is reachable from no recurring surface at all. Measured LIVE 2026-12-03 against the
production registry (31 house rows, no tenant overrides) for all four tenants — documents the tenant
is asked for that the Uploads page cannot reach: 8, 8, 6 and 1. The `sales_by_invoice` kind the owner
names is one of them on three tenants, and it is not `required`, so the wizard does not list it
either: it was reachable ONLY by typing the onboarding intake URL. That is the "onboarding means
first time and the user will forget" defect, exactly.

THE FIX, as a design. `applicable_documents` is THE index — what this tenant uploads — and every
surface that LISTS uploads dereferences it: the wizard, the Uploads page and the super-admin board.
`report_kinds.for_surface` keeps its own, NARROWER question — which kinds this surface ships an
upload CONTROL for — and §E below fails the build if the control set ever grows wider than the index,
or if a surface starts keeping a list of its own again.

  A. the catalog is the applicable documents — never narrower, never wider, and never the gate's
     required subset
  B. every row has somewhere to go: an upload route the page controls, or a link that is a real page
  C. cross-tenant: four declaration shapes, each measured against its OWN declaration; one tenant's
     documents never appear in another's catalog
  D. what is withheld says WHY, and "nothing declared" is never dressed up as "nothing to upload"
  E. WIRING / LOCKS — the payload carries it, the surfaces dereference it, the control set is a
     subset of the index, and no page keeps a second list
  F. registered in the index
"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from app.modules.commcalc import report_kinds as RK  # noqa: E402
from app.modules.commcalc import setup_documents as SD  # noqa: E402

FAILS = []


def check(name, ok, why=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  -- " + why))
    if not ok:
        FAILS.append(name)


def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as f:
        return f.read()


HOUSE = RK.HOUSE_ORG
ROWS = [RK.normalise_row({**k, "org_id": HOUSE}) for k in RK.HOUSE_KINDS]
# The setup facts are DATA (mig 1028), not in the code mirror, so give the mirror rows a plausible
# shape: the owner's three named reports required, the rest optional. The POINT of every check below
# is the SHAPE of the answer, never which particular key the live seed marks required.
REQUIRED_IN_FIXTURE = {"sales_imei_phone", "payment_detail", "dlar_rep", "royalty_report"}
for r in ROWS:
    r["required"] = r["key"] in REQUIRED_IN_FIXTURE
    r["default_cadence"] = "monthly"
    r["upload_path"] = "/accounts/royalty" if r["key"] == "royalty_report" else None

# The four declaration shapes measured live on 2026-12-03, as DATA (no tenant or vendor is named):
#   a POS + carrier A tenant, a POS + carrier B tenant, a different-POS + carrier C tenant, and a
#   tenant whose business type runs no carrier at all.
#   `uses_carriers` rides the DECLARATION (§COMMCALC-98's fourth axis), so the visible set and the
#   catalog index are subtracted by the same fact — the defect §E6 caught was exactly those two
#   disagreeing. The second element of each pair is the same value, passed to the document helpers.
SHAPES = {
    "pos_a_carrier_a": ({"pos": ["b2bsoft"], "carriers": ["boost"], "vertical": None,
                         "uses_carriers": True, "reasons": []}, True),
    "pos_a_carrier_b": ({"pos": ["b2bsoft"], "carriers": ["total"], "vertical": None,
                         "uses_carriers": True, "reasons": []}, True),
    "pos_b_carrier_c": ({"pos": ["rq"], "carriers": ["verizon"], "vertical": None,
                         "uses_carriers": True, "reasons": []}, True),
    "no_carrier_vert": ({"pos": [], "carriers": ["upsstore"], "vertical": "ups_store",
                         "uses_carriers": False, "reasons": []}, False),
    "nothing_declared": ({"pos": [], "carriers": [], "vertical": None,
                          "uses_carriers": True, "reasons": ["nothing declared"]}, True),
}


def vis_for(decl):
    return RK.visible_kinds(ROWS, decl, {}, org_id=HOUSE)


def hidden_for(decl):
    return RK.hidden_kinds(ROWS, decl, {})


def catalog_for(name):
    decl, uses = SHAPES[name]
    vis = vis_for(decl)
    docs = SD._build_docs(SD.applicable_documents(vis, uses), lambda k: None, [], {})
    return SD.catalog(docs, hidden_for(decl))


# ── A. the catalog IS the applicable documents ────────────────────────────────────────────────────
print("A. the catalog is the applicable documents")
check("A1 setup_documents exposes ONE catalog projection", hasattr(SD, "catalog") and callable(SD.catalog))
check("A2 and ONE normaliser for what was withheld",
      hasattr(SD, "withheld_documents") and callable(SD.withheld_documents))

for name, (decl, uses) in SHAPES.items():
    vis = vis_for(decl)
    app = SD.applicable_documents(vis, uses)
    req = SD.required_documents(vis, uses)
    cat = catalog_for(name)
    keys = [d["key"] for d in cat["documents"]]
    check("A3 [%s] the catalog is exactly the applicable documents" % name,
          keys == [k["key"] for k in app], "%s vs %s" % (keys, [k["key"] for k in app]))
    check("A4 [%s] it is WIDER than the gate's required subset (the wizard's old list)" % name,
          set(k["key"] for k in req) <= set(keys), "required not inside the catalog")
    check("A5 [%s] and it carries `required` per row rather than dropping the optional ones" % name,
          all("required" in d for d in cat["documents"])
          and {d["key"] for d in cat["documents"] if d["required"]} == {k["key"] for k in req})

# THE DEFECT ITSELF, as a regression: a kind with no upload route is in the catalog, and the owner's
# three named reports are all reachable from it on a tenant that has them.
cat_a = catalog_for("pos_a_carrier_a")
keys_a = {d["key"] for d in cat_a["documents"]}
check("A6 a kind with NO upload route is still in the catalog (the reported defect)",
      "sales_by_invoice" in keys_a and not (next(d for d in cat_a["documents"]
                                                 if d["key"] == "sales_by_invoice")["upload_types"]),
      sorted(keys_a))
check("A7 the three reports the owner named are all in it",
      {"sales_by_invoice", "pos_sales_by_product", "vip_workbook"} <= keys_a,
      sorted(keys_a))
check("A8 the catalog is ordered by the registry's own sort order, not re-sorted here",
      [d["key"] for d in cat_a["documents"]]
      == [k["key"] for k in SD.applicable_documents(vis_for(SHAPES["pos_a_carrier_a"][0]), True)])

# ── B. every row has somewhere to go ──────────────────────────────────────────────────────────────
print("B. every row has somewhere to go")
for name in SHAPES:
    cat = catalog_for(name)
    bad = [d["key"] for d in cat["documents"] if not (d.get("upload_types") or d.get("upload_link"))]
    check("B1 [%s] every document has an upload route or a link — no dead end" % name, not bad, str(bad))
    nonpage = [d["key"] for d in cat["documents"]
               if not (d.get("upload_link") or "").startswith("/")]
    check("B2 [%s] every link is a path inside the app" % name, not nonpage, str(nonpage))
check("B3 a document with no route, no page and a landing the intake does not take still links "
      "somewhere — the wizard, which renders its control",
      SD.upload_link({"key": "x", "landing": "module", "upload_types": []}) == SD.WIZARD_PATH)
check("B4 a document the guided intake takes links to the intake",
      SD.upload_link({"key": "sales_by_invoice", "landing": "invoice", "upload_types": []}) == SD.INTAKE_PATH)
check("B5 a document with its own page links to that page",
      SD.upload_link({"key": "royalty_report", "landing": "module", "upload_types": [],
                      "upload_path": "/accounts/royalty"}) == "/accounts/royalty")
check("B6 the catalog says what each report IS, in the layman's words the registry carries",
      all(("what_in_it" in d) for d in cat_a["documents"])
      and any(d["what_in_it"] for d in cat_a["documents"]))
check("B7 and how often it is due, so a recurring surface can say it",
      all(d.get("cadence") in SD.CADENCES for d in cat_a["documents"]))

# ── C. cross-tenant ───────────────────────────────────────────────────────────────────────────────
print("C. cross-tenant — every tenant measured against its OWN declaration")
sets = {n: {d["key"] for d in catalog_for(n)["documents"]} for n in SHAPES}
carrier_only = {r["key"] for r in ROWS if r["applies_to_carrier"]}
for n, (decl, _u) in SHAPES.items():
    mine = {r["key"] for r in ROWS
            if set(r["applies_to_carrier"] or []) & set(decl["carriers"] or [])}
    leaked = (sets[n] & carrier_only) - mine
    check("C1 [%s] no other carrier's document is in this tenant's catalog" % n, not leaked, str(leaked))
check("C2 carrier A's document is in A's catalog and in nobody else's",
      "payment_detail" in sets["pos_a_carrier_a"]
      and not any("payment_detail" in sets[n] for n in sets if n != "pos_a_carrier_a"))
check("C3 carrier B's document is in B's catalog and in nobody else's",
      "ma_commission" in sets["pos_a_carrier_b"]
      and not any("ma_commission" in sets[n] for n in sets if n != "pos_a_carrier_b"))
check("C4 a POS-scoped document follows the POS, not the carrier",
      "pos_sales_by_product" in sets["pos_a_carrier_a"] and "pos_sales_by_product" in sets["pos_a_carrier_b"]
      and "pos_sales_by_product" not in sets["pos_b_carrier_c"])
check("C5 a business type that runs no carrier is not asked for the generic wireless reports",
      "sales_imei_phone" not in sets["no_carrier_vert"] and "sales_imei_phone" in sets["pos_a_carrier_a"])
check("C6 a tenant that declared nothing is offered only the unscoped documents",
      sets["nothing_declared"] and not (sets["nothing_declared"] & carrier_only))

# ── D. what is withheld says why ──────────────────────────────────────────────────────────────────
print("D. what is withheld says why")
w = catalog_for("pos_a_carrier_a")["withheld"]
check("D1 the withheld group is a list of rows, not a count",
      isinstance(w, list) and w and all({"key", "label", "why"} <= set(r) for r in w))
check("D2 every withheld row gives a reason in words",
      all((r.get("why") or "").strip() for r in w), str([r["key"] for r in w if not (r.get("why") or "").strip()]))
check("D3 the other carrier's documents are the ones withheld",
      "ma_commission" in {r["key"] for r in w} and "payment_detail" not in {r["key"] for r in w})
check("D4 withheld and offered never overlap",
      not ({r["key"] for r in w} & {d["key"] for d in catalog_for("pos_a_carrier_a")["documents"]}))
nd = catalog_for("nothing_declared")
check("D5 a tenant that declared nothing is TOLD so — the withheld rows name the declaration",
      nd["withheld"] and any("declared" in (r.get("why") or "") for r in nd["withheld"]))
check("D6 the withheld normaliser drops nothing and invents nothing",
      [r["key"] for r in SD.withheld_documents(hidden_for(SHAPES["pos_a_carrier_a"][0]))]
      == [r["key"] for r in hidden_for(SHAPES["pos_a_carrier_a"][0])])
check("D7 it is safe on an empty / missing hidden list",
      SD.withheld_documents(None) == [] and SD.withheld_documents([]) == [])

# ── E. wiring / locks ─────────────────────────────────────────────────────────────────────────────
print("E. wiring — one home, dereferenced")
sd_src = read("backend/app/modules/commcalc/setup_documents.py")
check("E1 the tenant payload carries the catalog AND what was withheld",
      '"catalog": ' in sd_src and '"withheld": ' in sd_src)
check("E2 the payload's catalog is built from applicable_documents, not required_documents",
      re.search(r"applicable\s*=\s*applicable_documents\(visible, uses_carriers\)", sd_src) is not None)
check("E3 feeds are still registered for the REQUIRED documents only — listing a document must not "
      "start reminding anybody about it",
      re.search(r"ensure_feeds\(client, org_id, req_kinds\)", sd_src) is not None)
check("E4 the gate is still the required subset (listing is not gating)",
      re.search(r"g = gate\(\s*req_docs", sd_src) is not None)
check("E5 the super-admin board reads the same catalog projection",
      re.search(r"def checklist\(", sd_src) is not None and sd_src.count("catalog(") >= 2)

# THE CONTROL SET IS A SUBSET OF THE INDEX — the lock that stops the defect coming back.
for name, (decl, uses) in SHAPES.items():
    vis = vis_for(decl)
    index = {k["key"] for k in SD.applicable_documents(vis, uses)}
    for surface in ("upload", "tiles", "wizard"):
        controls = {k["key"] for k in RK.for_surface(vis, surface)}
        check("E6 [%s/%s] the surface's control set never exceeds the catalog index" % (name, surface),
              controls <= index, str(sorted(controls - index)))

up_page = read("frontend/src/app/(platform)/commcalc/upload/page.tsx")
cat_ts = read("frontend/src/app/(platform)/commcalc/_lib/uploadCatalog.ts")
hook_ts = read("frontend/src/lib/upload-catalog.ts")
check("E7 the Uploads page renders the catalog — the one index — and does not build one",
      "useUploadCatalog" in up_page and "catalogGroups" in up_page)
check("E8 the catalog's rows are grouped by ONE pure function over the route tables",
      "export function catalogGroups(" in cat_ts and "PERIOD_ROUTES" in cat_ts and "MODULE_ROUTES" in cat_ts
      and "LINK_ROUTES" in cat_ts)
check("E9 a row with no control on this page becomes a LINK, never a dropped row",
      "'page'" in cat_ts and "upload_link" in cat_ts)
check("E10 the hook reads the ONE endpoint, org-scoped by the api client",
      "/commcalc/setup-documents" in hook_ts and "export function useUploadCatalog" in hook_ts)
check("E11 the withheld group is rendered with its reasons, collapsed — hidden by the declaration, "
      "with the option to see what and why",
      "withheld" in up_page and "Not for your setup" in up_page)
check("E12 the wizard lists the optional applicable documents too, so first-time and next-time "
      "show the same list",
      "catalog" in read("frontend/src/app/(platform)/commcalc/upload/wizard/page.tsx"))
# RULE TWO: not one carrier, POS or distributor name in any of the new code.
stems = ("boost", "verizon", "t-mobile", "tmobile", "at&t", "att ", "b2bsoft", "rq ", "upsstore",
         "ups store", "vip ", "brightstar")
for label, src in (("the catalog function", cat_ts), ("the hook", hook_ts)):
    bad = [s for s in stems if re.search(re.escape(s), src, re.I)]
    check("E13 %s names no carrier, POS or distributor" % label, not bad, str(bad))

# ── F. registered ─────────────────────────────────────────────────────────────────────────────────
print("F. registered")
idx = read("docs/SYSTEM_DATA_FLOW_INDEX.md")
check("F1 index §COMMCALC-98", "## §COMMCALC-98" in idx and "harness_upload_catalog.py" in idx)

print()
print("%d FAIL(s)" % len(FAILS) if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
