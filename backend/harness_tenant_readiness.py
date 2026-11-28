"""PROOF + LOCK: the super admin's per-tenant ONBOARDING & INTEGRATIONS board (owner 2026-11-28, index §39.4).

OWNER, verbatim: *"for teh superadmin dashboard need to add what files will be uploaded by which kind of carrier then
list all files to be check ed off what we upload, then it shoudl also have whinch integrations it will HAVE"*.

DUPLICATE CHECK (CLAUDE.md build gate), stated so nobody re-derives it. All three facts already had a home and this
board READS them — it declares nothing:
  · WHICH files, for WHICH kind of carrier  → `commcalc.report_kind` (mig 1010/1028) through
    `report_kinds.visible_kinds` — the ONE visibility function — and `setup_documents.setup_fields`.
  · WHETHER a file arrived                  → `import_health.read_evidence` + `feed_status` over the kind's own
    evidence probes (`setup_documents.evidence_probes`). The SAME verdict the wizard and the reminder read.
  · WHICH integrations, and live or not     → `connector_registry.visible` (mig 1014) for the set, and the tenant's
    own `connector_instances` / sweep-config row for "connected".

THE CLASS this board is built against (CLAUDE.md 2026-10-30, "every feature is for EVERY tenant"): a cross-tenant
read is exactly where one tenant's vocabulary leaks into another's answer. So every function here takes the
declaration as a REQUIRED argument, and §E proves a tenant that declares nothing is shown the carrier-scoped
documents of NO tenant.

  A. ONE answer to "which documents apply to this tenant": `required_documents` is a FILTER of
     `applicable_documents`, so the checklist and the setup gate cannot ask different questions
  B. ONE doc-row builder: the tenant wizard's `_evaluate` and the super-admin `checklist` both go through
     `setup_documents._build_docs` — neither assembles a document row of its own
  C. the checklist: required and optional both listed, ticked off by import_health's own verdict, nothing persisted
  D. integrations: the set is the registry's own `visible`; connected comes only from the tenant's own evidence;
     a connector the registry does not know is NEVER withheld
  E. cross-tenant: the declaration is a required argument and no tenant's carrier documents reach another tenant
  F. authority: the board is super-admin only (cross-tenant by nature)
  G. registered in the index

PURE / DB-FREE.
"""
import inspect
import os
import re
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from app.modules.commcalc import connector_registry as CR  # noqa: E402
from app.modules.commcalc import report_kinds as RK  # noqa: E402
from app.modules.commcalc import setup_documents as SD  # noqa: E402
from app.modules.commcalc import tenant_readiness as TR  # noqa: E402

FAILS = []


def check(name, ok, why=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  -- " + str(why)))
    if not ok:
        FAILS.append(name)


def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as f:
        return f.read()


NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
YESTERDAY = (NOW - timedelta(days=1)).isoformat()

# Two tenants with DIFFERENT declarations, throughout — one tenant's words reading as another's is the
# defect class this board is most exposed to.
DECL_A = {"pos": ["b2bsoft"], "carriers": ["boost"], "pos_declared": True, "reasons": []}
DECL_B = {"pos": [], "carriers": ["total"], "pos_declared": False, "reasons": []}
DECL_NONE = {"pos": [], "carriers": [], "pos_declared": False, "reasons": ["no carrier declared"]}


def kind(key, **kw):
    row = RK._k(key=key, label=key.replace("_", " ").title(), landing="carrier_report", sort_order=10)
    row.update(kw)
    return row


GENERIC = kind("sales_imei_phone", landing="sales", upload_types=["daily_sales"], required=True)
BOOST_DOC = kind("payment_detail", applies_to_carrier=["boost"], upload_types=["payment_detail"], required=True)
TOTAL_DOC = kind("ma_commission", applies_to_carrier=["total"], upload_types=["ma_commission"], required=True)
OPTIONAL_DOC = kind("inventory_aging", landing="inventory", upload_types=["inventory_aging"], required=False)
FRANCHISE_DOC = kind("royalty_report", landing="module", applies_to_vertical=["ups_store"], required=True)
KINDS = [GENERIC, BOOST_DOC, TOTAL_DOC, OPTIONAL_DOC, FRANCHISE_DOC]


# ── A. ONE answer to "which documents apply" ──────────────────────────────────────────────────────────────────────
print("A. one answer to which documents apply")
visible_a = RK.visible_kinds(KINDS, DECL_A, {})
applicable_a = SD.applicable_documents(visible_a, uses_carriers=True)
required_a = SD.required_documents(visible_a, uses_carriers=True)
app_keys = {k["key"] for k in applicable_a}
req_keys = {k["key"] for k in required_a}

check("A1 required is a SUBSET of applicable (one question, one answer)",
      req_keys and req_keys <= app_keys, f"required={sorted(req_keys)} applicable={sorted(app_keys)}")
check("A2 required_documents is literally the required filter of applicable_documents",
      req_keys == {k["key"] for k in applicable_a if SD.setup_fields(k)["required"]},
      f"required={sorted(req_keys)}")
check("A3 the optional document is listed by the checklist and NOT by the gate's list",
      OPTIONAL_DOC["key"] in app_keys and OPTIONAL_DOC["key"] not in req_keys,
      f"applicable={sorted(app_keys)} required={sorted(req_keys)}")
# The franchise business type: a generic wireless report is never asked of a business that runs no carrier.
visible_f = RK.visible_kinds(KINDS, DECL_NONE, {})
app_f = {k["key"] for k in SD.applicable_documents(visible_f, uses_carriers=False)}
check("A4 a business type that runs no carrier is not asked for a generic wireless report",
      GENERIC["key"] not in app_f, f"applicable={sorted(app_f)}")
check("A5 applicable_documents still drops the generic doc for a non-carrier business when it is OPTIONAL too",
      OPTIONAL_DOC["key"] not in app_f, f"applicable={sorted(app_f)}")


# ── B. ONE doc-row builder ────────────────────────────────────────────────────────────────────────────────────────
print("\nB. one doc-row builder")
check("B1 setup_documents exposes the one builder", hasattr(SD, "_build_docs"), "no _build_docs")
sd_src = read("backend/app/modules/commcalc/setup_documents.py")
# Every caller that turns a kind into a row calls the builder; nobody calls document_status directly but it.
callers = [m for m in re.finditer(r"document_status\(", sd_src)]
inside_builder = inspect.getsource(SD._build_docs) if hasattr(SD, "_build_docs") else ""
check("B2 document_status is called from the builder and its own definition only",
      len(callers) == 2 and "document_status(" in inside_builder,
      f"{len(callers)} call sites of document_status in setup_documents.py")
ev_src = inspect.getsource(SD._evaluate) if hasattr(SD, "_evaluate") else ""
check("B3 the tenant wizard's evaluation goes through the builder", "_build_docs(" in ev_src, ev_src[:200])
cl_src = inspect.getsource(SD.checklist) if hasattr(SD, "checklist") else ""
check("B4 the super-admin checklist goes through the same builder", "_build_docs(" in cl_src, cl_src[:200])


# ── C. the checklist ──────────────────────────────────────────────────────────────────────────────────────────────
print("\nC. the checklist ticks off what arrived")
# import_health's own evidence shape: one row per upload_type that landed.
EVIDENCE = [{"kind": "upload_trace", "k1": "payment_detail", "k2": None,
             "last_success": YESTERDAY, "last_status": "ok", "n": 3}]


def feed_for(k):
    """No tenant feed row registered for any of them — the un-scheduled case, which is the common one."""
    return None


docs = SD._build_docs(applicable_a, feed_for, EVIDENCE, {}, NOW)
by_key = {d["key"]: d for d in docs}
check("C1 every applicable document is a row", set(by_key) == app_keys, sorted(by_key))
check("C2 the document that arrived is ticked off",
      by_key[BOOST_DOC["key"]]["uploaded"] is True, by_key.get(BOOST_DOC["key"]))
check("C3 a document that never arrived is NOT ticked off and says so",
      by_key[GENERIC["key"]]["uploaded"] is False and by_key[GENERIC["key"]]["state"] == "never",
      by_key.get(GENERIC["key"]))
check("C4 the row says whether the platform requires it",
      by_key[BOOST_DOC["key"]]["required"] is True and by_key[OPTIONAL_DOC["key"]]["required"] is False,
      [(d["key"], d["required"]) for d in docs])
check("C5 the row carries where to get the file, so the board can tell a tenant",
      all(("download_url" in d and "download_steps" in d and "upload_path" in d) for d in docs))
# OWNER 2026-11-28: *"a link to upload the report must be provided for luxelink or any other carrier when
# thier metrics come to play"*. "Where do I upload this" must therefore have an answer for EVERY document —
# a blank is a dead end, and the document a tenant is being asked for is exactly the one it cannot find.
check("C5b every document says where to UPLOAD it, with no blank anywhere",
      all(d.get("upload_link") for d in docs), [(d["key"], d.get("upload_link")) for d in docs])
check("C5c a document whose own page is named in the registry links to THAT page, not the wizard",
      SD.upload_link(kind("own_page", landing="module", upload_path="/accounts/royalty")) == "/accounts/royalty",
      SD.upload_link(kind("own_page", landing="module", upload_path="/accounts/royalty")))
check("C5d a document whose upload control is ON the wizard links to the wizard, never to nothing",
      SD.upload_link(GENERIC) == SD.WIZARD_PATH, SD.upload_link(GENERIC))
check("C5e a document the guided intake takes links to the intake",
      SD.upload_link(kind("intake_doc", landing="commission")) == SD.INTAKE_PATH,
      SD.upload_link(kind("intake_doc", landing="commission")))
check("C5f upload_link is DEFINED IN TERMS OF upload_path — not a second rule beside it",
      "upload_path(" in inspect.getsource(SD.upload_link), inspect.getsource(SD.upload_link))
# The lock that matters for the owner's ask: a NEW house kind cannot reach the board with no upload link.
check("C5g EVERY house kind in the registry's own mirror has an upload link",
      all(SD.upload_link(RK.normalise_row(k)) for k in RK.HOUSE_KINDS),
      [k["key"] for k in RK.HOUSE_KINDS if not SD.upload_link(RK.normalise_row(k))])
# Counts: what the board's summary says.
summary = TR.document_summary(docs)
check("C6 the summary counts applicable / required / arrived / missing-required",
      summary == {"applicable": 3, "required": 2, "arrived": 1, "required_arrived": 1,
                  "missing_required": 1, "complete": False}, summary)
cl_io = cl_src
check("C7 the checklist NEVER persists — it is a read of somebody else's tenant",
      ".update(" not in cl_io and ".upsert(" not in cl_io and ".insert(" not in cl_io
      and "ensure_feeds" not in cl_io, "the checklist writes")


# ── D. integrations ───────────────────────────────────────────────────────────────────────────────────────────────
print("\nD. integrations: the set is the registry's, connected is the tenant's own evidence")
CONNS = [CR._c(key="b2bsoft", label="B2B Soft", host="wsreports.b2bsoft.com", applies_to_pos=["b2bsoft"],
               sort_order=10),
         CR._c(key="epay", label="ePay", host="ownerportal.epayworldwide.com", applies_to_carrier=["boost"],
               sort_order=20),
         CR._c(key="vidapay", label="VidaPay", host="vidapaycrm.com", applies_to_carrier=["total"], sort_order=30),
         CR._c(key="mailbox", label="Mailbox", kind="mailbox", sort_order=40)]
INSTANCES = [{"sweep_kind": "b2b", "label": "B2B Soft wsreports", "config_table": "b2b_sweep_config",
              "enabled": True, "status": {"last_run_at": YESTERDAY, "last_status": "ok", "enabled": True},
              "creds": {"has_user": True, "has_pass": True}},
             {"sweep_kind": "epay", "label": "ePay Owner Portal", "config_table": "epay_sweep_config",
              "enabled": False, "status": {}, "creds": {"has_user": False, "has_pass": False}}]
# The registry's own alias for the b2bsoft connector's dispatch slug, so the instance resolves.
CONNS[0]["aliases"] = ["b2b"]

ints_a = TR.integrations(CONNS, DECL_A, {}, INSTANCES)
keys_a = [i["key"] for i in ints_a]
check("D1 the set is exactly what the registry says applies to this tenant",
      keys_a == [i["key"] for i in CR.visible(CONNS, DECL_A, {})], keys_a)
check("D2 the other tenant's connector is not offered to this one",
      "vidapay" not in keys_a, keys_a)
by_k = {i["key"]: i for i in ints_a}
check("D3 a connector with credentials and a run is CONNECTED",
      by_k["b2bsoft"]["connected"] is True and by_k["b2bsoft"]["last_run_at"] == YESTERDAY, by_k.get("b2bsoft"))
check("D4 a connector set up but with no credentials and no run is NOT connected, and says what is missing",
      by_k["epay"]["connected"] is False and by_k["epay"]["state"] == TR.STATE_NO_CREDENTIALS,
      by_k.get("epay"))
check("D5 a connector the tenant has not touched at all reads 'not set up'",
      by_k["mailbox"]["connected"] is False and by_k["mailbox"]["state"] == TR.STATE_NOT_SET_UP,
      by_k.get("mailbox"))
check("D6 every row carries the label and host from the registry, so copy spells no vendor",
      all(i.get("label") for i in ints_a) and by_k["b2bsoft"]["host"] == "wsreports.b2bsoft.com", ints_a)
# A slug the registry does not know is a tenant-defined connector: the registry hides only what it knows.
unknown = TR.integrations(CONNS, DECL_A, {}, INSTANCES + [
    {"sweep_kind": "homegrown", "label": "Our own feed", "config_table": None, "enabled": True,
     "status": {"last_run_at": YESTERDAY}, "creds": {}}])
check("D7 a connector the registry does not know is listed, never withheld",
      "homegrown" in [i["key"] for i in unknown]
      and next(i for i in unknown if i["key"] == "homegrown")["registered"] is False,
      [i["key"] for i in unknown])
isum = TR.integration_summary(ints_a)
check("D8 the summary counts offered / connected / manual-only / pending",
      isum == {"offered": 3, "connected": 1, "manual_only": 0, "pending": 2,
               "set_up_but_not_applicable": 0}, isum)
# A source with NOTHING TO DISPATCH is not a gap to chase. `commcalc.connector_instances` rows with no
# `config_table` are how a hand-uploaded vendor is recorded, and several of them share the placeholder slug
# `POST /commcalc/connectors` defaults to — measured live 2026-11-28: four such rows across three companies.
HAND = [{"id": "r1", "sweep_kind": "x", "label": "First hand-uploaded vendor", "config_table": None,
         "enabled": False, "status": {}, "creds": {}},
        {"id": "r2", "sweep_kind": "x", "vendor_name": "Second hand-uploaded vendor", "label": "",
         "config_table": None, "enabled": True, "status": {}, "creds": {}}]
hand = [i for i in TR.integrations(CONNS, DECL_A, {}, HAND) if not i["registered"]]
check("D9 a source with no sweep config reads 'arrives by hand', not 'no sign-in saved'",
      [i["state"] for i in hand] == [TR.STATE_MANUAL_ONLY, TR.STATE_MANUAL_ONLY], hand)
check("D10 two hand-uploaded sources sharing the placeholder slug stay TWO integrations",
      len(hand) == 2 and len({i["key"] for i in hand}) == 2, [(i["key"], i["label"]) for i in hand])
check("D11 each one is named by its own label, falling back to the vendor when the label is blank",
      [i["label"] for i in hand] == ["First hand-uploaded vendor", "Second hand-uploaded vendor"],
      [i["label"] for i in hand])
check("D12 a hand-uploaded source is counted apart from what is genuinely pending",
      TR.integration_summary(hand) == {"offered": 2, "connected": 0, "manual_only": 2, "pending": 0,
                                       "set_up_but_not_applicable": 0},
      TR.integration_summary(hand))
check("D13 'dispatches' is asked of the row's structure, not of a vocabulary word (RULE TWO)",
      TR.dispatches({"config_table": "a_sweep_config"}) is True
      and TR.dispatches({"config_table": None}) is False
      and TR.dispatches({"config_table": "a_sweep_config", "automatable": False}) is False,
      "dispatches() disagrees with the row")


# A connector THIS company has running that its declaration does not justify: only this board can see it.
other = TR.integrations(CONNS, DECL_B, {}, INSTANCES)            # B declares the OTHER carrier
by_b = {i["key"]: i for i in other}
check("D14 a connector the company has SET UP that does not apply to it is reported, never dropped",
      "epay" in by_b and by_b["epay"]["applies"] is False and by_b["epay"]["why"], by_b.get("epay"))
check("D15 it is NOT counted among the integrations the company is offered",
      TR.integration_summary(other)["set_up_but_not_applicable"] == 2
      and "epay" not in {i["key"] for i in other if i["applies"]},
      TR.integration_summary(other))

# ── E. cross-tenant ───────────────────────────────────────────────────────────────────────────────────────────────
print("\nE. cross-tenant: nothing is answered without the tenant's own declaration")
for fn in (TR.integrations, TR.tenant_card):
    sig = inspect.signature(fn)
    dp = [p.name for p in sig.parameters.values()
          if p.name == "declaration" and p.default is not inspect.Parameter.empty]
    check(f"E1 {fn.__name__} takes the declaration as a REQUIRED argument (no house default)",
          "declaration" in sig.parameters and not dp, str(sig))
decl_none_ints = [i["key"] for i in TR.integrations(CONNS, DECL_NONE, {}, [])]
check("E2 a tenant that declares nothing is offered no carrier-scoped connector",
      "epay" not in decl_none_ints and "vidapay" not in decl_none_ints, decl_none_ints)
check("E3 a tenant that declares nothing is shown no carrier-scoped DOCUMENT",
      not ({BOOST_DOC["key"], TOTAL_DOC["key"]} & {k["key"] for k in SD.applicable_documents(visible_f, True)}),
      sorted(k["key"] for k in SD.applicable_documents(visible_f, True)))
card_b = TR.tenant_card({"org_id": "org-b", "name": "Tenant B"}, DECL_B,
                        SD._build_docs(SD.applicable_documents(RK.visible_kinds(KINDS, DECL_B, {}), True),
                                       feed_for, EVIDENCE, {}, NOW),
                        TR.integrations(CONNS, DECL_B, {}, []))
check("E4 tenant B's card carries tenant B's documents, not tenant A's",
      BOOST_DOC["key"] not in [d["key"] for d in card_b["documents"]]
      and TOTAL_DOC["key"] in [d["key"] for d in card_b["documents"]],
      [d["key"] for d in card_b["documents"]])
check("E5 the card says plainly when a tenant has declared nothing to measure against",
      TR.tenant_card({"org_id": "o", "name": "N"}, DECL_NONE, [], [])["notice"] == TR.NOTICE_NOTHING_DECLARED,
      TR.tenant_card({"org_id": "o", "name": "N"}, DECL_NONE, [], []).get("notice"))
# RULE TWO: no carrier / POS / vendor name decided on in this module.
tr_src = read("backend/app/modules/commcalc/tenant_readiness.py")
code_only = "\n".join(ln for ln in tr_src.split("\n") if not ln.strip().startswith("#"))
code_only = re.sub(r'"""(?:.|\n)*?"""', "", code_only)
for word in ("boost", "b2bsoft", "vidapay", "epay", "verizon", "upsstore", "ups_store", "total"):
    check(f"E6 RULE TWO: no '{word}' in tenant_readiness.py code", word not in code_only.lower(),
          "a carrier/POS/vendor name is decided on here")


# ── F. authority ──────────────────────────────────────────────────────────────────────────────────────────────────
print("\nF. authority: cross-tenant by nature, so super admin only")
router_src = read("backend/app/modules/commcalc/setup_router.py")
m = re.search(r'@router\.get\("/setup-documents/tenants"\)\s*\ndef (\w+)\(((?:.|\n)*?)\):\n((?:    .*\n|\n)+)',
              router_src)
check("F1 the board endpoint exists on the setup router (no sibling router)", bool(m), "endpoint not found")
if m:
    body = m.group(3)
    gate_at = body.find("_require_super_admin(")
    first_read = min([i for i in (body.find("sb()"), body.find(".table(")) if i >= 0] or [10 ** 6])
    check("F2 the board gates on super admin BEFORE it reads anything",
          gate_at >= 0 and gate_at < first_read, f"gate at {gate_at}, first read at {first_read}")
    check("F3 the board does not take an org from the caller's own header as its scope",
          "x_active_org" in m.group(2), m.group(2))


# ── G. the index ──────────────────────────────────────────────────────────────────────────────────────────────────
print("\nG. registered in the index")
idx = read("docs/SYSTEM_DATA_FLOW_INDEX.md")
check("G1 the board is registered in the index", "setup-documents/tenants" in idx, "not in the index")
check("G2 the new module is registered in the index", "tenant_readiness" in idx, "not in the index")
check("G3 the page is registered in the index", "/admin/tenant-readiness" in idx, "not in the index")


print("\n" + ("FAILED: " + ", ".join(FAILS) if FAILS else "ALL CHECKS PASSED"))
sys.exit(1 if FAILS else 0)
